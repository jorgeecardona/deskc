"""The ``deskc`` command: the hub, the agent's tools, and a few helpers."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from deskc import __version__

if TYPE_CHECKING:
    from deskc import catalog, hub


def project_root(given: Path | None) -> Path:
    """The project root: ``--root``, else ``DESKC_ROOT``, else found from the current folder."""
    from deskc.projects import find_root

    if given is not None:
        return given.resolve()
    env = os.environ.get("DESKC_ROOT")
    return Path(env).resolve() if env else find_root(Path.cwd())


def _install_command(parser: argparse.ArgumentParser, root: Path, *, project: bool) -> None:
    from deskc.install import install, install_user, project_files

    try:
        if project:
            path, changed = install(root)
            sys.stdout.write(f"{'added deskc to' if changed else 'deskc is already in'} {path}\n")
        else:
            install_user()
            changed = True
            sys.stdout.write("added deskc to Claude Code, for all your projects\n")
            for path in project_files(root):
                sys.stdout.write(
                    f"{path} also lists deskc. Claude Code uses that one and asks about it: "
                    "remove deskc from the file to stop the question.\n"
                )
    except ValueError as exc:
        parser.exit(1, f"deskc: {exc}\n")
    if changed:
        sys.stdout.write("Restart your agent. Its tools start the hub.\n")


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
    sub.add_parser("start", help="start the hub in the background: no browser, no project needed")
    sub.add_parser("stop", help="stop the hub (every board)")
    sub.add_parser("restart", help="stop the hub and start it again, with the installed deskc")
    forget = sub.add_parser("forget", help="remove a project from the hub's list")
    forget.add_argument("name", nargs="?", help="default: the project of this folder")
    setup_parser = sub.add_parser("install", help="add deskc to Claude Code, for all projects")
    setup_parser.add_argument(
        "--project",
        action="store_true",
        help="write .mcp.json in the project folder instead (Claude Code asks before using it)",
    )
    export = sub.add_parser(
        "export", help="save a document as a PDF file (needs Chrome, Chromium or Edge)"
    )
    export.add_argument("document", help="the slug of the document, or the path of its file")
    export.add_argument("-o", "--output", help="the PDF file, or a folder (default: <slug>.pdf)")
    export.add_argument("--paper", choices=("a4", "letter"), default="a4")
    export.add_argument("--style", choices=("sans", "serif", "editorial"), help="the reading style")
    cat = sub.add_parser(
        "catalog", help="show or set the project's component catalog (a running Storybook)"
    )
    cat.add_argument("--url", help="where the catalog runs, for example http://localhost:6006")
    cat.add_argument("--dir", help="folder with the Storybook config, relative to the project")
    cat.add_argument(
        "--manager", choices=("npm", "pnpm", "yarn", "bun"), help="the package manager"
    )
    _add_config_parser(sub.add_parser)
    args = parser.parse_args(argv)

    if args.command in ("config", "env"):
        (_config_command if args.command == "config" else _env_command)(parser, args)
        return
    if args.command == "start":
        _start_command()
        return
    root = project_root(args.root)
    if args.command == "install":
        _install_command(parser, root, project=args.project)
        return
    if args.command == "catalog":
        _catalog_command(root, args)
        return
    if args.command == "export":
        _export_command(root, args)
        return
    if args.command in ("open", "stop", "restart", "forget"):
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


def _add_config_parser(add_parser: Callable[..., argparse.ArgumentParser]) -> None:
    settings = add_parser("config", help="show your own settings (~/.config/deskc/config.toml)")
    settings.add_argument("action", choices=("get", "check", "list"))
    settings.add_argument(
        "name",
        nargs="?",
        help="for get: anthropic_api_key_path, model.default, model.<task> or a NAME",
    )
    env = add_parser("env", help="run a tool with the keys of ~/.config/deskc/env")
    env.add_argument("action", choices=("run",))
    env.add_argument("tool", nargs=argparse.REMAINDER, help="-- tool and its arguments")


def _config_command(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Handle ``deskc config get|check|list``. No value is ever read into output."""
    from deskc import config

    try:
        if args.action == "list":
            names = config.env_names()
            if config.anthropic_api_key_path() is not None:
                names.append(config.KEY_FILE)
            names += [f"model.{k} = {v}" for k, v in config.model_settings().items()]
            sys.stdout.write("".join(f"{name}\n" for name in names))
            return
        if args.action == "get":
            _config_get(parser, args.name)
            return
        _config_check()
    except config.SettingsError as exc:
        if args.action == "check":
            sys.stdout.write(f"problem   {exc}\n")
            raise SystemExit(1) from None
        parser.exit(1, f"deskc: {exc}\n")


