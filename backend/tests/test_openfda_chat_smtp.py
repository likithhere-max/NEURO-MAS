"""openFDA label source (fake fetch), grounded chat citations, retrieval evaluation, and real SMTP delivery to a
local server."""
import asyncio

import pytest

from app.services import chat_assistant
from app.services.ddi import DDIChecker, DDIStatus
from app.services.knowledge_base import get_knowledge_base
from app.services.notification_dispatch import (ESCALATED, SENT, InMemoryNotificationStore, NotificationDispatcher,
                                                NotificationRecord, SmtpEmailProvider)
from app.services.openfda import OpenFDALabelSource, ingredient

LABELS = {"selegiline": {"set_id": "s1", "drug_interactions": ["Do not combine with meperidine. Other text."]},
          "meperidine": {"set_id": "s2"}, "levodopa": {"set_id": "s3", "drug_interactions": ["Iron salts."]}}


def test_openfda_reports_only_what_a_label_says():
    r = DDIChecker([OpenFDALabelSource(LABELS.get)]).check(["Meperidine 50 mg tablet", "Selegiline", "Levodopa", "Zzz"])
    status = {(p.drug_a, p.drug_b): p.status for p in r.pairs}
    assert status[("Meperidine 50 mg tablet", "Selegiline")] == DDIStatus.KNOWN_INTERACTION
    assert status[("Levodopa", "Selegiline")] == DDIStatus.COMBINATION_NOT_ASSESSED     # silence is not "safe"
    assert status[("Levodopa", "Zzz")] == DDIStatus.DRUG_NOT_RECOGNIZED
    assert ingredient("Levodopa 100 mg") == "levodopa"


def test_openfda_outage_is_a_failed_lookup():
    def down(_):
        raise OSError("offline")
    r = DDIChecker([OpenFDALabelSource(down)]).check(["a drug", "b drug"])
    assert r.pairs[0].status == DDIStatus.LOOKUP_FAILED and not r.complete


# Hand-written retrieval set: a software check of the retriever, NOT a clinical evaluation.
QUERIES = {
    "what is parkinson's disease": "NEURO-PD-002", "why do my hands show a resting tremor and rigidity": "NEURO-PD-002",
    "tell me about alzheimer": "NEURO-AD-003", "short term memory loss and word finding difficulty": "NEURO-AD-003",
    "what is epilepsy": "NEURO-EPI-001", "seizures with confusion afterwards": "NEURO-EPI-001",
    "throbbing headache with nausea and light sensitivity, is it migraine": "NEURO-MIG-011",
    "what is multiple sclerosis": "NEURO-MS-006", "drooping eyelids and double vision": "NEURO-MG-009",
    "electric shock like facial pain when chewing": "NEURO-TN-016", "fever with neck stiffness": "NEURO-MEN-015",
    "numbness and tingling in both feet with burning pain": "NEURO-PN-005",
    "ascending weakness and areflexia": "NEURO-GBS-010", "muscle fasciculations and atrophy": "NEURO-ALS-007",
    "chorea involuntary movements": "NEURO-HD-008", "essential tremor worse with caffeine": "NEURO-ET-014",
}


def test_retrieval_recall_at_2_and_no_answer_for_unrelated_questions():
    kb = get_knowledge_base()
    hits = sum(want in [d["disease_id"] for d in kb.retrieve_for_question(q)] for q, want in QUERIES.items())
    assert hits / len(QUERIES) >= 0.9, f"recall@2 {hits}/{len(QUERIES)}"
    for q in ("what should I do next?", "how do I cook rice", "what increased my risk"):
        assert kb.retrieve_for_question(q) == [], q


def test_chat_citations_come_from_stored_data_and_invented_links_are_removed(monkeypatch):
    monkeypatch.setattr(chat_assistant, "generate_structured", lambda *a, **k: chat_assistant._ChatAnswer(
        answer="Background: see https://made-up.example/paper for details."))
    r = asyncio.run(chat_assistant.answer_patient_question(
        question="what is parkinson's disease", history=[], context={"has_assessment": True, "model_text_allowed": True, "patient": {}}))
    assert "made-up.example" not in r["answer"] and "unverified_link_removed" in r["warnings"]
    assert r["citations"] and "ninds.nih.gov" in r["citations"][0]["source_url"]


@pytest.mark.parametrize("to,state", [("doc@example.test", SENT), ("", ESCALATED)])
def test_smtp_delivery_over_a_real_local_server(to, state):
    controller_mod = pytest.importorskip("aiosmtpd.controller")
    received, escalated = [], []

    class Handler:
        async def handle_DATA(self, server, session, envelope):
            received.append(envelope)
            return "250 OK"

    server = controller_mod.Controller(Handler(), hostname="127.0.0.1", port=8925)
    server.start()
    try:
        provider = SmtpEmailProvider("127.0.0.1", 8925, "alerts@neuro-mas.test", lambda ref: to, starttls=False)

        async def escalate(rec):
            escalated.append(rec.id)

        d = NotificationDispatcher(provider, InMemoryNotificationStore(), escalate=escalate)
        rec = NotificationRecord("a1:smtp", "a1", "wf1", "patient-secret", "smtp", "clinician_notification", "user-1")
        out = asyncio.run(d.dispatch(rec))
        assert out.state == state
        if state == SENT:
            body = received[0].content.decode()
            assert received[0].rcpt_tos == [to] and "wf1" in body and "patient-secret" not in body
            asyncio.run(d.dispatch(rec))
            assert len(received) == 1, "no duplicate send"
        else:
            assert escalated and not received
    finally:
        server.stop()
