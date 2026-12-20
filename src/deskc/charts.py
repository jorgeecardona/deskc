"""A ``chart`` block: a data file of the document drawn as a line, bar, area or scatter chart.

````markdown
```chart
type: line
data: sales.csv
x: month
y: [north, south]
title: Units sold per month
```
````

The server checks the settings against the data file and writes the rows into the page, with a
plain table of them under the chart. A script draws the chart with visx, the library a ``react``
block already loads, so a chart adds no library. A chart that cannot be drawn becomes a visible
error, which ``chart_errors`` finds.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any, cast

import yaml

from deskc.data import data_files, parse_data
from deskc.react import REACT_URL

TYPES = ("line", "bar", "area", "scatter")
KEYS = (
    "type",
    "data",
    "rows",
    "x",
    "y",
    "color",
    "title",
    "x_label",
    "y_label",
    "format",
    "height",
)
MAX_ROWS = 5000
MIN_HEIGHT = 120
MAX_HEIGHT = 1200
BLOCK = re.compile(
    r"<pre\b[^>]*\bclass=[\"']?chart[\"']?[^>]*>(.*?)</pre>", re.IGNORECASE | re.DOTALL
)
ERROR_CLASS = "deskc-chart-error"
ERRORS = re.compile(rf'<p class="{ERROR_CLASS}">(.*?)</p>', re.DOTALL)
# A d3-format specifier: "$,.2f", ".0%", "s".
FORMAT = re.compile(r"^(?:.?[<>=^])?[+\- (]?[$#]?0?\d*,?(?:\.\d+)?~?[a-zA-Z%]?$")
SCRIPT = Path(__file__).parent / "static" / "chart.js"


def _list(spec: dict[str, Any], key: str) -> list[str]:
    value = spec.get(key)
    if isinstance(value, str | int | float) and not isinstance(value, bool):
        return [str(value)]
    if isinstance(value, list):
        items = cast("list[object]", value)
        if items and all(isinstance(v, str | int | float) for v in items):
            return [str(v) for v in items]
    raise ValueError(f"{key} is a column name, or a list of column names such as [north, south]")


def _rows(spec: dict[str, Any], folder: Path) -> list[dict[str, object]]:
    """The rows of the block: its data file, or its inline ``rows``."""
    if "rows" in spec and "data" in spec:
        raise ValueError("write data: (a file) or rows: (a short list), not both")
    found: object
    if "rows" in spec:
        found = spec["rows"]
    else:
        name = spec.get("data")
        if not isinstance(name, str):
            raise ValueError(
                "the block needs data: the name of a data file such as sales.csv, "
                "or rows: with a short list of rows"
            )
        if folder / name not in data_files(folder):
            have = ", ".join(p.name for p in data_files(folder)) or "none"
            raise ValueError(f"the document has no data file {name}. It has: {have}")
        found = parse_data(name, (folder / name).read_text(encoding="utf-8"))
    items = cast("list[object]", found) if isinstance(found, list) else []
    if not items or not all(isinstance(r, dict) for r in items):
        raise ValueError("the data must be a CSV, or a JSON list of objects, with at least one row")
    if len(items) > MAX_ROWS:
        raise ValueError(f"a chart draws at most {MAX_ROWS:,} rows, the data has {len(items):,}")
    return cast("list[dict[str, object]]", found)


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _look(spec: dict[str, Any]) -> tuple[object, int]:
    """The ``format`` and ``height`` of a block. Raises ``ValueError`` if either is wrong."""
    fmt = spec.get("format")
    if fmt is not None and not (isinstance(fmt, str) and FORMAT.match(fmt)):
        raise ValueError(
            f"format is a d3 number format such as ',.0f' or '$,.2f' or '.0%', not {fmt}"
        )
    height = spec.get("height", 320)
    if (
        not isinstance(height, int)
        or isinstance(height, bool)
        or not MIN_HEIGHT <= height <= MAX_HEIGHT
    ):
        raise ValueError(f"height is a number of pixels from {MIN_HEIGHT} to {MAX_HEIGHT}")
    return fmt, height


def _columns(
    spec: dict[str, Any], rows: list[dict[str, object]], kind: object
) -> tuple[str, list[str], str | None]:
    """The ``x``, ``y`` and ``color`` columns, checked against the rows."""
    columns = list(dict.fromkeys(name for row in rows for name in row))
    x = _list(spec, "x")
    if len(x) != 1:
        raise ValueError("x is one column name")
    y = _list(spec, "y")
    color = None if spec.get("color") is None else str(spec["color"])
    if color is not None and len(y) != 1:
        raise ValueError("color splits one y column into series, so y is one column")
    for key, names in (("x", x), ("y", y), ("color", [color] if color else [])):
        for name in names:
            if name not in columns:
                raise ValueError(
                    f"{key}: the data has no column {name}. Columns: {', '.join(columns)}"
                )
    for name in y:
        if not any(_number(r.get(name)) for r in rows):
            raise ValueError(f"y: column {name} has no numbers")
    if kind == "scatter" and not any(_number(r.get(x[0])) for r in rows):
        raise ValueError(f"a scatter chart needs numbers in x, and column {x[0]} has none")
    return x[0], y, color


def check(spec: dict[str, Any], folder: Path) -> dict[str, Any]:
    """The settings of one block with its rows. Raises ``ValueError`` with what is wrong."""
    unknown = [k for k in spec if k not in KEYS]
    if unknown:
        raise ValueError(f"a chart has no option {unknown[0]}. Options: {', '.join(KEYS)}")
    kind = spec.get("type", "line")
    if kind not in TYPES:
        raise ValueError(f"type is one of {', '.join(TYPES)}, not {kind}")
    rows = _rows(spec, folder)
    x, y, color = _columns(spec, rows, kind)
    fmt, height = _look(spec)
    used = [x, *y, *([color] if color else [])]
    labels = {k: str(spec[k]) for k in ("title", "x_label", "y_label") if spec.get(k) is not None}
    return {
        "type": kind,
        "x": x,
        "y": y,
        "color": color,
        "format": fmt,
        "height": height,
        **labels,
        "rows": [{c: r.get(c) for c in used} for r in rows],
    }


def _table(chart: dict[str, Any]) -> str:
    """The rows as a plain table, shown when a person opens "Data"."""
    columns = [chart["x"], *chart["y"], *([chart["color"]] if chart["color"] else [])]
    head = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
    body = "".join(
        "<tr>"
        + "".join(f"<td>{html.escape(str(r[c] if r[c] is not None else ''))}</td>" for c in columns)
        + "</tr>"
        for r in chart["rows"]
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def draw(spec: dict[str, Any], folder: Path) -> str:
    """The element for one block's settings. Raises ``ValueError`` with what is wrong."""
    chart = check(spec, folder)
    data = html.escape(json.dumps(chart, ensure_ascii=False, separators=(",", ":")), quote=True)
    return (
        f'<div class="deskc-chart" data-chart="{data}"><div class="deskc-chart-view"></div>'
        f'<details class="deskc-chart-data"><summary>Data</summary>{_table(chart)}</details></div>'
    )


