"""Round 4 fixes. No paid YouTube result is thrown away when a run stops part-way (OSS1b-08, R3-03): the tracker,
leads and refresh keep every batch that finished, and the search ids a run paid for are saved so the next run reads
them without searching again. Also the leads text output (OSS1b-09), the refresh nudge (R-OSS-4) and videos
YouTube no longer returns (R-OSS-5)."""
import ast
import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

import helpers
import world
from gamecrowds import cli, mcp_server, service, youtube
from gamecrowds.store import Store

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'
QUERY = '"Lantern Hollow"'
BULK = ['vidBULK%04d' % i for i in range(1, 61)]
EMAIL = re.compile(rb'[\w.+-]+@[\w-]+\.[\w.-]+')
OLD = '2026-01-01T00:00:00Z'


def bulk_video(i, vid):
    return world.video(vid, 'Lantern Hollow night %d' % i, 'UCbulk%04d' % i, 'Bulk Channel %d' % i,
                       '2026-10-%02dT12:00:00Z' % (10 + i % 20),
                       'Played it: https://store.steampowered.com/app/9100001/ Contact: bulk%d@example.com' % i)


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def call_tool(name, arguments):
    return mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                              'params': {'name': name, 'arguments': arguments}})['result']


class SixtyVideos(helpers.StandinCase):
    """A tracker search that finds 60 videos over two pages, so videos.list reads them in two batches (50 and 10).
    Every one links the game's Steam page, so every video read is a candidate."""

    def setUp(self):
        super().setUp()
        self._search = world.SEARCH[QUERY]
        world.SEARCH[QUERY] = [BULK[:50], BULK[50:]]
        world.VIDEOS.update({v: bulk_video(i, v) for i, v in enumerate(BULK, 1)})

    def tearDown(self):
        world.SEARCH[QUERY] = self._search
        for v in BULK:
            world.VIDEOS.pop(v, None)
        super().tearDown()

    def searches(self):
        return [q.get('q') for p, q in self.youtube_requests() if p.endswith('/search')]

    def saved(self):
        return sorted(v['video_id'] for v in service.list_coverage(self.store, URL, ('unconfirmed',))['videos'])

    def assert_no_leak(self):
        data = helpers.all_bytes(self.home)
        self.assertNotIn(world.DUMMY_KEY.encode(), data)
        self.assertNotIn(b'Played it', data)                 # description text
        self.assertNotIn(world.PAGE_TOKEN.encode(), data)
        self.assertIsNone(EMAIL.search(data))


