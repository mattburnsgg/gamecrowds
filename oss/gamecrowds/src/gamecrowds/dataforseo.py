"""DataForSEO helpers. Offline Content Analysis sample reading is the default.
Tier-1 live calls (search volume, YouTube SERP, Google SERP) require explicit opt-in
via GAMECROWDS_ENABLE_PAID_LIVE=1 and allow_paid=True in each call."""
from datetime import datetime, timezone
import http.client
import json
import ntpath
import os
from pathlib import Path
import re
from sys import float_info
import unicodedata
import urllib.error
import urllib.parse
from urllib.parse import unquote, urlsplit
import urllib.request

from . import config
from .steam import EMAIL


RESPONSE_PATH = ["v3", "content_analysis", "search", "live"]
MAX_BYTES = 1024 * 1024
MAX_ITEMS = 100
DEFAULT_LIMIT = 20
DEVICE_NAME = re.compile(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])$", re.IGNORECASE)


class DataForSEOError(ValueError):
    """A safe operation or response error for a terminal or AI client."""


class _NoRedirect(config.NoRedirect):
    pass


def _urlopen(req, timeout):
    return config.http_opener(_NoRedirect).open(req, timeout=timeout)


def decode_json(raw):
    if len(raw) > MAX_BYTES:
        raise DataForSEOError("The response file or download is too large. The limit is 1 MiB.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise DataForSEOError("Could not read the response as UTF-8 JSON.") from None


def envelope_value(value, expected):
    return type(value) is int and value == expected


def items_from(payload, limit):
    if not isinstance(payload, dict) or not envelope_value(payload.get("status_code"), 20000):
        raise DataForSEOError("DataForSEO did not report a successful response.")
    tasks = payload.get("tasks")
    if (not envelope_value(payload.get("tasks_count"), 1) or not envelope_value(payload.get("tasks_error"), 0)
            or not isinstance(tasks, list) or len(tasks) != 1 or not isinstance(tasks[0], dict)):
        raise DataForSEOError("Expected one successful Content Analysis task.")
    task = tasks[0]
    if not envelope_value(task.get("status_code"), 20000) or task.get("path") != RESPONSE_PATH:
        raise DataForSEOError("Expected a successful Content Analysis Search task.")
    results = task.get("result")
    if envelope_value(task.get("result_count"), 0) and (results is None or results == []):
        return [], False
    if (not envelope_value(task.get("result_count"), 1) or not isinstance(results, list)
            or len(results) != 1 or not isinstance(results[0], dict)):
        raise DataForSEOError("The response has an incomplete or unsupported result.")
    result = results[0]
    items = result.get("items")
    count, total = result.get("items_count"), result.get("total_count")
    if items is None and envelope_value(count, 0):
        items = []
    if (not isinstance(items, list) or len(items) > limit or not envelope_value(count, len(items))
            or type(total) is not int or total < count):
        raise DataForSEOError("The response has incomplete results or exceeds the requested limit.")
    return items, total > count


def controls(text):
    return any(unicodedata.category(char).startswith("C") for char in text)


def link_and_domain(value, secrets):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    decoded = unquote(value)
    folded = decoded.casefold()
    raw_folded = value.casefold()
    if (controls(decoded) or any(char.isspace() or char in "\\<>" for char in value)
            or any(secret and (secret.casefold() in folded or secret.casefold() in raw_folded) for secret in secrets)):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
            return None
        domain = parts.hostname.encode("idna").decode("ascii")
        domain_folded = domain.casefold()
        if (parts.port == 0 or not domain or any(char in "%<>\"'" for char in domain)
                or any(secret and secret.casefold() in domain_folded for secret in secrets)):
            return None
    except (UnicodeError, ValueError):
        return None
    return value, domain


def title_text(info, domain, secrets):
    value = info.get("main_title") or info.get("title")
    if not isinstance(value, str):
        return domain
    for secret in secrets:
        value = value.replace(secret, "[removed]")
    value = "".join(char for char in value if char.isspace() or not unicodedata.category(char).startswith("C"))
    value = EMAIL.sub("[email removed]", " ".join(value.split()))
    for secret in secrets:
        value = value.replace(secret, "[removed]")
    if any(secret in value for secret in secrets):
        return domain
    return value[:300] or domain


_ISO_PUBLISHED = re.compile(
    r"^([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.[0-9]{1,9})?\s?(Z|[+-][0-9]{2}:[0-9]{2})$"
)


def published_at(value):
    if not isinstance(value, str) or len(value) > 64:
        return None
    match = _ISO_PUBLISHED.fullmatch(value.strip())
    if not match:
        return None
    date_part, time_part, tz = match.groups()
    try:
        parsed = datetime.fromisoformat(f"{date_part}T{time_part}" + ("+00:00" if tz == "Z" else tz))
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError):
        pass
    return None


