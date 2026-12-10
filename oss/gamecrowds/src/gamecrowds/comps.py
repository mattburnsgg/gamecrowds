"""The comp finder: comparable games for a target, scored by Steam tags.

The scoring is GameCrowds' benchmark comp rules, version 6 (research comps.py v6, sha256 4bb16911...),
ported for one target at a time with the same constants and the same order of steps:

- tag value = rank weight x rarity x generic factor; w(r) = 1 / (1 + (r - 1) / 5); rarity from the frozen
  developer's local table (a tag missing from it gets ln(N)); generic tags (names.GENERIC) keep 20%;
  the target takes the larger of its base and demo weights;
- score = cosine similarity of the target and candidate vectors;
- eligibility: a game (a demo is scored as its parent), not the target or its demo, not coming soon
  without a demo, at least 50 Steam reviews on the game or one of its demos;
- C12: a pool line whose id is not a Steam app id (a bundle) is recorded and never scored;
- C9: a candidate must carry one of the target's key tags in its own top 10 (genre.py);
- franchise cap: at most 2 comps per franchise (or developer list);
- editor step: the best-scoring eligible game you name as a comparison is promoted into the top 5,
  taking the last places, at most 3 promotions;
- served comps: the first 5 of the served list.

What is new in the open tool is where the candidate pool comes from (pool() below) and your edits.
"""
import collections
import math
import re

from . import genre
from .idf import load_idf
from .names import GENERIC

GENERIC_FACTOR = 0.2
RANK_DECAY = 5.0
FRANCHISE_CAP = 2
EDITOR_MAX = 3
MIN_REVIEWS = 50
TOP_N_OUT = 10
SERVED = 5
SCORE_FLOOR = 0.45   # benchmark "not enough matches" reading: best comp scoring under this is a weak comp set
LABEL = 'edit before use'


def rank_weight(r):
    return 1.0 / (1.0 + (r - 1) / RANK_DECAY)


def tag_ranks(item):
    tags = sorted(item.get('tags') or [], key=lambda x: (-x['weight'], x['tagid']))
    return {t['tagid']: i + 1 for i, t in enumerate(tags)}


def tag_name(tn, t):
    return (tn.get(str(t)) or str(t)).strip()


# --- the candidate pool -------------------------------------------------------------------------

def plan_tag_searches(items, tn, target_ids, universe_ids):
    """The two tag searches of the benchmark rule (research tagsearch_plan.py): drop generic tags and any
    tag whose name appears as a whole word inside another of the target's tags; core1 and core2 are the two
    highest normalised weights (base and demo merged); distinct is the highest weight x ln(N/df) over the
    universe. Search 1 = core1 + core2, search 2 = core1 + distinct. Returns [(core1, core2), (core1, d)]."""
    universe = {a: items[a] for a in universe_ids if a in items}
    for a in target_ids:
        if a in items:
            universe[a] = items[a]
    n = len(universe)
    df = collections.Counter()
    for v in universe.values():
        for t in set(x['tagid'] for x in v.get('tags') or []):
            df[t] += 1
    agg = {}
    for a in target_ids:
        tg = (items.get(a) or {}).get('tags') or []
        if not tg:
            continue
        m = max(x['weight'] for x in tg)
        for x in tg:
            agg[x['tagid']] = max(agg.get(x['tagid'], 0.0), x['weight'] / m)
    names = {t: tag_name(tn, t) for t in agg}

    def contained(t):
        return any(o != t and re.search(r'(^|[ \-])' + re.escape(names[t]) + r'($|[ \-])', names[o]) for o in agg)
    cand = [(t, w) for t, w in agg.items() if names[t] not in GENERIC and not contained(t)]
    by_w = sorted(cand, key=lambda x: (-round(x[1], 6), x[0]))
    if len(by_w) < 2:
        return []
    c1, c2 = by_w[0][0], by_w[1][0]
    rest = [(t, w * math.log(n / df[t])) for t, w in cand if t not in (c1, c2) and df[t]]
    out = [(c1, c2)]
    if rest:
        out.append((c1, sorted(rest, key=lambda x: (-round(x[1], 6), x[0]))[0][0]))
    return out


# --- scoring ------------------------------------------------------------------------------------

