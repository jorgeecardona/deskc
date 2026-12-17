"""The Full screen button: a document full screen, and the ways back to the board."""

import re
from pathlib import Path

import pytest

from deskc import server

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()


def script_of(name: str) -> str:
    """Return the source of the function ``name`` in the board page."""
    start = PAGE.index(f"function {name}(")
    return PAGE[start : PAGE.index("\n}", start)]


def test_the_toolbar_has_a_full_screen_button_that_starts_hidden() -> None:
    assert re.search(r'<button id="ov-fullscreen" hidden [^>]*>Full screen</button>', PAGE)


def test_the_button_shows_only_for_a_document_in_a_browser_with_full_screen() -> None:
    line = next(x for x in PAGE.splitlines() if 'getElementById("ov-fullscreen").hidden' in x)
    assert 'd.slug !== "doc"' in line
    assert "!document.fullscreenEnabled" in line


def test_full_screen_takes_the_page_area_where_the_frame_and_board_button_live() -> None:
    body = script_of("fullScreen")
    assert "ovBody.requestFullscreen()" in body
    assert 'overlay.design === "doc"' in body
    assert "ovBack" in PAGE and "ovBody.append(ovBack)" in PAGE


def test_the_button_and_the_f_key_call_full_screen() -> None:
    assert 'getElementById("ov-fullscreen").onclick = fullScreen' in PAGE
    assert re.search(r'e\.key === "f".*overlay\.design === "doc"\) fullScreen\(\)', PAGE)


def test_p_pins_in_every_page_including_a_document() -> None:
    assert re.search(r'e\.key === "p" \|\| e\.key === "P"\) togglePin\(\)', PAGE)


def test_the_f_key_does_nothing_while_an_input_has_focus() -> None:
    handler = PAGE[
        PAGE.index('window.addEventListener("keydown", (e) => {\n  if (!overlay.design') :
    ]
    guard = handler.index('e.target.closest("input, textarea") && e.key !== "Escape") return;')
    assert guard < handler.index('"f"')


def test_an_f_typed_inside_the_document_page_reaches_the_board() -> None:
    source = Path(server.__file__).read_text()
    assert '{ deskc: "key", key: "f" }' in source
    assert 'e.key === "f" || e.key === "F"' in source
    assert 'e.data.key === "f"' in PAGE


@pytest.mark.parametrize("way_back", ["Escape key", "Board button"])
def test_there_is_a_way_back(way_back: str) -> None:
    if way_back == "Escape key":
        # The browser leaves full screen itself; the board follows its event.
        assert 'addEventListener("fullscreenchange"' in PAGE
        assert "if (document.fullscreenElement) leaveFullScreen()" in script_of("escapeOverlay")
    else:
        assert 'ovBack.textContent = "Board"' in PAGE
        assert "ovBack.onclick = leaveFullScreen" in PAGE
        assert "#ov-body:fullscreen #ov-fsback { display:block; }" in PAGE


def test_the_button_does_not_keep_a_stale_state_after_the_browser_leaves_full_screen() -> None:
    handler = PAGE[PAGE.index('addEventListener("fullscreenchange"') :].split("});", 1)[0]
    assert 'setAttribute("aria-pressed", String(document.fullscreenElement === ovBody))' in handler
    assert "layoutOverlay()" in handler


def test_closing_the_reader_leaves_full_screen() -> None:
    assert "leaveFullScreen();" in script_of("closeOverlay")


# DK-12: Width button in full screen


def test_full_screen_has_a_width_button_created_in_js() -> None:
    assert 'ovFsWidth.id = "ov-fswidth"' in PAGE
    assert "ovFsWidth.textContent" in PAGE


def test_full_screen_width_button_is_appended_to_ov_body_in_build_overlay() -> None:
    body = script_of("buildOverlay")
    assert "ovFsWidth.isConnected" in body
    assert "ovWidths.isConnected" in body


def test_full_screen_width_button_shows_only_for_documents_not_slides() -> None:
    body = script_of("buildOverlay")
    assert 'ovFsWidth.hidden = d.slug !== "doc" || isDeck()' in body


def test_full_screen_width_button_opens_the_same_menu_and_one_code_path() -> None:
    # Both buttons share one widthMenu() and one chooseWidth() code path.
    assert (
        "ovFsWidth.onclick = () => (widthMenu().hidden ? openWidths() : closeWidths(true))" in PAGE
    )
    assert "const widthMenu = () => ovWidths" in PAGE


def test_width_button_in_full_screen_is_shown_by_css_in_fullscreen_only() -> None:
    assert "#ov-fswidth { display:none;" in PAGE
    assert "#ov-body:fullscreen #ov-fswidth { display:block; }" in PAGE


def test_the_width_menu_is_positioned_inside_ov_body_for_full_screen_visibility() -> None:
    # ovWidths is appended to ovBody so it enters the full-screen element.
    assert "ovWidths = document.createElement" in PAGE
    assert "ovBody.append(ovWidths)" in PAGE


def test_send_look_is_called_when_entering_full_screen() -> None:
    handler = PAGE[PAGE.index('addEventListener("fullscreenchange"') :].split("});", 1)[0]
    assert "sendLook()" in handler


def test_close_widths_refocuses_the_full_screen_width_button_when_in_full_screen() -> None:
    body = script_of("closeWidths")
    assert "document.fullscreenElement === ovBody ? ovFsWidth" in body
