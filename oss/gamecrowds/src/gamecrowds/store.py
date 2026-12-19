"""The local data store: one SQLite file on the user's own machine (config.db_path()).

What it holds, and where each row comes from:
- steam_items, tag_names: Steam store data from keyless official calls, with fetched_at.
- comp_sets, comp_edits: the comp finder's last suggestion for a game, and your own edits to it.
- videos: YouTube Data API values (title, channel, publish time) with fetched_at. Description fields are
  never stored: the YouTube client deletes them before anything reaches this module.
- coverage: the tracker's candidates for your game and your decisions (confirmed or rejected, with your
  own labels for stage, format and language).
- lead_rows: which video showed which channel covering which comp, for the leads.
- unread_ids: video ids a search paid for that a run has not read yet, because it stopped part-way. The next
  run of the same command reads them before it pays for a new search. Ids only, no YouTube text.
- exports: the paths of CSV files the tool wrote.
- api_calls: the YouTube call log. It holds the endpoint, the quota bucket the call used ('searches' for
  search.list, 'units' for every other call), its cost in that bucket (column units), what was sent (ids,
  query, page number), the time and our own status class, and no value the API returned. Rows written
  before the two buckets have no bucket and store 100 for a search: they are read as 1 search.
Nothing here is ever sent anywhere.
"""
import contextlib
import datetime
import json
import os
import sqlite3
import stat

from . import config, games, idf

SCHEMA = """
CREATE TABLE IF NOT EXISTS steam_items (appid TEXT PRIMARY KEY, item TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tag_names (tagid INTEGER PRIMARY KEY, name TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS comp_sets (target_appid TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS comp_edits (target_appid TEXT NOT NULL, appid TEXT NOT NULL, action TEXT NOT NULL,
    created_at TEXT NOT NULL, PRIMARY KEY (target_appid, appid));
CREATE TABLE IF NOT EXISTS videos (video_id TEXT PRIMARY KEY, channel_id TEXT, channel_title TEXT, title TEXT,
    published_at TEXT, fetched_at TEXT NOT NULL, status TEXT NOT NULL, view_count INTEGER);
CREATE TABLE IF NOT EXISTS channels (channel_id TEXT PRIMARY KEY, handle TEXT, subscriber_count INTEGER,
    channel_avg_views INTEGER, public_contact_url TEXT, has_public_email INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS coverage (game_appid TEXT NOT NULL, video_id TEXT NOT NULL, rule TEXT NOT NULL,
    detail TEXT, flag TEXT, status TEXT NOT NULL, stage TEXT, format TEXT, language TEXT, note TEXT,
    found_at TEXT NOT NULL, decided_at TEXT, PRIMARY KEY (game_appid, video_id));
CREATE TABLE IF NOT EXISTS lead_rows (target_appid TEXT NOT NULL, comp_appid TEXT NOT NULL, video_id TEXT NOT NULL,
    rule TEXT NOT NULL, found_at TEXT NOT NULL, PRIMARY KEY (target_appid, comp_appid, video_id));
CREATE TABLE IF NOT EXISTS unread_ids (kind TEXT NOT NULL, target_appid TEXT NOT NULL, comp_appid TEXT NOT NULL,
    query TEXT NOT NULL, video_ids TEXT NOT NULL, searched_at TEXT NOT NULL, PRIMARY KEY (kind, target_appid, comp_appid));
CREATE TABLE IF NOT EXISTS exports (path TEXT PRIMARY KEY, written_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_calls (n INTEGER PRIMARY KEY AUTOINCREMENT, timestamp_utc TEXT NOT NULL,
    endpoint TEXT NOT NULL, sent TEXT NOT NULL, units INTEGER NOT NULL, result TEXT NOT NULL, bucket TEXT);
"""

