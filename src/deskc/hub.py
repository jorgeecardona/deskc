"""Find, start and stop the hub, and register projects with it.

The hub is one process per user. It is not part of an agent, so it stays up when an agent exits.
Every project folder is a board on the hub, at ``<name>.localhost:<port>``.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from deskc import __version__
from deskc.log import LOG

DEFAULT_PORT = 8765
START_SECONDS = 8.0
PING_SECONDS = 0.5
EXPORT_SECONDS = 90.0  # a PDF with a big diagram takes a while
DETACHED = "DESKC_DETACHED"  # set in the environment of a hub that deskc started itself
STATE_FILES = ("hub.json", "hub.log", "projects.json")


@dataclass(frozen=True)
class Hub:
    """A running hub: its process, port and version."""

    pid: int
    port: int
    version: str


@dataclass(frozen=True)
class ProjectInfo:
    """A project on the hub, with what is in it. ``problem`` is a mistake in its ``deskc.toml``."""

    name: str
    url: str
    root: str
    designs: int
    documents: int
    missing: bool
    problem: str | None


@dataclass(frozen=True)
class Roster:
    """The projects of a running hub, and the ones it left out when it started."""

    projects: tuple[ProjectInfo, ...] = ()
    dropped: tuple[str, ...] = ()


@dataclass(frozen=True)
class Registration:
    """A project on the hub: its name and where to open it."""

    name: str
    url: str
    home: str


def port() -> int:
    """The hub's port: ``DESKC_PORT`` or 8765."""
    try:
        return int(os.environ.get("DESKC_PORT", DEFAULT_PORT))
    except ValueError:
        return DEFAULT_PORT


def home_url(hub_port: int) -> str:
    """The address of the list of projects."""
    return f"http://localhost:{hub_port}/"


def state_dir() -> Path:
    """The folder for the hub's state and log. ``DESKC_STATE`` overrides it."""
    override = os.environ.get("DESKC_STATE")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "deskc"


def log_path() -> Path:
    """The hub's log file."""
    return state_dir() / "hub.log"


