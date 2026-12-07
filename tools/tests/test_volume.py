from dial_agent import link
from dial_agent.sources.volume import HostVolume, VolumeBackend, clamp


class FakeBackend(VolumeBackend):
    def __init__(self):
        self.level = (40, False)
        self.calls = []

    def get(self):
        return self.level

    def set_volume(self, pct):
        self.calls.append(("vol", pct))
        self.level = (pct, self.level[1])

    def set_mute(self, muted):
        self.calls.append(("mute", muted))
        self.level = (self.level[0], muted)


def test_reports_on_change_and_heartbeat():
    b = FakeBackend()
    v = HostVolume(backend=b)
    assert v.collect(now=0.0) == {"vol": 40, "mute": 0}
    assert v.collect(now=1.0) is None                # unchanged, too soon
    b.level = (55, True)
    assert v.collect(now=2.0) == {"vol": 55, "mute": 1}
    assert v.collect(now=8.0) == {"vol": 55, "mute": 1}   # heartbeat


def test_apply_sets_and_replies_with_real_level():
    b = FakeBackend()
    v = HostVolume(backend=b)
    assert v.apply({"setvol": 73}) == {"vol": 73, "mute": 0}
    assert v.apply({"setmute": 1}) == {"vol": 73, "mute": 1}
    assert v.apply({"setvol": 250, "setmute": 0}) == {"vol": 100, "mute": 0}
    assert b.calls[-2:] == [("vol", 100), ("mute", False)]


def test_stale_read_is_dropped_after_a_set():
    b = FakeBackend()
    v = HostVolume(backend=b)

    class RacyBackend(FakeBackend):
        def get(self2):
            # a set lands while this read is in flight
            v._gen += 1
            return (10, False)

    v._backend = RacyBackend()
    assert v.collect(now=0.0) is None


def test_clamp_and_command_parsing():
    assert clamp(-5) == 0 and clamp(150) == 100 and clamp(42.0) == 42
    assert link.parse_command('{"setvol":40}') == {"setvol": 40}
    assert link.parse_command('{"setmute":1}') == {"setmute": 1}
    assert link.parse_command('{"id":"m5dial"}') is None
    assert link.parse_command('~BOOT reason=0') is None
    assert link.parse_command('{"setvol":') is None


def test_read_lines_splits_and_buffers():
    class Ser:
        def __init__(self):
            self.chunks = [b'{"setvol":1}\n{"set', b'mute":1}\n', b""]
            self.in_waiting = 1
            self.port = "fake"

        def read(self, n):
            c = self.chunks.pop(0)
            self.in_waiting = 1 if self.chunks and self.chunks[0] else 0
            return c

    s = link.SerialLink(Ser(), {})
    assert s.read_lines() == ['{"setvol":1}']
    assert s.read_lines() == ['{"setmute":1}']
    assert s.read_lines() == []
