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
from .names import names_game, names_longer_title, norm_title, query_name

RULE_CODE = re.compile(r'^[A-Z] ')


def plain(reason):
    """A benchmark rule reason without its one-letter rule code, for people to read."""
    return RULE_CODE.sub('', reason or '', count=1)


SKIP_TITLE = re.compile(r'\b(?:soundtrack|ost|songs?|music\s+video|lyric\s+video|full\s+album)\b|\bthe\s+movie\s*\(epk\)|\(epk\)', re.I)
OFFICIAL_PROMO_TITLE = re.compile(
    r'\bofficial\s+(?:[\w\'-]+\s+){0,3}trailer\b'
    r'|\b(?:launch|release(?:\s+date)?|pre-?order|announce(?:ment)?|reveal|gameplay|teaser|story|accolades?|cinematic|early\s+access|demo)\s+trailer\b'
    r'|\btrailer\b'
    r'|\bdownload\s+the\s+.{1,60}?\s+demo\s+on\s+steam\b',
    re.I,
)
CREATOR_TAKE_TITLE = re.compile(
    r'\b(?:react(?:s|ion|ions|ing|ed)?|breakdown|analysis|analy[sz]ing|reviews?|reviewed|impressions?|thoughts|first\s+look|explained|played|ranking|every)\b',
    re.I,
)
TECH_SUPPORT_TITLE = re.compile(
    r"\b(?:fatal\s+error|fps\s+boost|ue\d?\s+.{1,60}?\bfatal\b|"
    r"(?:how\s+to\s+)?fix\s+(?:a\s+|the\s+|your\s+)?(?:.{0,80}?\b)?"
    r"(?:crash(?:es|ing)?|fatal\s+error|error|freeze|freezing|lag|stutter(?:ing)?|black\s+screen|not\s+launching|won'?t\s+(?:launch|start|open)|fps\s+drop)|"
    r"(?:crash(?:es|ing)?|fatal\s+error|error|freeze|freezing|lag|stutter(?:ing)?|black\s+screen)\s+fix)\b",
    re.I,
)
GAMING_COVERAGE_CONTEXT = re.compile(
    r'\b(?:review|demo|gameplay|playthrough|impressions|walkthrough|preview|guide|next\s+fest|hands[\s-]on|first\s+look)\b',
    re.I,
)
COLLIDING_GAME_TOPICS = (
    'fishing planet', 'wardogs', 'wuchang', 'world of warcraft', 'warcraft', 'fortnite', 'minecraft', 'roblox',
    'call of duty', 'warzone', 'gta', 'tarkov', 'dayz', 'destiny 2',
)
PLACE_NOUN_AFTER_TITLE = (
    r'lake|state(?!\s+of\s+the\b)|patriot|river|city|island|bay|valley|county|ranch|canyon|creek|pond|ridge|choir|outpost|lodge'
)
NON_OWNER_POSSESSIVES = frozenset({
    'let', 'it', 'that', 'here', 'there', 'what', 'who', 'he', 'she', 'today', 'tonight', 'yesterday', 'tomorrow',
    'week', 'weekend', 'month', 'year', 'day', 'night', 'everyone', 'beginner', 'beginners', 'newbie', 'noob', 'dev',
    'steam', 'indie',
})


def is_official_promo_video_title(title):
    """True for official/promo trailers unless framed as a creator reaction, breakdown, review or impressions."""
    text = title or ''
    return bool(OFFICIAL_PROMO_TITLE.search(text)) and not bool(CREATOR_TAKE_TITLE.search(text))


def is_ambiguous_game_title(title):
    """True for single-word titles or short <=12-char titles without punctuation separators."""
    clean = query_name(title or '')
    norm = norm_title(clean)
    if not norm:
        return False
    return (' ' not in norm) or (len(clean) <= 12 and not re.search(r'[:|\u2013\u2014-]', clean))


def _mentions_colliding_topic(norm_video, norm_game):
    padded = ' ' + norm_video + ' '
    for topic in COLLIDING_GAME_TOPICS:
        if topic not in norm_game and norm_game not in topic and (' ' + topic + ' ') in padded:
            return topic
    return None


