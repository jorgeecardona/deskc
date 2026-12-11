"""CSV and TSV files of a space: read leniently, drawn as the table a person can sort."""

import re
from pathlib import Path

import pytest

from deskc.spreadsheet import (
    MAX_COLUMNS,
    MAX_ROWS,
    decode,
    delimiter,
    number,
    read_sheet,
    sheet_html,
)
from deskc.store import Project


def test_the_delimiter_is_the_most_frequent_one_outside_quotes() -> None:
    assert delimiter("a,b,c\n1,2,3", ".csv") == ","
    assert delimiter("a;b;c\n1,5;2;3", ".csv") == ";"
    assert delimiter('"a,b,c";d\n1;2', ".csv") == ";"
    assert delimiter("a|b\n1|2", ".csv") == "|"
    assert delimiter("a,b\tc\td", ".tsv") == "\t"
    assert delimiter("single", ".csv") == ","


def test_the_encoding_is_found_from_the_bytes() -> None:
    assert decode("a;€\n".encode("utf-16")) == "a;€\n"
    assert decode("﻿café".encode()) == "café"
    assert decode("precio €5".encode("cp1252")) == "precio €5"
    assert decode(b"caf\xe9 \x81") == "café \x81"  # cp1252 has no 0x81: latin-1 is the last try


def test_a_bad_header_is_renamed_and_a_long_row_adds_columns() -> None:
    sheet = read_sheet("name,,name\na,b,c,d\ne\n", ".csv")
    assert sheet.columns == ("name", "col 2", "name 2", "col 4")
    assert sheet.rows == (("a", "b", "c", "d"), ("e",))


def test_one_broken_line_cannot_add_thousands_of_columns() -> None:
    sheet = read_sheet("a,b\n" + ",".join("x" * 3 for _ in range(5000)) + "\n", ".csv")
    assert len(sheet.columns) == MAX_COLUMNS


def test_carriage_returns_and_quoted_newlines_are_rows_and_cells() -> None:
    sheet = read_sheet('a,b\r1,"two\nlines"\r3,4\r', ".csv")
    assert sheet.rows == (("1", "two\nlines"), ("3", "4"))


def test_an_unreadable_file_ends_with_a_note_not_an_error() -> None:
    page = sheet_html("a,b\n1," + "x" * 200_000 + "\n3,4\n", "big.csv", ".csv")
    assert "stops being readable" in page
    assert "<table>" in page


def test_the_page_says_how_many_rows_are_drawn() -> None:
    text = "n\n" + "\n".join(str(i) for i in range(MAX_ROWS + 50)) + "\n"
    page = sheet_html(text, "n.csv", ".csv")
    assert "2,050 rows, 1 column" in page
    assert re.search(r"The first 2,000 rows are shown", page)
    assert page.count("<tr>") == MAX_ROWS  # the letters and the names are rows of their own


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12", 12.0),
        ("-3.5", -3.5),
        ("1,234.50", 1234.5),
        ("12.5%", 12.5),
        ("$1,200", 1200.0),
        ("0.5", 0.5),
        ("007", None),
        ("1.234,56", None),
        ("2024-01-02", None),
        ("", None),
        ("12345678901234567890", None),
    ],
)
def test_a_number_is_read_only_as_it_is_written(text: str, value: float | None) -> None:
    assert number(text) == value


def test_a_cell_shows_as_written_and_a_column_sorts_as_numbers_only_when_all_are() -> None:
    page = sheet_html("year,id,note\n2024,007,a\n1999,008,b\n", "t.csv", ".csv")
    assert ">2024</td>" in page  # not 2,024
    assert 'data-type="number" class="num">year' in page
    assert 'data-type="text">id' in page


def test_a_cell_never_becomes_markup() -> None:
    page = sheet_html(
        'a,b\n"<script>alert(1)</script>","<pre class=""table"">data: x</pre>"\n', "<i>.csv", ".csv"
    )
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
    assert '<pre class="table">' not in page
    assert '<h1 class="sheet-name">&lt;i&gt;.csv</h1>' in page


def test_an_empty_file_is_a_note() -> None:
    assert "The file is empty" in sheet_html("\n\n", "e.csv", ".csv")


def repo(root: Path) -> Project:
    (root / "data").mkdir()
    (root / "data" / "sales.csv").write_text("region;amount\nnorth;1,5\nsouth;2\n")
    (root / "data" / "log.tsv").write_text("when\twhat\n1\tstart\n")
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "tables"\npath = "data"\ninclude = "*.csv"\n'
    )
    return Project("shop", root)


def test_a_space_lists_csv_files_as_read_only_tables(tmp_path: Path) -> None:
    project = repo(tmp_path)
    docs = {d.slug: d for d in project.load_documents()}
    assert set(docs) == {"tables-sales"}
    sales = docs["tables-sales"]
    assert (sales.title, sales.format, sales.read_only) == ("sales.csv", "table", True)
    page = project.render_document("tables-sales")
    assert '<h1 class="sheet-name">sales.csv</h1>' in page
    assert "2 rows, 2 columns" in page
    assert "sheet-root" in page  # the grid fills the window


def test_the_agent_reads_the_text_of_the_file(tmp_path: Path) -> None:
    project = repo(tmp_path)
    assert project.read_document("tables-sales") == "region;amount\nnorth;1,5\nsouth;2\n"


def test_the_agent_cannot_change_a_csv_file(tmp_path: Path) -> None:
    project = repo(tmp_path)
    with pytest.raises(ValueError, match="read-only"):
        project.write_document("tables-sales", "# no")


def test_a_tsv_space_lists_tab_files(tmp_path: Path) -> None:
    project = repo(tmp_path)
    (tmp_path / "deskc.toml").write_text(
        '[[space]]\nname = "logs"\npath = "data"\ninclude = "*.tsv"\n'
    )
    assert [d.slug for d in project.load_documents()] == ["logs-log"]
    assert "start" in project.render_document("logs-log")
