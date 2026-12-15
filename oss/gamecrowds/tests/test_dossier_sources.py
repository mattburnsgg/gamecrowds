"""Wire-shape checks for fixed dossier provider paths."""
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

import helpers  # blocks non-loopback sockets
from gamecrowds import dossier_transport


class DossierTransport(unittest.TestCase):
    def test_fixed_wire_request_and_query_encoding(self):
        send = Mock(return_value=b'{"items":[]}')
        actual = dossier_transport.request("youtube.search", query={"q": "A+B & café"},
                                           headers={"X-Goog-Api-Key": "dummy"}, send=send)
        self.assertEqual(actual, {"items": []})
        request, timeout = send.call_args.args
        self.assertEqual(request.full_url,
                         "https://www.googleapis.com/youtube/v3/search?q=A%2BB+%26+caf%C3%A9")
        self.assertEqual(request.get_method(), "GET")
        self.assertLessEqual(timeout, 10)

    def test_unknown_route_refuses_without_transport(self):
        send = Mock()
        with self.assertRaises(dossier_transport.SourceError):
            dossier_transport.request("https://localhost/private", send=send)
        send.assert_not_called()

    def test_redirect_and_incomplete_responses_fail_without_retry(self):
        hidden = "never-return-this"
        faults = (
            HTTPError("https://www.googleapis.com/", 302, hidden, {}, None),
            TimeoutError(hidden),
        )
        for fault in faults:
            send = Mock(side_effect=fault)
            with self.assertRaises(dossier_transport.SourceError) as error:
                dossier_transport.request("youtube.search", send=send)
            self.assertNotIn(hidden, str(error.exception))
            send.assert_called_once()
        send = Mock(return_value=b'{"a":0,"a":1}')
        with self.assertRaises(dossier_transport.SourceError):
            dossier_transport.request("youtube.search", send=send)
        send.assert_called_once()

    def test_client_credentials_form_is_not_a_query(self):
        send = Mock(return_value=json.dumps({"access_token": "fixture"}).encode())
        dossier_transport.request("twitch.token", form={"client_secret": "dummy+value"}, send=send)
        request, _ = send.call_args.args
        self.assertEqual(request.full_url, "https://id.twitch.tv/oauth2/token")
        self.assertEqual(request.data, b"client_secret=dummy%2Bvalue")
        self.assertEqual(request.get_method(), "POST")


class ProviderScans(unittest.TestCase):
    def test_youtube_limits_search_and_projected_fields(self):
        from gamecrowds import dossier_sources

        calls = []

        def call(route, operation, parse, **kwargs):
            calls.append((route, operation, kwargs))
            if route == "youtube.search":
                return parse({"items": [{"id": {"kind": "youtube#video", "videoId": "fixture1234"}}]})[0]
            response = {"items": [{"id": "fixture1234", "snippet": {
                "title": "Illustrative proof", "channelId": "UCfixture", "channelTitle": "Demo channel",
                "publishedAt": "2026-12-01T10:00:00Z", "description": "must not be captured",
            }}]}
            records, captures = parse(response)
            self.assertEqual(captures[0]["payload"]["app_ids"], ["123", "324"])
            self.assertNotIn("description", json.dumps(captures))
            return records

        result = dossier_sources.youtube_scan({"123": "First + second", "324": "Another"},
                                              "fixture-key", call, "2026-12-06T12:00:00Z")
        self.assertEqual(len(result), 1)
        self.assertEqual([entry[0] for entry in calls], ["youtube.search", "youtube.search", "youtube.videos"])
        self.assertEqual(calls[0][2]["query"]["maxResults"], 25)
        self.assertEqual(calls[0][2]["query"]["videoCategoryId"], "20")
        self.assertNotIn("pageToken", calls[0][2]["query"])
        self.assertNotIn("description", calls[2][2]["query"]["fields"])
        self.assertNotIn("statistics", calls[2][2]["query"]["fields"])

    def test_twitch_default_expiry_strictly_under_twenty_four_hours(self):
        from gamecrowds import dossier_sources

        calls = []

        def call(route, operation, parse, **kwargs):
            calls.append((route, kwargs))
            if route == "twitch.token":
                return parse({"access_token": "token", "token_type": "bearer"})[0]
            if route == "twitch.clips":
                return parse({"data": []})[0]
            if route == "twitch.users":
                return parse({"data": [{"id": "159", "login": "illustrative", "description": ""}]})[0]
            if route == "twitch.user_videos":
                return parse({"data": [{"id": "314", "user_id": "159", "view_count": 250}]})[0]
            capture = {
                "id": "314", "user_id": "159", "user_name": "Illustrative",
                "created_at": "2026-12-05T19:00:00Z", "title": "Invented test",
            }
            records, captures = parse({"data": [capture], "pagination": {"cursor": "not-followed"}})
            self.assertEqual(captures[0]["expires"], "2026-12-07T11:00:00Z")
            return records

        records = dossier_sources.twitch_scan({"123": "45"}, "id", "secret", call, "2026-12-06T12:00:00Z")
        self.assertEqual(len(records), 1)
        self.assertEqual([name for name, _ in calls],
                         ["twitch.token", "twitch.videos", "twitch.clips", "twitch.users", "twitch.user_videos"])
        self.assertEqual(calls[1][1]["query"]["first"], 20)

    def test_twitch_settlement_scope_binds_sorted_reviewed_app_ids(self):
        from gamecrowds import dossier_sources

        calls = []

        def call(route, operation, parse, **kwargs):
            calls.append((route, operation, kwargs))
            if route == "twitch.clips":
                return parse({"data": []})[0]
            if route == "twitch.users":
                return parse({"data": [{"id": "159", "login": "illustrative", "description": ""}]})[0]
            if route == "twitch.user_videos":
                return parse({"data": [{"id": "314", "user_id": "159", "view_count": 100}]})[0]
            capture = {
                "id": "314", "user_id": "159", "user_name": "Illustrative",
                "created_at": "2026-12-05T19:00:00Z", "title": "Invented test",
            }
            records, _ = parse({"data": [capture]})
            return records

        first = dossier_sources.twitch_scan({"321": "99"}, "id", "secret", call, "2026-12-06T12:00:00Z", token="tok")
        second = dossier_sources.twitch_scan({"321": "99", "123": "99"}, "id", "secret", call,
                                             "2026-12-06T12:00:00Z", token="tok")
        third = dossier_sources.twitch_scan({"123": "99", "321": "99"}, "id", "secret", call,
                                            "2026-12-06T12:00:00Z", token="tok")
        vid_calls = [c for c in calls if c[0] == "twitch.videos"]
        self.assertEqual(len(vid_calls), 3)
        self.assertEqual(vid_calls[0][2]["reviewed_app_ids"], ["321"])
        self.assertEqual(vid_calls[1][2]["reviewed_app_ids"], ["123", "321"])
        self.assertEqual(vid_calls[2][2]["reviewed_app_ids"], ["123", "321"])
        self.assertEqual(set(vid_calls[0][2]["query"]), {"game_id", "first", "period", "sort"})
        self.assertEqual(first[0]["payload"]["app_ids"], ["321"])
        self.assertEqual(second[0]["payload"]["app_ids"], ["123", "321"])
        self.assertEqual(third[0]["payload"]["app_ids"], ["123", "321"])


if __name__ == "__main__":
    unittest.main()