def _config_get(parser: argparse.ArgumentParser, name: str | None) -> None:
    from deskc import config

    if name == "anthropic_api_key_path":
        path = config.anthropic_api_key_path()
        if path is None:
            parser.exit(1, f"deskc: {config.KEY_FILE} is not set in {config.toml_path()}\n")
        sys.stdout.write(f"{path}\n")
        return
    if name is not None and name.startswith("model."):
        value = config.model_settings().get(name.removeprefix("model."))
        if value is None:
            parser.exit(1, f"deskc: {name} is not set in {config.toml_path()}\n")
        sys.stdout.write(f"{value}\n")
        return
    if name is None or not config.ENV_NAME.fullmatch(name):
        parser.error(
            "config get takes anthropic_api_key_path, model.default, model.<task> "
            "or a NAME such as ANTHROPIC_API_KEY"
        )
    is_set = name in config.env_names()
    sys.stdout.write("set\n" if is_set else "not set\n")
    if not is_set:
        raise SystemExit(1)


def _config_check() -> None:
    from deskc import config

    path = config.anthropic_api_key_path()
    lines = [f"settings  {config.toml_path()}"]
    if path is None:
        lines.append("key file  not set")
    else:
        lines.append(f"key file  {path} (exists, only you can access it)")
    names = config.env_names()
    if config.env_path().exists():
        lines.append(f"env file  {config.env_path()} ({len(names)} names, only you can access it)")
    else:
        lines.append(f"env file  {config.env_path()} (not found)")
    for task, model_id in config.model_settings().items():
        lines.append(f"model     {task} = {model_id}")
        config.warn_unknown_model(model_id)
    if path is not None and config.API_KEY_ENV in names:
        lines.append(f"note      {config.API_KEY_ENV} is in the env file: the env file wins")
    sys.stdout.write("\n".join(lines) + "\n")


