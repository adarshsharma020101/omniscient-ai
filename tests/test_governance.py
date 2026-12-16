import json
import sqlite3

import httpx
import pytest

from manthan_api.act import actor
from manthan_api.act.receipt import verify_receipt
from manthan_api.act.rules import approvals_satisfied
from manthan_api.connect.native.paypal import PayPalClient, PayPalError, minor_to_decimal
from manthan_api.judge.t0 import run_t0
from manthan_api.kernel import killswitch
from manthan_api.mirror import calibration as cal
from manthan_api.mirror import mirror
from manthan_api.workers import actor as worker
from tests.conftest import login

ORG = "org_demo_001"
ANALYST = ("analyst@omniscient.local", "Analyst@Omni2026!")
VIEWER = ("viewer@omniscient.local", "Viewer@Omni2026!")
LEAD = ("lead@omniscient.local", "Lead@Omni2026!")
ADMIN = ("admin@omniscient.local", "Admin@Omni2026!")
AP, BO = "case_aperture_001", "case_borealis_002"


def h(t):
    return {"X-CSRF-Token": t["csrf_token"]}


def test_full_flow_propose_approve_execute_receipt(seeded):
    client, db, _ = seeded
    t = login(client, *ANALYST)
    p = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()
    assert p["final"]["verdict"] == "approve" and p["status"] == "pending_approval"
    assert {k: v["verdict"] for k, v in p["tiers"].items()} == dict.fromkeys(("T0", "T1", "T2", "T3"), "approve")
    iid = p["intent_id"]
    assert worker.run_once(db, paypal=PayPalClient(None, None)) is None  # nothing queued before approval (C1)
    assert client.post(f"/api/intents/{iid}/approve", headers=h(t)).json()["status"] == "approved"
    res = worker.run_once(db, paypal=PayPalClient(None, None))
    assert res["status"] == "COMPLETED" and res["mode"] == "fixture" and res["payment_ref"].startswith("FIXTURE-REFUND-")
    assert worker.run_once(db, paypal=PayPalClient(None, None)) is None
    detail = client.get(f"/api/intents/{iid}").json()
    assert detail["status"] == "executed" and detail["execution"]["mode"] == "fixture"
    receipt = json.loads(db.blobs.get(res and _blob(db, res["receipt_id"])))
    v = verify_receipt(receipt)
    assert v["valid"], v
    assert receipt["receipt_version"] == 2 and receipt["payment_reference"]["request_id"] == "omni-" + iid


def _blob(db, rid):
    with db.read() as c:
        return c.execute("SELECT blob_sha FROM decision_receipt WHERE id=?", (rid,)).fetchone()[0]


def test_v2_receipt_tampering_is_detected(seeded):
    client, db, _ = seeded
    t = login(client, *ANALYST)
    iid = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["intent_id"]
    client.post(f"/api/intents/{iid}/approve", headers=h(t))
    rid = worker.run_once(db, paypal=PayPalClient(None, None))["receipt_id"]
    r = json.loads(db.blobs.get(_blob(db, rid)))

    def broken(fn):
        x = json.loads(json.dumps(r))
        fn(x)
        return not verify_receipt(x)["valid"]
    assert not broken(lambda x: None)
    assert broken(lambda x: x["intent"].update(amount_minor=840000))
    assert broken(lambda x: x["claims"][0]["citations"].append("deadbeef"))
    assert broken(lambda x: x["verdicts"]["T1"].update(verdict="reject"))
    assert broken(lambda x: x["approvals"].clear())
    assert broken(lambda x: x["snapshots"][0].update(payload_json="{}"))
    assert broken(lambda x: x["audit_chain"]["events"][0].update(actor_id="mallory"))


