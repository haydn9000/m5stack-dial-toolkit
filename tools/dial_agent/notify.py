"""`dial-agent notify "Deploy finished"`: a line on the watch face with a
beep, from any script, CI job or cron entry. Phonebox takes these over a
webhook; here the command drops a file in <config dir>/inbox/ and the
running agent sends it to the dial as an alert ({"alert":"..."}), the same
way its own threshold alerts go. A file nobody picked up within
INBOX_TTL_S is dropped rather than shown late."""
from __future__ import annotations

import itertools
import os
import time
from pathlib import Path

from .config import config_dir
from .sources import Source

TEXT_MAX = 31          # PC_LINK::AlertData::text is 32 bytes
INBOX_TTL_S = 60.0
_seq = itertools.count()


def inbox_dir() -> Path:
    return config_dir() / "inbox"


def clean(text: str) -> str:
    """One line of ASCII (the dial's fonts have nothing else), at most TEXT_MAX."""
    text = " ".join(str(text).split())
    text = text.encode("ascii", "replace").decode()
    return text if len(text) <= TEXT_MAX else text[: TEXT_MAX - 1] + "~"


def post(text: str, directory: Path | None = None, now: float | None = None) -> Path | None:
    """Queue `text` for the dial; None when there is nothing to show."""
    text = clean(text)
    if not text:
        return None
    directory = directory or inbox_dir()
    directory.mkdir(parents=True, exist_ok=True)
    now = time.time() if now is None else now
    # Sorted by name = posted order, also for two posts in the same instant.
    path = directory / f"{now:017.6f}-{os.getpid()}-{next(_seq):06d}.txt"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def take(directory: Path | None = None, now: float | None = None) -> list[str]:
    """Queued texts, oldest first; their files are removed. Stale ones
    (older than INBOX_TTL_S) are dropped."""
    directory = directory or inbox_dir()
    now = time.time() if now is None else now
    out = []
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("*.txt")):
        try:
            posted = float(path.name.split("-", 1)[0])
            text = path.read_text(encoding="utf-8").strip()
            path.unlink()
        except (OSError, ValueError):
            continue
        if now - posted <= INBOX_TTL_S and text:
            out.append(text)
    return out


class Inbox(Source):
    """Sends one queued notification per tick as an alert line."""
    name = "notify"

    def __init__(self, interval: float = 0.25, directory: Path | None = None):
        self.interval = interval
        self._dir = directory
        self._queue: list[str] = []

    def collect(self) -> dict | None:
        if not self._queue:
            self._queue = take(self._dir)
        if not self._queue:
            return None
        return {"alert": self._queue.pop(0)}
