"""`omni` command line: setup, seed, serve, db ops, offline receipt verification."""
from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sqlite3
import sys
from pathlib import Path

from .config import Settings
from .db import audit
from .db.core import Database, connect_ro, connect_rw


def _db(s: Settings) -> Database:
    s.ensure_dirs()
    return Database(s.db_path, s.blob_dir)


def cmd_setup(_a, s: Settings) -> int:
    env = Path(".env")
    text = env.read_text() if env.exists() else Path(".env.example").read_text() if Path(".env.example").exists() else ""
    if "OMNI_JWT_SECRET=" in text and not any(ln.startswith("OMNI_JWT_SECRET=") and len(ln) > 20 for ln in text.splitlines()):
        secret = secrets.token_urlsafe(48)
        lines = [f"OMNI_JWT_SECRET={secret}" if ln.startswith("OMNI_JWT_SECRET=") else ln for ln in text.splitlines()]
        env.write_text("\n".join(lines) + "\n")
        print("Generated OMNI_JWT_SECRET in .env")
    elif not text:
        env.write_text(f"OMNI_JWT_SECRET={secrets.token_urlsafe(48)}\n")
    else:
        env.write_text(text)
        print(".env already has a JWT secret; left unchanged")
    s.ensure_dirs()
    return 0


def cmd_seed(_a, s: Settings) -> int:
    from .demo.seed_extras import seed_extras
    from .demo.seed_users import seed_users
    from .demo.seed_world import seed_world
    db = _db(s)
    db.migrate()
    print("users added:", seed_users(db))
    print("world:", seed_world(db))
    print("extras:", seed_extras(db))
    db.close()
    return 0


def cmd_serve(a, s: Settings) -> int:
    import uvicorn
    uvicorn.run("manthan_api.api.app:app_factory", factory=True, host=a.host, port=a.port, reload=False)
    return 0


def cmd_db(a, s: Settings) -> int:
    db = _db(s)
    if a.dbcmd == "migrate":
        print("applied:", db.migrate() or "nothing (up to date)")
    elif a.dbcmd == "status":
        c = connect_ro(s.db_path)
        print(json.dumps({"path": s.db_path, "journal_mode": c.execute("PRAGMA journal_mode").fetchone()[0],
                          "sqlite_version": sqlite3.sqlite_version,
                          "migrations": [r[0] for r in c.execute("SELECT version FROM schema_migrations")],
                          "tables": c.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]}, indent=2))
    elif a.dbcmd == "backup":
        src, dst = connect_ro(s.db_path), sqlite3.connect(a.dest)
        src.backup(dst)
        dst.close()
        print("backup written to", a.dest)
    elif a.dbcmd == "restore":
        chk = sqlite3.connect(a.src)
        res = chk.execute("PRAGMA quick_check").fetchone()[0]
        chk.close()
        if a.verify and res != "ok":
            print("backup failed quick_check:", res)
            return 1
        target = a.target or s.db_path
        shutil.copyfile(a.src, target)
        print("restored to", target, "| quick_check:", res)
    elif a.dbcmd == "integrity":
        c = connect_ro(s.db_path)
        qc = c.execute("PRAGMA quick_check").fetchone()[0]
        bad = 0
        for (org,) in c.execute("SELECT DISTINCT org_id FROM audit_event").fetchall():
            ok, detail = audit.verify_chain(c, org)
            print(f"audit chain {org}: {'ok' if ok else 'BROKEN - ' + detail}")
            bad += 0 if ok else 1
        print("quick_check:", qc)
        return 0 if qc == "ok" and not bad else 1
    elif a.dbcmd == "checkpoint":
        c = connect_rw(s.db_path)
        print(tuple(c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()))
    db.close()
    return 0


def cmd_worker(a, s: Settings) -> int:
    db = _db(s)
    db.migrate()
    if a.kind == "actor":  # the ONLY process that reads PayPal credentials (C1)
        from .workers.actor import loop
        print("actor worker running (PayPal mode:", __import__("manthan_api.connect.native.paypal", fromlist=["x"]).PayPalClient.from_env().mode + ")")
        loop(db)
    elif a.kind == "telegram":
        from .channels.commands import ChannelCommandService
        from .channels.telegram import TelegramBot
        TelegramBot(ChannelCommandService(db, s)).run_forever()
    elif a.kind == "slack":
        import asyncio
        import os

        from .channels.commands import ChannelCommandService
        from .channels.slack import SlackApp
        asyncio.run(SlackApp(ChannelCommandService(db, s), os.environ.get("SLACK_BOT_TOKEN", ""), os.environ.get("SLACK_APP_TOKEN", "")).run_socket_mode())
    return 0


def cmd_sleep(_a, s: Settings) -> int:
    from .evolve import sleep
    from .demo.seed_users import DEMO_ORG_ID
    db = _db(s)
    db.migrate()
    print(json.dumps(sleep.run_cycle(db, DEMO_ORG_ID), indent=2, default=str))
    return 0


def cmd_replay(_a, s: Settings) -> int:
    from .demo.seed_users import DEMO_ORG_ID
    from .evolve import sleep
    db = _db(s)
    rep, rt = sleep.replay(db, DEMO_ORG_ID, 0.5), sleep.redteam()
    print(json.dumps({"replay": rep, "redteam": rt}, indent=2))
    return 0 if rep["accuracy"] == 1.0 and rt["pass"] else 1


def cmd_redteam(_a, _s: Settings) -> int:
    from .evolve import sleep
    r = sleep.redteam()
    print(json.dumps(r, indent=2))
    return 0 if r["pass"] else 1


def cmd_receipt(a, _s: Settings) -> int:
    from .act.receipt import verify_receipt
    res = verify_receipt(json.loads(Path(a.file).read_text(encoding="utf-8")))
    for c in res["checks"]:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"] + (f"  ({c['detail']})" if c["detail"] else ""))
    print("RECEIPT VALID" if res["valid"] else "RECEIPT INVALID")
    return 0 if res["valid"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omni")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    sub.add_parser("seed")
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    d = sub.add_parser("db").add_subparsers(dest="dbcmd", required=True)
    for n in ("status", "migrate", "integrity", "checkpoint"):
        d.add_parser(n)
    d.add_parser("backup").add_argument("dest")
    rs = d.add_parser("restore")
    rs.add_argument("src")
    rs.add_argument("--verify", action="store_true")
    rs.add_argument("--target")
    r = sub.add_parser("receipt").add_subparsers(dest="rcmd", required=True).add_parser("verify")
    r.add_argument("file")
    sub.add_parser("worker").add_argument("kind", choices=["actor", "telegram", "slack"])
    sub.add_parser("sleep")
    sub.add_parser("replay")
    sub.add_parser("redteam")
    a = p.parse_args(argv)
    s = Settings.from_env()
    return {"setup": cmd_setup, "seed": cmd_seed, "serve": cmd_serve, "db": cmd_db, "receipt": cmd_receipt, "worker": cmd_worker,
            "sleep": cmd_sleep, "replay": cmd_replay, "redteam": cmd_redteam}[a.cmd](a, s)


if __name__ == "__main__":
    sys.exit(main())
