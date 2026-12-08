"""The real run_agent loop against a fake serial dial and a fake volume
backend: a {"setvol":N} from the dial must reach the backend and the real
level must be reported back on the same link."""
import threading
import time

from dial_agent import link
from dial_agent.config import Config
from dial_agent.sources.volume import HostVolume
from dial_agent.state import StateWriter

from test_volume import FakeBackend


class FakeDial:
    def __init__(self, port="/dev/cu.fake"):
        self.port = port
        self.written = b""
        self.inbox = b'{"setvol":55}\n'
        self.in_waiting = len(self.inbox)

    def write(self, data):
        self.written += data

    def read(self, n):
        out, self.inbox = self.inbox[:n], self.inbox[n:]
        self.in_waiting = len(self.inbox)
        return out

    def close(self):
        pass


def test_setvol_from_dial_is_applied_and_echoed(monkeypatch, tmp_path):
    dial = FakeDial()
    backend = FakeBackend()
    volume = HostVolume(interval=10.0, backend=backend)
    monkeypatch.setattr(link, "find_dial", lambda cfg: (dial, {"fw": "test"}))
    monkeypatch.setattr(link, "build_sources", lambda cfg: [volume])
    monkeypatch.setattr(link, "paused", lambda: False)

    stop = threading.Event()
    state = StateWriter(tmp_path / "state.json")
    t = threading.Thread(target=link.run_agent, args=(Config(ble=False), state, stop))
    t.start()
    deadline = time.time() + 3
    while time.time() < deadline and b'"vol":55' not in dial.written:
        time.sleep(0.05)
    stop.set()
    t.join(2)

    assert ("vol", 55) in backend.calls
    assert b'{"vol":55,"mute":0}\n' in dial.written
    assert state.snapshot()["link"] == "stopped"
