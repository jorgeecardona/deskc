"""A LaTeX file of the repository as a page: compiled to a PDF and shown with pdf.js.

TeX is a program, and the file comes from a repository that may not be yours. So:

- Nothing is compiled until the person presses Compile once for the repository. The answer is kept
  in the user's own state folder, never in the repository.
- The compile runs on a copy of the folder (plain files of known kinds, no symlinks), in a folder
  of its own, with shell escape off, ``openin_any=p`` and ``openout_any=p``, a clean environment,
  and limits on time, memory and output. On Linux, ``bwrap`` (when it works) also hides the home
  folder and the network.
- ``lualatex`` is not run: Lua code can read files that TeX itself may not.

The page never compiles by itself. It asks for the state, and a person's Compile starts a job.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import cast

from deskc import hub
from deskc.pdf import PDF_DRAW, PDF_MARK, PDF_STYLE, PDFJS_URL

SUFFIX = ".tex"
HEAD_BYTES = 65_536
MAX_FILES = 300
MAX_COPY_BYTES = 100_000_000
MAX_DEPTH = 3
MAX_SECONDS = 60
MAX_PDF = 100_000_000
LOG_CHARS = 6000
KEEP_DAYS = 30
CACHE_LIMIT = 500_000_000
COPIED = {
    ".tex", ".bib", ".sty", ".cls", ".bst", ".bbx", ".cbx", ".def", ".cfg", ".clo", ".fd",
    ".png", ".jpg", ".jpeg", ".pdf", ".eps", ".csv", ".dat", ".txt", ".ltx",
}  # fmt: skip
ENGINES = ("pdflatex", "xelatex")
MAGIC = re.compile(r"^\s*%\s*!TEX\s+(?:TS-)?program\s*=\s*(\w+)", re.IGNORECASE | re.MULTILINE)
ROOT = re.compile(r"^\s*%\s*!TEX\s+root\s*=", re.IGNORECASE | re.MULTILINE)
CLASS = re.compile(r"^[^%\n]*\\documentclass\b", re.MULTILINE)
TITLE = re.compile(r"\\title\s*(?:\[[^\]]*\])?\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}")
NEEDS_XELATEX = re.compile(r"\\usepackage(?:\[[^\]]*\])?\{(?:fontspec|unicode-math|polyglossia)\}")
LIMITS = 'ulimit -t 60 -f 200000 -v 6000000 2>/dev/null; exec "$@"'
READS = re.compile(
    r"\\(?:input|include|openin|read|verbatiminput|lstinputlisting|inputminted|includegraphics|includepdf"
    r"|InputIfFileExists|bibliography|addbibresource|usepackage|RequirePackage|documentclass)(?![A-Za-z])"
    r"(?:\s*\[[^\]]*\])*\s*(?:\{([^}]*)\}|\d*\s*=?\s*(\S+))"
)
NO_ENGINE = (
    "No LaTeX program was found. Install TeX Live (https://tug.org/texlive/), "
    "which gives pdflatex and xelatex, and restart the hub."
)


@dataclass(frozen=True)
class Build:
    """What is known about the PDF of one file.

    ``status`` is ``needs-consent``, ``missing-engine``, ``compiling``, ``ready`` or ``failed``.
    ``signature`` changes when a file of the folder changes, ``has_pdf`` says a PDF can be sent
    (it may be out of date while a new one compiles), and ``log`` is the end of the TeX log.
    """

    status: str
    log: str = ""
    signature: str = ""
    has_pdf: bool = False
    engine: str = ""
    sandboxed: bool = False


def is_main(path: Path) -> bool:
    r"""Whether a ``.tex`` file is a whole document: it has ``\documentclass`` and is no part of another."""
    try:
        with path.open("rb") as handle:
            head = handle.read(HEAD_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return False
    return bool(CLASS.search(head)) and not ROOT.search(head)


def title_of(source: str) -> str | None:
    r"""The text of ``\title{...}``, with the commands taken out, or None."""
    found = TITLE.search(re.sub(r"(?m)^\s*%.*$", "", source))
    if not found:
        return None
    text = re.sub(r"\\\\|\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", found.group(1))
    text = " ".join(re.sub(r"[{}$~]", " ", text).split())
    return text or None


def engine_for(source: str) -> str | None:
    """The program that compiles ``source``, or None when it asks for one deskc does not run."""
    magic = MAGIC.search(source[:HEAD_BYTES])
    if magic:
        name = magic.group(1).lower()
        return name if name in ENGINES else None
    return "xelatex" if NEEDS_XELATEX.search(source[: HEAD_BYTES * 4]) else "pdflatex"


def cache_dir() -> Path:
    """Where the compiled PDFs are kept: ``XDG_CACHE_HOME/deskc/tex``."""
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "deskc" / "tex"


def _consent_file() -> Path:
    return hub.state_dir() / "tex-consent.json"


def _agreed() -> list[str]:
    """The repositories the person agreed to, as real paths."""
    try:
        found: object = json.loads(_consent_file().read_text())
    except (OSError, ValueError):
        return []
    return (
        [a for a in cast("list[object]", found) if isinstance(a, str)]
        if isinstance(found, list)
        else []
    )


def has_consent(root: Path) -> bool:
    """Whether the person agreed to compile LaTeX files of this repository."""
    return str(root.resolve()) in _agreed()


def grant(root: Path) -> None:
    """Remember that the person agreed to compile LaTeX files of this repository."""
    agreed = _agreed()
    if str(root.resolve()) not in agreed:
        agreed.append(str(root.resolve()))
    _consent_file().parent.mkdir(parents=True, exist_ok=True)
    _consent_file().write_text(json.dumps(agreed))


def manifest(folder: Path) -> list[tuple[str, int, int]]:
    """The plain files of known kinds under ``folder``, as (path, size, mtime) in a fixed order.

    A symlink, a dot folder and anything beyond 300 files, 3 levels or 100 MB is left out.
    """
    found: list[tuple[str, int, int]] = []
    total = 0
    real = folder.resolve()
    for path in sorted(folder.rglob("*")):
        below = path.relative_to(folder)
        if len(below.parts) > MAX_DEPTH + 1 or any(p.startswith(".") for p in below.parts):
            continue
        try:
            if (
                path.suffix.lower() not in COPIED
                or any(
                    (folder / Path(*below.parts[: i + 1])).is_symlink()
                    for i in range(len(below.parts))
                )
                or not path.is_file()
                or path.resolve() != real / below
            ):
                continue
            stat = path.stat()
        except OSError:
            continue
        total += stat.st_size
        if len(found) >= MAX_FILES or total > MAX_COPY_BYTES:
            break
        found.append((below.as_posix(), stat.st_size, stat.st_mtime_ns))
    return found


def signature(folder: Path, engine: str) -> str:
    """A short hash that changes when a file of the folder, or the program, changes."""
    digest = hashlib.sha256(engine.encode())
    for entry in manifest(folder):
        digest.update(repr(entry).encode())
    return digest.hexdigest()[:24]


@lru_cache(maxsize=1)
def sandbox() -> list[str]:
    """The ``bwrap`` command that hides the home folder and the network, or [] when it cannot run."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return []
    try:
        ok = subprocess.run(  # noqa: S603
            [bwrap, "--ro-bind", "/", "/", "--unshare-all", "true"],
            capture_output=True,
            timeout=10,
            check=False,
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return []
    return [bwrap] if ok == 0 else []


def outside_read(folder: Path) -> str | None:
    r"""The first ``\\input`` or similar of a copied file that names a path outside the folder, or None.

    This stops a mistake and the simple attack. It is not a wall: the wall is ``bwrap``, where it
    is available, because TeX reads absolute paths whatever ``openin_any`` says.
    """
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() not in (".tex", ".sty", ".cls", ".ltx") or not path.is_file():
            continue
        text = path.read_text(errors="replace")[:MAX_COPY_BYTES]
        for found in READS.finditer(text):
            for name in re.split(r"[,\s]+", (found.group(1) or found.group(2) or "").strip("{}")):
                if name and (
                    name[0] in "/~\\" or ".." in Path(name).parts or re.match(r"^[A-Za-z]:", name)
                ):
                    return f"{path.relative_to(folder)} reads {name}, which is outside the folder. deskc does not compile it."
    return None


def _clean_env(work: Path, texvar: Path, program: str) -> dict[str, str]:
    path = os.pathsep.join(
        dict.fromkeys([str(Path(program).parent), "/usr/bin", "/bin", "/usr/local/bin"])
    )
    return {
        "PATH": path,
        "HOME": str(work),
        "TMPDIR": str(work),
        "LANG": "C.UTF-8",
        "TEXMFVAR": str(texvar),
        "TEXMFCACHE": str(texvar),
        "XDG_CACHE_HOME": str(texvar),
        "TEXINPUTS": ".:",
        "BIBINPUTS": ".:",
        "TEXMFOUTPUT": str(work),
        "openin_any": "p",
        "openout_any": "p",
        "shell_escape": "f",
        "MKTEXPK": "0",
        "MKTEXTFM": "0",
        "MKTEXMF": "0",
        "MKTEXFMT": "0",
        "SOURCE_DATE_EPOCH": "0",
    }


def _run(argv: list[str], work: Path, texvar: Path, deadline: float) -> bool:
    """Run one program in the sandbox. False when it timed out (its processes are killed)."""
    wrapped = ["sh", "-c", LIMITS, "sh", *argv]
    box = sandbox()
    if box:
        wrapped = [
            *box, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/home",
            "--tmpfs", "/root", "--bind", str(work), str(work), "--bind", str(texvar), str(texvar),
            "--unshare-all", "--die-with-parent", "--chdir", str(work), "--", *wrapped,
        ]  # fmt: skip
    process = subprocess.Popen(  # noqa: S603
        wrapped,
        cwd=work,
        env=_clean_env(work, texvar, argv[0]),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        process.wait(timeout=max(1.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        return False
    return True


def _tail(work: Path) -> str:
    try:
        text = (work / "main.log").read_text(errors="replace")
    except OSError:
        return "TeX wrote no log."
    errors = [
        i
        for i, line in enumerate(text.splitlines())
        if line.startswith("!") or ":error:" in line or re.match(r"^\S+:\d+:", line)
    ]
    lines = text.splitlines()
    start = max(0, (errors[0] - 2) if errors else len(lines) - 40)
    return "\n".join(lines[start : start + 60])[:LOG_CHARS]


def compile_file(path: Path, engine: str, out: Path) -> tuple[bool, str]:  # noqa: C901, PLR0911 (one exit for each way a compile ends)
    """Compile ``path`` to ``out``. Returns whether a PDF came out, and the end of the log."""
    program = shutil.which(engine)
    if program is None:
        return False, NO_ENGINE
    texvar = cache_dir() / "texvar"
    texvar.mkdir(parents=True, exist_ok=True)
    (cache_dir() / "work").mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=cache_dir() / "work"))
    deadline = time.monotonic() + MAX_SECONDS
    try:
        folder = path.parent
        for name, _size, _mtime in manifest(folder):
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / name, target)
        main = work / path.name
        if not main.is_file():
            return False, "The file is not in the copy: it has a kind of name deskc does not copy."
        refused = outside_read(work)
        if refused:
            return False, refused
        flags = [
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-no-shell-escape",
            "-file-line-error",
            "-jobname=main",
        ]
        tex = [program, *flags, path.name]
        passes = 0
        while passes < 3:  # noqa: PLR2004 (one pass, the bibliography, and the references)
            if not _run(tex, work, texvar, deadline):
                return False, f"Stopped after {MAX_SECONDS} seconds.\n{_tail(work)}"
            passes += 1
            if not (work / "main.pdf").is_file():
                return False, _tail(work)
            if passes == 1 and _bibliography(work, texvar, deadline) is False:
                return False, f"Stopped after {MAX_SECONDS} seconds."
            if not _rerun(work):
                break
        pdf = work / "main.pdf"
        if pdf.stat().st_size > MAX_PDF:
            return False, "The PDF is larger than 100 MB."
        out.parent.mkdir(parents=True, exist_ok=True)
        temp = out.with_suffix(".part")
        shutil.copyfile(pdf, temp)
        temp.replace(out)
        return True, _tail(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _bibliography(work: Path, texvar: Path, deadline: float) -> bool | None:
    """Run biber or bibtex when the first pass asks for one. False on a timeout, None when none ran."""
    if (work / "main.bcf").is_file() and shutil.which("biber"):
        return _run([shutil.which("biber") or "biber", "main"], work, texvar, deadline)
    try:
        aux = (work / "main.aux").read_text(errors="replace")
    except OSError:
        return None
    if "\\bibdata" in aux and shutil.which("bibtex"):
        return _run([shutil.which("bibtex") or "bibtex", "main"], work, texvar, deadline)
    return None


def _rerun(work: Path) -> bool:
    """Whether the log says another pass is needed to settle the references."""
    try:
        text = (work / "main.log").read_text(errors="replace")
    except OSError:
        return False
    return "Rerun to get" in text or "may have changed" in text or "Please (re)run" in text


class Compiler:
    """The compiles of this hub: one at a time, each file kept with its last result."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turn = threading.Semaphore(1)
        self._running: set[str] = set()

    @staticmethod
    def _key(path: Path) -> str:
        return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:24]

    def pdf_path(self, path: Path) -> Path:
        """Where the PDF of ``path`` is kept."""
        return cache_dir() / f"{self._key(path)}.pdf"

    def _info(self, path: Path) -> Path:
        return cache_dir() / f"{self._key(path)}.json"

    def _saved(self, path: Path) -> dict[str, object]:
        try:
            found: object = json.loads(self._info(path).read_text())
        except (OSError, ValueError):
            return {}
        return cast("dict[str, object]", found) if isinstance(found, dict) else {}

    def state(self, path: Path, root: Path, *, force: bool = False) -> Build:  # noqa: PLR0911 (one answer for each state)
        """The state of the PDF of ``path``. With consent it starts a job when the PDF is stale."""
        try:
            source = path.read_text(errors="replace")
        except OSError:
            return Build("failed", "The file cannot be read.")
        engine = engine_for(source)
        if engine is None:
            return Build(
                "failed",
                "This file asks for lualatex. deskc runs pdflatex and xelatex: use xelatex.",
            )
        if shutil.which(engine) is None:
            return Build("missing-engine", NO_ENGINE, engine=engine)
        now = signature(path.parent, engine)
        key = self._key(path)
        saved = self._saved(path)
        has_pdf = self.pdf_path(path).is_file()
        with self._lock:
            busy = key in self._running
        if busy:
            return Build(
                "compiling",
                signature=str(saved.get("signature", "")),
                has_pdf=has_pdf,
                engine=engine,
            )
        fresh = saved.get("signature") == now and saved.get("status") in ("ready", "failed")
        if fresh and not force:
            status = str(saved["status"])
            return Build(
                status, str(saved.get("log", "")), now, has_pdf and status == "ready", engine
            )
        if not has_consent(root):
            return Build(
                "needs-consent",
                signature=now,
                has_pdf=has_pdf,
                engine=engine,
                sandboxed=bool(sandbox()),
            )
        self._start(path, engine, now, key)
        return Build(
            "compiling", signature=str(saved.get("signature", "")), has_pdf=has_pdf, engine=engine
        )

    def _start(self, path: Path, engine: str, now: str, key: str) -> None:
        with self._lock:
            if key in self._running:
                return
            self._running.add(key)
        threading.Thread(target=self._job, args=(path, engine, now, key), daemon=True).start()

    def _job(self, path: Path, engine: str, now: str, key: str) -> None:
        try:
            with self._turn:
                ok, log = compile_file(path, engine, self.pdf_path(path))
            info = self._info(path)
            info.parent.mkdir(parents=True, exist_ok=True)
            info.write_text(
                json.dumps({"signature": now, "status": "ready" if ok else "failed", "log": log})
            )
        finally:
            with self._lock:
                self._running.discard(key)


def prune_cache() -> None:
    """Delete compiled PDFs not used for 30 days, then the oldest while the folder is over 500 MB."""
    folder = cache_dir()
    if not folder.is_dir():
        return
    files = sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix in (".pdf", ".json")),
        key=lambda p: p.stat().st_mtime,
    )
    cutoff = time.time() - KEEP_DAYS * 86_400
    total = sum(p.stat().st_size for p in files)
    for path in files:
        if path.stat().st_mtime < cutoff or total > CACHE_LIMIT:
            total -= path.stat().st_size
            path.unlink(missing_ok=True)
    shutil.rmtree(folder / "work", ignore_errors=True)


TEX_STYLE = """<style>
body>h1{display:none}
#deskc-tex-note{margin:1em 0}
#deskc-tex-note pre{white-space:pre-wrap;font-size:.8em;border:0;border-top:1px solid var(--line);
  border-bottom:1px solid var(--line);padding:10px 0;margin:.8em 0}
#deskc-tex-source{white-space:pre-wrap;font-size:.84em}
</style>"""

TEX_RUNNER = """<script>
__DRAW__
window.deskcReady = Promise.resolve(window.deskcReady).then(() => new Promise((done) => {
  const box = document.getElementById("deskc-pdf"), source = document.getElementById("deskc-tex-source");
  const note = document.getElementById("deskc-tex-note");
  const base = location.pathname.replace(/\\.html$/, ""), token = "?t=" + box.dataset.token;
  const printing = /[?&]print=1/.test(location.search);
  const say = (text, log) => {
    note.textContent = text;
    if (log) { const pre = document.createElement("pre"); pre.textContent = log; note.append(pre); }
  };
  let shown = "";
  const tick = async () => {
    let wait = 3000;
    try {
      const state = await (await fetch(base + ".tex-status" + token)).json();
      if (state.status === "ready") {
        say("");
        source.hidden = true;
        if (state.signature !== shown) {
          shown = state.signature;
          await deskcDrawPdf(box, base + ".pdf" + token + "&v=" + state.signature);
        }
      } else if (state.status === "compiling") {
        wait = 1000;
        say(state.hasPdf ? "Compiling again. This is the last PDF." : "Compiling...");
        source.hidden = state.hasPdf;
      } else if (state.status === "needs-consent") {
        say("This LaTeX file is not compiled. Press Compile in the bar above to run LaTeX on this folder. "
          + (state.sandboxed ? "It runs in a sandbox that cannot see your home folder or the network." : "This computer has no sandbox for it (install bubblewrap, bwrap): compile only files you trust.")
          + " This is the source.");
        source.hidden = false;
      } else {
        say(state.status === "failed" ? "LaTeX stopped with an error. This is the end of its log, and the source." : "This file cannot be compiled here.", state.log);
        source.hidden = false;
        wait = 5000;
      }
    } catch (err) {
      say("The page could not be drawn: " + (err && err.message ? err.message : err));
      source.hidden = false;
    }
    if (printing) { done(); return; }
    done();
    setTimeout(tick, wait);
  };
  tick();
}));
</script>"""


def tex_fragment(source: str) -> str:
    """The body of a ``.tex`` page: the place for the PDF, the state, and the source (for search)."""
    shown = html.escape(source[:200_000])
    return (
        PDF_STYLE
        + TEX_STYLE
        + '<p id="deskc-tex-note" class="pdf-note"></p>'
        + f'<div id="deskc-pdf" {PDF_MARK}></div>'
        + f'<pre id="deskc-tex-source" hidden>{shown}</pre>'
        + TEX_RUNNER.replace("__DRAW__", PDF_DRAW).replace("__URL__", PDFJS_URL)
    )
