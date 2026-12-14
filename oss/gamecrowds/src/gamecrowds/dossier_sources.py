"""Bounded candidate collection. A response never approves a candidate."""
from datetime import datetime, timedelta, timezone
import re
import time

from .dossier_transport import SourceError


YT_PAGES = 6
YT_RESULTS = 25
YT_CHUNKS = 3
YT_CHUNK_SIZE = 50
TW_CATEGORIES = 6
TW_RESULTS = 20
TW_HOURS = 23
IG_REQUESTS = 3
IG_IDS = 6
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_CHANNEL_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_NUMBER = re.compile(r"[1-9][0-9]{0,19}")
_SLUG = re.compile(r"[A-Za-z0-9_-]{1,120}")
_UTC = "%Y-%m-%dT%H:%M:%SZ"
_BAD = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_PRIVATE = re.compile(r"\S+@\S+\.\S+")


def utc_time():
    return datetime.now(timezone.utc).strftime(_UTC)


def valid_date(value):
    if not isinstance(value, str) or len(value) != 20:
        return None
    try:
        datetime.strptime(value, _UTC)
    except ValueError:
        return None
    return value


def expiry(clock, *, hours):
    return (datetime.strptime(clock, _UTC) + timedelta(hours=hours)).strftime(_UTC)


def safe_text(value, limit=200):
    if not isinstance(value, str) or _BAD.search(value) or _PRIVATE.search(value):
        return None
    value = value.strip()
    return value if value and len(value.encode("utf-8")) <= limit else None


def _rows(payload, key, limit):
    rows = payload if key is None else payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(rows, list) or len(rows) > limit or not all(isinstance(row, dict) for row in rows):
        raise SourceError("Dossier provider returned an unsupported result shape.")
    return rows


def _capture(source, kind, identity, now, expires, payload):
    return {
        "source": source,
        "kind": kind,
        "identity": identity,
        "expires": expires,
        "payload": {"observed_at": now, **payload},
    }


def _youtube_ids(payload):
    ids = []
    for item in _rows(payload, "items", YT_RESULTS):
        identity = item.get("id")
        if isinstance(identity, dict) and identity.get("kind") == "youtube#video":
            vid = identity.get("videoId")
            if isinstance(vid, str) and _VIDEO_ID.fullmatch(vid):
                ids.append(vid)
    return ids, []


def _youtube_details(payload, wanted, now):
    results = []
    seen = set()
    for row in _rows(payload, "items", YT_CHUNK_SIZE):
        identity, snippet = row.get("id"), row.get("snippet")
        if not isinstance(identity, str) or identity not in wanted or identity in seen or not isinstance(snippet, dict):
            continue
        channel = snippet.get("channelId")
        name = safe_text(snippet.get("channelTitle"))
        title = safe_text(snippet.get("title"))
        published = valid_date(snippet.get("publishedAt"))
        if not isinstance(channel, str) or not _CHANNEL_ID.fullmatch(channel) or not (name and title and published):
            continue
        seen.add(identity)
        results.append(_capture("youtube", "youtube_video", identity, now, expiry(now, hours=24 * 30), {
            "url": "https://www.youtube.com/watch?v=" + identity,
            "entity": channel, "name": name, "title": title, "published": published,
            "app_ids": sorted(wanted[identity]), "method": "api",
        }))
    return results, results


def youtube_scan(apps, key, call, now, *, searches=YT_PAGES, chunks=YT_CHUNKS):
    if not 0 <= searches <= YT_PAGES or not 0 <= chunks <= YT_CHUNKS or len(apps) > YT_PAGES:
        raise SourceError("YouTube dossier limits exceed the supported cap.")
    wanted = {}
    headers = {"X-Goog-Api-Key": key}
    for appid, title in list(apps.items())[:searches]:
        ids = call(
            "youtube.search", "youtube.search:" + appid, _youtube_ids, headers=headers,
            query={"part": "id", "type": "video", "videoCategoryId": "20", "maxResults": YT_RESULTS, "q": title,
                   "fields": "items(id(kind,videoId)),nextPageToken"},
        )
        for identity in ids or []:
            wanted.setdefault(identity, set()).add(appid)
    records = []
    ids = list(wanted)
    for start in range(0, min(len(ids), chunks * YT_CHUNK_SIZE), YT_CHUNK_SIZE):
        batch = ids[start:start + YT_CHUNK_SIZE]
        allowed = {identity: wanted[identity] for identity in batch}
        result = call(
            "youtube.videos", "youtube.videos:" + str(start // YT_CHUNK_SIZE),
            lambda payload: _youtube_details(payload, allowed, now), headers=headers,
            query={"part": "snippet", "id": ",".join(batch),
                   "fields": "items(id,snippet(channelId,channelTitle,title,publishedAt))"},
        )
        records.extend(result or [])
    return records


def _token(payload):
    token = payload.get("access_token") if isinstance(payload, dict) else None
    kind = payload.get("token_type") if isinstance(payload, dict) else None
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,1024}", token) or not (
        isinstance(kind, str) and kind.lower() == "bearer"
    ):
        raise SourceError("Provider token was not usable.")
    return token, []


def _app_token(client, secret, call, name):
    return call("twitch.token", name + ".token", _token,
                form={"client_id": client, "client_secret": secret, "grant_type": "client_credentials"})


