---
title: A document from a cloned repo can send data out
status: open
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

On 22-12-2026, a Chromium page of each kind (document with a `react` block, option page with a
script) tried each channel against a listener on another `127.0.0.1` port. These reached it:
`fetch`, `fetch` with `no-cors`, `XMLHttpRequest`, image, `sendBeacon`, stylesheet, script, font
and CSS background, `WebSocket`, `EventSource`, iframe, `location =`, and `prefetch`. After the fix only
`location =` still reaches it.

The sandbox already blocked form posts and `window.open`.

## Fix

Add `default-src 'none'` and the rules a page needs to the header: own scripts, inline styles,
images and fonts from the hub, `data:` and `blob:`. `connect-src`, `form-action`, `frame-src` and
`base-uri` are `'none'`. A page that draws a PDF gets `connect-src 'self'` to read its one file.

Test: `tests/test_frame_sends_nothing_browser.py`.

## What is left

One channel is open: `location = url`. A script in a document or option page moves its own frame
to another address, with data in the address. CSP cannot block this (the `navigate-to` directive
was removed from the CSP 3 draft). The board must also let an option frame an app on any local
port, so a header rule cannot close it.

What an attacker needs: a document from a cloned repo with a script. What leaves: only what the
script knows. The frame has an opaque origin and no access to the board, so that is the
document's own text and its data files.

Tested on 22-12-2026 in Chromium, a sandboxed frame inside a parent page, a listener of our own
on another `127.0.0.1` port. A script ran `location = url` after 200 ms:

| Mitigation | Listener hit |
| --- | --- |
| `sandbox="allow-scripts"` only (today) | yes |
| `navigate-to 'none'` in the frame header | yes (Chromium ignores it) |
| same, with `--enable-blink-features=ExperimentalContentSecurityPolicyFeatures` | yes |
| `csp="navigate-to 'none'"` attribute on the iframe (needs `Allow-CSP-From`) | yes |
| parent reloads the frame when `load` fires a second time | yes (the request is already sent) |

`csp="default-src 'none'"` also showed no hit, but only because it blocked the inline script. An
`onbeforeunload` guard inside the frame can be removed by the script and cannot cancel a request.
Sandbox flags only limit navigation of other contexts (top), never of the frame itself.

Result: no browser-side control stops it. The issue stays open until the product manager accepts
the risk. The test marks it `xfail`.
