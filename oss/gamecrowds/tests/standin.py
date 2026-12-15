"""A local stand-in for api.steampowered.com and the YouTube Data API, serving the test world
(fixtures/world.py) on 127.0.0.1. Point GameCrowds at it with:

    GAMECROWDS_STEAM_BASE=http://127.0.0.1:<port>/steam/
    GAMECROWDS_YTAPI_BASE=http://127.0.0.1:<port>/youtube/v3/

It records every request path and query it receives (requests list), so tests can check what was sent.
Run it on its own with `python tests/standin.py` to try the tool by hand; it prints the two lines above.
"""
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures'))
import world  # noqa: E402


def _items_with_all_tags(tagids):
    out = [it for it in world.ITEMS.values() if it['type'] == 0 and all(t in it['tagids'] for t in tagids)]
    # Order by review count, highest first, as a store "relevance" page roughly does.
    return sorted(out, key=lambda it: (-it['reviews']['summary_filtered']['review_count'], it['id']))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        self.server.requests.append((u.path, q))
        inp = json.loads(q['input_json']) if 'input_json' in q else {}
        p = u.path
        if p.startswith('/steam/'):
            p = p[len('/steam/'):]
            if p == 'IStoreBrowseService/GetItems/v1/':
                out = []
                for x in inp.get('ids', []):
                    a = int(x['appid'])
                    out.append(world.ITEMS.get(a) or {'item_type': 0, 'id': a, 'success': 2})
                return self._send(200, {'response': {'store_items': out}})
            if p == 'IStoreService/GetTagList/v1/':
                return self._send(200, {'response': {'version_hash': 'test', 'tags': [{'tagid': t, 'name': n} for t, n in world.TAGS.items()]}})
            if p == 'IStoreQueryService/Query/v1/':
                tags = [m['tagids'][0] for m in inp['query']['filters'].get('tagids_must_match', [])]
                got = _items_with_all_tags(tags)[:inp['query'].get('count', 50)]
                return self._send(200, {'response': {'metadata': {'total_matching_records': len(got), 'start': 0, 'count': len(got)},
                                                     'ids': [{'appid': it['id']} for it in got], 'store_items': got}})
            if p == 'IStoreQueryService/SearchSuggestions/v1/':
                term = inp.get('search_term', '').lower()
                got = [it for it in world.ITEMS.values() if term in it['name'].lower()][:inp.get('max_results', 50)]
                return self._send(200, {'response': {'metadata': {'total_matching_records': len(got)}, 'ids': [{'appid': it['id']} for it in got],
                                                     'store_items': [{'id': it['id'], 'appid': it['id'], 'name': it['name'], 'type': it['type'],
                                                                      'related_items': it.get('related_items', {})} for it in got]}})
            if p == 'IUserReviewsService/GetAppReviews/v1/':
                revs = world.REVIEWS.get(int(q.get('appid', 0)), [])
                return self._send(200, {'response': {'query_summary': {'num_reviews': len(revs), 'review_score': 8, 'review_score_desc': 'Very Positive',
                                                                       'total_positive': sum(r['voted_up'] for r in revs),
                                                                       'total_negative': sum(not r['voted_up'] for r in revs), 'total_reviews': len(revs)},
                                                     'reviews': revs, 'cursor': 'AoJ'}})
            return self._send(404, {'error': 'unknown steam path'})
        if p.startswith('/youtube/v3/'):
            api_key = self.headers.get('X-Goog-Api-Key')
            self.server.youtube_keys.append(api_key)
            if 'key' in q or api_key != world.DUMMY_KEY:
                return self._send(400, {'error': {'code': 400, 'message': 'API key not valid.', 'errors': [{'reason': 'badRequest'}]}})
            ep = p[len('/youtube/v3/'):]
            if ep == 'search':
                pages = world.SEARCH.get(q.get('q'), [[]])
                tok = q.get('pageToken')
                n = int(tok[len(world.PAGE_TOKEN):]) if tok else 1
                if (q.get('q'), n) in self.server.fail:   # failure injection for tests: (query, page number)
                    return self._send(503, {'error': {'code': 503, 'message': 'Backend Error', 'errors': [{'reason': 'backendError'}]}})
                ids = pages[n - 1] if n <= len(pages) else []
                body = {'kind': 'youtube#searchListResponse', 'items': [{'kind': 'youtube#searchResult', 'id': {'kind': 'youtube#video', 'videoId': v}} for v in ids],
                        'pageInfo': {'totalResults': sum(map(len, pages)), 'resultsPerPage': 50}}
                if n < len(pages):
                    body['nextPageToken'] = world.PAGE_TOKEN + str(n + 1)
                return self._send(200, body)
            if ep == 'videos':
                id_key = q.get('id', '')
                if self.server.videos_calls == 0:
                    self.server.video_batches.clear()
                    self.server.fail_video_503_counts.clear()
                if not self.server.fail_videos:
                    self.server.videos_calls += 1
                    batch_num = self.server.videos_calls
                else:
                    if id_key not in self.server.video_batches:
                        self.server.videos_calls += 1
                        self.server.video_batches[id_key] = self.server.videos_calls
                    batch_num = self.server.video_batches[id_key]
                if batch_num in self.server.fail_videos:
                    cnt = self.server.fail_video_503_counts.get(batch_num, 0) + 1
                    self.server.fail_video_503_counts[batch_num] = cnt
                    if cnt <= 3:
                        return self._send(503, {'error': {'code': 503, 'message': 'Backend Error', 'errors': [{'reason': 'backendError'}]}})
                ids = id_key.split(',')
                if batch_num in self.server.cut_videos:    # a 200 whose body stops short of its length
                    body = json.dumps({'kind': 'youtube#videoListResponse', 'items': [world.VIDEOS[v] for v in ids if v in world.VIDEOS]}).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body[:len(body) // 2])
                    self.close_connection = True
                    return
                return self._send(200, {'kind': 'youtube#videoListResponse', 'items': [world.VIDEOS[v] for v in ids if v in world.VIDEOS]})
            if ep == 'channels':
                ids = [x for x in q.get('id', '').split(',') if x]
                items = [world.CHANNELS[c] for c in ids if c in world.CHANNELS]
                return self._send(200, {'kind': 'youtube#channelListResponse', 'items': items})
            return self._send(404, {'error': {'code': 404, 'message': 'unknown endpoint'}})
        return self._send(404, {'error': 'unknown host path'})


def start():
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    srv.requests = []
    srv.youtube_keys = []
    srv.fail = set()     # (search query, page number) pairs that answer HTTP 503
    # videos.list calls that answer HTTP 503, by call number (1 = the first videos.list call since videos_calls was
    # last set to 0). One tracker run reads its ids 50 at a time, so for one run the call number is the batch number.
    srv.fail_videos = set()
    srv.cut_videos = set()   # videos.list calls, by the same number, whose 200 response is cut off half-way
    srv.videos_calls = 0
    srv.video_batches = {}
    srv.fail_video_503_counts = {}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def env_for(srv):
    base = 'http://127.0.0.1:%d/' % srv.server_address[1]
    return {'GAMECROWDS_STEAM_BASE': base + 'steam/', 'GAMECROWDS_YTAPI_BASE': base + 'youtube/v3/'}


if __name__ == '__main__':
    s = start()
    for k, v in env_for(s).items():
        print('%s=%s' % (k, v))
    print('GAMECROWDS_YOUTUBE_API_KEY=%s' % world.DUMMY_KEY)
    print('Stand-in running. Ctrl+C to stop.')
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
