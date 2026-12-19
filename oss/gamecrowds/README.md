<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/gamecrowds-hero-banner.webp" alt="GameCrowds. Find creators who covered games like yours. See the videos that prove it. Open-source CLI, 17 local MCP tools, AGPL-3.0-or-later." width="880">
</p>

<p align="center">
  Find YouTubers and Twitch streamers who covered games like yours, with direct links to their videos, plus their public contact page when we find one. It's a free, open-source command-line tool and MCP server with 17 tools that runs on your own computer.
</p>

<p align="center">
  <a href="https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/LICENSE"><img alt="License: AGPL-3.0-or-later" src="https://img.shields.io/badge/license-AGPL--3.0--or--later-1b7f4c"></a>
  <img alt="Python 3.10 or later" src="https://img.shields.io/badge/python-3.10%2B-3776ab">
  <img alt="Runtime dependencies: 0" src="https://img.shields.io/badge/runtime%20dependencies-0-2ea44f">
  <img alt="MCP tools: 17" src="https://img.shields.io/badge/MCP%20tools-17-1b7f4c">
  <img alt="Offline tests: 414" src="https://img.shields.io/badge/offline%20tests-414-1b7f4c">
</p>

<p align="center">
  <a href="https://gamecrowds.com/game/hozy/">See a real example</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#use-it-with-your-ai-tool">AI tools and MCP</a> ·
  <a href="https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/BENCHMARK.md">Benchmark</a> ·
  <a href="https://gamecrowds.com">gamecrowds.com</a>
</p>

GameCrowds helps indie game developers across genres find the creators most likely to care about their game. Give it your Steam link and it finds comparable games, then shows you who covered them, with up to 5 latest proof videos per creator for readability so you can check each match yourself (while coverage tracking stores every matched video). It runs on your computer with your own free API keys, works from the command line or inside your AI tool through 17 MCP tools, and saves everything in local SQLite files you can export to JSON, CSV or Markdown.

## See a real result first

