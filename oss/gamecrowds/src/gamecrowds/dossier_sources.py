"""Bounded candidate collection. A response never approves a candidate."""
from datetime import datetime, timedelta, timezone
import re
import time

from . import youtube
from .dossier_transport import SourceError


YT_PAGES = 6
YT_RESULTS = 25
YT_CHUNKS = 3
YT_CHUNK_SIZE = 50
TW_CATEGORIES = 6
TW_RESULTS = 20
TW_HOURS = 23
TW_MIN_VOD_STREAMERS = 3
TW_VODS_PER_STREAMER = 2
TW_COVERAGE_MAX = 10
TW_USER_VODS_LIMIT = 20
TW_MAX_USER_LOOKUPS = 100
IG_REQUESTS = 3
IG_IDS = 6
IG_EXTERNAL_LIMIT = 50
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_CHANNEL_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_NUMBER = re.compile(r"[1-9][0-9]{0,19}")
_SLUG = re.compile(r"[A-Za-z0-9_-]{1,120}")
_CLIP_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
_LOGIN = re.compile(r"[A-Za-z0-9_]{1,25}")
_UTC = "%Y-%m-%dT%H:%M:%SZ"
_ISO_UTC = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.[0-9]{1,9})?(Z|[+-][0-9]{2}:[0-9]{2})$")
_BAD = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_PRIVATE = _EMAIL
_BIO_HTTPS = re.compile(r"\bhttps://[^\s<>\"{}|\\^`\[\]]{4,220}", re.I)
_CLIP_HOSTS = frozenset(("clips.twitch.tv", "www.twitch.tv", "twitch.tv"))


def utc_time():
    return datetime.now(timezone.utc).strftime(_UTC)


def valid_date(value):
    if not isinstance(value, str):
        return None
    match = _ISO_UTC.fullmatch(value)
    if not match:
        return None
    base, tz = match.group(1), match.group(2)
    try:
        parsed = datetime.fromisoformat(base + ("+00:00" if tz == "Z" else tz))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).strftime(_UTC)


def expiry(clock, *, hours):
    return (datetime.strptime(clock, _UTC) + timedelta(hours=hours)).strftime(_UTC)


def safe_text(value, limit=200):
    if not isinstance(value, str) or _BAD.search(value):
        return None
    cleaned = _EMAIL.sub("[email removed]", value).strip()
    if not cleaned:
        return None
    return cleaned[:limit].strip() or None


def compute_median_views(counts):
    """Median of non-negative integer view counts, or None when none are usable."""
    if not isinstance(counts, (list, tuple)):
        return None
    usable = sorted(n for n in counts if type(n) is int and n >= 0)
    if not usable:
        return None
    mid = len(usable) // 2
    return usable[mid] if len(usable) % 2 == 1 else round((usable[mid - 1] + usable[mid]) / 2)


