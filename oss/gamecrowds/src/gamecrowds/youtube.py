"""YouTube Data API calls on the user's own key: search.list (1 call from its own daily bucket of 100 searches)
and videos.list (1 unit per 50 ids, from the daily pool of 10,000 units).

The call pattern follows GameCrowds' benchmark client (research ytapi.py, version 6):
- the key is read from the environment inside each call and never printed, logged or stored;
- every call is one line in the call log (store.api_calls): time, endpoint, what was sent with the key
  left out and a page number in place of any page token, the bucket and the cost in it, and our own status
  class (ok, HTTP 4xx, HTTP 5xx, network error); no item count, reason text or other value the API returned;
- every stored value carries fetched_at;
- description fields are deleted before anything leaves this module. The only thing read from a
  description is which Steam app ids it links to, and that is done in memory before the text is dropped.

A per-command budget and the daily quota are checked before every call, and a call that would pass
either is not made.
"""
import datetime
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config
from .steam import EMAIL
from .store import now

MIN_GAP = 0.25
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_last = [0.0]
STEAM_LINK = re.compile(r'(?:store\.steampowered\.com/(?:agecheck/)?app|steamcommunity\.com/app|s\.team/a)/(\d+)', re.I)
_TRADEMARK = re.compile(r'[\u2122\u00ae\u00a9]')


class _NoRedirect(config.NoRedirect):
    pass


def _urlopen(req, timeout):
    return config.http_opener(_NoRedirect).open(req, timeout=timeout)


class YouTubeError(Exception):
    pass


class PartialSearch(YouTubeError):
    """A later search page failed. .ids holds the video ids the earlier pages returned, so the caller can keep
    what the searches already made bought."""

    def __init__(self, msg, ids):
        super().__init__(msg)
        self.ids = ids


class PartialVideos(YouTubeError):
    """A videos.list batch failed. .recs and .links hold every batch that finished (descriptions already dropped,
    records already written to the store), and .unread the ids not read, so the caller can keep what the units
    already spent bought. When the first batch fails, .recs and .links are empty and .unread holds every id."""

    def __init__(self, msg, recs, links, unread):
        super().__init__(msg)
        self.recs, self.links, self.unread = recs, links, unread


class Budget:
    """What one command may spend, checked before every call: units from the daily pool (limit, spent), and
    search.list calls (search_limit, searches), capped at the searches the command planned. searches=None sets
    no per-command search cap (the daily search guard still applies)."""

    def __init__(self, units, searches=None):
        self.limit = int(units)
        self.spent = 0
        self.search_limit = None if searches is None else int(searches)
        self.searches = 0

    def take(self, units):
        if self.spent + units > self.limit:
            raise YouTubeError('budget reached: this command may spend %s and has spent %d. The next call needs %s. '
                               'Run it again with a larger --budget.' % (_units(self.limit), self.spent, _units(units)))
        self.spent += units

    def take_search(self):
        if self.search_limit is not None and self.searches + 1 > self.search_limit:
            raise YouTubeError('budget reached: this command planned %s and has made %d.'
                               % (_searches(self.search_limit), self.searches))
        self.searches += 1


def _searches(n):
    return '%d search%s' % (n, '' if n == 1 else 'es')


def _units(n):
    return '%d unit%s' % (n, '' if n == 1 else 's')


def strip_desc(obj):
    """Drops every key named description or desc, at any depth."""
    if isinstance(obj, dict):
        return {k: strip_desc(v) for k, v in obj.items() if k not in ('description', 'desc')}
    if isinstance(obj, list):
        return [strip_desc(v) for v in obj]
    return obj


def _nth_sunday(year, month, n):
    d = datetime.date(year, month, 1)
    d += datetime.timedelta(days=(6 - d.weekday()) % 7)       # first Sunday
    return d + datetime.timedelta(weeks=n - 1)


def _pacific_dst(t):
    """True when the UTC instant t falls in US Pacific daylight time: from 2am PST on the second Sunday in
    March (10:00 UTC) to 2am PDT on the first Sunday in November (09:00 UTC)."""
    y = t.year
    start = datetime.datetime.combine(_nth_sunday(y, 3, 2), datetime.time(10), datetime.timezone.utc)
    end = datetime.datetime.combine(_nth_sunday(y, 11, 1), datetime.time(9), datetime.timezone.utc)
    return start <= t < end


