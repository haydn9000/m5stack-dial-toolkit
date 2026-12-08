"""Claude Code rate-limit usage (5h session + 7d weekly), read from the
rate-limit headers the Anthropic API returns to Claude Code's own OAuth
token. Wire format matches what the dial's PC_LINK parser expects:

    {"s":45,"sr":142,"w":67,"wr":2580,"st":"allowed",
     "srt":"Resets 3:50pm (EDT)","wrt":"Resets May 18, 8pm (EDT)",
     "sb":38,"ok":true}

"sb" is the burn-rate forecast: minutes until the session hits 100% at the
pace of the last quarter hour, or -1 when it will not get there before the
reset (the usual case), so the dial can warn before the limit lands.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

from . import Source

log = logging.getLogger("dial-agent")

API_URL = "https://api.anthropic.com/v1/messages"
API_BODY = {
    "model": "claude-haiku-4-5-20251001",
    "max_tokens": 1,
    "messages": [{"role": "user", "content": "hi"}],
}
API_HEADERS = {
    "anthropic-version": "2023-06-01",
    "anthropic-beta": "oauth-2025-04-20",
    "Content-Type": "application/json",
    "User-Agent": "claude-code/2.1.5",
}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def format_reset_time(reset_ts: str, now: datetime | None = None) -> str:
    """'Resets 3:50pm (EDT)' today, 'Resets May 18, 8pm (EDT)' otherwise."""
    try:
        ts = float(reset_ts)
    except (ValueError, TypeError):
        return ""
    if ts <= 0:
        return ""   # header missing: no reset to announce
    dt = datetime.fromtimestamp(ts)
    now = now or datetime.now()
    tz_abbr = now.astimezone().strftime("%Z")
    hour = dt.hour % 12 or 12
    ampm = "am" if dt.hour < 12 else "pm"
    mins = f":{dt.minute:02d}" if dt.minute else ""
    time_s = f"{hour}{mins}{ampm}"
    if dt.date() == now.date():
        return f"Resets {time_s} ({tz_abbr})"
    return f"Resets {MONTHS[dt.month - 1]} {dt.day}, {time_s} ({tz_abbr})"


def token_from_blob(blob: str) -> str | None:
    """Pull accessToken out of a credentials blob (flat or nested JSON)."""
    try:
        data = json.loads(blob)
        if isinstance(data.get("accessToken"), str):
            return data["accessToken"]
        for v in data.values():
            if isinstance(v, dict) and isinstance(v.get("accessToken"), str):
                return v["accessToken"]
    except (json.JSONDecodeError, AttributeError):
        pass
    m = re.search(r'"accessToken"\s*:\s*"([^"]+)"', blob)
    return m.group(1) if m else None


def load_token() -> str | None:
    """Claude Code's OAuth token: ~/.claude/.credentials.json, or the macOS
    Keychain item 'Claude Code-credentials'."""
    creds = Path.home() / ".claude" / ".credentials.json"
    if creds.exists():
        token = token_from_blob(creds.read_text().strip())
        if token:
            return token
    if sys.platform == "darwin":
        try:
            r = subprocess.run(
                ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                capture_output=True, text=True, timeout=5,
            )
            if r.returncode == 0 and r.stdout.strip():
                return token_from_blob(r.stdout.strip())
        except Exception:  # noqa: BLE001
            pass
    return None


def payload_from_headers(headers, now: float | None = None) -> dict:
    now = time.time() if now is None else now

    def hdr(name: str, default: str = "0") -> str:
        return headers.get(name, default)

    def reset_minutes(ts: str) -> int:
        try:
            return max(0, int(round((float(ts) - now) / 60.0)))
        except ValueError:
            return 0

    def pct(util: str) -> int:
        try:
            return int(round(float(util) * 100))
        except ValueError:
            return 0

    sr = hdr("anthropic-ratelimit-unified-5h-reset")
    wr = hdr("anthropic-ratelimit-unified-7d-reset")
    return {
        "s": pct(hdr("anthropic-ratelimit-unified-5h-utilization")),
        "sr": reset_minutes(sr),
        "w": pct(hdr("anthropic-ratelimit-unified-7d-utilization")),
        "wr": reset_minutes(wr),
        "st": hdr("anthropic-ratelimit-unified-5h-status", "unknown"),
        "srt": format_reset_time(sr),
        "wrt": format_reset_time(wr),
        "ok": True,
    }


PACE_WINDOW_S = 15 * 60     # history the pace is measured over
PACE_MIN_SPAN_S = 4 * 60    # less history than this: no forecast


class Pace:
    """Burn-rate forecast for the 5 h session from successive readings."""

    def __init__(self):
        self._samples: list[tuple[float, int]] = []   # (time, pct)

    def add(self, pct: int, reset_mins: int, now: float) -> int:
        """Record a reading; return minutes to the limit at this pace, or
        -1 when the reset comes first or there is too little history."""
        if self._samples and pct < self._samples[-1][1]:
            self._samples.clear()        # a new window started
        self._samples.append((now, pct))
        self._samples = [(t, v) for t, v in self._samples if now - t <= PACE_WINDOW_S]
        t0, p0 = self._samples[0]
        span = now - t0
        if span < PACE_MIN_SPAN_S or pct <= p0:
            return -1
        mins = (100 - pct) / ((pct - p0) / span) / 60.0
        if mins >= reset_mins:
            return -1
        return max(1, int(round(mins)))


class ClaudeUsage(Source):
    name = "claude"

    def __init__(self, interval: float = 60.0):
        self.interval = interval
        self._token: str | None = None
        self._warned = False
        self._pace = Pace()

    def collect(self) -> dict | None:
        token = load_token() or self._token
        if not token:
            if not self._warned:
                log.warning("claude: no Claude Code login found (sign in to Claude Code first)")
                self._warned = True
            return None
        self._token = token
        headers = {**API_HEADERS, "Authorization": f"Bearer {token}"}
        resp = httpx.post(API_URL, json=API_BODY, headers=headers, timeout=15)
        if resp.status_code == 401:
            raise RuntimeError("token rejected (401); will reload it next poll")
        if resp.status_code not in (200, 429):
            raise RuntimeError(f"unexpected HTTP {resp.status_code}")
        payload = payload_from_headers(resp.headers)
        payload["sb"] = self._pace.add(payload["s"], payload["sr"], time.monotonic())
        return payload
