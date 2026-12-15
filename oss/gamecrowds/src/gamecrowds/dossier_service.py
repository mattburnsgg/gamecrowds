"""Local capture, review and projection shared by the dossier CLI and MCP."""
import contextlib
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
import sqlite3
import stat
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from . import config, dossier, dossier_sources as sources, dossier_store as store, dossier_transport, idf, names, steam, youtube


_APP_ID = re.compile(r"[1-9][0-9]{0,9}")
_RUN_ID = re.compile(r"run:[0-9a-f]{32}")
_OBSERVATION_ID = re.compile(r"observation:[0-9a-f]{32}")
_STEAM_APP = "https://store.steampowered.com/app/"
_HOSTS = {
    "steam": ["store.steampowered.com"],
    "youtube": ["www.youtube.com"],
    "twitch": ["www.twitch.tv", "clips.twitch.tv"],
    "igdb": ["www.igdb.com"],
}
_ENV = {
    "steam": "GAMECROWDS_DOSSIER_STEAM_MANUAL",
    "youtube": "GAMECROWDS_DOSSIER_YOUTUBE",
    "twitch": "GAMECROWDS_DOSSIER_TWITCH",
    "igdb": "GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL",
    "owner": "GAMECROWDS_DOSSIER_REVIEW_LINKS",
}
_FORMATS = ("json", "csv", "markdown")
_PROVIDERS = ("youtube", "twitch", "igdb")
_SUBJECT = re.compile(r"(youtube|twitch|outlet|community):([A-Za-z0-9][A-Za-z0-9._-]{0,95})")
_MANUAL_PATHS = {
    "youtube_video": ("youtube", "www.youtube.com", r"/watch\?v=([A-Za-z0-9_-]{11})"),
    "twitch_video": ("twitch", "www.twitch.tv", r"/videos/([1-9][0-9]{0,19})"),
    "twitch_clip": ("twitch", "clips.twitch.tv", r"/([A-Za-z0-9_-]+)"),
    "twitch_category": ("twitch", "www.twitch.tv", r"/directory/category/([a-z0-9-]+)"),
    "creator_about": ("owner", "www.youtube.com", r"/channel/([A-Za-z0-9_-]+)/about"),
    "community_rules": ("owner", "www.reddit.com", r"/r/([A-Za-z0-9_-]+)/about/rules/"),
    "community_thread": ("owner", "www.reddit.com", r"/r/([A-Za-z0-9_-]+)/comments/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/"),
}
_STEAM_KINDS = ("steam_app", "steam_quote", "official_quote_check")
_COVERAGE_KINDS = ("youtube_video", "twitch_video", "twitch_clip", "outlet_article")
_CAPTURE_FIELDS = {
    "steam_app": {"title", "locale"},
    "steam_quote": {"locale", "checked_on", "visibility", "accolades"},
    "official_quote_check": {"locale", "result", "checked_on", "visibility", "accolades"},
    "title_check": {"pages", "aliases", "result", "query", "exhausted", "checked_on"},
    "identity": {"title"},
    "twitch_category": {"category"},
    "creator_about": set(),
    "submissions": set(),
    "community_thread": {"published"},
    "community_rules": set(),
    **{kind: {"title", "published"} for kind in _COVERAGE_KINDS},
}


class DossierError(ValueError):
    """The requested local report operation could not be completed."""


def _appid(value):
    if not isinstance(value, str):
        raise DossierError("Enter a Steam store URL or app ID.")
    value = value.strip()
    if value.startswith(_STEAM_APP) and value.endswith("/"):
        value = value[len(_STEAM_APP):-1]
    if not _APP_ID.fullmatch(value) or int(value) >= 2**32:
        raise DossierError("Enter a Steam store link such as https://store.steampowered.com/app/620/, or just the app ID, such as 620.")
    return value


def _comps(target, values):
    if not isinstance(values, (list, tuple)) or not 3 <= len(values) <= 5:
        raise DossierError("Enter three to five distinct comparable Steam app IDs.")
    normalized = [_appid(v) for v in values]
    if target in normalized or len(set(normalized)) != len(normalized):
        raise DossierError("List each comp once, and leave your own game out of the comps.")
    return normalized


def _home(home):
    return config.home() if home is None else home


def _require_run(run):
    if not isinstance(run, str) or not _RUN_ID.fullmatch(run):
        raise DossierError("Choose an existing local report run.")


def _require_observation(key):
    if not isinstance(key, str) or not _OBSERVATION_ID.fullmatch(key):
        raise DossierError("Choose a record from this report's review list.")


def _clock(now):
    return sources.utc_time() if now is None else sources.valid_date(now)


def _scope(source):
    if source == "igdb":
        request = os.environ.get("GAMECROWDS_DOSSIER_IGDB_COMMERCIAL")
        return (os.environ.get("GAMECROWDS_DOSSIER_IGDB_COMMERCIAL_ATTESTED") == "1"
                if request == "1" else os.environ.get(_ENV[source]) == "1")
    return os.environ.get(_ENV.get(source, "")) == "1"


def _allows_export(source):
    return _scope(source) and os.environ.get(f"GAMECROWDS_DOSSIER_EXPORT_{source.upper()}") == "1"


def _cap(name, default):
    value = os.environ.get(name)
    if not value:
        return default
    if not re.fullmatch(r"[0-9]{1,6}", value):
        raise DossierError("Use a whole number for each local report cap.")
    return min(default, int(value))


def _credentials():
    key = config.youtube_key()
    client, secret = (os.environ.get("GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID"),
                      os.environ.get("GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET"))
    key, client, secret = (
        value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value) else None
        for value in (key, client, secret)
    )
    return key, client, secret


def _profile(apps, categories, selected):
    key, client, secret = _credentials()
    enabled = {"youtube": bool(key), "twitch": bool(client and secret), "igdb": bool(client and secret)}
    pages = min(apps, _cap("GAMECROWDS_DOSSIER_YOUTUBE_SEARCHES", sources.YT_PAGES))
    reads = _cap("GAMECROWDS_DOSSIER_YOUTUBE_READS", sources.YT_CHUNKS)
    reads = min(reads, (pages * sources.YT_RESULTS + sources.YT_CHUNK_SIZE - 1) // sources.YT_CHUNK_SIZE)
    tw_pages = min(categories, _cap("GAMECROWDS_DOSSIER_TWITCH_PAGES", sources.TW_CATEGORIES))
    ig = _cap("GAMECROWDS_DOSSIER_IGDB_REQUESTS", sources.IG_REQUESTS)
    maximum = {"youtube": (pages if reads else 0, reads), "twitch": (tw_pages, 0),
               "igdb": (ig if ig == sources.IG_REQUESTS else 0, 0)}
    profile = {}
    for name in _PROVIDERS:
        if name not in selected:
            state = "not_selected"
        elif not enabled[name]:
            state = "unconfigured"
        elif not _scope(name):
            state = "configured_policy_off"
        elif sum(maximum[name]) == 0:
            state = "no_eligible_requests"
        else:
            state = "configured_not_validated"
        profile[name] = {
            "state": state,
            "calls_at_most": sum(maximum[name]) if state == "configured_not_validated" else 0,
        }
    if profile["youtube"]["calls_at_most"]:
        profile["youtube"].update(searches_at_most=pages, read_units_at_most=reads)
    elif enabled["youtube"]:
        profile["youtube"].update(searches_at_most=0, read_units_at_most=0)
    return profile


def _day(at):
    return youtube.quota_day_start(datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc))


