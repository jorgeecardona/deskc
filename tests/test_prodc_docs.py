"""The pages made from the prodc files (DK-40): parsing, escaping, links, state from prodc."""

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from deskc import prodc_docs
from deskc.prodc_docs import Model, State, parse_needs
from deskc.store import Project

NEEDS = """\
who: a person
needs:
  - id: DK-1
    text: >
      The person sees the change.
    sources:
      - kind: primary
        who: Jorge
        date: 2026-12-03
        quote: "a running app"
        locator: conversation 2026-12-03
        colour: blue
    proofs:
      - "test:tests/test_x.py::test_one"
    must: true
    importance: high
  - id: DK-2
    text: Second.
releases:
  - id: "0.2"
    text: The second release.
    needs: [DK-1]
    shipped: true
"""

ISSUE = """\
---
title: A bug in DK-1
status: open
owner: ana
needs:
  - DK-1
---
Body.
"""


def project(tmp_path: Path, needs: str = NEEDS) -> Project:
    """A repository with a ``prodc.toml``, one needs file and one issue."""
    root = tmp_path / "repo"
    (root / "product" / "needs").mkdir(parents=True)
    (root / "docs" / "issues").mkdir(parents=True)
    (root / "prodc.toml").write_text('[prodc]\nneeds = ["product/needs/*.yaml"]\n')
    (root / "product" / "needs" / "a.yaml").write_text(needs)
    (root / "docs" / "issues" / "01-01-2026-bug.md").write_text(ISSUE)
    old = time.time() - 60  # a file this old is cached: a younger one may share its timestamp
    for path in root.rglob("*"):
        os.utime(path, (old, old))
    return Project("demo", root)


def page(p: Project, slug: str) -> str:
    return p.outside()[slug].path.read_text()


