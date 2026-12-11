"""Excel workbooks of a space: read with no dependency, and read safely."""

import io
import re
import struct
import zipfile
from pathlib import Path

import pytest

from deskc.store import Project
from deskc.xlsx import (
    MAX_ROWS,
    classify,
    read_workbook,
    shown,
    workbook_html,
    workbook_text,
)
from deskc.xlsx import Format as Fmt

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
PKG = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def cell(ref: str, value: str, kind: str = "n", style: int = 0) -> str:
    return f'<c r="{ref}" t="{kind}" s="{style}"><v>{value}</v></c>'


def rows_xml(rows: list[list[str]]) -> str:
    out: list[str] = []
    for cells in rows:
        found = re.search(r'r="[A-Z]+(\d+)"', cells[0]) if cells else None
        number = found.group(1) if found else "1"
        out.append(f'<row r="{number}">{"".join(cells)}</row>')
    return "<sheetData>" + "".join(out) + "</sheetData>"


def workbook(  # noqa: PLR0913 (the parts of a test file)
    sheets: dict[str, str],
    *,
    strings: list[str] | None = None,
    styles: str = "",
    states: dict[str, str] | None = None,
    date1904: bool = False,
    extra: dict[str, bytes] | None = None,
    targets: dict[str, str] | None = None,
) -> bytes:
    states = states or {}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        names = list(sheets)
        pr = '<workbookPr date1904="1"/>' if date1904 else ""
        listing = "".join(
            f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"'
            + (f' state="{states[n]}"' if n in states else "")
            + "/>"
            for i, n in enumerate(names, 1)
        )
        z.writestr(
            "xl/workbook.xml", f"<workbook {MAIN} {REL}>{pr}<sheets>{listing}</sheets></workbook>"
        )
        rels = "".join(
            f'<Relationship Id="rId{i}" Type="{PKG}/worksheet" '
            f'Target="{(targets or {}).get(n, f"worksheets/sheet{i}.xml")}"/>'
            for i, n in enumerate(names, 1)
        )
        rels += f'<Relationship Id="rId99" Type="{PKG}/sharedStrings" Target="sharedStrings.xml"/>'
        z.writestr("xl/_rels/workbook.xml.rels", f"<Relationships>{rels}</Relationships>")
        for i, n in enumerate(names, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", f"<worksheet {MAIN}>{sheets[n]}</worksheet>")
        if strings is not None:
            body = "".join(f"<si>{s}</si>" for s in strings)
            z.writestr("xl/sharedStrings.xml", f"<sst {MAIN}>{body}</sst>")
        if styles:
            z.writestr("xl/styles.xml", f"<styleSheet {MAIN}>{styles}</styleSheet>")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out.getvalue()


def table(raw: bytes) -> list[list[str]]:
    """The first sheet as header plus rows."""
    sheet = read_workbook(raw).tabs[0].sheet
    assert sheet is not None
    return [list(sheet.columns), *[list(r) for r in sheet.rows]]


def test_a_sheet_reads_strings_numbers_booleans_and_errors() -> None:
    raw = workbook(
        {
            "Data": rows_xml(
                [
                    [cell("A1", "0", "s"), cell("B1", "1", "s")],
                    [cell("A2", "1.5"), cell("B2", "1", "b")],
                    [cell("A3", "x", "str"), cell("B3", "#DIV/0!", "e")],
                    [
                        cell("A4", "", "inlineStr").replace(
                            "<v></v>", "<is><r><t>in</t></r><r><t>line</t></r></is>"
                        )
                    ],
                ]
            )
        },
        strings=["<t>name</t>", "<t>ok</t>"],
    )
    assert table(raw) == [["name", "ok"], ["1.5", "TRUE"], ["x", "#DIV/0!"], ["inline", ""]]


def test_a_number_shows_with_no_float_noise() -> None:
    assert table(
        workbook({"S": rows_xml([[cell("A1", "n", "str")], [cell("A2", "0.30000000000000004")]])})
    )[1] == ["0.3"]


def test_a_gap_makes_an_empty_cell_and_leading_empty_columns_and_rows_go() -> None:
    raw = workbook(
        {
            "S": rows_xml(
                [
                    [cell("C3", "a", "str"), cell("E3", "b", "str")],
                    [cell("C7", "1"), cell("E7", "2")],
                ]
            )
        }
    )
    sheet = read_workbook(raw).tabs[0].sheet
    assert sheet is not None
    assert sheet.columns == ("a", "col 2", "b")
    assert sheet.rows == (("1", "", "2"),)
    assert sheet.numbers == (7,)  # the row number of the file


def test_a_far_cell_makes_no_million_rows_and_no_thousands_of_columns() -> None:
    raw = workbook(
        {
            "S": '<sheetData><row r="1"><c r="A1" t="str"><v>h</v></c></row>'
            '<row r="1048576"><c r="XFD1048576" t="str"><v>far</v></c></row></sheetData>'
        }
    )
    sheet = read_workbook(raw).tabs[0].sheet
    assert sheet is not None
    assert len(sheet.rows) == 1
    assert len(sheet.columns) == 200


def test_sheets_come_in_workbook_order_and_hidden_ones_are_shown_with_their_state() -> None:
    raw = workbook(
        {
            "Second": rows_xml([[cell("A1", "b", "str")]]),
            "First": rows_xml([[cell("A1", "a", "str")]]),
        },
        states={"First": "veryHidden"},
    )
    book = read_workbook(raw)
    assert [(t.name, t.state) for t in book.tabs] == [
        ("Second", "visible"),
        ("First", "veryHidden"),
    ]
    page = workbook_html(book, "b.xlsx")
    assert "First (veryHidden)" in page
    assert page.count("<button") == 2  # a tab for each sheet
    assert 'class="hidden-sheet">First (veryHidden)' in page


def test_an_absolute_target_is_found() -> None:
    raw = workbook(
        {"S": rows_xml([[cell("A1", "h", "str")]])}, targets={"S": "/xl/worksheets/sheet1.xml"}
    )
    assert table(raw) == [["h"]]


@pytest.mark.parametrize(
    ("code", "kind", "decimals", "thousands"),
    [
        ("General", "general", 0, False),
        ("0.00", "number", 2, False),
        ("#,##0", "number", 0, True),
        ("0.0%", "percent", 1, False),
        ("yyyy-mm-dd", "date", 0, False),
        ('"Total" 0', "number", 0, False),
        ("[Red]0.00;[Blue]-0.00", "number", 2, False),
        ("[$-409]d-mmm-yy", "date", 0, False),
        ('"day" 0', "number", 0, False),
    ],
)
def test_a_format_code_is_a_date_a_percent_or_a_count_of_decimals(
    code: str,
    kind: str,
    decimals: int,
    thousands: bool,  # noqa: FBT001
) -> None:
    assert classify(code) == Fmt(kind, decimals, thousands)


def test_numbers_show_as_their_format_shows_them() -> None:
    assert shown("0.1234", Fmt("percent", 1), epoch1904=False) == "12.3%"
    assert shown("1234.5", Fmt("number", 2, thousands=True), epoch1904=False) == "1,234.50"
    assert shown("45000", Fmt("date"), epoch1904=False) == "2023-03-15"
    assert shown("45000.5", Fmt("date"), epoch1904=False) == "2023-03-15 12:00:00"
    assert shown("0.75", Fmt("date"), epoch1904=False) == "18:00:00"
    assert shown("1", Fmt("date"), epoch1904=False) == "1900-01-01"
    assert shown("43538", Fmt("date"), epoch1904=True) == "2023-03-15"
    assert shown("abc", Fmt("number"), epoch1904=False) == "abc"
    assert shown("1e999", Fmt("date"), epoch1904=False) == "1e999"
    assert shown("99999999", Fmt("date"), epoch1904=False) == "99999999"


def test_a_date_cell_uses_the_style_of_the_cell() -> None:
    styles = (
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="0.0%"/></numFmts>'
        '<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/></cellXfs>'
    )
    raw = workbook(
        {
            "S": rows_xml(
                [
                    [cell("A1", "d", "str"), cell("B1", "p", "str")],
                    [cell("A2", "45000", style=1), cell("B2", "0.5", style=2)],
                ]
            )
        },
        styles=styles,
    )
    assert table(raw)[1] == ["2023-03-15", "50.0%"]


def test_the_1904_date_system_is_read() -> None:
    styles = '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
    raw = workbook(
        {"S": rows_xml([[cell("A1", "d", "str")], [cell("A2", "43538", style=1)]])},
        styles=styles,
        date1904=True,
    )
    assert table(raw)[1] == ["2023-03-15"]


def test_only_the_first_rows_are_drawn_and_the_page_says_so() -> None:
    body = [[cell("A1", "n", "str")], *[[cell(f"A{i}", str(i))] for i in range(2, MAX_ROWS + 60)]]
    book = read_workbook(workbook({"S": rows_xml(body)}))
    sheet = book.tabs[0].sheet
    assert sheet is not None
    assert (len(sheet.rows), sheet.total) == (MAX_ROWS, MAX_ROWS + 58)
    assert "The first 2,000 rows are shown" in workbook_html(book, "n.xlsx")


def test_the_page_has_a_cell_limit_for_all_sheets_and_a_sheet_limit() -> None:
    wide = rows_xml(
        [
            [cell(f"{c}1", "h", "str") for c in "ABCDEFGHIJ"],
            *[[cell(f"{c}{i}", "1") for c in "ABCDEFGHIJ"] for i in range(2, 1502)],
        ]
    )
    book = read_workbook(workbook({f"S{i}": wide for i in range(1, 25)}))
    assert len(book.tabs) == 20
    drawn = sum(len(t.sheet.rows) * len(t.sheet.columns) for t in book.tabs if t.sheet)
    assert drawn <= 200_000
    assert any("limit of cells" in t.note for t in book.tabs)


def test_the_agent_reads_the_sheets_as_text() -> None:
    raw = workbook(
        {
            "One": rows_xml(
                [
                    [cell("A1", "a", "str"), cell("B1", "b", "str")],
                    [cell("A2", "x\ty", "str"), cell("B2", "2")],
                ]
            ),
            "Two": rows_xml([[cell("A1", "z", "str")]]),
        }
    )
    assert workbook_text(read_workbook(raw)) == "## One\na\tb\nx y\t2\n## Two\nz"


def test_a_sheet_name_and_a_cell_never_become_markup() -> None:
    raw = workbook(
        {
            "<script>x</script>": rows_xml(
                [[cell("A1", "<b>h</b>", "str")], [cell("A2", "<img src=x>", "str")]]
            )
        }
    )
    page = workbook_html(read_workbook(raw), "<i>.xlsx")
    assert "<script>x" not in page
    assert "<b>" not in page
    assert "<img" not in page
    assert '<h1 class="sheet-name">&lt;i&gt;.xlsx</h1>' in page


def test_a_chart_sheet_and_a_missing_part_are_notes_and_the_other_sheets_stay() -> None:
    raw = workbook(
        {"A": rows_xml([[cell("A1", "ok", "str")]]), "B": ""},
        targets={"B": "worksheets/missing.xml"},
    )
    book = read_workbook(raw)
    assert book.tabs[0].sheet is not None
    assert book.tabs[1].sheet is None
    assert book.tabs[1].note  # B is not in the file, so it is a note


def test_shared_strings_out_of_range_are_empty() -> None:
    raw = workbook(
        {"S": rows_xml([[cell("A1", "h", "str")], [cell("A2", "9", "s")]])}, strings=["<t>only</t>"]
    )
    assert table(raw) == [["h"]]  # a row with nothing to show is left out


def test_rich_text_joins_its_runs_and_skips_the_phonetic_part() -> None:
    raw = workbook(
        {"S": rows_xml([[cell("A1", "0", "s")]])},
        strings=["<r><t>one </t></r><r><t>two</t></r><rPh><t>PHONETIC</t></rPh>"],
    )
    assert table(raw) == [["one two"]]


# Safety: the file is not trusted.

BOMB = (
    '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">'
    '<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;">]><worksheet xmlns="http://x"><sheetData><row>'
    '<c r="A1" t="str"><v>&lol3;</v></c></row></sheetData></worksheet>'
)


def test_a_doctype_in_any_part_is_refused_in_utf8_and_utf16() -> None:
    for data in (BOMB.encode(), BOMB.encode("utf-16")):
        raw = workbook({"S": ""}, extra={"xl/worksheets/sheet1.xml": data})
        book = read_workbook(raw)
        assert book.tabs[0].sheet is None
        assert "DOCTYPE" in book.tabs[0].note


def test_a_doctype_in_the_workbook_is_a_problem_of_the_file() -> None:
    raw = workbook({"S": ""}, extra={"xl/workbook.xml": BOMB.encode()})
    assert "DOCTYPE" in read_workbook(raw).problem


def test_a_part_that_unpacks_too_large_is_refused_even_when_its_header_lies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("deskc.xlsx.MAX_PART", 10_000)
    big = b"<worksheet><sheetData>" + b"<row/>" * 20_000 + b"</sheetData></worksheet>"
    raw = workbook({"S": ""}, extra={"xl/worksheets/sheet1.xml": big})
    assert (
        "larger than" in read_workbook(raw).tabs[0].note
        or "unpacks" in read_workbook(raw).tabs[0].note
    )
    # A header that says 10 bytes for a large part: patch the size in the central directory.
    lying = bytearray(raw)
    marker = b"xl/worksheets/sheet1.xml"
    start = lying.rindex(b"PK\x01\x02", 0, lying.rindex(marker))
    lying[start + 24 : start + 28] = struct.pack("<I", 10)
    assert read_workbook(bytes(lying)).tabs[0].sheet is None


def test_the_total_that_a_page_unpacks_has_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deskc.xlsx.MAX_UNPACKED", 20_000)
    pad = b"<worksheet><sheetData>" + b"<row/>" * 3_000 + b"</sheetData></worksheet>"
    raw = workbook(
        {"A": "", "B": "", "C": ""}, extra={f"xl/worksheets/sheet{i}.xml": pad for i in (1, 2, 3)}
    )
    assert "unpacks" in read_workbook(raw).problem + " ".join(
        t.note for t in read_workbook(raw).tabs
    )


def test_a_part_in_a_method_deskc_does_not_read_is_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_LZMA) as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
    assert "packed in a way" in read_workbook(out.getvalue()).problem


