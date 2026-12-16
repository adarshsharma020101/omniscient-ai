"""The isolated Actor (C1). The only code path that can call PayPal's write API. It trusts nothing in the
intent row: it re-verifies the verdict hashes, re-runs T0, re-counts approvals and checks the kill switch."""
from __future__ import annotations

import json
import sqlite3

from ..connect.native.paypal import PayPalClient, PayPalError
from ..db import audit
from ..db.core import Database
from ..judge.t0 import run_t0
from ..kernel import killswitch
from ..util import canonical, new_id, sha256_hex, utcnow
from .receipt import build_receipt_v2, store_receipt
from .rules import MONEY_ACTIONS, approvals_satisfied


class ActorRefusal(Exception):
    pass


def _check(db: Database, org_id: str, it: dict) -> dict:
    with db.read() as c:
        verdicts = {r["tier"]: json.loads(r["payload_json"]) for r in
                    c.execute("SELECT tier, payload_json FROM verdict WHERE org_id=? AND intent_id=?", (org_id, it["id"]))}
        aps = [dict(r) for r in c.execute("SELECT user_id, role, decision FROM approval WHERE org_id=? AND intent_id=?", (org_id, it["id"]))]
        conn = c.execute("SELECT disabled_at FROM world_connection WHERE org_id=? AND kind='paypal'", (org_id,)).fetchone()
    if killswitch.is_on(db, org_id, "disable_connection") or (conn and conn["disabled_at"]):
        raise ActorRefusal("connection disabled (C10)")
    fin = verdicts.get("FINAL")
    if not fin or fin["verdict"] != "approve":
        raise ActorRefusal("no FINAL approve verdict (C1)")
    if fin["hash"] != it["verdict_hash"] or sha256_hex(canonical({k: v for k, v in fin.items() if k != "hash"})) != fin["hash"]:
        raise ActorRefusal("FINAL verdict hash mismatch")
    for t in ("T0", "T1", "T2", "T3"):
        v = verdicts.get(t)
        if not v or v["hash"] != fin["tier_hashes"][t] or sha256_hex(canonical({k: x for k, x in v.items() if k != "hash"})) != v["hash"]:
            raise ActorRefusal(f"{t} verdict missing or altered")
    t0 = verdicts["T0"]
    if t0["inputs"] is not None and run_t0(t0["inputs"])["verdict"] != "approve":
        raise ActorRefusal("T0 re-run rejects")
    if it["action"] in MONEY_ACTIONS and it["amount_minor"] != (t0["inputs"] or {}).get("refund_minor"):
        raise ActorRefusal("intent amount differs from the amount T0 judged")
    if not approvals_satisfied(it["risk_class"], aps) and not (it["risk_class"] != "C" and _autonomy_approved(db, org_id, it["id"])):
        raise ActorRefusal(f"Class {it['risk_class']} approvals not satisfied (C1)")
    return verdicts


def _autonomy_approved(db: Database, org_id: str, intent_id: str) -> bool:
    with db.read() as c:
        return bool(c.execute("SELECT 1 FROM audit_event WHERE org_id=? AND kind='intent.auto_approved' AND payload_json LIKE ?",
                              (org_id, f'%"{intent_id}"%')).fetchone())


def execute_intent(db: Database, org_id: str, intent_id: str, paypal: PayPalClient) -> dict:
    with db.read() as c:
        row = c.execute("SELECT * FROM intent WHERE id=? AND org_id=?", (intent_id, org_id)).fetchone()
        done = c.execute("SELECT * FROM actor_execution WHERE intent_id=?", (intent_id,)).fetchone()
    if not row:
        raise ActorRefusal("unknown intent")
    it = dict(row)
    if done:
        return {"status": "already_executed", "payment_ref": done["payment_ref"]}
    if it["status"] != "approved":
        raise ActorRefusal(f"intent status is {it['status']}")
    _check(db, org_id, it)

    request = {"capture": it["capture_ref"], "amount_minor": it["amount_minor"], "currency": it["currency"], "request_id": it["idempotency_key"]}
    try:
        if it["action"] in MONEY_ACTIONS:
            resp = paypal.refund_capture(it["capture_ref"], it["amount_minor"], it["currency"], it["idempotency_key"])
            status, ref, mode = resp.get("status", "UNKNOWN"), resp.get("id"), paypal.mode
        else:  # request_evidence and similar Class A actions move no money
            resp, status, ref, mode = {"note": "no external write"}, "COMPLETED", None, "fixture"
    except PayPalError as e:
        resp, status, ref, mode = {"error": e.body, "http_status": e.status}, "FAILED", None, paypal.mode

    def _do(c: sqlite3.Connection):
        c.execute("INSERT INTO actor_execution(id, org_id, intent_id, status, mode, request_json, response_json, payment_ref, created_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?)", (new_id("ax_"), org_id, intent_id, status, mode, canonical(request), canonical(resp), ref, utcnow()))
        c.execute("UPDATE intent SET status=?, updated_at=? WHERE id=?", ("executed" if status == "COMPLETED" else "failed", utcnow(), intent_id))
        c.execute("UPDATE cases SET status=? WHERE id=?", ("resolved" if status == "COMPLETED" else "failed", it["case_id"]))
        audit.append(c, org_id, "actor", "actor_worker", "actor.executed",
                     {"intent_id": intent_id, "status": status, "mode": mode, "payment_ref": ref, "amount_minor": it["amount_minor"]})
        rid = None
        if status == "COMPLETED":
            rcp = build_receipt_v2(c, org_id, intent_id)
            rid = store_receipt(c, db.blobs, rcp)
        return rid
    rid = db.write(_do)
    return {"status": status, "payment_ref": ref, "mode": mode, "receipt_id": rid}