def _error(message: str) -> str:
    first = message.strip().splitlines()[0] if message.strip() else "bad block"
    return f'<p class="{ERROR_CLASS}">Chart: {html.escape(first)}</p>'


def draw_charts(page: str, folder: Path) -> str:
    """``page`` with each ``chart`` block drawn from the data files in ``folder``."""

    def one(found: re.Match[str]) -> str:
        try:
            spec = yaml.safe_load(html.unescape(found.group(1)))
            if not isinstance(spec, dict):
                return _error("the block is a list of key: value, starting with type: and data:")
            return draw(cast("dict[str, Any]", spec), folder)
        except (ValueError, TypeError, OverflowError, yaml.YAMLError, UnicodeDecodeError) as error:
            return _error(str(error))

    return BLOCK.sub(one, page)


def has_chart(page: str) -> bool:
    """Whether a page has a drawn chart, for the script that draws it."""
    return 'class="deskc-chart"' in page


def chart_errors(page: str) -> list[str]:
    """The reasons the charts of a drawn page could not be drawn."""
    return [html.unescape(m) for m in ERRORS.findall(page)]


CHART_CSS = """<style>
.deskc-chart{margin:20px 0;font:14px/1.4 var(--sans,system-ui);color:var(--ink,#17191b)}
.deskc-chart-title{font:600 15px/1.3 var(--sans,system-ui);margin:0 0 6px}
.deskc-chart-view{position:relative}
.deskc-chart svg:focus-visible,.deskc-chart-focus{outline:2px solid var(--accent,#8c2f1b)!important;outline-offset:2px}
.deskc-chart-tip{position:absolute;pointer-events:none;z-index:3;background:var(--ink,#17191b);color:var(--paper,#f3f4f1);
  font:12px/1.4 var(--sans,system-ui);padding:6px 9px;border-radius:5px;white-space:nowrap}
.deskc-chart-tip-head{font-weight:600;margin-bottom:2px}
.deskc-chart-tip-row{display:flex;align-items:center;gap:6px}
.deskc-chart-tip-row b{margin-left:auto;padding-left:14px;font-variant-numeric:tabular-nums}
.deskc-chart-sw{-webkit-print-color-adjust:exact;print-color-adjust:exact;width:10px;height:10px;border-radius:2px;display:inline-block;flex:none}
.deskc-chart-legend{display:flex;flex-wrap:wrap;gap:6px 10px;margin:8px 0 0}
.deskc-chart-legend button{display:flex;align-items:center;gap:6px;font:13px var(--sans,system-ui);
  color:var(--ink,#17191b);background:none;border:1px solid var(--line,#c8cbc4);border-radius:5px;padding:3px 9px;cursor:pointer}
.deskc-chart-legend button[aria-pressed=false]{opacity:.55;text-decoration:line-through}
.deskc-chart-legend button:disabled{cursor:default}
.deskc-chart-data{margin-top:6px;font-size:13px;color:var(--mute,#575c5a)}
.deskc-chart-data summary{cursor:pointer}
.deskc-chart-data table{display:block;max-height:240px;overflow:auto;margin:6px 0}
.deskc-chart[data-deskc-broken]{background:#fdf1f0;padding:10px}
.deskc-chart[data-deskc-broken]::before{content:"Chart error: " attr(data-deskc-broken);display:block;color:#b3261e;white-space:pre-wrap}
.deskc-chart-error{color:#9b2c1f;background:none;padding:8px 10px;font:13px system-ui}
@media print{.deskc-chart{break-inside:avoid}.deskc-chart-data{display:none}
  .deskc-chart-legend button{border-color:transparent;padding-left:0}}
</style>"""


def chart_runner(*, with_bundle: bool) -> str:
    """The style and script that draw the charts of a page. ``with_bundle`` adds React and visx."""
    bundle = f'<script src="{REACT_URL}"></script>' if with_bundle else ""
    script = SCRIPT.read_text(encoding="utf-8")
    return (
        f"{bundle}{CHART_CSS}<script>{script}\n"
        "window.deskcReady = Promise.resolve(window.deskcReady).then(() => {\n"
        "  window.deskcDrawCharts();\n"
        '  dispatchEvent(new Event("deskc-drawn"));\n'
        "});</script>"
    )
