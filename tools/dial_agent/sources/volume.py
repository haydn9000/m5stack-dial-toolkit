"""Host output volume, both directions.

Reports `{"vol":44,"mute":0}` whenever the level or mute state changes (and
every HEARTBEAT_S regardless, so a dial that connects later learns it), and
applies `{"setvol":N}` / `{"setmute":0|1}` commands the dial sends back over
the same serial link. With this the Volume app shows the computer's real
level and can move it in 1 % steps without a Bluetooth pairing.

Backends: macOS via osascript (CoreAudio through AppleScript, ~30 ms a call),
Windows via pycaw (CoreAudio endpoint volume), Linux via pactl.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import threading

from . import Source

log = logging.getLogger("dial-agent")

HEARTBEAT_S = 5.0


class VolumeBackend:
    """get() -> (percent 0-100, muted) or None when there is no output device."""

    def get(self) -> tuple[int, bool] | None:
        raise NotImplementedError

    def set_volume(self, pct: int) -> None:
        raise NotImplementedError

    def set_mute(self, muted: bool) -> None:
        raise NotImplementedError


def _run(cmd: list[str], timeout: float = 3.0) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=True).stdout


class MacBackend(VolumeBackend):
    def get(self):
        out = _run(["osascript", "-e", "get volume settings"])
        m = re.search(r"output volume:(\d+).*output muted:(true|false)", out)
        if not m:
            return None
        return int(m.group(1)), m.group(2) == "true"

    def set_volume(self, pct: int) -> None:
        _run(["osascript", "-e", f"set volume output volume {pct}"])

    def set_mute(self, muted: bool) -> None:
        _run(["osascript", "-e", f"set volume output muted {'true' if muted else 'false'}"])


class LinuxBackend(VolumeBackend):
    SINK = "@DEFAULT_SINK@"

    def get(self):
        vol = _run(["pactl", "get-sink-volume", self.SINK])
        mute = _run(["pactl", "get-sink-mute", self.SINK])
        m = re.search(r"(\d+)%", vol)
        if not m:
            return None
        return int(m.group(1)), "yes" in mute

    def set_volume(self, pct: int) -> None:
        _run(["pactl", "set-sink-volume", self.SINK, f"{pct}%"])

    def set_mute(self, muted: bool) -> None:
        _run(["pactl", "set-sink-mute", self.SINK, "1" if muted else "0"])


class WindowsBackend(VolumeBackend):
    """pycaw's IAudioEndpointVolume on the default render device. COM objects
    are apartment-bound, so each thread that calls in initialises COM and gets
    its own. The endpoint is re-fetched every REFRESH_S so a change of default
    device (headphones plugged in) is followed, like the Mac backend does."""

    REFRESH_S = 5.0

    def __init__(self):
        self._local = threading.local()

    def _ep(self):
        import time
        now = time.monotonic()
        ep = getattr(self._local, "ep", None)
        if ep is None or now - self._local.at > self.REFRESH_S:
            import comtypes
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            if not getattr(self._local, "com", False):
                # Only the main thread is initialised by comtypes itself;
                # the source and link-loop threads must do it themselves.
                comtypes.CoInitialize()
                self._local.com = True
            speakers = AudioUtilities.GetSpeakers()
            if hasattr(speakers, "EndpointVolume"):
                ep = speakers.EndpointVolume          # pycaw >= 20240316 (AudioDevice wrapper)
            else:
                iface = speakers.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                ep = iface.QueryInterface(IAudioEndpointVolume)
            self._local.ep = ep
            self._local.at = now
        return ep

    def get(self):
        ep = self._ep()
        return int(round(ep.GetMasterVolumeLevelScalar() * 100)), bool(ep.GetMute())

    def set_volume(self, pct: int) -> None:
        self._ep().SetMasterVolumeLevelScalar(pct / 100.0, None)

    def set_mute(self, muted: bool) -> None:
        self._ep().SetMute(1 if muted else 0, None)


def make_backend() -> VolumeBackend | None:
    if sys.platform == "darwin":
        return MacBackend()
    if sys.platform == "win32":
        try:
            import pycaw  # noqa: F401
            return WindowsBackend()
        except ImportError:
            log.warning("volume: pycaw not installed; volume sync off")
            return None
    if shutil.which("pactl"):
        return LinuxBackend()
    log.warning("volume: no pactl found; volume sync off")
    return None


def clamp(pct: int) -> int:
    return max(0, min(100, int(pct)))


class HostVolume(Source):
    """Thread-safe front for the backend. The link loop calls apply() for
    commands from the dial; the source thread calls collect() on a timer.
    A read that started before a set is discarded (generation check) so a
    stale level never overtakes the reply to a set."""

    name = "volume"

    def __init__(self, interval: float = 1.0, backend: VolumeBackend | None = None):
        self.interval = interval
        self._backend = backend
        self._lock = threading.Lock()
        self._gen = 0
        self._last: tuple[int, bool] | None = None
        self._last_sent_at = 0.0
        self._warned = False

    def start(self) -> None:
        if self._backend is None:
            self._backend = make_backend()

    @property
    def available(self) -> bool:
        return self._backend is not None

    def _read(self) -> tuple[int, bool] | None:
        try:
            return self._backend.get() if self._backend else None
        except Exception as e:  # noqa: BLE001
            if not self._warned:
                log.warning("volume: cannot read output volume: %s", e)
                self._warned = True
            return None

    @staticmethod
    def payload(level: tuple[int, bool]) -> dict:
        return {"vol": level[0], "mute": 1 if level[1] else 0}

    def collect(self, now: float | None = None) -> dict | None:
        import time
        now = time.monotonic() if now is None else now
        with self._lock:
            gen = self._gen
        level = self._read()
        if level is None:
            return None
        with self._lock:
            if gen != self._gen:
                return {}              # a set happened meanwhile; its reply is fresher
            changed = level != self._last
            if not changed and now - self._last_sent_at < HEARTBEAT_S:
                return {}              # read fine, nothing new (None counts as an error)
            self._last = level
            self._last_sent_at = now
        return self.payload(level)

    def apply(self, command: dict) -> dict | None:
        """Run one dial command; return the level to report right away."""
        if self._backend is None:
            return None
        try:
            with self._lock:
                self._gen += 1
            if "setvol" in command:
                self._backend.set_volume(clamp(command["setvol"]))
            if "setmute" in command:
                self._backend.set_mute(bool(int(command["setmute"])))
            level = self._backend.get()
        except Exception as e:  # noqa: BLE001
            log.warning("volume: %s failed: %s", command, e)
            return None
        if level is None:
            return None
        with self._lock:
            import time
            self._last = level
            self._last_sent_at = time.monotonic()
        return self.payload(level)