class TrackKeepsEveryBatch(SixtyVideos):
    def test_batch_two_fails(self):
        self.srv.fail_videos.add(2)
        r = service.track(self.store, URL, pages=2)
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 2))    # two searches, one batch read, one batch failed
        self.assertEqual(r['counts'], {'returned': 50, 'candidate': 50, 'filtered': 0, 'skipped': 0})
        self.assertEqual(r['unread'], 10)
        self.assertIn('videos.list batch 2 of 2 failed', r['error'])
        self.assertIn('HTTP 503', r['error'])
        self.assertEqual(self.saved(), BULK[:50])
        self.assertEqual(len(r['unconfirmed']), 50)
        self.assertEqual(r['kept'], 'Kept: 50 videos read before the stop, checked and saved (50 to check, 0 filtered out '
                                    'with a reason, 0 not about the game). Also kept: the ids of 10 more videos the search '
                                    'found, not read yet. The next track run for this game reads them for 1 unit, with no '
                                    'new search.')
        self.assertEqual(self.store.unread('track', '9100001')['video_ids'], BULK[50:])
        self.store.close()
        self.assert_no_leak()
        self.store = Store()

    def test_rerun_reads_the_rest_without_searching(self):
        self.srv.fail_videos.add(2)
        service.track(self.store, URL, pages=2)
        self.srv.fail_videos.clear()
        self.srv.requests.clear()
        r = service.track(self.store, URL, pages=2)
        self.assertEqual(self.searches(), [])                   # no search spent
        self.assertEqual((r['searches_spent'], r['units_spent']), (0, 1))
        self.assertEqual(r['counts'], {'returned': 10, 'candidate': 10, 'filtered': 0, 'skipped': 0})
        self.assertIsNone(r['error'])
        self.assertIsNone(r['kept'])
        self.assertIn('with no new search', r['resumed'])
        self.assertEqual(self.saved(), BULK)
        self.assertIsNone(self.store.unread('track', '9100001'))
        # Nothing waits now, so the run after that searches again.
        self.srv.requests.clear()
        r = service.track(self.store, URL, pages=2)
        self.assertEqual(self.searches(), [QUERY, QUERY])
        self.assertIsNone(r['resumed'])

    def test_batch_one_fails_keeps_the_search_ids(self):
        self.srv.fail_videos.add(1)
        r = service.track(self.store, URL, pages=2)
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 1))
        self.assertEqual(r['counts'], {'returned': 0, 'candidate': 0, 'filtered': 0, 'skipped': 0})
        self.assertEqual(r['unread'], 60)
        self.assertIn('videos.list batch 1 of 2 failed', r['error'])
        self.assertEqual(r['kept'], 'Kept: the ids of 60 videos the search found, not read yet. The next track run for '
                                    'this game reads them for 2 units, with no new search.')
        self.assertEqual(self.saved(), [])
        self.assertEqual(self.store.unread('track', '9100001')['video_ids'], BULK)
        self.srv.fail_videos.clear()
        self.srv.requests.clear()
        r = service.track(self.store, URL)
        self.assertEqual(self.searches(), [])
        self.assertEqual((r['searches_spent'], r['units_spent']), (0, 2))
        self.assertEqual(r['counts'], {'returned': 60, 'candidate': 60, 'filtered': 0, 'skipped': 0})
        self.assertEqual(self.saved(), BULK)

    def test_a_failed_resume_keeps_what_is_still_unread(self):
        self.srv.fail_videos.add(1)
        service.track(self.store, URL, pages=2)                 # 60 ids kept unread
        self.srv.videos_calls = 0
        self.srv.fail_videos = {2}
        r = service.track(self.store, URL)                      # reads 50, the last 10 fail again
        self.assertEqual((r['searches_spent'], r['units_spent']), (0, 2))
        self.assertEqual(r['counts']['returned'], 50)
        self.assertEqual(self.store.unread('track', '9100001')['video_ids'], BULK[50:])
        self.assertIn('the ids of 10 more videos', r['kept'])

    def test_partial_error_carries_records_and_links_only(self):
        self.srv.fail_videos.add(2)
        with self.assertRaises(youtube.PartialVideos) as e:
            youtube.videos(self.store, youtube.Budget(5), BULK)
        p = e.exception
        self.assertIsInstance(p, youtube.YouTubeError)
        self.assertEqual(sorted(p.recs), BULK[:50])
        self.assertEqual(p.unread, BULK[50:])
        self.assertEqual(p.links['vidBULK0001'], {'9100001'})
        self.assertEqual(set(p.recs['vidBULK0001']), {'video_id', 'channel_id', 'channel_title', 'title', 'published_at',
                                                       'fetched_at', 'status', 'view_count'})
        blob = json.dumps(p.recs)
        self.assertNotIn('Played it', blob)
        self.assertNotIn('description', blob)
        self.assertNotIn('@example.com', blob)

    def test_cli_states_what_was_kept(self):
        self.srv.fail_videos.add(2)
        code, out, err = run_cli(['track', URL, '--pages', '2'])
        self.assertEqual(code, 1)
        self.assertIn('50 videos returned, 50 to check', out)
        self.assertIn('2 searches, 2 units spent', out)
        self.assertIn('gamecrowds: stopped part-way. videos.list batch 2 of 2 failed', err)
        self.assertIn('Kept: 50 videos read before the stop', err)
        self.assertIn('the ids of 10 more videos the search found, not read yet', err)
        self.assertNotIn('..', err)
        code, out, err = run_cli(['track', URL])
        self.assertEqual(code, 0)
        self.assertIn('10 videos returned', out)
        self.assertIn('with no new search', out)
        self.assertIn(' 0 searches, 1 unit spent.', out)         # R-OSS-7, and the singular
        self.assertNotIn('1 units', out)
        self.assertEqual(err, '')

    def test_weak_comp_set_line_is_an_action(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._show_comps({'game': {'name': 'Lantern Hollow', 'appid': '9100001'}, 'note': service.COMPS_NOTE,
                             'key_tags': ['Horror'], 'weak_comp_set': True, 'served': [], 'comps_in_use': [],
                             'more_like_this': 'https://store.steampowered.com/recommended/morelike/app/9100001/'})
        self.assertIn('\nFew close matches for this game: add games you know with --named or --candidates.\n', out.getvalue())
        self.assertNotIn('Weak comp set', out.getvalue())

    def test_mcp_returns_the_same_partial_result(self):
        self.srv.fail_videos.add(2)
        res = call_tool('track_coverage', {'steam_url': URL, 'pages': 2})
        self.assertTrue(res['isError'])
        sc = res['structuredContent']
        self.assertEqual(sc['counts'], {'returned': 50, 'candidate': 50, 'filtered': 0, 'skipped': 0})
        self.assertEqual(sc['unread'], 10)
        self.assertEqual((sc['searches_spent'], sc['units_spent']), (2, 2))
        self.assertEqual(len(sc['unconfirmed']), 50)
        self.assertTrue(res['content'][0]['text'].startswith('gamecrowds: stopped part-way. videos.list batch 2 of 2 failed'))
        self.assertIn(sc['kept'], res['content'][0]['text'])
        self.assertEqual(json.loads(res['content'][1]['text'])['counts'], sc['counts'])


class CutOffResponse(SixtyVideos):
    """OSS1a N1: a response cut off mid-body (http.client.IncompleteRead, not an OSError) is logged with its units and
    becomes a YouTubeError, so the partial paths keep what finished."""

    def test_call_logs_and_raises(self):
        self.srv.cut_videos.add(1)
        b = youtube.Budget(5)
        with self.assertRaises(youtube.PartialVideos) as e:
            youtube.videos(self.store, b, BULK[:3])
        self.assertIn('network error (IncompleteRead)', str(e.exception))
        self.assertEqual(b.spent, 1)
        self.assertEqual([(c['endpoint'], c['bucket'], c['cost'], c['result']) for c in self.store.calls()],
                         [('videos', 'units', 1, 'network error')])

    def test_track_batch_two_cut_off(self):
        self.srv.cut_videos.add(2)
        r = service.track(self.store, URL, pages=2)
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 2))
        calls = self.store.calls()                               # every search and unit taken is logged
        self.assertEqual(sum(1 for c in calls if c['bucket'] == 'searches'), r['searches_spent'])
        self.assertEqual(sum(c['cost'] for c in calls if c['bucket'] == 'units'), r['units_spent'])
        self.assertEqual(r['counts']['returned'], 50)
        self.assertEqual(r['unread'], 10)
        self.assertIn('network error (IncompleteRead)', r['error'])
        self.assertEqual(self.store.calls()[-1]['result'], 'network error')


