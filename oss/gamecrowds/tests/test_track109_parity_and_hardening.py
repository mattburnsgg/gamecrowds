"""Track 109A tests: bug fixes, HTTP/URL/secret hardening, Windows reliability, and hosted Track 103/105/107A parity."""
import contextlib
import csv
import errno
import http.client
import io
import json
import os
from pathlib import Path
import re
import runpy
import stat
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request

import helpers
import world
from gamecrowds import (
    bluesky,
    cli,
    config,
    dataforseo,
    devchan,
    dossier_service,
    dossier_sources,
    dossier_store,
    dossier_transport,
    idf,
    matching,
    names,
    service,
    steam,
    youtube,
    youtube_rss,
)

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'
ROOT = Path(__file__).resolve().parents[1]
EMAIL_RE = re.compile(rb'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}')


def _mock_http_response(payload_bytes):
    resp = mock.MagicMock()
    resp.read.return_value = payload_bytes
    resp.length = None
    resp.__enter__ = mock.Mock(return_value=resp)
    resp.__exit__ = mock.Mock(return_value=False)
    return resp


def _http_error(code, reason='Error'):
    return urllib.error.HTTPError('https://api.example.invalid/', code, reason, {}, io.BytesIO(b''))


class QuickBugFixesTests(helpers.StandinCase):
    def test_comp_linked_lead_kept_even_when_title_contains_target(self):
        before = world.VIDEOS['vidCD00001']
        world.VIDEOS['vidCD00001'] = world.video(
            'vidCD00001',
            'Lantern Hollow fans should play Cellar Door',
            'UCtestaaaa',
            'Night Owl Plays',
            '2026-04-10T12:00:00Z',
            'Watch Cellar Door here: https://store.steampowered.com/app/9200001/',
        )
        try:
            r = service.leads(self.store, URL, comp_ids=['9200001'])
        finally:
            world.VIDEOS['vidCD00001'] = before
        creators = {lead['creator'] for lead in r['leads']}
        self.assertIn('Night Owl Plays', creators)

    def test_video_linking_target_is_still_excluded_from_leads(self):
        before = world.VIDEOS['vidCD00001']
        world.VIDEOS['vidCD00001'] = world.video(
            'vidCD00001',
            'Cellar Door full playthrough',
            'UCtestaaaa',
            'Night Owl Plays',
            '2026-04-10T12:00:00Z',
            'Compare with https://store.steampowered.com/app/9200001/ and https://store.steampowered.com/app/9100001/',
        )
        try:
            r = service.leads(self.store, URL, comp_ids=['9200001'])
        finally:
            world.VIDEOS['vidCD00001'] = before
        self.assertEqual(r['leads'], [])
        self.assertEqual(r['filtered_videos'], 3)  # vidCD00001 (links target) + vidCD00002 (devchan) + vidCD00003 (C1 comparison)

    def test_names_generic_includes_six_umbrella_tags(self):
        for tag in ('Simulation', 'Strategy', 'RPG', 'Co-op', 'Open World', 'Full controller support'):
            self.assertIn(tag, names.GENERIC)

    def test_dataforseo_youtube_relevance_uses_whole_words(self):
        self.assertFalse(dataforseo.is_relevant_youtube_video('Forward Into Battle Gameplay', 'War'))
        self.assertTrue(dataforseo.is_relevant_youtube_video('Art of War Review', 'War'))
        self.assertFalse(dataforseo.is_relevant_youtube_video('Some Video', ''))


