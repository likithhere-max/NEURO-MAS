"""Deployment checks and security properties that must not regress."""
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from scripts import verify_deployment as V

BACKEND = Path(__file__).resolve().parents[1]
SHA = "a" * 40


def _calls(client):
    def make(method):
        def inner(path, headers):
            r = client.request(method, path, headers=headers)
            return r.status_code, (r.json() if "json" in r.headers.get("content-type", "") else None), r.headers
        return inner
    return make("GET"), make("OPTIONS")


def test_expected_route_list_is_current():
    assert json.loads(V.ROUTES.read_text(encoding="utf-8")) == V.local_routes()


def test_this_build_passes_the_deployment_check_and_an_old_one_does_not(monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", SHA)
    get, options = _calls(TestClient(app))
    expected = json.loads(V.ROUTES.read_text(encoding="utf-8"))
    good = V.checks(get, options, commit=SHA, origin="http://localhost:3000", expected=expected)
    assert [n for n, ok, _ in good if not ok and n != "other websites refused by CORS"] == []

    def old(path, headers):
        return (200, {"status": "ok"}, {}) if path == "/health" else (404, {"detail": "Not Found"}, {})
    bad = {n: ok for n, ok, _ in V.checks(old, old, commit=SHA, origin=None, expected=expected)}
    assert bad["health answers"] and not bad["deployed commit matches"] and not bad["route list matches"]


def test_no_wildcard_origin_by_default():
    assert "*" not in Settings.model_fields["cors_origins"].default


def test_logging_never_writes_exception_text():
    """Database, mail and model errors can quote patient data or addresses: log the class name only."""
    offenders = []
    for path in (BACKEND / "app").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for m in re.finditer(r"logger\.\w+\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)", source):
            call = m.group(0)
            if re.search(r"repr\((?:\w*exc|e)\)|%r[\"'],[^)]*\b\w*exc\b|,\s*(?:exc|e)\s*\)$", call):
                if "model_artifact_rejected" not in call:        # our own message about a file hash
                    offenders.append(f"{path.name}: {call[:90]}")
    assert offenders == []
