"""Find, start and stop the board of one project folder.

The board is its own process. It is not a thread of an agent, so it stays up when an agent
exits. Each project folder has one board, and a small state file says where it is.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast
from urllib.error import URLError
from urllib.request import Request, urlopen

from deskc import __version__
from deskc.log import LOG

FIRST_PORT = 8765
PORT_SPREAD = 1000
PORTS_TRIED = 100
START_SECONDS = 8.0
PING_SECONDS = 0.5


@dataclass(frozen=True)
class Board:
    """A running board: which folder it serves, where, and its process."""

    root: str
    port: int
    pid: int
    version: str

    @property
    def url(self) -> str:
        """The address to open in a browser."""
        return f"http://127.0.0.1:{self.port}"


def state_dir() -> Path:
    """The folder for state files and logs. ``DESKC_STATE`` overrides it."""
    override = os.environ.get("DESKC_STATE")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "deskc"


def _name(root: Path) -> str:
    return hashlib.sha1(str(root).encode(), usedforsecurity=False).hexdigest()[:10]


def state_path(root: Path) -> Path:
    """The state file of the board of ``root``."""
    return state_dir() / f"{_name(root)}.json"


def log_path(root: Path) -> Path:
    """The log file of the board of ``root``."""
    return state_dir() / f"{_name(root)}.log"


def preferred_port(root: Path) -> int:
    """A port that is the same every time for ``root``, so a bookmark keeps working."""
    return FIRST_PORT + zlib.crc32(str(root).encode()) % PORT_SPREAD


def free_port(start: int) -> int:
    """Return the first port from ``start`` that nothing listens on."""
    for port in range(start, start + PORTS_TRIED):
        with socket.socket() as probe:
            if sys.platform != "win32":
                # The server binds this way, so a port in TIME_WAIT counts as free. Without it a
                # restarted board would move to the next port and break the bookmark.
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    msg = f"no free port from {start} to {start + PORTS_TRIED - 1}"
    raise OSError(msg)


def write(root: Path, board: Board) -> None:
    """Save the state file of ``root``."""
    path = state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(board)))
    tmp.replace(path)


def read(root: Path) -> Board | None:
    """Return the saved board of ``root``, or None. It may be stale: use ``answers``."""
    try:
        return Board(**json.loads(state_path(root).read_text()))
    except (OSError, ValueError, TypeError):
        return None


def remove(root: Path, pid: int) -> None:
    """Delete the state file of ``root`` if it still belongs to process ``pid``."""
    board = read(root)
    if board is not None and board.pid == pid:
        state_path(root).unlink(missing_ok=True)


def answers(board: Board) -> bool:
    """Whether ``board`` answers on its port and serves the same folder."""
    try:
        with urlopen(f"{board.url}/api/ping", timeout=PING_SECONDS) as reply:  # noqa: S310
            data: Any = json.loads(reply.read())
    except (URLError, OSError, ValueError):
        return False
    return isinstance(data, dict) and cast("dict[str, Any]", data).get("root") == board.root


def _spawn(root: Path, port: int) -> None:
    """Start ``deskc serve`` detached from this process, with its output in the log file."""
    log_path(root).parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "deskc", "--root", str(root), "serve", "--port", str(port)]
    with log_path(root).open("ab") as log:
        if sys.platform == "win32":
            subprocess.Popen(  # noqa: S603
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            subprocess.Popen(  # noqa: S603
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                close_fds=True,
                start_new_session=True,
            )


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def ensure(root: Path, port: int | None = None) -> Board:
    """Return the board of ``root``, starting it detached when it is not running.

    A running board that is older than this deskc is stopped and started again, so an update
    reaches a board that outlived the agent. A newer board is left alone.

    Raises ``TimeoutError`` when it does not answer in time. Its log says why.
    """
    board = read(root)
    if board is not None and answers(board):
        if _version_key(board.version) >= _version_key(__version__):
            return board
        LOG.info("board %s is older than deskc %s: restarting it", board.version, __version__)
        stop(root)
    wanted = port or (board.port if board else preferred_port(root))
    _spawn(root, free_port(wanted))
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        board = read(root)
        if board is not None and answers(board):
            return board
        time.sleep(0.1)
    msg = f"the board did not start in {START_SECONDS:g} s; see {log_path(root)}"
    raise TimeoutError(msg)


def tell(root: Path, message: dict[str, Any]) -> None:
    """Post ``message`` to the board of ``root`` as an agent update. Never raises.

    The board only shows it. A board that is down loses nothing that matters.
    """
    board = read(root)
    if board is None:
        return
    request = Request(  # noqa: S310
        f"{board.url}/api/agent",
        data=json.dumps(message).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        urlopen(request, timeout=PING_SECONDS).close()  # noqa: S310
    except (URLError, OSError, ValueError):
        return


def stop(root: Path) -> bool:
    """Stop the board of ``root``. Returns whether one was running."""
    board = read(root)
    if board is None or not answers(board):
        state_path(root).unlink(missing_ok=True)
        return False
    os.kill(board.pid, 15)
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline and answers(board):
        time.sleep(0.1)
    state_path(root).unlink(missing_ok=True)
    return True
