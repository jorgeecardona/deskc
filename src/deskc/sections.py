"""One part of a document: the text under a heading, or one slide."""

from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass

from deskc.render import markdown_headings
from deskc.slides import SECTION, slide_breaks, split_slides

HTML_HEADING = re.compile(r"<h([1-6])\b([^>]*)>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)
SECTION_END = re.compile(r"</section\s*>", re.IGNORECASE)
HTML_ID = re.compile(r"""(?<![-\w])id\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass(frozen=True)
class Heading:
    """A heading in a source. ``start`` is where its text begins, a line or a character."""

    level: int
    title: str
    start: int
    id: str = ""


def anchor(title: str) -> str:
    """The name GitHub gives a heading in a link."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", title.strip().lower()))


def part_of(body: str, name: str, *, as_html: bool, slides: bool) -> str:
    """The part of a document that ``name`` asks for.

    ``name`` is a heading, as written or as in a link to it. For slides it can be a slide
    number, from 1. A heading's part ends before the next heading of its level or higher, and on
    slides at the end of its slide.

    Raises:
        ValueError: there is no such part. The message names the parts there are.
    """
    found = _html_headings(body) if as_html else _markdown_headings(body, slides=slides)
    if slides and name.isdigit() and name not in [h.title for h in found]:
        return _slide(body, int(name), as_html=as_html)
    index = _find(found, name)
    if index is None:
        titles = "; ".join(h.title for h in found) or "none"
        raise ValueError(f"no heading {name!r}. The headings: {titles}")
    heading = found[index]
    end = next((h.start for h in found[index + 1 :] if h.level <= heading.level), None)
    if as_html:
        if slides and (close := SECTION_END.search(body, heading.start)):
            end = min(close.start(), end if end is not None else len(body))
        return body[heading.start : end].rstrip()
    # Not splitlines(): it also breaks at characters that markdown keeps inside a line.
    lines = body.split("\n")
    if slides:
        after = [n for n in slide_breaks(lines) if n > heading.start]
        end = min([*after[:1], end if end is not None else len(lines)])
    return "\n".join(lines[heading.start : end]).rstrip()


def _html_headings(body: str) -> list[Heading]:
    seen = COMMENT.sub(lambda m: " " * len(m[0]), body)  # same places, no commented headings
    return [
        Heading(
            int(m[1]),
            html.unescape(re.sub(r"<[^>]+>", "", m[3])).strip(),
            m.start(),
            found[1] if (found := HTML_ID.search(m[2])) else "",
        )
        for m in HTML_HEADING.finditer(seen)
    ]


def _markdown_headings(body: str, *, slides: bool) -> list[Heading]:
    if slides:  # a "---" right under text would make that text a heading
        lines = body.split("\n")
        for number in slide_breaks(lines):
            lines[number] = ""
        body = "\n".join(lines)
    return [Heading(level, title, line) for level, title, line in markdown_headings(body)]


def _find(found: list[Heading], name: str) -> int | None:
    """The heading with this id or title, or else the one a link of this name goes to."""
    wanted = name.lstrip("# ").strip()
    for index, heading in enumerate(found):
        if wanted in (heading.id, heading.title) or wanted.lower() == heading.title.lower():
            return index
    seen: Counter[str] = Counter()
    for index, heading in enumerate(found):
        link = anchor(heading.title)
        mine = f"{link}-{seen[link]}" if seen[link] else link
        seen[link] += 1
        if mine in (wanted.lower(), anchor(wanted)):
            return index
    return None


def _slide(body: str, number: int, *, as_html: bool) -> str:
    if as_html:
        starts = [m.start() for m in SECTION.finditer(body)]
        parts = [body[a:b].rstrip() for a, b in zip(starts, [*starts[1:], None], strict=False)]
    else:
        parts = split_slides(body)
    if not 1 <= number <= len(parts):
        raise ValueError(f"no slide {number}. The document has {len(parts)}")
    return parts[number - 1]
