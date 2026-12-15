"""Local dossier admission and storage tests with an isolated data directory."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import helpers  # adds the package source and blocks non-loopback sockets
from gamecrowds import dossier_store


class DossierStorage(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "dossier"

    def test_read_only_open_does_not_create_a_store(self):
        with dossier_store.connect(self.home, write=False) as db:
            self.assertIsNone(db)
        self.assertFalse(self.home.exists())

    def test_schema_two_vettings_survive_upgrade_only_with_unambiguous_review_binding(self):
        self.home.mkdir()
        path = self.home / dossier_store.NAME
        first = "2026-12-06T10:00:00Z"
        second = "2026-12-06T10:01:00Z"
        third = "2026-12-06T10:02:00Z"
        with closing(sqlite3.connect(path)) as db, db:
            for statement in (*dossier_store.SCHEMA, *dossier_store.SCHEMA_2):
                db.execute(statement)
            db.execute("INSERT INTO owner VALUES (1,'local:fixture')")
            db.execute("PRAGMA user_version=2")
            run = dossier_store.start_run(db, "123", ["321", "322", "323"], None)
            keys = tuple(dossier_store.record_capture(db, run, {
                "source": "owner", "kind": kind, "identity": kind, "expires": "2026-12-07T00:00:00Z",
                "payload": {"observed_at": first},
            }) for kind in ("identity", "community_thread", "community_rules"))
            db.executemany("INSERT INTO review(run,capture,reviewed_at,decision) VALUES (?,?,?,'confirmed')",
                           [(run, key, first) for key in keys])
            db.execute("INSERT INTO community_vetting VALUES (?,?,?,?,?)", (run, *keys, first))
        with dossier_store.connect(self.home, write=False) as db:
            self.assertEqual(dossier_store.community_vettings(db, run, first), {(*keys, 1, 2, 3): first})
        with dossier_store.connect(self.home, write=True) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertEqual(dossier_store.community_vettings(db, run, first), {(*keys, 1, 2, 3): first})
            dossier_store.review_capture(db, run, keys[2], first, "confirmed")
            self.assertEqual(dossier_store.community_vettings(db, run, first), {})
            dossier_store.review_capture(db, run, keys[2], second, "confirmed")
            dossier_store.vet_community(db, run, keys, (1, 2, 5), third)
            self.assertEqual(dossier_store.community_vettings(db, run, third), {(*keys, 1, 2, 5): third})
            self.assertEqual(db.execute("SELECT count(*) FROM community_vetting").fetchone()[0], 1)

    def test_same_operation_never_reserves_twice(self):
        with dossier_store.connect(self.home, write=True) as db:
            run = dossier_store.start_run(db, "123", ["321", "322", "323"], None)

        def reserve(_):
            with dossier_store.connect(self.home, write=True) as db:
                return dossier_store.reserve(db, run, "target", "youtube.search", "2026-12-06", 2)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(reserve, range(4)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 3)

    def test_failed_settlement_rolls_back_captures_and_keeps_attempt_pending(self):
        with dossier_store.connect(self.home, write=True) as db:
            run = dossier_store.start_run(db, "123", ["321", "322", "323"], None)
            self.assertTrue(dossier_store.reserve(db, run, "one", "youtube.search", "2026-12-06", 2))
            with patch.object(dossier_store, "record_capture", side_effect=ValueError("fixture failure")):
                with self.assertRaisesRegex(ValueError, "fixture failure"):
                    dossier_store.settle(db, run, "one", "complete", [object()])
            self.assertEqual(dossier_store.attempts(db, run)[0]["status"], "pending")
            self.assertEqual(dossier_store.captures(db, run), [])
        with dossier_store.connect(self.home, write=True) as competing:
            self.assertFalse(dossier_store.reserve(competing, run, "two", "youtube.search", "2026-12-06", 1))
            self.assertEqual(dossier_store.count_attempts(competing, "2026-12-06", "youtube.search"), 1)

    def test_competing_runs_share_the_local_quota_slot(self):
        with dossier_store.connect(self.home, write=True) as db:
            first = dossier_store.start_run(db, "123", ["321", "322", "323"], None)
            second = dossier_store.start_run(db, "124", ["321", "322", "323"], None)

        def reserve(run):
            with dossier_store.connect(self.home, write=True) as db:
                return dossier_store.reserve(db, run, "search", "youtube.search", "2026-12-06", 1)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(reserve, (first, second)), (True, False))


class ManualDossier(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "local"
        self.start = "2026-12-06T10:00:00Z"
        self.stop = "2026-12-06T11:00:00Z"

    def test_expiry_purge_does_not_create_a_store_or_contact_a_provider(self):
        from gamecrowds import dossier_service as service
        with patch("socket.socket.connect", side_effect=AssertionError("network prohibited")):
            self.assertEqual(service.purge_expired(home=self.home, now=self.stop)["expired_payloads"], 0)
            self.assertFalse(self.home.exists())

    def test_bad_capture_fields_and_malformed_url_fail_without_mutations(self):
        from gamecrowds import dossier_service as service
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        before = (self.home / dossier_store.NAME).read_bytes()
        with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_STEAM_MANUAL": "1",
                                      "GAMECROWDS_DOSSIER_REVIEW_LINKS": "1"}, clear=True):
            with self.assertRaises(service.DossierError):
                service.capture_manual(run, "identity", "https://[www.youtube.com", app_id="123",
                                       title="Fixture", subject="youtube:UCfixture", home=self.home, now=self.start)
            with self.assertRaises(service.DossierError):
                service.capture_manual(run, "steam_app", "https://store.steampowered.com/app/123/", app_id="123",
                                       title="Fixture", locale="en-US", pages=1, home=self.home, now=self.start)
        self.assertEqual((self.home / dossier_store.NAME).read_bytes(), before)

    def test_twitch_identity_requires_exact_native_provider_binding(self):
        from gamecrowds import dossier_service as service
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_REVIEW_LINKS": "1"}, clear=True):
            key = service.capture_manual(run, "identity", "https://www.twitch.tv/other_channel", app_id="123",
                                         title="Fixture", subject="twitch:987", home=self.home, now=self.start)
            with self.assertRaises(service.DossierError):
                service.review(run, key, home=self.home, now=self.stop)

    def test_bad_scope_fails_before_any_store_creation(self):
        from gamecrowds import dossier_service

        for target in ("0", "4294967296", "https://example.com/app/123/"):
            with self.subTest(target=target), self.assertRaises(dossier_service.DossierError):
                dossier_service.prepare(target, ["321", "322", "323"], home=self.home)
        self.assertFalse(self.home.exists())

    def test_barty_exports_unverified_without_provider_proof(self):
        from gamecrowds import dossier_service
        import json

        run = dossier_service.prepare("3205260", ["321", "322", "323"], title="Barty's Adventure",
                                      home=self.home, now=self.start)
        package = dossier_service.project(run, home=self.home, now=self.stop, audience="export")
        view = json.loads(package["json"])
        self.assertEqual(view["target"]["title"], "Barty's Adventure")
        self.assertEqual(view["target"]["verification"], "unverified")
        self.assertEqual(view["target"]["title_status"], "unverified")
        self.assertEqual((view["entries"], view["proofs"], view["spend_status"]), ([], [], "unknown"))
        self.assertIsNotNone(package["csv"])
        self.assertIsNotNone(package["markdown"])

    def test_manual_steam_capture_is_unverified_until_exact_local_review(self):
        from gamecrowds import dossier_service
        import json

        run = dossier_service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_STEAM_MANUAL": "1"}, clear=True):
            observed = dossier_service.capture_manual(
                run, "steam_app", "https://store.steampowered.com/app/123/", app_id="123",
                title="Fixture title", locale="en-US", home=self.home, now=self.start,
            )
            self.assertEqual(json.loads(dossier_service.project(run, home=self.home, now=self.stop)["json"])
                             ["target"]["verification"], "unverified")
            dossier_service.review(run, observed, home=self.home, now=self.stop)
            output = json.loads(dossier_service.project(run, home=self.home, now=self.stop)["json"])
        self.assertEqual(output["target"]["verification"], "verified")
        self.assertEqual(output["target"]["title_status"], "verified")
        self.assertEqual(output["target"]["title"], "Fixture title")

    def test_doctor_never_creates_database_and_distinguishes_disabled_providers(self):
        from gamecrowds import dossier_service

        with patch.dict("os.environ", {"GAMECROWDS_YOUTUBE_API_KEY": "dummy-key"}, clear=True):
            status = dossier_service.doctor(home=self.home)
        self.assertEqual(status["providers"]["youtube"]["state"], "configured_policy_off")
        self.assertEqual(status["cash_estimate"]["basis"], "unknown")
        self.assertEqual(status["tier1"], "disabled")
        self.assertFalse(self.home.exists())

    def test_scan_stops_disabled_provider_without_transport_or_mutation(self):
        from gamecrowds import dossier_service
        from unittest.mock import Mock

        run = dossier_service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        before = (self.home / dossier_store.NAME).read_bytes()
        http = Mock()
        with patch.dict("os.environ", {"GAMECROWDS_YOUTUBE_API_KEY": "dummy-key"}, clear=True):
            result = dossier_service.scan(run, ["youtube"], home=self.home, now=self.stop, send=http)
        self.assertEqual(result["providers"]["youtube"]["state"], "configured_policy_off")
        self.assertFalse(result["discovery_ran"])
        self.assertEqual((self.home / dossier_store.NAME).read_bytes(), before)
        http.assert_not_called()

    def test_command_and_stdio_export_share_exact_canonical_bytes(self):
        from gamecrowds import cli, mcp_server
        import json

        with patch.dict("os.environ", {"GAMECROWDS_HOME": str(self.home)}, clear=True):
            capture = StringIO()
            with redirect_stdout(capture):
                self.assertEqual(cli.main(["scan", "3205260", "--comps", "321", "322", "323",
                                           "--title", "Barty's Adventure"]), 0)
            scan = json.loads(capture.getvalue())
            self.assertFalse(scan["discovery_ran"])
            run = scan["run"]
            capture = StringIO()
            with redirect_stdout(capture):
                self.assertEqual(cli.main(["export", run, "dossier", "--format", "json"]), 0)
            response = mcp_server.handle({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "dossier_export", "arguments": {"run": run, "format": "json"}},
            })
        self.assertEqual(response["result"]["structuredContent"]["text"], capture.getvalue())
        self.assertEqual(json.loads(capture.getvalue())["target"]["title_status"], "unverified")

    def test_manual_coverage_requires_separate_identity_and_exact_reviewed_app(self):
        from gamecrowds import dossier_service as service
        import json

        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        configuration = {
            "GAMECROWDS_DOSSIER_STEAM_MANUAL": "1",
            "GAMECROWDS_DOSSIER_REVIEW_LINKS": "1",
            "GAMECROWDS_DOSSIER_YOUTUBE": "1",
        }
        with patch.dict("os.environ", configuration, clear=True):
            app = service.capture_manual(run, "steam_app", "https://store.steampowered.com/app/123/",
                                         app_id="123", title="Fixture", locale="en-US", home=self.home, now=self.start)
            service.review(run, app, home=self.home, now=self.stop)
            media = service.capture_manual(
                run, "youtube_video", "https://www.youtube.com/watch?v=fixture1234",
                app_id="123", source="youtube", subject="youtube:UCfixture", published="2026-12-04T12:00:00Z",
                home=self.home, now=self.start,
            )
            with self.assertRaises(service.DossierError):
                service.review(run, media, app_id="321", home=self.home, now=self.stop)
            with self.assertRaises(service.DossierError):
                service.review(run, media, app_id="123", home=self.home, now=self.stop)
            self.assertEqual(json.loads(service.project(run, home=self.home, now=self.stop)["json"])["entries"], [])
            identity = service.capture_manual(
                run, "identity", "https://www.youtube.com/channel/UCfixture", app_id="123",
                source="owner", subject="youtube:UCfixture", title="Test account", home=self.home, now=self.start,
            )
            service.review(run, identity, home=self.home, now=self.stop)
            service.review(run, media, app_id="123", home=self.home, now=self.stop)
            entries = json.loads(service.project(run, home=self.home, now=self.stop)["json"])["entries"]
        self.assertEqual([entry["bucket"] for entry in entries], ["already_covered"])

    def test_exact_scope_clear_and_positive_quote_precedence(self):
        from gamecrowds import dossier_service as service
        import json

        settings = {
            "GAMECROWDS_DOSSIER_STEAM_MANUAL": "1",
            "GAMECROWDS_DOSSIER_REVIEW_LINKS": "1",
            "GAMECROWDS_DOSSIER_REVIEW_HOSTS": "journal.example",
            "GAMECROWDS_DOSSIER_EXPORT_STEAM": "1",
            "GAMECROWDS_DOSSIER_EXPORT_OWNER": "1",
        }
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)

        def review(kind, path, app="123", linked_app=None, **details):
            if kind in ("title_check", "official_quote_check", "steam_quote"):
                details.setdefault("checked_on", self.start[:10])
            if kind == "title_check":
                details.setdefault("query", "Fixture 123")
                details.setdefault("exhausted", True)
            if kind in ("official_quote_check", "steam_quote"):
                details.setdefault("visibility", "visible")
                details.setdefault("accolades", True)
            key = service.capture_manual(run, kind, path, app_id=app, home=self.home, now=self.start, **details)
            service.review(run, key, app_id=linked_app, home=self.home, now=self.stop)
            return key

        def exported():
            formats = service.project(run, home=self.home, now=self.stop, audience="export")
            view = json.loads(formats["json"])
            self.assertIsNotNone(formats["csv"])
            self.assertIsNotNone(formats["markdown"])
            return view["entries"][0]["bucket"]

        steam = "https://store.steampowered.com/app/"
        subject = "outlet:journal.example"
        with patch.dict("os.environ", settings, clear=True):
            for app in ("123", "321", "322", "323"):
                review("steam_app", steam + app + "/", app=app, locale="en-US", title=f"Fixture {app}")
            review("identity", "https://journal.example/about", subject=subject, title="Journal")
            review("outlet_article", "https://journal.example/another-game", app="321", linked_app="321",
                   subject=subject, published="2026-12-04T09:00:00Z")
            self.assertEqual(exported(), "unresolved")
            review("official_quote_check", steam + "123/", subject=subject, locale="en-US", result="clear")
            review("title_check", "https://journal.example/archive", subject=subject, pages=1,
                   aliases=["Fixture 999"], result="clear")
            self.assertEqual(exported(), "unresolved")
            review("title_check", "https://journal.example/archive", subject=subject, pages=1,
                   aliases=["Fixture 123"], result="clear", exhausted=False)
            self.assertEqual(exported(), "unresolved")
            with self.subTest("unrelated exhausted query"):
                review("title_check", "https://journal.example/archive", subject=subject, pages=1,
                       aliases=["Fixture 123"], result="clear", query="Unrelated fixture")
                self.assertEqual(exported(), "unresolved")
            review("title_check", "https://journal.example/archive", subject=subject, pages=1,
                   aliases=["Fixture 123"], result="clear")
            self.assertEqual(exported(), "net_new")
            new_target = review("outlet_article", "https://journal.example/new-target", app="123", linked_app="123",
                                subject=subject, published="2026-12-06")
            with self.subTest("same-day date-only target relationship"):
                same_day = service.project(run, home=self.home, now=self.stop, audience="export")
                self.assertEqual([item["bucket"] for item in json.loads(same_day["json"])["entries"]], ["unresolved"])
                self.assertNotIn("/new-target", json.dumps(same_day))
            tomorrow = service.project(run, home=self.home, now="2026-12-07T00:00:00Z", audience="export")
            self.assertEqual([item["bucket"] for item in json.loads(tomorrow["json"])["entries"]], ["already_covered"])
            self.assertIn("/new-target", json.dumps(tomorrow))
            service.review(run, new_target, decision="rejected", home=self.home, now=self.stop)
            review("official_quote_check", steam + "123/", subject=subject, locale="en-US", result="clear",
                   visibility="unknown")
            self.assertEqual(exported(), "unresolved")
            review("official_quote_check", steam + "123/", subject=subject, locale="en-US", result="clear")
            review("steam_quote", steam + "123/", subject=subject, locale="en-US")
            self.assertEqual(exported(), "already_covered")
            with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_EXPORT_STEAM": "0"}):
                review("steam_quote", steam + "123/", subject=subject, locale="en-US")
            limited = service.project(run, home=self.home, now=self.stop, audience="export")
            self.assertNotIn("steam_quote", json.dumps(limited))
            self.assertEqual([item["bucket"] for item in json.loads(limited["json"])["entries"]], ["unresolved"])
            self.assertEqual(json.loads(service.project(run, home=self.home, now=self.stop)["json"])["entries"][0]
                             ["bucket"], "already_covered")
            refresh = "2026-12-07T11:00:00Z"
            for kind, url, witness in (
                ("title_check", "https://journal.example/archive",
                 {"query": "Fixture 123", "exhausted": True, "aliases": ["Fixture 123"], "pages": 1}),
                ("official_quote_check", steam + "123/",
                 {"visibility": "visible", "locale": "en-US", "accolades": True}),
            ):
                fresh = service.capture_manual(run, kind, url, app_id="123", subject=subject, result="clear",
                                               checked_on=refresh[:10], home=self.home, now=refresh, **witness)
                service.review(run, fresh, home=self.home, now=refresh)
            later = service.project(run, home=self.home, now=refresh, audience="export")
            self.assertEqual([item["bucket"] for item in json.loads(later["json"])["entries"]], ["unresolved"])
            self.assertNotIn("steam_quote", json.dumps(later))
            service.suppress("owner", subject, home=self.home)
            result = service.project(run, home=self.home, now=self.stop, audience="export")
            self.assertEqual(json.loads(result["json"])["entries"], [])
            self.assertNotIn("journal.example", result["markdown"])

    def test_three_provider_scan_runs_through_fixed_requests_and_real_loopback(self):
        from gamecrowds import dossier_service as service, dossier_transport
        import dossier_world

        settings = {
            "GAMECROWDS_DOSSIER_YOUTUBE": "1",
            "GAMECROWDS_YOUTUBE_API_KEY": "fixture-key",
            "GAMECROWDS_DOSSIER_TWITCH": "1",
            "GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL": "1",
            "GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID": "fixture-id",
            "GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET": "fixture-secret",
        }
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        with patch.dict("os.environ", settings, clear=True), dossier_world.standin(dossier_transport._send) as world:
            send, traffic = world
            category = service.capture_manual(run, "twitch_category", "https://www.twitch.tv/directory/category/fixture",
                                              app_id="321", category="90", home=self.home, now=self.start)
            service.review(run, category, home=self.home, now=self.start)
            reply = service.scan(run, ["youtube", "twitch", "igdb"], home=self.home, now=self.stop, send=send)
            count = len(traffic)
            repeated = service.scan(run, ["youtube", "twitch", "igdb"], home=self.home, now=self.stop, send=send)
            replacement = service.capture_manual(
                run, "twitch_category", "https://www.twitch.tv/directory/category/replacement",
                app_id="321", category="91", home=self.home, now=self.stop,
            )
            service.review(run, replacement, home=self.home, now=self.stop)
            unfinished = service.scan(run, ["twitch"], home=self.home, now=self.stop, send=send)
            with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_REVIEW_LINKS": "1"}):
                identity = service.capture_manual(run, "identity", "https://www.twitch.tv/fixturepresenter",
                                                  app_id="123", subject="twitch:987", title="Fixture presenter",
                                                  home=self.home, now=self.stop)
                service.review(run, identity, home=self.home, now=self.stop)
                observed = service.dedupe(run, home=self.home, now=self.stop)["observations_for_review"]
                clip = next(row for row in observed if row["kind"] == "twitch_video")
                service.review(run, clip["observation"], app_id="321", home=self.home, now=self.stop)
                wrong = service.capture_manual(run, "identity", "https://www.twitch.tv/fixturepresenter",
                                               app_id="123", subject="twitch:988", title="Wrong user",
                                               home=self.home, now=self.stop)
                with self.assertRaises(service.DossierError):
                    service.review(run, wrong, home=self.home, now=self.stop)
        self.assertTrue(reply["discovery_ran"])
        self.assertFalse(repeated["discovery_ran"])
        self.assertEqual(repeated["providers"]["twitch"]["state"], "bounded_read_complete")
        self.assertEqual(unfinished["providers"]["twitch"]["state"], "partial_or_failed")
        self.assertEqual(len(traffic), count)
        self.assertEqual(count, 13)  # four YT searches, one YT read, one OAuth, Twitch VODs/clips/users/archive, three IGDB reads
        self.assertEqual([row["path"] for row in traffic].count("/oauth/oauth2/token"), 1)
        self.assertEqual([row["path"] for row in traffic].count("/twitch/helix/videos"), 2)
        self.assertTrue(all(result["candidates"] == 1 for result in reply["providers"].values()))
        self.assertTrue(all(row["bearer"] for row in traffic if row["path"].startswith(("/twitch/", "/igdb/"))))
        self.assertTrue(all(row["youtube_key"] for row in traffic if row["path"].startswith("/youtube/")))

    def test_same_run_scan_owns_snapshot_and_exact_hydration_work(self):
        from gamecrowds import dossier_service as service, dossier_transport
        import dossier_world

        reached, resume = Event(), Event()
        settings = {"GAMECROWDS_DOSSIER_YOUTUBE": "1", "GAMECROWDS_YOUTUBE_API_KEY": "fixture-key"}
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)

        def reply(path, query):
            answer = dossier_world.respond(path, query)
            extra = "unique12345"
            if path.endswith("/search") and query["q"][0].endswith("/323/"):
                answer["items"].append({"id": {"kind": "youtube#video", "videoId": extra}})
            if path.endswith("/videos"):
                answer["items"].append({**answer["items"][0], "id": extra})
            if path.endswith("/search") and query["q"][0].endswith("/123/"):
                reached.set()
                if not resume.wait(5):
                    raise AssertionError("Fixture did not release the first scanner.")
            return answer

        with patch.dict("os.environ", settings, clear=True), dossier_world.standin(dossier_transport._send, reply) as world:
            send, traffic = world
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(service.scan, run, ["youtube"], home=self.home, now=self.stop, send=send)
                try:
                    self.assertTrue(reached.wait(5))
                    overlap = workers.submit(service.scan, run, ["youtube"], home=self.home, now=self.stop, send=send)
                    self.assertEqual(overlap.result(timeout=5)["state"], "scan_in_progress")
                finally:
                    resume.set()
                self.assertTrue(first.result(timeout=5)["discovery_ran"])
            self.assertFalse(service.scan(run, ["youtube"], home=self.home, now=self.stop, send=send)["discovery_ran"])
        self.assertEqual(len(traffic), 5)
        self.assertEqual(traffic[-1]["query"]["id"], [dossier_world.VIDEO + ",unique12345"])
        with dossier_store.connect(self.home, write=False) as db:
            attempts = dossier_store.attempts(db, run)
            self.assertEqual(len(attempts), 5)
            proofs = {row["identity"]: row["payload"]["app_ids"] for row in dossier_store.captures(db, run)}
            self.assertEqual(proofs, {dossier_world.VIDEO: ["123", "321", "322", "323"], "unique12345": ["323"]})

    def test_resume_reuses_settled_search_and_never_resends_unknown_attempt(self):
        from gamecrowds import dossier_service as service, dossier_transport
        import dossier_world

        settings = {"GAMECROWDS_DOSSIER_YOUTUBE": "1", "GAMECROWDS_YOUTUBE_API_KEY": "fixture-key"}
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        with patch.dict("os.environ", settings, clear=True), dossier_world.standin(dossier_transport._send) as world:
            send, traffic = world

            def interrupted(request, timeout):
                if "%2F321%2F" in request.full_url:
                    raise RuntimeError("fixture lost the attempt owner")
                return send(request, timeout)

            with self.assertRaisesRegex(RuntimeError, "lost the attempt owner"):
                service.scan(run, ["youtube"], home=self.home, now=self.stop, send=interrupted)
            self.assertEqual(len(traffic), 1)
            resumed = service.scan(run, ["youtube"], home=self.home, now=self.stop, send=send)
            self.assertEqual(resumed["providers"]["youtube"]["state"], "partial_or_failed")

        searches = [item["query"]["q"][0] for item in traffic if item["path"].endswith("/search")]
        self.assertEqual([link.split("/")[-2] for link in searches], ["123", "322", "323"])
        with dossier_store.connect(self.home, write=False) as db:
            self.assertEqual([item["status"] for item in dossier_store.attempts(db, run)].count("pending"), 1)
            self.assertEqual(dossier_store.captures(db, run)[0]["payload"]["app_ids"], ["123", "322", "323"])

    def test_scan_fences_dispatch_after_waiting_past_expiry_for_write_lock(self):
        from gamecrowds import dossier_service as service

        before_reserve, writer_locked, begin_entered, expired = (Event() for _ in range(4))
        sent = []
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        real_reserve = dossier_store.reserve

        def reserve(db, *args, **kwargs):
            if not before_reserve.is_set():
                before_reserve.set()
                self.assertTrue(writer_locked.wait(4))
                db.set_trace_callback(lambda sql: begin_entered.set() if sql == "BEGIN IMMEDIATE" else None)
            return real_reserve(db, *args, **kwargs)

        def clock(_):
            return "2026-12-06T11:04:00Z" if expired.is_set() else self.stop

        def send(request, _timeout):
            sent.append(request.get_method())
            return b'{"items":[]}'

        settings = {"GAMECROWDS_DOSSIER_YOUTUBE": "1", "GAMECROWDS_YOUTUBE_API_KEY": "fixture-key"}
        with (patch.dict("os.environ", settings, clear=True), patch.object(service, "_clock", clock),
              patch.object(dossier_store, "reserve", reserve), ThreadPoolExecutor(max_workers=1) as workers):
            scanning = workers.submit(service.scan, run, ["youtube"], home=self.home, send=send)
            self.assertTrue(before_reserve.wait(4))
            with dossier_store.connect(self.home, write=True) as blocker, dossier_store.transaction(blocker):
                writer_locked.set()
                self.assertTrue(begin_entered.wait(4))
                expired.set()
            self.assertEqual(scanning.result(timeout=8)["providers"]["youtube"]["state"], "partial_or_failed")
        self.assertEqual(sent, [])
        with dossier_store.connect(self.home, write=False) as db:
            self.assertEqual(dossier_store.attempts(db, run), [])

    def test_community_is_vetted_only_as_an_explicit_exact_revision_tuple(self):
        from gamecrowds import dossier_service as service
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        subject = "community:sample"
        base = "https://www.reddit.com/r/sample"
        thread_url = base + "/comments/abc/example/"
        with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_REVIEW_LINKS": "1",
                                      "GAMECROWDS_DOSSIER_EXPORT_OWNER": "1",
                                      "GAMECROWDS_DOSSIER_STEAM_MANUAL": "1",
                                      "GAMECROWDS_DOSSIER_EXPORT_STEAM": "1"}, clear=True):
            def capture(kind, url, **data):
                key = service.capture_manual(run, kind, url, app_id="123", subject=subject,
                                             home=self.home, now=self.start, **data)
                service.review(run, key, home=self.home, now=self.stop)
                return key

            identity = capture("identity", base + "/", title="Sample community")
            thread = capture("community_thread", thread_url, published="2026-12-04")
            rules = capture("community_rules", base + "/about/rules/")
            target = service.capture_manual(run, "steam_app", "https://store.steampowered.com/app/123/",
                                            app_id="123", locale="en-US", title="Fixture target",
                                            home=self.home, now=self.start)
            service.review(run, target, home=self.home, now=self.stop)

            def buckets(now=self.stop, as_of=None):
                return [entry["bucket"] for entry in json.loads(
                    service.project(run, home=self.home, now=now, as_of=as_of, audience="export")["json"]
                )["entries"]]

            self.assertNotIn("vetted_community", buckets())
            service.vet_community(run, identity, thread, rules, home=self.home, now=self.stop)
            self.assertIn("vetted_community", buckets())
            withdrawn = "2026-12-06T12:00:00Z"
            restored = "2026-12-06T12:01:00Z"
            vetted = "2026-12-06T12:02:00Z"
            service.review(run, rules, decision="rejected", home=self.home, now=withdrawn)
            with self.subTest("withdrawal also applies to historical view"):
                self.assertNotIn("vetted_community", buckets(now=withdrawn, as_of=self.stop))
            service.review(run, rules, home=self.home, now=restored)
            self.assertNotIn("vetted_community", buckets(now=restored))
            service.vet_community(run, identity, thread, rules, home=self.home, now=vetted)
            with self.subTest("fresh event for same tuple"):
                self.assertIn("vetted_community", buckets(now=vetted))
            self.assertNotIn("vetted_community", buckets(now=vetted, as_of=self.stop))
            revised = "2026-12-06T12:03:00Z"
            replacement = service.capture_manual(run, "community_rules", base + "/about/rules/", app_id="123",
                                                    subject=subject, home=self.home, now=revised)
            service.review(run, replacement, home=self.home, now=revised)
            self.assertNotIn("vetted_community", buckets(now=revised, as_of=vetted))

    def test_provider_redirect_throttle_and_wrong_mapping_fail_without_leaks_or_retry(self):
        from gamecrowds import dossier_service as service, dossier_transport
        import dossier_world

        settings = {
            "GAMECROWDS_DOSSIER_YOUTUBE": "1", "GAMECROWDS_YOUTUBE_API_KEY": "fixture-key",
            "GAMECROWDS_DOSSIER_TWITCH": "1", "GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL": "1",
            "GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID": "fixture-id",
            "GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET": "fixture-secret",
        }

        def reply(path, query):
            if path == "/youtube/youtube/v3/search" and query["q"][0].endswith("/123/"):
                return 302, {"Location": "https://forbidden.example/fixture-key"}, {"key": "fixture-key"}
            if path == "/youtube/youtube/v3/videos":
                body = dossier_world.respond(path, query)
                body["items"][0]["snippet"]["title"] = "A response that echoes fixture-key"
                return body
            if path == "/twitch/helix/videos":
                return 429, {"Retry-After": "3"}, {"message": "fixture-token"}
            if path == "/igdb/v4/external_games":
                return [{"uid": "321", "game": 456, "external_game_source": 18}]
            return dossier_world.respond(path, query)

        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        with patch.dict("os.environ", settings, clear=True), dossier_world.standin(dossier_transport._send, reply) as world:
            send, traffic = world
            category = service.capture_manual(run, "twitch_category", "https://www.twitch.tv/directory/category/fixture",
                                              app_id="321", category="90", home=self.home, now=self.start)
            service.review(run, category, home=self.home, now=self.start)
            outcome = service.scan(run, ["youtube", "twitch", "igdb"], home=self.home, now=self.stop, send=send)
            before = len(traffic)
            service.scan(run, ["youtube", "twitch", "igdb"], home=self.home, now=self.stop, send=send)
            self.assertEqual(len(traffic), before)
            observed = service.dedupe(run, home=self.home, now=self.stop)
        wire_paths = [row["path"] for row in traffic]
        self.assertEqual(wire_paths.count("/twitch/helix/videos"), 1)
        self.assertNotIn("/igdb/v4/games", wire_paths)
        self.assertEqual(outcome["providers"]["youtube"]["state"], "partial_or_failed")
        self.assertEqual(outcome["providers"]["twitch"]["state"], "partial_or_failed")
        self.assertTrue(all(provider["candidates"] == 0 for provider in outcome["providers"].values()))
        self.assertNotIn("fixture-key", json.dumps(observed))
        self.assertNotIn("fixture-token", json.dumps(observed))
        self.assertEqual(observed["comp_demos"][0], {"app_id": "321", "status": "unknown"})

    def test_exact_expiry_hides_and_clears_only_stage_a_payload(self):
        from gamecrowds import dossier_service as service, dossier_sources as sources

        self.home.mkdir()
        earlier = self.home / "gamecrowds.db"
        earlier.write_bytes(b"preserved older bytes")
        run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
        expires = sources.expiry(self.start, hours=23)
        with dossier_store.connect(self.home, write=True) as db:
            dossier_store.record_capture(db, run, {
                "source": "twitch", "kind": "twitch_video", "identity": "789", "expires": expires,
                "payload": {"observed_at": self.start, "url": "https://www.twitch.tv/videos/789",
                            "entity": "987", "name": "Fixture creator", "app_ids": ["321"], "method": "api"},
            })
        with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_TWITCH": "1"}, clear=True):
            self.assertEqual(len(service.dedupe(run, home=self.home, now=self.stop)["observations_for_review"]), 1)
            self.assertEqual(service.dedupe(run, home=self.home, now=expires)["observations_for_review"], [])
            historical = service.project(run, home=self.home, now=expires, as_of=self.stop)
            self.assertEqual(json.loads(historical["json"])["entries"], [])
            self.assertNotIn("twitch.tv/videos", json.dumps(historical))
        with dossier_store.connect(self.home, write=True) as db:
            db.execute("""CREATE TRIGGER stop_fixture BEFORE UPDATE OF payload ON capture
                          BEGIN SELECT RAISE(ABORT,'interrupted fixture'); END""")
        with patch("socket.socket.connect", side_effect=AssertionError("network prohibited")):
            with self.assertRaisesRegex(service.DossierError, "interrupted"):
                service.purge_expired(home=self.home, now=expires)
        with dossier_store.connect(self.home, write=True) as db:
            self.assertIsNotNone(dossier_store.captures(db, run)[0]["payload"])
            db.execute("DROP TRIGGER stop_fixture")
        with patch("socket.socket.connect", side_effect=AssertionError("network prohibited")):
            self.assertEqual(service.purge_expired(home=self.home, now=expires)["expired_payloads"], 1)
            self.assertEqual(service.purge_expired(home=self.home, now=expires)["expired_payloads"], 0)
        with dossier_store.connect(self.home, write=False) as db:
            row = dossier_store.captures(db, run)[0]
            self.assertEqual(row["expires"], expires)
            self.assertIsNone(row["payload"])
            self.assertTrue(row["identity"].startswith("local-revision:"))
            self.assertNotEqual(row["identity"], "789")
        self.assertEqual(earlier.read_bytes(), b"preserved older bytes")

    def test_subprocess_review_and_stdio_exports_all_formats(self):
        from gamecrowds import dossier_service

        clean = {name: os.environ[name] for name in ("PATH", "SystemRoot", "WINDIR") if name in os.environ}
        clean.update({
            "GAMECROWDS_HOME": str(self.home),
            "GAMECROWDS_DOSSIER_STEAM_MANUAL": "1",
            "GAMECROWDS_DOSSIER_REVIEW_LINKS": "1",
            "GAMECROWDS_DOSSIER_REVIEW_HOSTS": "journal.example",
            "GAMECROWDS_DOSSIER_EXPORT_STEAM": "1",
            "GAMECROWDS_DOSSIER_EXPORT_OWNER": "1",
        })
        source = str(Path(dossier_service.__file__).parents[1])
        launcher = (
            "import socket,sys; socket.socket.connect=lambda *a: (_ for _ in ()).throw(OSError('egress blocked'));"
            f"sys.path.insert(0,{source!r});"
            "from gamecrowds.cli import main; raise SystemExit(main())"
        )

        def cli(*args, wire=None, env=clean):
            process = subprocess.run([sys.executable, "-I", "-B", "-c", launcher, *args], input=wire,
                                     cwd=self.home.parent, env=env, capture_output=True, timeout=10)
            self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", "replace"))
            return process.stdout

        def capture(run, kind, url, app, *args, covered=None):
            if kind in ("title_check", "official_quote_check", "steam_quote"):
                args += ("--checked-on", datetime.now(timezone.utc).date().isoformat())
            if kind == "title_check":
                args += ("--query", "Local fixture 123", "--exhausted")
            if kind in ("official_quote_check", "steam_quote"):
                args += ("--visibility", "visible", "--accolades")
            pending = json.loads(cli("capture-dossier", run, url, "--kind", kind, "--app", app, *args))
            self.assertEqual(pending["state"], "pending_review")
            related = ["--app", covered] if covered else []
            cli("review-dossier", run, pending["observation"], "confirmed", *related)

        run = json.loads(cli("scan", "123", "--comps", "321", "322", "323"))["run"]
        for app in ("123", "321", "322", "323"):
            capture(run, "steam_app", f"https://store.steampowered.com/app/{app}/", app,
                    "--locale", "en-US", "--title", f"Local fixture {app}")
        link = "outlet:journal.example"
        capture(run, "identity", "https://journal.example/about", "123", "--subject", link, "--title", "Test journal")
        capture(run, "outlet_article", "https://journal.example/comparable", "321", "--subject", link,
                "--published", "2026-12-01", covered="321")
        capture(run, "title_check", "https://journal.example/archive", "123", "--subject", link,
                "--pages", "1", "--aliases", "Local fixture 123", "--result", "clear")
        capture(run, "official_quote_check", "https://store.steampowered.com/app/123/", "123",
                "--subject", link, "--locale", "en-US", "--result", "clear")
        as_of = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        formats = ("json", "csv", "markdown")
        messages = [
            {"jsonrpc": "2.0", "id": i, "method": "tools/call",
             "params": {"name": "dossier_export", "arguments": {"run": run, "format": format_name, "as_of": as_of}}}
            for i, format_name in enumerate(formats, 1)
        ]
        result = cli("mcp", wire=b"".join(json.dumps(m).encode() + b"\n" for m in messages))
        replies = list(map(json.loads, result.splitlines()))
        for format_name, reply in zip(formats, replies):
            shown = cli("export", run, "dossier", "--format", format_name, "--as-of", as_of)
            self.assertEqual(shown, reply["result"]["structuredContent"]["text"].encode())
            self.assertNotIn(b"\r", shown)
        self.assertEqual(json.loads(replies[0]["result"]["structuredContent"]["text"])["entries"][0]["bucket"],
                         "net_new")
        capture(run, "steam_quote", "https://store.steampowered.com/app/123/", "123",
                "--subject", link, "--locale", "en-US")
        self.assertEqual(json.loads(cli("export", run, "dossier"))["entries"][0]["bucket"], "already_covered")
        denied = {**clean, "GAMECROWDS_DOSSIER_EXPORT_OWNER": "0"}
        self.assertEqual(json.loads(cli("export", run, "dossier", env=denied))["entries"], [])
        cli("suppress-dossier", "owner", link)
        self.assertEqual(json.loads(cli("export", run, "dossier"))["entries"], [])

    def test_twitch_category_reassignment_requires_distinct_app_settlement(self):
        from gamecrowds import dossier_service as service, dossier_sources as sources, dossier_transport
        import dossier_world

        settings = {
            "GAMECROWDS_DOSSIER_TWITCH": "1",
            "GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID": "fixture-id",
            "GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET": "fixture-secret",
        }
        cat_url = "https://www.twitch.tv/directory/category/cat99"
        later = "2026-12-06T12:00:00Z"

        with patch.dict("os.environ", settings, clear=True), dossier_world.standin(dossier_transport._send) as world:
            send, traffic = world

            with self.subTest("changed mapping without fresh token reports partial instead of stale complete"):
                run = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
                cat_321 = service.capture_manual(run, "twitch_category", cat_url, app_id="321", category="99",
                                                 home=self.home, now=self.start)
                service.review(run, cat_321, home=self.home, now=self.start)
                first = service.scan(run, ["twitch"], home=self.home, now=self.stop, send=send)
                self.assertTrue(first["discovery_ran"])
                self.assertEqual(first["providers"]["twitch"]["state"], "bounded_read_complete")
                self.assertEqual([row["app_ids"] for row in service.dedupe(run, home=self.home, now=self.stop)
                                  ["observations_for_review"] if row["kind"] == "twitch_video"], [["321"]])
                self.assertEqual([row["path"] for row in traffic],
                                 ["/oauth/oauth2/token", "/twitch/helix/videos", "/twitch/helix/clips",
                                  "/twitch/helix/users", "/twitch/helix/videos"])

                replay = service.scan(run, ["twitch"], home=self.home, now=self.stop, send=send)
                self.assertFalse(replay["discovery_ran"])
                self.assertEqual(replay["providers"]["twitch"]["state"], "bounded_read_complete")
                self.assertEqual(len(traffic), 5)

                service.review(run, cat_321, decision="rejected", home=self.home, now=later)
                cat_123 = service.capture_manual(run, "twitch_category", cat_url, app_id="123", category="99",
                                                 home=self.home, now=later)
                service.review(run, cat_123, home=self.home, now=later)
                changed = service.scan(run, ["twitch"], home=self.home, now=later, send=send)
                self.assertFalse(changed["discovery_ran"])
                self.assertEqual(changed["providers"]["twitch"]["state"], "partial_or_failed")
                self.assertEqual(len(traffic), 5)

            with self.subTest("changed mapping with fresh auth executes new request and hydrates new app"):
                traffic.clear()
                run_fresh = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
                cat_321 = service.capture_manual(run_fresh, "twitch_category", cat_url, app_id="321", category="99",
                                                 home=self.home, now=self.start)
                service.review(run_fresh, cat_321, home=self.home, now=self.start)
                with dossier_store.connect(self.home, write=True) as db:
                    profile = service._profile(4, 1, ["twitch"])
                    claim = dossier_store.claim_scan(
                        db, run_fresh, lambda: (self.stop, sources.expiry(self.stop, hours=1))
                    )
                    try:
                        call = service._reserved_request(db, run_fresh, send, claim, lambda: self.stop, profile, set())
                        sources.twitch_scan({"321": "99"}, "fixture-id", "fixture-secret", call, self.stop,
                                            categories_limit=1, token=dossier_world.TOKEN)
                    finally:
                        dossier_store.release_scan(db, run_fresh, claim)
                self.assertEqual([row["path"] for row in traffic],
                                 ["/twitch/helix/videos", "/twitch/helix/clips", "/twitch/helix/users", "/twitch/helix/videos"])
                self.assertEqual([row["app_ids"] for row in service.dedupe(run_fresh, home=self.home, now=self.stop)
                                  ["observations_for_review"] if row["kind"] == "twitch_video"], [["321"]])

                service.review(run_fresh, cat_321, decision="rejected", home=self.home, now=later)
                cat_123 = service.capture_manual(run_fresh, "twitch_category", cat_url, app_id="123", category="99",
                                                 home=self.home, now=later)
                service.review(run_fresh, cat_123, home=self.home, now=later)
                refetched = service.scan(run_fresh, ["twitch"], home=self.home, now=later, send=send)
                self.assertTrue(refetched["discovery_ran"])
                self.assertEqual(refetched["providers"]["twitch"]["state"], "bounded_read_complete")
                self.assertEqual([row["path"] for row in traffic],
                                 ["/twitch/helix/videos", "/twitch/helix/clips", "/twitch/helix/users", "/twitch/helix/videos",
                                  "/oauth/oauth2/token", "/twitch/helix/videos", "/twitch/helix/clips",
                                  "/twitch/helix/users", "/twitch/helix/videos"])
                observed = [row for row in service.dedupe(run_fresh, home=self.home, now=later)
                            ["observations_for_review"] if row["kind"] == "twitch_video"]
                self.assertEqual([row["app_ids"] for row in observed], [["123"]])
                with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_REVIEW_LINKS": "1"}):
                    identity = service.capture_manual(run_fresh, "identity", "https://www.twitch.tv/fixturepresenter",
                                                      app_id="123", subject="twitch:987", title="Fixture presenter",
                                                      home=self.home, now=later)
                    service.review(run_fresh, identity, home=self.home, now=later)
                    with self.assertRaises(service.DossierError):
                        service.review(run_fresh, observed[0]["observation"], app_id="321", home=self.home, now=later)
                    service.review(run_fresh, observed[0]["observation"], app_id="123", home=self.home, now=later)
                with dossier_store.connect(self.home, write=False) as db:
                    vod_attempts = [row for row in dossier_store.attempts(db, run_fresh)
                                    if row["bucket"] == "twitch.videos"]
                    self.assertEqual(len(vod_attempts), 2)
                    self.assertTrue(all(row["status"] == "complete" for row in vod_attempts))

            with self.subTest("lowered twitch page cap still stops reassigned mapping"):
                traffic.clear()
                run_capped = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
                cat_321 = service.capture_manual(run_capped, "twitch_category", cat_url, app_id="321", category="99",
                                                 home=self.home, now=self.start)
                service.review(run_capped, cat_321, home=self.home, now=self.start)
                with patch.dict("os.environ", {"GAMECROWDS_DOSSIER_TWITCH_PAGES": "1"}):
                    with dossier_store.connect(self.home, write=True) as db:
                        profile = service._profile(4, 1, ["twitch"])
                        claim = dossier_store.claim_scan(
                            db, run_capped, lambda: (self.stop, sources.expiry(self.stop, hours=1))
                        )
                        try:
                            call = service._reserved_request(db, run_capped, send, claim, lambda: self.stop,
                                                             profile, set())
                            sources.twitch_scan({"321": "99"}, "fixture-id", "fixture-secret", call, self.stop,
                                                categories_limit=1, token=dossier_world.TOKEN)
                        finally:
                            dossier_store.release_scan(db, run_capped, claim)
                    service.review(run_capped, cat_321, decision="rejected", home=self.home, now=later)
                    cat_123 = service.capture_manual(run_capped, "twitch_category", cat_url, app_id="123", category="99",
                                                     home=self.home, now=later)
                    service.review(run_capped, cat_123, home=self.home, now=later)
                    capped = service.scan(run_capped, ["twitch"], home=self.home, now=later, send=send)
                self.assertFalse(capped["discovery_ran"])
                self.assertEqual(capped["providers"]["twitch"]["state"], "partial_or_failed")
                self.assertEqual([row["path"] for row in traffic],
                                 ["/twitch/helix/videos", "/twitch/helix/clips", "/twitch/helix/users",
                                  "/twitch/helix/videos", "/oauth/oauth2/token"])

            with self.subTest("pending twitch reservation never resends on unchanged mapping"):
                traffic.clear()
                run_pending = service.prepare("123", ["321", "322", "323"], home=self.home, now=self.start)
                cat_321 = service.capture_manual(run_pending, "twitch_category", cat_url, app_id="321", category="99",
                                                 home=self.home, now=self.start)
                service.review(run_pending, cat_321, home=self.home, now=self.start)
                with dossier_store.connect(self.home, write=True) as db:
                    profile = service._profile(4, 1, ["twitch"])
                    claim = dossier_store.claim_scan(
                        db, run_pending, lambda: (self.stop, sources.expiry(self.stop, hours=1))
                    )
                    try:
                        def drop_video(request, timeout):
                            raise RuntimeError("lost twitch owner")

                        call = service._reserved_request(db, run_pending, drop_video, claim, lambda: self.stop,
                                                         profile, set())
                        with self.assertRaisesRegex(RuntimeError, "lost twitch owner"):
                            sources.twitch_scan({"321": "99"}, "fixture-id", "fixture-secret", call, self.stop,
                                                categories_limit=1, token=dossier_world.TOKEN)
                    finally:
                        dossier_store.release_scan(db, run_pending, claim)
                resumed = service.scan(run_pending, ["twitch"], home=self.home, now=self.stop, send=send)
                self.assertFalse(resumed["discovery_ran"])
                self.assertEqual(resumed["providers"]["twitch"]["state"], "partial_or_failed")
                self.assertEqual([row["path"] for row in traffic], ["/oauth/oauth2/token"])
                with dossier_store.connect(self.home, write=False) as db:
                    vod_attempts = [row for row in dossier_store.attempts(db, run_pending)
                                    if row["bucket"] == "twitch.videos"]
                    self.assertEqual([row["status"] for row in vod_attempts], ["pending"])


if __name__ == "__main__":
    unittest.main()