def quota_day_start(ts=None):
    """Start of the current YouTube quota day, which resets at midnight US Pacific time: 08:00 UTC in
    standard time (PST, UTC-8) and 07:00 UTC in daylight time (PDT, UTC-7). Computed with the US rule
    (second Sunday in March to first Sunday in November, switching at 2am local), standard library only."""
    t = ts or datetime.datetime.now(datetime.timezone.utc)
    local_date = (t - datetime.timedelta(hours=7 if _pacific_dst(t) else 8)).date()
    for off in (8, 7):   # midnight falls before the 2am switch, so it takes that night's earlier offset
        cand = datetime.datetime.combine(local_date, datetime.time(0), datetime.timezone.utc) + datetime.timedelta(hours=off)
        if _pacific_dst(cand) == (off == 7):
            return cand.strftime('%Y-%m-%dT%H:%M:%SZ')
    raise AssertionError('no Pacific midnight for %s' % local_date)


def precheck(store, budget, units, searches=0):
    """Before a command's first call: its whole estimated cost, `searches` search.list calls and `units` units, must
    fit its budget and what is left of both daily buckets, so a guard never stops a command part-way and wastes
    what was already spent."""
    if not config.youtube_key():
        raise YouTubeError('no YouTube key: set GAMECROWDS_YOUTUBE_API_KEY (or YOUTUBE_API_KEY) in the environment '
                           'of the command or of the MCP server')
    if units > budget.limit:
        raise YouTubeError('this command needs up to %s and its budget is %d. No call was made. '
                           'Run it again with --budget %d or more.' % (_units(units), budget.limit, units))
    day = quota_day_start()
    s_left = config.daily_searches() - store.searches_since(day)
    u_left = config.daily_units() - store.units_since(day)
    if searches > s_left or units > u_left:
        raise YouTubeError('this command needs up to %s and %s. Left today: %s of the daily %d and %s of the daily %d '
                           '(the quota day started %s). No call was made.'
                           % (_searches(searches), _units(units), _searches(max(s_left, 0)), config.daily_searches(),
                              _units(max(u_left, 0)), config.daily_units(), day))


def _call(store, budget, endpoint, params, units, page=None):
    """One call. A search.list call counts 1 in the searches bucket (units is ignored for it); every other call
    costs `units` from the units pool."""
    k = config.youtube_key()
    if not k:
        raise YouTubeError('no YouTube key: set GAMECROWDS_YOUTUBE_API_KEY (or YOUTUBE_API_KEY) in the environment '
                           'of the command or of the MCP server')
    day = quota_day_start()
    if endpoint == 'search':
        bucket, cost = 'searches', 1
        used = store.searches_since(day)
        if used + 1 > config.daily_searches():
            raise YouTubeError('daily search guard: %s of the daily %d used since %s, and this call needs 1 search'
                               % (_searches(used), config.daily_searches(), day))
        budget.take_search()
    else:
        bucket, cost = 'units', units
        used = store.units_since(day)
        if used + units > config.daily_units():
            raise YouTubeError('daily quota guard: %s of the daily %d used since %s, and this call needs %s'
                               % (_units(used), config.daily_units(), day, _units(units)))
        budget.take(units)
    # At most 4 calls a second against YouTube itself; no pacing against a local stand-in.
    base = config.youtube_base()
    standin = base != config.YOUTUBE_BASE_DEFAULT
    gap = (0 if standin else MIN_GAP) - (time.time() - _last[0])
    if gap > 0:
        time.sleep(gap)
    logged = {x: v for x, v in params.items() if x != 'pageToken'}
    if params.get('pageToken'):
        logged['page'] = page if page is not None else 'next'
    url = base + endpoint + '?' + urllib.parse.urlencode(params)
    headers = {'User-Agent': 'gamecrowds-open/0.1', 'X-Goog-Api-Key': k}

    def _send():
        with _urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            raw = r.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError('response exceeded size limit')
            remaining = getattr(r, 'length', None)
            if type(remaining) is int and remaining > 0:
                raise http.client.IncompleteRead(raw, remaining)
            parsed = json.loads(raw.decode('utf-8'))
            if not isinstance(parsed, dict):
                raise ValueError('unexpected response type')
            return parsed

    try:
        data = config.read_with_retries(_send, standin=standin)
        res, msg = 'ok', None
    except urllib.error.HTTPError as e:
        data, res = None, 'HTTP %dxx' % (e.code // 100)
        msg = 'YouTube %s returned HTTP %d. Check that the key is valid, the YouTube Data API is enabled for it, and quota is left.' % (endpoint, e.code)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, RecursionError) as e:
        # Network-layer failures, including a response cut off mid-body (http.client.IncompleteRead), which is not
        # an OSError: the call is logged with its cost below, then raised as a YouTubeError like any other failure.
        data, res = None, 'network error'
        msg = 'YouTube %s: network error (%s)' % (endpoint, type(getattr(e, 'reason', None) or e).__name__)
    _last[0] = time.time()
    store.log_call(endpoint, urllib.parse.urlencode(logged), cost, res, bucket)
    del headers, k, url
    if data is None:
        raise YouTubeError(msg)
    return data


