"""The data layer: the design options and documents of one project, as files.

Both the board server (``server.py``) and the MCP server (``mcp_server.py``) use this module.
Files are the source of truth. Every write goes through a ``Project`` method, which checks the
input.

- Design: ``product/designs/<slug>.yaml`` plus one HTML file per option.
- Document: ``product/docs/<slug>.md``, markdown with an optional front matter (``title``, ``x``, ``y``).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import markdown
import yaml

MIN_WIDTH = 320
MAX_WIDTH = 2560
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n?", re.DOTALL)


@dataclass(frozen=True)
class Option:
    id: str
    file: str
    note: str
    state: str
    serves: tuple[str, ...]
    x: int | None = None
    y: int | None = None
    width: int | None = None  # design width in CSS pixels; None shows the page at the card width


@dataclass(frozen=True)
class Design:
    slug: str
    view: str
    title: str
    chosen: str | None
    options: tuple[Option, ...]


@dataclass(frozen=True)
class Document:
    slug: str
    title: str
    x: int | None = None
    y: int | None = None


def check_name(kind: str, value: str) -> str:
    """Return ``value`` if it is a safe file name part. Raise ``ValueError`` if not."""
    if not NAME.match(value):
        raise ValueError(f"{kind} must be lowercase letters, digits and dashes: {value!r}")
    return value


def write_atomic(path: Path, text: str) -> None:
    """Write a file in one step, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Return the front matter (as a dict) and the body of a document."""
    m = FRONT_MATTER.match(text)
    if not m:
        return {}, text
    return yaml.safe_load(m.group(1)) or {}, text[m.end() :]


def join_front_matter(meta: dict[str, Any], body: str) -> str:
    if not meta:
        return body
    return f"---\n{yaml.safe_dump(meta, sort_keys=False).strip()}\n---\n{body}"


def load_design(path: Path) -> Design:
    """Read one design YAML file into a ``Design``."""
    raw = yaml.safe_load(path.read_text())
    options = tuple(
        Option(
            id=o["id"],
            file=o["file"],
            note=o.get("note", ""),
            state="chosen" if raw.get("chosen") == o["id"] else o.get("state", "proposed"),
            serves=tuple(o.get("serves", ())),
            x=o.get("x"),
            y=o.get("y"),
            width=o.get("width"),
        )
        for o in raw["options"]
    )
    return Design(path.stem, raw["view"], raw.get("title", path.stem), raw.get("chosen"), options)


def load_document(path: Path) -> Document:
    meta, body = split_front_matter(path.read_text())
    first = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), path.stem)
    return Document(path.stem, meta.get("title", first), meta.get("x"), meta.get("y"))


PAGE = """<!doctype html><meta charset="utf-8"><style>
body{{font:15px/1.55 Georgia,serif;color:#1d2433;margin:0;padding:24px 28px;background:#fff}}
h1,h2,h3{{font-family:system-ui;line-height:1.2}} h1{{font-size:24px}} h2{{font-size:18px}}
code{{background:#f0f2f6;padding:1px 4px;border-radius:4px}} pre{{background:#f0f2f6;padding:10px;overflow:auto}}
table{{border-collapse:collapse}} td,th{{border:1px solid #d5d9e2;padding:4px 8px}}
blockquote{{margin:0;padding-left:12px;border-left:3px solid #d5d9e2;color:#5b6477}}
</style>{body}"""


@dataclass(frozen=True)
class Project:
    """One project folder: its name on the hub and its ``product/`` files."""

    name: str
    root: Path

    @property
    def designs(self) -> Path:
        return self.root / "product" / "designs"

    @property
    def docs(self) -> Path:
        return self.root / "product" / "docs"

    def design_path(self, slug: str) -> Path:
        return self.designs / f"{check_name('design', slug)}.yaml"

    def load_designs(self) -> list[Design]:
        return [load_design(p) for p in sorted(self.designs.glob("*.yaml"))]

    def _save_design(self, slug: str, raw: dict[str, Any]) -> None:
        write_atomic(self.design_path(slug), yaml.safe_dump(raw, sort_keys=False))

    def choose(self, slug: str, option_id: str) -> None:
        """Record the person's choice: ``chosen`` and the state of every option."""
        raw = yaml.safe_load(self.design_path(slug).read_text())
        if option_id not in [o["id"] for o in raw["options"]]:
            raise KeyError(option_id)
        raw["chosen"] = option_id
        for o in raw["options"]:
            o["state"] = "chosen" if o["id"] == option_id else "rejected"
        self._save_design(slug, raw)

    def move_option(self, slug: str, option_id: str, x: int, y: int) -> None:
        """Write the canvas position of one option."""
        raw = yaml.safe_load(self.design_path(slug).read_text())
        for o in raw["options"]:
            if o["id"] == option_id:
                o["x"], o["y"] = x, y
                self._save_design(slug, raw)
                return
        raise KeyError(option_id)

    def propose_option(  # noqa: PLR0913, PLR0917 (mirrors the tool's arguments)
        self,
        slug: str,
        option_id: str,
        page: str,
        note: str,
        serves: tuple[str, ...] = (),
        view: str | None = None,
        title: str | None = None,
        width: int | None = None,
    ) -> None:
        """Add or replace one option of a design: write its HTML page and its YAML entry.

        ``view`` and ``title`` are required when the design does not exist yet. The state of an
        option is ``proposed`` here: only a person chooses. ``width`` is the design width in CSS
        pixels (320 to 2560). Replacing an option without ``width`` keeps the stored one.
        """
        check_name("option id", option_id)
        if "<" not in page:
            raise ValueError("page must be HTML")
        if width is not None and (isinstance(width, bool) or not MIN_WIDTH <= width <= MAX_WIDTH):
            raise ValueError(f"width must be a whole number from {MIN_WIDTH} to {MAX_WIDTH}")
        path = self.design_path(slug)
        raw: dict[str, Any]
        if path.exists():
            raw = yaml.safe_load(path.read_text())
        elif view:
            raw = {"view": view, "title": title or slug, "chosen": None, "options": []}
        else:
            raise ValueError(f"design {slug!r} does not exist: pass view (and title) to create it")
        file = f"{slug}/{option_id}.html"
        write_atomic(self.designs / file, page)
        entry: dict[str, Any] = {
            "id": option_id,
            "file": file,
            "note": note,
            "state": "proposed",
            "serves": list(serves),
        }
        if width is not None:
            entry["width"] = width
        for i, o in enumerate(raw["options"]):
            if o["id"] == option_id:
                kept = ("x", "y") if width is not None else ("x", "y", "width")
                entry.update({k: o[k] for k in kept if k in o})
                entry["state"] = o.get("state", "proposed")
                raw["options"][i] = entry
                break
        else:
            raw["options"].append(entry)
        self._save_design(slug, raw)

    def design_css_path(self, slug: str) -> Path:
        """The stylesheet that every option of design ``slug`` can link as ``shared.css``."""
        return self.designs / check_name("design", slug) / "shared.css"

    def write_design_css(self, slug: str, css: str) -> None:
        """Create or replace the shared stylesheet of a design.

        Options link it with ``<link rel="stylesheet" href="shared.css">``. The board reloads the
        pages of the design when it changes.
        """
        if not css.strip():
            raise ValueError("css is empty")
        if "</style" in css.lower():
            raise ValueError("css must be plain CSS, without HTML tags")
        write_atomic(self.design_css_path(slug), css)

    def patch_option(self, slug: str, option_id: str, find: str, replace: str) -> None:
        """Replace one piece of an option's HTML without sending the whole page again.

        ``find`` must appear exactly once, so the change cannot land in the wrong place.
        """
        check_name("option id", option_id)
        raw = yaml.safe_load(self.design_path(slug).read_text())
        entry = next((o for o in raw["options"] if o["id"] == option_id), None)
        if entry is None:
            raise KeyError(option_id)
        if not find:
            raise ValueError("find is empty")
        path = self.designs / entry["file"]
        page = path.read_text()
        count = page.count(find)
        if count != 1:
            raise ValueError(
                f"find must match exactly once in option {option_id}, but it matches {count} times"
            )
        write_atomic(path, page.replace(find, replace, 1))

    def doc_path(self, slug: str) -> Path:
        return self.docs / f"{check_name('document', slug)}.md"

    def load_documents(self) -> list[Document]:
        return [load_document(p) for p in sorted(self.docs.glob("*.md"))]

    def read_document(self, slug: str) -> str:
        """Return the markdown body of a document."""
        return split_front_matter(self.doc_path(slug).read_text())[1]

    def write_document(self, slug: str, body: str, title: str | None = None) -> None:
        """Create or replace a document. The position (``x``, ``y``) of an existing one is kept."""
        if not body.strip():
            raise ValueError("document is empty")
        path = self.doc_path(slug)
        meta = split_front_matter(path.read_text())[0] if path.exists() else {}
        if title:
            meta["title"] = title
        write_atomic(path, join_front_matter(meta, body))

    def move_document(self, slug: str, x: int, y: int) -> None:
        """Write the canvas position of a document into its front matter."""
        path = self.doc_path(slug)
        meta, body = split_front_matter(path.read_text())
        meta["x"], meta["y"] = x, y
        write_atomic(path, join_front_matter(meta, body))

    def render_document(self, slug: str) -> str:
        """Return a document as a full HTML page. Raw HTML in the markdown is escaped."""
        text = html.escape(self.read_document(slug), quote=False)
        body = markdown.markdown(text.replace("&gt;", ">"), extensions=["tables", "fenced_code"])
        return PAGE.format(body=body)

    def snapshot(self) -> dict[str, float]:
        """Return the modification time of every file under ``product/designs`` and ``product/docs``."""
        out: dict[str, float] = {}
        for base in (self.designs, self.docs):
            if base.exists():
                for p in base.rglob("*"):
                    if p.is_file() and not p.name.startswith("."):
                        out[f"{base.name}/{p.relative_to(base)}"] = p.stat().st_mtime
        return out