def read_log(lines: int, limit: int) -> str:
    """The last ``lines`` lines of the hub log, at most ``limit`` bytes. Empty without a log."""
    try:
        with log_path().open("rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - limit))
            data = file.read()
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace")
    if size > limit and "\n" in text:
        text = text.partition("\n")[2]  # the first line is cut in the middle
    return "\n".join(text.splitlines()[-lines:])


def write(running: Hub) -> None:
    """Save the state file of the hub."""
    path = state_dir() / "hub.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(running)))
    tmp.replace(path)


def read() -> Hub | None:
    """Return the saved hub, or None. It may be stale: use ``answers``."""
    try:
        return Hub(**json.loads((state_dir() / "hub.json").read_text()))
    except (OSError, ValueError, TypeError):
        return None


def remove(pid: int) -> None:
    """Delete the state file if it still belongs to process ``pid``."""
    saved = read()
    if saved is not None and saved.pid == pid:
        (state_dir() / "hub.json").unlink(missing_ok=True)


def call(
    hub_port: int,
    path: str,
    body: dict[str, Any] | None = None,
    project: str | None = None,
    timeout: float = PING_SECONDS,
) -> Any:  # noqa: ANN401 (parsed JSON)
    """Call the hub on ``127.0.0.1``. With ``project`` the call is for that project's board.

    The project is chosen by the ``Host`` header, so it does not depend on the machine
    resolving ``*.localhost``. Raises ``OSError`` or ``ValueError`` when the call fails.
    """
    headers = {"Host": f"{project}.localhost:{hub_port}"} if project else {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = Request(f"http://127.0.0.1:{hub_port}{path}", data=data, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as reply:  # noqa: S310
            return json.loads(reply.read())
    except URLError as exc:
        raise OSError(str(exc)) from exc


def export_pdf(name: str, slug: str, *, paper: str = "a4", style: str | None = None) -> bytes:
    """Ask the hub for the PDF file of a document of project ``name``.

    Raises ``ValueError`` with the hub's reason, or ``OSError`` if the hub cannot be reached.
    """
    running = ensure_hub()
    host = f"{name}.localhost:{running.port}"
    body = json.dumps({"slug": slug, "paper": paper, "style": style}).encode()
    request = Request(
        f"http://127.0.0.1:{running.port}/api/export",
        data=body,
        headers={"Host": host, "Origin": f"http://{host}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=EXPORT_SECONDS) as reply:  # noqa: S310
            return cast("bytes", reply.read())
    except HTTPError as exc:
        try:
            reason = json.loads(exc.read()).get("error")
        except ValueError:
            reason = None
        raise ValueError(reason or f"the hub answered {exc.code}") from exc
    except URLError as exc:
        raise OSError(str(exc)) from exc


def answers(running: Hub) -> bool:
    """Whether a hub answers on the port of ``running``."""
    try:
        data = call(running.port, "/api/ping")
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and cast("dict[str, Any]", data).get("hub") is True


def port_is_free(number: int) -> bool:
    """Whether nothing listens on ``127.0.0.1:number``."""
    with socket.socket() as probe:
        if sys.platform != "win32":
            # The server binds this way, so a port in TIME_WAIT counts as free.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", number))
        except OSError:
            return False
    return True


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def spawn(hub_port: int) -> None:
    """Start ``deskc serve`` detached from this process, with its output in the log file."""
    log_path().parent.mkdir(parents=True, exist_ok=True)
    # -P: a file in the current folder (queue.py) must not replace a module the hub imports.
    command = [sys.executable, "-P", "-m", "deskc", "serve"]
    env = {**os.environ, "DESKC_PORT": str(hub_port), DETACHED: "1"}
    with log_path().open("ab") as log:
        if sys.platform == "win32":
            subprocess.Popen(  # noqa: S603
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=env,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            subprocess.Popen(  # noqa: S603
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=env,
                close_fds=True,
                start_new_session=True,
            )


def retire_old_boards() -> None:
    """Stop the per-folder boards of deskc 0.1.9 and earlier and delete their state files.

    Each had a state file ``<hash>.json`` with ``root``, ``port`` and ``pid``. Its pid is only
    signalled when its port still answers with the same root, so a reused pid is left alone.
    """
    for path in state_dir().glob("*.json"):
        if path.name in STATE_FILES:
            continue
        try:
            old: Any = json.loads(path.read_text())
            root, old_port, pid = str(old["root"]), int(old["port"]), int(old["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        try:
            reply = call(old_port, "/api/ping")
            same = isinstance(reply, dict) and cast("dict[str, Any]", reply).get("root") == root
        except (OSError, ValueError):
            same = False
        if same:
            LOG.info("stopping the old board of %s (pid %d)", root, pid)
            os.kill(pid, signal.SIGTERM)
        path.unlink(missing_ok=True)


def stop() -> bool:
    """Stop the hub. Returns whether one was running."""
    running = read()
    if running is None or not answers(running):
        (state_dir() / "hub.json").unlink(missing_ok=True)
        return False
    os.kill(running.pid, signal.SIGTERM)
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline and answers(running):
        time.sleep(0.1)
    (state_dir() / "hub.json").unlink(missing_ok=True)
    return True


def installed_version() -> str:
    """The version of deskc on disk now. After an upgrade it is newer than ``__version__``."""
    importlib.invalidate_caches()
    try:
        return importlib.metadata.version("deskc")
    except importlib.metadata.PackageNotFoundError:
        return __version__


def is_upgraded(installed: str) -> bool:
    """Whether ``installed`` is a newer deskc than the one running."""
    return _version_key(installed) > _version_key(__version__)


def running() -> Hub | None:
    """The hub that answers now, or None."""
    found = read()
    return found if found is not None and answers(found) else None


def roster(running_hub: Hub) -> Roster:
    """The projects of a running hub. Empty when the hub is too old to say."""
    try:
        reply = call(running_hub.port, "/api/status", timeout=10.0)
        found = tuple(
            ProjectInfo(
                str(p["name"]),
                str(p["url"]),
                str(p["root"]),
                int(p["designs"]),
                int(p["documents"]),
                bool(p["missing"]),
                None if p["problem"] is None else str(p["problem"]),
            )
            for p in reply["projects"]
        )
        return Roster(found, tuple(str(n) for n in reply.get("dropped", [])))
    except (OSError, ValueError, KeyError, TypeError):
        return Roster()


def restart() -> Hub:
    """Stop the hub when one runs, and start it again with the deskc that is installed now.

    The projects stay: the list is a file. Open pages reconnect and reload themselves.
    """
    stop()
    return ensure_hub()


def ensure_hub() -> Hub:
    """Return the running hub, starting it detached when none runs.

    A hub that is older than this deskc is stopped and started again, so an update reaches a hub
    that outlived the agent. A newer hub is left alone.

    Raises ``OSError`` when another program holds the port, and ``TimeoutError`` when the hub
    does not answer in time. Its log says why.
    """
    wanted = port()
    running = read()
    if running is not None and answers(running):
        if _version_key(running.version) >= _version_key(__version__):
            return running
        LOG.info("hub %s is older than deskc %s: restarting it", running.version, __version__)
        stop()
    retire_old_boards()
    deadline = time.monotonic() + 2.0
    while not port_is_free(wanted) and time.monotonic() < deadline:
        time.sleep(0.1)  # an old board or hub is still closing its socket
    if not port_is_free(wanted):
        msg = f"port {wanted} is used by another program. Set DESKC_PORT to another port."
        raise OSError(msg)
    spawn(wanted)
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        running = read()
        if running is not None and answers(running):
            return running
        time.sleep(0.1)
    msg = f"the hub did not start in {START_SECONDS:g} s; see {log_path()}"
    raise TimeoutError(msg)


def register(root: Path) -> Registration:
    """Add ``root`` to the hub if it is new and return its name and address."""
    running = ensure_hub()
    reply = call(running.port, "/api/projects", {"root": str(root.resolve())}, timeout=5.0)
    data = cast("dict[str, Any]", reply)
    return Registration(str(data["name"]), str(data["url"]), home_url(running.port))


def tell(name: str, message: dict[str, Any]) -> None:
    """Post ``message`` to the board of project ``name`` as an agent update. Never raises.

    The board only shows it. A hub that is down loses nothing that matters.
    """
    running = read()
    if running is None:
        return
    try:
        call(running.port, "/api/agent", message, project=name)
    except (OSError, ValueError):
        return


def page_report(name: str, target: str) -> dict[str, Any] | None:
    """What the board knows about the page of a card, or None when no hub answers."""
    running = read()
    if running is None:
        return None
    try:
        answer = call(running.port, f"/api/report?target={quote(target)}", project=name)
    except (OSError, ValueError):
        return None
    return cast("dict[str, Any]", answer) if isinstance(answer, dict) else None


def forget(name: str) -> bool:
    """Remove a project from the hub's list. Its files stay."""
    running = read()
    if running is None or not answers(running):
        return False
    return bool(call(running.port, "/api/forget", {"name": name}).get("ok"))
