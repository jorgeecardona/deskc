"""Demo server: design options and documents on a shared canvas, with live updates.

Run: ``deskc serve`` then open http://127.0.0.1:8765 in one or more browsers.

- The server watches ``product/designs/`` and ``product/docs/``. A changed file is pushed to every
  open page, whoever changed it: a person on the page, or an agent through the MCP server.
- Cursors and card drags are relayed live to every page (not saved). A dropped card is saved as
  ``x`` and ``y`` in its file.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import FrameType
from typing import Any

from deskc import __version__, board, store
from deskc.log import LOG

STATIC = Path(__file__).parent / "static"
POLL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15


class Hub:
    """Send each message to every open page."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._agents: dict[str, tuple[float, dict[str, Any]]] = {}

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.remove(q)

    def set_agent(self, message: dict[str, Any]) -> None:
        """Remember where an agent is, so a page that opens later sees it, and tell open pages."""
        with self._lock:
            self._agents[message["id"]] = (time.time(), message)
        self.publish(message)

    def agents_now(self) -> list[dict[str, Any]]:
        """Each known agent's last message, with ``age`` in seconds."""
        with self._lock:
            return [{**m, "age": round(time.time() - at, 1)} for at, m in self._agents.values()]

    def count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, message: dict[str, Any]) -> None:
        with self._lock:
            for q in self._subscribers:
                q.put(message)


HUB = Hub()


def watch_files() -> None:
    """Publish a ``file`` message each time a watched file changes."""
    seen = store.snapshot()
    while True:
        time.sleep(POLL_SECONDS)
        now = store.snapshot()
        for name in sorted(now.keys() | seen.keys()):
            if now.get(name) != seen.get(name):
                what = "added" if name not in seen else "removed" if name not in now else "changed"
                LOG.info("file %s: %s (%d pages open)", what, name, HUB.count())
                HUB.publish({"type": "file", "path": name})
        seen = now


API: dict[str, Callable[[], object]] = {
    "/api/ping": lambda: {"root": str(store.ROOT), "version": __version__},
    "/api/designs": lambda: [asdict(d) for d in store.load_designs()],
    "/api/docs": lambda: [asdict(d) for d in store.load_documents()],
}


def agent_message(body: dict[str, Any]) -> dict[str, Any]:
    """Return the ``agent`` message for a posted body. Raises ``ValueError`` if it is invalid."""
    fields = {key: body.get(key) for key in ("id", "name", "color", "action")}
    if not all(isinstance(v, str) and v for v in fields.values()):
        msg = "id, name, color and action must be non-empty strings"
        raise ValueError(msg)
    target = body.get("target")
    if target is not None and not isinstance(target, str):
        msg = "target must be a string or null"
        raise ValueError(msg)
    return {"type": "agent", **{k: str(v)[:80] for k, v in fields.items()}, "target": target}


def _terminate(signum: int, frame: FrameType | None) -> None:
    """Turn SIGTERM into a normal exit, so the state file is removed."""
    del signum, frame
    sys.exit(0)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Log only the requests that failed."""
        del format
        if len(args) > 1 and str(args[1]) >= "400":
            LOG.warning("request failed: %s", " ".join(str(a) for a in args))

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: object) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json")

    def _not_found(self) -> None:
        self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        if path == "/":
            self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path in API:
            self._json(200, API[path]())
        elif path == "/events":
            self._events()
        elif path.startswith("/files/"):
            target = (store.DESIGNS / path.removeprefix("/files/")).resolve()
            if store.DESIGNS not in target.parents or not target.is_file():
                self._not_found()
            else:
                self._send(200, target.read_bytes(), "text/html; charset=utf-8")
        elif path.startswith("/docs/") and path.endswith(".html"):
            try:
                page = store.render_document(path.removeprefix("/docs/").removesuffix(".html"))
            except (ValueError, FileNotFoundError):
                self._not_found()
            else:
                self._send(200, page.encode(), "text/html; charset=utf-8")
        else:
            self._not_found()

    def do_POST(self) -> None:
        if self.path not in ("/api/choose", "/api/move", "/api/presence", "/api/agent"):
            self._not_found()
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        try:
            if self.path == "/api/choose":
                store.choose(body["design"], body["option"])
                LOG.info("person chose %s in design %s", body["option"], body["design"])
            elif self.path == "/api/move" and body.get("kind") == "doc":
                store.move_document(body["slug"], round(body["x"]), round(body["y"]))
                LOG.info("person moved document %s", body["slug"])
            elif self.path == "/api/move":
                store.move_option(
                    body["design"], body["option"], round(body["x"]), round(body["y"])
                )
                LOG.info("person moved option %s of design %s", body["option"], body["design"])
            elif self.path == "/api/agent":
                HUB.set_agent(agent_message(body))
            else:
                HUB.publish({"type": "presence", **body})
        except (KeyError, ValueError, FileNotFoundError):
            LOG.warning("refused %s: unknown or invalid name", self.path)
            self._json(400, {"error": "unknown or invalid name"})
            return
        self._json(200, {"ok": True})

    def _events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = HUB.subscribe()
        for known in HUB.agents_now():
            q.put(known)
        who = self.client_address[0] + ":" + str(self.client_address[1])
        LOG.info("page connected from %s (%d open)", who, HUB.count())
        try:
            while True:
                try:
                    line = f"data: {json.dumps(q.get(timeout=KEEPALIVE_SECONDS))}\n\n"
                except queue.Empty:
                    line = ": keepalive\n\n"
                self.wfile.write(line.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            HUB.unsubscribe(q)
            LOG.info("page left %s (%d open)", who, HUB.count())


def announce(port: int) -> None:
    """Log where the board is and what it watches."""
    LOG.info("board: http://127.0.0.1:%d", port)
    LOG.info("root: %s", store.ROOT)
    LOG.info(
        "watching %s and %s: %d designs, %d documents",
        store.DESIGNS,
        store.DOCS,
        len(store.load_designs()),
        len(store.load_documents()),
    )


def make_server(port: int) -> ThreadingHTTPServer | None:
    """Bind the board to ``127.0.0.1:port``. Returns None when the port is taken."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        return None
    server.daemon_threads = True
    return server


def serve(port: int | None = None) -> None:
    """Serve the board of ``store.ROOT`` on ``127.0.0.1`` until stopped.

    Without ``port`` it takes the folder's own port (see ``board.preferred_port``). It does
    nothing when the folder already has a running board: it prints that board's address.
    """
    root = store.ROOT
    running = board.read(root)
    if running is not None and board.answers(running):
        LOG.info("already running at %s (pid %d)", running.url, running.pid)
        sys.stdout.write(f"{running.url}\n")
        return
    wanted = port or board.free_port(board.preferred_port(root))
    server = make_server(wanted)
    if server is None:
        sys.exit(f"deskc: port {wanted} is taken")
    actual = server.server_address[1]
    me = board.Board(str(root), actual, os.getpid(), __version__)
    announce(actual)
    board.write(root, me)
    signal.signal(signal.SIGTERM, _terminate)
    threading.Thread(target=watch_files, daemon=True).start()
    sys.stdout.write(f"{me.url}\n")
    sys.stdout.flush()
    LOG.info("press Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        board.remove(root, me.pid)
        server.server_close()
        LOG.info("stopped")
