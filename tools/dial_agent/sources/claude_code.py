"""Relays the Claude Code session state (see dial_agent.claude_code) to the
dial: {"cc":2,"ccp":"my-project"} on change and every HEARTBEAT_S."""
from __future__ import annotations

import time

from . import Source
from ..claude_code import current_state, pending_asks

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


ASK_HEARTBEAT_S = 2.0


class ClaudeAsk(Source):
    """Relays the oldest open permission prompt to the dial:
    {"ask":"Bash: git push","aid":7,"ap":"my-project"} when it appears and
    every ASK_HEARTBEAT_S while it is open (the dial drops an ask whose
    heartbeat stops), then {"ask":"","aid":7} once when it closes."""
    name = "claude_ask"

    def __init__(self, interval: float = 0.25, directory=None):
        self.interval = interval
        self._dir = directory
        self._shown: int | None = None
        self._sent_at = 0.0

    def collect(self, now: float | None = None) -> dict | None:
        now = time.monotonic() if now is None else now
        asks = pending_asks(self._dir)
        if not asks:
            if self._shown is None:
                return None
            closed, self._shown = self._shown, None
            return {"ask": "", "aid": closed}
        ask = asks[0]
        aid = int(ask["id"])
        if aid == self._shown and now - self._sent_at < ASK_HEARTBEAT_S:
            return None
        self._shown, self._sent_at = aid, now
        return {"ask": ask.get("text", ""), "aid": aid, "ap": ask.get("project", "")}
