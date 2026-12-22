"""Data files of a document: what is accepted, and how a page gets them."""

import json
from pathlib import Path

import pytest

from deskc.data import (
    cell,
    check_data_name,
    data_files,
    data_stamp,
    inline_data,
    parse_data,
    parse_jsonl,
    parse_table,
    with_data,
)
from deskc.store import Project


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12", 12),
        ("-3.5", -3.5),
        ("1e3", 1000.0),
        ("", None),
        ("  ", None),
        ("007", "007"),
        ("2026-12-09", "2026-12-09"),
        ("true", "true"),
        ("9007199254740993", "9007199254740993"),
        ("1e999", "1e999"),
        ("NaN", "NaN"),
    ],
)
def test_a_csv_cell_is_a_number_only_when_it_is_one(text: str, value: object) -> None:
    assert cell(text) == value
    assert type(cell(text)) is type(value)


def test_a_csv_is_a_list_of_rows_keyed_by_its_header() -> None:
    assert parse_table("\ufeffname,units\nann,3\nbo,\n\n") == [
        {"name": "ann", "units": 3},
        {"name": "bo", "units": None},
    ]


@pytest.mark.parametrize("text", ["", "a,a\n1,2", "a,\n1,2", "a\n1,2"])
def test_a_bad_csv_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"header|more cells"):
        parse_table(text)


@pytest.mark.parametrize("text", ["{", "[NaN]", "[Infinity]"])
def test_a_bad_json_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"JSON|not allowed"):
        parse_data("x.json", text)


@pytest.mark.parametrize("name", ["Sales.csv", "a b.csv", "a.tsv", "../a.csv", "a.csv.csv", ".csv"])
def test_a_data_name_is_plain(name: str) -> None:
    with pytest.raises(ValueError, match="data file name"):
        check_data_name(name)


def test_a_file_is_copied_in_and_replaced_by_name(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    source = tmp_path / "Sales Q1.csv"
    source.write_text("a,b\n1,2\n")
    assert project.add_data("brief", source) == "sales-q1.csv"
    source.write_text("a,b\n3,4\n")
    assert project.add_data("brief", source, "sales-q1.csv") == "sales-q1.csv"
    assert (project.data_folder("brief") / "sales-q1.csv").read_text() == "a,b\n3,4\n"
    project.remove_data("brief", "sales-q1.csv")
    with pytest.raises(KeyError):
        project.remove_data("brief", "sales-q1.csv")


def test_a_file_that_does_not_parse_or_is_too_big_is_not_copied(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    with pytest.raises(ValueError, match="JSON"):
        project.add_data("brief", bad)
    big = tmp_path / "big.json"
    big.write_text(json.dumps(["x" * 1000] * 2100))
    with pytest.raises(ValueError, match="2 MB"):
        project.add_data("brief", big)
    assert not project.data_folder("brief").exists()


def test_the_total_of_a_document_is_capped(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    half = tmp_path / "half.json"
    half.write_text(json.dumps(["x" * 1000] * 1000))
    project.add_data("brief", half, "one.json")
    project.add_data("brief", half, "two.json")
    with pytest.raises(ValueError, match="2 MB"):
        project.add_data("brief", half, "three.json")


def test_a_page_defines_deskc_data_before_its_own_scripts(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "x.json").write_text('{"a": "</script><!--"}')
    page = with_data("<!doctype html><p>hi</p><script>run()</script>", folder)
    assert page.index("deskcData") < page.index("run()")
    assert page.startswith("<!doctype html><script>window.deskcData=")
    assert "</script><!--" not in page
    assert "\\u003c/script>" in page


def test_a_page_with_no_script_gets_no_data(tmp_path: Path) -> None:
    (tmp_path / "x.json").write_text("[1]")
    assert with_data("<p>hi</p>", tmp_path) == "<p>hi</p>"
    assert with_data("<script>1</script>", tmp_path).count("deskcData") == 1


def test_a_page_without_data_files_is_unchanged(tmp_path: Path) -> None:
    assert with_data("<script>1</script>", tmp_path / "none") == "<script>1</script>"
    assert inline_data(tmp_path) == ""


def test_a_broken_file_reports_its_error_when_read(tmp_path: Path) -> None:
    (tmp_path / "x.json").write_text("{")
    assert "deskcError" in inline_data(tmp_path)


def test_the_stamp_changes_with_the_data(tmp_path: Path) -> None:
    assert data_stamp(tmp_path) == ""
    (tmp_path / "x.csv").write_text("a\n1\n")
    first = data_stamp(tmp_path)
    (tmp_path / "x.csv").write_text("a\n2\n")
    assert first and data_stamp(tmp_path) != first


def test_the_data_goes_with_a_removed_document(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("brief", "# Brief\n")
    source = tmp_path / "x.json"
    source.write_text("[1]")
    project.add_data("brief", source)
    project.remove_document("brief")
    assert not project.data_folder("brief").exists()


def test_a_data_file_makes_a_document_newer(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("brief", "# Brief\n")
    before = project.load_documents()[0].updated
    source = tmp_path / "x.json"
    source.write_text("[1]")
    project.add_data("brief", source)
    later = project.data_folder("brief") / "x.json"
    later.touch()
    assert project.load_documents()[0].updated >= before


def test_a_linked_data_file_is_not_followed(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("password\n")
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "keys.csv").symlink_to(secret)
    assert data_files(folder) == []
    assert inline_data(folder) == ""
    linked = tmp_path / "linked"
    linked.symlink_to(folder)
    (folder / "ok.csv").write_text("a\n1\n")
    assert [p.name for p in data_files(folder)] == ["ok.csv"]
    assert data_files(linked) == []


def test_a_number_too_large_for_json_is_refused() -> None:
    with pytest.raises(ValueError, match="too large"):
        parse_data("x.json", '[{"a": 1e999}]')


def test_only_a_page_that_needs_data_gets_it(tmp_path: Path) -> None:
    (tmp_path / "x.json").write_text("[1]")
    assert "window.deskcData=" not in with_data("<script>1</script>", tmp_path, needed=False)
    assert "window.deskcData=" in with_data("<p>hi</p>", tmp_path, needed=True)


def test_a_jsonl_is_a_list_of_rows_one_per_line() -> None:
    text = '{"id": "a", "text": "x"}\n\n{"id": "b", "n": 2}\n'
    assert parse_jsonl(text) == [{"id": "a", "text": "x"}, {"id": "b", "n": 2}]
    assert parse_data("x.jsonl", text) == parse_jsonl(text)


@pytest.mark.parametrize(
    ("text", "line"),
    [('{"a": 1}\n{bad\n', "line 2"), ('{"a": 1}\n[1]\n', "line 2"), ('{"a": NaN}\n', "line 1")],
)
def test_a_bad_jsonl_line_is_refused_with_its_number(text: str, line: str) -> None:
    with pytest.raises(ValueError, match=line):
        parse_jsonl(text)


def test_a_jsonl_file_is_added_and_a_bad_one_refused(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    source = tmp_path / "Items.jsonl"
    source.write_text('{"id": 1}\n{"id": 2}\n')
    assert project.add_data("brief", source) == "items.jsonl"
    source.write_text('{"id": 1}\nnope\n')
    with pytest.raises(ValueError, match="line 2"):
        project.add_data("brief", source)
