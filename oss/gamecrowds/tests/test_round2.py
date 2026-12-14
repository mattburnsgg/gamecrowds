"""Round 2 review fixes. One test class per item."""
import csv
import datetime
import io
import json
import os
import re

import helpers
import world
from gamecrowds import mcp_server, service, steam, youtube

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'
EMAIL = re.compile(rb'[\w.+-]+@[\w-]+\.[\w.-]+')


def call(name, args):
    return mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})


def is_error(r):
    return r.get('result', {}).get('isError') is True


class Item1ExportByName(helpers.StandinCase):
    """OSS1a-01, OSS1b-03: the MCP export writes only a plain file name inside the exports folder."""

    def setUp(self):
        super().setUp()
        service.track(self.store, URL)
        self.exports = os.path.join(self.home, 'exports')

    def test_paths_and_traversal_refused(self):
        for bad in ('../evil.csv', '..\\evil.csv', 'sub/x.csv', 'C:\\Windows\\x.csv', '/etc/x.csv', '.hidden', 'NUL', 'con.csv', ''):
            r = call('export_csv', {'steam_url': URL, 'kind': 'coverage', 'name': bad})
            self.assertTrue(is_error(r), bad)
        self.assertFalse(os.path.exists(os.path.join(self.home, 'evil.csv')))

    def test_plain_name_goes_in_exports_with_csv_extension(self):
        r = call('export_csv', {'steam_url': URL, 'kind': 'coverage', 'name': 'my list'})
        self.assertFalse(is_error(r))
        path = r['result']['structuredContent']['path']
        self.assertEqual(os.path.normcase(path), os.path.normcase(os.path.realpath(os.path.join(self.exports, 'my list.csv'))))
        r = call('export_csv', {'steam_url': URL, 'kind': 'coverage', 'name': 'my list.csv'})   # its own earlier export: allowed
        self.assertFalse(is_error(r))

    def test_never_overwrites_a_file_it_did_not_write(self):
        os.makedirs(self.exports, exist_ok=True)
        mine = os.path.join(self.exports, 'notes.csv')
        with open(mine, 'w', encoding='utf-8') as f:
            f.write('my own notes')
        r = call('export_csv', {'steam_url': URL, 'kind': 'coverage', 'name': 'notes.csv'})
        self.assertTrue(is_error(r))
        with open(mine, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'my own notes')

    def test_default_name(self):
        r = call('export_csv', {'steam_url': URL, 'kind': 'coverage'})
        self.assertTrue(r['result']['structuredContent']['path'].endswith('coverage-9100001.csv'))

    def test_path_argument_is_gone(self):
        self.assertTrue(is_error(call('export_csv', {'steam_url': URL, 'kind': 'coverage', 'path': 'C:/x.csv'})))


class Item2EmailsInTitles(helpers.StandinCase):
    """OSS1a-02, OSS1b-02: email-shaped strings in titles and channel names are masked before storing."""

    def test_hostile_video(self):
        recs, _ = youtube.videos(self.store, youtube.Budget(1), ['vidHOST0001'])
        self.assertEqual(recs['vidHOST0001']['title'], 'Lantern Hollow gameplay | business: [email removed]')
        self.assertEqual(recs['vidHOST0001']['channel_title'], '[email removed]')
        self.store.close()
        self.assertIsNone(EMAIL.search(helpers.all_bytes(self.home)))
        from gamecrowds.store import Store
        self.store = Store()
        self.assertEqual(self.store.video('vidHOST0001')['channel_title'], '[email removed]')


