"""Claude Code session status, fed by Claude Code's own hooks.

`dial-agent hooks install` registers `dial-agent event` as a command hook
for a few events in ~/.claude/settings.json. Each hook call writes one
small JSON file per session under <config dir>/events/, and the running
agent folds those into one state for the dial:

    0  no session in the last couple of hours
    1  done: Claude finished its turn and is waiting for the next prompt
    2  working on a prompt
    3  needs you: a permission prompt or a question is waiting

Several sessions at once: the most urgent state wins, and the project
shown is that session's working directory name.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from .config import config_dir

NONE, DONE, WORKING, NEEDS_YOU = 0, 1, 2, 3
STATE_NAMES = {NONE: "none", DONE: "done", WORKING: "working", NEEDS_YOU: "needs_you"}
SESSION_TTL_S = 2 * 3600

# Notification types that mean Claude is blocked on the user.
NEEDS_YOU_TYPES = "permission_prompt|agent_needs_input|elicitation_dialog|elicitation_url_dialog"

HOOK_EVENTS = {
    "SessionStart": None,
    "UserPromptSubmit": None,
    "Notification": NEEDS_YOU_TYPES + "|idle_prompt",
    "Stop": None,
    "SessionEnd": None,
}


def events_dir() -> Path:
    return config_dir() / "events"


def state_for(event: dict) -> int | None:
    """Map one hook payload to a state; None means 'forget this session'."""
    name = event.get("hook_event_name", "")
    if name == "SessionEnd":
        return None
    if name == "UserPromptSubmit":
        return WORKING
    if name == "Stop":
        return DONE
    if name == "Notification":
        ntype = event.get("notification_type", "")
        if ntype in NEEDS_YOU_TYPES.split("|"):
            return NEEDS_YOU
        if ntype == "idle_prompt":
            return DONE
        # Unknown type: look at the message as a fallback.
        msg = (event.get("message") or "").lower()
        if "permission" in msg or "needs your" in msg or "waiting for your" in msg:
            return NEEDS_YOU
        return DONE
    if name == "SessionStart":
        return DONE
    return DONE


def record_event(event: dict, directory: Path | None = None, now: float | None = None) -> int | None:
    """Store the state a hook payload implies. Returns the state."""
    directory = directory or events_dir()
    session = str(event.get("session_id") or "unknown")
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in session)[:80]
    path = directory / f"{safe}.json"
    state = state_for(event)
    if state is None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return None
    directory.mkdir(parents=True, exist_ok=True)
    record = {
        "state": state,
        "ts": time.time() if now is None else now,
        "cwd": event.get("cwd") or "",
        "event": event.get("hook_event_name", ""),
        "type": event.get("notification_type", ""),
        "message": (event.get("message") or "")[:200],
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.replace(tmp, path)
    return state


def current_state(directory: Path | None = None, now: float | None = None) -> tuple[int, str, str]:
    """(state, project name, message) across live sessions."""
    directory = directory or events_dir()
    now = time.time() if now is None else now
    best: tuple[int, float, dict] | None = None
    if not directory.is_dir():
        return NONE, "", ""
    for path in directory.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        age = now - float(rec.get("ts", 0))
        if age > SESSION_TTL_S:
            try:
                path.unlink()
            except OSError:
                pass
            continue
        key = (int(rec.get("state", DONE)), float(rec.get("ts", 0)))
        if best is None or key > (best[0], best[1]):
            best = (key[0], key[1], rec)
    if best is None:
        return NONE, "", ""
    rec = best[2]
    project = Path(rec.get("cwd") or "").name
    return best[0], project, rec.get("message", "")


# ---- hooks in ~/.claude/settings.json ---------------------------------------

def claude_settings_path() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "settings.json"


def shell_path(path: str, windows: bool | None = None) -> str:
    """A program path for a hook command. Claude Code runs hooks through bash
    on Windows too (Git Bash), which eats the backslashes of an unquoted
    C:\\Users\\... path ("C:Users<you>.localbin...: command not found"), so
    there: forward slashes, quoted, which cmd and PowerShell accept as well."""
    windows = sys.platform == "win32" if windows is None else windows
    if windows:
        return '"' + path.replace("\\", "/") + '"'
    return f'"{path}"' if " " in path else path


def hook_command() -> str:
    from .autostart import own_entrypoint

    found = own_entrypoint()
    if found:
        return f"{shell_path(str(found))} event"
    return f"{shell_path(sys.executable)} -m dial_agent event"


_OURS = re.compile(r"dial[-_]agent(\.exe)?\"?\s+event\b", re.IGNORECASE)


def _is_ours(handler: dict) -> bool:
    # Also `"C:\...\dial-agent.exe" event` on Windows, which a plain substring
    # check missed: each install there added another set of hooks.
    return bool(_OURS.search(str(handler.get("command", ""))))


def install_hooks(path: Path | None = None, command: str | None = None) -> str:
    path = path or claude_settings_path()
    command = command or hook_command()
    settings = {}
    if path.exists():
        settings = json.loads(path.read_text(encoding="utf-8") or "{}")
    hooks = settings.setdefault("hooks", {})
    for event, matcher in HOOK_EVENTS.items():
        groups = hooks.setdefault(event, [])
        groups[:] = [g for g in groups if not all(_is_ours(h) for h in g.get("hooks", []))]
        group = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
        if matcher:
            group["matcher"] = matcher
        groups.append(group)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return f"Claude Code hooks installed in {path} ({', '.join(HOOK_EVENTS)})"


def refresh_hooks(path: Path | None = None, command: str | None = None) -> bool:
    """Rewrite installed hooks whose command is out of date (another install
    path, or a fix to the command's form), so an update carries hook fixes
    too. Does nothing when the hooks are not installed. True if rewritten."""
    path = path or claude_settings_path()
    command = command or hook_command()
    try:
        settings = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, json.JSONDecodeError):
        return False
    ours = [h.get("command") for groups in (settings.get("hooks") or {}).values()
            for g in groups for h in g.get("hooks", []) if _is_ours(h)]
    if not ours or (set(ours) == {command} and len(ours) == len(HOOK_EVENTS)):
        return False
    install_hooks(path, command)
    return True


def uninstall_hooks(path: Path | None = None) -> str:
    path = path or claude_settings_path()
    if not path.exists():
        return "no Claude Code settings file; nothing to remove"
    settings = json.loads(path.read_text(encoding="utf-8") or "{}")
    hooks = settings.get("hooks", {})
    removed = 0
    for event in list(hooks):
        before = len(hooks[event])
        hooks[event] = [g for g in hooks[event] if not all(_is_ours(h) for h in g.get("hooks", []))]
        removed += before - len(hooks[event])
        if not hooks[event]:
            del hooks[event]
    if not hooks:
        settings.pop("hooks", None)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    shutil.rmtree(events_dir(), ignore_errors=True)
    return f"removed {removed} Claude Code hook entries from {path}"
