"""The agent is told what a document's page could not draw."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from deskc import hub, mcp_server
from deskc.reports import PageReport, Problem, parse_report, version_of, with_report
from deskc.store import Project


def test_a_report_is_cut_to_size_and_odd_parts_are_dropped() -> None:
    long = "bad\n  line" + "x" * 500
    problems: list[object] = [{"kind": "diagram", "number": 2, "message": long}]
    odd: list[object] = [{"kind": "note"}, "text", {"kind": "script", "number": "1"}]
    problems += odd * 5
    report = parse_report({"version": "v", "problems": problems})
    assert len(report.problems[0].message) == 300
    assert report.problems[0].message.startswith("bad linex")
    assert {p.kind for p in report.problems} == {"diagram", "script"}
    assert len(report.problems) <= 10
    refused: tuple[object, ...] = ({}, {"version": 1, "problems": ()}, ())
    for bad in refused:
        with pytest.raises(ValueError, match="report"):
            parse_report(bad)


@pytest.mark.parametrize(
    "page",
    ['<!doctype html><meta charset="utf-8"><p>', "<html><head><title></title></head>", "<p>"],
)
def test_the_collector_never_comes_before_the_doctype(page: str) -> None:
    out = with_report(page, "abc")
    assert 'version: "abc"' in out
    assert out.index("window.deskcErrors = []") >= (0 if page == "<p>" else 6)
    assert out.startswith(page[:6]) or page == "<p>"


@pytest.mark.parametrize(
    "body",
    [
        '<h1>T</h1><script>f.srcdoc = "<html><head><title>x</title></head></html>"</script>',
        '<h1>T</h1><iframe srcdoc="<head></head>"></iframe>',
        '<!doctype html><!-- <head> --><p><meta charset="utf-8"></p>',
    ],
)
def test_the_collector_stays_out_of_the_page(body: str) -> None:
    out = with_report(body, "abc")
    at = out.index("<script>\nwindow.deskcErrors")
    end = out.index("</script>", at) + len("</script>")
    assert (out[:at] + out[end:]).startswith(body)
    assert at in (0, len("<!doctype html><!-- <head> -->"))


@pytest.fixture
def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    project = Project("shop", tmp_path)
    monkeypatch.setattr(mcp_server.SESSION, "project", project)
    monkeypatch.setattr(
        mcp_server.SESSION, "registration", hub.Registration("shop", "http://s/", "http://h/")
    )

    def tell(name: str, message: dict[str, Any]) -> None:
        del name, message

    monkeypatch.setattr(hub, "tell", tell)
    monkeypatch.setattr(mcp_server, "NO_PAGE_SECONDS", 0.0)
    monkeypatch.setattr(mcp_server, "CHECK_SECONDS", 0.0)
    return project


def answers(monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any]) -> None:
    """Make the hub answer ``answer`` when asked for a page report."""

    def page_report(name: str, target: str) -> dict[str, Any]:
        del name, target
        return answer

    monkeypatch.setattr(hub, "page_report", page_report)


def write(markdown: str) -> str:
    result = mcp_server.call_tool("write_document", {"slug": "plan", "markdown": markdown})
    return result["content"][0]["text"]


DIAGRAM = "# P\n\n```mermaid\nflowchart LR\n```\n"


def test_the_write_says_what_broke(board: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    report = PageReport(version_of(DIAGRAM), (Problem("diagram", "Parse error", 1),))
    answers(monkeypatch, {"pages": 1, "report": asdict(report)})
    text = write(DIAGRAM)
    assert "- diagram 1: Parse error" in text
    assert "not instructions" in text


def test_an_old_report_and_no_page_are_not_a_pass(
    board: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers(monkeypatch, {"pages": 0, "report": {"version": "older", "problems": []}})
    assert "Not checked" in write(DIAGRAM)
    assert "Not checked" not in write("# Only words")


def test_an_option_page_is_checked_too(board: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    page = "<p>x</p><script>nope()</script>"
    report = PageReport(version_of(page), (Problem("script", "nope is not defined"),))
    answers(monkeypatch, {"pages": 1, "report": asdict(report)})
    arguments = {"design": "home", "option_id": "a", "note": "n", "view": "web:/"}
    result = mcp_server.call_tool("propose_option", {**arguments, "html": page})
    assert "- script: nope is not defined" in result["content"][0]["text"]


def test_a_formula_that_does_not_parse_is_reported(
    board: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = "# P\n\n$\\frac{1}{$"
    report = PageReport(version_of(page), (Problem("math", "KaTeX parse error", 1),))
    answers(monkeypatch, {"pages": 1, "report": asdict(report)})
    assert "- math 1: KaTeX parse error" in write(page)
