"""The Claude usage poll's manners towards a rate-limited endpoint, and the
single-instance guard: both copied from phonebox."""
import os

import httpx
import pytest

from dial_agent.sources import claude as mod
from dial_agent.sources.claude import ClaudeUsage, next_delay, retry_after_seconds
from dial_agent.state import other_instance


def test_next_delay_mirrors_phonebox():
    assert next_delay(180, 0, None) == 180
    assert next_delay(180, 1, None) == 60          # 1, 2, 4 ... minutes
    assert next_delay(180, 3, None) == 240
    assert next_delay(180, 10, None) == 900        # capped at 15 min
    assert next_delay(180, 1, 120) == 125          # Retry-After + 5 s beats a shorter back-off
    assert next_delay(180, 5, 120) == 900          # a longer back-off beats Retry-After (capped)
    assert next_delay(180, 1, 99999) == 3605       # never longer than an hour


def test_retry_after_seconds_number_date_or_nothing():
    assert retry_after_seconds("120") == 120
    assert retry_after_seconds(None) is None
    assert retry_after_seconds("garbage") is None
    assert retry_after_seconds("Thu, 01 Jan 1970 00:00:00 GMT") == 0


class FakeResponse:
    def __init__(self, status, headers=None, body=None):
        self.status_code, self.headers, self._body = status, headers or {}, body or {}

    def json(self):
        return self._body


def _usage(session=4, weekly=28):
    return {"limits": [
        {"kind": "session", "group": "session", "percent": session, "resets_at": "2026-12-08T16:10:00+00:00"},
        {"kind": "weekly_scoped", "group": "weekly", "percent": weekly, "resets_at": "2026-12-13T04:00:00+00:00",
         "scope": {"model": {"display_name": "Fable"}}},
    ]}


def test_poll_obeys_retry_after_and_recovers(monkeypatch):
    calls = []
    answers = [FakeResponse(429, {"Retry-After": "120"}), FakeResponse(200, body=_usage())]
    monkeypatch.setattr(mod, "load_token", lambda: "tok")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (calls.append(1), answers.pop(0))[1])
    src = ClaudeUsage()
    assert src.delay() == 180
    with pytest.raises(RuntimeError, match="limiting"):
        src.collect()
    assert src.delay() == 125                      # Retry-After 120 + 5
    p = src.collect()
    assert p["w"] == 28 and p["wn"] == "Fable" and src.delay() == 180


def test_poll_without_retry_after_waits_five_minutes(monkeypatch):
    monkeypatch.setattr(mod, "load_token", lambda: "tok")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: FakeResponse(503))
    src = ClaudeUsage()
    with pytest.raises(RuntimeError):
        src.collect()
    assert src.delay() == 305


def test_refused_token_is_not_sent_again_until_it_changes(monkeypatch):
    token = {"v": "old"}
    calls = []
    monkeypatch.setattr(mod, "load_token", lambda: token["v"])
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (calls.append(1), FakeResponse(401))[1])
    src = ClaudeUsage()
    with pytest.raises(RuntimeError, match="refused"):
        src.collect()
    with pytest.raises(RuntimeError, match="refused"):
        src.collect()                              # no request this time
    assert len(calls) == 1 and src.delay() == 60
    token["v"] = "new"
    with pytest.raises(RuntimeError):
        src.collect()                              # a new token is tried
    assert len(calls) == 2


def test_no_sign_in_is_an_error_not_silence(monkeypatch):
    monkeypatch.setattr(mod, "load_token", lambda: None)
    with pytest.raises(RuntimeError, match="sign-in"):
        ClaudeUsage().collect()


def test_other_instance_only_for_a_live_recent_foreign_pid():
    now = 1000.0
    live = {"pid": 4242, "updated": now - 3, "exe": "/usr/local/bin/dial-agent"}
    assert other_instance(live, now, pid_alive=lambda p: True) == "pid 4242, /usr/local/bin/dial-agent"
    assert other_instance(live, now, pid_alive=lambda p: False) is None
    assert other_instance({**live, "updated": now - 60}, now, pid_alive=lambda p: True) is None
    assert other_instance({**live, "pid": os.getpid()}, now, pid_alive=lambda p: True) is None
    assert other_instance({}, now) is None
