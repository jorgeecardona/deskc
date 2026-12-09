"""A table block: a data file drawn as a table, and what the agent is told when it cannot be."""

from pathlib import Path

import pytest

from deskc.render import markdown_html
from deskc.server import with_page_bridge
from deskc.store import Project
from deskc.tables import MAX_DRAWN, TABLE_RUNNER, draw_tables, has_table, table_errors, total

CSV = "id,region,units,price\n1,north,10,2.5\n2,south,25,4\n3,north,,1\n"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "sales.csv").write_text(CSV)
    return tmp_path


def block(text: str) -> str:
    return markdown_html(f"```table\n{text}\n```\n")


def test_a_table_block_keeps_its_settings_until_it_is_drawn() -> None:
    assert block("data: sales.csv") == '<pre class="table">data: sales.csv\n</pre>\n'


def test_a_block_becomes_a_table_with_a_row_per_record(folder: Path) -> None:
    page = draw_tables(block("data: sales.csv\nkey: id"), folder)
    assert has_table(page)
    assert page.count("<tr data-key=") == 3
    assert "<th" in page and ">region</th>" in page
    assert '<td data-v="10" class="num">10</td>' in page
    assert "<tfoot>" not in page


def test_totals_and_formats_are_drawn_by_the_server(folder: Path) -> None:
    spec = (
        "data: sales.csv\ncolumns:\n  units: {total: sum}\n"
        "  price: {prefix: '$', decimals: 2, total: avg, label: Price}\n"
    )
    page = draw_tables(block(spec), folder)
    assert "<td>Total</td>" in page
    assert "<td class=num>35</td>" in page
    assert "$2.50" in page
    assert "<td class=num>$2.50</td>" in page  # (2.5 + 4 + 1) / 3
    assert ">Price</th>" in page


def test_a_count_total_has_no_decimals_or_prefix(folder: Path) -> None:
    page = draw_tables(
        block("data: sales.csv\ncolumns:\n  units: {prefix: '$', total: count}"), folder
    )
    assert "<td class=num>2</td>" in page


def test_a_json_list_of_objects_is_a_table_too(tmp_path: Path) -> None:
    (tmp_path / "x.json").write_text('[{"a": 1, "b": "x"}, {"a": 2}]')
    page = draw_tables(block("data: x.json"), tmp_path)
    assert page.count("<tr>") == 3  # the header and two rows


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ("columns: {}", "needs data"),
        ("data: nope.csv", "no data file nope.csv. It has: sales.csv"),
        ("data: sales.csv\nkey: nope", "key nope is not a column"),
        ("data: sales.csv\nkey: region", "different in every row"),
        ("data: sales.csv\ncolumns: {nope: {}}", "no column nope"),
        ("data: sales.csv\ncolumns: {units: {bold: 1}}", "no option bold"),
        ("data: sales.csv\ncolumns: {units: {total: median}}", "must be one of"),
        ("- a\n- b", "list of key: value"),
        ("data: [", ""),
    ],
)
def test_a_block_that_cannot_be_drawn_says_why(folder: Path, spec: str, message: str) -> None:
    page = draw_tables(block(spec), folder)
    assert not has_table(page)
    (problem,) = table_errors(page)
    assert problem.startswith("Table: ")
    assert message in problem


def test_a_value_that_looks_like_markup_is_text(tmp_path: Path) -> None:
    (tmp_path / "x.csv").write_text('name\n"<b>hi</b>"\n')
    page = draw_tables(block("data: x.csv"), tmp_path)
    assert "<b>hi</b>" not in page
    assert "&lt;b&gt;hi&lt;/b&gt;" in page


def test_a_long_table_is_cut_and_says_so(tmp_path: Path) -> None:
    rows = "\n".join(str(n) for n in range(MAX_DRAWN + 5))
    (tmp_path / "x.csv").write_text(f"n\n{rows}\n")
    page = draw_tables(block("data: x.csv"), tmp_path)
    assert page.count("<tr>") == MAX_DRAWN + 1
    assert "The first 2,000 of 2,005 rows." in page


def test_the_script_is_added_only_to_a_page_with_a_table(folder: Path) -> None:
    drawn = draw_tables(block("data: sales.csv"), folder)
    assert TABLE_RUNNER in with_page_bridge(drawn)
    assert TABLE_RUNNER not in with_page_bridge("<p>hi</p>")


@pytest.mark.parametrize(
    ("how", "expected"),
    [("sum", 6.0), ("avg", 2.0), ("min", 1.0), ("max", 3.0), ("count", 3.0)],
)
def test_totals(how: str, expected: float) -> None:
    assert total([1, 2, 3, None], how) == expected


def test_a_total_of_no_numbers_is_nothing() -> None:
    assert total([None, "x"], "sum") is None


def test_a_document_renders_its_table_from_its_own_data(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("brief", "# Brief\n\n```table\ndata: sales.csv\n```\n")
    assert table_errors(project.render_document("brief"))
    source = tmp_path / "sales.csv"
    source.write_text(CSV)
    project.add_data("brief", source)
    page = project.render_document("brief")
    assert has_table(page)
    assert not table_errors(page)


def test_a_table_in_a_deck_and_in_html_is_drawn(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    source = tmp_path / "sales.csv"
    source.write_text(CSV)
    project.add_data("deck", source)
    project.add_data("page", source)
    project.write_document("deck", "# One\n\n---\n\n```table\ndata: sales.csv\n```\n", slides=True)
    project.write_document(
        "page", '<h1>Page</h1><pre class="table">data: sales.csv</pre>', as_html=True
    )
    assert has_table(project.render_document("deck"))
    assert has_table(project.render_document("page"))


def test_a_value_that_is_not_hashable_or_too_large_is_an_error_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text('[{"id": [1]}, {"id": [2]}]')
    (tmp_path / "b.json").write_text('[{"n": ' + "9" * 400 + "}]")
    for name, spec in (("a.json", "key: id"), ("b.json", "columns: {n: {total: sum}}")):
        page = draw_tables(block(f"data: {name}\n{spec}"), tmp_path)
        assert has_table(page)
        assert not table_errors(page)
    assert "9" * 400 in draw_tables(block("data: b.json"), tmp_path)


def test_thousands_separators_can_be_turned_off(tmp_path: Path) -> None:
    (tmp_path / "x.csv").write_text("year,units\n2024,1500\n")
    plain = draw_tables(block("data: x.csv"), tmp_path)
    assert "2,024" in plain
    page = draw_tables(block("data: x.csv\ncolumns:\n  year: {thousands: false}"), tmp_path)
    assert ">2024</td>" in page
    assert ">1,500</td>" in page
    assert 'data-grp="0"' in page


def test_a_column_named_like_a_number_or_yes_needs_quotes(tmp_path: Path) -> None:
    (tmp_path / "x.csv").write_text("2024,yes\n5,6\n")
    page = draw_tables(
        block('data: x.csv\ncolumns:\n  2024: {label: Year}\n  "yes": {label: Y}'), tmp_path
    )
    assert ">Year</th>" in page
    assert ">Y</th>" in page
    page = draw_tables(block("data: x.csv\ncolumns:\n  yes: {label: Y}"), tmp_path)
    assert "Write a name that is a number, yes or no in quotes" in table_errors(page)[0]
