"""Steam facts about one game, cached in the local store: its item, demos, parent, release dates,
developers and publishers, and its siblings (other Steam apps whose names contain its name)."""
import datetime

from . import c1, steam
from .names import name_variants, norm_title, query_name

STEAM_MAX_AGE_DAYS = 7


def _age_days(ts):
    try:
        t = datetime.datetime.strptime(ts, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None
    return (datetime.datetime.now(datetime.timezone.utc) - t).days


def ensure_items(store, appids, refresh=False):
    """Items for the app ids, from the store when fetched in the last 7 days, else from GetItems."""
    ids = [str(a) for a in dict.fromkeys(str(a) for a in appids)]
    want = [a for a in ids if refresh or (_age_days(store.item_fetched_at(a)) is None) or _age_days(store.item_fetched_at(a)) > STEAM_MAX_AGE_DAYS]
    if want:
        store.put_items(steam.get_items(want))
    return store.items(ids)


def ensure_tag_names(store):
    tn = store.tag_names()
    if not tn:
        store.put_tag_names(steam.tag_list())
        tn = store.tag_names()
    return tn


def resolve_target(store, appid):
    """(base app id, [base, demo ids...], items). A demo URL resolves to its full game when Steam names one."""
    items = ensure_items(store, [appid])
    it = items.get(str(appid)) or {}
    if it.get('success') != 1:
        raise steam.SteamError('Steam has no store item for app %s' % appid)
    base = str(appid)
    if it.get('type') == 1:
        p = str((it.get('related_items') or {}).get('parent_appid') or '')
        if p:
            base = p
    items = ensure_items(store, [base])
    demos = [str(d) for d in ((items.get(base) or {}).get('related_items') or {}).get('demo_appid') or []]
    ids = [base] + demos
    items = ensure_items(store, ids)
    return base, ids, items


def earliest_date(items, ids):
    """The earliest Steam date of the game or any of its demos (release or original release), or None."""
    ds = []
    for a in ids:
        rel = (items.get(str(a)) or {}).get('release') or {}
        for k in ('steam_release_date', 'original_release_date'):
            if rel.get(k):
                ds.append(int(rel[k]))
    if not ds:
        return None
    return datetime.datetime.fromtimestamp(min(ds), datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def devpub(item):
    bi = (item or {}).get('basic_info') or {}
    return sorted({d.get('name', '') for d in (bi.get('developers') or []) + (bi.get('publishers') or []) if d.get('name')})


def context(store, appid, other_names=()):
    """Everything the video matcher needs for one game."""
    base, ids, items = resolve_target(store, appid)
    name = items[base].get('name') or ''
    variants = name_variants(name, other_names)
    rows = steam.search_suggestions(query_name(name))
    known = {}
    for it in rows:
        a = str(it.get('appid') or it.get('id'))
        known[a] = (it.get('name'), it.get('type'), str((it.get('related_items') or {}).get('parent_appid') or ''))
    sib = c1.sibling_names(base, variants, {a: v for a, v in known.items() if a not in ids})
    full = norm_title(name)
    generic = len(full.split()) == 1 and sum(1 for s in sib if (' ' + full + ' ') in (' ' + norm_title(s) + ' ')) >= 10
    return {'appid': base, 'ids': ids, 'name': name, 'query': query_name(name), 'variants': variants, 'siblings': sib,
            'generic': generic, 'earliest': earliest_date(items, ids), 'devpub': devpub(items[base]),
            'other_names': list(other_names), 'coming_soon': bool((items[base].get('release') or {}).get('is_coming_soon'))}
