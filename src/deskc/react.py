"""React components in a page: a ``react`` block of markdown, or ``text/react`` script in HTML.

The page compiles the block itself. React, visx and a few d3 modules come from one vendored
file, built by ``scripts/vendor-react``. Nothing is fetched from outside.
"""

from __future__ import annotations

import re
from pathlib import Path

REACT_FILE = Path(__file__).parent / "static" / "vendor" / "react-19.3.1-visx-4.0.0.min.js"
REACT_URL = f"/vendor/{REACT_FILE.name}"
REACT_BLOCK = re.compile(
    r"""<pre[^>]*\bclass=["']?(?:[^"'>]*\s)?react(?=["'\s>])|<script[^>]*\btype=["']?text/react\b""",
    re.IGNORECASE,
)

REACT_RUNNER = f"""<script src="{REACT_URL}"></script>
<style>
.deskc-react{{margin:16px 0;overflow-x:auto}}
.deskc-react[data-deskc-broken]{{text-align:left;background:#fdf1f0;padding:10px}}
.deskc-react[data-deskc-broken]::before{{content:"React error: " attr(data-deskc-broken);
  display:block;color:#b3261e;font:13px/1.4 ui-monospace,monospace;white-space:pre-wrap}}
</style>
<script>
// After the diagrams, so that print, pins and the report wait for both.
window.deskcReady = Promise.resolve(window.deskcReady).then(async () => {{
  const kit = window.deskcReact;
  if (!kit) return;
  const React = kit.modules.react;
  const data = window.deskcData || ((name) => {{ throw new Error(`no data file "${{name}}". The page has none`); }});
  const modules = {{ ...kit.modules, deskc: {{ data }} }};
  const need = (name) => {{
    if (Object.hasOwn(modules, name)) return modules[name];
    const all = Object.keys(modules);  // short, so that the report to the agent has them all
    const visx = all.filter((m) => m.startsWith("@visx/")).map((m) => m.slice(6));
    throw new Error(`cannot import "${{name}}". You can import ${{all.filter((m) => !m.startsWith("@visx/")).join(", ")}}`
      + ` and @visx/ ${{visx.join(", ")}}`);
  }};
  let n = 0;
  // Sucrase tries an arrow function twice and reports the failure of the second try: always at the
  // "=>" (line 1 for the first arrow). An async arrow is read once, so the same error then has its
  // real position. Each "=>" error is retried with "async " before that arrow (a column shift of 6).
  const compile = (text) => {{
    const run = (t) => kit.transform(t, {{ transforms: ["jsx", "typescript", "imports"], jsxRuntime: "automatic", production: true }});
    try {{ return run(text); }} catch (first) {{
      const rows = text.split("\\n");
      const shifted = [];  // [line, column] of each "async " put in
      let error = first;
      for (let i = 0; i < 10; i++) {{
        const loc = error?.loc;
        const row = loc && rows[loc.line - 1];
        if (!row || !row.startsWith("=>", loc.column - 1)) break;
        let at = loc.column - 1;
        while (at > 0 && row[at - 1] === " ") at--;
        if (row[at - 1] === ")") {{
          for (let depth = 0; at > 0; at--) {{
            depth += row[at - 1] === ")" ? 1 : row[at - 1] === "(" ? -1 : 0;
            if (!depth) {{ at--; break; }}
          }}
        }} else while (at > 0 && /[\\w$]/.test(row[at - 1])) at--;
        rows[loc.line - 1] = row.slice(0, at) + "async " + row.slice(at);
        shifted.push([loc.line, at]);
        try {{ run(rows.join("\\n")); throw first; }} catch (next) {{ if (next === first) throw first; error = next; }}
      }}
      if (error === first || !error.loc) throw first;
      let {{ line, column }} = error.loc;
      for (const [l, c] of shifted) if (l === line && c < column - 1) column -= 6;
      error.loc = {{ line, column }};
      throw error;
    }}
  }};
  const mounts = [];
  for (const source of document.querySelectorAll('pre.react, script[type="text/react"]')) {{
    const mount = document.createElement("div");
    mount.className = "deskc-react";
    for (const {{ name, value }} of source.attributes)
      if (name.startsWith("data-")) mount.setAttribute(name, value);  // the mark of a changed block
    mounts.push(mount);
    if (source.closest("head")) document.body.append(mount);
    else source.replaceWith(mount);
    const broke = (error) => {{
      const lines = source.textContent.split("\\n");
      let why = String(error?.message || error);
      const loc = error?.loc;
      // A syntax error: the line before, the line, and a caret under the column.
      if (loc && lines[loc.line - 1] !== undefined) {{
        const show = [];
        if (loc.line > 1) show.push(lines[loc.line - 2]);
        show.push(lines[loc.line - 1], " ".repeat(Math.max(loc.column, 0)) + "^");
        why = `${{why.replace(/ \\(\\d+:\\d+\\)$/, "")}} (line ${{loc.line}})\\n${{show.join("\\n")}}`;
      }} else {{
        // A runtime error: the frame in the block. new Function puts 2 header lines before the code.
        const at = /react-block-\\d+\\.js:(\\d+):(\\d+)/.exec(error?.stack || "");
        const text = at && lines[Number(at[1]) - 3];
        if (text !== undefined && text !== "" && at) why += `\\nline ${{Number(at[1]) - 2}}: ${{text.trim()}}`;
      }}
      // Sucrase gives no position for this one, so the line is found in the source.
      const xlink = /\\s(xlink|xml|xmlns):[a-z]+=/i;
      if (why.startsWith("Expected either /> or > at the end of the tag") && xlink.test(source.textContent)) {{
        const row = lines.findIndex((l) => xlink.test(l));
        why = `JSX has no "xlink:href". Write href (or xlinkHref).\\nline ${{row + 1}}: ${{lines[row].trim()}}`;
      }}
      mount.setAttribute("data-deskc-broken", why.slice(0, 600));
    }};
    try {{
      const {{ code }} = compile(source.textContent);
      const module = {{ exports: {{}} }};
      new Function("require", "module", "exports", "React", `${{code}}\\n//# sourceURL=react-block-${{++n}}.js`)(
        need, module, module.exports, React);
      const Component = module.exports.default;
      if (!Component) throw new Error("the block has no `export default` component");
      const slide = mount.closest("section");
      // A printed page is narrower than a window, and its width is not known while drawing.
      if (!slide && new URLSearchParams(location.search).has("print")) mount.style.maxWidth = "680px";
      let width = mount.clientWidth || (slide ? 1100 : 720);  // a hidden slide has no width yet
      const root = kit.modules["react-dom/client"].createRoot(mount, {{ onUncaughtError: broke }});
      const draw = () =>
        kit.modules["react-dom"].flushSync(() => root.render(React.createElement(Component, {{ width }})));
      draw();
      // Again with the new width, a limited number of times: a component that is wider than the
      // width it gets must not grow without end.
      let left = 30;
      addEventListener("resize", () => {{ left = 30; }});
      new ResizeObserver(() => {{
        const now = mount.clientWidth;
        if (!now || Math.abs(now - width) < 2 || mount.hasAttribute("data-deskc-broken") || !left--) return;
        width = now;
        draw();
        dispatchEvent(new Event("deskc-drawn"));
      }}).observe(mount);
    }} catch (error) {{
      broke(error);
    }}
  }}
  await new Promise((done) => setTimeout(done, 50));  // effects, and an error from one
  for (const mount of mounts) {{
    // The size in the layout, not on screen: slides in a small card are scaled to almost nothing.
    const seen = [mount, ...mount.querySelectorAll("*")]
      .some((el) => el.offsetHeight > 0 || el.height?.baseVal?.value > 0);
    if (!seen && mount.offsetParent && !mount.hasAttribute("data-deskc-broken"))
      mount.setAttribute("data-deskc-broken", "the component drew nothing. A chart needs a width and a height in pixels");
  }}
  dispatchEvent(new Event("deskc-drawn"));
}});
</script>"""


def has_react(page: str) -> bool:
    """Whether a page has a React block to run."""
    return REACT_BLOCK.search(page) is not None
