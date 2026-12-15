"""The test world: Steam and YouTube responses in the shapes the real APIs return, for invented games and
invented channels. Nothing here was fetched from YouTube, and no real creator, channel or video appears.
Tag ids and names are Steam's own tag vocabulary; the games, app ids, channels and video ids are made up.

DUMMY_KEY is the only key the stand-in accepts; a test that sends anything else gets HTTP 400.
"""
import datetime

DUMMY_KEY = 'dummy-test-key'

TAGS = {
    1667: 'Horror', 1721: 'Psychological Horror', 3978: 'Survival Horror', 492: 'Indie', 4182: 'Singleplayer',
    4166: 'Atmospheric', 3839: 'First-Person', 1664: 'Puzzle', 3834: 'Exploration', 1774: 'Shooter', 1663: 'FPS',
    19: 'Action', 21: 'Adventure', 1742: 'Story Rich', 5900: 'Walking Simulator', 5716: 'Mystery', 4342: 'Dark',
    1695: 'Open World', 7208: 'Female Protagonist', 4004: 'Retro',
}


def ts(date):
    return int(datetime.datetime.strptime(date, '%Y-%m-%d').replace(tzinfo=datetime.timezone.utc).timestamp())


def item(appid, name, tags, reviews=100, typ=0, parent=None, demos=(), release='2025-01-01', coming_soon=False,
         developers=('Some Studio',), publishers=(), franchise=None):
    """One IStoreBrowseService/GetItems store_item. tags: tag ids in Steam's order, highest weight first."""
    it = {'item_type': 0, 'id': appid, 'success': 1, 'visible': True, 'name': name, 'appid': appid, 'type': typ,
          'store_url_path': 'app/%d/' % appid,
          'tagids': list(tags), 'tags': [{'tagid': t, 'weight': 1000 - 40 * i} for i, t in enumerate(tags)],
          'reviews': {'summary_filtered': {'review_count': reviews, 'percent_positive': 90, 'review_score': 8,
                                           'review_score_label': 'Very Positive'}},
          'basic_info': {'short_description': 'An invented game for tests.',
                         'developers': [{'name': d} for d in developers], 'publishers': [{'name': p} for p in publishers]},
          'release': {}}
    if franchise:
        it['basic_info']['first_franchise_clan_account_id'] = franchise
    rel = {}
    if parent:
        rel['parent_appid'] = parent
    if demos:
        rel['demo_appid'] = list(demos)
        rel['demos'] = [{'appid': d, 'show_above_purchase': False} for d in demos]
    if rel:
        it['related_items'] = rel
    if coming_soon:
        it['release'] = {'is_coming_soon': True}
    elif release:
        it['release'] = {'steam_release_date': ts(release)}
    return it


