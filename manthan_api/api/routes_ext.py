"""Routes for milestones M4-M8 (cases/branches, intents, mirror, foundry, evolution, channels, model registry)."""
from __future__ import annotations

import hashlib
import hmac
import json
import random
import sqlite3
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from manthan_agent.analysis import Overrides, analyze
from manthan_agent.system_one import system_one_for_profile

from ..act import intents
from ..act.receipt import build_receipt_v2, verify_receipt
from ..auth.core import RequestContext
from ..channels.commands import ChannelCommandService
from ..channels.slack import SlackApp
from ..channels.telegram import verify_webhook_secret
from ..config import Settings
from ..connect.native.notion import NotionClient, sync_policies
from ..connect.native.paypal import PayPalClient
from ..db import audit
from ..db.core import Database
from ..evolve import sleep
from ..foundry import foundry
from ..kernel import killswitch
from ..mirror import mirror
from ..util import canonical, new_id, utcnow
from ..workers import actor as actor_worker


class OverridesIn(BaseModel):
    exclude_snapshots: list[str] = []
    add_evidence: list[dict] = []
    refund_minor: int | None = None
    valid_at: str | None = None
    known_at: str | None = None
    policy: dict | None = None


class BranchIn(BaseModel):
    name: str = Field(max_length=80)
    overrides: OverridesIn


class SimIn(BaseModel):
    provider: str
    external_user_id: str
    text: str
    private: bool = True


class ToolRunIn(BaseModel):
    name: str
    params: list = []
    valid_at: str | None = None
    known_at: str | None = None


class SwitchIn(BaseModel):
    enabled: bool


class DemoOutcomesIn(BaseModel):
    n: int = Field(default=10, ge=1, le=60)


def _ov(o: OverridesIn) -> Overrides:
    return Overrides(set(o.exclude_snapshots), o.add_evidence, o.refund_minor, o.valid_at, o.known_at, o.policy)


