"""The hub is its own process: it starts once, stays up, is found again, and upgrades itself."""

import http.client
import json
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from deskc import hub


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def running_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("DESKC_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("DESKC_PORT", str(free_port()))
    yield tmp_path
    hub.stop()


def make_project(parent: Path, name: str) -> Path:
    folder = parent / name
    (folder / "product").mkdir(parents=True)
    return folder


def test_ensure_hub_starts_one_hub_and_reuses_it(running_env: Path) -> None:
    first = hub.ensure_hub()
    assert hub.ensure_hub() == first
    assert first.port == hub.port()
    assert hub.log_path().exists()


def test_register_gives_a_stable_name_and_address(running_env: Path) -> None:
    folder = make_project(running_env, "shop")
    one = hub.register(folder)
    two = hub.register(folder)
    assert one == two
    assert one.name == "shop"
    assert one.url == f"http://shop.localhost:{hub.port()}/"
    assert one.home == f"http://localhost:{hub.port()}/"
    other = hub.register(make_project(running_env / "other", "shop"))
    assert other.name == "other-shop"


def test_a_stopped_hub_is_started_again_with_the_same_names(running_env: Path) -> None:
    folder = make_project(running_env, "shop")
    first = hub.register(folder)
    assert hub.stop()
    assert not hub.stop()
    assert hub.register(folder) == first


def test_tell_reaches_the_board_and_is_silent_when_there_is_no_hub(running_env: Path) -> None:
    message = {"id": "a", "name": "n", "color": "#000", "action": "x", "target": None}
    hub.tell("shop", message)  # no hub yet: nothing happens, nothing raises
    registration = hub.register(make_project(running_env, "shop"))
    hub.tell(registration.name, message)
    connection = http.client.HTTPConnection("127.0.0.1", hub.port(), timeout=3)
    connection.request("GET", "/events", headers={"Host": f"shop.localhost:{hub.port()}"})
    reply = connection.getresponse()
    assert '"type": "hello"' in reply.fp.readline().decode()  # pyright: ignore[reportOptionalMemberAccess]
    reply.fp.readline()  # blank separator between SSE messages  # pyright: ignore[reportOptionalMemberAccess]
    assert '"type": "agent"' in reply.fp.readline().decode()  # pyright: ignore[reportOptionalMemberAccess]
    connection.close()


def test_a_hub_older_than_this_deskc_is_restarted(running_env: Path) -> None:
    first = hub.ensure_hub()
    hub.write(hub.Hub(first.pid, first.port, "0.0.1"))
    second = hub.ensure_hub()
    assert second.pid != first.pid
    assert second.version == hub.__version__


def test_a_newer_hub_is_left_alone(running_env: Path) -> None:
    first = hub.ensure_hub()
    newer = hub.Hub(first.pid, first.port, "99.0.0")
    hub.write(newer)
    assert hub.ensure_hub() == newer


def test_a_port_held_by_another_program_is_reported(running_env: Path) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", hub.port()))
        other.listen()
        with pytest.raises(OSError, match="used by another program"):
            hub.ensure_hub()


def test_forget_removes_a_project_from_the_list(running_env: Path) -> None:
    hub.register(make_project(running_env, "shop"))
    assert hub.forget("shop")
    assert not hub.forget("shop")


def test_the_per_folder_boards_of_old_versions_are_retired(running_env: Path) -> None:
    root = str(running_env / "old")

    class OldBoard(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = json.dumps({"root": root}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            del format, args

    server = HTTPServer(("127.0.0.1", 0), OldBoard)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    state = hub.state_dir()
    state.mkdir(parents=True)
    old_file = state / "0123456789.json"
    old = {"root": root, "port": server.server_address[1], "pid": process.pid, "version": "0.1.9"}
    old_file.write_text(json.dumps(old))
    try:
        hub.retire_old_boards()
        assert process.wait(timeout=5) != 0  # it was signalled
        assert not old_file.exists()
    finally:
        process.kill()
        server.shutdown()
        server.server_close()


def test_restart_gives_a_new_hub_and_keeps_the_projects(running_env: Path) -> None:
    folder = make_project(running_env, "shop")
    first = hub.register(folder)
    before = hub.read()
    assert before is not None
    after = hub.restart()
    assert after.pid != before.pid
    assert hub.register(folder) == first


def test_restart_starts_a_hub_when_none_runs(running_env: Path) -> None:
    assert not hub.stop()
    assert hub.restart().port == hub.port()


def test_the_restart_command_says_which_version_runs(
    running_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from deskc.cli import main

    main(["--root", str(make_project(running_env, "shop")), "restart"])
    out = capsys.readouterr().out
    assert f"restarted the hub, deskc {hub.__version__}" in out
    assert f"http://localhost:{hub.port()}/" in out


def next_patch() -> str:
    """The version one patch after the running one."""
    major, minor, patch = hub.__version__.split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


@pytest.mark.parametrize(
    ("installed", "upgraded"),
    [("99.0.0", True), (hub.__version__, False), ("0.0.1", False), (next_patch(), True)],
)
def test_only_a_newer_install_counts_as_an_upgrade(
    installed: str,
    upgraded: bool,  # noqa: FBT001
) -> None:
    assert hub.is_upgraded(installed) is upgraded


def test_versions_are_compared_as_numbers_not_as_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub, "__version__", "0.1.99")
    assert hub.is_upgraded("0.1.100")
    assert not hub.is_upgraded("0.1.98")


class FakeServer:
    def __init__(self) -> None:
        self.stopped = threading.Event()

    def shutdown(self) -> None:
        self.stopped.set()


def test_a_hub_stops_itself_when_a_newer_deskc_is_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deskc.server import watch_upgrade

    monkeypatch.setattr(hub, "installed_version", lambda: "99.0.0")
    server, upgraded = FakeServer(), threading.Event()
    watch_upgrade(server, upgraded, 0.01)  # pyright: ignore[reportArgumentType]
    assert upgraded.is_set()
    assert server.stopped.is_set()


def test_a_hub_with_the_installed_version_keeps_running(monkeypatch: pytest.MonkeyPatch) -> None:
    from deskc.server import watch_upgrade

    monkeypatch.setattr(hub, "installed_version", lambda: hub.__version__)
    server, upgraded = FakeServer(), threading.Event()
    thread = threading.Thread(target=watch_upgrade, args=(server, upgraded, 0.01), daemon=True)
    thread.start()
    time.sleep(0.15)
    assert not server.stopped.is_set()
    upgraded.set()  # lets the watcher end
    thread.join(1)


def test_the_restart_command_lists_the_projects_and_the_files(
    running_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from deskc.cli import main

    folder = make_project(running_env, "shop")
    (folder / "product" / "docs").mkdir()
    (folder / "product" / "docs" / "plan.md").write_text("# Plan\n")
    (folder / "deskc.toml").write_text("[[space]]\nname = 'Bad Name'\npath = 'docs'\n")
    hub.register(folder)
    main(["--root", str(folder), "restart"])
    out = capsys.readouterr().out
    assert "(was " in out
    assert "1 project\n" in out
    assert "1 document, 0 designs" in out
    assert f"http://shop.localhost:{hub.port()}/" in out
    assert str(folder) in out
    assert "problem in deskc.toml" in out
    assert f"log     {hub.log_path()}" in out
    assert "config  " in out


def test_therestart_report_says_when_no_hub_ran_and_when_a_folder_is_gone() -> None:
    from deskc.cli import restart_report

    after = hub.Hub(42, 8765, "0.1.77")
    gone = hub.ProjectInfo(
        "old", "http://old.localhost:8765/", "/nowhere", 0, 0, missing=True, problem=None
    )
    text = restart_report(None, after, hub.Roster((gone,), ("empty",)))
    assert text.startswith("restarted the hub, deskc 0.1.77 (no hub was running), pid 42\n")
    assert "folder is missing" in text
    assert "left out, nothing in them: empty" in text


def bare_folder(parent: Path) -> Path:
    """A folder that is not a project: no ``product/``, no ``.git``, no ``deskc.toml``."""
    folder = parent / "bare"
    folder.mkdir()
    return folder


def test_start_leaves_a_hub_running_and_prints_the_address(running_env: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "deskc", "start"],
        cwd=bare_folder(running_env),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(f"started the hub, deskc {hub.__version__}, pid ")
    assert f"http://localhost:{hub.port()}/\n" in done.stdout
    assert hub.running() is not None  # the command has ended, the hub has not


def test_start_opens_no_browser_and_adds_no_project(
    running_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deskc.cli import main

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    monkeypatch.chdir(bare_folder(running_env))
    main(["start"])
    found = hub.running()
    assert found is not None
    assert opened == []
    assert hub.roster(found) == hub.Roster()


def test_start_works_in_a_folder_with_a_file_named_like_a_python_module(
    running_env: Path,
) -> None:
    folder = bare_folder(running_env)
    (folder / "queue.py").write_text(
        "raise RuntimeError('the hub imported a file of the folder')\n"
    )
    done = subprocess.run(
        [sys.executable, "-P", "-m", "deskc", "start"],  # -P: like the installed `deskc` script
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_start_says_that_a_hub_already_runs(
    running_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from deskc.cli import main

    first = hub.ensure_hub()
    main(["start"])  # returns, so the exit code is 0
    assert capsys.readouterr().out == (
        f"a hub already runs, deskc {first.version}, pid {first.pid}\n"
        f"http://localhost:{first.port}/\n"
    )
    assert hub.running() == first


def test_start_reports_a_taken_port_in_one_line(running_env: Path) -> None:
    from deskc.cli import main

    with socket.socket() as other:
        other.bind(("127.0.0.1", hub.port()))
        other.listen()
        with pytest.raises(SystemExit) as stopped:
            main(["start"])
    message = str(stopped.value.code)
    assert message.startswith(f"deskc: port {hub.port()} is used by another program")
    assert "\n" not in message


def test_start_reports_a_hub_that_does_not_answer_in_one_line(
    running_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deskc.cli import main

    def spawn_nothing(hub_port: int) -> None:
        del hub_port

    monkeypatch.setattr(hub, "spawn", spawn_nothing)
    monkeypatch.setattr(hub, "START_SECONDS", 0.2)
    with pytest.raises(SystemExit) as stopped:
        main(["start"])
    message = str(stopped.value.code)
    assert message.startswith("deskc: the hub did not start in 0.2 s; see ")
    assert "\n" not in message


def test_the_help_lists_start_and_no_reload(capsys: pytest.CaptureFixture[str]) -> None:
    from deskc.cli import main

    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "start the hub in the background: no browser, no project needed" in " ".join(out.split())
    assert "reload" not in out
