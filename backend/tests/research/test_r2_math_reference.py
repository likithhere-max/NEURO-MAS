"""2026-12-22 research branch, Phase 2: independent reference calculations for every score the corrected pipeline shows.

Expected values come from hand derivations (shown in comments) or from a second implementation (numpy, sets on the raw
JSON file), never from calling the function under test twice."""
import asyncio
import json
import math
import random
from pathlib import Path

import numpy as np
import pytest

import app.rag.knowledge_retriever as kr
from app.core.consensus import compute_evidence_consensus
from app.core.evidence import Direction, EvidenceType, HypothesisEvidence
from app.schemas.agent import AgentResult, AgentStatus
from app.services.knowledge_base import _tokenize, get_knowledge_base

DATA = Path(__file__).resolve().parents[2] / "data" / "diseases_curated.json"


# ============================================================================================== cosine similarity
def test_pgvector_score_is_cosine_similarity_reference():
    # match_knowledge_chunks returns 1 - (a <=> b), and <=> is cosine DISTANCE = 1 - cos. Reference with numpy.
    rng = np.random.default_rng(7)
    for _ in range(200):
        a, b = rng.normal(size=768), rng.normal(size=768)
        cos = a @ b / (np.linalg.norm(a) * np.linalg.norm(b))
        distance = 1 - cos
        assert 1 - distance == pytest.approx(cos, abs=1e-12)
        # with unit vectors (as stored) cos is the plain dot product
        ua, ub = a / np.linalg.norm(a), b / np.linalg.norm(b)
        assert ua @ ub == pytest.approx(cos, abs=1e-12)


@pytest.mark.parametrize("s,expected", [
    (0.80, 0.60),     # 0.8*0.75 = 0.6000000000000001 in floats -> 0.60, exactly the gate, as before
    (0.7999, 0.59),   # 0.599925 -> rounded DOWN: may no longer reach a gate meant for similarity >= 0.8
    (0.66, 0.49),     # 0.495 -> 0.49 (rounded down; the old round() also gave 0.49 by float error)
    (0.70, 0.52),     # 0.525 -> 0.52
    (1.20, 0.75), (-0.3, 0.0), (0.0, 0.0), (1.0, 0.75),
])
def test_legacy_gate_value_hand_cases(s, expected):
    assert kr.legacy_gate_value(s) == expected


def test_legacy_gate_value_never_exceeds_the_unrounded_product():
    rng = random.Random(3)
    for _ in range(5000):
        s = rng.uniform(-0.2, 1.2)
        exact = min(max(s, 0.0), 1.0) * 0.75
        v = kr.legacy_gate_value(s)
        assert v <= exact + 1e-9 and exact - v < 0.01 + 1e-9


# ============================================================================================== lexical score
def _reference_symptom_words(entry: dict) -> set[str]:
    words: set[str] = set()
    for s in entry.get("symptoms") or []:
        words |= _tokenize(str(s))
    return words


def test_lexical_score_equals_share_of_reported_words_found_reference():
    raw = {d["disease_id"]: d for d in json.loads(DATA.read_text())["diseases"]} if isinstance(json.loads(DATA.read_text()), dict) \
        else {d["disease_id"]: d for d in json.loads(DATA.read_text())}
    kb = get_knowledge_base()
    rng = random.Random(11)
    vocab = sorted(set().union(*(_reference_symptom_words(d) for d in raw.values())))
    for _ in range(300):
        q_words = rng.sample(vocab, rng.randint(1, 6)) + rng.sample(["xylophone", "quantum", "teapot"], rng.randint(0, 2))
        q = set(q_words)
        expected = {}
        for did, d in raw.items():
            overlap = q & _reference_symptom_words(d)
            if overlap:
                expected[did] = round(len(overlap) / len(q), 3)
        got = {m["disease_id"]: m["_match_score"] for m in kb.match_symptoms([" ".join(q_words)], top_k=100)}
        assert got == expected


def test_lexical_score_hand_case():
    # Q = {tremor, xylophone}: an entry listing "tremor" scores 1/2 = 0.5; the nonsense word lowers it, never raises it.
    kb = get_knowledge_base()
    scores = {m["disease_id"]: m["_match_score"] for m in kb.match_symptoms(["tremor xylophone"], top_k=100)}
    assert scores and set(scores.values()) == {0.5}


def test_lexical_index_no_longer_counts_red_flag_or_name_words():
    # Audit: the old index mixed names, red flags and descriptions into "symptom" overlap.
    kb = get_knowledge_base()
    for d in kb.diseases:
        assert kb.symptom_terms(d["disease_id"]) == _reference_symptom_words(d)


# ============================================================================================== retrieval decisions
def _rows(*pairs):
    return [{"disease_id": did, "preferred_name": name, "similarity": s} for did, name, s in pairs]


def _run(monkeypatch, rows, terms, known=(), top_k=5):
    def fake(query, k):
        return [{"disease_id": r["disease_id"], "preferred_name": r["preferred_name"], "icd10_codes": [], "red_flags": [],
                 "source_urls": [], "retrieval_score": round(r["similarity"], 3), "retrieval_method": "semantic_embedding"}
                for r in rows]
    monkeypatch.setattr(kr, "_semantic_search_sync", fake)
    return asyncio.run(kr.match_symptom_profile(list(terms), list(known), top_k))


def _ids(kb, word):
    return [d for d in (x["disease_id"] for x in kb.diseases) if word in kb.symptom_terms(d)]