def search(store, budget, q, pages=1, order='date', published_after=None, keep=None):
    """search.list for videos matching q, up to `pages` pages of 50. Returns video ids in result order.
    part=id: nothing but the ids comes back, so no search snippet is ever held.
    keep: called with the ids found so far after every page, so the caller can save what it paid for at once."""
    ids, token = [], None
    for p in range(1, int(pages) + 1):
        params = {'part': 'id', 'type': 'video', 'videoCategoryId': '20', 'maxResults': 50, 'q': q, 'order': order}
        if published_after:
            params['publishedAfter'] = published_after
        if token:
            params['pageToken'] = token
        try:
            data = _call(store, budget, 'search', params, 0, page=p)
        except YouTubeError as e:
            if ids:
                raise PartialSearch('search page %d failed: %s' % (p, e), ids)
            raise
        items = data.get('items')
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                id_obj = it.get('id')
                v = id_obj.get('videoId') if isinstance(id_obj, dict) else None
                if isinstance(v, str) and v and v not in ids:
                    ids.append(v)
        if keep:
            keep(list(ids))
        token = data.get('nextPageToken')
        if not token:
            break
    return ids


_CHANNEL_HANDLE = re.compile(r'^@[A-Za-z0-9._-]{1,64}$')
_YT_ABOUT_CONTACT = re.compile(r'^https://(?:www\.)?youtube\.com/@[A-Za-z0-9._-]{1,64}/about$')
_CONTACT_HOSTS = frozenset({'linktr.ee', 'beacons.ai', 'solo.to', 'bio.link', 'carrd.co'})
_CONTACT_PATH = re.compile(r'/(?:contact|press|business|submit|submissions|inquiries|booking)(?:[/?#]|$)', re.I)
_GOOGLE_FORM_PATH = re.compile(
    r'^/forms/(?:u/\d+/)?d/(?:e/)?[A-Za-z0-9_-]{8,}(?:/(?:viewform|prefill))?/?$',
    re.I | re.A,
)
_FORMS_GLE_PATH = re.compile(r'^/[A-Za-z0-9_-]{4,64}/?$')
_HTTPS_URL = re.compile(r'\bhttps://[^\s<>"{}|\\^`\[\]]{4,220}', re.I)


def unquote_bounded(value, max_passes=3):
    """Repeatedly percent-decode value up to max_passes times until stable."""
    if not isinstance(value, str):
        return ''
    current = value
    for _ in range(max_passes):
        decoded = urllib.parse.unquote(current)
        if decoded == current:
            break
        current = decoded
    return current


def has_residual_encoding(value):
    """Return True when an extra percent-decode pass would still change value."""
    return isinstance(value, str) and urllib.parse.unquote(value) != value


