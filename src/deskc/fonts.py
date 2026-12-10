"""The fonts of the reader: Source Serif 4, Inter, Newsreader and JetBrains Mono.

They ship with deskc as woff2 files, so a page never fetches a font from outside. A page links
``FONTS_CSS``.
"""

from __future__ import annotations

from pathlib import Path

FONTS_FOLDER = Path(__file__).parent / "static" / "vendor" / "fonts"
FONTS_URL = "/vendor/fonts"
FONTS_CSS = f"{FONTS_URL}/fonts.css"

# Served by exact name. A page with no origin of its own reads the fonts, so the server adds a
# header that lets it (see ``server.py``).
FONT_FILES = {
    f"{FONTS_URL}/{path.name}": path
    for path in sorted(FONTS_FOLDER.iterdir())
    if path.suffix in (".css", ".woff2")
}
