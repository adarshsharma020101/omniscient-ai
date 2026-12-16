"""Actor worker. Run as its own process: `omni worker actor`. It is the only place PAYPAL_CLIENT_SECRET is read."""
from __future__ import annotations

import time

from ..act.actor import ActorRefusal, execute_intent
from ..connect.native.paypal import PayPalClient
from ..db import queue
from ..db.core import Database


def run_once(db: Database, worker: str = "actor-1", paypal: PayPalClient | None = None) -> dict | None:
    job = queue.claim(db, worker, ["actor"])
    if not job:
        return None
    import json
    payload = json.loads(job["payload_json"])
    try:
        res = execute_intent(db, job["org_id"], payload["intent_id"], paypal or PayPalClient.from_env())
        queue.complete(db, job["id"], worker)
        return {"job": job["id"], **res}
    except ActorRefusal as e:
        queue.fail(db, job["id"], worker, f"refused: {e}", retry_in_s=3600)
        return {"job": job["id"], "status": "refused", "reason": str(e)}
    except Exception as e:  # noqa: BLE001 - leave the job for retry with the error recorded
        queue.fail(db, job["id"], worker, repr(e))
        return {"job": job["id"], "status": "error", "reason": repr(e)}


def loop(db: Database, worker: str = "actor-1") -> None:
    import random
    while True:
        if run_once(db, worker) is None:
            time.sleep(0.25 + random.random() * 0.75)
