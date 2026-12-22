"""Folders of documents found by themselves, and Add folder (DK-24)."""

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from deskc import discover
from deskc.addspace import add_space
from deskc.discover import parse_discover
from deskc.spaces import MAX_SPACES, ConfigError, layout, parse_config, parse_settings
from deskc.store import Project

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def git_init(root: Path) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # noqa: S603, S607


def put(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {path.stem}\n\ntext\n")


def found(root: Path) -> dict[str, str]:
    return {s.name: s.path for s in layout(root, fresh=True).found}


def test_a_folder_with_two_documents_is_found_and_named_by_its_path(tmp_path: Path) -> None:
    put(
        tmp_path,
        "docs/adr/0001.md",
        "docs/adr/0002.md",
        "notes/one.md",
        "README.md",
        "a.md",
        "b.md",
    )
    assert found(tmp_path) == {"docs-adr": "docs/adr"}  # one document, and the root, are not


def test_a_found_space_shows_read_only_documents_with_the_id_of_a_pin(tmp_path: Path) -> None:
    put(tmp_path, "docs/adr/0001.md", "docs/adr/0002.md")
    project = Project("shop", tmp_path)
    docs = {d.slug: d for d in project.load_documents()}
    assert set(docs) == {"docs-adr-0001", "docs-adr-0002"}
    assert docs["docs-adr-0001"].read_only
    assert project.spaces_info()["found"] == [
        {"name": "docs-adr", "path": "docs/adr", "include": ["*.md"], "recent": True}
    ]
    with pytest.raises(ValueError, match="read-only"):
        project.write_document("docs-adr-0001", "# New\n")
    add_space(tmp_path, "docs/adr", name="docs-adr")  # pin: same ids, now written
    assert {d.slug for d in Project("shop", tmp_path).load_documents()} == set(docs)
    assert Project("shop", tmp_path).spaces_info()["found"] == []


def test_every_kind_in_a_folder_shows(tmp_path: Path) -> None:
    put(tmp_path, "data/a.md", "data/b.csv", "data/c.csv")
    [space] = layout(tmp_path, fresh=True).found
    assert space.include == ("*.csv", "*.md")
    assert {d.slug for d in Project("p", tmp_path).load_documents()} == {
        "data-a",
        "data-b",
        "data-c",
    }


def test_product_hidden_folders_and_noise_are_not_found(tmp_path: Path) -> None:
    for top in (
        "product/docs",
        ".github",
        "node_modules/x",
        ".venv/lib",
        "a/site-packages",
        "good",
    ):
        put(tmp_path, f"{top}/1.md", f"{top}/2.md")
    assert found(tmp_path) == {"good": "good"}


def test_a_symlink_folder_is_not_walked(tmp_path: Path) -> None:
    put(tmp_path, "real/1.md", "real/2.md")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert found(tmp_path) == {"real": "real"}


def test_the_walk_stops_at_depth_6(tmp_path: Path) -> None:
    put(
        tmp_path, "a/b/c/d/e/f/1.md", "a/b/c/d/e/f/2.md", "a/b/c/d/e/f/g/1.md", "a/b/c/d/e/f/g/2.md"
    )
    assert found(tmp_path) == {"a-b-c-d-e-f": "a/b/c/d/e/f"}


def test_the_walk_stops_at_the_limit_of_files_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(discover, "MAX_SEEN", 5)
    put(tmp_path, "a/1.md", "a/2.md", "a/3.md", "a/4.md", "a/5.md", "z/1.md", "z/2.md")
    assert set(found(tmp_path)) == {"a"}


@needs_git
def test_git_lists_files_and_respects_gitignore(tmp_path: Path) -> None:
    git_init(tmp_path)
    put(tmp_path, "docs/1.md", "docs/2.md", "logs/1.md", "logs/2.md", "keep/1.md", "keep/2.md")
    (tmp_path / ".gitignore").write_text("logs/\n")
    assert found(tmp_path) == {"docs": "docs", "keep": "keep"}


@needs_git
def test_git_variables_from_a_hook_do_not_hide_the_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git_init(tmp_path)
    put(tmp_path, "docs/1.md", "docs/2.md", "logs/1.md", "logs/2.md")
    (tmp_path / ".gitignore").write_text("logs/\n")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "no-such-git-dir"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "no-such-index"))
    assert found(tmp_path) == {"docs": "docs"}


@needs_git
def test_git_mode_is_used_in_a_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git_init(tmp_path)
    put(tmp_path, "docs/1.md", "docs/2.md")

    def no_walk(_root: Path) -> list[str]:
        raise AssertionError("walked")

    monkeypatch.setattr(discover, "_walk_files", no_walk)
    assert found(tmp_path) == {"docs": "docs"}


