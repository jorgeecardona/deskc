"""Shared fixtures."""

import stat
import sys
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_user_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the person's own ``~/.config/deskc`` out of the tests: it can run a command."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("DESKC_STATE", str(tmp_path / "state"))  # where document history goes


GIT_VARIABLES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_PREFIX",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


@pytest.fixture(autouse=True)
def no_git_hook_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the variables git sets in a hook: they point temporary repositories at this one."""
    for name in GIT_VARIABLES:
        monkeypatch.delenv(name, raising=False)


FAKE_BROWSER = """#!{python}
import sys
out = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--print-to-pdf="))
{body}
"""


@pytest.fixture
def fake_browser(tmp_path: Path) -> Callable[[str], Path]:
    """A command that stands in for Chrome: it runs the given Python with ``out`` set."""

    def make(body: str) -> Path:
        script = tmp_path / "fake-chrome"
        script.write_text(FAKE_BROWSER.format(python=sys.executable, body=body))
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        return script

    return make
