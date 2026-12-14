"""Notebook and PDF files of a space of deskc.toml."""

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from deskc.notebook import load_notebook, notebook_html, notebook_title
from deskc.pdf import PDFJS_FILES, pdf_token, token_ok
from deskc.spaces import ConfigError, parse_config
from deskc.store import Project, load_document

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nxx").decode()


def book(*cells: dict[str, Any]) -> str:
    return json.dumps({"nbformat": 4, "metadata": {}, "cells": list(cells)})


def code(source: str, *outputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "cell_type": "code",
        "execution_count": 3,
        "metadata": {},
        "source": source.splitlines(keepends=True),
        "outputs": list(outputs),
    }


def text(source: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": source}


def test_a_notebook_shows_text_code_and_outputs() -> None:
    page = notebook_html(
        book(
            text("# Plan\n\nSome **words**"),
            code("x = 1 < 2\n", {"output_type": "stream", "name": "stdout", "text": ["done\n"]}),
        )
    )
    assert "<h1>Plan</h1>" in page
    assert "<strong>words</strong>" in page
    assert 'class="language-python">x = 1 &lt; 2' in page
    assert "In [3]" in page
    assert "done" in page


def test_a_result_has_an_out_prompt_and_printed_text_has_none() -> None:
    result = {"output_type": "execute_result", "execution_count": 3, "data": {"text/plain": "45"}}
    printed = {"output_type": "stream", "name": "stdout", "text": "hi\n"}
    page = notebook_html(book(code("a", result), code("b", printed)))
    assert page.count("Out [3]:") == 1
    assert page.count('<span class="nb-prompt out"></span>') == 1


def test_a_cell_that_never_ran_has_an_empty_prompt() -> None:
    cell = {**code("x = 1"), "execution_count": None}
    assert "In [ ]:" in notebook_html(book(cell))


def test_an_error_has_a_red_box_and_stderr_a_pale_orange_one() -> None:
    err: dict[str, Any] = {"output_type": "error", "ename": "E", "evalue": "v", "traceback": []}
    warn = {"output_type": "stream", "name": "stderr", "text": "careful"}
    page = notebook_html(book(code("a", err, warn)))
    assert page.count('<pre class="err">') == 1
    assert page.count('<pre class="warn">') == 1


def test_the_rule_of_dashes_of_a_traceback_is_left_out() -> None:
    out = {"output_type": "error", "ename": "E", "evalue": "v", "traceback": ["-" * 75, "E: v"]}
    assert "-----" not in notebook_html(book(code("1/0", out)))


def test_the_demo_notebook_has_one_cell_of_each_kind() -> None:
    raw = (Path(__file__).parent / "demo_notebook/notebooks/sales.ipynb").read_text()
    page = notebook_html(raw)
    assert "Out [1]:" in page
    assert page.count('<iframe class="nb-frame"') == 1
    assert page.count('<img alt="output"') == 1
    assert 'class="err"' in page


def test_a_text_cell_has_a_toggle_between_its_preview_and_its_markdown() -> None:
    page = notebook_html(book(text("# Plan\n\n**bold** <b>x</b>")))
    assert 'class="nb-tog"' in page
    assert '<div class="nb-view"><h1>Plan</h1>' in page
    assert 'class="language-markdown"># Plan' in page
    assert "<b>x</b>" not in page


def test_each_cell_is_one_card_with_the_code_apart_from_its_result() -> None:
    result = {"output_type": "execute_result", "execution_count": 3, "data": {"text/plain": "1"}}
    page = notebook_html(book(code("a", result), code("b")))
    assert page.count('<div class="nb-cell">') == 2
    assert page.index('class="nb-row in"') < page.index('class="nb-row out"')


def test_the_title_of_a_notebook_is_its_first_heading() -> None:
    assert notebook_title(book(text("intro"), text("# The title\n"))) == "The title"
    assert notebook_title(book(code("1"))) is None
    assert notebook_title("not json") is None


def test_an_html_output_never_runs_a_script() -> None:
    out = {
        "output_type": "display_data",
        "data": {"text/html": "<table></table><script>alert(1)</script>"},
    }
    page = notebook_html(book(code("df", out)))
    assert '<iframe class="nb-frame" sandbox="allow-scripts" srcdoc="' in page
    assert "<script>alert" not in page
    assert "&lt;script&gt;alert(1)" in page
    assert "Content-Security-Policy" in page
    assert "script-src &#x27;nonce-" in page
    assert "script-src &#x27;none" not in page  # the frame's own script must run


def test_the_words_of_a_notebook_are_escaped() -> None:
    page = notebook_html(book(text("<script>bad()</script>"), code("<b>x</b>")))
    assert "<script>bad" not in page
    assert "<b>x</b>" not in page


def test_an_image_output_is_checked_and_an_invalid_one_is_left_out() -> None:
    good = {"output_type": "display_data", "data": {"image/png": PNG}}
    bad = {"output_type": "display_data", "data": {"image/png": '"><script>x</script>'}}
    page = notebook_html(book(code("a", good), code("b", bad)))
    assert f'src="data:image/png;base64,{PNG}"' in page
    assert "<script>x" not in page
    assert page.count("<img") == 1


def test_an_error_output_has_no_colour_codes() -> None:
    out = {
        "output_type": "error",
        "ename": "ZeroDivisionError",
        "evalue": "x",
        "traceback": ["\x1b[0;31mZeroDivisionError\x1b[0m: division by zero"],
    }
    page = notebook_html(book(code("1/0", out)))
    assert "ZeroDivisionError: division by zero" in page
    assert "\x1b" not in page


def test_a_long_output_is_cut() -> None:
    out = {"output_type": "stream", "name": "stdout", "text": "x" * 50_000}
    page = notebook_html(book(code("print()", out)))
    assert "(cut)" in page
    assert page.count("x") < 21_000


@pytest.mark.parametrize("raw", ["not json", "[]", '{"worksheets": []}'])
def test_a_file_that_is_not_a_notebook_says_so(raw: str) -> None:
    with pytest.raises(ValueError, match="not a notebook"):
        load_notebook(raw)
    assert "not a notebook" in notebook_html(raw)


def make_repo(root: Path) -> Project:
    (root / "nb").mkdir()
    (root / "nb" / "ci-analysis.ipynb").write_text(book(text("# CI analysis\n"), code("1")))
    (root / "papers").mkdir()
    (root / "papers" / "flaky_note.pdf").write_bytes(b"%PDF-1.4\n%fake\n")
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "nb"\npath = "nb"\ninclude = "*.ipynb"\n'
        '[[space]]\nname = "papers"\npath = "papers"\ninclude = "*.pdf"\n'
    )
    return Project("shop", root)


