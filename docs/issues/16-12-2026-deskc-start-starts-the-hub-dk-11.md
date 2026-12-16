---
title: deskc start starts the hub (DK-11)
status: done
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-11
scope: S
verify: test
---

Serves DK-11. Jorge, 2026-12-16: "why is there no desck start?". There was `stop` and `restart`,
and no way to start the hub from a terminal without opening a board for a project.

## Result

- `deskc start` starts the hub in the background and prints its address. No browser, no project.
- A running hub is reported with its version and address, exit code 0. A hub older than the
  installed deskc is replaced, as the other commands already do.
- A taken port or a hub that does not answer: one line, exit code 1.
- Fixed on the way: the hub did not start from a folder that holds a file named like a Python
  module, such as `queue.py`. It now runs with `python -P`.
- No `reload` command (Jorge's decision).

Tests are in `tests/test_hub.py`.
