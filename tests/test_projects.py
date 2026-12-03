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