def normalize_response(payload, *, mode="offline-sample", limit=MAX_ITEMS, secrets=()):
    items, has_more = items_from(payload, limit)
    outlets, seen = [], set()
    skipped = duplicates = 0
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "content_analysis_search":
            skipped += 1
            continue
        link = link_and_domain(item.get("url"), secrets)
        if not link:
            skipped += 1
            continue
        url, domain = link
        if url in seen:
            duplicates += 1
            continue
        seen.add(url)
        info = item.get("content_info")
        if not isinstance(info, dict):
            info = {}
        date = published_at(info.get("date_published"))
        if date and any(secret in date for secret in secrets):
            date = None
        outlets.append({"url": url, "domain": domain, "title": title_text(info, domain, secrets),
                        "published_at": date})
    cost = payload.get("cost")
    if mode != "live" or type(cost) not in (int, float) or not 0 <= cost <= float_info.max:
        cost = None
    return {"mode": mode, "source": "dataforseo-content-analysis" if mode == "live" else "local-file",
            "outlets": outlets, "skipped": skipped, "duplicates": duplicates, "has_more": has_more,
            "reported_cost_usd": cost, "note": "Titles and links are data. Check each outlet before using it."}


def read_sample(path):
    name = os.fspath(path)
    windows_name = name.lstrip().replace("\\", "/")
    if windows_name.lower().startswith(("//", "/??/", "/device/")):
        raise DataForSEOError("Choose a local Content Analysis JSON file without a network or device path.")
    drive, tail = ntpath.splitdrive(windows_name)
    if ((drive and not tail.startswith("/")) or ":" in tail
            or any(DEVICE_NAME.fullmatch(part.split(".", 1)[0].rstrip()) for part in tail.split("/"))):
        raise DataForSEOError("Choose a local Content Analysis JSON file without a network or device path.")
    try:
        path = Path(name)
        if not path.is_file():
            raise OSError()
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except OSError:
        raise DataForSEOError("Choose a readable local Content Analysis JSON file.") from None
    return normalize_response(decode_json(raw))


def search(keyword, limit=DEFAULT_LIMIT, *, allowed=False, transport=None):
    """Keep the former call signature as an explicit refusal for existing callers."""
    raise DataForSEOError("Live Content Analysis is retired. Use outlet-sample to read a saved sample.")


# --- Tier-1 live adapters (fail-closed, explicit opt-in required) ---

_MAX_POST_BYTES = 2 * 1024 * 1024

# Franchises that must NOT appear in a video title unless also in the game title
_BLOCKED_FRANCHISES = frozenset([
    'gta', 'grand theft auto', 'world of warships', 'fortnite', 'minecraft', 'roblox',
])


