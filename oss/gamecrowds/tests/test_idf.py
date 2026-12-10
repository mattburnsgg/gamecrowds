"""Local scoring setup through the CLI and MCP, with an invented provider world."""
import contextlib
import io
import json
import math
import os
from pathlib import Path
import sqlite3
from unittest.mock import patch

from helpers import StandinCase, world
from gamecrowds import cli, comps, idf, mcp_server


class IDFSetup(StandinCase):
    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
            return cli.main(list(args)), errors

    def mcp(self, name, **arguments):
        return mcp_server.handle({'id': 1, 'method': 'tools/call',
                                  'params': {'name': name, 'arguments': arguments}})['result']

    def invalid_table(self):
        invalid = Path(self.home) / 'invalid.tsv'
        invalid.write_text('invalid table\n', encoding='utf-8')
        return str(invalid)

    def test_invalid_idf_leaves_no_store_or_provider_requests(self):
        home = Path(self.home)
        invalid = self.invalid_table()
        for setting in (str(invalid),):
            with self.subTest(setting=bool(setting)), patch.dict(os.environ, {
                'GAMECROWDS_HOME': str(home / 'uncreated'), 'GAMECROWDS_IDF_PATH': setting,
            }):
                for cmd, tool in (('comps', 'find_comps'), ('leads', 'find_leads')):
                    with self.subTest(cmd=cmd):
                        code, errors = self.cli(cmd, '9100001')
                        self.assertEqual(code, 1)
                        self.assertIn('GAMECROWDS_IDF_PATH', errors.getvalue())
                        result = self.mcp(tool, steam_url='9100001')
                        self.assertTrue(result['isError'])
                        self.assertIn('GAMECROWDS_IDF_PATH', result['content'][0]['text'])
                        self.assertFalse((home / 'uncreated').exists())
                        self.assertEqual(self.srv.requests, [])

    def test_warm_and_manual_leads_need_no_idf(self):
        with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': ''}):
            self.store.put_comp_set('9100001', {'served': []})
            self.assertEqual(self.cli('leads', '9100001')[0], 0)
            self.assertFalse(self.mcp('find_leads', steam_url='9100001')['isError'])
            self.assertEqual(self.cli('leads', '9100001', '--comps', '9200001')[0], 0)
            self.assertFalse(self.mcp('find_leads', steam_url='9100001', comps=['9200001'])['isError'])
            self.assertEqual(self.cli('comps', '9100001')[0], 0)

    def test_unset_idf_scores_comps_with_equal_tag_weights(self):
        with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': ''}):
            self.assertEqual(idf.load_scoring(), ({}, 1.0, False))
            code, errors = self.cli('comps', '9100001')
            self.assertEqual(code, 0)
            self.assertEqual(errors.getvalue(), '')
            result = self.mcp('find_comps', steam_url='9100001')
            self.assertFalse(result['isError'])
            body = json.loads(result['content'][0]['text'])
            self.assertEqual(body['tag_weights'], 'equal')
            self.assertEqual(body['scoring_note'], idf.EQUAL_NOTE)
            self.assertTrue(body['served'])
            self.assertNotIn('GAMECROWDS_IDF_PATH', result['content'][0]['text'].split('scoring_note')[0])
        body = json.loads(self.mcp('find_comps', steam_url='9100001')['content'][0]['text'])
        self.assertEqual(body['tag_weights'], 'custom')
        self.assertEqual(body['scoring_note'], idf.CUSTOM_NOTE)

    def test_equal_weights_score_shared_tags_without_a_table(self):
        items = {str(key): value for key, value in world.ITEMS.items()}
        names = {str(key): value for key, value in world.TAGS.items()}
        pool = [{'candidate_appid': str(app), 'source': 'you', 'position': index}
                for index, app in enumerate((9200001, 9200002, 9200003, 9200010), 1)]
        with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': ''}):
            weights, maximum, custom = idf.load_scoring()
            served = comps.score(items, names, ['9100001', '9100002'], pool, [], weights, maximum)['served']
        self.assertFalse(custom)
        self.assertTrue(served)
        self.assertTrue(all(0 < float(row['score']) <= 1 for row in served))

    def test_preflight_leaves_existing_database_and_sidecars_untouched(self):
        home = Path(self.home)
        invalid = self.invalid_table()
        before = {p.name: p.read_bytes() for p in home.iterdir()}
        with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': invalid}):
            self.assertTrue(self.mcp('find_leads', steam_url='9100002')['isError'])
            self.assertTrue(self.mcp('find_comps', steam_url='9100001')['isError'])
        self.assertEqual({p.name: p.read_bytes() for p in home.iterdir()}, before)
        self.assertEqual(self.srv.requests, [])

    def test_saved_demo_needs_cached_parent_but_never_auto_scores(self):
        with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': self.invalid_table()}):
            self.store.put_comp_set('9100001', {'served': []})
            self.assertTrue(self.mcp('find_leads', steam_url='9100002')['isError'])
            self.assertEqual(self.srv.requests, [])
            self.store.put_items({'9100002': {'success': 1, 'type': 1, 'related_items': {'parent_appid': 9100001}}})
            self.assertFalse(self.mcp('find_leads', steam_url='9100002')['isError'])

    def test_stale_demo_parent_cannot_bypass_preflight(self):
        self.store.put_comp_set('9100001', {'served': []})
        demo = {'success': 1, 'type': 1, 'related_items': {'parent_appid': 9100001}}
        home = Path(self.home)
        invalid = self.invalid_table()
        for fetched in ('2000-01-01T00:00:00Z', 'bad-date'):
            self.store.put_items({'9100002': demo}, fetched_at=fetched)
            before = {p.name: p.read_bytes() for p in home.iterdir()}
            with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': invalid}), \
                    patch('gamecrowds.cli.Store', side_effect=AssertionError('opened writable Store')), \
                    patch('gamecrowds.mcp_server.Store', side_effect=AssertionError('opened writable Store')):
                code, errors = self.cli('leads', '9100002')
                self.assertEqual(code, 1)
                self.assertIn('GAMECROWDS_IDF_PATH', errors.getvalue())
                self.assertTrue(self.mcp('find_leads', steam_url='9100002')['isError'])
            self.assertEqual({p.name: p.read_bytes() for p in home.iterdir()}, before)
            self.assertEqual(self.srv.requests, [])

    def test_wal_without_sidecars_is_not_probed_immutably(self):
        home = Path(self.home)
        database = Path(self.store.path)
        self.store.put_comp_set('9100001', {'served': []})
        self.store.close()
        # Use a separate SQLite connection only to construct this isolated fixture.
        with contextlib.closing(sqlite3.connect(database)) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
        invalid = self.invalid_table()
        before = {p.name: p.read_bytes() for p in home.iterdir()}
        with patch.dict(os.environ, {'GAMECROWDS_IDF_PATH': invalid}):
            self.assertTrue(self.mcp('find_leads', steam_url='9100001')['isError'])
        self.assertEqual({p.name: p.read_bytes() for p in home.iterdir()}, before)
        self.assertEqual(self.srv.requests, [])

    def test_unsafe_paths_fail_before_disk_io(self):
        for path in ('https://example.invalid/file', 'javascript:file', r'\\host\share\file', r'\\?\C:\file'):
            with self.subTest(path=path), patch.object(Path, 'lstat', side_effect=AssertionError('disk I/O')):
                with self.assertRaises(idf.IDFError):
                    idf.load_idf(path)
        if os.name == 'nt':
            with patch.object(idf, 'windows_drive_type', return_value=4) as drive_type, \
                    patch.object(Path, 'lstat', side_effect=AssertionError('disk I/O')):
                with self.assertRaisesRegex(idf.IDFError, 'local filesystem'):
                    idf.load_idf(r'Z:\invented\table.tsv')
                drive_type.assert_called_once_with('Z:\\')

    def test_idf_build_matches_document_frequencies_and_refuses_overwrite(self):
        source, output = Path(self.home) / 'corpus.json', Path(self.home) / 'output.tsv'
        source.write_text(json.dumps({'documents': [
            {'id': 'a', 'tag_ids': [9, 2, 9]}, {'id': 'b', 'tag_ids': [2]},
        ]}), encoding='utf-8')
        self.assertEqual(self.cli('idf-build', str(source), str(output))[0], 0)
        original = output.read_bytes()
        self.assertIn(b'2\ttag-2\t2\t0.000000', original)
        self.assertIn(b'9\ttag-9\t1\t0.693147', original)
        self.assertEqual(self.cli('idf-build', str(source), str(output))[0], 1)
        self.assertEqual(output.read_bytes(), original)
        self.assertEqual(self.srv.requests, [])

    def test_build_rejects_duplicate_documents_and_unsupported_output(self):
        source, output = Path(self.home) / 'corpus.json', Path(self.home) / 'output.tsv'
        one = {'id': 'x', 'tag_ids': [1]}
        source.write_text(json.dumps({'documents': [one, one]}), encoding='utf-8')
        with self.assertRaisesRegex(idf.IDFError, 'unique'):
            idf.build_idf(source, output)
        self.assertFalse(output.exists())
        with self.assertRaisesRegex(idf.IDFError, 'different'):
            idf.build_idf(source, source)
        source.write_text(json.dumps({'documents': [one]}), encoding='utf-8')
        with patch.object(os, 'link', side_effect=OSError('unsupported')):
            with self.assertRaisesRegex(idf.IDFError, 'supports hard links'):
                idf.build_idf(source, output)
        self.assertFalse(output.exists())
        self.assertEqual(list(Path(self.home).glob('.idf-*')), [])

    def test_tsv_rejects_bad_weights_and_preserves_rounded_values(self):
        table = Path(self.home) / 'weights.tsv'
        header = '# library size N=2 games; idf = ln(N / df); unseen tag idf = ln(N) = 0.693147\n'
        columns = 'tagid\ttag\tdf\tidf\n'
        good = '1\ttag-1\t1\t0.693147\n'
        for row in (good + good, good.replace('0.693147', 'NaN'), good.replace('0.693147', '0.693146'),
                    good.replace('\t1\t0.', '\t3\t0.'), good.replace('1\t', '4294967296\t', 1)):
            table.write_text(header + columns + row, encoding='utf-8')
            with self.subTest(row=row), self.assertRaises(idf.IDFError):
                idf.load_idf(table)
        table.write_text(header + columns + good, encoding='utf-8')
        self.assertEqual(idf.load_idf(table), ({1: 0.693147}, math.log(2)))

    def test_two_invented_corpora_can_change_comp_rank(self):
        source, output = Path(self.home) / 'corpus.json', Path(self.home) / 'output.tsv'
        source.write_text(json.dumps({'documents': [
            {'id': 'x', 'tag_ids': world.HORROR_PUZZLE}, {'id': 'y', 'tag_ids': [1664, 492, 4182]},
        ]}), encoding='utf-8')
        idf.build_idf(source, output)
        first = idf.load_idf()
        second = idf.load_idf(output)
        items = {str(key): value for key, value in world.ITEMS.items()}
        names = {str(key): value for key, value in world.TAGS.items()}
        pool = [{'candidate_appid': str(app), 'source': 'you', 'position': index}
                for index, app in enumerate((9200001, 9200002, 9200003, 9200010), 1)]
        orders = [[row['appid'] for row in comps.score(items, names, ['9100001', '9100002'], pool, [],
                                                      weights, maximum)['served']]
                  for weights, maximum in (first, second)]
        self.assertEqual(set(orders[0]), set(orders[1]))
        self.assertNotEqual(orders[0], orders[1])
