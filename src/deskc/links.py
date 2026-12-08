"""The links of a document that the board cannot follow."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import unquote

from deskc.sections import anchor

# The same two shapes that the page's click handler opens as another document.
DOCUMENT = re.compile(r"^(?:\./)?([a-z0-9][a-z0-9-]*)\.(?:md|html)(?:#(.*))?$")
ON_BOARD = re.compile(r"^#doc/([a-z0-9-]+)$")
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
MAX_NAMED = 10


class _Page(HTMLParser):
    """The links of a page, and the names a link can point at in it."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.links: list[str] = []
        self.ids: set[str] = set()
        self.titles: list[str] = []
        self.scripted = False
        self._title: list[str] | None = None
        self.feed(page)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value for name, value in attrs if value is not None}
        named = values.get("id") or (values.get("name") if tag == "a" else None)
        if named:
            self.ids.add(named)
        if tag == "a" and "href" in values:
            self.links.append(values["href"])
        if tag in HEADINGS:
            self._title = []
        drawn = tag == "pre" and "react" in values.get("class", "").split()
        self.scripted = self.scripted or tag == "script" or drawn

    def handle_endtag(self, tag: str) -> None:
        if tag in HEADINGS and self._title is not None:
            self.titles.append("".join(self._title))
            self._title = None

    def handle_data(self, data: str) -> None:
        if self._title is not None:
            self._title.append(data)

    def has(self, part: str) -> bool:
        """Whether a link to ``part`` finds something. True when a script may add it."""
        part = unquote(part)
        if not part or part in self.ids or self.scripted:
            return True
        seen: Counter[str] = Counter()
        for title in self.titles:
            link = anchor(title)
            if part.lower() == (f"{link}-{seen[link]}" if seen[link] else link):
                return True
            seen[link] += 1
        return False


def broken_links(page: str, other: Callable[[str], str | None]) -> list[str]:
    """The links in ``page`` to a document or a part of one that is not there.

    ``other`` gives the page of another document, or None when there is none. Outside addresses
    are not checked.
    """
    here = _Page(page)
    broken: list[str] = []
    for link in dict.fromkeys(here.links):
        found = DOCUMENT.match(link) or ON_BOARD.match(link)
        if found:
            target = other(found[1])
            part = found[2] if found.re is DOCUMENT else None
            if target is None or (part and not _Page(target).has(part)):
                broken.append(link)
        elif link.startswith("#") and not here.has(link[1:]):
            broken.append(link)
    return broken[:MAX_NAMED]
