"""YouTube channel feed via the public Atom RSS endpoint. No API key and zero quota cost.

Fetches https://www.youtube.com/feeds/videos.xml?channel_id=UCxxxx and parses the Atom
XML to return recent uploads. The channel ID must match the UC... format. XXE/entity
expansion is blocked by rejecting non-UTF-8 encodings, scanning for DOCTYPE or ENTITY
declarations, and pre-parsing with expat to reject DTDs and entities before parsing.
"""
import http.client
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import xml.parsers.expat

from . import config
from .steam import EMAIL

MAX_RESPONSE_BYTES = 512 * 1024
_CHANNEL_ID = re.compile(r'^UC[A-Za-z0-9_-]{20,30}$')
_ATOM_NS = 'http://www.w3.org/2005/Atom'
_YT_NS = 'http://www.youtube.com/xml/schemas/2015'
_XXE = re.compile(rb'<!DOCTYPE|<!ENTITY', re.IGNORECASE)
_VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_YT_HOSTS = frozenset(('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'))
_UTF16_BOMS = (b'\xff\xfe', b'\xfe\xff', b'\x00\x00\xfe\xff', b'\xff\xfe\x00\x00')


class YouTubeRSSError(ValueError):
    pass


class _NoRedirect(config.NoRedirect):
    pass


def _urlopen(req, timeout):
    return config.http_opener(_NoRedirect).open(req, timeout=timeout)


def _expat_prescan(text):
    """Pre-scan XML text with expat to reject DTDs and entities regardless of encoding."""
    def _reject(*args):
        raise YouTubeRSSError('XML DTD and entities are not allowed.')
    parser = xml.parsers.expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _reject
    parser.EntityDeclHandler = _reject
    parser.UnparsedEntityDeclHandler = _reject
    parser.ExternalEntityRefHandler = _reject
    parser.NotationDeclHandler = _reject
    try:
        parser.Parse(text, True)
    except xml.parsers.expat.ExpatError:
        pass  # structural XML errors will be caught by ET.fromstring below
    except RecursionError:
        raise YouTubeRSSError('YouTube RSS XML is too deeply nested')


def _validate_link(href, video_id):
    """Validate a link href from the RSS feed. Returns the URL if valid, else fallback."""
    if not isinstance(href, str) or not href:
        return _canonical_url(video_id)
    try:
        parts = urlsplit(href)
    except ValueError:
        return _canonical_url(video_id)
    if parts.scheme != 'https' or parts.hostname not in _YT_HOSTS:
        return _canonical_url(video_id)
    if parts.username is not None or parts.password is not None:
        return _canonical_url(video_id)
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7f for c in href):
        return _canonical_url(video_id)
    return href


def _canonical_url(video_id):
    if _VIDEO_ID.fullmatch(video_id):
        return 'https://www.youtube.com/watch?v=' + video_id
    return ''


def channel_feed(channel_id, limit=15):
    """Fetch recent uploads from a YouTube channel via its public RSS feed."""
    if not isinstance(channel_id, str) or not _CHANNEL_ID.fullmatch(channel_id):
        raise YouTubeRSSError(
            'channel_id must start with UC and contain 22 to 32 alphanumeric, dash or underscore characters')
    limit = max(1, min(int(limit), 25))
    base = config.youtube_rss_base()
    standin = base != config.YOUTUBE_RSS_BASE_DEFAULT
    if '?' in base:
        url = base + '&channel_id=' + channel_id
    else:
        url = base + '?channel_id=' + channel_id

    def _send():
        with _urlopen(urllib.request.Request(url), timeout=30) as r:
            raw = r.read(MAX_RESPONSE_BYTES + 1)
            remaining = getattr(r, 'length', None)
            if len(raw) <= MAX_RESPONSE_BYTES and type(remaining) is int and remaining > 0:
                raise http.client.IncompleteRead(raw, remaining)
            return raw

    try:
        raw = config.read_with_retries(_send, standin=standin)
    except urllib.error.HTTPError as e:
        raise YouTubeRSSError('YouTube RSS returned HTTP %d for channel %s' % (e.code, channel_id))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, RecursionError) as e:
        raise YouTubeRSSError('YouTube RSS: network error (%s)' % type(getattr(e, 'reason', None) or e).__name__)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise YouTubeRSSError('YouTube RSS response exceeded 512 KiB')
    # Reject non-UTF-8 BOMs and NUL bytes (CE-OSS-01)
    for bom in _UTF16_BOMS:
        if raw.startswith(bom):
            raise YouTubeRSSError('YouTube RSS response uses an unsupported encoding')
    if b'\x00' in raw:
        raise YouTubeRSSError('YouTube RSS response uses an unsupported encoding')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise YouTubeRSSError('YouTube RSS response is not valid UTF-8')
    if _XXE.search(raw):
        raise YouTubeRSSError('YouTube RSS response contains a DOCTYPE or ENTITY declaration')
    _expat_prescan(text)
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, RecursionError) as e:
        raise YouTubeRSSError('Could not parse YouTube RSS as XML: %s' % e)
    def tag(ns, name):
        return '{%s}%s' % (ns, name)
    channel_name = ''
    name_el = root.find(tag(_ATOM_NS, 'title'))
    if name_el is not None and name_el.text:
        channel_name = EMAIL.sub('[email removed]', name_el.text.strip()[:200])
    videos = []
    for entry in root.findall(tag(_ATOM_NS, 'entry')):
        vid_el = entry.find(tag(_YT_NS, 'videoId'))
        if vid_el is None or not vid_el.text:
            continue
        video_id = vid_el.text.strip()
        if not _VIDEO_ID.fullmatch(video_id):
            continue
        title_el = entry.find(tag(_ATOM_NS, 'title'))
        title = EMAIL.sub('[email removed]', (title_el.text or '').strip()[:300]) if title_el is not None else ''
        pub_el = entry.find(tag(_ATOM_NS, 'published'))
        published = (pub_el.text or '').strip()[:64] if pub_el is not None else ''
        upd_el = entry.find(tag(_ATOM_NS, 'updated'))
        updated = (upd_el.text or '').strip()[:64] if upd_el is not None else ''
        link_el = entry.find(tag(_ATOM_NS, 'link'))
        link_url = ''
        if link_el is not None:
            href = link_el.get('href', '')
            link_url = _validate_link(href, video_id)
        if not link_url:
            link_url = _canonical_url(video_id)
        videos.append({
            'video_id': video_id,
            'url': link_url,
            'title': title,
            'published': published,
            'updated': updated,
        })
        if len(videos) >= limit:
            break
    return {
        'channel_id': channel_id,
        'channel_name': channel_name,
        'videos': videos,
        'quota_units_used': 0,
    }
