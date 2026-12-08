"""Threshold alerts: one {"alert":"CPU hot: 92C"} line to the dial when a
reading crosses its limit, then nothing more until it has come back down
(hysteresis), so a value hovering at the limit does not beep every poll.

Thresholds come from the [alerts] section of the config; 0 switches one
off. The text is ASCII only: the dial's fonts have no degree sign."""
from __future__ import annotations

from dataclasses import dataclass

# How far a value must fall back below its threshold before the alert can
# fire again.
RE_ARM_MARGIN = 5


@dataclass
class AlertsConfig:
    cpu_temp: int = 90          # degrees C, 0 = off
    gpu_temp: int = 90
    claude_session: int = 90    # percent of the 5 h session limit, 0 = off

    @classmethod
    def from_dict(cls, d: dict) -> "AlertsConfig":
        return cls(
            cpu_temp=int(d.get("cpu_temp", 90)),
            gpu_temp=int(d.get("gpu_temp", 90)),
            claude_session=int(d.get("claude_session", 90)),
        )


# (source name, payload key, config field, message format)
RULES = [
    ("sysstats", "ct", "cpu_temp", "CPU hot: {}C"),
    ("sysstats", "gt", "gpu_temp", "GPU hot: {}C"),
    ("claude", "s", "claude_session", "Claude session at {}%"),
]


class Alerts:
    def __init__(self, config: AlertsConfig | None = None):
        self.config = config or AlertsConfig()
        self._fired: set[str] = set()

    def check(self, source: str, payload: dict) -> list[str]:
        """Messages to send for this payload (usually none)."""
        out: list[str] = []
        for src, key, field, fmt in RULES:
            if src != source:
                continue
            limit = getattr(self.config, field)
            value = payload.get(key)
            if not limit or not isinstance(value, (int, float)) or value < 0:
                continue
            if value >= limit and key not in self._fired:
                self._fired.add(key)
                out.append(fmt.format(int(value)))
            elif value < limit - RE_ARM_MARGIN:
                self._fired.discard(key)
        return out
