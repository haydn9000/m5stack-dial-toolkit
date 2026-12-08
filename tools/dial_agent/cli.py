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
    other = other_instance()
    if other:
        log.error("another dial-agent is already running (%s); stop it first "
                  "(`dial-agent uninstall`, or kill that pid)", other)
        return 2
    config = load_config()
    log.info("dial-agent %s starting (config: %s)", __version__, config_path())
    state = StateWriter()
    stop = threading.Event()

    def on_signal(signum, frame):  # noqa: ARG001
        log.info("stopping")
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    run_agent(config, state, stop)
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
    print(f"config:  {config_path()}")
    print(f"log:     {config_dir() / 'agent.log'}")
    return 0 if running else 1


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
    from .claude_code import record_event

    try:
        event = json.loads(sys.stdin.read() or "{}")
        record_event(event)
    except Exception as e:  # noqa: BLE001
        print(f"dial-agent event: {e}", file=sys.stderr)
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
    r.set_defaults(func=cmd_run)
    sub.add_parser("status", help="what the running agent is doing").set_defaults(func=cmd_status)
    sub.add_parser("config", help="print the config file and its path").set_defaults(func=cmd_config)
    sub.add_parser("install", help="start now and at every login").set_defaults(func=cmd_install)
    sub.add_parser("uninstall", help="remove the login item").set_defaults(func=cmd_uninstall)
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
