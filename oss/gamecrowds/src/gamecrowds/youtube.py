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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _urlopen(req, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)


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
    gap = (MIN_GAP if config.youtube_base() == config.YOUTUBE_BASE_DEFAULT else 0) - (time.time() - _last[0])
    if gap > 0:
        time.sleep(gap)
    logged = {x: v for x, v in params.items() if x != 'pageToken'}
    if params.get('pageToken'):
        logged['page'] = page if page is not None else 'next'
    url = config.youtube_base() + endpoint + '?' + urllib.parse.urlencode(dict(params, key=k))
    try:
        with _urlopen(urllib.request.Request(url, headers={'User-Agent': 'gamecrowds-open/0.1'}), timeout=60) as r:
            raw = r.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError('response exceeded size limit')
            remaining = getattr(r, 'length', None)
            if type(remaining) is int and remaining > 0:
                raise http.client.IncompleteRead(raw, remaining)
            data = json.loads(raw.decode('utf-8'))
            if not isinstance(data, dict):
                raise ValueError('unexpected response type')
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
    del k, url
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


def videos(store, budget, ids):
    """videos.list (part=snippet) for the ids, 50 a call. Returns ({id: record}, {id: set of linked Steam
    app ids}). Records hold title, channel id and name, publish time, fetched_at and status; ids the API did
    not return get status 'not returned (deleted or private)'. Writes each batch's records to the store as soon as
    it arrives. When a batch fails, raises PartialVideos with every batch that finished."""
    recs, links = {}, {}
    ids = list(dict.fromkeys(ids))
    batches = (len(ids) + 49) // 50
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        try:
            data = _call(store, budget, 'videos', {'part': 'snippet', 'id': ','.join(chunk), 'maxResults': 50}, config.LIST_UNITS)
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
                # Titles and channel names are free text too: email-shaped strings are masked before storing.
                recs[v] = {'video_id': v, 'channel_id': str(sn.get('channelId') or ''),
                           'channel_title': _TRADEMARK.sub('', EMAIL.sub('[email removed]', str(sn.get('channelTitle') or ''))),
                           'title': _TRADEMARK.sub('', EMAIL.sub('[email removed]', str(sn.get('title') or ''))),
                           'published_at': str(sn.get('publishedAt') or ''), 'fetched_at': ts, 'status': 'ok'}
            else:
                recs[v] = {'video_id': v, 'channel_id': '', 'channel_title': '', 'title': '', 'published_at': '',
                           'fetched_at': ts, 'status': 'not returned (deleted or private)'}
                links[v] = set()
        store.put_videos([recs[v] for v in chunk])
    return recs, links
