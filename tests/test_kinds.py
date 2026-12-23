"""One table says what each kind of document is: ``deskc.kinds.SPECS``."""

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from deskc import server, spaces
from deskc.kinds import SPACE_SUFFIXES, SPECS, DocumentKind, Keep, kind_of, space_limit
from deskc.store import Project

PAGE = (Path(server.__file__).parent / "static" / "index.html").read_text()


def test_every_kind_has_a_spec() -> None:
    assert set(SPECS) == set(DocumentKind)


def test_no_file_ending_names_two_kinds() -> None:
    suffixes = [s for spec in SPECS.values() for s in spec.suffixes]
    assert len(suffixes) == len(set(suffixes))


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("a.md", DocumentKind.MARKDOWN),
        ("a.html", DocumentKind.HTML),
        ("a.ipynb", DocumentKind.NOTEBOOK),
        ("a.pdf", DocumentKind.PDF),
        ("a.csv", DocumentKind.TABLE),
        ("a.tsv", DocumentKind.TABLE),
        ("a.xlsx", DocumentKind.TABLE),
        ("a.jsonl", DocumentKind.TABLE),
        ("a.ndjson", DocumentKind.TABLE),
        ("a.txt", DocumentKind.MARKDOWN),
    ],
)
def test_the_file_ending_says_the_kind(name: str, kind: DocumentKind) -> None:
    assert kind_of(Path(name)) is kind


def test_a_space_reads_the_same_files_with_the_same_limits_as_before() -> None:
    assert SPACE_SUFFIXES == (".md", ".ipynb", ".pdf", ".csv", ".tsv", ".xlsx", ".jsonl", ".ndjson")
    limits = [space_limit(s) for s in SPACE_SUFFIXES]
    assert limits == [2_000_000, 5_000_000, 50_000_000, *[5_000_000] * 5]
    assert space_limit(".html") == space_limit(".txt") == 0
    with pytest.raises(
        spaces.ConfigError, match=r"\.md, \.ipynb, \.pdf, \.csv, \.tsv, \.xlsx, \.jsonl, \.ndjson$"
    ):
        spaces.parse_config('[[space]]\nname = "a"\npath = "a"\ninclude = "*.html"\n')


def test_the_api_keeps_the_format_strings(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.docs.mkdir(parents=True)
    (project.docs / "one.md").write_text("# One\n")
    (project.docs / "two.html").write_text("<h1>Two</h1>\n")
    sent = json.loads(json.dumps([asdict(d) for d in project.load_documents()]))
    assert {d["slug"]: d["format"] for d in sent} == {"one": "markdown", "two": "html"}


def test_the_page_gets_the_facts_of_each_kind_from_the_api() -> None:
    assert (
        '"kinds": {kind: asdict(spec) for kind, spec in SPECS.items()}'
        in Path(server.__file__).read_text()
    )
    assert "({ designs, docs, notes, shots, spaces, kinds = {}, problems = [] } = board);" in PAGE
    assert 'format === "' not in PAGE and 'format !== "' not in PAGE


def test_the_page_asks_the_spec_what_a_reload_keeps() -> None:
    for keep in Keep:
        assert f'keeps("{keep}")' in PAGE
    assert Keep.SHEET in SPECS[DocumentKind.TABLE].keeps
    assert not SPECS[DocumentKind.PDF].can_save_pdf
