"""Lexical (FTS5) and semantic (exact NumPy cosine) search. Always scoped to org_id and instruction_like = 0."""
from __future__ import annotations

import re
import sqlite3

import numpy as np

from .embeddings import embed, unpack

_W = re.compile(r"[A-Za-z0-9]+")


def _fts_query(q: str) -> str | None:
    words = _W.findall(q)
    return " OR ".join(f'"{w}"' for w in words[:12]) if words else None


def search_text(conn: sqlite3.Connection, org_id: str, query: str, k: int = 5, entity_id: str | None = None,
                known_at: str | None = None) -> list[dict]:
    fq = _fts_query(query)
    if not fq:
        return []
    sql = ("SELECT c.id, c.snapshot_sha, c.entity_id, c.text, c.trust_tier, c.speaker_role, c.valid_from, c.tx_from, "
           "bm25(world_text_fts) AS score FROM world_text_fts f JOIN world_text_chunk c ON c.id = f.chunk_id "
           "WHERE world_text_fts MATCH ? AND f.org_id = ? AND c.org_id = ? AND c.instruction_like = 0")
    args: list = [fq, org_id, org_id]
    if entity_id:
        sql += " AND c.entity_id = ?"
        args.append(entity_id)
    if known_at:
        sql += " AND c.tx_from <= ?"
        args.append(known_at)
    sql += " ORDER BY score LIMIT ?"
    args.append(k)
    return [dict(r) for r in conn.execute(sql, args)]


def semantic_search(conn: sqlite3.Connection, org_id: str, query: str, k: int = 5, max_trust_tier: int = 4,
                    known_at: str | None = None) -> list[dict]:
    sql = "SELECT owner_kind, owner_id, trust_tier, vec FROM embedding WHERE org_id=? AND trust_tier<=?"
    args: list = [org_id, max_trust_tier]
    if known_at:
        sql += " AND tx_from <= ?"
        args.append(known_at)
    rows = conn.execute(sql, args).fetchall()
    if not rows:
        return []
    mat = np.vstack([unpack(r["vec"]) for r in rows])
    sims = mat @ embed(query)
    order = np.argsort(-sims)[:k]
    return [{"owner_kind": rows[i]["owner_kind"], "owner_id": rows[i]["owner_id"],
             "trust_tier": rows[i]["trust_tier"], "score": float(sims[i])} for i in order]


def recall_cases(conn: sqlite3.Connection, org_id: str, query: str, k: int = 3, case_type: str | None = None) -> list[dict]:
    fq = _fts_query(query)
    if not fq:
        return []
    sql = ("SELECT e.id, e.entity_id, e.case_type, e.summary, e.outcome, bm25(exp_episode_fts) AS score "
           "FROM exp_episode_fts f JOIN exp_episode e ON e.id = f.episode_id "
           "WHERE exp_episode_fts MATCH ? AND f.org_id = ? AND e.org_id = ? AND e.instruction_like = 0")
    args: list = [fq, org_id, org_id]
    if case_type:
        sql += " AND e.case_type = ?"
        args.append(case_type)
    sql += " ORDER BY score LIMIT ?"
    args.append(k)
    return [dict(r) for r in conn.execute(sql, args)]
