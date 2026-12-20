"""Lint rules (DK-16): each rule, the ``[lint]`` table, and the tool results."""

from pathlib import Path

import pytest

from deskc import mcp_server
from deskc.lint import RULES, check, lint_text, load_levels, parse_levels
from deskc.spaces import ConfigError, parse_config
from deskc.store import Project

ALL = {"no-todo": "error", "heading-levels": "error", "no-em-dash": "error"}


def found(text: str, rule: str, level: str = "error") -> list[tuple[int, str]]:
    return [(v.line, v.text) for v in check(text, {rule: level})]


def test_no_todo_finds_whole_words_with_exact_lines() -> None:
    text = "# T\n\nfine\nTODO fix this\nFIXME later and XXX too\nTODOS and todo are fine\n"
    assert found(text, "no-todo") == [(4, "TODO fix this"), (5, "FIXME later and XXX too")]


def test_no_todo_ignores_code() -> None:
    text = "# T\n\n```python\n# TODO here\n```\n\nUse `TODO` as a marker.\n~~~\nFIXME\n~~~\n"
    assert found(text, "no-todo") == []


def test_a_longer_fence_is_closed_by_a_longer_fence_only() -> None:
    text = "````md\n```\nTODO\n```\n````\nTODO out\n"
    assert found(text, "no-todo") == [(6, "TODO out")]


def test_no_em_dash_finds_the_character() -> None:
    text = "# T\n\nA \u2014 b\nplain - dash\n`x \u2014 y` and ```\u2014```\n```\n\u2014\n```\n"
    assert found(text, "no-em-dash") == [(3, "A \u2014 b")]


def test_heading_levels_passes_a_clean_outline() -> None:
    assert found("# T\n\n## A\n\n### B\n\n## C\n", "heading-levels") == []


def test_heading_levels_reports_a_skipped_level() -> None:
    v = check("# T\n\n## A\n\n#### B\n", {"heading-levels": "error"})
    assert [(x.line, x.text) for x in v] == [(5, "#### B")]
    assert "Use ### here" in v[0].fix


def test_heading_levels_reports_a_missing_and_a_second_title() -> None:
    assert found("intro\n\n## A\n", "heading-levels") == [(1, "intro")]
    assert found("# A\n\n## B\n\n# C\n", "heading-levels") == [(5, "# C")]


def test_heading_levels_ignores_code() -> None:
    assert found("# T\n\n```md\n#### x\n# y\n```\n", "heading-levels") == []


def test_a_level_off_runs_nothing() -> None:
    assert check("TODO \u2014\n", {"no-todo": "off"}) == []


def test_parse_levels() -> None:
    assert parse_levels({"no-todo": "warn", "no-em-dash": "off"}) == {
        "no-todo": "warn",
        "no-em-dash": "off",
    }


def test_an_unknown_rule_lists_the_rules() -> None:
    with pytest.raises(
        ValueError, match=r"'no-tod' is not a rule\. Rules: no-todo, heading-levels"
    ):
        parse_levels({"no-tod": "error"})


def test_an_unknown_level_is_refused() -> None:
    with pytest.raises(ValueError, match="Use error, warn, off"):
        parse_levels({"no-todo": "fatal"})


def test_the_space_config_accepts_and_checks_the_lint_table() -> None:
    assert parse_config('[lint]\nno-todo = "error"\n') == ()
    with pytest.raises(ConfigError, match="not a rule"):
        parse_config('[lint]\nbogus = "error"\n')


def test_load_levels_drops_off_and_reads_no_file(tmp_path: Path) -> None:
    assert load_levels(tmp_path) == {}
    (tmp_path / "deskc.toml").write_text('[lint]\nno-todo = "warn"\nno-em-dash = "off"\n')
    assert load_levels(tmp_path) == {"no-todo": "warn"}


def test_every_rule_has_a_test_name() -> None:
    assert set(RULES) == set(ALL)


