"""Verify the installed console entry point and MCP with synthetic loopback data."""
from datetime import datetime, timezone
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import unittest

import gamecrowds


TESTS = Path(__file__).resolve().parents[1] / "tests"
sys.path[:0] = [str(TESTS), str(TESTS / "fixtures")]
import standin
import world


class InstalledSmoke(unittest.TestCase):
    def test_installed_license_metadata_and_files(self):
        package = distribution("gamecrowds")
        self.assertEqual(package.metadata["License-Expression"], "AGPL-3.0-or-later")
        license_files = {"LICENSE", "NOTICE"}
        self.assertEqual(set(package.metadata.get_all("License-File", [])), license_files)
        for name in license_files:
            entries = [entry for entry in package.files if entry.as_posix().endswith(f".dist-info/licenses/{name}")]
            self.assertEqual(len(entries), 1, name)
            original = TESTS.parent / name
            self.assertEqual(package.locate_file(entries[0]).read_bytes(), original.read_bytes())

    def test_cli_and_mcp(self):
        self.assertTrue(Path(gamecrowds.__file__).is_relative_to(Path(sys.prefix)))
        files = distribution('gamecrowds').files
        self.assertFalse(any(path.name == 'idf-frozen.tsv' for path in files))
        exe = Path(sysconfig.get_path("scripts")) / ("gamecrowds.exe" if os.name == "nt" else "gamecrowds")
        server = standin.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory(prefix="gamecrowds-smoke-") as home:
            env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR") if key in os.environ}
            env.update(standin.env_for(server))
            env.update(
                GAMECROWDS_HOME=home,
                GAMECROWDS_YOUTUBE_API_KEY=world.DUMMY_KEY,
                NO_PROXY="127.0.0.1",
                HTTP_PROXY="http://127.0.0.1:1",
                HTTPS_PROXY="http://127.0.0.1:1",
                PYTHONUTF8="1",
            )

            def cli(*args, input=None, code=0):
                result = subprocess.run(
                    [str(exe), *args], input=input, capture_output=True,
                    encoding="utf-8", env=env, cwd=home, timeout=30,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                return result.stdout if code == 0 else result.stderr

            game, comp = "9100001", "9200001"
            db = Path(home) / 'gamecrowds.sqlite3'
            env['GAMECROWDS_IDF_PATH'] = str(Path(home) / 'invalid.tsv')
            Path(env['GAMECROWDS_IDF_PATH']).write_text('invalid\n', encoding='utf-8')
            self.assertIn('GAMECROWDS_IDF_PATH', cli('comps', game, code=1))
            self.assertIn('GAMECROWDS_IDF_PATH', cli('leads', game, code=1))
            self.assertFalse(db.exists())
            self.assertEqual(server.requests, [])
            failed = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "find_comps", "arguments": {"steam_url": game}}}
            failure = json.loads(cli('mcp', input=json.dumps(failed) + '\n'))['result']
            self.assertTrue(failure['isError'])
            self.assertIn('GAMECROWDS_IDF_PATH', failure['content'][0]['text'])
            self.assertFalse(db.exists())
            self.assertEqual(server.requests, [])
            env.pop('GAMECROWDS_IDF_PATH')
            equal = cli('comps', game)
            self.assertIn('Cellar Door', equal)
            self.assertIn('equal tag weights', equal)
            output = Path(home) / 'local-tags.tsv'
            fixture = TESTS / 'fixtures' / 'idf_corpus_synthetic.json'
            self.assertIn('8 documents', cli('idf-build', str(fixture), str(output)))
            env['GAMECROWDS_IDF_PATH'] = str(output)
            self.assertIn("Cellar Door", cli("comps", game))
            self.assertIn("to check", cli("track", game))
            self.assertIn("Night Owl Plays", cli("leads", game, "--comps", comp))
            self.assertIn("[email removed]", cli("reviews", comp))
            sample_path = TESTS / "fixtures" / "dataforseo_content_analysis_synthetic.json"
            sample = json.loads(cli("--json", "outlet-sample", str(sample_path)))
            self.assertEqual(sample["mode"], "offline-sample")
            self.assertEqual(len(sample["outlets"]), 2)
            self.assertIsNone(sample["reported_cost_usd"])
            self.assertIn("retired", cli("outlet-search", "Fixture", "--live", "--allow-paid", code=1))
            before_dossier = len(server.requests)
            self.assertEqual(json.loads(cli("doctor"))["tier1"], "disabled")
            dossier_run = json.loads(cli("scan", "3205260", "--comps", "9200001", "9200002", "9200003",
                                         "--title", "Barty's Adventure"))
            self.assertFalse(dossier_run["discovery_ran"])
            run = dossier_run["run"]
            # One shared view time, so the CLI and MCP exports compare byte for byte across a clock tick.
            as_of = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            exact_json = cli("export", run, "dossier", "--format", "json", "--as-of", as_of)
            self.assertEqual(json.loads(exact_json)["target"]["verification"], "unverified")
            self.assertTrue(cli("export", run, "dossier", "--format", "csv").startswith('"bucket"'))
            self.assertTrue(cli("export", run, "dossier", "--format", "markdown").startswith("# Barty"))
            self.assertEqual(len(server.requests), before_dossier)

            queries = (
                ("find_comps", {"steam_url": game}, "served"),
                ("track_coverage", {"steam_url": game}, "counts"),
                ("find_leads", {"steam_url": game, "comps": [comp]}, "leads"),
                ("comp_reviews", {"app": comp}, "reviews"),
            )
            messages = [
                {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                            "clientInfo": {"name": "release-smoke", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                *({"jsonrpc": "2.0", "id": index, "method": "tools/call",
                   "params": {"name": name, "arguments": args}}
                  for index, (name, args, _) in enumerate(queries, 1)),
                {"jsonrpc": "2.0", "id": 5, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                 "params": {"name": "dossier_export", "arguments": {"run": run, "format": "json", "as_of": as_of}}},
            ]
            output = cli("mcp", input="".join(json.dumps(message) + "\n" for message in messages))
            replies = {reply["id"]: reply["result"] for reply in map(json.loads, output.splitlines())}
            self.assertEqual(replies[0]["serverInfo"]["name"], "gamecrowds")
            self.assertEqual(len(replies[5]["tools"]), 17)
            self.assertNotIn("find_outlets", {tool["name"] for tool in replies[5]["tools"]})
            self.assertEqual(replies[6]["structuredContent"]["text"], exact_json)
            for index, (name, _, field) in enumerate(queries, 1):
                with self.subTest(tool=name):
                    reply = replies[index]
                    self.assertFalse(reply["isError"], reply)
                    self.assertTrue(reply["structuredContent"][field])
            env.pop('GAMECROWDS_IDF_PATH')
            self.assertIn('spent', cli('leads', game))
            self.assertIn('Night Owl Plays', cli('leads', game, '--comps', comp))
            youtube = [query for path, query in server.requests if path.startswith("/youtube/")]
            self.assertTrue(youtube)
            self.assertTrue(all("key" not in query for query in youtube))
            self.assertTrue(server.youtube_keys)
            self.assertTrue(all(k == world.DUMMY_KEY for k in server.youtube_keys))


if __name__ == "__main__":
    unittest.main(verbosity=2)