def _daily():
    return {
        "youtube.search": _cap("GAMECROWDS_DAILY_SEARCHES", 100),
        "youtube.videos": _cap("GAMECROWDS_DAILY_UNITS", 10000),
    }


def doctor(target=None, *, home=None, now=None):
    if target is not None:
        _appid(target)
    day = _day(_clock(now))
    profile = _profile(6, 6, _PROVIDERS)
    with store.connect(_home(home), write=False) as db:
        limits = {bucket: {"cap": cap, "local_attempts": store.count_attempts(db, day, bucket) if db else 0}
                  for bucket, cap in _daily().items()}
    eligible = any(record["state"] == "configured_not_validated" for record in profile.values())
    dataforseo_tier1 = "enabled" if config.paid_live_enabled() and config.dataforseo_auth_header() else "disabled"
    return {
        "providers": profile, "tier1": "disabled", "local_quota": limits,
        "oauth_calls_at_most": int(any(profile[name]["calls_at_most"] for name in ("twitch", "igdb"))),
        "cash_estimate": {"basis": "estimated" if eligible else "unknown", "currency": "USD" if eligible else None,
                          "micros": 0 if eligible else None},
        "keyless_endpoints": {
            "steam_news": {"state": "ready"},
            "steam_top_played": {"state": "ready"},
            "bluesky_public_search": {"state": "ready"},
            "youtube_channel_rss": {"state": "ready"},
        },
        "dataforseo_tier1": dataforseo_tier1,
        "note": "This check doesn't test your keys. Request counts only include calls made from this computer.",
    }


def _work_id(route, operation, *, query=None, text=None, reviewed_app_ids=None):
    shape = [route, query, text]
    if reviewed_app_ids is not None:
        shape.append(sorted(set(reviewed_app_ids)))
    request_shape = json.dumps(shape, sort_keys=True)
    return operation.split(":", 1)[0] + ":" + sha256(request_shape.encode()).hexdigest()


def _reserved_request(db, run, send, generation, clock, profile, missing):
    daily = _daily()
    twitch_cap = _cap("GAMECROWDS_DOSSIER_TWITCH_PAGES", sources.TW_CATEGORIES)
    configured_secrets = tuple(value.casefold() for value in _credentials() if value)
    old_buckets = {row["bucket"] for row in store.attempts(db, run)
                   if not re.fullmatch(r"[a-f0-9]{64}", row["operation"].partition(":")[2])}

    def quota_clock():
        at = clock()
        return at, _day(at)

    def call(route, operation, parse, **kwargs):
        bucket = route
        maximum = daily.get(bucket, 200)
        reviewed_app_ids = kwargs.pop("reviewed_app_ids", None)
        operation = _work_id(route, operation, query=kwargs.get("query"), text=kwargs.get("text"),
                             reviewed_app_ids=reviewed_app_ids)
        prior = store.work_result(db, run, operation)
        if prior is not None:
            if prior["status"] == "complete" and route == "youtube.search" and prior["checkpoint"] is not None:
                return json.loads(prior["checkpoint"])
            if prior["status"] == "complete" and route in (
                "youtube.videos", "twitch.videos", "twitch.clips", "twitch.users", "twitch.user_videos", "igdb.games"
            ):
                return []
            missing.add(route)
            return None
        if bucket in old_buckets:
            missing.add(route)
            return None
        cap = {
            "youtube.search": profile["youtube"].get("searches_at_most", 0),
            "youtube.videos": profile["youtube"].get("read_units_at_most", 0),
            "twitch.videos": twitch_cap,
            "twitch.clips": max(1, twitch_cap),
            "twitch.users": max(10, twitch_cap * 2),
            "twitch.user_videos": 20,
            "twitch.token": 1,
        }.get(route, 1)
        if not store.reserve(db, run, operation, bucket, None, maximum,
                             generation=generation, run_limit=cap, clock=quota_clock):
            missing.add(route)
            return None
        if not store.owns_scan(db, run, generation, clock):
            missing.add(route)
            return None
        try:
            payload = dossier_transport.request(route, send=send, **kwargs)
            value, captures = parse(payload)
        except dossier_transport.SourceError:
            store.settle(db, run, operation, "failed", [], generation=generation, clock=clock)
            missing.add(route)
            return None
        bearer = kwargs.get("headers", {}).get("Authorization", "").removeprefix("Bearer ").casefold()
        secrets = configured_secrets + ((bearer,) if bearer else ())
        captures = [row for row in captures
                    if not any(secret in json.dumps(row, ensure_ascii=False).casefold() for secret in secrets)]
        if route == "youtube.search":
            value = [identity for identity in value if not any(secret in identity.casefold() for secret in secrets)]
        for row in captures:
            row["payload"]["export_allowed"] = _allows_export(row["source"])
        checkpoint = json.dumps(value) if route == "youtube.search" else None
        if store.settle(db, run, operation, "complete", captures, generation=generation,
                        clock=clock, checkpoint=checkpoint) is None:
            missing.add(route)
            return None
        return value

    return call


def _twitch_settled(db, run, categories, limit):
    expected = sources.twitch_category_batches(categories, limit)
    return bool(expected) and all(
        (row := store.work_result(db, run, _work_id(
            "twitch.videos", "twitch.videos",
            query=sources.twitch_video_query(category),
            reviewed_app_ids=reviewed,
        ))) is not None
        and row["status"] == "complete"
        for category, reviewed in expected
    )


def _discover(call, at, apps, categories, profile, twitch_settled, missing):
    yt_key, client, secret = _credentials()
    active = [name for name in _PROVIDERS if profile[name]["state"] == "configured_not_validated"]
    if twitch_settled and "twitch" in active:
        active.remove("twitch")
    if "youtube" in active:
        sources.youtube_scan(apps, yt_key, call, at,
                             searches=profile["youtube"]["searches_at_most"],
                             chunks=profile["youtube"]["read_units_at_most"])
    if not any(name in active for name in ("twitch", "igdb")):
        return
    token = sources._app_token(client, secret, call, "free")
    if token is None:
        missing.discard("twitch.token")
        missing.update(name + ".authentication" for name in active if name in ("twitch", "igdb"))
        return
    if "twitch" in active:
        sources.twitch_scan(categories, client, secret, call, at,
                            categories_limit=profile["twitch"]["calls_at_most"], token=token)
    if "igdb" in active:
        sources.igdb_scan(list(apps), client, secret, call, at,
                          requests=profile["igdb"]["calls_at_most"], token=token)