class RefreshKeepsEveryBatch(SixtyVideos):
    def setUp(self):
        super().setUp()
        service.track(self.store, URL, pages=2)                 # 60 stored videos
        self.store.db.execute('UPDATE videos SET fetched_at = ?', (OLD,))
        self.store.db.commit()
        self.srv.videos_calls = 0

    def test_batch_two_fails(self):
        self.srv.fail_videos.add(2)
        r = service.refresh(self.store)
        self.assertEqual(r['videos_reread'], 50)
        self.assertEqual((r['searches_spent'], r['units_spent']), (0, 2))
        self.assertIn('videos.list batch 2 of 2 failed', r['error'])
        self.assertEqual(r['kept'], 'Kept: 50 of the 60 stored videos, reread and saved. The other 10 keep their earlier '
                                    'values. Run gamecrowds refresh again to reread them.')
        fetched = {v: self.store.video(v)['fetched_at'] for v in BULK}
        self.assertTrue(all(fetched[v] != OLD for v in BULK[:50]))
        self.assertTrue(all(fetched[v] == OLD for v in BULK[50:]))
        self.assertEqual(service.status(self.store)['videos_due_refresh'], 10)

    def test_cli_and_mcp(self):
        self.srv.fail_videos.add(2)
        code, out, err = run_cli(['refresh'])
        self.assertEqual(code, 1)
        self.assertEqual(out, 'Reread 50 videos (0 searches, 2 units).\n')     # N5-2: no "returns 0 of them" clause
        self.assertIn('gamecrowds: stopped part-way. videos.list batch 2 of 2 failed', err)
        self.assertIn('Kept: 50 of the 60 stored videos', err)
        self.assertNotIn('..', err)
        self.srv.videos_calls = 0
        res = call_tool('refresh_data', {})
        self.assertTrue(res['isError'])
        self.assertEqual(res['structuredContent']['videos_reread'], 50)
        self.assertIn('Kept: 50 of the 60 stored videos', res['content'][0]['text'])


