from pathlib import Path

from dial_agent.config import DEFAULT_CONFIG, Config, ensure_config_file, load_config


def test_default_config_text_parses_to_defaults():
    c = Config.from_toml(DEFAULT_CONFIG)
    assert c == Config()
    assert c.port == "auto" and c.ble is True
    assert c.claude.interval == 180 and c.sysstats.interval == 2


def test_partial_config_fills_defaults():
    c = Config.from_toml('port = "COM9"\n[sysstats]\ninterval = 5\n')
    assert c.port == "COM9"
    assert c.ble is True
    assert c.sysstats.interval == 5 and c.sysstats.enabled
    assert c.claude.interval == 180


def test_ensure_config_file_writes_defaults_once(tmp_path: Path):
    path = tmp_path / "sub" / "config.toml"
    assert ensure_config_file(path) == path
    assert path.read_text() == DEFAULT_CONFIG
    path.write_text("ble = false\n")
    ensure_config_file(path)
    assert load_config(path).ble is False
