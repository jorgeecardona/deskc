---
title: The panel on the left can be resized (DK-9)
status: done
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-9
scope: S
verify: test
---

Serves DK-9. Jorge, 2026-12-16: "I want to be able to resize the panel on the left with the browser".

## Do

- A handle on the right edge of the panel changes its width. The reader and the canvas take the rest.
- The browser remembers the width. A double click on the handle restores the default.
- The width has a minimum and a maximum, also when the window gets smaller.
- The handle works from the keyboard.

## Result

Done in `src/deskc/static/index.html`.

- Width: 264 px by default, 180 px at least, 640 px or half the window at most.
- A small window draws a narrower panel and keeps the chosen width.
- Keys on the handle: left and right arrows (16 px), Home, End, Enter (default width).
- A window of 800 px or less keeps the drawer of 264 px, with no handle.

Tests are in `tests/test_side_panel.py`. They read the page source. The behaviour was checked by
hand in headless Chrome (drag with a real mouse) and in the agent browser (keys, double click,
Contents, narrow window).