class Item3Utf8Stdin(helpers.StandinCase):
    """OSS1a-04, OSS1b-04: the server decodes its input as UTF-8 bytes, whatever the console code page."""

    def test_bytes_stream(self):
        req = {'jsonrpc': '2.0', 'id': 'requête-é-日本', 'method': 'ping'}
        out = io.BytesIO()
        out_text = io.StringIO()
        mcp_server.serve(io.BytesIO(json.dumps(req, ensure_ascii=False).encode('utf-8') + b'\n'), out_text)
        self.assertEqual(json.loads(out_text.getvalue())['id'], 'requête-é-日本')
        del out

    def test_bad_utf8_is_a_parse_error(self):
        out = io.StringIO()
        mcp_server.serve(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping","x":"\xff\xfe"}\n'), out)
        self.assertEqual(json.loads(out.getvalue())['error']['code'], -32700)


class Item4DeepNesting(helpers.StandinCase):
    """OSS1b-01: 100,000 nested brackets get -32700, and the server keeps answering."""

    def test_nested(self):
        deep = '[' * 100000 + ']' * 100000
        lines = deep + '\n' + json.dumps({'jsonrpc': '2.0', 'id': 7, 'method': 'ping'}) + '\n'
        out = io.StringIO()
        mcp_server.serve(io.StringIO(lines), out)
        resps = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(resps[0]['error']['code'], -32700)
        self.assertEqual(resps[1], {'jsonrpc': '2.0', 'id': 7, 'result': {}})

    def test_nested_object(self):
        deep = '{"a":' * 100000 + '1' + '}' * 100000
        out = io.StringIO()
        mcp_server.serve(io.StringIO(deep + '\n'), out)
        self.assertEqual(json.loads(out.getvalue())['error']['code'], -32700)


class Item5QuotaDay(helpers.StandinCase):
    """OSS1a-05: the quota day starts at midnight US Pacific time, in winter and in summer."""

    def at(self, *a):
        return youtube.quota_day_start(datetime.datetime(*a, tzinfo=datetime.timezone.utc))

    def test_winter(self):
        self.assertEqual(self.at(2026, 12, 5, 7, 59), '2026-12-04T08:00:00Z')
        self.assertEqual(self.at(2026, 12, 5, 8, 0), '2026-12-05T08:00:00Z')

    def test_summer(self):
        self.assertEqual(self.at(2026, 7, 1, 6, 59), '2026-06-30T07:00:00Z')
        self.assertEqual(self.at(2026, 7, 1, 7, 0), '2026-07-01T07:00:00Z')

    def test_dst_starts_second_sunday_in_march(self):
        # 2026-03-08 is the second Sunday. Its midnight is still PST (08:00 UTC); the next midnight is PDT.
        self.assertEqual(self.at(2026, 3, 8, 12, 0), '2026-03-08T08:00:00Z')
        self.assertEqual(self.at(2026, 3, 9, 6, 59), '2026-03-08T08:00:00Z')
        self.assertEqual(self.at(2026, 3, 9, 7, 0), '2026-03-09T07:00:00Z')
        self.assertEqual(self.at(2026, 3, 7, 12, 0), '2026-03-07T08:00:00Z')

    def test_dst_ends_first_sunday_in_november(self):
        # 2026-11-01 is the first Sunday. Its midnight is still PDT (07:00 UTC); the next midnight is PST.
        self.assertEqual(self.at(2026, 11, 1, 12, 0), '2026-11-01T07:00:00Z')
        self.assertEqual(self.at(2026, 11, 2, 7, 59), '2026-11-01T07:00:00Z')
        self.assertEqual(self.at(2026, 11, 2, 8, 0), '2026-11-02T08:00:00Z')

    def test_other_years(self):
        self.assertEqual(self.at(2027, 3, 14, 12, 0), '2027-03-14T08:00:00Z')    # 2027: second Sunday is 14 March
        self.assertEqual(self.at(2027, 3, 15, 12, 0), '2027-03-15T07:00:00Z')
        self.assertEqual(self.at(2027, 11, 7, 12, 0), '2027-11-07T07:00:00Z')    # 2027: first Sunday is 7 November


class Item6TrackNote(helpers.StandinCase):
    """OSS1a-06, OSS1b-06: the tracker's result carries the data note."""

    def test_note(self):
        self.assertEqual(service.track(self.store, URL)['note'], service.DATA_NOTE)


class Item7NoUnitsLost(helpers.StandinCase):
    """OSS1b-05: a command whose whole cost does not fit is refused before its first call."""

    def test_budget_too_small_for_two_pages(self):
        with self.assertRaises(youtube.YouTubeError) as e:
            service.track(self.store, URL, pages=2, budget=1)
        self.assertIn('needs up to 2 units and its budget is 1', str(e.exception))
        self.assertEqual(self.youtube_requests(), [])

    def test_daily_searches_too_few_for_leads(self):
        os.environ['GAMECROWDS_DAILY_SEARCHES'] = '4'          # R-OSS-7: search.list has its own daily bucket
        service.find_comps(self.store, URL)
        with self.assertRaises(youtube.YouTubeError) as e:
            service.leads(self.store, URL)
        self.assertIn('needs up to 5 searches and 5 units. Left today: 4 searches of the daily 4', str(e.exception))
        self.assertEqual(self.youtube_requests(), [])
        self.assertEqual(self.store.calls(), [])

    def test_daily_units_too_few_for_leads(self):
        os.environ['GAMECROWDS_DAILY_UNITS'] = '4'
        service.find_comps(self.store, URL)
        with self.assertRaises(youtube.YouTubeError) as e:
            service.leads(self.store, URL)
        self.assertIn('4 units of the daily 4', str(e.exception))
        self.assertEqual(self.youtube_requests(), [])

    def test_fits_exactly(self):
        os.environ['GAMECROWDS_DAILY_SEARCHES'] = '2'
        os.environ['GAMECROWDS_DAILY_UNITS'] = '2'
        r = service.track(self.store, URL, pages=2)
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 1))


