"""
End-to-end validation of a DEPLOYED (or local) NeuroCare API plus its Supabase project, with FICTIONAL accounts only.

It signs in as two fictional patients (A, B) and one fictional clinician, then checks, in order: service health, CORS, public
refusals, login, patient creation, record isolation, a real assessment (every agent of the assessment), server-controlled results (direct
database writes are refused, reads still work), chat, monitoring, a report upload, and the clinician approval path.
It WRITES rows for the fictional patients it creates (and one more assessment each run) (names start with "VALIDATION-"). Use accounts made for this test; never real people.

    export API_BASE=https://YOUR-SERVICE.onrender.com/api/v1
    export SUPABASE_URL=https://YOUR-PROJECT.supabase.co            # public value
    export SUPABASE_PUBLISHABLE_KEY=...                              # public key, never the secret key
    export SITE_ORIGIN=https://YOUR-SITE.netlify.app
    export VAL_PATIENT_A_EMAIL=... VAL_PATIENT_A_PASSWORD=...        # fictional patient account A
    export VAL_PATIENT_B_EMAIL=... VAL_PATIENT_B_PASSWORD=...        # fictional patient account B
    export VAL_CLINICIAN_EMAIL=... VAL_CLINICIAN_PASSWORD=...        # fictional clinician account
    python scripts/live_validation.py [--signup-check] [--timeout 90]

Passwords are read from the environment only and are never printed. Every step prints PASS, FAIL or NOT TESTED (with the reason).
Exit code 0 only if nothing FAILED; NOT TESTED steps are listed at the end and are NOT passes.
Needs: pip install requests
"""
import argparse
import json
import os
import sys
import time
import uuid

import requests

ap = argparse.ArgumentParser()
ap.add_argument("--timeout", type=int, default=90)
ap.add_argument("--signup-check", action="store_true",
                help="also sign up a throw-away fictional address and check it cannot sign in before it confirms its email (creates an auth user)")
args = ap.parse_args()

BASE = os.environ.get("API_BASE", "").rstrip("/")
ROOT = BASE.rsplit("/api/", 1)[0] if "/api/" in BASE else BASE
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
ORIGIN = os.environ.get("SITE_ORIGIN", "")
T = args.timeout
# The agents one assessment runs (backend/app/agents). The patient copilot answers chat and is checked through the chat step.
AGENTS = ("data_intake_agent", "emergency_escalation_agent", "neuro_diagnostic_agent", "signal_analysis_agent", "longitudinal_agent",
          "medication_safety_agent", "knowledge_agent", "risk_stratification_agent", "personalization_agent")

results: list[tuple[str, str, str]] = []


def step(name, ok, detail="", untested=False):
    status = "NOT TESTED" if untested else ("PASS" if ok else "FAIL")
    results.append((status, name, detail))
    print(f"{status:10} {name}" + (f"   [{detail}]" if detail and status != "PASS" else ""))
    return status == "PASS"


def req(method, url, token=None, **kw):
    headers = kw.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        return requests.request(method, url, headers=headers, timeout=T, **kw)
    except requests.RequestException as exc:
        return type("R", (), {"status_code": 0, "text": type(exc).__name__, "json": lambda self: {}, "headers": {}})()


def api(method, path, token=None, **kw):
    return req(method, f"{BASE}{path}", token, **kw)


def rest(method, table_query, token, **kw):
    headers = {"apikey": KEY, "Prefer": "return=representation", **kw.pop("headers", {})}
    return req(method, f"{SB}/rest/v1/{table_query}", token, headers=headers, **kw)


def j(r):
    try:
        return r.json()
    except Exception:
        return {}


missing = [n for n in ("API_BASE", "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SITE_ORIGIN", "VAL_PATIENT_A_EMAIL", "VAL_PATIENT_A_PASSWORD",
                       "VAL_PATIENT_B_EMAIL", "VAL_PATIENT_B_PASSWORD", "VAL_CLINICIAN_EMAIL", "VAL_CLINICIAN_PASSWORD") if not os.environ.get(n)]
if missing:
    print("Set these environment variables first (names only shown):", ", ".join(missing))
    sys.exit(2)