HORROR_PUZZLE = [1721, 1667, 1664, 3839, 4166, 492, 5716, 5900, 4182, 1742]
ITEMS = {a['id']: a for a in [
    # The target and its demo.
    item(9100001, 'Lantern Hollow', HORROR_PUZZLE, reviews=120, demos=[9100002], release='2026-10-01', developers=('Dimlight Games',)),
    item(9100002, 'Lantern Hollow Demo', HORROR_PUZZLE, reviews=40, typ=1, parent=9100001, release='2026-06-01', developers=('Dimlight Games',)),
    # Comps.
    item(9200001, 'Cellar Door', [1721, 1664, 1667, 3839, 5716, 4166, 492, 4182, 5900, 4342], reviews=900, developers=('Basement Works',)),
    item(9200002, 'The Quiet Ward', [3978, 1667, 1721, 1664, 3839, 4166, 492, 4182, 5716, 1742], reviews=3000, developers=('Ward Nine',)),
    item(9200003, 'Fogbound', [1721, 1667, 1664, 5900, 4166, 3839, 5716, 492, 4182, 1742], reviews=450, franchise=777, developers=('Fog Co',)),
    item(9200004, 'Fogbound 2', [1721, 1667, 1664, 5900, 4166, 3839, 5716, 492, 4182, 1742], reviews=600, franchise=777, developers=('Fog Co',)),
    item(9200005, 'Fogbound: Origins', [1721, 1667, 1664, 5900, 4166, 3839, 5716, 492, 4182, 1742], reviews=500, franchise=777, developers=('Fog Co',)),
    item(9200006, 'Night Shift Clerk', [1721, 1664, 1667, 5900, 4166, 492, 3839, 4182, 5716, 4342], reviews=75, developers=('Late Hours',)),
    item(9200007, 'Tiny Terrors', [1721, 1664, 1667, 492, 4182], reviews=30, developers=('Small Fry',)),
    item(9200008, 'Gunline Arena', [1774, 1663, 19, 1664, 3839, 4182, 1695, 492, 21, 1742, 1721, 1667], reviews=5000, developers=('Bang Bros',)),
    item(9200009, 'Hollow Signal', [1721, 1667, 1664, 3839, 5716], reviews=0, coming_soon=True, developers=('Signal House',)),
    item(9200010, 'Static Rooms', [1667, 1721, 1664, 5716, 4166, 3839, 492, 4182, 5900, 1742], reviews=2000, demos=[9200012], developers=('Static Team',)),
    item(9200011, 'Paper Lanterns', [1664, 492, 4182, 21, 1742, 4166, 7208, 3834, 4004, 5716, 1721], reviews=800, developers=('Fold Games',)),
    item(9200012, 'Static Rooms Demo', [1667, 1721, 1664], reviews=300, typ=1, parent=9200010, developers=('Static Team',)),
    # Siblings of the target's name (for the C1 identity check) and its own soundtrack.
    item(9300001, 'Lantern Hollow Tales', [1664, 492, 21], reviews=60, developers=('Another Studio',)),
    item(9300002, 'Lantern Hollow Soundtrack', [], reviews=0, typ=11, parent=9100001, developers=('Dimlight Games',)),
]}

REVIEWS = {
    9200001: [
        {'recommendationid': '1', 'author': {'steamid': '76500000000000001', 'num_reviews': 3}, 'language': 'english',
         'review': 'The cellar puzzles are clever and the sound design kept me on edge.', 'timestamp_created': ts('2026-03-01'),
         'voted_up': True, 'votes_up': 12},
        {'recommendationid': '2', 'author': {'steamid': '76500000000000002', 'num_reviews': 9}, 'language': 'english',
         'review': 'Too short for the price. Contact me at someone@example.com for a trade.', 'timestamp_created': ts('2026-04-02'),
         'voted_up': False, 'votes_up': 3},
    ],
}


def video(vid, title, channel_id, channel_title, published, description=''):
    """One videos.list item (part=snippet), description included as the API sends it."""
    return {'kind': 'youtube#video', 'etag': 'etag-' + vid, 'id': vid, 'snippet': {
        'publishedAt': published, 'channelId': channel_id, 'title': title, 'description': description,
        'thumbnails': {'default': {'url': 'https://i.ytimg.test/%s/default.jpg' % vid}}, 'channelTitle': channel_title,
        'tags': ['horror'], 'categoryId': '20', 'liveBroadcastContent': 'none',
        'localized': {'title': title, 'description': description}}}


def channel(cid, title, handle, subs, total_views, video_count, description=''):
    """One channels.list item (part=snippet,statistics)."""
    return {
        'kind': 'youtube#channel',
        'id': cid,
        'snippet': {'title': title, 'customUrl': handle, 'description': description},
        'statistics': {'subscriberCount': str(subs), 'viewCount': str(total_views), 'videoCount': str(video_count)},
    }