class Item8RecallNote(helpers.StandinCase):
    """OSS1a-03, then OSS1c-10 (round 5): the note points to BENCHMARK.md for how the matching performs, and quotes no
    test or figure, so it never dates and puts no figure up front."""

    def test_note(self):
        n = service.LEADS_NOTE
        self.assertTrue(n.endswith('This lead search scores comparable games by shared Steam tags and checks each video '
                                   'names the right game, using YouTube results from your own key. To see how the matching '
                                   'performs on real games, read BENCHMARK.md in the GameCrowds repository.'))
        for jargon in ('v6', 'C1', 'comp rules'):
            self.assertNotIn(jargon, n)
        for gone in ('test 4', '5 of 136', 'December', 'latest', 'DECISIONS', 'test 3', '1 of 105', 'five or six'):
            self.assertNotIn(gone, n)


class Item9MatchedOn(helpers.StandinCase):
    """R-OSS-2: every hit says what it matched on, in the MCP result, the CLI and the CSV."""

    def test_mcp_and_csv(self):
        service.track(self.store, URL)
        vids = {v['video_id']: v for v in service.list_coverage(self.store, URL, ('unconfirmed',))['videos']}
        self.assertEqual(vids['vidLH00001']['matched_on'], 'Steam link in the description')
        self.assertEqual(vids['vidLH00002']['matched_on'], 'title, and it passed the game-name check')
        out = service.export(self.store, URL, 'coverage', os.path.join(self.home, 'c.csv'))
        with open(out['path'], encoding='utf-8-sig', newline='') as f:
            rows = {r['video_url']: r for r in csv.DictReader(f)}
        self.assertEqual(rows['https://www.youtube.com/watch?v=vidLH00001']['matched_on'], 'Steam link in the description')
        r = service.leads(self.store, URL, comp_ids=['9200002'])
        grim = next(l for l in r['leads'] if l['creator'] == 'Grim Gamer')
        self.assertEqual(grim['proofs'][0]['matched_on'], 'Steam link in the description')
        out = service.export(self.store, URL, 'leads', os.path.join(self.home, 'l.csv'))
        with open(out['path'], encoding='utf-8-sig', newline='') as f:
            rows = {r['creator']: r for r in csv.DictReader(f)}
        self.assertEqual(rows['Grim Gamer']['matched_on'], 'Steam link in the description')
        self.assertEqual(rows['Night Owl Plays']['matched_on'], 'title, and it passed the game-name check')

    def test_cli(self):
        import contextlib
        from gamecrowds import cli
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(['track', URL]), 0)
        self.assertIn('matched on: Steam link in the description', buf.getvalue())
        self.assertIn('matched on: title, and it passed the game-name check', buf.getvalue())


