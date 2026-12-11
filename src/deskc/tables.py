"""A ``table`` block: a data file of the document drawn as a table a person can sort and filter.

````markdown
```table
data: sales.csv
columns:
  amount: {label: Amount, prefix: "$", decimals: 2, total: sum}
```
````

The server draws the rows, so a comment can quote them and a page without script still reads. A
small script adds sorting, a filter box and the totals of the rows left.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, cast

import yaml

from deskc.data import data_files, parse_data

MAX_DRAWN = 2000
TOTALS = ("sum", "avg", "min", "max", "count")
BLOCK = re.compile(
    r"<pre\b[^>]*\bclass=[\"']?table[\"']?[^>]*>(.*?)</pre>", re.IGNORECASE | re.DOTALL
)
ERROR_CLASS = "deskc-table-error"
ERRORS = re.compile(rf'<p class="{ERROR_CLASS}">(.*?)</p>', re.DOTALL)
OPTIONS = {"label", "prefix", "suffix", "decimals", "total", "thousands"}
SAFE_INTEGER = 2**53
QUOTE = "Write a name that is a number, yes or no in quotes."


def _number(value: object) -> bool:
    """Whether a cell is a number the table can add. A very large integer is shown as text."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return not isinstance(value, int) or abs(value) < SAFE_INTEGER


def _rows(found: object) -> list[dict[str, object]]:
    """The rows of a data file: a list of objects, in a JSON file too."""
    items = cast("list[object]", found) if isinstance(found, list) else []
    if not isinstance(found, list) or not all(isinstance(r, dict) for r in items):
        raise ValueError("the data must be a CSV, or a JSON list of objects")
    return cast("list[dict[str, object]]", found)


def _columns(rows: list[dict[str, object]], options: object) -> dict[str, dict[str, Any]]:
    """The columns in file order, each with its options. Raises ``ValueError`` on a bad one."""
    names = list(dict.fromkeys(name for row in rows for name in row))
    given = (
        {str(k): v for k, v in cast("dict[Any, Any]", options).items()}
        if isinstance(options, dict)
        else {}
    )
    if options is not None and not isinstance(options, dict):
        raise ValueError("columns must list a column name with its options")
    out: dict[str, dict[str, Any]] = {}
    for name in names:
        spec: object = given.get(name) or {}
        if not isinstance(spec, dict):
            raise ValueError(f"the options of column {name} must be a list of key: value")  # noqa: TRY004
        options = cast("dict[str, Any]", spec)
        unknown = set(options) - OPTIONS
        if unknown:
            raise ValueError(f"column {name} has no option {min(unknown)}")
        if options.get("total") not in (None, *TOTALS):
            raise ValueError(f"total of {name} must be one of {', '.join(TOTALS)}")
        out[name] = dict(options)
    missing = [name for name in given if name not in out]
    if missing:
        raise ValueError(f"the data has no column {missing[0]}. {QUOTE}")
    return out


def _decimals(values: list[object], spec: dict[str, Any]) -> int:
    if isinstance(spec.get("decimals"), int):
        return max(0, min(8, spec["decimals"]))
    return 2 if any(isinstance(v, float) and not v.is_integer() for v in values) else 0


def show(value: object, decimals: int, spec: dict[str, Any]) -> str:
    """One cell as text: numbers with thousands separators, ``prefix`` and ``suffix``."""
    if value is None:
        return ""
    if not _number(value):
        return str(value)
    separator = "," if spec.get("thousands", True) else ""
    return f"{spec.get('prefix', '')}{cast('float', value):{separator}.{decimals}f}{spec.get('suffix', '')}"


def total(values: list[object], how: str) -> float | None:
    """The sum, average, minimum, maximum or count of the numbers in ``values``."""
    numbers = [float(cast("float", v)) for v in values if _number(v)]
    if how == "count":
        return float(len([v for v in values if v is not None]))
    if not numbers:
        return None
    return {
        "sum": sum(numbers),
        "avg": sum(numbers) / len(numbers),
        "min": min(numbers),
        "max": max(numbers),
    }[how]


type Layout = dict[str, tuple[int, dict[str, Any]]]


def _load(spec: dict[str, Any], folder: Path) -> tuple[list[dict[str, object]], Layout, str | None]:
    """The rows, the columns with their number of decimals, and the key column of a block."""
    name = spec.get("data")
    if not isinstance(name, str):
        raise ValueError("the block needs data: the name of a data file, such as sales.csv")  # noqa: TRY004
    path = folder / name
    if path not in data_files(folder):
        have = ", ".join(p.name for p in data_files(folder)) or "none"
        raise ValueError(f"the document has no data file {name}. It has: {have}")
    rows = _rows(parse_data(name, path.read_text(encoding="utf-8")))
    columns = _columns(rows, spec.get("columns"))
    key = None if spec.get("key") is None else str(spec["key"])
    if key is not None and key not in columns:
        raise ValueError(f"key {key} is not a column. {QUOTE}")
    if key is not None and len({repr(r.get(key)) for r in rows}) != len(rows):
        raise ValueError(f"key {key} must be different in every row")
    layout = {
        column: (_decimals([r.get(column) for r in rows], options), options)
        for column, options in columns.items()
    }
    return rows, layout, key


