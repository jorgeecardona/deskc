---
title: A file that goes away while it is read stops the board from loading
status: done
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-6
scope: S
verify: test
---

Serves DK-6. Jorge, 2026-12-16: "the system is failing to load" (hub 0.1.99, on his Mac).

## Seen

- Reproduced with 0.1.99 and a space of notebooks moved away and back: `/api/board` closed the
  connection with `FileNotFoundError`, and the page showed "Failed to fetch".
- His log has 44 requests answered 404 for each removed space file: the page retried them.
- Not proven: that this is what he saw. His log has no server error after the restarts.

## Result

- A file that cannot be read is left out of the list, the watcher and the search. Its page
  answers 404.
- The page stops asking for a removed file, and tries its first load again.

Tests are in `tests/test_server.py`.
