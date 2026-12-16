"""Verifier training set: (brief -> did a human accept it?). Labels come only from real approvals/denials, never from model output."""
from __future__ import annotations

import argparse
import json

from ._db import connect_ro, write_jsonl
from .scrub import scrub_record
from .split import assert_no_leakage, split_records


def build(conn) -> list[dict]:
    rows = []
    for it in conn.execute("SELECT id, case_id, analysis_json, status FROM intent WHERE status IN ('approved','executed','denied')"):
        a = json.loads(it["analysis_json"])
        brief = " ".join(c["text"] for c in a["claims"]) + " | " + a["recommendation"]["basis"]
        rec = scrub_record({"case_id": it["case_id"], "intent_id": it["id"], "brief": brief, "label": int(it["status"] != "denied"),
                            "source": "live"})
        if rec:
            rows.append(rec)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db"), ap.add_argument("--out", default="training/data/verifier")
    a = ap.parse_args()
    sp = split_records(build(connect_ro(a.db)))
    assert_no_leakage(sp)
    for k, v in sp.items():
        print(k, write_jsonl(f"{a.out}/{k}.jsonl", v))


if __name__ == "__main__":
    main()
