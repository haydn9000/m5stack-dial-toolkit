import sys

from dial_agent import link


def test_modem_lines_keep_posix_lines_asserted(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert link.modem_lines_for_open() == (True, True)
    monkeypatch.setattr(sys, "platform", "linux")
    assert link.modem_lines_for_open() == (True, True)


def test_modem_lines_deasserted_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert link.modem_lines_for_open() == (False, False)