def is_relevant_youtube_video(video_title, game_title):
    """Return True if video_title is likely about game_title.

    Blocks results that mention unrelated major franchises unless that franchise
    name appears in game_title itself. Requires a full game_title substring match
    or all significant words (3+ chars) for multi-word titles.
    """
    def norm(text):
        # Normalize apostrophes and punctuation, lowercase
        text = re.sub(r"[\u2018\u2019\u02bc]", "'", text.lower())
        text = re.sub(r"[^\w\s']", ' ', text)
        return ' '.join(text.split())

    title_norm = norm(video_title)
    game_norm = norm(game_title)

    if not game_norm:
        return False

    # Block unrelated franchise names using whole-word boundaries
    for franchise in _BLOCKED_FRANCHISES:
        pat = r'\b' + re.escape(franchise) + r'\b'
        if re.search(pat, title_norm) and not re.search(pat, game_norm):
            return False

    # Require whole-word game title presence
    if re.search(r'\b' + re.escape(game_norm) + r'\b', title_norm):
        return True

    game_words = game_norm.split()
    sig_words = [w for w in game_words if len(w) >= 3]
    if len(sig_words) >= 2 and all(re.search(r'\b' + re.escape(w) + r'\b', title_norm) for w in sig_words):
        return True

    return False


def _active_secrets():
    """Collect active DataForSEO credential strings in memory for output scrubbing."""
    secrets = []
    for var in ('DATAFORSEO_API_KEY', 'DATAFORSEO_LOGIN', 'DATAFORSEO_PASSWORD'):
        val = os.environ.get(var, '').strip()
        if val:
            secrets.append(val)
    auth = config.dataforseo_auth_header()
    if auth:
        secrets.append(auth)
        token = auth.removeprefix('Basic ').strip()
        if token:
            secrets.append(token)
    return tuple(dict.fromkeys(secrets))


def _scrub_field(raw, secrets=(), limit=None):
    """Strip C0/C1 control characters, active secrets, and email addresses from a text field."""
    value = str(raw or '')
    for secret in secrets:
        if secret:
            if len(secret) >= 4:
                value = re.sub(re.escape(secret), '[removed]', value, flags=re.IGNORECASE)
            else:
                value = value.replace(secret, '[removed]')
    value = ''.join(
        ' ' if char in '\t\n\r' else '' if unicodedata.category(char).startswith('C') else char
        for char in value
    )
    value = ' '.join(value.split())
    value = EMAIL.sub('[email removed]', value)
    for secret in secrets:
        if secret:
            if len(secret) >= 4:
                value = re.sub(re.escape(secret), '[removed]', value, flags=re.IGNORECASE)
            else:
                value = value.replace(secret, '[removed]')
    if any(secret and ((len(secret) >= 4 and secret.casefold() in value.casefold()) or (len(secret) < 4 and secret in value)) for secret in secrets):
        return ''
    return value[:limit] if limit is not None else value


def _post_tier1(path, payload_list, *, allowed=False):
    """POST to a DataForSEO tier-1 endpoint. Strictly fail-closed.

    Raises DataForSEOError unless allowed=True AND credentials are configured.
    Never logs credentials. Max 2 MiB response, 30 s timeout.
    """
    if not allowed:
        raise DataForSEOError(
            'DataForSEO live calls are off by default. Pass --live --allow-paid on the CLI, or set GAMECROWDS_ENABLE_PAID_LIVE=1 and allow_paid=true in MCP.')
    auth = config.dataforseo_auth_header()
    if not auth:
        raise DataForSEOError(
            'DataForSEO credentials are not set. '
            'Set DATAFORSEO_API_KEY or DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD.')
    base = config.dataforseo_base()
    standin = base != config.DATAFORSEO_BASE_DEFAULT
    url = base + path
    body = json.dumps(payload_list, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(
        url, data=body,
        headers={'Authorization': auth, 'Content-Type': 'application/json'},
        method='POST',
    )
    def _send():
        with _urlopen(req, timeout=30) as r:
            raw = r.read(_MAX_POST_BYTES + 1)
            remaining = getattr(r, 'length', None)
            if len(raw) <= _MAX_POST_BYTES and type(remaining) is int and remaining > 0:
                raise http.client.IncompleteRead(raw, remaining)
            return raw

    try:
        raw = config.read_with_retries(_send, standin=standin)
    except urllib.error.HTTPError as e:
        raise DataForSEOError('DataForSEO %s returned HTTP %d' % (path, e.code))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, RecursionError) as e:
        raise DataForSEOError('DataForSEO %s: network error (%s)' % (
            path, type(getattr(e, 'reason', None) or e).__name__))
    if len(raw) > _MAX_POST_BYTES:
        raise DataForSEOError('DataForSEO response exceeded 2 MiB')
    return decode_json(raw)


