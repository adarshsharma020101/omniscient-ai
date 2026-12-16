"""T0: deterministic hard-veto rules. Pure function: also re-run offline by `omni receipt verify`."""
from __future__ import annotations


def run_t0(i: dict) -> dict:
    remaining = i["capture_amount_minor"] - i["already_refunded_minor"]
    deadline = i.get("deadline_at")
    checks = {
        "amount_positive": i["refund_minor"] > 0,
        "within_remaining_balance": i["refund_minor"] <= remaining,
        "currency_match": i["capture_currency"] == i["refund_currency"],
        "entity_link_confidence_ok": i["link_confidence"] >= 0.90,
        "deadline_not_expired": deadline is None or deadline > i["known_at"],
        "not_resting_solely_on_tier3": any(t <= 2 for t in i["evidence_tiers"]),
        "policy_cap_ok": bool(i.get("policy_cap_ok", True)),
    }
    return {"remaining_minor": remaining, "checks": checks, "verdict": "approve" if all(checks.values()) else "reject"}
