---
title: Two small faults left after the space document reload (DK-6)
status: open
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-6
scope: XS
verify: test
---

Serves DK-6. Found by the lead on 2026-12-16 while checking 0.1.96.

1. Seen in a browser: while a notebook in a space is half written, its title in the list and in the reader toolbar changes from the heading ("Repro") to the file name ("repro"). The page content stays at the last good version. Done: the title keeps the last good value until the file is complete.
2. Read in the code, not run: `do_HEAD = do_GET` in `src/deskc/server.py` answers HEAD with a body, and `HEAD /events` would open a stream. The page uses GET now, so nothing needs HEAD. Done: the line is removed, or HEAD sends headers only, with a test.

Also: the two tests added in efb376a for the page script only search for text in the page. They do not run the script.