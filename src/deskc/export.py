"""Save a document as a PDF file, with the Chrome or Chromium that is already on the computer.

The browser opens the page that prints (the same one as the Print button), waits until it is
drawn, and writes the file. Nothing is sent anywhere and nothing is installed: no browser, no
export, and ``ExportError`` says so.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from deskc.wrapper import TOKEN, hub_token

if TYPE_CHECKING:
    from collections.abc import Mapping

    from deskc.store import Project

__all__ = [
    "PAPERS",
    "ExportError",
    "export_path",
    "export_slug",
    "find_browser",
    "page_url",
    "pdf_command",
    "to_pdf",
]

PAPERS = ("a4", "letter")
TIME_LIMIT = 60.0  # seconds for the browser to open the page, draw it and write the file
DRAW_BUDGET_MS = 20_000  # virtual time the page may use to draw diagrams, formulas and tables
BROWSER_NAMES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
    "microsoft-edge",
    "microsoft-edge-stable",
)
BROWSER_FILES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
)
_ONE_AT_A_TIME = threading.Lock()  # two browsers at once would only make both slow


class ExportError(Exception):
    """The PDF could not be made. The text says why, in words for the person."""


def find_browser(env: Mapping[str, str] | None = None) -> Path | None:
    """The browser to use: ``DESKC_BROWSER`` if it is set, else the first Chrome-like one found."""
    env = os.environ if env is None else env
    chosen = env.get("DESKC_BROWSER")
    if chosen:
        found = shutil.which(chosen)
        return Path(found) if found else None
    for name in BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    return next((Path(f) for f in BROWSER_FILES if Path(f).is_file()), None)


def page_url(
    base: str,
    slug: str,
    *,
    paper: str = "a4",
    style: str | None = None,
    look: dict[str, str] | None = None,
) -> str:
    """The address of the page that prints, for the browser. ``base`` is the board's address."""
    if paper not in PAPERS:
        msg = f"paper must be one of {', '.join(PAPERS)}"
        raise ExportError(msg)
    query = f"print=1&export=1&paper={paper}" + (f"&style={style}" if style else "")
    if look:  # a notebook in the look the person chose; the page checks it again
        query += "&nb=" + quote(json.dumps(look, separators=(",", ":")))
    query += f"&{TOKEN}={hub_token(f'/docs/{slug}.html')}"  # the page itself, not the wrapper
    return f"{base.rstrip('/')}/docs/{slug}.html?{query}"


def pdf_command(browser: Path, url: str, out: Path, profile: Path) -> list[str]:
    """The command line that makes ``out`` from ``url``, with a profile folder of its own."""
    command = [
        str(browser),
        "--headless",
        "--disable-gpu",
        "--disable-extensions",
        "--no-first-run",
        "--no-default-browser-check",
        "--hide-scrollbars",
        "--no-pdf-header-footer",
        "--run-all-compositor-stages-before-draw",
        f"--virtual-time-budget={DRAW_BUDGET_MS}",
        f"--user-data-dir={profile}",
        f"--print-to-pdf={out}",
    ]
    if hasattr(os, "geteuid") and os.geteuid() == 0:  # a container: Chrome refuses to run as root
        command.append("--no-sandbox")
    return [*command, url]


def to_pdf(url: str, *, browser: Path | None = None, limit: float = TIME_LIMIT) -> bytes:
    """Make the PDF of the page at ``url`` and return its bytes. Raises ``ExportError``."""
    browser = browser or find_browser()
    if browser is None:
        msg = (
            "no Chrome, Chromium or Edge found. Install one, or set DESKC_BROWSER to its "
            "command. Until then, the Print button saves a PDF from your own browser."
        )
        raise ExportError(msg)
    with _ONE_AT_A_TIME, tempfile.TemporaryDirectory(prefix="deskc-pdf-") as work:
        out = Path(work) / "page.pdf"
        command = pdf_command(browser, url, out, Path(work) / "profile")
        process = subprocess.Popen(  # noqa: S603 (the browser is the person's own)
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            _, error = process.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            _kill(process)
            msg = f"the browser did not finish in {limit:g} seconds"
            raise ExportError(msg) from None
        finally:
            _kill(process)
        data = out.read_bytes() if out.is_file() else b""
    if not data.startswith(b"%PDF"):
        tail = error.decode(errors="replace").strip().splitlines()[-1:] if error else []
        msg = f"the browser made no PDF{': ' + tail[0] if tail else ''}"
        raise ExportError(msg)
    return data


def _kill(process: subprocess.Popen[bytes]) -> None:
    """Stop the browser and the helpers it started, if any are left."""
    if process.poll() is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    process.wait()


def export_slug(project: Project, name: str) -> str:
    """The slug of the document ``name`` points to: a slug, or the path of its file."""
    docs = project.load_documents()
    if any(d.slug == name for d in docs):
        return name
    wanted = Path(name).resolve()
    for doc in docs:
        if project.doc_path(doc.slug).resolve() == wanted:
            return doc.slug
    msg = f"no document {name!r} in {project.name}"
    raise ExportError(msg)


def export_path(slug: str, out: str | None) -> Path:
    """Where the CLI writes: ``out``, else ``<slug>.pdf`` here. A folder gets ``<slug>.pdf``."""
    if out is None:
        return Path(f"{slug}.pdf")
    path = Path(out)
    return path / f"{slug}.pdf" if path.is_dir() else path
