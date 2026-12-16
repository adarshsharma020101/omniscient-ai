"""Tool Foundry (spec 10): mines repeated memory_sql shapes from accepted episodes into parameterised read-only
tools, each with a birth certificate (schema, manifest and snapshot dependencies) that makes staleness detectable."""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict

import sqlglot
from sqlglot import exp

from ..connect import manifest as mf
from ..db import audit
from ..db.core import Database
from ..kernel.constitution import assert_mutable
from ..memory import memory_sql as msql
from ..util import canonical, new_id, sha256_hex, utcnow

MIN_SUPPORT = 3


def normalize(sql: str) -> tuple[str, list]:
    """Replace literals with :p0, :p1... Returns (shape, values in order)."""
    tree = sqlglot.parse_one(sql, read="sqlite")
    vals: list = []

    def _sub(n: exp.Expression):
        if isinstance(n, exp.Literal):
            vals.append(int(n.this) if not n.is_string and n.this.lstrip("-").isdigit() else n.this)
            return exp.Placeholder(this=f"p{len(vals) - 1}")
        return n
    return tree.transform(_sub).sql(dialect="sqlite"), vals


def _relations(sql: str) -> list[str]:
    return sorted({t.name for t in sqlglot.parse_one(sql, read="sqlite").find_all(exp.Table)})


def _schema_hash(db: Database, rel: str) -> str:
    with db.read() as c:
        cols = [(r["name"], r["type"]) for r in c.execute(f"PRAGMA table_info({rel})")]
    return sha256_hex(canonical(cols))


def _literal(v) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise ValueError("tool parameters must be int or str")
    return str(v) if isinstance(v, int) else "'" + v.replace("'", "''") + "'"


def render(template: str, params: list) -> str:
    out = template
    for i in reversed(range(len(params))):  # reversed so :p1 is not a prefix of :p10
        out = out.replace(f":p{i}", _literal(params[i]))
    return out


def _deps(db: Database, org_id: str, template: str, sample_rows: list[dict]) -> list[tuple[str, str, str]]:
    deps = []
    for rel in _relations(template):
        deps.append(("relation_schema", rel, _schema_hash(db, rel)))
        cid = mf.CONNECTION_FOR_RELATION.get(rel)
        m = mf.current(db, org_id, cid) if cid else None
        if m:
            deps.append(("manifest", f"{cid}@v{m['version']}", m["hash"]))
    for sha in sorted({r["snapshot_sha"] for r in sample_rows if "snapshot_sha" in r})[:5]:
        deps.append(("snapshot", sha, sha))
    return deps


