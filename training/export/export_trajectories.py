"""Tool-use trajectories for the 'mini' model: accepted episodes (queries that led to an approved decision)."""
from __future__ import annotations

import argparse
import json

from ._db import connect_ro, write_jsonl
from .split import assert_no_leakage, split_records


def build(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT case_id, payload_json FROM case_event WHERE kind='accepted_episode'"):
        p = json.loads(r["payload_json"])
        if p.get("queries"):
            out.append({"case_id": r["case_id"], "calls": [{"tool": "memory_sql", "arguments": {"sql": q}} for q in p["queries"]]})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db"), ap.add_argument("--out", default="training/data/trajectories")
    a = ap.parse_args()
    sp = split_records(build(connect_ro(a.db)))
    assert_no_leakage(sp)
    for k, v in sp.items():
        print(k, write_jsonl(f"{a.out}/{k}.jsonl", v))


if __name__ == "__main__":
    main()
