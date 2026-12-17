import json
from pathlib import Path

from dial_agent import claude_code as cc
from dial_agent.sources.claude_code import ClaudeCode


def ev(name, session="s1", **extra):
    return {"hook_event_name": name, "session_id": session, "cwd": "/home/me/my-project", **extra}


def test_states_from_hook_events():
    assert cc.state_for(ev("UserPromptSubmit")) == cc.WORKING
    assert cc.state_for(ev("Stop")) == cc.DONE
    assert cc.state_for(ev("Notification", notification_type="permission_prompt")) == cc.NEEDS_YOU
    assert cc.state_for(ev("Notification", notification_type="agent_needs_input")) == cc.NEEDS_YOU
    assert cc.state_for(ev("Notification", notification_type="idle_prompt")) == cc.DONE
    assert cc.state_for(ev("Notification", message="Claude needs your permission to run Bash")) == cc.NEEDS_YOU
    assert cc.state_for(ev("SessionEnd")) is None


def test_record_and_fold_sessions(tmp_path: Path):
    d = tmp_path / "events"
    cc.record_event(ev("UserPromptSubmit", "a"), d, now=100)
    assert cc.current_state(d, now=101) == (cc.WORKING, "my-project", "")
    cc.record_event(ev("Notification", "b", notification_type="permission_prompt", message="Allow Bash?"), d, now=102)
    assert cc.current_state(d, now=103)[0] == cc.NEEDS_YOU
    cc.record_event(ev("SessionEnd", "b"), d)
    assert cc.current_state(d, now=104)[0] == cc.WORKING
    cc.record_event(ev("Stop", "a"), d, now=105)
    assert cc.current_state(d, now=106)[0] == cc.DONE
    # sessions that went quiet for hours are forgotten (and their files removed)
    assert cc.current_state(d, now=105 + cc.SESSION_TTL_S + 1) == (cc.NONE, "", "")
    assert list(d.glob("*.json")) == []


def test_source_reports_on_change_and_heartbeat(tmp_path: Path):
    d = tmp_path / "events"
    src = ClaudeCode(directory=d)
    assert src.collect(now=0) == {"cc": 0, "ccp": ""}
    assert src.collect(now=1) is None
    cc.record_event(ev("UserPromptSubmit"), d)
    assert src.collect(now=2) == {"cc": 2, "ccp": "my-project"}
    assert src.collect(now=8) == {"cc": 2, "ccp": "my-project"}


def test_hooks_install_is_idempotent_and_keeps_other_hooks(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "model": "x",
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]},
    }))
    cc.install_hooks(path, command="/usr/local/bin/dial-agent event")
    cc.install_hooks(path, command="/usr/local/bin/dial-agent event")
    s = json.loads(path.read_text())
    assert s["model"] == "x"
    assert len(s["hooks"]["Stop"]) == 2            # theirs + ours, once
    assert s["hooks"]["Stop"][0]["hooks"][0]["command"] == "say done"
    assert s["hooks"]["Notification"][0]["matcher"].startswith("permission_prompt")
    assert set(cc.HOOK_EVENTS) <= set(s["hooks"])
    cc.uninstall_hooks(path)
    s = json.loads(path.read_text())
    assert s["hooks"] == {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}


def test_windows_hooks_are_replaced_not_added(tmp_path: Path):
    path = tmp_path / "settings.json"
    for cmd in (r"C:\repo\.venv\Scripts\dial-agent.EXE event",
                r"C:\Users\me\.local\bin\dial-agent.exe event",
                r'"C:\Users\Jo Doe\.local\bin\dial-agent.exe" event'):
        cc.install_hooks(path, command=cmd)
    s = json.loads(path.read_text())
    assert [g["hooks"][0]["command"] for g in s["hooks"]["Stop"]] == [
        r'"C:\Users\Jo Doe\.local\bin\dial-agent.exe" event']
    assert not cc._is_ours({"command": "dial-agent-events-logger"})


def test_windows_hook_command_survives_bash():
    # Claude Code runs hooks through bash on Windows; backslashes would vanish.
    assert cc.shell_path(r"C:\Users\me\.local\bin\dial-agent.exe", windows=True) == \
        '"C:/Users/me/.local/bin/dial-agent.exe"'
    assert cc.shell_path("/usr/local/bin/dial-agent", windows=False) == "/usr/local/bin/dial-agent"
    assert cc._is_ours({"command": '"C:/Users/me/.local/bin/dial-agent.exe" event'})


def test_refresh_rewrites_stale_hooks_only(tmp_path: Path):
    path = tmp_path / "settings.json"
    assert cc.refresh_hooks(path, command="new event") is False          # not installed: leave alone
    path.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say"}]}]}}))
    assert cc.refresh_hooks(path, command='"C:/x/dial-agent.exe" event') is False
    cc.install_hooks(path, command=r"C:\x\dial-agent.exe event")
    assert cc.refresh_hooks(path, command='"C:/x/dial-agent.exe" event') is True
    assert cc.refresh_hooks(path, command='"C:/x/dial-agent.exe" event') is False
    s = json.loads(path.read_text())
    assert [h["command"] for g in s["hooks"]["Stop"] for h in g["hooks"]] == \
        ["say", '"C:/x/dial-agent.exe" event']
