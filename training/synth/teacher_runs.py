"""Teacher distillation hook. Calls a stronger model ONLY when ANTHROPIC_API_KEY is set; otherwise it refuses.
Raw customer text is never sent: only scrubbed synthetic cases from generate_cases.py are allowed as input."""
from __future__ import annotations

import json
import os
import sys


def main(path: str) -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set; skipping teacher runs (nothing was sent anywhere).")
        return 0
    import httpx
    out = []
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        if r.get("source") != "synthetic":
            raise SystemExit("refusing: teacher runs accept synthetic cases only")
        resp = httpx.post("https://api.anthropic.com/v1/messages", timeout=60,
                          headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                          json={"model": os.environ.get("TEACHER_MODEL", "claude-haiku-5-5"), "max_tokens": 400,
                                "messages": [{"role": "user", "content": f"<data>{json.dumps({k: r[k] for k in ('amount_minor', 'undelivered', 'total', 'evidence_text')})}</data>\nWhat refund action and amount?"}]})
        resp.raise_for_status()
        out.append({"case_id": r["case_id"], "teacher": resp.json()["content"][0]["text"]})
    with open(path.replace(".jsonl", ".teacher.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(o) + "\n" for o in out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "training/data/synth/cases.jsonl"))
