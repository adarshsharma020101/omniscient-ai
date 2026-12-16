"""Calibration maths: isotonic regression (pool-adjacent-violators), temperature scaling, Brier, ECE, AUROC."""
from __future__ import annotations

import math

import numpy as np


def brier(ps: list[float], ys: list[int]) -> float:
    return float(np.mean([(p - y) ** 2 for p, y in zip(ps, ys, strict=True)])) if ps else float("nan")


def ece(ps: list[float], ys: list[int], bins: int = 10) -> float:
    if not ps:
        return float("nan")
    p, y = np.asarray(ps), np.asarray(ys)
    idx = np.minimum((p * bins).astype(int), bins - 1)
    total = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            total += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(total)


def auroc(ps: list[float], ys: list[int]) -> float | None:
    pos = [p for p, y in zip(ps, ys, strict=True) if y == 1]
    neg = [p for p, y in zip(ps, ys, strict=True) if y == 0]
    if not pos or not neg:
        return None  # undefined with a single class
    wins = sum((a > b) + 0.5 * (a == b) for a in pos for b in neg)
    return wins / (len(pos) * len(neg))


def fit_isotonic(ps: list[float], ys: list[int]) -> dict:
    order = np.argsort(ps)
    x = [float(ps[i]) for i in order]
    blocks = [[float(ys[i]), 1.0] for i in order]  # [sum, weight]
    out: list[list[float]] = []
    for b in blocks:
        out.append(b)
        while len(out) > 1 and out[-2][0] / out[-2][1] > out[-1][0] / out[-1][1]:
            s, w = out.pop()
            out[-1][0] += s
            out[-1][1] += w
    y: list[float] = []
    for s, w in out:
        y += [s / w] * int(w)
    return {"type": "isotonic", "x": x, "y": y}


def fit_temperature(ps: list[float], ys: list[int]) -> dict:
    """Grid search over T minimising log-loss (used when n < 200)."""
    def logit(p: float) -> float:
        p = min(max(p, 1e-6), 1 - 1e-6)
        return math.log(p / (1 - p))
    best_t, best = 1.0, float("inf")
    for t in np.arange(0.25, 4.01, 0.05):
        ll = 0.0
        for p, y in zip(ps, ys, strict=True):
            q = min(max(1 / (1 + math.exp(-logit(p) / t)), 1e-6), 1 - 1e-6)
            ll -= y * math.log(q) + (1 - y) * math.log(1 - q)
        if ll < best:
            best, best_t = ll, float(t)
    return {"type": "temperature", "T": best_t}


def fit(ps: list[float], ys: list[int]) -> dict:
    return fit_temperature(ps, ys) if len(ps) < 200 else fit_isotonic(ps, ys)


def apply_calibrator(p: float, cal: dict | None) -> float:
    if not cal:
        return p
    if cal["type"] == "isotonic":
        return float(np.interp(p, cal["x"], cal["y"]))
    if cal["type"] == "temperature":
        q = min(max(p, 1e-6), 1 - 1e-6)
        return 1 / (1 + math.exp(-math.log(q / (1 - q)) / cal["T"]))
    raise ValueError("unknown calibrator type")