def _run_sources(db, run, at):
    saved = store.run_record(db, run)
    apps = {appid: _STEAM_APP + appid + "/" for appid in [saved["target"], *saved["comps"]]}
    categories = {}
    for _, row in _versions(store.captures(db, run, at)):
        if row["decision"] != "confirmed" or not _eligible(row, "private", at):
            continue
        payload = row["payload"]
        if row["kind"] == "steam_app" and row["identity"] in apps:
            apps[row["identity"]] = payload["title"]
        if row["kind"] == "twitch_category" and row["identity"] in apps:
            categories[row["identity"]] = payload["category"]
    categories = {app: category for app, category in categories.items()
                  if list(categories.values()).count(category) == 1}
    return saved, apps, categories


def _hydrate_steam_titles(apps, location, saved, *, live=False):
    """Resolve unconfirmed Steam app titles from saved run metadata, cached Store, or keyless GetItems."""
    target = saved["target"]
    if saved.get("title") and apps.get(target, "").startswith(_STEAM_APP):
        clean_target = sources.safe_text(names.query_name(saved["title"]))
        if clean_target:
            apps[target] = clean_target
    missing = [aid for aid, val in apps.items() if val.startswith(_STEAM_APP)]
    if missing:
        cache_path = Path(location) / "gamecrowds.sqlite3"
        try:
            if store._regular(cache_path, stat.S_ISREG):
                with contextlib.closing(sqlite3.connect(cache_path.as_uri() + "?mode=ro", uri=True)) as cached_db:
                    placeholders = ",".join("?" * len(missing))
                    rows = cached_db.execute(
                        f"SELECT appid, item FROM steam_items WHERE appid IN ({placeholders})", missing
                    ).fetchall()
                for aid, raw_item in rows:
                    item = json.loads(raw_item)
                    if isinstance(item, dict) and item.get("success") == 1:
                        clean = sources.safe_text(names.query_name(item.get("name") or ""))
                        if clean:
                            apps[str(aid)] = clean
        except (OSError, ValueError, sqlite3.Error, store.DossierStoreError):
            pass
    missing = [aid for aid, val in apps.items() if val.startswith(_STEAM_APP)]
    if missing and live:
        try:
            fetched = steam.get_items(missing)
            for aid, item in fetched.items():
                if isinstance(item, dict) and item.get("success") == 1:
                    clean = sources.safe_text(names.query_name(item.get("name") or ""))
                    if clean:
                        apps[str(aid)] = clean
        except (steam.SteamError, ValueError, OSError):
            pass


def scan(run, selected, *, home=None, now=None, send=None):
    _require_run(run)
    if (not isinstance(selected, (list, tuple)) or not selected or len(selected) > len(_PROVIDERS)
            or any(name not in _PROVIDERS for name in selected) or len(set(selected)) != len(selected)):
        raise DossierError("Choose YouTube, Twitch or IGDB for this local scan.")
    at = _clock(now)
    if not at:
        raise DossierError("The local report clock is invalid.")
    location = _home(home)
    with store.connect(location, write=False) as db:
        if db is None:
            raise DossierError("Prepare the local report first.")
        saved, apps, categories = _run_sources(db, run, at)
    profile = _profile(len(apps), len(categories), selected)
    if not any(record["state"] == "configured_not_validated" for record in profile.values()):
        return {"providers": profile, "discovery_ran": False, "note": "No API calls were made, because none of the chosen providers is ready."}
    if profile["youtube"]["state"] == "configured_not_validated":
        _hydrate_steam_titles(
            apps,
            location,
            saved,
            live=(send is None or "GAMECROWDS_STEAM_BASE" in os.environ),
        )
    with store.connect(location, write=True) as db:
        store.expire_payloads(db, at)
        before = {row["operation"] for row in store.attempts(db, run)}
        missing = set()
        clock = lambda: _clock(now)
        def claim_clock():
            fresh = clock()
            return fresh, sources.expiry(fresh, hours=4 / 60)

        generation = store.claim_scan(db, run, claim_clock)
        if generation is None:
            return {"providers": profile, "discovery_ran": False, "state": "scan_in_progress",
                    "note": "Another scan of this report is already running."}
        try:
            call = _reserved_request(db, run, send, generation, clock, profile, missing)
            settled = _twitch_settled(db, run, categories, profile["twitch"]["calls_at_most"])
            _discover(call, at, apps, categories, profile, settled, missing)
        finally:
            store.release_scan(db, run, generation)
        attempts = store.attempts(db, run)
        records = [row for _, row in _versions(store.captures(db, run, at))]
    for name, result in profile.items():
        if result["state"] != "configured_not_validated":
            continue
        provider_attempts = [row for row in attempts if row["operation"].startswith(name + ".")]
        blocked = any(route.startswith(name + ".") for route in missing)
        if blocked or any(row["status"] != "complete" for row in provider_attempts):
            result["state"] = "partial_or_failed"
        elif provider_attempts:
            result["state"] = "bounded_read_complete"
        else:
            result["state"] = "no_provider_response"
        result["attempts"] = len(provider_attempts)
        result["candidates"] = sum(row["source"] == name and row["payload"] is not None
                                   and row["payload"]["method"] == "api" for row in records)
    return {
        "providers": profile,
        "discovery_ran": any(row["operation"] not in before and row["bucket"] != "twitch.token"
                             and row["status"] == "complete" for row in attempts),
        "note": "This scan found candidates for you to review. They don't count toward your report until you confirm them.",
    }


def check_target(run, target, *, home=None):
    _require_run(run)
    app = _appid(target)
    with store.connect(_home(home), write=False) as db:
        if db is None or store.run_record(db, run)["target"] != app:
            raise DossierError("That game doesn't match this report.")


