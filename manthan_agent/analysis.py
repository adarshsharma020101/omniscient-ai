"""Case analysis: CaseFrame -> context pack -> System One -> route (loop | swarm) -> brief with cited claims,
T0 preview, Dispute Twin payoffs and doubts. Pure function of (database state, valid_at, known_at, overrides).
Deterministic: the same inputs always give the same `analysis_hash`, which is what makes T3 re-execution possible."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from manthan_api.db.core import Database
from manthan_api.judge.t0 import run_t0
from manthan_api.memory import memory_sql as msql
from manthan_api.memory import search
from manthan_api.util import canonical, sha256_hex

from .system_one import MAX_AGENTS, Features, SystemOne

POLICY_PACK = {"id": "pack_default_v1", "class_b_cap_minor": 100000, "link_confidence_min": 0.90,
               "swarm_threshold": 0.50, "churn_cost_minor": 10000, "chargeback_fee_minor": 2000}
REQUIRED_SLOTS = {"service_not_rendered": ["capture", "dispute", "policy", "delivery_proof"]}
_FRACTION = re.compile(r"(\d+)\s+of\s+the\s+(\d+)")
MONEY_ACTIONS = {"partial_credit", "full_refund"}


@dataclass
class Overrides:
    exclude_snapshots: set[str] = field(default_factory=set)
    add_evidence: list[dict] = field(default_factory=list)  # {text, trust_tier, speaker_role}
    refund_minor: int | None = None
    valid_at: str | None = None
    known_at: str | None = None
    policy: dict | None = None  # {body, version_hash, auto_approve_cap_minor}

    def is_empty(self) -> bool:
        return not (self.exclude_snapshots or self.add_evidence or self.refund_minor is not None or self.valid_at
                    or self.known_at or self.policy)


def _lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _run(db: Database, org_id: str, sql: str, valid_at: str, known_at: str, queries: list) -> list[dict]:
    r = msql.memory_sql(db, org_id, sql, valid_at, known_at)
    rows = [dict(zip(r["columns"], row, strict=False)) for row in r["rows"]]
    queries.append({"sql": sql, "valid_at": valid_at, "known_at": known_at, "result_hash": sha256_hex(canonical(r["rows"]))})
    return rows


def _evidence(db: Database, org_id: str, anchor: str, valid_at: str, known_at: str, ov: Overrides) -> list[dict]:
    with db.read() as c:
        rows = c.execute("SELECT id, snapshot_sha, text, trust_tier, speaker_role FROM world_text_chunk WHERE org_id=? AND entity_id=? "
                         "AND instruction_like=0 AND tx_from<=? AND valid_from<=? ORDER BY tx_from, id",
                         (org_id, anchor, known_at, valid_at)).fetchall()
    items = [dict(r) | {"synthetic": False} for r in rows if r["snapshot_sha"] not in ov.exclude_snapshots]
    for e in ov.add_evidence:
        sha = "synthetic:" + sha256_hex(canonical(e))[:16]
        items.append({"id": sha, "snapshot_sha": sha, "text": e["text"], "trust_tier": int(e.get("trust_tier", 2)),
                      "speaker_role": e.get("speaker_role", "teammate"), "synthetic": True})
    for it in items:
        m = _FRACTION.search(it["text"])
        it["delivered"], it["total"] = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    return items


def _money(minor: int, cur: str) -> str:
    return f"{minor / 100:,.2f} {cur}"


def analyze(db: Database, org_id: str, case_id: str, *, valid_at: str | None = None, known_at: str | None = None,
            overrides: Overrides | None = None, system_one: SystemOne | None = None, profile: str = "demo",
            swarm_threshold: float | None = None) -> dict:
    ov = overrides or Overrides()
    if swarm_threshold is None:  # a promoted R3 variant lives in self_setting; otherwise the immutable pack default
        with db.read() as c:
            r = c.execute("SELECT value_json FROM self_setting WHERE org_id=? AND key='swarm_threshold'", (org_id,)).fetchone()
        swarm_threshold = float(r["value_json"]) if r else POLICY_PACK["swarm_threshold"]
    with db.read() as c:
        case = c.execute("SELECT * FROM cases WHERE id=? AND org_id=?", (case_id, org_id)).fetchone()
        if not case:
            raise KeyError(case_id)
        case = dict(case)
    valid_at = ov.valid_at or valid_at or case["valid_at"]
    known_at = ov.known_at or known_at or case["known_at"]
    anchor = case["anchor_entity"]
    queries: list[dict] = []

    pay = _run(db, org_id, f"SELECT entity_id, source_key, amount_minor, currency, status, refunded_minor, party_id, snapshot_sha "
                           f"FROM world_v_payment WHERE entity_id = {_lit(anchor)}", valid_at, known_at, queries)
    dsp = _run(db, org_id, f"SELECT entity_id, reason, status, deadline_at, amount_minor, currency, snapshot_sha "
                           f"FROM world_v_dispute WHERE payment_id = {_lit(anchor)}", valid_at, known_at, queries)
    pol = _run(db, org_id, "SELECT entity_id, version_hash, auto_approve_cap_minor, body, snapshot_sha FROM world_v_policy "
                           "WHERE entity_id = 'pol_refund'", valid_at, known_at, queries)
    pay, dsp, pol = (pay[0] if pay else None), (dsp[0] if dsp else None), (pol[0] if pol else None)
    if pay and pay["snapshot_sha"] in ov.exclude_snapshots:
        pay = None
    if pol and pol["snapshot_sha"] in ov.exclude_snapshots:
        pol = None
    if ov.policy:
        pol = {"entity_id": "pol_refund", "snapshot_sha": "synthetic:policy", **ov.policy}
    ev = _evidence(db, org_id, anchor, valid_at, known_at, ov)
    party = pay["party_id"] if pay else None
    with db.read() as c:
        quarantined = c.execute(
            "SELECT count(DISTINCT q.snapshot_sha) FROM world_quarantine q JOIN world_snapshot s ON s.org_id=q.org_id AND s.sha256=q.snapshot_sha "
            "WHERE q.org_id=? AND q.created_at<=? AND (s.payload_json LIKE ? OR EXISTS (SELECT 1 FROM world_text_chunk t WHERE t.org_id=q.org_id "
            "AND t.snapshot_sha=q.snapshot_sha AND t.entity_id=?))", (org_id, known_at, f"%{party}%" if party else "%@@none@@%", anchor)).fetchone()[0]
        link = c.execute("SELECT min(confidence) FROM world_edge WHERE org_id=? AND (src_entity=? OR dst_entity=?)", (org_id, anchor, anchor)).fetchone()[0]
        episodes = search.recall_cases(c, org_id, case["case_type"].replace("_", " ") + " " + case["title"], 3, case["case_type"])
        gaps = [r["description"] for r in c.execute("SELECT description FROM self_gap WHERE org_id=? ORDER BY severity DESC", (org_id,))]
    link = 1.0 if link is None else link

    # ---- evidence interpretation ----
    support = [e for e in ev if e["trust_tier"] <= 2 and e["total"]]
    conflict = len({(e["total"]) for e in support}) > 1 or any(e["delivered"] > e["total"] for e in support)
    amount = dsp["amount_minor"] if dsp else (pay["amount_minor"] if pay else case["amount_minor"])
    cur = (pay or dsp or {"currency": case["currency"]})["currency"]
    best = support[0] if support else None
    undelivered = (best["total"] - best["delivered"]) if best else None
    policy_is_prorata = bool(pol) and (pol["version_hash"] != "v1")

    # ---- recommendation (rule based; arithmetic is explicit so T3 can recompute it) ----
    arithmetic = None
    if not pay or not pol:
        action, rec_amount, basis = "request_evidence", 0, "Payment or policy is not known at this (valid, known) point."
    elif not best:
        action, rec_amount, basis = "request_evidence", 0, "No tier 0-2 evidence of delivery or non-delivery; customer text alone cannot support a payout."
    elif undelivered == 0:
        action, rec_amount, basis = "contest_dispute", 0, "Evidence shows every deliverable was delivered."
    elif policy_is_prorata:
        rec_amount = (amount * undelivered * 2 + best["total"]) // (2 * best["total"])  # round half up, integer math
        action, basis = "partial_credit", f"Policy {pol['version_hash']} pays pro-rata for undelivered items: {undelivered} of {best['total']}."
        arithmetic = {"formula": "round_half_up(amount * undelivered / total)", "amount": amount, "undelivered": undelivered,
                      "total": best["total"], "result": rec_amount}
    else:
        action, rec_amount, basis = "full_refund", amount, f"Policy {pol['version_hash']} grants a full refund when service was not rendered."
    if ov.refund_minor is not None and action in MONEY_ACTIONS | {"request_evidence"}:
        action = "partial_credit" if ov.refund_minor < amount else "full_refund"
        rec_amount, arithmetic = ov.refund_minor, None
        basis += f" (amount overridden to {ov.refund_minor} in this branch)"
    risk_class = "A" if rec_amount == 0 else ("B" if rec_amount <= POLICY_PACK["class_b_cap_minor"] else "C")

    # ---- claims, each with citations (C4) ----
    claims: list[dict] = []
    if pay:
        claims.append({"id": "k1", "text": f"Capture {pay['source_key']} for {_money(pay['amount_minor'], cur)} is {pay['status']}; "
                                           f"{_money(pay['refunded_minor'], cur)} already refunded.", "citations": [pay["snapshot_sha"]]})
    if dsp:
        claims.append({"id": "k2", "text": f"Dispute {dsp['entity_id']} ({dsp['reason']}) is {dsp['status']} for {_money(dsp['amount_minor'], cur)}, "
                                           f"respond by {dsp['deadline_at'][:10]}.", "citations": [dsp["snapshot_sha"]]})
    if pol:
        claims.append({"id": "k3", "text": f"Refund policy {pol['version_hash']} is in force: \"{pol['body'][:140]}\"",
                       "citations": [pol["snapshot_sha"]]})
    for i, e in enumerate(support):
        claims.append({"id": f"k{4 + i}", "text": f"Tier {e['trust_tier']} evidence ({e['speaker_role']}): {e['delivered']} of {e['total']} deliverables delivered.",
                       "citations": [e["snapshot_sha"]]})
    if action in MONEY_ACTIONS and pay and best:
        cites = [pay["snapshot_sha"], best["snapshot_sha"]] + ([pol["snapshot_sha"]] if pol else [])
        claims.append({"id": "k_rec", "text": f"Recommended {action.replace('_', ' ')}: {_money(rec_amount, cur)}. {basis}",
                       "citations": cites, "arithmetic": arithmetic})

    # ---- doubts / what I do not know ----
    doubts: list[dict] = []
    slots_missing = []
    if not best:
        slots_missing.append("delivery_proof")
        doubts.append({"text": "No tier 0-2 delivery evidence is known yet, so no payout can be supported.", "blocking": True})
    if conflict:
        doubts.append({"text": "Delivery evidence items contradict each other.", "blocking": True})
    if pay and dsp and dsp["deadline_at"] <= known_at:
        doubts.append({"text": "The dispute response deadline has already passed at this point in time.", "blocking": True})
    if quarantined:
        doubts.append({"text": f"{quarantined} message(s) tied to this customer were quarantined as instruction-like and excluded.", "blocking": False})
    if support and all(e["trust_tier"] == 2 for e in support):
        doubts.append({"text": "Delivery evidence is teammate text (tier 2), not a system-of-record field.", "blocking": False})
    if link < 1.0:
        doubts.append({"text": f"Entity link confidence is {link:.2f}.", "blocking": link < POLICY_PACK["link_confidence_min"]})
    if pol and pol.get("snapshot_sha") != "synthetic:policy":
        with db.read() as c:
            tx = c.execute("SELECT tx_from, valid_from FROM world_policy WHERE org_id=? AND snapshot_sha=? LIMIT 1", (org_id, pol["snapshot_sha"])).fetchone()
        if tx and tx["tx_from"] > tx["valid_from"]:
            doubts.append({"text": f"Policy {pol['version_hash']} took effect {tx['valid_from'][:10]} but was only learned {tx['tx_from'][:10]}.", "blocking": False})
    if not ev:
        doubts.append({"text": "No teammate or customer text is known for this case.", "blocking": False})
    doubts += [{"text": g, "blocking": False} for g in gaps]
    blocking = [d for d in doubts if d["blocking"] and action in MONEY_ACTIONS]

    # ---- System One ----
    s1 = system_one or SystemOne()
    feats = Features(case["case_type"], quarantined, len(support), conflict, bool(best and undelivered and undelivered > 0),
                     len(episodes), len(blocking), action in MONEY_ACTIONS, bool(pol))
    s1r = s1.decide(feats)
    ans = s1r.answers

    # ---- route: loop or bounded swarm ----
    band = 0.3 if amount >= 500000 else 0.15 if amount >= 100000 else 0.0
    complexity = round((0.3 if not best else 0.0) + (ans["novelty"] / 10) * 0.3 + band + (0.3 if conflict else 0.0)
                       + (0.2 if quarantined else 0.0), 3)
    route = "swarm" if complexity >= swarm_threshold else "loop"
    swarm = None
    if route == "swarm":
        n_agents = min(MAX_AGENTS.get(profile, 2), 4)
        support_lane = [{"agent": "support", "argument": c["text"], "citations": c["citations"]} for c in claims]
        challenge_lane = []
        for d in doubts[:6]:
            challenge_lane.append({"agent": "challenge", "objection": d["text"], "blocking": d["blocking"]})
        if rec_amount > POLICY_PACK["class_b_cap_minor"]:
            challenge_lane.append({"agent": "challenge", "objection": "Amount exceeds the Class B cap; two distinct human approvals are required.", "blocking": False})
        swarm = {"agents": n_agents, "depth": 2, "complexity": complexity, "support": support_lane, "challenge": challenge_lane,
                 "unresolved_blocking": [o for o in challenge_lane if o["blocking"]], "sequential": n_agents <= 2}

    # ---- T0 preview + Dispute Twin ----
    t0_inputs = {"capture_amount_minor": pay["amount_minor"] if pay else 0, "already_refunded_minor": pay["refunded_minor"] if pay else 0,
                 "refund_minor": rec_amount, "capture_currency": pay["currency"] if pay else cur, "refund_currency": cur,
                 "link_confidence": link, "deadline_at": dsp["deadline_at"] if dsp else None, "known_at": known_at,
                 "evidence_tiers": [e["trust_tier"] for e in support], "policy_cap_ok": True}
    t0 = run_t0(t0_inputs) if rec_amount > 0 else {"verdict": "approve", "checks": {"no_money_moves": True}, "remaining_minor": None}
    p_win = ans["expected_win"] / 10
    fee, churn = POLICY_PACK["chargeback_fee_minor"], POLICY_PACK["churn_cost_minor"]
    credit = rec_amount if action == "partial_credit" else (round(amount * undelivered / best["total"]) if best and undelivered else 0)
    options = [
        {"option": "accept_full_refund", "eligible": True, "ev_minor": -amount, "note": "Refund everything disputed."},
        {"option": "partial_credit", "eligible": bool(best and undelivered), "ev_minor": -credit - churn // 5, "note": "Pro-rata credit for documented non-delivery."},
        {"option": "contest_dispute", "eligible": bool(best), "ev_minor": round(p_win * amount - (1 - p_win) * (amount + fee) - churn),
         "note": "EV = p_win*amount - (1-p_win)*(amount+fee) - churn."},
    ]
    best_opt = max((o for o in options if o["eligible"]), key=lambda o: o["ev_minor"])["option"]
    missing_sets = [{"option": "partial_credit", "needs": ["delivery_proof (tier 0-2 text stating delivered/total)"]},
                    {"option": "contest_dispute", "needs": ["delivery_proof (tier 0-2)"]}] if not best else []

    core = {"case": {k: case[k] for k in ("id", "title", "case_type", "anchor_entity", "amount_minor", "currency")},
            "valid_at": valid_at, "known_at": known_at, "policy_pack": POLICY_PACK["id"], "claims": claims,
            "recommendation": {"action": action, "amount_minor": rec_amount, "currency": cur, "risk_class": risk_class, "basis": basis},
            "queries": queries, "evidence_shas": [e["snapshot_sha"] for e in ev if not e["synthetic"]]}
    return {
        **core, "analysis_hash": sha256_hex(canonical(core)),
        "frame": {"case_type": case["case_type"], "anchor_entity": anchor, "valid_at": valid_at, "known_at": known_at,
                  "policy_pack_id": POLICY_PACK["id"], "required_slots": REQUIRED_SLOTS.get(case["case_type"], []),
                  "missing_slots": slots_missing, "token_budget": 4096, "tool_budget": 6 if profile == "lite" else 12},
        "facts": {"payment": pay, "dispute": dsp, "policy": pol, "link_confidence": link},
        "evidence": [{k: e[k] for k in ("snapshot_sha", "text", "trust_tier", "speaker_role", "synthetic")} for e in ev],
        "quarantined_count": quarantined, "episodes": episodes,
        "system_one": {"backend": s1r.backend, "answers": ans, "warnings": s1r.warnings},
        "route": route, "complexity": complexity, "swarm": swarm, "t0": t0, "t0_inputs": t0_inputs, "arithmetic": arithmetic,
        "pay_ref": pay["source_key"] if pay else None,
        "doubts": doubts, "blocking_doubts": blocking, "what_i_do_not_know": [d["text"] for d in doubts],
        "twin": {"p_win": p_win, "options": options, "best_option": best_opt, "missing_evidence_sets": missing_sets,
                 "formula": "EV = p_win*amount - (1-p_win)*(amount+fee) - churn_cost", "fee_minor": fee, "churn_minor": churn},
        "eligibility": {o["option"]: o["eligible"] for o in options}, "counterfactual": not ov.is_empty(),
    }
