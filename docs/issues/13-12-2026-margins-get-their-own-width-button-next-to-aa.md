---
title: "Margins get their own Width button next to Aa"
status: done
area: core
filed: 2026-12-13
scope: S
verify: probe
---

The `Aa` button opens one box with three rows: Style, Text and Margins. Jorge finds it cryptic: the
button name says nothing about margins, and "Auto" does not say what it does. The code is in
`src/deskc/static/index.html` (`MARGINS`, `look`, the `ov-look` button).

## Observed (2026-12-13)

- The `Aa` button has the title "Text size and margins", but the label is only `Aa`.
- The Margins row has Auto, Narrow, Normal, Wide, Full. "Auto" means the width the agent set with
  `width` in `write_document` (`MARGINS.Auto` is `null`). The word does not say that.
- Notion keeps width apart from the text options: Full width is one switch in the page menu, next to
  Small text and the font ([Style & customize your page](https://notion.com/help/customize-and-style-your-content)).
- Obsidian has one setting, "Readable line length" ([Settings](https://obsidian.md/help/settings)).
  People ask for a slider, and community plugins add one, so one on/off switch is not enough for some.

## Decided (2026-12-13, Jorge)

Option A of the board design `width-menu`: a separate Width button. Two options were rejected: B
(a Full width switch inside the `Aa` box, Notion style) has no Narrow or Wide, and C (a slider)
costs more to build and test for little gain.

## Done

1. A new button `Width` next to `Aa`, before `Save PDF`. Its label shows the current value, for
   example `Width: Wide`.
2. `Aa` keeps only Style and Text. The Margins row leaves its box.
3. The Width menu lists Document, Narrow, Normal, Wide, Full. Each entry has a small line drawing
   of the page with its margins. The current one is marked.
4. "Auto" is renamed "Document" and the menu says: "the width set by the author".
5. The choice is stored as now (`recall("look")`), with the same values, so a reader keeps the
   choice already made. An old stored value `Auto` is read as `Document`.
6. `title` texts: `Aa` says "Style and text size", `Width` says "Page width".
7. The `Width` menu works with the keyboard (open, arrows, Escape) and on a narrow screen (390 px),
   where a width above the screen has no effect and the menu says so, or hides the entries.

Verified by screenshots at 1280 px and 390 px: both menus closed, each open, and a document drawn
at each width. Put them in `product/shots/`.

## Deliberately NOT doing

- No slider and no custom pixel value. Four steps and the document's own width are enough for now.
- No per-document memory of the choice. It stays one choice for the reader.
- No change to the `width` argument of `write_document` or to the printed or PDF page.

## Result (2026-12-14)

Done in `src/deskc/static/index.html`. Screenshots are in `product/shots/` (`width-1280-*` and
`width-390-*`: both menus closed, each open, and the document at each width).

- The stored value `Auto` is read as `Document`. The keys of `MARGINS` are otherwise the same.
- The menu entries are buttons with `role="menuitemradio"`. Arrows, Home and End move, Enter or
  Space choose, Escape closes and puts the focus back on the `Width` button.
- On a narrow screen (390 px) an entry whose width is larger than the page frame says "No effect on
  this screen." The choice is still stored, for a larger screen. The label is `Width` only, because
  the header has no room for the value; the value is in the `title` and marked in the menu.
- The header buttons do not wrap, and the document title shrinks first.
