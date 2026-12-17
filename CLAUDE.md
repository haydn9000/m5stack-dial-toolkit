# CLAUDE.md — M5Stack Dial Toolkit

Context for AI assistants working on this project.

## Project Overview

A PlatformIO + Arduino firmware for the **M5Stack Dial v1.1** (started as a port of the official [M5Dial-UserDemo](https://github.com/m5stack/M5Dial-UserDemo); the original demo apps have since been removed) plus `dial-agent`, a Python host agent (`tools/dial_agent/`, command `dial-agent`) that feeds the Claude Usage and PC Stats apps over USB serial or BLE. The M5Dial is an ESP32-S3 based rotary encoder device with a 240×240 round GC9A01 display, FT3267 touchpad, PCF8563 RTC, buzzer, and a built-in WS1850S RFID reader (unused).

Design notes live in `docs/superpowers/specs/`; the agent's is `2026-12-07-dial-agent-design.md`.

## Build Commands

```bash
# Build
pio run

# Build + Upload
pio run --target upload

# Monitor serial output
pio device monitor

# Host agent (Python 3.11+, uv)
uv sync --all-groups          # dev environment
uv run ruff check tools       # lint (CI runs it)
uv run pytest                 # agent tests (tools/tests/); test_docs.py checks README wire format / config example / CHANGELOG against the code
uv run dial-agent run -v      # foreground with debug logs
uv tool install .             # install the `dial-agent` command globally
dial-agent install            # run now + at login (launchd / Startup folder / systemd --user)
dial-agent status | config | pause | resume | uninstall
```

CI (`.github/workflows/ci.yml`, SHA-pinned actions kept current by Dependabot) runs ruff + pytest + `dial-agent --version`/`config` on ubuntu and windows (macOS runners queued for 10-20 min or dropped jobs, and the agent is tested on this Mac by hand; the ruleset on main requires the ubuntu, windows and firmware checks) and `pio run` on ubuntu with the platform cached; firmware binaries are a workflow artifact. Keep `CHANGELOG.md` → Unreleased updated for user-visible changes; bumping the version needs a dated `## x.y.z (YYYY-MM-DD)` heading there.

The platform is pinned to `espressif32 @ ^6.9.0` (Arduino core 2.0.x / IDF 4.4). The 3.x core (platform 50+/9.x) drops the legacy `driver/pcnt.h` and i2c drivers this code uses, so an unpinned build fails on a fresh machine.

## Hardware: M5Stack Dial v1.1

| Component | Details |
|---|---|
| MCU | ESP32-S3 (StampS3), 8MB flash, **no PSRAM** — the boot log's "PSRAM ID read error" is expected. ~320KB internal RAM: the 240×240 canvas takes 115KB and NimBLE (PC_LINK, up from boot) a big share, leaving ~116KB at the launcher; WiFi (TIME_SYNC) needs ~50KB of that, so avoid caching large sprites (check with `tools/dial_remote.py PORT mem`) |
| Display | GC9A01 240×240 round SPI LCD (pins: MOSI=5, SCLK=6, DC=4, CS=7, RST=8, BL=9) |
| Touchpad | FT3267 I2C (SDA=11, SCL=12, INT=14) |
| Encoder A/B | GPIO 41, 40 |
| Button (encoder press) | GPIO 42 |
| Buzzer | GPIO 3 |
| Power hold | GPIO 46 |
| Grove I2C | SDA=13, SCL=15 |
| RTC | PCF8563 on I2C_NUM_0 |
| RFID | WS1850S (MFRC522-compatible) on I2C_NUM_0 |

Pin definitions are in `src/hal/hal_common_define.h`.

**Power circuit notes** (confirmed against the official schematic and M5Stack's docs):
- `HOLD` (GPIO46) only actually cuts board power when running off battery with no external USB/DC connected — pulling it low while powered externally has no effect; the system just keeps running. `HAL::deepSleep()` (see below) deliberately never pulls it low anymore: testing on a real unit found that a `HOLD=0` cutoff on battery alone is unrecoverable except by reconnecting external power (no confirmed hardware path from the WAKE button back into the power-hold circuit once everything is unpowered).
- The RTC (PCF8563) draws power from the `VBAT_IN` rail — the same rail as the board's LiPo battery input (1.25mm-2P JST socket, 3.7V single-cell) — independent of the ESP32's own power/sleep state. No backup cell is fitted by default, so the RTC only keeps time across a full unplug if a LiPo is installed.
- ESP32-S3 deep-sleep wake sources (`ext0`/`ext1`) are restricted to GPIO0-21. The physical WAKE/encoder button is GPIO42 — outside that range — so it **cannot** wake the chip from true deep sleep; only the touch interrupt pin (`HAL_PIN_TP_INT` = 14) can be used for that purpose on this board.
- Because GPIO46 is outside that same GPIO0-21 RTC domain, its driven level is **not** preserved across deep sleep by default — it silently resets to its default (effectively low) the instant `esp_deep_sleep_start()` runs, unless `gpio_hold_en()` + `gpio_deep_sleep_hold_en()` are called first (`HAL::deepSleep()` does this; released again by `gpio_hold_dis()` in `powerOn()` on the next boot). Missing this made the board go fully unpowered on battery the instant it tried to sleep — indistinguishable from a hard cutoff, and nothing could wake it — while being invisible on USB, since external power keeps the rail up regardless of what GPIO46 is doing.

## Source Structure

```
src/
├── main.cpp                        # Arduino setup()/loop() entry point
├── hal/                            # Hardware abstraction layer
│   ├── hal.h / hal.cpp             # Main HAL class
│   ├── hal_common_define.h         # Pin definitions
│   ├── display/hal_display.hpp     # LovyanGFX LGFX_StampRing class (GC9A01)
│   ├── buzzer/hal_buzzer.hpp       # Buzzer (wraps Arduino tone())
│   ├── tp/hal_tp.hpp               # FT3267 touchpad driver
│   ├── rtc/hal_rtc.hpp             # PCF8563 RTC driver
│   └── utils/
│       ├── ESP32Encoder/           # Encoder with wasMoved()/getDirection() API; resetMoved() drops turns made inside an app (launcher/More menu call it when an app closes)
│       ├── Button/                 # Debounced button with callback support; read() also runs DEV_REMOTE::poll() and FRAME_HOOK::run()
│       ├── dev_remote/             # -DDEV_REMOTE_ENABLE: USB-serial screenshots + virtual turns/presses for UI work (host: tools/dial_remote.py)
│       └── frame_hook/             # One function called every frame of every app (main.cpp points it at PC_LINK::poll)
└── apps/                           # MOONCAKE app framework
    ├── app.h                       # APP_BASE lifecycle base class
    ├── common_define.h             # Shared macros (_log, _canvas_update, etc.)
    ├── launcher/                   # Main launcher with circular icon menu
    ├── app_watchface/              # Cyberpunk "SCOPE" watch face — main launcher home (index 0). Radar second-sweep + phosphor trail; turn=toggle date layer, press=back to time, hold=exit. HH:MM (Font7) with the seconds beside it in FONT_LABEL. Claude usage from PC_LINK::claudeUsage, only while fresh(claudeUsageAtMs, 90s): wf_usage_rings() = session ring on the rim over the ticks (SESSION_R0/R1, no track) + weekly ring inside it (WEEK_R0/R1, dim track), CLAUDE_CORAL / AMBER >= 80 / RED >= 95; wf_usage_number() = session % (FONT_LABEL, coral) under the date + "2h32m" pace (FONT_BODY, amber) when sb >= 0 and it fits. Text keeps inside CLEAR_R via _clear_width(); the eyebrow is FONT_BODY at y 70. Designed for reading at ~45 cm: text that matters is >= 15 px, the level is carried by ring colour/length. RTC is only reseeded from the build timestamp when its current time is implausible (hal.cpp::_rtc_seed_if_needed) — fresh device or time lost after a full power loss with no backup battery. Reflashing never overwrites an already-plausible time, including reflashing a newer build.
    ├── app_set_time/               # On-device RTC setter (turn=adjust field, press=next field, hold=save+exit); cyber-styled with a FONT_SEG value + field progress ring. Saving calls TIME_SYNC::forgetSyncPoint() so a hand-set clock doesn't skew the drift rate
    ├── app_time_sync/              # "Internet Time" (More menu): sync status, measured drift / power-loss flag, Sync now, and Wi-Fi setup via a QR code + phone captive portal
    ├── app_set_brightness/         # Brightness control app
    ├── app_claude_usage/           # Claude Usage (launcher): session ring + weekly bar from PC_LINK; keeps the last reading, header becomes "OFFLINE 2m" past 90s; redraws on a usage version change *and* when GLANCE::claudeState() changes (the header shows it), else a state change would wait for the next 3-min poll
    ├── app_pc_stats/               # PC Stats (launcher): CPU/RAM/GPU rows from PC_LINK; keeps the last reading, title becomes "Offline 12s" past 6s
    ├── app_ble_volume/             # Volume knob. USB mode (PC_LINK::hostLinked(): dial-agent reported the host volume < 12s ago): shows the host's real level, turn sends {"setvol":N} / press {"setmute":0|1} via PC_LINK::sendLine(), host reports are adopted when their version changes (ignored for 300ms after a command if they disagree, to hide in-flight stale ones). BLE HID fallback otherwise (encoder=vol keys, button=mute; local estimate; first power-on starts at 0/muted)
    ├── app_stopwatch/              # Cyberpunk stopwatch (press=start/pause, turn=reset, hold=exit)
    ├── app_timer/                  # Cyberpunk countdown timer with loud resonant end alarm
    ├── app_pomodoro/               # Cyberpunk pomodoro (focus/break cycles, 4 session dots)
    ├── app_more_menu/              # Scrollable "more" menu (deep sleep, power off, etc.) — centred list, selected row in a fixed highlight pill
    ├── app_sounds/                 # Sounds (More menu): two fields, which sounds (All / Alerts only / Off) and style (BUZZER::Style); turn = change (applied live, style plays buzz.demo()), press = next field, hold = save to NVS "sound" / "sound_style"
    ├── app_template/               # Blank template for new apps
    └── utilities/
        ├── smooth_menu/            # Animated menu library (Simple_Menu)
        ├── cyber_ui/               # Shared neon-cyberpunk HUD helpers used by every main-screen app. Palette (CYAN/AMBER=yellow/MAGENTA/RED/GREEN on near-black BG); type scale FONT_SMALL/BODY/LABEL/VALUE = smooth Google Sans Flex SemiBold 12/15/18/24, FONT_TITLE 36 (boot splash), FONT_SEG = smooth DSEG7 Classic Bold 44 for the seven-segment readouts (digits : . - space only) (VLW, loaded once in cyber_ui_fonts.cpp, data in cyber_ui/fonts/ generated by tools/gen_vlw_fonts.py; falls back to bitmap DejaVu / Font7 if a load fails); background(c, accent) = ground + baseGlow() (faint accent band at the bottom, GLOW_Y, on every HUD screen; the boot-in sweep lands in it) + text() helper (readability rule: no Font0 for content, sentence-case labels; 12 px only for text read in hand, e.g. hints); hudChrome(name, state, accent, bootMs, live) = plain ground + header with yellow underline + "● State" line (dot pulses while live); progressRing (60 pips + rim); bigTime (FONT_SEG); hint() (two stacked lines split on a run of spaces, e.g. "Press to pause   Hold to exit"); boot-in "decrypt" (scrambleTime + scanlineSweep + bootProgress, BOOT_MS; apps redraw while bootSettling(), BOOT_MS + 80, so an idle screen never keeps a mid-sweep frame). No scanlines / chromatic shadows — they cost legibility.
        ├── time_sync/              # TIME_SYNC: background WiFi+SNTP task that keeps the RTC on internet time (boot, every 6h, retry 15min, requestSync()); records drift / drift rate / RTC VL power-loss flag in NVS; captive-portal setup AP "M5Dial-Setup"; RadioLock shares the radio with WiFi Scan
        ├── glance/                 # GLANCE: Claude Code session state from PC_LINK (claudeCode, live < 12s) → beeps on transitions (fxAlarm on needs-you, fxComplete on working→done; polled from the frame hook in main.cpp) and the one-line eyebrow() (watch face, "Claude is working") / headline() (Claude screen header, just "WORKING" / "NEEDS YOU" / "DONE": only ~125 px are clear under the ring there, so no project name) they draw. Also dial-agent's threshold alerts (PC_LINK::alert, {"alert":"CPU hot: 92C"}): fxAlarm on each new alertVersion, eyebrow() shows the text in red for ALERT_SHOW_MS (60s); urgent() = alert or needs-you, the watch face's top priority
        ├── pc_link/                # PC_LINK: host data channel (USB serial + BLE GATT), JSON line parser, {"hello":1} handshake reply, per-source data + version + timestamp (claudeUsage / pcStats / hostVolume), sendLine() for dial→host JSON, hostLinked()
        └── gui_base/               # GUI_Base class with common drawing helpers (MoreMenu::_run_app uses it for sub-apps with a GUI)
tools/
├── dial_agent/                     # Host agent package: cli.py (subcommands), config.py (~/.config/dial-agent/config.toml), state.py (state.json + pause flag), link.py (USB discovery/handshake/reconnect, BLE fallback, main loop incl. dial→host commands), claude_code.py (hook payload → per-session state files in <config>/events, folded by current_state(); install_hooks()/uninstall_hooks() edit ~/.claude/settings.json, entries recognised by their "dial-agent event" command), alerts.py ([alerts] thresholds cpu_temp/gpu_temp/claude_session, 0 = off; Alerts.check(source, payload) in run_source() posts {"alert":"..."} once per crossing, re-armed 5 units below the threshold; ASCII only: encode() escapes non-ASCII as \uXXXX, which the dial's parser does not decode), sources/ (claude.py = GET api.anthropic.com/api/oauth/usage with Claude Code's OAuth token, same as its /usage screen and phonebox; `limits[]` is the authority: group "session" + the busiest group "weekly" entry (enterprise seats have `seven_day: null` and a per-model "weekly_scoped" entry → "wn":"Fable"), the old one-token message request + rate-limit headers was dropped: it carries no weekly on such seats, and a fallback to it sent a misleading 0% once; polled every 180s like phonebox with its ClaudeDelay rules (next_delay(): 429/503 → Retry-After+5s with a 5 min floor, other failures → 1,2,4..15 min back-off, 401 → the token's fingerprint is remembered and not resent until load_token() returns a different one, rechecked every 60s; Source.delay() is what run_source() sleeps on, and repeated identical errors are logged once), incl. Pace = "sb" burn-rate forecast over the last 15 min, -1 unless the limit lands before the reset, claude_code.py relays {"cc","ccp"}, sysstats.py, mac_sensors.py = Apple silicon temperatures via IOKit HID thermal services with ctypes (no root). M1: named pACC/eACC (CPU) and GPU sensors, averaged. M2+: "PMU tdie1..N" die sensors sorted by index, CPU = mean of the first 4/7, GPU = mean of the rest (8+6 on M5 Pro; verified against phonebox's /api/state on this Mac to ~0.5°C), 3-sample rolling average, volume.py with Mac/Windows/Linux backends), autostart.py (login item; own_entrypoint() = this install's launcher from its uv-receipt.toml, never `which`), updater.py (self-update of a git install: direct_url.json gives repo/ref/commit, GitHub commits API every 6h, POSIX: `uv tool install --force` in place then execv (same pid for launchd/systemd); Windows: uv's launcher holds its own .exe open, so the agent exits and HELPER (run by the base Python) waits for it, runs uv, writes update-result, restarts it; local-folder installs never update; `dial-agent update` = touch update-now flag for the running agent)
├── tests/                          # pytest for the agent's pure parts; test_docs.py = docs-vs-code checks (wire keys parsed by pc_link.cpp ⊆ README, README toml == DEFAULT_CONFIG, version has a dated CHANGELOG entry)
├── dial_remote.py                  # dev remote host side; pauses/resumes a running dial-agent around its use of the port
├── gen_tabler_icons.py             # launcher glyph generator (tools/icon_src/tabler + tools/icon_src/custom, e.g. the Pomodoro tomato)
├── gen_menu_icons.py               # More menu row icons (Tabler glyph on a coloured disc, 42x42 RGB565 byte-swapped, black = transparent) -> launcher_icons/menu_icons.h
├── gen_vlw_fonts.py                # TTF -> smooth VLW font arrays for cyber_ui (FONTS table, variable-font axes by name, CHARSETS per font; glyphs sorted by code point, LovyanGFX binary-searches them)
└── font_src/                       # googlesansflex/ (upstream variable TTF cut to the characters used, all axes kept, so it renders identically; OFL + Google's TRADEMARKS.md), dseg/ (DSEG7Classic-Bold.ttf unmodified: its OFL reserves the name "DSEG", so the converted data is called seg7)
```

## App Framework (MOONCAKE)

All apps inherit from `MOONCAKE::APP_BASE` and live in the `MOONCAKE::USER_APP` namespace. Override lifecycle methods:

```cpp
void onSetup();    // Called once at install; set name, init _data from getUserData()
void onCreate();   // Called when app opens
void onRunning();  // Called every frame — poll encoder, update display here
void onDestroy();  // Called when app closes; free resources
```

Close an app from within `onRunning()` by calling `destroyApp()`.

## Key Conventions

- **Canvas pattern**: All drawing goes to `hal->canvas` (an `LGFX_Sprite`), then flushed with `hal->canvas->pushSprite(0, 0)` — or the `_canvas_update()` macro from `common_define.h`.
- **Encoder**: Configured HALF-QUAD via `attachHalfQuad(41, 40)`, which yields **2 raw counts per physical detent**. The simple API (`hal->encoder.wasMoved(true)` + `hal->encoder.getDirection()`) is fine for menus, but for precise step control read raw counts with `hal->encoder.getCount()` directly and act only on whole detents (delta of ±2), consuming the delta in steps of 2. Reading `getCount()/2` truncates and causes phantom reverse ticks from contact bounce — avoid it. Increasing raw count = clockwise = "up". See `/memories/repo/m5dial-encoder.md`.
- **Per-notch beep**: HAL installs a global `encoder._move_callback` that beeps on every detent. Apps that manage their own sounds (e.g. volume) suppress it by saving & nulling `_move_callback`/`_user_data` in `onCreate()` and restoring them in `onDestroy()`.
- **Button**: `hal->encoder.btn.read()` returns `false` (LOW) when pressed. Typical pattern: `if (!hal->encoder.btn.read()) { while (!hal->encoder.btn.read()) delay(5); destroyApp(); }`
- **Buzzer**: `hal->buzz.tone(frequency_hz, duration_ms)` is the raw wrapper. Prefer the cyberpunk SFX helpers in `hal_buzzer.hpp` — `fxTick` (encoder/field click, same both directions), `fxPress` (short button pip, used by the global press callback so it must stay short), `fxConfirm`/`fxCancel` (start-resume / pause-back), `fxReset`, `fxScan`, `fxAlarm` (loop for a siren), `fxComplete`, all built on `sweep(f0,f1,ms)`. The buzzer has a mode (`setMode`/`getMode`, NVS `settings`/`sound`, restored in hal.cpp next to brightness): SOUND_ALL, SOUND_ALERTS (only `fxAlarm`/`fxComplete` play) or SOUND_OFF; the gate is inside the fx helpers, so apps never check it — use `fxAlarm`/`fxComplete` for anything that must still be heard in Alerts only. Styles (`setStyle`/`getStyle`, NVS `sound_style`, default STYLE_SOFT): Neon (the original effects), Glitch, Synth, Arcade, Soft; each fx helper switches on the style, so a new style is one more case per helper. Keep fxTick/fxPress under ~15 ms in every style (they play on every detent / press) and fxAlarm one ~140 ms burst (callers loop it). These block for their sequence (small `delay()`s), so call them on discrete events, not every frame. HAL wires `fxTick` to the global encoder-move callback and `fxPress` to the button-press callback.
- **Persistence (NVS)**: Use the Arduino `Preferences` library, namespace `"settings"`. Brightness is stored under key `"bright"` (restored during the boot splash in `hal.cpp`). Persist in `onDestroy()`. TIME_SYNC uses `wifi_ssid` / `wifi_pass` / `tz` (POSIX TZ; the RTC holds **local** time) plus `drift` / `drift_rate` / `sync_at` / `rtc_stopped`.
- **Shared BLE stack**: PC_LINK brings NimBLE up at boot as `M5DIAL-001`, so the BLE Volume app's `BleKeyboard::begin()` inherits that name, server and advert (its own `init("M5Dial Volume")` is a no-op) and replaces the server callbacks. Each side therefore re-dresses the shared advert when it becomes active — `_advertise_as_keyboard()` in `app_ble_volume.cpp` (name `M5Dial Volume`, HID 0x1812, keyboard appearance) and `_advertise_as_pc_link()` via `PC_LINK::setActive(true)` — and both decide on re-advertising by polling (`getConnectedCount()` / `isAdvertising()`), not callbacks. `BleKeyboard::isConnected()` is true for *any* central (e.g. dial-agent's BLE fallback), so the volume app uses `_host_connected()` (an encrypted link = a paired HID host). dial-agent auto-connects to anything advertising as `M5DIAL-001` and that stops advertising — which is why the keyboard must not advertise under that name.
- **Host data (PC_LINK + dial-agent)**: `dial-agent` (tools/dial_agent) is the only intended sender. It finds the dial by probing every Espressif-VID serial port with `{"hello":1}`; PC_LINK's `dispatch()` answers `{"id":"m5dial","fw":"<__DATE__>"}` — keep that reply if you touch the parser. Lines are drained on **every frame of every app** (`FRAME_HOOK::set(PC_LINK::poll)` in `main.cpp`), so the data apps must not call `poll()` or clear the data on open: they read `claudeUsage`/`pcStats`, redraw on a version change, and use `PC_LINK::fresh(atMs, STALE_MS)` / `ageSeconds()` for the offline marker. The agent keeps only the latest line per source (a `Mailbox`), so a reconnect sends one line per source, not a backlog. The agent owns the serial port; the `pause` flag file (`dial-agent pause`, or `dial_remote.py` automatically) makes it release the port within a second. BLE in the agent is a fallback only: PC_LINK still advertises only while a data app is open. **Volume sync** is USB-only and two-way: `sources/volume.py` reports `{"vol":N,"mute":0|1}` on change + a 5s heartbeat; the link loop reads dial lines (`SerialLink.read_lines()`), coalesces `{"setvol":N}` / `{"setmute":b}` (last level wins), calls `HostVolume.apply()` and puts the resulting level into the mailbox so the reply overtakes any stale pending report (a read that started before a set is dropped via a generation counter). Test with `tools/dial_remote.py PORT "turn 3" "listen 1"` to see what the dial sends (the agent is paused meanwhile, so the Mac volume won't move); `tools/tests/test_agent_loop.py` drives the real loop with a fake dial.
- **One agent at a time**: `dial-agent run` exits with "another dial-agent is already running (pid, exe)" when state.json was written < 10s ago by a live pid (`state.other_instance()`). Two agents (e.g. the `uv tool` login item plus `uv run dial-agent run` from the repo) take turns on the port after every pause/reflash and the older code's readings show up half the time — that is how a stale header-based copy produced "WEEK 0%" while the repo code was right. For dev runs: `launchctl bootout gui/$UID/com.m5dial.dial-agent` first (or `dial-agent uninstall`), and `dial-agent install` restarts the login item on the installed copy afterwards.
- **Forecast + alerts**: the Claude screen shows "limit in Xm at this pace" (amber) instead of "resets in" when `claudeUsage.session_limit_mins >= 0` (`"sb"` from the agent). Alerts are agent-side (`tools/dial_agent/alerts.py`); the dial only beeps and shows the text, so new alert kinds need no firmware change. `dial-agent notify "text"` (`tools/dial_agent/notify.py`) reuses that line: the command drops a file in `<config>/inbox/`, the always-on `Inbox` source (0.25 s) sends one per tick as `{"alert":...}` and drops files older than 60 s; text is ASCII ≤ 31 chars (`clean()`). To see one on the dial without waiting for a hot CPU, pause the agent and write `{"alert":"CPU hot: 93C"}` to the port (or set `cpu_temp = 1` in the config).
- **Claude Code status**: `dial-agent event` is the hook command (stdin JSON → `claude_code.record_event()`); it must print nothing on stdout (UserPromptSubmit feeds stdout back to Claude). States: UserPromptSubmit→working, Stop/idle_prompt/SessionStart→done, Notification permission_prompt/agent_needs_input/elicitation_*→needs you, SessionEnd→forget. The watch face eyebrow priority is: needs-you > unsynced clock > Claude working/done > top-of-hour > sync status. The frame hook in `main.cpp` is `_frame_hook()` = `PC_LINK::poll()` + `GLANCE::poll(&hal)`.
- **Permission prompts (asks)**: `PermissionRequest` hook (timeout 60) → `cmd_event` calls `claude_code.open_ask()` (file `<config>/asks/<aid>.json` with the hook's pid) and `wait_answer()` (50 s, polls for `<aid>.answer`), printing `decision_json()` on an answer and nothing otherwise. `sources/claude_code.py::ClaudeAsk` (interval 0.25 s) relays the oldest open ask as `{"ask":text,"aid":N,"ap":project}` every 2 s and `{"ask":""}` once when it closes; `pending_asks()` drops asks whose pid is dead (terminal answered / cancelled). The dial's `{"answer":"allow"|"deny","aid":N}` goes through `link.parse_command` (COMMAND_KEYS) → `answer_ask()`. Firmware: `PC_LINK::ask` + `GLANCE::askActive()` (heartbeat fresh < 6 s and not answered/dismissed here), `answerAsk(bool)` → `sendLine`. The watch face switches to its ASK view by itself (turn cw = Allow, ccw = Deny, press = send, hold = dismiss locally); GLANCE beeps fxAlarm once per ask id and skips the needs-you beep that follows the same prompt. Text is ASCII ≤ 44 chars (`ask_summary`). Design: `docs/superpowers/specs/2026-12-17-dial-permission-prompts-design.md`. Test the screen without Claude: pause the agent and write `{"ask":"Bash: git push","aid":7,"ap":"demo"}` to the port every 2 s.
- **Internet time**: `TIME_SYNC::begin(&hal)` in `main.cpp::setup()` starts the sync task (core 0). It writes the RTC from its own task, so `PCF8563::getTime/setTime` take a mutex (they share `_data_buffer`) — keep that lock if you touch the driver. `PCF8563::lowVoltage()` exposes the VL bit (oscillator stopped → time froze), which is the likely cause of a clock that "falls behind" rather than crystal drift. **Shutting WiFi off**: `_radio_off()` must wait for the disconnect to finish (incl. lwIP's DHCP RELEASE on the `tiT` task) before `WiFi.mode(WIFI_OFF)` — switching off immediately crashed in `ieee80211_output_do` every few syncs (reboot → launcher). Debug crashes by reading the core dump partition (`esptool read_flash 0x7F0000 0x10000`) and decoding with `esp-coredump info_corefile` against `.pio/build/m5stack-dial/firmware.elf`.
- **UI screenshots / remote control (dev)**: with `-DDEV_REMOTE_ENABLE` (on in `platformio.ini`), `python tools/dial_remote.py PORT "turn 1" "press 100" "shot out.png"` drives the dial over USB serial (`press 1000` = long press; `boot` = reset reason + uptime + TIME_SYNC state, `sync` = sync now, `ble`, `mem`). The launcher only takes one step per poll, so send `turn 1` + `wait 1.2` per icon. `~` lines are reserved for this hook (PC_LINK skips them); `listen SECS` prints what the dial sends back. If `dial-agent` is running it holds the port; `dial_remote.py` pauses it (flag file in the agent's config dir) and resumes it when done, so no manual step is needed. **Opening the port must not reboot the dial**: the ESP32-S3 resets on an RTS=1/DTR=0 transition, and on macOS/Linux the kernel asserts both lines on open, so `dtr=rts=True` (change nothing) is the only setting that doesn't reset it (`dtr=rts=False` reboots it on every open, verified with `~boot` uptime); on Windows `False/False` is the verified setting. Both `link.py` (`modem_lines_for_open()`) and `dial_remote.py` do this per platform.
- **Power / Sleep**: Two More Menu items, both in `hal.cpp`/`hal.h`. **Deep Sleep** → `HAL::deepSleep()`: always ESP32 deep sleep — backlight off, `esp_sleep_enable_ext0_wakeup()` + `esp_deep_sleep_start()` — regardless of power source, waking on a touchscreen tap (GPIO14/`TP_INT` — see the power circuit notes above for why the WAKE button can't be used here). It latches GPIO46/`HOLD` high through the sleep via `gpio_hold_en()` + `gpio_deep_sleep_hold_en()` (see power circuit notes — without this the board loses power outright on battery the instant sleep starts), released again by `gpio_hold_dis()` in `powerOn()` on the next boot. **Power Off** → `HAL::powerOffOrSleep()`: tries a real `HOLD=0` cutoff (`powerOff()`) first; if execution continues past that (proof external power is present, since `HOLD=0` is a no-op on USB/DC), it falls back to the same `deepSleep()`. **On battery alone, Power Off is a one-way trip recoverable only by reconnecting external power** — no confirmed hardware path lets the WAKE button or a tap revive a board that's genuinely had `HOLD` dropped — so prefer Deep Sleep unless you specifically want that near-zero-draw, USB-recoverable-only state. Deep-sleep wake is a full reboot, not a resume. See `docs/superpowers/specs/2026-07-13-deep-sleep-on-battery-design.md` (supersedes `docs/superpowers/specs/2026-07-11-power-off-deep-sleep-design.md`) for the full design/hardware reasoning.
- **RTC I2C robustness**: `hal_rtc.hpp` uses a bounded I2C timeout (`pdMS_TO_TICKS(100)`, logged via `ESP_LOGW` on failure) rather than `portMAX_DELAY` for every transaction. The legacy ESP-IDF I2C driver can wedge after sustained high-frequency polling (the watchface reads the RTC at ~30fps), and with `portMAX_DELAY` that would hang the single-threaded main loop forever — don't reintroduce `portMAX_DELAY` here.
- **Logging**: Use `_log(fmt, ...)`, `_log_w(...)`, `_log_e(...)` macros (wrap `ESP_LOGI/W/E`). Tag is `_tag` (a `const char*` member set per class).
- **Fonts**: content uses the smooth Google Sans Flex type scale from `cyber_ui` (FONT_SMALL/BODY/LABEL/VALUE = 12/15/18/24 px, FONT_TITLE 36); the seven-segment readouts use FONT_SEG (smooth DSEG7, 44 px). Smooth fonts blend into what is already drawn, so draw text after the shapes under it; a sprite used as a stamp (rotated glyphs) should be filled with the ground colour and pushed with that colour as the transparent key, or the edge pixels pick up the key colour. To add a size or weight, edit FONTS in `tools/gen_vlw_fonts.py`, rerun it and map it in `cyber_ui_fonts.cpp`. Don't add `-D` font macros with `&` in them to `platformio.ini`: the shell on macOS eats the `&` and the library compile fails with "no input files".
- **`delay()`/`millis()`**: Provided by the Arduino framework — never redefine them.

## Porting Notes (ESP-IDF → Arduino)

The original project used ESP-IDF 5.1.3; this port runs on the Arduino framework (`setup()`/`loop()`, `delay()`/`millis()`, Arduino `Preferences` for NVS, NimBLE-Arduino for BLE). Everything that only served the original demo (its Arduino compat layer, wear-levelling filesystem, LVGL port, factory test, RFID/LCD/RTC/WiFi-scan/BLE-server/temperature demo apps, the raw NimBLE C files, the RC522 library and the HTML design prototypes) has been deleted rather than filtered out, so `build_src_filter` is gone and every file under `src/` is compiled.

## Dependencies

- **LovyanGFX** (`lovyan03/LovyanGFX ^1.2.0`) — display driver
- **ESP32 BLE Keyboard** (`t-vk/ESP32 BLE Keyboard ^0.3.2`) — BLE HID media keys for the volume app (built against NimBLE via `-DUSE_NIMBLE`)
- **NimBLE-Arduino** (`^1.4.3`) — BLE stack backing the volume app's HID keyboard
- **Preferences** — Arduino NVS wrapper used for persisting settings (brightness, Wi-Fi, time sync)
- **dial-agent** (Python, `pyproject.toml` at the repo root, package in `tools/dial_agent/`): `pyserial`, `psutil`, `httpx`, `bleak`, `nvidia-ml-py`, `wmi` (Windows only). Dev group: `pytest`, `pillow` (for `dial_remote.py` screenshots).

## Adding a New App

1. Copy `src/apps/app_template/` to a new directory.
2. Add the app's `#include` to `src/apps/launcher/launcher.h`.
3. Add a `case N: app_ptr = new MOONCAKE::USER_APP::YourApp; break;` in `launcher.cpp::_app_open_callback()`.
4. Add an icon entry in `launcher.h` (icon list, color, tags).

## Launcher Layout

The **main launcher** shows 9 icons around the ring: **Watch** (Watch Face, index 0 — `Launcher::onCreate()` opens it automatically on every boot, so a power blip or deep-sleep wake lands back on the clock; holding the button there exits to the launcher), **Volume** (BLE Volume, 1), **Timer** (2), **Stopwatch** (3), **Pomodoro** (4), **Brightness** (5), **Claude** (Claude Usage, 6), **PC stats** (7) and **More** (8). `ICON_NUM` in `launcher_render_callback.hpp` controls the icon/menu count. The arc spacing/center are set by `arc_step` (36° between icons) / `arc_center` in `launcher.cpp` (`_menu_init` and `_icon_list_init`). The switch in `launcher.cpp::_app_open_callback()` must match the icon order, and the MORE special-case (`selectedNum != 8`) must track MORE's index.

Launcher icons are **Tabler line icons** (MIT, `tools/icon_src/tabler/` + LICENSE) rasterised to 42×42 alpha masks by `tools/gen_tabler_icons.py` → `launcher_icons/launcher_glyphs.h` (generated — edit the script's `ICONS` list, rerun it). `_icon_list_init()` tints each mask twice: `icon_sprite_list` (accent glyph on a dark disc — the idle look, also passed to apps as their icon) and `icon_selected_list` (dark glyph on the filled accent disc). Colours are `icon_color_list`; the centre shows `icon_tag_list` pairs (name in FONT_VALUE tinted with the icon colour, a short description in FONT_SMALL). There is no selector dot. The More menu rows use RGB565 icons: the old `image_data_icon_rtc` / `image_data_icon_wifi` plus `menu_icons.h` (quit / sound / sleep / power) from `tools/gen_menu_icons.py`.

The **More menu** (`app_more_menu/`) is a vertical list (Quit, Set Time, Internet Time, Sounds, Deep Sleep, Power Off) with each app's icon drawn to the left of its name. To add an app there:
- Add the app's `#include` to `app_more_menu.h`.
- Add its tag to `tag_list` in `app_more_menu.cpp::_create_menu()` (the render callback centres each row; keep tags short enough to fit the 180px highlight pill in FONT_LABEL).
- Add the matching icon (or `nullptr`) at the same index in the `setIcons({...})` list in `_create_menu()`.
- Add a matching `if (selected_item_tag == "...") { _run_app(new ...App, themeColor, image_data_icon_...); return; }` in `more_menu_selected_callback.cpp`.

`MoreMenu::_run_app()` runs a sub-app's full lifecycle (with optional GUI init using a shared 42×42 `_app_icon` sprite) until it quits, then deletes it. The render callback (`more_menu_render_callback.hpp`) draws the per-row icons at half scale via `setIconCanvas()`/`setIcons()`. The launcher and More menu both include `launcher_icons/launcher_icons.h` for icon image data (the arrays are `static const`, so no linker conflict).
