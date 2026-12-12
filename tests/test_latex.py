"""LaTeX files of a space: found, compiled only after the person agreed, and compiled safely."""

import shutil
import time
from pathlib import Path

import pytest

from deskc import latex
from deskc.latex import (
    Compiler,
    engine_for,
    grant,
    has_consent,
    is_main,
    manifest,
    signature,
    title_of,
)
from deskc.store import Project

HAVE_TEX = shutil.which("pdflatex") is not None
DOC = r"""\documentclass{article}
\title{A \emph{small} report}
\begin{document}
\maketitle
Hello from LaTeX. $x^2$
\end{document}
"""


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESKC_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def test_the_program_comes_from_the_file() -> None:
    assert engine_for(DOC) == "pdflatex"
    assert engine_for("% !TEX program = xelatex\n" + DOC) == "xelatex"
    assert engine_for(DOC.replace("\\begin", "\\usepackage{fontspec}\n\\begin")) == "xelatex"
    assert engine_for("%!TEX TS-program = lualatex\n" + DOC) is None  # Lua can read any file


def test_a_whole_document_is_told_from_a_chapter() -> None:
    folder = Path(__import__("tempfile").mkdtemp())
    (folder / "main.tex").write_text(DOC)
    (folder / "chapter.tex").write_text("Some text.\n")
    (folder / "part.tex").write_text("% !TEX root = main.tex\n\\documentclass{article}\n")
    (folder / "off.tex").write_text("% \\documentclass{article}\nplain\n")
    assert [p.name for p in sorted(folder.glob("*.tex")) if is_main(p)] == ["main.tex"]


def test_the_title_is_the_text_of_title_without_commands() -> None:
    assert title_of(DOC) == "A small report"
    assert title_of("% \\title{no}\nplain") is None


def test_only_plain_files_of_known_kinds_are_copied(tmp_path: Path) -> None:
    (tmp_path / "main.tex").write_text(DOC)
    (tmp_path / "refs.bib").write_text("@book{a}")
    (tmp_path / "fig.png").write_bytes(b"png")
    (tmp_path / ".env").write_text("SECRET=1")
    (tmp_path / "key.pem").write_text("secret")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config.tex").write_text("x")
    (tmp_path / "link.tex").symlink_to("/etc/hostname")
    (tmp_path / "deep" / "a" / "b" / "c" / "d").mkdir(parents=True)
    (tmp_path / "deep" / "a" / "b" / "c" / "d" / "far.tex").write_text("x")
    names = [name for name, _, _ in manifest(tmp_path)]
    assert names == ["fig.png", "main.tex", "refs.bib"]


def test_the_signature_changes_with_a_file_and_with_the_program(tmp_path: Path) -> None:
    (tmp_path / "main.tex").write_text(DOC)
    first = signature(tmp_path, "pdflatex")
    assert signature(tmp_path, "pdflatex") == first
    assert signature(tmp_path, "xelatex") != first
    time.sleep(0.01)
    (tmp_path / "main.tex").write_text(DOC + "\n% changed\n")
    assert signature(tmp_path, "pdflatex") != first


