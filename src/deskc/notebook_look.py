"""The look of a notebook page: three themes and the settings that change them (DK-23).

Each theme is a set of CSS variables. The page carries all of them, so the board picks a theme by
sending its key, and the notebook changes with no reload. Nothing is fetched.

A person's choice is kept by the board in the browser. It has these keys: ``theme``, ``accent``,
``mono``, ``text`` and ``size``.
"""

from __future__ import annotations

import re
from typing import Any

DEFAULT_THEME = "warm"

# Syntax colours of a light code cell. Each has a contrast of 4.5 or more on its theme's code
# background. ``tests/test_notebook_look.py`` checks it.
_LIGHT_SYNTAX = {
    "--nb-c-comment": "#5b6477",
    "--nb-c-keyword": "#cf222e",
    "--nb-c-string": "#0a3069",
    "--nb-c-number": "#0550ae",
    "--nb-c-title": "#6f3fc9",
    "--nb-c-builtin": "#953800",
}

_WARM = {
    "--nb-page": "#f5f4f2",
    "--nb-ink": "#1a1a1a",
    "--nb-mute": "#6b6258",
    "--nb-card": "#ffffff",
    "--nb-edge": "#e2ded9",
    "--nb-box": "#f0ede8",
    "--nb-code": "#1a1a1a",
    "--nb-outbg": "#ffffff",
    "--nb-accent": "#1a68ad",
    "--nb-out": "#b83a0a",
    "--nb-cell-border": "1px solid #e2ded9",
    "--nb-md-border": "1px solid #e2ded9",
    "--nb-md-bg": "#ffffff",
    "--nb-md-pad": "1em 1.4em",
    "--nb-cell-bg": "#ffffff",
    "--nb-radius": "8px",
    "--nb-shadow": "0 1px 3px rgba(0,0,0,.04)",
    "--nb-out-line": "1px solid #e2ded9",
    "--nb-h2-rule": "1px solid #e2ded9",
    "--nb-gap": "1.3em",
    "--nb-text": 'Inter,system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",Arial,sans-serif',
    "--nb-head": 'Inter,system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",Arial,sans-serif',
    **_LIGHT_SYNTAX,
}

_DARK = {
    **_WARM,
    "--nb-page": "#f4f5f7",
    "--nb-mute": "#5f6672",
    "--nb-edge": "#dee1e7",
    "--nb-box": "#1e1e1e",
    "--nb-code": "#d4d4d4",
    "--nb-accent": "#3794ff",
    "--nb-out": "#b83a0a",
    "--nb-cell-border": "1px solid #111111",
    "--nb-md-border": "1px solid #dee1e7",
    "--nb-out-line": "1px solid #dee1e7",
    "--nb-h2-rule": "0",
    "--nb-shadow": "none",
    "--nb-c-comment": "#7ca668",
    "--nb-c-keyword": "#569cd6",
    "--nb-c-string": "#ce9178",
    "--nb-c-number": "#b5cea8",
    "--nb-c-title": "#dcdcaa",
    "--nb-c-builtin": "#4ec9b0",
}

_PAPER = {
    **_WARM,
    "--nb-page": "#fefefe",
    "--nb-outbg": "#fefefe",
    "--nb-mute": "#6b6560",
    "--nb-box": "#f9f8f7",
    "--nb-accent": "#1a68ad",
    "--nb-cell-border": "0",
    "--nb-md-border": "0",
    "--nb-md-bg": "transparent",
    "--nb-md-pad": "0",
    "--nb-cell-bg": "transparent",
    "--nb-radius": "0",
    "--nb-shadow": "none",
    "--nb-out-line": "1px dashed #d9d4ce",
    "--nb-gap": "1.7em",
    "--nb-text": 'Georgia,"Times New Roman",serif',
    "--nb-head": 'system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif',
}

# The theme, as light as it prints. A dark code cell prints on paper, so it takes these.
_PRINT = {
    "--nb-box": "#f0ede8",
    "--nb-code": "#1a1a1a",
    "--nb-accent": "#1a68ad",
    "--nb-cell-border": "1px solid #c9ccd2",
    **_LIGHT_SYNTAX,
}

