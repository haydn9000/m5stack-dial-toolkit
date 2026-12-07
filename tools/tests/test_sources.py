import threading
import time
from datetime import datetime

from dial_agent.sources import Mailbox, Source, run_source
from dial_agent.sources.claude import format_reset_time, payload_from_headers, token_from_blob
from dial_agent.sources.sysstats import SysStats


def test_claude_payload_from_headers():
    now = 1_000_000.0
    h = {
        "anthropic-ratelimit-unified-5h-utilization": "0.451",
        "anthropic-ratelimit-unified-5h-reset": str(now + 142 * 60),
        "anthropic-ratelimit-unified-7d-utilization": "0.67",
        "anthropic-ratelimit-unified-7d-reset": str(now + 2580 * 60),
        "anthropic-ratelimit-unified-5h-status": "allowed",
    }
    p = payload_from_headers(h, now=now)
    assert p["s"] == 45 and p["sr"] == 142 and p["w"] == 67 and p["wr"] == 2580
    assert p["st"] == "allowed" and p["ok"] is True
    assert p["srt"].startswith("Resets ") and p["wrt"].startswith("Resets ")


def test_claude_payload_missing_headers_is_safe():
    p = payload_from_headers({}, now=0)
    assert p["s"] == 0 and p["sr"] == 0 and p["st"] == "unknown" and p["srt"] == ""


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
