"""Password change and reset: who is allowed to set a new password, and what leaks."""
import time
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

import app.api.routes.auth as auth
from app.core import gotrue, ratelimit
from app.core.config import Settings
from app.main import app
from app.services.auth import get_current_user

client = TestClient(app)
NEW = "a-much-longer-password-1"


@pytest.fixture
def calls(monkeypatch):
    ratelimit.reset()
    log = []
    monkeypatch.setattr(gotrue, "set_password", lambda t, p: log.append(("set", t, p)))
    monkeypatch.setattr(gotrue, "sign_out_everywhere", lambda t: log.append(("signout", t)))
    monkeypatch.setattr(gotrue, "send_recovery_email", lambda e, r: log.append(("mail", e, r)))
    yield log
    app.dependency_overrides.clear()
    ratelimit.reset()


def _as(**claims):
    user = {"sub": "u1", "email": "p@example.com", "_access_token": "tok", **claims}
    app.dependency_overrides[get_current_user] = lambda: user


def _public(monkeypatch, user_id="u1", fail=False):
    pub = MagicMock()
    if fail:
        pub.auth.sign_in_with_password.side_effect = Exception("bad credentials")
    else:
        pub.auth.sign_in_with_password.return_value = MagicMock(
            user=MagicMock(id=user_id), session=MagicMock(access_token="fresh"))
    monkeypatch.setattr(auth, "new_public_client", lambda: pub)


def test_forgot_password_answers_the_same_for_any_address(calls, monkeypatch):
    first = client.post("/api/v1/auth/forgot-password", json={"email": "p@example.com"})

    def boom(email, redirect):
        raise gotrue.AuthServiceError(400, "user_not_found")
    monkeypatch.setattr(gotrue, "send_recovery_email", boom)
    second = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert (first.status_code, first.json()) == (202, second.json()) == (second.status_code, first.json())
    assert calls[0][2].endswith("/reset-password")


@pytest.mark.parametrize("amr", [
    None, [], [{"method": "password", "timestamp": time.time()}],
    [{"method": "recovery", "timestamp": time.time() - 3600}],
])
def test_reset_refuses_a_session_that_did_not_just_come_from_email(calls, amr):
    _as(amr=amr)
    assert client.post("/api/v1/auth/reset-password", json={"new_password": NEW}).status_code == 403
    assert calls == []


def test_reset_with_a_fresh_recovery_session_changes_password_and_ends_sessions(calls):
    _as(amr=[{"method": "otp", "timestamp": time.time() - 30}])
    r = client.post("/api/v1/auth/reset-password", json={"new_password": NEW})
    assert r.status_code == 200 and r.json()["other_sessions_ended"]
    assert calls == [("set", "tok", NEW), ("signout", "tok")]


def test_change_needs_the_current_password(calls, monkeypatch):
    _as()
    _public(monkeypatch, fail=True)
    r = client.post("/api/v1/auth/change-password", json={"current_password": "wrong", "new_password": NEW})
    assert r.status_code == 400 and calls == []


def test_change_uses_the_freshly_verified_session(calls, monkeypatch):
    _as()
    _public(monkeypatch)
    r = client.post("/api/v1/auth/change-password", json={"current_password": "old-one", "new_password": NEW})
    assert r.status_code == 200 and calls[0] == ("set", "fresh", NEW)


def test_change_refuses_another_account_short_and_unchanged_passwords(calls, monkeypatch):
    _as()
    _public(monkeypatch, user_id="someone-else")
    body = {"current_password": "old-one", "new_password": NEW}
    assert client.post("/api/v1/auth/change-password", json=body).status_code == 403
    assert client.post("/api/v1/auth/change-password", json={**body, "new_password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/change-password",
                       json={"current_password": NEW, "new_password": NEW}).status_code == 422
    assert calls == []


def test_password_routes_need_a_token():
    for path in ("reset-password", "change-password"):
        assert client.post(f"/api/v1/auth/{path}", json={"new_password": NEW}).status_code in (401, 403)


def test_gotrue_sends_the_publishable_key_only_and_hides_bodies(monkeypatch):
    seen = {}

    def fake(method, url, **kw):
        seen.update(method=method, url=url, **kw)
        return httpx.Response(422, json={"error_code": "weak_password", "msg": "p@example.com is weak"})
    monkeypatch.setattr(httpx, "request", fake)
    monkeypatch.setattr(gotrue, "get_settings", lambda: Settings(
        _env_file=None, supabase_url="https://x.supabase.co", supabase_publishable_key="pub",
        supabase_secret_key="SECRET"))
    with pytest.raises(gotrue.AuthServiceError) as err:
        gotrue.set_password("tok", NEW)
    assert err.value.code == "weak_password" and "example.com" not in str(err.value)
    assert seen["headers"]["apikey"] == "pub" and "SECRET" not in str(seen)
