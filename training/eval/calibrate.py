"""Post-hoc calibration on the VAL split only (never test). Reuses the same code the app's Mirror uses."""
from __future__ import annotations

from manthan_api.mirror import calibration as cal


def fit(ps: list[float], ys: list[int]) -> dict:
    if len(ps) < 30:
        return {"type": "none", "reason": f"only {len(ps)} validation rows"}
    return cal.fit(ps, ys)


def apply(ps: list[float], calibrator: dict | None) -> list[float]:
    return [cal.apply_calibrator(p, calibrator) for p in ps]
