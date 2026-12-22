"""The text of the ``help`` tool: sections of ``README.md``, found by their heading.

The README is the only copy of the docs. A topic is a heading of the README and everything
under it, down to the next heading of the same level or a higher one. A change to the README
changes the tool, so the two cannot drift.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from deskc.render import BLOCK_NAMES

# The topic names an agent can ask for, and the README heading of each. A test checks that every
# heading is in the README, so renaming one there fails the build instead of the tool.
TOPICS: dict[str, str] = {
    "documents": "Documents",
    "history": "Document history",
    "math": "Math",
    "react": "React",
    "tables": "Tables",
    "charts": "Charts",
    "questions": "Questions",
    "labeling": "Label data",
    "slides": "Slides",
    "pdf": "Save a document as a PDF file",
    "options": "Compare options",
    "feedback": "Feedback",
    "spaces": "Files of the repository",
    "prodc": "Needs of prodc",
    "lint": "Lint rules",
    "screenshots": "Screenshots",
    "real-pages": "Real pages",
    "catalog": "Component catalog",
    "key": "Set the Anthropic key file",
    "env": "Where deskc keeps keys and tokens",
    "model": "Set the model a tool uses",
    "tools": "Agent tools",
    "hub": "The hub",
    "limits": "Limits",
}

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{2,6}) +(.+?) *#*$")
MAX_SUMMARY = 110  # characters of the one-line summary of a topic


@dataclass(frozen=True)
class Section:
    """One heading of the README, with its level and the text under it."""

    title: str
    level: int
    text: str


def readme_text() -> str:
    """The text of ``README.md``: the copy inside the package, else the one of the repository."""
    packaged = resources.files("deskc").joinpath("README.md")
    if packaged.is_file():
        return packaged.read_text(encoding="utf-8")
    return (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")


def sections(readme: str) -> list[Section]:
    """Every heading of level 2 and below in ``readme``, with its text down to the next one.

    A line that starts with ``#`` inside a code block is not a heading. A section includes the
    sections below it, so ``Documents`` holds ``React`` and ``Tables`` too.
    """
    heads: list[tuple[int, str, int]] = []  # level, title, index of the line
    lines = readme.splitlines()
    fence = ""
    for n, line in enumerate(lines):
        opener = FENCE.match(line)
        if opener:
            mark = opener.group(1)
            if not fence:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = ""
        elif not fence and (head := HEADING.match(line)):
            heads.append((len(head.group(1)), head.group(2), n))
    found: list[Section] = []
    for at, (level, title, start) in enumerate(heads):
        end = next((h[2] for h in heads[at + 1 :] if h[0] <= level), len(lines))
        found.append(Section(title, level, "\n".join(lines[start + 1 : end]).strip()))
    return found


def topic_text(topic: str, readme: str | None = None) -> str:
    """The text of ``topic``. Raise ``ValueError``, listing the topics, if there is none."""
    heading = TOPICS.get(topic.strip().lower())
    found = {s.title: s for s in sections(readme if readme is not None else readme_text())}
    if heading is None or heading not in found:
        raise ValueError(f"unknown topic {topic!r}. Topics: {', '.join(TOPICS)}")
    text = f"# {heading}\n\n{found[heading].text}"
    if heading == TOPICS["documents"]:
        names = ", ".join(f"`{name}`" for name in BLOCK_NAMES)
        text += f"\n\nBlocks that deskc draws (the name of a code block): {names}. Other names are code."
    return text


def summary(text: str) -> str:
    """The first sentence of a section, as plain text, cut to one short line."""
    paragraphs = (p.strip() for p in re.split(r"\n\s*\n", text))
    chosen = next((p for p in paragraphs if p and p[0] not in "`|"), "")
    flat = " ".join(re.sub(r"[`*]", "", chosen.removeprefix("- ")).split())
    first = re.split(r"(?<=\.)\s", flat, maxsplit=1)[0]
    return first if len(first) <= MAX_SUMMARY else first[: MAX_SUMMARY - 1].rstrip() + "…"


def topic_list(readme: str | None = None) -> str:
    """One line per topic: its name and a summary."""
    found = {s.title: s for s in sections(readme if readme is not None else readme_text())}
    rows = [
        f"{name}: {summary(found[heading].text)}"
        for name, heading in TOPICS.items()
        if heading in found
    ]
    return "Topics (call help with one of these names for its text):\n" + "\n".join(rows)
