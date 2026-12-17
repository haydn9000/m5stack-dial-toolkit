"""Start the agent at login: launchd (macOS), Startup folder (Windows),
systemd user unit (Linux). `install` also starts it right away."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .config import config_dir

LABEL = "com.m5dial.dial-agent"


def receipt_entrypoints(prefix: Path | None = None) -> list[Path]:
    """The launchers `uv tool install` put on PATH for this install (from the
    uv-receipt.toml in its environment), e.g. ~/.local/bin/dial-agent."""
    import tomllib

    try:
        receipt = tomllib.loads((Path(prefix or sys.prefix) / "uv-receipt.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [Path(e["install-path"]) for e in receipt.get("tool", {}).get("entrypoints", [])
            if Path(e.get("install-path", "")).stem == "dial-agent"]


def own_entrypoint(prefix: Path | None = None, argv0: str | None = None) -> Path | None:
    """The `dial-agent` command of the install that is running now. Not
    `which dial-agent`: that is whichever copy comes first on PATH, e.g. a
    repo's .venv in a dev shell, which then got baked into the login item."""
    for ep in receipt_entrypoints(prefix):
        if ep.exists():
            return ep
    p = Path(sys.argv[0] if argv0 is None else argv0)
    if p.stem == "dial-agent":
        for cand in (p, p.with_name(p.name + ".exe")):
            if cand.is_file():
                return cand.absolute()
    found = shutil.which("dial-agent")
    return Path(found) if found else None


def agent_command() -> list[str]:
    """How to launch this very agent from a login item."""
    exe = own_entrypoint()
    if exe:
        return [str(exe), "run"]
    return [sys.executable, "-m", "dial_agent", "run"]


def log_file() -> Path:
    return config_dir() / "agent.log"


# ---- macOS -----------------------------------------------------------------

def _plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _plist(cmd: list[str]) -> str:
    args = "".join(f"\n        <string>{c}</string>" for c in cmd)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{LABEL}</string>
    <key>ProgramArguments</key>
    <array>{args}
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>{log_file()}</string>
    <key>StandardErrorPath</key>
    <string>{log_file()}</string>
</dict>
</plist>
"""


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _launchd_running(domain: str) -> bool:
    r = _launchctl("print", f"{domain}/{LABEL}")
    return r.returncode == 0 and "state = running" in r.stdout


def _install_macos() -> str:
    path = _plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")   # replace a previous copy
    path.write_text(_plist(agent_command()))
    # bootout returns before launchd has finished removing the old service;
    # a bootstrap in that window fails with "5: Input/output error" (seen 2
    # times in 3 on macOS 26). `launchctl load -w` is no fallback: it prints
    # the same failure and exits 0, which once left the agent installed but
    # not running. So retry the bootstrap, then check the service is up.
    for attempt in range(20):
        r = _launchctl("bootstrap", domain, str(path))
        if r.returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise RuntimeError(f"launchctl bootstrap failed: {r.stderr.strip()}")
    for attempt in range(20):
        if _launchd_running(domain):
            return f"launchd agent installed at {path} (runs now and at every login)"
        time.sleep(0.5)
    raise RuntimeError(f"launchd accepted {path} but the agent is not running; see {log_file()}")


def _uninstall_macos() -> str:
    path = _plist_path()
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    _launchctl("unload", str(path))
    if path.exists():
        path.unlink()
    return f"launchd agent removed ({path})"


# ---- Windows ---------------------------------------------------------------

def _startup_dir() -> Path:
    appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _vbs_path() -> Path:
    return _startup_dir() / "dial-agent.vbs"


def _vbs(cmd: list[str]) -> str:
    quoted = " ".join(f'""{c}""' if " " in c or c.endswith(".exe") else c for c in cmd)
    # 0 = hidden window, False = don't wait.
    return f'CreateObject("WScript.Shell").Run "{quoted}", 0, False\r\n'


def _install_windows() -> str:
    path = _vbs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = agent_command()
    path.write_text(_vbs(cmd))
    start_detached(cmd)
    return f"startup item installed at {path} (started now; runs at every login)"


def start_detached(cmd: list[str]) -> bool:
    """Windows: start `cmd` hidden and independent of this process. A plain
    child is in the job of the terminal `dial-agent install` ran in (and of
    uv's launcher), and was killed with it some time later, silently.
    WMI creates the process from its own host, outside any job."""
    import logging

    log = logging.getLogger("dial-agent")
    try:
        import pythoncom
        import wmi

        pythoncom.CoInitialize()
        c = wmi.WMI()
        startup = c.Win32_ProcessStartup.new(ShowWindow=0)  # SW_HIDE
        pid, rv = c.Win32_Process.Create(CommandLine=subprocess.list2cmdline(cmd),
                                         ProcessStartupInformation=startup)
        if rv == 0:
            return True
        log.info("WMI could not start %s (code %s)", cmd[0], rv)
    except Exception as e:  # noqa: BLE001
        log.info("WMI start failed (%s); starting %s directly", e, cmd[0])
    # A hidden console, not DETACHED_PROCESS: with no console at all, the
    # Python that uv's launcher starts opens a visible one of its own.
    base = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    for flags in (base | subprocess.CREATE_BREAKAWAY_FROM_JOB, base):
        try:
            subprocess.Popen(cmd, creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError as e:
            log.info("starting %s with flags %#x failed: %s", cmd[0], flags, e)
    return False


def _uninstall_windows() -> str:
    path = _vbs_path()
    if path.exists():
        path.unlink()
    return f"startup item removed ({path}); stop the running agent from Task Manager if it is still up"


# ---- Linux -----------------------------------------------------------------

def _unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / "dial-agent.service"


def _unit(cmd: list[str]) -> str:
    exec_start = " ".join(cmd)
    return f"""[Unit]
Description=dial-agent: feeds the M5Dial's data apps
After=default.target

[Service]
ExecStart={exec_start}
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def _install_linux() -> str:
    path = _unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_unit(agent_command()))
    _systemctl("daemon-reload")
    r = _systemctl("enable", "--now", "dial-agent.service")
    if r.returncode != 0:
        raise RuntimeError(f"systemctl failed: {r.stderr.strip()}")
    return f"systemd user unit installed at {path} (runs now and at every login)"


def _uninstall_linux() -> str:
    path = _unit_path()
    _systemctl("disable", "--now", "dial-agent.service")
    if path.exists():
        path.unlink()
    _systemctl("daemon-reload")
    return f"systemd user unit removed ({path})"


# ---- Dispatch --------------------------------------------------------------

def install() -> str:
    if sys.platform == "darwin":
        return _install_macos()
    if sys.platform == "win32":
        return _install_windows()
    return _install_linux()


def uninstall() -> str:
    if sys.platform == "darwin":
        return _uninstall_macos()
    if sys.platform == "win32":
        return _uninstall_windows()
    return _uninstall_linux()
