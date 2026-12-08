# Dial Agent: one host process feeding every dial app

## Intent

Today the Claude Usage and PC Stats apps each need their own Python script
started by hand with a port argument (`claude_sender.py COM9`,
`sysstat_sender.py COM9`). The [phonebox](https://github.com/ersinkoc/phonebox)
project shows the model we want instead: a small agent on the computer that
starts at login, finds the device by itself, reconnects when it is unplugged,
and feeds every screen at once, so switching apps on the dial "just works".

This design brings that model to the M5Dial with as little machinery as the
two apps actually need, and clears out the demo code left over from the
original M5Stack port.

## Goals

- One `dial-agent` process serves both apps (and any future one) over one
  link. No per-app scripts, no port arguments.
- Starts at login on macOS, Windows and Linux with one command
  (`dial-agent install`), and stops with `dial-agent uninstall`.
- Finds the dial on USB by itself and reconnects after unplug/replug or a
  reflash. Falls back to BLE when no USB dial is present.
- Opening Claude Usage or PC Stats on the dial shows the last reading at
  once, with a visible "stale" marker if the feed has stopped.
- Settings live in one small config file with sane defaults; `dial-agent
  config` prints where it is and what it holds. `dial-agent status` shows
  what the running agent is doing.
- README and screenshots at the standard of phonebox's: quick start,
  architecture, troubleshooting.
- Remove code that is no longer part of the product.

## Non-goals

- A web settings page. Phonebox needs one for a 150-widget layout editor;
  two apps and four settings do not. (Anti-goal: adding an HTTP server,
  TLS, pairing keys.)
- Wi-Fi pull from the dial to the agent. The dial has ~116 KB free at the
  launcher and Wi-Fi needs ~50 KB of it; keeping the radio up for data is
  not affordable, and the dial sits on USB anyway.
- Changing the wire schema. The JSON lines stay as they are so the firmware
  parser does not change.
- Packaged binaries, code signing, Scoop/winget manifests. `uv tool install`
  from the repo is the install path.

## Constraints

- The dial's USB serial port is also the dev remote (`tools/dial_remote.py`,
  `~` lines). Only one process can hold the port on macOS, so the agent
  must be able to step aside for UI work.
- BLE is shared with the BLE Volume app, which re-dresses the one NimBLE
  advert as a HID keyboard. PC_LINK's BLE behaviour (advertise only while a
  data app is open) stays as is; the agent treats BLE as a fallback that
  connects when the dial advertises.
- Serial lines arrive whether or not a data app is open. Draining must
  happen every frame from every app, not only inside the two data apps,
  or the first reading after opening an app is a 2 s wait plus whatever
  overflowed.

## Approaches considered

1. **One always-on push agent over USB, BLE fallback (chosen).** The agent
   owns the port, polls each source on its own interval, and writes JSON
   lines. The firmware keeps the last reading per source and every app
   drains the serial buffer each frame. Smallest firmware change, no new
   radio use, matches how the dial is physically used.
