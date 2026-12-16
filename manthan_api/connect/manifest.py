"""Connection manifests (C2): the only declaration of what a connector may read and write."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import yaml

from ..db.core import Database
from ..util import canonical, new_id, sha256_hex, utcnow

MANIFEST_DIR = Path(__file__).resolve().parents[2] / "connectors" / "manifests"
CONNECTION_FOR_RELATION = {"world_v_payment": "conn_paypal", "world_v_dispute": "conn_paypal", "world_v_ticket": "conn_paypal",
                           "world_v_policy": "conn_notion", "exp_episode": "conn_notion"}


class WriteNotDeclared(Exception):
    pass


def load_files() -> dict[str, dict]:
    out = {}
    for f in sorted(MANIFEST_DIR.glob("*.yaml")):
        m = yaml.safe_load(f.read_text(encoding="utf-8"))
        out[m["connection_id"]] = m
    return out


def seed_manifests(conn: sqlite3.Connection, org_id: str) -> None:
    for cid, m in load_files().items():
        if conn.execute("SELECT 1 FROM connection_manifest WHERE org_id=? AND connection_id=?", (org_id, cid)).fetchone():
            continue
        body = canonical(m)
        conn.execute("INSERT INTO connection_manifest(id, org_id, connection_id, version, manifest_json, hash, created_at) VALUES (?,?,?,?,?,?,?)",
                     (new_id("cm_"), org_id, cid, 1, body, sha256_hex(body), utcnow()))


def current(db: Database, org_id: str, connection_id: str) -> dict | None:
    with db.read() as c:
        r = c.execute("SELECT * FROM connection_manifest WHERE org_id=? AND connection_id=? ORDER BY version DESC LIMIT 1", (org_id, connection_id)).fetchone()
    return dict(r) if r else None


def assert_write_declared(db: Database, org_id: str, connection_id: str, op: str) -> dict:
    m = current(db, org_id, connection_id)
    decl = json.loads(m["manifest_json"]) if m else {}
    for w in decl.get("writes", []):
        if w["op"] == op:
            return w
    raise WriteNotDeclared(f"write '{op}' is not declared in the manifest of {connection_id} (C2)")


def rename_field(db: Database, org_id: str, connection_id: str, entity: str, old: str, new: str) -> int:
    """Simulates upstream schema drift: publishes manifest version+1 with one field renamed."""
    def _do(c: sqlite3.Connection):
        cur = c.execute("SELECT * FROM connection_manifest WHERE org_id=? AND connection_id=? ORDER BY version DESC LIMIT 1", (org_id, connection_id)).fetchone()
        m = json.loads(cur["manifest_json"])
        fields = m["fields"][entity]
        if old not in fields:
            raise ValueError(f"{old} not in {entity} fields")
        fields[fields.index(old)] = new
        body = canonical(m)
        c.execute("INSERT INTO connection_manifest(id, org_id, connection_id, version, manifest_json, hash, created_at) VALUES (?,?,?,?,?,?,?)",
                  (new_id("cm_"), org_id, connection_id, cur["version"] + 1, body, sha256_hex(body), utcnow()))
        return cur["version"] + 1
    return db.write(_do)
