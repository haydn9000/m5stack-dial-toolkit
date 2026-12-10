"""Claude Code usage (5h session + 7d weekly), read with Claude Code's own
OAuth token from the usage endpoint its /usage screen uses (phonebox reads
the same one). It knows about per-model weekly limits ("Weekly Fable" on
an enterprise seat), which the rate-limit headers of a message request do
not carry at all, so the headers are not used: a failed poll raises and
the dial keeps its last reading.

The endpoint is itself rate limited, so (as phonebox does) a healthy poll
runs every 3 minutes, a 429/503 is obeyed for at least its Retry-After
(5 minutes when it gives none), other failures back off up to 15 minutes,
and a token the server refused is not sent again until Claude Code has
written a new one. The token is only read, never refreshed here: Claude
Code refreshes it itself. Wire format matches what the dial's PC_LINK
parser expects:

    {"s":45,"sr":142,"w":67,"wr":2580,"wn":"Fable","st":"allowed",
     "srt":"Resets 3:50pm (EDT)","wrt":"Resets May 18, 8pm (EDT)",
     "sb":38,"ok":true}

"wn" names the model a scoped weekly limit applies to ("" for the plain
all-models weekly).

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

import hashlib
from email.utils import parsedate_to_datetime

import httpx

from . import Source

log = logging.getLogger("dial-agent")

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
API_HEADERS = {
    "anthropic-beta": "oauth-2025-04-20",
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


def _reset_minutes(ts: float, now: float) -> int:
    return max(0, int(round((ts - now) / 60.0)))


def _iso_timestamp(value) -> float:
    """'2026-12-13T04:00:00+00:00' -> epoch seconds; 0 when missing."""
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (ValueError, TypeError):
        return 0.0


def payload_from_usage(data: dict, now: float | None = None) -> dict:
    """Payload from the OAuth usage endpoint's JSON. The `limits` list is
    what Claude Code's /usage screen shows and is the authority: one
    "session" entry and, on an enterprise seat, a "weekly_scoped" entry
    per model instead of the plain `seven_day` bucket. The busiest weekly
    entry is the one that will bite first, so that is the one sent."""
    now = time.time() if now is None else now
    limits = [lim for lim in (data.get("limits") or []) if isinstance(lim, dict)]
    session = next((lim for lim in limits if lim.get("group") == "session"), None)
    weekly = max((lim for lim in limits if lim.get("group") == "weekly"),
                 key=lambda lim: float(lim.get("percent") or 0), default=None)
    five_hour = data.get("five_hour") or {}
    seven_day = data.get("seven_day") or {}

    def pct(value) -> int:
        try:
            return max(0, int(round(float(value))))
        except (ValueError, TypeError):
            return 0

    s = pct(session["percent"] if session else five_hour.get("utilization"))
    w = pct(weekly["percent"] if weekly else seven_day.get("utilization"))
    sr = _iso_timestamp(session.get("resets_at") if session else five_hour.get("resets_at"))
    wr = _iso_timestamp(weekly.get("resets_at") if weekly else seven_day.get("resets_at"))
    limited = s >= 100 or bool(five_hour.get("locked_reason"))
    model = ((weekly or {}).get("scope") or {}).get("model") or {}
    return {
        "s": s,
        "sr": _reset_minutes(sr, now) if sr else 0,
        "w": w,
        "wr": _reset_minutes(wr, now) if wr else 0,
        "wn": str(model.get("display_name") or "")[:12],
        "st": "limited" if limited else "allowed",
        "srt": format_reset_time(str(sr)),
        "wrt": format_reset_time(str(wr)),
        "ok": True,
    }


HEALTHY_INTERVAL_S = 180.0      # phonebox's cadence for this endpoint
LIMITED_MIN_WAIT_S = 300.0      # a 429 without Retry-After waits this long
MAX_BACKOFF_S = 900.0
REFUSED_RECHECK_S = 60.0        # how often a refused sign-in is re-read
MAX_WAIT_S = 3600.0


def retry_after_seconds(value: str | None) -> float | None:
    """Retry-After as seconds or an HTTP date; None when absent/unreadable."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def next_delay(interval: float, failures: int, retry_after: float | None) -> float:
    """phonebox's ClaudeDelay: the usual interval when healthy; otherwise
    an exponential back-off (1, 2, 4 ... 15 min, scaled to the interval),
    or a little past the server's Retry-After if that is longer."""
    if failures <= 0:
        return interval
    backoff = min(MAX_BACKOFF_S, interval / HEALTHY_INTERVAL_S * 60.0 * 2 ** (min(failures, 10) - 1))
    if retry_after is None:
        return backoff
    wait = min(retry_after, MAX_WAIT_S) + 5.0
    return max(wait, backoff)


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:12]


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

    def __init__(self, interval: float = HEALTHY_INTERVAL_S):
        self.interval = interval
        self._pace = Pace()
        self._failures = 0
        self._retry_after: float | None = None
        self._refused: str | None = None    # fingerprint of a token the server rejected

    def delay(self) -> float:
        if self._refused is not None:
            return REFUSED_RECHECK_S
        return next_delay(self.interval, self._failures, self._retry_after)

    def collect(self) -> dict | None:
        token = load_token()
        if not token:
            raise RuntimeError("no Claude Code sign-in found; run `claude` and sign in")
        if self._refused == _fingerprint(token):
            raise RuntimeError("Anthropic refused the sign-in; it will refresh when Claude Code runs")
        self._refused = None
        headers = {**API_HEADERS, "Authorization": f"Bearer {token}"}
        resp = httpx.get(USAGE_URL, headers=headers, timeout=15)
        if resp.status_code in (429, 503):
            self._failures += 1
            self._retry_after = retry_after_seconds(resp.headers.get("Retry-After")) or LIMITED_MIN_WAIT_S
            raise RuntimeError(f"Anthropic is limiting usage checks (HTTP {resp.status_code}); "
                               f"next try in {int(self.delay() // 60)}m")
        if resp.status_code == 401:
            self._refused = _fingerprint(token)
            raise RuntimeError("Anthropic refused the sign-in (401); it will refresh when Claude Code runs")
        if resp.status_code != 200:
            self._failures += 1
            self._retry_after = None
            raise RuntimeError(f"usage endpoint HTTP {resp.status_code}")
        self._failures, self._retry_after = 0, None
        payload = payload_from_usage(resp.json())
        payload["sb"] = self._pace.add(payload["s"], payload["sr"], time.monotonic())
        return payload