def _twitch_details(payload, app_ids, now):
    reviewed = [app_ids] if isinstance(app_ids, str) else sorted(set(app_ids))
    results = []
    seen = set()
    for row in _rows(payload, "data", TW_RESULTS):
        identity, channel = row.get("id"), row.get("user_id")
        name, title = safe_text(row.get("user_name")), safe_text(row.get("title"))
        published = valid_date(row.get("created_at"))
        if (not isinstance(identity, str) or not _NUMBER.fullmatch(identity) or identity in seen
                or not isinstance(channel, str) or not _NUMBER.fullmatch(channel) or not (name and title and published)):
            continue
        seen.add(identity)
        results.append(_capture("twitch", "twitch_video", identity, now, expiry(now, hours=TW_HOURS), {
            "url": "https://www.twitch.tv/videos/" + identity, "entity": channel, "name": name,
            "title": title, "published": published, "app_ids": list(reviewed), "method": "api",
            "login": row["user_login"] if isinstance(row.get("user_login"), str)
            and re.fullmatch(r"[a-z0-9_]{1,25}", row["user_login"]) else None,
        }))
    return results, results


def twitch_video_query(category):
    return {"game_id": category, "first": TW_RESULTS, "period": "month", "sort": "time"}


def twitch_category_batches(categories, limit=TW_CATEGORIES):
    grouped = {}
    for appid, category in categories.items():
        grouped.setdefault(category, []).append(appid)
    return [(category, sorted(set(app_ids))) for category, app_ids in list(grouped.items())[:limit]]


def twitch_scan(categories, client, secret, call, now, *, categories_limit=TW_CATEGORIES, token=None):
    if (not 0 <= categories_limit <= TW_CATEGORIES or len(categories) > TW_CATEGORIES
            or not all(isinstance(ref, str) and _NUMBER.fullmatch(ref) for ref in categories.values())):
        raise SourceError("Use at most six reviewed Twitch category IDs.")
    if not categories or categories_limit == 0:
        return []
    token = token or _app_token(client, secret, call, "twitch")
    if token is None:
        return []
    headers = {"Client-Id": client, "Authorization": "Bearer " + token}
    output = []
    for category, reviewed in twitch_category_batches(categories, categories_limit):
        records = call(
            "twitch.videos", "twitch.videos",
            lambda payload, expected=reviewed: _twitch_details(payload, expected, now),
            headers=headers, query=twitch_video_query(category), reviewed_app_ids=reviewed,
        )
        output.extend(records or [])
    return output


def _igdb_source(payload):
    ids = [row["id"] for row in _rows(payload, None, IG_IDS)
           if row.get("name") == "Steam" and type(row.get("id")) is int and 0 < row["id"] < 2**32]
    return ids[0] if len(ids) == 1 else None, []


def _igdb_pairs(payload, appids, source):
    candidates = {}
    for row in _rows(payload, None, IG_IDS):
        game = row.get("game")
        uid = row.get("uid")
        if (isinstance(uid, str) and uid in appids and type(row.get("external_game_source")) is int
                and row["external_game_source"] == source and type(game) is int and 0 < game < 2**32):
            candidates.setdefault(uid, set()).add(game)
    return {uid: next(iter(ids)) for uid, ids in candidates.items() if len(ids) == 1}, []


def _igdb_details(payload, mapping, now):
    records = []
    for row in _rows(payload, None, IG_IDS):
        identity, slug = row.get("id"), row.get("slug")
        name = safe_text(row.get("name"))
        if type(identity) is not int or not isinstance(slug, str) or not _SLUG.fullmatch(slug) or not name:
            continue
        for uid, game in mapping.items():
            if game == identity:
                records.append(_capture("igdb", "igdb_game", f"{identity}:{uid}", now, expiry(now, hours=24), {
                    "url": "https://www.igdb.com/games/" + slug, "title": name, "app_ids": [uid],
                    "published": None, "method": "api",
                }))
    return records, records


def _igdb_query(fields, where):
    return ";".join((f"fields {fields}", f" where {where}", " limit 6", ""))


def igdb_scan(appids, client, secret, call, now, *, requests=IG_REQUESTS, pause=time.sleep, token=None):
    if (not 0 <= requests <= IG_REQUESTS or len(appids) > IG_IDS
            or not all(isinstance(uid, str) and _NUMBER.fullmatch(uid) for uid in appids)):
        raise SourceError("IGDB dossier limits or IDs are outside the supported range.")
    if not appids or requests < IG_REQUESTS:
        return []
    token = token or _app_token(client, secret, call, "igdb")
    if token is None:
        return []
    headers = {"Client-ID": client, "Authorization": "Bearer " + token}
    source = call("igdb.sources", "igdb.sources", _igdb_source, headers=headers,
                  text=_igdb_query("id,name", 'name = "Steam"'))
    if source is None:
        return []
    pause(0.5)
    quoted = ",".join('"' + uid + '"' for uid in appids)
    mapping = call("igdb.external", "igdb.external", lambda payload: _igdb_pairs(payload, appids, source),
                   headers=headers, text=_igdb_query("uid,game,external_game_source",
                                                     f"external_game_source = {source} & uid = ({quoted})"))
    if not mapping:
        return []
    pause(0.5)
    ids = ",".join(str(identity) for identity in sorted(set(mapping.values())))
    return call("igdb.games", "igdb.games", lambda payload: _igdb_details(payload, mapping, now),
                headers=headers, text=_igdb_query("id,slug,name", f"id = ({ids})")) or []
