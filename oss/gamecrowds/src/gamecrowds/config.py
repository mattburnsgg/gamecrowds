"""Where GameCrowds keeps its data, which hosts it calls, and how it finds your YouTube key.

Everything is read from the environment at the moment it is needed, so a test can point the tool at a
local stand-in by setting two variables, and the key is never held longer than one call.
"""
import base64
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

STEAM_BASE_DEFAULT = 'https://api.steampowered.com/'
YOUTUBE_BASE_DEFAULT = 'https://www.googleapis.com/youtube/v3/'
BLUESKY_BASE_DEFAULT = 'https://public.api.bsky.app/'
YOUTUBE_RSS_BASE_DEFAULT = 'https://www.youtube.com/feeds/videos.xml'
DATAFORSEO_BASE_DEFAULT = 'https://api.dataforseo.com/'
KEY_VARS = ('GAMECROWDS_YOUTUBE_API_KEY', 'YOUTUBE_API_KEY')
_LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})
TRANSIENT_HTTP_CODES = frozenset((502, 503, 504))
RETRY_DELAYS = (0.5, 1.5)

# YouTube's default quota for a project (Google's "Quota Calculator" page, determine_quota_cost, read 2026-12-05):
# search.list has its own bucket of 100 calls a day, each call counting 1, and every other call draws on a pool of
# 10,000 units a day, videos.list costing 1 unit. Both reset at midnight US Pacific time (ruling R-OSS-7).
DAILY_SEARCHES_DEFAULT = 100
DAILY_UNITS_DEFAULT = 10000
LIST_UNITS = 1
REFRESH_AFTER_DAYS = 23   # status suggests a refresh for stored YouTube data fetched more than this many days ago
YOUTUBE_TTL_DAYS = 28     # conservative 28-day ceiling for stored YouTube channel metadata (under 30-day API limit)


def validate_base_url(env_name, default, *, trailing_slash=True):
    """Validate and normalize an API base URL override from the environment."""
    raw = os.environ.get(env_name)
    if raw is None:
        raw = default
    if not isinstance(raw, str):
        raise ValueError('%s must be an HTTP(S) base URL' % env_name)
    value = raw.strip()
    if not value or any(ord(c) < 0x20 or ord(c) == 0x7f or c.isspace() for c in value):
        raise ValueError('%s must be an HTTP(S) base URL without whitespace or control characters' % env_name)
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        raise ValueError('%s must be a valid URL' % env_name) from None
    scheme = parts.scheme.lower()
    if scheme not in ('http', 'https'):
        raise ValueError('%s must use https:// (or http:// for loopback only), not %s' % (env_name, scheme or 'empty scheme'))
    if parts.username is not None or parts.password is not None:
        raise ValueError('%s must not contain credentials' % env_name)
    host = (parts.hostname or '').lower()
    if not host:
        raise ValueError('%s must include a host' % env_name)
    if parts.fragment:
        raise ValueError('%s must not contain a URL fragment' % env_name)
    if scheme == 'http' and host not in _LOOPBACK_HOSTS:
        raise ValueError('%s requires https:// for non-loopback host %s' % (env_name, host))
    try:
        _ = parts.port
    except ValueError:
        raise ValueError('%s has an invalid port' % env_name) from None
    if trailing_slash:
        if parts.query:
            raise ValueError('%s must not contain a query string' % env_name)
        path = (parts.path or '/').rstrip('/') + '/'
        return urllib.parse.urlunsplit((scheme, parts.netloc, path, '', ''))
    return urllib.parse.urlunsplit((scheme, parts.netloc, parts.path, parts.query, ''))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_opener(redirect_cls=NoRedirect):
    """Build an OpenerDirector allowing HTTP/HTTPS only (FileHandler and FTPHandler disabled)."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.UnknownHandler(),
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        redirect_cls(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


def close_http_error(error):
    """Close an HTTPError response stream cleanly without masking the original error."""
    try:
        error.close()
    except Exception:
        pass


def read_with_retries(open_fn, *, standin=False, sleep_fn=time.sleep):
    """Run open_fn with bounded retries only for transient HTTP 502, 503 and 504 errors."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return open_fn()
        except urllib.error.HTTPError as e:
            close_http_error(e)
            if e.code in TRANSIENT_HTTP_CODES and attempt < len(RETRY_DELAYS):
                delay = 0 if standin else RETRY_DELAYS[attempt]
                if delay > 0:
                    sleep_fn(delay)
                continue
            raise


def steam_base():
    return validate_base_url('GAMECROWDS_STEAM_BASE', STEAM_BASE_DEFAULT)


def youtube_base():
    return validate_base_url('GAMECROWDS_YTAPI_BASE', YOUTUBE_BASE_DEFAULT)


def bluesky_base():
    return validate_base_url('GAMECROWDS_BLUESKY_BASE', BLUESKY_BASE_DEFAULT)


def youtube_rss_base():
    return validate_base_url('GAMECROWDS_YT_RSS_BASE', YOUTUBE_RSS_BASE_DEFAULT, trailing_slash=False)


def dataforseo_base():
    return validate_base_url('GAMECROWDS_DATAFORSEO_BASE', DATAFORSEO_BASE_DEFAULT)


def dataforseo_auth_header():
    """Returns a Basic auth header value from DATAFORSEO_API_KEY (pre-encoded) or
    DATAFORSEO_LOGIN + DATAFORSEO_PASSWORD, or None when no credentials are set."""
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
