"""Version 6, C9: the genre test. Ported unchanged from GameCrowds' frozen benchmark version 6 (genre.py, sha256 41399ce6...).
The open tool uses target_keys and matched (the guard); measure_keys is the benchmark's R4 measure, kept for parity.

R4 measure (T3 brief, fixed): for a horror target, a comp is genre-matched when Horror, Psychological Horror
or Survival Horror is in its top 10 GetItems tags; for a non-horror control, when the target's first-ranked
GetItems tag is in the comp's top 10.

C9 guard (version 6, uniform): the target is a horror target when one of those three tags is among the tags
GetItems returns for any of its apps (base or demo; the run fetches 20, include_tag_count 20); then the key tags are the three horror tags. Otherwise the key tag is the
first-ranked tag of the target's base app (its demo's when the base has no tags). A comp may be served only
when one of the key tags is in its own top 10.
"""
HORROR = {1667, 1721, 3978}   # Horror, Psychological Horror, Survival Horror (GetTagList ids)
TOP = 10
TARGET_TOP = 20   # refined after a first look at development data: row 41 has Horror at rank 12 (T3-log.md)


def top_tags(item, n=TOP):
    """The first n tags in the order GetItems returns them (its tags list). Correction D9-01 (round 2): the
    first version sorted by weight and broke ties by tag id, which is not GetItems' order."""
    return [t['tagid'] for t in ((item or {}).get('tags') or [])[:n]]


def target_keys(items, ids):
    """(is_horror, key tag ids) for a target given its app ids (base first)."""
    ids = [str(a) for a in ids]
    for a in ids:
        if HORROR & set(top_tags(items.get(a), TARGET_TOP)):
            return True, set(HORROR)
    for a in ids:
        t = top_tags(items.get(a), 1)
        if t:
            return False, {t[0]}
    return False, set()


def measure_keys(items, ids, horror_row):
    """The R4 measure's key tags: the three horror tags for a development horror row, else the target's
    first-ranked tag."""
    if horror_row:
        return set(HORROR)
    for a in [str(x) for x in ids]:
        t = top_tags(items.get(a), 1)
        if t:
            return {t[0]}
    return set()


def matched(items, comp_id, keys):
    return bool(keys & set(top_tags(items.get(str(comp_id)))))
