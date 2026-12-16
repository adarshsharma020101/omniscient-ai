"""Guarded read plane (replaces Coral). Pipeline:
 1. sqlglot (SQLite dialect) parse -> single SELECT/WITH over allow-listed relations only
 2. every allowed relation is wrapped in a subquery that injects org_id, instruction_like = 0 and the
    bitemporal cutoffs (valid_at / known_at)
 3. outer LIMIT 200
 4. executed on a mode=ro connection with a deny-by-default authorizer and a progress-handler timeout
"""
from __future__ import annotations

import sqlite3
import time

import sqlglot
from sqlglot import exp

from ..db.core import Database
from ..util import utcnow

ALLOWED_RELATIONS = frozenset({"world_v_payment", "world_v_dispute", "world_v_policy", "world_v_ticket", "exp_episode"})
# Base tables the allowed views read through. Everything else (users, credentials, sessions...) is denied.
_AUTHORIZED_READ_TABLES = frozenset({"world_payment", "world_dispute", "world_policy", "world_ticket", "world_snapshot",
                                     "exp_episode"})
MAX_ROWS = 200
TIMEOUT_S = 2.0

_FORBIDDEN_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Pragma,
                    exp.Attach, exp.Transaction, exp.Commit, exp.Rollback, exp.Merge, exp.Set, exp.Use)


class MemorySQLError(Exception):
    pass


def _validate_and_rewrite(sql: str) -> str:
    try:
        stmts = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.SqlglotError as e:
        raise MemorySQLError(f"SQL parse error: {e}") from e
    stmts = [s for s in stmts if s is not None]
    if len(stmts) != 1:
        raise MemorySQLError("exactly one statement is allowed")
    tree = stmts[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Subquery)):
        raise MemorySQLError("only SELECT / WITH queries are allowed")
    for node in tree.walk():
        n = node[0] if isinstance(node, tuple) else node
        if isinstance(n, _FORBIDDEN_NODES):
            raise MemorySQLError(f"{type(n).__name__} is not allowed")

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables = list(tree.find_all(exp.Table))
    for t in tables:
        name = t.name.lower()
        if name in cte_names and not t.args.get("db"):
            continue
        if t.args.get("db") or t.args.get("catalog"):
            raise MemorySQLError("schema-qualified names are not allowed")
        if name not in ALLOWED_RELATIONS:
            raise MemorySQLError(f"relation '{t.name}' is not allow-listed (allowed: {sorted(ALLOWED_RELATIONS)})")

    def _wrap(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.Table) and node.name.lower() in ALLOWED_RELATIONS:
            rel = node.name
            alias = node.alias_or_name
            inner = sqlglot.parse_one(
                f"SELECT * FROM {rel} WHERE org_id = :org_id AND instruction_like = 0 "
                f"AND valid_from <= :valid_at AND (valid_to IS NULL OR :valid_at < valid_to) "
                f"AND tx_from <= :known_at AND (tx_to IS NULL OR :known_at < tx_to)", read="sqlite")
            return exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier(alias)))
        return node

    rewritten = tree.transform(_wrap)
    return f"SELECT * FROM ({rewritten.sql(dialect='sqlite')}) LIMIT {MAX_ROWS}"


def _authorizer(action: int, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        if arg1 in _AUTHORIZED_READ_TABLES or arg1 in ALLOWED_RELATIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_DENY if str(arg2).lower() in {"load_extension", "readfile", "writefile"} else sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_RECURSIVE:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY  # ATTACH, PRAGMA, INSERT, UPDATE, DELETE, DROP, sqlite_master reads, ...


def memory_sql(db: Database, org_id: str, sql: str, valid_at: str | None = None, known_at: str | None = None) -> dict:
    now = utcnow()
    valid_at, known_at = valid_at or now, known_at or now
    final_sql = _validate_and_rewrite(sql)
    with db.read() as conn:
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + TIMEOUT_S
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 5000)
        try:
            cur = conn.execute(final_sql, {"org_id": org_id, "valid_at": valid_at, "known_at": known_at})
            cols = [d[0] for d in cur.description]
            rows = [list(r) for r in cur.fetchall()]
        except sqlite3.DatabaseError as e:
            raise MemorySQLError(f"query rejected or failed: {e}") from e
        finally:
            conn.set_progress_handler(None, 0)
            conn.set_authorizer(None)
    return {"columns": cols, "rows": rows, "valid_at": valid_at, "known_at": known_at, "row_limit": MAX_ROWS}


def memory_catalog(db: Database) -> list[dict]:
    out = []
    with db.read() as c:
        for rel in sorted(ALLOWED_RELATIONS):
            cols = [r["name"] for r in c.execute(f"PRAGMA table_info({rel})")]
            out.append({"relation": rel, "columns": cols})
    return out


def memory_describe(db: Database, view: str) -> dict:
    if view not in ALLOWED_RELATIONS:
        raise MemorySQLError(f"unknown relation '{view}'")
    with db.read() as c:
        cols = [{"name": r["name"], "type": r["type"]} for r in c.execute(f"PRAGMA table_info({view})")]
    return {"relation": view, "columns": cols}


def memory_neighbors(db: Database, org_id: str, entity_id: str, depth: int = 2) -> list[dict]:
    depth = max(1, min(depth, 3))
    seen, frontier, edges = {entity_id}, {entity_id}, []
    with db.read() as c:
        for _ in range(depth):
            nxt: set[str] = set()
            for e in frontier:
                for r in c.execute("SELECT * FROM world_edge WHERE org_id=? AND (src_entity=? OR dst_entity=?)", (org_id, e, e)):
                    edges.append({"src": r["src_entity"], "dst": r["dst_entity"], "kind": r["kind"], "confidence": r["confidence"]})
                    for x in (r["src_entity"], r["dst_entity"]):
                        if x not in seen:
                            seen.add(x)
                            nxt.add(x)
            frontier = nxt
    return [dict(t) for t in {tuple(sorted(e.items())) for e in edges}]
