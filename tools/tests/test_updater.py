import json
import threading
from types import SimpleNamespace

import pytest

from dial_agent import updater
from dial_agent.autostart import own_entrypoint, receipt_entrypoints
from dial_agent.updater import Install, UpdateError, Updater, apply_update, parse_direct_url

OLD = "a" * 40
NEW = "b" * 40


def _direct_url(**vcs) -> str:
    return json.dumps({"url": "https://github.com/haydn9000/m5stack-dial-toolkit",
                       "vcs_info": {"vcs": "git", "commit_id": OLD, **vcs}})


def test_git_install_follows_its_branch():
    inst = parse_direct_url(_direct_url(requested_revision="main"))
    assert inst == Install("https://github.com/haydn9000/m5stack-dial-toolkit", "main", OLD)
    assert inst.repo == "haydn9000/m5stack-dial-toolkit"
    assert inst.spec == "dial-agent @ git+https://github.com/haydn9000/m5stack-dial-toolkit@main"


def test_git_install_without_a_revision_follows_main():
    assert parse_direct_url(_direct_url()).ref == "main"


@pytest.mark.parametrize("text", [
    None,
    "",
    "not json",
    json.dumps({"url": "file:///C:/dev/m5stack-dial-toolkit", "dir_info": {}}),   # uv tool install .
    _direct_url(requested_revision=NEW),                                         # pinned to a commit
])
def test_other_installs_do_not_update(text):
    assert parse_direct_url(text) is None


def _receipt(tmp_path, *names):
    eps = []
    for n in names:
        p = tmp_path / "bin" / n
        p.parent.mkdir(exist_ok=True)
        p.write_text("launcher")
        eps.append(f'{{ name = "{n}", install-path = "{p.as_posix()}" }}')
    (tmp_path / "uv-receipt.toml").write_text(
        '[tool]\nrequirements = []\nentrypoints = [\n' + ",\n".join(eps) + "\n]\n")
    return tmp_path


def test_entrypoint_comes_from_the_receipt_not_path(tmp_path, monkeypatch):
    prefix = _receipt(tmp_path, "dial-agent.exe")
    monkeypatch.setattr("shutil.which", lambda name: "C:/repo/.venv/Scripts/dial-agent.exe")
    assert own_entrypoint(prefix) == tmp_path / "bin" / "dial-agent.exe"


def test_entrypoint_without_a_receipt_is_the_running_command(tmp_path, monkeypatch):
    exe = tmp_path / "dial-agent.exe"
    exe.write_text("")
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert own_entrypoint(tmp_path / "none", argv0=str(tmp_path / "dial-agent")) == exe


def test_install_command():
    calls = []

    def uv(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    apply_update(Install("https://github.com/o/r", "main", OLD), run=uv, uv="uv")
    assert calls == [["uv", "tool", "install", "--force", "--reinstall-package", "dial-agent",
                      "dial-agent @ git+https://github.com/o/r@main"]]


def test_failed_install_says_why():
    def uv(cmd, **kw):
        return SimpleNamespace(returncode=2, stdout="", stderr="resolving\nerror: no network")

    with pytest.raises(UpdateError, match="no network"):
        apply_update(Install("https://github.com/o/r", "main", OLD), run=uv, uv="uv")


def test_helper_result_after_a_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("DIAL_AGENT_HOME", str(tmp_path))
    assert updater.take_helper_result() is None            # no update ran
    updater.result_path().write_text("0")
    assert updater.take_helper_result() is None            # it worked
    assert not updater.result_path().exists()
    updater.result_path().write_text("2")
    assert "exit 2" in updater.take_helper_result()


def test_helper_script_is_valid_python():
    compile(updater.HELPER, "update_helper.py", "exec")


class _State:
    def __init__(self):
        self.update = None

    def set(self, **fields):
        self.update = fields.get("update", self.update)


def _updater(fetch, apply=lambda inst: None, auto=True, windows=False):
    done = []
    u = Updater(auto, _State(), threading.Event(), lambda: done.append(1),
                install=Install("https://github.com/o/r", "main", OLD), fetch=fetch, apply=apply,
                windows=windows)
    return u, done


def test_same_commit_is_up_to_date():
    applied = []
    u, _ = _updater(lambda inst: OLD, apply=applied.append)
    assert u.check(apply=True) is False
    assert applied == [] and u.info["latest"] == OLD and u.info["error"] is None


def test_new_commit_is_installed():
    applied = []
    u, _ = _updater(lambda inst: NEW, apply=applied.append)
    assert u.check(apply=True) is True
    assert len(applied) == 1 and u.info["state"] == "restarting"


def test_windows_installs_after_the_agent_exits():
    checked = []
    u, _ = _updater(lambda inst: NEW, apply=checked.append, windows=True)
    assert u.check(apply=True) is True
    assert u.pending == u.install and u.info["state"] == "restarting"


def test_auto_off_only_reports():
    applied = []
    u, _ = _updater(lambda inst: NEW, apply=applied.append, auto=False)
    assert u.check(apply=False) is False
    assert applied == [] and u.info["latest"] == NEW


def test_failures_are_reported_and_the_agent_keeps_running():
    def fetch(inst):
        raise UpdateError("GitHub answered 503")

    u, _ = _updater(fetch)
    assert u.check(apply=True) is False
    assert "503" in u.info["error"]

    def apply(inst):
        raise UpdateError("uv tool install failed")

    u, _ = _updater(lambda inst: NEW, apply=apply)
    assert u.check(apply=True) is False
    assert u.info["state"] == "idle" and "uv" in u.info["error"]


def test_local_install_never_checks():
    u = Updater(True, _State(), threading.Event(), lambda: None, install=None,
                fetch=lambda inst: pytest.fail("checked"))
    u.run()
    assert u.info == {"mode": "local"}


def test_receipt_lists_only_our_launchers(tmp_path):
    prefix = _receipt(tmp_path, "dial-agent", "other-tool")
    assert receipt_entrypoints(prefix) == [tmp_path / "bin" / "dial-agent"]
