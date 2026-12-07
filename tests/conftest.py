"""Shared fixtures."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_user_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the person's own ``~/.config/deskc`` out of the tests: it can run a command."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
