"""Intent lifecycle: propose (analysis + jury) -> human approvals -> queue for the isolated Actor."""
from __future__ import annotations

import json
import os
import sqlite3

from manthan_agent.analysis import analyze
from manthan_agent.system_one import system_one_for_profile

from ..auth.core import AuthError, RequestContext
from ..config import Settings
from ..db import audit, queue
from ..db.core import Database
from ..judge import jury as J
from ..kernel import killswitch
from ..mirror import mirror
from ..util import canonical, new_id, utcnow
from .rules import MONEY_ACTIONS, approvals_satisfied, can_approve


def propose(db: Database, s: Settings, ctx: RequestContext, case_id: str) -> dict:
    a = analyze(db, ctx.org_id, case_id, system_one=system_one_for_profile(s.profile), profile=s.profile)
    jury = J.run_jury(db, ctx.org_id, a, mirror.load_calibrator(db, ctx.org_id))
    rec = a["recommendation"]
    blocked = jury["final"]["verdict"] != "approve"
    iid = new_id("int_")
    capability = a["case"]["case_type"]
    p1 = jury["tiers"]["T1"]["p"]

    def _do(c: sqlite3.Connection):
        now = utcnow()
        status = "blocked" if blocked else "pending_approval"
        c.execute("INSERT INTO intent(id, org_id, case_id, action, amount_minor, currency, risk_class, status, capture_ref, verdict_hash, "
                  "analysis_json, idempotency_key, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (iid, ctx.org_id, case_id, rec["action"], rec["amount_minor"], rec["currency"], rec["risk_class"], status, a["pay_ref"],
                   jury["final"]["hash"], canonical(a), "omni-" + iid, ctx.user_id, now, now))
        J.persist(c, ctx.org_id, case_id, iid, jury)
        ev = audit.append(c, ctx.org_id, "user", ctx.user_id, "intent.proposed",
                          {"intent_id": iid, "case_id": case_id, "action": rec["action"], "amount_minor": rec["amount_minor"],
                           "final": jury["final"]["verdict"], "verdict_hash": jury["final"]["hash"]})
        c.execute("INSERT INTO case_event(id, org_id, case_id, kind, payload_json, at) VALUES (?,?,?,?,?,?)",
                  (new_id("ce_"), ctx.org_id, case_id, "intent_proposed", canonical({"intent_id": iid, "audit_seq": ev["seq"]}), now))
        c.execute("UPDATE cases SET status=? WHERE id=?", ("blocked" if blocked else "proposed", case_id))
        mirror.log_prediction(c, ctx.org_id, case_id=case_id, intent_id=iid, capability=capability, question="human_approves", p=p1)
        return ev
    db.write(_do)
    return {"intent_id": iid, "status": "blocked" if blocked else "pending_approval", "jury": jury, "analysis": a}


def _load(db: Database, org_id: str, intent_id: str):
    with db.read() as c:
        it = c.execute("SELECT * FROM intent WHERE id=? AND org_id=?", (intent_id, org_id)).fetchone()
        ap = [dict(r) for r in c.execute("SELECT user_id, role, decision FROM approval WHERE intent_id=?", (intent_id,))]
    if not it:
        raise AuthError("Intent not found", 404)
    return dict(it), ap


def decide(db: Database, ctx: RequestContext, intent_id: str, decision: str) -> dict:
    it, _ = _load(db, ctx.org_id, intent_id)
    if it["status"] not in ("pending_approval",):
        raise AuthError(f"Intent is {it['status']}; it cannot be {decision}d", 409)
    if not can_approve(ctx.role, it["risk_class"]):
        raise AuthError(f"Role '{ctx.role}' cannot decide Class {it['risk_class']} intents", 403)

    def _do(c: sqlite3.Connection):
        try:
            c.execute("INSERT INTO approval(id, org_id, intent_id, user_id, role, decision, created_at) VALUES (?,?,?,?,?,?,?)",
                      (new_id("ap_"), ctx.org_id, intent_id, ctx.user_id, ctx.role, decision, utcnow()))
        except sqlite3.IntegrityError:
            raise AuthError("You already decided this intent", 409) from None
        audit.append(c, ctx.org_id, "user", ctx.user_id, f"intent.{decision}", {"intent_id": intent_id, "role": ctx.role})
        aps = [dict(r) for r in c.execute("SELECT user_id, role, decision FROM approval WHERE intent_id=?", (intent_id,))]
        if decision == "deny":
            c.execute("UPDATE intent SET status='denied', updated_at=? WHERE id=?", (utcnow(), intent_id))
            mirror.resolve_for_intent(c, ctx.org_id, intent_id, 0)
            return "denied"
        if approvals_satisfied(it["risk_class"], aps):
            c.execute("UPDATE intent SET status='approved', updated_at=? WHERE id=?", (utcnow(), intent_id))
            mirror.resolve_for_intent(c, ctx.org_id, intent_id, 1)
            queries = [q["sql"] for q in json.loads(it["analysis_json"])["queries"]]
            c.execute("INSERT INTO case_event(id, org_id, case_id, kind, payload_json, at) VALUES (?,?,?,?,?,?)",
                      (new_id("ce_"), ctx.org_id, it["case_id"], "accepted_episode", canonical({"queries": queries, "episode": intent_id}), utcnow()))
            return "approved"
        return "pending_approval"
    status = db.write(_do)
    if status == "approved":
        queue.enqueue(db, ctx.org_id, "actor", {"intent_id": intent_id}, dedupe_key=f"actor:{intent_id}")
    if status in ("approved", "denied"):
        mirror.recompute(db, ctx.org_id)
    return {"intent_id": intent_id, "status": status}


def maybe_autoexecute(db: Database, ctx: RequestContext, intent_id: str) -> bool:
    """Earned autonomy (C8): level comes only from Mirror. Class A at L2+, Class B at L3 only when explicitly enabled."""
    it, _ = _load(db, ctx.org_id, intent_id)
    if it["status"] != "pending_approval" or it["risk_class"] == "C" or killswitch.is_on(db, ctx.org_id, "freeze_autonomy"):
        return False
    with db.read() as c:
        case_type = c.execute("SELECT case_type FROM cases WHERE id=?", (it["case_id"],)).fetchone()[0]
    lvl = mirror.level_for(db, ctx.org_id, case_type)
    ok = (it["risk_class"] == "A" and lvl >= 2) or (it["risk_class"] == "B" and lvl >= 3
                                                    and os.environ.get("OMNI_PAYMENT_AUTOEXEC_ENABLED", "false").lower() == "true")
    if ok:
        def _do(c: sqlite3.Connection):
            c.execute("UPDATE intent SET status='approved', updated_at=? WHERE id=?", (utcnow(), it["id"]))
            audit.append(c, ctx.org_id, "system", "autonomy", "intent.auto_approved", {"intent_id": it["id"], "level": lvl})
        db.write(_do)
        queue.enqueue(db, ctx.org_id, "actor", {"intent_id": it["id"]}, dedupe_key=f"actor:{it['id']}")
    return ok


_ = MONEY_ACTIONS