def test_notebooks_and_pdfs_are_listed_with_their_kind(tmp_path: Path) -> None:
    docs = {d.slug: d for d in make_repo(tmp_path).load_documents()}
    notebook = docs["nb-ci-analysis"]
    assert (notebook.format, notebook.title, notebook.read_only) == (
        "notebook",
        "CI analysis",
        True,
    )
    pdf = docs["papers-flaky-note"]
    assert (pdf.format, pdf.title, pdf.space) == ("pdf", "flaky note", "papers")


def test_a_notebook_and_a_pdf_render_as_pages(tmp_path: Path) -> None:
    project = make_repo(tmp_path)
    page = project.render_document("nb-ci-analysis")
    assert "<h1>CI analysis</h1>" in page
    assert 'class="language-python"' in page
    pdf = project.render_document("papers-flaky-note")
    assert "<h1>flaky note</h1>" in pdf
    assert 'id="deskc-pdf"' in pdf
    assert "/vendor/pdfjs-" in pdf


def test_the_agent_cannot_change_a_notebook_or_a_pdf(tmp_path: Path) -> None:
    project = make_repo(tmp_path)
    for slug in ("nb-ci-analysis", "papers-flaky-note"):
        with pytest.raises(ValueError, match="read-only"):
            project.write_document(slug, "# New\n\ntext")


def test_a_pdf_is_not_read_as_text_by_a_comment_check(tmp_path: Path) -> None:
    project = make_repo(tmp_path)
    note = project.add_note("doc/papers-flaky-note", "person", "note", "see this", None)
    assert note.target == "doc/papers-flaky-note"
    assert project.load_documents()


def test_include_may_end_in_a_notebook_or_a_pdf_and_nothing_else() -> None:
    for end in ("*.ipynb", "*.pdf", "*.md"):
        assert parse_config(f'[[space]]\nname = "a"\npath = "x"\ninclude = "{end}"\n')
    for end in ("*.html", "*.py", "*"):
        with pytest.raises(ConfigError):
            parse_config(f'[[space]]\nname = "a"\npath = "x"\ninclude = "{end}"\n')


def test_the_token_is_for_one_document() -> None:
    assert token_ok("a", pdf_token("a"))
    assert not token_ok("b", pdf_token("a"))
    assert not token_ok("a", "")


def test_pdfjs_ships_with_deskc() -> None:
    assert {p.rsplit("/", 1)[1] for p in PDFJS_FILES} == {"pdf.min.mjs", "pdf.worker.min.mjs"}


def test_load_document_does_not_read_a_pdf_as_text(tmp_path: Path) -> None:
    path = tmp_path / "x.pdf"
    path.write_bytes(b"\xff\xfe\x00binary")
    assert load_document(path).format == "pdf"
