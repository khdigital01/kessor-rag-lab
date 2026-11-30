"""Local username/password accounts: sign-in, session cookie, CSRF, lockout, enumeration
resistance, forced password change, admin account management, session revocation."""
from __future__ import annotations

import httpx
import pytest
from support.live import API, PASSWORD, csrf, local_login, sso_enabled, unique

pytestmark = pytest.mark.security


def _post_login(username: str, password: str) -> httpx.Response:
    return httpx.post(f"{API}/api/v1/auth/local-login", json={"username": username, "password": password}, timeout=60)


def test_local_sign_in_sets_secure_session():
    c = local_login("manager.dev")
    flags = c.session_cookie_header.lower()
    assert "httponly" in flags and "samesite=lax" in flags and "path=/" in flags
    me = c.get("/api/v1/me").json()
    assert me["account_type"] == "local" and me["auth_method"] == "session" and me["user"]["username"] == "manager.dev"
    assert me["clearance"] == "confidential" and "knowledge_manager" in me["roles"]
    assert c.get("/api/v1/documents").status_code == 200


def test_csrf_required_for_local_sessions():
    c = local_login("manager.dev")
    body = {"name": unique("csrf-local")}
    assert c.post("/api/v1/knowledge-bases", json=body).status_code == 403
    assert c.post("/api/v1/knowledge-bases", json=body, headers=csrf(c)).status_code == 201


def test_logout_ends_session_without_identity_provider():
    c = local_login("support.dev")
    out = c.post("/api/v1/auth/logout", headers=csrf(c))
    assert out.status_code == 200 and out.json()["logout_url"].startswith("/login")
    assert c.get("/api/v1/me").status_code == 401


def test_wrong_password_and_unknown_user_look_identical():
    a = _post_login("reviewer.dev", "definitely-not-the-password")
    b = _post_login(unique("no-such-user"), "definitely-not-the-password")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "invalid_credentials"
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


def test_lockout_after_repeated_failures():
    victim = unique("ghost")  # works the same for existing and non-existing names
    codes = [_post_login(victim, f"wrong-password-{i:04d}").status_code for i in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


def test_login_rejects_form_posts():
    # Cross-site forms cannot send JSON without a CORS preflight (login CSRF protection).
    r = httpx.post(f"{API}/api/v1/auth/local-login", data={"username": "manager.dev", "password": PASSWORD}, timeout=30)
    assert r.status_code == 422


def test_open_redirect_blocked_after_local_login():
    for bad in ("//evil.example/x", "https://evil.example/", "\\\\evil.example"):
        c = local_login("support.dev", next_url=bad)
        assert c.login_response["next"] == "/dashboard"


def test_admin_creates_user_who_must_change_temporary_password():
    admin = local_login("admin.dev")
    username = unique("newuser").lower()
    r = admin.post("/api/v1/admin/users", headers=csrf(admin), json={
        "username": username, "display_name": "New Synthetic User", "roles": ["support_engineer"], "clearance": "internal"})
    assert r.status_code == 201, r.text
    temp = r.json()["temporary_password"]
    assert r.json()["account_type"] == "local" and r.json()["must_change_password"]
    u = local_login(username, temp)
    assert u.login_response["must_change_password"] is True
    assert u.get("/api/v1/me").json()["must_change_password"] is True
    blocked = u.get("/api/v1/documents")
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "password_change_required"
    weak = u.post("/api/v1/auth/change-password", headers=csrf(u), json={"current_password": temp, "new_password": "short"})
    assert weak.status_code == 422
    new_pw = "synthetic river lantern 2026"
    ok = u.post("/api/v1/auth/change-password", headers=csrf(u), json={"current_password": temp, "new_password": new_pw})
    assert ok.status_code == 200
    assert u.get("/api/v1/documents").status_code == 200  # same session continues
    assert _post_login(username, temp).status_code == 401
    assert _post_login(username, new_pw).status_code == 200


def test_password_reset_revokes_existing_sessions():
    admin = local_login("admin.dev")
    username = unique("resetme").lower()
    pw = "synthetic orchard compass 77"
    created = admin.post("/api/v1/admin/users", headers=csrf(admin), json={
        "username": username, "display_name": "Reset Synthetic", "roles": ["read_only_user"], "clearance": "public",
        "password": pw, "must_change_password": False}).json()
    victim = local_login(username, pw)
    assert victim.get("/api/v1/me").status_code == 200
    reset = admin.post(f"/api/v1/admin/users/{created['user_id']}/reset-password", headers=csrf(admin), json={})
    assert reset.status_code == 200 and reset.json()["temporary_password"]
    r = victim.get("/api/v1/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_revoked"


def test_only_administrators_manage_accounts():
    c = local_login("manager.dev")
    r = c.post("/api/v1/admin/users", headers=csrf(c), json={"username": unique("x"), "display_name": "x", "roles": ["read_only_user"]})
    assert r.status_code == 403


def test_admin_cannot_grant_clearance_above_own():
    admin = local_login("admin.dev")  # platform_admin with internal clearance
    r = admin.post("/api/v1/admin/users", headers=csrf(admin), json={
        "username": unique("toohigh"), "display_name": "x", "roles": ["read_only_user"], "clearance": "confidential"})
    assert r.status_code == 403


def test_disabled_account_cannot_sign_in():
    admin = local_login("admin.dev")
    username = unique("disabled").lower()
    pw = "synthetic harbor beacon 31"
    u = admin.post("/api/v1/admin/users", headers=csrf(admin), json={
        "username": username, "display_name": "Disabled Synthetic", "roles": ["read_only_user"], "clearance": "public",
        "password": pw, "must_change_password": False}).json()
    assert admin.patch(f"/api/v1/admin/users/{u['user_id']}", headers=csrf(admin), json={"is_active": False}).status_code == 200
    assert _post_login(username, pw).status_code == 401


def test_sso_endpoints_follow_feature_flag():
    r = httpx.get(f"{API}/api/v1/auth/login", follow_redirects=False, timeout=10)
    if sso_enabled():
        assert r.status_code == 302
    else:
        assert r.status_code == 404 and r.json()["error"]["code"] == "sso_disabled"
