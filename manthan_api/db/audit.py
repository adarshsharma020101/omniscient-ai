"""Hash-chained audit log (C9). One chain per org; all appends happen inside a writer transaction."""
from __future__ import annotations

import sqlite3
from typing import Any

from ..util import canonical, new_id, sha256_hex, utcnow

GENESIS = "0" * 64


def event_hash(prev_hash: str, org_id: str, actor_type: str, actor_id: str, kind: str, payload: Any, at: str) -> str:
    return sha256_hex(canonical({"prev": prev_hash, "org": org_id, "actor_type": actor_type,
                                 "actor_id": actor_id, "kind": kind, "payload": payload, "at": at}))


def append(conn: sqlite3.Connection, org_id: str, actor_type: str, actor_id: str, kind: str, payload: dict) -> dict:
    row = conn.execute("SELECT hash FROM audit_event WHERE org_id=? ORDER BY seq DESC LIMIT 1", (org_id,)).fetchone()
    prev = row[0] if row else GENESIS
    at = utcnow()
    h = event_hash(prev, org_id, actor_type, actor_id, kind, payload, at)
    eid = new_id("aud_")
    cur = conn.execute(
        "INSERT INTO audit_event(id, org_id, prev_hash, hash, actor_type, actor_id, kind, payload_json, at) "
        "VALUES (?,?,?,?,?,?,?,?,?)", (eid, org_id, prev, h, actor_type, actor_id, kind, canonical(payload), at))
    return {"seq": cur.lastrowid, "id": eid, "prev_hash": prev, "hash": h, "kind": kind, "at": at}


def verify_chain(conn: sqlite3.Connection, org_id: str) -> tuple[bool, str]:
    prev = GENESIS
    import json
    for r in conn.execute("SELECT * FROM audit_event WHERE org_id=? ORDER BY seq", (org_id,)):
        if r["prev_hash"] != prev:
            return False, f"chain broken at seq {r['seq']}: prev_hash mismatch"
        h = event_hash(prev, org_id, r["actor_type"], r["actor_id"], r["kind"], json.loads(r["payload_json"]), r["at"])
        if h != r["hash"]:
            return False, f"event seq {r['seq']} was modified (hash mismatch)"
        prev = r["hash"]
    return True, "ok"
