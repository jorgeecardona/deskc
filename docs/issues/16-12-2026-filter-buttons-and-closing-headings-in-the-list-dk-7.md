---
title: Filter buttons and closing headings in the list (DK-7)
status: done
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-7
scope: S
verify: test
---

Serves DK-7. Jorge, 2026-12-16: "I want filters as well like notebooks or folders if possible or
something like that".

## Result

- A button for each kind (Notes, Notebooks, PDF, Tables, Slides) and for changed documents.
- Group and space headings close and open. The document shown keeps its heading open.
- The browser remembers the button and the closed headings.
- Arrow keys move along the list, close and open a heading. `Esc` shows all.

Tests are in `tests/test_side_filters.py`.

## Not done

Subfolders inside a space, a sort switch, a Recent row, an index page, a quick switcher, tags
and pins.