@pytest.fixture
def no_prodc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A PATH without ``prodc``."""
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))


def fake_prodc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    """Put a ``prodc`` command on the PATH that runs ``body`` (Python, with ``args`` set)."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    script = folder / "prodc"
    script.write_text(f"#!{sys.executable}\nimport sys, json\nargs = sys.argv[1:]\n{body}\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


def test_a_need_is_a_page_with_its_sources_and_proofs(tmp_path: Path, no_prodc: None) -> None:
    text = page(project(tmp_path), "prodc-need-dk-1")
    assert text.startswith("# DK-1: The person sees the change.")
    assert "primary: Jorge, 2026-12-03 (conversation 2026-12-03)" in text
    assert "> a running app" in text
    assert "`test:tests/test_x.py::test_one`" in text
    assert "Who: a person" in text


def test_the_page_names_its_release_and_its_issues(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    text = page(p, "prodc-need-dk-1")
    assert "- 0\\.2" in text
    assert "- A bug in DK-1 (open)" in text
    assert "No release lists this need." in page(p, "prodc-need-dk-2")


def test_without_prodc_the_page_says_so_and_keeps_the_file_data(
    tmp_path: Path, no_prodc: None
) -> None:
    text = page(project(tmp_path), "prodc-need-dk-1")
    assert "State: state unavailable (prodc not found)." in text
    assert "The person sees the change." in text


def test_unknown_keys_are_ignored_and_missing_keys_are_left_out() -> None:
    needs, releases, problems = parse_needs(
        "needs:\n  - id: A\n  - text: no id\n  - id: B\n    sources: [1, {who: x}]\n"
        "    proofs: nope\nextra: 1\n",
        "f.yaml",
    )
    assert [n.id for n in needs] == ["A", "B"]
    assert needs[1].sources[1].who == "x"
    assert needs[1].proofs == ()
    assert releases == [] and problems == []


@pytest.mark.parametrize("text", ["", "- a\n- b\n", "needs: 5\n", "needs: [1, [2], null]\n"])
def test_odd_files_do_not_raise(text: str) -> None:
    assert parse_needs(text, "f.yaml")[0] == []


def test_a_broken_file_gives_a_problem_page_not_a_crash(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path, "needs:\n  - id: A\n   text: [\n")
    (p.root / "product" / "needs" / "b.yaml").write_text(NEEDS)
    found = p.outside()
    assert "prodc-problems" in found
    text = found["prodc-problems"].path.read_text()
    assert "product/needs/a.yaml at line" in text
    assert "prodc-need-dk-1" in found  # the good file still shows


def test_a_duplicate_id_is_a_problem(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    (p.root / "product" / "needs" / "b.yaml").write_text("needs:\n  - id: DK-1\n")
    assert "the need DK-1 is also in product/needs/a.yaml" in page(p, "prodc-problems")


def test_file_text_is_escaped(tmp_path: Path, no_prodc: None) -> None:
    hostile = (
        'needs:\n  - id: X\n    text: "<script>alert(1)</script> [go](javascript:alert(1)) $x$"\n'
        "    sources:\n      - who: '<img src=x onerror=alert(1)>'\n        quote: '# head | *b*'\n"
    )
    p = project(tmp_path, hostile)
    html = p.render_document("prodc-need-x")
    assert "<script>alert" not in html
    assert "<img src=x" not in html
    assert 'href="javascript' not in html
    assert "&lt;script&gt;" in html
    assert "<h1>head" not in html and "<em>b</em>" not in html


def test_text_that_looks_like_math_stays_text(tmp_path: Path, no_prodc: None) -> None:
    needs = "needs:\n  - id: X\n    text: 'see \\(a\\) and \\[b\\] and $c$ and [d](e)'\n"
    html = project(tmp_path, needs).render_document("prodc-need-x")
    assert "see \\(a\\) and \\[b\\] and $c$ and [d](e)" in html
    assert "<a href" not in html.split("Sources")[0].split("<blockquote>")[1]


def test_the_board_lists_the_space_and_keeps_it_out_of_recent(
    tmp_path: Path, no_prodc: None
) -> None:
    rows = project(tmp_path).spaces_info()["spaces"]
    assert {"name": "prodc", "path": "prodc files", "include": [], "recent": False} in rows


def test_the_pages_are_in_the_state_folder_not_the_repository(
    tmp_path: Path, no_prodc: None
) -> None:
    p = project(tmp_path)
    found = p.outside()
    assert all(o.space == "prodc" for o in found.values())
    assert not (p.root / "prodc-need-dk-1.md").exists()
    assert found["prodc-need-dk-1"].path.parent == p.prodc_folder


def test_a_changed_file_changes_the_page(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    assert "Second." in page(p, "prodc-need-dk-2")
    target = p.root / "product" / "needs" / "a.yaml"
    target.write_text(NEEDS.replace("Second.", "Changed words."))
    os.utime(target, (1, 1))  # an old time: the answer is cached, the size or time still differs
    assert "Changed words." in page(p, "prodc-need-dk-2")
    target.write_text("needs:\n  - id: DK-1\n")
    assert "prodc-need-dk-2" not in p.outside()


def test_an_unchanged_repository_does_not_rewrite_pages(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    path = p.outside()["prodc-need-dk-1"].path
    before = path.stat().st_mtime_ns
    p.outside()
    assert path.stat().st_mtime_ns == before


def test_a_repository_without_prodc_files_has_no_pages(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    assert Project("plain", tmp_path / "plain").outside() == {}


def test_a_folder_inside_a_repository_shows_the_needs_of_the_repository(
    tmp_path: Path, no_prodc: None
) -> None:
    p = project(tmp_path)
    (p.root / ".git").mkdir()
    inner = p.root / "examples"
    inner.mkdir()
    assert "prodc-need-dk-1" in Project("examples", inner).outside()


def test_default_folders_when_prodc_toml_is_absent_or_wrong(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    (p.root / "prodc.toml").write_text('[prodc]\nneeds = ["../x/*.yaml"]\n')
    needs, _, problems = prodc_docs.patterns(p.root)
    assert needs == ["product/needs/*.yaml"]
    assert "relative and inside" in problems[0]
    (p.root / "prodc.toml").write_text("not [ toml")
    assert "cannot be read" in prodc_docs.patterns(p.root)[2][0]


def test_prodc_toml_lists_the_files(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    (p.root / "other").mkdir()
    (p.root / "other" / "n.yaml").write_text("needs:\n  - id: Z-1\n")
    (p.root / "prodc.toml").write_text('[prodc]\nfiles = ["other/*.yaml"]\n')
    assert set(p.outside()) == {"prodc-need-z-1"}


def test_state_comes_from_prodc_as_given(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = {
        "needs": [
            {
                "id": "DK-1",
                "state": "broken",
                "grounds": "g",
                "warrant": "w",
                "stage": "s",
                "opinion": True,
                "draft": True,
            },
            {"id": "DK-2", "state": "delivered"},
        ]
    }
    fake_prodc(tmp_path, monkeypatch, f"print(json.dumps({answer!r}))")
    p = project(tmp_path)
    text = page(p, "prodc-need-dk-1")
    assert (
        "State: BROKEN. Grounds: g. Warrant: w. Stage: s. It is an opinion. It is a draft." in text
    )
    assert "State: DELIVERED." in page(p, "prodc-need-dk-2")


def test_a_failing_prodc_is_named_and_the_file_data_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_prodc(tmp_path, monkeypatch, "print('boom'); sys.exit(2)")
    text = page(project(tmp_path), "prodc-need-dk-1")
    assert "state unavailable (prodc failed: exit 2, no JSON)" in text
    assert "The person sees the change." in text


def test_prodc_is_run_once_for_an_unchanged_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "calls"
    fake_prodc(
        tmp_path,
        monkeypatch,
        f"open({str(log)!r}, 'a').write(' '.join(args) + '\\n')\nprint('{{}}')",
    )
    p = project(tmp_path)
    for _ in range(3):
        p.outside()
    assert log.read_text().splitlines() == ["status --json"]


def test_the_state_object_says_when_it_is_missing(no_prodc: None, tmp_path: Path) -> None:
    state = prodc_docs.read_state(tmp_path)
    assert not state.available and state.unavailable == prodc_docs.NOT_FOUND


def test_the_model_and_state_are_frozen() -> None:
    with pytest.raises(AttributeError):
        Model().problems = ()  # type: ignore[misc]
    assert State().needs == {}
    assert json.dumps(sorted(prodc_docs.STATES))