def _check_tier1_envelope(result):
    """Validate a tier-1 response envelope. Raises DataForSEOError on mismatch."""
    if not isinstance(result, dict):
        raise DataForSEOError('DataForSEO returned an unexpected response format.')
    if not envelope_value(result.get('status_code'), 20000):
        raise DataForSEOError('DataForSEO reported an error in the response.')
    if not envelope_value(result.get('tasks_error'), 0):
        raise DataForSEOError('DataForSEO reported task errors in the response.')
    tasks = result.get('tasks')
    if tasks is not None and not isinstance(tasks, list):
        raise DataForSEOError('DataForSEO returned an unexpected response format.')
    for task in (tasks or []):
        if not isinstance(task, dict) or not envelope_value(task.get('status_code'), 20000):
            raise DataForSEOError('DataForSEO reported a task-level error.')


def _safe_int(value, default=0):
    if isinstance(value, bool):
        return default
    try:
        return int(value or default)
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_cost(value):
    return float(value) if type(value) in (int, float) and 0 <= value <= float_info.max else 0.0


def search_volume(keywords, *, location_code=2840, language_code='en', allowed=False):
    """Fetch Google Ads search volume for up to 100 keywords in one live call.

    Requires GAMECROWDS_ENABLE_PAID_LIVE=1 and allow_paid=True.
    Returns mode, endpoint, cost and a list of keyword metrics.
    """
    cleaned = [str(k).strip() for k in (keywords or []) if str(k).strip()]
    if not cleaned:
        raise DataForSEOError('Provide at least one keyword for a search volume lookup.')
    if len(cleaned) > 100:
        raise DataForSEOError('Provide at most 100 keywords per search volume lookup.')
    payload = [{'keywords': cleaned, 'location_code': int(location_code),
                'language_code': str(language_code)}]
    result = _post_tier1('v3/keywords_data/google_ads/search_volume/live', payload, allowed=allowed)
    _check_tier1_envelope(result)
    secrets = _active_secrets()
    items = []
    for task in (result.get('tasks') or []):
        if not isinstance(task, dict):
            continue
        task_results = task.get('result')
        if not isinstance(task_results, list):
            continue
        for res in task_results:
            res_items = res.get('items') if isinstance(res, dict) else None
            if not isinstance(res_items, list):
                continue
            for item in res_items:
                if not isinstance(item, dict):
                    continue
                keyword = _scrub_field(item.get('keyword') or '', secrets, 300)
                monthly = item.get('monthly_searches') or []
                peak = None
                if isinstance(monthly, list) and monthly:
                    try:
                        peak = max(monthly, key=lambda x: _safe_int(x.get('search_volume') if isinstance(x, dict) else 0))
                    except (TypeError, ValueError):
                        peak = None
                items.append({
                    'keyword': keyword,
                    'monthly_searches': _safe_int(item.get('search_volume')),
                    'peak_month': ('%04d-%02d' % (_safe_int(peak.get('year')), _safe_int(peak.get('month')))) if isinstance(peak, dict) else None,
                    'peak_volume': _safe_int(peak.get('search_volume')) if isinstance(peak, dict) else 0,
                    'competition': _scrub_field(item.get('competition_level') or '', secrets, 64),
                })
    cost_usd = _safe_cost(result.get('cost'))
    return {'mode': 'live', 'endpoint': 'google_ads_search_volume', 'cost_usd': cost_usd, 'items': items}


