"""The ``deskc`` command: ``deskc serve`` (the board page) and ``deskc mcp`` (the agent's tools)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    """Run a ``deskc`` subcommand."""
    parser = argparse.ArgumentParser(prog="deskc", description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=None, help="folder that holds product/ (default: cwd)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="serve the board in a browser")
    serve.add_argument("--port", type=int, default=8765)
    mcp = sub.add_parser(
        "mcp", help="serve the agent's tools over MCP (stdio) and start the board in the background"
    )
    mcp.add_argument("--port", type=int, default=8765, help="port of the board")
    mcp.add_argument("--no-board", action="store_true", help="serve only the tools")
    args = parser.parse_args(argv)

    # The store reads its root when it is first imported, so set it before the import below.
    if args.root is not None:
        os.environ["DESKC_ROOT"] = str(args.root.resolve())
    if args.command == "serve":
        from deskc.server import serve as run_server

        run_server(args.port)
    else:
        from deskc.mcp_server import run

        if not args.no_board:
            from deskc.server import start

            # stdout is the MCP channel, so the board URL goes to stderr.
            if start(args.port) is not None:
                sys.stderr.write(f"deskc board: http://127.0.0.1:{args.port}\n")
        run()
