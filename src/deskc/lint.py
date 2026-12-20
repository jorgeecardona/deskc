"""Lint rules for markdown documents (DK-16): a fixed list of named rules, set in ``deskc.toml``.

```toml
[lint]
no-todo = "error"        # "error", "warn" or "off"
heading-levels = "warn"
```

A rule that is not in the table does not run. With no ``[lint]`` table nothing runs. A rule reads
the prose of the document: fenced code blocks, indented code blocks and inline code are never
checked. No rule runs
code from the repository.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

CONFIG_FILE = "deskc.toml"
LEVELS = ("error", "warn", "off")
SHOWN = 60  # characters of the offending line to show
MOST = 10  # violations shown for one rule; the rest are counted

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE_CODE = re.compile(r"(`+)(.+?)\1")
INDENTED = re.compile(r"^(?: {4}|\t)")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s")
HEADING = re.compile(r"^ {0,3}(#{1,6})\s+\S")
TODO = re.compile(r"\b(?:TODO|FIXME|XXX)\b")
EM_DASH = "\u2014"


@dataclass(frozen=True)
class Line:
    """One line of prose: its number from 1, its text with inline code blanked, and the raw text."""

    number: int
    prose: str
    raw: str


@dataclass(frozen=True)
class Violation:
    """One broken rule: where, the line, and the one-line fix."""

    rule: str
    line: int
    text: str
    fix: str
    level: str = "error"


Rule = Callable[[list[Line]], list[Violation]]


def prose_lines(markdown: str) -> list[Line]:
    """The lines of ``markdown`` outside code blocks, with inline code blanked.

    Fenced blocks and indented blocks (4 spaces or a tab after a blank line) are skipped. An
    indented line inside a list item continues the item: it is prose, not code.
    """
    found: list[Line] = []
    fence = ""
    after_blank = True
    in_code = False
    in_list = False
    for number, raw in enumerate(markdown.split("\n"), 1):
        opener = FENCE.match(raw)
        if fence:
            if opener and opener[1][0] == fence[0] and len(opener[1]) >= len(fence):
                fence = ""
            continue
        if not raw.strip():
            after_blank = True
            continue
        indented = bool(INDENTED.match(raw))
        if indented and (in_code or (after_blank and not in_list)):
            in_code = True
            after_blank = False
            continue
        in_code = False
        after_blank = False
        if opener:
            fence = opener[1]
            continue
        if LIST_ITEM.match(raw):
            in_list = True
        elif not indented:
            in_list = False
        prose = INLINE_CODE.sub(lambda m: " " * len(m[0]), raw)
        found.append(Line(number, prose, raw))
    return found


def _shown(raw: str) -> str:
    text = raw.strip()
    return text if len(text) <= SHOWN else text[: SHOWN - 3] + "..."


def no_todo(lines: list[Line]) -> list[Violation]:
    """A TODO, FIXME or XXX left in prose."""
    return [
        Violation("no-todo", n.number, _shown(n.raw), "Do the work or remove the word.")
        for n in lines
        if TODO.search(n.prose)
    ]


def no_em_dash(lines: list[Line]) -> list[Violation]:
    """A U+2014 character in prose."""
    return [
        Violation(
            "no-em-dash",
            n.number,
            _shown(n.raw),
            "Use a period, a colon, a comma or parentheses.",
        )
        for n in lines
        if EM_DASH in n.prose
    ]


def heading_levels(lines: list[Line]) -> list[Violation]:
    """Not exactly one ``#`` title line, or a heading that skips a level."""
    found: list[Violation] = []
    titles = 0
    previous: int | None = None
    for n in lines:
        head = HEADING.match(n.prose)
        if not head:
            continue
        level = len(head[1])
        if level == 1:
            titles += 1
            if titles > 1:
                found.append(
                    Violation(
                        "heading-levels",
                        n.number,
                        _shown(n.raw),
                        "A document has one # title. Use ## for a section.",
                    )
                )
        elif previous is not None and level > previous + 1:
            want = "#" * (previous + 1)
            found.append(
                Violation(
                    "heading-levels",
                    n.number,
                    _shown(n.raw),
                    f"A heading skips a level. Use {want} here, or add a {want} heading first.",
                )
            )
        previous = level
    if titles == 0:
        first = lines[0] if lines else Line(1, "", "")
        found.insert(
            0,
            Violation(
                "heading-levels",
                first.number,
                _shown(first.raw),
                "Start the document with one '# Title' line.",
            ),
        )
    return found


