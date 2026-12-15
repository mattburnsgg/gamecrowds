"""Steam's keyless official Web API calls, on api.steampowered.com only. No store pages are fetched.

- IStoreBrowseService/GetItems: tags, release, developers, review counts, demos (40 apps a call).
- IStoreService/GetTagList: tag names.
- IStoreQueryService/Query: games carrying a set of tags (the comp finder's tag searches).
- IStoreQueryService/SearchSuggestions: apps whose name matches a term (siblings for the identity check).
- IUserReviewsService/GetAppReviews: player reviews of a comp (pitch angles; never stored).

Calls are spaced at least one second apart. HTTP 429 and 5xx are retried after 1, 4 and 16 seconds, then
the call fails; other errors fail at once. Every response is data: nothing in it is acted on.
"""
import http.client
import json
import random
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import config

UA = {'User-Agent': 'gamecrowds-open/0.1 (+https://github.com/mattburnsgg/gamecrowds)'}
BATCH = 40
MIN_GAP = 1.0
BACKOFF = (1, 4, 16)
QUERY_SORT = 12   # of the sorts tried, the closest to Steam's own tag-search page (35, 30 and 24 of about 50 apps in common on three saved pages)
DATA_REQUEST = {'include_tag_count': 20, 'include_release': True, 'include_basic_info': True,
                'include_reviews': True, 'include_supported_languages': True}
CONTEXT = {'language': 'english', 'country_code': 'US'}
_last = [0.0]
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class SteamError(Exception):
    pass


class _NoRedirect(config.NoRedirect):
    pass


def _urlopen(req, timeout):
    return config.http_opener(_NoRedirect).open(req, timeout=timeout)


def parse_app_id(text):
    """App id from a Steam store URL (store.steampowered.com/app/<id>/...), a steam:// link or a bare id."""
    t = text.strip() if isinstance(text, str) else ''
    m = (APP_ID.fullmatch(t) or STORE_URL.fullmatch(t) or STEAM_LINK_URL.fullmatch(t))
    if m:
        return str(int(m.group(1)))
    raise SteamError('not a Steam app URL or id: %r' % t[:200])


# ASCII digits only ([0-9], not \d, which also matches other scripts' digits). Patterns are anchored: the
# whole text must be an app id or a Steam app URL.
APP_ID = re.compile(r'([0-9]{1,10})')
STORE_URL = re.compile(r'(?:https?://)?(?:store\.steampowered\.com|steamcommunity\.com)/app/([0-9]{1,10})(?:[/?#][^\s]*)?', re.I)
STEAM_LINK_URL = re.compile(r'steam://(?:store|run)/([0-9]{1,10})/?')


def _get(path, params):
    url = config.steam_base() + path + '?' + urllib.parse.urlencode(params)
    standin = config.steam_base() != config.STEAM_BASE_DEFAULT
    min_gap = 0.0 if standin else MIN_GAP   # pacing is always on against Steam itself
    for attempt in range(len(BACKOFF) + 1):
        gap = min_gap - (time.time() - _last[0])
        if gap > 0:
            time.sleep(gap)
        try:
            with _urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                _last[0] = time.time()
                raw = r.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise SteamError('Steam %s response exceeded 4 MiB' % path)
                remaining = getattr(r, 'length', None)
                if type(remaining) is int and remaining > 0:
                    raise http.client.IncompleteRead(raw, remaining)
                result = json.loads(raw.decode('utf-8'))
                if not isinstance(result, dict):
                    raise SteamError('Steam %s returned an unexpected response format' % path)
                return result
        except urllib.error.HTTPError as e:
            _last[0] = time.time()
            config.close_http_error(e)
            if (e.code == 429 or e.code >= 500) and attempt < len(BACKOFF):
                time.sleep(0 if standin else BACKOFF[attempt] + random.uniform(0, 0.5))
                continue
            raise SteamError('Steam %s returned HTTP %d' % (path, e.code))
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, RecursionError) as e:
            _last[0] = time.time()
            raise SteamError('Steam %s: network error (%s)' % (path, type(getattr(e, 'reason', None) or e).__name__))
    raise SteamError('Steam %s: gave up after retries' % path)


