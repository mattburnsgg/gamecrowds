"""The YouTube client against the stand-in: descriptions never stored, Steam links read in memory, the call
log holds no key, page token or returned value, and the budget and quota guards stop before a call."""
import contextlib
import os
import re
import sqlite3
import unittest

import helpers
import world
from gamecrowds import config, youtube

EMAIL = re.compile(rb'[\w.+-]+@[\w-]+\.[\w.-]+')


class Client(helpers.StandinCase):
    def test_strip_desc_at_any_depth(self):
        got = youtube.strip_desc({'snippet': {'description': 'x', 'localized': {'description': 'y', 'title': 't'}}, 'desc': 'z',
                                  'list': [{'description': 'w', 'k': 1}]})
        self.assertEqual(got, {'snippet': {'localized': {'title': 't'}}, 'list': [{'k': 1}]})

    def test_videos_store_no_description_and_read_links(self):
        b = youtube.Budget(5)
        recs, links = youtube.videos(self.store, b, ['vidLH00001', 'vidLH00004', 'vidLH00008'])
        self.assertEqual(links['vidLH00001'], {'9100001'})
        self.assertEqual(links['vidLH00004'], {'9100002'})
        self.assertEqual(recs['vidLH00008']['status'], 'not returned (deleted or private)')
        self.assertEqual(set(recs['vidLH00001']), {'video_id', 'channel_id', 'channel_title', 'title', 'published_at', 'fetched_at', 'status', 'view_count'})
        self.store.close()
        data = helpers.all_bytes(self.home)
        self.assertNotIn(b'Wishlist it', data)          # description text
        self.assertIsNone(EMAIL.search(data))           # no email-shaped string anywhere in the data folder
        self.store = __import__('gamecrowds.store', fromlist=['Store']).Store()

    def test_call_log_is_l1(self):
        b = youtube.Budget(300)
        ids = youtube.search(self.store, b, '"Lantern Hollow"', pages=2)
        self.assertEqual(len(ids), 10)
        calls = self.store.calls()
        self.assertEqual([c['endpoint'] for c in calls], ['search', 'search'])
        # R-OSS-7: each search.list call counts 1 in its own daily bucket of searches.
        self.assertEqual([(c['bucket'], c['cost']) for c in calls], [('searches', 1), ('searches', 1)])
        self.assertEqual([c['result'] for c in calls], ['ok', 'ok'])
        self.assertIn('page=2', calls[1]['sent'])
        for c in calls:
            self.assertNotIn(world.PAGE_TOKEN, c['sent'])
            self.assertNotIn(world.DUMMY_KEY, c['sent'])
            self.assertNotIn('key=', c['sent'])
        self.assertEqual(set(calls[0]), {'n', 'timestamp_utc', 'endpoint', 'sent', 'bucket', 'cost', 'result'})
        # The stand-in saw the real token on page 2, so the client did page.
        self.assertEqual(self.youtube_requests()[1][1].get('pageToken'), world.PAGE_TOKEN + '2')

    def test_budget_stops_before_the_call(self):
        with self.assertRaises(youtube.YouTubeError) as e:
            youtube.search(self.store, youtube.Budget(5, searches=0), '"Lantern Hollow"')
        self.assertIn('budget reached', str(e.exception))
        self.assertEqual(self.youtube_requests(), [])
        self.assertEqual(self.store.calls(), [])

    def test_daily_search_guard(self):
        os.environ['GAMECROWDS_DAILY_SEARCHES'] = '1'
        youtube.search(self.store, youtube.Budget(1000), '"Cellar Door"')
        with self.assertRaises(youtube.YouTubeError) as e:
            youtube.search(self.store, youtube.Budget(1000), '"Cellar Door"')
        self.assertIn('daily search guard: 1 search of the daily 1 used since', str(e.exception))
        self.assertIn('and this call needs 1 search', str(e.exception))
        self.assertEqual(len(self.youtube_requests()), 1)

    def test_daily_unit_guard(self):
        os.environ['GAMECROWDS_DAILY_UNITS'] = '1'
        youtube.videos(self.store, youtube.Budget(5), ['vidLH00001'])
        with self.assertRaises(youtube.YouTubeError) as e:
            youtube.videos(self.store, youtube.Budget(5), ['vidLH00002'])
        self.assertIn('daily quota guard: 1 unit of the daily 1 used since', str(e.exception))
        self.assertIn('and this call needs 1 unit', str(e.exception))
        self.assertNotIn('1 units', str(e.exception))
        self.assertEqual(len(self.youtube_requests()), 1)
        # Searches draw on their own bucket, so the empty unit pool does not stop a search.
        youtube.search(self.store, youtube.Budget(0), '"Cellar Door"')
        self.assertEqual(len(self.youtube_requests()), 2)

    def test_missing_key(self):
        os.environ.pop('GAMECROWDS_YOUTUBE_API_KEY')
        with self.assertRaises(youtube.YouTubeError) as e:
            youtube.search(self.store, youtube.Budget(100), '"Cellar Door"')
        self.assertIn('no YouTube key', str(e.exception))
        self.assertEqual(self.youtube_requests(), [])

    def test_rejected_key_message_and_log_hold_no_key(self):
        os.environ['GAMECROWDS_YOUTUBE_API_KEY'] = 'wrong-key-123'
        with self.assertRaises(youtube.YouTubeError) as e:
            youtube.search(self.store, youtube.Budget(100), '"Cellar Door"')
        self.assertIn('HTTP 400', str(e.exception))
        self.assertNotIn('wrong-key-123', str(e.exception))
        calls = self.store.calls()
        self.assertEqual(calls[0]['result'], 'HTTP 4xx')
        self.assertNotIn('wrong-key-123', calls[0]['sent'])

    def test_key_falls_back_to_youtube_api_key(self):
        os.environ.pop('GAMECROWDS_YOUTUBE_API_KEY')
        os.environ['YOUTUBE_API_KEY'] = world.DUMMY_KEY
        self.assertEqual(config.youtube_key(), world.DUMMY_KEY)

    def test_quota_day_starts_0800_utc(self):
        import datetime
        t = datetime.datetime(2026, 12, 5, 7, 59, tzinfo=datetime.timezone.utc)
        self.assertEqual(youtube.quota_day_start(t), '2026-12-04T08:00:00Z')
        t = datetime.datetime(2026, 12, 5, 8, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(youtube.quota_day_start(t), '2026-12-05T08:00:00Z')

    def test_store_has_no_description_column(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as conn:
            cols = [r[1] for r in conn.execute('PRAGMA table_info(videos)')]
        self.assertNotIn('description', cols)

    def test_search_sends_gaming_category(self):
        b = youtube.Budget(300)
        youtube.search(self.store, b, '"Lantern Hollow"')
        reqs = self.youtube_requests()
        self.assertTrue(reqs, 'expected at least one YouTube request')
        self.assertEqual(reqs[0][1].get('videoCategoryId'), '20')

    def test_trademark_chars_stripped_from_stored_titles(self):
        self.assertEqual(youtube._TRADEMARK.sub('', 'Cellar Door\u2122'), 'Cellar Door')
        self.assertEqual(youtube._TRADEMARK.sub('', 'Game\u00ae Edition'), 'Game Edition')
        self.assertEqual(youtube._TRADEMARK.sub('', '\u00a92026 Studio'), '2026 Studio')
        self.assertEqual(youtube._TRADEMARK.sub('', 'No symbols here'), 'No symbols here')


if __name__ == '__main__':
    unittest.main()
