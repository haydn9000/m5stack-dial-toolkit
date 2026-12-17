"""Permission prompts answered from the dial: the hook side (ask file,
wait, decision JSON), the relay to the dial, and the answer coming back."""
import json
import threading
import time

from dial_agent import claude_code as cc
from dial_agent.config import Config
from dial_agent.link import parse_command
from dial_agent.sources.claude_code import ClaudeAsk


def ask_event(tool="Bash", session="s1", **tool_input):
    return {"hook_event_name": "PermissionRequest", "session_id": session, "cwd": "/home/me/my-project",
            "tool_name": tool, "tool_input": tool_input}


def test_ask_summary_is_short_ascii_and_tool_specific():
    assert cc.ask_summary(ask_event(command="git push origin main")) == "Bash: git push origin main"
    assert cc.ask_summary(ask_event("Edit", file_path="/a/b/launcher.cpp")) == "Edit: launcher.cpp"
    assert cc.ask_summary(ask_event("WebFetch", url="https://api.github.com/repos/x")) == "WebFetch: api.github.com"
    assert cc.ask_summary(ask_event("mcp__memory__store", key="k")) == "MCP: store"
    assert cc.ask_summary(ask_event("Read", file_path="/x/y.py")) == "Read: y.py"
    long = cc.ask_summary(ask_event(command="echo " + "é" * 60))
    assert len(long) == cc.ASK_TEXT_MAX and long.isascii() and long.endswith("~")
    assert cc.ask_summary({"hook_event_name": "PermissionRequest"}) == "tool"


def test_open_wait_and_answer_roundtrip(tmp_path):
    d = tmp_path / "asks"
    path = cc.open_ask(ask_event(command="pio run"), d, now=1700000000.5, pid=4242)
    rec = json.loads(path.read_text())
    assert rec["text"] == "Bash: pio run" and rec["project"] == "my-project" and rec["pid"] == 4242
    assert 1 <= rec["id"] <= 65535 and path.name == f"{rec['id']}.json"

    result = {}
    t = threading.Thread(target=lambda: result.setdefault("a", cc.wait_answer(path, timeout=3, poll=0.01)))
    t.start()
    time.sleep(0.05)
    assert cc.answer_ask(rec["id"], "allow", d)
    t.join(2)
    assert result["a"] == "allow"
    assert not list(d.iterdir()), "ask and answer files are cleaned up"


def test_wait_gives_up_on_timeout_or_withdrawal(tmp_path):
    d = tmp_path / "asks"
    path = cc.open_ask(ask_event(), d, pid=4242)
    assert cc.wait_answer(path, timeout=0.05, poll=0.01) is None
    assert not path.exists()
    path = cc.open_ask(ask_event(), d, pid=4242)
    path.unlink()                                   # withdrawn by the agent
    assert cc.wait_answer(path, timeout=5, poll=0.01) is None
    assert not cc.answer_ask(12345, "allow", d)     # no such ask
    assert not cc.answer_ask(1, "maybe", d)


def test_decision_json_matches_claude_code_hook_output():
    allow = json.loads(cc.decision_json("allow"))["hookSpecificOutput"]
    assert allow == {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}
    deny = json.loads(cc.decision_json("deny"))["hookSpecificOutput"]["decision"]
    assert deny["behavior"] == "deny" and deny["message"]


def test_pending_asks_drop_dead_hooks_and_order_by_age(tmp_path):
    d = tmp_path / "asks"
    cc.open_ask(ask_event(command="second"), d, now=1000.0, pid=2)
    cc.open_ask(ask_event(command="first"), d, now=999.0, pid=1)
    cc.open_ask(ask_event(command="dead"), d, now=1001.0, pid=3)
    cc.open_ask(ask_event(command="stale"), d, now=1.0, pid=4)
    alive = {1: True, 2: True, 3: False, 4: True}
    asks = cc.pending_asks(d, now=1002.0, pid_alive=lambda pid: alive[pid])
    assert [a["text"] for a in asks] == ["Bash: first", "Bash: second"]
    assert len(list(d.glob("*.json"))) == 2


def test_ask_source_announces_heartbeats_and_closes(tmp_path, monkeypatch):
    d = tmp_path / "asks"
    monkeypatch.setattr(cc, "_pid_alive", lambda pid: True)
    src = ClaudeAsk(directory=d)
    assert src.collect(now=0.0) is None
    path = cc.open_ask(ask_event(command="git push"), d, pid=9)
    aid = json.loads(path.read_text())["id"]
    assert src.collect(now=1.0) == {"ask": "Bash: git push", "aid": aid, "ap": "my-project"}
    assert src.collect(now=2.0) is None                      # unchanged, within the heartbeat
    assert src.collect(now=3.5)["aid"] == aid                # heartbeat
    path.unlink()
    assert src.collect(now=4.0) == {"ask": "", "aid": aid}   # closed, once
    assert src.collect(now=4.5) is None


def test_parse_command_takes_the_dials_answer():
    assert parse_command('{"answer":"deny","aid":7}') == {"answer": "deny", "aid": 7}
    assert parse_command('{"id":"m5dial","fw":"x"}') is None


def test_config_ask_switch_and_source_list():
    from dial_agent.sources import build_sources

    assert Config().claude_code.ask is True
    off = Config.from_toml("[claude_code]\nask = false\n")
    assert off.claude_code.ask is False and off.claude_code.enabled
    names = [s.name for s in build_sources(Config.from_toml("[sysstats]\nenabled = false\n[claude]\nenabled = false\n[volume]\nenabled = false\n"))]
    assert names == ["claude_code", "claude_ask", "notify"]
    names = [s.name for s in build_sources(Config.from_toml("[sysstats]\nenabled = false\n[claude]\nenabled = false\n[volume]\nenabled = false\n[claude_code]\nask = false\n"))]
    assert names == ["claude_code", "notify"]


def test_permission_hook_is_installed_with_a_long_timeout(tmp_path):
    path = tmp_path / "settings.json"
    cc.install_hooks(path, "dial-agent event")
    hooks = json.loads(path.read_text())["hooks"]
    assert hooks["PermissionRequest"] == [{"hooks": [{"type": "command", "command": "dial-agent event", "timeout": 60}]}]
    assert hooks["Stop"][0]["hooks"][0]["timeout"] == 5
    # An install from before the permission hook is brought up to date.
    del hooks["PermissionRequest"]
    path.write_text(json.dumps({"hooks": hooks}))
    assert cc.refresh_hooks(path, "dial-agent event")
    assert "PermissionRequest" in json.loads(path.read_text())["hooks"]