# 1. service health -------------------------------------------------------------------------------------------------
t0 = time.time()
r = req("GET", f"{ROOT}/health")
step("service answers /health", r.status_code == 200, f"HTTP {r.status_code}")
step("first answer within the cold-start allowance", time.time() - t0 < T, f"{time.time() - t0:.0f}s")
r = req("GET", f"{ROOT}/ready")
step("/ready: the service can reach Supabase Auth (a local stand-in has no health route, so this one fails locally)", r.status_code == 200, f"HTTP {r.status_code}")
r = req("GET", f"{ROOT}/version")
step("/version answers", r.status_code == 200, f"HTTP {r.status_code}")

# 2. CORS and public refusals ----------------------------------------------------------------------------------------
r = req("OPTIONS", f"{BASE}/auth/login", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"})
step("CORS allows the Netlify origin", r.headers.get("access-control-allow-origin") == ORIGIN, r.headers.get("access-control-allow-origin", "none"))
r = req("OPTIONS", f"{BASE}/auth/login", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
step("CORS refuses another origin", r.headers.get("access-control-allow-origin") in (None, ""), r.headers.get("access-control-allow-origin", ""))
step("patients list refuses an anonymous caller", api("GET", "/patients").status_code in (401, 403))
step("pending approvals refuse an anonymous caller", api("GET", "/alerts/actions/pending").status_code in (401, 403))
anon = req("GET", f"{SB}/rest/v1/patients?select=id", headers={"apikey": KEY})
step("database API: anonymous caller sees no patients", anon.status_code in (401, 403) or j(anon) == [], f"HTTP {anon.status_code}")

# 3. sign in ----------------------------------------------------------------------------------------------------------
def login(prefix):
    r = api("POST", "/auth/login", json={"email": os.environ[f"{prefix}_EMAIL"], "password": os.environ[f"{prefix}_PASSWORD"]})
    return (j(r).get("access_token"), j(r).get("role"), r.status_code)

tokA, roleA, sA = login("VAL_PATIENT_A")
tokB, roleB, sB = login("VAL_PATIENT_B")
tokC, roleC, sC = login("VAL_CLINICIAN")
step("patient A signs in", bool(tokA) and roleA == "patient", f"HTTP {sA}, role {roleA}")
step("patient B signs in", bool(tokB) and roleB == "patient", f"HTTP {sB}, role {roleB}")
step("clinician signs in", bool(tokC) and roleC == "clinician", f"HTTP {sC}, role {roleC}")
step("wrong password is refused", api("POST", "/auth/login", json={"email": os.environ["VAL_PATIENT_A_EMAIL"], "password": "definitely-wrong-" + uuid.uuid4().hex}).status_code == 401)
if not (tokA and tokB and tokC):
    print("\nCannot continue without all three sessions.")
    sys.exit(1)

if args.signup_check:
    probe = f"validation-{uuid.uuid4().hex[:10]}@example.com"
    pw = "Validation-" + uuid.uuid4().hex
    s = api("POST", "/auth/signup", json={"email": probe, "password": pw, "full_name": "VALIDATION-Unconfirmed", "role": "patient"})
    login_try = api("POST", "/auth/login", json={"email": probe, "password": pw})
    step("a new sign-up cannot sign in before confirming its email", s.status_code in (200, 201, 202) and login_try.status_code in (400, 401, 403),
         f"signup HTTP {s.status_code}, login HTTP {login_try.status_code}")
else:
    step("sign-up with email confirmation", False, "run with --signup-check (creates one throw-away fictional auth user)", untested=True)

# 4. patient creation and isolation -----------------------------------------------------------------------------------
mk = lambda tok, who: api("POST", "/patients", tok, json={"full_name": f"VALIDATION-{who}", "age": 61, "sex": "female", "conditions": []})
pa, pb = mk(tokA, "A"), mk(tokB, "B")
step("patient A creates their record", pa.status_code in (200, 201) and "id" in j(pa), f"HTTP {pa.status_code}")
step("patient B creates their record", pb.status_code in (200, 201) and "id" in j(pb), f"HTTP {pb.status_code}")
if "id" not in j(pa) or "id" not in j(pb):
    sys.exit(1)
PA, PB = j(pa)["id"], j(pb)["id"]
step("patient A cannot open B's record", api("GET", f"/patients/{PB}", tokA).status_code in (403, 404))
step("patient B cannot open A's record", api("GET", f"/patients/{PA}", tokB).status_code in (403, 404))
lst = j(api("GET", "/patients", tokA))
ids = {p.get("id") for p in lst} if isinstance(lst, list) else set()
step("patient A's list holds their record and not B's", PA in ids and PB not in ids)
step("clinician cannot open an unassigned patient", api("GET", f"/patients/{PA}", tokC).status_code in (403, 404))
direct = j(rest("GET", f"patients?id=eq.{PB}&select=id", tokA))
step("database API: patient A cannot read B's row", direct == [], f"{len(direct) if isinstance(direct, list) else direct}")

# 5. assessment: server-controlled result and every agent of the assessment -------------------------------------------------------
body = {"trigger_reason": "manual_check_in", "observations": {"symptoms": [{"name": "resting tremor", "severity": "moderate"}], "medication_logs": [],
                                                              "wearable": {"gait_speed_m_s": 0.9}, "vitals": {}, "caregiver_notes": None}}
w = api("POST", f"/workflows/neurological-assessment/{PA}", tokA, json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
step("patient A runs an assessment", w.status_code in (200, 201), f"HTTP {w.status_code}")
wf = j(w)
WID = wf.get("workflow_id")
step("the assessment was stored (persisted)", wf.get("persisted") is True, f"persisted={wf.get('persisted')}")
step("no agent failed, timed out or ran degraded", not wf.get("failed_agents") and not wf.get("timed_out_agents") and not wf.get("degraded"),
     f"failed={wf.get('failed_agents')} timed_out={wf.get('timed_out_agents')} degraded={wf.get('degraded')}")
ev = j(api("GET", f"/patients/{PA}/agent-events", tokA))
logged = {e.get("agent_name") for e in ev} if isinstance(ev, list) else set()
absent = [a for a in AGENTS if a not in logged]
step("every agent of the assessment was logged", not absent, "not logged: " + ", ".join(absent))
step("the assessment can be read back", bool(WID) and api("GET", f"/workflows/{WID}", tokA).status_code == 200, f"id {WID}")
step("patient B cannot read A's assessment", bool(WID) and api("GET", f"/workflows/{WID}", tokB).status_code in (403, 404))

# 6. direct database writes are refused (the Phase 12 promise) ---------------------------------------------------------
before = j(rest("GET", f"workflows?patient_id=eq.{PA}&select=id,result_json", tokA))
step("reads through the database API still work for the owner", isinstance(before, list) and len(before) >= 1, f"{len(before) if isinstance(before, list) else before}")
forge = {
    "forge a result row": ("POST", "workflows", {"patient_id": PA, "status": "completed", "trigger_reason": "x", "result_json": {"forged": True}}),
    "forge a risk alert": ("POST", "alerts", {"patient_id": PA, "severity": "low", "reason": "forged", "evidence_json": []}),
    "forge an audit entry": ("POST", "audit_events", {"patient_id": PA, "event": "forged", "detail_json": {}}),
    "forge an agent log entry": ("POST", "agent_event_log", {"patient_id": PA, "agent_name": "forged", "status": "ok", "confidence": 1, "result_json": {}}),
    "forge an assistant reply": ("POST", "chat_messages", {"patient_id": PA, "role": "assistant", "content": "forged"}),
    "forge a symptom assessment": ("POST", "symptom_assessments", {"patient_id": PA, "free_text": "forged", "extracted_json": {}}),
}
for label, (m, table, payload) in forge.items():
    r = rest(m, table, tokA, json=payload)
    step(f"patient cannot {label} through the database API", r.status_code in (401, 403), f"HTTP {r.status_code}")
after = j(rest("GET", f"workflows?patient_id=eq.{PA}&select=id,result_json", tokA))
step("a stored result cannot be edited through the database API", not any("forged" in json.dumps(x.get("result_json", {})) for x in after) if isinstance(after, list) else False)
if WID:
    rest("PATCH", f"workflows?id=eq.{WID}", tokA, json={"result_json": {"forged": True}})
    again = j(rest("GET", f"workflows?id=eq.{WID}&select=result_json", tokA))
    step("a stored result is unchanged after an edit attempt", isinstance(again, list) and bool(again) and "forged" not in json.dumps(again[0]))
sub = None
try:
    import base64
    sub = json.loads(base64.urlsafe_b64decode(tokA.split(".")[1] + "==")).get("sub")
except Exception:
    pass
if sub:
    rest("PATCH", f"profiles?id=eq.{sub}", tokA, json={"role": "clinician"})
    rest("PATCH", f"patients?id=eq.{PA}", tokA, json={"clinician_id": sub})
    role_now = j(api("POST", "/auth/login", json={"email": os.environ["VAL_PATIENT_A_EMAIL"], "password": os.environ["VAL_PATIENT_A_PASSWORD"]})).get("role")
    clin = j(rest("GET", f"patients?id=eq.{PA}&select=clinician_id", tokA))
    step("profile role cannot be changed through the database API", role_now == "patient", f"role now {role_now}")
    step("patient cannot become their own treating clinician", isinstance(clin, list) and clin and clin[0].get("clinician_id") != sub)
else:
    step("role and clinician self-promotion checks", False, "could not read the user id from the token", untested=True)

# 7. chat, monitoring, reports ----------------------------------------------------------------------------------------
c = api("POST", f"/patients/{PA}/chat", tokA, json={"message": "What does my last check-in show?"})
chat = j(c)
fallback = any("gemini_unavailable" in str(x) for x in chat.get("warnings", []))
step("chat answers from the stored assessment", c.status_code == 200 and chat.get("used_context") is True, f"HTTP {c.status_code}, warnings {chat.get('warnings')}")
step("chat used Gemini (not the raw-context fallback)", not fallback, "answer carries a gemini_unavailable warning; check GEMINI_API_KEY and quota")
step("patient B cannot use A's chat", api("POST", f"/patients/{PA}/chat", tokB, json={"message": "hello"}).status_code in (403, 404))
step("chat history is stored", api("GET", f"/patients/{PA}/chat/history", tokA).status_code == 200)
step("monitoring view answers", api("GET", f"/patients/{PA}/monitoring", tokA).status_code == 200)
up = api("POST", f"/patients/{PA}/reports/extract", tokA, data=b"Fictional lab report. Vitamin D 18 ng/mL. Fictional only.", headers={"Content-Type": "text/plain", "X-Filename": "VALIDATION-report.txt"})
step("a fictional report upload is handled (no server error)", up.status_code in (200, 201, 400, 415, 422), f"HTTP {up.status_code}")

# 8. clinician approval -----------------------------------------------------------------------------------------------
step("patient cannot list pending approvals", api("GET", "/alerts/actions/pending", tokA).status_code in (401, 403))
pend = api("GET", "/alerts/actions/pending", tokC)
step("clinician can list pending approvals", pend.status_code == 200, f"HTTP {pend.status_code}")
step("clinician approves an action on an assigned patient", False, untested=True,
     detail="needs a patient assigned to the validation clinician: create one as the clinician in the app, run an assessment, approve; see docs/LIVE_DB_MIGRATION_PLAN.md section 7")
actions = j(api("GET", f"/workflows/{WID}", tokA)).get("actions", []) if WID else []
actions = [a for a in actions if isinstance(a, dict) and a.get("id")]
if actions:
    aid = actions[0].get("id")
    step("patient cannot approve their own action", api("POST", f"/alerts/actions/{aid}/approve", tokA).status_code in (401, 403))
else:
    step("patient cannot approve their own action", False, "this assessment produced no action to try", untested=True)

# summary ------------------------------------------------------------------------------------------------------------
n = {k: sum(1 for s, *_ in results if s == k) for k in ("PASS", "FAIL", "NOT TESTED")}
print(f"\n{n['PASS']} passed, {n['FAIL']} failed, {n['NOT TESTED']} not tested")
for s, name, d in results:
    if s != "PASS":
        print(f"  {s}: {name}" + (f" [{d}]" if d else ""))
sys.exit(1 if n["FAIL"] else 0)