def _input_json(obj):
    return {'input_json': json.dumps(obj, separators=(',', ':'))}


def get_items(appids):
    """GetItems for the given app ids, 40 a call. Returns {appid: item}; failed items keep success != 1."""
    ids = [int(a) for a in dict.fromkeys(str(a) for a in appids)]
    out = {}
    for i in range(0, len(ids), BATCH):
        chunk = ids[i:i + BATCH]
        resp = _get('IStoreBrowseService/GetItems/v1/', _input_json(
            {'ids': [{'appid': a} for a in chunk], 'context': CONTEXT, 'data_request': DATA_REQUEST}))
        resp_obj = resp.get('response')
        store_items = resp_obj.get('store_items') if isinstance(resp_obj, dict) else None
        if not isinstance(store_items, list):
            continue
        for a, it in zip(chunk, store_items):
            if isinstance(it, dict):
                out[str(it.get('id') or it.get('appid') or a)] = it
    return out


def tag_list():
    resp = _get('IStoreService/GetTagList/v1/', {'language': 'english'})
    resp_obj = resp.get('response')
    tags = resp_obj.get('tags') if isinstance(resp_obj, dict) else None
    if not isinstance(tags, list):
        return {}
    return {str(t['tagid']): t['name'] for t in tags if isinstance(t, dict) and 'tagid' in t and 'name' in t}


def query_by_tags(tagids, count=50):
    """Games that carry every tag in tagids, the first `count` in sort order QUERY_SORT, with full item data."""
    resp = _get('IStoreQueryService/Query/v1/', _input_json({
        'query': {'count': count, 'sort': QUERY_SORT,
                  'filters': {'type_filters': {'include_games': True},
                              'tagids_must_match': [{'tagids': [int(t)]} for t in tagids]}},
        'context': CONTEXT, 'data_request': DATA_REQUEST}))
    r = resp.get('response')
    if not isinstance(r, dict):
        return [], {}
    store_items = r.get('store_items') if isinstance(r.get('store_items'), list) else []
    ids_raw = r.get('ids') if isinstance(r.get('ids'), list) else []
    items = {str(it.get('appid') or it.get('id')): it for it in store_items if isinstance(it, dict)}
    order = [str(x['appid']) for x in ids_raw if isinstance(x, dict) and 'appid' in x]
    return order, items


def search_suggestions(term, max_results=50):
    """Apps whose name matches the term (games, demos, DLC, soundtracks), with type and parent."""
    resp = _get('IStoreQueryService/SearchSuggestions/v1/', _input_json({
        'search_term': term, 'max_results': max_results, 'context': CONTEXT, 'filters': {},
        'data_request': {'include_basic_info': False}}))
    resp_obj = resp.get('response')
    store_items = resp_obj.get('store_items') if isinstance(resp_obj, dict) else None
    if not isinstance(store_items, list):
        return []
    return [it for it in store_items if isinstance(it, dict) and it.get('name')]


EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
_VALID_NEWS_URL = re.compile(r'^https?://[^/\s@<>\\\x00-\x1f\x7f-\x9f]+(?:/[^\s\x00-\x1f\x7f-\x9f<>\\]*)?$')


def _strip_controls(text, *, collapse_space=False):
    value = ''.join(
        ' ' if collapse_space and ch in '\t\n\r' else '' if unicodedata.category(ch).startswith('C') else ch
        for ch in str(text or '')
    )
    return ' '.join(value.split()) if collapse_space else value


def _valid_news_url(url):
    if not isinstance(url, str) or not url or len(url) > 2048:
        return False
    if not _VALID_NEWS_URL.fullmatch(url):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme in ('http', 'https')
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
        and '@' not in parts.netloc
    )


def _safe_date(epoch):
    if not epoch or isinstance(epoch, bool):
        return ''
    try:
        return time.strftime('%Y-%m-%d', time.gmtime(epoch))
    except (OverflowError, OSError, ValueError, TypeError):
        return ''