def scan_twitch_bio(raw_description):
    """Scan a Twitch bio in memory only. Never stores or returns bio text or email addresses."""
    result = {"has_public_email": False, "public_contact_url": None, "youtube_about_url": None}
    if not isinstance(raw_description, str) or not raw_description:
        return result
    text = raw_description[:8192]
    result["has_public_email"] = bool(_EMAIL.search(text))
    for match in _BIO_HTTPS.finditer(text):
        candidate = match.group(0).rstrip("),.:!?")
        if not candidate:
            continue
        decoded_candidate = youtube.unquote_bounded(candidate, max_passes=3)
        if youtube.has_residual_encoding(decoded_candidate):
            continue
        if "mailto:" in candidate.lower() or "mailto:" in decoded_candidate.lower():
            continue
        parts, host = youtube._split_clean_https(candidate)
        decoded_parts, _ = youtube._split_clean_https(decoded_candidate)
        if (not parts or not decoded_parts
                or "@" in decoded_parts.netloc or "@" in decoded_parts.query or "@" in decoded_parts.fragment):
            continue
        if result["youtube_about_url"] is None and host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            if youtube.EMAIL.search(decoded_candidate) or _EMAIL.search(decoded_parts.query) or _EMAIL.search(decoded_parts.fragment):
                continue
            handle_m = re.match(r"^/@([A-Za-z0-9._-]{1,64})(?:/|$)", parts.path)
            chan_m = re.match(r"^/channel/(UC[A-Za-z0-9_-]{8,80})(?:/|$)", parts.path)
            if handle_m and ".." not in handle_m.group(1) and "@" not in decoded_parts.path[2:]:
                about = youtube.sanitize_public_contact_url(f"https://www.youtube.com/@{handle_m.group(1)}/about")
                if about:
                    result["youtube_about_url"] = about
            elif chan_m and "@" not in decoded_parts.path and not _EMAIL.search(decoded_candidate):
                about = youtube.sanitize_public_contact_url(f"https://www.youtube.com/channel/{chan_m.group(1)}/about")
                if about:
                    result["youtube_about_url"] = about
            continue
        if result["public_contact_url"] is not None:
            continue
        if _EMAIL.search(candidate) or _EMAIL.search(decoded_candidate) or youtube.url_hides_email(candidate):
            continue
        if not youtube.is_contact_candidate(host, parts.path):
            continue
        if "@" in parts.path or "@" in decoded_parts.path or ".." in decoded_parts.path:
            continue
        clean = youtube.sanitize_public_contact_url(f"https://{host}{parts.path}")
        if clean and not _EMAIL.search(clean):
            result["public_contact_url"] = clean
    return result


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
    per_app = []
    headers = {"X-Goog-Api-Key": key}
    for appid, title in list(apps.items())[:searches]:
        ids = call(
            "youtube.search", "youtube.search:" + appid, _youtube_ids, headers=headers,
            query={"part": "id", "type": "video", "videoCategoryId": "20", "maxResults": YT_RESULTS, "q": title,
                   "fields": "items(id(kind,videoId)),nextPageToken"},
        )
        app_ids = list(ids or [])
        for identity in app_ids:
            wanted.setdefault(identity, set()).add(appid)
        if app_ids:
            per_app.append(app_ids)
    # Round-robin interleave across searched games so smaller read caps never starve later comps.
    ids = []
    seen = set()
    max_len = max((len(group) for group in per_app), default=0)
    for index in range(max_len):
        for group in per_app:
            if index < len(group):
                vid = group[index]
                if vid not in seen:
                    seen.add(vid)
                    ids.append(vid)
    records = []
    for start in range(0, min(len(ids), chunks * YT_CHUNK_SIZE), YT_CHUNK_SIZE):
        batch = ids[start:start + YT_CHUNK_SIZE]
        allowed = {identity: wanted[identity] for identity in batch}
        result = call(
            "youtube.videos", "youtube.videos:" + str(start // YT_CHUNK_SIZE),
            lambda payload, allowed=allowed: _youtube_details(payload, allowed, now), headers=headers,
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
        raw_login = row.get("user_login")
        login = raw_login.lower() if isinstance(raw_login, str) and _LOGIN.fullmatch(raw_login) else None
        results.append(_capture("twitch", "twitch_video", identity, now, expiry(now, hours=TW_HOURS), {
            "url": "https://www.twitch.tv/videos/" + identity, "entity": channel, "name": name,
            "title": title, "published": published, "app_ids": list(reviewed), "method": "api",
            "login": login,
        }))
    return results, results


def _valid_clip_url(raw_url, identity):
    if isinstance(raw_url, str) and raw_url and not _BAD.search(raw_url):
        parts, host = youtube._split_clean_https(raw_url)
        if (parts and host in _CLIP_HOSTS
                and not _EMAIL.search(raw_url) and not youtube.url_hides_email(raw_url)):
            return raw_url[:2048]
    return "https://clips.twitch.tv/" + identity


def _twitch_clip_details(payload, app_ids, now):
    reviewed = [app_ids] if isinstance(app_ids, str) else sorted(set(app_ids))
    results = []
    seen = set()
    for row in _rows(payload, "data", TW_RESULTS):
        identity, channel = row.get("id"), row.get("broadcaster_id")
        name, title = safe_text(row.get("broadcaster_name")), safe_text(row.get("title"))
        published = valid_date(row.get("created_at"))
        if (not isinstance(identity, str) or not _CLIP_ID.fullmatch(identity) or identity in seen
                or not isinstance(channel, str) or not _NUMBER.fullmatch(channel) or not (name and title and published)):
            continue
        seen.add(identity)
        results.append(_capture("twitch", "twitch_clip", identity, now, expiry(now, hours=TW_HOURS), {
            "url": _valid_clip_url(row.get("url"), identity), "entity": channel, "name": name,
            "title": title, "published": published, "app_ids": list(reviewed), "method": "api",
            "login": None,
        }))
    return results, results


def _twitch_users(payload):
    users = {}
    for row in _rows(payload, "data", TW_MAX_USER_LOOKUPS):
        uid = row.get("id")
        if not isinstance(uid, str) or not _NUMBER.fullmatch(uid):
            continue
        raw_login = row.get("login")
        login = raw_login.lower() if isinstance(raw_login, str) and _LOGIN.fullmatch(raw_login) else None
        bio = scan_twitch_bio(row.get("description"))
        users[uid] = {
            "login": login,
            "has_public_email": bio["has_public_email"],
            "public_contact_url": bio["public_contact_url"] or bio["youtube_about_url"],
        }
    return users


def _twitch_user_vods_median(payload, user_id):
    counts = []
    for row in _rows(payload, "data", TW_USER_VODS_LIMIT):
        row_uid = row.get("user_id")
        if row_uid is not None and row_uid != user_id:
            continue
        counts.append(row.get("view_count"))
    return compute_median_views(counts)


def twitch_video_query(category):
    return {"game_id": category, "first": TW_RESULTS, "period": "month", "sort": "time"}


def twitch_category_batches(categories, limit=TW_CATEGORIES):
    grouped = {}
    for appid, category in categories.items():
        grouped.setdefault(category, []).append(appid)
    return [(category, sorted(set(app_ids))) for category, app_ids in list(grouped.items())[:limit]]


def _limit_vods_per_streamer(records):
    per_streamer = {}
    kept = []
    for rec in records:
        uid = rec["payload"]["entity"]
        count = per_streamer.get(uid, 0)
        if count < TW_VODS_PER_STREAMER:
            per_streamer[uid] = count + 1
            kept.append(rec)
    return kept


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
        vods = call(
            "twitch.videos", "twitch.videos",
            lambda payload, expected=reviewed: _twitch_details(payload, expected, now),
            headers=headers, query=twitch_video_query(category), reviewed_app_ids=reviewed,
        )
        if vods is None:
            continue
        merged = _limit_vods_per_streamer(vods)
        streamers = {rec["payload"]["entity"] for rec in merged}
        if len(streamers) < TW_MIN_VOD_STREAMERS:
            clips = None
            try:
                clips = call(
                    "twitch.clips", "twitch.clips",
                    lambda payload, expected=reviewed: _twitch_clip_details(payload, expected, now),
                    headers=headers, query={"game_id": category, "first": TW_RESULTS}, reviewed_app_ids=reviewed,
                )
            except SourceError:
                clips = None
            for clip in clips or ():
                if len(streamers) >= TW_COVERAGE_MAX:
                    break
                uid = clip["payload"]["entity"]
                if uid in streamers:
                    continue
                streamers.add(uid)
                merged.append(clip)
        if not merged:
            continue
        user_ids = list(dict.fromkeys(rec["payload"]["entity"] for rec in merged if _NUMBER.fullmatch(rec["payload"]["entity"])))[:TW_MAX_USER_LOOKUPS]
        users = {}
        if user_ids:
            def _parse_users(payload, expected=reviewed):
                resolved = _twitch_users(payload)
                updates = []
                for rec in merged:
                    uid = rec["payload"]["entity"]
                    info = resolved.get(uid)
                    if not info:
                        continue
                    pl = dict(rec["payload"])
                    changed = False
                    if info["login"] and not pl.get("login"):
                        pl["login"] = info["login"]
                        changed = True
                    if info["has_public_email"]:
                        pl["has_public_email"] = True
                        changed = True
                    if info["public_contact_url"] and not pl.get("public_contact_url"):
                        pl["public_contact_url"] = info["public_contact_url"]
                        changed = True
                    if changed:
                        rec["payload"] = pl
                        updates.append(rec)
                return resolved, updates

            try:
                got_users = call(
                    "twitch.users", "twitch.users",
                    _parse_users,
                    headers=headers, query={"id": user_ids}, reviewed_app_ids=reviewed,
                )
                if isinstance(got_users, dict):
                    users = got_users
            except SourceError:
                users = {}
            for rec in merged:
                info = users.get(rec["payload"]["entity"])
                if info:
                    if info["login"] and not rec["payload"].get("login"):
                        rec["payload"]["login"] = info["login"]
                    if info["has_public_email"]:
                        rec["payload"]["has_public_email"] = True
                    if info["public_contact_url"] and not rec["payload"].get("public_contact_url"):
                        rec["payload"]["public_contact_url"] = info["public_contact_url"]

        distinct_creators = list(dict.fromkeys(rec["payload"]["entity"] for rec in merged if _NUMBER.fullmatch(rec["payload"]["entity"])))[:TW_COVERAGE_MAX]
        for uid in distinct_creators:
            def _parse_user_vods(payload, creator_id=uid):
                median = _twitch_user_vods_median(payload, creator_id)
                updates = []
                if median is not None:
                    for rec in merged:
                        if rec["payload"]["entity"] == creator_id:
                            pl = dict(rec["payload"])
                            pl["median_vod_views"] = median
                            rec["payload"] = pl
                            updates.append(rec)
                return median, updates

            try:
                median_views = call(
                    "twitch.user_videos", "twitch.user_videos:" + uid,
                    _parse_user_vods,
                    headers=headers, query={"user_id": uid, "type": "archive", "first": TW_USER_VODS_LIMIT},
                    reviewed_app_ids=reviewed,
                )
                if type(median_views) is int:
                    for rec in merged:
                        if rec["payload"]["entity"] == uid:
                            rec["payload"]["median_vod_views"] = median_views
            except SourceError:
                continue
        output.extend(merged)
    return output


def _igdb_source(payload):
    ids = [row["id"] for row in _rows(payload, None, IG_IDS)
           if row.get("name") == "Steam" and type(row.get("id")) is int and 0 < row["id"] < 2**32]
    return ids[0] if len(ids) == 1 else None, []


def _igdb_pairs(payload, appids, source):
    candidates = {}
    for row in _rows(payload, None, IG_EXTERNAL_LIMIT):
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


def _igdb_query(fields, where, *, limit=IG_IDS):
    return ";".join((f"fields {fields}", f" where {where}", f" limit {limit}", ""))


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
                                                     f"external_game_source = {source} & uid = ({quoted})",
                                                     limit=IG_EXTERNAL_LIMIT))
    if not mapping:
        return []
    pause(0.5)
    ids = ",".join(str(identity) for identity in sorted(set(mapping.values())))
    return call("igdb.games", "igdb.games", lambda payload: _igdb_details(payload, mapping, now),
                headers=headers, text=_igdb_query("id,slug,name", f"id = ({ids})")) or []
