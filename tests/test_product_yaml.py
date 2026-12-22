"""The product YAML files parse: a bad ``locator:`` line broke the board once and CI missed it."""

import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from yaml.constructor import ConstructorError

ROOT = Path(__file__).resolve().parent.parent
# Fixed globs, so untracked scratch files are never read. The examples/ designs are written by the hub.
GLOBS = ("product/**/*.yaml", "product/**/*.yml", "examples/product/**/*.yaml")


class StrictLoader(yaml.SafeLoader):
    """A safe loader that raises on a duplicate key in one mapping."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:  # noqa: FBT001, FBT002
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = cast("Any", self.construct_object(key_node, deep=True))  # pyright: ignore[reportUnknownMemberType]
            if key in seen:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
        return super().construct_mapping(node, deep)


def load_strict(path: Path) -> object:
    """Parse ``path``; raise ``ValueError`` naming the file and line of a YAML error."""
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)  # noqa: S506
    except yaml.MarkedYAMLError as err:
        mark = err.problem_mark or err.context_mark
        line = mark.line + 1 if mark else 0
        raise ValueError(f"{path}:{line}: {err.problem}") from err


def product_files() -> list[Path]:
    return sorted({p for pattern in GLOBS for p in ROOT.glob(pattern)})


@pytest.mark.parametrize("path", product_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_product_yaml_loads(path: Path) -> None:
    load_strict(path)


def test_product_files_are_found() -> None:
    assert any(p.name == "designer.yaml" for p in product_files())


def test_unquoted_colon_in_locator_fails_with_a_line(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("id: DK-1\nrefs:\n  - locator: see thing: more\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.yaml:3:"):
        load_strict(bad)


def test_duplicate_key_fails_with_a_line(tmp_path: Path) -> None:
    bad = tmp_path / "dup.yaml"
    bad.write_text("id: a\ntitle: b\nid: c\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"dup\.yaml:3:"):
        load_strict(bad)


PRODC = shutil.which("prodc")


@pytest.mark.skipif(PRODC is None, reason="prodc is not installed (CI has none)")
def test_prodc_lint_passes() -> None:
    done = subprocess.run(  # noqa: S603
        [str(PRODC), "lint"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=120
    )
    assert done.returncode == 0, done.stdout + done.stderr