class Item10Validation(helpers.StandinCase):
    """Reviewer notes: argument types and values are checked, and failures are tool errors, not -32603."""

    def test_bad_arguments_are_tool_errors(self):
        cases = [
            ('find_comps', {'steam_url': URL, 'candidates': '9200011'}),            # string where a list is expected
            ('find_comps', {'steam_url': URL, 'candidates': [9200011]}),            # number inside the list
            ('find_comps', {'steam_url': URL, 'candidates': [str(i) for i in range(51)]}),
            ('find_comps', {'steam_url': URL, 'named': [str(i) for i in range(11)]}),
            ('find_leads', {'steam_url': URL, 'comps': [str(i) for i in range(11)]}),
            ('find_comps', {'steam_url': 123}),
            ('find_comps', {'steam_url': 'https://evil.example/store.steampowered.com/app/9100001'}),
            ('find_comps', {'steam_url': 'x https://store.steampowered.com/app/9100001'}),
            ('find_comps', {'steam_url': '\u0663\u0664\u0665'}),                     # Arabic-Indic digits
            ('find_comps', {}),
            ('find_comps', {'steam_url': URL, 'surprise': 1}),
            ('list_coverage', {'steam_url': URL, 'status': 'everything'}),
            ('track_coverage', {'steam_url': URL, 'order': 'random'}),
            ('track_coverage', {'steam_url': URL, 'pages': '2'}),
            ('track_coverage', {'steam_url': URL, 'pages': 9}),
            ('comp_reviews', {'app': '9200001', 'review_type': 'mixed'}),
            ('comp_reviews', {'app': '9200001', 'count': True}),
            ('export_csv', {'steam_url': URL, 'kind': 'everything'}),
        ]
        for name, args in cases:
            r = call(name, args)
            self.assertTrue(is_error(r), (name, args, r))
        self.assertEqual(self.youtube_requests(), [])

    def test_arguments_not_an_object(self):
        r = call('find_comps', ['not', 'an', 'object'])
        self.assertTrue(is_error(r))
        r = mcp_server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': ['x']})
        self.assertEqual(r['error']['code'], -32602)

    def test_url_forms(self):
        self.assertEqual(steam.parse_app_id('https://store.steampowered.com/app/9100001/Lantern_Hollow/?l=en'), '9100001')
        self.assertEqual(steam.parse_app_id('store.steampowered.com/app/9100001'), '9100001')
        self.assertEqual(steam.parse_app_id(' 9100001 '), '9100001')
        for bad in ('9100001x', '', 'app/9100001', 'https://store.steampowered.com.evil/app/1'):
            with self.assertRaises(steam.SteamError):
                steam.parse_app_id(bad)


class Item13VideoLinks(helpers.StandinCase):
    """OSS1c-03: confirm and reject take a full YouTube link as well as an id."""

    def test_links(self):
        service.track(self.store, URL)
        service.decide(self.store, URL, 'https://www.youtube.com/watch?v=vidLH00002&t=30s', 'confirmed', 'full release', 'review', 'en')
        service.decide(self.store, URL, 'https://youtu.be/vidLH00007?si=abc', 'rejected')
        service.decide(self.store, URL, 'youtube.com/shorts/vidLH00009', 'rejected')
        st = {v['video_id']: v['status'] for v in service.list_coverage(self.store, URL)['videos']}
        self.assertEqual((st['vidLH00002'], st['vidLH00007'], st['vidLH00009']), ('confirmed', 'rejected', 'rejected'))
        with self.assertRaises(ValueError) as e:
            service.decide(self.store, URL, 'https://example.com/watch?v=x', 'rejected')
        self.assertIn('not a YouTube video link', str(e.exception))
        with self.assertRaises(ValueError) as e:
            service.decide(self.store, URL, 'https://www.youtube.com/watch?v=unknownId1', 'rejected')
        self.assertIn('Check the link', str(e.exception))
