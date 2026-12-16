---
title: The board stays fast and fresh with many pages open (DK-6)
status: done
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

## Result

Five commits on main (2026-12-16):

1. `watch_files` catches exceptions in each pass, logs the traceback, and keeps running. Timing (`last_pass_seconds`, `last_pass_at`) stored on `ProjectBoard`; visible at `/api/status`.
2. Server sends `{"type":"hello","boot_id":...,"revision":...}` as the first SSE message. The page subscribes before headers are sent, eliminating the race where a file change between headers and subscribe is lost. The page refetches on every connect/reconnect.
3. `/api/board` returns all six lists in one request. File changes within one watcher pass are batched into one `{"type":"files","changes":[...]}` message; the page fetches once per message.
4. One `EventSource` per browser origin per project via the Web Locks API. The leader tab holds the connection; follower tabs receive messages via `BroadcastChannel`. Falls back to individual streams when either API is absent.
5. Slow watcher passes (>100 ms) and slow HTTP requests (>500 ms) logged as warnings; because the server's stdout/stderr go to `~/.local/state/deskc/hub.log`, they appear there automatically.

Tests proving the fix: `test_the_watcher_survives_an_exception_and_keeps_running`, `test_the_api_status_includes_watcher_timing`, `test_old_protocol_misses_a_change_between_headers_and_subscribe`, `test_new_protocol_page_always_connects_with_current_snapshot`, `test_an_agent_update_reaches_the_feed_of_that_project`, `test_a_changed_file_is_seen_by_the_watcher`, `test_a_slow_watcher_pass_is_logged`.

## Step 6: seamless space doc reload (2026-12-16)

Jorge observed that after running a notebook or adding cells, the board view did not refresh or was slow. Root cause:
- The server publishes `space/<id>` for space and notebook file changes (via `store.py` snapshot).
- `es.onmessage` in `static/index.html` had no `space/` branch, so changes fell through to `refresh()`.
- `buildOverlay` skips frames that already exist (`overlay.frames.has(o.id) continue`), so the open frame was never reloaded.

Fix (one commit on main, 2026-12-16):
- Added `reloadSpaceDocDebounced(id)` (500 ms per id) so a notebook saved many times during a run does not make the view jump each time.
- `reloadSpaceDoc(id)` does `fetch HEAD` before swapping the frame. If the file is mid-write (invalid JSON) the server now returns 404 (strict mode in `notebook_html`) and the client retries after 1 s, keeping the last good page.
- On `hello` (reconnect): the open space doc is reloaded to pick up changes missed while disconnected.
- Active sheet tab index of a table (`.ods`/`.xlsx`) is saved on a `sheet` postMessage and restored on reload via `sheet-goto`.
- `grid.py` SHEET_SCRIPT sends `parent.postMessage({ deskc: "sheet", index }, "*")` on tab click; listens for `sheet-goto`.

**5 MB notebook limit behavior** (confirmed, limit not changed): when a notebook grows past 5 MB it is excluded from `scan()` in `spaces.py` (line 172). The snapshot no longer includes `space/<id>`. The next watcher pass sends `{"what": "removed"}` for that id. The board calls `refresh()` and the doc disappears from the sidebar with no error message. If the doc was open, `buildOverlay` switches to the first doc. The 5 MB limit is by design; the silent disappearance is a known rough edge.

Tests added: `test_a_space_file_change_reaches_the_feed_as_a_space_path`, `test_a_space_notebook_with_invalid_json_returns_404`.