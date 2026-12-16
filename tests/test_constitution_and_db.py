import dataclasses
import sqlite3
import threading

import pytest

from manthan_api.db import audit, queue
from manthan_api.db.core import connect_ro
from manthan_api.kernel import constitution as K
from manthan_api.util import utcnow


def test_constitution_frozen_and_complete():
    assert [c.id for c in K.CLAUSES] == [f"C{i}" for i in range(1, 11)]
    with pytest.raises(dataclasses.FrozenInstanceError):
        K.CLAUSES[0].text = "changed"  # type: ignore[misc]
    assert isinstance(K.MUTABLE_SURFACE, frozenset)
    assert not (K.MUTABLE_SURFACE & K.IMMUTABLE_SURFACE)
    K.assert_mutable("playbooks")
    for forbidden in ("constitution", "t0_rules", "credentials", "autonomy_thresholds", "anything_unknown"):
        with pytest.raises(K.ConstitutionViolation):
            K.assert_mutable(forbidden)


def test_pragmas_and_read_only(db):
    ro = connect_ro(db.path)
    assert ro.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert ro.execute("PRAGMA query_only").fetchone()[0] == 1
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO organizations(id,name,created_at) VALUES ('x','x','x')")
    with db.read() as c:
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_writer_rolls_back_on_error(db):
    def bad(c):
        c.execute("INSERT INTO organizations(id,name,created_at) VALUES ('o1','A',?)", (utcnow(),))
        raise RuntimeError("boom")
    with pytest.raises(RuntimeError):
        db.write(bad)
    with db.read() as c:
        assert c.execute("SELECT count(*) FROM organizations").fetchone()[0] == 0


def test_concurrent_writers_serialize(db):
    db.write(lambda c: c.execute("INSERT INTO organizations(id,name,created_at) VALUES ('o1','A',?)", (utcnow(),)))

    def work(i):
        for j in range(20):
            db.write(lambda c: audit.append(c, "o1", "t", "t", "k", {"i": i, "j": j}))
    ts = [threading.Thread(target=work, args=(i,)) for i in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    with db.read() as c:
        assert c.execute("SELECT count(*) FROM audit_event").fetchone()[0] == 100
        assert audit.verify_chain(c, "o1") == (True, "ok")


def test_audit_chain_detects_tamper(db):
    db.write(lambda c: c.execute("INSERT INTO organizations(id,name,created_at) VALUES ('o1','A',?)", (utcnow(),)))
    for i in range(3):
        db.write(lambda c: audit.append(c, "o1", "t", "t", "k", {"i": i}))
    db.write(lambda c: c.execute("UPDATE audit_event SET payload_json='{\"i\":99}' WHERE seq=2"))
    with db.read() as c:
        ok, detail = audit.verify_chain(c, "o1")
    assert not ok and "seq 2" in detail


def test_job_queue_claim_complete_and_lease_recovery(db):
    db.write(lambda c: c.execute("INSERT INTO organizations(id,name,created_at) VALUES ('o1','A',?)", (utcnow(),)))
    assert queue.enqueue(db, "o1", "ingest", {"a": 1}, dedupe_key="k1")
    assert queue.enqueue(db, "o1", "ingest", {"a": 1}, dedupe_key="k1") is None  # dedupe
    j = queue.claim(db, "w1", lease_s=0.05)
    assert j and j["status"] == "leased" and j["attempts"] == 1
    assert queue.claim(db, "w2") is None  # leased, not expired
    import time
    time.sleep(0.1)
    j2 = queue.claim(db, "w2")  # expired lease recovered
    assert j2 and j2["id"] == j["id"] and j2["attempts"] == 2
    assert queue.complete(db, j2["id"], "w2")
    assert queue.claim(db, "w3") is None


def test_blob_store_is_content_addressed_and_detects_corruption(db):
    sha = db.blobs.put(b"hello")
    assert db.blobs.put(b"hello") == sha and db.blobs.get(sha) == b"hello"
    db.blobs._path(sha).write_bytes(b"tampered")
    with pytest.raises(ValueError):
        db.blobs.get(sha)
