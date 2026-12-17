"""The live-project checker, against a fake project (no network)."""
import httpx

from app.core.config import Settings
from scripts import check_live as C

S = Settings(_env_file=None, supabase_url="https://x.supabase.co", supabase_publishable_key="sb_publishable_p",
             supabase_secret_key="sb_secret_s")


def _project(leaky=(), missing=()):
    def request(method, url, **kw):
        assert method == "GET"                                   # the checker must never write
        if url.endswith("jwks.json"):
            return httpx.Response(200, json={"keys": [{"alg": "ES256"}]})
        if url.endswith("/auth/v1/settings"):
            return httpx.Response(200, json={"mailer_autoconfirm": False})
        table = url.rsplit("/", 1)[1]
        if table in missing:
            return httpx.Response(404, json={})
        visible = table in leaky or kw["headers"]["apikey"].startswith("sb_secret_")
        return httpx.Response(200, json=[{"id": "1"}] if visible else [])
    return request


def test_a_locked_down_project_passes():
    assert all(ok for _, ok, _ in C.supabase_checks(S, _project()))


def test_readable_and_missing_tables_fail_without_printing_rows():
    results = C.supabase_checks(S, _project(leaky=("patients",), missing=("caregiver_links",)))
    failed = {name: detail for name, ok, detail in results if not ok}
    assert failed == {"not signed in cannot read patients": "ROWS VISIBLE TO ANYONE",
                      "not signed in cannot read caregiver_links": "table missing (migration not applied?)"}
