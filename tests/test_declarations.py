# pyright: basic
"""A space with ``look = "declarations"`` draws each declaration as a card (DK-27)."""

from __future__ import annotations

from pathlib import Path

import pytest

from deskc.declarations import declarations_html, open_folds, short_names
from deskc.projects import Registry
from deskc.server import Boards
from deskc.spaces import ConfigError, parse_config
from deskc.store import render_page

USES = ", ".join(f"[u{n}](m-other.md#u{n})" for n in range(12))
LONG = "A long explanation. " * 20
DOCUMENT = f"""# Pkg.Mod

## Mod.first

The doc comment.

kind: def, Pkg/Mod.lean:3

Explanation (agent-written, not checked): Short.

```lean
Nat → Nat
```

Uses: nothing in this project

Used by: [second](m-mod.md#modsecond)

## Mod.second

kind: theorem, Pkg/Mod.lean:9

Explanation (agent-written, not checked): {LONG}

```lean
∀ n, n = n
```

```lean
by rfl
```

Uses: {USES}

## Mod.third

kind: theorem, Pkg/Mod.lean:20

Uses: `v` is even, see [u](x.md).

## Not a declaration

Uses: [u](x.md)
"""


@pytest.fixture(scope="module")
def page() -> str:
    return declarations_html(DOCUMENT)


def test_each_declaration_is_a_card_numbered_by_kind(page: str) -> None:
    assert page.count('<section class="deskc-decl') == 3
    for label in ("Definition 1.", "Theorem 1.", "Theorem 2."):
        assert f'<span class="deskc-badge">{label}</span>' in page
    assert '<span class="deskc-src">Pkg/Mod.lean:3</span>' in page
    assert "deskc-green" in page
    assert "deskc-blue" in page
    assert "kind: def" not in page
    assert "<p>The doc comment.</p>" in page


def test_a_card_keeps_the_anchor_and_full_name_of_its_heading(page: str) -> None:
    assert 'id="modfirst"' in page
    assert 'data-short="first"' in page
    assert '<span class="deskc-prefix">Mod.</span>first' in page
    assert "<h2>Not a declaration</h2>" in page


def test_short_names() -> None:
    names = ["N.S.a", "N.S.b", "N.S.c", "Other.d"]
    assert short_names(names) == ["a", "b", "c", "Other.d"]
    assert short_names(["Pkg.Deep.x", "Mod.y"], "Pkg.Mod") == ["Deep.x", "y"]
    assert short_names(["A.x", "A.x", "B.x"], "A.B") == ["A.x", "A.x", "B.x"]
    assert short_names(["plain"], "A title. With words") == ["plain"]


def test_relations_are_chips_and_the_rest_is_behind_more(page: str) -> None:
    assert "<summary>+4 more</summary>" in page
    assert page.index("u7</a>") < page.index("+4 more") < page.index("u8</a>")
    assert '<span class="deskc-none">nothing in this project</span>' in page
    assert '<div class="deskc-rel"><b>Used by</b> <a href="m-mod.md#modsecond">' in page
    assert "<p>Uses: <code>v</code> is even" in page  # not a list of links: as written
    assert '<p>Uses: <a href="x.md">u</a></p>' in page  # not in a card: as written


def test_long_text_and_proofs_start_folded(page: str) -> None:
    assert page.count('<details class="deskc-fold deskc-expl">') == 1
    assert '<p class="deskc-expl"><b>Explanation (agent-written, not checked):</b>' in page
    assert page.count('<div class="deskc-statement">') == 2
    assert '<details class="deskc-fold deskc-proof"><summary>Proof</summary>' in page
    assert "<details open" not in page
    assert open_folds(page).count("<details open ") == page.count("<details ")


def _space_file(tmp_path: Path, settings: str) -> tuple[str, str]:
    (tmp_path / "lean").mkdir()
    (tmp_path / "lean" / "mod.md").write_text(DOCUMENT)
    (tmp_path / "deskc.toml").write_text(f'[[space]]\nname = "m"\npath = "lean"\n{settings}')
    boards = Boards(Registry(tmp_path / "state" / "p.json"))
    project = boards.add(tmp_path).project
    return project.render_document("m-mod"), render_page(tmp_path / "lean" / "mod.md")


def test_a_space_opts_in(tmp_path: Path) -> None:
    drawn, plain = _space_file(tmp_path, 'look = "declarations"\n')
    assert "deskc-decl" in drawn
    assert "deskc-decl" not in plain


def test_without_look_the_page_is_unchanged(tmp_path: Path) -> None:
    drawn, plain = _space_file(tmp_path, "")
    assert drawn == plain


@pytest.mark.parametrize("value", ['"cards"', '""', "true"])
def test_an_unknown_look_is_refused(value: str) -> None:
    with pytest.raises(ConfigError, match='look = "declarations"'):
        parse_config(f'[[space]]\nname = "m"\npath = "lean"\nlook = {value}\n')
