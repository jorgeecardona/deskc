---
title: A document from a cloned repo can send data out
status: done
area: core
owner: null
filed: 2026-12-22
scope: S
verify: test
---

A document or an option page runs scripts in a sandboxed frame. The frame header was only
`Content-Security-Policy: sandbox allow-scripts`. It had no `connect-src`, so a script in the page
could send data to any address.

A document from a cloned repo is untrusted. A `react` block in it could leak the board's data.

## Measured

On 22-12-2026, in Chromium 161, a page of each kind (document with a `react` block, option page
with a script) tried each channel against a listener of the test on another `127.0.0.1` port
(TCP and UDP). "Before" is the header of 0.1.161 (`sandbox allow-scripts` only). "Now" is 0.1.167.

| # | Channel | Before | Now | Closed by |
| --- | --- | --- | --- | --- |
| 1 | `fetch` | open | blocked | `connect-src 'none'` (0.1.162) |
| 2 | `fetch` with `no-cors` | open | blocked | `connect-src 'none'` |
| 3 | `XMLHttpRequest` | open | blocked | `connect-src 'none'` |
| 4 | image | open | blocked | `img-src` |
| 5 | `sendBeacon` | open | blocked | `connect-src 'none'` |
| 6 | stylesheet | open | blocked | `style-src` |
| 7 | script | open | blocked | `script-src` |
| 8 | font, CSS background | open | blocked | `font-src`, `img-src` |
| 9 | `WebSocket` | open | blocked | `connect-src 'none'` |
| 10 | `EventSource` | open | blocked | `connect-src 'none'` |
| 11 | iframe | open | blocked | `frame-src 'none'` |
| 12 | `prefetch` | open | blocked | `default-src 'none'` |
| 13 | form post, `window.open` | blocked | blocked | sandbox, `form-action 'none'` |
| 14 | `location =`, `location.replace`, link click, meta refresh, `window.open(_self)`, Navigation API | open | blocked | wrapper frame with `frame-src` (0.1.166) |
| 15 | WebRTC (UDP) | open | blocked | `RTCPeerConnection` removed before the page scripts (0.1.167) |
| 16 | `preconnect`, `dns-prefetch`, `prerender`, `modulepreload`, speculation rules | no connection | no connection | `default-src 'none'` |

Rows 14 and 15 were found after the first fix. A header on the frame cannot stop a frame from
moving itself, because `frame-src` is enforced by the parent. So the hub serves the page inside a
wrapper frame: the wrapper carries `frame-src` with the exact address of the page. In Chromium
161 `navigate-to` is not implemented, and neither is `webrtc 'block'`.

## Fix

1. 0.1.162: `default-src 'none'` and the rules a page needs in the header of the frame. A page
   that draws a PDF gets `connect-src 'self'` to read its one file.
2. 0.1.166: a wrapper page (`src/deskc/wrapper.py`). The hub gives the page itself only to a frame
   that carries `inner=1` (it checks `Sec-Fetch-Dest: iframe`). Any other visit gets the wrapper.
   The wrapper passes `postMessage` both ways, so the board, labels and reports work as before.
   The headless browser that makes a PDF (`export=1`) gets the page itself.
3. 0.1.167: a script before the page removes `RTCPeerConnection` and its relatives.

Tests: `tests/test_frame_sends_nothing_browser.py`, `tests/test_wrapper.py`,
`tests/test_frame_headers.py`.

## Not tested

- Firefox and Safari (Safari may not send `Sec-Fetch-Dest` on old versions: the hub then serves
  the page itself, with the old header).
- `dns-prefetch` and `preconnect` could not be provoked even in an ordinary headless page, so the
  test shows no regression only. DNS lookups are not observed.
- The Print button in a headed browser (the page calls `print()` inside the wrapper frame).