def url_hides_email(url):
    """Return True if url holds an email address, disallowed '@', or residual nested encoding."""
    if not isinstance(url, str) or not url:
        return False
    decoded = unquote_bounded(url, max_passes=3)
    if has_residual_encoding(decoded):
        return True
    if 'mailto:' in url.lower() or 'mailto:' in decoded.lower():
        return True
    if _YT_ABOUT_CONTACT.fullmatch(decoded) and '..' not in decoded:
        return False
    return bool(EMAIL.search(url) or EMAIL.search(decoded) or '@' in url or '@' in decoded)


def _normalize_google_form_url(host, path):
    """Return canonical query-free Google Forms URL when path matches allowed rules, else None."""
    if host == 'docs.google.com':
        return 'https://docs.google.com%s' % path if _GOOGLE_FORM_PATH.fullmatch(path) else None
    if host == 'forms.gle':
        return 'https://forms.gle%s' % path if _FORMS_GLE_PATH.fullmatch(path) else None
    return None


def is_contact_candidate(host, path):
    """Return True when HTTPS host and path match an allowed contact hub, Google Form, or contact path."""
    if host in ('docs.google.com', 'www.docs.google.com', 'forms.gle', 'www.forms.gle'):
        return _normalize_google_form_url(host, path) is not None
    if path in ('', '/') or '..' in path:
        return False
    is_hub = host in _CONTACT_HOSTS or host.endswith('.carrd.co')
    return bool(is_hub or _CONTACT_PATH.search(path))


def _split_clean_https(url):
    """Return (parts, lowercase_host) for a credential-free, port-free HTTPS URL, else (None, None)."""
    try:
        parts = urllib.parse.urlsplit(url)
        raw_host = parts.hostname
        port = parts.port
    except ValueError:
        return None, None
    if (parts.scheme != 'https' or not raw_host
            or parts.username is not None or parts.password is not None or port is not None):
        return None, None
    return parts, raw_host.lower()


def sanitize_public_contact_url(url):
    """Return url when it is a safe HTTPS contact link with no embedded or percent-encoded email, else None."""
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned or url_hides_email(cleaned):
        return None
    parts, host = _split_clean_https(cleaned)
    if not parts:
        return None
    if host in ('docs.google.com', 'www.docs.google.com', 'forms.gle', 'www.forms.gle'):
        return _normalize_google_form_url(host, parts.path)
    return cleaned


