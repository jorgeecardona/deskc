---
title: Forty tabs loading at once overload the hub
status: done
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-6
scope: S
verify: test
---

Serves DK-6. Jorge, 2026-12-16: "I had too many windows, too many tabs open in all projects in the
same computer and I think the Hub is unable to process that many requests at the same time."

## Measured

Simulated tabs on 4 projects of 121 documents each, all at once, `GET /` then `GET /api/board`.
Python 3.13, Linux.

| Tabs | 0.1.99 slowest | After, slowest |
|---|---|---|
| 10 | 1.05 s | 0.73 s |
| 40 | 5.69 s | 0.46 s |
| 120 | 18.09 s (1 of 120 timed out at 15 s) | 0.77 s |

## Result

- The listen queue is 128 (it was 5).
- Requests for `/api/board` that wait together share one answer. It is reused until a file of the
  project changes.
- A tab still calls `/api/board` twice on load. The second call catches a change made before the
  tab subscribed. It now costs one look at the files (about 20 ms, shared).

Tests are in `tests/test_server.py`.
