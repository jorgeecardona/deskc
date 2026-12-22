"""Search in the text of all documents."""

import os
import random
import time
from pathlib import Path

import pytest

from deskc import store
from deskc.search import (
    MAX_RESULTS,
    SearchIndex,
    distance,
    fold,
    page_text,
    snippet_of,
    words_of,
)
from deskc.store import Project


def stamp(project: Project, slug: str, seconds: int) -> None:
    """Set the modification time of a document, so the order of newer first is known."""
    os.utime(project.doc_path(slug), (seconds, seconds))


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
    assert sorted(h.slug for h in index.search(project, "budget")) == ["one", "two"]
    assert [h.slug for h in index.search(project, "budget rent")] == ["one", "two"]
    assert index.search(project, "travel") == []
    assert index.search(project, "travel flights") == []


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


def test_the_title_comes_first_then_the_newer_document(project: Project) -> None:
    project.write_document("a", "# Notes\n\nrent rent rent rent")
    project.write_document("b", "# Rent\n\nonce")
    project.write_document("c", "# Other\n\nrent rent")
    stamp(project, "a", 100)
    stamp(project, "c", 200)
    found = SearchIndex().search(project, "rent")
    assert [h.slug for h in found] == ["b", "c", "a"]
    assert [h.in_title for h in found] == [True, False, False]
    assert found[2].hits == 4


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


def found(project: Project, query: str, index: SearchIndex | None = None) -> list[str]:
    return [h.slug for h in (index or SearchIndex()).search(project, query)]


@pytest.mark.parametrize(
    ("query", "text", "is_found"),
    [
        ("lisbn", "Lisbon", True),  # a letter missing
        ("lisbonn", "Lisbon", True),  # a letter too many
        ("lisben", "Lisbon", True),  # a letter changed
        ("lisobn", "Lisbon", True),  # two neighbours swapped is 1 edit
        ("harbor", "harbour", True),
        ("lisb", "Lisbon", True),  # the start
        ("isbon", "Lisbon", True),  # a part
        ("lsbn", "Lisbon", False),  # 2 edits in a short word
        ("cat", "car", False),  # 3 letters: no edits
        ("cart", "car", True),  # 4 letters: 1 edit
        ("ca", "car", True),  # the start
        ("ar", "car", False),  # under 3 letters is not a part of a word
        ("itnerarry", "itinerary", True),  # 9 letters: 2 edits
        ("itnerrary", "itinerary", True),
        ("budgets", "pelican", False),
    ],
)
def test_what_a_query_word_matches(
    project: Project,
    query: str,
    text: str,
    is_found: bool,  # noqa: FBT001 (pytest passes it by position)
) -> None:
    project.write_document("page", f"# Page\n\nThe {text} plan.")
    assert (found(project, query) == ["page"]) is is_found


def test_edit_distance_counts_a_swap_as_one() -> None:
    assert distance("lisbon", "lisobn", 2) == 1
    assert distance("lisbon", "lisbon", 2) == 0
    assert distance("abc", "xyz", 1) == 2  # above the limit: limit + 1
    assert distance("kitten", "sitting", 3) == 3


def test_a_typo_in_a_title_and_in_a_heading_is_found(project: Project) -> None:
    project.write_document("t", "# Lisbon trip\n\nplain")
    project.write_document("h", "# Other\n\n## Pelican survey\n\nplain")
    assert found(project, "lisbn") == ["t"]
    assert found(project, "pelcan") == ["h"]


def test_a_title_beats_a_heading_beats_the_body(project: Project) -> None:
    project.write_document("body", "# Zeta\n\nfirst the harbour matters")
    project.write_document("head", "# Yankee\n\n## Harbour\n\nplain")
    project.write_document("title", "# Harbour\n\nplain")
    stamp(project, "title", 100)  # the oldest, so only the weight can put it first
    stamp(project, "head", 200)
    stamp(project, "body", 300)
    assert found(project, "harbour") == ["title", "head", "body"]
    assert found(project, "harbor") == ["title", "head", "body"]


