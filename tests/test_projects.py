"""Projects get a stable name, and the root is found from any sub-folder."""

from pathlib import Path

from deskc.projects import Registry, find_root, slugify


def test_find_root_prefers_the_nearest_folder_with_product(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    project = tmp_path / "apps" / "web"
    (project / "product").mkdir(parents=True)
    deep = project / "src" / "ui"
    deep.mkdir(parents=True)
    assert find_root(deep) == project.resolve()


def test_find_root_falls_back_to_git_then_to_the_folder(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    assert find_root(repo / "src") == repo.resolve()
    bare = tmp_path / "bare"
    bare.mkdir()
    assert find_root(bare) == bare.resolve()


def test_slugify_makes_a_host_label() -> None:
    assert slugify("My Project_2!") == "my-project-2"
    assert slugify("---") == "project"
    assert len(slugify("x" * 200)) == 63


def test_a_root_keeps_its_name_and_a_clash_gets_the_parent(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "projects.json")
    first = tmp_path / "a" / "web"
    second = tmp_path / "b" / "web"
    third = tmp_path / "c" / "web"
    for folder in (first, second, third):
        folder.mkdir(parents=True)
    assert registry.register(first).name == "web"
    assert registry.register(first).name == "web"
    assert registry.register(second).name == "b-web"
    assert registry.register(third).name == "c-web"


def test_names_survive_a_restart_and_forget_frees_them(tmp_path: Path) -> None:
    path = tmp_path / "projects.json"
    folder = tmp_path / "demo"
    folder.mkdir()
    assert Registry(path).register(folder).name == "demo"
    again = Registry(path)
    assert [p.name for p in again.projects()] == ["demo"]
    assert again.forget("demo")
    assert not again.forget("demo")
    assert Registry(path).projects() == []


def test_prune_drops_empty_and_missing_projects_and_keeps_the_rest(tmp_path: Path) -> None:
    full = tmp_path / "full"
    (full / "product" / "designs").mkdir(parents=True)
    (full / "product" / "designs" / "home.yaml").write_text("view: web:/\noptions: []\n")
    empty = tmp_path / "empty"
    empty.mkdir()
    gone = tmp_path / "gone"
    gone.mkdir()
    registry = Registry(tmp_path / "state" / "projects.json")
    for folder in (full, empty, gone):
        registry.register(folder)
    gone.rmdir()
    assert registry.prune() == ["empty", "gone"]
    assert [p.name for p in registry.projects()] == ["full"]
    assert [p.name for p in Registry(tmp_path / "state" / "projects.json").projects()] == ["full"]
    assert registry.prune() == []
