"""Mirror: prediction ledger, calibration metrics, deterministic earned autonomy (C8) and the doubt register."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from ..db import audit
from ..db.core import Database
from ..kernel import killswitch
from ..util import canonical, iso, new_id, utcnow
from . import calibration as cal


def autonomy_level(n: int, brier_score: float, reversals_30d: int, frozen: bool) -> int:
    """n<15 -> L0; Brier>0.20 -> L1; n>=30 & Brier<=0.20 -> L2; n>=60 & Brier<=0.15 -> L3; -1 level per reversal."""
    if frozen or n < 15:
        return 0
    if brier_score > 0.20:
        base = 1
    elif n >= 60 and brier_score <= 0.15:
        base = 3
    elif n >= 30:
        base = 2
    else:
        base = 1
    return max(0, base - reversals_30d)


def log_prediction(conn: sqlite3.Connection, org_id: str, *, case_id: str | None, intent_id: str | None, capability: str,
                   question: str, p: float, source: str = "live") -> str:
    pid = new_id("pr_")
    conn.execute("INSERT INTO self_prediction(id, org_id, case_id, intent_id, capability, question, p, source, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (pid, org_id, case_id, intent_id, capability, question, p, source, utcnow()))
    return pid


def resolve_for_intent(conn: sqlite3.Connection, org_id: str, intent_id: str, outcome: int) -> int:
    return conn.execute("UPDATE self_prediction SET outcome=?, resolved_at=? WHERE org_id=? AND intent_id=? AND outcome IS NULL",
                        (outcome, utcnow(), org_id, intent_id)).rowcount


def record_reversal(db: Database, org_id: str, capability: str, intent_id: str | None, user_id: str) -> None:
    def _do(c: sqlite3.Connection):
        c.execute("INSERT INTO self_reversal(id, org_id, capability, intent_id, at) VALUES (?,?,?,?,?)",
                  (new_id("rv_"), org_id, capability, intent_id, utcnow()))
        audit.append(c, org_id, "user", user_id, "mirror.reversal", {"capability": capability, "intent_id": intent_id})
    db.write(_do)
    recompute(db, org_id)


def metrics(db: Database, org_id: str, capability: str | None = None, include_demo: bool = True) -> dict:
    sql = "SELECT p, outcome, source FROM self_prediction WHERE org_id=? AND outcome IS NOT NULL"
    args: list = [org_id]
    if capability:
        sql += " AND capability=?"
        args.append(capability)
    if not include_demo:
        sql += " AND source='live'"
    with db.read() as c:
        rows = c.execute(sql, args).fetchall()
    ps, ys = [r["p"] for r in rows], [r["outcome"] for r in rows]
    n = len(ps)
    return {"n": n, "brier": cal.brier(ps, ys) if n else None, "ece": cal.ece(ps, ys) if n else None,
            "auroc": cal.auroc(ps, ys) if n else None, "demo_fixture_n": sum(1 for r in rows if r["source"] == "demo_fixture"),
            "reliability": _reliability(ps, ys)}


def _reliability(ps: list[float], ys: list[int], bins: int = 5) -> list[dict]:
    out = []
    for b in range(bins):
        sel = [(p, y) for p, y in zip(ps, ys, strict=True) if min(int(p * bins), bins - 1) == b]
        if sel:
            out.append({"bin": f"{b / bins:.1f}-{(b + 1) / bins:.1f}", "n": len(sel), "mean_p": sum(p for p, _ in sel) / len(sel),
                        "frac_pos": sum(y for _, y in sel) / len(sel)})
    return out


def recompute(db: Database, org_id: str) -> list[dict]:
    """Recompute every capability's autonomy level from resolved outcomes. The agent cannot call this with a level."""
    frozen = killswitch.is_on(db, org_id, "freeze_autonomy")
    since = iso(datetime.now(timezone.utc) - timedelta(days=30))
    with db.read() as c:
        caps = [r[0] for r in c.execute("SELECT DISTINCT capability FROM self_prediction WHERE org_id=? UNION SELECT capability FROM self_capability WHERE org_id=?", (org_id, org_id))]
        revs = {r["capability"]: r["k"] for r in c.execute("SELECT capability, count(*) k FROM self_reversal WHERE org_id=? AND at>? GROUP BY capability", (org_id, since))}
    out = []
    for cap in caps:
        m = metrics(db, org_id, cap)
        lvl = autonomy_level(m["n"], m["brier"] if m["brier"] is not None else 1.0, revs.get(cap, 0), frozen)

        def _do(c: sqlite3.Connection, cap=cap, m=m, lvl=lvl):
            old = c.execute("SELECT autonomy_level FROM self_capability WHERE org_id=? AND capability=?", (org_id, cap)).fetchone()
            if old:
                c.execute("UPDATE self_capability SET n_resolved=?, brier=?, autonomy_level=?, updated_at=? WHERE org_id=? AND capability=?",
                          (m["n"], m["brier"], lvl, utcnow(), org_id, cap))
            else:
                c.execute("INSERT INTO self_capability(id, org_id, capability, n_resolved, brier, autonomy_level, updated_at) VALUES (?,?,?,?,?,?,?)",
                          (new_id("cap_"), org_id, cap, m["n"], m["brier"], lvl, utcnow()))
            if old is None or old["autonomy_level"] != lvl:
                audit.append(c, org_id, "system", "mirror", "mirror.autonomy_changed",
                             {"capability": cap, "from": old["autonomy_level"] if old else None, "to": lvl, "n": m["n"], "brier": m["brier"]})
        db.write(_do)
        out.append({"capability": cap, "n": m["n"], "brier": m["brier"], "level": lvl})
    refit_calibrator(db, org_id)
    return out


def refit_calibrator(db: Database, org_id: str) -> dict | None:
    with db.read() as c:
        rows = c.execute("SELECT p, outcome FROM self_prediction WHERE org_id=? AND outcome IS NOT NULL AND question='human_approves'", (org_id,)).fetchall()
    if len(rows) < 30:
        return None
    fit = cal.fit([r["p"] for r in rows], [r["outcome"] for r in rows])
    db.write(lambda c: c.execute("INSERT INTO self_setting(org_id, key, value_json, updated_at) VALUES (?,?,?,?) "
                                 "ON CONFLICT(org_id, key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                                 (org_id, "calibrator:verifier", canonical(fit), utcnow())))
    return fit


def load_calibrator(db: Database, org_id: str) -> dict | None:
    import json
    with db.read() as c:
        r = c.execute("SELECT value_json FROM self_setting WHERE org_id=? AND key='calibrator:verifier'", (org_id,)).fetchone()
    return json.loads(r["value_json"]) if r else None


def level_for(db: Database, org_id: str, capability: str) -> int:
    if killswitch.is_on(db, org_id, "freeze_autonomy"):
        return 0
    with db.read() as c:
        r = c.execute("SELECT autonomy_level FROM self_capability WHERE org_id=? AND capability=?", (org_id, capability)).fetchone()
    return r["autonomy_level"] if r else 0
