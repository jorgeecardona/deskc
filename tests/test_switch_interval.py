"""The hub gives the GIL to a waiting request thread within a millisecond."""

import sys

from deskc.server import SWITCH_SECONDS, shorten_switch_interval


def test_the_hub_shortens_the_switch_interval() -> None:
    before = sys.getswitchinterval()
    try:
        shorten_switch_interval()
        assert sys.getswitchinterval() == SWITCH_SECONDS
        assert SWITCH_SECONDS <= 0.001
    finally:
        sys.setswitchinterval(before)
