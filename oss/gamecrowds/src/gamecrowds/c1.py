"""C1 game-identity filter, ported from GameCrowds' frozen benchmark version 6 (c1.py, sha256 0339eaff...).
The rule code below is unchanged; only the import path changed and the research pipeline hook (c1_setup) is left out.
The open tool supplies siblings from Steam's keyless SearchSuggestions call instead of a store search page.
Pure functions; the caller supplies the sibling list.

c1_reason(title, comp_name, variants, siblings, generic) returns why a title that names the comp is
NOT coverage of it, or None. It looks only at the places where the title names the comp (a "naming":
the title words equal to one of the comp's name variants, comps_common.name_variants, or to a full-name
form, full_forms(); a naming inside a longer naming is dropped; a number written "#2" is never part of a
name). The same rules apply to every comp; the rule ids are used in the evaluation.

  G  non-gameplay marker anywhere in the title (unboxing, unboxed, merch, merchandise, cosplay,
     speedpaint, fan art, music video, AMV, launch event, event tour, trailer reaction, vlog, game
     show, games show, theme park), unless the title also says "gameplay".
  S  sibling: every naming of the comp's full name lies inside the title's naming of another Steam
     app whose name contains one of the comp's variants (a sequel, episode, spin-off or other game,
     from Steam store search pages and GetItems; the comp's own demo, DLC and soundtracks excluded).
  N  sequel marker directly after a naming: a numeral 2 to 9 or a roman numeral II to IX, with at
     most one separator, unless the comp's own name has that token; a time such as "3:03" is not a
     sequel marker.
  C  comparison or crossover: "like <comp>", "<comp>-like", "<comp>-style", "<comp> style",
     "inspired by <comp>", "<comp>-inspired", "<comp> meets", "<comp> but", "from the creators /
     developers / devs / makers / studio of <comp>", "creators / makers / developers of <comp>",
     "<comp> devs / developers / creators", "in the style of <comp>", "similar to <comp>",
     "alternatives to <comp>", "parecido a <comp>", "estilo (de) <comp>", "entre <comp>",
     "mezcla(n) <comp>", "x <comp>", "от создателей <comp>". ("+" is not used: "A + B" titles are
     often one video of several games.)
  P  the naming comes right after "<words>:" in the same title segment, and the last of those words is
     not gameplay vocabulary, so the title names a game whose subtitle is the comp's name
     ("The Conjuring: Unspoken" for Unspoken).
  Q  a naming of only part of the comp's name (not the full name) followed by ":" and a word, so the
     title names another subtitle of the series ("Fears to Fathom: Woodbury Getaway").
  I  isolation: when the comp's name is generic (one word that at least 10 other Steam apps on its
     search page contain), or when the title names only part of the comp's name, at least one naming
     must stand alone in its title segment (the other words in the segment are gameplay vocabulary or
     numbers; hashtags do not count as namings). Otherwise the title is rejected.
"""
import re
from .names import norm_title

SEQ = re.compile(r'(?:[2-9](?![\w.]|:\d)|(?:II|III|IV|V|VI|VII|VIII|IX)(?!\w))')
SEP = re.compile(r'\s*[:\-–]\s*|\s+')
COMPARE_BEFORE = re.compile(
    r'(?:\blike|\binspired\s+by|\bfrom\s+the\s+(?:creators?|developers?|devs|makers?|studio)\s+of|'
    r'\b(?:creators?|makers?|developers?|devs)\s+of|'
    r'\bin\s+the\s+style\s+of|\bsimilar\s+to|\balternatives?\s+(?:to|a)|\bparecido\s+a|\bestilo(?:\s+de)?|'
    r'\bentre|\bmezclan?|\bx|от\s+создателей)\s*$', re.I)
COMPARE_AFTER = re.compile(r'\s*(?:(?:-\s*|\s)(?:like|style|inspired|meets|but|devs|developers?|creators?)\b(?![\'’]))', re.I)
NONPLAY = re.compile(r'\bunboxing\b|\bunboxed\b|\bmerch\b|\bmerchandise\b|\bcosplay\b|\bspeedpaint\b|\bfan\s*art\b|'
                     r'\bmusic\s+video\b|\bamv\b|\blaunch\s+event\b|\bevent\s+tour\b|\btrailer\s+reaction\b|'
                     r'\bvlog\b|\bgames?\s+show\b|\btheme\s+park\b', re.I)
GAMEPLAY = re.compile(r'\bgameplay\b', re.I)
# Gameplay vocabulary for rules P and I (lower case, accents kept).
VOCAB = set('''gameplay gameplays walkthrough playthrough longplay full game games demo part parts pt ep episode
episodio episodios parte chapter cap capitulo capítulo let's lets let s play plays playing played stream live
en español espanol pc ps5 ps4 xbox switch steam 4k 60fps fps uhd hd no commentary sin comentarios completo
completa final ending endings all review first look impressions primeras impresiones jogo juego horror indie
terror new nuevo прохождение стрим игра финал'''.split())
SEGSEP = re.compile(r"[^\w\s'’]")


def tokens(title):
    out = []
    low = (title or '').lower()
    for m in re.finditer(r'[a-z0-9]+', low):
        w = {'ii': '2', 'iii': '3'}.get(m.group(0), m.group(0))
        if m.start() > 0 and low[m.start() - 1] == '#':
            w = '#' + w  # a hashtag or an episode number ("#2") is never part of a name
        out.append((w, m.start(), m.end()))
    return out


