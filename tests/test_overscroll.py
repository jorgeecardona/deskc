"""Sideways-scroll overscroll is contained so the browser does not navigate back/forward on Mac."""

from pathlib import Path

from deskc.store import PAGE_CSS


def test_page_css_contains_html_overscroll() -> None:
    # The iframe root must carry the property so the browser does not chain
    # the sideways swipe to the parent frame's history navigation.
    assert "overscroll-behavior-x:contain" in PAGE_CSS


def test_page_css_contains_pre_overscroll() -> None:
    # Wide code blocks scroll horizontally and trigger swipe-back without this.
    # The rule spans two lines; check by finding the pre block in the full text.
    start = PAGE_CSS.index("pre{")
    end = PAGE_CSS.index("}", start)
    assert "overscroll-behavior-x:contain" in PAGE_CSS[start:end]


def test_page_css_contains_table_overscroll() -> None:
    # Wide markdown tables are display:block with overflow-x:auto.
    start = PAGE_CSS.index("table{")
    end = PAGE_CSS.index("}", start)
    assert "overscroll-behavior-x:contain" in PAGE_CSS[start:end]


def test_page_css_contains_component_overscroll() -> None:
    # Spreadsheet, react, and notebook scroll containers in document pages.
    assert (
        ".deskc-table-scroll,.deskc-react,.nb-box,.nb-body,.sheet-tabs{overscroll-behavior-x:contain}"
        in PAGE_CSS
    )


def test_board_page_ov_shot_has_overscroll(tmp_path: Path) -> None:
    index = Path(__file__).parent.parent / "src" / "deskc" / "static" / "index.html"
    text = index.read_text()
    # The overlay viewer can scroll sideways over wide screenshots.
    assert ".ov-shot" in text
    ov_shot_rule = next(
        line for line in text.splitlines() if ".ov-shot" in line and "overflow:auto" in line
    )
    assert "overscroll-behavior-x:contain" in ov_shot_rule
