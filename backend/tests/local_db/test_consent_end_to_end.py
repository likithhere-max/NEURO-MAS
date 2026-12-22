"""Consent, withdrawal and fixed templates on the real API process, real queries, real row-level security and the REAL Google
SDK, pointed at a local stand-in for Gemini that records every request. Nothing leaves the machine."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app.core.consent import CONSENT_TEXT_VERSION
from tests.local_db import stack as S
from tests.local_db.conftest import start_api

MARK = "MODELTEXT"
TEXT = "Kavya Fictional here. My left hand shakes when it is resting."


class FakeGemini:
    def __init__(self):
        self.requests, self.verifier, self.on_request = [], "good", None
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                kind = outer.kind(self.path, body)
                outer.requests.append((kind, json.dumps(body)))
                if outer.on_request:
                    outer.on_request(kind)
                if kind == "embedding":
                    return self.reply(400, {"error": {"code": 400, "message": "no embeddings here", "status": "INVALID_ARGUMENT"}})
                if kind == "verifier":
                    if outer.verifier == "error":
                        return self.reply(500, {"error": {"code": 500, "message": "x", "status": "INTERNAL"}})
                    if outer.verifier == "slow":
                        time.sleep(3)
                    text = ('{"suggested_status":"PASS","findings":[],"proposed_corrections":[],"limitations":[]}'
                            if outer.verifier != "malformed" else "not json")
                elif kind == "explanation":
                    ref = re.search(r"\[(P\d+)\] \"[^\"]*left hand", body["contents"][0]["parts"][0]["text"]).group(1)     # cites the right sentence
                    text = json.dumps({k: [{"text": "You described a left hand that shakes when it is resting.", "refs": [ref]}]
                                       for k in ("overview", "symptoms", "findings", "uncertainties", "clinician_summary")})
                elif kind == "recovery":
                    text = '{"mappings":[]}'
                elif kind == "extraction":
                    text = json.dumps({"symptoms": [{"name": "resting tremor", "status": "present", "laterality": "left",
                                                     "evidence_quote": "My left hand shakes when it is resting"}]})
                else:
                    schema = body["generationConfig"].get("responseSchema") or body["generationConfig"].get("responseJsonSchema")
                    text = json.dumps({k: f"{MARK} for a clinician to review, not a diagnosis." for k in schema["properties"]})
                self.reply(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}],
                                 "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2}})

            def reply(self, code, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    @staticmethod
    def kind(path, body):
        if "embed" in path.lower():
            return "embedding"
        system = json.dumps(body.get("systemInstruction") or {})
        if "independent verifier" in system:
            return "verifier"
        if "final explanation" in system:
            return "explanation"
        if "search step that found nothing" in system:
            return "recovery"
        props = (body.get("generationConfig", {}).get("responseSchema") or {}).get("properties", {})
        return "extraction" if "symptoms" in props else "chat" if "answer" in props else "summary"

    def kinds(self):
        return [k for k, _ in self.requests]

    def reset(self, verifier="good", on_request=None):
        self.requests.clear()
        self.verifier, self.on_request = verifier, on_request


@pytest.fixture(scope="module")
def w(local_stack):
    s, g = local_stack, FakeGemini()
    pat, doc = s.create_user("consent-pat@local.test", role="patient"), s.create_user("consent-doc@local.test", role="clinician")
    pid, nologin = str(uuid.uuid4()), str(uuid.uuid4())
    s.sql(f"insert into patients (id, full_name, user_id, clinician_id) values ('{pid}', 'Kavya Fictional', '{pat}', '{doc}'), "
          f"('{nologin}', 'Nolan Fictional', null, '{doc}')")
    proc, url, _ = start_api(s, GEMINI_API_KEY="local-fake", GOOGLE_GEMINI_BASE_URL=g.url, AI_VERIFIER_TIMEOUT_S="1.5")
    api = httpx.Client(base_url=url + "/api/v1", timeout=60, trust_env=False)
    h = {n: {"Authorization": f"Bearer {s.token(u, f'consent-{n}@local.test')}"} for n, u in (("pat", pat), ("doc", doc))}
    yield type("W", (), dict(s=s, g=g, api=api, h=h, pid=pid, nologin=nologin, pat=pat, doc=doc))
    api.close()
    proc.terminate()
    proc.wait(timeout=10)
    g.server.shutdown()


def choose(w, granted, who="pat", pid=None, **kw):
    return w.api.put(f"/patients/{pid or w.pid}/ai-consent", headers=w.h[who],
                     json={"granted": granted, **({"text_version": CONSENT_TEXT_VERSION} if granted else {}), **kw})


def assess(w, text=TEXT, who="pat", pid=None):
    r = w.api.post(f"/workflows/symptom-assessment/{pid or w.pid}", headers=w.h[who], json={"free_text": text})
    assert r.status_code == 200, r.text[:300]
    return r.json()


def stored(w, wid):
    return w.s.sql(f"select coalesce(string_agg(result_json::text, ' '), '') from agent_event_log where workflow_id='{wid}'") + \
        w.s.sql(f"select result_json::text from workflows where id='{wid}'")


def test_without_consent_nothing_is_sent_and_everything_still_works(w):
    choose(w, False)
    w.g.reset()
    b = assess(w)
    p = b["workflow"]["verification"]["presentation"]
    assert b["extraction_method"] == "built_in_reader" and p["reason"] == "skipped_no_consent" and p["conditions_to_consider"]
    chat = w.api.post(f"/patients/{w.pid}/chat", headers=w.h["pat"], json={"message": "What did it find?"}).json()
    assert chat["answer_source"] == "fixed_template" and "not a diagnosis" in chat["answer"]
    assert w.g.requests == []


def test_with_consent_all_kinds_are_sent_masked_and_reviewed_text_is_shown(w):
    assert choose(w, True).status_code == 200
    w.g.reset()
    b = assess(w)
    kinds = w.g.kinds()
    assert {"extraction", "embedding", "summary", "verifier", "explanation"} <= set(kinds) and kinds.index("verifier") < kinds.index("explanation")
    assert not any("Kavya" in body for _, body in w.g.requests)
    v = b["workflow"]["verification"]
    assert v["ai"]["status"] == "completed" and v["presentation"]["kind"] == "ai_synthesis" and MARK in json.dumps(b)
    chat = w.api.post(f"/patients/{w.pid}/chat", headers=w.h["pat"], json={"message": "What did it find?"}).json()
    assert "chat" in w.g.kinds() and chat["answer_source"] == "ai_unverified"


@pytest.mark.parametrize("verifier,status", [("error", "failed_model_error"), ("malformed", "failed_malformed"), ("slow", "failed_timeout")])
def test_failed_review_withholds_text_in_the_answer_and_in_the_database(w, verifier, status):
    assert choose(w, True).status_code == 200
    w.g.reset(verifier)
    b = assess(w)
    wid, v = b["workflow"]["workflow_id"], b["workflow"]["verification"]
    assert w.g.kinds().count("verifier") <= (6 if verifier == "error" else 1) and "explanation" not in w.g.kinds() and "summary" in w.g.kinds()       # summaries were written; an overloaded service is asked again (also the backup models) inside the time limit, nothing else is
    assert v["ai"]["status"] == status and v["presentation"]["kind"] == "fixed_template" and v["model_text_withheld"]
    assert MARK not in json.dumps(b) and MARK not in stored(w, wid)
    assert MARK not in w.api.get(f"/workflows/{wid}", headers=w.h["doc"]).text
    seen = w.api.get(f"/workflows/{wid}", headers=w.h["doc"]).json()["verification"]
    assert seen["presentation"]["reason"] == status and seen["ai"]["status"] == status       # the clinician sees what happened


def test_withdrawal_during_an_assessment_stops_later_requests(w):
    """The patient withdraws while the extraction request is being answered: nothing after it is sent."""
    assert choose(w, True).status_code == 200
    w.g.reset(on_request=lambda kind: choose(w, False) if kind == "extraction" else None)
    b = assess(w)
    assert w.g.kinds() == ["extraction"]
    assert b["workflow"]["verification"]["ai"]["status"] in ("skipped_no_consent", "skipped_consent_revoked")
    assert b["workflow"]["verification"]["presentation"] and MARK not in json.dumps(b)


def test_emergency_is_escalated_whatever_happens_to_the_review(w):
    for consented, verifier in ((False, "good"), (True, "error"), (True, "slow")):
        assert choose(w, consented).status_code == 200
        w.g.reset(verifier)
        wf = assess(w, "My face is drooping on one side and I can't speak properly.")["workflow"]
        assert wf["is_emergency"] and any(a["action_type"] == "emergency_escalation" for a in wf["proposed_actions"])
        assert wf["verification"]["presentation"]["emergency_message"]
        assert w.s.sql(f"select count(*) from alerts where workflow_id='{wf['workflow_id']}' and severity='critical'") != "0"


def test_who_can_consent(w):
    choose(w, False)
    assert choose(w, True, "doc").status_code == 403
    assert choose(w, True, "doc", patient_agreed_in_person=True).status_code == 403
    assert choose(w, True, "doc", w.nologin).status_code == 422
    assert choose(w, True, "doc", w.nologin, patient_agreed_in_person=True).status_code == 200
    got = w.api.get(f"/patients/{w.pid}/ai-consent", headers=w.h["doc"]).json()
    assert got["status"] == "not_granted" and got["enforced"] is True and got["text"]["version"] == CONSENT_TEXT_VERSION
    assert w.api.put(f"/patients/{w.pid}/ai-consent", headers=w.h["pat"], json={"granted": True}).status_code == 409


def test_a_flag_written_past_the_api_by_a_clinician_does_not_count(w):
    """Direct database API, as the treating clinician, naming themselves: stored, but the server does not accept it."""
    c = httpx.Client(base_url=w.s.url + "/rest/v1", headers={**w.h["doc"], "apikey": w.s.anon_key}, trust_env=False)
    r = c.patch(f"/patients?id=eq.{w.pid}", json={"external_ai_consent": True, "external_ai_consent_by": w.doc,
                                                  "external_ai_consent_at": "2026-12-22T10:00:00Z"})
    assert r.status_code < 300
    assert w.api.get(f"/patients/{w.pid}/ai-consent", headers=w.h["pat"]).json()["status"] == "needs_renewal"
    w.g.reset()
    assess(w)
    assert w.g.requests == []


@pytest.fixture(scope="module")
def prototype(w):
    """The same database behind two more servers set up like the hosted college prototype: AI on by default, and AI off."""
    common = dict(GEMINI_API_KEY="local-fake", GOOGLE_GEMINI_BASE_URL=w.g.url, AI_VERIFIER_TIMEOUT_S="1.5", REQUIRE_PATIENT_CONSENT="false",
                  PROTOTYPE_FICTIONAL_DATA_ONLY="true", AGENT_AI_SUMMARIES_ENABLED="false")
    servers = {name: start_api(w.s, **common, AI_PROCESSING_ENABLED=flag) for name, flag in (("on", "true"), ("off", "false"))}
    views = {}
    for name, (_, url, _) in servers.items():
        views[name] = type("V", (), {**w.__dict__, "api": httpx.Client(base_url=url + "/api/v1", timeout=60, trust_env=False)})
    yield views
    for name, (proc, _, _) in servers.items():
        views[name].api.close()
        proc.terminate()
        proc.wait(timeout=10)


def _new_patient(w):
    pid = str(uuid.uuid4())
    w.s.sql(f"insert into patients (id, full_name, user_id, clinician_id) values ('{pid}', 'Meera Fictional', null, '{w.doc}')")
    return pid


def test_prototype_policy_runs_ai_without_recording_a_consent(prototype):
    v = prototype["on"]
    pid = _new_patient(v)
    v.g.reset()
    b = assess(v, who="doc", pid=pid)
    assert "summary" not in v.g.kinds() and v.g.kinds().index("verifier") < v.g.kinds().index("explanation")
    p = b["workflow"]["verification"]["presentation"]
    assert p["kind"] == "ai_synthesis" and p["sections"]["overview"]
    got = v.api.get(f"/patients/{pid}/ai-consent", headers=v.h["doc"]).json()
    assert got["policy"] == "on_by_default" and got["ai_active"] and got["status"] == "not_granted" and got["recorded_at"] is None
    assert v.s.sql(f"select count(*) from patients where id='{pid}' and external_ai_consent_at is null and external_ai_consent is not true") == "1"
    wid = b["workflow"]["workflow_id"]                                  # what a clinician opens later is what was shown
    again = v.api.get(f"/workflows/{wid}", headers=v.h["doc"]).json()["verification"]
    assert again["presentation"] == p and again["recovery"] == b["workflow"]["verification"]["recovery"]


def test_prototype_opt_out_is_respected(prototype):
    v = prototype["on"]
    pid = _new_patient(v)
    assert choose(v, False, "doc", pid).status_code == 200
    v.g.reset()
    b = assess(v, who="doc", pid=pid)
    assert v.g.requests == [] and b["workflow"]["verification"]["ai"]["status"] == "skipped_opted_out"
    assert "turned off for this patient" in b["workflow"]["verification"]["presentation"]["ai_verification"]
    assert v.api.get(f"/patients/{pid}/ai-consent", headers=v.h["doc"]).json()["ai_active"] is False


def test_master_switch_off_sends_nothing_even_with_consent(prototype):
    v = prototype["off"]
    assert choose(v, True).status_code == 200
    v.g.reset()
    b = assess(v)
    chat = v.api.post(f"/patients/{v.pid}/chat", headers=v.h["pat"], json={"message": "What did it find?"}).json()
    assert v.g.requests == [] and b["workflow"]["verification"]["ai"]["status"] == "skipped_ai_off" and chat["answer_source"] == "fixed_template"
    assert v.api.get("/system/ai").json()["ai_processing_enabled"] is False


def test_optional_database_guard_stops_a_forged_consent():
    """migration_phase13 (prepared, not applied anywhere): the database itself refuses a consent naming someone else."""
    if S.missing_requirement():
        pytest.skip(f"local database tests need: {S.missing_requirement()}")
    st = S.LocalStack().start()
    try:
        pat, doc = st.create_user("a@local.test", role="patient"), st.create_user("b@local.test", role="clinician")
        pid = str(uuid.uuid4())
        st.sql(f"insert into patients (id, full_name, user_id, clinician_id) values ('{pid}', 'x', '{pat}', '{doc}')")
        as_ = lambda u, m: httpx.Client(base_url=st.url + "/rest/v1", trust_env=False, headers={
            "Authorization": f"Bearer {st.token(u, m)}", "apikey": st.anon_key, "Prefer": "return=representation"})
        forged = {"external_ai_consent": True, "external_ai_consent_by": pat, "external_ai_consent_at": "2026-12-22T10:00:00Z"}
        assert as_(doc, "b@local.test").patch(f"/patients?id=eq.{pid}", json=forged).status_code == 200      # today: possible
        st.sql(f"update patients set external_ai_consent=false where id='{pid}'")
        for _ in range(2):
            st.apply("migration_phase13_consent_guard")                                                       # rerunnable
        assert as_(doc, "b@local.test").patch(f"/patients?id=eq.{pid}", json=forged).status_code == 403
        ok = as_(pat, "a@local.test").patch(f"/patients?id=eq.{pid}", json={**forged, "external_ai_consent_by": doc})
        assert ok.status_code == 200 and ok.json()[0]["external_ai_consent_by"] == pat                        # the database says who
        assert as_(doc, "b@local.test").patch(f"/patients?id=eq.{pid}", json={"external_ai_consent": False}).status_code == 200
        new = as_(doc, "b@local.test").post("/patients", json={"full_name": "y", "clinician_id": doc, **forged})
        assert new.status_code == 201 and new.json()[0]["external_ai_consent"] is False
        st.apply("rollback_phase13_consent_guard")
        assert as_(doc, "b@local.test").patch(f"/patients?id=eq.{pid}", json=forged).status_code == 200
    finally:
        st.stop()
