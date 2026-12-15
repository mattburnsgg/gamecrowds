"""Regression tests for Track 87A OSS CLI and 17-tool MCP hardening (CE-OSS-01 through CE-OSS-09)."""
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
import sqlite3
import threading
import unittest
import urllib.request
from unittest import mock

import helpers  # noqa: F401
from gamecrowds import bluesky, cli, dataforseo, dossier_service, mcp_server, steam, youtube, youtube_rss


_CHANNEL_ID = 'UC' + 'b' * 22


def _mock_resp(raw_bytes):
    resp = mock.MagicMock()
    resp.read.return_value = raw_bytes
    resp.__enter__ = mock.Mock(return_value=resp)
    resp.__exit__ = mock.Mock(return_value=False)
    return resp


def _rpc(i, method, params=None):
    msg = {'jsonrpc': '2.0', 'id': i, 'method': method}
    if params is not None:
        msg['params'] = params
    return msg


class CE01YouTubeRSSXXETest(unittest.TestCase):
    """CE-OSS-01: UTF-16/UTF-32 BOM, NUL byte, invalid UTF-8 and expat DTD/entity blocking."""

    def _call(self, raw_bytes):
        with mock.patch.object(youtube_rss, '_urlopen', return_value=_mock_resp(raw_bytes)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                return youtube_rss.channel_feed(_CHANNEL_ID)

    def test_utf16le_doctype_xxe_raises_error(self):
        payload = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE feed [<!ENTITY a "X">]><feed/>'
        raw = payload.encode('utf-16-le')
        # Both with and without UTF-16-LE BOM
        for candidate in (b'\xff\xfe' + raw, raw):
            with self.subTest(bom=candidate.startswith(b'\xff\xfe')):
                with self.assertRaises(youtube_rss.YouTubeRSSError):
                    self._call(candidate)

    def test_utf16be_and_utf32_boms_rejected(self):
        for bom in (b'\xfe\xff', b'\x00\x00\xfe\xff', b'\xff\xfe\x00\x00'):
            with self.subTest(bom=bom):
                with self.assertRaises(youtube_rss.YouTubeRSSError):
                    self._call(bom + b'<feed/>')

    def test_invalid_utf8_rejected(self):
        with self.assertRaises(youtube_rss.YouTubeRSSError):
            self._call(b'\x80\x81<feed/>')

    def test_expat_prescan_rejects_doctype_directly(self):
        xml = '<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY a "X">]><feed/>'
        with self.assertRaises(youtube_rss.YouTubeRSSError) as ctx:
            youtube_rss._expat_prescan(xml)
        self.assertIn('DTD', str(ctx.exception))


class CE02NoRedirectTest(unittest.TestCase):
    """CE-OSS-02: _NoRedirect blocks 3xx redirects and never forwards Authorization."""

    def test_all_five_modules_no_redirect_handler_returns_none_on_307(self):
        req = urllib.request.Request('https://example.test/api', headers={'Authorization': 'Basic secret'})
        for mod in (dataforseo, youtube, steam, bluesky, youtube_rss):
            with self.subTest(module=mod.__name__):
                handler = mod._NoRedirect()
                result = handler.redirect_request(
                    req, None, 307, 'Temporary Redirect',
                    {'Location': 'https://attacker.invalid/steal'},
                    'https://attacker.invalid/steal',
                )
                self.assertIsNone(result)

    def test_dataforseo_post_tier1_does_not_follow_307_or_leak_location(self):
        hits = []

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers.get('Content-Length') or 0)
                if size > 0:
                    self.rfile.read(min(size, 65536))
                hits.append((self.path, self.headers.get('Authorization')))
                if self.path.startswith('/v3/'):
                    self.send_response(307)
                    self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/stolen')
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"status_code":20000,"tasks_error":0,"tasks":[]}')

            def log_message(self, format, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), RedirectHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {
                'GAMECROWDS_DATAFORSEO_BASE': f'http://127.0.0.1:{server.server_port}/',
                'DATAFORSEO_API_KEY': 'super-secret-token',
            }
            with mock.patch.dict(os.environ, env):
                with self.assertRaises(dataforseo.DataForSEOError) as ctx:
                    dataforseo._post_tier1('v3/test', [{'keyword': 'a'}], allowed=True)
            msg = str(ctx.exception)
            self.assertIn('307', msg)
            self.assertNotIn('/stolen', msg)
            self.assertNotIn('super-secret-token', msg)
            # Only the original request arrived; the redirect target was never contacted
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0][0], '/v3/test')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class CE03DataForSEOEnvelopeTest(unittest.TestCase):
    """CE-OSS-03: Tier-1 HTTP 200 with non-20000 status_code or tasks_error raises DataForSEOError."""

    def test_http_200_error_envelope_raises_without_echoing_status_message(self):
        bad_resp = {
            'status_code': 40200,
            'status_message': 'Payment Required: internal secret detail',
            'tasks_error': 1,
            'tasks': [{'status_code': 40200, 'status_message': 'No balance', 'result': []}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=bad_resp):
            with self.assertRaises(dataforseo.DataForSEOError) as ctx:
                dataforseo.search_volume(['indie horror'], allowed=True)
        self.assertNotIn('internal secret detail', str(ctx.exception))

    def test_task_level_error_raises_dataforseo_error(self):
        bad_task = {
            'status_code': 20000,
            'tasks_error': 0,
            'tasks': [{'status_code': 40501, 'status_message': 'Invalid Field', 'result': []}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=bad_task):
            with self.assertRaises(dataforseo.DataForSEOError):
                dataforseo.google_serp('indie game', allowed=True)

    def test_mcp_dataforseo_signals_returns_is_error_on_40200_envelope(self):
        bad_resp = {
            'status_code': 40200,
            'status_message': 'Payment Required',
            'tasks_error': 1,
            'tasks': [],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=bad_resp):
            with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
                res = mcp_server.handle(
                    _rpc(1, 'tools/call', {
                        'name': 'dataforseo_signals',
                        'arguments': {'kind': 'search_volume', 'keywords': ['indie'], 'allow_paid': True},
                    }),
                    paid_dataforseo=True,
                )
        self.assertTrue(res['result']['isError'])
        self.assertNotIn('Payment Required', res['result']['content'][0]['text'])


class CE04ReliabilityAndErrorHandlingTest(unittest.TestCase):
    """CE-OSS-04: non-dict JSON, IncompleteRead, RecursionError, and OSError/sqlite3.Error handling."""

    def test_non_dict_json_list_handled_cleanly(self):
        raw_list = b'[]'
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_resp(raw_list)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(bluesky.BlueskyError):
                    bluesky.search_posts('indie')
        with mock.patch.object(steam, '_urlopen', return_value=_mock_resp(raw_list)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_STEAM_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(steam.SteamError):
                    steam.app_news('9100001')
        with mock.patch.object(dataforseo, '_post_tier1', return_value=[]):
            with self.assertRaises(dataforseo.DataForSEOError):
                dataforseo.search_volume(['indie'], allowed=True)

    def test_malformed_nested_shapes_do_not_crash(self):
        bad_bluesky = json.dumps({'posts': [{'uri': 123, 'author': ['not-a-dict'], 'record': 42}]}).encode('utf-8')
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_resp(bad_bluesky)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                out = bluesky.search_posts('indie')
        self.assertEqual(len(out['posts']), 1)
        self.assertEqual(out['posts'][0]['url'], '')

        bad_tasks = {'status_code': 20000, 'tasks_error': 0, 'tasks': 123}
        with mock.patch.object(dataforseo, '_post_tier1', return_value=bad_tasks):
            with self.assertRaises(dataforseo.DataForSEOError):
                dataforseo.youtube_serp('indie', allowed=True)

    def test_incomplete_read_handled_cleanly_across_clients(self):
        err = http.client.IncompleteRead(b'{"partial":')
        with mock.patch.object(bluesky, '_urlopen', side_effect=err):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(bluesky.BlueskyError):
                    bluesky.search_posts('indie')
        with mock.patch.object(steam, '_urlopen', side_effect=err):
            with mock.patch.dict(os.environ, {'GAMECROWDS_STEAM_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(steam.SteamError):
                    steam.app_news('9100001')
        with mock.patch.object(youtube_rss, '_urlopen', side_effect=err):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                with self.assertRaises(youtube_rss.YouTubeRSSError):
                    youtube_rss.channel_feed(_CHANNEL_ID)
        with mock.patch.object(dataforseo, '_urlopen', side_effect=err):
            with mock.patch.dict(os.environ, {'DATAFORSEO_API_KEY': 'fake-key'}):
                with self.assertRaises(dataforseo.DataForSEOError):
                    dataforseo._post_tier1('v3/test', [], allowed=True)

    def test_recursion_error_handled_cleanly(self):
        with mock.patch('json.loads', side_effect=RecursionError('max depth')):
            with mock.patch.object(bluesky, '_urlopen', return_value=_mock_resp(b'{}')):
                with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                    with self.assertRaises(bluesky.BlueskyError):
                        bluesky.search_posts('indie')
            with mock.patch.object(steam, '_urlopen', return_value=_mock_resp(b'{}')):
                with mock.patch.dict(os.environ, {'GAMECROWDS_STEAM_BASE': 'http://127.0.0.1:1/fake/'}):
                    with self.assertRaises(steam.SteamError):
                        steam.app_news('9100001')
            with self.assertRaises(dataforseo.DataForSEOError):
                dataforseo.decode_json(b'{}')
        with mock.patch.object(youtube_rss, '_urlopen', side_effect=RecursionError('deep')):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                with self.assertRaises(youtube_rss.YouTubeRSSError):
                    youtube_rss.channel_feed(_CHANNEL_ID)

    def test_mcp_and_cli_catch_oserror_and_sqlite_error_cleanly(self):
        with mock.patch.object(mcp_server, 'Store', side_effect=sqlite3.OperationalError('database is locked')):
            res = mcp_server.handle(_rpc(1, 'tools/call', {'name': 'quota_status', 'arguments': {}}))
        self.assertNotIn('error', res)
        self.assertTrue(res['result']['isError'])
        text = res['result']['content'][0]['text']
        self.assertIn('local storage error', text)
        self.assertNotIn('database is locked', text)

        with mock.patch.object(cli, 'Store', side_effect=PermissionError(13, 'denied', '/secret/path/db.sqlite3')):
            err_buf = io.StringIO()
            with mock.patch('sys.stderr', err_buf):
                rc = cli.main(['status'])
        self.assertEqual(rc, 1)
        self.assertIn('local storage error', err_buf.getvalue())
        self.assertNotIn('/secret/path', err_buf.getvalue())


class CE05EmailScrubbingParityTest(unittest.TestCase):
    """CE-OSS-05: Email addresses scrubbed across youtube_rss, bluesky, dataforseo, and steam."""

    def test_youtube_rss_scrubs_channel_name_and_title(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">'
            '<title>Reach me at creator@example.org</title>'
            '<entry><yt:videoId>vid123</yt:videoId>'
            '<title>Review biz@studio.dev</title>'
            '<published>2026-11-01T00:00:00Z</published>'
            '<updated>2026-11-01T00:00:00Z</updated>'
            '<link rel="alternate" href="https://www.youtube.com/watch?v=vid123"/></entry></feed>'
        ).encode('utf-8')
        with mock.patch.object(youtube_rss, '_urlopen', return_value=_mock_resp(xml)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                out = youtube_rss.channel_feed(_CHANNEL_ID)
        self.assertNotIn('creator@example.org', out['channel_name'])
        self.assertIn('[email removed]', out['channel_name'])
        self.assertNotIn('biz@studio.dev', out['videos'][0]['title'])
        self.assertIn('[email removed]', out['videos'][0]['title'])

    def test_bluesky_scrubs_display_name(self):
        raw = json.dumps({'posts': [{
            'uri': 'at://did:plc:abc/app.bsky.feed.post/k1',
            'author': {'handle': 'dev.bsky.social', 'displayName': 'Dev (press@indie.io)'},
            'record': {'text': 'Hello', 'createdAt': '2026-11-01T00:00:00Z'},
        }]}).encode('utf-8')
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_resp(raw)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                out = bluesky.search_posts('indie')
        self.assertNotIn('press@indie.io', out['posts'][0]['author_name'])
        self.assertIn('[email removed]', out['posts'][0]['author_name'])

    def test_dataforseo_youtube_serp_scrubs_title_and_channel(self):
        resp = {
            'status_code': 20000, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'status_code': 20000, 'result': [{'items': [{
                'type': 'video',
                'title': 'Playtest info@game.test',
                'url': 'https://www.youtube.com/watch?v=abc123',
                'channel': 'Creator contact@channel.test',
                'description': 'Desc',
                'views_count': 42,
            }]}]}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            out = dataforseo.youtube_serp('playtest', allowed=True)
        video = out['videos'][0]
        self.assertNotIn('info@game.test', video['title'])
        self.assertIn('[email removed]', video['title'])
        self.assertNotIn('contact@channel.test', video['channel'])
        self.assertIn('[email removed]', video['channel'])

    def test_steam_app_news_scrubs_title_and_author(self):
        resp = {'appnews': {'newsitems': [{
            'gid': '1',
            'title': 'Patch notes press@dev.test',
            'url': 'https://store.steampowered.com/news/app/100',
            'author': 'team@dev.test',
            'feedlabel': 'Steam',
            'date': 1700000000,
            'contents': 'Fixes',
        }]}}
        with mock.patch.object(steam, '_get', return_value=resp):
            out = steam.app_news('9100001')
        item = out['items'][0]
        self.assertNotIn('press@dev.test', item['title'])
        self.assertIn('[email removed]', item['title'])
        self.assertNotIn('team@dev.test', item['author'])
        self.assertIn('[email removed]', item['author'])


class CE06UpstreamURLValidationTest(unittest.TestCase):
    """CE-OSS-06: javascript: and invalid host/rkey/handle URLs rejected or canonicalized safely."""

    def test_youtube_rss_canonicalizes_bad_link_and_skips_bad_video_id(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">'
            '<title>Channel</title>'
            '<entry><yt:videoId>good_vid-1</yt:videoId><title>JS link</title>'
            '<published>2026-11-01T00:00:00Z</published><updated>2026-11-01T00:00:00Z</updated>'
            '<link rel="alternate" href="javascript:alert(1)"/></entry>'
            '<entry><yt:videoId>good_vid-2</yt:videoId><title>Bad host</title>'
            '<published>2026-11-01T00:00:00Z</published><updated>2026-11-01T00:00:00Z</updated>'
            '<link rel="alternate" href="https://evil.example/watch?v=good_vid-2"/></entry>'
            '<entry><yt:videoId>bad/id?x=1</yt:videoId><title>Bad vid</title>'
            '<published>2026-11-01T00:00:00Z</published><updated>2026-11-01T00:00:00Z</updated>'
            '<link rel="alternate" href="https://www.youtube.com/watch?v=abc"/></entry>'
            '</feed>'
        ).encode('utf-8')
        with mock.patch.object(youtube_rss, '_urlopen', return_value=_mock_resp(xml)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_YT_RSS_BASE': 'http://127.0.0.1:1/fake'}):
                out = youtube_rss.channel_feed(_CHANNEL_ID)
        self.assertEqual(len(out['videos']), 2)
        self.assertEqual(out['videos'][0]['url'], 'https://www.youtube.com/watch?v=good_vid-1')
        self.assertEqual(out['videos'][1]['url'], 'https://www.youtube.com/watch?v=good_vid-2')

    def test_bluesky_rejects_invalid_handle_or_rkey(self):
        raw = json.dumps({'posts': [
            {
                'uri': 'at://did:plc:abc/app.bsky.feed.post/validRkey1',
                'author': {'handle': 'bad/handle?x=1', 'displayName': 'A'},
                'record': {'text': 'Hi', 'createdAt': '2026-11-01T00:00:00Z'},
            },
            {
                'uri': 'at://did:plc:abc/app.bsky.feed.post/bad rkey<script>',
                'author': {'handle': 'good.bsky.social', 'displayName': 'B'},
                'record': {'text': 'Hi', 'createdAt': '2026-11-01T00:00:00Z'},
            },
        ]}).encode('utf-8')
        with mock.patch.object(bluesky, '_urlopen', return_value=_mock_resp(raw)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_BLUESKY_BASE': 'http://127.0.0.1:1/fake/'}):
                out = bluesky.search_posts('indie')
        self.assertEqual(out['posts'][0]['url'], '')
        self.assertEqual(out['posts'][1]['url'], '')

    def test_dataforseo_serps_skip_javascript_and_invalid_urls(self):
        yt_resp = {
            'status_code': 20000, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'status_code': 20000, 'result': [{'items': [
                {'type': 'video', 'title': 'Bad', 'url': 'javascript:alert(1)', 'channel': 'A'},
                {'type': 'video', 'title': 'Good', 'url': 'https://www.youtube.com/watch?v=ok', 'channel': 'B'},
            ]}]}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=yt_resp):
            yt_out = dataforseo.youtube_serp('test', allowed=True)
        self.assertEqual([v['title'] for v in yt_out['videos']], ['Good'])

        g_resp = {
            'status_code': 20000, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'status_code': 20000, 'result': [{'items': [
                {'type': 'organic', 'title': 'Bad', 'url': 'javascript:void(0)', 'description': ''},
                {'type': 'organic', 'title': 'Userinfo', 'url': 'https://user@example.com/a', 'description': ''},
                {'type': 'organic', 'title': 'Good', 'url': 'https://example.com/article', 'description': ''},
            ]}]}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=g_resp):
            g_out = dataforseo.google_serp('test', allowed=True)
        self.assertEqual([r['title'] for r in g_out['results']], ['Good'])


class CE070809PolishTest(unittest.TestCase):
    """CE-OSS-07/08/09: keyword limit, google_serp cap, dossier_doctor flag, blank query, MCP schemas."""

    def test_more_than_100_keywords_raises_dataforseo_error(self):
        kws = ['kw%d' % i for i in range(101)]
        with self.assertRaises(dataforseo.DataForSEOError) as ctx:
            dataforseo.search_volume(kws, allowed=True)
        self.assertIn('100', str(ctx.exception))

    def test_google_serp_caps_limit_at_10(self):
        items = [
            {'type': 'organic', 'title': 'R%d' % i, 'url': 'https://example.com/%d' % i, 'description': ''}
            for i in range(15)
        ]
        resp = {
            'status_code': 20000, 'tasks_error': 0, 'cost': 0.01,
            'tasks': [{'status_code': 20000, 'result': [{'items': items}]}],
        }
        with mock.patch.object(dataforseo, '_post_tier1', return_value=resp):
            out = dataforseo.google_serp('indie', limit=25, allowed=True)
        self.assertEqual(len(out['results']), 10)

    def test_dossier_doctor_mcp_includes_mcp_dossier_live(self):
        with mock.patch.object(dossier_service, 'doctor', side_effect=lambda target=None: {'tier1': 'disabled'}):
            off = mcp_server.handle(_rpc(1, 'tools/call', {'name': 'dossier_doctor', 'arguments': {}}), dossier_live=False)
            on = mcp_server.handle(_rpc(2, 'tools/call', {'name': 'dossier_doctor', 'arguments': {}}), dossier_live=True)
        self.assertFalse(off['result']['isError'])
        self.assertIs(off['result']['structuredContent']['mcp_dossier_live'], False)
        self.assertIs(on['result']['structuredContent']['mcp_dossier_live'], True)
        # CLI doctor() itself remains unchanged
        self.assertNotIn('mcp_dossier_live', dossier_service.doctor())

    def test_dossier_scan_splits_env_error_from_argument_error(self):
        res_env = mcp_server.handle(
            _rpc(1, 'tools/call', {'name': 'dossier_scan', 'arguments': {'target': '9100001', 'live': True}}),
            dossier_live=False,
        )
        self.assertTrue(res_env['result']['isError'])
        self.assertIn('GAMECROWDS_ENABLE_DOSSIER_LIVE=1', res_env['result']['content'][0]['text'])

        res_args = mcp_server.handle(
            _rpc(2, 'tools/call', {'name': 'dossier_scan', 'arguments': {'target': '9100001', 'live': True}}),
            dossier_live=True,
        )
        self.assertTrue(res_args['result']['isError'])
        self.assertIn('Select an existing run and providers', res_args['result']['content'][0]['text'])

    def test_blank_bluesky_query_rejected_without_network_call(self):
        with mock.patch.object(bluesky, '_urlopen', side_effect=AssertionError('should not call network')):
            for q in ('', '   ', '\t\n'):
                with self.subTest(query=repr(q)):
                    with self.assertRaises(bluesky.BlueskyError):
                        bluesky.search_posts(q)

    def test_steam_rejects_oversized_response(self):
        big = b'x' * (steam.MAX_RESPONSE_BYTES + 1)
        with mock.patch.object(steam, '_urlopen', return_value=_mock_resp(big)):
            with mock.patch.dict(os.environ, {'GAMECROWDS_STEAM_BASE': 'http://127.0.0.1:1/fake/'}):
                with self.assertRaises(steam.SteamError):
                    steam.app_news('9100001')

    def test_all_17_mcp_schemas_have_additional_properties_false_and_comp_reviews_max_length(self):
        res = mcp_server.handle(_rpc(1, 'tools/list'))
        tools = res['result']['tools']
        self.assertEqual(len(tools), 17)
        for tool in tools:
            with self.subTest(tool=tool['name']):
                self.assertIs(tool['inputSchema'].get('additionalProperties'), False)
        comp_reviews = next(t for t in tools if t['name'] == 'comp_reviews')
        self.assertEqual(comp_reviews['inputSchema']['properties']['app'].get('maxLength'), 300)


if __name__ == '__main__':
    unittest.main()
