"""The labels store: append, last line wins, undo, resume, counts, scheme."""

import json
from pathlib import Path
from typing import Any

import pytest

from deskc.labels import (
    BUTTON_LABELS,
    LabelLine,
    Scheme,
    append,
    counts,
    current,
    input_hash,
    item_ids,
    load_scheme,
    parse_line,
    parse_scheme,
    read_lines,
    resume,
    undo,
)

ROWS: list[dict[str, Any]] = [{"id": "a", "text": "x"}, {"id": 2, "text": "y"}, {"id": "c"}]


def scheme_value(labels: int = 2, **extra: object) -> dict[str, Any]:
    items = [{"id": f"l{i}", "name": f"Label {i}"} for i in range(1, labels + 1)]
    return {"version": 1, "task": "topic", "labels": items, **extra}


def line(item: str, answer: str = "accept", label: str | None = "l1", **extra: Any) -> LabelLine:
    if answer == "accept" and label is None:
        label = "l1"
    if answer != "accept":
        label = None
    fields: dict[str, Any] = {
        "id": item, "input_hash": "h", "task": "topic", "answer": answer, "label": label,
        "by": "jorge", "scheme": 1, **extra,
    }  # fmt: skip
    return LabelLine(**fields)


def test_the_last_line_of_an_id_wins(tmp_path: Path) -> None:
    path = tmp_path / "x.labels.jsonl"
    append(path, line("a", label="l1"))
    append(path, line("a", label="l2"))
    append(path, line("b", "skip"))
    answers = current(path)
    assert answers["a"].label == "l2"
    assert answers["b"].answer == "skip"
    assert path.read_text().count("\n") == 3