def score(items, tn, target_ids, pool, named=(), idf=None, max_idf=None):
    """Scores one target. items: {appid: GetItems item} for the target, every pool app and demo parents.
    pool: [{'candidate_appid', 'source', 'position'}]. named: [(appid, label)] games you name as comparisons.
    Returns {'key_tags', 'candidates', 'scored', 'tag_list', 'served'}."""
    if idf is None:
        idf, max_idf = load_idf()
    tids = [str(a) for a in target_ids]
    tset = set(tids)
    for a in tids:
        p = ((items.get(a) or {}).get('related_items') or {}).get('parent_appid')
        if p:
            tset.add(str(p))

    def is_game(a):
        it = items.get(a)
        return bool(it) and it.get('success') == 1 and it.get('type') == 0 and bool(it.get('tags'))

    def resolve(a):
        it = items.get(a)
        if not it or it.get('success') != 1:
            return None, 'excluded: GetItems success != 1'
        if it.get('type') == 1:
            p = str((it.get('related_items') or {}).get('parent_appid') or '')
            if p and is_game(p):
                return p, 'demo mapped to parent ' + p
            return None, 'excluded: demo with no resolvable parent'
        if it.get('type') != 0:
            return None, 'excluded: not a game (type %s)' % it.get('type')
        if not it.get('tags'):
            return None, 'excluded: no tags'
        return a, ''

    def vec(tag_weights):
        return {t: w * idf.get(t, max_idf) * (GENERIC_FACTOR if tag_name(tn, t) in GENERIC else 1.0) for t, w in tag_weights.items()}

    def vec_item(a):
        return vec({t: rank_weight(r) for t, r in tag_ranks(items[a]).items()})

    def vec_target():
        best = {}
        for a in tids:
            if not (items.get(a) or {}).get('tags'):
                continue
            for t, r in tag_ranks(items[a]).items():
                best[t] = max(best.get(t, 0.0), rank_weight(r))
        return vec(best)

    def cosine(u, v):
        dot = sum(u[t] * v[t] for t in u if t in v)
        nu = math.sqrt(sum(x * x for x in u.values()))
        nv = math.sqrt(sum(x * x for x in v.values()))
        return dot / (nu * nv) if nu and nv else 0.0

    def released_or_demo(a):
        rel = items[a].get('release') or {}
        return not rel.get('is_coming_soon') or bool((items[a].get('related_items') or {}).get('demo_appid'))

    def review_count(a):
        return (((items.get(a) or {}).get('reviews') or {}).get('summary_filtered') or {}).get('review_count', 0) or 0

    def audience(a):
        best = review_count(a)
        for d in (items[a].get('related_items') or {}).get('demo_appid') or []:
            best = max(best, review_count(str(d)))
        for k, it in items.items():
            if it.get('type') == 1 and str((it.get('related_items') or {}).get('parent_appid') or '') == a:
                best = max(best, review_count(k))
        return best

    def franchise_key(a):
        bi = items[a].get('basic_info') or {}
        f = bi.get('first_franchise_clan_account_id')
        if f:
            return 'franchise:%s' % f
        return 'developer:' + '|'.join(sorted(d.get('name', '') for d in bi.get('developers') or []))

    is_horror, keys = genre.target_keys(items, tids)
    key_names = '/'.join(sorted(tag_name(tn, k) for k in keys))

    def exclusion(g):
        if g in tset:
            return 'excluded: the target itself'
        if not released_or_demo(g):
            return 'excluded: coming soon with no demo'
        if audience(g) < MIN_REVIEWS:
            return 'excluded: audience floor (%d reviews on game and demos, under %d)' % (audience(g), MIN_REVIEWS)
        if not genre.matched(items, g, keys):
            return 'excluded: genre guard (C9): none of the key tags %s in its top 10' % key_names
        return ''

    candidates = []
    sources = collections.defaultdict(set)
    for r in pool:
        a = str(r['candidate_appid'])
        if not a.isdigit():
            candidates.append({'candidate_appid': a, 'name': r.get('name', ''), 'source': r['source'], 'position': r.get('position', ''),
                               'scored_as': '', 'status': 'excluded: bundle or other non-app id, not a game (C12)'})
            continue
        g, note = resolve(a)
        excl = note if g is None else exclusion(g)
        candidates.append({'candidate_appid': a, 'name': (items.get(a) or {}).get('name') or r.get('name', ''),
                           'source': r['source'], 'position': r.get('position', ''), 'scored_as': g or '',
                           'status': excl or ('ok' if not note else note)})
        if not excl:
            sources[g].add(r['source'])
    for a, label in named:
        a = str(a)
        g, note = resolve(a)
        excl = note if g is None else exclusion(g)
        candidates.append({'candidate_appid': a, 'name': (items.get(a) or {}).get('name') or label, 'source': 'named: ' + label,
                           'position': '', 'scored_as': g or '', 'status': excl or 'ok (you named it as a comparison)'})
        if not excl:
            sources[g].add('developer:' + label)

    vt = vec_target()
    scored = []
    for a, srcs in sources.items():
        vc = vec_item(a)
        s = cosine(vt, vc)
        contrib = sorted(((vt[t] * vc[t], t) for t in vt if t in vc), key=lambda x: (-x[0], x[1]))
        top = ' | '.join(tag_name(tn, t) for _, t in contrib[:3])
        scored.append((round(s, 6), a, top, srcs))
    scored.sort(key=lambda x: (-x[0], int(x[1])))

    def row(a, s, top, srcs, **extra):
        it = items[a]
        d = {'appid': a, 'name': it.get('name'), 'score': '%.4f' % s, 'top_tags': top, 'source': '; '.join(sorted(srcs)),
             'review_count': review_count(a), 'audience_reviews': audience(a),
             'coming_soon': bool((it.get('release') or {}).get('is_coming_soon')), 'franchise_key': franchise_key(a)}
        d.update(extra)
        return d

    tag_list, per_key = [], collections.Counter()
    for s, a, top, srcs in scored:
        k = franchise_key(a)
        if per_key[k] >= FRANCHISE_CAP:
            continue
        per_key[k] += 1
        tag_list.append(row(a, s, top, srcs, rank=len(tag_list) + 1))
        if len(tag_list) >= TOP_N_OUT:
            break

    top5 = [r['appid'] for r in tag_list[:SERVED]]
    named_titles = sorted({src.split(':', 1)[1] for _, _, _, srcs in scored for src in srcs if src.startswith('developer:')})
    promoted = []
    for nm in named_titles:
        best = next((x for x in scored if 'developer:' + nm in x[3]), None)
        if best and best[1] not in top5 and best[1] not in [p[1] for p, _ in promoted]:
            promoted.append((best, nm))
    promoted.sort(key=lambda x: (-x[0][0], int(x[0][1])))
    promoted = promoted[:EDITOR_MAX]
    served = [dict(r, served_by='tag score', tag_rank=r['rank']) for r in tag_list[:SERVED - len(promoted)]]
    tag_rank_of = {r['appid']: r['rank'] for r in tag_list}
    for (s, a, top, srcs), nm in promoted:
        served.append(row(a, s, top, srcs, served_by='editor: developer named ' + nm, tag_rank=tag_rank_of.get(a, '')))
    for r in tag_list:
        if len(served) >= TOP_N_OUT:
            break
        if r['appid'] not in [x['appid'] for x in served]:
            served.append(dict(r, served_by='tag score', tag_rank=r['rank']))
    for i, r in enumerate(served, 1):
        r.pop('rank', None)
        r['served_rank'] = i
    return {'key_tags': sorted(tag_name(tn, k) for k in keys), 'horror_target': is_horror, 'candidates': candidates,
            'scored': [{'appid': a, 'score': '%.4f' % s, 'top_tags': top, 'source': '; '.join(sorted(srcs))} for s, a, top, srcs in scored],
            'tag_list': tag_list, 'served': served}


# --- your edits ---------------------------------------------------------------------------------

def apply_edits(served, edits, items):
    """The comps used for a search: the first 5 suggestions, less the ones you removed, plus the ones you
    added (your choice stands; it is labelled as yours). Returns [{'appid', 'name', 'by'}]."""
    removed = {a for a, act in edits.items() if act == 'remove'}
    out = [{'appid': r['appid'], 'name': r['name'], 'by': r['served_by'], 'score': r['score']}
           for r in served[:SERVED] if r['appid'] not in removed]
    for a, act in edits.items():
        if act == 'add' and a not in [x['appid'] for x in out]:
            out.append({'appid': a, 'name': (items.get(a) or {}).get('name') or a, 'by': 'added by you', 'score': ''})
    return out
