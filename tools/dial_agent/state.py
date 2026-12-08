"""Runtime state shared between the running agent and the CLI.

The agent writes state.json next to the config every second or so;
`dial-agent status` reads it. A `pause` flag file next to it asks the agent
to release the serial port (for dial_remote.py and flashing); removing the
flag, or `dial-agent resume`, hands the port back.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from .config import config_dir


def state_path() -> Path:
    return config_dir() / "state.json"


def pause_path() -> Path:
    return config_dir() / "pause"


def pause() -> None:
    p = pause_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.touch()


def resume() -> None:
    try:
        pause_path().unlink()
    except FileNotFoundError:
        pass


def paused() -> bool:
    return pause_path().exists()


def other_instance(state: dict | None = None, now: float | None = None,
                   pid_alive=None) -> str | None:
    """Describes a dial-agent already running (from the state file it keeps
    writing), or None. Two agents fight over the dial's port and the one
    that is out of date wins half the time, so `run` refuses to start."""
    state = read_state() if state is None else state
    if not state:
        return None
    pid = state.get("pid")
    if not pid or pid == os.getpid():
        return None
    now = time.time() if now is None else now
    if now - float(state.get("updated") or 0) > 10:
        return None
    if pid_alive is None:
        import psutil
        pid_alive = psutil.pid_exists
    if not pid_alive(pid):
        return None
    exe = state.get("exe")
    return f"pid {pid}" + (f", {exe}" if exe else "")


def read_state() -> dict | None:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


class StateWriter:
    """Thread-safe snapshot of what the agent is doing, flushed to disk
    at most once per second (and on demand)."""

    def __init__(self, path: Path | None = None, min_interval: float = 1.0):
        self._path = path or state_path()
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._data: dict = {"link": "searching", "port": None, "sources": {}, "started": time.time()}
        self._last_flush = 0.0

    def set(self, **fields) -> None:
        with self._lock:
            self._data.update(fields)
        self.flush()

    def source(self, name: str, **fields) -> None:
        with self._lock:
            self._data["sources"].setdefault(name, {}).update(fields)
        self.flush()

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def flush(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_flush < self._min_interval:
            return
        with self._lock:
            self._data["updated"] = now
            self._data["pid"] = os.getpid()
            self._data["exe"] = sys.argv[0]
            text = json.dumps(self._data, indent=1)
        self._last_flush = now
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            pass