def dedupe(run, *, home=None, now=None):
    _require_run(run)
    at = _clock(now)
    location = _home(home)
    output = json.loads(project(run, home=location, now=at)["json"])
    with store.connect(location, write=False) as db:
        records = store.captures(db, run, at)
        attempts = store.attempts(db, run)
        denied = store.suppressed(db)
        saved = store.run_record(db, run)
    choices = []
    for _, row in _versions(records):
        if (_eligible(row, "private", at) and (row["source"], row["identity"]) not in denied
                and ("owner", _subject(row)) not in denied):
            payload = row["payload"]
            choice = {
                "observation": row["id"], "source": row["source"], "kind": row["kind"],
                "identity": row["identity"], "subject": _subject(row), "url": payload["url"],
                "date": payload.get("published"), "app_ids": payload.get("app_ids"),
                "decision": row["decision"] or "pending",
            }
            if row["kind"] == "title_check":
                choice["witness"] = {key: payload.get(key) for key in
                                     ("checked_on", "query", "aliases", "pages", "exhausted", "result")}
            elif row["kind"] in ("official_quote_check", "steam_quote"):
                choice["witness"] = {key: payload.get(key) for key in
                                     ("checked_on", "locale", "visibility", "accolades", "result")}
            choices.append(choice)
    return {
        "canonical": output, "observations_for_review": choices,
        "discovery_ran": any(row["status"] == "complete" and row["bucket"] != "twitch.token" for row in attempts),
        "providers_attempted": sorted({row["bucket"].split(".")[0] for row in attempts}),
        "comp_demos": [{"app_id": identity, "status": "unknown"} for identity in saved["comps"]],
        "attribution": ["IGDB.com"] if any(row["source"] == "igdb" for row in choices) else [],
        "note": "This report only covers evidence you've approved on this computer. Channels and creators that haven't been scanned aren't included.",
    }


def suppress(source, identity, *, home=None):
    if source not in _ENV or not isinstance(identity, str) or not 1 <= len(identity) <= 2048:
        raise DossierError("Choose a known source and the exact ID shown in your report review.")
    location = _home(home)
    with store.connect(location, write=False) as db:
        if db is None or db.execute("SELECT 1 FROM capture WHERE source=? AND identity IN (?,?) LIMIT 1",
                                    (source, identity, store.capture_identity_key(identity))).fetchone() is None:
            raise DossierError("Choose a known source and the exact ID shown in your report review.")
    with store.connect(location, write=True) as db:
        store.expire_payloads(db, _clock(None))
        store.suppress(db, source, identity)


def export(run, format_name, path=None, *, as_of=None):
    if format_name not in _FORMATS:
        raise DossierError("Choose json, csv or markdown.")
    result = project(run, audience="export", as_of=as_of)[format_name]
    if result is None:
        raise DossierError("This report cannot be exported in the selected format.")
    if path is None:
        return result
    try:
        final = idf.local_path(path)
        if idf._regular(final, new=True) is not None:
            raise DossierError("Choose a new output filename.")
        stream = tempfile.NamedTemporaryFile(dir=final.parent, prefix=".dossier-", delete=False)
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write(result.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            idf.publish_new(
                temporary,
                final,
                exists_error=DossierError("Choose a new output filename."),
                fallback_error=DossierError("Choose a new output file in an existing local directory that supports hard links."),
            )
        finally:
            temporary.unlink(missing_ok=True)
    except (OSError, idf.IDFError):
        raise DossierError("Choose a new output file in an existing local directory that supports hard links.") from None
    return None


def _policy(source, method):
    ident = f"policy:{source}.{method}"
    return {
        "id": ident, "version": 1, "source": source, "rights_basis": f"rights:{source}.{method}",
        "data_class": "first_party" if source == "owner" else "provider",
        "active": _scope(source), "allowed": _operations(_scope(source), _allows_export(source)),
        "audiences": ["private", "export"] if _allows_export(source) else ["private"],
        "hosts": _owner_hosts() if source == "owner" else _HOSTS.get(source, []), "receipt_id_audiences": [],
    }


def _operations(active, export):
    return {"capture": active, "retain": active, "display": active, "export": export}


def _identifier(namespace, *parts):
    fingerprint = sha256("\0".join(parts).encode("utf-8")).hexdigest()
    return namespace + ":" + fingerprint


def prepare(target, comps, *, title=None, home=None, now=None):
    app = _appid(target)
    comparisons = _comps(app, comps)
    at = _clock(now)
    if not at:
        raise DossierError("The local report clock is invalid.")
    if title is not None:
        title = sources.safe_text(title)
        if not title:
            raise DossierError("Use a short game name without contact information.")
    with store.connect(_home(home), write=True) as db:
        store.expire_payloads(db, at)
        return store.start_run(db, app, comparisons, title, at)


def purge_expired(*, home=None, now=None):
    at = _clock(now)
    if not at:
        raise DossierError("The local report clock is invalid.")
    location = _home(home)
    with store.connect(location, write=False) as db:
        if db is None:
            return {"expired_payloads": 0, "batch_limit": 500}
    try:
        with store.connect(location, write=True) as db:
            return {"expired_payloads": store.expire_payloads(db, at), "batch_limit": 500}
    except sqlite3.Error:
        raise DossierError("Clearing old cached results was interrupted. Run gamecrowds purge-expired again.") from None


def _owner_hosts():
    custom = os.environ.get("GAMECROWDS_DOSSIER_REVIEW_HOSTS", "").split(",")
    hosts = {"www.youtube.com", "www.twitch.tv", "www.reddit.com"}
    hosts.update(name for name in custom if len(name) <= 96 and re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", name
    ) and re.search(r"\.[a-z]{2,}$", name))
    if len(hosts) > 32:
        raise DossierError("Use no more than 32 configured review hosts.")
    return sorted(hosts)


