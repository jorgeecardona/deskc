"""The themes of a notebook: their variables, their contrast, and what a page carries (DK-23)."""

import re
from urllib.parse import quote

import pytest

from deskc.export import page_url
from deskc.notebook import NOTEBOOK_STYLE, notebook_html
from deskc.notebook_look import (
    DEFAULT_THEME,
    MONO_FONTS,
    SIZES,
    TEXT_FONTS,
    THEMES,
    clean_look,
    contrast,
    look_css,
    looks_for_board,
)
from deskc.server import notebook_look_of

MIN_CONTRAST = 4.5
THEME_KEYS = {"warm", "dark", "paper"}


def shown(key: str, *, printing: bool = False) -> dict[str, str]:
    theme = THEMES[key]
    return {**theme["vars"], **(theme.get("print", {}) if printing else {})}


def test_there_are_three_themes_and_warm_is_the_default() -> None:
    assert set(THEMES) == THEME_KEYS
    assert DEFAULT_THEME == "warm"


def test_every_theme_sets_the_same_variables() -> None:
    names = set(shown("warm"))
    assert all(set(shown(key)) == names for key in THEMES)
    assert all(re.fullmatch(r"--nb-[a-z0-9-]+", name) for name in names)


@pytest.mark.parametrize("key", sorted(THEME_KEYS))
@pytest.mark.parametrize("printing", [False, True])
def test_text_and_code_have_a_contrast_of_4_5_or_more(key: str, *, printing: bool) -> None:
    v = shown(key, printing=printing)
    pairs = [
        ("--nb-ink", "--nb-page"),  # text on the page
        ("--nb-ink", "--nb-card"),  # text in a markdown cell
        ("--nb-mute", "--nb-page"),
        ("--nb-code", "--nb-box"),  # code on its cell
        ("--nb-accent", "--nb-box"),  # the In prompt
        ("--nb-out", "--nb-outbg"),  # the Out prompt
        ("--nb-ink", "--nb-outbg"),  # what a cell printed
        *((name, "--nb-box") for name in v if name.startswith("--nb-c-")),  # code colours
    ]
    for front, back in pairs:
        assert contrast(v[front], v[back]) >= MIN_CONTRAST, (key, front, back)


def test_the_contrast_of_black_on_white_is_21() -> None:
    assert round(contrast("#000000", "#ffffff"), 1) == 21.0
    assert round(contrast("#ffffff", "#ffffff"), 1) == 1.0


def test_the_dark_theme_is_dark_on_screen_and_light_in_print() -> None:
    assert shown("dark")["--nb-box"] == "#1e1e1e"
    assert shown("dark", printing=True)["--nb-box"] != "#1e1e1e"
    assert contrast(shown("dark", printing=True)["--nb-box"], "#ffffff") < 1.3


def test_the_page_holds_every_theme_and_every_choice() -> None:
    css = look_css()
    for key in THEMES:
        assert f"html[data-nb-theme={key}]" in css
    for key in (*TEXT_FONTS, *MONO_FONTS, *SIZES):
        assert f"={key}]" in css or key in ("theme", "default")
    assert "@media print{" in css
    assert css.index("@media print") > css.index("html[data-nb-theme=dark]")


def test_every_code_font_ends_with_the_monospace_family() -> None:
    stacks = [stack for _name, stack in MONO_FONTS.values() if stack]
    assert stacks
    assert all(stack.endswith("monospace") for stack in stacks)


def test_outputs_and_code_use_the_monospace_variable() -> None:
    rule = re.search(r"\.nb-prompt,\.nb-box pre[^{]*\{([^}]*)\}", NOTEBOOK_STYLE)
    assert rule
    assert rule.group(1) == "font-family:var(--nb-mono)"
    assert "--nb-mono:var(--mono)" in NOTEBOOK_STYLE


def test_a_notebook_page_carries_the_look_css() -> None:
    page = notebook_html('{"cells": [], "nbformat": 4}')
    assert "html[data-nb-theme=dark]" in page


def test_a_look_keeps_only_known_values() -> None:
    raw = {"theme": "dark", "accent": "#AA00CC", "mono": "evil", "text": "serif", "size": 3, "x": 1}
    assert clean_look(raw) == {"theme": "dark", "accent": "#aa00cc", "text": "serif"}
    assert clean_look({"accent": "red; background:url(x)"}) == {}
    assert clean_look("dark") == {}


def test_a_look_in_an_address_is_checked() -> None:
    assert notebook_look_of('{"theme":"paper"}') == {"theme": "paper"}
    assert notebook_look_of("not json") is None
    assert notebook_look_of('{"theme":"nope"}') is None


def test_the_pdf_address_carries_the_look() -> None:
    url = page_url("http://x.localhost:1", "nb", look={"theme": "dark"})
    assert "&nb=" + quote('{"theme":"dark"}') + "&ht=" in url
    assert "nb=" not in page_url("http://x.localhost:1", "nb")


def test_the_board_gets_the_themes_and_the_choices() -> None:
    looks = looks_for_board()
    assert [t["key"] for t in looks["themes"]] == list(THEMES)
    assert looks["default"] == "warm"
    assert [s["key"] for s in looks["sizes"]] == list(SIZES)
