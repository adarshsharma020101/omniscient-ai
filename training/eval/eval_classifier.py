"""Evaluate a verifier/S1 classifier from a predictions file: rows of {"case_id","p","label"}. Produces metrics + gate-A inputs."""
from __future__ import annotations

import argparse
import json

from .calibrate import apply, fit
from .report import calibration_metrics


def evaluate(val: list[dict], test: list[dict]) -> dict:
    cal_ = fit([r["p"] for r in val], [r["label"] for r in val])
    ps, ys = [r["p"] for r in test], [r["label"] for r in test]
    return {"raw": calibration_metrics(ps, ys), "calibrated": calibration_metrics(apply(ps, cal_), ys), "calibrator": cal_}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--val", required=True), ap.add_argument("--test", required=True)
    a = ap.parse_args()
    load = lambda p: [json.loads(x) for x in open(p, encoding="utf-8")]  # noqa: E731
    print(json.dumps(evaluate(load(a.val), load(a.test)), indent=2))