def _head(layout: Layout, rows: list[dict[str, object]]) -> str:
    cells: list[str] = []
    for column, (decimals, options) in layout.items():
        numeric = any(_number(r.get(column)) for r in rows)
        attrs = f' data-dec="{decimals}" data-pre="{html.escape(str(options.get("prefix", "")))}"'
        attrs += f' data-suf="{html.escape(str(options.get("suffix", "")))}"'
        attrs += ' data-type="number" class="num"' if numeric else ' data-type="text"'
        if options.get("thousands", True) is False:
            attrs += ' data-grp="0"'
        if options.get("total"):
            attrs += f' data-total="{options["total"]}"'
        label = html.escape(str(options.get("label", column)))
        cells.append(f'<th scope="col" tabindex="0"{attrs}>{label}</th>')
    return f"<thead><tr>{''.join(cells)}</tr></thead>"


def _foot(layout: Layout, shown: list[dict[str, object]]) -> str:
    if not any(o.get("total") for _, o in layout.values()):
        return ""
    cells: list[str] = []
    for index, (column, (decimals, options)) in enumerate(layout.items()):
        how = options.get("total")
        value = total([r.get(column) for r in shown], how) if how else None
        if how == "count":
            text = show(value, 0, {})
        else:
            more = max(decimals, 2) if how == "avg" else decimals  # an average needs a fraction
            text = show(value, more, options) if value is not None else ""
        text = text or ("Total" if index == 0 else "")
        cells.append(f"<td{' class=num' if how else ''}>{html.escape(text)}</td>")
    return f"<tfoot><tr>{''.join(cells)}</tr></tfoot>"


def _body(layout: Layout, shown: list[dict[str, object]], key: str | None) -> str:
    out: list[str] = []
    for row in shown:
        cells: list[str] = []
        for column, (decimals, options) in layout.items():
            value = row.get(column)
            data = f' data-v="{value}" class="num"' if _number(value) else ""
            cells.append(f"<td{data}>{html.escape(show(value, decimals, options))}</td>")
        mark = f' data-key="{html.escape(str(row.get(key)))}"' if key else ""
        out.append(f"<tr{mark}>{''.join(cells)}</tr>")
    return f"<tbody>{''.join(out)}</tbody>"


def draw(spec: dict[str, Any], folder: Path) -> str:
    """The table for one block's settings. Raises ``ValueError`` with what is wrong."""
    rows, layout, key = _load(spec, folder)
    shown = rows[:MAX_DRAWN]
    note = ""
    if len(rows) > MAX_DRAWN:
        note = f'<p class="deskc-table-note">The first {MAX_DRAWN:,} of {len(rows):,} rows.</p>'
    return (
        '<div class="deskc-table"><input type="search" placeholder="Filter rows" '
        'aria-label="Filter rows"><div class="deskc-table-scroll"><table>'
        f"{_head(layout, rows)}{_body(layout, shown, key)}{_foot(layout, shown)}"
        f"</table></div>{note}</div>"
    )


def _error(message: str) -> str:
    first = message.strip().splitlines()[0] if message.strip() else "bad block"
    return f'<p class="{ERROR_CLASS}">Table: {html.escape(first)}</p>'


def draw_tables(page: str, folder: Path) -> str:
    """``page`` with each ``table`` block drawn from the data files in ``folder``.

    A block that cannot be drawn becomes a visible error, which ``table_errors`` finds.
    """

    def one(found: re.Match[str]) -> str:
        try:
            spec = yaml.safe_load(html.unescape(found.group(1)))
            if not isinstance(spec, dict):
                return _error("the block is a list of key: value, starting with data:")
            return draw(cast("dict[str, Any]", spec), folder)
        except (ValueError, TypeError, OverflowError, yaml.YAMLError, UnicodeDecodeError) as error:
            return _error(str(error))

    return BLOCK.sub(one, page)


def has_table(page: str) -> bool:
    """Whether a page has a drawn table, for the script that sorts it."""
    return 'class="deskc-table"' in page or 'class="deskc-table sheet"' in page


def table_errors(page: str) -> list[str]:
    """The reasons the tables of a drawn page could not be drawn."""
    return [html.unescape(m) for m in ERRORS.findall(page)]