def _mismatched_title_reason(game_title, video_title, identity_confirmed, studio_names):
    norm_game = norm_title(game_title)
    norm_video = norm_title(video_title)
    if not norm_game or not norm_video:
        return None
    game_pat = re.escape(norm_game)
    if re.search(r'(?:^| )(?:' + game_pat + r' (?:aka|a k a) \S|(?:aka|a k a|ue\d?|unreal engine) ' + game_pat + r'(?: |$))', norm_video):
        return 'wrong subject', 'title names a different engine or alias around "%s"' % game_title
    if identity_confirmed or not is_ambiguous_game_title(game_title):
        return None
    topic = _mentions_colliding_topic(norm_video, norm_game)
    if topic:
        return 'colliding topic', 'title names an unrelated franchise ("%s")' % topic
    if re.search(r'(?:^| )' + game_pat + r' (?:' + PLACE_NOUN_AFTER_TITLE + r')(?: |$)', norm_video):
        return 'wrong subject', 'title uses "%s" in a non-game phrase' % game_title
    owner = re.search(r'([^\W_]+)[\'\u2019]s\s+' + re.escape(query_name(game_title)) + r'\b', video_title, re.I)
    if owner and owner.group(1).lower() not in NON_OWNER_POSSESSIVES and not GAMING_COVERAGE_CONTEXT.search(video_title):
        owner_norm = norm_title(owner.group(1))
        if not any(owner_norm in norm_title(studio).split() for studio in studio_names):
            return 'wrong subject', 'title names a non-studio possessive before "%s"' % game_title
    return None


def match(rec, linked, game):
    """Returns None (not about the game, skip) or (status, rule, detail, flag); status is 'candidate' or
    'filtered'."""
    if rec.get('status') != 'ok':
        return None
    title = rec.get('title') or ''
    if (rec.get('channel_title') or '').endswith(' - Topic') or SKIP_TITLE.search(title) or is_official_promo_video_title(title):
        return None
    own = set(game['ids'])
    named = names_game(title, game['variants'])
    flag = None
    if game.get('earliest') and (rec.get('published_at') or '') and rec['published_at'] < game['earliest']:
        flag = 'dated before the game or its demo was on Steam (%s). Keep it only if it shows a playtest or press build' % game['earliest'][:10]
    if devchan.is_platform_channel(rec.get('channel_title'), rec.get('handle') or ''):
        return 'filtered', 'platform channel', 'channel "%s" is an official platform or store channel' % (rec.get('channel_title') or ''), flag
    dp = devchan.flag(rec.get('channel_title'), rec.get('handle') or '', [], [(d, game['name']) for d in game.get('devpub') or []])
    if dp:
        flag = (flag + ' | ' if flag else '') + 'channel looks like the developer or publisher: %s' % plain(dp)
    if TECH_SUPPORT_TITLE.search(title):
        return 'filtered', 'tech support', 'title looks like a tech-support or crash-fix guide', flag
    has_own_link = bool(linked & own)
    if has_own_link:
        mismatch = _mismatched_title_reason(game['name'], title, True, game.get('devpub') or [])
        if mismatch:
            return 'filtered', mismatch[0], mismatch[1], flag
        a = sorted(linked & own, key=int)[0]
        return 'candidate', 'steam link', 'description links Steam app %s' % a, flag
    if linked and named:
        return 'filtered', 'another game', 'description links Steam app %s, not this game' % ', '.join(sorted(linked, key=int)[:3]), flag
    if not named:
        return None
    mismatch = _mismatched_title_reason(game['name'], title, False, game.get('devpub') or [])
    if mismatch:
        return 'filtered', mismatch[0], mismatch[1], flag
    longer = names_longer_title(title, game['name'], game.get('other_names') or [])
    if longer:
        return 'filtered', 'longer name', 'title names "%s"' % longer, flag
    reason = c1.c1_reason(title, game['name'], game['variants'], game['siblings'], game['generic'])
    if reason and reason.lower() == 'g non-gameplay marker "trailer reaction"' and CREATOR_TAKE_TITLE.search(title):
        reason = c1.c1_reason(title, game['name'], game['variants'], game['siblings'], game['generic'], rules='SNCPQI')
    if reason:
        return 'filtered', 'C1', plain(reason), flag
    return 'candidate', 'title names the game', 'title names "%s", with no Steam link in the description' % game['name'], flag
