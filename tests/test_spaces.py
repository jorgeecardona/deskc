"""deskc.toml: folders of the repository shown as read-only documents."""

import os
from pathlib import Path

import pytest

from deskc.projects import find_root
from deskc.search import SearchIndex
from deskc.spaces import ConfigError, Outside, Space, parse_config, scan
from deskc.store import Project


def repo(root: Path, config: str) -> Project:
    (root / "docs" / "adr").mkdir(parents=True)
    (root / "docs" / "adr" / "0001-use-toml.md").write_text("# Use TOML\n\nWe chose TOML.\n")
    (root / "docs" / "adr" / "0002-no-db.md").write_text("# No database\n\nFiles are truth.\n")
    (root / "docs" / "guide.md").write_text("# Guide\n\nHow to start.\n")
    (root / "deskc.toml").write_text(config)
    return Project("shop", root)


ADR = '[[space]]\nname = "decisions"\npath = "docs/adr"\n'


def test_a_space_shows_its_files_as_read_only_documents(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR)
    docs = {d.slug: d for d in project.load_documents()}
    assert set(docs) == {"decisions-0001-use-toml", "decisions-0002-no-db"}
    first = docs["decisions-0001-use-toml"]
    assert (first.title, first.space, first.read_only) == ("Use TOML", "decisions", True)
    assert "We chose TOML" in project.read_document("decisions-0001-use-toml")
    assert "<h1>Use TOML</h1>" in project.render_document("decisions-0001-use-toml")


