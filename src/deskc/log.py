"""Log lines of the board and the MCP server, written to stderr.

stderr is used because stdout is the MCP channel when ``deskc mcp`` runs.
"""

from __future__ import annotations

import logging
import sys

LOG = logging.getLogger("deskc")


def setup() -> None:
    """Send ``deskc`` log lines to stderr as ``HH:MM:SS message``. Safe to call twice."""
    if LOG.handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", datefmt="%H:%M:%S"))
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