class SecurityAndScrubbingTests(helpers.StandinCase):
    def test_config_base_url_validation(self):
        bad_urls = (
            'file:///C:/Windows/win.ini',
            'ftp://example.com/feed',
            'http://api.example.com/steam/',
            'https://user:pass@api.example.com/steam/',
            'https://api.example.com/steam/#frag',
            'https://api.example.com/steam/?q=1',
            'https://api.example.com/with space/',
            'https://api.example.com/\x07bad/',
        )
        for url in bad_urls:
            with self.subTest(url=url):
                with mock.patch.dict(os.environ, {'GAMECROWDS_STEAM_BASE': url}):
                    with self.assertRaises(ValueError):
                        config.steam_base()
        with mock.patch.object(os.environ, 'get', return_value='https://api.example.com/\x00bad/'):
            with self.assertRaises(ValueError):
                config.steam_base()
        for url, expected in (
            ('http://127.0.0.1:8080/steam', 'http://127.0.0.1:8080/steam/'),
            ('http://localhost:9000/yt/', 'http://localhost:9000/yt/'),
            ('http://[::1]:7000/api', 'http://[::1]:7000/api/'),
            ('https://api.example.com/v1', 'https://api.example.com/v1/'),
        ):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': url}):
                self.assertEqual(config.bluesky_base(), expected)
        with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'https://www.youtube.com/feeds/videos.xml'}):
            self.assertEqual(config.youtube_rss_base(), 'https://www.youtube.com/feeds/videos.xml')

    def test_http_openers_disallow_file_and_ftp_handlers(self):
        for redirect_cls in (
            config.NoRedirect,
            youtube._NoRedirect,
            steam._NoRedirect,
            bluesky._NoRedirect,
            youtube_rss._NoRedirect,
            dataforseo._NoRedirect,
            dossier_transport._NoRedirect,
        ):
            opener = config.http_opener(redirect_cls)
            handler_names = {type(h).__name__ for h in opener.handlers}
            self.assertNotIn('FileHandler', handler_names)
            self.assertNotIn('FTPHandler', handler_names)
            self.assertNotIn('DataHandler', handler_names)
            with self.assertRaises(urllib.error.URLError):
                opener.open('file:///nonexistent.txt', timeout=1)

    def test_claude_desktop_wrapper_strips_paid_and_live_settings(self):
        main_path = ROOT / 'integrations' / 'claude-desktop' / 'server' / 'main.py'
        mod = runpy.run_path(str(main_path))
        seen = {}

        def fake_serve():
            seen.update({k: os.environ.get(k) for k in mod['DISABLED_SETTINGS']})
            return 0

        injected = {
            'GAMECROWDS_ENABLE_DOSSIER_LIVE': '1',
            'GAMECROWDS_ENABLE_PAID_LIVE': '1',
            'DATAFORSEO_API_KEY': 'secret-b64',
            'DATAFORSEO_LOGIN': 'secret-user',
            'DATAFORSEO_PASSWORD': 'secret-password',
        }
        with mock.patch.dict(os.environ, injected), mock.patch('gamecrowds.mcp_server.serve', side_effect=fake_serve):
            rc = mod['main']()
        self.assertEqual(rc, 0)
        for name in mod['DISABLED_SETTINGS']:
            self.assertIsNone(seen[name], name)

    def test_dataforseo_scrubs_secrets_and_control_chars(self):
        resp = {
            'status_code': 20000, 'tasks_count': 1, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'status_code': 20000, 'result': [{'items': [
                {
                    'type': 'video',
                    'title': 'Review\x00 mykey-999 \x1bGame dev@example.com',
                    'url': 'https://www.youtube.com/watch?v=abc&leak=mykey-999',
                    'channel': 'Chan\x9f mylogin',
                    'description': 'Desc mypass\x07',
                    'views_count': 42,
                },
                {
                    'type': 'organic',
                    'title': 'Organic\x00 mykey-999',
                    'url': 'https://example.com/ok',
                    'description': 'Try mypass contact@example.com',
                },
            ]}]}],
        }
        env = {'DATAFORSEO_API_KEY': 'mykey-999', 'DATAFORSEO_LOGIN': 'mylogin', 'DATAFORSEO_PASSWORD': 'mypass'}
        with mock.patch.dict(os.environ, env), mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            yt = dataforseo.youtube_serp('review', allowed=True)
            gg = dataforseo.google_serp('review', allowed=True)
        self.assertEqual(yt['videos'], [])  # URL echoed secret so link_and_domain rejected it
        self.assertEqual(len(gg['results']), 1)
        row = gg['results'][0]
        self.assertNotIn('mykey-999', row['title'])
        self.assertNotIn('mypass', row['description'])
        self.assertNotIn('\x00', row['title'])
        self.assertNotIn('contact@example.com', row['description'])

    def test_steam_news_tightens_url_and_strips_controls(self):
        payload = {'appnews': {'newsitems': [
            {'gid': '1', 'title': 'Patch\x00 1\x9f', 'author': 'Dev\x1b', 'feedlabel': 'Steam',
             'url': 'https://user@evil.example.com/news', 'date': 1700000000, 'contents': 'bad'},
            {'gid': '2', 'title': 'Bad Space', 'author': 'Dev', 'feedlabel': 'Steam',
             'url': 'https://example.com/bad url', 'date': 1700000000, 'contents': 'bad'},
            {'gid': '3', 'title': 'Patch\x00 Notes\x85', 'author': 'Studio\x07', 'feedlabel': 'Steam\x1b',
             'url': 'https://example.com/good-news', 'date': 1700000000, 'contents': 'Good\x00 news'},
        ]}}
        with mock.patch.object(steam, '_get', return_value=payload):
            got = steam.app_news('9100001')
        self.assertEqual([item['gid'] for item in got['items']], ['3'])
        item = got['items'][0]
        self.assertNotIn('\x00', item['title'] + item['author'] + item['contents'])
        self.assertNotIn('\x85', item['title'])
        self.assertNotIn('\x07', item['author'])

    def test_bluesky_rejects_dotdot_and_strips_controls(self):
        payload = json.dumps({'posts': [
            {
                'uri': 'at://did:plc:1/app.bsky.feed.post/rk..evil',
                'author': {'handle': 'bad..handle.bsky.social', 'displayName': 'Bad\x00User'},
                'record': {'text': 'Hello\x00\x9f world', 'createdAt': '2026-12-01\x1bT00:00:00Z'},
            },
            {
                'uri': 'at://did:plc:2/app.bsky.feed.post/goodrkey',
                'author': {'handle': 'good.bsky.social', 'displayName': 'Good\x07'},
                'record': {'text': 'Good\x00 post', 'createdAt': '2026-12-01\x00T00:00:00Z'},
            },
        ]}).encode('utf-8')
        with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
            with mock.patch.object(bluesky, '_urlopen', return_value=_mock_http_response(payload)):
                got = bluesky.search_posts('indie')
        self.assertEqual(got['posts'][0]['url'], '')
        self.assertEqual(got['posts'][1]['url'], 'https://bsky.app/profile/good.bsky.social/post/goodrkey')
        for p in got['posts']:
            joined = p['uri'] + p['created_at'] + p['text'] + p['author_name']
            self.assertFalse(any(ord(c) < 0x20 or 0x7f <= ord(c) <= 0x9f for c in joined))

    def test_youtube_uses_x_goog_api_key_header_only(self):
        youtube.search(self.store, youtube.Budget(5), '"Lantern Hollow"')
        for _path, query in self.youtube_requests():
            self.assertNotIn('key', query)
        self.assertEqual(self.srv.youtube_keys, [world.DUMMY_KEY])