def test_the_agreement_is_kept_for_the_repository_in_the_users_state(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert not has_consent(repo)
    grant(repo)
    assert has_consent(repo)
    assert not has_consent(tmp_path / "other")
    assert str(repo.resolve()) in (tmp_path / "state" / "tex-consent.json").read_text()


def test_a_space_lists_the_documents_and_leaves_the_chapters_out(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "report.tex").write_text(DOC)
    (tmp_path / "docs" / "intro.tex").write_text("Just a chapter.\n")
    (tmp_path / "deskc.toml").write_text(
        '[[space]]\nname = "tex"\npath = "docs"\ninclude = "*.tex"\n'
    )
    project = Project("repo", tmp_path)
    (doc,) = project.load_documents()
    assert (doc.slug, doc.title, doc.format, doc.read_only) == (
        "tex-report",
        "A small report",
        "latex",
        True,
    )
    page = project.render_document("tex-report")
    assert 'id="deskc-pdf"' in page
    assert "Hello from LaTeX" in page  # the source, which search reads
    assert project.read_document("tex-report") == DOC


def test_nothing_is_compiled_until_the_person_agrees(tmp_path: Path) -> None:
    (tmp_path / "main.tex").write_text(DOC)
    build = Compiler().state(tmp_path / "main.tex", tmp_path)
    assert build.status in ("needs-consent", "missing-engine")
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").rglob("*.pdf"))


def wait_for(compiler: Compiler, path: Path, root: Path) -> latex.Build:
    for _ in range(300):
        build = compiler.state(path, root)
        if build.status != "compiling":
            return build
        time.sleep(0.2)
    raise AssertionError("the compile did not end")


def repo_with(tmp_path: Path, source: str) -> Path:
    """A folder of its own: the cache and the state live next to it, not inside it."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.tex").write_text(source)
    grant(repo)
    return repo


@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex")
def test_a_document_compiles_after_the_person_agrees(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, DOC)
    compiler = Compiler()
    assert compiler.state(repo / "main.tex", repo).status == "compiling"
    build = wait_for(compiler, repo / "main.tex", repo)
    assert build.status == "ready"
    assert compiler.pdf_path(repo / "main.tex").read_bytes().startswith(b"%PDF")
    assert sorted(p.name for p in repo.iterdir()) == [
        "main.tex"
    ]  # nothing is written into the repository
    assert compiler.state(repo / "main.tex", repo).status == "ready"  # not compiled again


@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex")
def test_a_change_in_the_folder_compiles_again_and_the_old_pdf_stays_until_then(
    tmp_path: Path,
) -> None:
    repo = repo_with(tmp_path, DOC)
    compiler = Compiler()
    compiler.state(repo / "main.tex", repo)
    first = wait_for(compiler, repo / "main.tex", repo)
    time.sleep(0.02)
    (repo / "main.tex").write_text(DOC.replace("Hello", "Hello again"))
    during = compiler.state(repo / "main.tex", repo)
    assert during.status == "compiling"
    assert during.has_pdf  # the page keeps showing the last one
    second = wait_for(compiler, repo / "main.tex", repo)
    assert second.status == "ready"
    assert second.signature != first.signature


@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex")
def test_a_mistake_in_the_document_shows_the_log(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, DOC.replace("Hello", "\\nosuchcommand Hello"))
    compiler = Compiler()
    compiler.state(repo / "main.tex", repo)
    build = wait_for(compiler, repo / "main.tex", repo)
    assert build.status == "failed"
    assert "nosuchcommand" in build.log


HOSTILE = r"""\documentclass{article}
\begin{document}
\immediate\write18{touch SHELL_ESCAPE_RAN}
\immediate\openout3=written_into_the_repo.txt
\immediate\write3{data}
\immediate\closeout3
Done.
\end{document}
"""


@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex")
@pytest.mark.parametrize("box", [True, False])
def test_a_hostile_document_cannot_run_a_program_or_write_into_the_repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    box: bool,  # noqa: FBT001
) -> None:
    if not box:
        monkeypatch.setattr(latex, "sandbox", list)  # what a computer with no bwrap does
    repo = repo_with(tmp_path, HOSTILE)
    compiler = Compiler()
    compiler.state(repo / "main.tex", repo)
    wait_for(compiler, repo / "main.tex", repo)
    assert sorted(p.name for p in repo.iterdir()) == ["main.tex"]
    assert not list(tmp_path.rglob("SHELL_ESCAPE_RAN"))
    assert not list(
        tmp_path.rglob("written_into_the_repo.txt")
    )  # written in the work folder, then deleted


@pytest.mark.parametrize(
    "reading",
    [
        r"\input{/etc/hostname}",
        r"\input{../secret}",
        r"\includegraphics[width=1cm]{~/key.png}",
        r"\verbatiminput{C:\\keys\\id}",
        r"\openin3=/etc/passwd",
        r"\usepackage{../mine}",
    ],
)
def test_a_file_that_names_a_path_outside_the_folder_is_not_compiled(
    tmp_path: Path, reading: str
) -> None:
    folder = tmp_path / "doc"
    folder.mkdir()
    (folder / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}\n" + reading + "\n\\end{document}"
    )
    assert latex.outside_read(folder) is not None


def test_a_file_that_names_files_inside_the_folder_is_fine(tmp_path: Path) -> None:
    (tmp_path / "main.tex").write_text(
        "\\documentclass[a4paper]{article}\\usepackage[utf8]{inputenc}\\begin{document}"
        "\\input{chapters/one}\\includegraphics{fig.png}\\bibliography{refs}\\end{document}"
    )
    assert latex.outside_read(tmp_path) is None


@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex")
def test_a_document_that_never_ends_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(latex, "MAX_SECONDS", 3)
    repo = repo_with(
        tmp_path, "\\documentclass{article}\\begin{document}\\def\\a{\\a\\a}\\a\\end{document}"
    )
    compiler = Compiler()
    compiler.state(repo / "main.tex", repo)
    started = time.monotonic()
    build = wait_for(compiler, repo / "main.tex", repo)
    assert build.status == "failed"
    assert time.monotonic() - started < 30