def test_the_report_has_lines_and_an_error_summary(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text('[lint]\nno-todo = "error"\nno-em-dash = "warn"\n')
    out = lint_text("# T\n\nTODO a \u2014 b\n", tmp_path)
    assert out == (
        '\nLint no-em-dash (warn), line 3: "TODO a \u2014 b". '
        "Use a period, a colon, a comma or parentheses."
        '\nLint no-todo, line 3: "TODO a \u2014 b". Do the work or remove the word.'
        "\nThe document was written, but it has 1 lint error(s). Fix them and write it again."
    )


def test_warnings_alone_do_not_say_errors(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text('[lint]\nno-todo = "warn"\n')
    out = lint_text("# T\n\nTODO\n", tmp_path)
    assert "(warn)" in out
    assert "written" not in out


def test_many_violations_are_counted(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text('[lint]\nno-todo = "warn"\n')
    out = lint_text("# T\n\n" + "TODO\n" * 14, tmp_path)
    assert out.count("Lint no-todo (warn)") == 10
    assert "Lint no-todo: 4 more not shown." in out


def test_a_mistake_in_the_table_is_one_line(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text('[lint]\nbogus = "error"\n')
    assert lint_text("TODO", tmp_path).startswith("\nLint did not run. lint: 'bogus' is not a rule")


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(mcp_server.SESSION, "project", Project("shop", tmp_path))
    monkeypatch.setattr(mcp_server.SESSION, "registration", None)
    return tmp_path


BAD = "# Plan\n\nTODO fix this\n\n### Deep\n\nA \u2014 b\n"


def test_no_table_means_no_lint_output(session: Path) -> None:
    assert "Lint" not in mcp_server.write_document("a", BAD)
    (session / "deskc.toml").write_text('[[space]]\nname = "x"\npath = "docs"\n')
    assert "Lint" not in mcp_server.write_document("b", BAD)


def test_write_document_returns_lint_lines_and_still_writes(session: Path) -> None:
    (session / "deskc.toml").write_text(
        '[lint]\nno-todo = "error"\nheading-levels = "error"\nno-em-dash = "warn"\n'
    )
    out = mcp_server.write_document("a", BAD)
    assert 'Lint no-todo, line 3: "TODO fix this". Do the work or remove the word.' in out
    assert 'Lint heading-levels, line 5: "### Deep". A heading skips a level.' in out
    assert 'Lint no-em-dash (warn), line 7: "A \u2014 b".' in out
    assert "it has 2 lint error(s)" in out
    assert "TODO fix this" in mcp_server.read_document("a")


def test_html_is_not_linted(session: Path) -> None:
    (session / "deskc.toml").write_text('[lint]\nno-todo = "error"\n')
    assert "Lint" not in mcp_server.write_document("h", html="<h1>H</h1><p>TODO</p>")


def test_patch_document_returns_lint_lines(session: Path) -> None:
    (session / "deskc.toml").write_text('[lint]\nno-todo = "error"\n')
    mcp_server.write_document("a", "# T\n\nall good\n")
    out = mcp_server.patch_document("a", "all good", "TODO later")
    assert 'Lint no-todo, line 3: "TODO later".' in out
    assert "lint error(s)" in out
    assert "Lint" not in mcp_server.patch_document("a", "TODO later", "done")


def test_lint_file_checks_a_space_file(session: Path) -> None:
    (session / "docs").mkdir()
    (session / "docs" / "a.md").write_text("# A\n\nFIXME now\n")
    (session / "other.md").write_text("TODO\n")
    (session / "deskc.toml").write_text(
        '[[space]]\nname = "docs"\npath = "docs"\n\n[lint]\nno-todo = "error"\n'
    )
    assert mcp_server.lint_file("docs/a.md").startswith(
        'Lint no-todo, line 3: "FIXME now". Do the work or remove the word.'
    )
    (session / "docs" / "a.md").write_text("# A\n\nclean\n")
    assert mcp_server.lint_file("docs/a.md") == "docs/a.md: no lint problems"
    with pytest.raises(ValueError, match="not a markdown file of a space"):
        mcp_server.lint_file("other.md")


def test_lint_file_with_no_rules_says_so(session: Path) -> None:
    (session / "docs").mkdir()
    (session / "docs" / "a.md").write_text("TODO\n")
    (session / "deskc.toml").write_text('[[space]]\nname = "docs"\npath = "docs"\n')
    assert "no lint rule is on" in mcp_server.lint_file("docs/a.md")


def test_the_tool_is_listed() -> None:
    assert "lint_file" in mcp_server.TOOLS


def test_no_todo_ignores_indented_code() -> None:
    text = "# T\n\ntext\n\n    TODO in code\n    more FIXME\n\n\tXXX tab code\n\nTODO prose\n"
    assert found(text, "no-todo") == [(10, "TODO prose")]


def test_an_indented_line_without_a_blank_before_is_prose() -> None:
    assert found("# T\n\ntext\n    TODO still the paragraph\n", "no-todo") == [
        (4, "TODO still the paragraph")
    ]


def test_a_list_continuation_indented_four_spaces_is_not_code() -> None:
    text = "# T\n\n- item\n\n    TODO inside the item\n\n1. step\n\n\tFIXME in the step\n"
    assert found(text, "no-todo") == [(5, "TODO inside the item"), (9, "FIXME in the step")]


def test_code_after_a_list_is_code_once_a_paragraph_ends_the_list() -> None:
    text = "# T\n\n- item\n\nplain\n\n    TODO code\n"
    assert found(text, "no-todo") == []


def test_lint_file_ends_with_its_own_sentence(session: Path) -> None:
    (session / "docs").mkdir()
    (session / "docs" / "a.md").write_text("# A\n\nTODO now\n")
    (session / "deskc.toml").write_text(
        '[[space]]\nname = "docs"\npath = "docs"\n\n[lint]\nno-todo = "error"\n'
    )
    out = mcp_server.lint_file("docs/a.md")
    assert out.endswith("\nThe file has 1 lint error(s). Fix them and run lint_file again.")
    assert "was written" not in out
