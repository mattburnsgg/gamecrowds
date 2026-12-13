"""Offline tests for the five new keyless and optional-paid endpoints added in Track 75:
steam_news, steam_top_played, bluesky_posts, youtube_channel_feed and dataforseo_signals.

No live network calls: Steam calls mock steam._get directly; Bluesky and YouTube RSS calls
mock module _urlopen helpers, and DataForSEO calls mock _post_tier1. The socket guard in
helpers.py enforces the no-live-network rule for any path that escapes the mocks.
"""
import json
import os
import unittest
import urllib.error
from unittest import mock

import helpers  # noqa: F401  (adds src/ and fixtures/ to sys.path; installs socket guard)
from gamecrowds import bluesky, dataforseo, mcp_server, steam, youtube_rss


def _rpc(i, method, params=None):
    m = {'jsonrpc': '2.0', 'id': i, 'method': method}
    if params is not None:
        m['params'] = params
    return m


def _mock_urlopen(raw_bytes):
    """Return a context-manager mock whose .read() yields raw_bytes."""
    resp = mock.MagicMock()
    resp.read.return_value = raw_bytes
    resp.__enter__ = mock.Mock(return_value=resp)
    resp.__exit__ = mock.Mock(return_value=False)
    return resp


# A channel ID that satisfies ^UC[A-Za-z0-9_-]{20,30}$
_CHANNEL_ID = 'UC' + 'a' * 22


def _atom_xml(channel_name='Test Channel', videos=None):
    """Minimal valid Atom XML for a YouTube channel feed."""
    if videos is None:
        videos = [{'video_id': 'vid001', 'title': 'First Video', 'published': '2026-11-01T10:00:00Z'}]
    entries = ''
    for v in videos:
        entries += (
            '<entry>'
            '<yt:videoId>%s</yt:videoId>'
            '<title>%s</title>'
            '<published>%s</published>'
            '<updated>2026-11-02T00:00:00Z</updated>'
            '<link rel="alternate" href="https://www.youtube.com/watch?v=%s"/>'
            '</entry>'
        ) % (v['video_id'], v['title'], v['published'], v['video_id'])
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom"'
        ' xmlns:yt="http://www.youtube.com/xml/schemas/2015">'
        '<title>%s</title>%s</feed>' % (channel_name, entries)
    ).encode('utf-8')


class SteamNewsTest(unittest.TestCase):

    def _news_resp(self, items):
        return {'appnews': {'newsitems': items}}

    def _item(self, contents='Patch text.', url='https://store.steampowered.com/news/app/100'):
        return {'gid': '1', 'title': 'Patch Notes', 'url': url,
                'author': 'Dev', 'feedlabel': 'Steam', 'date': 1700000000, 'contents': contents}

    def test_html_stripped_from_contents(self):
        with mock.patch.object(steam, '_get', return_value=self._news_resp([self._item('<b>Bold</b> text')])):
            result = steam.app_news('9100001')
        self.assertNotIn('<b>', result['items'][0]['contents'])
        self.assertIn('Bold', result['items'][0]['contents'])

    def test_email_scrubbed_from_contents(self):
        with mock.patch.object(steam, '_get', return_value=self._news_resp([self._item('Contact dev@example.com')])):
            result = steam.app_news('9100001')
        self.assertNotIn('dev@example.com', result['items'][0]['contents'])
        self.assertIn('[email removed]', result['items'][0]['contents'])

    def test_invalid_url_filtered_out(self):
        items = [self._item(url='javascript:alert(1)'), self._item(url='https://example.com/news')]
        with mock.patch.object(steam, '_get', return_value=self._news_resp(items)):
            result = steam.app_news('9100001')
        urls = [item['url'] for item in result['items']]
        self.assertNotIn('javascript:alert(1)', urls)
        self.assertIn('https://example.com/news', urls)

    def test_count_clamped_to_25(self):
        """The count sent to the Steam API is clamped to 25 regardless of the requested value."""
        captured = {}
        def fake_get(path, params):
            captured['count'] = params.get('count')
            return {'appnews': {'newsitems': []}}
        with mock.patch.object(steam, '_get', side_effect=fake_get):
            steam.app_news('9100001', count=100)
        self.assertLessEqual(captured['count'], 25)

    def test_empty_response_returns_empty_list(self):
        with mock.patch.object(steam, '_get', return_value={}):
            result = steam.app_news('9100001')
        self.assertEqual(result['appid'], '9100001')
        self.assertEqual(result['items'], [])

    def test_date_formatted_as_iso_date(self):
        with mock.patch.object(steam, '_get', return_value=self._news_resp([self._item()])):
            result = steam.app_news('9100001')
        # 1700000000 epoch should produce a YYYY-MM-DD string
        self.assertRegex(result['items'][0]['date'], r'^\d{4}-\d{2}-\d{2}$')


