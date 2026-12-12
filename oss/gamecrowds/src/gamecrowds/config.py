"""Where GameCrowds keeps its data, which hosts it calls, and how it finds your YouTube key.

Everything is read from the environment at the moment it is needed, so a test can point the tool at a
local stand-in by setting two variables, and the key is never held longer than one call.
"""
import os
import sys

STEAM_BASE_DEFAULT = 'https://api.steampowered.com/'
YOUTUBE_BASE_DEFAULT = 'https://www.googleapis.com/youtube/v3/'
BLUESKY_BASE_DEFAULT = 'https://public.api.bsky.app/'
YOUTUBE_RSS_BASE_DEFAULT = 'https://www.youtube.com/feeds/videos.xml'
DATAFORSEO_BASE_DEFAULT = 'https://api.dataforseo.com/'
KEY_VARS = ('GAMECROWDS_YOUTUBE_API_KEY', 'YOUTUBE_API_KEY')

# YouTube's default quota for a project (Google's "Quota Calculator" page, determine_quota_cost, read 2026-12-05):
# search.list has its own bucket of 100 calls a day, each call counting 1, and every other call draws on a pool of
# 10,000 units a day, videos.list costing 1 unit. Both reset at midnight US Pacific time (ruling R-OSS-7).
DAILY_SEARCHES_DEFAULT = 100
DAILY_UNITS_DEFAULT = 10000
LIST_UNITS = 1
REFRESH_AFTER_DAYS = 23   # status suggests a refresh for stored YouTube data fetched more than this many days ago


def steam_base():
    return os.environ.get('GAMECROWDS_STEAM_BASE', STEAM_BASE_DEFAULT)


def youtube_base():
    return os.environ.get('GAMECROWDS_YTAPI_BASE', YOUTUBE_BASE_DEFAULT)


def bluesky_base():
    base = os.environ.get('GAMECROWDS_BLUESKY_BASE', BLUESKY_BASE_DEFAULT)
    return base if base.endswith('/') else base + '/'


def youtube_rss_base():
    return os.environ.get('GAMECROWDS_YT_RSS_BASE', YOUTUBE_RSS_BASE_DEFAULT)


def dataforseo_base():
    base = os.environ.get('GAMECROWDS_DATAFORSEO_BASE', DATAFORSEO_BASE_DEFAULT)
    return base if base.endswith('/') else base + '/'


def dataforseo_auth_header():
    """Returns a Basic auth header value from DATAFORSEO_API_KEY (pre-encoded) or
    DATAFORSEO_LOGIN + DATAFORSEO_PASSWORD, or None when no credentials are set."""
    import base64
    api_key = os.environ.get('DATAFORSEO_API_KEY', '').strip()
    if api_key:
        return 'Basic ' + api_key
    login = os.environ.get('DATAFORSEO_LOGIN', '').strip()
    password = os.environ.get('DATAFORSEO_PASSWORD', '').strip()
    if login and password:
        return 'Basic ' + base64.b64encode((login + ':' + password).encode()).decode()
    return None


def paid_live_enabled():
    """True when the user has explicitly opted in to paid DataForSEO tier-1 calls."""
    return os.environ.get('GAMECROWDS_ENABLE_PAID_LIVE') == '1'


def daily_units():
    """The daily pool of units for every call except search.list."""
    try:
        return int(os.environ.get('GAMECROWDS_DAILY_UNITS', DAILY_UNITS_DEFAULT))
    except ValueError:
        return DAILY_UNITS_DEFAULT


def daily_searches():
    """The daily bucket of search.list calls."""
    try:
        return int(os.environ.get('GAMECROWDS_DAILY_SEARCHES', DAILY_SEARCHES_DEFAULT))
    except ValueError:
        return DAILY_SEARCHES_DEFAULT


def home():
    """The data folder: GAMECROWDS_HOME, else the platform's per-user data folder."""
    h = os.environ.get('GAMECROWDS_HOME')
    if h:
        return h
    if sys.platform == 'win32':
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        return os.path.join(base, 'gamecrowds')
    if sys.platform == 'darwin':
        return os.path.expanduser('~/Library/Application Support/gamecrowds')
    return os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'gamecrowds')


def db_path():
    return os.path.join(home(), 'gamecrowds.sqlite3')


def idf_path():
    return os.environ.get('GAMECROWDS_IDF_PATH', '')


def youtube_key():
    """The user's YouTube Data API key, from the environment only. Returns None when it is not set.
    The key is never printed, logged or written to a file."""
    for v in KEY_VARS:
        k = (os.environ.get(v) or '').strip()
        if k:
            return k
    return None
