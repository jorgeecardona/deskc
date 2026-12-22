---
title: The Retry button of a page that did not load does not work
status: done
area: core
owner: null
filed: 2026-12-22
scope: S
verify: test
---

`tests/test_slow_page_browser.py::test_a_page_that_does_not_load_has_a_retry` fails in a local
Chromium run, also on old code. The pane shows "The page did not load." and a Retry button, but
Playwright reports the button as not visible and cannot click it.

Cause: the test was wrong, the feature works. The test called `unroute` while the held request was
still pending. Playwright then let that request through, the page loaded, and the board hid the
status on `load`, so the button went away before the click. The test now never answers the first
request and lets the second one (the Retry) through.

Not covered: a page that answers 500 shows no status, because an iframe cannot tell the board the
status code (`onerror` does not fire for HTTP errors). The frame shows the server's own error text.
