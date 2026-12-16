"""Proof-carrying decision receipts: build (online, from the DB) and verify (offline, from the JSON alone)."""
from __future__ import annotations

import json
import sqlite3

from ..db import audit
from ..db.audit import GENESIS
from ..util import canonical, new_id, sha256_hex, utcnow

RECEIPT_VERSION = 1


def t0_check(capture_amount_minor: int, already_refunded_minor: int, refund_minor: int, capture_currency: str,
             refund_currency: str, min_link_confidence: float = 1.0) -> dict:
    """Deterministic T0 money checks (subset implemented in M3; full jury arrives in M6)."""
    remaining = capture_amount_minor - already_refunded_minor
    checks = {
        "amount_positive": refund_minor > 0,
        "within_remaining_balance": refund_minor <= remaining,
        "currency_match": capture_currency == refund_currency,
        "entity_link_confidence_ok": min_link_confidence >= 0.90,
    }
    return {"remaining_minor": remaining, "checks": checks, "verdict": "approve" if all(checks.values()) else "reject"}


def _verdict_hash(v: dict) -> str:
    return sha256_hex(canonical({k: v[k] for k in v if k != "hash"}))


def build_receipt(conn: sqlite3.Connection, org_id: str, case_id: str, *, snapshot_shas: list[str], policy_sha: str,
                  capture_sha: str, refund_minor: int, refund_currency: str, audit_seq_from: int, audit_seq_to: int,
                  min_link_confidence: float = 1.0) -> dict:
    case = dict(conn.execute("SELECT * FROM cases WHERE id=? AND org_id=?", (case_id, org_id)).fetchone())
    snaps = []
    for sha in snapshot_shas:
        r = conn.execute("SELECT * FROM world_snapshot WHERE org_id=? AND sha256=?", (org_id, sha)).fetchone()
        snaps.append({"sha256": sha, "entity": r["entity"], "source_key": r["source_key"], "trust_tier": r["trust_tier"],
                      "retrieved_at": r["retrieved_at"], "payload_json": r["payload_json"]})
    cap = json.loads(next(s["payload_json"] for s in snaps if s["sha256"] == capture_sha))
    t0 = t0_check(cap["amount_minor"], cap.get("refunded_minor", 0), refund_minor, cap["currency"], refund_currency,
                  min_link_confidence)
    t0_verdict = {"tier": "T0", "inputs": {"capture_sha": capture_sha, "refund_minor": refund_minor,
                                           "refund_currency": refund_currency, "min_link_confidence": min_link_confidence},
                  **t0}
    t0_verdict["hash"] = _verdict_hash(t0_verdict)

    evs = [dict(r) for r in conn.execute(
        "SELECT seq, id, prev_hash, hash, actor_type, actor_id, kind, payload_json, at FROM audit_event "
        "WHERE org_id=? AND seq BETWEEN ? AND ? ORDER BY seq", (org_id, audit_seq_from, audit_seq_to))]
    anchor = evs[0]["prev_hash"] if evs else GENESIS
    body = {
        "receipt_version": RECEIPT_VERSION,
        "receipt_id": new_id("rcp_"),
        "org_id": org_id,
        "created_at": utcnow(),
        "case": {k: case[k] for k in ("id", "title", "case_type", "anchor_entity", "amount_minor", "currency",
                                       "valid_at", "known_at")},
        "policy": {"snapshot_sha": policy_sha},
        "snapshots": snaps,
        "verdicts": {"T0": t0_verdict},
        "pending_tiers": ["T1", "T2", "T3"],  # delivered in milestone M6
        "approvals": [],
        "payment_reference": None,  # no money moved: Actor/PayPal arrive in M6
        "audit_chain": {"anchor_prev_hash": anchor, "events": evs},
    }
    body["receipt_hash"] = sha256_hex(canonical({k: v for k, v in body.items() if k != "receipt_hash"}))
    return body


def store_receipt(conn: sqlite3.Connection, blobs, receipt: dict) -> str:
    blob_sha = blobs.put(canonical(receipt).encode())
    conn.execute("INSERT INTO decision_receipt(id, org_id, case_id, receipt_hash, blob_sha, created_at) VALUES (?,?,?,?,?,?)",
                 (receipt["receipt_id"], receipt["org_id"], receipt["case"]["id"], receipt["receipt_hash"], blob_sha,
                  receipt["created_at"]))
    return receipt["receipt_id"]