def test_without_the_file_nothing_changes(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# Guide\n")
    project = Project("shop", tmp_path)
    assert project.load_documents() == []
    assert project.outside() == {}
    assert project.spaces_problem() is None


def test_the_agent_cannot_change_a_file_of_a_space(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR)
    slug = "decisions-0001-use-toml"
    before = (tmp_path / "docs" / "adr" / "0001-use-toml.md").read_text()
    for call in (
        lambda: project.write_document(slug, "# New\n\ntext"),
        lambda: project.patch_document(slug, "TOML", "YAML"),
        lambda: project.remove_document(slug),
        lambda: project.move_document(slug, 1, 2),
    ):
        with pytest.raises(ValueError, match="read-only"):
            call()
    assert (tmp_path / "docs" / "adr" / "0001-use-toml.md").read_text() == before


def test_a_document_of_product_keeps_its_name_and_the_file_gets_another(tmp_path: Path) -> None:
    project = repo(tmp_path, "")
    project.write_document("decisions-0001-use-toml", "# Mine\n\nmy text")
    (tmp_path / "deskc.toml").write_text(ADR)
    docs = {d.slug: d for d in project.load_documents()}
    assert docs["decisions-0001-use-toml"].read_only is False
    assert project.read_document("decisions-0001-use-toml").startswith("# Mine")
    others = [d for d in docs.values() if d.read_only and d.title == "Use TOML"]
    assert len(others) == 1
    assert others[0].slug.startswith("decisions-0001-use-toml-")


def test_the_agent_cannot_take_the_name_of_a_file_of_a_space(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR)
    with pytest.raises(ValueError, match="read-only"):
        project.write_document("decisions-0001-use-toml", "# Mine\n\nmy text")


def test_the_files_come_in_the_order_asked(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR + 'order = "updated"\n')
    old = tmp_path / "docs" / "adr" / "0001-use-toml.md"
    os.utime(old, (1, 1))
    assert [o.id for o in project.outside().values()] == [
        "decisions-0002-no-db",
        "decisions-0001-use-toml",
    ]


def test_a_pattern_can_read_the_folders_below(tmp_path: Path) -> None:
    project = repo(tmp_path, '[[space]]\nname = "all"\npath = "docs"\ninclude = "**/*.md"\n')
    assert set(project.outside()) == {"all-guide", "all-adr-0001-use-toml", "all-adr-0002-no-db"}


@pytest.mark.parametrize(
    "line",
    [
        'path = "/etc"',
        'path = "~/notes"',
        'path = "../other"',
        'path = "docs/../../x"',
        'path = "C:/x"',
        'path = "docs\\\\adr"',
        'path = "product/docs"',
        'path = "docs"\ninclude = "../*.md"',
        'path = "docs"\ninclude = "*.html"',
        'path = "docs"\norder = "random"',
        'path = "docs"\non_event = "x"',
    ],
)
def test_a_bad_space_refuses_the_whole_file(line: str) -> None:
    text = f'[[space]]\nname = "ok"\n{line}\n'
    with pytest.raises(ConfigError):
        parse_config(text)


def test_a_command_in_the_repository_file_is_refused_with_the_place_for_it() -> None:
    with pytest.raises(ConfigError, match=r"config\.yaml"):
        parse_config('on_event = ["rm"]\n')


@pytest.mark.parametrize(
    "text",
    [
        "not toml [",
        'name = "x"',
        '[[space]]\nname = "A B"\npath = "docs"',
        '[[space]]\nname = "a"\npath = "docs"\n[[space]]\nname = "a"\npath = "docs"',
    ],
)
def test_other_mistakes_are_refused(text: str) -> None:
    with pytest.raises(ConfigError):
        parse_config(text)


def test_a_mistake_shows_a_message_and_no_files(tmp_path: Path) -> None:
    project = repo(tmp_path, '[[space]]\nname = "x"\npath = "/etc"\n')
    assert project.load_documents() == []
    problem = project.spaces_problem()
    assert problem is not None
    assert "inside the repository" in problem


def test_a_symlink_is_not_followed(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR)
    secret = tmp_path.parent / f"{tmp_path.name}-secret.md"
    secret.write_text("# Secret\n")
    (tmp_path / "docs" / "adr" / "0003-link.md").symlink_to(secret)
    outer = tmp_path.parent / f"{tmp_path.name}-outer"
    outer.mkdir()
    (outer / "x.md").write_text("# Outer\n")
    (tmp_path / "docs" / "linked").symlink_to(outer)
    (tmp_path / "deskc.toml").write_text(ADR + '[[space]]\nname = "linked"\npath = "docs/linked"\n')
    ids = set(project.outside())
    assert "decisions-0003-link" not in ids
    assert not any(i.startswith("linked") for i in ids)


def test_dot_folders_and_big_files_are_left_out(tmp_path: Path) -> None:
    project = repo(tmp_path, '[[space]]\nname = "all"\npath = "docs"\ninclude = "**/*.md"\n')
    (tmp_path / "docs" / ".hidden").mkdir()
    (tmp_path / "docs" / ".hidden" / "x.md").write_text("# Hidden\n")
    (tmp_path / "docs" / "big.md").write_text("x" * 2_000_001)
    assert not any("hidden" in i or "big" in i for i in project.outside())


def test_the_ids_are_names_and_never_repeat(tmp_path: Path) -> None:
    root = tmp_path
    (root / "a").mkdir()
    (root / "a" / "My Notes.md").write_text("# One\n")
    (root / "a" / "my-notes.md").write_text("# Two\n")
    (root / "a" / ("x" * 90 + ".md")).write_text("# Long\n")
    found = scan(root, parse_config('[[space]]\nname = "n"\npath = "a"\n'), set())
    ids = [o.id for o in found]
    assert len(set(ids)) == 3
    assert all(len(i) <= 63 for i in ids)


def test_search_finds_the_text_of_a_file_of_a_space(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR)
    hits = SearchIndex().search(project, "truth")
    assert [h.slug for h in hits] == ["decisions-0002-no-db"]


def test_the_snapshot_changes_when_a_file_of_a_space_changes(tmp_path: Path) -> None:
    project = repo(tmp_path, ADR)
    before = project.snapshot()
    assert "space/decisions-0001-use-toml" in before
    path = tmp_path / "docs" / "adr" / "0001-use-toml.md"
    os.utime(path, (path.stat().st_mtime + 5, path.stat().st_mtime + 5))
    assert project.snapshot() != before


def test_the_root_is_where_deskc_toml_is(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text("")
    inner = tmp_path / "src" / "product" / "x"
    inner.mkdir(parents=True)
    assert find_root(inner) == tmp_path.resolve()


def test_a_space_can_be_left_out_of_recent(tmp_path: Path) -> None:
    text = '[[space]]\nname = "a"\npath = "a"\nrecent = false\n[[space]]\nname = "b"\npath = "b"\n'
    assert [s.recent for s in parse_config(text)] == [False, True]
    project = repo(tmp_path, text)
    assert [row["recent"] for row in project.spaces_info()["spaces"]] == [False, True]


def test_recent_takes_only_true_or_false() -> None:
    with pytest.raises(ConfigError, match="recent is true or false"):
        parse_config('[[space]]\nname = "a"\npath = "a"\nrecent = "no"\n')


def _age(root: Path) -> None:
    """Make every file and folder old, so the scan may keep its answer."""
    old = 1_000_000_000
    for p in [root, *root.rglob("*")]:
        os.utime(p, (old, old))


def test_scan_is_kept_until_a_file_or_folder_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deskc import spaces

    project = repo(tmp_path, ADR)
    _age(tmp_path)
    ids = lambda: sorted(project.outside())  # noqa: E731
    first = ids()
    calls: list[int] = []
    real = spaces.scan_uncached

    def counting(root: Path, found: tuple[Space, ...], taken: set[str]) -> list[Outside]:
        calls.append(1)
        return real(root, found, taken)

    monkeypatch.setattr(spaces, "scan_uncached", counting)
    assert ids() == first
    assert calls == []  # unchanged folder: nothing is listed again
    new = tmp_path / "docs" / "adr" / "0003-new.md"
    new.write_text("# New\n")
    assert len(ids()) == len(first) + 1  # a new file shows up
    _age(tmp_path)
    ids()
    new.unlink()
    assert ids() == first  # a deleted file goes
    _age(tmp_path)
    ids()
    calls.clear()
    (tmp_path / "docs" / "adr" / "0001-use-toml.md").write_text("# Use TOML, changed\n")
    ids()
    assert calls  # an edited file is seen