def test_an_exact_word_beats_a_typo_even_when_it_is_older(project: Project) -> None:
    project.write_document("typo", "# A\n\nthe harbor is quiet")
    project.write_document("exact", "# B\n\nthe harbour is quiet")
    project.write_document("part", "# C\n\nthe harbourside is quiet")
    stamp(project, "exact", 100)
    stamp(project, "part", 200)
    stamp(project, "typo", 300)
    assert found(project, "harbour") == ["exact", "part", "typo"]


def test_a_notebook_heading_counts_as_a_heading(project: Project, tmp_path: Path) -> None:
    project.write_document("body", "# Zeta\n\nregional totals")
    notebook = tmp_path / "product" / "docs" / "nb.html"
    notebook.write_text("<h1>Notes</h1><h2>Regional totals</h2><p>plain</p>")
    assert found(project, "regional totals")[0] == "nb"


def test_a_document_that_misses_one_word_comes_after_the_others(project: Project) -> None:
    project.write_document("only-lisbon", "# Lisbon\n\nthe city")
    project.write_document("both", "# Notes\n\na tour of lisbon")
    project.write_document("only-tour", "# Tour\n\nanything")
    project.write_document("neither", "# Neither\n\nnothing here")
    stamp(project, "both", 100)  # the oldest: all the words still put it first
    stamp(project, "only-lisbon", 300)
    stamp(project, "only-tour", 200)
    assert found(project, "tour lisbon") == ["both", "only-lisbon", "only-tour"]
    assert found(project, "tour lisbn")[0] == "both"
    assert found(project, "lisbon") == ["only-lisbon", "both"]  # one word: no partial matches


def test_a_document_that_misses_two_words_is_not_found(project: Project) -> None:
    project.write_document("one", "# One\n\napple")
    assert found(project, "apple banana cherry") == []
    assert found(project, "apple banana") == ["one"]


def test_two_documents_of_the_same_score_go_newer_first_then_a_to_z(project: Project) -> None:
    for slug, title in (("a", "Beta"), ("b", "Alpha"), ("c", "Gamma")):
        project.write_document(slug, f"# {title}\n\nsame words")
    stamp(project, "a", 100)
    stamp(project, "b", 100)
    stamp(project, "c", 200)
    assert found(project, "words") == ["c", "b", "a"]


def test_the_snippet_marks_a_word_with_a_typo(project: Project) -> None:
    project.write_document("trip", "# Trip\n\nWe fly to Lisbon on Monday")
    (hit,) = SearchIndex().search(project, "lisbn monday")
    assert [hit.snippet[s:e] for s, e in hit.marks] == ["Lisbon", "Monday"]


def test_a_word_of_the_query_with_punctuation_is_looked_for_as_written(project: Project) -> None:
    project.write_document("code", "# Code\n\nUse a.*b here")
    assert found(project, "a.*b") == ["code"]


def test_the_limits_stay(project: Project) -> None:
    for n in range(MAX_RESULTS + 5):
        project.write_document(f"d{n:02}", f"# D{n}\n\ncommon words")
    index = SearchIndex()
    assert len(index.search(project, "commn")) == MAX_RESULTS
    assert index.search(project, "c") == []
    assert len(words_of("one two three four five six seven eight")) == 6
    assert words_of("x" * 300) == ["x" * 100]


def test_a_change_to_a_file_is_seen_by_the_next_search(project: Project) -> None:
    project.write_document("note", "# Note\n\nlisbon")
    index = SearchIndex()
    assert found(project, "lisbn", index) == ["note"]
    path = project.doc_path("note")
    project.write_document("note", "# Note\n\nporto and a longer text")
    os.utime(path, (path.stat().st_mtime + 5, path.stat().st_mtime + 5))
    assert found(project, "lisbn", index) == []
    assert found(project, "portoo", index) == ["note"]


