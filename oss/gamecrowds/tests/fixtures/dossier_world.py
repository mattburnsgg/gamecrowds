"""Invented provider responses served only over test-owned loopback HTTP."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request


_ORIGINS = {
    "www.googleapis.com": "youtube",
    "id.twitch.tv": "oauth",
    "api.twitch.tv": "twitch",
    "api.igdb.com": "igdb",
}
TOKEN = "fixture-token"
VIDEO = "fixture1234"


def respond(path, query):
    if path == "/youtube/youtube/v3/search":
        return {"items": [{"id": {"kind": "youtube#video", "videoId": VIDEO}}]}
    if path == "/youtube/youtube/v3/videos":
        return {"items": [{"id": VIDEO, "snippet": {
            "channelId": "UCfixture", "channelTitle": "Invented host", "title": "Fixture game",
            "publishedAt": "2026-12-04T12:00:00Z",
        }}]}
    if path == "/oauth/oauth2/token":
        return {"access_token": TOKEN, "expires_in": 3600, "token_type": "bearer"}
    if path == "/twitch/helix/videos":
        if "user_id" in query:
            uid = query["user_id"][0]
            return {"data": [{"id": "789", "user_id": uid, "view_count": 400},
                             {"id": "790", "user_id": uid, "view_count": 600}]}
        return {"data": [{"id": "789", "user_id": "987", "user_login": "fixturepresenter", "user_name": "Test vod presenter",
                          "title": "Fixture comp", "created_at": "2026-12-04T12:00:00Z"}],
                "pagination": {"cursor": "must-not-follow"}}
    if path == "/twitch/helix/clips":
        return {"data": []}
    if path == "/twitch/helix/users":
        return {"data": [{"id": "987", "login": "fixturepresenter", "display_name": "Test vod presenter",
                          "description": "Contact: streamer@example.invalid"}]}
    if path == "/igdb/v4/external_game_sources":
        return [{"id": 17, "name": "Steam"}]
    if path == "/igdb/v4/external_games":
        return [{"uid": "321", "game": 456, "external_game_source": 17}]
    if path == "/igdb/v4/games":
        return [{"id": 456, "slug": "fictional-comp", "name": "Fictional comp"}]
    raise AssertionError(path)


@contextmanager
def standin(native_send, reply=respond):
    traffic = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def receive(self):
            target = urlsplit(self.path)
            query = parse_qs(target.query)
            size = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(size).decode("utf-8")
            traffic.append({"method": self.command, "path": target.path, "query": query, "body": body,
                            "bearer": self.headers.get("Authorization") == "Bearer " + TOKEN,
                            "youtube_key": self.headers.get("X-Goog-Api-Key") == "fixture-key"})
            try:
                response = reply(target.path, query)
            except AssertionError:
                self.send_error(400)
                return
            status, headers, payload = response if isinstance(response, tuple) else (200, {}, response)
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = receive

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def send(request, timeout):
            target = urlsplit(request.full_url)
            assert target.scheme == "https" and target.netloc in _ORIGINS
            port = server.server_address[1]
            local = f"http://127.0.0.1:{port}/{_ORIGINS[target.netloc]}{target.path}"
            if target.query:
                local += "?" + target.query
            fixture = Request(local, request.data, dict(request.header_items()), method=request.get_method())
            return native_send(fixture, timeout)

        try:
            yield send, traffic
        finally:
            server.shutdown()
            thread.join()
