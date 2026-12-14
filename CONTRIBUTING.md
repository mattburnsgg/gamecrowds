# Contribute to GameCrowds

Thanks for helping. GameCrowds is a small, dependency-free Python package, and most of its rules exist so that a change in one place cannot quietly break another. This guide covers the local setup, how to propose a change and the checklists that keep the CLI, the MCP server and the integrations in step.

## Set up locally

Use Python 3.10 or later. From `oss/gamecrowds`:

```sh
python -m pip install --no-deps --no-build-isolation -e .
python -I -B -m unittest discover -s tests -v
```

The editable install needs `setuptools` 77 or later in the same environment. The suite runs offline against `tests/standin.py`, a local server that imitates Steam and YouTube with invented games, creators and videos. The local report tests use their own invented YouTube, Twitch and IGDB records in `tests/fixtures/dossier_world.py`. Keep provider calls on the stand-ins while you work.

Before you hand off a change that touches what ships, run the full release check from `oss/gamecrowds`:

```sh
python -m pip download --only-binary=:all: --dest /absolute/path/to/build-wheels "setuptools>=77" wheel packaging
python -I -B tools/release.py verify /absolute/path/to/new-candidate --wheels /absolute/path/to/build-wheels
```

`verify` stages the allowlisted files, builds the wheel and source archive offline, compares both against the allowlist, installs the wheel into a fresh environment and runs the suite. The candidate path must not exist yet and must sit outside `oss/gamecrowds`. Delete the candidate folder and its `-archives` sibling when you are done.

## Start with an issue

Open a short issue before a large pull request. Say what you tried, what happened and what you expected, with a made-up test app ID or a public Steam app ID that reproduces it. For a new provider or workflow, describe the request it makes and the key it needs before you write code, because GameCrowds keeps a careful list of everything that leaves the user's computer. Small fixes, test additions and documentation corrections can go straight to a pull request.

If an AI tool helped write your change, you are still its author. Run it yourself, read every line, and confirm the offline suite and the release check pass on your machine before you open the pull request.

Never paste API keys, client secrets, downloaded provider responses or local databases into an issue, a patch or a test. Report security problems privately as described in [SECURITY.md](oss/gamecrowds/SECURITY.md).

## Parity checklists

Several facts live in more than one file, and the tests check that they agree. Use these lists so the suite does not surprise you.

### Add an MCP tool

1. Define it in `src/gamecrowds/mcp_server.py`, in `TOOLS` or `_DOSSIER_TOOLS`, with an `inputSchema` and `annotations`.
2. Put the work in `src/gamecrowds/service.py` (or `dossier_service.py`) so the CLI and MCP server share it.
3. Add the matching subcommand to `src/gamecrowds/cli.py` when the tool has a command-line equivalent.
4. Add the tool with a description to `integrations/claude-desktop/manifest.json`. `tools/build_mcpb.py` refuses a bundle whose tools differ from the server.
5. Update every tool count: `EXPECTED_TOOL_COUNT` in `tools/build_mcpb.py`, `tools/installed_smoke.py`, `tests/test_mcp_and_e2e.py` and `tests/test_integrations.py`.
6. Update the count and the tool list in `README.md`, the count in `integrations/claude-code/README.md` and `integrations/claude-desktop/README.md`, and the workflow in `integrations/claude-code/skills/find-indie-creators/SKILL.md` if the tool belongs in it. The skill may name only real tools.
7. Keep every user-facing string free of semicolons. `tests/test_round4.py` checks messages, help text and MCP text.

### Add a report provider

1. Add its fixed routes to `ROUTES` in `src/gamecrowds/dossier_transport.py`.
2. Add bounded collection to `src/gamecrowds/dossier_sources.py`, with a request cap.
3. Map its switch in `_ENV` in `src/gamecrowds/dossier_service.py`, read its credentials there and make sure `doctor` reports its state and its `calls_at_most`.
4. Touch `src/gamecrowds/config.py` only if it needs a new host or key lookup there.
5. Add each new variable, blank, to `.env.example` and to the expected names in `check_env_example` in `tools/release.py`. The release check refuses a mismatch.
6. If MCP users need the switch, add it to `integrations/claude-code/.mcp.json` as `${NAME:-}` and to `LIVE_SWITCHES` in `tests/test_integrations.py`.
7. Document the switch, the credentials and exactly what the provider receives in `README.md` under "Your data and the live switches", and in the Claude Code README and skill when the switch is listed there.
8. Add invented responses to `tests/fixtures/dossier_world.py` and tests that run against them.

### Add a file to the package

1. Add its exact relative path to `FILES` in `tools/release.py`.
2. Add a matching `include` line to `MANIFEST.in`. The source archive check compares the two lists.
3. Describe it in `PACKAGE-CONTENTS.md`, with why it ships and where its data comes from.
4. Images go in `docs/assets/`, stay at 150 KB or less, and need a rights line in `NOTICE` or `THIRD-PARTY-NOTICES.md`. `tests/test_repo_docs.py` checks the size and every link in the README and this guide.

## Write for readers

`README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `BENCHMARK.md` and the integration Markdown files use no semicolons and no em dashes, and the tests check this. That includes code samples, so write shell steps on separate lines or join them with `&&`. Write for indie developers across genres in plain words.

## Good first contributions

- A new export format for `gamecrowds export`, next to JSON, CSV and Markdown
- More invented cases in `tests/fixtures/world.py` for names, sequels and look-alike titles
- Steam tag and store locale edge cases, with tests
- Corrections and clearer examples in the README and the integration guides

## License and conduct

GameCrowds' CLI and MCP code is licensed under AGPL-3.0-or-later. See [LICENSE](oss/gamecrowds/LICENSE) and [NOTICE](oss/gamecrowds/NOTICE) for the scope. The Glim artwork and diagrams under `docs/assets/` stay copyright Matt Burns.

Contributor terms (a DCO sign-off or a contributor license agreement) and a code of conduct are not published yet. For questions about either, or about a contribution you are unsure of, use [the GameCrowds contact page](https://gamecrowds.com/contact/). Release artifacts are staged and verified by the maintainer before publication.
