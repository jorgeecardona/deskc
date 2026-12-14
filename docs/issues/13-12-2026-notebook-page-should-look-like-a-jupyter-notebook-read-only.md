---
title: "Notebook page should look like a Jupyter notebook (read only)"
status: done
area: core
filed: 2026-12-13
scope: S
verify: probe
---

Jorge wants a notebook in deskc to look close to the original Jupyter format, read only. Nothing
runs: no kernel, no run button, no editing. The styles are in `NOTEBOOK_STYLE` in
`src/deskc/notebook.py`.

## Observed (2026-12-13, 1280 px wide, light style)

The page, the text cells, the code cells and the outputs all have the same grey background, so
nothing shows where a cell starts or ends. Compared with Jupyter:

1. **Code cell:** a thin line above it is the only edge. In Jupyter the input is a box.
2. **Text output:** printed text and the result (`45`) share one block, with no box and no label.
   In Jupyter each result has its own `Out [n]:` prompt.
3. **HTML output:** a white frame with an unstyled Times table and a fixed height of about 200 px,
   so most of it is empty. Jupyter shows a pandas table inline, in the page font.
4. **Error output:** only red text. Jupyter puts the traceback in a pale red box.

## Done

Make a notebook look like it does in JupyterLab (light theme), read only:

1. **Input:** a box with a light grey background and a thin border. The prompt `In [n]:` sits left
   of the box in monospace, in blue. A cell that never ran shows `In [ ]:`.
2. **Output:** below the input, with no box, on the page background. The prompt `Out [n]:` sits
   left, in orange, only for a result (`execute_result`). Printed text and images have no prompt,
   as in Jupyter.
3. **Error output:** a pale red background. A printed `stderr` stream has the same one.
4. **HTML output:** drawn inline in the cell, not in a fixed frame, with the pandas table styled
   as in Jupyter (right-aligned numbers, thin row lines, grey header). Scripts stay blocked. If
   a frame is still needed to block scripts, it must fit its content.
5. **Text cells:** rendered markdown with no box, as now.
6. The left gutter that holds the prompts is the same width for every cell, and goes above the
   cell on a narrow screen (390 px).
7. Dark mode and the three reading styles (`Aa` button: sans, serif, editorial) keep the same
   structure with their own colors.

Verified by screenshots of the same demo notebook (one cell of each kind above), before and
after, at 1280 px and 390 px, in each reading style and in dark mode. Put the screenshots in
`product/shots/`. Keep the demo notebook in `tests/` so the check can be repeated. A first copy
is at `/tmp/claude-1000/s/938585713367/scratchpad/nbdemo/notebooks/sales.ipynb` (it may be gone).

## Deliberately NOT doing

- No kernel, no run button, no editing, no widgets. Read only.
- No change to what a notebook shows. Scripts in an HTML output stay blocked.
- No setting to choose a look. One look for all notebooks.

## Result (2026-12-14)

Done in `src/deskc/notebook.py`. Screenshots of `tests/demo_notebook/` are in `product/shots/`:
`notebook-before-*` (1280 px and 390 px, sans) and `notebook-after-*` (each at 1280 px and 390 px,
in sans, serif and editorial).

- The HTML frame fits its content. A page without an origin cannot read the height of a frame
  from the same origin, so the frame has `sandbox="allow-scripts"` and a Content-Security-Policy
  that allows one script, found by its nonce. That script only sends the height to the page. A
  script of the notebook has no nonce and does not run.
- Dark mode (point 7): deskc has no dark mode yet, so there is nothing to keep. The notebook
  colors are CSS variables on `html` (`--nb-in`, `--nb-out`, `--nb-box`, `--nb-edge`, `--nb-err`),
  so a dark theme sets them in one place.

## Follow-up (2026-12-14)

Jorge's review of the first version: the cells were hard to tell apart, the code and its result ran
together, and a data frame looked like a LaTeX table. Changed, with new `notebook-after-*` shots:

- Each cell is a card with a border and a gap. In a code cell the code is on a grey band, and a
  line separates it from the result.
- A text cell shows its rendered markdown. Its **Markdown** button shows the source, and
  **Preview** goes back. It is a CSS-only checkbox: no script.
- A data frame has a border, a grey header row, a grey index column and thin row lines.
- Code wraps in the box, so nothing is cut at 390 px.