def _safe_non_neg_int(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        parsed = int(value)
        return parsed if parsed >= 0 else None
    return None


def _sanitize_handle(raw):
    if not isinstance(raw, str):
        return None
    val = raw.strip()
    if not val:
        return None
    if not val.startswith('@'):
        val = '@' + val
    if '..' in val or not _CHANNEL_HANDLE.fullmatch(val) or EMAIL.search(val):
        return None
    return val


def extract_public_contact(handle, raw_description):
    """Extract an approved public contact URL from channel description or fall back to channel /about."""
    if isinstance(raw_description, str) and raw_description:
        for match in _HTTPS_URL.finditer(raw_description[:8192]):
            candidate = match.group(0).rstrip('),.:!?')
            if not candidate or url_hides_email(candidate):
                continue
            parts, host = _split_clean_https(candidate)
            if not parts or not is_contact_candidate(host, parts.path):
                continue
            clean = sanitize_public_contact_url('https://%s%s' % (host, parts.path))
            if clean:
                return clean
    if handle and '..' not in handle and _CHANNEL_HANDLE.fullmatch(handle):
        return sanitize_public_contact_url('https://www.youtube.com/%s/about' % handle)
    return None


def _has_public_email(raw_description):
    """Return True iff the description openly lists an email address. The address is never returned or stored."""
    return isinstance(raw_description, str) and bool(EMAIL.search(raw_description[:8192]))


def videos(store, budget, ids):
    """videos.list (part=snippet,statistics) for the ids, 50 a call. Returns ({id: record}, {id: set of linked Steam
    app ids}). Records hold title, channel id and name, publish time, view_count, fetched_at and status; ids the API did
    not return get status 'not returned (deleted or private)'. Writes each batch's records to the store as soon as
    it arrives. When a batch fails, raises PartialVideos with every batch that finished."""
    recs, links = {}, {}
    ids = list(dict.fromkeys(ids))
    batches = (len(ids) + 49) // 50
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        try:
            data = _call(store, budget, 'videos', {'part': 'snippet,statistics', 'id': ','.join(chunk), 'maxResults': 50}, config.LIST_UNITS)
        except YouTubeError as e:
            raise PartialVideos('videos.list batch %d of %d failed: %s' % (i // 50 + 1, batches, e), recs, links, ids[i:]) from e
        ts = now()
        got = {}
        items = data.get('items')
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                vid = it.get('id')
                if not isinstance(vid, str) or not vid:
                    continue
                sn = it.get('snippet')
                if not isinstance(sn, dict):
                    sn = {}
                # Read the Steam links, then drop the description before anything else touches the item.
                desc = sn.get('description')
                links[vid] = set(STEAM_LINK.findall(desc if isinstance(desc, str) else ''))
                got[vid] = strip_desc(it)
        del data
        for v in chunk:
            it = got.get(v)
            if it:
                sn = it.get('snippet')
                if not isinstance(sn, dict):
                    sn = {}
                stats = it.get('statistics')
                if not isinstance(stats, dict):
                    stats = {}
                # Titles and channel names are free text too: email-shaped strings are masked before storing.
                recs[v] = {'video_id': v, 'channel_id': str(sn.get('channelId') or ''),
                           'channel_title': _TRADEMARK.sub('', EMAIL.sub('[email removed]', str(sn.get('channelTitle') or ''))),
                           'title': _TRADEMARK.sub('', EMAIL.sub('[email removed]', str(sn.get('title') or ''))),
                           'published_at': str(sn.get('publishedAt') or ''), 'fetched_at': ts, 'status': 'ok',
                           'view_count': _safe_non_neg_int(stats.get('viewCount'))}
            else:
                recs[v] = {'video_id': v, 'channel_id': '', 'channel_title': '', 'title': '', 'published_at': '',
                           'fetched_at': ts, 'status': 'not returned (deleted or private)', 'view_count': None}
                links[v] = set()
        store.put_videos([recs[v] for v in chunk])
    return recs, links


def channels(store, budget, channel_ids):
    """channels.list (part=snippet,statistics) for up to 50 channels a call. Extracts handle, subscriber_count,
    channel_avg_views, public_contact_url and boolean has_public_email, discarding raw descriptions in memory."""
    out = {}
    ids = list(dict.fromkeys(c for c in channel_ids if isinstance(c, str) and c))
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        data = _call(store, budget, 'channels', {'part': 'snippet,statistics', 'id': ','.join(chunk), 'maxResults': 50}, config.LIST_UNITS)
        ts = now()
        got = {}
        items = data.get('items')
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                cid = it.get('id')
                if not isinstance(cid, str) or not cid:
                    continue
                sn = it.get('snippet')
                if not isinstance(sn, dict):
                    sn = {}
                desc = sn.get('description')
                handle = _sanitize_handle(sn.get('customUrl'))
                public_contact_url = extract_public_contact(handle, desc)
                has_email = _has_public_email(desc)
                del desc
                cleaned = strip_desc(it)
                stats = cleaned.get('statistics')
                if not isinstance(stats, dict):
                    stats = {}
                hidden = stats.get('hiddenSubscriberCount') is True
                subs = None if hidden else _safe_non_neg_int(stats.get('subscriberCount'))
                total_views = _safe_non_neg_int(stats.get('viewCount'))
                video_count = _safe_non_neg_int(stats.get('videoCount'))
                avg_views = round(total_views / video_count) if (total_views is not None and video_count is not None and video_count > 0) else None
                got[cid] = {
                    'channel_id': cid,
                    'handle': handle,
                    'subscriber_count': subs,
                    'channel_avg_views': avg_views,
                    'public_contact_url': public_contact_url,
                    'has_public_email': has_email,
                    'fetched_at': ts,
                }
        del data
        for cid in chunk:
            if cid not in got:
                got[cid] = {
                    'channel_id': cid,
                    'handle': None,
                    'subscriber_count': None,
                    'channel_avg_views': None,
                    'public_contact_url': None,
                    'has_public_email': False,
                    'fetched_at': ts,
                }
        if got:
            store.put_channels(list(got.values()))
            out.update(got)
    return out
