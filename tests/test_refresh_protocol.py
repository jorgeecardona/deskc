"""Musil models proving the subscribe-before-headers protocol is race-free.

Old protocol: page sends HTTP headers, then subscribes to the feed. A file change
between those two steps is never queued, so the page connects with a stale snapshot.

New protocol: page subscribes first (capturing the revision), then sends headers.
The hello message triggers a refetch to that revision. Any change after subscribe
goes into the queue, so the page always catches up.

Invariant checked in both models: once a page is connected, its version equals the
server version.
"""

from dataclasses import dataclass, replace

from musil import Action, Model, check

# ---------------------------------------------------------------------------
# Old protocol: headers first, then subscribe
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OldState:
    server_version: int = 0
    page_version: int = 0
    subscribed: bool = False
    connected: bool = False
    queued: int = 0  # bumps queued for the page


def _old_bump(s: OldState) -> OldState:
    new_queued = s.queued + 1 if s.subscribed else s.queued
    return replace(s, server_version=s.server_version + 1, queued=new_queued)


def _old_subscribe(s: OldState) -> OldState:
    return replace(s, subscribed=True)


def _old_receive(s: OldState) -> OldState:
    return replace(s, page_version=s.page_version + 1, queued=s.queued - 1)


def _old_connect(s: OldState) -> OldState:
    return replace(s, connected=True)


old_model = Model(
    init=OldState(),
    actions=[
        Action("server_bump", lambda s: s.server_version < 1, _old_bump),
        Action("page_subscribe", lambda s: not s.subscribed and not s.connected, _old_subscribe),
        Action("page_receive", lambda s: s.subscribed and s.queued > 0, _old_receive),
        Action(
            "page_connect",
            lambda s: s.subscribed and s.queued == 0 and not s.connected,
            _old_connect,
        ),
    ],
    invariants={
        "page_version_matches_server_when_connected": lambda s: (
            not s.connected or s.page_version == s.server_version
        ),
    },
)


def test_old_protocol_misses_a_change_between_headers_and_subscribe() -> None:
    """Old protocol allows the page to connect with a stale snapshot."""
    result = check(old_model)
    assert result.ok is False, "expected old protocol to have a failing trace but it did not"


# ---------------------------------------------------------------------------
# New protocol: subscribe first, refetch on hello
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NewState:
    server_version: int = 0
    page_version: int = 0
    subscribed: bool = False
    subscribe_revision: int = 0  # server_version captured atomically at subscribe
    refetched: bool = False
    connected: bool = False
    queued: int = 0


def _new_subscribe(s: NewState) -> NewState:
    # Subscribe atomically captures the current server_version as subscribe_revision.
    return replace(s, subscribed=True, subscribe_revision=s.server_version)


def _new_bump(s: NewState) -> NewState:
    # A bump after subscribe goes into the queue; before subscribe it is not queued.
    new_queued = s.queued + 1 if s.subscribed else s.queued
    return replace(s, server_version=s.server_version + 1, queued=new_queued)


def _new_refetch(s: NewState) -> NewState:
    # The hello message triggers a refetch: page reads the board at subscribe_revision.
    return replace(s, refetched=True, page_version=s.subscribe_revision)


def _new_receive(s: NewState) -> NewState:
    return replace(s, page_version=s.page_version + 1, queued=s.queued - 1)


def _new_connect(s: NewState) -> NewState:
    return replace(s, connected=True)


new_model = Model(
    init=NewState(),
    terminal=lambda s: s.connected,
    actions=[
        Action("server_bump", lambda s: s.server_version < 1 and not s.connected, _new_bump),
        Action("page_subscribe", lambda s: not s.subscribed and not s.connected, _new_subscribe),
        Action("page_refetch", lambda s: s.subscribed and not s.refetched, _new_refetch),
        Action("page_receive", lambda s: s.refetched and s.queued > 0, _new_receive),
        Action(
            "page_connect",
            lambda s: s.refetched and s.queued == 0 and not s.connected,
            _new_connect,
        ),
    ],
    invariants={
        "page_version_matches_server_when_connected": lambda s: (
            not s.connected or s.page_version == s.server_version
        ),
    },
)


def test_new_protocol_page_always_connects_with_current_snapshot() -> None:
    """New protocol: every reachable connected state has page_version == server_version."""
    result = check(new_model)
    assert result.ok is True, f"unexpected failing trace:\n{result}"
