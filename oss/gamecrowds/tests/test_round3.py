"""Round 3 review fixes: no units thrown away when a run stops
part-way (OSS1b-07), and the leads note cites a file that ships (R2-01)."""
import contextlib
import io
import os

import helpers
from gamecrowds import cli, mcp_server, service, steam

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'
HERE = os.path.dirname(os.path.abspath(__file__))


class LeadsStoppedPartWay(helpers.StandinCase):
    """OSS1b-07: comps resolved before the first YouTube call; each comp's rows saved as it finishes."""

    def test_api_error_mid_run_keeps_earlier_comps(self):
        self.srv.fail.add(('"Fogbound"', 1))
        r = service.leads(self.store, URL, comp_ids=['9200001', '9200003', '9200002'])
        self.assertIn('stopped at Fogbound', r['error'])
        self.assertIn('HTTP 503', r['error'])
        self.assertEqual(r['comps_searched'], ['9200001'])
        self.assertEqual([l['creator'] for l in r['leads']], ['Night Owl Plays'])     # from Cellar Door, kept
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 1))     # Cellar Door's search and read, Fogbound's failed search
        saved = {row['comp_appid'] for row in self.store.lead_rows('9100001')}
        self.assertEqual(saved, {'9200001'})
        # The Quiet Ward, after the failure, was never searched.
        self.assertNotIn('"The Quiet Ward"', [q.get('q') for p, q in self.youtube_requests()])

    def test_rerun_after_failure_completes(self):
        self.srv.fail.add(('"Fogbound"', 1))
        service.leads(self.store, URL, comp_ids=['9200001', '9200003', '9200002'])
        self.srv.fail.clear()
        r = service.leads(self.store, URL, comp_ids=['9200001', '9200003', '9200002'])
        self.assertIsNone(r['error'])
        self.assertEqual(r['comps_searched'], ['9200001', '9200003', '9200002'])
        self.assertEqual([l['creator'] for l in r['leads']], ['Night Owl Plays', 'Grim Gamer'])

    def test_bad_comp_spends_nothing(self):
        with self.assertRaises(steam.SteamError):
            service.leads(self.store, URL, comp_ids=['9200001', '9999999'])      # Steam has no item 9999999
        self.assertEqual(self.youtube_requests(), [])
        self.assertEqual(self.store.calls(), [])

    def test_cli_and_mcp_report_the_partial_result(self):
        self.srv.fail.add(('"Fogbound"', 1))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(['leads', URL, '--comps', '9200001', '9200003'])
        self.assertEqual(code, 1)
        self.assertIn('Night Owl Plays', out.getvalue())
        self.assertIn('stopped at Fogbound', err.getvalue())
        r = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                               'params': {'name': 'find_leads', 'arguments': {'steam_url': URL, 'comps': ['9200001', '9200003']}}})
        self.assertTrue(r['result']['isError'])
        self.assertEqual([l['creator'] for l in r['result']['structuredContent']['leads']], ['Night Owl Plays'])


class TrackStoppedPartWay(helpers.StandinCase):
    """OSS1b-07: when a later search page fails, the earlier pages' videos are still checked and saved."""

    def test_page_two_fails(self):
        self.srv.fail.add(('"Lantern Hollow"', 2))
        r = service.track(self.store, URL, pages=2)
        self.assertIn('search page 2 failed', r['error'])
        self.assertEqual(r['counts'], {'returned': 9, 'candidate': 4, 'filtered': 3, 'skipped': 2})
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 1))
        self.assertEqual(len(service.list_coverage(self.store, URL, ('unconfirmed',))['videos']), 4)

    def test_page_one_fails_is_a_plain_error(self):
        self.srv.fail.add(('"Lantern Hollow"', 1))
        from gamecrowds import youtube
        with self.assertRaises(youtube.YouTubeError):
            service.track(self.store, URL)

    def test_cli_exit_code(self):
        self.srv.fail.add(('"Lantern Hollow"', 2))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(['track', URL, '--pages', '2']), 1)
        self.assertIn('9 videos returned', out.getvalue())
        self.assertIn('stopped part-way', err.getvalue())


class NoteCitesAShippedFile(helpers.StandinCase):
    """R2-01: the leads note cites BENCHMARK.md, which ships beside the code, and states what the search does."""

    def test_note(self):
        self.assertIn('BENCHMARK.md', service.LEADS_NOTE)
        self.assertNotIn('docs/', service.LEADS_NOTE)
        self.assertIn('scores comparable games by shared Steam tags and checks each video names the right game', service.LEADS_NOTE)
        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(HERE), 'BENCHMARK.md')))

    def test_steam_comment_points_at_no_unshipped_file(self):
        with open(os.path.join(helpers.SRC, 'gamecrowds', 'steam.py'), encoding='utf-8') as f:
            self.assertNotIn('docs/OSS-STEP1-DESIGN.md', f.read())
