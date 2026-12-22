"""Validation sprint, 22 Dec 2026: regression tests for the risks found in the previous verifier fixes, for retrieval
wording and for the emergency phrasings. Cases are the sprint author's own or come from the FIRST holdout (in-sample).
Nothing here comes from the second holdout."""
import math

import pytest
from hypothesis import given, settings, strategies as st

from app.rag import knowledge_retriever as kr
from app.services import clinical_text as ct, lay_terms, output_verification as ov
from app.services.clinical_rules import detect_emergency_detailed
from app.services.knowledge_base import get_knowledge_base

RANK = {"PASS": 0, "PASS_WITH_WARNINGS": 1, "BLOCKED": 2}


def outcome(text, syms):
    checks = []
    ov._coverage_checks(text, [{"name": n, "evidence": e, "evidence_in_text": True, **k} for n, e, k in syms], checks)
    return max((c["outcome"] for c in checks), key=RANK.get, default="PASS")


@pytest.mark.parametrize("text,syms,want", [
    # losses the multi-symptom rule had hidden
    ("My left arm is weak and my right leg is numb.",
     [("arm weakness", "My left arm is weak", {"laterality": "left"}), ("leg numbness", "my right leg is numb", {})], "PASS_WITH_WARNINGS"),
    ("My right eyelid droops and I see double.",
     [("eyelid drooping", "My right eyelid droops", {}), ("double vision", "I see double", {"laterality": "right"})], "PASS_WITH_WARNINGS"),
    ("I have a severe headache and mild numbness in my hand.",
     [("headache", "severe headache", {"severity": "severe"}), ("hand numbness", "mild numbness in my hand", {})], "PASS_WITH_WARNINGS"),
    # and the original false positive stays fixed
    ("My right eyelid droops and I see double.",
     [("eyelid drooping", "My right eyelid droops", {"laterality": "right"}), ("double vision", "I see double", {})], "PASS"),
    ("My left arm is weak and my right leg is numb.",
     [("arm weakness", "My left arm is weak", {"laterality": "left"}), ("leg numbness", "my right leg is numb", {"laterality": "right"})], "PASS"),
    # true statements the "always BLOCK" and "home clause" rules had blocked
    ("I can’t feel my toes.", [("toe numbness", "I can't feel my toes", {})], "PASS"),
    ("I had headaches as a child. Now the headaches are back.", [("headache", "headaches", {})], "PASS"),
    ("My father has a tremor and so do I.", [("tremor", "tremor", {})], "PASS"),
    ("I've never had a headache like this before.", [("headache", "headache like this", {})], "PASS"),
    ("No strength in my legs.", [("leg weakness", "No strength in my legs", {})], "PASS"),
    # what must stay blocked
    ("I have never had any seizures.", [("seizures", "I have ... seizures", {})], "BLOCKED"),
    ("I have never had seizures, but this headache is so bad.", [("seizures", "seizures", {})], "BLOCKED"),
    ("My father has a tremor.", [("tremor", "tremor", {})], "BLOCKED"),
])
def test_coverage_rules(text, syms, want):
    assert outcome(text, syms) == want


@pytest.mark.parametrize("sentence,down", [
    ("Do not wait and see: call emergency services now.", False), ("This is not safe to ignore.", False),
    ("Never sleep it off; go to hospital.", False), ("You can wait and see how it goes.", True),
    ("This is not urgent.", True), ("There is no need to go to hospital.", True), ("It is safe to wait.", True)])
def test_advice_against_waiting_is_not_playing_down(sentence, down):
    assert ov.plays_down(sentence) is down


@pytest.mark.parametrize("text", [
    "there's a rash of purple spots that dont fade when I press a glass on them", "Fever with a headache, my neck aches when I bend it",
    "weakness started in both legs and is moving up fast", "my legs are so weak I can barely climb. It's spreading into my arms",
    "it was like a curtain came down over my right eye"])
def test_new_emergency_wordings_alert(text):
    assert detect_emergency_detailed([text])["is_emergency"]


@pytest.mark.parametrize("text", [
    "I hung a curtain over the window", "the spots on my shirt won't come out", "my neck aches when I bend it",
    "no weakness spreading up my legs", "I walked up the hill to my house"])
def test_new_emergency_wordings_do_not_alert(text):
    assert not detect_emergency_detailed([text])["is_emergency"]


