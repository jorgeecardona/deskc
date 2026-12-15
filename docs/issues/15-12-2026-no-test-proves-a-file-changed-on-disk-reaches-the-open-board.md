---
title: "No test proves a file changed on disk reaches the open board"
status: done
area: core
filed: 2026-12-15
scope: S
verify: test
---

`watch_files` in `src/deskc/server.py` publishes a `file` message to the feed when a watched file of
a project with open pages changes. No test runs it. The need DK-1 ("a change shows on the open board
without reload") has a proof that points to a test that does not exist, so DK-1 stays BROKEN.

## Observed (2026-12-15)

- `grep watch_files tests/` finds nothing.
- `Project.snapshot` is tested (`tests/test_store.py`, `tests/test_spaces.py`). The feed is tested
  (`tests/test_server.py`: `test_feed_sends_each_message_to_every_subscriber`,
  `test_an_agent_update_reaches_the_feed_of_that_project`). The loop that joins them is not.
- Commit `30d93c0` re-pointed the other DK-1 proof. This one stays broken until a test lands.

## Done

A test in `tests/test_server.py` that:

1. Starts a board with one subscriber on its feed.
2. Changes a file of the project (add, change and remove, one each).
3. Runs one pass of the `watch_files` loop and checks that the subscriber got one `file` message per
   change, with `added`, `changed` or `removed`.
4. Checks that with no subscriber on the feed, no message is sent and `board.seen` is cleared.

To run one pass without `time.sleep`, split the body of the loop into a function (for example
`publish_file_changes(board)`) and call it from the test. Do not patch `time.sleep`.

Then tell the `product` role the test name, so it re-points DK-1 in `product/needs/designer.yaml`.

## Deliberately NOT doing

- No real thread and no wait on a timer in the test.
- No change to what the board shows or to `POLL_SECONDS`.

## Result (2026-12-15)

- The loop body is `publish_file_changes(board)` in `src/deskc/server.py`. `watch_files` calls it.
  The `file` message now also carries `what`: `added`, `changed` or `removed`.
- `tests/test_server.py::test_a_changed_file_is_seen_by_the_watcher`: one subscriber, one added, one
  changed and one removed document, one `file` message each. The first pass sends nothing, a second
  pass with no change sends nothing.
- `tests/test_server.py::test_the_watcher_sends_nothing_while_no_page_is_open`: with no subscriber
  nothing is sent and `board.seen` is cleared.
- The first test has the name the DK-1 proof already points to, so DK-1 needs no edit in
  `product/needs/designer.yaml`.
