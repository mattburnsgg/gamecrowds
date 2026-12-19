# GameCrowds extension for Claude Desktop

This folder builds `gamecrowds-<version>.mcpb`, a Claude Desktop extension that lets you ask Claude for comparable games and creator leads in plain words. It bundles the GameCrowds MCP server so it runs on your own computer. It needs Python 3.10 or later on your machine and nothing else. GameCrowds has no third-party Python dependencies, so the bundle carries the whole package.

## Build the bundle

From `oss/gamecrowds`:

- Windows (PowerShell or Command Prompt):

  ```powershell
  py tools/build_mcpb.py --out C:\path\to\gamecrowds-0.1.0.mcpb
  ```

- macOS or Linux (use `python3` if `python` isn't mapped):

  ```sh
  python3 tools/build_mcpb.py --out /absolute/path/gamecrowds-0.1.0.mcpb
  ```

Give `--out` a path that doesn't exist yet. The builder never overwrites a file. It uses only the Python standard library. It writes the archive the same way every time, checks the manifest against the MCPB manifest v0.3 rules, starts the bundled server once and confirms that its 17 tools match the manifest. To check a bundle you already have, run `python tools/build_mcpb.py --check PATH` (or `python3` on macOS and Linux).

## Install

Open the `.mcpb` file with Claude Desktop, or drag it into Settings, then Extensions. Claude Desktop asks for one optional setting, your **YouTube Data API v3 key**, and stores it securely. Creator leads and coverage tracking need it. Comps, Steam reviews and the setup checks work without it. The [main README](../../README.md#keys-and-free-quotas) shows how to create a free key. Leave the field blank and GameCrowds treats it as not set.

## Live report scans and safety limits

The extension supports local report preparation, dedupe and export, and intentionally disables live dossier scans (`GAMECROWDS_ENABLE_DOSSIER_LIVE`) and paid DataForSEO calls (`GAMECROWDS_ENABLE_PAID_LIVE` and DataForSEO credentials) for safety. Live YouTube, Twitch and IGDB report scans run from the local command line, for example `gamecrowds scan <app id> --run RUN --live --providers twitch igdb`, with the provider switches and Twitch credentials the [main README](../../README.md#prepare-and-export-a-local-game-report) lists.

## What data leaves your machine

- Steam's store, news and charts endpoints receive your app ID, comp app IDs, tag searches and game-name lookups, with no key.
- The YouTube Data API receives your game and comp titles as search queries, video IDs and channel IDs, along with your API key when you set one. When you run a live report scan from the command line or Claude Code, unreviewed games resolve their title from supplied info, local cache or Steam's keyless endpoint before falling back to the Steam store URL.
- YouTube Channel RSS receives only the `UC...` channel ID you request with `youtube_channel_feed`, with no key.
- Bluesky public search receives only the search query you pass to `bluesky_posts`, with no key.
- Twitch, IGDB and paid DataForSEO receive nothing from the extension. When you run a live Twitch or IGDB report scan from the command line or Claude Code, Twitch OAuth receives your Twitch client ID and secret and returns an app access token. Twitch then receives reviewed Twitch category IDs, and IGDB receives Steam app IDs, each with your client ID and that app access token.
- Nothing is sent to any GameCrowds server.

## What stays with you

You confirm coverage, edit comps and review the creators and videos in your report with the `gamecrowds` command line, so Claude can suggest but not decide. To use that command line too, install GameCrowds with the steps in the [main README](../../README.md#quickstart).

## License

GameCrowds is licensed under `AGPL-3.0-or-later`. The bundle includes the [license](../../LICENSE) and [copyright notice](../../NOTICE) (the GameCrowds name, Glim mascot and brand logos are reserved separately under AGPLv3 Section 7(e)).
