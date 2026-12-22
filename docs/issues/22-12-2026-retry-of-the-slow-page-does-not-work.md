---
title: The Retry button of a page that did not load does not work
status: open
area: core
owner: null
filed: 2026-12-22
scope: S
verify: test
---

`tests/test_slow_page_browser.py::test_a_page_that_does_not_load_has_a_retry` fails in a local
Chromium run, also on old code. The pane shows "The page did not load." and a Retry button, but
Playwright reports the button as not visible and cannot click it.

Cause: not known yet. Next step: find out whether the feature or the test is broken.