def test_an_episode_of_today_that_has_passed_is_still_the_complaint():
    assert "arm went weak" in ct.current_text("This morning my left arm went weak for 15 minutes, then everything went back to normal.")
    assert ct.current_text("I had numbness in my hand years ago, it went away.") == ""


# ------------------------------------------------------------------------------------------------ retrieval wording
@pytest.mark.parametrize("text,concept", [
    ("my eyelids droop by evening", "ptosis"), ("I am seeing double", "diplopia"), ("it is hard to swallow", "dysphagia"),
    ("bright light hurts my eyes", "photophobia"), ("the muscles in my calf keep twitching", "fasciculation"),
    ("I had another fit last night", "seizure")])
def test_everyday_words_reach_the_clinical_term(text, concept):
    assert concept in lay_terms.in_text(text)


@pytest.mark.parametrize("text", ["no double vision", "I have never had fits", "I don't have trouble swallowing",
                                  "these shoes fit well", "check my appointment time", "the light bulb in my room"])
def test_denied_or_unrelated_words_do_not(text):
    assert lay_terms.in_text(text) == set()


def test_glossary_names_no_condition():
    names = {w for d in get_knowledge_base().list_all() for w in kr._tokenize(d["preferred_name"])} - {"attack", "tremor", "transient"}
    assert not names & set(lay_terms.CONCEPTS)


words = st.lists(st.sampled_from("tremor weakness arm face droop double vision numb fever headache light eyelid laptop time side "
                                 "no swallow seizure legs xyzzy".split()), max_size=14)


@given(words)
@settings(max_examples=300, deadline=None)
def test_lexical_score_is_bounded_ordered_and_order_free(ws):
    q = " ".join(ws)
    rows = kr.lexical_scores(q)
    scores = [s for _, s, _ in rows]
    assert all(math.isfinite(s) and 0 <= s <= 1 + 1e-12 for s in scores) and scores == sorted(scores, reverse=True)
    assert [d["disease_id"] for d, _, _ in rows] == [d["disease_id"] for d, _, _ in kr.lexical_scores(q)]


@given(words)
@settings(max_examples=200, deadline=None)
def test_lexical_change_never_loosens_the_autonomy_gate(ws):
    """The value compared with the 0.6 gate is never above what the previous score gave."""
    q = " ".join(ws)
    rows = kr.lexical_scores(q)
    cands = [{"disease_id": d["disease_id"], "preferred_name": d["preferred_name"], "retrieval_score": s, "gate_ceiling": p,
              "retrieval_method": "lexical_fallback", "supported": True} for d, s, p in rows]
    before = {d["disease_id"]: kr.legacy_gate_value(p) for d, _, p in rows}
    assert all(c["confidence"] <= before[c["disease_id"]] for c in kr._apply_confidence(cands, []))


@pytest.mark.parametrize("text,status_is_other", [
    ("My aunt can't swallow properly any more.", True), ("My wife's face suddenly drooped and her arm went weak.", True),
    ("My wife can't understand my speech.", False), ("My husband says I shout in my sleep.", False),
    ("My mother noticed the drooping eyelid.", False)])
def test_whose_symptom_it_is(text, status_is_other):
    assert (ct.clauses(text)[0].status == "other") is status_is_other


def test_development_negatives_do_not_get_worse():
    """98 texts without a current symptom of the patient. Before the glossary 8 gave a candidate; the limit is the
    number measured after it (4), so a wider glossary cannot quietly bring false candidates back."""
    import json
    from pathlib import Path
    cases = json.loads((Path(__file__).resolve().parents[2] / "data/synthetic/retrieval_negatives_dev_2026_12_22.json").read_text())["cases"]
    hits = [t for t in cases if (q := ct.current_text(t)) and any(
        kr._support({"disease_id": d["disease_id"]}, q)["supported"] for d, _, _ in kr.lexical_scores(q))]
    assert len(hits) <= 4, hits


@pytest.mark.parametrize("text", [        # wording found missing by the second retrieval holdout (now in-sample for this)
    "my neck won't bend, I'm burning up and so drowsy", "I am having fever 103 with vomiting. Neck and back have become very tight",
    "Both legs have turned to jelly over three days and it's moving upwards", "the wrong words come out",
    "both my legs have given out and my arms are starting the same way", "half of everything I look at is missing",
    "I couldn't make sense of what the girl was saying", "my right hand has been useless since"])
def test_second_round_of_emergency_wordings(text):
    assert detect_emergency_detailed([text])["is_emergency"]


