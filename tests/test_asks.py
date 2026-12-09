"""An ask block: a question in a document, and the answer a person gives."""

from pathlib import Path
from typing import Any

import pytest

from deskc.asks import (
    ASK_RUNNER,
    MAX_ASKS,
    Ask,
    ask_errors,
    asks_of,
    draw_asks,
    has_ask,
    parse_ask,
    with_answers,
)
from deskc.render import markdown_html
from deskc.server import with_page_bridge
from deskc.store import Project, document_asks

DOC = "# Plan\n\n```ask\nquestion: Which database?\noptions: [Postgres, SQLite]\n```\n"


def block(text: str) -> str:
    return markdown_html(f"```ask\n{text}\n```\n")


def test_an_ask_block_keeps_its_settings_until_it_is_drawn() -> None:
    assert block("question: Q") == '<pre class="ask">question: Q\n</pre>\n'


def test_a_question_is_drawn_as_a_form_with_the_options_escaped() -> None:
    page = draw_asks(block("question: Use <b>this</b>?\noptions: ['A & B', C]"))
    assert has_ask(page)
    assert "Use &lt;b&gt;this&lt;/b&gt;?" in page
    assert 'value="A &amp; B"' in page
    assert page.count('type="radio"') == 2
    assert ask_errors(page) == []


def test_a_multi_question_has_checkboxes() -> None:
    page = draw_asks(block("question: Q\ntype: multi\noptions: [A, B, C]"))
    assert page.count('type="checkbox"') == 3
    assert 'data-multi="1"' in page


def test_the_default_id_is_the_same_for_the_same_question() -> None:
    one = parse_ask({"question": "Q", "options": ["A", "B"]})
    two = parse_ask({"question": "Q", "options": ["B", "A"]})
    assert one.id == two.id
    assert parse_ask({"question": "Q", "options": ["A", "B"], "id": "db"}).id == "db"


@pytest.mark.parametrize(
    ("spec", "words"),
    [
        ("[a, b]", "key: value"),
        ("options: [A, B]", "question"),
        ("question: Q", "options"),
        ("question: Q\noptions: [A]", "2 to 12"),
        ("question: Q\noptions: [A, A]", "same"),
        ("question: Q\noptions: [yes, no]", "quotes"),
        ("question: Q\noptions: [1, 2]", "quotes"),
        ("question: Q\noptions: [A, B]\ntype: text", "choice or multi"),
        ("question: Q\noptions: [A, B]\nid: Bad Id", "lowercase"),
        ("question: Q\noptions: [A, B]\ncolour: red", "unknown key"),
        ('question: Q\noptions: ["a\\nb", B]', "one line"),
        ("question: 'x'\noptions: [A, B\n", ""),
    ],
)
def test_a_broken_block_is_a_visible_error(spec: str, words: str) -> None:
    page = draw_asks(block(spec))
    assert not has_ask(page)
    problems = ask_errors(page)
    assert len(problems) == 1
    assert words in problems[0]


def test_two_questions_with_one_id_are_an_error_for_the_second() -> None:
    text = "question: Q\noptions: [A, B]"
    page = draw_asks(block(text) + block(text))
    assert page.count('class="deskc-ask"') == 1
    assert "id" in ask_errors(page)[0]
    assert len(asks_of(block(text) + block(text))) == 1


def test_a_document_has_at_most_so_many_questions() -> None:
    many = "".join(block(f"question: Q{n}\noptions: [A, B]") for n in range(MAX_ASKS + 1))
    page = draw_asks(many)
    assert page.count('class="deskc-ask"') == MAX_ASKS
    assert "at most" in ask_errors(page)[0]
    assert len(asks_of(many)) == MAX_ASKS


def test_an_answer_must_be_one_the_question_allows() -> None:
    one = Ask("a", "Q", multi=False, options=("A", "B"))
    many = Ask("a", "Q", multi=True, options=("A", "B"))
    assert one.accepts(["A"])
    assert not one.accepts([]) and not one.accepts(["A", "B"]) and not one.accepts(["C"])
    assert many.accepts([]) and many.accepts(["B", "A"])
    assert not many.accepts(["A", "A"]) and not many.accepts(["A", "C"])


