"""The ``deskc`` command: the hub, the agent's tools, and a few helpers."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from deskc import __version__


def project_root(given: Path | None) -> Path:
    """The project root: ``--root``, else ``DESKC_ROOT``, else found from the current folder."""
    from deskc.projects import find_root

    if given is not None:
        return given.resolve()
    env = os.environ.get("DESKC_ROOT")
    return Path(env).resolve() if env else find_root(Path.cwd())


def main(argv: list[str] | None = None) -> None:
    """Run a ``deskc`` subcommand."""
    parser = argparse.ArgumentParser(prog="deskc", description=__doc__)
    parser.add_argument("--version", action="version", version=f"deskc {__version__}")
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="project folder (default: the nearest folder above here with product/ or .git)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the hub in this terminal")
    mcp = sub.add_parser(
        "mcp", help="serve the agent's tools over MCP (stdio) and make sure the hub runs"
    )
    mcp.add_argument("--no-board", action="store_true", help="serve only the tools")
    open_ = sub.add_parser("open", help="start the hub, add this project, and open its board")
    open_.add_argument("--no-browser", action="store_true", help="only print the address")
    sub.add_parser("stop", help="stop the hub (every board)")
    forget = sub.add_parser("forget", help="remove a project from the hub's list")
    forget.add_argument("name", nargs="?", help="default: the project of this folder")
    sub.add_parser("install", help="add deskc to .mcp.json in the project folder")
    args = parser.parse_args(argv)

    root = project_root(args.root)
    if args.command == "install":
        from deskc.install import install

        try:
            path, changed = install(root)
        except ValueError as exc:
            parser.exit(1, f"deskc: {exc}\n")
        sys.stdout.write(f"{'added deskc to' if changed else 'deskc is already in'} {path}\n")
        if changed:
            sys.stdout.write("Restart your agent. Its tools start the hub.\n")
        return
    if args.command in ("open", "stop", "forget"):
        _hub_command(args.command, root, args)
        return

    from deskc.log import setup

    setup()
    if args.command == "serve":
        from deskc import hub
        from deskc.server import serve

        serve(hub.port())
    else:
        from deskc.mcp_server import run

        run(root, keep=not args.no_board)


def _hub_command(command: str, root: Path, args: argparse.Namespace) -> None:
    """Handle ``deskc open``, ``deskc stop`` and ``deskc forget``."""
    from deskc import hub
    from deskc.projects import slugify

    if command == "stop":
        sys.stdout.write("stopped the hub\n" if hub.stop() else "no hub is running\n")
        return
    if command == "forget":
        name = args.name or slugify(root.name)
        sys.stdout.write(f"forgot {name}\n" if hub.forget(name) else f"no project {name}\n")
        return
    try:
        registration = hub.register(root)
    except (TimeoutError, OSError, ValueError) as exc:
        sys.exit(f"deskc: {exc}")
    sys.stdout.write(
        f"{registration.url}\nall boards: {registration.home}\nlog: {hub.log_path()}\n"
    )
    if not args.no_browser:
        webbrowser.open(registration.url)
