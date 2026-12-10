"""C6, developer and publisher channels. Ported unchanged from GameCrowds' frozen benchmark version 6 (devchan.py, sha256 88e7cc9d...). One rule for every channel, from index data only.

flag(channel_title, handle, games, all_devpub=()) returns a reason or None. games: [(game name, [developer and
publisher names], mapped uploads of that game on the channel)], and the channel's mapped-upload total is
their sum. all_devpub: (developer or publisher name, game name) for every catalog game.
Names are compared squashed: lower case, letters and digits only, with the words studio(s), games, game,
entertainment, interactive, official, inc, llc, ltd and team removed from developer and publisher names.
  E  a developer or publisher name of any catalog game equals the squashed channel title or handle
     (squashed as written, or with the suffix words removed from both);
  D  a developer or publisher name of a game the channel covers equals the squashed channel title or
     handle; or it (5 or more characters) is contained in it, or contains it (5 or more characters),
     and that developer's or publisher's games make up at least a third of the channel's mapped uploads;
  O  the squashed channel title or handle contains the squashed name of a game (5 or more characters)
     that makes up at least half of the channel's mapped uploads (an official game channel).
"""
import re

SUFFIX = re.compile(r'\b(?:studios?|games?|entertainment|interactive|official|inc|llc|ltd|team|co)\b', re.I)


def squash(s, strip_suffix=False):
    s = (s or '').lower()
    if strip_suffix:
        s = SUFFIX.sub(' ', s)
    return re.sub(r'[^\w]|_', '', s)


def flag(channel_title, handle, games, all_devpub=()):
    names = {x for x in (squash(channel_title), squash((handle or '').lstrip('@'))) if x}
    names_s = names | {x for x in (squash(channel_title, True), squash((handle or '').lstrip('@'), True)) if x}
    for dp, gname in sorted(all_devpub):
        for form in sorted({squash(dp), squash(dp, True)} - {''}):
            if form in names_s and len(form) >= 4:
                return 'E channel name equals the developer or publisher "%s" (of %s)' % (dp, gname)
    total = sum(n for _, _, n in games) or 1
    share = {}
    for gname, devpub, n in games:
        for dp in set(devpub):
            share[dp] = share.get(dp, 0) + n
    for gname, devpub, n in games:
        for dp in sorted(set(devpub)):
            for form in sorted({squash(dp), squash(dp, True)}):
                if not form:
                    continue
                for cn in sorted(names):
                    if form == cn or (share[dp] * 3 >= total and ((len(form) >= 5 and form in cn) or (len(cn) >= 5 and cn in form))):
                        return 'D channel name matches the developer or publisher "%s" of %s' % (dp, gname)
    for gname, devpub, n in games:
        g = squash(gname)
        if len(g) >= 5 and n * 2 >= total and any(g in cn for cn in names):
            return 'O channel name contains the game name "%s" (%d of %d mapped uploads)' % (gname, n, total)
    return None
