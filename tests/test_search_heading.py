"""A search hit says which heading its words are under, and the name of that heading in a link."""

from __future__ import annotations

from pathlib import Path

from deskc.search import SearchIndex
from deskc.store import Project

PAGE = """# Bessel.Basic

Numbers about one process.

## Bessel.dim

The dimension. Used by: dim_sub_two

## Bessel.dim_sub_two

The numerator of it.

## Bessel.dim

A second heading of one name, about a zebra.
"""


def hit(tmp_path: Path, query: str, text: str = PAGE) -> tuple[str, str]:
    docs = tmp_path / "product" / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "one.md").write_text(text)
    [found] = SearchIndex().search(Project("p", tmp_path), query)
    return found.heading, found.anchor


def test_a_word_of_a_heading_goes_to_that_heading_not_to_an_earlier_mention(tmp_path: Path) -> None:
    assert hit(tmp_path, "dim_sub_two") == ("Bessel.dim_sub_two", "besseldim_sub_two")


def test_the_heading_with_the_exact_name_wins(tmp_path: Path) -> None:
    assert hit(tmp_path, "Bessel.dim") == ("Bessel.dim", "besseldim")


def test_a_word_of_the_text_goes_to_the_heading_above_it(tmp_path: Path) -> None:
    assert hit(tmp_path, "numerator") == ("Bessel.dim_sub_two", "besseldim_sub_two")


def test_a_second_heading_of_one_name_has_a_number(tmp_path: Path) -> None:
    assert hit(tmp_path, "zebra") == ("Bessel.dim", "besseldim-1")


def test_the_title_and_the_text_above_the_first_heading_open_the_top(tmp_path: Path) -> None:
    assert hit(tmp_path, "Bessel") == ("", "")
    assert hit(tmp_path, "process") == ("", "")


def test_slides_have_no_heading(tmp_path: Path) -> None:
    slides = "---\nslides: true\n---\n# Deck\n\n---\n\n## Zebra\n\ntext\n"
    assert hit(tmp_path, "zebra", slides) == ("", "")