def _env_command(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Handle ``deskc env run -- cmd``: replace this process with cmd, plus the env file."""
    import os

    from deskc import config

    command: list[str] = args.tool
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("env run needs a command after --, for example: deskc env run -- mytool")
    try:
        environment = config.run_environment()
    except config.SettingsError as exc:
        parser.exit(1, f"deskc: {exc}\n")
    sys.stdout.flush()
    try:
        os.execvpe(command[0], command, environment)  # noqa: S606
    except OSError as exc:
        parser.exit(127, f"deskc: cannot run {command[0]}: {exc.__class__.__name__}\n")


def _start_command() -> None:
    """Handle ``deskc start``: start the hub, or say that one already runs."""
    from deskc import hub

    before = hub.running()
    try:
        after = hub.ensure_hub()
    except (TimeoutError, OSError) as exc:
        sys.exit(f"deskc: {exc}")
    # A hub older than this deskc is replaced by ensure_hub: then it has a new pid.
    what = "a hub already runs" if before and before.pid == after.pid else "started the hub"
    sys.stdout.write(
        f"{what}, deskc {after.version}, pid {after.pid}\n{hub.home_url(after.port)}\n"
    )


def _hub_command(command: str, root: Path, args: argparse.Namespace) -> None:
    """Handle ``deskc open``, ``stop``, ``restart`` and ``forget``."""
    from deskc import hub
    from deskc.projects import slugify

    if command == "stop":
        sys.stdout.write("stopped the hub\n" if hub.stop() else "no hub is running\n")
        return
    if command == "restart":
        before = hub.running()
        try:
            after = hub.restart()
        except (TimeoutError, OSError) as exc:
            sys.exit(f"deskc: {exc}")
        sys.stdout.write(restart_report(before, after, hub.roster(after)))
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


def restart_report(before: hub.Hub | None, after: hub.Hub, roster: hub.Roster) -> str:
    """The text of ``deskc restart``: the version change, the address, each project, the files."""
    from deskc import events, hub

    projects = roster.projects
    was = f" (was {before.version})" if before else " (no hub was running)"
    lines = [
        f"restarted the hub, deskc {after.version}{was}, pid {after.pid}",
        hub.home_url(after.port),
        "",
        f"{len(projects)} project{'' if len(projects) == 1 else 's'}",
    ]
    width = max((len(p.name) for p in projects), default=0)
    for p in projects:
        what = (
            "folder is missing"
            if p.missing
            else f"{p.documents} document{'' if p.documents == 1 else 's'}, "
            f"{p.designs} design{'' if p.designs == 1 else 's'}"
        )
        lines.append(f"  {p.name.ljust(width)}  {what.ljust(22)}  {p.url}")
        lines.append(f"  {' ' * width}  {p.root}")
        if p.problem:
            lines.append(f"  {' ' * width}  problem in deskc.toml: {p.problem}")
    if roster.dropped:
        lines += ["", f"left out, nothing in them: {', '.join(roster.dropped)}"]
    try:
        command = events.load_command()
        wake = f"on_event runs {command[0]}" if command else "no on_event command"
    except ValueError as exc:
        wake = f"on_event is wrong: {exc}"
    lines += ["", f"log     {hub.log_path()}", f"config  {events.config_path()} ({wake})"]
    return "\n".join(lines) + "\n"


def _export_command(root: Path, args: argparse.Namespace) -> None:
    """Handle ``deskc export``: ask the hub for the PDF and write the file."""
    from deskc import hub
    from deskc.export import ExportError, export_path, export_slug
    from deskc.store import Project

    try:
        registration = hub.register(root)
        slug = export_slug(Project(registration.name, root), args.document)
        data = hub.export_pdf(registration.name, slug, paper=args.paper, style=args.style)
        target = export_path(slug, args.output)
        target.write_bytes(data)
    except (ExportError, ValueError, OSError, TimeoutError) as exc:
        sys.exit(f"deskc: {exc}")
    sys.stdout.write(f"{target} ({len(data) // 1024} KB)\n")


def _catalog_command(root: Path, args: argparse.Namespace) -> None:
    """Handle ``deskc catalog``: save the settings if given, then report the state."""
    from deskc import catalog

    try:
        current = catalog.load_config(root)
        if args.url or args.dir or args.manager:
            url = args.url or (current.url if current else None)
            if url is None:
                sys.exit("deskc: pass --url, for example --url http://localhost:6006")
            catalog.save_config(
                root,
                catalog.CatalogConfig(
                    url,
                    args.dir or (current.dir if current else None),
                    args.manager or (current.manager if current else None),
                ),
            )
            sys.stdout.write(f"saved {catalog.config_path(root)}\n")
        state = catalog.status(root)
    except ValueError as exc:
        sys.exit(f"deskc: {exc}")
    sys.stdout.write(_catalog_report(state))


def _catalog_report(state: "catalog.Status") -> str:  # noqa: UP037
    """The text of ``deskc catalog``: one fact per line, and the exact command to run."""
    if state.config is None:
        lines = ["no catalog is set for this project"]
        if state.suggested_dir:
            lines.append(f"found a Storybook config in: {state.suggested_dir}")
            lines.append(
                f"set it with: deskc catalog --url http://localhost:6006 --dir {state.suggested_dir}"
            )
        else:
            lines.append("set it with: deskc catalog --url http://localhost:6006 --dir <folder>")
        return "\n".join(lines) + "\n"
    lines = [f"catalog: {state.config.url}"]
    if state.running:
        lines.append(f"running, {state.stories} stories")
        return "\n".join(lines) + "\n"
    lines.append("not running")
    runtime = state.runtime
    if runtime is not None:
        lines.append(f"node: {runtime.node or 'not found'}")
        lines.append(f"package manager: {runtime.manager or 'not chosen'}")
        lines.append(
            f"start it with: {runtime.command}" if runtime.command else str(runtime.problem)
        )
    return "\n".join(lines) + "\n"
