"""Data sources. Each one knows how often to run and what to send.

A source's collect() returns a flat dict (serialised as one compact JSON
line for the dial) or None when nothing could be collected this round.
Sources run on their own thread so a slow one never delays another.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable

from ..config import Config

log = logging.getLogger("dial-agent")


class Source:
    name = "source"
    interval = 60.0

    def start(self) -> None:
        """One-time setup (open handles, warm up counters)."""

    def collect(self) -> dict | None:
        raise NotImplementedError

    def delay(self) -> float:
        """Seconds to wait before the next collect(); a source that is being
        rate limited or has failed repeatedly returns more than interval."""
        return self.interval


class Mailbox:
    """Latest line per source. Telemetry is only interesting fresh, so a
    link that was down for a while sends one line per source, not a
    backlog."""

    def __init__(self):
        self._lines: dict[str, str] = {}
        self._cv = threading.Condition()

    def put(self, name: str, line: str) -> None:
        with self._cv:
            self._lines[name] = line
            self._cv.notify_all()

    def take(self, timeout: float) -> list[str]:
        with self._cv:
            if not self._lines:
                self._cv.wait(timeout)
            lines = list(self._lines.values())
            self._lines.clear()
            return lines

    def clear(self) -> None:
        with self._cv:
            self._lines.clear()


def encode(payload: dict) -> str:
    return json.dumps(payload, separators=(",", ":")) + "\n"


def run_source(source: Source, mailbox: Mailbox, stop: threading.Event,
               on_result: Callable[[str, bool, str | None], None],
               alerts=None) -> None:
    """Thread body: collect on the source's interval until stop is set.
    With an Alerts checker, each payload is also tested against the
    configured thresholds and any alert line is posted alongside it."""
    try:
        source.start()
    except Exception as e:  # noqa: BLE001 - a source must never kill the agent
        log.warning("%s: setup failed: %s", source.name, e)
    last_error: str | None = None
    while not stop.is_set():
        t0 = time.monotonic()
        try:
            payload = source.collect()
        except Exception as e:  # noqa: BLE001
            # The same failure poll after poll (offline, rate limited) is
            # logged once; status shows it for as long as it lasts.
            if str(e) != last_error:
                log.warning("%s: %s", source.name, e)
            last_error = str(e)
            payload = None
            on_result(source.name, False, str(e))
        else:
            if last_error is not None:
                log.info("%s: ok again", source.name)
            last_error = None
            # None means "nothing new to send" for change-reporting sources
            # (volume, claude_code); only an exception counts as an error.
            if payload:
                mailbox.put(source.name, encode(payload))
                for i, msg in enumerate(alerts.check(source.name, payload) if alerts else ()):
                    mailbox.put(f"alert{i}", encode({"alert": msg}))
            on_result(source.name, True, None)
        stop.wait(max(0.0, source.delay() - (time.monotonic() - t0)))


def build_sources(config: Config) -> list[Source]:
    from .claude import ClaudeUsage
    from .sysstats import SysStats
    from .volume import HostVolume
    from .claude_code import ClaudeAsk, ClaudeCode

    sources: list[Source] = []
    if config.sysstats.enabled:
        sources.append(SysStats(config.sysstats.interval))
    if config.claude.enabled:
        sources.append(ClaudeUsage(config.claude.interval))
    if config.volume.enabled:
        sources.append(HostVolume(config.volume.interval))
    if config.claude_code.enabled:
        sources.append(ClaudeCode(config.claude_code.interval))
        if config.claude_code.ask:
            sources.append(ClaudeAsk())
    from ..notify import Inbox
    sources.append(Inbox())
    return sources