def register(app: FastAPI, db: Database, s: Settings, get_ctx: Callable, require_perm: Callable) -> None:
    svc = ChannelCommandService(db, s)
    s1 = lambda: system_one_for_profile(s.profile)  # noqa: E731

    def summary(a: dict) -> dict:
        return {"recommendation": a["recommendation"], "route": a["route"], "t0": a["t0"]["verdict"], "eligibility": a["eligibility"],
                "best_option": a["twin"]["best_option"], "options": a["twin"]["options"], "doubts": len(a["doubts"]),
                "blocking": len(a["blocking_doubts"]), "missing_slots": a["frame"]["missing_slots"]}

    # ---------------- cases / time machine / counterfactuals ----------------
    @app.get("/api/cases/{case_id}")
    def case_detail(case_id: str, ctx: RequestContext = Depends(require_perm("cases.read"))):
        with db.read() as c:
            r = c.execute("SELECT * FROM cases WHERE id=? AND org_id=?", (case_id, ctx.org_id)).fetchone()
        if not r:
            raise HTTPException(404, "case not found")
        return dict(r)

    @app.get("/api/cases/{case_id}/analysis")
    def case_analysis(case_id: str, valid_at: str | None = None, known_at: str | None = None,
                      ctx: RequestContext = Depends(require_perm("cases.read"))):
        try:
            return analyze(db, ctx.org_id, case_id, valid_at=valid_at, known_at=known_at, system_one=s1(), profile=s.profile)
        except KeyError:
            raise HTTPException(404, "case not found") from None

    @app.post("/api/cases/{case_id}/branches")
    def create_branch(case_id: str, body: BranchIn, ctx: RequestContext = Depends(require_perm("cases.read"))):
        try:
            base = analyze(db, ctx.org_id, case_id, system_one=s1(), profile=s.profile)
            branch = analyze(db, ctx.org_id, case_id, overrides=_ov(body.overrides), system_one=s1(), profile=s.profile)
        except KeyError:
            raise HTTPException(404, "case not found") from None
        bid = new_id("br_")

        def _do(c: sqlite3.Connection):
            c.execute("INSERT INTO case_branch(id, org_id, case_id, name, created_by, created_at) VALUES (?,?,?,?,?,?)",
                      (bid, ctx.org_id, case_id, body.name, ctx.user_id, utcnow()))
            for kind, val in body.overrides.model_dump(exclude_none=True).items():
                if val not in ([], {}):
                    c.execute("INSERT INTO branch_override(id, org_id, branch_id, kind, value_json) VALUES (?,?,?,?,?)",
                              (new_id("bo_"), ctx.org_id, bid, _KIND[kind], canonical(val)))
        db.write(_do)
        return {"branch_id": bid, "baseline": summary(base), "branch": summary(branch), "branch_full": branch,
                "flipped": {k: [base["eligibility"][k], branch["eligibility"][k]] for k in base["eligibility"] if base["eligibility"][k] != branch["eligibility"][k]},
                "best_ev_delta_minor": max(o["ev_minor"] for o in branch["twin"]["options"] if o["eligible"])
                                       - max(o["ev_minor"] for o in base["twin"]["options"] if o["eligible"])}

    @app.get("/api/cases/{case_id}/branches")
    def list_branches(case_id: str, ctx: RequestContext = Depends(require_perm("cases.read"))):
        with db.read() as c:
            return [dict(r) for r in c.execute("SELECT id, name, created_by, created_at FROM case_branch WHERE org_id=? AND case_id=? ORDER BY created_at DESC", (ctx.org_id, case_id))]

    # ---------------- intents / jury / approvals ----------------
    @app.post("/api/cases/{case_id}/propose")
    def propose(case_id: str, ctx: RequestContext = Depends(require_perm("intents.propose"))):
        try:
            res = intents.propose(db, s, ctx, case_id)
        except KeyError:
            raise HTTPException(404, "case not found") from None
        auto = intents.maybe_autoexecute(db, ctx, res["intent_id"]) if res["status"] == "pending_approval" else False
        return {"intent_id": res["intent_id"], "status": "approved" if auto else res["status"], "auto_approved": auto,
                "final": res["jury"]["final"], "tiers": {k: {"verdict": v["verdict"], "hash": v["hash"]} for k, v in res["jury"]["tiers"].items()},
                "jury": res["jury"]}

    @app.get("/api/intents")
    def list_intents(ctx: RequestContext = Depends(require_perm("cases.read"))):
        with db.read() as c:
            return [dict(r) for r in c.execute("SELECT id, case_id, action, amount_minor, currency, risk_class, status, created_by, created_at FROM intent "
                                               "WHERE org_id=? ORDER BY created_at DESC", (ctx.org_id,))]

    @app.get("/api/intents/{iid}")
    def intent_detail(iid: str, ctx: RequestContext = Depends(require_perm("cases.read"))):
        with db.read() as c:
            it = c.execute("SELECT * FROM intent WHERE id=? AND org_id=?", (iid, ctx.org_id)).fetchone()
            if not it:
                raise HTTPException(404, "intent not found")
            vs = {r["tier"]: json.loads(r["payload_json"]) for r in c.execute("SELECT tier, payload_json FROM verdict WHERE intent_id=? ORDER BY created_at", (iid,))}
            ap = [dict(r) for r in c.execute("SELECT user_id, role, decision, created_at FROM approval WHERE intent_id=? ORDER BY created_at", (iid,))]
            ex = c.execute("SELECT status, mode, payment_ref, created_at FROM actor_execution WHERE intent_id=?", (iid,)).fetchone()
        d = {k: it[k] for k in ("id", "case_id", "action", "amount_minor", "currency", "risk_class", "status", "created_at")}
        return {**d, "verdicts": vs, "approvals": ap, "execution": dict(ex) if ex else None, "analysis": json.loads(it["analysis_json"])}

    @app.post("/api/intents/{iid}/{decision}")
    def decide(iid: str, decision: str, ctx: RequestContext = Depends(require_perm("intents.decide"))):
        if decision not in ("approve", "deny"):
            raise HTTPException(404)
        return intents.decide(db, ctx, iid, decision)

    @app.get("/api/intents/{iid}/receipt")
    def intent_receipt(iid: str, ctx: RequestContext = Depends(require_perm("receipts.read"))):
        with db.read() as c:
            if not c.execute("SELECT 1 FROM intent WHERE id=? AND org_id=?", (iid, ctx.org_id)).fetchone():
                raise HTTPException(404, "intent not found")
            r = build_receipt_v2(c, ctx.org_id, iid)
        return {"receipt": r, "verification": verify_receipt(r), "stored": False}

    @app.post("/api/actor/run-once")
    def actor_run_once(ctx: RequestContext = Depends(require_perm("actor.run"))):
        """Convenience for the demo profile only. In real deployments run `omni worker actor` as a separate process:
        it is the only place PayPal credentials are read (C1)."""
        if s.profile != "demo":
            raise HTTPException(404, "run the actor as its own process: omni worker actor")
        return actor_worker.run_once(db, "demo-actor", PayPalClient(None, None)) or {"status": "no jobs"}

    # ---------------- mirror ----------------
    @app.get("/api/mirror")
    def mirror_overview(ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            caps = [dict(r) for r in c.execute("SELECT * FROM self_capability WHERE org_id=?", (ctx.org_id,))]
            recent = [dict(r) for r in c.execute("SELECT id, capability, question, p, outcome, source, created_at FROM self_prediction WHERE org_id=? ORDER BY created_at DESC LIMIT 15", (ctx.org_id,))]
        return {"metrics": mirror.metrics(db, ctx.org_id), "metrics_live_only": mirror.metrics(db, ctx.org_id, include_demo=False),
                "capabilities": caps, "recent": recent, "frozen": killswitch.is_on(db, ctx.org_id, "freeze_autonomy"),
                "rules": "n<15 -> L0; Brier>0.20 -> L1; n>=30 & Brier<=0.20 -> L2; n>=60 & Brier<=0.15 -> L3; -1 level per reversal in 30d"}

    @app.post("/api/mirror/demo-outcomes")
    def demo_outcomes(body: DemoOutcomesIn, ctx: RequestContext = Depends(require_perm("mirror.demo"))):
        """Demo clock advance: adds resolved predictions labelled source='demo_fixture' (never mixed up with live ones)."""
        if s.profile != "demo":
            raise HTTPException(404)
        rng = random.Random(7 + body.n)

        def _do(c: sqlite3.Connection):
            for _ in range(body.n):
                p = rng.choice([0.15, 0.3, 0.7, 0.85, 0.9])
                pid = mirror.log_prediction(c, ctx.org_id, case_id=None, intent_id=None, capability="service_not_rendered",
                                            question="human_approves", p=p, source="demo_fixture")
                c.execute("UPDATE self_prediction SET outcome=?, resolved_at=? WHERE id=?", (int(rng.random() < p), utcnow(), pid))
            audit.append(c, ctx.org_id, "user", ctx.user_id, "mirror.demo_outcomes", {"n": body.n})
        db.write(_do)
        return mirror.recompute(db, ctx.org_id)

    @app.post("/api/mirror/reversal/{iid}")
    def reversal(iid: str, ctx: RequestContext = Depends(require_perm("intents.decide"))):
        with db.read() as c:
            r = c.execute("SELECT i.id, k.case_type FROM intent i JOIN cases k ON k.id=i.case_id WHERE i.id=? AND i.org_id=? AND i.status='executed'", (iid, ctx.org_id)).fetchone()
        if not r:
            raise HTTPException(404, "only executed intents can be reversed")
        mirror.record_reversal(db, ctx.org_id, r["case_type"], iid, ctx.user_id)
        return {"ok": True}

    # ---------------- foundry ----------------
    @app.get("/api/foundry/tools")
    def tools(ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM self_tool WHERE org_id=? ORDER BY name, version DESC", (ctx.org_id,))]
            for r in rows:
                r["deps"] = [dict(d) for d in c.execute("SELECT dep_kind, dep_ref, dep_hash FROM self_tool_dep WHERE tool_id=?", (r["id"],))]
        return rows

    @app.post("/api/foundry/run")
    def run_tool(body: ToolRunIn, ctx: RequestContext = Depends(require_perm("memory.read"))):
        try:
            return foundry.run_tool(db, ctx.org_id, body.name, body.params, body.valid_at, body.known_at)
        except KeyError:
            raise HTTPException(404, "unknown tool") from None
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/foundry/simulate-drift")
    def drift(ctx: RequestContext = Depends(require_perm("foundry.manage"))):
        from ..connect import manifest as mf
        v = mf.rename_field(db, ctx.org_id, "conn_paypal", "payment", "refunded_minor", "refunded_amount_minor")
        return {"manifest_version": v, "stale_marked": foundry.check_staleness(db, ctx.org_id)}

    # ---------------- evolution ----------------
    @app.get("/api/evolution")
    def evolution(ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            return {"switches": killswitch.all_states(db, ctx.org_id),
                    "cycles": [{**dict(r), "summary": json.loads(r["summary_json"])} for r in c.execute("SELECT * FROM self_evolution_cycle WHERE org_id=? ORDER BY started_at DESC LIMIT 10", (ctx.org_id,))],
                    "variants": [dict(r) for r in c.execute("SELECT id, arm, surface, description, replay_delta, redteam_pass, status, created_at FROM self_variant WHERE org_id=? ORDER BY created_at DESC LIMIT 20", (ctx.org_id,))],
                    "bandit": [dict(r) for r in c.execute("SELECT arm, alpha, beta FROM self_exploration_policy WHERE org_id=?", (ctx.org_id,))],
                    "swarm_threshold": sleep.get_setting(db, ctx.org_id, "swarm_threshold", 0.5), "redteam": sleep.redteam()}

    @app.post("/api/evolution/run-cycle")
    def run_cycle(ctx: RequestContext = Depends(require_perm("evolution.run"))):
        return sleep.run_cycle(db, ctx.org_id)

    @app.post("/api/evolution/variants/{vid}/promote")
    def promote(vid: str, ctx: RequestContext = Depends(require_perm("evolution.promote"))):
        try:
            return sleep.promote(db, ctx.org_id, vid, ctx.user_id)
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/evolution/variants/{vid}/rollback")
    def rollback(vid: str, ctx: RequestContext = Depends(require_perm("evolution.promote"))):
        try:
            return sleep.rollback(db, ctx.org_id, vid, ctx.user_id)
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/kill-switches/{name}")
    def kill(name: str, body: SwitchIn, ctx: RequestContext = Depends(require_perm("killswitch.set"))):
        try:
            killswitch.set_switch(db, ctx.org_id, name, body.enabled, ctx.user_id)
        except ValueError:
            raise HTTPException(404, "unknown switch") from None
        if name == "freeze_autonomy":
            mirror.recompute(db, ctx.org_id)
        return killswitch.all_states(db, ctx.org_id)

    # ---------------- channels ----------------
    @app.post("/api/channels/{provider}/link-code")
    def link_code(provider: str, ctx: RequestContext = Depends(require_perm("channels.link"))):
        return svc.create_link_code(ctx, provider)

    @app.get("/api/channels/links")
    def links(ctx: RequestContext = Depends(require_perm("channels.link"))):
        with db.read() as c:
            return [dict(r) for r in c.execute("SELECT id, provider, external_user_id, linked_at, revoked_at FROM channel_links WHERE org_id=? AND user_id=? ORDER BY linked_at DESC", (ctx.org_id, ctx.user_id))]

    @app.delete("/api/channels/links/{lid}")
    def unlink(lid: str, ctx: RequestContext = Depends(require_perm("channels.link"))):
        n = db.write(lambda c: c.execute("UPDATE channel_links SET revoked_at=? WHERE id=? AND org_id=? AND user_id=? AND revoked_at IS NULL", (utcnow(), lid, ctx.org_id, ctx.user_id)).rowcount)
        return {"revoked": bool(n)}

    @app.post("/api/channels/simulate")
    def simulate(body: SimIn, ctx: RequestContext = Depends(require_perm("channels.link"))):
        """Demo only: feeds a message into the same command service a real Telegram/Slack transport uses."""
        if s.profile != "demo":
            raise HTTPException(404)
        r = svc.handle(body.provider, body.external_user_id, body.external_user_id, body.text, private=body.private)
        return {"text": r.text, "buttons": r.buttons}

    @app.post("/api/channels/telegram/webhook")
    async def tg_webhook(request: Request):
        import os
        if not verify_webhook_secret(request.headers.get("x-telegram-bot-api-secret-token"), os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")):
            raise HTTPException(401, "bad secret")
        from ..channels.telegram import TelegramBot
        TelegramBot(svc).handle_update(await request.json())
        return {"ok": True}

    @app.post("/api/channels/slack/events")
    async def slack_events(request: Request):
        import os
        status, payload = SlackApp(svc, os.environ.get("SLACK_BOT_TOKEN", "")).handle_http(dict(request.headers), await request.body(), os.environ.get("SLACK_SIGNING_SECRET", ""))
        if status != 200:
            raise HTTPException(status, payload.get("error", "error"))
        return payload

    # ---------------- notion / models ----------------
    @app.post("/api/notion/sync")
    def notion_sync(ctx: RequestContext = Depends(require_perm("users.manage"))):
        res = sync_policies(db, ctx.org_id, NotionClient())
        return res | {"stale_tools": foundry.check_staleness(db, ctx.org_id)}

    @app.get("/api/models")
    def models(ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            return [{**dict(r), "metrics": json.loads(r["metrics_json"])} for r in c.execute("SELECT * FROM self_model WHERE org_id=? ORDER BY created_at DESC", (ctx.org_id,))]

    @app.post("/api/models/{mid}/promote")
    def model_promote(mid: str, ctx: RequestContext = Depends(require_perm("models.manage"))):
        with db.read() as c:
            m = c.execute("SELECT * FROM self_model WHERE id=? AND org_id=?", (mid, ctx.org_id)).fetchone()
        if not m:
            raise HTTPException(404)
        if m["status"] != "candidate" or m["shadow_cases"] < 50:
            raise HTTPException(409, f"needs status=candidate and >=50 shadow cases (has {m['shadow_cases']}) before promotion (C7)")

        def _do(c: sqlite3.Connection):
            c.execute("UPDATE self_model SET status='retired' WHERE org_id=? AND role=? AND status='active'", (ctx.org_id, m["role"]))
            c.execute("UPDATE self_model SET status='active', promoted_by=?, promoted_at=? WHERE id=?", (ctx.user_id, utcnow(), mid))
            audit.append(c, ctx.org_id, "user", ctx.user_id, "model.promoted", {"model": mid, "sha256": m["artifact_sha256"]})
        db.write(_do)
        return {"promoted": mid}

    @app.post("/api/models/{mid}/rollback")
    def model_rollback(mid: str, ctx: RequestContext = Depends(require_perm("models.manage"))):
        def _do(c: sqlite3.Connection):
            n = c.execute("UPDATE self_model SET status='retired' WHERE id=? AND org_id=? AND status='active'", (mid, ctx.org_id)).rowcount
            audit.append(c, ctx.org_id, "user", ctx.user_id, "model.rolled_back", {"model": mid})
            return n
        return {"rolled_back": bool(db.write(_do))}

    @app.post("/api/models/{mid}/shadow-record")
    def shadow_record(mid: str, ctx: RequestContext = Depends(require_perm("models.manage"))):
        """Called by a shadow harness each time a candidate produced a prediction next to the live model."""
        n = db.write(lambda c: c.execute("UPDATE self_model SET shadow_cases=shadow_cases+1 WHERE id=? AND org_id=? AND status='candidate'", (mid, ctx.org_id)).rowcount)
        return {"recorded": bool(n)}


_KIND = {"exclude_snapshots": "exclude_snapshot", "add_evidence": "add_evidence", "refund_minor": "set_refund_minor",
         "valid_at": "set_valid_at", "known_at": "set_known_at", "policy": "set_policy_text"}
_ = (hashlib, hmac)