THEMES: dict[str, dict[str, Any]] = {
    "warm": {
        "name": "Warm",
        "note": "White cards on a warm page. The default.",
        "vars": _WARM,
    },
    "dark": {
        "name": "Dark code",
        "note": "Dark code cells, light text.",
        "vars": _DARK,
        "print": _PRINT,
    },
    "paper": {
        "name": "Paper",
        "note": "No boxes. Serif text, like a printed page.",
        "vars": _PAPER,
    },
}

MONO_FONTS = {
    "default": ("JetBrains Mono", None),
    "system": (
        "System",
        ('ui-monospace,"SF Mono","Cascadia Mono","DejaVu Sans Mono",Menlo,Consolas,monospace'),
    ),
    "courier": ("Courier", '"Courier New",Courier,"Liberation Mono",monospace'),
}

TEXT_FONTS = {
    "theme": ("Theme", None),
    "serif": ("Serif", 'Charter,"Iowan Old Style","Palatino Linotype",Georgia,serif'),
    "sans": (
        "Sans",
        'Inter,system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",Arial,sans-serif',
    ),
    "system": ("System", 'system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",Arial,sans-serif'),
}

SIZES = {"s": ("Small", "0.9"), "m": ("Medium", "1"), "l": ("Large", "1.15"), "xl": ("Huge", "1.3")}

ACCENT = re.compile(r"^#[0-9a-fA-F]{6}$")
_KEYS = {"theme": THEMES, "mono": MONO_FONTS, "text": TEXT_FONTS, "size": SIZES}


def clean_look(raw: object) -> dict[str, str]:
    """The valid part of a look: only known keys with known values, and a ``#rrggbb`` accent."""
    if not isinstance(raw, dict):
        return {}
    found: dict[str, Any] = dict(raw)  # pyright: ignore[reportUnknownArgumentType]
    look = {
        key: value
        for key, known in _KEYS.items()
        if isinstance(value := found.get(key), str) and value in known
    }
    accent = found.get("accent")
    if isinstance(accent, str) and ACCENT.match(accent):
        look["accent"] = accent.lower()
    return look


def _block(selector: str, values: dict[str, str]) -> str:
    return selector + "{" + ";".join(f"{k}:{v}" for k, v in values.items()) + "}\n"


def look_css() -> str:
    """The CSS that holds every theme, and the font and size choices, keyed by ``data-nb-*``."""
    css = _block("html", {**THEMES[DEFAULT_THEME]["vars"], "--nb-zoom": "1"})
    for key, theme in THEMES.items():
        css += _block(f"html[data-nb-theme={key}]", theme["vars"])
    css += _block("html", {"--nb-mono": "var(--mono)"})
    for key, (_name, stack) in MONO_FONTS.items():
        if stack:
            css += _block(f"html[data-nb-mono={key}]", {"--nb-mono": stack})
    for key, (_name, stack) in TEXT_FONTS.items():
        if stack:
            css += _block(f"html[data-nb-text={key}]", {"--nb-text": stack, "--nb-head": stack})
    for key, (_name, zoom) in SIZES.items():
        css += _block(f"html[data-nb-size={key}]", {"--nb-zoom": zoom})
    css += "@media print{\n"
    for key, theme in THEMES.items():
        if "print" in theme:
            css += _block(f"html[data-nb-theme={key}]", theme["print"])
    return css + "}\n"


def looks_for_board() -> dict[str, Any]:
    """What the Settings panel of the board draws: the themes with their variables, and choices."""
    return {
        "default": DEFAULT_THEME,
        "themes": [
            {"key": k, "name": t["name"], "note": t["note"], "vars": t["vars"]}
            for k, t in THEMES.items()
        ],
        "mono": [{"key": k, "name": n} for k, (n, _s) in MONO_FONTS.items()],
        "text": [{"key": k, "name": n} for k, (n, _s) in TEXT_FONTS.items()],
        "sizes": [{"key": k, "name": n} for k, (n, _z) in SIZES.items()],
    }


LINEAR_UNTIL = 0.03928  # where the WCAG curve turns from a line to a power


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= LINEAR_UNTIL else ((c + 0.055) / 1.055) ** 2.4


def contrast(a: str, b: str) -> float:
    """The WCAG contrast ratio of two ``#rrggbb`` colours, from 1 to 21."""
    lights: list[float] = []
    for colour in (a, b):
        r, g, bl = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
        lights.append(0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(bl))
    high, low = max(lights), min(lights)
    return (high + 0.05) / (low + 0.05)
