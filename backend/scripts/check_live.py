"""
Check YOUR keys and project from YOUR computer. Read-only. Prints only PASS or FAIL, never a key or a row.

    cd backend
    python scripts/check_live.py              # Supabase checks (uses backend/.env)
    python scripts/check_live.py --gemini     # also calls Gemini twice with invented text (no patient data)

It cannot tell whether OLD keys still work: check that in the Supabase and Google dashboards.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.core.config import get_settings  # noqa: E402

PRIVATE_TABLES = ("profiles", "patients", "conditions", "medications", "observations", "metric_readings",
                  "alerts", "actions", "audit_events", "chat_messages", "caregiver_links", "emergency_contacts")


def supabase_checks(s, request=httpx.request) -> list[tuple[str, bool, str]]:
    base = s.supabase_url.rstrip("/")
    out = []

    def add(name, ok, detail=""):
        out.append((name, bool(ok), detail))

    add("keys are the new publishable and secret types",
        s.supabase_publishable_key.startswith("sb_publishable_") and s.supabase_secret_key.startswith("sb_secret_"))

    r = request("GET", f"{base}/auth/v1/.well-known/jwks.json", timeout=20)
    algs = [k.get("alg") for k in r.json().get("keys", [])] if r.status_code == 200 else []
    add("sign-in tokens use ES256 (this server accepts nothing else)", "ES256" in algs, f"found {algs}")

    pub = {"apikey": s.supabase_publishable_key}
    r = request("GET", f"{base}/auth/v1/settings", headers=pub, timeout=20)
    add("publishable key is accepted", r.status_code == 200, f"status {r.status_code}")
    if r.status_code == 200:
        add("e-mail confirmation is required for new accounts", r.json().get("mailer_autoconfirm") is False)

    secret = {"apikey": s.supabase_secret_key}
    r = request("GET", f"{base}/rest/v1/profiles", params={"select": "id", "limit": "1"}, headers=secret, timeout=20)
    add("secret key is accepted", r.status_code == 200, f"status {r.status_code}")

    for table in PRIVATE_TABLES:
        r = request("GET", f"{base}/rest/v1/{table}", params={"select": "*", "limit": "1"}, headers=pub, timeout=20)
        exists = r.status_code != 404
        hidden = r.status_code in (401, 403) or (r.status_code == 200 and r.json() == [])
        add(f"not signed in cannot read {table}", exists and hidden,
            "table missing (migration not applied?)" if not exists else "ROWS VISIBLE TO ANYONE" if r.status_code == 200
            else f"status {r.status_code}")
    return out


def gemini_checks(s) -> list[tuple[str, bool, str]]:
    """Real calls through the application's own code, with invented text. Sends nothing about any patient."""
    from app.ai import gemini_service
    from app.core import privacy
    from app.schemas.symptom_assessment import SymptomAssessmentIn
    from app.services.symptom_extraction import extract_symptom_profile

    results = []

    def run(name, call):
        try:
            results.append((name, bool(call()), "answer had an unexpected shape"))
        except Exception as exc:  # the message may echo request details: print the class only
            cause = exc.__cause__ or exc
            code = getattr(getattr(cause, "__cause__", cause), "code", None)
            results.append((name, False, type(cause).__name__ + (f" {code}" if isinstance(code, int) else "")))

    made_up = SymptomAssessmentIn(free_text="For two weeks my left hand has been shaking while I rest it.")
    with privacy.system_scope("live_check"):
        run(f"Gemini structured output with {s.gemini_default_model} (symptom extraction)",
            lambda: asyncio.run(extract_symptom_profile(made_up)).symptoms)
        run(f"Gemini embeddings with {s.gemini_embedding_model}",
            lambda: len(gemini_service.embed_text("resting tremor", task_hint="search query"))
            == s.gemini_embedding_dimensions)
    return results


def email_check(s, to: str) -> tuple[str, bool, str]:
    """Sends ONE generic test message, to the address you give, through the application's own SMTP code."""
    from app.services.notification_dispatch import SendRequest, SmtpEmailProvider

    if not (s.smtp_host and s.smtp_from):
        return ("SMTP accepted a test message", False, "SMTP_HOST and SMTP_FROM are not set")
    provider = SmtpEmailProvider(s.smtp_host, s.smtp_port, s.smtp_from, lambda ref: to, username=s.smtp_username,
                                 password=s.smtp_password, starttls=s.smtp_starttls)
    r = provider.send(SendRequest(f"check:{uuid.uuid4().hex}", "owner", "NEURO-MAS: test message",
                                  "This is a test of NEURO-MAS e-mail delivery. No action is needed."))
    return ("SMTP accepted a test message (now check the inbox and spam folder)", r.outcome == "sent", r.detail)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gemini", action="store_true")
    ap.add_argument("--email", metavar="YOUR_ADDRESS", help="send one test message to this address")
    a = ap.parse_args(argv)
    s = get_settings()
    if not (s.supabase_url and s.supabase_publishable_key and s.supabase_secret_key):
        print("FAIL Supabase settings are missing from backend/.env")
        return 1
    try:
        results = supabase_checks(s)
    except httpx.HTTPError as exc:
        results = [("Supabase is reachable", False, type(exc).__name__)]
    if a.gemini:
        results.extend(gemini_checks(s))
    if a.email:
        results.append(email_check(s, a.email))
    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok or not detail else f"   [{detail}]"))
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
