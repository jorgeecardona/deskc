"""The Present button: a document full screen, and the ways back to the board."""

import re
from pathlib import Path

import pytest

from deskc import server

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()


def script_of(name: str) -> str:
    """Return the source of the function ``name`` in the board page."""
    start = PAGE.index(f"function {name}(")
    return PAGE[start : PAGE.index("\n}", start)]


def test_the_toolbar_has_a_present_button_that_starts_hidden() -> None:
    assert re.search(r'<button id="ov-present" hidden [^>]*>Present</button>', PAGE)


def test_the_button_shows_only_for_a_document_in_a_browser_with_full_screen() -> None:
    line = next(x for x in PAGE.splitlines() if 'getElementById("ov-present").hidden' in x)
    assert 'd.slug !== "doc"' in line
    assert "!document.fullscreenEnabled" in line


def test_present_takes_the_page_area_full_screen_where_the_frame_and_board_button_live() -> None:
    body = script_of("present")
    assert "ovBody.requestFullscreen()" in body
    assert 'overlay.design === "doc"' in body
    assert "ovBack" in PAGE and "ovBody.append(ovBack)" in PAGE


def test_the_button_and_the_p_key_call_present() -> None:
    assert 'getElementById("ov-present").onclick = present' in PAGE
    assert re.search(
        r'e\.key === "p".*overlay\.design === "doc"\) present\(\); else togglePin', PAGE
    )


def test_p_still_points_at_a_spot_on_a_page_that_is_not_a_document() -> None:
    assert "else togglePin()" in PAGE


def test_a_p_typed_inside_the_document_page_reaches_the_board() -> None:
    assert '{ deskc: "key", key: "p" }' in Path(server.__file__).read_text()
    assert 'e.data.key === "p"' in PAGE


@pytest.mark.parametrize("way_back", ["Escape key", "Board button"])
def test_there_is_a_way_back(way_back: str) -> None:
    if way_back == "Escape key":
        # The browser leaves full screen itself; the board follows its event.
        assert 'addEventListener("fullscreenchange"' in PAGE
        assert "if (document.fullscreenElement) leavePresentation()" in script_of("escapeOverlay")
    else:
        assert 'ovBack.textContent = "Board"' in PAGE
        assert "ovBack.onclick = leavePresentation" in PAGE
        assert "#ov-body:fullscreen #ov-fsback { display:block; }" in PAGE


def test_the_button_does_not_keep_a_stale_state_after_the_browser_leaves_full_screen() -> None:
    handler = PAGE[PAGE.index('addEventListener("fullscreenchange"') :].split("});", 1)[0]
    assert 'setAttribute("aria-pressed", String(document.fullscreenElement === ovBody))' in handler
    assert "layoutOverlay()" in handler


def test_closing_the_reader_leaves_full_screen() -> None:
    assert "leavePresentation();" in script_of("closeOverlay")