def build_receipt_v2(conn: sqlite3.Connection, org_id: str, intent_id: str) -> dict:
    """Full proof-carrying receipt for an intent: all jury tiers, approvals, payment reference, audit slice."""
    it = dict(conn.execute("SELECT * FROM intent WHERE id=? AND org_id=?", (intent_id, org_id)).fetchone())
    a = json.loads(it["analysis_json"])
    case = dict(conn.execute("SELECT * FROM cases WHERE id=? AND org_id=?", (it["case_id"], org_id)).fetchone())
    shas = sorted({s for c in a["claims"] for s in c["citations"] if not s.startswith("synthetic:")} | set(a["evidence_shas"]))
    snaps = []
    for sha in shas:
        r = conn.execute("SELECT * FROM world_snapshot WHERE org_id=? AND sha256=?", (org_id, sha)).fetchone()
        if r:
            snaps.append({"sha256": sha, "entity": r["entity"], "source_key": r["source_key"], "trust_tier": r["trust_tier"],
                          "retrieved_at": r["retrieved_at"], "payload_json": r["payload_json"]})
    verdicts = {}
    for r in conn.execute("SELECT tier, payload_json FROM verdict WHERE org_id=? AND intent_id=? ORDER BY created_at", (org_id, intent_id)):
        verdicts[r["tier"]] = json.loads(r["payload_json"])
    approvals = [dict(r) for r in conn.execute(
        "SELECT user_id, role, decision, created_at FROM approval WHERE org_id=? AND intent_id=? ORDER BY created_at", (org_id, intent_id))]
    ex = conn.execute("SELECT * FROM actor_execution WHERE org_id=? AND intent_id=?", (org_id, intent_id)).fetchone()
    first = conn.execute("SELECT payload_json FROM case_event WHERE org_id=? AND case_id=? AND kind='intent_proposed' "
                         "AND payload_json LIKE ? ORDER BY at LIMIT 1", (org_id, it["case_id"], f'%"{intent_id}"%')).fetchone()
    seq_from = json.loads(first["payload_json"])["audit_seq"] if first else 1
    evs = [dict(r) for r in conn.execute(
        "SELECT seq, id, prev_hash, hash, actor_type, actor_id, kind, payload_json, at FROM audit_event WHERE org_id=? AND seq>=? ORDER BY seq",
        (org_id, seq_from))]
    body = {
        "receipt_version": 2, "receipt_id": new_id("rcp_"), "org_id": org_id, "created_at": utcnow(),
        "case": {k: case[k] for k in ("id", "title", "case_type", "anchor_entity", "amount_minor", "currency")},
        "valid_at": a["valid_at"], "known_at": a["known_at"], "policy_pack": a["policy_pack"],
        "intent": {"id": intent_id, "action": it["action"], "amount_minor": it["amount_minor"], "currency": it["currency"],
                   "risk_class": it["risk_class"], "idempotency_key": it["idempotency_key"]},
        "claims": a["claims"], "snapshots": snaps, "verdicts": verdicts, "approvals": approvals,
        "payment_reference": ({"mode": ex["mode"], "ref": ex["payment_ref"], "status": ex["status"], "request_id": it["idempotency_key"]}
                              if ex else None),
        "audit_chain": {"anchor_prev_hash": evs[0]["prev_hash"] if evs else GENESIS, "events": evs},
    }
    body["receipt_hash"] = sha256_hex(canonical({k: v for k, v in body.items() if k != "receipt_hash"}))
    return body