def youtube_serp(query, *, game_title=None, limit=10, location_code=2840, language_code='en', allowed=False):
    """Search YouTube SERP via DataForSEO live organic endpoint.

    CRITICAL: depth is NOT sent because DataForSEO rejects it with 40501 on YouTube SERP.
    Optionally filters results through is_relevant_youtube_video when game_title is set.
    Requires GAMECROWDS_ENABLE_PAID_LIVE=1 and allow_paid=True.
    """
    if not isinstance(query, str) or not query.strip():
        raise DataForSEOError('Provide a non-empty search query.')
    limit = max(1, min(int(limit), 25))
    payload = [{'keyword': str(query), 'location_code': int(location_code),
                'language_code': str(language_code)}]
    # NOTE: 'depth' is intentionally omitted for YouTube SERP (DataForSEO returns 40501 otherwise)
    result = _post_tier1('v3/serp/youtube/organic/live/advanced', payload, allowed=allowed)
    _check_tier1_envelope(result)
    secrets = _active_secrets()
    videos = []
    for task in (result.get('tasks') or []):
        if not isinstance(task, dict):
            continue
        task_results = task.get('result')
        if not isinstance(task_results, list):
            continue
        for res in task_results:
            res_items = res.get('items') if isinstance(res, dict) else None
            if not isinstance(res_items, list):
                continue
            for item in res_items:
                if not isinstance(item, dict) or item.get('type') != 'video':
                    continue
                title = _scrub_field(item.get('title') or '', secrets, 300)
                if game_title and not is_relevant_youtube_video(title, game_title):
                    continue
                url_raw = str(item.get('url') or '')
                validated = link_and_domain(url_raw, secrets)
                if not validated:
                    continue
                url = validated[0]
                desc = _scrub_field(item.get('description') or '', secrets, 400)
                channel = _scrub_field(item.get('channel') or '', secrets, 200)
                videos.append({
                    'title': title,
                    'url': url,
                    'channel': channel,
                    'description': desc[:400],
                    'views': _safe_int(item.get('views_count') or item.get('views')),
                })
                if len(videos) >= limit:
                    break
            if len(videos) >= limit:
                break
    cost_usd = _safe_cost(result.get('cost'))
    return {'mode': 'live', 'endpoint': 'youtube_organic_serp', 'cost_usd': cost_usd, 'videos': videos}


_GOOGLE_REDIRECT = re.compile(r'https?://(?:www\.)?google\.com/', re.IGNORECASE)


def google_serp(query, *, limit=10, depth=10, location_code=2840, language_code='en', allowed=False):
    """Search Google organic SERP via DataForSEO live endpoint.

    Filters out google.com redirect URLs. Requires GAMECROWDS_ENABLE_PAID_LIVE=1 and allow_paid=True.
    """
    if not isinstance(query, str) or not query.strip():
        raise DataForSEOError('Provide a non-empty search query.')
    limit = max(1, min(int(limit), 10))
    depth = max(1, min(int(depth), 20))
    payload = [{'keyword': str(query), 'location_code': int(location_code),
                'language_code': str(language_code), 'depth': depth}]
    result = _post_tier1('v3/serp/google/organic/live/advanced', payload, allowed=allowed)
    _check_tier1_envelope(result)
    secrets = _active_secrets()
    results = []
    for task in (result.get('tasks') or []):
        if not isinstance(task, dict):
            continue
        task_results = task.get('result')
        if not isinstance(task_results, list):
            continue
        for res in task_results:
            res_items = res.get('items') if isinstance(res, dict) else None
            if not isinstance(res_items, list):
                continue
            for item in res_items:
                if not isinstance(item, dict) or item.get('type') != 'organic':
                    continue
                url_raw = str(item.get('url') or '')
                if _GOOGLE_REDIRECT.match(url_raw):
                    continue
                validated = link_and_domain(url_raw, secrets)
                if not validated:
                    continue
                url, domain = validated
                title = _scrub_field(item.get('title') or '', secrets, 300)
                desc = _scrub_field(item.get('description') or '', secrets, 400)
                results.append({
                    'title': title,
                    'url': url,
                    'domain': domain,
                    'description': desc[:400],
                })
                if len(results) >= limit:
                    break
            if len(results) >= limit:
                break
    cost_usd = _safe_cost(result.get('cost'))
    return {'mode': 'live', 'endpoint': 'google_organic_serp', 'cost_usd': cost_usd, 'results': results}
