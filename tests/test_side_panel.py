"""The handle on the right edge of the panel: the person sets the width of the list (DK-9)."""

import re
from pathlib import Path

from deskc import server

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()


def part(start: str, end: str) -> str:
    """Return the board page from ``start`` up to the next ``end``."""
    begin = PAGE.index(start)
    return PAGE[begin : PAGE.index(end, begin)]


def listener(event: str) -> str:
    """Return the source of the handle's listener for ``event``."""
    return part(f'grip.addEventListener("{event}"', "\n")


def test_the_panel_has_a_handle_that_is_a_separator_reached_by_the_keyboard() -> None:
    tag = part('<div id="side-grip"', ">")
    assert 'role="separator"' in tag
    assert 'tabindex="0"' in tag
    assert 'aria-orientation="vertical"' in tag


def test_the_panel_the_reader_and_the_canvas_follow_one_width() -> None:
    for rule in ("#side {", "#viewport {", "#overlay {", "#board-empty {"):
        assert "var(--side-w)" in part(f"  {rule} position", "}")


def test_the_width_is_kept_in_the_browser() -> None:
    assert 'const saveSideWidth = () => remember("side-width", sideChosen);' in PAGE
    assert 'let sideChosen = Number(recall("side-width")) || null;' in PAGE


def test_a_double_click_on_the_handle_restores_the_default_width() -> None:
    assert "setSideWidth(null); saveSideWidth();" in listener("dblclick")


def test_the_width_has_limits_that_follow_a_smaller_window() -> None:
    assert "const SIDE = { def: 264, min: 180, max: 640, step: 16 };" in PAGE
    assert "Math.min(SIDE.max, Math.floor(innerWidth / 2))" in PAGE
    resize = part('window.addEventListener("resize"', "\n});")
    assert resize.index("drawSideWidth()") < resize.index("layoutOverlay()")
    # The limit of a small window is applied to what is shown, not to what was chosen.
    assert "sideChosen" not in part("function drawSideWidth()", "\n}")


def test_a_drag_that_crosses_the_document_does_not_get_stuck() -> None:
    assert "grip.setPointerCapture(e.pointerId)" in part(
        'grip.addEventListener("pointerdown"', "\n});"
    )
    assert "body.side-resizing iframe { pointer-events:none !important; }" in PAGE
    end = part('grip.addEventListener("lostpointercapture"', "\n});")
    assert 'classList.remove("side-resizing")' in end


def test_the_arrow_keys_on_the_handle_do_not_reach_the_board() -> None:
    keys = part('grip.addEventListener("keydown"', "\n});")
    assert "ArrowLeft" in keys and "ArrowRight" in keys
    assert "e.stopPropagation()" in keys


def test_there_is_no_handle_where_the_panel_is_hidden_or_a_drawer() -> None:
    assert "body.side-closed #side-grip, body.embed #side-grip { display:none; }" in PAGE
    narrow = part("@media (max-width: 800px) {", "\n  }")
    assert re.search(r"#side-grip \{ display:none; \}", narrow)
    assert ":root { --side-w:264px; }" in narrow
    assert "@media print { #side-grip { display:none; } }" in PAGE
