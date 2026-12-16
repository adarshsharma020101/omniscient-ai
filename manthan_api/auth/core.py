"""First-party auth: Argon2id passwords, signed JWTs, server-side sessions with refresh rotation, RBAC."""
from __future__ import annotations

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from ..config import Settings
from ..db import audit
from ..db.core import Database
from ..util import iso, new_id, sha256_hex, utcnow

ROLES = ("admin", "lead", "analyst", "viewer", "presenter", "external_agent")

_READ = {"cases.read", "memory.read", "receipts.read", "channels.link"}
PERMS: dict[str, frozenset[str]] = {
    "admin": frozenset(_READ | {"users.manage", "db.admin", "demo.control", "intents.propose", "intents.decide", "evolution.run",
                                "evolution.promote", "killswitch.set", "models.manage", "foundry.manage", "mirror.demo", "actor.run"}),
    "lead": frozenset(_READ | {"intents.propose", "intents.decide", "evolution.run", "evolution.promote", "foundry.manage"}),
    "analyst": frozenset(_READ | {"intents.propose", "intents.decide"}),
    "viewer": frozenset(_READ),
    "presenter": frozenset(_READ | {"demo.control", "mirror.demo"}),
    "external_agent": frozenset({"memory.read"}),
}

_ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
# Verified against when the email is unknown so response time does not reveal which emails exist.
_DUMMY_HASH = _ph.hash("not-a-real-password")


class AuthError(Exception):
    def __init__(self, msg: str, status: int = 401) -> None:
        super().__init__(msg)
        self.status = status


@dataclass(frozen=True)
class RequestContext:
    org_id: str
    user_id: str
    role: str
    session_id: str
    email: str = ""

    def can(self, perm: str) -> bool:
        return perm in PERMS.get(self.role, frozenset())


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(stored: str, pw: str) -> bool:
    try:
        return _ph.verify(stored, pw)
    except (VerificationError, InvalidHashError):
        return False


def check_password_policy(pw: str) -> None:
    if len(pw) < 10:
        raise AuthError("Password must be at least 10 characters", 400)


# ---------------- JWT ----------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue_access(s: Settings, *, user_id: str, org_id: str, email: str, role: str, sid: str) -> str:
    now = _now()
    return jwt.encode({"typ": "access", "sub": user_id, "org_id": org_id, "email": email, "role": role,
                       "jti": new_id("at_"), "sid": sid, "iat": now,
                       "exp": now + timedelta(seconds=s.access_ttl_s)}, s.require_secret(), algorithm="HS256")


def issue_refresh(s: Settings, *, user_id: str, org_id: str, sid: str) -> tuple[str, str]:
    now = _now()
    jti = new_id("rt_")
    tok = jwt.encode({"typ": "refresh", "sub": user_id, "org_id": org_id, "jti": jti, "sid": sid, "iat": now,
                      "exp": now + timedelta(seconds=s.refresh_ttl_s)}, s.require_secret(), algorithm="HS256")
    return tok, jti


def decode(s: Settings, token: str, typ: str) -> dict:
    try:
        claims = jwt.decode(token, s.require_secret(), algorithms=["HS256"],
                            options={"require": ["exp", "iat", "sub", "jti", "sid"]})
    except jwt.ExpiredSignatureError:
        raise AuthError("Token expired") from None
    except jwt.PyJWTError:
        raise AuthError("Invalid token") from None
    if claims.get("typ") != typ:
        raise AuthError("Wrong token type")
    return claims