RULES: dict[str, Rule] = {
    "no-todo": no_todo,
    "heading-levels": heading_levels,
    "no-em-dash": no_em_dash,
}


def parse_levels(raw: object) -> dict[str, str]:
    """The level of each rule from the ``[lint]`` table. Raise ``ValueError`` on a mistake."""
    if not isinstance(raw, dict):
        raise ValueError("lint must be a table: write [lint]")  # noqa: TRY004 (all config errors are ValueError)
    levels: dict[str, str] = {}
    for name, level in cast("dict[str, Any]", raw).items():
        if name not in RULES:
            raise ValueError(f"lint: {name!r} is not a rule. Rules: {', '.join(RULES)}")
        if level not in LEVELS:
            raise ValueError(f"lint: {name} is {level!r}. Use {', '.join(LEVELS)}")
        levels[name] = level
    return levels


def load_levels(root: Path) -> dict[str, str]:
    """The rules that are on in ``root/deskc.toml``, with their level. Empty when none are.

    Raises ``ValueError`` when the file cannot be read or its ``[lint]`` table is wrong.
    """
    path = root / CONFIG_FILE
    if not path.is_file():
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read {CONFIG_FILE}: {exc}") from exc
    if "lint" not in raw:
        return {}
    return {n: lv for n, lv in parse_levels(raw["lint"]).items() if lv != "off"}


def check(markdown: str, levels: dict[str, str]) -> list[Violation]:
    """The violations of the rules in ``levels``, in the order of the document."""
    lines = prose_lines(markdown)
    found: list[Violation] = []
    for name, level in levels.items():
        if level == "off" or name not in RULES:
            continue
        found.extend(Violation(v.rule, v.line, v.text, v.fix, level) for v in RULES[name](lines))
    return sorted(found, key=lambda v: (v.line, v.rule))


def report(violations: list[Violation], *, written: bool = True) -> str:
    """The violations as result lines, each starting with a newline. Empty when there are none.

    At most ``MOST`` lines for one rule. When any violation is an error, a last line says the
    document was written but has errors to fix. With ``written`` false (a file edited on disk),
    the last line says the file has errors and to run ``lint_file`` again.
    """
    out: list[str] = []
    shown: dict[str, int] = {}
    hidden: dict[str, int] = {}
    for v in violations:
        shown[v.rule] = shown.get(v.rule, 0) + 1
        if shown[v.rule] > MOST:
            hidden[v.rule] = hidden.get(v.rule, 0) + 1
            continue
        mark = " (warn)" if v.level == "warn" else ""
        out.append(f'Lint {v.rule}{mark}, line {v.line}: "{v.text}". {v.fix}')
    out.extend(f"Lint {rule}: {n} more not shown." for rule, n in hidden.items())
    errors = sum(v.level == "error" for v in violations)
    if errors:
        out.append(
            f"The document was written, but it has {errors} lint error(s). "
            "Fix them and write it again."
            if written
            else f"The file has {errors} lint error(s). Fix them and run lint_file again."
        )
    return "".join(f"\n{line}" for line in out)


def lint_text(markdown: str, root: Path, *, written: bool = True) -> str:
    """The lint lines for ``markdown`` under the ``deskc.toml`` of ``root``.

    "" when no rule is on or nothing is wrong. A mistake in ``[lint]`` is one line that says so.
    """
    try:
        levels = load_levels(root)
    except ValueError as exc:
        return f"\nLint did not run. {exc}"
    return report(check(markdown, levels), written=written) if levels else ""
