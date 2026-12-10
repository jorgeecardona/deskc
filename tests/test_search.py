"""Search in the text of all documents."""

import os
from pathlib import Path

import pytest

from deskc.search import MAX_RESULTS, SearchIndex, fold, page_text, snippet_of, words_of
from deskc.store import Project


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


def test_a_page_gives_its_words_and_not_its_markup() -> None:
    page = "<style>p{color:red}</style><title>Hidden</title><h1>Plan</h1><p>A <b>bold</b>move</p><script>var secret = 1</script>"
    text = page_text(page)
    assert text == "Plan A bold move"
    assert "secret" not in text
    assert "color" not in text


def test_letters_fold_to_lower_case_without_accents() -> None:
    folded, origin = fold("Café Ñandú")
    assert folded == "cafe nandu"
    assert origin == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]


@pytest.mark.parametrize("query", ["", " ", "a", " a "])
def test_a_query_that_is_too_short_has_no_words(query: str) -> None:
    assert words_of(query) == []


def test_the_words_are_folded_and_not_repeated() -> None:
    assert words_of("Café  cafe BUDGET") == ["cafe", "budget"]
    assert len(words_of("a1 b2 c3 d4 e5 f6 g7 h8")) == 6


def test_a_document_must_hold_every_word(project: Project) -> None:
    project.write_document("one", "# One\n\nThe budget for rent.")
    project.write_document("two", "# Two\n\nThe budget for food.")
    index = SearchIndex()
    assert [h.slug for h in index.search(project, "budget")] == ["one", "two"]
    assert [h.slug for h in index.search(project, "budget rent")] == ["one"]
    assert index.search(project, "budget travel") == []


def test_case_and_accents_do_not_matter(project: Project) -> None:
    project.write_document("menu", "# Menu\n\nUn CAFÉ con leche")
    assert [h.slug for h in SearchIndex().search(project, "cafe")] == ["menu"]
    assert [h.slug for h in SearchIndex().search(project, "CAFÉ")] == ["menu"]


def test_markdown_syntax_and_script_text_are_not_searched(project: Project) -> None:
    project.write_document("page", "# Page\n\n**bold** and [a link](other.md)")
    project.write_document(
        "app", "<h1>App</h1><p>Hello</p><script>var token = 1</script>", as_html=True
    )
    index = SearchIndex()
    assert index.search(project, "other.md") == []
    assert index.search(project, "token") == []
    assert [h.slug for h in index.search(project, "bold link")] == ["page"]
    assert [h.slug for h in index.search(project, "hello")] == ["app"]


def test_a_table_cell_and_a_diagram_label_are_found(project: Project) -> None:
    project.write_document("t", "# T\n\n| a | b |\n|---|---|\n| apples | pears |\n")
    project.write_document("d", "# D\n\n```mermaid\nflowchart LR\n  start --> finish\n```\n")
    index = SearchIndex()
    assert [h.slug for h in index.search(project, "pears")] == ["t"]
    assert [h.slug for h in index.search(project, "finish")] == ["d"]


def test_a_data_file_table_is_found(project: Project, tmp_path: Path) -> None:
    project.write_document("brief", "# Brief\n\n```table\ndata: sales.csv\n```\n")
    source = tmp_path / "sales.csv"
    source.write_text("city,total\nBogota,42\n")
    project.add_data("brief", source)
    assert [h.slug for h in SearchIndex().search(project, "bogota")] == ["brief"]


def test_the_title_comes_first_then_the_most_hits(project: Project) -> None:
    project.write_document("a", "# Notes\n\nrent rent rent rent")
    project.write_document("b", "# Rent\n\nonce")
    project.write_document("c", "# Other\n\nrent rent")
    found = SearchIndex().search(project, "rent")
    assert [h.slug for h in found] == ["b", "a", "c"]
    assert [h.in_title for h in found] == [True, False, False]
    assert found[1].hits == 4


def test_the_marks_line_up_with_the_snippet(project: Project) -> None:
    project.write_document(
        "long", "# Long\n\n" + "word " * 60 + "Needle in the middle " + "word " * 60
    )
    (hit,) = SearchIndex().search(project, "needle")
    assert len(hit.snippet) < 130
    assert [hit.snippet[s:e] for s, e in hit.marks] == ["Needle"]
    assert hit.snippet.startswith("… ")
    assert hit.snippet.endswith(" …")


def test_the_marks_of_a_short_text_start_at_zero() -> None:
    snippet, marks = snippet_of("Rent and food", [(0, 4), (9, 13)])
    assert snippet == "Rent and food"
    assert [snippet[s:e] for s, e in marks] == ["Rent", "food"]


def test_a_search_gives_at_most_fifty_documents(project: Project) -> None:
    for n in range(MAX_RESULTS + 5):
        project.write_document(f"d{n:02}", f"# D{n}\n\ncommon words")
    assert len(SearchIndex().search(project, "common")) == MAX_RESULTS


def test_an_edit_and_a_removal_are_seen(project: Project) -> None:
    project.write_document("note", "# Note\n\nbefore")
    index = SearchIndex()
    assert [h.slug for h in index.search(project, "before")] == ["note"]
    path = project.doc_path("note")
    project.write_document("note", "# Note\n\nafter")
    os.utime(path, (path.stat().st_mtime + 5, path.stat().st_mtime + 5))
    assert index.search(project, "before") == []
    assert [h.slug for h in index.search(project, "after")] == ["note"]
    project.remove_document("note")
    assert index.search(project, "after") == []


def test_regex_characters_are_plain_text(project: Project) -> None:
    project.write_document("code", "# Code\n\nUse a.*b and (x) here")
    index = SearchIndex()
    assert [h.slug for h in index.search(project, "a.*b")] == ["code"]
    assert index.search(project, "(((") == []