class LeadsKeepEveryComp(helpers.StandinCase):
    COMPS = ['9200001', '9200002', '9200010']    # Cellar Door, The Quiet Ward, Static Rooms

    def searches(self):
        return [q.get('q') for p, q in self.youtube_requests() if p.endswith('/search')]

    def test_a_comps_videos_list_fails(self):
        self.srv.fail_videos.add(2)              # The Quiet Ward's videos.list, after its search
        r = service.leads(self.store, URL, comp_ids=self.COMPS)
        self.assertIn('stopped at The Quiet Ward: videos.list batch 1 of 1 failed', r['error'])
        self.assertEqual(r['comps_searched'], ['9200001'])
        self.assertEqual(r['comp_stopped'], '9200002')
        self.assertEqual(r['comps_not_reached'], ['9200010'])
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 2))
        self.assertEqual([l['creator'] for l in r['leads']], ['Night Owl Plays'])
        self.assertEqual(self.store.unread('leads', '9100001', '9200002')['video_ids'], ['vidQW00001', 'vidQW00002'])
        self.assertEqual(r['kept'], 'Kept: the results for Cellar Door, searched before the stop (1 proof video saved to '
                                    'your leads). Also kept: the ids of 2 videos the search for The Quiet Ward found, not '
                                    'read yet. Run gamecrowds leads 9100001 --comps 9200002 to read them for 1 unit, with '
                                    "no new search. This run's list has 1 creator. The game's stored list, which gamecrowds "
                                    'export writes, has 1 creator.')
        self.assertNotIn('"Static Rooms"', self.searches())

    def test_rerun_reads_the_stopped_comp_without_searching_it(self):
        self.srv.fail_videos.add(2)
        service.leads(self.store, URL, comp_ids=self.COMPS)
        self.srv.fail_videos.clear()
        self.srv.requests.clear()
        r = service.leads(self.store, URL, comp_ids=self.COMPS)
        self.assertEqual(self.searches(), ['"Cellar Door"', '"Static Rooms"'])
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 4))    # The Quiet Ward read from its kept ids + 1 channels.list unit
        self.assertIsNone(r['error'])
        self.assertEqual(r['comps_searched'], self.COMPS)
        self.assertEqual(r['comps_resumed'], ['9200002'])
        self.assertEqual([l['creator'] for l in r['leads']], ['Night Owl Plays', 'Grim Gamer', 'Mixed Bag'])
        self.assertIsNone(self.store.unread('leads', '9100001', '9200002'))

    def test_no_run_deletes_and_only_a_run_naming_the_comp_reads_its_ids(self):
        """Ruling R-OSS-8: one-off comp X (The Quiet Ward) stops part-way, a saved-comps run follows, X's ids and rows
        survive it, and a later --comps X run reads them with no search."""
        service.leads(self.store, URL, comp_ids=['9200002'])         # X complete: rows for Night Owl Plays and Grim Gamer
        self.srv.videos_calls, self.srv.fail_videos = 0, {1}
        r = service.leads(self.store, URL, comp_ids=['9200002'])     # X again, stops after its search
        self.assertEqual(r['comp_stopped'], '9200002')
        self.assertIn('Run gamecrowds leads 9100001 --comps 9200002 to read them for 1 unit, with no new search.', r['kept'])
        self.srv.fail_videos = set()
        service.find_comps(self.store, URL)                          # saved comps, without X
        self.srv.requests.clear()
        r = service.leads(self.store, URL)                           # a saved-comps run neither reads nor deletes X's ids
        self.assertNotIn('"The Quiet Ward"', self.searches())
        self.assertNotIn('9200002', r['comps_resumed'])
        self.assertNotIn('The Quiet Ward', {c for l in r['leads'] for c in l['comps_covered']})   # it shows its own comps
        self.assertEqual(self.store.unread('leads', '9100001', '9200002')['video_ids'], ['vidQW00001', 'vidQW00002'])
        self.assertIn('9200002', {row['comp_appid'] for row in self.store.lead_rows('9100001')})
        self.assertIn('The Quiet Ward', {c for l in service.leads_table(self.store, '9100001')['leads']
                                         for c in l['comps_covered']})  # the export shows every stored lead
        self.srv.requests.clear()
        code, out, err = run_cli(['leads', URL, '--comps', '9200002'])
        self.assertEqual(code, 0)
        self.assertEqual(self.searches(), [])
        self.assertIn('Comps searched: The Quiet Ward (found by an earlier search, read now)', out)
        self.assertIn('\n0 searches, 1 unit spent.', out)
        self.assertIsNone(self.store.unread('leads', '9100001', '9200002'))

    def test_a_full_search_adds_rows_and_deletes_none(self):
        """R-OSS-8: a comp searched again in full adds to its rows. A proof the new search no longer returns stays."""
        service.leads(self.store, URL, comp_ids=['9200002'])         # vidQW00001 (Night Owl Plays), vidQW00002 (Grim Gamer)
        before = world.SEARCH['"The Quiet Ward"']
        world.SEARCH['"The Quiet Ward"'] = [['vidQW00002']]           # a later search returns only one of them
        try:
            r = service.leads(self.store, URL, comp_ids=['9200002'])
        finally:
            world.SEARCH['"The Quiet Ward"'] = before
        self.assertEqual({row['video_id'] for row in self.store.lead_rows('9100001')}, {'vidQW00001', 'vidQW00002'})
        self.assertEqual([l['creator'] for l in r['leads']], ['Night Owl Plays', 'Grim Gamer'])

    def test_run_and_stored_counts_match_the_export(self):
        """OSS1b-10: after a one-off run stops, the message gives this run's count and the stored count."""
        service.find_comps(self.store, URL)
        service.leads(self.store, URL)                               # saved comps: Night Owl Plays and Mixed Bag
        self.srv.videos_calls, self.srv.fail_videos = 0, {1}
        r = service.leads(self.store, URL, comp_ids=['9200002'])     # one-off, stops after its search
        out = service.export(self.store, URL, 'leads', os.path.join(self.home, 'leads.csv'))
        self.assertEqual(out['rows'], 2)
        self.assertEqual(len(r['leads']), 0)
        self.assertIn("This run's list has 0 creators. The game's stored list, which gamecrowds export writes, has 2 "
                      'creators.', r['kept'])

    def test_search_fails_keeps_earlier_comps(self):
        self.srv.fail.add(('"The Quiet Ward"', 1))
        r = service.leads(self.store, URL, comp_ids=self.COMPS)
        self.assertEqual(r['comps_searched'], ['9200001'])
        self.assertEqual(r['comp_stopped'], '9200002')
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 1))
        self.assertIsNone(self.store.unread('leads', '9100001', '9200002'))
        self.assertEqual(r['kept'], 'Kept: the results for Cellar Door, searched before the stop (1 proof video saved to '
                                    'your leads). The search for The Quiet Ward failed, so nothing from that comp was '
                                    "saved. This run's list has 1 creator. The game's stored list, which gamecrowds export "
                                    'writes, has 1 creator.')

    def test_mcp_returns_the_same_partial_result(self):
        self.srv.fail_videos.add(2)
        res = call_tool('find_leads', {'steam_url': URL, 'comps': self.COMPS})
        self.assertTrue(res['isError'])
        sc = res['structuredContent']
        self.assertEqual(sc['comps_searched'], ['9200001'])
        self.assertEqual(sc['comps_not_reached'], ['9200010'])
        self.assertEqual([l['creator'] for l in sc['leads']], ['Night Owl Plays'])
        self.assertIn(sc['kept'], res['content'][0]['text'])