2. **Dial pulls over Wi-Fi from a local HTTP agent (phonebox's Wi-Fi mode).**
   Clean decoupling and no cable, but the dial cannot afford a persistent
   Wi-Fi stack, and it would need mDNS discovery of the host. Rejected on
   RAM.
3. **Keep two scripts, add a launcher wrapper that starts both.** Cheapest,
   but each script still fights for the port, and none of the reconnect,
   discovery or status work gets done. Rejected: it does not deliver "just
   switch apps".

## Decisions

### Host agent (`tools/dial_agent/`, command `dial-agent`)

- Python package installed with `uv tool install .` (or `uv sync` for
  development). Console script `dial-agent` with subcommands:
  `run` (foreground), `install` / `uninstall` (login autostart), `status`,
  `config`, `pause` / `resume`.
- **Sources** are small classes with an interval and a `collect()` that
  returns a dict or `None`: `claude` (every 3 minutes; originally the rate-limit
  headers of a one-token message request, since 2026-12-08 the OAuth
  usage endpoint Claude Code's own /usage screen reads, because an
  enterprise seat's weekly limit is per model and absent from the
  headers; no fallback to the headers, a failed poll keeps the last
  reading; polled every 3 minutes with phonebox's Retry-After, back-off
  and refused-token rules, since the endpoint is rate limited) and `sysstats` (the existing
  psutil/NVML collection, 2 s). Each runs on its own thread and posts lines to one queue, so a slow
  API call never delays the stats feed.
- **USB discovery**: candidates are serial ports with Espressif's USB VID
  (0x303A). The agent sends `{"hello":1}` and accepts the first port that
  answers with an `"id":"m5dial"` line within a second. If none answers
  but exactly one candidate exists, it is used anyway (older firmware).
  The port can be pinned in the config.
- **Reconnect**: any serial error drops the link and rescans every 3 s.
- **BLE fallback**: when no USB dial is found for one scan round and
  `bleak` is installed, the agent scans for `M5DIAL-001` (10 s) and, if
  found, writes the same lines to the RX characteristic until the
  connection drops, then goes back to the USB scan. Disable with
  `ble = false`.
- **Stepping aside**: `dial-agent pause` creates a flag file; the running
  agent closes the port within a second and reopens on `resume` (or when
  the flag is removed). `dial_remote.py` does this automatically when the
  port is busy, so UI work needs no manual step.
- **Config** at `~/.config/dial-agent/config.toml` (Windows:
  `%APPDATA%\dial-agent\config.toml`), written with defaults on first run:
  `port = "auto"`, `ble = true`, `[claude] enabled / interval`,
  `[sysstats] enabled / interval`.
- **Status**: the agent writes `state.json` next to the config every few
  seconds (link, port, per-source last send and last error);
  `dial-agent status` prints it. A second `run` sees a live pid in it and
  refuses to start (phonebox uses a mutex): two agents take turns on the
  port and the stale one's readings win half the time.
- **Autostart**: macOS launchd agent plist in `~/Library/LaunchAgents`;
  Windows `.vbs` in the user's Startup folder that runs the agent hidden;
  Linux systemd user unit. All point at the resolved `dial-agent`
  executable path.
- **Logging**: stderr plus a small rotating log file next to the config.
- Tests with pytest for the pure parts: config defaults and loading, port
  candidate selection and the hello handshake (mocked serial), source
  payload shape, pause flag handling.

### Firmware

- `PC_LINK::poll()` is called from the HAL every frame (the same
  `Button::read()` hook the dev remote uses), not only inside the data
  apps, so the last reading is always current when an app opens.
- PC_LINK answers `{"hello":1}` with `{"id":"m5dial","fw":"<build date>"}`.
- Claude Usage and PC Stats no longer clear their data on open. They show
  the waiting panel only when nothing has arrived since boot; after that
  they keep the last reading on screen and show an "offline Xs" line when
  the feed is older than the staleness limit.
- Waiting panels say to run `dial-agent` instead of naming scripts.

### Cleanup

Deleted: `src/hal/arduino`, `src/hal/lvgl`, `src/hal/file_system`,
`src/apps/app_factory_test`, `utilities/adc_read`, `utilities/rgb`,
`utilities/ble_demo`, `utilities/wifi_common_test`, the six More menu demo
apps (LCD Test, RTC Clock, RFID Scan, WiFi Scan, BLE Server, Temp Demo),
`lib/rc522`, the LVGL demo stubs in the More menu, the factory-test build
flags and the matching `build_src_filter` lines, the RGB565 icons those
apps used, `tools/claude_sender.py`, `tools/sysstat_sender.py`, and the
PlatformIO placeholder `include/` and `test/` folders. The More menu keeps
Set Time, Internet Time, Deep Sleep and Power Off.

### Volume sync (added the same day)

The Volume app's number drifted from the computer's because BLE HID is
one-way: the host never reports its level, moves in sixteenths per key on
macOS rather than the dial's 2 % steps, and changes made on the computer
are invisible. Chosen fix (over "report only" and "HID only"): the agent
reports the host's output volume and mute state over the USB link
(`{"vol":44,"mute":0}` on change and every 5 s), and the dial sets the
volume through the agent (`{"setvol":N}`, `{"setmute":0|1}` back over the
same serial port) while that feed is fresh, falling back to HID keys
otherwise. Backends: osascript (macOS), pycaw (Windows), pactl (Linux).
The agent coalesces queued levels (last wins), replies with the level the
OS actually took, and discards a read that started before a set so a
stale report never overtakes the reply. The dial ignores host reports that
disagree with it for 300 ms after a command for the same reason. BLE stays
one-way: no commands over GATT.

### Claude Code session status (added the same day)

Phonebox shows the state of local coding sessions; on a dial that is the
most useful glance there is. Claude Code's hooks (`SessionStart`,
`UserPromptSubmit`, `Notification`, `Stop`, `SessionEnd`) run
`dial-agent event`, which writes one small state file per session; the
agent folds them (needs you > working > done, two-hour TTL) and sends
`{"cc":N,"ccp":"project"}` on change plus a heartbeat. The firmware's
GLANCE module beeps on the transitions that matter and feeds a one-line
status to the watch face eyebrow and the Claude screen header. Answering
permission prompts from the dial (phonebox does this from the phone) was
left out: it needs a blocking hook with a round trip to the dial and a
dial-side UI for it, which is a project of its own.

### Burn-rate forecast and alerts (added the same day)

Two more phonebox habits, both agent-side so the firmware stays dumb:

- The Claude source keeps a quarter hour of session readings and sends
  `"sb"`, the minutes until the session hits 100 % at that pace, or -1 when
  the reset comes first (the usual case). The Claude screen only changes
  when `sb >= 0`: the "resets in" line becomes "limit in 38m at this pace"
  in amber. A forecast that is always on screen would be noise; one that
  appears only when the limit will land first is a reason to slow down.
- `[alerts]` thresholds for CPU and GPU temperature and session usage.
  The agent sends `{"alert":"CPU hot: 92C"}` once per crossing (re-armed
  five units below the threshold); the dial beeps and shows the text on
  the watch face for a minute, above everything else. Alert kinds and
  wording live in the agent, so adding one is a Python change only.
  Rejected: per-app alert screens or a dial-side settings UI for the
  thresholds; the config file is enough.

## Left to the builder

- Exact layout of the "offline" marker on each app (it must not cover the
  hero number).
- Serial handshake timing and how many candidate ports to probe in
  parallel.
- Whether the Windows Startup `.vbs` can resolve `dial-agent.exe` from
  `uv tool`'s bin dir without a login shell (test on a Windows box).
