"""Seed data for M4-M8: a second case (no delivery proof yet, used by the Counterfactual Lab), accepted historical
episodes (so the Tool Foundry has something real to mine), connection manifests, kill-switch rows."""
from __future__ import annotations

import sqlite3

from ..connect import manifest as mf
from ..connect.ingest import ingest_record
from ..db import audit
from ..db.core import Database
from ..util import canonical, utcnow
from .seed_users import DEMO_ORG_ID
from .seed_world import day

BOREALIS = "case_borealis_002"


def seed_extras(db: Database, org_id: str = DEMO_ORG_ID) -> dict:
    def _do(c: sqlite3.Connection) -> dict:
        if c.execute("SELECT 1 FROM cases WHERE id=?", (BOREALIS,)).fetchone():
            return {"seeded": False}
        mf.seed_manifests(c, org_id)
        for name in ("freeze_evolution", "freeze_autonomy", "disable_connection"):
            c.execute("INSERT OR IGNORE INTO kill_switch(org_id, name, enabled) VALUES (?,?,0)", (org_id, name))
        ingest_record(c, org_id, connection_id="conn_paypal", entity="payment", source_key="CAP-BOREALIS-3000", entity_id="pay_borealis_3000",
                      valid_from=day(2), tx_from=day(2), trust_tier=0,
                      payload={"id": "CAP-BOREALIS-3000", "amount_minor": 300000, "currency": "USD", "status": "COMPLETED",
                               "refunded_minor": 0, "party_id": "party_borealis"})
        ingest_record(c, org_id, connection_id="conn_paypal", entity="dispute", source_key="DSP-2002", entity_id="dsp_2002",
                      valid_from=day(6), tx_from=day(6), trust_tier=0,
                      payload={"id": "DSP-2002", "payment_id": "pay_borealis_3000", "reason": "service_not_rendered", "status": "OPEN",
                               "deadline_at": day(24), "amount_minor": 300000, "currency": "USD"})
        ingest_record(c, org_id, connection_id="conn_paypal", entity="text", source_key="ticket:T-6001", entity_id="pay_borealis_3000",
                      valid_from=day(9), tx_from=day(9), trust_tier=3, speaker_role="customer",
                      payload={"ticket": "T-6001", "party_id": "party_borealis"},
                      text="I paid for the full project and never received the final deliverables. Please refund me.")
        for src, dst, kind in [("pay_borealis_3000", "dsp_2002", "disputed_by"), ("dsp_2002", "pol_refund", "governed_by")]:
            c.execute("INSERT OR IGNORE INTO world_edge(id, org_id, src_entity, dst_entity, kind, created_at) VALUES (?,?,?,?,?,?)",
                      (f"edge_{src}_{dst}", org_id, src, dst, kind, utcnow()))
        c.execute("INSERT INTO cases(id, org_id, title, case_type, status, anchor_entity, amount_minor, currency, valid_at, known_at, deadline_at, created_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (BOREALIS, org_id, "Borealis Labs dispute ($3,000)", "service_not_rendered", "open",
                                                       "pay_borealis_3000", 300000, "USD", day(10), day(10), day(24), day(6)))
        for i, party in enumerate(["party_acme", "party_globex", "party_initech"]):
            hid = f"case_hist_{i}"
            c.execute("INSERT INTO cases(id, org_id, title, case_type, status, anchor_entity, amount_minor, currency, valid_at, known_at, created_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (hid, org_id, f"Historical case {i}", "service_not_rendered", "resolved", f"pay_hist_{i}",
                                                         100000, "USD", day(-30), day(-30), day(-40)))
            q = f"SELECT entity_id, amount_minor, currency, status FROM world_v_payment WHERE party_id = '{party}' AND refunded_minor = 0"
            c.execute("INSERT INTO case_event(id, org_id, case_id, kind, payload_json, at) VALUES (?,?,?,?,?,?)",
                      (f"ce_hist_{i}", org_id, hid, "accepted_episode", canonical({"queries": [q], "tool_hint": "prior_undisputed_captures"}), day(-30)))
        audit.append(c, org_id, "system", "seed", "seed.extras", {"cases": [BOREALIS]})
        return {"seeded": True}
    return db.write(_do)
