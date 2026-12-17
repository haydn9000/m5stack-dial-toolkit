"""The macOS login item install against a fake launchctl. The real one
rejects a bootstrap for a moment after a bootout, and `load -w` exits 0
even when it fails, which once reported "installed" with nothing running."""
import subprocess
from pathlib import Path

import pytest

from dial_agent import autostart


class FakeLaunchctl:
    def __init__(self, bootstrap_failures=0, running_after=0):
        self.bootstrap_failures = bootstrap_failures   # bootstraps that fail with rc 5 first
        self.running_after = running_after             # prints before "state = running"
        self.calls = []
        self.loaded = False

    def __call__(self, *args):
        self.calls.append(args)
        verb = args[0]
        if verb == "bootout":
            return subprocess.CompletedProcess(args, 0, "", "")
        if verb == "bootstrap":
            if self.bootstrap_failures:
                self.bootstrap_failures -= 1
                return subprocess.CompletedProcess(args, 5, "", "Bootstrap failed: 5: Input/output error")
            self.loaded = True
            return subprocess.CompletedProcess(args, 0, "", "")
        if verb == "print":
            if not self.loaded:
                return subprocess.CompletedProcess(args, 113, "", "Could not find service")
            if self.running_after:
                self.running_after -= 1
                return subprocess.CompletedProcess(args, 0, "\tstate = spawn scheduled\n", "")
            return subprocess.CompletedProcess(args, 0, "\tstate = running\n\tpid = 42\n", "")
        raise AssertionError(f"unexpected launchctl {args}")


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(autostart, "_plist_path", lambda: tmp_path / "LaunchAgents" / f"{autostart.LABEL}.plist")
    monkeypatch.setattr(autostart, "agent_command", lambda: ["/usr/local/bin/dial-agent", "run"])
    monkeypatch.setattr(autostart.time, "sleep", lambda s: None)
    monkeypatch.setattr(autostart.os, "getuid", lambda: 501, raising=False)

    def use(lc):
        monkeypatch.setattr(autostart, "_launchctl", lc)
        return lc
    return use


def test_install_retries_the_bootstrap_until_launchd_is_ready(fake):
    lc = fake(FakeLaunchctl(bootstrap_failures=2, running_after=1))
    msg = autostart._install_macos()
    assert "runs now" in msg
    verbs = [c[0] for c in lc.calls]
    assert verbs[:4] == ["bootout", "bootstrap", "bootstrap", "bootstrap"]
    assert "load" not in verbs
    assert Path(autostart._plist_path()).read_text().count("/usr/local/bin/dial-agent") == 1


def test_install_fails_when_launchd_keeps_refusing(fake):
    fake(FakeLaunchctl(bootstrap_failures=100))
    with pytest.raises(RuntimeError, match="bootstrap failed"):
        autostart._install_macos()


def test_install_fails_when_the_agent_never_comes_up(fake):
    fake(FakeLaunchctl(running_after=100))
    with pytest.raises(RuntimeError, match="not running"):
        autostart._install_macos()