# The bucket of a call-log row. A row from before the two buckets has none: a search is in the searches bucket.
BUCKET = "COALESCE(bucket, CASE WHEN endpoint = 'search' THEN 'searches' ELSE 'units' END)"


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _saved_comp_base(db, appid):
    def saved(base):
        row = db.execute('SELECT result FROM comp_sets WHERE target_appid = ?', (base,)).fetchone()
        return bool(row and isinstance(json.loads(row[0]).get('served'), list))

    if saved(appid):
        return appid
    row = db.execute('SELECT item, fetched_at FROM steam_items WHERE appid = ?', (appid,)).fetchone()
    age = games._age_days(row[1]) if row else None
    if age is not None and 0 <= age <= games.STEAM_MAX_AGE_DAYS:
        item = json.loads(row[0])
        parent = str((item.get('related_items') or {}).get('parent_appid') or '')
        if item.get('success') == 1 and item.get('type') == 1 and parent.isascii() and parent.isdecimal():
            if saved(parent):
                return parent
    return None


def read_saved_comp_base(appid):
    """Look for a saved set without creating a DB, applying migrations or writing SQLite sidecars."""
    try:
        path = idf.local_path(config.db_path())
        for component in (*reversed(path.parents), path):
            info = component.lstat()
            expected = stat.S_ISREG if component == path else stat.S_ISDIR
            if idf._linked(info):
                if component != path and idf.is_macos_system_link(component) and expected(component.stat().st_mode):
                    continue
                return None
            if not expected(info.st_mode):
                return None
        if any(path.with_name(path.name + suffix).exists() for suffix in ('-wal', '-journal')):
            return None
        with path.open('rb') as stream:
            header = stream.read(20)
        # This immutable probe only supports normal rollback-journal databases. WAL may have a newer snapshot.
        if header[:16] != b'SQLite format 3\0' or header[18:20] != b'\x01\x01':
            return None
        with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            return _saved_comp_base(db, appid)
    except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error):
        return None


