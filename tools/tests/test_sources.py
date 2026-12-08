import threading
import time
from datetime import datetime

from dial_agent.sources import Mailbox, Source, run_source
from dial_agent.sources.claude import format_reset_time, payload_from_usage, token_from_blob
from dial_agent.sources.sysstats import SysStats


def test_format_reset_time_today_vs_later():
    now = datetime(2026, 12, 7, 9, 0)
    today = datetime(2026, 12, 7, 15, 50).timestamp()
    later = datetime(2026, 12, 18, 20, 0).timestamp()
    assert format_reset_time(str(today), now).startswith("Resets 3:50pm")
    assert format_reset_time(str(later), now).startswith("Resets Dec 18, 8pm")
    assert format_reset_time("nope", now) == ""


def test_token_from_blob_flat_nested_and_regex():
    assert token_from_blob('{"accessToken":"a"}') == "a"
    assert token_from_blob('{"claudeAiOauth":{"accessToken":"b"}}') == "b"
    assert token_from_blob('junk "accessToken": "c" junk') == "c"
    assert token_from_blob("{}") is None


def test_sysstats_payload_shape():
    s = SysStats(interval=0.1)
    s.start()
    p = s.collect()
    assert set(p) == {"cpu", "ct", "ram", "rb", "gpu", "gt", "gn", "ok"}
    assert 0 <= p["cpu"] <= 100 and 0 <= p["ram"] <= 100
    assert p["rb"].endswith("GB") and "/" in p["rb"]


class Ticker(Source):
    name = "tick"
    interval = 0.01

    def __init__(self):
        self.n = 0

    def collect(self):
        self.n += 1
        return {"n": self.n}


def test_mailbox_keeps_only_latest_line_per_source():
    mb = Mailbox()
    mb.put("a", "1\n")
    mb.put("a", "2\n")
    mb.put("b", "x\n")
    assert sorted(mb.take(0)) == ["2\n", "x\n"]
    assert mb.take(0) == []


def test_run_source_posts_lines_until_stopped():
    mb, stop, results = Mailbox(), threading.Event(), []
    t = threading.Thread(target=run_source, args=(Ticker(), mb, stop, lambda *r: results.append(r)))
    t.start()
    lines = mb.take(1.0)
    stop.set()
    t.join(1)
    assert lines and lines[0].startswith('{"n":')
    assert results and results[0][1] is True


def test_claude_payload_from_usage_uses_scoped_weekly_limit():
    """Enterprise seats have no plain seven_day bucket: the weekly limit is a
    per-model entry in limits[] (the Claude Code /usage screen shows it as
    "Weekly Fable")."""
    now = datetime(2026, 12, 8, 10, 0).timestamp()
    data = {
        "five_hour": {"utilization": 2.0, "resets_at": "2026-12-08T16:10:00+00:00", "locked_reason": None},
        "seven_day": None,
        "limits": [
            {"kind": "session", "group": "session", "percent": 2, "severity": "normal",
             "resets_at": "2026-12-08T16:10:00+00:00", "scope": None, "is_active": False},
            {"kind": "weekly_scoped", "group": "weekly", "percent": 27, "severity": "normal",
             "resets_at": "2026-12-13T04:00:00+00:00",
             "scope": {"model": {"id": None, "display_name": "Fable"}}, "is_active": True},
        ],
    }
    p = payload_from_usage(data, now=now)
    assert p["s"] == 2 and p["w"] == 27 and p["st"] == "allowed" and p["ok"] is True
    assert p["wn"] == "Fable"
    assert p["sr"] == round((datetime.fromisoformat("2026-12-08T16:10:00+00:00").timestamp() - now) / 60)
    assert p["wr"] == round((datetime.fromisoformat("2026-12-13T04:00:00+00:00").timestamp() - now) / 60)
    assert p["srt"].startswith("Resets ") and p["wrt"].startswith("Resets ")


def test_claude_payload_from_usage_plain_buckets_and_limited():
    now = 1_000_000.0
    data = {
        "five_hour": {"utilization": 100.0, "resets_at": "2026-12-08T16:10:00+00:00", "locked_reason": "limit"},
        "seven_day": {"utilization": 67.4, "resets_at": "2026-12-13T04:00:00+00:00"},
        "limits": [],
    }
    p = payload_from_usage(data, now=now)
    assert p["s"] == 100 and p["w"] == 67 and p["st"] == "limited" and p["wn"] == ""


def test_claude_payload_from_usage_picks_the_busiest_weekly_limit():
    data = {"limits": [
        {"kind": "weekly", "group": "weekly", "percent": 10, "resets_at": "2026-12-13T04:00:00+00:00"},
        {"kind": "weekly_scoped", "group": "weekly", "percent": 55, "resets_at": "2026-12-13T04:00:00+00:00"},
    ]}
    p = payload_from_usage(data, now=0)
    assert p["w"] == 55 and p["s"] == 0 and p["st"] == "allowed"
