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

## Patch 2 (0.1.171): holes 2, 3

Measured in Chromium 161 with a foreign site on another `127.0.0.1` port that frames a hub address
(`tests/test_framing_browser.py`).

| # | Before | After |
| --- | --- | --- |
| 2 | no `frame-ancestors`; a foreign site framed the board, the wrapper and the page (`?inner=1` with `Sec-Fetch-Dest: iframe` gave the bare page) | board and error pages: `frame-ancestors 'none'`; wrapper: `frame-ancestors http://<host>` (exact address of the request); foreign frames of the board, the wrapper, `?inner=1` and a guessed token all end as a Chromium error page |
| 3 | `?export=1` skipped the wrapper | `export=1` needs the hub token `ht`; without it the wrapper is served |

Found by measuring: the page inside the wrapper cannot carry `frame-ancestors`. The wrapper has an
opaque origin (its own sandbox), and Chromium 161 then refuses the page for every value tried: the
exact address of the board and `'self'`. So the page is protected another way. The wrapper puts a
token (`ht`, an HMAC of the page path with a secret new at every start of the hub) in the address
of its frame, and the hub gives the bare page only with that token. A foreign site cannot read the
wrapper (it cannot frame it), so it cannot learn the token. The `inner=1` marker and the
`Sec-Fetch-Dest` check are gone: a request without the token gets the wrapper, also a request
with no `Sec-Fetch-Dest` header (this is the cut: a script that fetched the bare page now gets the
wrapper).

The hub's own PDF export (`page_url`) adds the token to its address. The board still frames its
documents (the same test checks that).

Tests: `tests/test_framing_browser.py`, `tests/test_wrapper.py`, `tests/test_frame_headers.py`.

## Not tested

- Firefox and Safari.
