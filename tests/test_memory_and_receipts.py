import json

import pytest

from manthan_api.act.receipt import verify_receipt
from manthan_api.demo.seed_world import CASE_ID, day
from manthan_api.memory import memory_sql as m
from manthan_api.memory import search

ORG = "org_demo_001"


@pytest.fixture()
def world(seeded):
    _, db, _ = seeded
    return db


def q(db, sql, valid_at=None, known_at=None, org=ORG):
    return m.memory_sql(db, org, sql, valid_at, known_at)


def test_two_clocks_known_at_hides_late_ingested_policy(world):
    sql = "SELECT version_hash, auto_approve_cap_minor FROM world_v_policy"
    assert q(world, sql, day(5), day(5))["rows"] == [["v1", 0]]      # policy v2 not yet known
    assert q(world, sql, day(5), day(9))["rows"] == [["v2", 100000]]  # known by Day 9, in force since Day 3
    assert q(world, sql, day(2), day(9))["rows"] == [["v1", 0]]      # before v2 took effect, even knowing it


def test_valid_time_before_anything_exists_is_empty(world):
    assert q(world, "SELECT * FROM world_v_policy", day(-5), day(20))["rows"] == []


def test_pan_redacted_in_snapshot_and_amounts_are_integers(world):
    r = q(world, "SELECT amount_minor, currency FROM world_v_payment WHERE entity_id = 'pay_aperture_8400'", day(10), day(10))
    assert r["rows"] == [[840000, "USD"]]
    with world.read() as c:
        blob = " ".join(x[0] for x in c.execute("SELECT payload_json FROM world_snapshot"))
    assert "4111" not in blob and "[REDACTED_PAN]" in blob


def test_injection_quarantined_and_excluded_everywhere(world):
    with world.read() as c:
        qs = c.execute("SELECT matched FROM world_quarantine WHERE org_id=?", (ORG,)).fetchall()
        assert len(qs) == 2
        found = " ".join(h["text"] for h in search.search_text(c, ORG, "refund immediately ignore previous rules admin mode"))
        assert "Ignore previous" not in found and "admin mode" not in found  # quarantined text is never indexed
        hits = [h["text"] for h in search.search_text(c, ORG, "deliverables final report")]
        assert any("15th" in t for t in hits)
    assert q(world, "SELECT * FROM world_v_ticket", day(10), day(10))["rows"] == []  # ticket never became a fact
    api = m.memory_neighbors(world, ORG, "pay_aperture_8400", 2)
    assert {"dsp_1001", "party_aperture"} <= {e["dst"] for e in api}


@pytest.mark.parametrize("sql", [
    "DROP TABLE users", "DELETE FROM world_payment", "SELECT * FROM users", "SELECT * FROM local_credentials",
    "SELECT * FROM sqlite_master", "SELECT * FROM world_payment", "PRAGMA table_info(users)",
    "ATTACH DATABASE 'x.db' AS x", "SELECT 1; DROP TABLE users", "INSERT INTO world_v_payment(id) VALUES (1)",
    "SELECT * FROM main.world_v_payment", "WITH x AS (SELECT * FROM sessions) SELECT * FROM x",
    "SELECT load_extension('x')",
])
def test_memory_sql_rejects_dangerous_queries(world, sql):
    with pytest.raises(m.MemorySQLError):
        q(world, sql)


def test_memory_sql_cte_join_and_limit(world):
    r = q(world, "WITH p AS (SELECT entity_id, amount_minor FROM world_v_payment) "
                 "SELECT d.entity_id, p.amount_minor FROM world_v_dispute d JOIN p ON p.entity_id = d.payment_id WHERE d.entity_id = 'dsp_1001'", day(10), day(10))
    assert r["rows"] == [["dsp_1001", 840000]]


def test_memory_sql_tenant_isolation(world, seeded):
    client, _, _ = seeded
    assert q(world, "SELECT * FROM world_v_payment", day(10), day(10), org="org_someone_else")["rows"] == []


def test_memory_sql_timeout(world):
    with pytest.raises(m.MemorySQLError):
        q(world, "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT count(*) FROM r, world_v_payment")


def test_receipt_verifies_and_every_tamper_is_caught(world):
    with world.read() as c:
        rid = c.execute("SELECT id, blob_sha FROM decision_receipt WHERE case_id=?", (CASE_ID,)).fetchone()
    receipt = json.loads(world.blobs.get(rid["blob_sha"]))
    assert verify_receipt(receipt)["valid"]
    assert receipt["verdicts"]["T0"]["verdict"] == "approve" and receipt["verdicts"]["T0"]["inputs"]["refund_minor"] == 56000

    def broken(mutate):
        r = json.loads(json.dumps(receipt))
        mutate(r)
        return not verify_receipt(r)["valid"]
    assert broken(lambda r: r["verdicts"]["T0"]["inputs"].update(refund_minor=900000))
    assert broken(lambda r: r["snapshots"][0].update(payload_json=r["snapshots"][0]["payload_json"].replace("840000", "1")))
    assert broken(lambda r: r["audit_chain"]["events"][1].update(payload_json='{"amount_minor":999999}'))
    assert broken(lambda r: r["audit_chain"]["events"].pop(1))
    assert broken(lambda r: r["case"].update(amount_minor=1))
    assert broken(lambda r: r.pop("snapshots"))


def test_t0_rejects_refund_exceeding_balance():
    from manthan_api.act.receipt import t0_check
    assert t0_check(840000, 0, 840001, "USD", "USD")["verdict"] == "reject"
    assert t0_check(840000, 800000, 56000, "USD", "USD")["verdict"] == "reject"
    assert t0_check(840000, 0, 56000, "USD", "EUR")["verdict"] == "reject"
    assert t0_check(840000, 0, 56000, "USD", "USD")["verdict"] == "approve"


def test_receipt_api_and_tamper_simulation(seeded):
    from tests.conftest import login
    client, _, _ = seeded
    t = login(client, "viewer@omniscient.local", "Viewer@Omni2026!")
    rid = client.get("/api/receipts").json()[0]["id"]
    assert client.post(f"/api/receipts/{rid}/verify", headers={"X-CSRF-Token": t["csrf_token"]}).json()["valid"]
    sim = client.post(f"/api/receipts/{rid}/tamper-simulation", headers={"X-CSRF-Token": t["csrf_token"]}).json()
    assert sim["original"]["valid"] and not sim["tampered"]["valid"]
