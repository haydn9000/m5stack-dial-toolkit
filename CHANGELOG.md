# Changelog

The agent's version is in `pyproject.toml`; `dial-agent --version` prints the installed one.
An agent installed from GitHub updates itself; a copy installed from a checkout upgrades with
`uv tool install . --force` and `dial-agent install`.

## Unreleased

- Watch face: a long alert or notify line wraps onto two small lines above the time instead of
  running into the usage rings.
- `dial-agent notify "Deploy finished"`: beep and show a line on the watch face from any script, CI job
  or cron entry, like a threshold alert.
- Answer Claude Code's permission prompts from the dial: the watch face shows what Claude wants to run
  or edit, turn clockwise for Allow or anticlockwise for Deny and press; hold leaves it to the terminal.
  A `PermissionRequest` hook is added by `dial-agent install` (`dial-agent hooks install` on an existing
  install, or the self-update does it); `ask = false` under `[claude_code]` turns it off.
- macOS: `dial-agent install` no longer reports success while leaving the agent stopped. launchd refuses a
  bootstrap for a moment after the old item is booted out, and the `launchctl load` fallback exits 0 even
  when it fails; the installer now retries the bootstrap and checks the agent is running before it answers.
- Watch face: the minutes no longer jump sideways when the colon blinks. The colon now dims to a ghost
  segment, like an LCD clock, instead of being swapped for a space (LovyanGFX draws a smooth font's
  space at its own width).
- Sound styles (More > Sounds > Style): Soft (quiet, low clicks; the new default), Neon (the previous
  sounds), Glitch, Synth and Arcade. Each plays a short demo while you choose; the style is remembered.
  The Sounds screen now has two settings: press for the next one, hold to save.
- Smooth (anti-aliased) fonts replace the pixel fonts in every app: Google Sans Flex SemiBold sized for
  reading at desk distance (12/15/18/24 px, with the middle dot and degree sign) and smooth DSEG7
  seven-segment digits for the time and the big readouts. `tools/gen_vlw_fonts.py` converts them. The
  boot title no longer pulls in a large bitmap font, which frees about 14% of flash.
- Sounds setting (More > Sounds): all sounds, alerts only (timer and pomodoro alarms, Claude needing
  you or finishing, dial-agent alerts; no clicks), or off. Remembered across reboots.
- A faint glow along the bottom of every app screen in the app's colour; the opening scan line lands in
  it. Apps no longer leave a frozen frame of that animation on screen when idle.
- Icons for every More menu row, and a tomato for Pomodoro.
- Watch face: Claude usage as two rings (the 5-hour session on the rim, the weekly limit inside it),
  coral, amber from 80% and red from 95%, plus the session % under the date and the time left at the
  current pace when the limit lands before the reset. Shown only while the reading is fresh. The
  seconds sit beside the time and the date is in capitals (`THU 17 DEC`).
- On Windows the agent restarted after a self-update showed a console window, and closing it stopped
  the agent. It now starts with a hidden console, like the login item.
- Claude Code status never reached the dial on Windows: Claude Code runs hooks through bash there,
  which ate the backslashes of the hook's `C:\Users\...\dial-agent.exe` path. Hooks now use a quoted
  forward-slash path, and the agent rewrites outdated hooks when it starts, so updates carry such fixes.
- The agent updates itself like phonebox: installed from GitHub (`uv tool install git+https://...`),
  it checks its branch every 6 hours, reinstalls with uv when a newer commit lands and restarts on it.
  `dial-agent update` checks now, `status` shows the commit and last check, `[update] auto = false`
  turns it off. Copies installed from a local checkout are left alone.
- `dial-agent install` wrote whichever `dial-agent` came first on `PATH` into the login item and the
  Claude Code hooks, e.g. a repo's `.venv` from a dev shell; it now uses the running install's own
  command.
- On Windows every `dial-agent install` added another set of Claude Code hooks instead of replacing
  them (the old ones were not recognised as the agent's), so each event ran the hook several times.
- On Windows the agent that `dial-agent install` starts right away could die silently a little later:
  it was a child of the terminal's job. It is now started through WMI, outside any job (the update
  helper too).
- CI on GitHub Actions: the agent's tests and lint on Linux and Windows, a smoke run of the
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
