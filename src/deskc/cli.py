"""The ``deskc`` command: the board, the agent's tools, and a few helpers."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    """Run a ``deskc`` subcommand."""
    parser = argparse.ArgumentParser(prog="deskc", description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=None, help="folder that holds product/ (default: cwd)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the board in this terminal")
    serve.add_argument("--port", type=int, default=None, help="default: one port per folder")
    mcp = sub.add_parser(
        "mcp", help="serve the agent's tools over MCP (stdio) and make sure the board runs"
    )
    mcp.add_argument("--port", type=int, default=None, help="port for a new board")
    mcp.add_argument("--no-board", action="store_true", help="serve only the tools")
    open_ = sub.add_parser("open", help="start the board if needed and open it in a browser")
    open_.add_argument("--no-browser", action="store_true", help="only print the address")
    sub.add_parser("stop", help="stop the board of this folder")
    sub.add_parser("install", help="add deskc to .mcp.json in the root folder")
    args = parser.parse_args(argv)

    root = (args.root or Path(os.environ.get("DESKC_ROOT", Path.cwd()))).resolve()
    # The store reads its root when it is first imported, so set it before any import of it.
    os.environ["DESKC_ROOT"] = str(root)
    if args.command == "install":
        from deskc.install import install

        try:
            path, changed = install(root)
        except ValueError as exc:
            parser.exit(1, f"deskc: {exc}\n")
        sys.stdout.write(f"{'added deskc to' if changed else 'deskc is already in'} {path}\n")
        if changed:
            sys.stdout.write("Restart your agent. Its tools start the board.\n")
        return
    if args.command in ("open", "stop"):
        _open_or_stop(args.command, root, no_browser=getattr(args, "no_browser", False))
        return

    from deskc.log import setup

    setup()
    if args.command == "serve":
        from deskc.server import serve as run_server

        run_server(args.port)
    else:
        from deskc.mcp_server import run

        run(args.port, keep=not args.no_board)


def _open_or_stop(command: str, root: Path, *, no_browser: bool) -> None:
    """Handle ``deskc open`` and ``deskc stop``."""
    from deskc import board

    if command == "stop":
        stopped = board.stop(root)
        sys.stdout.write("stopped the board\n" if stopped else "no board is running\n")
        return
    try:
        running = board.ensure(root)
    except (TimeoutError, OSError) as exc:
        sys.exit(f"deskc: {exc}")
    sys.stdout.write(f"{running.url}\nlog: {board.log_path(root)}\n")
    if not no_browser:
        webbrowser.open(running.url)