class Store:
    def __init__(self, path=None):
        self.path = path or config.db_path()
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        # Every statement is CREATE TABLE IF NOT EXISTS, so a file from an earlier version gains any new table
        # (unread_ids, round 4) on open and keeps every row it holds.
        self.db.executescript(SCHEMA)
        # Round 5 (ruling R-OSS-7): the call log gains a bucket column. Existing rows are kept, with no bucket.
        if 'bucket' not in [r[1] for r in self.db.execute('PRAGMA table_info(api_calls)')]:
            self.db.execute('ALTER TABLE api_calls ADD COLUMN bucket TEXT')
        if 'view_count' not in [r[1] for r in self.db.execute('PRAGMA table_info(videos)')]:
            self.db.execute('ALTER TABLE videos ADD COLUMN view_count INTEGER')
        self.db.commit()

    def close(self):
        self.db.close()

    # Steam data
    def put_items(self, items, fetched_at=None):
        ts = fetched_at or now()
        self.db.executemany('INSERT OR REPLACE INTO steam_items VALUES (?, ?, ?)',
                            [(str(a), json.dumps(it, sort_keys=True), ts) for a, it in items.items()])
        self.db.commit()

    def items(self, appids=None):
        if appids is None:
            rows = self.db.execute('SELECT appid, item FROM steam_items').fetchall()
        else:
            ids = [str(a) for a in appids]
            rows = []
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                rows += self.db.execute('SELECT appid, item FROM steam_items WHERE appid IN (%s)' % ','.join('?' * len(chunk)), chunk).fetchall()
        return {r['appid']: json.loads(r['item']) for r in rows}

    def item_fetched_at(self, appid):
        r = self.db.execute('SELECT fetched_at FROM steam_items WHERE appid = ?', (str(appid),)).fetchone()
        return r['fetched_at'] if r else None

    def put_tag_names(self, names):
        ts = now()
        self.db.executemany('INSERT OR REPLACE INTO tag_names VALUES (?, ?, ?)', [(int(t), n, ts) for t, n in names.items()])
        self.db.commit()

    def tag_names(self):
        return {str(r['tagid']): r['name'] for r in self.db.execute('SELECT tagid, name FROM tag_names')}

    # Comps
    def saved_comp_base(self, appid):
        return _saved_comp_base(self.db, appid)

    def put_comp_set(self, target, result):
        self.db.execute('INSERT OR REPLACE INTO comp_sets VALUES (?, ?, ?)', (str(target), json.dumps(result), now()))
        self.db.commit()

    def comp_set(self, target):
        r = self.db.execute('SELECT result FROM comp_sets WHERE target_appid = ?', (str(target),)).fetchone()
        return json.loads(r['result']) if r else None

    def edit_comp(self, target, appid, action):
        self.db.execute('INSERT OR REPLACE INTO comp_edits VALUES (?, ?, ?, ?)', (str(target), str(appid), action, now()))
        self.db.commit()

    def clear_edit(self, target, appid):
        self.db.execute('DELETE FROM comp_edits WHERE target_appid = ? AND appid = ?', (str(target), str(appid)))
        self.db.commit()

    def comp_edits(self, target):
        return {r['appid']: r['action'] for r in self.db.execute(
            'SELECT appid, action FROM comp_edits WHERE target_appid = ? ORDER BY created_at, appid', (str(target),))}

    # YouTube data
    def put_videos(self, recs):
        """Saves video records. A video YouTube returned gets its current values. A video it no longer returns keeps
        its last-known title, channel, publish time and fetched_at, and only its status changes; one never seen
        before gets a row with the status alone."""
        rows = [{**r, 'view_count': r.get('view_count')} for r in recs]
        self.db.executemany(
            'INSERT OR REPLACE INTO videos (video_id, channel_id, channel_title, title, published_at, fetched_at, status, view_count) '
            'VALUES (:video_id, :channel_id, :channel_title, :title, :published_at, :fetched_at, :status, :view_count)',
            [r for r in rows if r['status'] == 'ok'],
        )
        for r in rows:
            if r['status'] == 'ok':
                continue
            cur = self.db.execute('UPDATE videos SET status = ? WHERE video_id = ?', (r['status'], r['video_id']))
            if not cur.rowcount:
                self.db.execute(
                    'INSERT INTO videos (video_id, channel_id, channel_title, title, published_at, fetched_at, status, view_count) '
                    'VALUES (:video_id, :channel_id, :channel_title, :title, :published_at, :fetched_at, :status, :view_count)',
                    r,
                )
        self.db.commit()

    def put_channels(self, recs):
        """Saves hydrated YouTube channel metadata without storing descriptions or email addresses."""
        rows = [
            (
                r['channel_id'], r.get('handle'), r.get('subscriber_count'),
                r.get('channel_avg_views'), r.get('public_contact_url'),
                int(bool(r.get('has_public_email'))), r['fetched_at'],
            )
            for r in recs
        ]
        self.db.executemany(
            'INSERT OR REPLACE INTO channels (channel_id, handle, subscriber_count, channel_avg_views, '
            'public_contact_url, has_public_email, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
            rows,
        )
        self.db.commit()

    def channels(self, channel_ids=None):
        if channel_ids is None:
            rows = self.db.execute('SELECT * FROM channels').fetchall()
        else:
            ids = [str(c) for c in dict.fromkeys(channel_ids) if c]
            if not ids:
                return {}
            rows = []
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                rows += self.db.execute(
                    'SELECT * FROM channels WHERE channel_id IN (%s)' % ','.join('?' * len(chunk)), chunk
                ).fetchall()
        out = {}
        for r in rows:
            d = dict(r)
            d['has_public_email'] = bool(d.get('has_public_email'))
            out[d['channel_id']] = d
        return out

    def video(self, vid):
        r = self.db.execute('SELECT * FROM videos WHERE video_id = ?', (vid,)).fetchone()
        return dict(r) if r else None

    def video_ids(self):
        return [r['video_id'] for r in self.db.execute('SELECT video_id FROM videos ORDER BY video_id')]

    def stale_videos(self, days):
        """Videos YouTube still returned at the last read, fetched more than `days` days ago. A video it no longer
        returns keeps its last-known values, which a refresh can't renew, so it is not listed."""
        cut = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
        return [dict(r) for r in self.db.execute("SELECT video_id, fetched_at FROM videos WHERE fetched_at < ? AND status = 'ok' "
                                                 'ORDER BY fetched_at', (cut,))]

    def channel_ids(self):
        return [r['channel_id'] for r in self.db.execute('SELECT channel_id FROM channels ORDER BY channel_id')]

    def stale_channels(self, days):
        """Stored channel rows fetched more than `days` days ago, oldest first."""
        cut = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
        return [dict(r) for r in self.db.execute(
            'SELECT channel_id, fetched_at FROM channels WHERE fetched_at < ? ORDER BY fetched_at, channel_id', (cut,)
        )]

    # Coverage tracker
    def add_coverage(self, game, vid, rule, detail, flag, status):
        """Adds a candidate. A video already decided (confirmed or rejected) keeps its decision."""
        old = self.db.execute('SELECT status FROM coverage WHERE game_appid = ? AND video_id = ?', (str(game), vid)).fetchone()
        if old and old['status'] in ('confirmed', 'rejected'):
            self.db.execute('UPDATE coverage SET rule = ?, detail = ?, flag = ? WHERE game_appid = ? AND video_id = ?',
                            (rule, detail, flag, str(game), vid))
        elif old:
            self.db.execute('UPDATE coverage SET rule = ?, detail = ?, flag = ?, status = ? WHERE game_appid = ? AND video_id = ?',
                            (rule, detail, flag, status, str(game), vid))
        else:
            self.db.execute('INSERT INTO coverage (game_appid, video_id, rule, detail, flag, status, found_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                            (str(game), vid, rule, detail, flag, status, now()))
        self.db.commit()

    def decide(self, game, vid, status, stage=None, fmt=None, language=None, note=None):
        cur = self.db.execute('UPDATE coverage SET status = ?, stage = ?, format = ?, language = ?, note = ?, decided_at = ? '
                              'WHERE game_appid = ? AND video_id = ?', (status, stage, fmt, language, note, now(), str(game), vid))
        self.db.commit()
        return cur.rowcount

    def coverage(self, game, statuses=None):
        q = ('SELECT c.*, v.title, v.channel_id, v.channel_title, v.published_at, v.fetched_at, v.status AS video_status, v.view_count '
             'FROM coverage c LEFT JOIN videos v ON v.video_id = c.video_id WHERE c.game_appid = ?')
        args = [str(game)]
        if statuses:
            q += ' AND c.status IN (%s)' % ','.join('?' * len(statuses))
            args += list(statuses)
        q += ' ORDER BY v.published_at DESC, c.video_id'
        return [dict(r) for r in self.db.execute(q, args)]

    # Leads
    def add_comp_lead_rows(self, target, comp, rows):
        """Adds to one comp's lead rows for a target and keeps the rows it already has. Every leads run saves its
        rows this way, as soon as each comp finishes: no run deletes a lead row (ruling R-OSS-8). A row the run
        finds again gets its current rule and found_at."""
        self.db.executemany('INSERT OR REPLACE INTO lead_rows VALUES (?, ?, ?, ?, ?)',
                            [(str(target), str(comp), v, rule, now()) for v, rule in rows])
        self.db.commit()

    def drop_lead_comp(self, target, comp):
        """Removes one comp's lead rows and unread search ids for a target. Called only when the developer removes
        that comp with edit-comps --remove: no leads run deletes anything (ruling R-OSS-8)."""
        self.db.execute('DELETE FROM lead_rows WHERE target_appid = ? AND comp_appid = ?', (str(target), str(comp)))
        self.db.execute("DELETE FROM unread_ids WHERE kind = 'leads' AND target_appid = ? AND comp_appid = ?", (str(target), str(comp)))
        self.db.commit()

    def lead_rows(self, target):
        q = ('SELECT l.comp_appid, l.video_id, l.rule, v.title, v.channel_id, v.channel_title, v.published_at, v.fetched_at, '
             'v.status AS video_status, v.view_count FROM lead_rows l LEFT JOIN videos v ON v.video_id = l.video_id WHERE l.target_appid = ? '
             'ORDER BY v.channel_id, v.published_at DESC')
        return [dict(r) for r in self.db.execute(q, (str(target),))]

    # Search results paid for and not read yet
    def keep_unread(self, kind, target, comp, query, ids):
        """Saves the video ids a search paid for that are not read yet (kind 'track' or 'leads'; comp is '' for the
        tracker). An entry keeps the time of the search that found its ids. An empty list removes the entry."""
        key = (kind, str(target), str(comp or ''))
        if not ids:
            self.db.execute('DELETE FROM unread_ids WHERE kind = ? AND target_appid = ? AND comp_appid = ?', key)
        else:
            cur = self.db.execute('UPDATE unread_ids SET query = ?, video_ids = ? WHERE kind = ? AND target_appid = ? AND comp_appid = ?',
                                  (query, json.dumps(list(ids))) + key)
            if not cur.rowcount:
                self.db.execute('INSERT INTO unread_ids VALUES (?, ?, ?, ?, ?, ?)', key + (query, json.dumps(list(ids)), now()))
        self.db.commit()

    def unread(self, kind, target, comp=''):
        r = self.db.execute('SELECT query, video_ids, searched_at FROM unread_ids WHERE kind = ? AND target_appid = ? AND comp_appid = ?',
                            (kind, str(target), str(comp or ''))).fetchone()
        return {'query': r['query'], 'video_ids': json.loads(r['video_ids']), 'searched_at': r['searched_at']} if r else None

    # Exports the tool wrote, so an export by file name never overwrites anything else
    def put_export(self, path):
        self.db.execute('INSERT OR REPLACE INTO exports VALUES (?, ?)', (os.path.normcase(path), now()))
        self.db.commit()

    def is_export(self, path):
        return self.db.execute('SELECT 1 FROM exports WHERE path = ?', (os.path.normcase(path),)).fetchone() is not None

    # Call log
    def log_call(self, endpoint, sent, cost, result, bucket):
        """One call: its bucket ('searches' or 'units') and its cost in that bucket."""
        self.db.execute('INSERT INTO api_calls (timestamp_utc, endpoint, sent, units, result, bucket) VALUES (?, ?, ?, ?, ?, ?)',
                        (now(), endpoint, sent, cost, result, bucket))
        self.db.commit()

    def units_since(self, ts):
        """Units drawn from the daily pool since ts. Searches are not in it."""
        r = self.db.execute('SELECT COALESCE(SUM(units), 0) AS u FROM api_calls WHERE timestamp_utc >= ? AND %s = ?' % BUCKET,
                            (ts, 'units')).fetchone()
        return r['u']

    def searches_since(self, ts):
        """search.list calls since ts. Each counts 1, including an old row that stored 100 units."""
        r = self.db.execute('SELECT COUNT(*) AS s FROM api_calls WHERE timestamp_utc >= ? AND %s = ?' % BUCKET,
                            (ts, 'searches')).fetchone()
        return r['s']

    def calls(self):
        """The call log, each row with its bucket and its cost in that bucket. An old search row reads as 1 search."""
        out = []
        for r in self.db.execute('SELECT n, timestamp_utc, endpoint, sent, units, result, %s AS bucket FROM api_calls ORDER BY n' % BUCKET):
            d = dict(r)
            d['cost'] = 1 if d['bucket'] == 'searches' else d.pop('units')
            d.pop('units', None)
            out.append(d)
        return out
