"""The PDF export: finding the browser, the command, the file, and the hub's route."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from deskc.export import (
    ExportError,
    export_path,
    export_slug,
    find_browser,
    page_url,
    pdf_command,
    to_pdf,
)
from deskc.store import Project
from deskc.wrapper import hub_token

Fake = Callable[[str], Path]


def test_the_browser_named_in_the_environment_wins(tmp_path: Path, fake_browser: Fake) -> None:
    script = fake_browser("")
    assert find_browser({"DESKC_BROWSER": str(script)}) == script
    assert find_browser({"DESKC_BROWSER": str(tmp_path / "missing")}) is None


def test_a_chrome_on_the_path_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "chromium"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert find_browser({}) == script


def test_the_page_address_carries_paper_and_style() -> None:
    url = page_url("http://shop.localhost:8765/", "brief", paper="letter", style="serif")
    assert url == (
        "http://shop.localhost:8765/docs/brief.html?print=1&export=1&paper=letter&style=serif"
        f"&ht={hub_token('/docs/brief.html')}"
    )
    with pytest.raises(ExportError, match="paper"):
        page_url("http://x", "brief", paper="a0")


def test_the_command_has_its_own_profile_and_no_page_header(tmp_path: Path) -> None:
    command = pdf_command(Path("/usr/bin/chrome"), "http://x/", tmp_path / "o.pdf", tmp_path / "p")
    assert "--no-pdf-header-footer" in command
    assert f"--user-data-dir={tmp_path / 'p'}" in command
    assert f"--print-to-pdf={tmp_path / 'o.pdf'}" in command
    assert command[-1] == "http://x/"


def test_the_bytes_of_the_file_come_back(fake_browser: Fake) -> None:
    script = fake_browser("open(out, 'wb').write(b'%PDF-1.4 hello')")
    assert to_pdf("http://x/", browser=script) == b"%PDF-1.4 hello"


def test_a_browser_that_writes_nothing_is_an_error_with_its_last_words(fake_browser: Fake) -> None:
    script = fake_browser("sys.stderr.write('boom\\n'); sys.exit(1)")
    with pytest.raises(ExportError, match="no PDF: boom"):
        to_pdf("http://x/", browser=script)


def test_a_file_that_is_not_a_pdf_is_refused(fake_browser: Fake) -> None:
    script = fake_browser("open(out, 'wb').write(b'<html>')")
    with pytest.raises(ExportError, match="no PDF"):
        to_pdf("http://x/", browser=script)


def test_a_browser_that_hangs_is_stopped(fake_browser: Fake) -> None:
    script = fake_browser("import time; time.sleep(30)")
    with pytest.raises(ExportError, match="did not finish"):
        to_pdf("http://x/", browser=script, limit=0.5)


def test_no_browser_says_what_to_do(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DESKC_BROWSER", str(tmp_path / "missing"))
    with pytest.raises(ExportError, match="DESKC_BROWSER"):
        to_pdf("http://x/")


def test_a_document_is_found_by_slug_or_by_path(tmp_path: Path) -> None:
    (tmp_path / "product" / "docs").mkdir(parents=True)
    (tmp_path / "product" / "docs" / "brief.md").write_text("# Brief\n")
    project = Project("shop", tmp_path)
    assert export_slug(project, "brief") == "brief"
    assert export_slug(project, str(tmp_path / "product" / "docs" / "brief.md")) == "brief"
    with pytest.raises(ExportError, match="no document 'nope'"):
        export_slug(project, "nope")


def test_the_output_is_a_file_or_a_folder_or_the_slug(tmp_path: Path) -> None:
    assert export_path("brief", None) == Path("brief.pdf")
    assert export_path("brief", str(tmp_path / "x.pdf")) == tmp_path / "x.pdf"
    assert export_path("brief", str(tmp_path)) == tmp_path / "brief.pdf"
