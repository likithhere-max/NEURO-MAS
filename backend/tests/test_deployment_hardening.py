"""Deployment preparation: production start-up guard, CORS patterns, server-controlled writes, readiness, config files."""
from __future__ import annotations

import json
import pathlib
import re
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core import server_writes
from app.core.config import Settings

ROOT = pathlib.Path(__file__).resolve().parents[2]
GOOD = dict(environment="production", supabase_url="https://x.supabase.co", supabase_publishable_key="pub",
            supabase_secret_key="sec", frontend_url="https://site.netlify.app", cors_origins=["https://site.netlify.app"])


def make(**kw):
    return Settings(_env_file=None, **{**GOOD, **kw})


# ---- production start-up guard ------------------------------------------------------------------------------------
def test_a_complete_production_configuration_starts():
    s = make()
    assert s.results_are_server_controlled is True


@pytest.mark.parametrize("missing", ["supabase_url", "supabase_publishable_key", "supabase_secret_key"])
def test_production_refuses_to_start_without_database_settings_and_names_only_the_variable(missing):
    with pytest.raises(ValueError) as err:
        make(**{missing: ""})
    text = str(err.value)
    assert missing.upper() in text and "sec" not in text.replace("SECRET", "")      # a name, never a value


@pytest.mark.parametrize("change,fragment", [
    ({"cors_origins": ["*"]}, "CORS_ORIGINS"),
    ({"cors_origins": ["https://site.netlify.app/"]}, "trailing slash"),     # starts, but no browser origin would ever match
    ({"cors_origins": ["https://site.netlify.app/app"]}, "trailing slash"),
    ({"cors_origins": ["http://site.example.com"]}, "https://"),
    ({"frontend_url": "http://localhost:3000"}, "FRONTEND_URL"),
    ({"server_controlled_results": False}, "SERVER_CONTROLLED_RESULTS"),
    ({"external_processing_mode": "unredacted"}, "unredacted"),
    ({"auto_confirm_email": True}, "AUTO_CONFIRM_EMAIL"),
])
def test_production_refuses_unsafe_settings(change, fragment):
    with pytest.raises(ValueError, match=re.escape(fragment)):
        make(**change)


@pytest.mark.parametrize("pattern", [r".*", r"^https://.*\.netlify\.app$", r"https://x\.netlify\.app$", r"^http://a\.app$",
                                     r"^https://.*$"])
def test_the_preview_origin_pattern_must_be_anchored_https_and_name_a_fixed_host(pattern):
    with pytest.raises(ValueError, match="CORS_ORIGIN_REGEX"):
        make(cors_origin_regex=pattern)


def test_a_narrow_preview_pattern_is_accepted_and_works_in_the_cors_layer():
    pattern = r"^https://deploy-preview-\d+--neuro-mas\.netlify\.app$"
    assert make(cors_origin_regex=pattern).cors_origin_regex == pattern
    assert re.match(pattern, "https://deploy-preview-12--neuro-mas.netlify.app")
    assert not re.match(pattern, "https://deploy-preview-12--neuro-mas.netlify.app.evil.com")
    assert not re.match(pattern, "https://deploy-preview-x--neuro-mas.netlify.app")


def test_development_is_not_affected_by_the_production_guard():
    s = Settings(_env_file=None)
    assert s.environment == "development" and s.results_are_server_controlled is False


# ---- server-controlled writes ---------------------------------------------------------------------------------------
class _User:
    """A user client whose patients table answers for one patient only."""
    def __init__(self, visible):
        self.visible = visible
        self.table = MagicMock(side_effect=self._table)

    def _table(self, name):
        q = MagicMock()
        q.select.return_value = q
        q.eq.side_effect = lambda col, val: type("R", (), {"execute": lambda _s: MagicMock(
            data=[{"id": val}] if val in self.visible else [])})()
        return q


def _enable(monkeypatch, on=True, admin=object):
    s = Settings(_env_file=None, server_controlled_results=on)
    monkeypatch.setattr(server_writes, "get_settings", lambda: s)
    sentinel = object()
    monkeypatch.setattr(server_writes.supabase_client, "get_supabase_admin_client", lambda: sentinel)
    return sentinel


def test_the_server_writer_is_the_users_own_client_when_the_feature_is_off(monkeypatch):
    _enable(monkeypatch, on=False)
    user = _User({"p1"})
    assert server_writes.server_writer(user, "anything") is user


def test_the_server_writer_needs_proof_of_access_first(monkeypatch):
    admin = _enable(monkeypatch)
    assert server_writes.server_writer(_User({"p1"}), "p1") is admin
    with pytest.raises(HTTPException) as err:
        server_writes.server_writer(_User({"p1"}), "someone-elses-patient")
    assert err.value.status_code == 404
    with pytest.raises(HTTPException):
        server_writes.server_writer(_User({"p1"}), "")


def test_a_missing_server_key_is_a_clear_503_not_a_leak(monkeypatch):
    _enable(monkeypatch)
    def boom():
        raise RuntimeError("Supabase is not configured. Check SUPABASE_URL and SUPABASE_SECRET_KEY in backend/.env.")
    monkeypatch.setattr(server_writes.supabase_client, "get_supabase_admin_client", boom)
    with pytest.raises(HTTPException) as err:
        server_writes.server_writer(_User({"p1"}), "p1")
    assert err.value.status_code == 503 and "SUPABASE" not in err.value.detail