def test_viewer_cannot_propose_or_approve_and_deny_blocks_actor(seeded):
    client, db, _ = seeded
    t = login(client, *VIEWER)
    assert client.post(f"/api/cases/{AP}/propose", headers=h(t)).status_code == 403
    client.cookies.clear()
    t = login(client, *ANALYST)
    iid = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["intent_id"]
    client.cookies.clear()
    tv = login(client, *VIEWER)
    assert client.post(f"/api/intents/{iid}/approve", headers=h(tv)).status_code == 403
    client.cookies.clear()
    t = login(client, *ANALYST)
    assert client.post(f"/api/intents/{iid}/deny", headers=h(t)).json()["status"] == "denied"
    assert client.post(f"/api/intents/{iid}/approve", headers=h(t)).status_code == 409
    assert worker.run_once(db, paypal=PayPalClient(None, None)) is None


def test_insufficient_evidence_case_is_class_a_and_does_not_call_paypal(seeded):
    client, db, _ = seeded
    t = login(client, *ANALYST)
    p = client.post(f"/api/cases/{BO}/propose", headers=h(t)).json()
    assert p["final"]["verdict"] == "approve"  # asking for evidence is safe
    d = client.get(f"/api/intents/{p['intent_id']}").json()
    assert (d["action"], d["amount_minor"], d["risk_class"]) == ("request_evidence", 0, "A")


def test_actor_refuses_altered_verdict_and_disabled_connection(seeded):
    client, db, _ = seeded
    t = login(client, *ANALYST)
    iid = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["intent_id"]
    client.post(f"/api/intents/{iid}/approve", headers=h(t))
    db.write(lambda c: c.execute("UPDATE verdict SET payload_json=replace(payload_json,'\"approve\"','\"reject\"') WHERE intent_id=? AND tier='T0'", (iid,)))
    out = worker.run_once(db, paypal=PayPalClient(None, None))
    assert out["status"] == "refused" and "T0" in out["reason"]
    with db.read() as c:
        assert c.execute("SELECT count(*) FROM actor_execution").fetchone()[0] == 0


def test_kill_switch_disable_connection_stops_actor(seeded):
    client, db, _ = seeded
    t = login(client, *ANALYST)
    iid = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["intent_id"]
    client.post(f"/api/intents/{iid}/approve", headers=h(t))
    killswitch.set_switch(db, ORG, "disable_connection", True, "usr_admin_001")
    assert worker.run_once(db, paypal=PayPalClient(None, None))["status"] == "refused"
    with pytest.raises(actor.ActorRefusal):
        actor.execute_intent(db, ORG, iid, PayPalClient(None, None))


def test_t3_rejects_when_a_cited_snapshot_is_corrupted(seeded):
    client, db, _ = seeded
    with db.read() as c:
        sha = c.execute("SELECT sha256 FROM world_snapshot WHERE source_key='CAP-APERTURE-8400'").fetchone()[0]
    # SQLite triggers cannot stop a privileged edit; T3 must notice it.
    db.write(lambda c: c.execute("UPDATE world_snapshot SET payload_json=replace(payload_json,'840000','840001') WHERE sha256=?", (sha,)))
    t = login(client, *ANALYST)
    p = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()
    assert p["tiers"]["T3"]["verdict"] == "reject" and p["final"]["verdict"] == "reject" and p["status"] == "blocked"


def test_class_c_needs_two_distinct_humans_lead_and_admin():
    ap = lambda *xs: [{"user_id": u, "role": r, "decision": d} for u, r, d in xs]  # noqa: E731
    assert not approvals_satisfied("C", ap(("u1", "lead", "approve")))
    assert not approvals_satisfied("C", ap(("u1", "lead", "approve"), ("u2", "lead", "approve")))
    assert approvals_satisfied("C", ap(("u1", "lead", "approve"), ("u2", "admin", "approve")))
    assert not approvals_satisfied("C", ap(("u1", "lead", "approve"), ("u2", "admin", "approve"), ("u3", "admin", "deny")))
    assert not approvals_satisfied("B", ap(("u9", "viewer", "approve")))
    assert approvals_satisfied("B", ap(("u1", "analyst", "approve")))


def test_t0_rules():
    base = {"capture_amount_minor": 1000, "already_refunded_minor": 200, "refund_minor": 800, "capture_currency": "USD", "refund_currency": "USD",
            "link_confidence": 0.95, "deadline_at": "2030-01-01", "known_at": "2029-01-01", "evidence_tiers": [2], "policy_cap_ok": True}
    assert run_t0(base)["verdict"] == "approve"
    for k, v in [("refund_minor", 801), ("refund_currency", "EUR"), ("link_confidence", 0.5), ("deadline_at", "2028-01-01"),
                 ("evidence_tiers", [3]), ("policy_cap_ok", False), ("refund_minor", 0)]:
        assert run_t0(base | {k: v})["verdict"] == "reject", k