def test_a_written_space_wins_by_path_and_by_name(tmp_path: Path) -> None:
    put(tmp_path, "docs/adr/1.md", "docs/adr/2.md", "x/1.md", "x/2.md")
    (tmp_path / "deskc.toml").write_text(
        '[[space]]\nname = "decisions"\npath = "docs/adr"\n[[space]]\nname = "x"\npath = "other"\n'
    )
    assert found(tmp_path) == {}  # docs/adr is written, and "x" is a name in use
    docs = {d.slug for d in Project("p", tmp_path).load_documents()}
    assert docs == {"decisions-1", "decisions-2"}


def test_a_written_space_that_reads_the_folders_below_hides_the_found_ones(tmp_path: Path) -> None:
    put(tmp_path, "docs/g.md", "docs/h.md", "docs/adr/1.md", "docs/adr/2.md")
    (tmp_path / "deskc.toml").write_text(
        '[[space]]\nname = "all"\npath = "docs"\ninclude = "**/*.md"\n'
    )
    assert found(tmp_path) == {}


def test_the_list_is_full_at_20_with_the_written_first_then_most_files(tmp_path: Path) -> None:
    for n in range(25):
        put(tmp_path, *(f"f{n:02}/{i}.md" for i in range(2 + (n == 24) * 3)))
    config = "".join(f'[[space]]\nname = "w{n}"\npath = "w{n}"\n' for n in range(3))
    (tmp_path / "deskc.toml").write_text(config)
    lay = layout(tmp_path, fresh=True)
    assert len(lay.spaces) == MAX_SPACES
    assert [s.name for s in lay.spaces[:3]] == ["w0", "w1", "w2"]
    names = [s.name for s in lay.found]
    assert len(names) == MAX_SPACES - 3
    assert "f24" in names  # the biggest folder is kept
    assert names == sorted(names)  # shown by path
    assert "f20" not in names  # the last of the small ones, by path, is out


def test_discover_enabled_false_turns_the_search_off(tmp_path: Path) -> None:
    put(tmp_path, "docs/1.md", "docs/2.md")
    (tmp_path / "deskc.toml").write_text("[discover]\nenabled = false\n")
    assert found(tmp_path) == {}


def test_discover_ignore_hides_a_folder_and_the_ones_below(tmp_path: Path) -> None:
    put(tmp_path, "docs/trees/1.md", "docs/trees/2.md", "docs/trees/x/1.md", "docs/trees/x/2.md")
    put(tmp_path, "docs/ok/1.md", "docs/ok/2.md")
    (tmp_path / "deskc.toml").write_text('[discover]\nignore = ["docs/trees/"]\n')
    assert found(tmp_path) == {"docs-ok": "docs/ok"}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[discover]\nfind = true\n", "'find' is not a setting"),
        ('[discover]\nenabled = "yes"\n', "enabled is true or false"),
        ('[discover]\nignore = "docs"\n', "ignore is a list"),
        ('[discover]\nignore = ["../x"]\n', "inside the repository"),
        ("discover = 3\n", "discover must be a table"),
        ("[scan]\nx = 1\n", "Use \\[\\[space\\]\\], \\[lint\\] or \\[discover\\]"),
    ],
)
def test_a_wrong_discover_table_refuses_the_file(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_settings(text)


def test_discover_defaults_and_parse() -> None:
    assert parse_settings("").discover.enabled
    assert parse_discover({"ignore": ["a/b"]}).ignore == ("a/b",)


def test_a_mistake_in_the_file_shows_no_found_space(tmp_path: Path) -> None:
    put(tmp_path, "docs/1.md", "docs/2.md")
    (tmp_path / "deskc.toml").write_text("[discover]\nbad = 1\n")
    project = Project("p", tmp_path)
    assert project.load_documents() == []
    assert "bad" in (project.spaces_problem() or "")


def test_the_scan_is_kept_between_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(tmp_path, "docs/1.md", "docs/2.md")
    calls: list[int] = []
    real = discover._folders  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    def counted(root: Path, ignore: tuple[str, ...]) -> tuple[discover.Folder, ...]:
        calls.append(1)
        return real(root, ignore)

    monkeypatch.setattr(discover, "_folders", counted)
    discover.forget(tmp_path)
    project = Project("p", tmp_path)
    project.load_documents()
    project.load_documents()
    project.board_stamp()
    assert len(calls) == 1
    discover.forget(tmp_path)
    project.load_documents()
    assert len(calls) == 2


def test_a_folder_with_one_document_is_only_a_suggestion(tmp_path: Path) -> None:
    put(tmp_path, "solo/1.md")
    assert layout(tmp_path, fresh=True).suggest == ("solo",)


# ---------- Add folder ----------

CONFIG = '# my settings\n[lint]\nno-em-dash = "error"  # keep this comment\n'


def test_add_space_appends_a_block_and_keeps_the_file(tmp_path: Path) -> None:
    put(tmp_path, "docs/adr/1.md", "docs/adr/2.csv")
    (tmp_path / "deskc.toml").write_text(CONFIG)
    space = add_space(tmp_path, "docs/adr")
    text = (tmp_path / "deskc.toml").read_text()
    assert text.startswith(CONFIG)
    assert space.name == "docs-adr"
    assert tomllib.loads(text)["space"] == [
        {"name": "docs-adr", "path": "docs/adr", "include": ["*.csv", "*.md"]}
    ]
    assert parse_config(text)[0].include == ("*.csv", "*.md")


def test_add_space_creates_the_file_and_takes_a_name_and_a_pattern(tmp_path: Path) -> None:
    put(tmp_path, "docs/1.md", "docs/2.md")
    add_space(tmp_path, "docs", name="guide", include=["*.md"])
    text = (tmp_path / "deskc.toml").read_text()
    assert text == '[[space]]\nname = "guide"\npath = "docs"\ninclude = "*.md"\n'


def test_add_space_twice_keeps_both_blocks_and_refuses_a_repeat(tmp_path: Path) -> None:
    put(tmp_path, "a/1.md", "b/1.md", "c/1.md")
    (tmp_path / "deskc.toml").write_text("# no newline at the end")
    add_space(tmp_path, "a")
    add_space(tmp_path, "b")
    assert [s.name for s in parse_config((tmp_path / "deskc.toml").read_text())] == ["a", "b"]
    assert (tmp_path / "deskc.toml").read_text().startswith("# no newline at the end\n\n[[space]]")
    with pytest.raises(ConfigError, match="already a space"):
        add_space(tmp_path, "a")
    with pytest.raises(ConfigError, match="already named"):
        add_space(tmp_path, "c", name="a")


def test_add_space_keeps_windows_line_endings(tmp_path: Path) -> None:
    put(tmp_path, "a/1.md")
    (tmp_path / "deskc.toml").write_bytes(b"# x\r\n[lint]\r\n")
    add_space(tmp_path, "a")
    assert (tmp_path / "deskc.toml").read_bytes().startswith(b"# x\r\n[lint]\r\n")


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("../outside", "inside the repository"),
        ("/etc", "inside the repository"),
        (".", "repository root"),
        ("product/docs", "product/"),
        ("missing", "is not a folder"),
        ("empty", "holds no document"),
        ("link", "symlink"),
    ],
)
def test_add_space_refuses_a_path_that_is_not_a_folder_of_documents(
    tmp_path: Path, path: str, message: str
) -> None:
    repo = tmp_path / "repo"
    put(repo, "product/docs/1.md")
    (repo / "empty").mkdir()
    put(tmp_path, "out/1.md")
    (repo / "link").symlink_to(tmp_path / "out")
    with pytest.raises(ConfigError, match=message):
        add_space(repo, path)
    assert not (repo / "deskc.toml").exists()


