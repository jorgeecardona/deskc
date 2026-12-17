"""The list on the left: a button for each kind of document, and headings that close (DK-7)."""

from pathlib import Path

from deskc import server
from deskc.kinds import SPECS, DocumentKind

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()


def part(start: str, end: str = "\n}") -> str:
    """Return the board page from ``start`` up to the next ``end``."""
    begin = PAGE.index(start)
    return PAGE[begin : PAGE.index(end, begin)]


KEYS = 'document.getElementById("side").addEventListener("keydown"'


def test_each_kind_names_its_button_and_the_buttons_keep_one_order() -> None:
    assert list(dict.fromkeys(SPECS[k].label for k in DocumentKind)) == [
        "Notes",
        "Notebooks",
        "PDF",
        "Tables",
    ]
    assert 'new Set(Object.values(kinds).map(k => k.label)), "Slides", "Changed"' in part(
        "const chipNames", "\n"
    )


def test_slides_are_their_own_button_and_an_unknown_kind_is_a_note() -> None:
    assert 'd.slides ? "Slides" : kinds[d.format]?.label ?? "Notes"' in PAGE
    assert 'name === "Changed" ? d.changed : chipOf(d) === name' in PAGE


def test_a_button_with_no_document_is_not_drawn() -> None:
    assert "counted.filter(([, n]) => n)" in part("function renderChips()")


def test_the_button_and_the_search_combine_and_an_empty_result_offers_all() -> None:
    body = part("function renderDocList()")
    assert "docs.filter(d => inChip(d) &&" in body
    assert "search.results?.filter(" in body
    assert "`Nothing under ${chip}.`" in body
    assert 'all.textContent = "Show all"' in body


def test_a_heading_stays_open_for_the_document_shown_and_for_a_search() -> None:
    # The shown document forces a heading open unless it is already visible in Recent.
    assert "!!words || (members.some(d => d.slug === shown) && !shownInRecent)" in PAGE
    assert "const open = forced || !closedFolders.has(id);" in part("function folderHeading(")


def test_the_button_and_the_closed_headings_are_kept_in_the_browser() -> None:
    assert 'let chip = recall("chip") || "All";' in PAGE
    assert 'remember("chip", chip);' in part("function chooseChip(")
    assert 'remember("closed", [...closedFolders]);' in part("function setFolder(")


def test_the_list_works_from_the_keyboard_and_the_board_does_not_get_those_keys() -> None:
    keys = part(KEYS, "\n});")
    for key in ("ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Escape"):
        assert f'"{key}"' in keys
    assert keys.rstrip().endswith("e.stopPropagation();")


def test_a_redraw_keeps_the_place_of_a_person_who_uses_the_keyboard() -> None:
    body = part("function renderDocList()")
    # Only with the keyboard: after a press with the mouse the arrows must flip slides again.
    assert 'was.matches(":focus-visible") ? was.dataset.key : null' in body
    assert "CSS.escape(place)" in body


def test_documents_heading_count_uses_filtered_list_not_total() -> None:
    # DK-7 bug: with a chip filter on, the heading count must be the number of documents
    # the filter lets through, not the total number of documents in the board.
    body = part('document.getElementById("side-docs").replaceChildren', "\n  renderChips()")
    assert "found.length" in body
    assert "docs.length" not in body
