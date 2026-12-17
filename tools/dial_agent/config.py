"""Configuration file: where it lives, its defaults, and how it is loaded."""
from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .alerts import AlertsConfig

APP_NAME = "dial-agent"

DEFAULT_CONFIG = """\
# dial-agent configuration. Every key is optional; missing keys use the
# defaults shown here. Restart the agent after editing.

# Serial port of the dial, or "auto" to find it by its USB id.
port = "auto"

# Fall back to Bluetooth LE when no dial is found on USB.
ble = true

[claude]
# Claude Code usage (session + weekly) from the endpoint its /usage screen
# reads. That endpoint is rate limited: keep the interval at minutes.
enabled = true
interval = 180     # seconds between polls

[sysstats]
# CPU / RAM / GPU load and temperatures.
enabled = true
interval = 2       # seconds between samples

[volume]
# Keep the Volume app in sync with the computer's output volume, and let
# the dial set it directly while on USB (no Bluetooth pairing needed).
enabled = true
interval = 1       # seconds between checks for changes made on the computer

[claude_code]
# Show whether Claude Code is working, finished, or waiting for you
# (needs the hooks from `dial-agent hooks install`, done by `install`).
enabled = true
# Put Claude Code's permission prompts on the dial: turn to Allow or Deny,
# press to answer. The terminal keeps its prompt; whichever answers first wins.
ask = true

[alerts]
# The dial beeps and shows a line on the watch face when a reading crosses
# one of these; 0 switches an alert off.
cpu_temp = 90          # degrees C
gpu_temp = 90          # degrees C
claude_session = 90    # percent of the 5h session limit

[update]
# Install new versions by itself: an agent installed from GitHub checks the
# branch it came from every 6 hours and restarts on the new code. A copy
# installed from a local checkout is never touched.
auto = true
"""


def config_dir() -> Path:
    """Per-user directory holding config.toml, state.json and the log."""
    override = os.environ.get("DIAL_AGENT_HOME")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_NAME


def config_path() -> Path:
    return config_dir() / "config.toml"


@dataclass
class SourceConfig:
    enabled: bool = True
    interval: float = 60.0

    @classmethod
    def from_dict(cls, d: dict, default_interval: float) -> "SourceConfig":
        return cls(
            enabled=bool(d.get("enabled", True)),
            interval=float(d.get("interval", default_interval)),
        )


@dataclass
class ClaudeCodeConfig(SourceConfig):
    ask: bool = True

    @classmethod
    def from_dict(cls, d: dict, default_interval: float) -> "ClaudeCodeConfig":
        base = SourceConfig.from_dict(d, default_interval)
        return cls(enabled=base.enabled, interval=base.interval, ask=bool(d.get("ask", True)))


@dataclass
class Config:
    port: str = "auto"
    ble: bool = True
    claude: SourceConfig = field(default_factory=lambda: SourceConfig(True, 180.0))
    sysstats: SourceConfig = field(default_factory=lambda: SourceConfig(True, 2.0))
    volume: SourceConfig = field(default_factory=lambda: SourceConfig(True, 1.0))
    claude_code: ClaudeCodeConfig = field(default_factory=lambda: ClaudeCodeConfig(True, 0.5))
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    update_auto: bool = True

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        return cls(
            port=str(d.get("port", "auto")) or "auto",
            ble=bool(d.get("ble", True)),
            claude=SourceConfig.from_dict(d.get("claude", {}), 180.0),
            sysstats=SourceConfig.from_dict(d.get("sysstats", {}), 2.0),
            volume=SourceConfig.from_dict(d.get("volume", {}), 1.0),
            claude_code=ClaudeCodeConfig.from_dict(d.get("claude_code", {}), 0.5),
            alerts=AlertsConfig.from_dict(d.get("alerts", {})),
            update_auto=bool(d.get("update", {}).get("auto", True)),
        )

    @classmethod
    def from_toml(cls, text: str) -> "Config":
        return cls.from_dict(tomllib.loads(text))


def ensure_config_file(path: Path | None = None) -> Path:
    """Write the default config if none exists yet; return its path."""
    path = path or config_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_CONFIG, encoding="utf-8")
    return path


def load_config(path: Path | None = None) -> Config:
    path = ensure_config_file(path)
    return Config.from_toml(path.read_text(encoding="utf-8"))
