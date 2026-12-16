"""Deterministic, leakage-safe split: grouped by case so one case never lands in two splits."""
from __future__ import annotations

import hashlib


def bucket(case_id: str, salt: str = "omni-v1") -> float:
    return int(hashlib.sha256(f"{salt}:{case_id}".encode()).hexdigest()[:12], 16) / 16**12


def split_of(case_id: str, train: float = 0.7, val: float = 0.15) -> str:
    b = bucket(case_id)
    return "train" if b < train else "val" if b < train + val else "test"


def split_records(recs: list[dict], key: str = "case_id") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {"train": [], "val": [], "test": []}
    for r in recs:
        out[split_of(r[key])].append(r)
    return out


def assert_no_leakage(splits: dict[str, list[dict]], key: str = "case_id") -> None:
    seen: dict[str, str] = {}
    for name, rows in splits.items():
        for r in rows:
            if seen.setdefault(r[key], name) != name:
                raise AssertionError(f"case {r[key]} appears in {seen[r[key]]} and {name}")