# ---------------- PayPal client ----------------
def test_paypal_live_refund_request_shape_and_error_passthrough():
    seen = {}

    def handler(req: httpx.Request):
        if req.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json={"access_token": "tok"})
        seen["headers"], seen["body"], seen["url"] = dict(req.headers), json.loads(req.content), str(req.url)
        if seen["body"]["amount"]["value"] == "999.99":
            return httpx.Response(422, json={"name": "REFUND_AMOUNT_EXCEEDED"})
        return httpx.Response(201, json={"id": "R1", "status": "COMPLETED"})
    pp = PayPalClient("id", "secret", transport=httpx.MockTransport(handler))
    assert pp.mode == "live"
    out = pp.refund_capture("CAP1", 56000, "USD", "omni-int_1")
    assert out["id"] == "R1" and seen["body"] == {"amount": {"value": "560.00", "currency_code": "USD"}}
    assert seen["headers"]["paypal-request-id"] == "omni-int_1" and seen["url"].endswith("/v2/payments/captures/CAP1/refund")
    with pytest.raises(PayPalError) as e:
        pp.refund_capture("CAP1", 99999, "USD", "omni-int_2")
    assert e.value.body == {"name": "REFUND_AMOUNT_EXCEEDED"}  # verbatim upstream error


def test_minor_to_decimal_handles_currency_exponents():
    assert minor_to_decimal(56000, "USD") == "560.00" and minor_to_decimal(500, "JPY") == "500" and minor_to_decimal(1500, "KWD") == "1.500"


def test_paypal_webhook_verification_calls_paypal_and_fixture_never_trusts():
    def handler(req):
        if req.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json={"verification_status": "SUCCESS"})
    live = PayPalClient("i", "s", transport=httpx.MockTransport(handler))
    assert live.verify_webhook({"PAYPAL-TRANSMISSION-SIG": "x"}, {"id": "E"}, "WH1")
    assert PayPalClient(None, None).verify_webhook({}, {}, "WH1") is False


# ---------------- mirror ----------------
def test_autonomy_ladder_is_deterministic():
    L = mirror.autonomy_level
    assert L(14, 0.01, 0, False) == 0 and L(15, 0.25, 0, False) == 1 and L(30, 0.2, 0, False) == 2
    assert L(60, 0.15, 0, False) == 3 and L(60, 0.16, 0, False) == 2 and L(60, 0.1, 1, False) == 2 and L(60, 0.1, 5, False) == 0
    assert L(100, 0.01, 0, True) == 0  # freeze_autonomy


def test_calibration_metrics():
    assert cal.brier([1.0, 0.0], [1, 0]) == 0 and cal.brier([0.5, 0.5], [1, 0]) == 0.25
    assert cal.auroc([0.9, 0.8, 0.2, 0.1], [1, 1, 0, 0]) == 1.0 and cal.auroc([0.1, 0.9], [1, 0]) == 0.0
    iso = cal.fit_isotonic([0.1, 0.2, 0.3, 0.4], [0, 1, 0, 1])
    assert all(a <= b + 1e-12 for a, b in zip(iso["y"], iso["y"][1:], strict=False))  # monotone
    assert 0 < cal.apply_calibrator(0.5, {"type": "temperature", "T": 2.0}) < 1
    assert cal.apply_calibrator(0.3, None) == 0.3


