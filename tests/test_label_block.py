"""A label block: drawn from a data file and a scheme, saved by the hub, one answer per line."""

import http.client
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest

from conftest import granted
from deskc.label_block import (
    LABEL_RUNNER,
    Sittings,
    blocks_of,
    draw_labels,
    has_label,
    label_errors,
    labels_folder,
)
from deskc.labels import Counts, current, read_lines
from deskc.projects import Registry
from deskc.render import markdown_html
from deskc.server import Boards, HubServer, make_server
from deskc.store import Project

DOC = (
    "# Tweets\n\n```label\ndata: tweets.jsonl\nscheme: tweets-scheme.json\n"
    "labels: tweets-labels.jsonl\n```\n"
)
ITEMS = [{"id": "a", "text": "great"}, {"id": 2, "text": "awful"}, {"id": "c", "text": "ok"}]
SCHEME = {
    "version": 3,
    "task": "sentiment",
    "labels": [
        {"id": "pos", "name": "Positive"},
        {"id": "neg", "name": "Negative"},
        {"id": "neu", "name": "Neutral"},
    ],
    "guidelines": "Pick the feeling of the writer.",
    "merge": {"bad": "neg"},
}


def make_project(tmp_path: Path) -> Project:
    project = Project("shop", tmp_path)
    project.write_document("tweets", DOC)
    folder = project.data_folder("tweets")
    folder.mkdir(parents=True)
    (folder / "tweets.jsonl").write_text("\n".join(json.dumps(i) for i in ITEMS) + "\n")
    (folder / "tweets-scheme.json").write_text(json.dumps(SCHEME))
    return project


def answers_file(project: Project) -> Path:
    return labels_folder(project.data_folder("tweets")) / "tweets-labels.jsonl"


def test_a_label_block_is_drawn_with_its_labels_and_guidelines(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    page = project.render_document("tweets")
    assert has_label(page)
    assert label_errors(page) == []
    assert "Pick the feeling of the writer." in page
    assert "&quot;Positive&quot;" in page or "Positive" in page
    assert '"total":3' in page.replace("&quot;", '"')
    assert "label" in markdown_html("```label\ndata: x\n```\n")


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ("data: nope.jsonl", "no data file nope.jsonl"),
        ("show: body", "no field 'body'"),
        ("labels: ../x.jsonl", "file name"),
        ("colour: red", "no option colour"),
    ],
)
def test_a_wrong_block_is_a_visible_error(tmp_path: Path, change: str, words: str) -> None:
    project = make_project(tmp_path)
    block = f"data: tweets.jsonl\nscheme: tweets-scheme.json\n{change}"
    page = draw_labels(markdown_html(f"```label\n{block}\n```\n"), project.data_folder("tweets"))
    assert any(words in e for e in label_errors(page))


