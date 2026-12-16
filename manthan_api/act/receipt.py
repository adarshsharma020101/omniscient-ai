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


def verify_receipt(receipt: dict) -> dict:
    """Pure function of the JSON: no database, no network."""
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    try:
        body = {k: v for k, v in receipt.items() if k != "receipt_hash"}
        add("receipt_hash", sha256_hex(canonical(body)) == receipt.get("receipt_hash"), "canonical body hash")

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
