---
title: "Notebook page: code and output cells blend into the page background"
status: open
area: core
filed: 2026-12-13
scope: S
verify: probe
---

A notebook page is hard to read. The page, the text cells, the code cells and the outputs all have
the same grey background, so nothing shows where a cell starts or ends. The styles are in
`NOTEBOOK_STYLE` in `src/deskc/notebook.py`.

## Observed (2026-12-13, 1280 px wide, light style)

A demo notebook with one cell of each kind, in a space with `include = "*.ipynb"`:

- Text cell, markdown with a list, a quote and a formula.
- Code cell with an HTML output (a pandas table).
- Code cell with printed text and a result (`45`).
- Code cell with a PNG image output.
- Code cell with an error output.
- Code cell that was never run (label `IN` with no number).

What is wrong:

1. **Code cell:** a thin line above it is the only edge. The code reads as running text.
2. **Text output:** the printed text and the result share one block with no box and no label. They
   look like a continuation of the code. The line under the code is the only separator.
3. **HTML output:** this is the one cell with a different background. It is a white frame with an
   unstyled Times table, and the frame has a fixed height of about 200 px, so most of it is empty.
   It clashes with the rest of the page.
4. **Error output:** the only marker is red text.

## Done

Look at the notebook page again in a browser, at 1280 px and at 390 px, in each reading style
(`Aa` button: sans, serif, editorial) and in dark mode. Then:

1. A code cell has its own box, a little darker or lighter than the page.
2. An output has a visibly different box, with an `OUT [n]` label next to it, in the same place as
   the `IN [n]` label.
3. An error output has a pale red box.
4. The HTML output frame fits its content (up to a maximum height) and its table matches the page
   font.
5. The new colors read well in every style and in dark mode.

Verified by screenshots of the same demo notebook, before and after, in each style. Put the
screenshots in `product/shots/`.

## Deliberately NOT doing

- No change to what a notebook shows. Nothing runs, and scripts in an HTML output stay blocked.
- No new setting. One look for all notebooks.