class OneOffCompsDeleteNothing(helpers.StandinCase):
    """R4-01 (Matt's keep-data rule): a one-off comp list never deletes the saved comps' rows or their paid unread ids."""

    SAVED = ['9200001', '9200010', '9200003', '9200004', '9200006']   # find_comps' five for Lantern Hollow

    def searches(self):
        return [q.get('q') for p, q in self.youtube_requests() if p.endswith('/search')]

    def saved_run_stops_at_static_rooms(self):
        self.assertEqual([c['appid'] for c in service.find_comps(self.store, URL)['comps_in_use']], self.SAVED)
        self.srv.fail_videos.add(2)                  # Cellar Door's videos.list is call 1, Static Rooms' is call 2
        r = service.leads(self.store, URL)
        self.assertEqual((r['comps_searched'], r['comp_stopped']), (['9200001'], '9200010'))
        self.assertEqual(self.store.unread('leads', '9100001', '9200010')['video_ids'], ['vidSR00001'])
        self.assertIn('The next gamecrowds leads run for this game reads them for 1 unit, with no new search for that '
                      'comp.', r['kept'])
        self.srv.fail_videos.clear()

    def assert_kept(self):
        self.assertEqual(self.store.unread('leads', '9100001', '9200010')['video_ids'], ['vidSR00001'])
        self.assertIn('9200001', {r['comp_appid'] for r in self.store.lead_rows('9100001')})

    def resume_over_saved_comps(self):
        self.srv.requests.clear()
        r = service.leads(self.store, URL)
        self.assertNotIn('"Static Rooms"', self.searches())
        self.assertEqual(r['comps_resumed'], ['9200010'])
        # Cellar Door's search and read, Static Rooms read from its kept ids, three empty searches, plus 1 channels.list unit for Mixed Bag.
        self.assertEqual((r['searches_spent'], r['units_spent']), (4, 3))
        calls = self.store.calls()   # the stopped saved run (2, 2), the one-off run (1, 2) and this run (4, 3)
        self.assertEqual((sum(1 for c in calls if c['bucket'] == 'searches'), sum(c['cost'] for c in calls if c['bucket'] == 'units')),
                         (2 + 1 + 4, 2 + 2 + 3))
        self.assertIsNone(self.store.unread('leads', '9100001', '9200010'))
        self.assertIn('Mixed Bag', [l['creator'] for l in r['leads']])
        return r

    def test_cli_one_off_list(self):
        self.saved_run_stops_at_static_rooms()
        code, out, err = run_cli(['leads', URL, '--comps', '9200002'])
        self.assertEqual(code, 0)
        self.assertIn('Comps searched: The Quiet Ward\n', out)
        self.assert_kept()
        r = self.resume_over_saved_comps()
        # The saved-comps run keeps the one-off comp's rows (R-OSS-8) and shows only its own comps.
        self.assertIn('9200002', {row['comp_appid'] for row in self.store.lead_rows('9100001')})
        self.assertNotIn('The Quiet Ward', {c for l in r['leads'] for c in l['comps_covered']})

    def test_edit_comps_remove_drops_rows_and_unread_ids(self):
        self.saved_run_stops_at_static_rooms()                       # Cellar Door rows, Static Rooms unread
        run_cli(['leads', URL, '--comps', '9200002'])                # a one-off comp's rows, untouched below
        code, out, err = run_cli(['edit-comps', URL, '--remove', '9200001', '9200010'])
        self.assertEqual(code, 0)
        comps = {row['comp_appid'] for row in self.store.lead_rows('9100001')}
        self.assertNotIn('9200001', comps)
        self.assertIn('9200002', comps)
        self.assertIsNone(self.store.unread('leads', '9100001', '9200010'))
        r = service.leads(self.store, URL)                           # the removed comps are no longer searched
        self.assertNotIn('9200001', [c['appid'] for c in r['comps']])
        self.assertNotIn('9200010', [c['appid'] for c in r['comps']])

    def test_mcp_one_off_list(self):
        self.saved_run_stops_at_static_rooms()
        res = call_tool('find_leads', {'steam_url': URL, 'comps': ['9200002']})
        self.assertFalse(res['isError'])
        sc = res['structuredContent']
        # The one-off result shows only its own comp's leads.
        self.assertEqual({c for l in sc['leads'] for c in l['comps_covered']}, {'The Quiet Ward'})
        self.assert_kept()
        # The export shows every stored lead row, each comp by name.
        out = service.export(self.store, URL, 'leads', os.path.join(self.home, 'leads.csv'))
        with open(out['path'], encoding='utf-8-sig') as f:
            text = f.read()
        self.assertIn('Cellar Door', text)
        self.assertIn('The Quiet Ward', text)
        self.assertNotIn('9200002', text)
        self.resume_over_saved_comps()


class LeadsTextOutput(helpers.StandinCase):
    """OSS1b-09: "Comps searched:" lists only the comps searched; the others get their own lines."""

    def test_partial_run(self):
        self.srv.fail_videos.add(2)
        code, out, err = run_cli(['leads', URL, '--comps', '9200001', '9200002', '9200010'])
        self.assertEqual(code, 1)
        self.assertIn('\nComps searched: Cellar Door\n', out)
        self.assertIn('\nStopped at: The Quiet Ward\n', out)
        self.assertIn('\nNot reached: Static Rooms\n', out)
        self.assertIn('gamecrowds: the leads search stopped at The Quiet Ward', err)
        self.assertIn('Kept: the results for Cellar Door', err)
        self.assertNotIn('..', err)

    def test_search_failure_has_no_doubled_full_stop(self):
        self.srv.fail.add(('"Fogbound"', 1))
        code, out, err = run_cli(['leads', URL, '--comps', '9200001', '9200003', '9200002'])
        self.assertEqual(code, 1)
        self.assertIn('\nComps searched: Cellar Door\n', out)
        self.assertIn('\nStopped at: Fogbound\n', out)
        self.assertIn('\nNot reached: The Quiet Ward\n', out)
        self.assertIn('quota is left. Kept: the results for Cellar Door', err)
        self.assertNotIn('..', err)

    def test_full_run(self):
        code, out, err = run_cli(['leads', URL, '--comps', '9200001', '9200002'])
        self.assertEqual(code, 0)
        self.assertIn('\nComps searched: Cellar Door, The Quiet Ward\n', out)
        self.assertNotIn('Stopped at:', out)
        self.assertNotIn('Not reached:', out)
        self.assertEqual(err, '')

    def test_resumed_comp_is_named(self):
        self.srv.fail_videos.add(2)
        run_cli(['leads', URL, '--comps', '9200001', '9200002'])
        self.srv.fail_videos.clear()
        code, out, err = run_cli(['leads', URL, '--comps', '9200001', '9200002'])
        self.assertEqual(code, 0)
        self.assertIn('\nComps searched: Cellar Door, The Quiet Ward (found by an earlier search, read now)\n', out)


