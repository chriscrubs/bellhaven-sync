"""SQLite store for proposals and decisions. This is what makes re-runs safe."""
import json
import sqlite3
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
  key TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  subject TEXT NOT NULL,
  title TEXT NOT NULL,
  confidence TEXT,
  account_id TEXT,
  slug TEXT,
  payload TEXT NOT NULL,
  evidence TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | applied | rejected | failed | superseded
  created_at TEXT NOT NULL,
  first_run_id INTEGER,
  decided_at TEXT,
  reviewer_note TEXT,
  result TEXT,
  error TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT, finished_at TEXT, summary TEXT
);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=None):
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def start_run(db):
    cur = db.execute("INSERT INTO runs(started_at) VALUES (?)", (now(),))
    db.commit()
    return cur.lastrowid


def finish_run(db, run_id, summary):
    db.execute("UPDATE runs SET finished_at=?, summary=? WHERE id=?", (now(), json.dumps(summary), run_id))
    db.commit()


def upsert_proposals(db, proposals, run_id):
    """Insert new findings. A key that already exists (pending or decided) is never re-proposed.
    If a still-pending proposal for the same kind+subject now has a different payload
    (website changed), the old one is marked superseded."""
    stats = {"new": 0, "already_pending": 0, "already_decided": 0, "superseded": 0}
    current_keys = set()
    for p in proposals:
        current_keys.add(p["key"])
        row = db.execute("SELECT status FROM proposals WHERE key=?", (p["key"],)).fetchone()
        if row and row["status"] == "superseded":
            db.execute("UPDATE proposals SET status='pending', decided_at=NULL WHERE key=?", (p["key"],))
            stats["new"] += 1
            continue
        if row:
            stats["already_pending" if row["status"] == "pending" else "already_decided"] += 1
            continue
        n = db.execute("UPDATE proposals SET status='superseded', decided_at=? "
                       "WHERE kind=? AND subject=? AND status='pending'", (now(), p["kind"], p["subject"])).rowcount
        stats["superseded"] += n
        db.execute(
            "INSERT INTO proposals(key, kind, subject, title, confidence, account_id, slug, payload, evidence,"
            " created_at, first_run_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (p["key"], p["kind"], p["subject"], p["title"], p["confidence"], p["account_id"], p["slug"],
             json.dumps(p["payload"], default=str), json.dumps(p["evidence"], default=str), now(), run_id))
        stats["new"] += 1
    # pending items the latest run no longer produces are stale (someone fixed the CRM by hand, etc.)
    for row in db.execute("SELECT key FROM proposals WHERE status='pending'").fetchall():
        if row["key"] not in current_keys:
            db.execute("UPDATE proposals SET status='superseded', decided_at=? WHERE key=?", (now(), row["key"]))
            stats["superseded"] += 1
    db.commit()
    return stats


def get(db, key):
    r = db.execute("SELECT * FROM proposals WHERE key=?", (key,)).fetchone()
    return _row(r) if r else None


def list_(db, status=None):
    q, args = "SELECT * FROM proposals", ()
    if status:
        q, args = q + " WHERE status=?", (status,)
    q += " ORDER BY CASE kind WHEN 'chow' THEN 0 WHEN 'reparent' THEN 1 WHEN 'mark_duplicate' THEN 2 " \
         "WHEN 'create' THEN 3 WHEN 'update_fields' THEN 4 ELSE 5 END, confidence DESC, title"
    return [_row(r) for r in db.execute(q, args).fetchall()]


def set_status(db, key, status, result=None, error=None, reviewer_note=None):
    db.execute("UPDATE proposals SET status=?, decided_at=?, result=COALESCE(?, result), error=?, "
               "reviewer_note=COALESCE(?, reviewer_note) WHERE key=?",
               (status, now(), json.dumps(result, default=str) if result is not None else None, error,
                reviewer_note, key))
    db.commit()


def counts(db):
    return {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) n FROM proposals GROUP BY status")}


def last_run(db):
    r = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


def _row(r):
    d = dict(r)
    for k in ("payload", "evidence", "result"):
        if d.get(k):
            d[k] = json.loads(d[k])
    return d
