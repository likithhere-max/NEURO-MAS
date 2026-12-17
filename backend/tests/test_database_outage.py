"""What the API says when the database is down or refuses: an error, never an empty-looking success."""
import httpx
import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.api.routes import alerts, caregivers, patients, research_models
from app.main import app
from app.services.auth import get_current_user

URLS = ["/api/v1/alerts", "/api/v1/patients/p1", "/api/v1/patients/p1/medications",
        "/api/v1/patients/p1/caregivers", "/api/v1/caregiver/patients/p1", "/api/v1/patients/p1/emergency-contacts"]


def _broken(error):
    class Broken:
        def __getattr__(self, name):
            def call(*a, **k):
                raise error
            return call
    return lambda *a, **k: Broken()


@pytest.fixture
def client(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}

    def use(error):
        for mod in (alerts, caregivers, patients, research_models):
            monkeypatch.setattr(mod, "get_authed_client", _broken(error))
        return TestClient(app, raise_server_exceptions=False)
    yield use
    app.dependency_overrides.clear()


@pytest.mark.parametrize("url", URLS)
def test_unreachable_database_is_503_without_details(client, url):
    r = client(httpx.ConnectError("secret-host.internal refused")).get(url, headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 503 and "secret-host" not in r.text
    assert r.headers.get("access-control-allow-origin"), "the browser must be able to read the error"


@pytest.mark.parametrize("code,expected", [("42501", 403), ("23505", 409), ("42P01", 503)])
def test_database_refusals_keep_their_meaning(client, code, expected):
    error = APIError({"code": code, "message": "internal text", "hint": None, "details": None})
    r = client(error).get("/api/v1/patients/p1/caregivers")
    assert r.status_code == expected and "internal text" not in r.text
