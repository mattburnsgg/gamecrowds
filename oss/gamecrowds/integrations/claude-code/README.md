# GameCrowds plugin for Claude Code

This plugin lets you ask Claude Code for comparable games, creator leads and a local game report in plain words. It connects Claude Code to the GameCrowds MCP server on your computer and adds a `find-indie-creators` skill that walks Claude through setup checks, comps, creator leads, report dedupe and export. You keep every decision on the command line.

## Before you install

The plugin starts the `gamecrowds` command, so install GameCrowds first with the steps in the [main README](../../README.md#quickstart). Check that `gamecrowds status` runs in a new terminal.

## Install

From the repository root:

```sh
claude plugin marketplace add ./oss/gamecrowds/integrations/claude-code
claude plugin install gamecrowds@gamecrowds
```

Restart Claude Code, then run `/mcp` to see the `gamecrowds` server and its 17 tools.

## Add your free YouTube key

`find_comps`, `comp_reviews` and the zero-quota checks work without a key. Creator leads and coverage tracking need a YouTube Data API v3 key on the free Google Cloud quota. The [main README](../../README.md#keys-and-free-quotas) shows how to create one.

Set the key in your shell before you start Claude Code. The plugin's `.mcp.json` reads it from your environment, so no key is written to any file.

- Windows: `setx GAMECROWDS_YOUTUBE_API_KEY "your-key"`, then open a new terminal
- macOS or Linux: add `export GAMECROWDS_YOUTUBE_API_KEY=your-key` to `~/.zshrc` or `~/.bashrc`

Live Twitch and IGDB report scans also read `GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID` and `GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET` the same way.

## Turn on live report scans

Live report scans stay off until you set these in your shell before you start Claude Code. The plugin passes each one through when it's set.

- `GAMECROWDS_ENABLE_DOSSIER_LIVE=1` lets the MCP `dossier_scan` tool make live calls. The command line doesn't need it.
- `GAMECROWDS_DOSSIER_YOUTUBE=1` turns on YouTube report scans, which use your YouTube key.
- `GAMECROWDS_DOSSIER_TWITCH=1` turns on Twitch report scans, which use your Twitch client ID and secret.
- `GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL=1` turns on IGDB report scans, which use the same Twitch credentials.

## What data leaves your machine

- Steam's store, news and charts endpoints (`api.steampowered.com`) receive your app ID, comp app IDs, tag searches and game-name lookups, with no key.
- The YouTube Data API (`www.googleapis.com/youtube/v3/`) receives your game and comp titles as search queries, video IDs and channel IDs, along with your API key when you set one. During a live report scan, unreviewed games resolve their title from supplied info, local cache or Steam's keyless endpoint before falling back to the Steam store URL.
- YouTube Channel RSS (`www.youtube.com/feeds/videos.xml`) receives only the `UC...` channel ID you request with `youtube_channel_feed`, with no key.
- Bluesky public search (`public.api.bsky.app`) receives only the search query you pass to `bluesky_posts`, with no key.
- Twitch and IGDB are contacted only during a live Twitch or IGDB report scan. Twitch OAuth receives your Twitch client ID and secret and returns an app access token. Twitch then receives reviewed Twitch category IDs, and IGDB receives Steam app IDs, each with your client ID and that app access token.
- Optional paid DataForSEO (`api.dataforseo.com`) is contacted only when `GAMECROWDS_ENABLE_PAID_LIVE=1`, DataForSEO credentials are set, and `dataforseo_signals` is called with `allow_paid: true`, receiving only the query or keywords you send.
- Nothing is sent to any GameCrowds server.

## Check it

```sh
claude plugin validate ./oss/gamecrowds/integrations/claude-code
```

## License

GameCrowds' CLI and MCP code is licensed under `AGPL-3.0-or-later`. See the [license](../../LICENSE) and the [copyright and trademark notice](../../NOTICE) (the GameCrowds name, Glim mascot and brand logos are reserved separately under AGPLv3 Section 7(e)).
