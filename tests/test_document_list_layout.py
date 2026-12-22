"""The document list: space above the first heading, no empty Documents heading (DK-15), fixed age (DK-19)."""

import subprocess
from pathlib import Path

from deskc import server

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()
HOOK = Path(__file__).parent.parent / ".githooks" / "commit-msg"


def rule(selector: str) -> str:
    """Return the body of the CSS rule that starts with ``selector``."""
    begin = PAGE.index(selector + " {")
    return PAGE[begin : PAGE.index("}", begin)]


def test_the_first_heading_has_clear_space_above_it() -> None:
    first = rule("#side-docs > h2:first-child, #side-docs > h3.group:first-child")
    assert "margin-top:10px" in first


def test_the_documents_heading_is_drawn_only_when_something_needs_it() -> None:
    assert "const showDocuments = !!hits || !!words || loose > 0 || nothing;" in PAGE
    assert "...(showDocuments ? [heading(" in PAGE


def test_the_age_has_a_fixed_width_and_is_right_aligned() -> None:
    age = rule("#side .item time")
    assert "width:64px" in age
    assert "text-align:right" in age


def test_a_long_title_is_cut_and_does_not_push_the_age() -> None:
    assert "grid-template-columns:minmax(0, 1fr) auto" in rule("#side .item")


def test_a_long_name_wraps_after_a_dot() -> None:
    assert "label.split(/(?<=\\.)/)" in PAGE
    assert 'document.createElement("wbr")' in PAGE


def run_hook(tmp_path: Path, message: str) -> subprocess.CompletedProcess[str]:
    """Run the commit-msg hook on a message file."""
    file = tmp_path / "MSG"
    file.write_text(message)
    return subprocess.run([str(HOOK), str(file)], capture_output=True, text=True, check=False)  # noqa: S603


def test_commit_msg_refuses_a_co_authored_by_line(tmp_path: Path) -> None:
    done = run_hook(tmp_path, "Fix it\n\nCo-Authored-By: Someone <a@b.c>\n")
    assert done.returncode == 1
    assert len(done.stderr.strip().splitlines()) == 1


def test_commit_msg_accepts_a_plain_message(tmp_path: Path) -> None:
    assert run_hook(tmp_path, "Fix it\n\nBody text.\n").returncode == 0
