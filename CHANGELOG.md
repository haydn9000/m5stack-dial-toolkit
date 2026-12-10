# Changelog

The agent's version is in `pyproject.toml`; `dial-agent --version` prints the installed one.
Upgrade with `uv tool install . --force` and `dial-agent install`.

## Unreleased

- CI on GitHub Actions: the agent's tests and lint on macOS, Windows and Linux, a smoke run of the
  installed command, the docs-vs-code checks, and a PlatformIO firmware build whose binaries are kept as
  a workflow artifact. Dependabot keeps the pinned actions and Python packages current.
- `tools/tests/test_docs.py` fails when the README's wire format, config example or this changelog
  drift from the code.
- CONTRIBUTING.md, a pull request template and `.editorconfig`.

## 0.2.0 (2026-12-08)

- `dial-agent` replaces the per-app sender scripts: one background process that finds the dial on USB,
  reconnects after unplug or reflash, falls back to BLE, starts at login (`dial-agent install`), and
  steps aside for `dial_remote.py`. Config in `~/.config/dial-agent/config.toml`, `status`, `pause`.
- Claude usage from the OAuth usage endpoint Claude Code's own /usage screen reads, so an enterprise
  seat's per-model weekly limit shows ("WEEK / FABLE"); phonebox's polling manners (3 min, Retry-After,
  back-off, refused token) and a guard against two agents sharing the port.
- Claude Code session status (working / done / needs you) on the watch face and the Claude screen,
  from hooks that `dial-agent install` adds to `~/.claude/settings.json`.
- Burn-rate forecast ("limit in 38m at this pace") and `[alerts]` thresholds for CPU/GPU temperature
  and session usage, with a beep and a watch face line.
- Two-way volume sync over USB: the Volume app shows the computer's real level and sets it through
  the agent; BLE HID keys remain the fallback.
- Apple silicon CPU/GPU temperatures without root; Windows support (WMI, pycaw, Startup folder).
- Firmware: the host link is drained every frame of every app, data apps keep their last reading with
  an offline marker, demo apps from the original M5Stack port removed.