class SteamMostPlayedTest(unittest.TestCase):

    def _run(self, ranks, items_by_appid, limit=10):
        def fake_get(path, params):
            if 'GetMostPlayedGames' in path:
                return {'response': {'ranks': ranks}}
            # GetItems: return items for the requested appids
            return {'response': {'store_items': [
                items_by_appid.get(str(r['appid'])) or {'id': r['appid']}
                for r in ranks
            ]}}
        with mock.patch.object(steam, '_get', side_effect=fake_get):
            return steam.most_played(limit=limit)

    def _item(self, appid, name='A Game', item_type=0):
        return {'id': appid, 'name': name, 'type': item_type, 'tagids': []}

    def test_returns_top_games(self):
        result = self._run(
            [{'appid': 100, 'rank': 1, 'peak_in_game': 50000}],
            {'100': self._item(100, 'Top Game')},
        )
        self.assertEqual(len(result['games']), 1)
        self.assertEqual(result['games'][0]['name'], 'Top Game')
        self.assertEqual(result['games'][0]['appid'], '100')
        self.assertEqual(result['games'][0]['rank'], 1)

    def test_wallpaper_engine_excluded(self):
        result = self._run(
            [{'appid': 431960, 'rank': 1, 'peak_in_game': 99999},
             {'appid': 100, 'rank': 2, 'peak_in_game': 50000}],
            {'431960': self._item(431960, 'Wallpaper Engine'),
             '100': self._item(100, 'Real Game')},
        )
        appids = [g['appid'] for g in result['games']]
        self.assertNotIn('431960', appids)
        self.assertIn('100', appids)

    def test_non_game_type_excluded(self):
        result = self._run(
            [{'appid': 200, 'rank': 1, 'peak_in_game': 1000},
             {'appid': 201, 'rank': 2, 'peak_in_game': 500}],
            {'200': self._item(200, 'A Tool', item_type=1),
             '201': self._item(201, 'A Game', item_type=0)},
        )
        appids = [g['appid'] for g in result['games']]
        self.assertNotIn('200', appids)
        self.assertIn('201', appids)

    def test_limit_clamped_to_25(self):
        ranks = [{'appid': i, 'rank': i, 'peak_in_game': 1000} for i in range(1, 50)]
        items = {str(i): self._item(i, 'Game %d' % i) for i in range(1, 50)}
        result = self._run(ranks, items, limit=100)
        self.assertLessEqual(len(result['games']), 25)

    def test_store_url_format(self):
        result = self._run(
            [{'appid': 300, 'rank': 1, 'peak_in_game': 1000}],
            {'300': self._item(300, 'Some Game')},
        )
        self.assertEqual(result['games'][0]['store_url'],
                         'https://store.steampowered.com/app/300/')


