"""The look of a table file: a grid with column letters, row numbers, a formula bar and sheet tabs.

CSV, TSV and Excel files all draw through here, so they look the same. The grid fills the page and
scrolls in one place. The letters and the first row stay in view, and so do the row numbers. A
click on a cell shows its whole text in the bar over the grid. Sorting and the filter box come
from the script of the table widget (``deskc.tables``).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

MAX_CELL = 2000  # characters of one cell
PLAIN = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
GROUPED = re.compile(r"^-?[$€£]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?$|^-?[$€£]?\d+(?:\.\d+)?%?$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2}:\d{2})?$|^\d{2}:\d{2}:\d{2}$")
SAFE_INTEGER = 2**53
LETTERS = 26


@dataclass(frozen=True)
class Sheet:
    """The part of a file that is drawn.

    ``total`` is the number of rows of the file, and ``counted_all`` is false when it passed the
    limit. ``first_column`` is the number of the first column in the file (1 is A) and
    ``header_row`` the number of the row that holds the names. ``numbers`` gives the number of each
    drawn row in the file, when it is not the one after the header.
    """

    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    total: int
    counted_all: bool
    problem: str = ""
    numbers: tuple[int, ...] = ()
    first_column: int = 1
    header_row: int = 1  # 0: the file has no row of names
    nulls: frozenset[tuple[int, int]] = frozenset()  # (row, column) of the cells that hold a null


@dataclass(frozen=True)
class Panel:
    """One sheet of a page: its tab ``label`` and its ``body`` (a grid, or a note)."""

    label: str
    body: str
    hidden_sheet: bool = False


def number(text: str) -> float | None:
    """The value of a cell that is a number as written: ``12``, ``1,234.5``, ``12%``, ``$9``."""
    cell = text.strip()
    if not cell or not (PLAIN.match(cell) or GROUPED.match(cell)):
        return None
    if re.match(r"^-?[$€£]?0\d", cell):
        return None  # an id such as 007 is text
    value = float(re.sub(r"[,$€£%]", "", cell))
    return value if abs(value) < SAFE_INTEGER else None


def letters(column: int) -> str:
    """The name of a column: 1 is A, 26 is Z, 27 is AA."""
    name = ""
    while column > 0:
        column, rest = divmod(column - 1, LETTERS)
        name = chr(65 + rest) + name
    return name


def _kinds(sheet: Sheet) -> list[str]:
    """``number`` when every cell that is not empty is a number, ``date`` when every one is a date."""
    out: list[str] = []
    for index in range(len(sheet.columns)):
        cells = [r[index] for r in sheet.rows if index < len(r) and r[index].strip()]
        if cells and all(number(c) is not None for c in cells):
            out.append("number")
        elif cells and all(DATE.match(c.strip()) for c in cells):
            out.append("date")
        else:
            out.append("text")
    return out


def _head(sheet: Sheet, kinds: list[str]) -> str:
    """The letters row, which does nothing, and the row of names, which sorts."""
    marks = "".join(
        f"<th>{letters(sheet.first_column + i)}</th>" for i in range(len(sheet.columns))
    )
    names: list[str] = []
    for name, kind in zip(sheet.columns, kinds, strict=True):
        look = 'data-type="number" class="num"' if kind == "number" else 'data-type="text"'
        look = (
            look.replace('data-type="text"', 'data-type="text" class="num"')
            if kind == "date"
            else look
        )
        names.append(f'<th scope="col" tabindex="0" {look}>{html.escape(name)}</th>')
    corner = f'<th class="rn" data-type="number" tabindex="0" title="File order">{sheet.header_row or "#"}</th>'
    return (
        f'<thead><tr class="letters"><th class="rn"></th>{marks}</tr>'
        f'<tr class="names">{corner}{"".join(names)}</tr></thead>'
    )


def _body(sheet: Sheet, kinds: list[str]) -> str:
    out: list[str] = []
    for index, row in enumerate(sheet.rows):
        line = sheet.numbers[index] if sheet.numbers else sheet.header_row + index + 1
        cells = [f'<td class="rn" data-v="{line}">{line}</td>']
        for column in range(len(sheet.columns)):
            if (index, column) in sheet.nulls:
                cells.append('<td class="null"></td>')
                continue
            text = row[column] if column < len(row) else ""
            value = number(text) if kinds[column] == "number" else None
            if value is not None:
                look = f' class="num" data-v="{value!r}"'
            else:
                look = ' class="num"' if kinds[column] == "date" else ""
            cells.append(f"<td{look}>{html.escape(text)}</td>")
        out.append(f"<tr>{''.join(cells)}</tr>")
    return f"<tbody>{''.join(out)}</tbody>"


def _count(n: int, *, all_counted: bool) -> str:
    return f"{n:,}" if all_counted else f"more than {n:,}"


def grid(sheet: Sheet) -> str:
    """The bar, the formula bar and the table of a sheet, or a note when it has no columns."""
    if not sheet.columns:
        note = html.escape(sheet.problem or "The file is empty.")
        return f'<p class="deskc-table-note">{note}</p>'
    rows = "row" if sheet.total == 1 and sheet.counted_all else "rows"
    columns = "column" if len(sheet.columns) == 1 else "columns"
    base = f"{_count(sheet.total, all_counted=sheet.counted_all)} {rows}, {len(sheet.columns)} {columns}"
    notes: list[str] = []
    if len(sheet.rows) < sheet.total:
        notes.append(
            f"The first {len(sheet.rows):,} rows are shown. Sort and filter use these rows only."
        )
    if sheet.problem:
        notes.append(sheet.problem)
    kinds = _kinds(sheet)
    return (
        '<div class="deskc-table sheet"><div class="sheet-bar">'
        '<input type="search" placeholder="Filter rows" aria-label="Filter rows">'
        f'<span class="deskc-count" data-base="{html.escape(base)}" aria-live="polite">{html.escape(base)}</span>'
        f'<span class="sheet-note">{html.escape(" ".join(notes))}</span></div>'
        '<div class="sheet-formula"><span class="sheet-ref"></span><span class="sheet-value"></span></div>'
        f'<div class="deskc-table-scroll"><table>{_head(sheet, kinds)}{_body(sheet, kinds)}'
        "</table></div></div>"
    )


SHEET_STYLE = """<style>
body:has(.sheet-root){max-width:none;height:100vh;box-sizing:border-box;margin:0;padding:8px 10px 6px;
  display:flex;flex-direction:column;overflow:hidden}
