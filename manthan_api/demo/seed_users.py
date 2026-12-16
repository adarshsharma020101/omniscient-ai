"""Demo accounts. These plaintext passwords exist ONLY here and in docs/DEMO_SCRIPT.md (spec 4.2).
They are hashed with Argon2id at seed time; auth logic never references them."""
from __future__ import annotations

import sqlite3

from ..auth.core import hash_password
from ..db.core import Database
from ..util import utcnow

DEMO_ORG_ID = "org_demo_001"
DEMO_ORG_NAME = "Acme Commerce Demo"

DEMO_USERS = [
    ("usr_admin_001", "Maya Lin", "admin@omniscient.local", "Admin@Omni2026!", "admin"),
    ("usr_lead_001", "Marcus Vance", "lead@omniscient.local", "Lead@Omni2026!", "lead"),
    ("usr_analyst_001", "Priya Nair", "analyst@omniscient.local", "Analyst@Omni2026!", "analyst"),
    ("usr_viewer_001", "Devon Brooks", "viewer@omniscient.local", "Viewer@Omni2026!", "viewer"),
    ("usr_demo_001", "Demo Presenter", "demo@omniscient.local", "Demo@Omni2026!", "presenter"),
]


def public_demo_credentials() -> list[dict]:
    return [{"name": n, "email": e, "password": p, "role": r} for _, n, e, p, r in DEMO_USERS]


def seed_users(db: Database) -> int:
    hashed = [(uid, n, e, hash_password(p), r) for uid, n, e, p, r in DEMO_USERS]  # hash outside the writer

    def _do(c: sqlite3.Connection) -> int:
        now = utcnow()
        c.execute("INSERT OR IGNORE INTO organizations(id, name, created_at) VALUES (?,?,?)", (DEMO_ORG_ID, DEMO_ORG_NAME, now))
        added = 0
        for uid, name, email, pw_hash, role in hashed:
            if c.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                continue
            c.execute("INSERT INTO users(id, email, name, created_at) VALUES (?,?,?,?)", (uid, email, name, now))
            c.execute("INSERT INTO memberships(id, org_id, user_id, role, created_at) VALUES (?,?,?,?,?)",
                      (f"mem_{uid}", DEMO_ORG_ID, uid, role, now))
            c.execute("INSERT INTO local_credentials(user_id, password_hash, updated_at) VALUES (?,?,?)", (uid, pw_hash, now))
            added += 1
        return added
    return db.write(_do)
