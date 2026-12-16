"""FastAPI domain API. All routes live under /api. Auth: HttpOnly cookie (+ CSRF double-submit) or Bearer token."""
from __future__ import annotations

import hmac
import json
import secrets
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .. import __version__
from ..act.receipt import verify_receipt
from ..auth import core as auth
from ..auth.core import AuthError, RequestContext
from ..config import Settings
from ..db import audit
from ..db.core import Database
from ..demo.seed_users import public_demo_credentials
from ..memory import memory_sql as msql
from ..memory import search
from ..memory.embeddings import backend_name

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE = "omni_access", "omni_refresh", "omni_csrf"


class LoginIn(BaseModel):
    email: str
    password: str


class RegisterIn(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=100)
    password: str
    org_name: str = Field(default="My Organization", max_length=100)


class SqlIn(BaseModel):
    sql: str = Field(max_length=4000)
    valid_at: str | None = None
    known_at: str | None = None


class UserIn(BaseModel):
    email: str
    name: str
    password: str
    role: str


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings.from_env()
    s.require_secret()
    s.ensure_dirs()
    db = Database(s.db_path, s.blob_dir)
    db.migrate()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        db.close()

    app = FastAPI(title="OmniScient AI", version=__version__, lifespan=lifespan)
    app.state.db, app.state.settings = db, s
    app.add_middleware(CORSMiddleware, allow_origins=list(s.cors_origins), allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(AuthError)
    async def _auth_err(_: Request, e: AuthError):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    @app.exception_handler(msql.MemorySQLError)
    async def _sql_err(_: Request, e: msql.MemorySQLError):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(e)}, status_code=400)

    # ---------- cookies ----------
    def set_auth_cookies(resp: Response, t: dict) -> None:
        kw = dict(httponly=True, samesite="lax", secure=s.cookie_secure)
        resp.set_cookie(ACCESS_COOKIE, t["access"], max_age=s.access_ttl_s, path="/", **kw)
        resp.set_cookie(REFRESH_COOKIE, t["refresh"], max_age=s.refresh_ttl_s, path="/api/auth", **kw)
        resp.set_cookie(CSRF_COOKIE, t["csrf"], max_age=s.refresh_ttl_s, path="/", httponly=False, samesite="lax",
                        secure=s.cookie_secure)

    def clear_cookies(resp: Response) -> None:
        resp.delete_cookie(ACCESS_COOKIE, path="/")
        resp.delete_cookie(REFRESH_COOKIE, path="/api/auth")
        resp.delete_cookie(CSRF_COOKIE, path="/")

    def check_csrf(request: Request) -> None:
        if request.method in MUTATING:
            c, h = request.cookies.get(CSRF_COOKIE), request.headers.get("x-csrf-token")
            if not c or not h or not hmac.compare_digest(c, h):
                raise AuthError("CSRF token missing or invalid", 403)

    # ---------- auth dependency ----------
    def get_ctx(request: Request) -> RequestContext:
        authz = request.headers.get("authorization", "")
        if authz.lower().startswith("bearer "):
            token, via_cookie = authz[7:].strip(), False
        else:
            token, via_cookie = request.cookies.get(ACCESS_COOKIE), True
        if not token:
            raise AuthError("Not authenticated")
        claims = auth.decode(s, token, "access")
        if via_cookie:
            check_csrf(request)
        if not auth.session_active(db, claims["sid"]):
            raise AuthError("Session revoked or expired")
        with db.read() as c:  # role is re-read so demotions apply immediately
            m = c.execute("SELECT role FROM memberships WHERE org_id=? AND user_id=?",
                          (claims["org_id"], claims["sub"])).fetchone()
        if not m:
            raise AuthError("Membership revoked")
        return RequestContext(org_id=claims["org_id"], user_id=claims["sub"], role=m["role"], session_id=claims["sid"],
                              email=claims.get("email", ""))

    def require_perm(perm: str) -> Callable[..., RequestContext]:
        def dep(ctx: RequestContext = Depends(get_ctx)) -> RequestContext:
            if not ctx.can(perm):
                raise AuthError(f"Role '{ctx.role}' lacks permission '{perm}'", 403)
            return ctx
        return dep

    # ---------- public ----------
    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "profile": s.profile, "embedding_backend": backend_name()}

    @app.get("/api/demo/credentials")
    def demo_credentials():
        if s.profile != "demo":
            raise HTTPException(404)
        return public_demo_credentials()

    # ---------- auth ----------
    @app.post("/api/auth/login")
    def login(body: LoginIn, request: Request, response: Response):
        t = auth.login(db, s, body.email, body.password, request.client.host if request.client else None,
                       request.headers.get("user-agent"))
        set_auth_cookies(response, t)
        return {"user": t["user"], "access_token": t["access"], "csrf_token": t["csrf"]}

    @app.post("/api/auth/register")
    def register(body: RegisterIn):
        return auth.register(db, s, body.email, body.name, body.password, body.org_name)

    @app.post("/api/auth/refresh")
    def refresh(request: Request, response: Response):
        check_csrf(request)
        tok = request.cookies.get(REFRESH_COOKIE)
        if not tok:
            raise AuthError("No refresh token")
        try:
            t = auth.refresh_tokens(db, s, tok)
        except AuthError:
            clear_cookies(response)
            raise
        set_auth_cookies(response, t)
        return {"user": t["user"], "access_token": t["access"], "csrf_token": t["csrf"]}

    @app.post("/api/auth/logout")
    def logout(response: Response, ctx: RequestContext = Depends(get_ctx)):
        auth.revoke_session(db, ctx.org_id, ctx.session_id, "logout", ctx.user_id)
        clear_cookies(response)
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(ctx: RequestContext = Depends(get_ctx)):
        with db.read() as c:
            org = c.execute("SELECT name FROM organizations WHERE id=?", (ctx.org_id,)).fetchone()
            u = c.execute("SELECT name FROM users WHERE id=?", (ctx.user_id,)).fetchone()
        return {"id": ctx.user_id, "email": ctx.email, "name": u["name"], "org_id": ctx.org_id,
                "org_name": org["name"], "role": ctx.role, "permissions": sorted(auth.PERMS[ctx.role])}

    @app.get("/api/auth/sessions")
    def my_sessions(ctx: RequestContext = Depends(get_ctx)):
        with db.read() as c:
            rows = c.execute("SELECT id, created_at, last_used_at, expires_at, revoked_at, ip, user_agent FROM sessions "
                             "WHERE org_id=? AND user_id=? ORDER BY created_at DESC LIMIT 20", (ctx.org_id, ctx.user_id)).fetchall()
        return [{**dict(r), "current": r["id"] == ctx.session_id} for r in rows]

    @app.delete("/api/auth/sessions/{sid}")
    def kill_session(sid: str, ctx: RequestContext = Depends(get_ctx)):
        with db.read() as c:
            own = c.execute("SELECT 1 FROM sessions WHERE id=? AND org_id=? AND user_id=?", (sid, ctx.org_id, ctx.user_id)).fetchone()
        if not own and not ctx.can("users.manage"):
            raise AuthError("Not your session", 403)
        return {"revoked": auth.revoke_session(db, ctx.org_id, sid, "revoked_by_user", ctx.user_id)}

    # ---------- admin ----------
    @app.get("/api/admin/users")
    def list_users(ctx: RequestContext = Depends(require_perm("users.manage"))):
        with db.read() as c:
            rows = c.execute("SELECT u.id, u.email, u.name, m.role, u.disabled_at FROM users u JOIN memberships m ON m.user_id=u.id "
                             "WHERE m.org_id=? ORDER BY u.email", (ctx.org_id,)).fetchall()
        return [dict(r) for r in rows]

    @app.post("/api/admin/users")
    def add_user(body: UserIn, ctx: RequestContext = Depends(require_perm("users.manage"))):
        return {"id": auth.create_user(db, ctx.org_id, body.email, body.name, body.password, body.role, ctx.user_id)}

    @app.get("/api/admin/db-status")
    def db_status(ctx: RequestContext = Depends(require_perm("db.admin"))):
        with db.read() as c:
            ok, detail = audit.verify_chain(c, ctx.org_id)
            return {"journal_mode": c.execute("PRAGMA journal_mode").fetchone()[0],
                    "quick_check": c.execute("PRAGMA quick_check").fetchone()[0],
                    "audit_chain_ok": ok, "audit_chain_detail": detail,
                    "audit_events": c.execute("SELECT count(*) FROM audit_event WHERE org_id=?", (ctx.org_id,)).fetchone()[0],
                    "embedding_backend": backend_name()}

    # ---------- cases ----------
    @app.get("/api/cases")
    def cases(ctx: RequestContext = Depends(require_perm("cases.read"))):
        with db.read() as c:
            rows = c.execute("SELECT * FROM cases WHERE org_id=? ORDER BY created_at DESC", (ctx.org_id,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- memory ----------
    @app.get("/api/memory/catalog")
    def catalog(ctx: RequestContext = Depends(require_perm("memory.read"))):
        return msql.memory_catalog(db)

    @app.post("/api/memory/sql")
    def mem_sql(body: SqlIn, ctx: RequestContext = Depends(require_perm("memory.read"))):
        return msql.memory_sql(db, ctx.org_id, body.sql, body.valid_at, body.known_at)

    @app.get("/api/memory/search")
    def mem_search(q: str, k: int = 5, known_at: str | None = None, ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            return {"lexical": search.search_text(c, ctx.org_id, q, min(k, 20), known_at=known_at),
                    "semantic": search.semantic_search(c, ctx.org_id, q, min(k, 20), known_at=known_at),
                    "episodes": search.recall_cases(c, ctx.org_id, q, 3)}

    @app.get("/api/memory/snapshots/{sha}")
    def snapshot(sha: str, ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            r = c.execute("SELECT * FROM world_snapshot WHERE org_id=? AND sha256=?", (ctx.org_id, sha)).fetchone()
        if not r:
            raise HTTPException(404, "snapshot not found")
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json"))
        return d

    @app.get("/api/memory/quarantine")
    def quarantine(ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            rows = c.execute("SELECT q.id, q.snapshot_sha, q.reason, q.matched, q.created_at, s.source_key, s.trust_tier, "
                             "s.payload_json, (SELECT t.text FROM world_text_chunk t WHERE t.org_id=q.org_id AND t.snapshot_sha=q.snapshot_sha LIMIT 1) AS text "
                             "FROM world_quarantine q JOIN world_snapshot s ON s.org_id=q.org_id AND s.sha256=q.snapshot_sha "
                             "WHERE q.org_id=? ORDER BY q.created_at DESC", (ctx.org_id,)).fetchall()
        # Shown strictly as data (C3): the UI renders it inside a quote block, never interprets it.
        return [{**{k: v for k, v in dict(r).items() if k != "payload_json"}, "payload": json.loads(r["payload_json"])} for r in rows]

    @app.get("/api/memory/neighbors/{entity_id}")
    def neighbors(entity_id: str, depth: int = 2, ctx: RequestContext = Depends(require_perm("memory.read"))):
        return msql.memory_neighbors(db, ctx.org_id, entity_id, depth)

    @app.get("/api/memory/self")
    def self_memory(ctx: RequestContext = Depends(require_perm("memory.read"))):
        with db.read() as c:
            return {"gaps": [dict(r) for r in c.execute("SELECT * FROM self_gap WHERE org_id=?", (ctx.org_id,))],
                    "capabilities": [dict(r) for r in c.execute("SELECT * FROM self_capability WHERE org_id=?", (ctx.org_id,))]}

    # ---------- receipts ----------
    @app.get("/api/receipts")
    def receipts(ctx: RequestContext = Depends(require_perm("receipts.read"))):
        with db.read() as c:
            rows = c.execute("SELECT id, case_id, receipt_hash, created_at FROM decision_receipt WHERE org_id=? ORDER BY created_at DESC",
                             (ctx.org_id,)).fetchall()
        return [dict(r) for r in rows]

    def _load_receipt(rid: str, ctx: RequestContext) -> dict:
        with db.read() as c:
            r = c.execute("SELECT blob_sha FROM decision_receipt WHERE id=? AND org_id=?", (rid, ctx.org_id)).fetchone()
        if not r:
            raise HTTPException(404, "receipt not found")
        return json.loads(db.blobs.get(r["blob_sha"]))

    @app.get("/api/receipts/{rid}")
    def get_receipt(rid: str, ctx: RequestContext = Depends(require_perm("receipts.read"))):
        return _load_receipt(rid, ctx)

    @app.post("/api/receipts/{rid}/verify")
    def verify_stored(rid: str, ctx: RequestContext = Depends(require_perm("receipts.read"))):
        return verify_receipt(_load_receipt(rid, ctx))

    @app.post("/api/receipts/{rid}/tamper-simulation")
    def tamper(rid: str, ctx: RequestContext = Depends(require_perm("receipts.read"))):
        """Edits a COPY (capture amount in the first snapshot) to show verification failing. Stored data is untouched."""
        r = _load_receipt(rid, ctx)
        for snap in r["snapshots"]:
            p = json.loads(snap["payload_json"])
            if "amount_minor" in p:
                p["amount_minor"] = p["amount_minor"] * 10
                snap["payload_json"] = json.dumps(p, sort_keys=True, separators=(",", ":"))
                break
        return {"original": verify_receipt(_load_receipt(rid, ctx)), "tampered": verify_receipt(r),
                "change": "capture amount multiplied by 10 in a copy"}

    @app.post("/api/receipts/verify")
    def verify_uploaded(receipt: dict, ctx: RequestContext = Depends(require_perm("receipts.read"))):
        return verify_receipt(receipt)

    from .routes_ext import register as register_ext
    register_ext(app, db, s, get_ctx, require_perm)
    return app


def app_factory() -> FastAPI:  # uvicorn --factory manthan_api.api.app:app_factory
    return create_app()


_ = secrets  # keep import for tooling that scans for token helpers
