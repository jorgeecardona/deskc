"""Recent section in the document list: 5 most recently modified documents (DK-14)."""

from pathlib import Path

from deskc import server

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()


def part(start: str, end: str = "\n}") -> str:
    """Return the board page from ``start`` up to the next ``end``."""
    begin = PAGE.index(start)
    return PAGE[begin : PAGE.index(end, begin)]


RENDER = part("function renderDocList()", "\nfunction ")


def test_recent_section_shows_the_five_most_recently_modified_documents() -> None:
    # found is sorted by updated descending; Recent takes the first 5.
    assert "found.slice(0, 5)" in RENDER
    assert 'folderHeading("recent", "Recent", recent5.length, false)' in RENDER


def test_recent_is_hidden_while_the_search_box_has_words() -> None:
    # !words is part of recentCondition; Recent only appears when it is true.
    assert "const recentCondition = !words && found.length > 5 &&" in RENDER


def test_recent_requires_more_than_five_documents_and_at_least_one_group_or_space_heading() -> None:
    assert "found.length > 5 && (sets.size > 0 || found.some(d => d.space))" in RENDER


def test_each_recent_entry_has_a_distinct_data_key_from_the_main_list() -> None:
    # Main entries use doc:slug; Recent uses recent:slug so keyboard focus is unambiguous.
    assert "b.dataset.key = `recent:${doc.slug}`" in RENDER
    assert "b.dataset.key = `doc:${doc.slug}`" in RENDER


def test_each_recent_entry_shows_its_group_or_space_as_subtitle() -> None:
    assert "const context = doc.group || doc.space || " in RENDER


def test_recent_section_comes_before_main_items_in_the_list() -> None:
    # recentItems must appear before items in replaceChildren.
    replace = part('document.getElementById("side-docs").replaceChildren(', ";")
    idx_recent = replace.index("recentItems")
    idx_items = replace.index("...items")
    assert idx_recent < idx_items


def test_recent_section_comes_before_the_documents_heading() -> None:
    # Recent sits above the "Documents" h2 so its entries are not read as part of that section.
    replace = part('document.getElementById("side-docs").replaceChildren(', ";")
    idx_recent = replace.index("recentItems")
    idx_heading = replace.index('heading("h2"')
    assert idx_recent < idx_heading


def test_recent_heading_is_not_forced_open_when_a_document_is_shown() -> None:
    # The Recent folderHeading gets forced=false, so opening a document from it
    # does not reopen the heading when the person has closed it.
    assert 'folderHeading("recent", "Recent", recent5.length, false)' in RENDER


def test_the_documents_count_in_the_heading_is_not_doubled() -> None:
    # The h2 count uses found.length, the same value used without Recent.
    assert "hits ? hits.length : found.length" in RENDER


def test_the_empty_state_checks_both_items_and_recent_items() -> None:
    # An empty message is only shown when neither list has entries.
    assert "const nothing = !items.length && !recentItems.length;" in RENDER


def test_group_or_space_heading_not_forced_when_shown_doc_is_in_recent() -> None:
    # shownInRecent is true when Recent is open and the shown document is one of the 5.
    # In that case the heading is not forced open: the person can reach the doc via Recent.
    assert (
        'const shownInRecent = shown !== null && !closedFolders.has("recent") && recent5Slugs.has(shown ?? "")'
        in RENDER
    )
    assert (
        "const forced = !!words || (members.some(d => d.slug === shown) && !shownInRecent)"
        in RENDER
    )


def test_heading_forced_when_recent_is_closed() -> None:
    # closedFolders.has("recent") makes shownInRecent false, so the heading forces open.
    assert '!closedFolders.has("recent")' in RENDER


def test_heading_forced_when_shown_doc_not_in_recent5() -> None:
    # recent5Slugs is a Set of the 5 slugs; if the shown doc is not in it, shownInRecent is false.
    assert (
        "const recent5Slugs = recentCondition ? new Set(found.slice(0, 5).map(d => d.slug)) : new Set()"
        in RENDER
    )
