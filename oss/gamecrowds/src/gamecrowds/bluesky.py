"""Public Bluesky search via the AT Protocol public AppView API. No API key needed.

Calls app.bsky.feed.searchPosts with a query and limit. Returns a list of clean posts
with no stored email addresses. Pacing (0.5 s) is applied only against the live host.
"""
import http.client
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import config
from .steam import EMAIL

MAX_RESPONSE_BYTES = 1024 * 1024
_last = [0.0]
_PACE = 0.5
_HANDLE = re.compile(r'^(?!.*\.\.)[A-Za-z0-9._-]{1,253}$')
_RKEY = re.compile(r'^(?!.*\.\.)[A-Za-z0-9._~-]{1,64}$')


class BlueskyError(ValueError):
    pass


class _NoRedirect(config.NoRedirect):
    pass


def _urlopen(req, timeout):
    return config.http_opener(_NoRedirect).open(req, timeout=timeout)


def _safe_int(value, default=0):
    try:
        return int(value or default)
    except (TypeError, ValueError, OverflowError):
        return default


def _strip_controls(text, *, collapse_space=False):
    cleaned = ''.join(
        ' ' if collapse_space and ch in '\t\n\r' else '' if unicodedata.category(ch).startswith('C') else ch
        for ch in str(text or '')
    )
    return ' '.join(cleaned.split()) if collapse_space else cleaned


def search_posts(query, limit=15):
    """Search public Bluesky posts. Returns up to 25 posts with no author email data."""
    if not isinstance(query, str) or not query.strip():
        raise BlueskyError('Provide a non-empty search query.')
    limit = max(1, min(int(limit), 25))
    base = config.bluesky_base()
    standin = base != config.BLUESKY_BASE_DEFAULT
    if not standin:
        gap = _PACE - (time.time() - _last[0])
        if gap > 0:
            time.sleep(gap)
    params = urllib.parse.urlencode({'q': query, 'limit': limit})
    url = base + 'xrpc/app.bsky.feed.searchPosts?' + params

    def _send():
        with _urlopen(urllib.request.Request(url), timeout=30) as r:
            raw = r.read(MAX_RESPONSE_BYTES + 1)
            remaining = getattr(r, 'length', None)
            if len(raw) <= MAX_RESPONSE_BYTES and type(remaining) is int and remaining > 0:
                raise http.client.IncompleteRead(raw, remaining)
            return raw

    try:
        raw = config.read_with_retries(_send, standin=standin)
        _last[0] = time.time()
    except urllib.error.HTTPError as e:
        _last[0] = time.time()
        raise BlueskyError('Bluesky search returned HTTP %d' % e.code)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, RecursionError) as e:
        _last[0] = time.time()
        raise BlueskyError('Bluesky search: network error (%s)' % type(getattr(e, 'reason', None) or e).__name__)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise BlueskyError('Bluesky search response exceeded 1 MiB')
    try:
        payload = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError):
        raise BlueskyError('Could not read the Bluesky response as UTF-8 JSON')
    if not isinstance(payload, dict):
        raise BlueskyError('Bluesky returned an unexpected response format.')
    raw_posts = payload.get('posts')
    if raw_posts is not None and not isinstance(raw_posts, list):
        raise BlueskyError('Bluesky returned an unexpected response format.')
    posts = []
    for feed_item in (raw_posts or []):
        if not isinstance(feed_item, dict):
            continue
        raw_uri = feed_item.get('uri')
        uri = _strip_controls(raw_uri) if isinstance(raw_uri, str) else ''
        author = feed_item.get('author')
        if not isinstance(author, dict):
            author = {}
        # Build bsky.app URL from uri (at://did:plc:xxx/app.bsky.feed.post/rkey)
        raw_handle = author.get('handle')
        handle = _strip_controls(raw_handle) if isinstance(raw_handle, str) else ''
        rkey = uri.rsplit('/', 1)[-1] if '/' in uri else ''
        if handle and rkey and '..' not in handle and '..' not in rkey and _HANDLE.fullmatch(handle) and _RKEY.fullmatch(rkey):
            bsky_url = 'https://bsky.app/profile/%s/post/%s' % (handle, rkey)
        else:
            bsky_url = ''
        record = feed_item.get('record')
        if not isinstance(record, dict):
            record = {}
        raw_text = _strip_controls(record.get('text') or '', collapse_space=True)[:500]
        clean_text = EMAIL.sub('[email removed]', raw_text)[:400]
        created_at = _strip_controls(record.get('createdAt') or '')[:64]
        display_name = EMAIL.sub('[email removed]', _strip_controls(author.get('displayName') or handle or '', collapse_space=True)[:200])
        posts.append({
            'uri': uri,
            'url': bsky_url,
            'author_handle': handle,
            'author_name': display_name,
            'created_at': created_at,
            'text': clean_text,
            'like_count': _safe_int(feed_item.get('likeCount')),
            'repost_count': _safe_int(feed_item.get('repostCount')),
            'reply_count': _safe_int(feed_item.get('replyCount')),
        })
    return {'query': query, 'posts': posts[:limit]}
