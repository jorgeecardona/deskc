"""The reader's fonts ship with deskc and are served to pages with no origin."""

import re

from deskc.fonts import FONT_FILES, FONTS_CSS, FONTS_FOLDER


def test_every_font_in_the_stylesheet_is_a_file_that_ships() -> None:
    css = (FONTS_FOLDER / "fonts.css").read_text()
    names = re.findall(r"url\(([^)]+\.woff2)\)", css)
    assert len(names) == 5
    for name in names:
        assert (FONTS_FOLDER / name).is_file()
        assert FONT_FILES[f"/vendor/fonts/{name}"].read_bytes()[:4] == b"wOF2"


def test_the_stylesheet_is_served_by_name() -> None:
    assert FONTS_CSS in FONT_FILES


def test_the_licence_and_notice_ship_with_the_fonts() -> None:
    assert "SIL Open Font License" in (FONTS_FOLDER / "LICENSE.txt").read_text()
    assert (FONTS_FOLDER / "NOTICE.txt").is_file()
    assert "/vendor/fonts/LICENSE.txt" not in FONT_FILES