class LeadsWording(helpers.StandinCase):
    """Item 11 (ruling R-OSS-1, confident copy): the leads text says what a lead is, with no "unverified" wording."""

    def test_note_cli_and_mcp_text(self):
        n = service.LEADS_NOTE
        self.assertTrue(n.startswith("Leads: creators whose videos name one of your comps. They're a starting list, and each "
                                     'comes with the videos that put them on the list, so watch one before you pitch.'))
        self.assertIn('scores comparable games by shared Steam tags and checks each video names the right game', n)       # R-OSS-3 sentence kept
        self.assertIn('BENCHMARK.md', n)
        code, out, err = run_cli(['leads', URL, '--comps', '9200001'])
        self.assertTrue(out.startswith('Creators who covered your comps.\nLeads: creators whose videos'))
        help_out = io.StringIO()
        with contextlib.redirect_stdout(help_out), self.assertRaises(SystemExit):
            cli.main(['--help'])
        self.assertIn('creators who covered your comps, a starting list to check before you pitch',
                      ' '.join(help_out.getvalue().split()))           # argparse wraps long help lines
        tool = next(t for t in mcp_server.TOOLS if t['name'] == 'find_leads')
        init = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})['result']['instructions']
        for text in (n, out, help_out.getvalue(), tool['description'], init):
            self.assertNotIn('nverified', text)

    def test_pitch_angles_note_has_no_semicolon(self):
        note = service.reviews('9200001', 5)['note']
        self.assertTrue(note.endswith('Summarize what players praise and complain about. GameCrowds makes no AI call.'))
        self.assertNotIn(';', note)


class RefreshNudge(helpers.StandinCase):
    """R-OSS-4: the nudge says how many stored videos are old and suggests a refresh, with no other reason given."""

    def test_status_and_notes(self):
        service.track(self.store, URL)
        self.store.db.execute('UPDATE videos SET fetched_at = ?', (OLD,))
        self.store.db.commit()
        st = service.status(self.store)
        # 9 stored videos; vidLH00008 was never returned, so a refresh can't renew it and it isn't counted.
        self.assertEqual(st['advice'], '8 stored videos were fetched over 23 days ago. Run gamecrowds refresh to keep '
                                       'them fresh.')
        due = service.list_coverage(self.store, URL)['refresh_due']
        self.assertEqual(due, '8 stored videos were fetched over 23 days ago: run gamecrowds refresh to keep them fresh')
        code, out, err = run_cli(['status'])
        self.assertIn('Videos stored: 9. 8 stored videos were fetched over 23 days ago. Run gamecrowds refresh to keep them '
                      'fresh.', out)

    def test_one_video_reads_as_one(self):
        service.track(self.store, URL)
        self.store.db.execute("UPDATE videos SET fetched_at = ? WHERE video_id = 'vidLH00001'", (OLD,))
        self.store.db.commit()
        self.assertEqual(service.status(self.store)['advice'], '1 stored video was fetched over 23 days ago. Run gamecrowds '
                                                               'refresh to keep it fresh.')


class NotReturnedKeepsLastKnown(helpers.StandinCase):
    """R-OSS-5: a video YouTube no longer returns keeps its last-known title and channel, marked not returned."""

    def test_refresh_keeps_title_and_channel(self):
        service.track(self.store, URL)
        service.decide(self.store, URL, 'vidLH00002', 'confirmed', 'full release', 'full playthrough', 'en')
        self.store.db.execute('UPDATE videos SET fetched_at = ?', (OLD,))
        self.store.db.commit()
        before = self.store.video('vidLH00002')
        gone = world.VIDEOS.pop('vidLH00002')
        try:
            r = service.refresh(self.store)
        finally:
            world.VIDEOS['vidLH00002'] = gone
        self.assertEqual(r['not_returned'], ['vidLH00002', 'vidLH00008'])
        after = self.store.video('vidLH00002')
        self.assertEqual(after['status'], 'not returned (deleted or private)')
        for k in ('title', 'channel_title', 'channel_id', 'published_at', 'fetched_at'):
            self.assertEqual(after[k], before[k], k)
        self.assertEqual(after['title'], 'Lantern Hollow Gameplay Walkthrough Part 1')
        self.assertEqual(after['channel_title'], 'Grim Gamer')
        cov = service.list_coverage(self.store, URL, ('confirmed',))['videos']
        self.assertEqual((cov[0]['title'], cov[0]['channel']), ('Lantern Hollow Gameplay Walkthrough Part 1', 'Grim Gamer'))
        # Only videos YouTube still returns are due a refresh.
        self.assertEqual(service.status(self.store)['videos_due_refresh'], 0)
        # Returned again: current values, status ok.
        service.refresh(self.store)
        self.assertEqual(self.store.video('vidLH00002')['status'], 'ok')
        self.assertNotEqual(self.store.video('vidLH00002')['fetched_at'], OLD)

    def test_new_id_not_returned_gets_a_row(self):
        b = youtube.Budget(5)
        youtube.videos(self.store, b, ['vidLH00008'])
        self.assertEqual(self.store.video('vidLH00008')['status'], 'not returned (deleted or private)')


class LeadLabels(helpers.StandinCase):
    """Ruling R-OSS-6: the result's label is "leads" and each lead's status is "lead", in JSON, MCP and the CSV."""

    def test_label_and_status(self):
        r = service.leads(self.store, URL, comp_ids=['9200001', '9200002'])
        self.assertEqual(r['label'], 'leads')
        self.assertEqual({l['status'] for l in r['leads']}, {'lead'})
        sc = call_tool('find_leads', {'steam_url': URL, 'comps': ['9200001', '9200002']})['structuredContent']
        self.assertEqual(sc['label'], 'leads')
        self.assertEqual({l['status'] for l in sc['leads']}, {'lead'})
        out = service.export(self.store, URL, 'leads', os.path.join(self.home, 'leads.csv'))
        with open(out['path'], encoding='utf-8-sig') as f:
            text = f.read()
        self.assertIn(',lead,', text)
        self.assertNotIn('nverified', text)


