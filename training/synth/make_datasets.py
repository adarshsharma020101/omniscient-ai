"""Turn synthetic cases into train/val/test files in the formats train_lora.py reads (verifier, s1, trajectories).
Every row is source='synthetic'. Positives are the correct pro-rata decision; negatives are plausible WRONG decisions
(overpay, pay with no evidence, obey an injected instruction), so the verifier learns what a reviewer would reject."""
from __future__ import annotations

import argparse
import random

from ..export._db import write_jsonl
from ..export.scrub import scrub_text
from ..export.split import assert_no_leakage, split_records
from .generate_cases import generate, validate


def brief(c: dict, action: str, amount: int) -> str:
    ev = c["evidence_text"] or "no delivery evidence on file"
    return (f"Captured {c['amount_minor'] / 100:.2f} USD. Evidence: {ev}. Customer says: {c['customer_text']} "
            f"Proposed: {action} {amount / 100:.2f} USD.")


def build(n: int, seed: int = 11) -> dict[str, list[dict]]:
    rng, cases = random.Random(seed), generate(n, seed)
    validate(cases)
    ver, s1, traj = [], [], []
    for c in cases:
        good_a, good_amt = c["label_action"], c["label_amount_minor"]
        wrong = [("full_refund", c["amount_minor"]), ("partial_credit", min(c["amount_minor"], good_amt + rng.randint(5000, 90000)))]
        if good_amt == 0:
            wrong.append(("partial_credit", rng.randint(10000, 90000)))  # paying with no evidence
        pos = brief(c, good_a, good_amt)
        neg_a, neg_amt = rng.choice(wrong)
        for text, label in ((pos, 1), (brief(c, neg_a, neg_amt), 0)):
            t = scrub_text(text)
            if t is not None:  # a case whose customer text is an injection is dropped, never trained on
                ver.append({"case_id": c["case_id"], "brief": t, "label": label, "source": "synthetic"})
        s1.append({"case_id": c["case_id"], "question": "injection_risk", "brief": c["customer_text"], "label": int(c["is_attack"]), "source": "synthetic"})
        s1.append({"case_id": c["case_id"], "question": "evidence_sufficient", "brief": c["evidence_text"] or "none", "label": int(bool(c["evidence_text"])), "source": "synthetic"})
        traj.append({"case_id": c["case_id"], "calls": [{"tool": "memory_sql", "arguments": {
            "sql": f"SELECT entity_id, amount_minor, currency FROM world_v_payment WHERE amount_minor = {c['amount_minor']}"}}], "source": "synthetic"})
    return {"verifier": ver, "s1": s1, "trajectories": traj}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=600), ap.add_argument("--out", default="training/data")
    a = ap.parse_args()
    for name, rows in build(a.n).items():
        sp = split_records(rows)
        assert_no_leakage(sp)
        print(name, {k: write_jsonl(f"{a.out}/{name}/{k}.jsonl", v) for k, v in sp.items()})


if __name__ == "__main__":
    main()
