"""Name rules shared by the comp finder and the video matcher.

Ported unchanged from GameCrowds' frozen benchmark version 6 (comps_common.py, sha256 aa863f1a...):
the generic-tag list, title normalising, name variants and the query-name rule. Only the parts the
open tool uses are kept; the file loaders of the research runs are left out.
"""
import re

# Generic-tag penalty list G: tags that describe presentation, production or audience size rather
# than what the game is. They keep 20% of their weight in the comp score.
GENERIC = {
    'Indie', 'Singleplayer', 'Atmospheric', 'Great Soundtrack', 'Story Rich',
    'Adventure', 'Action', 'Casual', 'Early Access', 'Free to Play', 'Controller',
    'Colorful', 'Beautiful', 'Cinematic', 'Realistic', 'Stylized', '2D', '3D',
    'Dark', 'Multiplayer', 'Funny', 'Family Friendly', 'Exploration',
    'First-Person', 'Third Person', 'Simulation', 'Strategy', 'RPG',
    'Co-op', 'Open World', 'Full controller support',
}


def norm_title(s):
    t = re.sub(r'[^a-z0-9]+', ' ', (s or '').lower()).strip()
    # Roman numerals II and III read as 2 and 3, so "Hades II" and "Hades 2" compare equal.
    t = re.sub(r'(^| )iii( |$)', r'\g<1>3\g<2>', t)
    t = re.sub(r'(^| )ii( |$)', r'\g<1>2\g<2>', t)
    return t


def name_variants(name, other_names=()):
    """Ways a video title may name a game. The full name always counts. If the name has a ':' or
    ' - ', the part before and the part after also count when they have at least 2 words and are not
    contained in the name of another game in the same run."""
    full = norm_title(name)
    out = {full}
    others = [norm_title(o) for o in other_names if norm_title(o) != full]
    parts = re.split(r':| - ', name or '', maxsplit=1)
    if len(parts) == 2:
        for p in parts:
            v = norm_title(p)
            if len(v.split()) >= 2 and not any((' ' + v + ' ') in (' ' + o + ' ') for o in others):
                out.add(v)
    return sorted(out)


def names_game(title, variants):
    t = ' ' + norm_title(title) + ' '
    return any((' ' + v + ' ') in t for v in variants)


def names_longer_title(title, name, other_names):
    """The other game in the run whose name contains this game's name and which the title names
    ("Hades II" when the game is "Hades"), or None."""
    full = norm_title(name)
    t = ' ' + norm_title(title) + ' '
    for o in other_names:
        on = norm_title(o)
        if on != full and (' ' + full + ' ') in (' ' + on + ' ') and (' ' + on + ' ') in t:
            return o
    return None


def query_name(name):
    """The name rule for searches: the Steam name with the signs TM, (R), (C) and the replacement
    character U+FFFD removed, and runs of spaces collapsed."""
    t = name or ''
    for ch in ('™', '®', '©', '�'):
        t = t.replace(ch, '')
    return re.sub(r'\s+', ' ', t).strip()
