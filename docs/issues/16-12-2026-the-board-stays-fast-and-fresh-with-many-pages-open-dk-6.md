---
title: The board stays fast and fresh with many pages open (DK-6)
status: open
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-6
scope: M
verify: test
---

Serves DK-6. Jorge, 2026-12-16: "I feel the server gets very slow sometimes and is not refreshing enough".

## Measured

- Server responses are fast (pm, hub 0.1.89): /api/* under 12 ms, document pages 4-110 ms.
- Reproduced by the lead, 2026-12-16, in the browser: one page of `examples.localhost:8765` plus 6 extra `EventSource("/events")` (7 open on one host). The 6th extra stream stays `connecting` and a `fetch` to the same host fails after 5.07 s. With 1 stream the same fetch answers in 3 ms. Cause: the browser allows 6 connections per host over HTTP/1.x, and each open page holds one for its `/events` stream (`src/deskc/server.py:1215`, `src/deskc/static/index.html:1773`). `~/.local/state/deskc/hub.log` shows up to 6 pages open on one project.

## Inferred, not measured

- `watch_files` (`src/deskc/server.py:216`) has no error handling: one exception ends the thread and live refresh stops until restart. Not seen in the log.
- Every changed file sends one message and the page fetches 6 lists and reloads a hidden iframe per message. Browser render time was not measured.

## Done

1. A test opens N pages' worth of streams on one project and proves that an ordinary request still answers fast (the limit is a browser rule, so the fix must use fewer connections per page set: for example one shared stream per browser through `BroadcastChannel` or a `SharedWorker` that owns the one `EventSource`, so any number of tabs of one project use one connection). The staff engineer chooses and checks the choice against current docs.
2. `watch_files` catches an exception in one pass, logs it with the traceback, and keeps running. A test makes a pass raise and proves the next pass still publishes.
3. Changes that arrive within a short window are sent as one message (one list of paths). The page fetches once per message, not once per file. A test changes several files and proves one message.
4. A test proves a file change on disk reaches an open page (see docs/issues/15-12-2026-no-test-proves-a-file-changed-on-disk-reaches-the-open-board.md).

## Deliberately NOT doing

- No move to Litestar/uvicorn: uvicorn is HTTP/1.1 only, so it does not lift the 6-connection limit.
- DK-7 (documents hard to browse) is a separate issue.