class WindowsReliabilityAndPackagingTests(helpers.StandinCase):
    def test_ci_workflow_covers_ubuntu_windows_and_macos(self):
        yml = (ROOT / '.github' / 'workflows' / 'verify.yml').read_text(encoding='utf-8')
        for os_name in ('ubuntu-latest', 'windows-latest', 'macos-latest'):
            self.assertIn(os_name, yml)

    def test_pyproject_metadata_includes_beta_and_agpl_expression(self):
        toml_text = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
        self.assertIn('Development Status :: 4 - Beta', toml_text)
        self.assertIn('license = "AGPL-3.0-or-later"', toml_text)

    def test_export_out_creates_parents_skips_unused_exports_and_requires_force(self):
        service.leads(self.store, URL, comp_ids=['9200001'])
        target = Path(self.home) / 'nested' / 'dir' / 'custom.csv'
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(['export', URL, 'leads', '--out', str(target)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertTrue(target.is_file())
        self.assertFalse((Path(self.home) / 'exports').exists())

        target.write_text('keep me', encoding='utf-8')
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code2 = cli.main(['export', URL, 'leads', '--out', str(target)])
        self.assertEqual(code2, 1)
        self.assertIn('--force', err2.getvalue())
        self.assertEqual(target.read_text(encoding='utf-8'), 'keep me')

        out3, err3 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out3), contextlib.redirect_stderr(err3):
            code3 = cli.main(['export', URL, 'leads', '--out', str(target), '--force'])
        self.assertEqual(code3, 0, err3.getvalue())
        self.assertIn('Night Owl Plays', target.read_text(encoding='utf-8'))

        out4, err4 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out4), contextlib.redirect_stderr(err4):
            code4 = cli.main(['export', URL, 'dossier', '--force'])
        self.assertEqual(code4, 1)

    def test_idf_and_dossier_export_fallback_to_os_replace_on_exdev(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            corpus = ROOT / 'tests' / 'fixtures' / 'idf_corpus_synthetic.json'
            idf_out = root / 'tags.tsv'
            exdev = OSError(errno.EXDEV, 'Invalid cross-device link')
            with mock.patch('os.link', side_effect=exdev):
                docs, count = idf.build_idf(corpus, idf_out)
            self.assertEqual(docs, 8)
            self.assertGreater(count, 0)
            self.assertTrue(idf_out.is_file())

            dhome = root / 'dossier-home'
            with mock.patch.dict(os.environ, {'GAMECROWDS_HOME': str(dhome)}):
                run = dossier_service.prepare('123', ['321', '322', '323'], now='2026-12-06T10:00:00Z')
                dout = root / 'dossier.json'
                with mock.patch('os.link', side_effect=exdev):
                    dossier_service.export(run, 'json', dout, as_of='2026-12-06T10:05:00Z')
            self.assertTrue(dout.is_file())
            self.assertIn('123', dout.read_text(encoding='utf-8'))

        # macOS /var -> private/var and /tmp -> private/tmp root OS symlinks are allowed ONLY as ancestors.
        import gamecrowds.store as store_mod
        release = runpy.run_path(str(ROOT / 'tools' / 'release.py'))
        dir_stat = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        lnk_stat = os.stat_result((stat.S_IFLNK | 0o777, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        reg_stat = os.stat_result((stat.S_IFREG | 0o644, 0, 0, 0, 0, 0, 10, 0, 0, 0))
        link_targets = {'/var': 'private/var', '/tmp': 'private/tmp', '/var/folders/evil': '/etc'}

        def fake_readlink(raw):
            key = Path(raw).as_posix()
            if key in link_targets:
                return link_targets[key]
            raise OSError(errno.EINVAL, 'not a link')

        def fake_lstat(path_obj):
            p = path_obj.as_posix()
            if p in link_targets or p.endswith('/leaf-link'):
                return lnk_stat
            if p.endswith(('.tsv', '.sqlite3')):
                return reg_stat
            return dir_stat

        def fake_stat(path_obj):
            p = path_obj.as_posix()
            if p.endswith(('.tsv', '.sqlite3')):
                return reg_stat
            return dir_stat

        with mock.patch.object(sys, 'platform', 'darwin'), \
                mock.patch('os.readlink', side_effect=fake_readlink), \
                mock.patch.object(Path, 'lstat', fake_lstat), \
                mock.patch.object(Path, 'stat', fake_stat):
            self.assertTrue(idf.is_macos_system_link(Path('/var')))
            self.assertTrue(idf.is_macos_system_link(Path('/tmp')))
            self.assertFalse(idf.is_macos_system_link(Path('/var/folders/evil')))
            self.assertEqual(idf._regular(Path('/var/folders/tmp123/dossier/tags.tsv')), reg_stat)
            self.assertEqual(idf._regular(Path('/tmp/tmp123/tags.tsv')), reg_stat)
            self.assertTrue(dossier_store._regular(Path('/var'), stat.S_ISDIR, allow_macos_system_link=True))
            self.assertTrue(dossier_store._regular(Path('/tmp'), stat.S_ISDIR, allow_macos_system_link=True))
            release['directory'](Path('/var/folders/tmp123/candidate'))

            # Never allow symlinks inside /var/folders/... or /tmp/..., nor on the leaf itself.
            with self.assertRaises(idf.IDFError):
                idf._regular(Path('/var/folders/evil/tags.tsv'))
            with self.assertRaises(idf.IDFError):
                idf._regular(Path('/var/folders/tmp123/leaf-link'))
            with self.assertRaises(dossier_store.DossierStoreError):
                dossier_store._regular(Path('/var/folders/evil'), stat.S_ISDIR, allow_macos_system_link=True)
            with self.assertRaises(dossier_store.DossierStoreError):
                dossier_store._regular(Path('/var'), stat.S_ISDIR, allow_macos_system_link=False)
            with self.assertRaises(ValueError):
                release['directory'](Path('/var/folders/evil/candidate'))
            with self.assertRaises(ValueError):
                release['directory'](Path('/var'))

            # store.read_saved_comp_base also accepts /var ancestor on darwin and rejects /var/folders/evil.
            with mock.patch.object(idf, 'local_path', return_value=Path('/var/folders/tmp123/gamecrowds.sqlite3')), \
                    mock.patch.object(Path, 'exists', return_value=False), \
                    mock.patch.object(Path, 'open', side_effect=OSError('reached open')) as mopen:
                self.assertIsNone(store_mod.read_saved_comp_base('9100001'))
                self.assertEqual(mopen.call_count, 1)
            with mock.patch.object(idf, 'local_path', return_value=Path('/var/folders/evil/gamecrowds.sqlite3')), \
                    mock.patch.object(Path, 'open', side_effect=AssertionError('must not reach open')):
                self.assertIsNone(store_mod.read_saved_comp_base('9100001'))

        with mock.patch.object(sys, 'platform', 'linux'), mock.patch('os.readlink', side_effect=fake_readlink):
            self.assertFalse(idf.is_macos_system_link(Path('/var')))
            self.assertFalse(idf.is_macos_system_link(Path('/tmp')))


class HostedParityTests(helpers.StandinCase):
    def test_dossier_scan_hydrates_steam_titles_via_cache_and_keyless_api(self):
        queries_seen = []

        def fake_send(req, timeout):
            url = req.full_url
            if 'googleapis.com/youtube/v3/search' in url:
                from urllib.parse import parse_qs, urlsplit
                queries_seen.append(parse_qs(urlsplit(url).query)['q'][0])
                return json.dumps({'items': []}).encode('utf-8')
            raise AssertionError('unexpected request: ' + url)

        # Case 1: hydrates from cached Store + saved title without network
        dhome1 = Path(self.home) / 'dossier-cached'
        run1 = dossier_service.prepare('9100001', ['9200001', '9200002', '9200010'], title='Lantern Hollow', home=dhome1, now='2026-12-06T10:00:00Z')
        self.store.put_items({'9100001': world.ITEMS[9100001], '9200001': world.ITEMS[9200001], '9200002': world.ITEMS[9200002], '9200010': world.ITEMS[9200010]})
        # Put sqlite cache alongside dossier home
        import shutil
        shutil.copy2(self.store.path, dhome1 / 'gamecrowds.sqlite3')
        with mock.patch.dict(os.environ, {'GAMECROWDS_ENABLE_DOSSIER_LIVE': '1', 'GAMECROWDS_DOSSIER_YOUTUBE': '1', 'GAMECROWDS_YOUTUBE_API_KEY': world.DUMMY_KEY}):
            saved_steam = os.environ.pop('GAMECROWDS_STEAM_BASE', None)
            try:
                dossier_service.scan(run1, ['youtube'], home=dhome1, now='2026-12-06T10:01:00Z', send=fake_send)
            finally:
                if saved_steam is not None:
                    os.environ['GAMECROWDS_STEAM_BASE'] = saved_steam
        self.assertEqual(set(queries_seen), {'Lantern Hollow', 'Cellar Door', 'The Quiet Ward', 'Static Rooms'})

        # Case 2: hydrates uncached apps via keyless Steam GetItems when GAMECROWDS_STEAM_BASE is set
        queries_seen.clear()
        dhome2 = Path(self.home) / 'dossier-live-steam'
        run2 = dossier_service.prepare('9100001', ['9200001', '9200002', '9200010'], home=dhome2, now='2026-12-06T10:00:00Z')
        with mock.patch.dict(os.environ, {'GAMECROWDS_ENABLE_DOSSIER_LIVE': '1', 'GAMECROWDS_DOSSIER_YOUTUBE': '1', 'GAMECROWDS_YOUTUBE_API_KEY': world.DUMMY_KEY}):
            dossier_service.scan(run2, ['youtube'], home=dhome2, now='2026-12-06T10:01:00Z', send=fake_send)
        self.assertEqual(set(queries_seen), {'Lantern Hollow', 'Cellar Door', 'The Quiet Ward', 'Static Rooms'})
        self.assertFalse(any(q.startswith('https://') for q in queries_seen))

    def test_dossier_youtube_round_robin_interleave_and_helpers(self):
        apps = {'1': 'One', '2': 'Two', '3': 'Three'}
        per_app = {
            'One': ['aaaaaaa0001', 'aaaaaaa0002', 'aaaaaaa0003'],
            'Two': ['bbbbbbb0001', 'bbbbbbb0002', 'bbbbbbb0003'],
            'Three': ['ccccccc0001', 'ccccccc0002', 'ccccccc0003'],
        }
        seen_batches = []

        def fake_call(route, op, parse, *, headers=None, query=None, **kw):
            if route == 'youtube.search':
                items = [{'id': {'kind': 'youtube#video', 'videoId': v}} for v in per_app[query['q']]]
                return parse({'items': items})[0]
            if route == 'youtube.videos':
                seen_batches.append(query['id'].split(','))
                return parse({'items': []})[0]
            return None

        with mock.patch.object(dossier_sources, 'YT_CHUNK_SIZE', 3):
            dossier_sources.youtube_scan(apps, 'key', fake_call, '2026-12-06T10:00:00Z', searches=3, chunks=1)
        self.assertEqual(seen_batches, [['aaaaaaa0001', 'bbbbbbb0001', 'ccccccc0001']])

        self.assertEqual(dossier_sources.valid_date('2026-12-06T10:15:30.123456Z'), '2026-12-06T10:15:30Z')
        self.assertEqual(dossier_sources.valid_date('2026-12-06T12:15:30.500+02:00'), '2026-12-06T10:15:30Z')
        self.assertEqual(dossier_sources.safe_text('Contact @CreatorName or dev@example.com for keys'), 'Contact @CreatorName or [email removed] for keys')
        cjk = 'インディーゲーム実況 🎮 ' * 20
        truncated = dossier_sources.safe_text(cjk)
        self.assertIsNotNone(truncated)
        self.assertLessEqual(len(truncated), 200)

    def test_dossier_igdb_external_games_limit_50(self):
        external_queries = []

        def fake_call(route, op, parse, *, headers=None, text=None, **kw):
            if route == 'igdb.sources':
                return parse([{'id': 1, 'name': 'Steam'}])[0]
            if route == 'igdb.external':
                external_queries.append(text)
                rows = [{'uid': str(100 + i), 'game': 200 + i, 'external_game_source': 1} for i in range(10)]
                return parse(rows)[0]
            if route == 'igdb.games':
                return parse([{'id': 200, 'slug': 'one-hundred', 'name': 'One Hundred'}])[0]
            raise AssertionError(route)

        recs = dossier_sources.igdb_scan(
            ['100', '101', '102'], 'cid', 'sec', fake_call, '2026-12-06T10:00:00Z', token='tok123', pause=lambda _s: None,
        )
        self.assertIn('limit 50;', external_queries[0])
        self.assertEqual(len(recs), 1)

    def test_youtube_views_and_channel_hydration_zero_emails(self):
        # Video view_count stored from part=snippet,statistics
        before_lh = world.VIDEOS['vidLH00001']
        before_cd = world.VIDEOS['vidCD00001']
        before_ch = world.CHANNELS[world.C['aaaa']]
        world.VIDEOS['vidLH00001'] = {**before_lh, 'statistics': {'viewCount': '1500'}}
        world.VIDEOS['vidCD00001'] = {**before_cd, 'statistics': {'viewCount': '4200'}}
        world.CHANNELS[world.C['aaaa']] = world.channel(
            world.C['aaaa'], 'Night Owl Plays', '@NightOwlPlays', 45000, 2000000, 100,
            'Business: nightowl@example.com | https://linktr.ee/nightowlplays',
        )
        try:
            recs, _ = youtube.videos(self.store, youtube.Budget(5), ['vidLH00001'])
            self.assertEqual(recs['vidLH00001']['view_count'], 1500)

            # Coverage + Leads hydrate and expose view_count + channel metadata without leaking email addresses
            service.track(self.store, URL)
            cov = {v['video_id']: v for v in service.list_coverage(self.store, URL)['videos']}
            self.assertEqual(cov['vidLH00001']['view_count'], 1500)

            r = service.leads(self.store, URL, comp_ids=['9200001', '9200002'])
        finally:
            world.VIDEOS['vidLH00001'] = before_lh
            world.VIDEOS['vidCD00001'] = before_cd
            world.CHANNELS[world.C['aaaa']] = before_ch
        night = next(l for l in r['leads'] if l['creator'] == 'Night Owl Plays')
        self.assertEqual(night['handle'], '@NightOwlPlays')
        self.assertEqual(night['subscriber_count'], 45000)
        self.assertEqual(night['channel_avg_views'], 20000)
        self.assertEqual(night['public_contact_url'], 'https://linktr.ee/nightowlplays')
        self.assertTrue(night['has_public_email'])
        cd_proof = next(p for p in night['proofs'] if p['comp'] == 'Cellar Door')
        self.assertEqual(cd_proof['view_count'], 4200)

        out = service.export(self.store, URL, 'leads', str(Path(self.home) / 'hydrated-leads.csv'))
        with open(out['path'], encoding='utf-8-sig', newline='') as f:
            rows = {row['creator']: row for row in csv.DictReader(f)}
        self.assertEqual(rows['Night Owl Plays']['handle'], "'@NightOwlPlays")  # '@' formula-escaped by _cell()
        self.assertEqual(rows['Night Owl Plays']['has_public_email'], 'yes')
        self.assertEqual(rows['Grim Gamer']['has_public_email'], 'no')

        self.store.close()
        raw_bytes = helpers.all_bytes(self.home)
        self.assertNotIn(b'nightowl@example.com', raw_bytes)
        self.assertIsNone(EMAIL_RE.search(raw_bytes))
        from gamecrowds.store import Store
        self.store = Store()

    def test_matching_and_devchan_track103_guards(self):
        self.assertTrue(devchan.is_platform_channel('PlayStation Europe', ''))
        self.assertTrue(devchan.is_platform_channel('Some Channel', '@NintendoOfAmerica'))
        self.assertTrue(devchan.is_official_game_channel('Dimlight Games', ['Lantern Hollow'], ['Dimlight Games']))
        self.assertTrue(devchan.is_official_game_channel('Lantern Hollow Official', ['Lantern Hollow'], []))

        non_generic_game = {
            'ids': {'9200001'}, 'name': 'Cellar Door', 'variants': ['cellar door'], 'siblings': [], 'generic': False,
            'earliest': '2025-01-01', 'devpub': ['Basement Works'], 'other_names': [],
        }
        generic_game = {
            'ids': {'9100001'}, 'name': 'Ward', 'variants': ['ward'], 'siblings': [], 'generic': True,
            'earliest': '2026-01-01', 'devpub': ['Nightfall Studio'], 'other_names': [],
        }
        base_rec = {'status': 'ok', 'channel_id': 'UC1', 'channel_title': 'Creator', 'published_at': '2026-05-01T00:00:00Z'}

        # Official launch trailer skipped; creator reaction & breakdown trailer passes!
        self.assertIsNone(matching.match({**base_rec, 'title': 'Cellar Door Official Launch Trailer'}, set(), non_generic_game))
        self.assertIsNone(matching.match({**base_rec, 'title': 'Cellar Door Official Music Video'}, set(), non_generic_game))
        react = matching.match({**base_rec, 'title': 'Cellar Door Trailer Reaction & Breakdown'}, set(), non_generic_game)
        self.assertIsNotNone(react)
        self.assertEqual(react[0], 'candidate')

        # Platform channel filtered
        plat = matching.match({**base_rec, 'channel_title': 'PlayStation', 'title': 'Ward Gameplay'}, set(), generic_game)
        self.assertEqual((plat[0], plat[1]), ('filtered', 'platform channel'))

        # Tech support filtered
        ts = matching.match({**base_rec, 'title': 'How to Fix Ward Crash on Launch'}, set(), generic_game)
        self.assertEqual((ts[0], ts[1]), ('filtered', 'tech support'))

        # Colliding topic, place noun, non-owner possessive filtered when ambiguous & unlinked
        col = matching.match({**base_rec, 'title': 'Ward in DayZ survival run'}, set(), generic_game)
        self.assertEqual((col[0], col[1]), ('filtered', 'colliding topic'))
        place = matching.match({**base_rec, 'title': 'Ward County Roadtrip Vlog'}, set(), generic_game)
        self.assertEqual((place[0], place[1]), ('filtered', 'wrong subject'))
        poss = matching.match({**base_rec, 'title': "Alice's Ward tour"}, set(), generic_game)
        self.assertEqual((poss[0], poss[1]), ('filtered', 'wrong subject'))

    def test_dossier_twitch_clips_fallback_users_and_median_vod_views(self):
        self.assertIn('twitch.clips', dossier_transport.ROUTES)
        self.assertIn('twitch.users', dossier_transport.ROUTES)
        self.assertEqual(dossier_sources.compute_median_views([100, 300, 200]), 200)
        self.assertEqual(dossier_sources.compute_median_views([100, 200, 300, 400]), 250)
        self.assertIsNone(dossier_sources.compute_median_views([]))

        bio = dossier_sources.scan_twitch_bio('Business: streamer@example.com | https://linktr.ee/mystream')
        self.assertTrue(bio['has_public_email'])
        self.assertEqual(bio['public_contact_url'], 'https://linktr.ee/mystream')

        def fake_call(route, op, parse, *, headers=None, query=None, **kw):
            if route == 'twitch.videos':
                return parse({'data': [
                    {'id': '1001', 'user_id': '501', 'user_name': 'VodOne', 'user_login': 'vodone',
                     'title': 'Vod Stream', 'created_at': '2026-12-05T10:00:00Z'},
                ]})[0]
            if route == 'twitch.clips':
                return parse({'data': [
                    {'id': 'ClipTwo1', 'broadcaster_id': '502', 'broadcaster_name': 'ClipTwo',
                     'title': 'Funny Clip', 'created_at': '2026-12-05T11:00:00Z',
                     'url': 'https://clips.twitch.tv/ClipTwo1'},
                ]})[0]
            if route == 'twitch.users':
                return parse({'data': [
                    {'id': '501', 'login': 'vodone', 'description': 'No email https://solo.to/vodone'},
                    {'id': '502', 'login': 'cliptwo', 'description': 'Biz: secret@example.com https://beacons.ai/cliptwo'},
                ]})[0]
            if route == 'twitch.user_videos':
                uid = query['user_id']
                views = {'501': [100, 500, 300], '502': [1000, 2000]}[uid]
                return parse({'data': [{'user_id': uid, 'view_count': v} for v in views]})[0]
            raise AssertionError(route)

        recs = dossier_sources.twitch_scan(
            {'9100001': '7777'}, 'cid', 'sec', fake_call, '2026-12-06T10:00:00Z', token='tok123',
        )
        self.assertEqual(len(recs), 2)
        by_entity = {r['payload']['entity']: r['payload'] for r in recs}
        self.assertEqual(by_entity['501']['median_vod_views'], 300)
        self.assertFalse(by_entity['501'].get('has_public_email', False))
        self.assertEqual(by_entity['502']['login'], 'cliptwo')
        self.assertTrue(by_entity['502']['has_public_email'])
        self.assertEqual(by_entity['502']['public_contact_url'], 'https://beacons.ai/cliptwo')
        self.assertEqual(by_entity['502']['median_vod_views'], 1500)
        serialized = json.dumps(recs).encode('utf-8')
        self.assertNotIn(b'secret@example.com', serialized)

    def test_transient_502_503_504_retries_and_429_fail_closed(self):
        sleeps = []
        calls = {'n': 0}

        def flakey():
            calls['n'] += 1
            if calls['n'] == 1:
                raise _http_error(502)
            if calls['n'] == 2:
                raise _http_error(504)
            return b'ok'

        self.assertEqual(config.read_with_retries(flakey, standin=False, sleep_fn=sleeps.append), b'ok')
        self.assertEqual(sleeps, [0.5, 1.5])

        # Bluesky retries 503 then succeeds
        bsky_ok = json.dumps({'posts': []}).encode('utf-8')
        with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
            with mock.patch.object(bluesky, '_urlopen', side_effect=[_http_error(503), _mock_http_response(bsky_ok)]) as m:
                res = bluesky.search_posts('indie')
            self.assertEqual(res['posts'], [])
            self.assertEqual(m.call_count, 2)

        # YouTube RSS retries 502 then succeeds
        xml_ok = b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Ch</title></feed>'
        cid = 'UC' + 'a' * 22
        with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
            with mock.patch.object(youtube_rss, '_urlopen', side_effect=[_http_error(502), _mock_http_response(xml_ok)]) as m:
                feed = youtube_rss.channel_feed(cid)
            self.assertEqual(feed['channel_name'], 'Ch')
            self.assertEqual(m.call_count, 2)

        # DataForSEO retries 504 then fails closed on 429 with NO retry
        dfs_ok = json.dumps({'status_code': 20000, 'tasks_count': 1, 'tasks_error': 0, 'tasks': []}).encode('utf-8')
        with mock.patch.dict(os.environ, {'GAMECROWDS_DATAFORSEO_BASE': 'http://127.0.0.1:1/fake/', 'DATAFORSEO_API_KEY': 'k'}):
            with mock.patch.object(dataforseo, '_urlopen', side_effect=[_http_error(504), _mock_http_response(dfs_ok)]) as m:
                got = dataforseo._post_tier1('v3/test', [], allowed=True)
            self.assertEqual(got['status_code'], 20000)
            self.assertEqual(m.call_count, 2)
            with mock.patch.object(dataforseo, '_urlopen', side_effect=_http_error(429)) as m429:
                with self.assertRaises(dataforseo.DataForSEOError):
                    dataforseo._post_tier1('v3/test', [], allowed=True)
                self.assertEqual(m429.call_count, 1)

        # youtube._call retries 503 up to 2 times and logs ONE logical call
        yt_ok = json.dumps({'items': []}).encode('utf-8')
        with mock.patch.object(youtube, '_urlopen', side_effect=[_http_error(502), _http_error(503), _mock_http_response(yt_ok)]) as myt:
            ids = youtube.search(self.store, youtube.Budget(5), '"Cellar Door"')
        self.assertEqual(ids, [])
        self.assertEqual(myt.call_count, 3)
        self.assertEqual(len(self.store.calls()), 1)

    def test_dataforseo_published_at_normalizes_fractional_seconds_and_spaces(self):
        cases = (
            ('2026-11-21 15:00:00 +00:00', '2026-11-21T15:00:00Z'),
            ('2026-12-06T10:15:30.5Z', '2026-12-06T10:15:30Z'),
            ('2026-12-06T10:15:30.12Z', '2026-12-06T10:15:30Z'),
            ('2026-12-06T10:15:30.1234Z', '2026-12-06T10:15:30Z'),
            ('2026-12-06T10:15:30.12345Z', '2026-12-06T10:15:30Z'),
            ('2026-12-06T10:15:30.123456Z', '2026-12-06T10:15:30Z'),
            ('2026-12-06T10:15:30.1234567Z', '2026-12-06T10:15:30Z'),
            ('2026-12-06T12:15:30.123456789+02:00', '2026-12-06T10:15:30Z'),
            ('2026-12-06 10:15:30.1234567 -05:00', '2026-12-06T15:15:30Z'),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(dataforseo.published_at(raw), expected)

        for invalid in (
            None,
            123,
            '',
            '2026-12-06T10:15:30',
            '2026-12-06T10:15:30.Z',
            '2026-12-06T10:15:30.1234567890Z',
            '2026-13-45T10:15:30Z',
            '0001-01-01T00:00:00+05:00',
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(dataforseo.published_at(invalid))

    def test_youtube_extract_public_contact_matches_twitch_bio_parity(self):
        # Bare third-party hubs without a handle/path segment are rejected and fall back to channel /about.
        for bare in ('https://linktr.ee', 'https://linktr.ee/', 'https://beacons.ai/', 'https://solo.to', 'https://carrd.co/'):
            with self.subTest(bare=bare):
                self.assertEqual(
                    youtube.extract_public_contact('@NightOwlPlays', f'Links: {bare}'),
                    'https://www.youtube.com/@NightOwlPlays/about',
                )
                self.assertIsNone(youtube.extract_public_contact('', f'Links: {bare}'))
                self.assertIsNone(dossier_sources.scan_twitch_bio(f'Links: {bare}')['public_contact_url'])

        # Query strings are stripped on both hub and youtube.com contact URLs.
        self.assertEqual(
            youtube.extract_public_contact('@NightOwlPlays', 'Contact: https://www.youtube.com/contact?utm_source=bio#top'),
            'https://www.youtube.com/contact',
        )
        self.assertEqual(
            youtube.extract_public_contact('@NightOwlPlays', 'Press: https://youtube.com/business?ref=desc'),
            'https://youtube.com/business',
        )
        self.assertEqual(
            youtube.extract_public_contact('@NightOwlPlays', 'Links: https://linktr.ee/nightowlplays?utm_source=yt'),
            'https://linktr.ee/nightowlplays',
        )
        self.assertEqual(
            dossier_sources.scan_twitch_bio('Links: https://linktr.ee/nightowlplays?utm_source=twitch')['public_contact_url'],
            'https://linktr.ee/nightowlplays',
        )


if __name__ == '__main__':
    unittest.main()