def test_order_is_similarity_then_name_and_history_never_changes_it(monkeypatch):
    kb = get_knowledge_base()
    tremor = _ids(kb, "tremor")
    assert len(tremor) >= 2
    a, b = tremor[:2]
    na, nb = kb.get(a)["preferred_name"], kb.get(b)["preferred_name"]
    out = _run(monkeypatch, _rows((a, na, 0.70), (b, nb, 0.74)), ["tremor"], known=[na])
    assert [c["disease_id"] for c in out["candidates"]] == [b, a]          # higher similarity first, record ignored
    rec = next(c for c in out["candidates"] if c["disease_id"] == a)
    assert rec["in_patient_record"] is True and rec["history_prior_applied"] is False and rec["confidence"] == 0.52
    tie = _run(monkeypatch, _rows((a, na, 0.72), (b, nb, 0.72)), ["tremor"])
    assert [c["preferred_name"] for c in tie["candidates"]] == sorted([na, nb], key=str.casefold)


def test_high_similarity_without_a_shared_symptom_is_rejected_not_shown(monkeypatch):
    kb = get_knowledge_base()
    tremor = set(_ids(kb, "tremor"))
    other = next(d["disease_id"] for d in kb.diseases if d["disease_id"] not in tremor
                 and "tremor" not in kr._entry_concepts(d["disease_id"]))
    out = _run(monkeypatch, _rows((other, kb.get(other)["preferred_name"], 0.79)), ["tremor"])
    assert out["candidates"] == [] and out["no_match"] is True
    assert out["unsupported_candidates"][0]["disease_id"] == other and out["unsupported_candidates"][0]["rejected_reason"]


def test_nonsense_input_returns_no_match_not_five_guesses(monkeypatch):
    kb = get_knowledge_base()
    rows = _rows(*[(d["disease_id"], d["preferred_name"], 0.65) for d in kb.diseases[:5]])
    out = _run(monkeypatch, rows, ["purple teapot quantum"])
    assert out["no_match"] is True and out["candidates"] == []


def test_lexical_fallback_is_used_when_embeddings_fail(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(kr, "_semantic_search_sync", boom)
    out = asyncio.run(kr.match_symptom_profile(["tremor"], [], 5))
    assert out["candidates"] and all(c["retrieval_method"] == "lexical_fallback" for c in out["candidates"])
    assert all(c["score_kind"] == kr.SCORE_KIND_LEXICAL for c in out["candidates"])


# ============================================================================================== consensus spread
def _ev(agent, hyp, s, group):
    return HypothesisEvidence(source_agent=agent, hypothesis=hyp, evidence_type=EvidenceType.DIAGNOSTIC,
                              direction=Direction.SUPPORTS, strength=s, independence_group=group)


def _res(agent, evid):
    return AgentResult(agent_name=agent, task_id="t", status=AgentStatus.COMPLETED, hypothesis_evidence=evid)


def test_single_source_is_caveated_and_never_permits_action():
    out = compute_evidence_consensus([_res("a", [_ev("a", "H", 0.95, "g")])], {"a": 0.9})
    assert out.independent_sources_for_leader == 1 and out.source_spread is None
    assert out.action_permitted is False and any("one independent source" in c for c in out.caveats)


def test_source_spread_is_max_minus_min_of_independent_group_strengths():
    # groups g1 .9, g2 .7 (g2 has .6 and .7 -> strongest .7 counts once): spread = .9 - .7 = .2
    out = compute_evidence_consensus([_res("a", [_ev("a", "H", 0.9, "g1")]),
                                      _res("b", [_ev("b", "H", 0.6, "g2"), _ev("b", "H", 0.7, "g2")])],
                                     {"a": 0.8, "b": 0.8})
    assert out.source_spread == pytest.approx(0.2) and out.independent_sources_for_leader == 2
    # index: (.9*.8 + .7*.8)/1.6 = .8 -> disagreement .2 <= .4 and two sources -> permitted
    assert out.hypotheses[0].consensus_score == pytest.approx(0.8) and out.action_permitted is True
    assert math.isclose(out.disagreement, 0.2)


# ============================================================================================== support definition
def test_generic_words_alone_do_not_support_a_candidate(monkeypatch):
    # Evaluation finding: "check my appointment time" was shown Alzheimer's disease because "time" is in its list.
    kb = get_knowledge_base()
    did = next(d["disease_id"] for d in kb.diseases if "time" in kb.symptom_terms(d["disease_id"]))
    out = _run(monkeypatch, _rows((did, kb.get(did)["preferred_name"], 0.7)), ["I just want to check my appointment time"])
    assert out["no_match"] is True and out["unsupported_candidates"][0]["matched_terms"] == ["time"]


def test_word_forms_support_through_the_stem(monkeypatch):
    kb = get_knowledge_base()
    did = next(d["disease_id"] for d in kb.diseases if "weakness" in kb.symptom_terms(d["disease_id"]))
    out = _run(monkeypatch, _rows((did, kb.get(did)["preferred_name"], 0.7)), ["my arm is weak"])
    assert out["candidates"] and out["candidates"][0]["supporting_terms"] == ["weak"]


@pytest.mark.parametrize("word,stem", [("weakness", "weak"), ("drooping", "droop"), ("droops", "droop"),
                                       ("jerky", "jerk"), ("eyes", "eyes"), ("arms", "arms")])
def test_stem_hand_cases(word, stem):
    assert kr._stem(word) == stem
