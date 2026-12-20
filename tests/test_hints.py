"""Hints in the ``write_document`` result: only when something is wrong, one line with the fix."""

from pathlib import Path

import pytest

from deskc import mcp_server
from deskc.hints import hints
from deskc.store import Project


@pytest.mark.parametrize(
    ("name", "block"),
    [
        ("mermaidd", "mermaid"),
        ("mermad", "mermaid"),
        ("reakt", "react"),
        ("tabel", "table"),
        ("asks", "ask"),
        ("Mermaid", "mermaid"),
    ],
)
def test_a_name_near_a_block_gets_a_hint(name: str, block: str) -> None:
    assert hints(f"# T\n\n```{name}\nx\n```\n") == [
        f'The code block "{name}" is shown as plain code. Write ```{block} to draw it.'
    ]


@pytest.mark.parametrize("name", ["text", "python", "toml", "sh", "yaml", "mermaid", "ask", ""])
def test_a_real_language_or_a_block_gets_no_hint(name: str) -> None:
    assert hints(f"# T\n\n```{name}\nx\n```\n") == []


def test_a_block_name_inside_code_is_not_read() -> None:
    assert hints("````text\n```mermaidd\n```\n````\n") == []


def test_an_unknown_alert_gets_a_hint() -> None:
    assert hints("> [!NOTES]\n> x\n") == [
        '"[!NOTES]" is not an alert. Use [!NOTE], [!TIP], [!IMPORTANT], [!WARNING] or [!CAUTION].'
    ]
    assert hints("> [!note]\n> x\n> [!WARNING]\n") == []


def test_a_colon_block_gets_a_hint() -> None:
    assert hints("::: note\nx\n:::\n") == ["deskc has no ::: blocks. Use > [!NOTE]."] * 2


def test_money_read_as_math_gets_a_hint() -> None:
    assert hints("A $2.01/hr, b$ c") == ['"$2.01/hr, b$" was read as math. Write money as \\$5.']


@pytest.mark.parametrize(
    "text",
    [
        "Cost $2.01/hr and $0.45/hr",
        "Up 3% at $2.01/hr (was $x$ before), cost $5.",
        "$x$ and $2x+1$",
        "$$\nx^2\n$$",
        "Cost \\$5 and \\$6",
    ],
)
def test_math_and_safe_money_get_no_hint(text: str) -> None:
    assert hints(text) == []


def test_the_write_result_carries_the_hint_only_when_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server.SESSION, "project", Project("shop", tmp_path))
    monkeypatch.setattr(mcp_server.SESSION, "registration", None)
    bad = mcp_server.write_document("a", "# A\n\n```mermaidd\nx\n```\n")
    assert 'Hint: The code block "mermaidd" is shown as plain code.' in bad
    assert "Hint" not in mcp_server.write_document("b", "# B\n\n```python\nx = 1\n```\n")
    assert "Hint" not in mcp_server.write_document("c", html="<h1>C</h1><p>::: x</p>")
