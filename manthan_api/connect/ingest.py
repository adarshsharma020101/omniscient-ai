"""Single ingestion path (spec 7): redact PAN -> canonical SHA-256 snapshot -> dedupe -> write-guard ->
bitemporal upsert -> FTS5/embedding index. Runs inside a writer transaction (pass the writer's connection)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..memory.embeddings import DIM, embed, pack
from ..util import canonical, new_id, sha256_hex
from .guard import collect_strings, injection_check, redact_any

ENTITY_COLUMNS: dict[str, tuple[str, ...]] = {
    "payment": ("party_id", "amount_minor", "currency", "status", "refunded_minor"),
    "dispute": ("payment_id", "reason", "status", "deadline_at", "amount_minor", "currency"),
    "policy": ("title", "body", "version_hash", "auto_approve_cap_minor"),
    "ticket": ("party_id", "subject", "body", "status"),
}


@dataclass
class IngestResult:
    snapshot_sha: str
    deduped: bool
    quarantined: bool
    entity_written: bool


def _insert_snapshot(conn, org_id, connection_id, entity, source_key, payload, tx_from, trust_tier, speaker_role,
                     source_url, instruction_like) -> tuple[str, bool]:
    payload_json = canonical(payload)
    sha = sha256_hex(payload_json)
    exists = conn.execute("SELECT instruction_like FROM world_snapshot WHERE org_id=? AND sha256=?", (org_id, sha)).fetchone()
    if exists:
        return sha, True
    conn.execute(
        "INSERT INTO world_snapshot(sha256, org_id, connection_id, entity, source_key, source_url, payload_json, "
        "retrieved_at, trust_tier, speaker_role, instruction_like) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (sha, org_id, connection_id, entity, source_key, source_url, payload_json, tx_from, trust_tier, speaker_role,
         int(instruction_like)))
    return sha, False


def upsert_entity(conn: sqlite3.Connection, org_id: str, table: str, entity_id: str, fields: dict, *, connection_id: str,
                  source_key: str, valid_from: str, tx_from: str, snapshot_sha: str, trust_tier: int) -> bool:
    """Bitemporal upsert. Returns False when the new fact is identical to the current one."""
    cols = ENTITY_COLUMNS[table]
    fields = {c: fields.get(c) for c in cols}
    t = f"world_{table}"
    cur = conn.execute(f"SELECT * FROM {t} WHERE org_id=? AND entity_id=? AND tx_to IS NULL AND valid_to IS NULL",
                       (org_id, entity_id)).fetchone()
    if cur and all(cur[c] == fields[c] for c in cols):
        return False
    if cur:
        conn.execute(f"UPDATE {t} SET tx_to=? WHERE id=?", (tx_from, cur["id"]))
        if valid_from > cur["valid_from"]:
            # Keep the superseded version visible for the period before the change, as now known.
            keep = {k: cur[k] for k in cur.keys()}
            keep.update(id=new_id("w_"), valid_to=valid_from, tx_from=tx_from, tx_to=None)
            conn.execute(f"INSERT INTO {t}({','.join(keep)}) VALUES ({','.join('?' * len(keep))})", list(keep.values()))
    row = {"id": new_id("w_"), "org_id": org_id, "entity_id": entity_id, "connection_id": connection_id,
           "source_key": source_key, **fields, "valid_from": valid_from, "valid_to": None, "tx_from": tx_from,
           "tx_to": None, "snapshot_sha": snapshot_sha, "trust_tier": trust_tier}
    conn.execute(f"INSERT INTO {t}({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    return True


def ingest_record(conn: sqlite3.Connection, org_id: str, *, connection_id: str, entity: str, source_key: str,
                  payload: dict, valid_from: str, tx_from: str, trust_tier: int, speaker_role: str | None = None,
                  source_url: str | None = None, entity_id: str | None = None, text: str | None = None) -> IngestResult:
    """entity: payment|dispute|policy|ticket (typed upsert) or 'text' (free-text chunk only)."""
    payload = redact_any(payload)
    strings = collect_strings(payload) + ([redact_any(text)] if text else [])
    hits: list[str] = []
    for s in strings:
        hits += injection_check(s)
    flagged = bool(hits) and trust_tier >= 2  # system-of-record fields (tier 0/1) are not text-scanned as instructions
    sha, deduped = _insert_snapshot(conn, org_id, connection_id, entity, source_key, payload, tx_from, trust_tier,
                                    speaker_role, source_url, flagged)
    if deduped:
        return IngestResult(sha, True, False, False)

    if flagged:
        conn.execute("INSERT INTO world_quarantine(id, org_id, snapshot_sha, reason, matched, created_at) VALUES (?,?,?,?,?,?)",
                     (new_id("q_"), org_id, sha, "instruction-like content from untrusted source",
                      canonical(sorted(set(hits))), tx_from))
        if text:  # stored for review, but never indexed (trigger skips instruction_like=1)
            conn.execute("INSERT INTO world_text_chunk(id, org_id, snapshot_sha, entity_id, text, trust_tier, speaker_role, "
                         "instruction_like, valid_from, tx_from) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (new_id("tc_"), org_id, sha, entity_id, redact_any(text), trust_tier, speaker_role, 1, valid_from, tx_from))
        return IngestResult(sha, False, True, False)

    written = False
    if entity in ENTITY_COLUMNS and entity_id:
        written = upsert_entity(conn, org_id, entity, entity_id, payload, connection_id=connection_id,
                                source_key=source_key, valid_from=valid_from, tx_from=tx_from, snapshot_sha=sha,
                                trust_tier=trust_tier)
    if text:
        cid = new_id("tc_")
        clean = redact_any(text)
        conn.execute("INSERT INTO world_text_chunk(id, org_id, snapshot_sha, entity_id, text, trust_tier, speaker_role, "
                     "instruction_like, valid_from, tx_from) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (cid, org_id, sha, entity_id, clean, trust_tier, speaker_role, 0, valid_from, tx_from))
        conn.execute("INSERT OR REPLACE INTO embedding(org_id, owner_kind, owner_id, trust_tier, valid_from, tx_from, dim, vec) "
                     "VALUES (?,?,?,?,?,?,?,?)", (org_id, "text_chunk", cid, trust_tier, valid_from, tx_from, DIM, pack(embed(clean))))
    return IngestResult(sha, False, False, written)
