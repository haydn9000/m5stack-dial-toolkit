"""`dial-agent notify`: the command queues a line, the agent's inbox source
sends it to the dial as an alert, stale ones are dropped."""
import time

from dial_agent import cli, notify
from dial_agent.notify import Inbox, clean, post, take


def test_clean_is_one_ascii_line_that_fits_the_dial():
    assert clean("  Deploy\n finished  ") == "Deploy finished"
    assert clean("Température 92°C") == "Temp?rature 92?C"
    long = clean("x" * 40)
    assert len(long) == 31 and long.endswith("~")
    assert clean("   ") == ""


def test_post_and_take_in_order_with_cleanup(tmp_path):
    assert post("", tmp_path) is None
    post("first", tmp_path, now=100.0)
    post("second", tmp_path, now=101.0)
    post("too old", tmp_path, now=1.0)
    assert take(tmp_path, now=102.0) == ["first", "second"]
    assert not list(tmp_path.iterdir())


def test_inbox_source_sends_one_alert_per_tick(tmp_path):
    src = Inbox(directory=tmp_path)
    assert src.collect() is None
    post("Build passed", tmp_path)
    post("Build failed", tmp_path)
    assert src.collect() == {"alert": "Build passed"}
    assert src.collect() == {"alert": "Build failed"}
    assert src.collect() is None


def test_cli_notify_queues_the_text(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DIAL_AGENT_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "read_state", lambda: {"updated": time.time(), "link": "usb"})
    rc = cli.build_parser().parse_args(["notify", "Deploy", "finished"])
    assert rc.func(rc) == 0
    assert take(notify.inbox_dir()) == ["Deploy finished"]
    assert capsys.readouterr().err == ""
    monkeypatch.setattr(cli, "read_state", lambda: None)
    rc = cli.build_parser().parse_args(["notify", "x" * 40])
    assert rc.func(rc) == 0
    err = capsys.readouterr().err
    assert "cut to 31" in err and "no running agent" in err
    assert build_sources_has_inbox()


def build_sources_has_inbox():
    from dial_agent.config import Config
    from dial_agent.sources import build_sources

    return any(isinstance(s, Inbox) for s in build_sources(Config()))
