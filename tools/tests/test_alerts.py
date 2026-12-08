from dial_agent.alerts import Alerts, AlertsConfig
from dial_agent.config import Config
from dial_agent.sources.claude import Pace


def test_alert_fires_once_and_re_arms_after_cooling():
    a = Alerts(AlertsConfig(cpu_temp=90, gpu_temp=0, claude_session=90))
    assert a.check("sysstats", {"ct": 85, "gt": 99}) == []        # gpu alert off
    assert a.check("sysstats", {"ct": 92, "gt": 99}) == ["CPU hot: 92C"]
    assert a.check("sysstats", {"ct": 95, "gt": 99}) == []        # still hot: silent
    assert a.check("sysstats", {"ct": 88, "gt": 99}) == []        # within the margin
    assert a.check("sysstats", {"ct": 84, "gt": 99}) == []        # re-armed, below limit
    assert a.check("sysstats", {"ct": 90, "gt": 99}) == ["CPU hot: 90C"]


def test_alert_ignores_missing_and_unavailable_readings():
    a = Alerts()
    assert a.check("sysstats", {"ct": -1, "gt": -1}) == []
    assert a.check("claude", {"w": 99}) == []
    assert a.check("claude", {"s": 95}) == ["Claude session at 95%"]
    assert a.check("volume", {"vol": 100}) == []


def test_alerts_config_from_toml():
    c = Config.from_toml("[alerts]\ncpu_temp = 0\nclaude_session = 80\n")
    assert c.alerts.cpu_temp == 0 and c.alerts.gpu_temp == 90 and c.alerts.claude_session == 80
    assert Config().alerts == AlertsConfig()


def test_pace_forecasts_only_when_limit_comes_before_reset():
    p = Pace()
    t = 1000.0
    assert p.add(40, 200, t) == -1                 # no history yet
    assert p.add(42, 198, t + 120) == -1           # too little history
    # 10 points in 10 minutes = 1 %/min, 50 % left, reset in 190 min
    assert p.add(50, 190, t + 600) == 50
    # Same pace but the reset lands first: no warning
    p2 = Pace()
    p2.add(40, 30, t)
    assert p2.add(50, 20, t + 600) == -1
    # Flat usage: nothing to forecast
    p3 = Pace()
    p3.add(40, 200, t)
    assert p3.add(40, 190, t + 600) == -1


def test_pace_restarts_after_a_reset():
    p = Pace()
    p.add(80, 20, 0.0)
    p.add(90, 10, 300.0)
    assert p.add(2, 299, 600.0) == -1              # new window: history dropped
    assert p.add(4, 297, 720.0) == -1              # only 2 min of history
