"""Post-launch hardening (2026-12-22): server-side logout and optional per-request session check. Supabase Auth is
replaced by a recorder; these tests check what this API does with its answers, not Supabase itself."""
import time

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.services.auth as auth_svc
from app.core import gotrue
from app.core.config import Settings
from app.main import app

client = TestClient(app)


class FakeAuth:
    def __init__(self):
        self.active, self.calls, self.down, self.signed_out = True, [], False, []

    def session_is_active(self, token):
        self.calls.append(token)
        if self.down:
            raise gotrue.AuthServiceError(503, "unreachable")
        return self.active

    def sign_out_session(self, token):
        if self.down:
            raise gotrue.AuthServiceError(503, "unreachable")
        self.signed_out.append(token)
        self.active = False


@pytest.fixture
def fake(monkeypatch):
    f = FakeAuth()
    monkeypatch.setattr(gotrue, "session_is_active", f.session_is_active)
    monkeypatch.setattr(gotrue, "sign_out_session", f.sign_out_session)
    auth_svc._session_cache.clear()
    return f


def settings(monkeypatch, **kw):
    s = Settings(_env_file=None, **kw)
    monkeypatch.setattr(auth_svc, "get_settings", lambda: s)
    import app.api.routes.auth as auth_routes
    monkeypatch.setattr(auth_routes, "get_settings", lambda: s)
    return s


def call(monkeypatch, token="tok-1"):
    """Run the real dependency with signature checking replaced by a stub (the session logic is what is tested)."""
    class K: key = "k"
    monkeypatch.setattr(auth_svc, "get_jwks_client", lambda: type("J", (), {"get_signing_key_from_jwt": lambda self, t: K()})())
    monkeypatch.setattr(jwt, "decode", lambda *a, **k: {"sub": "u1", "exp": time.time() + 3600})
    from fastapi.security import HTTPAuthorizationCredentials
    return auth_svc.get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))


def test_check_off_by_default_never_calls_auth_server(monkeypatch, fake):
    settings(monkeypatch)
    assert call(monkeypatch)["sub"] == "u1" and fake.calls == []


def test_active_session_passes_and_is_cached(monkeypatch, fake):
    settings(monkeypatch, verify_session_with_auth_server=True, session_check_ttl_seconds=30)
    call(monkeypatch); call(monkeypatch)
    assert len(fake.calls) == 1                       # second request answered from the cache


def test_signed_out_session_is_refused(monkeypatch, fake):
    settings(monkeypatch, verify_session_with_auth_server=True)
    fake.active = False
    with pytest.raises(HTTPException) as e:
        call(monkeypatch)
    assert e.value.status_code == 401


def test_auth_server_down_fails_closed_unless_recently_confirmed(monkeypatch, fake):
    settings(monkeypatch, verify_session_with_auth_server=True, session_check_ttl_seconds=30)
    call(monkeypatch, "tok-ok")                       # confirmed active, cached
    fake.down = True
    assert call(monkeypatch, "tok-ok")["sub"] == "u1"
    with pytest.raises(HTTPException) as e:
        call(monkeypatch, "tok-new")
    assert e.value.status_code == 503


def test_logout_ends_the_session_and_the_token_stops_working_at_once(monkeypatch, fake):
    settings(monkeypatch, verify_session_with_auth_server=True)
    app.dependency_overrides[auth_svc.get_current_user] = lambda: {"sub": "u1", "_access_token": "tok-1"}
    try:
        r = client.post("/api/v1/auth/logout")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json() == {"status": "signed_out", "server_session_ended": True,
                                                  "token_refused_immediately": True}
    assert fake.signed_out == ["tok-1"]
    with pytest.raises(HTTPException) as e:          # the same token, next request
        call(monkeypatch, "tok-1")
    assert e.value.status_code == 401


def test_logout_reports_honestly_when_the_server_session_could_not_be_ended(monkeypatch, fake):
    settings(monkeypatch)
    fake.down = True
    app.dependency_overrides[auth_svc.get_current_user] = lambda: {"sub": "u1", "_access_token": "tok-1"}
    try:
        r = client.post("/api/v1/auth/logout")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json()["server_session_ended"] is False
    assert r.json()["token_refused_immediately"] is False


def test_logout_needs_a_token():
    assert client.post("/api/v1/auth/logout").status_code in (401, 403)


def test_session_is_active_maps_auth_answers(monkeypatch):
    seen = {}

    def fake_call(method, path, token=None, **k):
        seen["c"] = (method, path)
        raise gotrue.AuthServiceError(seen["status"], "session_not_found")
    monkeypatch.setattr(gotrue, "_call", fake_call)
    seen["status"] = 403
    assert gotrue.session_is_active("t") is False and seen["c"] == ("GET", "/user")
    seen["status"] = 500
    with pytest.raises(gotrue.AuthServiceError):
        gotrue.session_is_active("t")