def _manual_location(kind, url, app, subject, locale):
    if not isinstance(url, str) or len(url) > 2048 or not re.fullmatch(r"https://[!-~]+", url):
        raise DossierError("Enter the full HTTPS link of the page you checked.")
    if kind in _STEAM_KINDS:
        if url != _STEAM_APP + app + "/" or not isinstance(locale, str) or not re.fullmatch(
                r"[a-z]{2}(?:-[A-Z]{2})?", locale
        ):
            raise DossierError("Record the exact official Steam page and the locale you reviewed.")
        key = app if kind == "steam_app" else f"{subject}.{app}.{locale}"
        return "steam", key
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise DossierError("Enter the full HTTPS link of the page you checked.") from None
    if (not parsed.hostname or parsed.netloc != parsed.hostname or parsed.fragment
            or "%" in url or "\\" in url or "//" in parsed.path
            or {".", ".."}.intersection(parsed.path.split("/"))):
        raise DossierError("Enter the page's direct HTTPS link, without tracking parameters or redirects.")
    if kind in _MANUAL_PATHS:
        source, host, pattern = _MANUAL_PATHS[kind]
        path = parsed.path + ("?" + parsed.query if parsed.query else "")
        match = re.fullmatch(pattern, path) if parsed.hostname == host else None
        if not match:
            raise DossierError("The source URL does not match the selected evidence kind.")
        native = match[1]
        if kind.startswith("community_") and subject.casefold() != "community:" + native.casefold():
            raise DossierError("Use the same Reddit community for its thread and rules.")
        if kind == "creator_about" and subject != "youtube:" + native:
            raise DossierError("The About page must match the reviewed YouTube channel.")
        return source, url if kind.startswith("community_") else (app if kind == "twitch_category" else native)
    if (kind not in ("identity", "outlet_article", "submissions", "title_check") or parsed.query
            or parsed.hostname not in _owner_hosts()
            or not re.fullmatch(r"/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*/?", parsed.path)):
        raise DossierError("Use a link to a specific page, not a home page, on an approved site.")
    platform, native = subject.split(":", 1)
    if platform == "youtube" and (parsed.hostname != "www.youtube.com"
                                  or not parsed.path.startswith("/channel/" + native)
                                  or parsed.path[len("/channel/" + native):] not in ("", "/", "/videos")):
        raise DossierError("Use the exact YouTube URL for this channel.")
    if platform == "twitch":
        twitch_path = r"/[a-z0-9_]{1,25}/?" if kind != "title_check" else r"/[a-z0-9_]{1,25}(?:/videos)?/?"
        if parsed.hostname != "www.twitch.tv" or not re.fullmatch(twitch_path, parsed.path):
            raise DossierError("Use the exact Twitch channel link for this identity.")
    if platform == "outlet" and parsed.hostname != native:
        raise DossierError("Use the reviewed outlet host for this identity or check.")
    if platform == "community" and (parsed.hostname != "www.reddit.com" or
                                     parsed.path.lower().rstrip("/") != "/r/" + native.lower()):
        raise DossierError("Use the exact Reddit community link for this identity.")
    identity = subject if kind in ("identity", "submissions") else (f"{subject}.{app}" if kind == "title_check" else url)
    return "owner", identity


