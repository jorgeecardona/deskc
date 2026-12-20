"""One-line hints for a markdown document that is probably not what its author meant (DK-21).

A hint appears only when something looks wrong, and it says the fix. A document that is fine
gets none. Code blocks of a real language (``python``, ``toml``, ...) never get a hint.
"""

from __future__ import annotations

import re

from markdown_it.token import Token

from deskc.render import BLOCK_NAMES, markdown_tokens

ALERTS = ("NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION")

# Names of code blocks that are real languages and sit near a block name ("ask" and "sh").
# A name that is not here and is 1 or 2 letters from a block name is read as a typo of it.
REAL_LANGUAGES = frozenset(
    [
        "text",
        "txt",
        "plain",
        "python",
        "py",
        "toml",
        "yaml",
        "yml",
        "json",
        "bash",
        "sh",
        "zsh",
        "shell",
        "console",
        "js",
        "javascript",
        "ts",
        "typescript",
        "tsx",
        "jsx",
        "html",
        "css",
        "sql",
        "diff",
        "md",
        "markdown",
        "c",
        "cpp",
        "go",
        "rs",
        "rust",
        "java",
        "ruby",
        "rb",
        "xml",
        "ini",
        "csv",
        "tex",
        "latex",
        "math",
        "dockerfile",
        "make",
        "makefile",
        "lua",
        "php",
        "perl",
        "r",
        "kotlin",
        "swift",
        "scala",
        "haskell",
        "hs",
        "elm",
    ]
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*(\S*)")
ALERT = re.compile(r"^ {0,3}>\s*\[!(\w+)\]")
SHORT_NAME = 3  # a block name this short only counts a typo of one letter
SHOWN = 30  # characters of a formula to show in a hint


COLON_HINT = "deskc has no ::: blocks. Use > [!NOTE]."


def distance(a: str, b: str) -> int:
    """The number of letters to insert, delete or change to turn ``a`` into ``b``."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def near_block(name: str) -> str | None:
    """The block name that ``name`` is a typo of, or None. Real languages are never typos."""
    if name in BLOCK_NAMES or name.lower() in REAL_LANGUAGES:
        return None
    for block in BLOCK_NAMES:
        if distance(name, block) <= (1 if len(block) <= SHORT_NAME else 2):
            return block
    return None


def hints(markdown: str) -> list[str]:
    """The hints for ``markdown``: one line each, with the fix. Empty when nothing looks wrong."""
    found: list[str] = []
    fence = ""
    for line in markdown.split("\n"):
        opener = FENCE.match(line)
        if fence:
            if opener and opener[1].startswith(fence) and not opener[2]:
                fence = ""
            continue
        if opener:
            fence = opener[1]
            if block := near_block(opener[2]):
                found.append(
                    f'The code block "{opener[2]}" is shown as plain code. '
                    f"Write ```{block} to draw it."
                )
        elif line.startswith(":::"):
            if COLON_HINT not in found:
                found.append(COLON_HINT)
        elif (alert := ALERT.match(line)) and alert[1].upper() not in ALERTS:
            found.append(
                f'"[!{alert[1]}]" is not an alert. Use [!NOTE], [!TIP], [!IMPORTANT], '
                "[!WARNING] or [!CAUTION]."
            )
    found.extend(_money(markdown))
    return found


def _money(markdown: str) -> list[str]:
    """Hints for text between two ``$`` that starts with a digit and holds words: it is money."""
    found: list[str] = []
    for token in _inline_math(markdown_tokens(markdown)):
        text = token.content
        if text[:1].isdigit() and re.search(r"\s", text) and "\\" not in text:
            shown = text if len(text) <= SHOWN else text[:SHOWN] + "..."
            found.append(f'"${shown}$" was read as math. Write money as \\$5.')
    return found


def _inline_math(tokens: list[Token]) -> list[Token]:
    found: list[Token] = []
    for token in tokens:
        if token.type.startswith("math_inline"):
            found.append(token)
        found.extend(_inline_math(token.children or []))
    return found
