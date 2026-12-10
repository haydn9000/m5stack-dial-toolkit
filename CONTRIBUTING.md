# Contributing

This is a small firmware + agent project; the rules below are what keeps it easy to change.

## Before you start

- **Small fixes** (a bug, a wrong label, a stale doc line): open a pull request straight away.
- **A new app, data source or wire-format change**: write a short design note in
  `docs/superpowers/specs/` first (intent, approaches considered, the decision) or open an issue.
  The firmware has ~116 KB of RAM free at the launcher and the wire format is shared by both sides,
  so those changes are worth a paragraph before the code.
- **One change per pull request.** A refactor, a feature and a dependency bump are three pull requests.

## Checks

Run what CI runs (`.github/workflows/ci.yml`) and say in the pull request what you ran:

```bash
uv sync --all-groups
uv run ruff check tools      # lint
uv run pytest                # agent tests, incl. the docs-vs-code checks in tools/tests/test_docs.py
pio run                      # firmware build
```

- A bug fix comes with a test that fails without the fix, where that is practical.
- Tests must not depend on the machine they run on: no real serial port, no live API, no reading
  the user's config directory. Fake the dial (`tools/tests/test_agent_loop.py` shows how).
- Firmware changes are tried on a dial. For anything on screen, attach a screenshot:
  `uv run python tools/dial_remote.py PORT "shot out.png"`. Watch the RAM figure `pio run`
  prints; the board has no PSRAM.

## Docs

- README.md is the user's view; CLAUDE.md is the maintainer's map; `docs/superpowers/specs/` holds
  the reasoning. A change that moves a file, a key or a default updates all three where they mention it.
- `tools/tests/test_docs.py` fails when the README's wire format or config example drift from the code,
  or the version in `pyproject.toml` has no entry in `CHANGELOG.md`.
- Add a line under **Unreleased** in `CHANGELOG.md` for anything a user would notice.

## Pull requests

- Describe what changes for the user, how it works, and how you tested it (the template asks).
- Contributions written with AI tools are welcome. You are still the author: read the diff, run the
  checks, and make sure the description matches what the code does.

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