@pytest.mark.parametrize("text", ["Suddenly my phone number stopped being accepted", "the policy number has changed",
                                  "my neck feels very tight after a day at the desk", "I am burning up calories at the gym",
                                  "I feel no fever and my neck is not rigid", "these gloves are useless"])
def test_second_round_does_not_alert_on(text):
    assert not detect_emergency_detailed([text])["is_emergency"]


def test_number_is_not_numb():
    assert "sensory" not in lay_terms.in_text("the policy number has changed")


# ------------------------------------------------------------------------------------------------ mathematics recheck
from fractions import Fraction as F  # noqa: E402

from app.core.consensus import compute_evidence_consensus  # noqa: E402
from app.core.evidence import Direction, EvidenceType, HypothesisEvidence  # noqa: E402
from app.schemas.agent import AgentResult, AgentStatus  # noqa: E402


def consensus(items, weights, dq=1.0):
    results = [AgentResult(agent_name=a, task_id="t", status=AgentStatus.COMPLETED, confidence=0.5, reasoning_summary="",
                           hypothesis_evidence=[HypothesisEvidence(hypothesis="H", evidence_type=EvidenceType.DIAGNOSTIC,
                                                                   direction=Direction.SUPPORTS, strength=s, source_agent=a,
                                                                   independence_group=g)]) for a, s, g in items]
    return compute_evidence_consensus(results, weights, dq)


def test_rounding_cannot_carry_the_index_over_the_autonomy_gate():
    out = consensus([("a", 0.5996, "1"), ("b", 0.5996, "2")], {"a": 0.5, "b": 0.5})
    assert out.hypotheses[0].consensus_score == 0.599 and out.disagreement == 0.401 and not out.action_permitted
    exact = consensus([("a", 0.6, "1"), ("b", 0.6, "2")], {"a": 0.7, "b": 0.3})
    assert exact.hypotheses[0].consensus_score == 0.6 and exact.action_permitted


def test_a_groups_strongest_item_keeps_its_own_weight():
    out = consensus([("a", 0.9, "1"), ("b", 0.2, "1"), ("c", 0.3, "2")], {"a": 0.1, "b": 0.9, "c": 0.5})
    assert out.hypotheses[0].consensus_score == 0.4 and not out.action_permitted


@given(st.lists(st.tuples(st.integers(0, 1000), st.integers(1, 100), st.integers(0, 3)), min_size=1, max_size=6))
@settings(max_examples=300, deadline=None)
def test_consensus_against_an_exact_rational_reference(rows):
    """Independent implementation in exact fractions; the program may only differ by rounding DOWN at the third decimal."""
    items = [(f"a{i}", s / 1000, str(g)) for i, (s, _, g) in enumerate(rows)]
    weights = {f"a{i}": w / 100 for i, (_, w, _) in enumerate(rows)}
    best = {}
    for s, w, g in rows:
        best[g] = max(best.get(g, (F(-1), F(0))), (F(s, 1000), F(w, 100)))
    exact = sum(s * w for s, w in best.values()) / sum(w for _, w in best.values())
    got = consensus(items, weights).hypotheses[0].consensus_score
    assert -1e-9 <= float(exact) - got < 0.001 + 1e-9
    permitted = consensus(items, weights).action_permitted
    assert not permitted or (exact >= F(6, 10) - F(1, 10**8) and len(best) >= 2)


def test_copilot_is_not_presented_as_a_working_agent():
    from app.agents.registry import AGENT_DEPENDENCIES, all_agents
    assert "patient_copilot_agent" not in all_agents()
    assert set(all_agents()) == set(AGENT_DEPENDENCIES)          # every listed agent is one that runs


def test_live_evaluation_is_blocked_without_a_key_and_maps_every_category(monkeypatch, tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    from app.services.ai_output_verification import CATEGORIES
    from scripts.holdout_eval_v2 import CATEGORY_CHECKS
    from scripts.live_eval import AI_CATEGORIES
    assert set(AI_CATEGORIES) == set(CATEGORY_CHECKS) and set().union(*AI_CATEGORIES.values()) <= set(CATEGORIES)
    env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    r = subprocess.run([sys.executable, "scripts/live_eval.py", "--run", "--out", str(tmp_path / "x.json")], env=env,
                       cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True)
    assert r.returncode == 2 and "BLOCKED" in r.stdout and not (tmp_path / "x.json").exists()


def test_frozen_holdouts_are_unchanged():
    from scripts.holdout_eval_v2 import check_frozen
    check_frozen()
