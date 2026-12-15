"""The MCP server's protocol handling, and one offline end-to-end run: the command-line tool and the MCP
server as separate processes against the local stand-in, then a leak check over the whole data folder."""
import io
import json
import os
import re
import subprocess
import sys
import unittest

import helpers
import world
from gamecrowds import mcp_server

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'


def rpc(i, method, params=None):
    m = {'jsonrpc': '2.0', 'id': i, 'method': method}
    if params is not None:
        m['params'] = params
    return m


class Protocol(helpers.StandinCase):
    def test_initialize_and_list(self):
        r = mcp_server.handle(rpc(1, 'initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '0'}}))
        self.assertEqual(r['result']['protocolVersion'], '2025-06-18')
        self.assertEqual(r['result']['serverInfo']['name'], 'gamecrowds')
        r = mcp_server.handle(rpc(1, 'initialize', {'protocolVersion': '1999-01-01'}))
        self.assertEqual(r['result']['protocolVersion'], mcp_server.PROTOCOL_VERSIONS[0])
        self.assertIsNone(mcp_server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        names = [t['name'] for t in mcp_server.handle(rpc(2, 'tools/list'))['result']['tools']]
        self.assertEqual(names, ['find_comps', 'track_coverage', 'list_coverage', 'find_leads', 'export_csv', 'comp_reviews',
                                 'quota_status', 'refresh_data', 'dossier_doctor', 'dossier_scan',
                                 'dossier_dedupe', 'dossier_export',
                                 'steam_news', 'steam_top_played', 'bluesky_posts', 'youtube_channel_feed', 'dataforseo_signals'])
        self.assertNotIn('confirm', ' '.join(names))   # decisions stay with the developer, on the command line

    def test_launch_readiness_schemas_annotations_and_providers(self):
        tools = mcp_server.handle(rpc(10, 'tools/list'))['result']['tools']
        self.assertEqual(len(tools), 17)
        for tool in tools:
            self.assertIn('destructiveHint', tool['annotations'], tool['name'])
            self.assertFalse(tool['annotations']['destructiveHint'], tool['name'])
            for prop_name, prop_schema in tool['inputSchema'].get('properties', {}).items():
                self.assertIsInstance(prop_schema.get('description'), str, (tool['name'], prop_name))
                self.assertTrue(prop_schema['description'].strip(), (tool['name'], prop_name))

        scan = next(t for t in tools if t['name'] == 'dossier_scan')
        self.assertEqual(scan['inputSchema']['properties']['providers']['items']['enum'], ['youtube', 'twitch', 'igdb'])
        with self.assertRaises(ValueError):
            mcp_server.validate(scan, {'target': '9100001', 'providers': ['tiktok']})

        bad_provider = mcp_server.handle(rpc(11, 'tools/call', {
            'name': 'dossier_scan',
            'arguments': {'target': '9100001', 'providers': ['tiktok']},
        }))
        self.assertTrue(bad_provider['result']['isError'])
        msg = bad_provider['result']['content'][0]['text']
        self.assertTrue(msg.startswith('gamecrowds: '), msg)
        self.assertNotIn(';', msg)

    def test_initialize_negotiation_zero_id_and_instructions(self):
        for ver in mcp_server.PROTOCOL_VERSIONS:
            res = mcp_server.handle(rpc(0, 'initialize', {'protocolVersion': ver}))
            self.assertEqual(res['id'], 0)
            self.assertEqual(res['result']['protocolVersion'], ver)
        future = mcp_server.handle(rpc(0, 'initialize', {'protocolVersion': '2099-01-01'}))
        self.assertEqual(future['id'], 0)
        self.assertEqual(future['result']['protocolVersion'], mcp_server.PROTOCOL_VERSIONS[0])
        instr = future['result']['instructions']
        self.assertIn('dossier_doctor', instr)
        self.assertIn('GAMECROWDS_ENABLE_DOSSIER_LIVE=1', instr)
        self.assertNotIn(';', instr)

    def test_tool_call_and_errors(self):
        r = mcp_server.handle(rpc(3, 'tools/call', {'name': 'find_comps', 'arguments': {'steam_url': URL}}))
        self.assertFalse(r['result']['isError'])
        self.assertEqual(r['result']['structuredContent']['label'], 'edit before use')
        self.assertEqual(json.loads(r['result']['content'][0]['text'])['game']['name'], 'Lantern Hollow')
        r = mcp_server.handle(rpc(4, 'tools/call', {'name': 'find_comps', 'arguments': {'steam_url': 'not a url'}}))
        self.assertTrue(r['result']['isError'])
        r = mcp_server.handle(rpc(5, 'tools/call', {'name': 'delete_everything', 'arguments': {}}))
        self.assertEqual(r['error']['code'], -32602)
        r = mcp_server.handle(rpc(6, 'nope'))
        self.assertEqual(r['error']['code'], -32601)

    def test_serve_over_streams(self):
        lines = '\n'.join(json.dumps(m) for m in [rpc(1, 'initialize', {'protocolVersion': '2025-06-18'}),
                                                    {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                                                    rpc(2, 'ping')]) + '\nnot json\n'
        out = io.StringIO()
        mcp_server.serve(io.StringIO(lines), out)
        resps = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([r.get('id') for r in resps], [1, 2, None])
        self.assertEqual(resps[2]['error']['code'], -32700)


class EndToEnd(helpers.StandinCase):
    def env(self):
        e = dict(os.environ)
        e['PYTHONPATH'] = helpers.SRC + os.pathsep + e.get('PYTHONPATH', '')
        e.pop('PYTHONIOENCODING', None)    # the tool must not depend on it (OSS1a-04)
        e.pop('PYTHONUTF8', None)
        return e

    def cli(self, *args):
        p = subprocess.run([sys.executable, '-m', 'gamecrowds'] + list(args), env=self.env(), capture_output=True, text=True,
                           encoding='utf-8', timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_cli_then_mcp_then_leak_check(self):
        out = self.cli('comps', URL, '--candidates', '9200011')
        self.assertIn('Cellar Door', out)
        self.assertIn('edit them before you use them', out)
        self.cli('edit-comps', URL, '--add', '9200002')
        out = self.cli('track', URL, '--pages', '2')
        self.assertIn('10 videos returned, 5 to check, 3 filtered out with a reason, 2 not about it. 2 searches, 1 unit spent.', out)
        self.cli('confirm', URL, 'vidLH00001', '--stage', 'full release', '--format', 'first look', '--language', 'en')
        out = self.cli('coverage', URL, '--status', 'confirmed')
        self.assertIn('vidLH00001', out)
        out = self.cli('leads', URL)
        self.assertIn('Night Owl Plays', out)
        out = self.cli('export', URL, 'leads', '--out', os.path.join(self.home, 'leads.csv'))
        self.assertIn('Wrote 3 rows', out)
        out = self.cli('coverage', URL, '--status', 'confirmed')
        self.assertIn('matched on: Steam link in the description', out)

        # The MCP server as its own process, spoken to over stdin and stdout.
        msgs = [rpc(1, 'initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'e2e', 'version': '0'}}),
                {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                rpc(2, 'tools/list'),
                rpc(3, 'tools/call', {'name': 'list_coverage', 'arguments': {'steam_url': URL, 'status': 'confirmed'}}),
                rpc(4, 'tools/call', {'name': 'find_leads', 'arguments': {'steam_url': URL, 'comps': ['9200010']}}),
                rpc(5, 'tools/call', {'name': 'export_csv', 'arguments': {'steam_url': URL, 'kind': 'coverage', 'name': 'my coverage'}}),
                rpc(6, 'tools/call', {'name': 'comp_reviews', 'arguments': {'app': '9200001', 'count': 5}}),
                rpc(7, 'tools/call', {'name': 'quota_status', 'arguments': {}}),
                rpc('requête-été', 'tools/call', {'name': 'find_comps', 'arguments': {'steam_url': 'jeu-été'}})]
        # Raw UTF-8 bytes on stdin, and no PYTHONIOENCODING: the server decodes them as UTF-8 itself.
        raw = ('\n'.join(json.dumps(m, ensure_ascii=False) for m in msgs) + '\n').encode('utf-8')
        p = subprocess.run([sys.executable, '-m', 'gamecrowds', 'mcp'], input=raw, env=self.env(), capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr.decode('utf-8', 'replace'))
        resps = {r['id']: r for r in map(json.loads, p.stdout.decode('utf-8').splitlines())}
        self.assertEqual(sorted(map(str, resps)), sorted(map(str, [1, 2, 3, 4, 5, 6, 7, 'requête-été'])))
        self.assertTrue(resps['requête-été']['result']['isError'])
        self.assertIn('jeu-été', resps['requête-été']['result']['content'][0]['text'])
        self.assertIn('matched_on', resps[3]['result']['structuredContent']['videos'][0])
        self.assertTrue(resps[5]['result']['structuredContent']['path'].endswith('my coverage.csv'))
        for i in (3, 4, 5, 6, 7):
            self.assertFalse(resps[i]['result']['isError'], resps[i])
        self.assertEqual([v['video_id'] for v in resps[3]['result']['structuredContent']['videos']], ['vidLH00001'])
        self.assertEqual([l['creator'] for l in resps[4]['result']['structuredContent']['leads']], ['Mixed Bag'])
        self.assertTrue(os.path.exists(resps[5]['result']['structuredContent']['path']))
        # track: 2 searches, 1 unit. leads over 6 saved comps: 6 searches, 3 videos + 1 channels = 4 units. find_leads on 1 comp: 1 search, 1 unit (channel cached).
        q = resps[7]['result']['structuredContent']
        self.assertEqual((q['searches_today'], q['units_today']), (2 + 6 + 1, 1 + 4 + 1))
        self.assertEqual((q['daily_searches'], q['daily_units']), (100, 10000))

        # Leak check over every file the tool wrote: no key, no page token, no description text, no email.
        data = helpers.all_bytes(self.home)
        self.assertNotIn(world.DUMMY_KEY.encode(), data)
        self.assertNotIn(world.PAGE_TOKEN.encode(), data)
        for v in world.VIDEOS.values():
            d = v['snippet']['description']
            if len(d) > 12:
                self.assertNotIn(d.encode('utf-8'), data)
        self.assertIsNone(re.search(rb'[\w.+-]+@[\w-]+\.[\w.-]+', data))
        # Every request went to the stand-in, and every YouTube request carried the dummy key only.
        yt = self.youtube_requests()
        self.assertTrue(yt)
        self.assertTrue(all('key' not in q for _, q in yt))
        self.assertTrue(self.srv.youtube_keys)
        self.assertTrue(all(k == world.DUMMY_KEY for k in self.srv.youtube_keys))

    def test_stdio_mcp_dossier_lifecycle(self):
        proc = subprocess.Popen(
            [sys.executable, '-B', '-m', 'gamecrowds', 'mcp'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.env(),
        )
        try:
            def call(msg):
                proc.stdin.write((json.dumps(msg, ensure_ascii=False) + '\n').encode('utf-8'))
                proc.stdin.flush()
                line = proc.stdout.readline()
                self.assertTrue(line, 'Expected JSON-RPC response line on stdout')
                return json.loads(line.decode('utf-8'))

            init = call(rpc(0, 'initialize', {'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'stdio-test', 'version': '1'}}))
            self.assertEqual(init['id'], 0)
            self.assertEqual(init['result']['protocolVersion'], '2025-11-25')
            self.assertIn('dossier_doctor', init['result']['instructions'])
            self.assertIn('GAMECROWDS_ENABLE_DOSSIER_LIVE=1', init['result']['instructions'])

            proc.stdin.write((json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) + '\n').encode('utf-8'))
            proc.stdin.flush()

            ping = call(rpc(1, 'ping'))
            self.assertEqual(ping['result'], {})

            listed = call(rpc(2, 'tools/list'))
            self.assertEqual(len(listed['result']['tools']), 17)

            quota = call(rpc(3, 'tools/call', {'name': 'quota_status', 'arguments': {}}))
            self.assertFalse(quota['result']['isError'], quota)

            doctor = call(rpc(4, 'tools/call', {'name': 'dossier_doctor', 'arguments': {'target': '9100001'}}))
            self.assertFalse(doctor['result']['isError'], doctor)

            scan = call(rpc(5, 'tools/call', {
                'name': 'dossier_scan',
                'arguments': {'target': '9100001', 'comps': ['9200001', '9200002', '9200003'], 'title': 'Lantern Hollow'},
            }))
            self.assertFalse(scan['result']['isError'], scan)
            run_id = scan['result']['structuredContent']['run']
            self.assertTrue(run_id.startswith('run:'), run_id)

            dedupe = call(rpc(6, 'tools/call', {'name': 'dossier_dedupe', 'arguments': {'run': run_id}}))
            self.assertFalse(dedupe['result']['isError'], dedupe)

            for idx, fmt in enumerate(('json', 'csv', 'markdown'), start=7):
                exp = call(rpc(idx, 'tools/call', {'name': 'dossier_export', 'arguments': {'run': run_id, 'format': fmt}}))
                self.assertFalse(exp['result']['isError'], exp)
                self.assertEqual(exp['result']['structuredContent']['format'], fmt)
                self.assertTrue(exp['result']['structuredContent']['text'].strip())

            proc.stdin.close()
            stderr = proc.stderr.read()
            rc = proc.wait(timeout=30)
            self.assertEqual(stderr, b'')
            self.assertEqual(rc, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
            if proc.stdout and not proc.stdout.closed:
                proc.stdout.close()
            if proc.stderr and not proc.stderr.closed:
                proc.stderr.close()


if __name__ == '__main__':
    unittest.main()
