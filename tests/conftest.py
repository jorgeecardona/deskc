"""Shared fixtures."""

import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_user_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the person's own ``~/.config/deskc`` out of the tests: it can run a command."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("DESKC_STATE", str(tmp_path / "state"))  # where document history goes


def granted(path: str) -> str:
    """``path`` with the hub token, so the hub gives a script the page itself and not its wrapper."""
    from deskc.wrapper import TOKEN, hub_token

    base = path.split("?", maxsplit=1)[0]
    if not (base.startswith(("/docs/", "/files/")) and base.endswith(".html")):
        return path
    return f"{path}{'&' if '?' in path else '?'}{TOKEN}={hub_token(base)}"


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


def read_core_bare() -> str | None:
    """The ``core.bare`` value of the repository here, or None when git or a repository is absent."""
    if shutil.which("git") is None:
        return None
    inside = ["git", "rev-parse", "--git-dir"]
    if subprocess.run(inside, capture_output=True, check=False).returncode != 0:  # noqa: S603
        return None
    command = ["git", "config", "--get", "core.bare"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    return done.stdout.strip()


@pytest.fixture
def core_bare_reader() -> Callable[[], str | None]:
    """The helper that reads ``core.bare``, for the test of the guard itself."""
    return read_core_bare


@pytest.fixture(scope="session", autouse=True)
def real_repository_is_untouched() -> Iterator[None]:
    """Fail the run when a test left ``core.bare`` of the real repository changed."""
    before = read_core_bare()
    yield
    if before is not None:
        assert read_core_bare() == before, "a test changed core.bare of the real repository"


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
