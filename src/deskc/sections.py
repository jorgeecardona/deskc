"""One part of a document: the text under a heading, or one slide."""

from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass

from deskc.render import markdown_headings
from deskc.slides import SECTION, split_slides

HTML_HEADING = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class Heading:
    """A heading in a source. ``start`` is where its text begins, a line or a character."""

    level: int
    title: str
    start: int


def anchor(title: str) -> str:
    """The name GitHub gives a heading in a link."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", title.strip().lower()))


def part_of(body: str, name: str, *, as_html: bool, slides: bool) -> str:
    """The part of a document that ``name`` asks for.

    ``name`` is a heading, as written or as in a link to it. For slides it can be a slide
    number, from 1. A heading's part ends before the next heading of its level or higher.

    Raises:
        ValueError: there is no such part. The message names the parts there are.
    """
    if slides and name.isdigit():
        return _slide(body, int(name), as_html=as_html)
    if as_html:
        found = [
            Heading(int(m[1]), html.unescape(re.sub(r"<[^>]+>", "", m[2])).strip(), m.start())
            for m in HTML_HEADING.finditer(body)
        ]
    else:
        found = [Heading(level, title, line) for level, title, line in markdown_headings(body)]
    seen: Counter[str] = Counter()
    for index, heading in enumerate(found):
        link = anchor(heading.title)
        names = {f"{link}-{seen[link]}" if seen[link] else link}
        seen[link] += 1
        if name.lstrip("#") in names or anchor(name.lstrip("# ")) in names:
            end = next((h.start for h in found[index + 1 :] if h.level <= heading.level), None)
            if as_html:
                return body[heading.start : end].rstrip()
            return "\n".join(body.splitlines()[heading.start : end]).rstrip()
    titles = "; ".join(h.title for h in found) or "none"
    raise ValueError(f"no heading {name!r}. The headings: {titles}")


def _slide(body: str, number: int, *, as_html: bool) -> str:
    if as_html:
        starts = [m.start() for m in SECTION.finditer(body)]
        parts = [body[a:b].rstrip() for a, b in zip(starts, [*starts[1:], None], strict=False)]
    else:
        parts = split_slides(body)
    if not 1 <= number <= len(parts):
        raise ValueError(f"no slide {number}. The document has {len(parts)}")
    return parts[number - 1]