def test_add_space_refuses_a_file_that_is_not_valid_toml_and_leaves_it(tmp_path: Path) -> None:
    put(tmp_path, "a/1.md")
    (tmp_path / "deskc.toml").write_text("[[space\nbroken")
    with pytest.raises(ConfigError, match="not valid TOML"):
        add_space(tmp_path, "a")
    assert (tmp_path / "deskc.toml").read_text() == "[[space\nbroken"


def test_add_space_refuses_a_wrong_name(tmp_path: Path) -> None:
    put(tmp_path, "a/1.md")
    with pytest.raises(ConfigError, match="lowercase"):
        add_space(tmp_path, "a", name="Bad Name")
    with pytest.raises(ConfigError, match="include must end"):
        add_space(tmp_path, "a", include=["*.txt"])
    assert not (tmp_path / "deskc.toml").exists()


def test_the_agent_tool_add_space_writes_the_file_and_the_example_of_the_readme_is_true(
    tmp_path: Path,
) -> None:
    import sys

    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import TextContent

    put(tmp_path, "docs/adr/1.md")

    async def run(path: str) -> tuple[bool, str]:
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-c",
                "from deskc.cli import main; main()",
                "--root",
                str(tmp_path),
                "mcp",
                "--no-board",
            ],
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("add_space", {"path": path})
            text = result.content[0]
            assert isinstance(text, TextContent)
            return bool(result.is_error), text.text

    error, text = anyio.run(run, "docs/adr")
    assert not error
    assert "added space docs-adr: docs/adr (*.md) to deskc.toml." in text
    assert "docs-adr" in (tmp_path / "deskc.toml").read_text()
    error, text = anyio.run(run, "../x")
    assert error
    assert "inside the repository" in text


@pytest.mark.parametrize("how", ["missing", "fails"])
def test_without_a_working_git_the_walk_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    put(tmp_path, "docs/1.md", "docs/2.md", "node_modules/x/1.md", "node_modules/x/2.md")

    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if how == "missing":
            raise FileNotFoundError(2, "No such file or directory", "git")
        return subprocess.CompletedProcess([], 128, b"", b"fatal: not a git repository")

    monkeypatch.setattr(subprocess, "run", run)
    assert found(tmp_path) == {"docs": "docs"}
