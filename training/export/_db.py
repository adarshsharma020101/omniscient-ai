from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path


def connect_ro(path: str | None = None) -> sqlite3.Connection:
    p = Path(path or os.environ.get("OMNI_DB_PATH", "data/omni.db")).resolve()
    c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def write_jsonl(path: str | Path, rows: list[dict]) -> int:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    return len(rows)