class BlueskyPostsTest(unittest.TestCase):

    def _post(self, text='Nice game!', handle='player.bsky.social',
              uri='at://did:plc:abc/app.bsky.feed.post/key1'):
        return {
            'uri': uri,
            'author': {'handle': handle, 'displayName': 'Player'},
            'record': {'text': text, 'createdAt': '2026-11-01T10:00:00Z'},
            'likeCount': 5, 'repostCount': 2, 'replyCount': 1,
        }

    def _call(self, posts, query='test', limit=5):
        raw = json.dumps({'posts': posts}).encode('utf-8')
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_urlopen(raw)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                return bluesky.search_posts(query, limit=limit)

    def test_parses_post_fields(self):
        result = self._call([self._post()])
        self.assertEqual(result['query'], 'test')
        self.assertEqual(len(result['posts']), 1)
        post = result['posts'][0]
        self.assertEqual(post['author_handle'], 'player.bsky.social')
        self.assertEqual(post['text'], 'Nice game!')
        self.assertEqual(post['like_count'], 5)
        self.assertEqual(post['repost_count'], 2)
        self.assertTrue(post['url'].startswith('https://bsky.app/'))

    def test_bsky_url_built_from_handle_and_rkey(self):
        post = self._post(handle='user.bsky.social', uri='at://did:plc:abc/app.bsky.feed.post/abc123')
        result = self._call([post])
        self.assertEqual(result['posts'][0]['url'],
                         'https://bsky.app/profile/user.bsky.social/post/abc123')

    def test_email_scrubbed(self):
        result = self._call([self._post(text='Contact admin@example.com here')])
        self.assertNotIn('admin@example.com', result['posts'][0]['text'])
        self.assertIn('[email removed]', result['posts'][0]['text'])

    def test_limit_clamped_to_25(self):
        posts = [self._post(uri='at://did:plc:abc/app.bsky.feed.post/k%d' % i,
                            handle='h%d.bsky.social' % i) for i in range(30)]
        result = self._call(posts, limit=100)
        self.assertLessEqual(len(result['posts']), 25)

    def test_http_error_raises_bluesky_error(self):
        err = urllib.error.HTTPError(None, 429, 'Too Many Requests', {}, None)
        with mock.patch.object(bluesky, '_urlopen', side_effect=err):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(bluesky.BlueskyError) as ctx:
                    bluesky.search_posts('test')
        self.assertIn('429', str(ctx.exception))

    def test_response_too_large_raises_bluesky_error(self):
        big = b'x' * (bluesky.MAX_RESPONSE_BYTES + 2)
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_urlopen(big)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(bluesky.BlueskyError):
                    bluesky.search_posts('test')

    def test_empty_posts_array_returns_empty_list(self):
        result = self._call([])
        self.assertEqual(result['posts'], [])


class YouTubeRSSTest(unittest.TestCase):

    def _call(self, raw_bytes, channel_id=_CHANNEL_ID, limit=5):
        with mock.patch.object(youtube_rss, '_urlopen', return_value=_mock_urlopen(raw_bytes)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                return youtube_rss.channel_feed(channel_id, limit=limit)

    def test_parses_channel_name_and_videos(self):
        result = self._call(_atom_xml('My Channel'))
        self.assertEqual(result['channel_id'], _CHANNEL_ID)
        self.assertEqual(result['channel_name'], 'My Channel')
        self.assertEqual(len(result['videos']), 1)
        self.assertEqual(result['videos'][0]['video_id'], 'vid001')
        self.assertEqual(result['videos'][0]['title'], 'First Video')
        self.assertEqual(result['quota_units_used'], 0)

    def test_video_url_included(self):
        result = self._call(_atom_xml())
        self.assertEqual(result['videos'][0]['url'],
                         'https://www.youtube.com/watch?v=vid001')

    def test_limit_respected(self):
        videos = [{'video_id': 'v%03d' % i, 'title': 'V%d' % i,
                   'published': '2026-11-01T10:00:00Z'} for i in range(20)]
        result = self._call(_atom_xml(videos=videos), limit=5)
        self.assertEqual(len(result['videos']), 5)

    def test_invalid_channel_id_raises_error(self):
        for bad_id in ('not_valid', 'UC', 'UC123', '', 'UC' + 'x' * 40):
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(youtube_rss.YouTubeRSSError):
                    youtube_rss.channel_feed(bad_id)

    def test_xxe_blocked(self):
        xxe = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY bar "baz">]><feed/>'
        with self.assertRaises(youtube_rss.YouTubeRSSError) as ctx:
            self._call(xxe)
        self.assertIn('DOCTYPE', str(ctx.exception))

    def test_entity_declaration_also_blocked(self):
        entity = b'<?xml version="1.0"?><!ENTITY x "y"><feed/>'
        with self.assertRaises(youtube_rss.YouTubeRSSError) as ctx:
            self._call(entity)
        self.assertIn('ENTITY', str(ctx.exception))

    def test_response_too_large_raises_error(self):
        big = b'x' * (youtube_rss.MAX_RESPONSE_BYTES + 2)
        with self.assertRaises(youtube_rss.YouTubeRSSError):
            self._call(big)

    def test_http_error_raises_rss_error(self):
        err = urllib.error.HTTPError(None, 404, 'Not Found', {}, None)
        with mock.patch.object(youtube_rss, '_urlopen', side_effect=err):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                with self.assertRaises(youtube_rss.YouTubeRSSError) as ctx:
                    youtube_rss.channel_feed(_CHANNEL_ID)
        self.assertIn('404', str(ctx.exception))


