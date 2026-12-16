"""System One training set: structured features -> the answers a human later confirmed (resolved self_prediction rows)."""
from __future__ import annotations

import argparse

from ._db import connect_ro, write_jsonl
from .split import assert_no_leakage, split_records


def build(conn, include_demo: bool = False) -> list[dict]:
    sql = "SELECT id, case_id, question, p, outcome, source FROM self_prediction WHERE outcome IS NOT NULL AND case_id IS NOT NULL"
    if not include_demo:
        sql += " AND source='live'"  # demo_fixture rows are labelled so they never leak into a real model
    return [{"case_id": r["case_id"], "prediction_id": r["id"], "question": r["question"], "p_old": r["p"], "label": r["outcome"], "source": r["source"]}
            for r in conn.execute(sql)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db"), ap.add_argument("--out", default="training/data/s1"), ap.add_argument("--include-demo", action="store_true")
    a = ap.parse_args()
    sp = split_records(build(connect_ro(a.db), a.include_demo))
    assert_no_leakage(sp)
    for k, v in sp.items():
        print(k, write_jsonl(f"{a.out}/{k}.jsonl", v))


if __name__ == "__main__":
    main()
