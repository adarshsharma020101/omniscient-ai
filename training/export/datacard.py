"""Writes a datacard next to an exported dataset so its provenance and limits travel with it."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def datacard(folder: str) -> dict:
    files = sorted(Path(folder).glob("*.jsonl"))
    return {"folder": folder, "files": {f.name: {"rows": sum(1 for _ in open(f, encoding="utf-8")), "sha256": hashlib.sha256(f.read_bytes()).hexdigest()} for f in files},
            "scrubbed": True, "split": "grouped by case_id, sha256 bucket, 70/15/15",
            "label_source": "human approvals and resolved outcomes only",
            "warning": "Rows with source=demo_fixture are synthetic and must not be used to claim real-world accuracy."}


if __name__ == "__main__":
    for d in sys.argv[1:]:
        Path(d, "DATACARD.json").write_text(json.dumps(datacard(d), indent=2), encoding="utf-8")
        print("wrote", d)
