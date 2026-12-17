"""Keeping the agent up to date by itself, like phonebox's UpdateService.

An agent installed from GitHub (`uv tool install git+https://github.com/...`)
carries the commit it was built from and the branch it was asked for in its
direct_url.json. Every 6 hours (15 minutes after a failed check) it asks
GitHub for that branch's newest commit; when it moved, `uv tool install
--force` reinstalls from the branch and the agent restarts on the new code.

An agent installed from a local checkout (`uv tool install .`, `uv run`) is a
dev copy and is never touched, as phonebox leaves its build folders alone.

Windows: uv's launcher (~/.local/bin/dial-agent.exe) keeps its own file open
while the agent runs, so uv cannot replace it, not even after a rename. There
the agent hands over to a small helper (HELPER, run by the base Python, not
the tool's venv) and exits; the helper waits for it, runs uv, notes the result
in update-result and starts the agent again, on the new code or the old.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from . import __version__
from .autostart import own_entrypoint
from .config import config_dir

log = logging.getLogger("dial-agent")

FIRST_CHECK_S = 60
CHECK_EVERY_S = 6 * 3600
RETRY_S = 15 * 60
POLL_S = 2.0
SHA = re.compile(r"^[0-9a-f]{40}$")


class UpdateError(Exception):
    pass


@dataclass(frozen=True)
class Install:
    url: str      # https://github.com/owner/repo
    ref: str      # the branch or tag it follows ("main")
    commit: str   # the commit it was built from

    @property
    def repo(self) -> str | None:
        m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", self.url)
        return f"{m[1]}/{m[2]}" if m else None

    @property
    def spec(self) -> str:
        return f"dial-agent @ git+{self.url}@{self.ref}"


def parse_direct_url(text: str | None) -> Install | None:
    """The git install described by a direct_url.json (PEP 610), or None for
    a local folder, a wheel, or a git install pinned to a bare commit (that
    one asked not to move)."""
    if not text:
        return None
    try:
        d = json.loads(text)
    except json.JSONDecodeError:
        return None
    vcs = d.get("vcs_info") or {}
    url, commit = d.get("url") or "", vcs.get("commit_id") or ""
    ref = vcs.get("requested_revision") or "main"
    if vcs.get("vcs") != "git" or not url or not commit or SHA.match(ref):
        return None
    return Install(url=url, ref=ref, commit=commit)


def current_install() -> Install | None:
    from importlib import metadata
    try:
        return parse_direct_url(metadata.distribution("dial-agent").read_text("direct_url.json"))
    except metadata.PackageNotFoundError:
        return None


def latest_commit(install: Install, timeout: float = 20.0) -> str:
    import httpx

    repo = install.repo
    if not repo:
        return _ls_remote(install, timeout)
    r = httpx.get(f"https://api.github.com/repos/{repo}/commits/{quote(install.ref, safe='')}",
                  headers={"Accept": "application/vnd.github.sha",
                           "User-Agent": f"dial-agent/{__version__}"},
                  timeout=timeout, follow_redirects=True)
    if r.status_code != 200:
        raise UpdateError(f"GitHub answered {r.status_code}")
    sha = r.text.strip()
    if not SHA.match(sha):
        raise UpdateError("GitHub sent no commit id")
    return sha


def _ls_remote(install: Install, timeout: float) -> str:
    """Any other git remote (uv needs git for those installs anyway)."""
    git = shutil.which("git")
    if not git:
        raise UpdateError("git not found")
    try:
        r = subprocess.run([git, "ls-remote", install.url, install.ref], capture_output=True,
                           text=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        raise UpdateError(f"git ls-remote failed: {e}") from e
    # A tag can list itself and its peeled commit (^{}); the commit is the one uv builds.
    refs = dict(reversed(line.split("\t", 1)) for line in r.stdout.splitlines() if "\t" in line)
    for name in (f"refs/tags/{install.ref}^{{}}", f"refs/heads/{install.ref}", f"refs/tags/{install.ref}"):
        if SHA.match(refs.get(name, "")):
            return refs[name]
    raise UpdateError(f"{install.ref} not found in {install.url}")


def find_uv() -> str | None:
    """uv, also from a login item, whose PATH is often just /usr/bin:/bin."""
    found = shutil.which("uv")
    if found:
        return found
    exe = "uv.exe" if sys.platform == "win32" else "uv"
    home = Path.home()
    for d in (home / ".local" / "bin", home / ".cargo" / "bin",
              Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        if (d / exe).is_file():
            return str(d / exe)
    return None


def _uv_command(uv: str, install: Install) -> list[str]:
    return [uv, "tool", "install", "--force", "--reinstall-package", "dial-agent", install.spec]


def apply_update(install: Install, run=subprocess.run, uv: str | None = None) -> None:
    """Reinstall from the followed branch while the agent runs (POSIX); raises
    UpdateError when it fails, leaving the current install as it was."""
    uv = uv or find_uv()
    if not uv:
        raise UpdateError("uv not found")
    try:
        r = run(_uv_command(uv, install), capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        raise UpdateError(f"uv tool install failed: {e}") from e
    if r.returncode != 0:
        why = (r.stderr or r.stdout or "").strip().splitlines()[-1:]
        raise UpdateError("uv tool install failed" + (f": {why[0]}" if why else ""))


def result_path() -> Path:
    return config_dir() / "update-result"


def take_helper_result() -> str | None:
    """What the Windows helper reported about the install before this start:
    None (no update ran, or it worked) or an error message."""
    try:
        text = result_path().read_text(encoding="utf-8").strip()
        result_path().unlink()
    except OSError:
        return None
    if text == "0":
        return None
    return f"uv tool install failed (exit {text}); see {config_dir() / 'update.log'}"


# Run as a standalone script by the base interpreter: it imports nothing of the
# agent, whose files uv is about to replace.
HELPER = r"""
import ctypes, json, subprocess, sys, time
a = json.loads(sys.argv[1])
k = ctypes.windll.kernel32
for pid in a["wait"]:
    h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if h:
        k.WaitForSingleObject(h, 60000)
        k.CloseHandle(h)