def _verify_v2(r: dict, add) -> None:
    from ..judge.t0 import run_t0
    from .rules import MONEY_ACTIONS, approvals_satisfied
    snaps = {}
    for s in r["snapshots"]:
        snaps[s["sha256"]] = s
        add(f"snapshot:{s['sha256'][:12]}", sha256_hex(s["payload_json"]) == s["sha256"], f"{s['entity']} / {s['source_key']}")
    unresolved = [c["id"] for c in r["claims"] for x in c["citations"] if x not in snaps]
    add("citations_resolve (C4)", not unresolved and all(c["citations"] for c in r["claims"]), f"unresolved: {unresolved}" if unresolved else "every claim cites a resolvable snapshot")
    v = r["verdicts"]
    add("all_tiers_present", all(t in v for t in ("T0", "T1", "T2", "T3", "FINAL")))
    for t, x in v.items():
        add(f"verdict_hash:{t}", sha256_hex(canonical({k: y for k, y in x.items() if k != "hash"})) == x["hash"])
    fin = v["FINAL"]
    add("final_binds_tiers", fin["tier_hashes"] == {t: v[t]["hash"] for t in ("T0", "T1", "T2", "T3")})
    failing = [t for t in ("T0", "T1", "T2", "T3") if v[t]["verdict"] != "approve"]
    add("final_consistent", (fin["verdict"] == "reject") == bool(fin["reasons"]) and set(failing) <= set(fin["reasons"]))
    t0 = v["T0"]
    if t0["inputs"] is not None:
        re = run_t0(t0["inputs"])
        add("t0_recompute", re["verdict"] == t0["verdict"] and re["checks"] == t0["checks"] and re["remaining_minor"] == t0["remaining_minor"], f"recomputed = {re['verdict']}")
    ar_ok = True
    for c in r["claims"]:
        ar = c.get("arithmetic")
        if ar:
            exp = (ar["amount"] * ar["undelivered"] * 2 + ar["total"]) // (2 * ar["total"])
            ar_ok &= exp == ar["result"] == r["intent"]["amount_minor"]
    add("arithmetic_recompute (T3)", ar_ok)
    pay = r["payment_reference"]
    if pay:
        money = r["intent"]["action"] in MONEY_ACTIONS
        add("payment_requires_final_approve", fin["verdict"] == "approve")
        add("payment_requires_human_approvals", approvals_satisfied(r["intent"]["risk_class"], r["approvals"]) or not money,
            f"class {r['intent']['risk_class']}")
        add("idempotency_key_matches", pay["request_id"] == r["intent"]["idempotency_key"])


def verify_receipt(receipt: dict) -> dict:
    """Pure function of the JSON: no database, no network."""
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    try:
        body = {k: v for k, v in receipt.items() if k != "receipt_hash"}
        add("receipt_hash", sha256_hex(canonical(body)) == receipt.get("receipt_hash"), "canonical body hash")
        if receipt.get("receipt_version") == 2:
            _verify_v2(receipt, add)
            prev = receipt["audit_chain"]["anchor_prev_hash"]
            ok, detail = True, f"{len(receipt['audit_chain']['events'])} events"
            for e in receipt["audit_chain"]["events"]:
                h = audit.event_hash(prev, receipt["org_id"], e["actor_type"], e["actor_id"], e["kind"], json.loads(e["payload_json"]), e["at"])
                if e["prev_hash"] != prev or h != e["hash"]:
                    ok, detail = False, f"event seq {e['seq']} does not chain"
                    break
                prev = e["hash"]
            add("audit_chain", ok, detail)
            return {"valid": all(c["ok"] for c in checks), "checks": checks}

        snaps = {}
        for s in receipt["snapshots"]:
            ok = sha256_hex(s["payload_json"]) == s["sha256"]
            snaps[s["sha256"]] = s
            add(f"snapshot:{s['sha256'][:12]}", ok, f"{s['entity']} / {s['source_key']}")
        add("policy_snapshot_present", receipt["policy"]["snapshot_sha"] in snaps)

        t0 = receipt["verdicts"]["T0"]
        add("t0_verdict_hash", _verdict_hash(t0) == t0["hash"])
        inp = t0["inputs"]
        cap_snap = snaps.get(inp["capture_sha"])
        if cap_snap is None:
            add("t0_recompute", False, "capture snapshot missing")
        else:
            cap = json.loads(cap_snap["payload_json"])
            re = t0_check(cap["amount_minor"], cap.get("refunded_minor", 0), inp["refund_minor"], cap["currency"],
                          inp["refund_currency"], inp.get("min_link_confidence", 1.0))
            add("t0_recompute", re["verdict"] == t0["verdict"] and re["checks"] == t0["checks"]
                and re["remaining_minor"] == t0["remaining_minor"], f"recomputed verdict = {re['verdict']}")

        prev = receipt["audit_chain"]["anchor_prev_hash"]
        chain_ok, detail = True, f"{len(receipt['audit_chain']['events'])} events"
        for e in receipt["audit_chain"]["events"]:
            h = audit.event_hash(prev, receipt["org_id"], e["actor_type"], e["actor_id"], e["kind"],
                                 json.loads(e["payload_json"]), e["at"])
            if e["prev_hash"] != prev or h != e["hash"]:
                chain_ok, detail = False, f"event seq {e['seq']} does not chain"
                break
            prev = e["hash"]
        add("audit_chain", chain_ok, detail)
    except (KeyError, TypeError, ValueError, StopIteration) as e:
        add("structure", False, f"malformed receipt: {type(e).__name__}: {e}")
    return {"valid": all(c["ok"] for c in checks), "checks": checks}
