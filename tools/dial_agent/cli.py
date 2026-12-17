"""`dial-agent` command line."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import signal
import sys
import threading
import time

from . import __version__
from .config import config_dir, config_path, ensure_config_file, load_config
from .state import StateWriter, other_instance, pause, read_state, resume

log = logging.getLogger("dial-agent")


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root = logging.getLogger("dial-agent")
    root.setLevel(level)
    out = logging.StreamHandler(sys.stderr)
    out.setFormatter(fmt)
    root.addHandler(out)
    try:
        config_dir().mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            config_dir() / "agent.log", maxBytes=512_000, backupCount=2, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        root.addHandler(fh)
    except OSError:
        pass
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _log_crashes()


def _log_crashes() -> None:
    """Started at login or by `install`, the agent's stderr goes nowhere, so a
    crash would vanish without a trace. Send uncaught exceptions (any thread)
    to the log, and native faults (segfaults in a C extension) to crash.log."""
    def excepthook(exc_type, exc, tb):
        log.critical("uncaught exception; agent exiting", exc_info=(exc_type, exc, tb))

    def thread_excepthook(a):
        log.critical("uncaught exception in thread %s", a.thread.name if a.thread else "?",
                     exc_info=(a.exc_type, a.exc_value, a.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook
    try:
        import faulthandler
        # Kept open for the life of the process: faulthandler writes to the fd.
        global _crash_file
        _crash_file = open(config_dir() / "crash.log", "a", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(_crash_file)
    except OSError:
        pass


_crash_file = None


def cmd_run(args) -> int:
    from .link import run_agent

    _setup_logging(args.verbose)
    if args.after:
        # Started by an updating agent: let it finish and free the port first.
        import psutil

        deadline = time.time() + 60
        while psutil.pid_exists(args.after) and time.time() < deadline:
            time.sleep(0.2)
    other = other_instance()
    if other:
        log.error("another dial-agent is already running (%s); stop it first "
                  "(`dial-agent uninstall`, or kill that pid)", other)
        return 2
    config = load_config()
    log.info("dial-agent %s starting (config: %s)", __version__, config_path())
    try:
        from .claude_code import refresh_hooks

        if refresh_hooks():
            log.info("Claude Code hooks updated to this install's command")
    except Exception as e:  # noqa: BLE001
        log.warning("could not check the Claude Code hooks: %s", e)
    state = StateWriter()
    stop = threading.Event()

    def on_signal(signum, frame):  # noqa: ARG001
        log.info("stopping")
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    from .updater import Updater, restart

    updated = threading.Event()

    def on_updated() -> None:
        updated.set()
        stop.set()

    updater = Updater(config.update_auto, state, stop, on_updated)
    threading.Thread(target=updater.run, name="updater", daemon=True).start()
    run_agent(config, state, stop)
    if updated.is_set():
        restart(args.verbose, install=updater.pending)
    return 0


def _ago(ts: float | None) -> str:
    if not ts:
        return "never"
    s = int(time.time() - ts)
    if s < 60:
        return f"{s}s ago"
    if s < 3600:
        return f"{s // 60}m ago"
    return f"{s // 3600}h {s % 3600 // 60}m ago"


def cmd_status(args) -> int:  # noqa: ARG001
    st = read_state()
    if not st:
        print("dial-agent: not running (no state file). Start it with `dial-agent run` or `dial-agent install`.")
        return 1
    age = time.time() - st.get("updated", 0)
    running = age < 10 and st.get("link") != "stopped"
    print(f"agent:   {'running' if running else 'not running'} (pid {st.get('pid')}, state written {_ago(st.get('updated'))})")
    link = st.get("link")
    detail = f" — {st['detail']}" if st.get("detail") else ""
    port = f" on {st['port']}" if st.get("port") else ""
    fw = f", firmware {st['fw']}" if st.get("fw") else ""
    print(f"link:    {link}{port}{fw}{detail}")
    print(f"sent:    {_ago(st.get('last_send'))}")
    for name, s in sorted(st.get("sources", {}).items()):
        line = f"{name:9s} every {s.get('interval', '?'):g}s, last ok {_ago(s.get('last_ok'))}"
        if s.get("last_error") and (s.get("last_error_at", 0) > s.get("last_ok", 0)):
            line += f", error: {s['last_error']}"
        print(f"  {line}")
    print(f"update:  {_update_line(st.get('update') or {})}")
    print(f"config:  {config_path()}")
    print(f"log:     {config_dir() / 'agent.log'}")
    return 0 if running else 1


def _update_line(u: dict) -> str:
    if u.get("mode") == "local":
        return "off (installed from a local folder)"
    if u.get("mode") != "git":
        return "unknown"
    commit, latest = u.get("commit", "")[:7], (u.get("latest") or "")[:7]
    line = f"{u.get('ref')} @ {commit}"
    if u.get("state") in ("installing", "restarting"):
        line += f", {u['state']} {latest}"
    elif latest and latest != commit:
        line += f", {latest} available" + ("" if u.get("auto") else " (auto off: `dial-agent update`)")
    elif latest:
        line += ", up to date"
    line += f", checked {_ago(u.get('checked'))}"
    if u.get("error"):
        line += f", {u['error']}"
    return line


def cmd_update(args) -> int:  # noqa: ARG001
    """Check now and install a newer version. A running agent does it itself
    (it holds the files and restarts); otherwise it happens here."""
    from .updater import UpdateError, apply_update, current_install, latest_commit, request_update_now

    inst = current_install()
    if inst is None:
        print("installed from a local folder, so it does not update itself. To follow GitHub:\n"
              "  uv tool install --force git+https://github.com/haydn9000/m5stack-dial-toolkit\n"
              "  dial-agent install")
        return 1
    if other_instance():
        request_update_now()
        print("asked the running agent to update; waiting for it...")
        t0 = time.time()
        while time.time() - t0 < 120:
            time.sleep(1)
            u = (read_state() or {}).get("update") or {}
            if u.get("state") == "restarting" or (u.get("checked") or 0) >= t0 and u.get("state") == "idle":
                print(_update_line(u))
                return 1 if u.get("error") else 0
        print("no answer from the running agent; see `dial-agent status` and its log")
        return 1
    try:
        latest = latest_commit(inst)
        if latest == inst.commit:
            print(f"up to date ({inst.ref} @ {latest[:7]})")
            return 0
        apply_update(inst)
    except UpdateError as e:
        print(f"update failed: {e}")
        return 1
    print(f"updated {inst.ref}: {inst.commit[:7]} -> {latest[:7]}")
    return 0


def cmd_config(args) -> int:  # noqa: ARG001
    path = ensure_config_file()
    print(f"# {path}")
    print(path.read_text(encoding="utf-8"), end="")
    return 0


def cmd_install(args) -> int:  # noqa: ARG001
    from .autostart import install
    from .claude_code import install_hooks

    ensure_config_file()
    print(install())
    try:
        print(install_hooks())
    except Exception as e:  # noqa: BLE001
        print(f"Claude Code hooks not installed ({e}); run `dial-agent hooks install` later")
    return 0


def cmd_uninstall(args) -> int:  # noqa: ARG001
    from .autostart import uninstall
    from .claude_code import uninstall_hooks

    print(uninstall())
    print(uninstall_hooks())
    return 0


def cmd_hooks(args) -> int:
    from .claude_code import install_hooks, uninstall_hooks

    print(install_hooks() if args.action == "install" else uninstall_hooks())
    return 0


def cmd_event(args) -> int:  # noqa: ARG001
    """Claude Code hook entry point: read the event from stdin, record it,
    print nothing (stdout would be fed back to Claude on some events)."""
    import json
    from .claude_code import decision_json, open_ask, record_event, wait_answer

    try:
        event = json.loads(sys.stdin.read() or "{}")
        if event.get("hook_event_name") == "PermissionRequest":
            # Put the prompt on the dial and wait for a turn and a press. No
            # answer (or `ask = false`) prints nothing: Claude Code's own
            # prompt decides as usual.
            if load_config().claude_code.ask:
                answer = wait_answer(open_ask(event))
                if answer:
                    print(decision_json(answer))
            return 0
        record_event(event)
    except Exception as e:  # noqa: BLE001
        print(f"dial-agent event: {e}", file=sys.stderr)
    return 0


def cmd_notify(args) -> int:
    """Beep and show a line on the watch face, from a script or a CI job."""
    from .notify import TEXT_MAX, clean, post

    text = " ".join(args.text)
    if not post(text):
        print("dial-agent notify: nothing to show", file=sys.stderr)
        return 2
    if len(" ".join(text.split())) > TEXT_MAX:
        print(f"dial-agent notify: cut to {TEXT_MAX} characters: {clean(text)}", file=sys.stderr)
    st = read_state() or {}
    if time.time() - st.get("updated", 0) >= 10 or st.get("link") in (None, "stopped"):
        print("dial-agent notify: no running agent; shown if one starts within a minute", file=sys.stderr)
    return 0


def cmd_pause(args) -> int:  # noqa: ARG001
    pause()
    print("paused: the agent releases the dial's port within a second (dial-agent resume to hand it back)")
    return 0


def cmd_resume(args) -> int:  # noqa: ARG001
    resume()
    print("resumed")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dial-agent",
        description="Feeds the M5Dial's Claude Usage and PC Stats apps from this computer.",
    )
    p.add_argument("--version", action="version", version=f"dial-agent {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="run in the foreground (Ctrl-C to stop)")
    r.add_argument("-v", "--verbose", action="store_true")
    r.add_argument("--after", type=int, help=argparse.SUPPRESS)  # pid of the agent this one replaces
    r.set_defaults(func=cmd_run)
    sub.add_parser("status", help="what the running agent is doing").set_defaults(func=cmd_status)
    sub.add_parser("update", help="check GitHub now and install a newer version").set_defaults(func=cmd_update)
    sub.add_parser("config", help="print the config file and its path").set_defaults(func=cmd_config)
    sub.add_parser("install", help="start now and at every login").set_defaults(func=cmd_install)
    sub.add_parser("uninstall", help="remove the login item").set_defaults(func=cmd_uninstall)
    n = sub.add_parser("notify", help="beep and show a line on the watch face (from scripts, CI, cron)")
    n.add_argument("text", nargs="+", help="what to show; ASCII, 31 characters fit")
    n.set_defaults(func=cmd_notify)
    sub.add_parser("pause", help="release the dial's serial port (for flashing / dial_remote)").set_defaults(func=cmd_pause)
    sub.add_parser("resume", help="take the port back after pause").set_defaults(func=cmd_resume)
    h = sub.add_parser("hooks", help="install/uninstall the Claude Code hooks that report session status")
    h.add_argument("action", choices=["install", "uninstall"])
    h.set_defaults(func=cmd_hooks)
    sub.add_parser("event", help=argparse.SUPPRESS).set_defaults(func=cmd_event)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    sys.exit(args.func(args))