def mine(db: Database, org_id: str) -> list[dict]:
    """Create tools for shapes seen in >= MIN_SUPPORT distinct accepted episodes (R2)."""
    assert_mutable("read_only_compiled_tools")
    with db.read() as c:
        events = [json.loads(r["payload_json"]) | {"case_id": r["case_id"]} for r in
                  c.execute("SELECT case_id, payload_json FROM case_event WHERE org_id=? AND kind='accepted_episode'", (org_id,))]
        existing = {r["template"] for r in c.execute("SELECT template FROM self_tool WHERE org_id=? AND status IN ('active','stale')", (org_id,))}
    support: dict[str, set] = defaultdict(set)
    examples: dict[str, list] = {}
    hints: dict[str, Counter] = defaultdict(Counter)
    for ev in events:
        for q in ev.get("queries", []):
            try:
                shape, vals = normalize(q)
            except sqlglot.errors.SqlglotError:
                continue
            if not vals:
                continue  # fully-literal-free queries are not parameterisable
            support[shape].add(ev["case_id"] + ev.get("episode", ""))
            examples.setdefault(shape, vals)
            if ev.get("tool_hint"):
                hints[shape][ev["tool_hint"]] += 1
    created = []
    for shape, eps in support.items():
        if len(eps) < MIN_SUPPORT or shape in existing:
            continue
        rows = msql.memory_sql(db, org_id, render(shape, examples[shape]), "9999-01-01T00:00:00.000000Z", "9999-01-01T00:00:00.000000Z")
        sample = [dict(zip(rows["columns"], r, strict=False)) for r in rows["rows"]]
        rel = _relations(shape)[0].replace("world_v_", "")
        name = hints[shape].most_common(1)[0][0] if hints[shape] else f"{rel}_lookup_{sha256_hex(shape)[:6]}"
        tid = new_id("tool_")
        deps = _deps(db, org_id, shape, sample)

        def _do(c: sqlite3.Connection, tid=tid, name=name, shape=shape, deps=deps, n=len(eps), nparams=len(examples[shape])):
            c.execute("INSERT INTO self_tool(id, org_id, name, version, kind, template, params_json, status, support, created_at, updated_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (tid, org_id, name, 1, "sql_template", shape, canonical({"count": nparams}), "active", n, utcnow(), utcnow()))
            for kind, ref, h in deps:
                c.execute("INSERT INTO self_tool_dep(id, org_id, tool_id, dep_kind, dep_ref, dep_hash) VALUES (?,?,?,?,?,?)", (new_id("td_"), org_id, tid, kind, ref, h))
            audit.append(c, org_id, "system", "foundry", "tool.compiled", {"tool": name, "support": n, "deps": len(deps)})
        db.write(_do)
        created.append({"id": tid, "name": name, "support": len(eps)})
    return created


def check_staleness(db: Database, org_id: str) -> list[str]:
    """Run each ingest cycle: any dependency whose current hash differs marks the tool stale."""
    marked = []
    with db.read() as c:
        tools = [dict(r) for r in c.execute("SELECT * FROM self_tool WHERE org_id=? AND status='active'", (org_id,))]
        deps = defaultdict(list)
        for r in c.execute("SELECT * FROM self_tool_dep WHERE org_id=?", (org_id,)):
            deps[r["tool_id"]].append(dict(r))
    for t in tools:
        reason = None
        for d in deps[t["id"]]:
            if d["dep_kind"] == "relation_schema" and _schema_hash(db, d["dep_ref"]) != d["dep_hash"]:
                reason = f"schema of {d['dep_ref']} changed"
            elif d["dep_kind"] == "manifest":
                cid = d["dep_ref"].split("@")[0]
                cur = mf.current(db, org_id, cid)
                if cur and cur["hash"] != d["dep_hash"]:
                    reason = f"manifest {cid} changed to v{cur['version']}"
            elif d["dep_kind"] == "snapshot":
                with db.read() as c:
                    live = c.execute("SELECT 1 FROM (SELECT snapshot_sha, tx_to FROM world_payment UNION ALL SELECT snapshot_sha, tx_to FROM world_dispute "
                                     "UNION ALL SELECT snapshot_sha, tx_to FROM world_policy UNION ALL SELECT snapshot_sha, tx_to FROM world_ticket) "
                                     "WHERE snapshot_sha=? AND tx_to IS NULL", (d["dep_ref"],)).fetchone()
                if not live:
                    reason = f"snapshot {d['dep_ref'][:12]} was superseded"
            if reason:
                break
        if reason:
            def _do(c: sqlite3.Connection, t=t, reason=reason):
                c.execute("UPDATE self_tool SET status='stale', updated_at=? WHERE id=?", (utcnow(), t["id"]))
                audit.append(c, org_id, "system", "foundry", "tool.stale", {"tool": t["name"], "reason": reason})
            db.write(_do)
            marked.append(t["name"])
    return marked


def rebuild(db: Database, org_id: str, tool_id: str) -> dict:
    """Gated rebuild: the template must still execute, then a new version with fresh dependencies replaces the old."""
    assert_mutable("read_only_compiled_tools")
    with db.read() as c:
        t = c.execute("SELECT * FROM self_tool WHERE id=? AND org_id=?", (tool_id, org_id)).fetchone()
    t = dict(t)
    n = json.loads(t["params_json"])["count"]
    try:
        r = msql.memory_sql(db, org_id, render(t["template"], [""] * n), "9999-01-01T00:00:00.000000Z", "9999-01-01T00:00:00.000000Z")
    except msql.MemorySQLError as e:
        return {"rebuilt": False, "reason": str(e)}
    sample = [dict(zip(r["columns"], x, strict=False)) for x in r["rows"]]
    deps = _deps(db, org_id, t["template"], sample)
    new_tid = new_id("tool_")

    def _do(c: sqlite3.Connection):
        c.execute("UPDATE self_tool SET status='retired', updated_at=? WHERE id=?", (utcnow(), tool_id))
        c.execute("INSERT INTO self_tool(id, org_id, name, version, kind, template, params_json, status, support, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (new_tid, org_id, t["name"], t["version"] + 1, t["kind"], t["template"], t["params_json"], "active", t["support"], utcnow(), utcnow()))
        for kind, ref, h in deps:
            c.execute("INSERT INTO self_tool_dep(id, org_id, tool_id, dep_kind, dep_ref, dep_hash) VALUES (?,?,?,?,?,?)", (new_id("td_"), org_id, new_tid, kind, ref, h))
        audit.append(c, org_id, "system", "foundry", "tool.rebuilt", {"tool": t["name"], "version": t["version"] + 1})
    db.write(_do)
    return {"rebuilt": True, "version": t["version"] + 1}


def run_tool(db: Database, org_id: str, name: str, params: list, valid_at: str | None = None, known_at: str | None = None) -> dict:
    with db.read() as c:
        t = c.execute("SELECT * FROM self_tool WHERE org_id=? AND name=? ORDER BY version DESC LIMIT 1", (org_id, name)).fetchone()
    if not t:
        raise KeyError(name)
    if t["status"] != "active":
        raise PermissionError(f"tool '{name}' is {t['status']}; it must be rebuilt through the gate before use")
    r = msql.memory_sql(db, org_id, render(t["template"], params), valid_at, known_at)
    db.write(lambda c: c.execute("INSERT INTO self_tool_run(id, org_id, tool_id, params_json, row_count, at) VALUES (?,?,?,?,?,?)",
                                 (new_id("tr_"), org_id, t["id"], canonical(params), len(r["rows"]), utcnow())))
    return r