class DataForSEOTier1Test(unittest.TestCase):

    def test_is_relevant_matches_full_title(self):
        self.assertTrue(dataforseo.is_relevant_youtube_video(
            'Lantern Hollow First Look', 'Lantern Hollow'))

    def test_is_relevant_matches_significant_words(self):
        self.assertTrue(dataforseo.is_relevant_youtube_video(
            'Review of Cellar Door Games!', 'Cellar Door'))

    def test_is_relevant_blocks_unrelated_franchise(self):
        self.assertFalse(dataforseo.is_relevant_youtube_video(
            'GTA 6 Gameplay Compilation', 'Lantern Hollow'))
        self.assertFalse(dataforseo.is_relevant_youtube_video(
            'Minecraft Building Tutorial', 'Lantern Hollow'))

    def test_is_relevant_allows_franchise_in_game_title(self):
        # Game itself is called "Minecraft Story Mode" so "minecraft" in title is expected
        self.assertTrue(dataforseo.is_relevant_youtube_video(
            'Minecraft Story Mode Review', 'Minecraft Story Mode'))

    def test_post_tier1_requires_allowed_true(self):
        with self.assertRaises(dataforseo.DataForSEOError) as ctx:
            dataforseo._post_tier1('v3/test', [], allowed=False)
        self.assertIn('allow_paid', str(ctx.exception))

    def test_post_tier1_requires_credentials(self):
        cleared = {'DATAFORSEO_API_KEY': '', 'DATAFORSEO_LOGIN': '', 'DATAFORSEO_PASSWORD': ''}
        with mock.patch.dict(os.environ, cleared):
            with self.assertRaises(dataforseo.DataForSEOError) as ctx:
                dataforseo._post_tier1('v3/test', [], allowed=True)
        self.assertIn('credential', str(ctx.exception).lower())

    def test_search_volume_fail_closed(self):
        with self.assertRaises(dataforseo.DataForSEOError):
            dataforseo.search_volume(['indie game'], allowed=False)

    def test_search_volume_requires_at_least_one_keyword(self):
        with self.assertRaises(dataforseo.DataForSEOError) as ctx:
            dataforseo.search_volume([], allowed=True)
        self.assertIn('keyword', str(ctx.exception).lower())

    def _tier1_resp(self, tasks_result, cost=0.01):
        return {
            'status_code': 20000, 'status_message': 'Ok', 'cost': cost,
            'tasks_count': 1, 'tasks_error': 0,
            'tasks': [{'result': tasks_result, 'status_code': 20000}],
        }

    def test_search_volume_parses_items(self):
        resp = self._tier1_resp([{
            'items': [{'keyword': 'indie game', 'search_volume': 1000,
                       'competition_level': 'LOW',
                       'monthly_searches': [{'year': 2026, 'month': 11, 'search_volume': 1200}]}],
        }])
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            result = dataforseo.search_volume(['indie game'], allowed=True)
        self.assertEqual(result['mode'], 'live')
        self.assertEqual(result['endpoint'], 'google_ads_search_volume')
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['items'][0]['keyword'], 'indie game')
        self.assertEqual(result['items'][0]['monthly_searches'], 1000)
        self.assertEqual(result['items'][0]['peak_month'], '2026-11')

    def test_youtube_serp_parses_videos(self):
        resp = self._tier1_resp([{'items': [
            {'type': 'video', 'title': 'Lantern Hollow Review',
             'url': 'https://www.youtube.com/watch?v=abc',
             'channel': 'GameChan', 'description': 'A great game', 'views_count': 5000},
            {'type': 'featured_snippet', 'title': 'Not a video'},
        ]}])
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            result = dataforseo.youtube_serp('lantern hollow', allowed=True)
        self.assertEqual(result['mode'], 'live')
        self.assertEqual(result['endpoint'], 'youtube_organic_serp')
        self.assertEqual(len(result['videos']), 1)
        self.assertEqual(result['videos'][0]['title'], 'Lantern Hollow Review')

    def test_youtube_serp_filters_by_game_title(self):
        resp = self._tier1_resp([{'items': [
            {'type': 'video', 'title': 'Lantern Hollow Review',
             'url': 'https://youtube.com/1', 'channel': 'A', 'views_count': 100},
            {'type': 'video', 'title': 'GTA 6 Gameplay',
             'url': 'https://youtube.com/2', 'channel': 'B', 'views_count': 100},
        ]}])
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            result = dataforseo.youtube_serp('lantern hollow',
                                             game_title='Lantern Hollow', allowed=True)
        self.assertEqual(len(result['videos']), 1)
        self.assertEqual(result['videos'][0]['title'], 'Lantern Hollow Review')

    def test_youtube_serp_no_depth_field_in_payload(self):
        """depth must NOT be sent for YouTube SERP (DataForSEO returns 40501 otherwise)."""
        captured = {}

        def capture(path, payload_list, *, allowed=False):
            captured['payload'] = payload_list
            return {'status_code': 20000, 'tasks_error': 0, 'tasks': [], 'cost': 0}

        with mock.patch.object(dataforseo, '_post_tier1', side_effect=capture):
            dataforseo.youtube_serp('test', allowed=True)
        self.assertIn('payload', captured)
        self.assertNotIn('depth', captured['payload'][0])

    def test_google_serp_parses_results(self):
        resp = self._tier1_resp([{'items': [
            {'type': 'organic', 'title': 'Real Result',
             'url': 'https://example.com/page', 'description': 'A page'},
            {'type': 'organic', 'title': 'Google Redirect',
             'url': 'https://www.google.com/url?q=something', 'description': ''},
            {'type': 'featured_snippet', 'title': 'Not organic'},
        ]}])
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            result = dataforseo.google_serp('indie game marketing', allowed=True)
        self.assertEqual(result['mode'], 'live')
        self.assertEqual(result['endpoint'], 'google_organic_serp')
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(result['results'][0]['title'], 'Real Result')

    def test_google_serp_scrubs_emails(self):
        resp = self._tier1_resp([{'items': [
            {'type': 'organic', 'title': 'Page',
             'url': 'https://example.com/', 'description': 'Email contact@example.com here'},
        ]}])
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            result = dataforseo.google_serp('test', allowed=True)
        self.assertNotIn('contact@example.com', result['results'][0]['description'])
        self.assertIn('[email removed]', result['results'][0]['description'])