def test_answers_are_added_to_a_page_that_asks() -> None:
    page = "<!doctype html><html><head><meta charset=utf-8></head>" + draw_asks(
        block("question: Q\noptions: [A, B]")
    )
    out = with_answers(page, {"x": ["<b>"]})
    assert 'window.deskcAnswers={"x":["\\u003cb>"]};' in out
    assert out.index("<meta charset") < out.index("deskcAnswers")
    assert with_answers(page, {}) == page
    assert with_answers("<p>no questions</p>", {"x": ["A"]}) == "<p>no questions</p>"


def test_the_runner_is_added_only_to_a_page_with_a_question() -> None:
    assert "deskc-ask-state" in with_page_bridge(draw_asks(block("question: Q\noptions: [A, B]")))
    assert ASK_RUNNER not in with_page_bridge("<p>plain</p>")


@pytest.fixture
def project(tmp_path: Path) -> Project:
    (tmp_path / "product").mkdir()
    found = Project("shop", tmp_path)
    found.write_document("plan", DOC)
    return found


def ask_id(project: Project) -> str:
    return next(iter(asks_of(markdown_html(project.read_document("plan"))))).id


def test_an_answer_is_one_event_the_agent_reads(project: Project) -> None:
    note = project.answer("plan", ask_id(project), ["Postgres"])
    event: dict[str, Any] = note.as_event()
    assert (event["kind"], event["author"], event["target"]) == ("answer", "person", "doc/plan")
    assert event["ask"] == "Which database?"
    assert event["choices"] == ["Postgres"]
    assert event["ask_id"] == ask_id(project)
    assert [n.id for n in project.unhandled()] == [note.id]


def test_a_note_that_is_not_an_answer_has_no_ask_keys(project: Project) -> None:
    note = project.add_note("doc/plan", "person", "note", "hello")
    assert "ask" not in note.as_event() and "choices" not in note.as_event()
    line = (project.notes_path).read_text()
    assert "ask" not in line


def test_a_multi_answer_can_be_empty_and_keeps_its_choices(tmp_path: Path) -> None:
    (tmp_path / "product").mkdir()
    found = Project("shop", tmp_path)
    found.write_document("plan", "# P\n\n```ask\nquestion: Q\ntype: multi\noptions: [A, B]\n```\n")
    ident = next(iter(asks_of(markdown_html(found.read_document("plan"))))).id
    assert found.answer("plan", ident, ["B", "A"]).as_event()["choices"] == ["B", "A"]
    assert found.answer("plan", ident, []).as_event()["choices"] == []
    assert found.latest_answers("plan") == {ident: []}


@pytest.mark.parametrize(
    ("ask", "choices"),
    [("nope", ["Postgres"]), (None, ["MySQL"]), (None, []), (None, ["Postgres", "SQLite"])],
)
def test_an_answer_the_document_does_not_ask_for_is_refused(
    project: Project, ask: str | None, choices: list[str]
) -> None:
    with pytest.raises(ValueError, match=r"document does not ask|not an answer"):
        project.answer("plan", ask or ask_id(project), choices)
    assert project.load_notes() == []


def test_the_same_answer_twice_is_refused_and_a_new_one_replaces_the_old(project: Project) -> None:
    ident = ask_id(project)
    first = project.answer("plan", ident, ["Postgres"])
    with pytest.raises(ValueError, match="already"):
        project.answer("plan", ident, ["Postgres"])
    second = project.answer("plan", ident, ["SQLite"])
    assert [n.id for n in project.unhandled()] == [second.id]
    assert first.id != second.id
    assert project.latest_answers("plan") == {ident: ["SQLite"]}
    project.handle_note(second.id)
    assert project.unhandled() == []


def test_an_answer_for_a_missing_document_is_refused(project: Project) -> None:
    with pytest.raises(ValueError, match="unknown document"):
        project.answer("missing", "x", ["A"])


def test_an_answer_in_a_slide_keeps_the_slide(tmp_path: Path) -> None:
    (tmp_path / "product").mkdir()
    found = Project("shop", tmp_path)
    found.write_document(
        "deck", "# One\n\n---\n\n```ask\nquestion: Q\noptions: [A, B]\n```\n", slides=True
    )
    (ask,) = document_asks(found.doc_path("deck"))
    assert found.answer("deck", ask.id, ["A"], slide=2).as_event()["slide"] == 2
