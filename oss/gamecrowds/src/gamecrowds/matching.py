"""Which videos are coverage of a game, by Steam app id first and by name second.

Rules, in order, for one video and one game (games.context):
1. A video the API did not return, a " - Topic" music channel, or a trailer or soundtrack title is skipped.
2. Steam link: the description links the game's own Steam app (or its demo). This is the app-id match.
   The description is read in memory by youtube.videos() and never stored; only the linked ids are used.
3. Another game: the description links other Steam apps and none of the game's own. When the title names
   the game, the video is kept as "filtered" with that reason, so you can see it and overrule it.
4. Title match: the title names the game (its name variants) and the C1 identity filter passes, with the
   game's Steam siblings from SearchSuggestions ("Shock" in a title about System Shock is a sibling).
   A title that names a longer game of the same run is filtered too.
Flags on a kept video (it stays a candidate; you decide):
- dated before the game or any of its demos was on Steam (a playtest or press build can be earlier);
- the channel name equals the game's developer or publisher (C6, rule E).
Every kept video waits for your decision. Nothing is shown as verified.
"""
import re

from . import c1, devchan
from .names import names_game, names_longer_title

RULE_CODE = re.compile(r'^[A-Z] ')


def plain(reason):
    """A benchmark rule reason without its one-letter rule code, for people to read."""
    return RULE_CODE.sub('', reason or '', count=1)


SKIP_TITLE = re.compile(r'\b(?:trailer|soundtrack|ost|songs?)\b', re.I)


def match(rec, linked, game):
    """Returns None (not about the game, skip) or (status, rule, detail, flag); status is 'candidate' or
    'filtered'."""
    if rec.get('status') != 'ok':
        return None
    title = rec.get('title') or ''
    if (rec.get('channel_title') or '').endswith(' - Topic') or SKIP_TITLE.search(title):
        return None
    own = set(game['ids'])
    named = names_game(title, game['variants'])
    flag = None
    if game.get('earliest') and (rec.get('published_at') or '') and rec['published_at'] < game['earliest']:
        flag = 'dated before the game or its demo was on Steam (%s). Keep it only if it shows a playtest or press build' % game['earliest'][:10]
    dp = devchan.flag(rec.get('channel_title'), '', [], [(d, game['name']) for d in game.get('devpub') or []])
    if dp:
        flag = (flag + ' | ' if flag else '') + 'channel looks like the developer or publisher: %s' % plain(dp)
    if linked & own:
        a = sorted(linked & own, key=int)[0]
        return 'candidate', 'steam link', 'description links Steam app %s' % a, flag
    if linked and named:
        return 'filtered', 'another game', 'description links Steam app %s, not this game' % ', '.join(sorted(linked, key=int)[:3]), flag
    if not named:
        return None
    longer = names_longer_title(title, game['name'], game.get('other_names') or [])
    if longer:
        return 'filtered', 'longer name', 'title names "%s"' % longer, flag
    reason = c1.c1_reason(title, game['name'], game['variants'], game['siblings'], game['generic'])
    if reason:
        return 'filtered', 'C1', plain(reason), flag
    return 'candidate', 'title names the game', 'title names "%s", with no Steam link in the description' % game['name'], flag