def test_a_file_that_did_not_change_is_not_read_again(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write_document("one", "# One\n\nalpha")
    project.write_document("two", "# Two\n\nbeta")
    index = SearchIndex()
    index.search(project, "alpha")
    reads: list[str] = []
    real = store.render_page

    def spy(path: Path, data: Path | None = None) -> str:
        reads.append(path.stem)
        return real(path, data)

    monkeypatch.setattr(store, "render_page", spy)
    path = project.doc_path("two")
    project.write_document("two", "# Two\n\nbeta changed")
    os.utime(path, (path.stat().st_mtime + 5, path.stat().st_mtime + 5))
    assert found(project, "alpha", index) == ["one"]
    assert reads == ["two"]


def test_a_search_of_a_thousand_documents_is_fast_when_warm(project: Project) -> None:
    rng = random.Random(1)  # noqa: S311 (test data, not a secret)
    syllables = ["ba", "ko", "ri", "tu", "sel", "man", "dor", "vi", "len", "qua", "pos", "ter"]
    for n in range(1000):
        body = " ".join("".join(rng.choices(syllables, k=rng.randint(2, 4))) for _ in range(150))
        project.write_document(f"d{n:04}", f"# Doc {n}\n\n## Part\n\n{body}")
    project.write_document("lisbon", "# Lisbon trip\n\nthe harbour")
    index = SearchIndex()
    index.search(project, "lisbon")  # the first search builds the index
    start = time.perf_counter()
    for query in ("lisbn", "harbor", "tour lisbon", "bakoritu selmandor"):
        index.search(project, query)
    assert (time.perf_counter() - start) / 4 < 1.0  # a generous bound: about 0.05 s here
    assert found(project, "lisbn", index) == ["lisbon"]


def fill(project: Project, count: int) -> None:
    for i in range(count):
        project.write_document(f"doc{i}", f"# Doc {i}\n\nThe budget number {i} of the plan.")


def test_a_lookup_before_the_first_build_answers_at_once_and_says_it_is_building(
    project: Project,
) -> None:
    fill(project, 5)
    index = SearchIndex()
    began = time.perf_counter()
    assert index.lookup("budget") == []
    assert time.perf_counter() - began < 0.5
    assert (index.done, index.total, index.building) == (0, 0, False)


def test_the_background_build_gives_the_same_hits_as_a_synchronous_one(project: Project) -> None:
    fill(project, 12)
    project.write_document("typo", "# Typo\n\nA recieve problem with the budget.")
    expected = SearchIndex().search(project, "budget recieve")
    index = SearchIndex()
    index.start(project)
    deadline = time.monotonic() + 20
    while (index.building or not index.total) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert index.total == 13
    assert index.lookup("budget recieve") == expected
    assert index.lookup("budget") == SearchIndex().search(project, "budget")


def test_progress_grows_while_the_index_builds(project: Project) -> None:
    fill(project, 6)
    index = SearchIndex()
    index.refresh(project)
    assert (index.done, index.total, index.building) == (6, 6, False)
    project.write_document("doc0", "# Doc 0\n\nA changed text.")
    stamp(project, "doc0", 4_000_000_000)
    index.refresh(project)
    assert index.done == index.total == 6


def test_an_edited_file_is_read_again_and_the_others_are_not(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(project, 4)
    index = SearchIndex()
    index.refresh(project)
    reads: list[str] = []
    real = store.render_page

    def spy(path: Path) -> str:
        reads.append(path.stem)
        return real(path)

    monkeypatch.setattr(store, "render_page", spy)
    project.write_document("doc1", "# Doc 1\n\nA zebra now, and more words to change the size.")
    index.refresh(project)
    assert reads == ["doc1"]
    assert [h.slug for h in index.lookup("zebra")] == ["doc1"]


def test_a_deleted_file_leaves_the_index(project: Project) -> None:
    fill(project, 3)
    index = SearchIndex()
    index.refresh(project)
    assert len(index.lookup("budget")) == 3
    project.doc_path("doc2").unlink()
    index.refresh(project)
    assert sorted(h.slug for h in index.lookup("budget")) == ["doc0", "doc1"]
    assert index.total == 2
