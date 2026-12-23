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


def page_with(p: Project, slug: str, words: str, seconds: float = 10) -> str:
    """The page once it holds ``words``: prodc runs in a thread, so the state arrives later."""
    end = time.monotonic() + seconds
    text = ""
    while time.monotonic() < end:
        text = page(p, slug)
        if words in text:
            return text
        time.sleep(0.05)
    raise AssertionError(f"{words!r} did not appear in {slug}:\n{text}")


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
    assert "- [0\\.2](prodc-release-0-2.md)" in text
    assert "[A bug in DK-1](prodc-issues.md) (open)" in text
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
    assert {k for k in p.outside() if "need" in k} == {"prodc-need-z-1"}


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
    first = page(p, "prodc-need-dk-1")  # a request does not wait for prodc
    assert "State: state loading" in first
    text = page_with(p, "prodc-need-dk-1", "State: BROKEN.")
    assert "Grounds: g. Warrant: w. Stage: s. It is an opinion. It is a draft." in text
    assert "State: DELIVERED." in page(p, "prodc-need-dk-2")


def test_a_failing_prodc_is_named_and_the_file_data_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_prodc(tmp_path, monkeypatch, "print('boom'); sys.exit(2)")
    text = page_with(project(tmp_path), "prodc-need-dk-1", "prodc failed: exit 2, no JSON")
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
    page_with(p, "prodc-need-dk-1", "State: prodc does not list")
    for _ in range(3):
        p.outside()
    assert log.read_text().splitlines() == ["status --json", "plan --json"]


def test_the_state_object_says_when_it_is_missing(no_prodc: None, tmp_path: Path) -> None:
    state = prodc_docs.read_state(tmp_path)
    assert not state.available and state.unavailable == prodc_docs.NOT_FOUND


def test_the_model_and_state_are_frozen() -> None:
    with pytest.raises(AttributeError):
        Model().problems = ()  # type: ignore[misc]
    assert State().needs == {}
    assert json.dumps(sorted(prodc_docs.STATES))


def test_a_slow_prodc_does_not_hold_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_prodc(tmp_path, monkeypatch, "import time; time.sleep(3); print('{}')")
    p = project(tmp_path)
    start = time.monotonic()
    for _ in range(3):
        assert "State: state loading" in page(p, "prodc-need-dk-1")
    assert time.monotonic() - start < 1
    page_with(p, "prodc-need-dk-1", "State: prodc does not list", seconds=15)


def test_a_change_of_the_files_asks_prodc_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_prodc(
        tmp_path,
        monkeypatch,
        "print(json.dumps({'needs': [{'id': 'DK-1', 'state': 'pending'}]}))",
    )
    p = project(tmp_path)
    page_with(p, "prodc-need-dk-1", "State: PENDING.")
    target = p.root / "product" / "needs" / "a.yaml"
    target.write_text(NEEDS.replace("The person sees", "Somebody sees"))
    old = time.time() - 30
    os.utime(target, (old, old))
    text = page_with(p, "prodc-need-dk-1", "Somebody sees")
    assert "State: PENDING." in text  # the older answer shows until the new one comes
    assert "State: state loading" not in text


def test_a_release_is_a_page_with_its_needs_and_links(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path)
    text = page(p, "prodc-release-0-2")
    assert "# Release 0\\.2: The second release." in text
    assert 'title: "Release 0.2: The second release."' in text
    assert "Shipped: yes." in text
    assert "| [DK-1](prodc-need-dk-1.md) | The person sees the change. |" in text
    assert "Delivered: state unavailable (prodc not found)." in text
    assert "[0\\.2](prodc-release-0-2.md)" in page(p, "prodc-need-dk-1")


