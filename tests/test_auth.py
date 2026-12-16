import jwt

from manthan_api.auth import core as auth
from tests.conftest import SECRET, login

ANALYST = ("analyst@omniscient.local", "Analyst@Omni2026!")
ADMIN = ("admin@omniscient.local", "Admin@Omni2026!")
VIEWER = ("viewer@omniscient.local", "Viewer@Omni2026!")


def test_argon2id_hashing():
    h = auth.hash_password("correct horse battery")
    assert h.startswith("$argon2id$") and "m=65536,t=3,p=4" in h
    assert auth.verify_password(h, "correct horse battery") and not auth.verify_password(h, "nope")


def test_login_sets_cookies_and_me_works(seeded):
    client, _, _ = seeded
    t = login(client, *ANALYST)
    assert {"omni_access", "omni_refresh", "omni_csrf"} <= set(client.cookies.keys())
    claims = jwt.decode(t["access_token"], SECRET, algorithms=["HS256"])
    assert claims["org_id"] == "org_demo_001" and claims["role"] == "analyst" and claims["sid"] and claims["jti"]
    assert claims["exp"] - claims["iat"] == 1800
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["email"] == ANALYST[0]


def test_bad_password_and_unknown_user_same_error(seeded):
    client, _, _ = seeded
    a = client.post("/api/auth/login", json={"email": ANALYST[0], "password": "wrong-password"})
    b = client.post("/api/auth/login", json={"email": "ghost@x.com", "password": "wrong-password"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_lockout_after_repeated_failures(seeded):
    client, _, _ = seeded
    for _ in range(5):
        client.post("/api/auth/login", json={"email": VIEWER[0], "password": "bad-password-1"})
    r = client.post("/api/auth/login", json={"email": VIEWER[0], "password": VIEWER[1]})
    assert r.status_code == 429


def test_bearer_works_without_csrf_but_cookie_mutation_needs_csrf(seeded):
    client, _, _ = seeded
    t = login(client, *ANALYST)
    # cookie-authenticated mutation without header -> 403
    assert client.post("/api/memory/sql", json={"sql": "SELECT 1"}).status_code == 403
    ok = client.post("/api/memory/sql", json={"sql": "SELECT entity_id FROM world_v_payment"},
                     headers={"X-CSRF-Token": t["csrf_token"]})
    assert ok.status_code == 200
    client.cookies.clear()
    bearer = client.post("/api/memory/sql", json={"sql": "SELECT entity_id FROM world_v_payment"},
                         headers={"Authorization": f"Bearer {t['access_token']}"})
    assert bearer.status_code == 200


def test_refresh_rotation_and_reuse_detection(seeded):
    client, _, _ = seeded
    t = login(client, *ANALYST)
    old_refresh = client.cookies.get("omni_refresh")
    r = client.post("/api/auth/refresh", headers={"X-CSRF-Token": t["csrf_token"]})
    assert r.status_code == 200
    new_csrf = r.json()["csrf_token"]
    assert client.cookies.get("omni_refresh") != old_refresh
    # replay the OLD refresh token: session must be killed
    client.cookies.set("omni_refresh", old_refresh, path="/api/auth")
    r2 = client.post("/api/auth/refresh", headers={"X-CSRF-Token": new_csrf})
    assert r2.status_code == 401
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 401


def test_logout_revokes_session_immediately(seeded):
    client, _, _ = seeded
    t = login(client, *ANALYST)
    tok = t["access_token"]
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": t["csrf_token"]}).status_code == 200
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_expired_and_forged_tokens_rejected(seeded):
    client, _, settings = seeded
    forged = jwt.encode({"typ": "access", "sub": "usr_admin_001", "org_id": "org_demo_001", "jti": "x", "sid": "ses_x",
                         "iat": 1, "exp": 2}, SECRET, algorithm="HS256")
    wrong_key = jwt.encode({"typ": "access", "sub": "usr_admin_001", "org_id": "org_demo_001", "jti": "x", "sid": "s",
                            "iat": 1, "exp": 9999999999}, "another-key" * 5, algorithm="HS256")
    for tok in (forged, wrong_key):
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_refresh_token_cannot_be_used_as_access(seeded):
    client, _, _ = seeded
    login(client, *ANALYST)
    rt = client.cookies.get("omni_refresh")
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {rt}"}).status_code == 401


def test_rbac_enforced(seeded):
    client, _, _ = seeded
    login(client, *VIEWER)
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/cases").status_code == 200
    client.cookies.clear()
    login(client, *ADMIN)
    r = client.get("/api/admin/users")
    assert r.status_code == 200 and len(r.json()) == 5
    assert client.get("/api/admin/db-status").json()["audit_chain_ok"] is True


def test_register_creates_isolated_tenant(seeded):
    client, _, _ = seeded
    r = client.post("/api/auth/register", json={"email": "boss@other.io", "name": "Boss", "password": "a-long-password",
                                                 "org_name": "Other Co"})
    assert r.status_code == 200
    login(client, "boss@other.io", "a-long-password")
    assert client.get("/api/cases").json() == []  # sees none of the demo org's cases
    assert client.get("/api/receipts").json() == []
    assert client.post("/api/memory/sql", json={"sql": "SELECT * FROM world_v_payment"},
                       headers={"X-CSRF-Token": client.cookies.get("omni_csrf")}).json()["rows"] == []
    assert client.post("/api/auth/register", json={"email": "boss@other.io", "name": "x", "password": "a-long-password"}).status_code == 409
    assert client.post("/api/auth/register", json={"email": "s@o.io", "name": "x", "password": "short"}).status_code == 400