def app_news(appid, count=10):
    """Recent official Steam News posts for a game. Returns up to 25 items with HTML stripped."""
    resp = _get('ISteamNews/GetNewsForApp/v2/', {
        'appid': int(appid), 'count': max(1, min(int(count), 25)),
        'maxlength': 300, 'format': 'json'})
    appnews = resp.get('appnews')
    newsitems = appnews.get('newsitems') if isinstance(appnews, dict) else None
    if not isinstance(newsitems, list):
        newsitems = []
    items = []
    for n in newsitems:
        if not isinstance(n, dict):
            continue
        url = n.get('url')
        if not _valid_news_url(url):
            continue
        date_epoch = n.get('date') or 0
        date_str = _safe_date(date_epoch)
        raw_contents = _strip_controls(n.get('contents') or '', collapse_space=True)
        # Strip HTML tags and scrub emails
        clean = re.sub(r'<[^>]+>', ' ', raw_contents)
        clean = ' '.join(clean.split())
        clean = EMAIL.sub('[email removed]', clean)[:300]
        clean_title = EMAIL.sub('[email removed]', _strip_controls(n.get('title') or '', collapse_space=True))[:300]
        clean_author = EMAIL.sub('[email removed]', _strip_controls(n.get('author') or '', collapse_space=True))[:200]
        clean_feed = _strip_controls(n.get('feedlabel') or '', collapse_space=True)[:200]
        items.append({
            'gid': str(n.get('gid') or ''),
            'title': clean_title,
            'url': url,
            'author': clean_author,
            'feedlabel': clean_feed,
            'date': date_str,
            'contents': clean,
        })
    return {'appid': str(int(appid)), 'items': items}


def most_played(limit=10):
    """Steam's current most played games, excluding non-game utilities, top N results."""
    resp = _get('ISteamChartsService/GetMostPlayedGames/v1/', {})
    resp_obj = resp.get('response')
    ranks = resp_obj.get('ranks') if isinstance(resp_obj, dict) else None
    if not isinstance(ranks, list):
        ranks = []
    candidates = [r for r in ranks[:max(int(limit) * 2, 20)] if isinstance(r, dict)]
    appids = [str(r['appid']) for r in candidates if r.get('appid')]
    items_map = get_items(appids) if appids else {}
    games = []
    for r in candidates:
        appid = str(r.get('appid', ''))
        if not appid:
            continue
        item = items_map.get(appid)
        if not isinstance(item, dict):
            item = {}
        # Filter out non-game utilities: wallpaper engine (431960) and entries where type != 0 when present
        item_type = item.get('type')
        if appid == '431960':
            continue
        if item_type is not None and item_type != 0:
            continue
        name = str(item.get('name') or '').strip()
        if not name:
            continue
        games.append({
            'rank': len(games) + 1,
            'steam_rank': r.get('rank', 0),
            'appid': appid,
            'name': name,
            'peak_in_game': r.get('peak_in_game', 0),
            'store_url': 'https://store.steampowered.com/app/%s/' % appid,
        })
        if len(games) >= max(1, min(int(limit), 25)):
            break
    return {'games': games}


def app_reviews(appid, count=50, language='english', review_type='all'):
    """Player reviews for pitch angles: text, thumbs up or down, date and helpful votes only. No author
    data is kept, and email-shaped strings are masked. Nothing is stored."""
    resp = _get('IUserReviewsService/GetAppReviews/v1/', {
        'appid': int(appid), 'num_per_page': max(1, min(int(count), 100)), 'language': language,
        'filter': 'all', 'review_type': review_type, 'purchase_type': 'all', 'cursor': '*'})
    r = resp.get('response')
    if not isinstance(r, dict):
        r = {}
    reviews_raw = r.get('reviews') if isinstance(r.get('reviews'), list) else []
    out = []
    for rv in reviews_raw:
        if not isinstance(rv, dict):
            continue
        out.append({'voted_up': bool(rv.get('voted_up')), 'votes_up': rv.get('votes_up', 0),
                    'created': _safe_date(rv.get('timestamp_created') or 0),
                    'language': str(rv.get('language', '') or ''),
                    'review': EMAIL.sub('[email removed]', str(rv.get('review') or '')[:4000])})
    summary = r.get('query_summary')
    return {'summary': summary if isinstance(summary, dict) else {}, 'reviews': out}