def test_a_release_shows_its_counts_and_the_state_of_each_need(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = {
        "needs": [{"id": "DK-1", "state": "delivered"}],
        "releases": [{"id": "0.2", "delivered": 1, "total": 3, "coverage": 0.33, "x": 1}],
    }
    fake_prodc(tmp_path, monkeypatch, f"print(json.dumps({answer!r}))")
    p = project(tmp_path)
    text = page_with(p, "prodc-release-0-2", "Delivered: 1 of 3 needs. Coverage: 0\\.33.")
    assert "| [DK-1](prodc-need-dk-1.md) | The person sees the change. |" in text
    assert "| DELIVERED |" in text


def test_a_release_with_an_unknown_need_or_no_flag(tmp_path: Path, no_prodc: None) -> None:
    needs = "releases:\n  - id: R 1\n    needs: [NOPE]\n  - id: R-1\n"
    p = project(tmp_path, needs)
    assert "NOPE (no such need in the files)" in page(p, "prodc-release-r-1")
    assert "Shipped: not recorded in the files." in page(p, "prodc-release-r-1")
    assert "This release lists no needs." in "".join(
        o.path.read_text() for o in p.outside().values() if "release" in o.id
    )


BOARD_NEEDS = """\
who: a person with a very long description of who they are
needs:
  - id: A-1
    text: "First line of A-1.\\nSecond line."
    sources: [{date: 2026-01-02}, {date: 2026-03-04}]
    proofs: ["test:a::b", "test:a::c", "file:x.md"]
  - id: A-2
    text: Needs a pipe | here
    milestone: M1
  - id: A-3
    text: Third
releases:
  - id: R1
    needs: [A-1]
"""


def test_the_board_is_the_first_page_with_a_row_per_need(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path, BOARD_NEEDS)
    assert list(p.outside())[:2] == ["prodc-board", "prodc-by-state"]
    text = page(p, "prodc-board")
    assert 'title: "Needs board"' in text and "width: full" in text
    assert "Total: 3 needs. 3 needs, unavailable state." in text
    assert "## [R1](prodc-release-r1.md): 1 needs, unavailable state" in text
    assert "## M1:" in text and "## No release:" in text
    row = next(ln for ln in text.splitlines() if ln.startswith("| [A-1]"))
    assert row.startswith("| [A-1](prodc-need-a-1.md) | First line of A-1. | unavailable |")
    assert "Who: a person with a very long description of who they are" in text
    assert "| Who |" not in text and "| Release |" not in text  # the group says it
    assert "| 2\u00a0test, 1\u00a0file | 0 | 2026\u201103\u201104 |" in row
    assert "Needs a pipe \\| here" in text
    assert text.index("## [R1]") < text.index("## M1") < text.index("## No release")


def test_the_board_counts_states_and_open_issues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = {
        "needs": [
            {"id": "A-1", "state": "delivered"},
            {"id": "A-2", "state": "broken"},
            {"id": "A-3", "state": "hole"},
        ]
    }
    fake_prodc(tmp_path, monkeypatch, f"print(json.dumps({answer!r}))")
    p = project(tmp_path, BOARD_NEEDS)
    (p.root / "docs" / "issues" / "02-01-2026-more.md").write_text(
        "---\ntitle: t\nstatus: done\nneeds: [A-1]\n---\n"
    )
    (p.root / "docs" / "issues" / "03-01-2026-more.md").write_text(
        "---\ntitle: t\nstatus: open\nneeds: [A-1, A-3]\n---\n"
    )
    text = page_with(p, "prodc-board", "By state: 1 BROKEN, 1 HOLE, 1 DELIVERED.")
    assert "Total: 3 needs. 1 of 3 delivered." in text
    assert "## [R1](prodc-release-r1.md): 1 of 1 delivered" in text
    row = next(ln for ln in text.splitlines() if ln.startswith("| [A-1]"))
    assert "| DELIVERED | 2\u00a0test, 1\u00a0file | 1 |" in row
    states = page(p, "prodc-by-state")
    assert states.index("## BROKEN") < states.index("## HOLE") < states.index("## DELIVERED")
    assert "## HOLE: 1 needs" in states


def test_the_board_while_loading_and_without_needs(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path, "needs: []\n")
    assert "No needs in the files." in page(p, "prodc-board")
    assert "Total: 0 needs." in page(p, "prodc-board")


def test_a_need_page_links_back_to_the_board(tmp_path: Path, no_prodc: None) -> None:
    assert "[Needs board](prodc-board.md)" in page(project(tmp_path), "prodc-need-dk-1")


def test_the_who_column_shows_when_the_needs_differ(tmp_path: Path, no_prodc: None) -> None:
    needs = "needs:\n  - {id: A, text: x, who: ana, release: M}\n  - {id: B, text: y, who: Bo}\n"
    p = project(tmp_path, needs)
    assert "| Need | Text | Who | State |" in page(p, "prodc-board")
    assert "| Need | Text | Who | State | Release |" in page(p, "prodc-by-state")


PLAN_FILES = """\
needs:
  - {id: A, text: first}
  - {id: B, text: second}
milestones:
  - {id: M1, text: One, needs: [A], shipped: 2026-12-21}
  - {id: M2, text: Two, needs: [B, GONE]}
"""


def test_milestones_are_read_and_the_column_says_milestone(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path, PLAN_FILES)
    assert "| Need | Text | State | Proofs |" in page(p, "prodc-board")  # no need has a release
    assert "| Milestone |" in page(p, "prodc-by-state")
    assert "Shipped: yes (2026-12-21)." in page(p, "prodc-release-m1")
    assert "Shipped: not recorded in the files." in page(p, "prodc-release-m2")
    assert "GONE (no such need in the files)" in page(p, "prodc-release-m2")


def test_the_plan_lists_the_releases_in_order_and_the_current_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = {"needs": [{"id": "A", "state": "delivered"}, {"id": "B", "state": "hole"}]}
    fake = f"print(json.dumps({{'current_milestone': {{'id': 'M2'}}}} if args[0] == 'plan' else {answer!r}))"
    fake_prodc(tmp_path, monkeypatch, fake)
    p = project(tmp_path, PLAN_FILES)
    text = page_with(p, "prodc-plan", "Current milestone: M2.")
    rows = [ln for ln in text.splitlines() if ln.startswith("| ") and "[M" in ln]
    assert rows[0].startswith(
        "| 1 | [M1](prodc-release-m1.md) | yes (2026-12-21) | 1 | 1 of 1 delivered"
    )
    assert rows[1].startswith(
        "| 2 | [M2](prodc-release-m2.md) (current) | not recorded in the files | 2 |"
    )


def test_the_plan_without_prodc_or_releases(tmp_path: Path, no_prodc: None) -> None:
    p = project(tmp_path, "needs:\n  - {id: A, text: x}\n")
    text = page(p, "prodc-plan")
    assert "The files list no releases." in text
    assert "Current release: state unavailable (prodc not found)." in text


def test_the_issue_board_groups_by_status_and_links_the_needs(
    tmp_path: Path, no_prodc: None
) -> None:
    p = project(tmp_path)
    issues = p.root / "docs" / "issues"
    (issues / "02-01-2026-a.md").write_text(
        "---\ntitle: Done one\nstatus: done\nowner: ana\nfiled: 2026-01-02\nneeds: [DK-2, NOPE]\n---\n"
    )
    (issues / "03-01-2026-b.md").write_text("---\ntitle: <b>Hot</b>\nstatus: blocked\n---\n")
    (issues / "README.md").write_text("no front matter\n")
    text = page(p, "prodc-issues")
    assert "Total: 3 issues. 1 open, 1 blocked, 1 done." in text
    assert text.index("## open") < text.index("## blocked") < text.index("## done")
    assert "| Done one | [DK-2](prodc-need-dk-2.md), NOPE | ana | 2026\u201101\u201102 |" in text
    assert "| A bug in DK-1 | [DK-1](prodc-need-dk-1.md) | ana |" in text
    assert "&lt;b&gt;Hot&lt;/b&gt;" in text
    assert "[A bug in DK-1](prodc-issues.md) (open)" in page(p, "prodc-need-dk-1")


def test_the_status_page_counts_states_and_lists_the_needs_not_delivered_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = {
        "needs": [
            {"id": "A-1", "state": "delivered"},
            {"id": "A-2", "state": "hole"},
            {"id": "A-3", "state": "broken"},
        ]
    }
    fake_prodc(tmp_path, monkeypatch, f"print(json.dumps({answer!r}))")
    p = project(tmp_path, BOARD_NEEDS)
    text = page_with(p, "prodc-status", "| BROKEN | 1 | 33% |")
    assert "| HOLE | 1 | 33% |" in text and "| DELIVERED | 1 | 33% |" in text
    assert text.index("## Not delivered: 2") < text.index("## Delivered: 1")
    assert text.index("[A-3](prodc-need-a-3.md)") < text.index("[A-2](prodc-need-a-2.md)")
    assert "- [R1](prodc-release-r1.md): 1 of 1 delivered" in text


def test_the_status_page_without_prodc_lists_the_needs(tmp_path: Path, no_prodc: None) -> None:
    text = page(project(tmp_path, BOARD_NEEDS), "prodc-status")
    assert "State: state unavailable (prodc not found)." in text
    assert "## Needs: 3" in text and "[A-2](prodc-need-a-2.md)" in text


def _prodc_012(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, drop: str) -> State:
    """``read_state`` against saved prodc 0.12 JSON, with the key ``drop`` removed from status."""
    here = Path(__file__).parent
    status = json.loads((here / "prodc_012_status.json").read_text())
    status.pop(drop, None)
    plan = (here / "prodc_012_plan.json").read_text()
    body = f"print(json.dumps({status!r}) if args[0] == 'status' else {plan!r})"
    fake_prodc(tmp_path, monkeypatch, body)
    return prodc_docs.read_state(tmp_path)


@pytest.mark.parametrize("drop", ["none", "releases", "milestones"])
def test_the_keys_of_prodc_012_are_read_with_either_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drop: str
) -> None:
    state = _prodc_012(tmp_path, monkeypatch, drop=drop)
    assert state.available
    assert state.needs["DK-1"].state == "DELIVERED"
    assert state.needs["DK-1"].grounds == "delivered"
    assert state.needs["DK-1"].warrant == "primary:Jorge"
    assert state.needs["DK-1"].stage == "committed"
    assert state.releases["M-1"] == prodc_docs.ReleaseState("0", "2", "0.0")
    assert state.current == "M-1"