NO_WINDOW = 0x08000000
code = -1
with open(a["log"], "w", encoding="utf-8") as log:
    for attempt in range(3):
        if attempt:
            time.sleep(5)  # a Claude Code hook may be running the launcher right now
        log.write("$ " + " ".join(a["uv"]) + "\n")
        log.flush()
        code = subprocess.call(a["uv"], stdout=log, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if code == 0:
            break
with open(a["result"], "w", encoding="utf-8") as f:
    f.write(str(code))
subprocess.Popen(a["agent"], creationflags=NO_WINDOW | 0x00000008 | 0x00000200,  # DETACHED, NEW_GROUP
                 close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL)
"""


def _base_python() -> str:
    base = getattr(sys, "_base_executable", "") or ""
    return base if base and Path(base).is_file() else sys.executable


def update_now_path() -> Path:
    return config_dir() / "update-now"


def request_update_now() -> None:
    p = update_now_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.touch()


def _take_update_now() -> bool:
    try:
        update_now_path().unlink()
        return True
    except FileNotFoundError:
        return False


class Updater:
    """The agent's update thread. `on_updated` is called once the new code is
    installed; the caller stops the agent and calls restart()."""

    def __init__(self, auto: bool, state, stop: threading.Event, on_updated,
                 install: Install | None | bool = True, fetch=latest_commit, apply=None,
                 windows: bool | None = None):
        self.auto = auto
        self.windows = sys.platform == "win32" if windows is None else windows
        self.state = state
        self.stop = stop
        self.on_updated = on_updated
        self.install = current_install() if install is True else install
        self.fetch = fetch
        self.apply = apply or (_check_uv if self.windows else apply_update)
        self.info: dict = {}
        self.pending: Install | None = None  # Windows: installed by the helper after exit

    def _publish(self, **fields) -> None:
        self.info.update(fields)
        self.state.set(update=dict(self.info))

    def check(self, apply: bool) -> bool:
        """One round; True when a new version was installed."""
        inst = self.install
        try:
            latest = self.fetch(inst)
        except Exception as e:  # noqa: BLE001
            self._publish(checked=time.time(), error=f"check failed: {e}")
            log.info("update check failed: %s", e)
            return False
        self._publish(checked=time.time(), latest=latest, error=None)
        if latest == inst.commit or not apply:
            return False
        log.info("updating: %s %s -> %s", inst.ref, inst.commit[:7], latest[:7])
        self._publish(state="installing")
        try:
            self.apply(inst)
        except Exception as e:  # noqa: BLE001
            self._publish(state="idle", error=str(e))
            log.warning("update failed: %s", e)
            return False
        if self.windows:
            self.pending = inst
            log.info("restarting to install %s", latest[:7])
        else:
            log.info("updated to %s; restarting", latest[:7])
        self._publish(state="restarting")
        return True

    def run(self) -> None:
        inst = self.install
        if inst is None:
            self._publish(mode="local")
            log.info("installed from a local folder: not updating itself")
            return
        failed = take_helper_result()
        self._publish(mode="git", ref=inst.ref, commit=inst.commit, auto=self.auto, state="idle",
                      error=failed)
        if failed:
            log.warning("last update: %s", failed)
        # After a failed install, not again right away: that would restart every minute.
        next_check = time.time() + (CHECK_EVERY_S if failed else FIRST_CHECK_S)
        while not self.stop.is_set():
            now_asked = _take_update_now()
            if now_asked or time.time() >= next_check:
                if self.check(apply=self.auto or now_asked):
                    self.on_updated()
                    return
                next_check = time.time() + (RETRY_S if self.info.get("error") else CHECK_EVERY_S)
            self.stop.wait(POLL_S)


def _check_uv(install: Install) -> None:  # noqa: ARG001
    if not find_uv():
        raise UpdateError("uv not found")


def _spawn_detached(cmd: list[str]) -> bool:
    base = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW)
    # uv's launcher may run the agent in a job that dies with it; break away.
    for flags in (base | subprocess.CREATE_BREAKAWAY_FROM_JOB, base):
        try:
            subprocess.Popen(cmd, creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError as e:
            log.info("starting %s with flags %#x failed: %s", cmd[0], flags, e)
    return False


def restart(verbose: bool = False, install: Install | None = None) -> None:
    """Start the agent again on the new code. POSIX: exec in place, so the
    pid launchd / systemd watch stays the same. Windows: the helper installs
    `install` once this process and its launcher are gone, then starts it."""
    entry = own_entrypoint()
    cmd = [str(entry), "run"] if entry else [sys.executable, "-m", "dial_agent", "run"]
    if verbose:
        cmd.append("-v")
    if sys.platform != "win32":
        os.execv(cmd[0], cmd)
    if install is None:
        ok = _spawn_detached(cmd + ["--after", str(os.getpid())])
    else:
        import psutil

        wait = [os.getpid()]
        try:
            parent = psutil.Process().parent()
            if parent and parent.name().lower().startswith("dial-agent"):
                wait.append(parent.pid)
        except psutil.Error:
            pass
        uv = find_uv() or "uv"
        script = config_dir() / "update_helper.py"
        script.write_text(HELPER, encoding="utf-8")
        args = {"wait": wait, "uv": _uv_command(uv, install), "agent": cmd,
                "log": str(config_dir() / "update.log"), "result": str(result_path())}
        ok = _spawn_detached([_base_python(), "-I", str(script), json.dumps(args)])
    if not ok:
        log.error("could not restart the agent; it starts again at the next login")
