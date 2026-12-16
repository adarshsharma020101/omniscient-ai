"""Kill switches (C10). Read from the database on every check, so they bind every worker immediately."""
from __future__ import annotations

import sqlite3

from ..db import audit
from ..db.core import Database
from ..util import utcnow
from .constitution import KILL_SWITCHES


def is_on(db: Database, org_id: str, name: str) -> bool:
    with db.read() as c:
        r = c.execute("SELECT enabled FROM kill_switch WHERE org_id=? AND name=?", (org_id, name)).fetchone()
    return bool(r and r["enabled"])


def all_states(db: Database, org_id: str) -> dict[str, bool]:
    return {n: is_on(db, org_id, n) for n in sorted(KILL_SWITCHES)}


def set_switch(db: Database, org_id: str, name: str, enabled: bool, user_id: str) -> None:
    if name not in KILL_SWITCHES:
        raise ValueError(f"unknown kill switch {name}")

    def _do(c: sqlite3.Connection):
        c.execute("INSERT INTO kill_switch(org_id, name, enabled, set_by, at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(org_id, name) DO UPDATE SET enabled=excluded.enabled, set_by=excluded.set_by, at=excluded.at",
                  (org_id, name, int(enabled), user_id, utcnow()))
        audit.append(c, org_id, "user", user_id, "kill_switch.set", {"name": name, "enabled": enabled})
    db.write(_do)
