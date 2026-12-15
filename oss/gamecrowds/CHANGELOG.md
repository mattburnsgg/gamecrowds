# Changelog

All notable changes to the GameCrowds open-source package (`oss/gamecrowds`) will be documented in this file.

## [0.1.0] - 2026-12-15

### Added

- **Dependency-free Python 3.10+ CLI (`gamecrowds`):**
  - Comparable game discovery and local scoring (`comps`, `edit-comps`, `idf-build`) using Steam store tags and optional custom tag weight tables (`GAMECROWDS_IDF_PATH`).
  - YouTube coverage tracker and creator lead discovery (`track`, `coverage`, `confirm`, `reject`, `leads`, `export`, `reviews`, `refresh`, `status`) backed by local SQLite storage (`gamecrowds.sqlite3`).
  - Local game report pipeline (`doctor`, `scan`, `dedupe`, `capture-dossier`, `review-dossier`, `vet-community`, `suppress-dossier`, `purge-expired`, `export ... dossier`) backed by `dossiers-v1.sqlite3` with JSON, CSV and Markdown exports and `--as-of` views.
  - Free keyless public feed commands (`news`, `top-played`, `bluesky`, `channel-feed`).
  - Local DataForSEO Content Analysis sample reader (`outlet-sample`), retired `outlet-search` refusal stub, and fail-closed optional paid DataForSEO commands (`search-volume`, `serp-youtube`, `serp-google`) gated behind `--live --allow-paid`.
- **Stdio MCP server (`gamecrowds mcp`):**
  - 17 MCP tools over JSON-RPC 2.0: `quota_status`, `dossier_doctor`, `find_comps`, `track_coverage`, `list_coverage`, `find_leads`, `export_csv`, `comp_reviews`, `refresh_data`, `steam_news`, `steam_top_played`, `bluesky_posts`, `youtube_channel_feed`, `dossier_scan`, `dossier_dedupe`, `dossier_export`, and fail-closed `dataforseo_signals`.
- **Editor and client integrations:**
  - Claude Code plugin (`integrations/claude-code/`) with environment-read `.mcp.json` and the `find-indie-creators` skill.
  - Deterministic Claude Desktop `.mcpb` bundle builder and validator (`integrations/claude-desktop/`, `tools/build_mcpb.py`).
- **Offline test and release verification:**
  - Offline unit test suite (`tests/`) against local stand-in servers for Steam, YouTube, Twitch, IGDB and DataForSEO.
  - Offline release staging and archive verification (`tools/release.py`), `LICENSE` (`AGPL-3.0-or-later`), `NOTICE` (including AGPLv3 Section 7(e) trademark notice) and `THIRD-PARTY-NOTICES.md`.
