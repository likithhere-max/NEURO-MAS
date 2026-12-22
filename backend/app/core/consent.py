"""When does a patient's record count as consent to external AI processing, and may it be processed? One place for both.

Owner decision, 22 Dec 2026 (option B): AI calls on patient data need the patient's own explicit consent.
That rule stays available (REQUIRE_PATIENT_CONSENT=true). The owner later chose AI on by default for the college prototype, which
holds invented patients only: see `processing_allowed`.

A record counts only if ALL of these hold; anything missing or unreadable is "no":
  * external_ai_consent is exactly true;
  * who recorded it and when are both stored;
  * if the patient has their own login, THEY recorded it (a clinician cannot consent for them);
    if they have none, a clinician may record what the patient said in person (the API asks for that confirmation);
  * it is not older than AI_CONSENT_VALID_FROM, when that is set (consent given under an earlier wording is asked again).
Signing up, signing in or accepting an account never sets any of these fields."""
from __future__ import annotations

from datetime import datetime, timezone

CONSENT_COLUMNS = "id,user_id,external_ai_consent,external_ai_consent_at,external_ai_consent_by"
CONSENT_TEXT_VERSION = "2026-12-22.2"
# The one source of the wording: the API returns it, the consent card shows it, the audit entry stores its version.
CONSENT_TEXT = {
    "version": CONSENT_TEXT_VERSION,
    "service": "Google Gemini, an AI service outside this application",
    "uses": [
        {"key": "symptom_extraction", "title": "Reading your symptoms", "text": "Everything you type about your symptoms, with your answers to the follow-up questions."},
        {"key": "search_embedding", "title": "Searching for matching conditions", "text": "The part of your text about current symptoms."},
        {"key": "agent_summaries", "title": "Writing summaries", "text": "Your results so far: symptoms, conditions being considered, scores and medicines."},
        {"key": "chat", "title": "Answering your chat questions", "text": "Your question, the last messages, your age, sex, known conditions and latest assessment."},
        {"key": "gap_recognition", "title": "Checking for missed symptoms", "text": "Sentences that the first reading did not understand."},
        {"key": "output_verification", "title": "Checking the result", "text": "Your sentences and the result, so that a second AI step can look for mistakes."},
        {"key": "ai_recovery", "title": "Helping a search that found nothing", "text": "Your sentences about current symptoms, to match them with words the knowledge base uses."},
        {"key": "ai_synthesis", "title": "Writing the final explanation", "text": "Your sentences and the checked result, to explain it in plain words."},
    ],
    "protection": "E-mail addresses, phone numbers, ID numbers, dates, street addresses and your own name are masked where they are recognised. "
                  "Other people's names, employers and places are not. This is not anonymous.",
    "without_consent": [
        "Nothing about you is sent to the AI service.",
        "Symptoms are read by a built-in phrase list. It knows fewer expressions and can miss things.",
        "Conditions are found by matching words, which misses more than the AI search is meant to.",
        "Summaries and chat answers use fixed sentences filled in from your record.",
        "The second AI check of the result does not run, and the final explanation uses fixed sentences.",
        "Emergency warnings work the same way.",
    ],
    "withdraw": "You can withdraw at any time. Nothing more is sent from then on. Text that was already sent cannot be called back.",
}


def _when(value) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def evaluate(row: dict | None) -> tuple[bool, str]:
    """(counts as consent, reason). Never raises."""
    from app.core.config import get_settings
    if not row or "external_ai_consent" not in row:
        return False, "not_recordable"
    if row.get("external_ai_consent") is not True:
        return False, "not_given"
    by, at = row.get("external_ai_consent_by"), _when(row.get("external_ai_consent_at"))
    if not by or at is None:
        return False, "record_incomplete"
    if row.get("user_id") and str(by) != str(row["user_id"]):
        return False, "not_recorded_by_the_patient"
    limit = str(getattr(get_settings(), "ai_consent_valid_from", "") or "")
    if limit:
        start = _when(limit)
        if start is None or at < start:          # an unreadable limit fails closed
            return False, "given_under_earlier_wording"
    return True, "granted"


def granted(row: dict | None) -> bool:
    return evaluate(row)[0]


def opted_out(row: dict | None) -> bool:
    """The record holds an explicit "no" (a withdrawal or refusal with a time), as opposed to never having been asked."""
    return bool(row) and row.get("external_ai_consent") is not True and bool(row.get("external_ai_consent_at"))


def processing_allowed(row: dict | None) -> bool:
    """May this patient's data go to the external AI now? The one question every caller asks.

    master switch off                    -> no
    REQUIRE_PATIENT_CONSENT=true         -> only with the patient's own valid consent (`evaluate`)
    REQUIRE_PATIENT_CONSENT=false        -> yes by policy (invented-data prototype), unless the record says no.
    The last case is a policy decision of the owner, never consent: nothing is written and no screen may call it consent."""
    from app.core.config import get_settings
    s = get_settings()
    if not s.ai_processing_enabled or not row:
        return False
    return granted(row) if s.require_patient_consent else not opted_out(row)
