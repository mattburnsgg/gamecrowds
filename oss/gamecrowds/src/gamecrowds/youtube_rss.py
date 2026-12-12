"""YouTube channel feed via the public Atom RSS endpoint. No API key and zero quota cost.

Fetches https://www.youtube.com/feeds/videos.xml?channel_id=UCxxxx and parses the Atom
XML to return recent uploads. The channel ID must match the UC... format. XXE/entity
expansion is blocked by scanning for DOCTYPE or ENTITY declarations before parsing.
"""
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from . import config

MAX_RESPONSE_BYTES = 512 * 1024
_CHANNEL_ID = re.compile(r'^UC[A-Za-z0-9_-]{20,30}$')
_ATOM_NS = 'http://www.w3.org/2005/Atom'
_YT_NS = 'http://www.youtube.com/xml/schemas/2015'
_XXE = re.compile(rb'<!DOCTYPE|<!ENTITY', re.IGNORECASE)


class YouTubeRSSError(ValueError):
    pass


def channel_feed(channel_id, limit=15):
    """Fetch recent uploads from a YouTube channel via its public RSS feed."""
    if not isinstance(channel_id, str) or not _CHANNEL_ID.fullmatch(channel_id):
        raise YouTubeRSSError(
            'channel_id must start with UC and contain 22 to 32 alphanumeric, dash or underscore characters')
    limit = max(1, min(int(limit), 25))
    base = config.youtube_rss_base()
    if '?' in base:
        url = base + '&channel_id=' + channel_id
    else:
        url = base + '?channel_id=' + channel_id
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=30) as r:
            raw = r.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise YouTubeRSSError('YouTube RSS returned HTTP %d for channel %s' % (e.code, channel_id))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise YouTubeRSSError('YouTube RSS: network error (%s)' % type(getattr(e, 'reason', None) or e).__name__)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise YouTubeRSSError('YouTube RSS response exceeded 512 KiB')
    if _XXE.search(raw):
        raise YouTubeRSSError('YouTube RSS response contains a DOCTYPE or ENTITY declaration')
    try:
        root = ET.fromstring(raw.decode('utf-8', 'replace'))
    except ET.ParseError as e:
        raise YouTubeRSSError('Could not parse YouTube RSS as XML: %s' % e)
    def tag(ns, name):
        return '{%s}%s' % (ns, name)
    channel_name = ''
    name_el = root.find(tag(_ATOM_NS, 'title'))
    if name_el is not None and name_el.text:
        channel_name = name_el.text.strip()[:200]
    videos = []
    for entry in root.findall(tag(_ATOM_NS, 'entry')):
        vid_el = entry.find(tag(_YT_NS, 'videoId'))
        if vid_el is None or not vid_el.text:
            continue
        video_id = vid_el.text.strip()
        title_el = entry.find(tag(_ATOM_NS, 'title'))
        title = (title_el.text or '').strip()[:300] if title_el is not None else ''
        pub_el = entry.find(tag(_ATOM_NS, 'published'))
        published = (pub_el.text or '').strip()[:64] if pub_el is not None else ''
        upd_el = entry.find(tag(_ATOM_NS, 'updated'))
        updated = (upd_el.text or '').strip()[:64] if upd_el is not None else ''
        link_el = entry.find(tag(_ATOM_NS, 'link'))
        link_url = ''
        if link_el is not None:
            href = link_el.get('href', '')
            if href.startswith('https://'):
                link_url = href
        if not link_url:
            link_url = 'https://www.youtube.com/watch?v=' + video_id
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
