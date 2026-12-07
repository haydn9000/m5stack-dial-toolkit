"""Start the agent at login: launchd (macOS), Startup folder (Windows),
systemd user unit (Linux). `install` also starts it right away."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import config_dir

LABEL = "com.m5dial.dial-agent"


def agent_command() -> list[str]:
    """How to launch this very agent from a login item."""
    exe = shutil.which("dial-agent")
    if sys.platform == "win32" and exe:
        exe = str(Path(exe).resolve())
    if exe:
        return [exe, "run"]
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


def _install_macos() -> str:
    path = _plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")   # replace a previous copy
    path.write_text(_plist(agent_command()))
    r = _launchctl("bootstrap", f"gui/{os.getuid()}", str(path))
    if r.returncode != 0:
        r = _launchctl("load", "-w", str(path))
    if r.returncode != 0:
        raise RuntimeError(f"launchctl failed: {r.stderr.strip()}")
    return f"launchd agent installed at {path} (runs now and at every login)"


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
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(cmd, creationflags=flags, close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return f"startup item installed at {path} (started now; runs at every login)"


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
