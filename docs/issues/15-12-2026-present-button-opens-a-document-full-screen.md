---
title: "A Present button opens a document full screen, and Esc returns to the board"
status: open
area: core
filed: 2026-12-15
scope: S
verify: test
---

Add a "Present" button and the `P` key to the reader. They open the document full screen, to show it
to other people. This serves need DK-5. Jorge, 2026-12-15: "I would love to have the option to show
a docment in full screen as a presentation".

## Today

- Only a document with `slides: true` shows one slide at a time (`src/deskc/slides.py`).
- No action opens a document full screen.

## Done

1. The reader toolbar has a "Present" button. The `P` key does the same when no input has focus.
2. It calls `requestFullscreen` on the document frame. A `slides: true` document keeps its
   one-slide-at-a-time view and its arrow keys.
3. One action returns to the board: `Esc` (the browser does it) or a "Board" button in a corner of
   the full screen view. The toolbar does not show a stale state after `Esc`.
4. The button is hidden where the browser has no fullscreen support.
5. A test proves it. The test checks the button, the key, and the way back (use the page tests that
   already exist for the toolbar, for example in `tests/test_pages.py`).

## Deliberately NOT doing

- No change to a document that is not slides. Cutting it into slides at each `##` heading is step 2
  and waits for Jorge's answer.
- No change to the stored document, to Print or to Save PDF.