def test_every_protected_table_write_in_the_routes_goes_through_the_server_writer():
    """A static guard: no route module may write a protected table with the user's own client."""
    protected = ("workflows", "agent_event_log", "audit_events", "symptom_assessments", "chat_messages", "actions", "alerts")
    clinician_updates = {("alerts.py", "update"), ("alerts.py", "alerts"), ("alerts.py", "actions")}   # clinician-only policies
    offenders = []
    for path in (ROOT / "backend" / "app" / "api" / "routes").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'(\w+)\.table\("(\w+)"\)\.(insert|upsert|delete)\(', text):
            client, table, _op = m.groups()
            if table in protected and client not in ("writer", "admin") and not client.endswith("server_writer"):
                offenders.append(f"{path.name}: {client}.table({table!r}).{_op}")
    assert not offenders, offenders
    chat = (ROOT / "backend" / "app" / "api" / "routes" / "chat.py").read_text(encoding="utf-8")
    assert 'server_writer(client, patient_id).table("chat_messages")' in chat


def test_the_audit_helper_carries_the_actor_when_the_server_writes():
    from app.core import audit
    rows = []
    class C:
        def table(self, name):
            return self
        def insert(self, row):
            rows.append(row); return self
        def execute(self):
            return self
    assert audit.record(C(), "p", "e", {}, actor_id="u1") and rows[0]["actor_id"] == "u1"
    audit.record(C(), "p", "e", {})
    assert "actor_id" not in rows[1]


# ---- readiness and CORS ---------------------------------------------------------------------------------------------
def test_ready_says_ready_or_not_ready_and_never_why(monkeypatch):
    import app.main as m
    client = TestClient(m.app)
    class Up:
        status_code = 200
    monkeypatch.setattr(m.httpx, "get", lambda *a, **k: Up())
    assert client.get("/ready").json() == {"status": "ready"}
    def down(*a, **k):
        raise m.httpx.ConnectError("db.internal.example: connection refused")
    monkeypatch.setattr(m.httpx, "get", down)
    r = client.get("/ready")
    assert r.status_code == 503 and r.json() == {"status": "not_ready"} and "internal" not in r.text


def test_health_stays_cheap_and_needs_no_database():
    import app.main as m
    assert TestClient(m.app).get("/health").json() == {"status": "ok"}


# ---- committed configuration files ------------------------------------------------------------------------------------
def test_render_blueprint_matches_the_application():
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "healthCheckPath: /health" in text and "autoDeploy: false" in text
    for var in ("SUPABASE_SECRET_KEY", "GEMINI_API_KEY", "CLINICIAN_INVITE_CODE", "CORS_ORIGINS", "FRONTEND_URL"):
        assert re.search(rf"key: {var}\s+sync: false", text), var                 # secrets are asked for, never stored
    assert "value: production" in text
    assert not re.search(r"(sb_secret_|AIza|eyJ)[A-Za-z0-9_\-]{10,}", text)
    settings_fields = set(Settings.model_fields)
    read_directly = {"LOG_LEVEL"}                                             # read by app/main.py from the environment
    for var in re.findall(r"key: ([A-Z_]+)", text):
        assert var in read_directly or var.lower() in settings_fields, f"render.yaml sets {var}, which the application does not read"


def test_the_container_runs_as_a_normal_user_and_binds_to_the_assigned_port():
    text = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER " in text and "USER root" not in text
    assert "--host 0.0.0.0" in text and "${PORT" in text


def test_env_example_lists_names_only():
    for path in (ROOT / "backend" / ".env.example", ROOT / "frontend" / ".env.local.example"):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                value = line.split("=", 1)[1].strip()
                assert not re.search(r"(sb_secret_|AIza|eyJ)[A-Za-z0-9_\-]{10,}|-----BEGIN", value), path.name


# ---- API reference pages (pre-deployment audit 2026-12-21) ---------------------------------------------------------
_DOCS_PROBE = """
from fastapi.testclient import TestClient
import app.main as m
c = TestClient(m.app)
print(",".join(str(c.get(p).status_code) for p in ("/docs", "/redoc", "/openapi.json")))
"""


@pytest.mark.parametrize("environment,expected", [("production", "404,404,404"), ("development", "200,200,200")])
def test_api_reference_pages_are_not_served_in_production(environment, expected):
    import os, subprocess, sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPABASE", "CORS", "FRONTEND", "ENVIRONMENT"))}
    env.update(ENVIRONMENT=environment, SUPABASE_URL="https://x.supabase.co", SUPABASE_PUBLISHABLE_KEY="pub",
               SUPABASE_SECRET_KEY="sec", FRONTEND_URL="https://site.netlify.app",
               CORS_ORIGINS='["https://site.netlify.app"]', LOG_LEVEL="ERROR")
    out = subprocess.run([sys.executable, "-c", _DOCS_PROBE], cwd=ROOT / "backend", env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip().splitlines()[-1] == expected
