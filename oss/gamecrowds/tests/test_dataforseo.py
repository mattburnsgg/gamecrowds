"""Offline sample and retired Content Analysis entrypoint tests."""
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest import mock

import helpers  # adds the source tree to the test search path
from gamecrowds import cli, dataforseo, mcp_server


FIXTURE = Path(__file__).with_name("fixtures") / "dataforseo_content_analysis_synthetic.json"


def fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class ContentAnalysis(unittest.TestCase):
    def test_sample_reads_links_and_does_not_infer_a_publication_date(self):
        result = dataforseo.read_sample(FIXTURE)
        self.assertEqual(result["mode"], "offline-sample")
        self.assertEqual(len(result["outlets"]), 2)
        self.assertEqual(result["outlets"][0]["published_at"], "2026-11-21T15:00:00Z")
        self.assertIsNone(result["outlets"][1]["published_at"])
        self.assertIsNone(result["reported_cost_usd"])

    def test_sample_rejects_remote_and_device_paths_before_filesystem_access(self):
        for prefix, path in (
            ("UNC backslashes", r"\\fixture-host\share\sample.json"),
            ("UNC slashes", "//fixture-host/share/sample.json"),
            ("mixed separators", r"\/fixture-host/share/sample.json"),
            ("UNC namespace", r"\\?\UNC\fixture-host\share\sample.json"),
            ("device namespace", r"\\.\pipe\fixture"),
            ("NT namespace", r"\??\UNC\fixture-host\share\sample.json"),
            ("NT device path", r"\DEVICE\NamedPipe\fixture"),
            ("file URL", "file://fixture-host/share/sample.json"),
            ("device name", "NUL.json"),
        ):
            with self.subTest(prefix=prefix), mock.patch.object(dataforseo, "Path") as filesystem:
                filesystem.return_value.is_file.return_value = False
                with self.assertRaises(dataforseo.DataForSEOError):
                    dataforseo.read_sample(path)
                self.assertEqual(filesystem.call_count, 0, "Blocked paths must not reach Path")

    def test_empty_results_are_not_reported_as_provider_errors(self):
        payload = fixture()
        payload["tasks"][0].update(result_count=0, result=None)
        self.assertEqual(dataforseo.normalize_response(payload)["outlets"], [])

    def test_bad_envelope_and_bounded_response_errors_do_not_expose_raw_text(self):
        for change in ({"status_code": 40000}, {"tasks_error": 1}, {"tasks_count": 2}):
            payload = fixture()
            payload.update(change, status_message="secret marker")
            with self.subTest(change=change), self.assertRaises(dataforseo.DataForSEOError) as error:
                dataforseo.normalize_response(payload)
            self.assertNotIn("secret marker", str(error.exception))
        payload = fixture()
        payload["tasks"][0]["result"][0]["items_count"] = 3
        with self.assertRaises(dataforseo.DataForSEOError):
            dataforseo.normalize_response(payload)
        with self.assertRaisesRegex(dataforseo.DataForSEOError, "too large"):
            dataforseo.decode_json(b" " * (dataforseo.MAX_BYTES + 1))

    def test_unsafe_links_and_duplicate_rows_are_not_displayed(self):
        payload = fixture()
        result = payload["tasks"][0]["result"][0]
        first = result["items"][0]
        first["content_info"]["main_title"] = "Out\ntlet\x1b name contact@example.invalid"
        bad = {"type": first["type"], "content_info": {}}
        result["items"].extend([
            dict(first),
            dict(bad, url="javascript:alert(1)"),
            dict(bad, url="https://unsafe@outlet.example/article"),
            dict(bad, url="https://outlet.example/%0aarticle"),
        ])
        result["items_count"] = len(result["items"])
        result["total_count"] = result["items_count"]
        normalized = dataforseo.normalize_response(payload)
        self.assertEqual((normalized["duplicates"], normalized["skipped"]), (1, 3))
        self.assertEqual(normalized["outlets"][0]["title"], "Out tlet name [email removed]")

    def test_direct_live_search_is_disabled_even_with_credentials_and_transport(self):
        transport = mock.Mock(return_value=FIXTURE.read_bytes())
        with mock.patch.dict("os.environ", {"DATAFORSEO_LOGIN": "fixture-user", "DATAFORSEO_PASSWORD": "fixture-secret"}):
            with self.assertRaisesRegex(dataforseo.DataForSEOError, "retired"):
                dataforseo.search("Lantern Hollow", allowed=True, transport=transport)
        transport.assert_not_called()

    def test_normalization_cannot_reassemble_a_credential_in_visible_output(self):
        credential = "local-" + "fixture-echo"
        payload = fixture()
        first, second = payload["tasks"][0]["result"][0]["items"]
        first["content_info"]["main_title"] = "An " + credential[:7] + "\u200b" + credential[7:] + " mention"
        second["url"] = "https://" + credential.upper() + ".example/article"
        result = dataforseo.normalize_response(payload, secrets=(credential,))
        self.assertNotIn(credential, json.dumps(result))
        self.assertEqual(result["outlets"][0]["title"], "An [removed] mention")
        self.assertEqual(result["skipped"], 1)


class EntryPoints(unittest.TestCase):
    def test_cli_old_flags_fail_closed_and_sample_still_works(self):
        with mock.patch.dict("os.environ", {"DATAFORSEO_LOGIN": "fixture-user", "DATAFORSEO_PASSWORD": "fixture-secret"}):
            for flags in ([], ["--live"], ["--allow-paid"], ["--live", "--allow-paid"]):
                with contextlib.redirect_stderr(io.StringIO()) as error, self.subTest(flags=flags):
                    self.assertEqual(cli.main(["outlet-search", "Lantern Hollow", *flags]), 1)
                self.assertIn("retired", error.getvalue())
                self.assertNotIn("fixture-secret", error.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(["--json", "outlet-sample", str(FIXTURE)]), 0)
        self.assertEqual(json.loads(output.getvalue())["mode"], "offline-sample")

    def test_old_mcp_startup_value_does_not_register_or_call_find_outlets(self):
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "find_outlets", "arguments": {"keyword": "test", "allow_paid": True}}},
        ]
        with mock.patch.dict("os.environ", {"GAMECROWDS_ENABLE_DATAFORSEO_PAID": "1"}):
            wire = io.StringIO("".join(json.dumps(msg) + "\n" for msg in messages))
            output = io.StringIO()
            self.assertEqual(mcp_server.serve(wire, output), 0)
        listing, call = map(json.loads, output.getvalue().splitlines())
        self.assertNotIn("find_outlets", {tool["name"] for tool in listing["result"]["tools"]})
        self.assertIn("error", call)


if __name__ == "__main__":
    unittest.main()
