"""Public Bluesky search via the AT Protocol public AppView API. No API key needed.

Calls app.bsky.feed.searchPosts with a query and limit. Returns a list of clean posts
with no stored email addresses. Pacing (0.5 s) is applied only against the live host.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config
from .steam import EMAIL

MAX_RESPONSE_BYTES = 1024 * 1024
_last = [0.0]
_PACE = 0.5


class BlueskyError(ValueError):
    pass


def search_posts(query, limit=15):
    """Search public Bluesky posts. Returns up to 25 posts with no author email data."""
    limit = max(1, min(int(limit), 25))
    base = config.bluesky_base()
    standin = base != config.BLUESKY_BASE_DEFAULT
    if not standin:
        gap = _PACE - (time.time() - _last[0])
        if gap > 0:
            time.sleep(gap)
    params = urllib.parse.urlencode({'q': query, 'limit': limit})
    url = base + 'xrpc/app.bsky.feed.searchPosts?' + params
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=30) as r:
            _last[0] = time.time()
            raw = r.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as e:
        _last[0] = time.time()
        raise BlueskyError('Bluesky search returned HTTP %d' % e.code)
    except (urllib.error.URLError, OSError, ValueError) as e:
        _last[0] = time.time()
        raise BlueskyError('Bluesky search: network error (%s)' % type(getattr(e, 'reason', None) or e).__name__)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise BlueskyError('Bluesky search response exceeded 1 MiB')
    try:
        payload = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError):
        raise BlueskyError('Could not read the Bluesky response as UTF-8 JSON')
    posts = []
    for feed_item in (payload.get('posts') or []):
        if not isinstance(feed_item, dict):
            continue
        uri = feed_item.get('uri') or ''
        # Build bsky.app URL from uri (at://did:plc:xxx/app.bsky.feed.post/rkey)
        handle = (feed_item.get('author') or {}).get('handle') or ''
        rkey = uri.rsplit('/', 1)[-1] if '/' in uri else ''
        bsky_url = ('https://bsky.app/profile/%s/post/%s' % (handle, rkey)) if handle and rkey else ''
        if bsky_url and not bsky_url.startswith('https://'):
            bsky_url = ''
        record = feed_item.get('record') or {}
        raw_text = str(record.get('text') or '')[:500]
        clean_text = EMAIL.sub('[email removed]', raw_text)[:400]
        created_at = str(record.get('createdAt') or '')[:64]
        author = feed_item.get('author') or {}
        display_name = str(author.get('displayName') or author.get('handle') or '')[:200]
        posts.append({
            'uri': uri,
            'url': bsky_url,
            'author_handle': handle,
            'author_name': display_name,
            'created_at': created_at,
            'text': clean_text,
            'like_count': int(feed_item.get('likeCount') or 0),
            'repost_count': int(feed_item.get('repostCount') or 0),
            'reply_count': int(feed_item.get('replyCount') or 0),
        })
    return {'query': query, 'posts': posts[:limit]}