def test_an_external_relation_and_a_missing_relation_target_are_skipped() -> None:
    raw = workbook({"S": rows_xml([[cell("A1", "h", "str")]])})
    z = io.BytesIO(raw)
    out = io.BytesIO()
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename.endswith("workbook.xml.rels"):
                data = data.replace(
                    b'Target="worksheets/sheet1.xml"',
                    b'Target="http://evil/x.xml" TargetMode="External"',
                )
            dst.writestr(info, data)
    assert read_workbook(out.getvalue()).tabs[0].note == "This sheet cannot be read."


def test_a_file_that_is_not_a_workbook_says_so() -> None:
    assert (
        "old or password protected" in read_workbook(bytes.fromhex("d0cf11e0") + b"\0" * 50).problem
    )
    assert "not an .xlsx" in read_workbook(b"just text").problem
    assert "cannot be read" in read_workbook(workbook({"S": ""})[:-30]).problem
    assert "no sheets" in read_workbook(workbook({})).problem


# In a space of deskc.toml.


def repo(root: Path) -> Project:
    (root / "data").mkdir()
    (root / "data" / "plan.xlsx").write_bytes(
        workbook({"Sales": rows_xml([[cell("A1", "n", "str")], [cell("A2", "5")]])})
    )
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "books"\npath = "data"\ninclude = "*.xlsx"\n'
    )
    return Project("shop", root)


def test_a_space_lists_workbooks_as_read_only_pages(tmp_path: Path) -> None:
    project = repo(tmp_path)
    (doc,) = project.load_documents()
    assert (doc.slug, doc.title, doc.format, doc.read_only) == (
        "books-plan",
        "plan.xlsx",
        "table",
        True,
    )
    page = project.render_document("books-plan")
    assert '<h1 class="sheet-name">plan.xlsx</h1>' in page
    assert "Sales" in page
    assert project.read_document("books-plan") == "## Sales\nn\n5"


def test_a_workbook_page_is_made_again_only_when_the_file_changes(tmp_path: Path) -> None:
    project = repo(tmp_path)
    first = project.render_document("books-plan")
    assert project.render_document("books-plan") == first
    (tmp_path / "data" / "plan.xlsx").write_bytes(
        workbook({"New": rows_xml([[cell("A1", "z", "str")]])})
    )
    assert "New" in project.render_document("books-plan")