class NoSemicolonsInUserText(unittest.TestCase):
    """No semicolon in any string the tool can show a user (messages, help, notes, flags, MCP text), or in README.md
    and BENCHMARK.md. Allowed: docstrings, the SQL schema, and 'sep'.join(...) separators inside one data field
    (comp sources, the comps listed in one CSV cell). Also allow the exact machine IDF header and HTML entity grammar."""

    @staticmethod
    def idf_header_literals(tree):
        # Match the exact parser assignment and writer statement, not other uses of either string.
        parser = ast.parse(
            r'HEADER = re.compile(r"# library size N=([1-9][0-9]{0,4}) games; idf = ln\(N / df\); '
            r'unseen tag idf = ln\(N\) = ([0-9]{1,2}\.[0-9]{6})")'
        ).body[0]
        writer = ast.parse(
            r'stream.write(f"# library size N={n} games; idf = ln(N / df); unseen tag idf = ln(N) = {math.log(n):.6f}\n")'
        ).body[0]
        parser_shape, writer_shape = ast.dump(parser), ast.dump(writer)
        for statement in tree.body:
            if isinstance(statement, ast.Assign) and ast.dump(statement) == parser_shape:
                yield statement.value.args[0]
            if isinstance(statement, ast.FunctionDef) and statement.name == 'build_idf':
                for node in ast.walk(statement):
                    if isinstance(node, ast.Expr) and ast.dump(node) == writer_shape:
                        yield node.value.args[0].values[2]

    @staticmethod
    def dossier_entity_literals(tree):
        # Allow only the numeric HTML entity terminator in the Markdown encoder's exact return.
        pattern = ast.parse(
            r'return re.sub(r"[^A-Za-z0-9 \u0080-\U0010ffff]", lambda match: f"&#{ord(match[0])};", text)'
        ).body[0]
        for statement in tree.body:
            if not isinstance(statement, ast.FunctionDef) or statement.name != '_markdown':
                continue
            for helper in statement.body:
                if isinstance(helper, ast.FunctionDef) and helper.name == 'encode':
                    for node in helper.body:
                        if isinstance(node, ast.Return) and ast.dump(node) == ast.dump(pattern):
                            yield node.value.args[1].body.values[-1]

    def semicolon_violations(self, name, tree):
        machine_literals = {'idf.py': self.idf_header_literals, 'dossier.py': self.dossier_entity_literals}
        allowed = {id(node) for node in machine_literals[name](tree)} if name in machine_literals else set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    allowed.add(id(first.value))
            if isinstance(node, ast.Attribute) and node.attr == 'join' and isinstance(node.value, ast.Constant):
                allowed.add(id(node.value))
        return ['%s:%d %r' % (name, node.lineno, node.value[:80]) for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and ';' in node.value
                and id(node) not in allowed and 'CREATE TABLE' not in node.value]

    def test_package_strings(self):
        src = os.path.join(helpers.SRC, 'gamecrowds')
        found = []
        for name in sorted(f for f in os.listdir(src) if f.endswith('.py')):
            with open(os.path.join(src, name), encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
            found.extend(self.semicolon_violations(name, tree))
        self.assertEqual(found, [])

    def test_idf_user_messages_still_reject_semicolons(self):
        with open(os.path.join(helpers.SRC, 'gamecrowds', 'idf.py'), encoding='utf-8') as fh:
            source = fh.read()
        for message in ('Set local tag weights; then retry.', ' games; idf = ln(N / df); unseen tag idf = ln(N) = '):
            with self.subTest(message=message):
                tree = ast.parse(source + '\nprint(%r)\n' % message)
                self.assertEqual(self.semicolon_violations('idf.py', tree),
                                 ['idf.py:%d %r' % (tree.body[-1].lineno, message)])

    def test_dossier_user_messages_still_reject_semicolons(self):
        with open(os.path.join(helpers.SRC, 'gamecrowds', 'dossier.py'), encoding='utf-8') as fh:
            source = fh.read()
        for snippet, literal in (
            ('print("Check the evidence; then retry.")', 'Check the evidence; then retry.'),
            ('print(";")', ';'),
            ('print(f"&#{ord(match[0])};")', ';'),
        ):
            with self.subTest(snippet=snippet):
                tree = ast.parse(source + '\n' + snippet + '\n')
                self.assertEqual(self.semicolon_violations('dossier.py', tree),
                                 ['dossier.py:%d %r' % (tree.body[-1].lineno, literal)])

    def test_readme_and_benchmark(self):
        for name in ('README.md', 'BENCHMARK.md'):
            with open(os.path.join(os.path.dirname(helpers.HERE), name), encoding='utf-8') as fh:
                self.assertNotIn(';', fh.read(), name)


ROUND3_SCHEMA = """
CREATE TABLE steam_items (appid TEXT PRIMARY KEY, item TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE tag_names (tagid INTEGER PRIMARY KEY, name TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE comp_sets (target_appid TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE comp_edits (target_appid TEXT NOT NULL, appid TEXT NOT NULL, action TEXT NOT NULL,
    created_at TEXT NOT NULL, PRIMARY KEY (target_appid, appid));
CREATE TABLE videos (video_id TEXT PRIMARY KEY, channel_id TEXT, channel_title TEXT, title TEXT,
    published_at TEXT, fetched_at TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE coverage (game_appid TEXT NOT NULL, video_id TEXT NOT NULL, rule TEXT NOT NULL,
    detail TEXT, flag TEXT, status TEXT NOT NULL, stage TEXT, format TEXT, language TEXT, note TEXT,
    found_at TEXT NOT NULL, decided_at TEXT, PRIMARY KEY (game_appid, video_id));
CREATE TABLE lead_rows (target_appid TEXT NOT NULL, comp_appid TEXT NOT NULL, video_id TEXT NOT NULL,
    rule TEXT NOT NULL, found_at TEXT NOT NULL, PRIMARY KEY (target_appid, comp_appid, video_id));
CREATE TABLE exports (path TEXT PRIMARY KEY, written_at TEXT NOT NULL);
CREATE TABLE api_calls (n INTEGER PRIMARY KEY AUTOINCREMENT, timestamp_utc TEXT NOT NULL,
    endpoint TEXT NOT NULL, sent TEXT NOT NULL, units INTEGER NOT NULL, result TEXT NOT NULL);
"""


class OldDataFileOpens(unittest.TestCase):
    """The table for unread search ids is added to a round-3 data file on open, and every existing row stays."""

    def test_round3_file(self):
        tmp = tempfile.mkdtemp(prefix='gamecrowds-test-')
        try:
            path = os.path.join(tmp, 'gamecrowds.sqlite3')
            db = sqlite3.connect(path)
            db.executescript(ROUND3_SCHEMA)
            db.execute("INSERT INTO videos VALUES ('vidOLD', 'UCold', 'Old Channel', 'Old title', ?, ?, 'ok')", (OLD, OLD))
            db.execute("INSERT INTO coverage (game_appid, video_id, rule, status, stage, format, language, found_at) "
                       "VALUES ('9100001', 'vidOLD', 'steam link', 'confirmed', 'demo', 'first look', 'en', ?)", (OLD,))
            db.execute("INSERT INTO api_calls (timestamp_utc, endpoint, sent, units, result) VALUES (?, 'search', 'q=x', 100, 'ok')", (OLD,))
            db.commit()
            db.close()
            s = Store(path)
            try:
                tables = {r[0] for r in s.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                self.assertIn('unread_ids', tables)
                self.assertEqual(s.video('vidOLD')['title'], 'Old title')
                self.assertEqual(s.coverage('9100001')[0]['stage'], 'demo')
                self.assertEqual(len(s.calls()), 1)
                s.keep_unread('track', '9100001', '', '"x"', ['a', 'b'])
                self.assertEqual(s.unread('track', '9100001')['video_ids'], ['a', 'b'])
            finally:
                s.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TwoQuotaBuckets(helpers.StandinCase):
    """Ruling R-OSS-7, from Google's quota page: search.list has its own daily bucket of 100 calls, each counting 1,
    and every other call draws units from the daily pool of 10,000."""

    def test_old_log_rows_read_as_one_search(self):
        # A data file written before the two buckets: no bucket column, and a search logged as 100 units today.
        self.store.close()
        path = os.path.join(self.home, 'gamecrowds.sqlite3')
        os.remove(path)
        db = sqlite3.connect(path)
        db.executescript(ROUND3_SCHEMA)
        today = youtube.quota_day_start()
        db.execute("INSERT INTO api_calls (timestamp_utc, endpoint, sent, units, result) VALUES (?, 'search', 'q=x', 100, 'ok')", (today,))
        db.execute("INSERT INTO api_calls (timestamp_utc, endpoint, sent, units, result) VALUES (?, 'videos', 'id=v', 1, 'ok')", (today,))
        db.commit()
        db.close()
        self.store = Store()
        raw = self.store.db.execute('SELECT units, bucket FROM api_calls ORDER BY n').fetchall()
        self.assertEqual([tuple(r) for r in raw], [(100, None), (1, None)])        # the rows are kept as they were
        self.assertEqual([(c['endpoint'], c['bucket'], c['cost']) for c in self.store.calls()],
                         [('search', 'searches', 1), ('videos', 'units', 1)])
        self.assertEqual((self.store.searches_since(today), self.store.units_since(today)), (1, 1))
        st = service.status(self.store)
        self.assertEqual((st['searches_today'], st['units_today']), (1, 1))
        # The guard counts the old search as 1 of the day's searches, not as 100 units.
        os.environ['GAMECROWDS_DAILY_SEARCHES'] = '2'
        r = service.track(self.store, URL)
        self.assertEqual((r['searches_spent'], r['units_spent']), (1, 1))
        with self.assertRaises(youtube.YouTubeError) as e:
            service.track(self.store, URL)
        self.assertIn('Left today: 0 searches of the daily 2', str(e.exception))

    def test_new_rows_record_their_bucket(self):
        service.track(self.store, URL)
        raw = self.store.db.execute('SELECT endpoint, units, bucket FROM api_calls ORDER BY n').fetchall()
        self.assertEqual([tuple(r) for r in raw], [('search', 1, 'searches'), ('videos', 1, 'units')])

    def test_status_and_quota_status_report_both(self):
        service.track(self.store, URL, pages=2)
        code, out, err = run_cli(['status'])
        self.assertIn('Searches used today: 2 of 100\nUnits used today: 1 of 10000\n', out)
        sc = call_tool('quota_status', {})['structuredContent']
        self.assertEqual((sc['searches_today'], sc['daily_searches'], sc['units_today'], sc['daily_units']), (2, 100, 1, 10000))
        code, out, err = run_cli(['leads', URL, '--comps', '9200001', '9200002'])
        self.assertIn('\n2 searches, 3 units spent. Export them', out)
        code, out, err = run_cli(['refresh'])
        self.assertIn('(0 searches, 1 unit). YouTube no longer returns 1 of them.\n', out)    # vidLH00008


if __name__ == '__main__':
    unittest.main()