def test_a_line_has_the_agreed_fields(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    append(path, line("a", ms=999_999), sync=True)
    raw = json.loads(path.read_text())
    assert list(raw) == [
        "id", "input_hash", "task", "answer", "label", "by", "at", "ms", "scheme", "query", "rank",
        "source", "prefill",
    ]  # fmt: skip
    assert raw["ms"] == 30_000
    assert raw["prefill"] is None


def test_a_half_written_last_line_is_ignored_and_not_joined(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    append(path, line("a"))
    with path.open("a") as file:
        file.write('{"id": "b", "input_ha')
    assert list(current(path)) == ["a"]
    append(path, line("c"))
    assert list(current(path)) == ["a", "c"]


def test_a_bad_line_in_the_middle_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    append(path, line("a"))
    with path.open("a") as file:
        file.write("garbage\n")
    append(path, line("c"))
    with pytest.raises(ValueError, match="line 2"):
        read_lines(path)


def test_a_missing_file_has_no_answers(tmp_path: Path) -> None:
    assert current(tmp_path / "none.jsonl") == {}


def test_undo_restores_the_answer_before_and_then_none(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    append(path, line("a", label="l1"))
    append(path, line("a", label="l2"))
    restored = undo(path, "a", by="jorge", scheme=1)
    assert restored is not None and restored.label == "l1"
    assert current(path)["a"].label == "l1"
    cleared = undo(path, "a", by="jorge", scheme=1)
    assert cleared is not None and cleared.answer == "undo"
    assert "a" not in current(path)
    assert undo(path, "a", by="jorge", scheme=1) is None
    append(path, line("a", label="l2"))
    assert current(path)["a"].label == "l2"


def test_undo_of_a_skip_makes_the_item_unanswered(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    append(path, line("a", "skip"))
    undo(path, "a", by="jorge", scheme=1)
    assert resume(ROWS, current(path)) == "a"


def test_resume_is_the_first_id_without_a_line_and_counts_follow(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    assert resume(ROWS, current(path)) == "a"
    append(path, line("a"))
    append(path, line("2", "skip"))
    answers = current(path)
    assert resume(ROWS, answers) == "c"
    found = counts(ROWS, answers)
    assert (found.done, found.skipped, found.left) == (1, 1, 1)
    append(path, line("c"))
    assert resume(ROWS, current(path)) is None


@pytest.mark.parametrize(
    "rows",
    [[{"id": "a"}, {"id": "a"}], [{"id": "1"}, {"id": 1}], [{"text": "x"}], [{"id": ""}],
     [{"id": True}], [{"id": None}]],
)  # fmt: skip
def test_data_with_a_missing_or_repeated_id_is_refused(rows: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError, match="id"):
        item_ids(rows)


def test_the_input_hash_follows_the_content() -> None:
    assert input_hash({"id": "a", "t": 1}) == input_hash({"t": 1, "id": "a"})
    assert input_hash({"id": "a", "t": 1}) != input_hash({"id": "a", "t": 2})


def test_a_merge_map_is_applied_on_read_only(tmp_path: Path) -> None:
    scheme = parse_scheme(scheme_value(2, merge={"old": "l1", "older": "old"}))
    path = tmp_path / "l.jsonl"
    append(path, line("a", label="old"))
    append(path, line("b", label="older"))
    append(path, line("c", label="l2"))
    merged = current(path, scheme)
    assert [merged[i].label for i in "abc"] == ["l1", "l1", "l2"]
    assert current(path)["a"].label == "old"


def test_nine_labels_are_buttons_and_more_are_searched() -> None:
    assert not parse_scheme(scheme_value(BUTTON_LABELS)).searched
    assert parse_scheme(scheme_value(BUTTON_LABELS + 1)).searched
    assert len(parse_scheme(scheme_value(2000)).labels) == 2000


def test_a_deprecated_label_is_not_offered_and_not_counted() -> None:
    value = scheme_value(10)
    value["labels"][0]["deprecated"] = True
    scheme = parse_scheme(value)
    assert not scheme.searched
    assert scheme.offered[0].id == "l2"
    assert scheme.key(1).id == "l2"
    assert len(scheme.labels) == 10


def test_a_scheme_keeps_aliases_parents_and_descriptions() -> None:
    value = scheme_value(2)
    value["labels"][0].update(aliases=[" Cup ", "mug"], description="drinks")
    value["labels"][1]["parent"] = "l1"
    scheme = parse_scheme(value)
    assert scheme.labels[0].aliases == ("Cup", "mug")
    assert scheme.labels[0].description == "drinks"
    assert scheme.labels[1].parent == "l1"


def test_an_answer_line_keeps_query_rank_and_source() -> None:
    text = line("a", query="mug", rank=3, source="search").to_json()
    again = parse_line(text)
    assert (again.query, again.rank, again.source) == ("mug", 3, "search")
    assert (line("a").query, line("a").rank, line("a").source) == (None, None, None)
    assert parse_line(line("a").to_json().replace('"source":null,', "")).source is None
    with pytest.raises(ValueError, match="source"):
        line("a", source="tree")
    with pytest.raises(ValueError, match="rank"):
        line("a", rank=0)


@pytest.mark.parametrize(
    "value",
    [
        scheme_value(0),
        {**scheme_value(), "version": 0},
        {**scheme_value(), "labels": [{"id": "A b", "name": "x"}]},
        {**scheme_value(), "labels": [{"id": "a", "name": "x"}, {"id": "a", "name": "y"}]},
        scheme_value(2, merge={"old": "nope"}),
        scheme_value(2, merge={"l1": "l2"}),
        scheme_value(2, merge={"a": "b", "b": "a"}),
        {**scheme_value(), "labels": [{"id": "a", "name": "x", "parent": "nope"}]},
        {**scheme_value(), "labels": [{"id": "a", "name": "x", "parent": "a"}]},
        {
            **scheme_value(),
            "labels": [
                {"id": "a", "name": "x", "parent": "b"},
                {"id": "b", "name": "y", "parent": "c"},
                {"id": "c", "name": "z", "parent": "a"},
            ],
        },
        {**scheme_value(), "labels": [{"id": "a", "name": "x", "aliases": "cup"}]},
        {**scheme_value(), "labels": [{"id": "a", "name": "x", "deprecated": True}]},
    ],
)
def test_a_wrong_scheme_is_refused(value: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"scheme|label|merge|version|accept|skip"):
        parse_scheme(value)


def test_a_scheme_loads_from_a_file_and_maps_keys(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text(json.dumps(scheme_value(3, guidelines="Pick one.")))
    scheme: Scheme = load_scheme(path)
    assert scheme.guidelines == "Pick one."
    assert scheme.key(3).id == "l3"
    with pytest.raises(ValueError, match="key 4"):
        scheme.key(4)
    path.write_text("{")
    with pytest.raises(ValueError, match="not JSON"):
        load_scheme(path)


def test_an_accept_needs_a_label_and_a_skip_has_none() -> None:
    with pytest.raises(ValueError, match=r"scheme|label|merge|version|accept|skip"):
        LabelLine("a", "h", "t", "accept", None, "j", 1)
    with pytest.raises(ValueError, match=r"scheme|label|merge|version|accept|skip"):
        LabelLine("a", "h", "t", "skip", "l1", "j", 1)
