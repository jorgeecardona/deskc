"""Tell another tool when a person chooses an option or writes a note.

The command comes from the user's own file, ``~/.config/deskc/config.yaml``:

```yaml
on_event: [/home/me/bin/tell-my-agent]
```

It is an argument list, run without a shell, with the event as JSON on stdin. It is never read
from a project's ``product/`` folder: a cloned repository must not be able to run a command on
this computer.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, cast

import yaml

from deskc.log import LOG
from deskc.store import Note, Project

TIMEOUT_SECONDS = 10.0
MAX_WAITING = 100
ERROR_TAIL = 500


def config_path() -> Path:
    """The user's own settings file."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "deskc" / "config.yaml"


def load_command() -> tuple[str, ...] | None:
    """The ``on_event`` command, or None. Raise ``ValueError`` if it is not a list of strings."""
    try:
        raw: Any = yaml.safe_load(config_path().read_text())
    except FileNotFoundError:
        return None
    command = cast("dict[str, Any]", raw).get("on_event") if isinstance(raw, dict) else None
    if command is None:
        return None
    parts = cast("list[Any]", command) if isinstance(command, list) else []
    if not parts or not all(isinstance(p, str) for p in parts):
        raise ValueError("on_event must be a list of strings, such as [notify-send, deskc]")
    return tuple(parts)


def run_command(command: tuple[str, ...], payload: str, timeout: float) -> str | None:
    """Run ``command`` with ``payload`` on stdin. Return what went wrong, or None."""
    # stderr goes to a file: a pipe would stay open while a child of the command still runs.
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(  # noqa: S603 (the person's own command)
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                start_new_session=True,
            )
        except OSError as exc:
            return f"cannot start: {exc}"
        try:
            process.communicate(payload.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            if hasattr(os, "killpg"):
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait()
            return f"killed after {timeout:g} s"
        if process.returncode == 0:
            return None
        errors.seek(0)
        tail = errors.read().decode(errors="replace").strip()[-ERROR_TAIL:]
        return f"exit {process.returncode}: {tail}"


class Notifier:
    """Runs the ``on_event`` command for one event at a time, in order, off the request threads."""

    def __init__(self, timeout: float = TIMEOUT_SECONDS) -> None:
        self.timeout = timeout
        self._waiting: queue.Queue[str] = queue.Queue(MAX_WAITING)
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()

    def send(self, project: Project, note: Note) -> None:
        """Queue one of the person's events. It returns at once."""
        event = {"project": project.name, "root": str(project.root), **project.event(note)}
        with self._lock:
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, daemon=True)
                self._worker.start()
        try:
            self._waiting.put_nowait(json.dumps(event))
        except queue.Full:
            LOG.warning("on_event: %d events wait, dropped one", MAX_WAITING)

    def drain(self) -> None:
        """Wait until every queued event has been handled."""
        self._waiting.join()

    def _work(self) -> None:
        while True:
            payload = self._waiting.get()
            try:
                command = load_command()
                problem = run_command(command, payload, self.timeout) if command else None
                if problem:
                    LOG.warning("on_event %s: %s", command[0] if command else "", problem)
            except (OSError, ValueError, yaml.YAMLError) as exc:
                LOG.warning("on_event: cannot use %s: %s", config_path(), exc)
            finally:
                self._waiting.task_done()