C = {k: 'UCtest' + k for k in ('aaaa', 'bbbb', 'cccc', 'dddd', 'eeee', 'ffff', 'gggg')}
CHANNELS = {
    C['aaaa']: channel(C['aaaa'], 'Night Owl Plays', '@NightOwlPlays', 42000, 1200000, 100, 'Business: nightowl@example.com'),
    C['bbbb']: channel(C['bbbb'], 'Grim Gamer', '@GrimGamer', 15000, 450000, 50, 'Links: https://linktr.ee/grimgamer'),
    C['eeee']: channel(C['eeee'], 'Mixed Bag', '@MixedBag', 8500, 120000, 40, 'Press: https://mixedbag.example/press'),
}
VIDEOS = {v['id']: v for v in [
    # Searches for "Lantern Hollow" (the tracker).
    video('vidLH00001', 'Scariest game this year?!', C['aaaa'], 'Night Owl Plays', '2026-10-05T18:00:00Z',
          'Wishlist it: https://store.steampowered.com/app/9100001/Lantern_Hollow/ Business: nightowl@example.com'),
    video('vidLH00002', 'Lantern Hollow Gameplay Walkthrough Part 1', C['bbbb'], 'Grim Gamer', '2026-10-03T12:00:00Z',
          'Part 1 of my playthrough. Contact: grim.gamer@example.com'),
    video('vidLH00003', 'Lantern Hollow Tales - Full Game', C['cccc'], 'Cozy Corner', '2026-09-01T12:00:00Z', 'A cozy puzzle game.'),
    video('vidLH00004', 'Lantern Hollow demo first look', C['dddd'], 'Early Access Eric', '2026-05-20T12:00:00Z',
          'Playtest build https://store.steampowered.com/app/9100002/'),
    video('vidLH00005', 'Lantern Hollow gameplay', C['eeee'], 'Mixed Bag', '2026-10-02T12:00:00Z',
          'Sponsored by https://store.steampowered.com/app/1234567/'),
    video('vidLH00006', 'Lantern Hollow OST - Main Theme', C['ffff'], 'Lantern Hollow - Topic', '2026-10-01T00:00:00Z', ''),
    video('vidLH00007', 'Lantern Hollow launch gameplay', C['gggg'], 'Dimlight Games', '2026-10-01T09:00:00Z', 'Out now.'),
    video('vidLH00009', 'Top 5 games like Lantern Hollow', C['bbbb'], 'Grim Gamer', '2026-10-04T12:00:00Z', ''),
    video('vidLH00010', 'Lantern Hollow - all endings', C['aaaa'], 'Night Owl Plays', '2026-10-06T12:00:00Z', ''),
    # Searches for the comps (the leads).
    video('vidCD00001', 'Cellar Door full playthrough', C['aaaa'], 'Night Owl Plays', '2026-04-10T12:00:00Z', 'mail: nightowl@example.com'),
    video('vidCD00002', 'Cellar Door gameplay', C['cccc'], 'Basement Works', '2026-04-01T12:00:00Z', 'Official channel.'),
    video('vidCD00003', 'Cellar Door vs Lantern Hollow', C['dddd'], 'Early Access Eric', '2026-10-09T12:00:00Z', ''),
    video('vidQW00001', 'The Quiet Ward - Part 1', C['aaaa'], 'Night Owl Plays', '2026-07-01T12:00:00Z', ''),
    video('vidQW00002', 'The Quiet Ward review', C['bbbb'], 'Grim Gamer', '2026-06-15T12:00:00Z',
          'https://store.steampowered.com/app/9200002/The_Quiet_Ward/'),
    video('vidSR00001', 'Static Rooms gameplay no commentary', C['eeee'], 'Mixed Bag', '2026-02-01T12:00:00Z', ''),
    # Hostile: email addresses in the title and the channel name. In no search list; tests fetch it directly.
    video('vidHOST0001', 'Lantern Hollow gameplay | business: evil.biz@example.com', C['ffff'], 'contact@example.org',
          '2026-10-07T12:00:00Z', 'more: third@example.net'),
]}

# search.list answers, by the q parameter: a list of pages, each a list of video ids. vidLH00008 is
# returned by search but not by videos.list (deleted or private).
SEARCH = {
    '"Lantern Hollow"': [['vidLH00001', 'vidLH00002', 'vidLH00003', 'vidLH00004', 'vidLH00005', 'vidLH00006', 'vidLH00007',
                          'vidLH00008', 'vidLH00009'], ['vidLH00010']],
    '"Cellar Door"': [['vidCD00001', 'vidCD00002', 'vidCD00003']],
    '"The Quiet Ward"': [['vidQW00001', 'vidQW00002']],
    '"Static Rooms"': [['vidSR00001']],
}
PAGE_TOKEN = 'SECRET-PAGE-TOKEN-'
