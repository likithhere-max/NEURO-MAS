"""
Read-only checks against a REAL Supabase project, using only its public URL and anon key: a caller who is not signed
in must see no rows. Skipped unless you set LIVE_SUPABASE_URL and LIVE_SUPABASE_ANON_KEY in your own shell.
"""
import os

import httpx
import pytest

URL, KEY = os.getenv("LIVE_SUPABASE_URL", ""), os.getenv("LIVE_SUPABASE_ANON_KEY", "")
pytestmark = pytest.mark.skipif(not (URL and KEY), reason="live database credentials not provided")
TABLES = ["profiles", "patients", "conditions", "allergies", "medications", "metric_readings", "observations",
          "workflows", "agent_event_log", "audit_events", "actions", "alerts", "symptom_assessments", "chat_messages",
          "notifications", "caregiver_links", "emergency_contacts"]


@pytest.mark.parametrize("table", TABLES)
def test_anonymous_caller_sees_no_rows(table):
    r = httpx.get(f"{URL}/rest/v1/{table}", params={"select": "*", "limit": "1"},
                  headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"}, timeout=20)
    assert r.status_code != 404, f"table {table} does not exist: apply its migration"
    assert r.status_code in (401, 403) or (r.status_code == 200 and r.json() == []), f"{table}: {r.status_code}"


def test_anonymous_caller_cannot_use_caregiver_functions():
    r = httpx.post(f"{URL}/rest/v1/rpc/caregiver_shared_data", json={"pid": "00000000-0000-0000-0000-000000000000"},
                   headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"}, timeout=20)
    assert r.status_code in (401, 403), r.status_code
