# M5Stack Dial Toolkit

[![ci](https://github.com/haydn9000/m5stack-dial-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/haydn9000/m5stack-dial-toolkit/actions/workflows/ci.yml)

Turn the [M5Stack Dial](https://docs.m5stack.com/en/core/M5Dial) into a desk companion: a radar-sweep watch face, a Bluetooth volume knob, timers, and live **Claude Code usage** and **PC stats** fed by a small agent on your computer that just runs in the background.

<p align="center">
  <img src="img/m5stack-dial.jpg" alt="M5Stack Dial" width="360">
</p>

PlatformIO + Arduino firmware for the M5Dial v1.1 (ESP32-S3, 240×240 round display, rotary encoder, touch, RTC, buzzer) with a neon-cyberpunk UI, plus `dial-agent`, a Python host agent for macOS, Windows and Linux. MIT licensed. No cloud, no account, nothing leaves your machine except the one Anthropic API call that reads your own rate limits.

## What it does

**On the dial**

- **Watch face**: the home screen. A radar second-sweep with a phosphor trail circles the rim, `HH:MM` sits in the centre with the seconds beside it and the date (`THU 17 DEC`) below, and a turn flips to a date layer. Claude usage reads from across the desk: the 5-hour session fills a ring on the rim and the weekly limit a thinner ring inside it, Claude coral normally, amber from 80% and red from 95%, with the session % under the date (and the time left at the current pace, in amber, when the limit will land before the reset). The rings disappear when the agent goes quiet rather than show an old number. Boots straight into it.
- **Volume knob**: turn to adjust your computer's output volume, press to mute. On USB with the agent running it shows the computer's real level and sets it exactly, in sync with changes made on the computer. Without the agent it works as a Bluetooth HID knob.
- **Timer, stopwatch, pomodoro**: a countdown with a loud resonant alarm, a centisecond stopwatch, and focus/break cycles with session dots.
- **Brightness**: 0–100 %, remembered across reboots.
- **Internet time**: keeps the clock right over Wi-Fi (NTP), set up from your phone with a QR code. Shows how far the clock had drifted.
- **Sounds**: all sounds, alerts only (alarms and Claude, no clicks), or off, in one of five styles (Soft, the quiet default, Neon, Glitch, Synth, Arcade) with a demo of each; in the More menu, remembered across reboots.
- **More menu**: Set Time, Internet Time, Sounds, Deep Sleep, Power Off.

**From your computer** (via `dial-agent`)

- **Claude usage**: your Claude Code session (5 h) and weekly (7 d) usage with reset countdowns, read from the same login Claude Code uses. Per-model weekly limits on enterprise seats ("Weekly Fable") are shown as such.
- **PC stats**: CPU, RAM and GPU load with temperatures where the OS exposes them (NVIDIA via NVML, Apple silicon die sensors via IOKit, Windows CPU temperature via LibreHardwareMonitor).
- **Claude Code status**: whether Claude Code is working, finished, or waiting on you, right on the watch face, with a beep when it needs you. Fed by Claude Code's own hooks (installed by `dial-agent install`), so it works for every session on the computer.
- **Permission prompts on the dial**: when Claude Code asks to run a command or edit a file, the watch face shows what it wants ("Bash: git push origin main", the project) with a beep. Turn clockwise for Allow, anticlockwise for Deny, press to answer; hold to leave it to the terminal, which keeps its own prompt (whichever answers first wins). Off with `ask = false` under `[claude_code]`.
- **Notifications from scripts**: `dial-agent notify "Deploy finished"` beeps and shows the text on the watch face for a minute, the way a threshold alert does. Anything that can run a command can talk to the dial: a Makefile, CI, cron.
- **Volume sync**: the agent reports the computer's output volume and mute state to the dial and applies the levels the dial asks for, so the knob and the computer never drift (macOS via CoreAudio/AppleScript, Windows via pycaw, Linux via PulseAudio/PipeWire `pactl`).

The agent starts at login, finds the dial on USB by itself, reconnects when you unplug and replug it, and falls back to Bluetooth LE when there is no cable. Open an app on the dial and the data is already there.

## Screenshots

Captured from the device's frame buffer with `tools/dial_remote.py`.

| Launcher | Watch face | Date |
|:---:|:---:|:---:|
| <img src="img/screens/launcher.png" alt="Launcher with line icons around the ring" width="200"> | <img src="img/screens/watch-face.png" alt="SCOPE watch face with radar sweep" width="200"> | <img src="img/screens/watch-date.png" alt="Watch face date layer" width="200"> |

| Claude usage | PC stats | Waiting for the agent |
|:---:|:---:|:---:|
| <img src="img/screens/claude-usage.png" alt="Claude usage gauge with the per-model weekly row" width="200"> | <img src="img/screens/pc-stats.png" alt="PC stats rows" width="200"> | <img src="img/screens/pc-stats-waiting.png" alt="PC stats waiting for dial-agent" width="200"> |

| Claude Code status | Burn-rate warning | Alert |
|:---:|:---:|:---:|
| <img src="img/screens/watch-face-claude.png" alt="Watch face showing that a Claude Code session needs input" width="200"> | <img src="img/screens/claude-forecast.png" alt="Claude usage warning that the session limit lands in 38 minutes at the current pace" width="200"> | <img src="img/screens/watch-face-alert.png" alt="Watch face showing a CPU temperature alert" width="200"> |

| Permission prompt | Turned to Allow | `dial-agent notify` |
|:---:|:---:|:---:|
| <img src="img/screens/ask-open.png" alt="Watch face showing a Claude Code permission prompt: Bash: git push origin main, with Deny and Allow" width="200"> | <img src="img/screens/ask-allow.png" alt="The same prompt with Allow selected after a clockwise turn" width="200"> | <img src="img/screens/notify.png" alt="Watch face showing a line sent with dial-agent notify" width="200"> |

| Timer | Stopwatch | Pomodoro |
|:---:|:---:|:---:|
| <img src="img/screens/timer.png" alt="Countdown timer running" width="200"> | <img src="img/screens/stopwatch.png" alt="Stopwatch running" width="200"> | <img src="img/screens/pomodoro.png" alt="Pomodoro focus session" width="200"> |

| Volume | Brightness | More menu |
|:---:|:---:|:---:|
| <img src="img/screens/volume.png" alt="Volume knob in sync with the computer over USB" width="200"> | <img src="img/screens/brightness.png" alt="Brightness control" width="200"> | <img src="img/screens/more-menu.png" alt="More menu list" width="200"> |

| Internet time | Wi-Fi setup | Offline marker |
|:---:|:---:|:---:|
| <img src="img/screens/internet-time.png" alt="Internet time sync status" width="200"> | <img src="img/screens/wifi-setup.png" alt="Wi-Fi setup screen with QR code" width="200"> | <img src="img/screens/pc-stats-offline.png" alt="PC stats keeping the last reading after the agent stopped" width="200"> |

## Quick start

You need [PlatformIO](https://platformio.org/) to flash the firmware and [uv](https://docs.astral.sh/uv/) (or Python 3.11+) for the agent.

**1. Flash the dial** (plug it in over USB-C):

```bash
git clone https://github.com/haydn9000/m5stack-dial-toolkit.git
cd m5stack-dial-toolkit
pio run --target upload
```

**2. Install the agent and have it start at login:**

```bash
uv tool install git+https://github.com/haydn9000/m5stack-dial-toolkit
dial-agent install
```

That's it. The agent is now running and will come back at every login. Open **Claude** or **PC stats** on the dial and the figures appear. Installed from GitHub like this, it also keeps itself up to date (see [Updates](#updates)).

The **volume knob** needs nothing extra while the agent is running on USB: open Volume on the dial and it shows "USB  in sync". Away from the cable, pair it as a Bluetooth keyboard instead: open the Volume app and connect to `M5Dial Volume` from your computer's Bluetooth settings.

## The agent

`dial-agent` is one small process that collects every data source on its own schedule and writes compact JSON lines to the dial. The dial keeps the last reading per source, so switching between apps is instant, and a reading that stops updating is marked **offline** with its age rather than disappearing.

| Command | What it does |
|---|---|
| `dial-agent install` | Start now and at every login (launchd on macOS, Startup folder on Windows, systemd user unit on Linux), and install the Claude Code hooks. |
| `dial-agent uninstall` | Remove the login item. |
| `dial-agent status` | Which link is up, which port, when each source last succeeded, and any error. |
| `dial-agent update` | Check GitHub now and install a newer version (the running agent restarts on it). |
| `dial-agent run` | Run in the foreground with logs (`-v` for debug). Ctrl-C stops it. |
| `dial-agent config` | Print the config file and its path. |
| `dial-agent notify "Deploy finished"` | Beep and show the text on the watch face for a minute, from any script, CI job or cron entry (ASCII, 31 characters fit). |
| `dial-agent pause` / `resume` | Release the dial's serial port (for flashing or `dial_remote.py`) and take it back. |
| `dial-agent hooks install` / `uninstall` | Add or remove the Claude Code hooks that report session status (`install` / `uninstall` do this too). |

The link is two-way: the dial sends `{"setvol":N}` and `{"setmute":0|1}` back over the same serial port and the agent applies them, replying with the level the OS actually ended up at.

### How it finds the dial

1. **USB**: every serial port with Espressif's USB vendor id is probed with `{"hello":1}`; the dial answers `{"id":"m5dial","fw":"…"}` and wins. The port is rescanned every few seconds whenever the link is down, so unplugging, replugging or reflashing needs no restart. Pin a port in the config if you have several ESP32 boards attached.
2. **Bluetooth LE**: when nothing is on USB, the agent scans for `M5DIAL-001`, which the dial advertises while Claude Usage or PC Stats is open, and writes to it until the connection drops. It checks for a USB dial every 10 s meanwhile and switches back when one appears.

### Configuration

`dial-agent config` prints the file, created with defaults on first run:

| OS | Path |
|---|---|
| macOS / Linux | `~/.config/dial-agent/config.toml` |
| Windows | `%APPDATA%\dial-agent\config.toml` |

```toml
port = "auto"      # or a fixed port such as "COM3" / "/dev/cu.usbmodem1234"
ble = true         # fall back to Bluetooth LE when no USB dial is found

[claude]
enabled = true
interval = 180     # seconds between usage polls (the endpoint is rate limited)

[claude_code]
enabled = true     # session status from Claude Code's hooks
ask = true         # permission prompts on the dial: turn to Allow / Deny, press

[sysstats]
enabled = true
interval = 2       # seconds between samples

[volume]
enabled = true
interval = 1       # seconds between checks for changes made on the computer

[alerts]
cpu_temp = 90          # degrees C; 0 switches an alert off
gpu_temp = 90
claude_session = 90    # percent of the 5 h session limit

[update]
auto = true            # install new versions from GitHub by itself
```

Restart the agent after editing (`dial-agent install` again, or Ctrl-C and `dial-agent run`). The log lives next to the config as `agent.log`.

### Updates

Like phonebox, the agent updates itself. One installed from GitHub (`uv tool install git+https://…`) remembers the branch and commit it was built from; a minute after it starts and then every 6 hours (15 minutes after a failed check) it asks GitHub for that branch's newest commit. When `main` has moved on, it reinstalls with `uv tool install --force` and restarts on the new code, so merged changes reach every computer within hours without touching it. `dial-agent status` shows the commit it runs and when it last checked; `dial-agent update` checks right away; `auto = false` under `[update]` keeps it to reporting.

A copy installed from a local checkout (`uv tool install .`) or run with `uv run` is a development copy and never updates itself. To switch one to GitHub: `uv tool install --force git+https://github.com/haydn9000/m5stack-dial-toolkit` and `dial-agent install`.

### Data sources

- **Claude usage** asks the same usage endpoint Claude Code's `/usage` screen does, with Claude Code's own OAuth token (`~/.claude/.credentials.json`, or the macOS Keychain item Claude Code stores). Sign in to Claude Code once and it works; the poll is one GET every 3 minutes and uses no tokens. Like phonebox, the agent obeys a Retry-After from that endpoint (5 minutes when it gives none), backs off up to 15 minutes on repeated failures, and does not resend a sign-in Anthropic refused until Claude Code has refreshed it (the token is only read here, never refreshed). Enterprise seats often have a per-model weekly limit instead of the plain one; the agent sends the busiest weekly limit and its model name, so the dial's weekly row reads "WEEK / FABLE". If a poll fails the dial keeps its last reading and `dial-agent status` shows the error. The agent also measures the pace over the last quarter hour: when the session would hit its limit before the reset, the Claude screen swaps "resets in 2h 14m" for "limit in 38m at this pace" in amber.
- **Alerts** fire when CPU or GPU temperature or the Claude session usage crosses the thresholds in `[alerts]`: the dial beeps and the watch face shows the reason ("CPU hot: 92C") for a minute. Each alert fires once and re-arms after the value has dropped five units below its threshold, so a reading hovering at the limit does not nag.
- **Claude Code status** comes from hooks in `~/.claude/settings.json` (`SessionStart`, `UserPromptSubmit`, `Notification`, `Stop`, `SessionEnd`) that run `dial-agent event`, which writes one small file per session in the agent's config dir. The agent folds those into one state (needs you > working > done) and the dial shows it: the watch face eyebrow says "Claude needs you" / "Claude is working" / "Claude is done", the Claude screen's header says "WORKING" / "NEEDS YOU" / "DONE", and the dial beeps once when Claude gets blocked on you and once when it finishes a turn. Sessions quiet for two hours are forgotten. A `PermissionRequest` hook (60 s timeout) is the same command: it writes an ask file, the agent relays it to the dial and waits for the turn-and-press, and the hook returns Claude Code's allow/deny decision; no answer within 50 s, or a hold on the dial, leaves the terminal's prompt in charge. An ask whose hook process has gone (answered in the terminal, cancelled) disappears from the dial.
- **Volume** reads and sets the default output device: `osascript` on macOS, `pycaw` on Windows, `pactl` on Linux. Changes are reported when they happen and every 5 s as a heartbeat; the Volume app treats a feed older than 12 s as "no agent" and falls back to Bluetooth HID.
- **PC stats** uses `psutil` for CPU and RAM. GPU load and temperature come from NVML on NVIDIA cards and from IOKit on Apple silicon. On Apple silicon both temperatures come from the SoC's die sensors, read through IOKit's HID thermal services without root (the M1 family names its CPU and GPU sensors; on M2 and later the lower-numbered die sensors sit in the CPU clusters and the higher-numbered ones in the GPU area, and the agent averages each group, which matches what phonebox shows within about half a degree). CPU temperature comes from Linux sensors directly; on Windows it needs [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) running with its WMI provider enabled, otherwise the dial just omits it.

### Troubleshooting

- **"Waiting for data" on the dial**: run `dial-agent status`. `link: searching` means no port with Espressif's vendor id was found: check the cable carries data, and on Windows that the USB serial driver installed. `claude … error: …` means the API poll failed; the message says why (no login, token rejected, no network).
- **Weekly usage shows 0% but Claude Code's `/usage` shows a number**: the agent is an old copy. `dial-agent status` shows the commit it runs; `dial-agent update` brings a GitHub install up to date. A copy installed from a checkout needs `git pull`, `uv tool install . --force` and `dial-agent install` again, which restarts the login item on the new code.
- **"another dial-agent is already running"**: only one agent can hold the dial's port, so `dial-agent run` refuses to start next to the login item. `dial-agent uninstall` stops that one, or use `dial-agent install` to restart it after an upgrade.
- **Flashing fails with "port busy"**: `dial-agent pause`, flash, `dial-agent resume`. (`tools/dial_remote.py` pauses and resumes the agent by itself.)
- **BLE never connects**: the dial only advertises for the agent while Claude Usage or PC Stats is open, and not while the Volume app is open, which uses the same radio as a keyboard.
- **Volume says "Waiting for computer" on USB**: `dial-agent status` should list a `volume` source; on Linux it needs `pactl`, on Windows `pycaw` (installed with the agent). Over BLE the volume is one-way (HID keys), so the number on the dial is an estimate there.
- **Windows shows a console window at login**: the Startup item runs the agent hidden through a `.vbs` wrapper; if you installed the agent with something other than `uv tool install`, check that `dial-agent` resolves on `PATH` from a fresh shell.

## Keeping time

The firmware seeds the RTC from the build's timestamp only if its current time is implausible, such as on a brand-new device or after a full power loss with no backup battery. Once the RTC holds a plausible time, reflashing never overwrites it. You can fine-tune it in **More → Set Time**, or let **Internet Time** do it for you:

1. Open **More → Internet Time** and press **Set up Wi-Fi**.
2. Scan the QR code with your phone (or join the `M5Dial-Setup` network). The setup page opens by itself; if it doesn't, browse to `192.168.4.1`.
3. Pick your network, enter the password, check the time zone (preselected from your phone), and save.

The dial then syncs at boot and every 6 hours, turning Wi-Fi off in between. The watch face shows when it last synced, and Internet Time shows how fast or slow the clock runs. It shows "Clock had lost power" instead if the RTC's oscillator stopped.

The RTC (PCF8563) draws its power straight from the `VBAT_IN` rail, the same rail as the board's LiPo battery input, with **no separate backup cell fitted by default**, so unplugging external power resets the clock. To keep time while unplugged, plug a small 3.7 V single-cell LiPo (JST-1.25 2-pin, matching the socket's polarity marking) into the onboard battery socket. The charge circuit tops it off whenever USB/DC power is present.

## Deep sleep vs. power off

**Deep Sleep** blanks the screen and drops into a low-power ESP32 deep sleep, on battery or USB alike. Tap the touchscreen to wake it; waking is a full reboot and the watch face reappears with the correct time.

**Power Off** tries to cut all power, and falls back to the same deep sleep when that is not possible (on USB/DC, where software cannot cut power on this board). **On battery alone, Power Off is a one-way trip**: neither the touchscreen nor the button brings it back, only reconnecting USB/DC. Stick to Deep Sleep unless you specifically want that lower-draw state.

## Hardware

| Component | Detail |
|---|---|
| MCU | ESP32-S3 (M5StampS3, 8 MB flash, no PSRAM) |
| Display | GC9A01 240×240 round SPI LCD |
| Input | Rotary encoder + push button, FT3267 capacitive touch |
| Extras | PCF8563 RTC, buzzer, WS1850S RFID (unused) |

### 3D printed stand

An angled desk stand with a pen holder and USB passthrough, designed for the M5Dial: [M5Stack Dial Angled Desk Stand with Pen Holder & USB](https://www.printables.com/model/1758751-m5stack-dial-angled-desk-stand-with-pen-holder-usb) on Printables.

<p align="center">
  <img src="img/3d-printed-case.jpg" alt="3D printed angled desk stand for the M5Stack Dial" width="360">
</p>

## Development

```bash
pio run                      # build
pio run --target upload      # build + flash
pio device monitor           # serial log

uv sync --all-groups         # agent dev environment
uv run ruff check tools      # lint
uv run pytest                # agent tests (incl. docs-vs-code checks)
uv run dial-agent run -v     # agent in the foreground, debug logging
```

The firmware is built with the espressif32 **6.x** platform (Arduino core 2.0.x), pinned in `platformio.ini`; the 3.x core dropped the legacy drivers it uses.

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the lint and tests on Linux and Windows (macOS is tested by hand: GitHub's Mac runners were too scarce to gate on), smoke-runs the installed command, and builds the firmware; the built `firmware.bin` is attached to each run as an artifact. [CONTRIBUTING.md](CONTRIBUTING.md) has the house rules, [CHANGELOG.md](CHANGELOG.md) what changed.

**Screenshots and remote control**: with `-DDEV_REMOTE_ENABLE` (on by default) the dial takes commands over USB serial:

```bash
uv run python tools/dial_remote.py /dev/cu.usbmodem1234 "turn 1" "press 100" "shot out.png"
```

`turn N` moves the encoder, `press MS` holds the button (1000 = long press), `shot FILE` saves the frame buffer as a round PNG, `listen SECS` prints what the dial sends back, `mem` / `ble` / `boot` report heap, Bluetooth and boot state. It pauses a running `dial-agent` for the duration and resumes it afterwards.

### Project structure

```
src/
├── main.cpp                   # setup()/loop(); registers PC_LINK::poll as the per-frame hook
├── hal/                       # display, touch, encoder, RTC, buzzer, power, dev remote, frame hook
└── apps/                      # MOONCAKE app framework
    ├── launcher/              # 9-icon ring menu (Tabler line icons)
    ├── app_*/                 # one folder per app
    └── utilities/
        ├── pc_link/           # host data channel: USB serial + BLE, JSON line parser, hello handshake
        ├── time_sync/         # Wi-Fi + SNTP background sync, captive-portal setup
        ├── cyber_ui/          # shared neon HUD drawing helpers
        └── smooth_menu/       # animated menu library
tools/
├── dial_agent/                # the host agent (Python package, `dial-agent` command)
├── tests/                     # agent tests (pytest); test_docs.py checks README/CHANGELOG against the code
├── dial_remote.py             # screenshots + remote control over USB serial
└── gen_tabler_icons.py        # regenerates the launcher glyphs from tools/icon_src
docs/superpowers/specs/        # design notes
```

### Wire format

One JSON object per line, newline-terminated, written to the dial's USB serial port (115200 baud, cosmetic on native USB) or to BLE service `4d354449-414c-0000-0000-000000000001`, characteristic `…0002`:

```json
{"cpu":42,"ct":58,"ram":68,"rb":"8.2/16GB","gpu":15,"gt":61,"gn":"NVIDIA GeForce RTX 4070","ok":true}
{"s":45,"sr":142,"w":67,"wr":2580,"wn":"","st":"allowed","srt":"Resets 3:50pm (EDT)","wrt":"Resets May 18, 8pm (EDT)","sb":-1,"ok":true}
                                    wn: model of a scoped weekly limit ("Fable"), "" for the plain weekly
                                    sb: minutes to the session limit at the current pace, -1 = reset comes first
{"vol":44,"mute":0}                 host output volume (on change + every 5 s)
{"cc":2,"ccp":"my-project"}         Claude Code: 0 none, 1 done, 2 working, 3 needs you
{"ask":"Bash: git push","aid":7,"ap":"my-project"}   a permission prompt (every 2 s while open; "" = closed)
{"alert":"CPU hot: 92C"}            threshold alert: beep + watch face line for 60 s
{"hello":1}                         → dial replies {"id":"m5dial","fw":"Dec  7 2026"}
```

Dial to host, same port:

```json
{"setvol":46}
{"setmute":1}
{"answer":"allow","aid":7}          the dial's decision on a permission prompt ("allow" / "deny")
```

Anything that speaks this can feed the dial; the agent is just the batteries-included way.

## Credits

Based on M5Stack's [M5Dial-UserDemo](https://github.com/m5stack/M5Dial-UserDemo) and the [MOONCAKE](https://github.com/Forairaaaaa/mooncake) app framework by Forairaaaaa. Launcher and menu icons are [Tabler Icons](https://tabler.io/icons) (MIT); the Pomodoro tomato is drawn in the same style. Text is set in [Google Sans Flex](https://github.com/googlefonts/googlesans-flex) and the seven-segment readouts in [DSEG7 Classic](https://github.com/keshikan/DSEG) by keshikan, both under the SIL Open Font License (`tools/font_src/*/OFL.txt`) and converted to smooth fonts by `tools/gen_vlw_fonts.py`. Google Sans is a trademark of Google LLC; this project is not affiliated with Google. The host-agent model takes after [phonebox](https://github.com/ersinkoc/phonebox).
