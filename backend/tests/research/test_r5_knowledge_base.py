"""2026-12-22 research branch, Phase 5: knowledge-base review. Proposals stay out of the live knowledge base."""
import hashlib
import json

from app.core.config import Settings
from app.services import kb_integrity as ki
from app.services.knowledge_base import DATA_PATH, PROPOSALS_PATH, KnowledgeBaseService, apply_proposals, get_knowledge_base

PROPOSALS = json.loads(PROPOSALS_PATH.read_text())


def test_live_knowledge_base_is_unchanged_and_proposals_are_off_by_default():
    assert Settings.model_fields["kb_include_proposals"].default is False
    kb = get_knowledge_base()
    assert len(kb.diseases) == 16 and kb.get("NEURO-RE-017") is None
    assert "includes_unreviewed_proposals" not in kb.meta


def test_every_proposal_is_pending_review_and_sourced():
    assert PROPOSALS["_meta"]["review_status"] == "PENDING_CLINICIAN_REVIEW"
    for item in PROPOSALS["new_entries"] + PROPOSALS["amendments"]:
        assert item["review_status"] == "PENDING_CLINICIAN_REVIEW"
        assert item["source_urls"] and all(u.startswith("https://") for u in item["source_urls"])
        assert item.get("source_notes")


def test_no_unverified_identifier_is_presented_as_verified():
    for e in PROPOSALS["new_entries"]:
        assert e["orpha_code"] == "PENDING_VERIFICATION" and e["icd10_codes"] == ["PENDING_VERIFICATION"]


def test_proposed_entry_passes_the_structural_checks():
    merged = {"diseases": apply_proposals(json.loads(DATA_PATH.read_text())["diseases"], PROPOSALS)}
    bad = [i for i in ki.structural_issues(merged) if i["disease_id"] == "NEURO-RE-017"
           and i["kind"] in ("no_source_url", "invalid_or_non_https_url", "missing_or_unparseable_last_verified")]
    assert bad == []


def test_apply_proposals_does_not_modify_the_input():
    raw = json.loads(DATA_PATH.read_text())["diseases"]
    before = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    apply_proposals(raw, PROPOSALS)
    assert hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest() == before


def test_lay_focal_seizure_wording_reaches_epilepsy_only_with_the_amendment():
    # Audit finding: "my right hand keeps jerking" shared no word with the epilepsy entry; only "hand" matched tremor.
    live = [m["disease_id"] for m in KnowledgeBaseService().match_symptoms(["right hand keeps jerking"], 5)]
    assert "NEURO-EPI-001" not in live
    proposed = [m["disease_id"] for m in KnowledgeBaseService(proposals_path=PROPOSALS_PATH).match_symptoms(["right hand keeps jerking"], 5)]
    assert "NEURO-EPI-001" in proposed and "NEURO-RE-017" in proposed
