"""SQLite job queue: atomic claim via one short BEGIN IMMEDIATE (UPDATE ... RETURNING), lease recovery."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from ..util import canonical, iso, new_id, utcnow
from .core import Database


def enqueue(db: Database, org_id: str, kind: str, payload: dict, *, dedupe_key: str | None = None,
            delay_s: float = 0, max_attempts: int = 5) -> str | None:
    now = utcnow()
    avail = iso(datetime.now(timezone.utc) + timedelta(seconds=delay_s))
    jid = new_id("job_")

    def _do(c: sqlite3.Connection):
        cur = c.execute(
            "INSERT OR IGNORE INTO job_queue(id, org_id, kind, payload_json, available_at, dedupe_key, max_attempts, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (jid, org_id, kind, canonical(payload), avail, dedupe_key, max_attempts, now, now))
        return jid if cur.rowcount else None
    return db.write(_do)


def claim(db: Database, worker: str, kinds: list[str] | None = None, lease_s: float = 30) -> dict | None:
    now_dt = datetime.now(timezone.utc)
    now, until = iso(now_dt), iso(now_dt + timedelta(seconds=lease_s))
    kind_sql, kind_args = "", []
    if kinds:
        kind_sql = f" AND kind IN ({','.join('?' * len(kinds))})"
        kind_args = list(kinds)

    def _do(c: sqlite3.Connection):
        row = c.execute(
            "UPDATE job_queue SET status='leased', lease_owner=?, leased_until=?, attempts=attempts+1, updated_at=? "
            "WHERE id = (SELECT id FROM job_queue WHERE available_at <= ? AND attempts < max_attempts"
            " AND (status='pending' OR (status='leased' AND leased_until < ?))" + kind_sql +
            " ORDER BY created_at LIMIT 1) RETURNING *", [worker, until, now, now, now, *kind_args]).fetchone()
        return dict(row) if row else None
    return db.write(_do)


def complete(db: Database, job_id: str, worker: str) -> bool:
    return db.write(lambda c: c.execute(
        "UPDATE job_queue SET status='done', updated_at=? WHERE id=? AND lease_owner=? AND status='leased'",
        (utcnow(), job_id, worker)).rowcount == 1)


def fail(db: Database, job_id: str, worker: str, error: str, retry_in_s: float = 5) -> None:
    avail = iso(datetime.now(timezone.utc) + timedelta(seconds=retry_in_s))

    def _do(c: sqlite3.Connection):
        c.execute(
            "UPDATE job_queue SET status=CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending' END,"
            " available_at=?, last_error=?, lease_owner=NULL, leased_until=NULL, updated_at=? WHERE id=? AND lease_owner=?",
            (avail, error[:2000], utcnow(), job_id, worker))
    db.write(_do)
