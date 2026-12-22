"""The guard that protects the real repository must work where git is not installed."""

from collections.abc import Callable
from pathlib import Path

import pytest


def test_core_bare_is_none_without_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, core_bare_reader: Callable[[], str | None]
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert core_bare_reader() is None


def test_core_bare_is_none_outside_a_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, core_bare_reader: Callable[[], str | None]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert core_bare_reader() is None