def capture_manual(run, kind, url, *, app_id, title=None, locale=None, source=None,
                   subject=None, published=None, pages=None, aliases=(), result=None, category=None,
                   query=None, exhausted=None, checked_on=None, visibility=None, accolades=None,
                   home=None, now=None):
    """Record what the operator inspected. Approval is a separate review action."""
    _require_run(run)
    supplied = {key for key, value in {
        "title": title, "locale": locale, "published": published, "pages": pages, "result": result,
        "category": category, "query": query, "exhausted": exhausted, "checked_on": checked_on,
        "visibility": visibility, "accolades": accolades,
    }.items() if value is not None}
    if aliases:
        supplied.add("aliases")
    if kind not in _CAPTURE_FIELDS or not supplied <= _CAPTURE_FIELDS[kind]:
        raise DossierError("Supply only the fields for this evidence kind.")
    if kind in ("steam_app", "twitch_category") and subject is not None:
        raise DossierError("This evidence kind takes an app ID without a subject.")
    app = _appid(app_id)
    at = _clock(now)
    if not at or (kind not in ("steam_app", "twitch_category")
                  and (not isinstance(subject, str) or not _SUBJECT.fullmatch(subject))):
        raise DossierError("Use the exact creator or channel ID from your review, such as youtube:CHANNEL_ID.")
    authoritative_source, key = _manual_location(kind, url, app, subject, locale)
    if (source is not None and source != authoritative_source) or not _scope(authoritative_source):
        raise DossierError("This source isn't allowed for this kind of record.")
    source = authoritative_source
    if ((kind in ("youtube_video", "twitch_video", "twitch_clip") and not subject.startswith(source + ":"))
            or (kind in ("outlet_article", "steam_quote") and not subject.startswith("outlet:"))
            or (kind in ("title_check", "official_quote_check") and subject.startswith("community:"))):
        raise DossierError("The reviewed identity does not match this evidence source or type.")
    name = sources.safe_text(title)
    if title is not None and not name:
        raise DossierError("Use a short displayed title without contact information.")
    if kind in ("steam_app", "identity") and not name:
        raise DossierError("Record the name displayed in the inspected source.")
    if kind in (*_COVERAGE_KINDS, "community_thread") and not sources.valid_date(published):
        try:
            valid_day = isinstance(published, str) and len(published) == 10 and datetime.strptime(published, "%Y-%m-%d")
        except ValueError:
            valid_day = False
        if not valid_day:
            raise DossierError("Add the date this video or article was published.")
    if kind == "twitch_category" and (not isinstance(category, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", category)):
        raise DossierError("Record the verified numeric Twitch category ID.")
    if kind == "title_check":
        if (type(pages) is not int or not 1 <= pages <= 20 or not isinstance(aliases, (list, tuple))
                or not 1 <= len(aliases) <= 8 or any(not sources.safe_text(value, 120) for value in aliases)):
            raise DossierError("Record the reviewed title aliases and the number of pages checked.")
    if kind in ("title_check", "official_quote_check") and result not in ("clear", "covered", "incomplete"):
        raise DossierError("Use clear, covered or incomplete for the inspected scope.")
    if kind in ("title_check", "official_quote_check", "steam_quote"):
        if not isinstance(checked_on, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", checked_on):
            raise DossierError("Record the actual inspection date as YYYY-MM-DD.")
        try:
            day = datetime.strptime(checked_on, "%Y-%m-%d").date()
        except ValueError:
            raise DossierError("Record the actual inspection date as YYYY-MM-DD.") from None
        if day.isoformat() > at[:10]:
            raise DossierError("The inspection date must be current or past.")
        if kind == "title_check" and (not sources.safe_text(query, 256) or type(exhausted) is not bool):
            raise DossierError("Record your actual search query and whether you reached its last page.")
        if kind in ("steam_quote", "official_quote_check") and (
            visibility not in ("visible", "maturity_limited", "region_limited", "unknown") or type(accolades) is not bool
        ):
            raise DossierError("Record the actual Steam page visibility and whether you inspected Accolades.")
    duration = 23 if source == "twitch" else 24 * 30
    first_seen = checked_on + "T00:00:00Z" if checked_on else at
    expiry = sources.expiry(first_seen, hours=duration)
    if expiry <= at:
        raise DossierError("The original observation has expired.")
    observation = {
        "source": source, "kind": kind, "identity": key,
        "expires": expiry,
        "payload": {
            "observed_at": at, "url": url, "title": name, "app_ids": [app], "locale": locale,
            "published": published, "method": "manual", "export_allowed": _allows_export(source),
            "subject": subject, "category": category, "result": result, "pages": pages, "aliases": list(aliases),
            "query": query, "exhausted": exhausted, "checked_on": checked_on,
            "visibility": visibility, "accolades": accolades,
        },
    }
    location = _home(home)
    with store.connect(location, write=False) as db:
        if db is None:
            raise DossierError("Prepare the local report first.")
        saved = store.run_record(db, run)
        if app not in [saved["target"], *saved["comps"]]:
            raise DossierError("The captured app ID is outside this report run.")
        if kind in ("title_check", "official_quote_check", "steam_quote", "community_thread", "community_rules",
                    "identity", "creator_about", "submissions") and app != saved["target"]:
            raise DossierError("This evidence must be associated with the exact report target.")
    with store.connect(location, write=True) as db:
        store.expire_payloads(db, at)
        return store.record_capture(db, run, observation)


def review(run, key, *, decision="confirmed", app_id=None, home=None, now=None):
    """Approve the exact inspected record, independently of the capture itself."""
    _require_run(run)
    _require_observation(key)
    at = _clock(now)
    if not at or decision not in ("confirmed", "rejected"):
        raise DossierError("Confirm or reject an exact observed record.")
    location = _home(home)
    with store.connect(location, write=False) as db:
        if db is None:
            raise DossierError("Prepare the local report first.")
        records = store.captures(db, run, at)
        row = next((r for r in records if r["id"] == key), None)
        if row is None or row["payload"] is None or row["expires"] <= at or not _scope(row["source"]):
            raise DossierError("Choose a current, permitted observation from this report run.")
        if row["kind"] in _COVERAGE_KINDS and (decision == "confirmed" or app_id is not None):
            if app_id is None or _appid(app_id) not in row["payload"]["app_ids"]:
                raise DossierError("Confirm the exact covered Steam app ID from this observation.")
            app_id = _appid(app_id)
        elif app_id is not None:
            raise DossierError("Add a covered app ID only when you confirm a video or article.")
        subject = _subject(row)
        provenance = None
        if decision == "confirmed" and row["kind"] == "identity" and subject.startswith("twitch:"):
            login = urlsplit(row["payload"]["url"]).path.strip("/")
            if not _twitch_binding(records, subject, login, at):
                raise DossierError("A current Twitch provider observation must match this numeric user ID and login.")
        if decision == "confirmed" and row["kind"] in ("twitch_video", "twitch_clip"):
            if row["payload"]["method"] != "api" or not row["payload"].get("login"):
                raise DossierError("The Twitch proof needs the creator identity returned for that exact video.")
        if decision == "confirmed" and subject and row["kind"] != "identity":
            identity = next((r for _, r in _versions(records) if r["kind"] == "identity"
                             and r["identity"] == subject and _eligible(r, "private", at)
                             and r["decision"] == "confirmed"), None)
            if identity is None:
                raise DossierError("Review the exact channel, outlet or community identity first.")
            if row["kind"] == "title_check" and not _check_scope(row, identity):
                raise DossierError("The title inspection must match the reviewed identity's exact scope.")
            if row["kind"] == "twitch_video" and urlsplit(identity["payload"]["url"]).path.strip("/") != row["payload"]["login"]:
                raise DossierError("The Twitch video must match the approved numeric ID and login.")
            provenance = identity["id"]
    with store.connect(location, write=True) as db:
        store.expire_payloads(db, at)
        store.review_capture(db, run, key, at, decision, app_id, provenance)


def _twitch_binding(records, subject, login, at):
    return any(row["source"] == "twitch" and row["kind"] == "twitch_video"
               and _eligible(row, "private", at) and row["payload"]["method"] == "api"
               and row["payload"].get("login") == login and _subject(row) == subject
               for _, row in _versions(records))


def vet_community(run, identity, thread, rules, *, home=None, now=None):
    _require_run(run)
    keys = (identity, thread, rules)
    for key in keys:
        _require_observation(key)
    at = _clock(now)
    if not at:
        raise DossierError("The local report clock is invalid.")
    location = _home(home)
    with store.connect(location, write=False) as db:
        if db is None:
            raise DossierError("Prepare the local report first.")
        records = {row["id"]: row for _, row in _versions(store.captures(db, run, at))
                   if row["decision"] == "confirmed" and _eligible(row, "private", at)}
        rows = [records.get(key) for key in keys]
        if (any(row is None for row in rows)
                or tuple(row["kind"] for row in rows) != ("identity", "community_thread", "community_rules")
                or not _subject(rows[0]).startswith("community:")
                or any(_subject(row) != _subject(rows[0]) or row["provenance"] != identity for row in rows[1:])):
            raise DossierError("Vet an approved community with its exact current thread and rules observations.")
    with store.connect(location, write=True) as db:
        store.expire_payloads(db, at)
        store.vet_community(db, run, keys, tuple(row["review_id"] for row in rows), at)


def _published(value):
    if isinstance(value, str) and len(value) in (10, 20):
        return {"precision": "day" if len(value) == 10 else "second", "value": value, "missing_reason": None}
    return {"precision": "unknown", "value": None, "missing_reason": "not_reported"}


def _records(scope, target, comps, as_of, at, audience):
    envelope = {
        "schema_version": 1, "owner_scope": scope, "audience": audience, "request_kind": "manual_comps",
        "input_url": None, "target": target, "as_of": as_of,
        **{name: [] for name in ("comparables", "entities", "aliases", "captures", "observations",
                                 "proofs", "relations", "checks", "community_reviews", "receipts")},
    }
    context = {
        "schema_version": 1, "owner_scope": scope, "target_app_id": target["app_id"], "now": at,
        "usage": "normal", "audiences": ["private", "export"], "target_title_approval": None,
        **{name: [] for name in ("policies", "suppressed_entities", "suppressed_proofs", "authorized_receipt_ids",
                                 "currency_codes", "proof_approvals", "entity_approvals", "comparable_approvals",
                                 "relation_approvals", "alias_approvals", "community_approvals", "check_approvals")},
    }
    for app in comps:
        envelope["comparables"].append({
            "app_id": app, "title": f"Steam AppID {app}", "kind": "base", "base_app_id": None,
            "review": "pending", "demo_status": "not_applicable", "evidence_ids": [],
        })
    return envelope, context


def _versions(captures):
    latest = {}
    for row in captures:
        identity = row["identity"]
        if row["payload"] is not None or not identity.startswith("local-revision:"):
            identity = store.capture_identity_key(identity)
        key = (row["source"], row["kind"], identity)
        prior = latest.get(key)
        latest[key] = ((prior[0] + 1 if prior else 1), row)
    return latest.values()


def _eligible(row, audience, at):
    payload = row["payload"]
    return (payload is not None and row["expires"] > at and _scope(row["source"])
            and (audience == "private" or (_allows_export(row["source"]) and payload.get("export_allowed") is True)))


def _append_proof(envelope, context, row, version, policies):
    data = row["payload"]
    source, kind = row["source"], row["kind"]
    ident = _identifier("proof", source, kind, row["identity"])
    policy = _policy(source, data["method"])
    policies[policy["id"]] = policy
    proof = {"id": ident, "kind": kind}
    capture = {
        "id": _identifier("capture", row["id"]), "proof_id": ident, "captured_at": row["observed"],
        "source": source, "policy": {"id": policy["id"], "version": policy["version"]},
        "rights_basis": policy["rights_basis"], "data_class": policy["data_class"],
        "allowed": _operations(True, data.get("export_allowed") is True), "outcome": "complete",
    }
    approved_at = row["reviewed_at"] if row["decision"] == "confirmed" else None
    observation = {
        "id": row["id"], "capture_id": capture["id"], "payload_version": version,
        "status": "verified" if approved_at else "unverified", "observed_at": row["observed"],
        "published": _published(data.get("published")), "verified_at": approved_at,
        "expires_at": row["expires"], "url": data["url"],
    }
    envelope["proofs"].append(proof)
    envelope["captures"].append(capture)
    envelope["observations"].append(observation)
    if approved_at:
        context["proof_approvals"].append({
            "approved_at": approved_at, "proof": proof, "capture": capture, "observation": observation,
        })
    return {"proof_id": ident, "observation_id": row["id"]}


def _steam_record(envelope, context, run, row, ref):
    app = row["identity"]
    title = row["payload"]["title"]
    if row["decision"] != "confirmed":
        return
    if app == run["target"]:
        provenance = {"origin": "provider", "evidence": ref}
        envelope["target"].update(title=title, verification="verified", proof_id=ref["proof_id"],
                                  title_provenance=provenance)
        context["target_title_approval"] = {
            "approved_at": row["reviewed_at"], "app_id": app, "title": title, "provenance": provenance,
        }
        return
    comp = next(row for row in envelope["comparables"] if row["app_id"] == app)
    comp.update(title=title, review="confirmed", evidence_ids=[ref["proof_id"]])
    context["comparable_approvals"].append({
        "approved_at": row["reviewed_at"], "comparable": comp, "evidence": [ref],
    })


def _subject(row):
    payload = row["payload"]
    return payload.get("subject") or (row["source"] + ":" + payload["entity"] if payload.get("entity") else None)


def _entity_kind(subject):
    return subject.split(":", 1)[0] if subject.startswith(("outlet:", "community:")) else "creator"


def _identities(envelope, context, records, refs, locally_visible):
    entities = {}
    for row in records:
        if row["kind"] != "identity" or row["decision"] != "confirmed":
            continue
        subject = _subject(row)
        if subject.startswith("twitch:") and not _twitch_binding(
            locally_visible, subject, urlsplit(row["payload"]["url"]).path.strip("/"), context["now"]
        ):
            continue
        approved_at = row["reviewed_at"]
        evidence = refs[row["id"]]
        entity = {
            "id": subject, "kind": _entity_kind(subject), "name": row["payload"]["title"],
            "source_scope": _identifier("scope", subject, row["payload"]["url"]),
            "provenance_id": evidence["proof_id"], "contact_id": None, "contact_missing_reason": "unchecked",
        }
        contacts = [r for r in records if r["kind"] in ("creator_about", "submissions")
                    and r["decision"] == "confirmed" and _subject(r) == subject and r["provenance"] == row["id"]]
        contact = max(contacts, key=lambda r: (r["reviewed_at"], r["id"]), default=None)
        contact_observation = None
        if contact:
            entity.update(contact_id=refs[contact["id"]]["proof_id"], contact_missing_reason=None)
            contact_observation = contact["id"]
            approved_at = max(approved_at, contact["reviewed_at"])
        envelope["entities"].append(entity)
        context["entity_approvals"].append({
            "approved_at": approved_at, "entity": entity, "provenance_observation_id": row["id"],
            "contact_observation_id": contact_observation,
        })
        entities[subject] = (entity, row)
    return entities


def _relations(envelope, context, records, refs, entities):
    target = envelope["target"]["app_id"]
    for row in records:
        subject, kind = _subject(row), row["kind"]
        if subject not in entities or row["decision"] != "confirmed":
            continue
        _, identity = entities[subject]
        if kind in _COVERAGE_KINDS:
            options = [(review["related_app"], "target_coverage" if review["related_app"] == target else "comp_coverage",
                        review["reviewed_at"], review["provenance"]) for review in row["related_reviews"]]
        elif kind in ("steam_quote", "community_thread", "community_rules"):
            if kind == "steam_quote" and not _steam_witness(row):
                continue
            options = [(target, "target_quote" if kind == "steam_quote" else kind,
                        row["reviewed_at"], row["provenance"])]
        else:
            continue
        for app, relation_kind, reviewed_at, provenance in options:
            if provenance != identity["id"]:
                continue
            ref = refs[row["id"]]
            relation = {
                "id": _identifier("relation", subject, ref["proof_id"], app, relation_kind),
                "proof_id": ref["proof_id"], "entity_id": subject, "game_app_id": app,
                "kind": relation_kind, "decision": "confirmed", "reviewed_at": reviewed_at,
                "fit_note": None, "observation_id": row["id"],
            }
            envelope["relations"].append(relation)
            context["relation_approvals"].append({
                "approved_at": max(reviewed_at, identity["reviewed_at"]), "relation": relation,
                "entity_provenance_observation_id": identity["id"],
            })


def _quote_locales():
    values = (os.environ.get("GAMECROWDS_DOSSIER_STEAM_LOCALES") or "en-US").split(",")
    if not 1 <= len(values) <= 8 or not all(re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", v) for v in values):
        raise DossierError("Configure at most eight exact Steam review locales.")
    return set(values)


def _check_scope(row, identity):
    payload = row["payload"]
    source = identity["payload"]
    checked = urlsplit(payload["url"])
    original = urlsplit(source["url"])
    return (checked.hostname == original.hostname
            and (checked.path.rstrip("/") in (original.path.rstrip("/"), original.path.rstrip("/") + "/videos")
                 or _subject(row).startswith("outlet:")))


def _steam_witness(row):
    payload = row["payload"]
    return bool(payload.get("checked_on") and payload.get("accolades") is True and payload.get("visibility") == "visible")


def _known_targets(records, identities, target, now, as_of):
    known = set()
    for row in records:
        if not _eligible(row, "private", now):
            continue
        subject = _subject(row)
        identity = identities.get(subject)
        if identity is None:
            continue
        if (row["kind"] == "steam_quote" and row["decision"] == "confirmed"
                and row["provenance"] == identity and row["payload"]["app_ids"] == [target] and _steam_witness(row)):
            known.add(subject)
        if row["kind"] not in _COVERAGE_KINDS:
            continue
        published = row["payload"].get("published")
        if not published or (published > as_of[:10] if len(published) == 10 else published > as_of):
            continue
        if any(review["related_app"] == target and review["provenance"] == identity
               for review in row["related_reviews"]):
            known.add(subject)
    return known


def _checks(envelope, context, records, refs, entities, policies, withheld_targets):
    target_record = envelope["target"]
    target = target_record["app_id"]
    reviewed_title = target_record["title"] if target_record["verification"] == "verified" else None
    for subject, (entity, identity) in entities.items():
        if subject in withheld_targets:
            continue
        titles = [row for row in records if row["kind"] == "title_check" and _subject(row) == subject]
        quotes = [row for row in records if row["kind"] == "official_quote_check" and _subject(row) == subject]
        for kind, group in (("title_coverage", titles), ("official_quotes", quotes)):
            if not group:
                continue
            row = max(group, key=lambda item: (item["observed"], item["id"]))
            required = group
            clear = all(value["decision"] == "confirmed" and value["provenance"] == identity["id"]
                        and value["payload"]["result"] == "clear" for value in group)
            if kind == "official_quotes":
                required = [value for value in group if value["payload"]["locale"] in _quote_locales()]
                clear = (_quote_locales() == {value["payload"]["locale"] for value in required}
                         and all(value["decision"] == "confirmed" and value["provenance"] == identity["id"]
                                 and value["payload"]["result"] == "clear" and _steam_witness(value)
                                 for value in required))
                if not required:
                    continue
                row = max(required, key=lambda item: (item["observed"], item["id"]))
            else:
                witness = row["payload"]
                title = reviewed_title.strip().casefold() if reviewed_title else None
                query = witness.get("query") or ""
                clear = (clear and _check_scope(row, identity) and title is not None
                         and witness.get("exhausted") is True and query.strip().casefold() == title
                         and bool(witness.get("checked_on"))
                         and title in {alias.strip().casefold() for alias in witness["aliases"]})
            checked_at = max((r["reviewed_at"] or r["observed"]) for r in required)
            policy = _policy(row["source"], "manual")
            policies[policy["id"]] = policy
            check = {
                "id": _identifier("check", subject, kind, row["id"]), "entity_id": subject,
                "target_app_id": target, "source_scope": entity["source_scope"], "kind": kind,
                "status": "complete_clear" if clear else "incomplete", "checked_at": checked_at,
                "expires_at": min(item["expires"] for item in required), "source": row["source"],
                "policy": {"id": policy["id"], "version": policy["version"]}, "rights_basis": policy["rights_basis"],
                "allowed": _operations(True, all(r["payload"].get("export_allowed") is True for r in required)),
                "evidence": refs[row["id"]],
            }
            envelope["checks"].append(check)
            if clear:
                context["check_approvals"].append({
                    "approved_at": max(checked_at, identity["reviewed_at"]), "check": check,
                    "entity_provenance_observation_id": identity["id"],
                })


def _communities(envelope, context, records, refs, entities, vettings, current):
    for subject, (entity, identity) in entities.items():
        if entity["kind"] != "community":
            continue
        eligible = [r for r in records if r["decision"] == "confirmed" and _subject(r) == subject
                    and r["provenance"] == identity["id"]]
        thread = next((r for r in reversed(eligible) if r["kind"] == "community_thread"), None)
        rules = next((r for r in reversed(eligible) if r["kind"] == "community_rules"), None)
        if thread is None or rules is None:
            continue
        keys = tuple(row["id"] for row in (identity, thread, rules))
        reviewed = tuple(row["review_id"] for row in (identity, thread, rules))
        if tuple(current.get(key) for key in keys) != reviewed:
            continue
        at = vettings.get((*keys, *reviewed))
        if at is None or at < max(thread["reviewed_at"], rules["reviewed_at"], identity["reviewed_at"]):
            continue
        reviewed = {"entity_id": subject, "decision": "vetted", "reviewed_at": at}
        envelope["community_reviews"].append(reviewed)
        context["community_approvals"].append({
            "approved_at": at, "review": reviewed, "entity_provenance_observation_id": identity["id"],
            "thread": refs[thread["id"]], "rules": refs[rules["id"]],
        })


def project(run_id, *, home=None, now=None, as_of=None, audience="private"):
    _require_run(run_id)
    at = _clock(now)
    as_of = at if as_of is None else sources.valid_date(as_of)
    if not at or not as_of or as_of > at or audience not in ("private", "export"):
        raise DossierError("Choose a current or past report view.")
    with store.connect(_home(home), write=False) as db:
        if db is None:
            raise DossierError("Prepare the local report first.")
        saved = store.run_record(db, run_id)
        if saved["created"] and saved["created"] > as_of:
            raise DossierError("This report did not exist at the selected time.")
        scope = store.owner(db)
        records = store.captures(db, run_id, as_of)
        current_records = store.captures(db, run_id, at) if as_of != at else records
        denied = store.suppressed(db)
        vettings = store.community_vettings(db, run_id, as_of)
    target = {"app_id": saved["target"], "title": saved["title"], "verification": "unverified",
              "proof_id": None, "title_provenance": None}
    envelope, context = _records(scope, target, saved["comps"], as_of, at, audience)
    if saved["title"]:
        provenance = {"origin": "user_supplied", "evidence": None}
        target["title_provenance"] = provenance
        context["target_title_approval"] = {
            "approved_at": saved["created"] or as_of, "app_id": saved["target"], "title": saved["title"],
            "provenance": provenance,
        }
    policies = {}
    admitted = []
    refs = {}
    versions = [(version, row) for version, row in _versions(records)
                if _eligible(row, "private", at) and (row["source"], row["identity"]) not in denied
                and ("owner", _subject(row)) not in denied]
    for version, row in versions:
        if not _eligible(row, audience, at):
            continue
        if row["kind"] in ("twitch_category",):
            continue
        subject = _subject(row)
        if subject is not None and ("owner", subject) in denied:
            continue
        ref = _append_proof(envelope, context, row, version, policies)
        if row["kind"] == "steam_app":
            _steam_record(envelope, context, saved, row, ref)
        else:
            admitted.append(row)
            refs[row["id"]] = ref
    entities = _identities(envelope, context, admitted, refs, [row for _, row in versions])
    _relations(envelope, context, admitted, refs, entities)
    identity_revisions = {subject: record["id"] for subject, (_, record) in entities.items()}
    known_targets = _known_targets(records, identity_revisions, saved["target"], at, as_of)
    _checks(envelope, context, admitted, refs, entities, policies, known_targets)
    current_community = {row["id"]: row["review_id"] for _, row in _versions(current_records)
                         if row["kind"] in ("identity", "community_thread", "community_rules")
                         and row["decision"] == "confirmed" and _eligible(row, audience, at)}
    _communities(envelope, context, admitted, refs, entities, vettings, current_community)
    context["policies"] = list(policies.values())
    output = dossier.project_dossier(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode(), context)
    if "error" in output:
        raise DossierError("These records can't be turned into a report. Check them with gamecrowds dedupe.")
    return output