class McpDispatchTest(unittest.TestCase):
    """Each new tool dispatches via mcp_server.handle and returns a non-error result."""

    def _call(self, name, arguments, **kwargs):
        return mcp_server.handle(
            _rpc(1, 'tools/call', {'name': name, 'arguments': arguments}), **kwargs)

    def test_steam_news_dispatches(self):
        resp = {'appnews': {'newsitems': [{
            'gid': '1', 'title': 'Update', 'url': 'https://example.com',
            'author': 'dev', 'feedlabel': 'Steam', 'date': 1700000000, 'contents': 'Fix',
        }]}}
        with mock.patch.object(steam, '_get', return_value=resp):
            r = self._call('steam_news', {'app': '9100001', 'count': 5})
        self.assertFalse(r['result']['isError'], r)
        self.assertIn('items', r['result']['structuredContent'])

    def test_steam_top_played_dispatches(self):
        def fake_get(path, params):
            if 'GetMostPlayedGames' in path:
                return {'response': {'ranks': [{'appid': 100, 'rank': 1, 'peak_in_game': 50000}]}}
            return {'response': {'store_items': [{'id': 100, 'name': 'Top Game', 'type': 0, 'tagids': []}]}}
        with mock.patch.object(steam, '_get', side_effect=fake_get):
            r = self._call('steam_top_played', {'limit': 5})
        self.assertFalse(r['result']['isError'], r)
        self.assertIn('games', r['result']['structuredContent'])

    def test_bluesky_posts_dispatches(self):
        raw = json.dumps({'posts': [{
            'uri': 'at://did:plc:abc/app.bsky.feed.post/key1',
            'author': {'handle': 'gamer.bsky.social', 'displayName': 'Gamer'},
            'record': {'text': 'Cool!', 'createdAt': '2026-11-01T00:00:00Z'},
            'likeCount': 1, 'repostCount': 0, 'replyCount': 0,
        }]}).encode('utf-8')
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_urlopen(raw)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                r = self._call('bluesky_posts', {'query': 'indie game', 'limit': 5})
        self.assertFalse(r['result']['isError'], r)
        self.assertIn('posts', r['result']['structuredContent'])

    def test_youtube_channel_feed_dispatches(self):
        xml = _atom_xml('My Channel')
        with mock.patch.object(youtube_rss, '_urlopen', return_value=_mock_urlopen(xml)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                r = self._call('youtube_channel_feed', {'channel_id': _CHANNEL_ID, 'limit': 5})
        self.assertFalse(r['result']['isError'], r)
        sc = r['result']['structuredContent']
        self.assertIn('videos', sc)
        self.assertEqual(sc['quota_units_used'], 0)

    def test_dataforseo_signals_fail_closed_without_opt_in(self):
        # paid_dataforseo=False (default) means allow_paid=False in dispatch
        r = self._call('dataforseo_signals',
                       {'kind': 'search_volume', 'keywords': ['indie'], 'allow_paid': True})
        self.assertTrue(r['result']['isError'], r)
        msg = r['result']['content'][0]['text']
        self.assertTrue(msg.startswith('gamecrowds: '), msg)

    def test_dataforseo_signals_fail_closed_without_allow_paid_arg(self):
        # paid_dataforseo=True but allow_paid arg is False
        with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
            r = self._call('dataforseo_signals',
                           {'kind': 'search_volume', 'keywords': ['indie'], 'allow_paid': False},
                           paid_dataforseo=True)
        self.assertTrue(r['result']['isError'], r)

    def test_dataforseo_signals_search_volume_with_opt_in(self):
        tier1_resp = {
            'status_code': 20000, 'tasks_count': 1, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'result': [{'items': [
                {'keyword': 'indie game', 'search_volume': 500,
                 'competition_level': 'LOW', 'monthly_searches': []}
            ]}], 'status_code': 20000}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=tier1_resp):
            with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
                r = self._call('dataforseo_signals',
                               {'kind': 'search_volume', 'keywords': ['indie game'], 'allow_paid': True},
                               paid_dataforseo=True)
        self.assertFalse(r['result']['isError'], r)
        self.assertIn('items', r['result']['structuredContent'])

    def test_dataforseo_signals_youtube_serp_with_opt_in(self):
        tier1_resp = {
            'status_code': 20000, 'tasks_count': 1, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'result': [{'items': [
                {'type': 'video', 'title': 'Review', 'url': 'https://youtube.com/x',
                 'channel': 'Ch', 'description': '', 'views_count': 100}
            ]}], 'status_code': 20000}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=tier1_resp):
            with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
                r = self._call('dataforseo_signals',
                               {'kind': 'youtube_serp', 'query': 'lantern hollow', 'allow_paid': True},
                               paid_dataforseo=True)
        self.assertFalse(r['result']['isError'], r)
        self.assertIn('videos', r['result']['structuredContent'])

    def test_dataforseo_signals_google_serp_with_opt_in(self):
        tier1_resp = {
            'status_code': 20000, 'tasks_count': 1, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'result': [{'items': [
                {'type': 'organic', 'title': 'Page', 'url': 'https://example.com/', 'description': ''}
            ]}], 'status_code': 20000}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=tier1_resp):
            with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
                r = self._call('dataforseo_signals',
                               {'kind': 'google_serp', 'query': 'indie dev tips', 'allow_paid': True},
                               paid_dataforseo=True)
        self.assertFalse(r['result']['isError'], r)
        self.assertIn('results', r['result']['structuredContent'])

    def test_unknown_dataforseo_kind_is_error(self):
        with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
            r = self._call('dataforseo_signals',
                           {'kind': 'unknown_kind', 'allow_paid': True},
                           paid_dataforseo=True)
        self.assertTrue(r['result']['isError'], r)

    def test_new_tools_all_in_tools_list(self):
        r = mcp_server.handle(_rpc(1, 'tools/list'))
        names = [t['name'] for t in r['result']['tools']]
        for name in ('steam_news', 'steam_top_played', 'bluesky_posts',
                     'youtube_channel_feed', 'dataforseo_signals'):
            self.assertIn(name, names)

    def test_new_tools_have_annotations_and_no_destructive_hint(self):
        r = mcp_server.handle(_rpc(1, 'tools/list'))
        new_tools = {t['name']: t for t in r['result']['tools']
                     if t['name'] in ('steam_news', 'steam_top_played', 'bluesky_posts',
                                      'youtube_channel_feed', 'dataforseo_signals')}
        for name, tool in new_tools.items():
            self.assertIn('destructiveHint', tool['annotations'], name)
            self.assertFalse(tool['annotations']['destructiveHint'], name)

    def test_error_messages_contain_no_semicolons(self):
        r = self._call('dataforseo_signals',
                       {'kind': 'search_volume', 'keywords': ['test'], 'allow_paid': True})
        msg = r['result']['content'][0]['text']
        self.assertNotIn(';', msg, msg)


if __name__ == '__main__':
    unittest.main()
