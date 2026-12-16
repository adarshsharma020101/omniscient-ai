"""Approval rules by risk class (spec 9.2). Pure functions shared by the Actor and the offline receipt verifier."""
from __future__ import annotations

APPROVER_ROLES = {"A": {"analyst", "lead", "admin"}, "B": {"analyst", "lead", "admin"}, "C": {"lead", "admin"}}
MONEY_ACTIONS = {"partial_credit", "full_refund"}


def approvals_satisfied(risk_class: str, approvals: list[dict]) -> bool:
    if any(a["decision"] == "deny" for a in approvals):
        return False
    ok = [a for a in approvals if a["decision"] == "approve" and a["role"] in APPROVER_ROLES[risk_class]]
    if risk_class in ("A", "B"):
        return len(ok) >= 1
    users_by_role: dict[str, set[str]] = {}
    for a in ok:
        users_by_role.setdefault(a["role"], set()).add(a["user_id"])
    leads, admins = users_by_role.get("lead", set()), users_by_role.get("admin", set())
    return any(l_ != a_ for l_ in leads for a_ in admins)  # two distinct humans: one lead and one admin


def can_approve(role: str, risk_class: str) -> bool:
    return role in APPROVER_ROLES[risk_class]