Before installing anything, check a live game report: [Hozy on gamecrowds.com](https://gamecrowds.com/game/hozy/) (every creator card links straight to the real YouTube or Twitch coverage behind the match).

<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/web-game-dossier.png" alt="gamecrowds.com Hozy game report page showing creator coverage cards with direct YouTube video links, subscriber counts, views and filter controls" width="760">
</p>

At [gamecrowds.com/try/](https://gamecrowds.com/try/), you can run free live lookups right in your browser (up to 3 new games a day) or browse 12 example game reports with no install. The site also includes [free browser tools](https://gamecrowds.com/tools/), the [Indie Steam Creator Outreach Kit](https://gamecrowds.com/playbook/), [Docs](https://gamecrowds.com/docs/), an [open-source overview](https://gamecrowds.com/open-source/), and [GameCrowds Pro](https://gamecrowds.com/pricing/) for hosted lookups, saved workspaces and automated alerts. The open-source CLI and MCP server below run locally on your own keys:

<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/web-try-lookup.png" alt="gamecrowds.com Try GameCrowds page showing Glim with a telescope, the Steam link search bar and featured example game reports" width="760">
</p>

GameCrowds aims for a short list you can trust and check yourself, so it favors accuracy over volume. In the latest horror benchmark ([BENCHMARK.md](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/BENCHMARK.md), test 4, v6), all 35 top picks were rated relevant, none of the 66 video links pointed to the wrong game, and the game nobody had covered got no false matches. That same run found 5 of the 136 creators known to have covered the test games, and the benchmark page explains why it missed the rest.

### Local open-source vs hosted GameCrowds Pro

The `AGPL-3.0-or-later` CLI and all 17 MCP tools stay free on your own API keys, with deterministic matching, zero AI prompts and zero scraped emails. If you'd rather skip API key setup and local schedules, [GameCrowds Pro](https://gamecrowds.com/pricing/) is live at $29/mo, or $9.99/mo for life for the Founding 20 studios with code `FANTASTICFOUNDER` (66% off, locked while active, cancel anytime).

| What you get | Local open-source (CLI and MCP) | Hosted GameCrowds Pro |
| --- | --- | --- |
| License and price | `AGPL-3.0-or-later`, free on your own keys | $29/mo standard, or $9.99/mo for life for Founding 20 (`FANTASTICFOUNDER`, 66% off) at [gamecrowds.com/pricing](https://gamecrowds.com/pricing/) |
| Keys and setup | Your own API keys and local schedules | No API key setup, 3 active games and 20 full lookups a month |
| Matching and exports | Deterministic matching, local SQLite, CSV, JSON and Markdown | Deterministic matching, saved reports, shortlists, private press kits and Steam UTM exports for each creator |
| Alerts and monitoring | Manual `gamecrowds refresh` and feed checks | Discord and Slack alerts when YouTubers or Twitch streamers cover your game, plus Weekly Radar email digests |

## Quickstart

You need Python 3.10 or later, Git and [pipx](https://pipx.pypa.io/stable/installation/).

```sh
git clone https://github.com/mattburnsgg/gamecrowds.git
cd gamecrowds
pipx install ./oss/gamecrowds
gamecrowds doctor
gamecrowds comps https://store.steampowered.com/app/1145350/
```

Replace `1145350` with any Steam app ID or store link from a similar game. Using `pipx` avoids system Python package restrictions (PEP 668), and on macOS or Linux you can run `python3` (or `py` on Windows) anywhere these docs show `python`.

`doctor` checks your setup and makes zero API calls. `comps` needs no key at all. Here is `comps` against the offline test fixture (`Lantern Hollow`, an invented horror game):

```text
Comps for Lantern Hollow (app 9100001). Comps are suggestions based on Steam tags, so edit them before you use them.
Scored with equal tag weights: every shared Steam tag counts the same. For weighted scoring, build a tag weight table with gamecrowds idf-build and set GAMECROWDS_IDF_PATH to it.
Key tags: Horror, Psychological Horror, Survival Horror

  #  app id    score   name  [how it was picked]
* 1  9200003   0.9926  Fogbound  [tag score]
* 2  9200004   0.9926  Fogbound 2  [tag score]
* 3  9200001   0.9907  Cellar Door  [tag score]
* 4  9200010   0.9844  Static Rooms  [tag score]
* 5  9200006   0.9841  Night Shift Clerk  [tag score]
  6  9200002   0.7662  The Quiet Ward  [tag score]

* = the 5 comps used for leads. In use now, after your edits:
   9200003  Fogbound  (tag score)
   9200004  Fogbound 2  (tag score)
   9200001  Cellar Door  (tag score)
   9200010  Static Rooms  (tag score)
   9200006  Night Shift Clerk  (tag score)

Add games from Steam's own list with --candidates: https://store.steampowered.com/recommended/morelike/app/9100001/
Edit the comps in use: gamecrowds edit-comps 9100001 --add <app id> --remove <app id>
```

The same offline test fixture run (`Lantern Hollow`) in a terminal, with equal tag weights and the scoring note under the first line:

<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/cli-comps.png" alt="Terminal output of gamecrowds comps for the offline test fixture Lantern Hollow, scored with equal tag weights, with five comps marked for leads" width="760">
</p>

Add a YouTube key and run `gamecrowds leads 1145350` for the creators who covered those comps. The [keys section](#keys-and-free-quotas) covers where to get one.

<details>
<summary>Verified staged source install</summary>

The quickstart installs straight from the folder. The staged install below is the one the release check verifies. It copies only the files on the [release allowlist](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/tools/release.py), including the shared report schema and test fixtures kept outside `oss/gamecrowds` in `shared/dossier/v1/`, so run it from the repository root.

1. Install `pipx` and restart your terminal:

   - Windows: `py -m pip install --user pipx`, then `py -m pipx ensurepath`
   - macOS: `brew install pipx`, then `pipx ensurepath` (or `python3 -m pip install --user pipx`, then `python3 -m pipx ensurepath`)
   - Ubuntu or Debian: `sudo apt install pipx`, then `pipx ensurepath`
   - Fedora: `sudo dnf install pipx`, then `pipx ensurepath`

2. Clone the repository and enter it:

   ```sh
   git clone https://github.com/mattburnsgg/gamecrowds.git
   cd gamecrowds
   ```

3. Stage and install. On Windows PowerShell:

   ```powershell
   $stage = Join-Path $env:TEMP ("GameCrowds core " + [guid]::NewGuid())
   py -I -B oss/gamecrowds/tools/release.py stage "$stage"
   if ($LASTEXITCODE -eq 0) { pipx install "$stage" }
   ```

   On macOS or Linux:

   ```sh
   work="$(mktemp -d)" &&
   stage="$(cd "$work" && pwd -P)/GameCrowds core" &&
   python3 -I -B oss/gamecrowds/tools/release.py stage "$stage" &&
   pipx install "$stage"
   ```

   To use `uv`, replace `pipx install "$stage"` with `uv tool install "$stage"`.

4. Check the install. Both commands read your local workspace and quotas without an external request:

   ```text
   gamecrowds status
   gamecrowds doctor
   ```

<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/cli-version-status.png" alt="Terminal output of gamecrowds --version and gamecrowds status on a synthetic local fixture, showing zero searches used" width="540">
</p>

</details>

## Why GameCrowds

- **Zero runtime dependencies.** The package uses the Python 3.10+ standard library and nothing else, so there is nothing extra to install or audit.
- **Stays on your computer.** Results live in SQLite files on your machine, and [Your data](#your-data-and-the-live-switches) lists every request that leaves it.
- **Works before you add a key.** Comps come from Steam tags with no key. Add your own free YouTube, Twitch or IGDB credentials when you want creator coverage.
- **Made for AI tools.** A native MCP server with 17 tools, a Claude Code plugin and a `.mcpb` bundle you open in Claude Desktop.
- **Tested offline.** 414 tests run offline against a local stand-in for Steam and YouTube, with no network access.

## What it does

- **Comparable games (comps).** Paste your game's Steam link for up to five comps, scored by shared Steam tags. Add an optional tag weight table so rare tags count for more. Add or remove comps before searching creators.
- **Coverage tracker.** Searches YouTube for videos of your own game. A video counts when its description links your Steam page, or when its title clearly names your game and not a sequel, a look-alike or a listicle. You confirm each video on the command line, and new searches never overwrite your decisions.
- **Creator leads and exports.** `leads` lists channels whose videos cover your comps, with up to 5 latest proof videos per creator for readability (while coverage tracking stores every matched video). Open the videos before you pitch, and export the list to CSV. The list has public channel links only, with no email addresses.
- **Creator reports and dedupe.** Run `doctor`, `scan`, `dedupe` and `export` for a local game report. `dedupe` splits creators into new creators to pitch and creators who already covered your game, based on what the scan found. You vet public communities by hand with `vet-community`, one reviewed thread and its rules at a time.
- **Pitch angles from Steam reviews.** Fetch recent player reviews of a comp into your AI tool to summarize what players praise and dislike. GameCrowds makes no LLM API call of its own.

Benchmark behavior and misses are documented in [benchmark results](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/BENCHMARK.md).

## Use it with your AI tool

Ask your AI tool for comps, creator leads or a game report in plain words, and it calls GameCrowds for you. Start the MCP server with `gamecrowds mcp` and connect it using one of the setups below. Your AI tool handles the conversation, so GameCrowds needs no LLM API key of its own.

<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/mcp-dossier-preview.webp" alt="The 17 GameCrowds MCP tools grouped by tier: setup checks, comps and coverage, free keyless feeds, local game report, and optional paid DataForSEO" width="820">
</p>

The 17 tools:

- **Zero-quota setup checks:** `quota_status`, `dossier_doctor`
- **Comps, coverage, leads and reviews:** `find_comps`, `track_coverage`, `list_coverage`, `find_leads`, `export_csv`, `comp_reviews`, `refresh_data`
- **Free keyless feeds:** `steam_news`, `steam_top_played`, `bluesky_posts`, `youtube_channel_feed`
- **Local game reports:** `dossier_scan`, `dossier_dedupe`, `dossier_export` (these build the game report on your own computer)
- **Optional paid DataForSEO:** `dataforseo_signals` (off by default, requires `GAMECROWDS_ENABLE_PAID_LIVE=1`, `DATAFORSEO_API_KEY` or `DATAFORSEO_LOGIN`/`DATAFORSEO_PASSWORD`, and `allow_paid: true` per call)

### Claude Code plugin

The plugin in [`integrations/claude-code`](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/integrations/claude-code/README.md) starts `gamecrowds mcp` with your keys read from your environment and adds a `find-indie-creators` skill for the comps, leads, dedupe and export workflow. Install GameCrowds first, then run these from the repository root:

```sh
claude plugin marketplace add ./oss/gamecrowds/integrations/claude-code
claude plugin install gamecrowds@gamecrowds
```

### Claude Code without the plugin

Add the server directly with `claude mcp add`, then check it with `claude mcp list` and ask for `quota_status`:

```sh
claude mcp add gamecrowds --scope user -e GAMECROWDS_YOUTUBE_API_KEY=your-key -- gamecrowds mcp
```

<p align="center">
  <img src="https://raw.githubusercontent.com/mattburnsgg/gamecrowds/main/oss/gamecrowds/docs/assets/setup-claude-code.webp" alt="Claude Code setup card: run claude mcp add gamecrowds --scope user -- gamecrowds mcp, check it with claude mcp list, then ask for quota_status" width="720">
</p>

### Claude Desktop extension

The extension in [`integrations/claude-desktop`](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/integrations/claude-desktop/README.md) is a `.mcpb` file you build once. From `oss/gamecrowds`, run `python tools/build_mcpb.py --out C:\path\to\gamecrowds-0.1.0.mcpb` (Windows) or `python3 tools/build_mcpb.py --out /absolute/path/gamecrowds-0.1.0.mcpb` (macOS and Linux) with an `--out` path that does not exist yet, then open the file in Claude Desktop. It carries GameCrowds itself, needs only Python 3.10 or later, and asks for your optional YouTube key in a masked field. Live report scans run from the command line, not from the extension.

If a desktop client does not inherit your shell `PATH`, replace `"gamecrowds"` in the snippets below with the full path from `where.exe gamecrowds` (Windows) or `which gamecrowds` (macOS and Linux).

<details>
<summary>Claude Desktop without the extension</summary>

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "gamecrowds": {
      "command": "gamecrowds",
      "args": ["mcp"],
      "env": {
        "GAMECROWDS_YOUTUBE_API_KEY": "your-key"
      }
    }
  }
}
```

</details>

<details>
<summary>Visual Studio Code (GitHub Copilot)</summary>

For your own use across workspaces, add GameCrowds to `~/.copilot/mcp-config.json` (`$COPILOT_HOME/mcp-config.json` when `COPILOT_HOME` is set). Copilot CLI reads the same file. To share the setup with a team, put the same entry in `.mcp.json` at the workspace root. Both files use a top-level `mcpServers` object:

```json
{
  "mcpServers": {
    "gamecrowds": {
      "type": "stdio",
      "command": "gamecrowds",
      "args": ["mcp"],
      "env": {
        "GAMECROWDS_YOUTUBE_API_KEY": "${GAMECROWDS_YOUTUBE_API_KEY}"
      },
      "tools": ["*"]
    }
  }
}
```

`${GAMECROWDS_YOUTUBE_API_KEY}` reads the key from your environment, so the file holds no secret and is safe to share. Older `.vscode/mcp.json` files use a `servers` key and belong to VS Code's deprecated Local harness.

</details>

<details>
<summary>Grok Build (formerly Cursor)</summary>

Add to `~/.cursor/mcp.json` (or `%USERPROFILE%\.cursor\mcp.json` on Windows):

```json
{
  "mcpServers": {
    "gamecrowds": {
      "command": "gamecrowds",
      "args": ["mcp"],
      "env": {
        "GAMECROWDS_YOUTUBE_API_KEY": "your-key"
      }
    }
  }
}
```

</details>

<details>
<summary>Codex CLI</summary>

Add to `~/.codex/config.toml`:

```toml
[mcp_servers.gamecrowds]
command = "gamecrowds"
args = ["mcp"]
env = { GAMECROWDS_YOUTUBE_API_KEY = "your-key" }
```

</details>

<details>
<summary>Gemini CLI</summary>

Add to `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "gamecrowds": {
      "command": "gamecrowds",
      "args": ["mcp"],
      "env": {
        "GAMECROWDS_YOUTUBE_API_KEY": "your-key"
      }
    }
  }
}
```

</details>

Optional environment entries you can add alongside `GAMECROWDS_YOUTUBE_API_KEY` inside `env`: `"GAMECROWDS_IDF_PATH"`, `"GAMECROWDS_ENABLE_DOSSIER_LIVE": "1"`, `"GAMECROWDS_DOSSIER_YOUTUBE": "1"`, `"GAMECROWDS_DOSSIER_TWITCH": "1"`, `"GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL": "1"`, `"GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID"` and `"GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET"`.

## Use it from the command line

```sh
gamecrowds comps https://store.steampowered.com/app/1145350/
gamecrowds edit-comps 1145350 --add 1145360 --remove 1234560
gamecrowds track 1145350
gamecrowds confirm 1145350 "https://www.youtube.com/watch?v=VIDEO_ID" --stage demo --format "first look" --language en
gamecrowds leads 1145350
gamecrowds export 1145350 leads
gamecrowds reviews 1145360
```

Pass `--candidates APP_ID ...` with titles from your game's Steam "More Like This" row and `--named APP_ID ...` for titles you directly compare yours against. Prefix any command with `--json` for machine-readable output, or run `gamecrowds --help` for the full list.

### Prepare and export a local game report

Enable the local capture, review and export switches in your terminal before you capture or scan records (export flags are checked both when a record is captured and when `export` runs):

- macOS or Linux:
  ```sh
  export GAMECROWDS_DOSSIER_STEAM_MANUAL=1
  export GAMECROWDS_DOSSIER_REVIEW_LINKS=1
  export GAMECROWDS_DOSSIER_YOUTUBE=1
  export GAMECROWDS_DOSSIER_EXPORT_STEAM=1
  export GAMECROWDS_DOSSIER_EXPORT_OWNER=1
  export GAMECROWDS_DOSSIER_EXPORT_YOUTUBE=1
  ```
- Windows PowerShell:
  ```powershell
  $env:GAMECROWDS_DOSSIER_STEAM_MANUAL = '1'
  $env:GAMECROWDS_DOSSIER_REVIEW_LINKS = '1'
  $env:GAMECROWDS_DOSSIER_YOUTUBE = '1'
  $env:GAMECROWDS_DOSSIER_EXPORT_STEAM = '1'
  $env:GAMECROWDS_DOSSIER_EXPORT_OWNER = '1'
  $env:GAMECROWDS_DOSSIER_EXPORT_YOUTUBE = '1'
  ```

Then prepare the run with your Steam app ID and three to five reviewed comp IDs, capture and confirm the target game proof, a creator `identity` and a coverage video, and export:

```text
gamecrowds doctor
gamecrowds scan 9100001 --comps 9200001 9200002 9200003
gamecrowds capture-dossier RUN https://store.steampowered.com/app/9100001/ --app 9100001 --kind steam_app --locale en-US --title "Lantern Hollow"
gamecrowds review-dossier RUN OBS_APP confirmed
gamecrowds capture-dossier RUN https://www.youtube.com/channel/UCtestaaaa --app 9100001 --kind identity --subject youtube:UCtestaaaa --title "Night Owl Plays"
gamecrowds review-dossier RUN OBS_ID confirmed
gamecrowds capture-dossier RUN "https://www.youtube.com/watch?v=vidLH000001" --app 9100001 --kind youtube_video --subject youtube:UCtestaaaa --published 2026-12-01
gamecrowds review-dossier RUN OBS_VIDEO confirmed --app 9100001
gamecrowds dedupe RUN
gamecrowds export RUN dossier --format csv
```

Replace `RUN` with the `run:...` ID returned by `scan`, and replace `OBS_APP`, `OBS_ID` and `OBS_VIDEO` with each `observation:...` ID printed by `capture-dossier` (or listed under `observations_for_review` in `dedupe`). `scan` without `--live` sets up the report and makes no API calls. Run a live scan with `gamecrowds scan 9100001 --run RUN --live --providers youtube` (or `twitch`, `igdb`), then confirm each pending video and creator identity with `review-dossier` (adding `--app APP_ID` for covered videos or articles, and enabling `GAMECROWDS_DOSSIER_EXPORT_TWITCH=1` before Twitch scans/exports) so `export` writes real rows instead of empty pending output.

Exports come in `json`, `csv` or `markdown`. On the command line, `gamecrowds export RUN dossier --format markdown` defaults to the current UTC time, or add `--as-of YYYY-MM-DDTHH:MM:SSZ` (at or after the run creation time, up to now) to set an earlier UTC view time. Through MCP, `dossier_export` takes `run`, `format` and an optional `as_of` parameter in the same format.

### More CLI commands

- **Coverage review:** `gamecrowds coverage <app> [--status unconfirmed|confirmed|rejected|filtered|all]` lists tracked YouTube videos by status without making API calls, and `gamecrowds reject <app> <video_id> [--note "..."]` marks a candidate video as not coverage of your game.
- **Local report review and hiding:** `gamecrowds vet-community <run> <identity> <thread> <rules>` marks a reviewed Reddit community with its confirmed thread and rules as vetted, `gamecrowds suppress-dossier <source> <identity>` permanently hides a creator, channel, game or proof link from future local `dedupe` results and `export` files, and `gamecrowds purge-expired` clears up to 500 expired cached payloads offline.
- **Retired Content Analysis stub:** `gamecrowds outlet-search <keyword>` always refuses live or paid requests and points you to `gamecrowds outlet-sample <file>` for reading saved local JSON samples.

### Optional: weighted comp scoring

With `GAMECROWDS_IDF_PATH` unset, every shared Steam tag counts the same, and the result says so. To weight rare tags more heavily, build a tag weight file from a set of Steam games and their tags that you're allowed to use (one JSON entry per game with `id` and `tag_ids`). Try the included example corpus offline from `oss/gamecrowds`:

```text
gamecrowds idf-build tests/fixtures/idf_corpus_synthetic.json gamecrowds-example-idf.tsv
```

Point `GAMECROWDS_IDF_PATH` to the generated TSV file (`$env:GAMECROWDS_IDF_PATH = 'C:/path/to/gamecrowds-example-idf.tsv'` in PowerShell or `export GAMECROWDS_IDF_PATH=/path/to/gamecrowds-example-idf.tsv` on macOS and Linux). PowerShell `$env:` variables apply only to the current terminal session, so re-set it in new terminals or use `setx GAMECROWDS_IDF_PATH "C:\path\to\gamecrowds-example-idf.tsv"` to persist it on Windows. Comp results then report that your table was used. If the variable is set but the file is missing or invalid, `comps` stops with an error instead of quietly falling back.

## Your data and the live switches

What leaves your machine:

- Steam's store, news and charts endpoints (`api.steampowered.com`) receive your app ID, comp app IDs, tag searches and game-name lookups, with no key.
- The YouTube Data API (`www.googleapis.com/youtube/v3/`) receives your game and comp titles as search queries, video IDs and channel IDs, along with your API key when you set one. During a live report scan, unreviewed games resolve their title from supplied info, local cache or Steam's keyless endpoint before falling back to the Steam URL.
- YouTube Channel RSS (`youtube.com/feeds/videos.xml`) receives only the `UC...` channel ID you request with `channel-feed` or `youtube_channel_feed`, with no key.
- Bluesky public search (`public.api.bsky.app`) receives only the search query you pass to `bluesky` or `bluesky_posts`, with no key.
- Twitch and IGDB are contacted only when enabled during a live Twitch or IGDB report scan. Twitch OAuth receives your Twitch client ID and secret and returns an app access token. Twitch then receives reviewed Twitch category IDs, and IGDB receives Steam app IDs, each with your client ID and that app access token.
- Optional paid DataForSEO (`api.dataforseo.com`) is contacted only when explicitly enabled (`--live --allow-paid` on the CLI, or `GAMECROWDS_ENABLE_PAID_LIVE=1` and `allow_paid: true` in MCP with your credentials), receiving only your query or keywords.
- Nothing is sent to any GameCrowds server.

GameCrowds keeps saved coverage in `gamecrowds.sqlite3` and local game reports in `dossiers-v1.sqlite3` inside `GAMECROWDS_HOME` (or your default local data folder). GameCrowds doesn't save video descriptions, hides anything that looks like an email address, and records when it fetched each YouTube video. If you run report scans regularly, schedule `gamecrowds purge-expired` too. It clears out old cached results without going online.

Live report providers are off by default. Each one needs its own switch and credentials, on the command line and through MCP alike:

- `GAMECROWDS_DOSSIER_YOUTUBE=1` with `GAMECROWDS_YOUTUBE_API_KEY` turns on YouTube checks in report scans.
- `GAMECROWDS_DOSSIER_TWITCH=1` with `GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID` and `GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET` turns on Twitch VOD scans (one page of results per scan) for games whose Twitch category you've confirmed.
- `GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL=1` turns on IGDB checks, using the same Twitch client ID and secret.
- `GAMECROWDS_ENABLE_DOSSIER_LIVE=1` gates only the MCP server. There, `dossier_scan` makes live calls only when the server started with this switch and the call passes `live: true`. The CLI does not read it.

`gamecrowds doctor` shows which providers are ready.

### Environment variables (.env.example)

GameCrowds reads settings from your shell or MCP client `env` block and never loads a `.env` file automatically. See [`.env.example`](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/.env.example) for the full blank list:

- **Core, quota and scoring:** `GAMECROWDS_YOUTUBE_API_KEY` (or supported alias `YOUTUBE_API_KEY`), `GAMECROWDS_HOME`, `GAMECROWDS_IDF_PATH`, `GAMECROWDS_DAILY_SEARCHES`, `GAMECROWDS_DAILY_UNITS`
- **Local report manual review and providers:** `GAMECROWDS_ENABLE_DOSSIER_LIVE`, `GAMECROWDS_DOSSIER_STEAM_MANUAL`, `GAMECROWDS_DOSSIER_REVIEW_LINKS`, `GAMECROWDS_DOSSIER_REVIEW_HOSTS`, `GAMECROWDS_DOSSIER_STEAM_LOCALES`, `GAMECROWDS_DOSSIER_YOUTUBE`, `GAMECROWDS_DOSSIER_TWITCH`, `GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL`, `GAMECROWDS_DOSSIER_IGDB_COMMERCIAL`, `GAMECROWDS_DOSSIER_IGDB_COMMERCIAL_ATTESTED`, `GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID`, `GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET`
- **Local report export gates (must be `1` at capture/scan time and export time):** `GAMECROWDS_DOSSIER_EXPORT_STEAM`, `GAMECROWDS_DOSSIER_EXPORT_OWNER`, `GAMECROWDS_DOSSIER_EXPORT_YOUTUBE`, `GAMECROWDS_DOSSIER_EXPORT_TWITCH`
- **Local request caps:** `GAMECROWDS_DOSSIER_YOUTUBE_SEARCHES`, `GAMECROWDS_DOSSIER_YOUTUBE_READS`, `GAMECROWDS_DOSSIER_TWITCH_PAGES`, `GAMECROWDS_DOSSIER_IGDB_REQUESTS`
- **Optional paid DataForSEO (off by default):** `GAMECROWDS_ENABLE_PAID_LIVE`, `DATAFORSEO_API_KEY` (or `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD`)

## All supported endpoints

| Endpoint | CLI command | MCP tool | Cost |
| --- | --- | --- | --- |
| Steam Store Browse, Tags, Query, Suggestions, Reviews | `comps`, `reviews` | `find_comps`, `comp_reviews` | Free, no key |
| Steam News | `gamecrowds news` | `steam_news` | Free, no key |
| Steam Top Played | `gamecrowds top-played` | `steam_top_played` | Free, no key |
| Bluesky public search | `gamecrowds bluesky` | `bluesky_posts` | Free, no key |
| YouTube Channel RSS | `gamecrowds channel-feed` | `youtube_channel_feed` | Free, no key, zero YouTube quota |
| YouTube Data API v3 (search, videos) | `track`, `leads`, `refresh`, `scan --live --providers youtube` | `track_coverage`, `find_leads`, `refresh_data`, `dossier_scan` | Free with your own key |
| Twitch Helix (videos) | `scan --live --providers twitch` | `dossier_scan` with `live: true` | Free with your own key |
| IGDB (games) | `scan --live --providers igdb` | `dossier_scan` with `live: true` | Free BYO key, same Twitch application |
| DataForSEO Google Ads Search Volume | `gamecrowds search-volume` | `dataforseo_signals` kind `search_volume` | Optional paid, off by default |
| DataForSEO YouTube Organic SERP | `gamecrowds serp-youtube` | `dataforseo_signals` kind `youtube_serp` | Optional paid, off by default |
| DataForSEO Google Organic SERP | `gamecrowds serp-google` | `dataforseo_signals` kind `google_serp` | Optional paid, off by default |
| Local outlet sample | `gamecrowds outlet-sample` | CLI only | Free, offline |

Paid DataForSEO endpoints stay off by default. Enable them on the CLI with `--live --allow-paid` or set `GAMECROWDS_ENABLE_PAID_LIVE=1` before starting the MCP server. Set `DATAFORSEO_API_KEY` (or `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD`) for the credentials. For the MCP `dataforseo_signals` tool, also pass `allow_paid: true` in the tool call.

## Keys and free quotas

| Provider | Key | What it costs you |
| --- | --- | --- |
| Steam store | None | Nothing. Store profiles, tag searches and player reviews need no key. |
| YouTube Data API v3 | `GAMECROWDS_YOUTUBE_API_KEY` | Google Cloud's default free quota is 100 searches and 10,000 units per day. |
| Twitch | `GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID` and `GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET` | Free with a Twitch developer application. |
| IGDB | The same Twitch client ID and secret | Free for non-commercial use, through the same Twitch application. |

To get a YouTube key, create a project in the [Google Cloud console](https://console.cloud.google.com/), enable "YouTube Data API v3" and restrict an API key to that API. Then set it in your shell:

- Windows (`cmd` or PowerShell): `setx GAMECROWDS_YOUTUBE_API_KEY "your-key"`, then open a new terminal
- macOS or Linux (`~/.zshrc` or `~/.bashrc`): `export GAMECROWDS_YOUTUBE_API_KEY=your-key`

`find_comps`, `comp_reviews`, `quota_status` and `dossier_doctor` use zero YouTube quota. One coverage search costs 1 search and 1 unit per 50 videos, a leads scan across five comps uses 5 searches and up to 5 video-detail units, plus 1 optional channel-detail unit when channels are uncached (capped by `--budget`), and `gamecrowds refresh` costs 1 unit per 50 saved videos plus 1 unit per 50 stale channels with zero searches. GameCrowds checks the remaining budget before the first network call and stops before it would exceed your daily allowance.

## How it works

```mermaid
flowchart LR
    A[Steam store link] --> B[Comparable games from Steam tags]
    B --> C[Creator coverage on your own keys]
    C --> D[Identity check on each video]
    D --> E[(Local SQLite)]
    E --> F[CLI tables]
    E --> G[CSV, JSON and Markdown exports]
    E --> H[17 MCP tools]
```

1. Steam's keyless Web API returns your game's tags. GameCrowds runs tag searches and scores the results by shared tags.
2. With your YouTube key set, it searches for videos of your comps and of your own game. Report scans can add Twitch VODs and IGDB game records when you turn those providers on.
3. Each video is checked before it counts. It needs a link to the game's Steam page in its description, or a title that names the right game and not a sequel, a look-alike or a listicle.
4. Everything lands in local SQLite. The CLI, the exports and the MCP tools all read the same store.

## For builders and contributors

GameCrowds is one Python package with a CLI and an MCP server on top of the same service layer. It has no third-party runtime dependency, and the tests replace every provider with a local stand-in.

| Module | What it holds |
| --- | --- |
| `cli.py` | The `gamecrowds` command and its subcommands |
| `mcp_server.py` | The stdio MCP server: JSON-RPC 2.0, one message per line, 17 tools |
| `service.py` | The operations behind both the CLI and the MCP server, returning plain data |
| `comps.py`, `names.py`, `idf.py` | The comp finder, shared name rules and optional tag weights |
| `steam.py`, `youtube.py`, `games.py` | Steam's keyless Web API, YouTube calls on your key and cached game facts |
| `matching.py`, `c1.py`, `genre.py`, `devchan.py` | The checks that confirm a video is about the right game, the same ones the benchmark used |
| `dossier_service.py`, `dossier_sources.py`, `dossier_transport.py` | Local game report scans, capped provider requests and the HTTP calls to each provider |
| `dossier.py`, `dossier_store.py` | Local report projection and its SQLite store |
| `store.py`, `config.py` | The local SQLite store, data folder and provider hosts |

Run the offline suite from `oss/gamecrowds`:

```sh
python -I -B -m unittest discover -s tests -v
```

The suite runs against a local test server that imitates Steam and YouTube (`tests/standin.py`), with invented games, creators and videos. Read [CONTRIBUTING.md](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/CONTRIBUTING.md) for the parity checklists before adding a tool, a provider or a file. Report security issues privately as described in [SECURITY.md](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/SECURITY.md). Reproducible bug reports belong in GitHub Issues, with your GameCrowds version, command or MCP tool name, operating system and a minimal reproduction using made-up example data. Remove API keys and private data first.

### Verify a local release candidate

```sh
python -I -B tools/release.py verify /absolute/path/to/gamecrowds-candidate --wheels /absolute/path/to/build-wheels
```

`verify` stages the allowlisted files, builds and inspects the wheel and source archive offline, installs the wheel into a fresh environment and runs the suite. For file-set validation alone, run `stage DESTINATION` or `check CANDIDATE`. See [package contents](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/PACKAGE-CONTENTS.md). For an editable development install, run `python -m pip install --no-deps --no-build-isolation -e .` inside `oss/gamecrowds`.

## License

GameCrowds' CLI and MCP code is licensed under the GNU Affero General Public License, version 3 or later (`AGPL-3.0-or-later`). Glim mascot artwork and custom diagrams under `docs/assets/` are copyright Matt Burns, all rights reserved. Editorial content, game imagery, brand assets and third-party data have separate rights. See [License](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/LICENSE), [Copyright and scope](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/NOTICE), [Third-party notices](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/THIRD-PARTY-NOTICES.md) and [Package inventory](https://github.com/mattburnsgg/gamecrowds/blob/main/oss/gamecrowds/PACKAGE-CONTENTS.md).

**Brand and Trademark Notice (AGPLv3 Section 7(e)):** Under Section 7(e) of the GNU Affero General Public License version 3, the `AGPL-3.0-or-later` code license does not grant permission to use the **GameCrowds** name, the **Glim** mascot name or artwork, or any GameCrowds brand logos or wordmarks. Those marks and brand assets are reserved separately by Matt Burns, and modified versions or forks must remove or replace them so downstream users are not misled about origin or endorsement.
