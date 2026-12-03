"""Demo server: design options and documents on a shared canvas, with live updates.

Run: ``deskc serve`` then open http://127.0.0.1:8765 in one or more browsers.

- The server watches ``product/designs/`` and ``product/docs/``. A changed file is pushed to every
  open page, whoever changed it: a person on the page, or an agent through the MCP server.
- Cursors and card drags are relayed live to every page (not saved). A dropped card is saved as
  ``x`` and ``y`` in its file.
"""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from deskc import store
from deskc.log import LOG

STATIC = Path(__file__).parent / "static"
POLL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15


class Hub:
    """Send each message to every open page."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.remove(q)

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
        elif path == "/api/designs":
            self._json(200, [asdict(d) for d in store.load_designs()])
        elif path == "/api/docs":
            self._json(200, [asdict(d) for d in store.load_documents()])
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
        if self.path not in ("/api/choose", "/api/move", "/api/presence"):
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


def start(port: int = 8765) -> ThreadingHTTPServer | None:
    """Start the board in background threads and return its server.

    Returns None when the port is already taken, for example by another agent's ``deskc mcp``
    that serves the same board.
    """
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        return None
    server.daemon_threads = True
    announce(port)
    threading.Thread(target=watch_files, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def serve(port: int = 8765) -> None:
    """Serve the board on ``127.0.0.1`` until interrupted."""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    announce(port)
    threading.Thread(target=watch_files, daemon=True).start()
    sys.stdout.write(f"http://127.0.0.1:{port}\n")
    LOG.info("press Ctrl+C to stop")
    server.serve_forever()