def full_forms(comp_name):
    """The comp's full name, plus the acronym form of a name with a part of three or more words
    before ':' or ' - ' ("Five Nights at Freddy's: Into the Pit" -> "fnaf into the pit"; a lone
    "s" word is dropped). Each form counts as naming the full name."""
    out = {norm_title(comp_name)}
    parts = re.split(r':| - ', comp_name or '', maxsplit=1)
    if len(parts) == 2:
        w = [x for x in norm_title(parts[0]).split() if x != 's']
        rest = norm_title(parts[1])
        if len(w) >= 3 and rest:
            out.add(''.join(x[0] for x in w) + ' ' + rest)
    return out


def find_spans(title, phrases):
    """Character spans where the title's words equal one of the phrases (normalised words)."""
    toks = tokens(title)
    words = [t for t, _, _ in toks]
    spans = []
    for v in phrases:
        vw = v.split()
        if not vw:
            continue
        for i in range(len(words) - len(vw) + 1):
            if words[i:i + len(vw)] == vw:
                spans.append((toks[i][1], toks[i + len(vw) - 1][2], v))
    return spans


def maximal(spans):
    out = []
    for a, b, v in sorted(set(spans)):
        if not any((c <= a and b <= d) and (c, d) != (a, b) for c, d, _ in spans):
            out.append((a, b, v))
    return out


def seg_words(s):
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)?", s.lower())


def only_vocab(s):
    return all(w in VOCAB or w.isdigit() or re.fullmatch(r'\d+(?:p|fps|k)?', w) for w in seg_words(s))


def c1_reason(title, comp_name, variants, siblings, generic=False, rules='GSNCPQI'):
    title = title or ''
    fulls = full_forms(comp_name)
    if 'G' in rules:
        m = NONPLAY.search(title)
        if m and not GAMEPLAY.search(title):
            return 'G non-gameplay marker "%s"' % m.group(0)
    names = maximal(find_spans(title, list(variants) + sorted(fulls)))
    if not names:
        return None
    full_spans = [(a, b) for a, b, v in names if v in fulls]
    if 'S' in rules and full_spans:
        sib = []
        for s in siblings:
            ns = norm_title(s)
            sib += [(a, b, s) for a, b, _ in find_spans(title, [ns])]
        if sib and all(any(c <= a and b <= d and (c, d) != (a, b) for c, d, _ in sib) for a, b in full_spans):
            inner = [s for c, d, s in sib if any(c <= a and b <= d for a, b in full_spans)]
            return 'S names the sibling Steam app "%s"' % inner[0]
    elif 'S' in rules:
        for s in siblings:
            ns = norm_title(s)
            for c, d, _ in find_spans(title, [ns]):
                if all(c <= a and b <= d for a, b, _ in names):
                    return 'S names the sibling Steam app "%s"' % s
    own_tokens = set(re.findall(r'[a-z0-9]+', (comp_name or '').lower()))
    iso_needed = generic or not full_spans
    iso_ok = False
    for a, b, v in names:
        before, after = title[:a], title[b:]
        if 'C' in rules and (COMPARE_BEFORE.search(before) or COMPARE_AFTER.match(after)):
            return 'C comparison or crossover title'
        bseg = SEGSEP.split(before)[-1]
        aseg = SEGSEP.split(after)[0]
        if 'P' in rules:
            seg = re.split(r'[|¦–—~()\[\]{}!?•/#【】]| - ', before)[-1]
            m = re.search(r'([^:]*\w[^:]*):\s*$', seg)
            last = seg_words(m.group(1))[-1:] if m else []
            if last and not only_vocab(last[0]):
                return 'P the comp name is the subtitle of another name ("%s")' % seg.strip()
        if 'Q' in rules and v not in fulls and re.match(r'\s*:\s*\w', after):
            return 'Q only part of the comp name, followed by another subtitle'
        if 'N' in rules:
            sep = SEP.match(after)
            rest = after[sep.end():] if sep else after
            m = SEQ.match(rest)
            if m and m.group(0).lower() not in own_tokens and {'ii': '2', 'iii': '3'}.get(m.group(0).lower(), m.group(0).lower()) not in own_tokens:
                return 'N sequel marker "%s" right after the name' % m.group(0)
        if before.endswith('#'):
            continue
        if only_vocab(bseg) and only_vocab(aseg):
            iso_ok = True
    if 'I' in rules and iso_needed and not iso_ok:
        return 'I the name does not stand alone (%s)' % ('generic name' if generic else 'only part of the name')
    return None


def sibling_names(comp_appid, variants, items):
    """Steam app names (items: app_id -> (name, type, parent)) that contain one of the comp's variants as
    whole words, other than the comp itself and its own demo, DLC and soundtracks (parent = comp).
    Items with no type (bundles) are left out."""
    out = set()
    for a, (name, typ, parent) in items.items():
        if a == comp_appid or typ is None or (typ != 0 and parent == comp_appid):
            continue
        nn = ' ' + norm_title(name) + ' '
        if any((' ' + v + ' ') in nn for v in variants):
            out.add(name)
    return sorted(out)


def is_generic(comp_appid, comp_name, search_rows):
    """search_rows: [(app_id, name, sibling flag)] from the comp's Steam search page. Generic: the
    comp's name is one word and at least 10 other apps on the page (siblings) contain it."""
    full = norm_title(comp_name)
    if len(full.split()) != 1:
        return False
    n = sum(1 for a, name, sib in search_rows
            if sib == 'yes' and (' ' + full + ' ') in (' ' + norm_title(name) + ' '))
    return n >= 10