.sheet-name{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.sheet-title{display:none}
.sheet-root{display:flex;flex-direction:column;flex:1;min-height:0;
  font:calc(13px*var(--scale,1))/20px var(--sans)}
.sheet-panel{display:flex;flex-direction:column;flex:1;min-height:0}
.sheet-panel.is-off{display:none}
.deskc-table.sheet{display:flex;flex-direction:column;flex:1;min-height:0;margin:0;font:inherit}
.sheet-bar{display:flex;gap:14px;align-items:center;padding-bottom:6px}
.deskc-table.sheet input{width:16em;margin:0;padding:3px 8px;border:1px solid var(--line,#c8cbc4);
  background:#fff;font:inherit;border-radius:2px}
.deskc-count,.sheet-note{color:var(--mute,#575c5a)}
.sheet-formula{display:flex;gap:6px;padding-bottom:6px}
.sheet-ref,.sheet-value{box-sizing:border-box;height:24px;padding:1px 8px;border:1px solid var(--line,#c8cbc4);
  background:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sheet-ref{width:5em;flex:none;color:var(--mute,#575c5a)}
.sheet-value{flex:1}
.deskc-table.sheet .deskc-table-scroll{flex:1;min-height:0;max-height:none;overflow:auto;background:#fff;
  border:1px solid #b9b9b9}
.deskc-table.sheet table{border-collapse:separate;border-spacing:0;width:auto;min-width:0;margin:0;font:inherit}
.deskc-table.sheet th,.deskc-table.sheet td{box-sizing:border-box;height:22px;min-width:4em;max-width:40ch;
  padding:0 8px;border:0;border-right:1px solid #e0e0e0;border-bottom:1px solid #e0e0e0;background:#fff;
  font-weight:400;text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:default}
.deskc-table.sheet .num{text-align:right}
.deskc-table.sheet td.null::after{content:"null";color:var(--mute,#575c5a);font-style:italic}
.deskc-table.sheet .letters th{position:sticky;top:0;z-index:2;background:#f3f3f3;color:#555;
  text-align:center;border-color:#c6c6c6}
.deskc-table.sheet .names th{position:sticky;top:22px;z-index:2;background:var(--soft,#e9ebe6);
  font-weight:600;cursor:pointer;border-color:#c6c6c6}
.deskc-table.sheet .rn{position:sticky;left:0;z-index:1;min-width:3em;max-width:none;background:#f3f3f3;
  color:#555;text-align:center;font-weight:400;border-color:#c6c6c6}
.deskc-table.sheet .letters .rn{z-index:4}
.deskc-table.sheet .names .rn{z-index:3;background:#f3f3f3}
.deskc-table.sheet td.sel{outline:2px solid var(--ink,#17191b);outline-offset:-2px}
.deskc-table.sheet tbody tr:hover{background:none}
.sheet-tabs{display:flex;gap:2px;padding-top:6px;overflow-x:auto;flex:none}
.sheet-tabs button{font:inherit;padding:2px 14px;border:1px solid var(--line,#c8cbc4);border-top:0;
  background:var(--soft,#e9ebe6);color:var(--ink,#17191b);border-radius:0 0 3px 3px;cursor:pointer}
.sheet-tabs button[aria-selected=true]{background:#fff;font-weight:600;border-bottom:2px solid var(--ink,#17191b)}
.sheet-tabs button.hidden-sheet{font-style:italic}
@media print{
  body:has(.sheet-root){height:auto;display:block;overflow:visible;padding:0}
  .sheet-name{position:static;width:auto;height:auto;clip:auto;margin:0 0 .6em;font-size:16pt}
  .sheet-title{display:block;margin:1em 0 .4em;font-size:12pt}
  .sheet-root{display:block;font-size:9pt}
  .sheet-panel,.sheet-panel.is-off{display:block}
  .sheet-panel + .sheet-panel{break-before:page}
  .sheet-tabs,.sheet-formula,.sheet-bar input{display:none}
  .deskc-table.sheet .deskc-table-scroll{overflow:visible;border:0}
  .deskc-table.sheet th,.deskc-table.sheet td{position:static!important}
  thead{display:table-header-group}
}
</style>"""

SHEET_SCRIPT = """<script>
(() => {
  const panels = [...document.querySelectorAll(".sheet-panel")];
  const tabs = [...document.querySelectorAll(".sheet-tabs button")];
  const show = (index) => {
    panels.forEach((p, i) => p.classList.toggle("is-off", i !== index));
    tabs.forEach((b, i) => b.setAttribute("aria-selected", String(i === index)));
    dispatchEvent(new Event("deskc-drawn"));  // comments look for their words again
    parent.postMessage({ deskc: "sheet", index }, "*");
  };
  tabs.forEach((b, i) => b.addEventListener("click", () => show(i)));
  if (tabs.length) show(0);
  window.addEventListener("message", (e) => {
    if (e.data?.deskc === "sheet-goto" && typeof e.data.index === "number") show(e.data.index);
  });
  for (const box of document.querySelectorAll(".deskc-table.sheet")) {
    const marks = [...box.querySelectorAll(".letters th")].map((th) => th.textContent);
    const ref = box.querySelector(".sheet-ref"), value = box.querySelector(".sheet-value");
    let chosen = null;
    box.querySelector("tbody").addEventListener("click", (e) => {
      const cell = e.target.closest("td");
      if (!cell || cell.classList.contains("rn")) return;
      chosen?.classList.remove("sel");
      chosen = cell;
      cell.classList.add("sel");
      ref.textContent = marks[cell.cellIndex] + cell.parentElement.cells[0].textContent;
      value.textContent = cell.textContent;
      value.title = cell.textContent;
    });
  }
})();
</script>"""


def grid_page(name: str, panels: list[Panel], problem: str = "") -> str:
    """A page body: the file name (seen in print), a grid for each sheet, and the tabs of the sheets."""
    parts = [
        SHEET_STYLE,
        f'<h1 class="sheet-name">{html.escape(name)}</h1><div class="sheet-root">',
    ]
    if problem:
        parts.append(f'<p class="deskc-table-note">{html.escape(problem)}</p>')
    parts.extend(
        f'<section class="sheet-panel"><h2 class="sheet-title">{html.escape(p.label)}</h2>{p.body}</section>'
        for p in panels
    )
    if len(panels) > 1:
        buttons = "".join(
            f'<button type="button" class="{"hidden-sheet" if p.hidden_sheet else ""}">{html.escape(p.label)}</button>'
            for p in panels
        )
        parts.append(f'<nav class="sheet-tabs" aria-label="Sheets">{buttons}</nav>')
    parts.append(f"</div>{SHEET_SCRIPT}")
    return "".join(parts)
