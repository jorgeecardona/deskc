"""A JSON Lines file of a space is a table: one row per line, one column per key (DK-10)."""

from pathlib import Path

from deskc import spaces
from deskc.spreadsheet import MAX_ROWS, read_lines, sheet_html, sheet_page
from deskc.store import Project


def test_each_line_is_a_row_and_the_columns_are_the_keys_in_the_order_first_seen() -> None:
    sheet = read_lines('{"b": 1, "a": "x"}\n\n{"c": 2.5, "b": 3}\n')
    assert sheet.columns == ("b", "a", "c")
    assert sheet.rows == (("1", "x", ""), ("3", "", "2.5"))
    assert sheet.total == 2
    assert sheet.numbers == (1, 3)  # the row numbers are the line numbers


def test_a_list_or_an_object_in_a_cell_is_compact_json() -> None:
    sheet = read_lines('{"a": [1, "é"], "b": {"c": true}, "d": false}\n')
    assert sheet.rows == (('[1,"é"]', '{"c":true}', "false"),)


def test_a_null_shows_as_null_and_a_missing_key_as_an_empty_cell() -> None:
    text = '{"a": null, "b": 1}\n{"b": 2}\n'
    assert read_lines(text).nulls == frozenset({(0, 0)})
    page = sheet_html(text, "t.jsonl", ".jsonl")
    assert page.count('<td class="null"></td>') == 1
    assert "td.null::after" in page


def test_a_column_with_a_null_is_still_a_column_of_numbers() -> None:
    page = sheet_html('{"n": 1}\n{"n": null}\n{"n": 3}\n', "t.jsonl", ".jsonl")
    assert 'data-type="number" class="num">n</th>' in page


def test_bad_lines_are_left_out_and_counted_with_the_first_line_number() -> None:
    sheet = read_lines('{"a": 1}\n[1, 2]\nnot json\n{"a": 2}\n{"a": 3, "b"')
    assert sheet.rows == (("1",), ("2",))
    assert sheet.problem == "3 lines are not JSON objects and are left out. The first is line 2."
    one = read_lines('{"a": 1}\n{"a"')
    assert one.problem == "Line 2 is not a JSON object and is left out."


def test_a_file_with_only_bad_lines_says_why_there_is_no_table() -> None:
    assert "Line 1 is not a JSON object" in sheet_html("oops\n", "t.jsonl", ".jsonl")


def test_text_that_cannot_be_sent_does_not_break_the_page() -> None:
    page = sheet_html('{"\\ud800": "\\udfff"}\n' + "[" * 100_000 + "\n", "t.jsonl", ".jsonl")
    page.encode("utf-8")
    assert "Line 2 is not a JSON object" in page


def test_a_long_file_draws_the_first_rows_and_says_how_many_there_are() -> None:
    page = sheet_html('{"a": 1}\n' * (MAX_ROWS + 500), "t.jsonl", ".jsonl")
    assert "2,500 rows, 1 column" in page
    assert "The first 2,000 rows are shown." in page


def test_a_file_cut_in_the_middle_of_a_character_keeps_the_others_readable(tmp_path: Path) -> None:
    file = tmp_path / "log.jsonl"
    file.write_bytes('{"a": "café"}\n{"a": "é'.encode()[:-1])
    page = sheet_page(file)
    assert "café" in page
    assert "Line 2 is not a JSON object" in page


def test_an_appended_line_is_drawn_and_the_board_is_told(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    file = tmp_path / "data" / "runs.jsonl"
    file.write_text('{"run": "first"}\n')
    (tmp_path / "deskc.toml").write_text(
        '[[space]]\nname = "data"\npath = "data"\ninclude = "*.jsonl"\n'
    )
    project = Project("shop", tmp_path)
    [doc] = project.load_documents()
    assert doc.format == "table"
    assert "first" in project.render_document(doc.slug)
    with file.open("a") as out:
        out.write('{"run": "second"}\n')
    assert "second" in project.render_document(doc.slug)
    assert f"space/{doc.slug}" in project.snapshot()
    assert project.read_document(doc.slug) == file.read_text()


def test_a_jsonl_file_has_the_limit_of_a_csv_file() -> None:
    assert spaces.space_limit(".jsonl") == spaces.space_limit(".csv") == 5_000_000


def test_ndjson_is_another_name_for_jsonl(tmp_path: Path) -> None:
    file = tmp_path / "log.ndjson"
    file.write_text('{"a": 1}\nhalf')
    page = sheet_page(file)
    assert 'data-type="number" class="num">a</th>' in page
    assert "Line 2 is not a JSON object" in page
    assert spaces.parse_config('[[space]]\nname = "a"\npath = "a"\ninclude = "*.ndjson"\n')