def test_data_with_a_repeated_id_is_refused(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    folder = project.data_folder("tweets")
    (folder / "tweets.jsonl").write_text('{"id": "a", "text": "x"}\n{"id": "a", "text": "y"}\n')
    page = project.render_document("tweets")
    assert any("used twice" in e for e in label_errors(page))
    assert blocks_of(markdown_html(DOC), folder) == []


def test_the_page_script_saves_at_once_and_undoes() -> None:
    assert 'deskc: "label"' in LABEL_RUNNER
    assert '"z"' in LABEL_RUNNER


def test_a_valid_answer_writes_one_full_line(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    state = project.label("tweets", "tweets-labels.jsonl", "a", "accept", "pos", 999_999)
    assert state is not None and state["l"] == "pos"
    (line,) = read_lines(answers_file(project))
    assert (line.id, line.answer, line.label, line.by, line.scheme) == (
        "a",
        "accept",
        "pos",
        "person",
        3,
    )
    assert line.task == "sentiment"
    assert line.ms == 30_000
    assert line.input_hash
    assert answers_file(project).read_text().endswith("\n")


def test_how_the_label_was_found_is_written(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    block = "tweets-labels.jsonl"
    project.label("tweets", block, "a", "accept", "pos", 5, query="posit", rank=2, source="search")
    project.label("tweets", block, "2", "accept", "neg", 5, source="button")
    project.label("tweets", block, "c", "skip", None, 5, query="x", rank=1, source="search")
    first, second, third = read_lines(answers_file(project))
    assert (first.query, first.rank, first.source) == ("posit", 2, "search")
    assert (second.query, second.rank, second.source) == (None, None, "button")
    assert (third.query, third.rank, third.source) == (None, None, None)  # a skip has no label
    with pytest.raises(ValueError, match="source"):
        project.label("tweets", block, "a", "accept", "pos", 5, source="tree")
    with pytest.raises(ValueError, match="rank"):
        project.label("tweets", block, "a", "accept", "pos", 5, rank=0)


def test_a_deprecated_label_is_refused_but_old_answers_keep_it(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    block = "tweets-labels.jsonl"
    project.label("tweets", block, "a", "accept", "neu", 5)
    labels = list(cast("list[dict[str, Any]]", SCHEME["labels"]))
    labels[2] = {**labels[2], "deprecated": True}
    scheme = {**SCHEME, "labels": labels}
    (project.data_folder("tweets") / "tweets-scheme.json").write_text(json.dumps(scheme))
    with pytest.raises(ValueError, match="deprecated"):
        project.label("tweets", block, "2", "accept", "neu", 5)
    assert project.label_state("tweets")[block]["a"]["l"] == "neu"


def test_more_than_nine_labels_open_a_search_box(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    folder = project.data_folder("tweets")

    def config(count: int) -> dict[str, Any]:
        labels = [{"id": f"l{i}", "name": f"Label {i}"} for i in range(count)]
        (folder / "tweets-scheme.json").write_text(
            json.dumps({**SCHEME, "labels": labels, "merge": {}})
        )
        (block,) = blocks_of(markdown_html(DOC), folder)
        return block.config()

    assert config(9)["search"] is False and len(config(9)["labels"]) == 9
    ten = config(10)
    assert ten["search"] is True and ten["labels"] == [] and ten["scheme"] == "tweets-scheme.json"


def test_an_unknown_label_or_item_writes_nothing(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    block = "tweets-labels.jsonl"
    with pytest.raises(ValueError, match="not a label"):
        project.label("tweets", block, "a", "accept", "bad", 0)  # a merged-away id is not offered
    with pytest.raises(ValueError, match="not a label"):
        project.label("tweets", block, "a", "accept", None, 0)
    with pytest.raises(ValueError, match="no item"):
        project.label("tweets", block, "zzz", "accept", "pos", 0)
    with pytest.raises(ValueError, match="no label block"):
        project.label("tweets", "other.jsonl", "a", "accept", "pos", 0)
    with pytest.raises(ValueError, match="answer is"):
        project.label("tweets", block, "a", "maybe", "pos", 0)
    assert not answers_file(project).exists()


def test_a_whole_number_id_is_found_by_its_text(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    project.label("tweets", "tweets-labels.jsonl", "2", "accept", "neg", 5)
    assert list(current(answers_file(project))) == ["2"]


def test_undo_restores_the_answer_before_and_resume_goes_back(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    block = "tweets-labels.jsonl"
    project.label("tweets", block, "a", "accept", "pos", 1)
    project.label("tweets", block, "a", "accept", "neg", 1)
    assert project.label("tweets", block, "a", "undo", None, 0) == {
        **(project.label_state("tweets")[block]["a"]),
    }
    assert project.label_state("tweets")[block]["a"]["l"] == "pos"
    assert project.label("tweets", block, "a", "undo", None, 0) is None
    assert project.label_state("tweets")[block] == {}  # resume: the first item has no answer
    with pytest.raises(ValueError, match="nothing to undo"):
        project.label("tweets", block, "a", "undo", None, 0)


def test_the_same_answer_twice_is_written_once(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    for _ in range(2):
        project.label("tweets", "tweets-labels.jsonl", "a", "accept", "pos", 1)
    assert len(read_lines(answers_file(project))) == 1


def test_a_merged_label_shows_as_the_new_one(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    path = answers_file(project)
    path.parent.mkdir(parents=True)
    path.write_text(
        '{"id":"a","input_hash":"h","task":"sentiment","answer":"accept","label":"bad",'
        '"by":"person","at":"2026-01-01T00:00:00Z","ms":1,"scheme":2,"prefill":null}\n'
    )
    assert project.label_state("tweets")["tweets-labels.jsonl"]["a"]["l"] == "neg"


def test_the_page_resumes_with_the_answers_so_far(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    project.label("tweets", "tweets-labels.jsonl", "a", "accept", "pos", 1)
    state = project.label_state("tweets")
    assert list(state["tweets-labels.jsonl"]) == ["a"]


# --- the hub endpoint ---


class Hub:
    def __init__(self, port: int) -> None:
        self.port = port

    def post(
        self, body: dict[str, Any], *, origin: bool = True, board: bool = True
    ) -> tuple[int, dict[str, Any]]:
        host = f"shop.localhost:{self.port}"
        headers = {"Host": host}
        if origin:
            headers["Origin"] = f"http://{host}"
        if board:
            headers["X-Deskc-Board"] = "1"
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request("POST", "/api/label", json.dumps(body), headers)
        reply = connection.getresponse()
        data = json.loads(reply.read())
        connection.close()
        return reply.status, data

    def get(self, path: str) -> str:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request("GET", granted(path), headers={"Host": f"shop.localhost:{self.port}"})
        text = connection.getresponse().read().decode()
        connection.close()
        return text


@pytest.fixture
def hub(tmp_path: Path) -> Iterator[tuple[Hub, Project, HubServer]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "shop"
    (root / "product").mkdir(parents=True)
    board = boards.add(root)
    project = board.project
    project.write_document("tweets", DOC)
    folder = project.data_folder("tweets")
    folder.mkdir(parents=True)
    (folder / "tweets.jsonl").write_text("\n".join(json.dumps(i) for i in ITEMS) + "\n")
    (folder / "tweets-scheme.json").write_text(json.dumps(SCHEME))
    yield Hub(server.server_address[1]), project, server
    server.shutdown()
    server.server_close()


def body(**change: Any) -> dict[str, Any]:
    base = {
        "target": "doc/tweets", "block": "tweets-labels.jsonl", "item": "a",
        "answer": "accept", "label": "pos", "ms": 1200,
    }  # fmt: skip
    return {**base, **change}


def test_the_endpoint_saves_a_valid_answer_and_refuses_the_rest(
    hub: tuple[Hub, Project, HubServer],
) -> None:
    client, project, _ = hub
    assert client.post(body(), origin=False)[0] == 400
    for bad in (
        body(label="nope"),
        body(item="zzz"),
        body(block="other.jsonl"),
        body(target="design/x"),
        body(target="doc/missing"),
        body(answer="delete"),
        body(label=3),
    ):
        assert client.post(bad)[0] == 400
    assert not answers_file(project).exists()
    status, data = client.post(body())
    assert status == 200 and data["state"]["l"] == "pos"
    (line,) = read_lines(answers_file(project))
    assert (line.id, line.label, line.by, line.ms) == ("a", "pos", "person", 1200)


def test_the_endpoint_undoes_and_the_page_resumes(hub: tuple[Hub, Project, HubServer]) -> None:
    client, project, _ = hub
    client.post(body())
    client.post(body(item="2", label="neg"))
    status, data = client.post(body(item="2", answer="undo", label=None))
    assert status == 200 and data["state"] is None
    page = client.get("/docs/tweets.html")
    assert 'window.deskcLabels={"tweets-labels.jsonl":{"a":' in page
    assert '"2":' not in page.split("window.deskcLabels=")[1].split(";</script>")[0]
    assert "deskc-label" in page and "deskcData" in page
    assert "window.deskcLabels=" not in client.get("/docs/tweets.html?print=1")
    assert [ln.id for ln in read_lines(answers_file(project))] == ["a", "2", "2"]


def test_one_event_per_sitting_when_the_person_pauses_or_finishes(
    hub: tuple[Hub, Project, HubServer],
) -> None:
    client, project, _ = hub
    client.post(body())
    client.post(body(item="2", label="neg"))
    assert project.load_notes() == []  # nothing per item
    assert client.post(body(answer="pause", label=None))[0] == 200
    (event,) = project.load_notes()
    assert (event.kind, event.author, event.target) == ("labeling", "person", "doc/tweets")
    assert "paused" in event.text and "2 labeled" in event.text and "1 left" in event.text
    assert client.post(body(answer="pause", label=None))[0] == 200
    assert len(project.load_notes()) == 1  # a pause with no answers says nothing new
    client.post(body(item="c", label="neu"))
    events = project.load_notes()
    assert len(events) == 2 and "done" in events[1].text and "0 left" in events[1].text
    assert [e.id for e in project.unhandled()] == [e.id for e in events]


def test_a_sitting_that_goes_quiet_ends_by_itself() -> None:
    said: list[str] = []
    done = threading.Event()

    def emit(name: str, slug: str, block: str, words: str) -> None:
        said.append(f"{name}/{slug}/{block}: {words}")
        done.set()

    sittings = Sittings(emit, idle=0.05)
    key = ("shop", "tweets", "b")
    sittings.touch(key, Counts(1, 0, 2), 1)
    sittings.touch(key, Counts(2, 0, 1), 1)
    assert done.wait(2)
    assert len(said) == 1 and "2 items" in said[0]
    sittings.touch(key, Counts(1, 0, 2), 1)
    sittings.touch(key, Counts(0, 0, 2), -1)  # undone: nothing was labeled in the sitting
    sittings.end(key, "paused")
    assert len(said) == 1


def test_a_skip_is_its_own_answer_with_no_label(hub: tuple[Hub, Project, HubServer]) -> None:
    client, project, _ = hub
    status, data = client.post(body(answer="skip", label=None))
    assert status == 200 and data["state"]["a"] == "skip" and data["state"]["l"] is None
    client.post(body(item="2", answer="skip", label="pos"))  # a label sent with a skip is dropped
    (first, second) = read_lines(answers_file(project))
    assert (first.answer, first.label, second.answer, second.label) == ("skip", None, "skip", None)
    state = project.label_state("tweets")["tweets-labels.jsonl"]
    assert state["a"]["a"] == "skip"


def test_the_endpoint_caps_ms_and_keeps_how_the_label_was_found(
    hub: tuple[Hub, Project, HubServer],
) -> None:
    client, project, _ = hub
    sent = body(ms=86_400_000, query="posit", rank=2, source="search")
    assert client.post(sent)[0] == 200
    (line,) = read_lines(answers_file(project))
    assert line.ms == 30_000
    assert (line.query, line.rank, line.source) == ("posit", 2, "search")
    assert client.post(body(item="2", rank="two"))[0] == 400
    assert client.post(body(item="2", source="tree"))[0] == 400
    assert len(read_lines(answers_file(project))) == 1


def test_the_endpoint_needs_the_header_that_only_the_board_page_sends(
    hub: tuple[Hub, Project, HubServer],
) -> None:
    client, project, _ = hub
    assert client.post(body(), board=False)[0] == 400
    assert not answers_file(project).exists()


def test_a_document_that_runs_its_own_code_cannot_label(
    hub: tuple[Hub, Project, HubServer],
) -> None:
    client, project, _ = hub
    project.write_document("tweets", DOC + "\n```react\nexport default () => <p>x</p>;\n```\n")
    status, data = client.post(body())
    assert status == 403
    assert "own code" in data["error"]
    assert not answers_file(project).exists()
    assert client.post(body(answer="pause", label=None))[0] == 403
