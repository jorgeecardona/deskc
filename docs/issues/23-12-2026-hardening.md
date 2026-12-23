---
title: A cloned repo or a foreign site can attack the board
status: open
kind: security
area: core
owner: null
filed: 2026-12-23
scope: L
verify: test
---

Seven holes were measured with `curl` on a throwaway hub on 23-12-2026 (0.1.169). Three patches
close them. The issue stays open until all three are done. Jorge accepted cutting functions for
this ("fine with the cuts").

## Holes

| # | Hole | Measured on 0.1.169 | Patch |
| --- | --- | --- | --- |
| 1 | `url` of an option in committed YAML is not checked; the board frames it with `allow-same-origin allow-forms` | a design with `url: https://evil.example/x` was listed with that url | 1 |
| 2 | No `frame-ancestors`: any site can frame the board (clickjacking on delete and choose) | no `frame-ancestors` in any header; `inner=1` with `Sec-Fetch-Dest: iframe` from another site gets the bare page | 2 |
| 3 | `?export=1` on a top-level visit skips the wrapper | `GET /docs/x.html?export=1` returned the bare page | 2 |
| 4 | `connect-src 'self'` chosen by substring of the page | a markdown document that only names `/vendor/pdfjs-6.5.438` got `connect-src 'self'` | 1 |
| 5 | A document script posts `answer` and `label` messages the agent later reads as a person's | not yet re-measured | 3 |
| 6 | A symlink in `docs/` or `docs/assets` is served | a symlink to a file outside the repo returned its content (200) | 1 |
| 7 | One design YAML without `view` crashes `/api/board` | empty reply, `KeyError: 'view'` in the log | 1 |

## Patch 1 (0.1.170): holes 1, 4, 6, 7

Before and after, measured with `curl` on a test hub (Chromium 161 for the screenshots):

| # | Before | After |
| --- | --- | --- |
| 1 | the board gave the frame `src=https://evil.example/x` | `url` is null, `error` says why, the frame shows the error, no `src`, sandbox empty; a good url loses `allow-forms` |
| 4 | `connect-src 'self'` for a markdown document that names the viewer | `connect-src 'none'`; only a document of the PDF kind gets `'self'` |
| 6 | linked document 200, linked picture 200 | 404 for a linked document, picture, or assets folder; a linked document is not listed |
| 7 | `/api/board` empty reply | 200, the bad file is in `problems` and shown in red at the top of the list |

Cut: `allow-forms` is off on url options (a login form inside the frame no longer submits).

Tests: `tests/test_hardening.py`, `tests/test_url_option_browser.py`,
`tests/test_frame_headers.py`.

## Not tested

- Firefox and Safari.