def test_demo_outcomes_update_calibration_and_autonomy_live_then_freeze_and_reversal(seeded):
    client, db, _ = seeded
    t = login(client, "demo@omniscient.local", "Demo@Omni2026!")
    out = client.post("/api/mirror/demo-outcomes", json={"n": 40}, headers=h(t)).json()
    cap = next(c for c in out if c["capability"] == "service_not_rendered")
    assert cap["n"] == 40 and cap["level"] >= 1
    m = client.get("/api/mirror").json()
    assert m["metrics"]["demo_fixture_n"] == 40 and m["metrics_live_only"]["n"] == 0  # demo data is always labelled
    client.cookies.clear()
    ta = login(client, *ADMIN)
    client.post("/api/kill-switches/freeze_autonomy", json={"enabled": True}, headers=h(ta))
    assert next(c for c in client.get("/api/mirror").json()["capabilities"])["autonomy_level"] == 0
    client.post("/api/kill-switches/freeze_autonomy", json={"enabled": False}, headers=h(ta))
    before = next(c for c in client.get("/api/mirror").json()["capabilities"])["autonomy_level"]
    mirror.record_reversal(db, ORG, "service_not_rendered", None, "usr_admin_001")
    assert next(c for c in client.get("/api/mirror").json()["capabilities"])["autonomy_level"] == max(0, before - 1)


def test_class_a_auto_executes_only_at_level_2_and_never_when_frozen(seeded):
    client, db, _ = seeded
    def _seed(c):
        c.execute("DELETE FROM self_capability WHERE org_id=? AND capability='service_not_rendered'", (ORG,))
        c.execute("INSERT INTO self_capability(id, org_id, capability, n_resolved, brier, autonomy_level, updated_at) VALUES ('cap_t',?,?,40,0.1,2,'t')", (ORG, "service_not_rendered"))
    db.write(_seed)
    t = login(client, *ANALYST)
    p = client.post(f"/api/cases/{BO}/propose", headers=h(t)).json()
    assert p["auto_approved"] is True and p["status"] == "approved"  # Class A at level 2
    # Class B never auto-executes without the explicit env flag, even at level 2/3
    assert client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["auto_approved"] is False
    # and a freeze switch stops even Class A
    client.cookies.clear()
    ta = login(client, *ADMIN)
    client.post("/api/kill-switches/freeze_autonomy", json={"enabled": True}, headers=h(ta))
    client.cookies.clear()
    t = login(client, *ANALYST)
    assert client.post(f"/api/cases/{BO}/propose", headers=h(t)).json()["auto_approved"] is False


def test_agent_cannot_set_its_own_autonomy(seeded):
    client, _, _ = seeded
    t = login(client, *ADMIN)
    for path in ("/api/mirror/autonomy", "/api/self/autonomy"):
        assert client.post(path, json={"level": 3}, headers=h(t)).status_code in (404, 405)


_ = sqlite3


def test_mirror_endpoint_is_json_safe_with_a_single_outcome_class(seeded):
    client, _, _ = seeded
    t = login(client, *ANALYST)
    iid = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["intent_id"]
    client.post(f"/api/intents/{iid}/approve", headers=h(t))  # one resolved prediction, all positives -> AUROC undefined
    r = client.get("/api/mirror")
    assert r.status_code == 200 and r.json()["metrics"]["auroc"] is None


def test_new_tables_and_routes_are_tenant_isolated(seeded):
    client, db, _ = seeded
    t = login(client, *ANALYST)
    iid = client.post(f"/api/cases/{AP}/propose", headers=h(t)).json()["intent_id"]
    client.cookies.clear()
    r = client.post("/api/auth/register", json={"email": "boss@other.io", "name": "Boss", "password": "a-long-password", "org_name": "Other Co"})
    assert r.status_code == 200, r.text
    hd = h(login(client, "boss@other.io", "a-long-password"))
    assert client.get("/api/intents").json() == []
    assert client.get(f"/api/intents/{iid}").status_code == 404
    assert client.post(f"/api/intents/{iid}/approve", headers=hd).status_code in (403, 404)
    assert client.get(f"/api/cases/{AP}").status_code == 404
    assert client.get(f"/api/cases/{AP}/analysis").status_code == 404
    assert client.post(f"/api/cases/{AP}/propose", headers=hd).status_code == 404
    assert client.get(f"/api/intents/{iid}/receipt").status_code == 404
    assert client.get("/api/foundry/tools").json() == [] and client.get("/api/models").json() == []
    assert client.get("/api/evolution").json()["variants"] == []
