"""Local dossier state, separate from the legacy coverage database."""
from contextlib import contextmanager, nullcontext
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat
from uuid import uuid4

from .idf import _linked, is_macos_system_link, local_path


NAME = "dossiers-v1.sqlite3"
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS owner (only_row INTEGER PRIMARY KEY CHECK (only_row=1), scope TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY, target TEXT NOT NULL, comps TEXT NOT NULL, title TEXT, created TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS attempt (
        run TEXT NOT NULL REFERENCES runs(id), operation TEXT NOT NULL, bucket TEXT NOT NULL,
        day TEXT NOT NULL, attempted_at TEXT,
        status TEXT NOT NULL CHECK (status IN ('pending', 'complete', 'partial', 'failed')),
        PRIMARY KEY (run, operation)
    )""",
    "CREATE INDEX IF NOT EXISTS attempt_quota ON attempt(day,bucket)",
    """CREATE TABLE IF NOT EXISTS capture (
        id TEXT PRIMARY KEY, run TEXT NOT NULL REFERENCES runs(id), source TEXT NOT NULL,
        kind TEXT NOT NULL, identity TEXT NOT NULL, observed TEXT NOT NULL, expires TEXT NOT NULL,
        payload TEXT, UNIQUE (run,id)
    )""",
    "CREATE INDEX IF NOT EXISTS capture_run ON capture(run,source,kind,identity)",
    """CREATE TABLE IF NOT EXISTS review (
        id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES runs(id), capture TEXT NOT NULL REFERENCES capture(id),
        reviewed_at TEXT NOT NULL, decision TEXT NOT NULL CHECK (decision IN ('confirmed', 'rejected')),
        related_app TEXT, provenance TEXT REFERENCES capture(id),
        UNIQUE (run,capture,reviewed_at,decision,related_app,provenance)
    )""",
    """CREATE TABLE IF NOT EXISTS suppressed (
        source TEXT NOT NULL, identity TEXT NOT NULL, PRIMARY KEY(source,identity)
    )""",
)
SCHEMA_2 = (
    """CREATE TABLE community_vetting (
        run TEXT NOT NULL REFERENCES runs(id), identity TEXT NOT NULL REFERENCES capture(id),
        thread TEXT NOT NULL REFERENCES capture(id), rules TEXT NOT NULL REFERENCES capture(id),
        vetted_at TEXT NOT NULL, PRIMARY KEY(run,identity,thread,rules)
    )""",
    """CREATE TABLE scan_claim (
        run TEXT PRIMARY KEY REFERENCES runs(id), generation TEXT NOT NULL, expires TEXT NOT NULL
    )""",
    "ALTER TABLE attempt ADD COLUMN checkpoint TEXT",
)
SCHEMA_3 = """CREATE TABLE community_vetting_event (
    id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES runs(id),
    identity TEXT NOT NULL REFERENCES capture(id), thread TEXT NOT NULL REFERENCES capture(id),
    rules TEXT NOT NULL REFERENCES capture(id),
    identity_review INTEGER NOT NULL REFERENCES review(id), thread_review INTEGER NOT NULL REFERENCES review(id),
    rules_review INTEGER NOT NULL REFERENCES review(id), vetted_at TEXT NOT NULL,
    UNIQUE (run,identity_review,thread_review,rules_review)
)"""


class DossierStoreError(ValueError):
    """Local dossier state could not be opened safely."""


def _regular(path, mode, *, allow_macos_system_link=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if _linked(info):
        if allow_macos_system_link and is_macos_system_link(path):
            try:
                target = path.stat()
            except OSError:
                raise DossierStoreError("Use a local dossier directory without links.") from None
            if mode(target.st_mode):
                return True
        raise DossierStoreError("Use a local dossier directory without links.")
    if not mode(info.st_mode):
        raise DossierStoreError("Use a local dossier directory without links.")
    return True


def _path(home, write):
    folder = local_path(home)
    for directory in (*reversed(folder.parents), folder):
        allow_sys = directory in folder.parents
        if not _regular(directory, stat.S_ISDIR, allow_macos_system_link=allow_sys):
            if not write:
                return None
            directory.mkdir(exist_ok=True)
            _regular(directory, stat.S_ISDIR, allow_macos_system_link=allow_sys)
    path = folder / NAME
    present = _regular(path, stat.S_ISREG)
    for suffix in ("-journal", "-wal", "-shm"):
        _regular(Path(str(path) + suffix), stat.S_ISREG)
    return path if write or present else None


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.rollback()
        raise
    else:
        db.commit()


@contextmanager
def connect(home, *, write):
    path = _path(home, write)
    if path is None:
        yield None
        return
    mode = "rwc" if write else "ro"
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.execute("PRAGMA secure_delete=ON")
        with transaction(db) if write else nullcontext():
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and write and not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1"
            ).fetchone():
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute("INSERT INTO owner VALUES (1,?)", ("local:" + uuid4().hex,))
                db.execute("PRAGMA user_version=1")
                version = 1
            if version == 1 and write:
                for statement in SCHEMA_2:
                    db.execute(statement)
                db.execute("PRAGMA user_version=2")
                version = 2
            if version == 2 and write:
                db.execute(SCHEMA_3)
                db.execute("PRAGMA user_version=3")
                version = 3
            if version not in (1, 2, 3):
                raise DossierStoreError("Unsupported local dossier database schema.")
        if not write:
            db.execute("BEGIN")
        yield db
    finally:
        db.close()


def owner(db):
    return db.execute("SELECT scope FROM owner WHERE only_row=1").fetchone()["scope"]


def start_run(db, target, comps, title, created=None):
    key = "run:" + uuid4().hex
    db.execute("INSERT INTO runs VALUES (?,?,?,?,?)", (key, target, json.dumps(comps), title, created))
    return key


def run_record(db, key):
    row = db.execute("SELECT target,comps,title,created FROM runs WHERE id=?", (key,)).fetchone()
    if row is None:
        raise DossierStoreError("Choose an existing local dossier run.")
    return {**row, "comps": json.loads(row["comps"])}


def count_attempts(db, day, bucket):
    return db.execute("SELECT count(*) FROM attempt WHERE day=? AND bucket=?", (day, bucket)).fetchone()[0]


def reserve(db, run, operation, bucket, day, limit, at=None, *, generation=None, run_limit=None, clock=None):
    with transaction(db):
        if clock is not None:
            at, day = clock()
        if generation is not None and not owns_scan(db, run, generation, at):
            return False
        if db.execute("SELECT 1 FROM attempt WHERE run=? AND operation=?", (run, operation)).fetchone():
            return False
        if run_limit is not None and db.execute(
            "SELECT count(*) FROM attempt WHERE run=? AND bucket=?", (run, bucket)
        ).fetchone()[0] >= run_limit:
            return False
        if count_attempts(db, day, bucket) >= limit:
            return False
        db.execute("INSERT INTO attempt(run,operation,bucket,day,attempted_at,status) VALUES (?,?,?,?,?,'pending')",
                   (run, operation, bucket, day, at))
        return True


def record_capture(db, run, capture):
    key = "observation:" + uuid4().hex
    db.execute(
        "INSERT INTO capture VALUES (?,?,?,?,?,?,?,?)",
        (key, run, capture["source"], capture["kind"], capture["identity"],
         capture["payload"]["observed_at"], capture["expires"],
         json.dumps(capture["payload"], ensure_ascii=False, sort_keys=True)),
    )
    return key


def settle(db, run, operation, status, observations, *, generation=None, clock=None, checkpoint=None):
    with transaction(db):
        if generation is not None and not owns_scan(db, run, generation, clock):
            return None
        cursor = db.execute(
            "UPDATE attempt SET status=?,checkpoint=? WHERE run=? AND operation=? AND status='pending'",
            (status, checkpoint, run, operation),
        )
        if cursor.rowcount != 1:
            raise DossierStoreError("There is no pending dossier request to settle.")
        return [record_capture(db, run, capture) for capture in observations]


def owns_scan(db, run, generation, at):
    row = db.execute("SELECT expires FROM scan_claim WHERE run=? AND generation=?", (run, generation)).fetchone()
    return row is not None and row["expires"] > (at() if callable(at) else at)


def claim_scan(db, run, clock):
    generation = uuid4().hex
    with transaction(db):
        at, expires = clock()
        result = db.execute(
            """INSERT INTO scan_claim VALUES (?,?,?) ON CONFLICT(run) DO UPDATE
               SET generation=excluded.generation,expires=excluded.expires WHERE scan_claim.expires<=?""",
            (run, generation, expires, at),
        )
        return generation if result.rowcount == 1 else None


def release_scan(db, run, generation):
    db.execute("DELETE FROM scan_claim WHERE run=? AND generation=?", (run, generation))


def work_result(db, run, operation):
    return db.execute("SELECT status,checkpoint FROM attempt WHERE run=? AND operation=?", (run, operation)).fetchone()


def attempts(db, run):
    return [dict(row) for row in db.execute(
        "SELECT operation,bucket,day,attempted_at,status FROM attempt WHERE run=? ORDER BY operation", (run,)
    )]


def captures(db, run, as_of="9999-12-31T23:59:59Z"):
    rows = db.execute(
        """SELECT c.*, r.id AS review_id, r.reviewed_at, r.decision, r.related_app, r.provenance FROM capture c
           LEFT JOIN review r ON r.id=(
               SELECT id FROM review WHERE run=c.run AND capture=c.id AND reviewed_at<=?
               ORDER BY reviewed_at DESC,id DESC LIMIT 1
           )
           WHERE c.run=? AND c.observed<=? ORDER BY c.rowid""",
        (as_of, run, as_of),
    )
    result = [{**row, "payload": json.loads(row["payload"]) if row["payload"] is not None else None,
               "related_reviews": []} for row in rows]
    reviews = db.execute(
        """SELECT capture, decision, reviewed_at, related_app, provenance FROM review
           WHERE run=? AND reviewed_at<=? ORDER BY reviewed_at,id""",
        (run, as_of),
    )
    scoped = {}
    for review in reviews:
        decisions = scoped.setdefault(review["capture"], {})
        if review["related_app"] is None:
            if review["decision"] == "rejected":
                decisions.clear()
        else:
            decisions[review["related_app"]] = dict(review)
    for row in result:
        approved = [review for review in scoped.get(row["id"], {}).values()
                    if review["decision"] == "confirmed"]
        row["related_reviews"] = approved
        if approved:
            row["decision"] = "confirmed"
            row["reviewed_at"] = max(review["reviewed_at"] for review in approved)
    return result


def review_capture(db, run, key, when, decision, related_app=None, provenance=None):
    with transaction(db):
        row = db.execute("SELECT payload,expires FROM capture WHERE run=? AND id=?", (run, key)).fetchone()
        if row is None or row["payload"] is None or row["expires"] <= when:
            raise DossierStoreError("Choose a current observation from this dossier run.")
        if provenance is not None:
            live = db.execute(
                """SELECT c.id FROM capture c WHERE c.run=? AND c.id=? AND c.expires>? AND c.payload IS NOT NULL
                   AND (SELECT decision FROM review WHERE run=c.run AND capture=c.id
                        ORDER BY reviewed_at DESC,id DESC LIMIT 1)='confirmed'""",
                (run, provenance, when),
            ).fetchone()
            if live is None:
                raise DossierStoreError("The exact identity revision is no longer approved.")
        db.execute(
            "INSERT OR IGNORE INTO review(run,capture,reviewed_at,decision,related_app,provenance) VALUES (?,?,?,?,?,?)",
            (run, key, when, decision, related_app, provenance),
        )


def suppress(db, source, identity):
    db.execute("INSERT OR IGNORE INTO suppressed VALUES (?,?)", (source, identity))


def suppressed(db):
    return {(row["source"], row["identity"]) for row in db.execute("SELECT source,identity FROM suppressed")}


def _community_reviews(db, run, keys, at, *, legacy=False):
    ids = []
    for key in keys:
        matches = db.execute(
            """SELECT id,decision,reviewed_at FROM review WHERE run=? AND capture=? AND reviewed_at<=?
               ORDER BY reviewed_at DESC,id DESC LIMIT 2""",
            (run, key, at),
        ).fetchall()
        if not matches or matches[0]["decision"] != "confirmed":
            return None
        if legacy and len(matches) == 2 and matches[0]["reviewed_at"] == at:
            return None
        ids.append(matches[0]["id"])
    return tuple(ids)


def vet_community(db, run, keys, reviewed, at):
    with transaction(db):
        if _community_reviews(db, run, keys, at) != reviewed:
            raise DossierStoreError("Review the current community observations before vetting.")
        db.execute(
            """INSERT OR IGNORE INTO community_vetting_event
               (run,identity,thread,rules,identity_review,thread_review,rules_review,vetted_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (run, *keys, *reviewed, at),
        )


def community_vettings(db, run, as_of):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version < 2:
        return {}
    events = {}
    for row in db.execute(
        "SELECT identity,thread,rules,vetted_at FROM community_vetting WHERE run=? AND vetted_at<=?", (run, as_of),
    ):
        keys = (row["identity"], row["thread"], row["rules"])
        reviewed = _community_reviews(db, run, keys, row["vetted_at"], legacy=True)
        if reviewed is not None:
            events[(*keys, *reviewed)] = row["vetted_at"]
    if version >= 3:
        for row in db.execute(
            """SELECT identity,thread,rules,identity_review,thread_review,rules_review,vetted_at
               FROM community_vetting_event WHERE run=? AND vetted_at<=? ORDER BY vetted_at,id""",
            (run, as_of),
        ):
            events[tuple(row)[:-1]] = row["vetted_at"]
    return events


def expire_payloads(db, at):
    """Discard expired data in this store while retaining observation/attempt history."""
    with transaction(db):
        rows = db.execute(
            "SELECT id,identity FROM capture WHERE expires<=? AND payload IS NOT NULL ORDER BY expires,id LIMIT 500",
            (at,),
        ).fetchall()
        db.executemany("UPDATE capture SET payload=NULL,identity=? WHERE id=?",
                       ((capture_identity_key(row["identity"]), row["id"]) for row in rows))
        cleared = len(rows)
        spare = 500 - cleared
        if spare:
            cleared += db.execute(
                """UPDATE attempt SET checkpoint=NULL WHERE (run,operation) IN (
                    SELECT run,operation FROM attempt WHERE checkpoint IS NOT NULL AND
                    attempted_at<=strftime('%Y-%m-%dT%H:%M:%SZ',?,'-30 days')
                    ORDER BY attempted_at,run,operation LIMIT ?
                )""", (at, spare),
            ).rowcount
        return cleared


def capture_identity_key(identity):
    return "local-revision:" + sha256(identity.encode("utf-8")).hexdigest()