TABLE_RUNNER = """<style>
.deskc-table{margin:16px 0;font:14px/1.4 var(--sans,system-ui)}
.deskc-table input{width:100%;box-sizing:border-box;padding:6px 8px;margin-bottom:6px;font:inherit;
  border:0;border-bottom:1px solid var(--ink,#17191b);background:none;border-radius:2px}
.deskc-table-scroll{max-height:70vh;overflow:auto;border:0;border-top:1px solid var(--ink,#17191b);
  border-bottom:1px solid var(--ink,#17191b);border-radius:0}
.deskc-table table{display:table;border-collapse:separate;border-spacing:0;width:100%;
  margin:0;font-size:inherit}
.deskc-table th,.deskc-table td{border:0;border-bottom:1px solid var(--faint,#dcded8);padding:5px 10px;
  text-align:left;white-space:nowrap}
.deskc-table .num{text-align:right;font-variant-numeric:tabular-nums}
.deskc-table th{position:sticky;top:0;background:var(--paper,#f3f4f1);border-bottom:1px solid var(--ink,#17191b);cursor:pointer;user-select:none;z-index:1}
.deskc-table th[aria-sort=ascending]::after{content:" \\25B2";font-size:10px}
.deskc-table th[aria-sort=descending]::after{content:" \\25BC";font-size:10px}
.deskc-table tfoot td{position:sticky;bottom:0;background:var(--paper,#f3f4f1);font-weight:600;
  border-top:1px solid var(--ink,#17191b)}
.deskc-table tbody tr:hover{background:var(--soft,#e9ebe6)}
.deskc-table.sheet td{max-width:40ch;overflow:hidden;text-overflow:ellipsis}
.deskc-table.sheet table{width:auto;min-width:min(100%,32em)}
.deskc-count{margin-left:10px;color:var(--mute,#575c5a)}
.deskc-table-note{color:var(--mute,#575c5a);font:13px var(--sans,system-ui)}
.deskc-table-error{color:#9b2c1f;background:none;padding:8px 10px;font:13px system-ui}
@media print{.deskc-table input{display:none}.deskc-table-scroll{max-height:none;overflow:visible}}
</style>
<script>
for (const box of document.querySelectorAll(".deskc-table")) {
  const table = box.querySelector("table"), body = table.tBodies[0];
  const heads = [...table.tHead.rows[0].cells], rows = [...body.rows], first = [...rows];
  const total = {
    sum: (v) => v.reduce((a, b) => a + b, 0), avg: (v) => v.reduce((a, b) => a + b, 0) / v.length,
    min: (v) => Math.min(...v), max: (v) => Math.max(...v), count: (v) => v.length,
  };
  const changed = () => dispatchEvent(new Event("deskc-drawn"));  // comments look for their words again
  const totals = () => {
    const foot = table.tFoot?.rows[0];
    if (!foot) return;
    const shown = rows.filter((r) => !r.hidden);
    heads.forEach((th, i) => {
      const how = th.dataset.total;
      if (!how) return;
      const v = shown.map((r) => r.cells[i].dataset.v).filter((x) => x !== undefined).map(Number);
      const n = how === "count" ? shown.filter((r) => r.cells[i].textContent).length : v.length;
      const d = how === "count" ? 0 : how === "avg" ? Math.max(2, Number(th.dataset.dec)) : Number(th.dataset.dec);
      const [pre, suf] = how === "count" ? ["", ""] : [th.dataset.pre, th.dataset.suf];
      foot.cells[i].textContent = !n ? "" : pre + total[how](how === "count" ? Array(n) : v)
        .toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: th.dataset.grp !== "0" }) + suf;
    });
  };
  const sort = (index) => {
    const th = heads[index], was = th.getAttribute("aria-sort");
    heads.forEach((h) => h.removeAttribute("aria-sort"));
    const dir = was === "ascending" ? "descending" : was === "descending" ? null : "ascending";
    if (dir) th.setAttribute("aria-sort", dir);
    const numeric = th.dataset.type === "number";
    // A number column sorts by value; a cell that is not a number, or is empty, goes last.
    const cell = (r) => numeric ? r.cells[index].dataset.v : r.cells[index].textContent;
    const order = dir ? [...rows].sort((a, b) => {
      const x = cell(a), y = cell(b);
      const gone = (v) => v === undefined || v === "";
      if (gone(x) || gone(y)) return gone(x) === gone(y) ? 0 : gone(x) ? 1 : -1;
      const c = numeric ? Number(x) - Number(y) : String(x).localeCompare(String(y), undefined, { numeric: true });
      return dir === "ascending" ? c : -c;
    }) : first;
    body.append(...order);
    changed();
  };
  heads.forEach((th, i) => {
    th.addEventListener("click", () => sort(i));
    th.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sort(i); } });
  });
  box.querySelector("input").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    for (const r of rows) r.hidden = !!q && !r.textContent.toLowerCase().includes(q);
    totals();
    count();
    changed();
  });
  const count = () => {
    const note = box.querySelector(".deskc-count");
    const n = rows.filter((r) => !r.hidden).length;
    if (note) note.textContent = n === rows.length ? "" : `${n.toLocaleString("en-US")} of ${rows.length.toLocaleString("en-US")} rows`;
  };
}
</script>"""
