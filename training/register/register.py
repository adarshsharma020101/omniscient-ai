"""Register a trained model as a CANDIDATE in self_model. It never activates anything (C7): promotion needs >=50 shadow cases and a human."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..eval.report import decide


def register(conn: sqlite3.Connection, org_id: str, name: str, role: str, artifact: Path, gate_inputs: dict, calibrator: dict | None = None) -> dict:
    result = decide(role, **gate_inputs)
    if not result["pass"]:
        return {"registered": False, "decision": result}
    sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
    mid = "mdl_" + uuid.uuid4().hex[:16]
    conn.execute("INSERT INTO self_model(id, org_id, name, role, artifact_path, artifact_sha256, calibrator_json, metrics_json, status, shadow_cases, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,'candidate',0,?)",
                 (mid, org_id, name, role, str(artifact), sha, json.dumps(calibrator) if calibrator else None, json.dumps(result),
                  datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")))
    conn.commit()
    return {"registered": True, "id": mid, "sha256": sha, "decision": result}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True), ap.add_argument("--org", default="org_demo_001"), ap.add_argument("--name", required=True)
    ap.add_argument("--role", required=True, choices=["verifier", "s1", "mini"]), ap.add_argument("--artifact", required=True)
    ap.add_argument("--gate-inputs", required=True, help="JSON file with the metrics each gate needs")
    a = ap.parse_args()
    print(json.dumps(register(sqlite3.connect(a.db), a.org, a.name, a.role, Path(a.artifact), json.load(open(a.gate_inputs, encoding="utf-8"))), indent=2))
