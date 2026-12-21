"""The contents list of a document leaves out the repeated start of dotted heading names (DK-29)."""

from __future__ import annotations

from deskc.declarations import short_headings
from deskc.render import markdown_html


def short(text: str) -> dict[str, str]:
    return short_headings(markdown_html(text))


def test_a_shared_dotted_prefix_is_left_out() -> None:
    text = "# Notes\n\n## Overview\n\n## H1Close.alpha\n\n## H1Close.beta_two\n\n### H1Close.beta.inner\n"
    assert short(text) == {
        "H1Close.alpha": "alpha",
        "H1Close.beta_two": "beta_two",
        "H1Close.beta.inner": "beta.inner",
    }


def test_the_prefix_of_the_title_is_left_out() -> None:
    text = "# Bessel.Bracket\n\n## Bessel.Bracket.fpv\n\n## Bessel.dim\n"
    assert short(text) == {"Bessel.Bracket.fpv": "fpv", "Bessel.dim": "dim"}


def test_sentences_versions_and_file_names_stay_whole() -> None:
    text = "# T\n\n## v1.2 notes\n\n## v1.3\n\n## v1.4\n\n## server.py\n\n## server.js\n\n## e.g. this.\n"
    assert short(text) == {}


def test_names_that_would_become_equal_stay_whole() -> None:
    text = "# A.B\n\n## A.B.go_on\n\n## A.go_on\n"
    assert short(text) == {}


def test_a_page_with_no_headings_has_no_names() -> None:
    assert short("just words") == {}
