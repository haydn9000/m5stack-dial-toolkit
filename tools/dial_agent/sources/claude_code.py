"""Relays the Claude Code session state (see dial_agent.claude_code) to the
dial: {"cc":2,"ccp":"my-project"} on change and every HEARTBEAT_S."""
from __future__ import annotations

import time

from . import Source
from ..claude_code import current_state

HEARTBEAT_S = 5.0


class ClaudeCode(Source):
    name = "claude_code"

    def __init__(self, interval: float = 0.5, directory=None):
        self.interval = interval
        self._dir = directory
        self._last: tuple[int, str] | None = None
        self._sent_at = 0.0

    def collect(self, now: float | None = None) -> dict | None:
        now = time.monotonic() if now is None else now
        state, project, _msg = current_state(self._dir)
        cur = (state, project[:20])
        if cur == self._last and now - self._sent_at < HEARTBEAT_S:
            return None
        self._last, self._sent_at = cur, now
        return {"cc": state, "ccp": cur[1]}