# ---------------- Sessions ----------------
def _create_session(conn: sqlite3.Connection, s: Settings, user_id: str, org_id: str, ip: str | None, ua: str | None) -> tuple[str, str, str]:
    sid = new_id("ses_")
    refresh, jti = issue_refresh(s, user_id=user_id, org_id=org_id, sid=sid)
    now = utcnow()
    conn.execute(
        "INSERT INTO sessions(id, org_id, user_id, refresh_jti_hash, created_at, last_used_at, expires_at, ip, user_agent) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (sid, org_id, user_id, sha256_hex(jti), now, now, iso(_now() + timedelta(seconds=s.refresh_ttl_s)), ip, ua))
    return sid, refresh, jti


def session_active(db: Database, sid: str) -> bool:
    with db.read() as c:
        r = c.execute("SELECT revoked_at, expires_at FROM sessions WHERE id=?", (sid,)).fetchone()
    return bool(r and r["revoked_at"] is None and r["expires_at"] > utcnow())


def revoke_session(db: Database, org_id: str, sid: str, reason: str = "logout", actor: str = "system") -> bool:
    def _do(c: sqlite3.Connection):
        n = c.execute("UPDATE sessions SET revoked_at=?, revoke_reason=? WHERE id=? AND org_id=? AND revoked_at IS NULL",
                      (utcnow(), reason, sid, org_id)).rowcount
        if n:
            audit.append(c, org_id, "user", actor, "auth.session_revoked", {"sid": sid, "reason": reason})
        return bool(n)
    return db.write(_do)


# ---------------- Flows ----------------
def _tokens(s: Settings, user: sqlite3.Row, org_id: str, role: str, sid: str, refresh: str) -> dict:
    return {"access": issue_access(s, user_id=user["id"], org_id=org_id, email=user["email"], role=role, sid=sid),
            "refresh": refresh, "csrf": secrets.token_urlsafe(32), "sid": sid,
            "user": {"id": user["id"], "email": user["email"], "name": user["name"], "org_id": org_id, "role": role}}


def login(db: Database, s: Settings, email: str, password: str, ip: str | None = None, ua: str | None = None) -> dict:
    email = email.strip().lower()
    window_start = iso(_now() - timedelta(seconds=s.lockout_window_s))
    with db.read() as c:
        fails = c.execute("SELECT count(*) FROM auth_audit WHERE email=? AND kind='login' AND ok=0 AND at>?",
                          (email, window_start)).fetchone()[0]
        user = c.execute("SELECT u.*, cr.password_hash FROM users u JOIN local_credentials cr ON cr.user_id=u.id "
                         "WHERE u.email=? AND u.disabled_at IS NULL", (email,)).fetchone()
        mem = c.execute("SELECT org_id, role FROM memberships WHERE user_id=? ORDER BY created_at LIMIT 1",
                        (user["id"],)).fetchone() if user else None

    def _log(ok: bool, user_id=None, org_id=None):
        db.write(lambda c: c.execute(
            "INSERT INTO auth_audit(id, org_id, user_id, email, kind, ok, ip, at) VALUES (?,?,?,?,?,?,?,?)",
            (new_id("aa_"), org_id, user_id, email, "login", int(ok), ip, utcnow())))

    if fails >= s.max_failed_logins:
        raise AuthError("Too many failed attempts. Try again later.", 429)
    good = verify_password(user["password_hash"] if user else _DUMMY_HASH, password)
    if not (user and mem and good):
        _log(False)
        raise AuthError("Invalid email or password")

    def _do(c: sqlite3.Connection):
        sid, refresh, _ = _create_session(c, s, user["id"], mem["org_id"], ip, ua)
        c.execute("INSERT INTO auth_audit(id, org_id, user_id, email, kind, ok, ip, at) VALUES (?,?,?,?,?,?,?,?)",
                  (new_id("aa_"), mem["org_id"], user["id"], email, "login", 1, ip, utcnow()))
        audit.append(c, mem["org_id"], "user", user["id"], "auth.login", {"sid": sid})
        return sid, refresh
    sid, refresh = db.write(_do)
    return _tokens(s, user, mem["org_id"], mem["role"], sid, refresh)


def refresh_tokens(db: Database, s: Settings, refresh_token: str) -> dict:
    claims = decode(s, refresh_token, "refresh")

    def _do(c: sqlite3.Connection):
        row = c.execute("SELECT * FROM sessions WHERE id=?", (claims["sid"],)).fetchone()
        if not row or row["revoked_at"] or row["expires_at"] <= utcnow():
            return None, "session inactive"
        if row["refresh_jti_hash"] != sha256_hex(claims["jti"]):
            # Reuse of an already-rotated refresh token: assume theft, kill the session.
            c.execute("UPDATE sessions SET revoked_at=?, revoke_reason='refresh_reuse' WHERE id=?", (utcnow(), row["id"]))
            audit.append(c, row["org_id"], "system", "auth", "auth.refresh_reuse_detected", {"sid": row["id"]})
            return None, "refresh token reuse detected"
        new_refresh, jti = issue_refresh(s, user_id=row["user_id"], org_id=row["org_id"], sid=row["id"])
        c.execute("UPDATE sessions SET refresh_jti_hash=?, last_used_at=? WHERE id=?", (sha256_hex(jti), utcnow(), row["id"]))
        user = c.execute("SELECT * FROM users WHERE id=? AND disabled_at IS NULL", (row["user_id"],)).fetchone()
        mem = c.execute("SELECT role FROM memberships WHERE org_id=? AND user_id=?", (row["org_id"], row["user_id"])).fetchone()
        return (user, mem["role"] if mem else None, new_refresh, row), None
    res, err = db.write(_do)
    if err or not res[0] or not res[1]:
        raise AuthError(err or "User no longer active")
    user, role, new_refresh, row = res
    return _tokens(s, user, row["org_id"], role, row["id"], new_refresh)


def register(db: Database, s: Settings, email: str, name: str, password: str, org_name: str) -> dict:
    if not s.allow_registration:
        raise AuthError("Registration is disabled", 403)
    email = email.strip().lower()
    if "@" not in email or len(email) > 254:
        raise AuthError("Invalid email", 400)
    check_password_policy(password)
    pw_hash = hash_password(password)

    def _do(c: sqlite3.Connection):
        if c.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise AuthError("Email already registered", 409)
        now, uid, oid = utcnow(), new_id("usr_"), new_id("org_")
        c.execute("INSERT INTO organizations(id, name, created_at) VALUES (?,?,?)", (oid, org_name.strip() or "My Org", now))
        c.execute("INSERT INTO users(id, email, name, created_at) VALUES (?,?,?,?)", (uid, email, name.strip() or email, now))
        c.execute("INSERT INTO memberships(id, org_id, user_id, role, created_at) VALUES (?,?,?,?,?)",
                  (new_id("mem_"), oid, uid, "admin", now))
        c.execute("INSERT INTO local_credentials(user_id, password_hash, updated_at) VALUES (?,?,?)", (uid, pw_hash, now))
        audit.append(c, oid, "user", uid, "auth.register", {"email": email})
        return uid, oid
    uid, oid = db.write(_do)
    return {"user_id": uid, "org_id": oid}


def create_user(db: Database, org_id: str, email: str, name: str, password: str, role: str, actor: str) -> str:
    if role not in ROLES:
        raise AuthError("Unknown role", 400)
    check_password_policy(password)
    pw_hash = hash_password(password)
    email = email.strip().lower()

    def _do(c: sqlite3.Connection):
        if c.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise AuthError("Email already registered", 409)
        now, uid = utcnow(), new_id("usr_")
        c.execute("INSERT INTO users(id, email, name, created_at) VALUES (?,?,?,?)", (uid, email, name, now))
        c.execute("INSERT INTO memberships(id, org_id, user_id, role, created_at) VALUES (?,?,?,?,?)",
                  (new_id("mem_"), org_id, uid, role, now))
        c.execute("INSERT INTO local_credentials(user_id, password_hash, updated_at) VALUES (?,?,?)", (uid, pw_hash, now))
        audit.append(c, org_id, "user", actor, "auth.user_created", {"user_id": uid, "role": role})
        return uid
    return db.write(_do)
