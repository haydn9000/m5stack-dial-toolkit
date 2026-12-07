import json
from types import SimpleNamespace

from dial_agent.config import Config
from dial_agent import link


class FakeSerial:
    """Enough of pyserial for handshake(): a scripted reply and a log of writes."""

    def __init__(self, replies=b"", port="/dev/cu.fake"):
        self.port = port
        self.buf = replies
        self.written = b""
        self.closed = False

    def reset_input_buffer(self):
        pass

    def write(self, data):
        self.written += data

    def readline(self):
        if not self.buf:
            return b""
        nl = self.buf.find(b"\n")
        line, self.buf = (self.buf, b"") if nl < 0 else (self.buf[: nl + 1], self.buf[nl + 1:])
        return line

    def close(self):
        self.closed = True


def port(device, vid):
    return SimpleNamespace(device=device, vid=vid)


def test_candidates_filter_on_espressif_vid_and_prefer_cu():
    ports = [port("/dev/tty.usbmodem1", 0x303A), port("/dev/cu.usbmodem1", 0x303A),
             port("/dev/cu.Bluetooth", None), port("COM3", 0x1A86)]
    assert link.candidate_ports(ports) == ["/dev/cu.usbmodem1", "/dev/tty.usbmodem1"]


def test_pinned_port_skips_discovery():
    assert link.candidate_ports([], pinned="COM9") == ["COM9"]


def test_handshake_parses_reply():
    ser = FakeSerial(b'garbage\n{"id":"m5dial","fw":"Dec  7 2026"}\n')
    assert link.handshake(ser, timeout=0.2) == {"id": "m5dial", "fw": "Dec  7 2026"}
    assert ser.written == link.HELLO


def test_handshake_times_out_quietly():
    assert link.handshake(FakeSerial(b""), timeout=0.05) is None


def test_find_dial_picks_the_port_that_answers(monkeypatch):
    serials = {
        "/dev/cu.a": FakeSerial(b"", "/dev/cu.a"),
        "/dev/cu.b": FakeSerial(b'{"id":"m5dial","fw":"x"}\n', "/dev/cu.b"),
    }
    monkeypatch.setattr(link, "candidate_ports", lambda pinned="auto": list(serials))
    monkeypatch.setattr(link, "open_port", lambda dev: serials[dev])
    real = link.handshake
    monkeypatch.setattr(link, "handshake", lambda ser, timeout=1.0: real(ser, 0.01))
    ser, info = link.find_dial(Config())
    assert ser.port == "/dev/cu.b" and info["fw"] == "x"
    assert serials["/dev/cu.a"].closed


def test_find_dial_accepts_a_lone_silent_port(monkeypatch):
    ser = FakeSerial(b"", "/dev/cu.only")
    monkeypatch.setattr(link, "candidate_ports", lambda pinned="auto": ["/dev/cu.only"])
    monkeypatch.setattr(link, "open_port", lambda dev: ser)
    monkeypatch.setattr(link, "handshake", lambda s, timeout=1.0: None)
    got = link.find_dial(Config())
    assert got is not None and got[0] is ser and got[1] == {}


def test_find_dial_rejects_several_silent_ports(monkeypatch):
    a, b = FakeSerial(b"", "/dev/cu.a"), FakeSerial(b"", "/dev/cu.b")
    monkeypatch.setattr(link, "candidate_ports", lambda pinned="auto": ["/dev/cu.a", "/dev/cu.b"])
    monkeypatch.setattr(link, "open_port", lambda dev: {"/dev/cu.a": a, "/dev/cu.b": b}[dev])
    monkeypatch.setattr(link, "handshake", lambda s, timeout=1.0: None)
    assert link.find_dial(Config()) is None
    assert a.closed and b.closed


def test_payload_lines_are_single_compact_json_lines():
    from dial_agent.sources import encode
    line = encode({"cpu": 1, "gn": "x"})
    assert line.endswith("\n") and "\n" not in line[:-1] and " " not in line
    assert json.loads(line) == {"cpu": 1, "gn": "x"}
