"""The docs are checked against the code they describe, so they cannot go stale
unnoticed: every key the firmware parses is in the README's wire format, the
README's config example equals the agent's defaults, and the version has release
notes. (The idea is phonebox's tools/check-release.py.)"""
import re
import tomllib
from pathlib import Path

import dial_agent

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _fenced_blocks(text: str, lang: str) -> list[str]:
    return re.findall(rf"```{lang}\n(.*?)```", text, re.S)


def _section(heading: str) -> str:
    """The README text from `heading` to the next heading of the same level."""
    level = heading.split(" ")[0]
    start = README.index(heading + "\n")
    rest = README[start + len(heading):]
    end = re.search(rf"^{re.escape(level)} ", rest, re.M)
    return rest[: end.start()] if end else rest


def test_readme_wire_format_covers_every_key_the_firmware_parses():
    firmware = (ROOT / "src/apps/utilities/pc_link/pc_link.cpp").read_text(encoding="utf-8")
    parsed = set(re.findall(r'strstr\(\w+, "\\"(\w+)\\"', firmware))
    assert {"cpu", "s", "vol", "cc", "alert", "hello"} <= parsed, "the parser moved; update this test"
    host_to_dial, dial_to_host = _fenced_blocks(_section("### Wire format"), "json")
    documented = set(re.findall(r'"(\w+)":', host_to_dial))
    assert parsed <= documented, f"README wire format is missing {sorted(parsed - documented)}"
    commands = set(re.findall(r'"(set\w+)"', (ROOT / "tools/dial_agent/link.py").read_text(encoding="utf-8")))
    assert commands and commands <= set(re.findall(r'"(\w+)":', dial_to_host))


def test_readme_config_example_equals_the_agent_defaults():
    from dial_agent.config import DEFAULT_CONFIG

    (example,) = _fenced_blocks(_section("### Configuration"), "toml")
    assert tomllib.loads(example) == tomllib.loads(DEFAULT_CONFIG)


def test_version_has_release_notes():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    assert dial_agent.__version__ == version
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## {re.escape(version)} \(\d{{4}}-\d{{2}}-\d{{2}}\)$", changelog, re.M), (
        f"CHANGELOG.md has no dated '## {version} (YYYY-MM-DD)' entry"
    )
