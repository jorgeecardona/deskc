"""The component catalog: settings, the story list, story options, and the start command."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from deskc import catalog, mcp_server
from deskc.catalog import CatalogConfig
from deskc.cli import main
from deskc.store import Project

INDEX = {
    "v": 5,
    "entries": {
        "button--primary": {
            "id": "button--primary",
            "type": "story",
            "title": "Components/Button",
            "name": "Primary",
            "importPath": "./src/Button.stories.tsx",
            "componentPath": "./src/Button.tsx",
        },
        "button--docs": {"id": "button--docs", "type": "docs", "title": "Components/Button"},
        "card--basic": {"id": "card--basic", "type": "story", "title": "Card", "name": "Basic"},
    },
}


class Index(BaseHTTPRequestHandler):
    """A stand-in for Storybook: it answers ``/index.json`` only."""

    def do_GET(self) -> None:
        body = json.dumps(INDEX).encode()
        self.send_response(200 if self.path == "/index.json" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture
def storybook() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), Index)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def closed_port_url() -> str:
    server = HTTPServer(("127.0.0.1", 0), Index)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    server.server_close()
    return url


def everything_installed(name: str) -> str:
    return f"/bin/{name}"


def nothing_installed(name: str) -> None:
    return None


def project(tmp_path: Path, url: str, **extra: str) -> Project:
    catalog.save_config(tmp_path, CatalogConfig(url, **extra))
    mcp_server.configure(tmp_path)
    return mcp_server.SESSION.project


def test_the_settings_round_trip_and_keep_other_keys(tmp_path: Path) -> None:
    path = catalog.config_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("other: 1\n")
    catalog.save_config(tmp_path, CatalogConfig("http://localhost:6006/", "apps/web", "pnpm"))
    assert catalog.load_config(tmp_path) == CatalogConfig(
        "http://localhost:6006", "apps/web", "pnpm"
    )
    assert "other: 1" in path.read_text()


def test_no_settings_file_means_no_catalog(tmp_path: Path) -> None:
    assert catalog.load_config(tmp_path) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://192.168.1.5:6006",
        "ftp://localhost:6006",
        "http://localhost:6006/some/path",
    ],
)
def test_the_catalog_must_be_a_loopback_address_with_no_path(url: str) -> None:
    with pytest.raises(ValueError, match="catalog url"):
        catalog.check_url(url)


def test_the_catalog_cannot_use_the_hub_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESKC_PORT", "8765")
    with pytest.raises(ValueError, match="hub's port"):
        catalog.check_url("http://localhost:8765")


def test_stories_are_read_from_index_json_and_docs_pages_are_skipped(storybook: str) -> None:
    stories = catalog.fetch_stories(CatalogConfig(storybook))
    assert [s.id for s in stories] == ["button--primary", "card--basic"]
    assert stories[0].component_path == "./src/Button.tsx"


def test_a_stopped_catalog_raises_connection_error() -> None:
    with pytest.raises(ConnectionError, match="does not answer"):
        catalog.fetch_stories(CatalogConfig(closed_port_url()))


def test_a_story_option_has_a_story_and_no_file(tmp_path: Path, storybook: str) -> None:
    proj = project(tmp_path, storybook)
    mcp_server.propose_story_option("btn", "a", "button--primary", "the real one", view="web:/")
    option = proj.load_designs()[0].options[0]
    assert (option.story, option.file, option.state) == ("button--primary", "", "proposed")
    assert not list(proj.designs.glob("btn/*"))


def test_an_unknown_story_is_refused_with_a_pointer_to_list_stories(
    tmp_path: Path, storybook: str
) -> None:
    project(tmp_path, storybook)
    with pytest.raises(ValueError, match="list_stories"):
        mcp_server.propose_story_option("btn", "a", "nope--none", "n", view="web:/")


def test_a_story_is_accepted_while_the_catalog_is_stopped(tmp_path: Path) -> None:
    proj = project(tmp_path, closed_port_url())
    mcp_server.propose_story_option("btn", "a", "button--primary", "n", view="web:/")
    assert proj.load_designs()[0].options[0].story == "button--primary"


def test_replacing_a_story_option_keeps_its_place_and_state(tmp_path: Path, storybook: str) -> None:
    proj = project(tmp_path, storybook)
    mcp_server.propose_story_option("btn", "a", "button--primary", "n", view="web:/")
    proj.move_option("btn", "a", 10, 20)
    proj.choose("btn", "a")
    mcp_server.propose_story_option("btn", "a", "card--basic", "n2")
    option = proj.load_designs()[0].options[0]
    assert (option.story, option.x, option.y, option.state) == ("card--basic", 10, 20, "chosen")


def test_a_bad_story_id_is_refused(tmp_path: Path) -> None:
    proj = Project("p", tmp_path)
    with pytest.raises(ValueError, match="story id"):
        proj.propose_story_option("btn", "a", "../x", "n", view="web:/")


def test_patch_option_refuses_a_story_option(tmp_path: Path, storybook: str) -> None:
    proj = project(tmp_path, storybook)
    mcp_server.propose_story_option("btn", "a", "button--primary", "n", view="web:/")
    with pytest.raises(ValueError, match="catalog story"):
        proj.patch_option("btn", "a", "x", "y")


def test_list_stories_filters_by_text(tmp_path: Path, storybook: str) -> None:
    project(tmp_path, storybook)
    found = mcp_server.list_stories("card")
    assert (found["total"], found["matching"]) == (2, 1)
    assert found["stories"][0]["id"] == "card--basic"


def test_list_stories_without_a_catalog_says_how_to_set_one(tmp_path: Path) -> None:
    (tmp_path / "apps" / "web" / ".storybook").mkdir(parents=True)
    mcp_server.configure(tmp_path)
    with pytest.raises(ValueError, match=r"deskc catalog --url .*apps/web"):
        mcp_server.list_stories()


def test_list_stories_with_a_stopped_catalog_gives_the_start_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "apps" / "web"
    app.mkdir(parents=True)
    (app / "package.json").write_text('{"scripts": {"storybook": "storybook dev"}}')
    (app / "pnpm-lock.yaml").write_text("")
    monkeypatch.setattr(catalog.shutil, "which", everything_installed)
    project(tmp_path, closed_port_url(), dir="apps/web")
    with pytest.raises(ValueError, match=r"cd apps/web && pnpm run storybook"):
        mcp_server.list_stories()


def test_the_manager_comes_from_the_lockfile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "package.json").write_text('{"scripts": {"storybook": "x"}}')
    (tmp_path / "bun.lock").write_text("")
    monkeypatch.setattr(catalog.shutil, "which", everything_installed)
    runtime = catalog.detect_runtime(tmp_path, CatalogConfig("http://localhost:6006"))
    assert (runtime.manager, runtime.command) == ("bun", "bun run storybook")


def test_two_lockfiles_are_not_guessed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "package.json").write_text('{"scripts": {"storybook": "x"}}')
    (tmp_path / "bun.lock").write_text("")
    (tmp_path / "package-lock.json").write_text("{}")
    monkeypatch.setattr(catalog.shutil, "which", everything_installed)
    runtime = catalog.detect_runtime(tmp_path, CatalogConfig("http://localhost:6006"))
    assert runtime.command is None
    assert "--manager" in (runtime.problem or "")


def test_the_chosen_manager_wins_over_the_lockfiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "package.json").write_text('{"scripts": {"storybook": "x"}}')
    (tmp_path / "bun.lock").write_text("")
    (tmp_path / "package-lock.json").write_text("{}")
    monkeypatch.setattr(catalog.shutil, "which", everything_installed)
    config = CatalogConfig("http://localhost:6006", manager="npm")
    assert catalog.detect_runtime(tmp_path, config).command == "npm run storybook"


def test_a_missing_node_is_reported_and_nothing_is_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog.shutil, "which", nothing_installed)
    runtime = catalog.detect_runtime(tmp_path, CatalogConfig("http://localhost:6006"))
    assert runtime.node is None
    assert runtime.command is None
    assert "Node is not on PATH" in (runtime.problem or "")


def test_the_command_line_finds_the_config_and_saves_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "web" / ".storybook").mkdir(parents=True)
    main(["--root", str(tmp_path), "catalog"])
    assert "deskc catalog --url http://localhost:6006 --dir web" in capsys.readouterr().out
    main(["--root", str(tmp_path), "catalog", "--url", "http://localhost:6006", "--dir", "web"])
    out = capsys.readouterr().out
    assert "saved" in out
    assert "catalog: http://localhost:6006" in out
    assert catalog.load_config(tmp_path) == CatalogConfig("http://localhost:6006", "web")


def test_the_command_line_reports_a_running_catalog(
    tmp_path: Path, storybook: str, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--root", str(tmp_path), "catalog", "--url", storybook])
    assert "running, 2 stories" in capsys.readouterr().out
