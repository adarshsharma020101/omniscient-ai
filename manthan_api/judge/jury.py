"""Four-tier jury (spec 9.1). T0 and T3 are hard vetoes; T1 and T2 are independent (T2 never sees T1)."""
from __future__ import annotations

import json

from ..db.core import Database
from ..memory import memory_sql as msql
from ..mirror.calibration import apply_calibrator
from ..util import canonical, new_id, sha256_hex, utcnow
from .t0 import run_t0


def _seal(v: dict) -> dict:
    v["hash"] = sha256_hex(canonical({k: x for k, x in v.items() if k != "hash"}))
    return v


def tier0(a: dict) -> dict:
    if a["recommendation"]["amount_minor"] == 0:
        return _seal({"tier": "T0", "inputs": None, "remaining_minor": None, "checks": {"no_money_moves": True}, "verdict": "approve"})
    return _seal({"tier": "T0", "inputs": a["t0_inputs"], **run_t0(a["t0_inputs"])})


def tier1(a: dict, calibrator: dict | None) -> dict:
    raw = a["system_one"]["answers"]["human_would_approve"]
    p = apply_calibrator(raw, calibrator)
    return _seal({"tier": "T1", "verdict": "approve" if p >= 0.5 else "reject", "p_raw": raw, "p": p,
                  "calibrated": bool(calibrator), "backend": a["system_one"]["backend"]})


def tier2(a: dict) -> dict:
    """Rubric critic, 1-4 per axis. Takes only the brief, never T1's score."""
    claims, rec = a["claims"], a["recommendation"]
    missing = len(a["frame"]["missing_slots"])
    moves_money = rec["amount_minor"] > 0
    scores = {
        "completeness": 4 if (missing == 0 or not moves_money) else max(1, 3 - missing),  # asking for the gap IS the complete answer
        "unsupported_claims": 4 if claims and all(c["citations"] for c in claims) else 1,
        "counterarguments": 4 if (a["route"] == "swarm" or not a["doubts"]) else 3,
        "proportionality": 4 if (not moves_money or rec["amount_minor"] <= (a["facts"]["dispute"] or {}).get("amount_minor", 0)) else 1,
    }
    if any(c.get("citations") and any(str(x).startswith("synthetic:") for x in c["citations"]) for c in claims):
        scores["unsupported_claims"] = 1  # branch-only evidence can never back a real payout
    return _seal({"tier": "T2", "verdict": "approve" if min(scores.values()) >= 3 else "reject", "scores": scores})


def tier3(db: Database, org_id: str, a: dict) -> dict:
    """Deterministic re-execution: re-run every recorded query at its (valid_at, known_at), re-hash every cited
    snapshot, recompute every arithmetic figure. Any mismatch rejects."""
    problems: list[str] = []
    for q in a["queries"]:
        r = msql.memory_sql(db, org_id, q["sql"], q["valid_at"], q["known_at"])
        if sha256_hex(canonical(r["rows"])) != q["result_hash"]:
            problems.append(f"query result changed: {q['sql'][:60]}...")
    cited = {s for c in a["claims"] for s in c["citations"]}
    with db.read() as c:
        for sha in sorted(cited):
            row = c.execute("SELECT payload_json FROM world_snapshot WHERE org_id=? AND sha256=?", (org_id, sha)).fetchone()
            if not row:
                problems.append(f"citation does not resolve: {sha[:20]}")
            elif sha256_hex(row["payload_json"]) != sha:
                problems.append(f"snapshot hash mismatch: {sha[:12]}")
    for c in a["claims"]:
        ar = c.get("arithmetic")
        if ar:
            exp = (ar["amount"] * ar["undelivered"] * 2 + ar["total"]) // (2 * ar["total"])
            if exp != ar["result"] or ar["result"] != a["recommendation"]["amount_minor"]:
                problems.append("arithmetic mismatch")
    return _seal({"tier": "T3", "verdict": "reject" if problems else "approve", "problems": problems,
                  "queries_rerun": len(a["queries"]), "snapshots_checked": len(cited)})


def run_jury(db: Database, org_id: str, a: dict, calibrator: dict | None = None) -> dict:
    t = {"T0": tier0(a), "T1": tier1(a, calibrator), "T2": tier2(a), "T3": tier3(db, org_id, a)}
    reasons = [k for k, v in t.items() if v["verdict"] != "approve"]
    if a["blocking_doubts"]:
        reasons.append("blocking_doubts")
    final = _seal({"tier": "FINAL", "verdict": "reject" if reasons else "approve", "reasons": reasons,
                   "tier_hashes": {k: v["hash"] for k, v in t.items()}, "analysis_hash": a["analysis_hash"]})
    return {"tiers": t, "final": final}


def persist(conn, org_id: str, case_id: str, intent_id: str | None, jury: dict) -> None:
    for v in [*jury["tiers"].values(), jury["final"]]:
        conn.execute("INSERT INTO verdict(id, org_id, case_id, intent_id, tier, verdict, payload_json, hash, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (new_id("vd_"), org_id, case_id, intent_id, v["tier"], v["verdict"], canonical(v), v["hash"], utcnow()))


_ = json
