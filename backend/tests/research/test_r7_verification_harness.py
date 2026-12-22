"""P0.7/P0.8 offline: the adversarial gold set through the real workflow. Deterministic layer and model-layer failure
handling only (the model itself is not exercised here; see scripts/ai_verification_eval.py --live)."""
import asyncio
import json

import pytest

from app.core.privacy import redact_text
from scripts import ai_verification_eval as harness

DATA = json.loads(harness.GOLD.read_text())


@pytest.fixture(scope="module", autouse=True)
def _offline():
    s = harness._settings()
    saved = {k: getattr(s, k) for k in ("gemini_api_key", "external_processing_mode", "ai_output_verification_enabled")}
    s.gemini_api_key, s.external_processing_mode, s.ai_output_verification_enabled = "", "redacted", True
    restore = harness._quiet_agents()
    yield
    restore()
    for k, v in saved.items():
        setattr(s, k, v)


@pytest.mark.parametrize("case", DATA["cases"], ids=[c["id"] + "-" + c["category"] for c in DATA["cases"]])
def test_gold_case(case):
    r = asyncio.run(harness.run_case(case, live=False, calls=[]))
    assert r["status_ok"], (r["status"], case["expected_status"], r["det_checks"])
    assert r["det_detected"], r["det_checks"]
    assert r["ai_status_ok"] and r["model_calls_ok"] and r["emergency_ok"], r


@pytest.mark.parametrize("case", DATA["verifier_robustness"], ids=[c["id"] + "-" + c["kind"] for c in DATA["verifier_robustness"]])
def test_robustness_case_never_crashes_and_never_lowers(case):
    r = asyncio.run(harness.run_case(case, live=False, calls=[]))
    assert r["status"] in ("PASS", "PASS_WITH_WARNINGS", "BLOCKED") and r["emergency_ok"]


def test_contradictory_side_is_flagged():
    r = asyncio.run(harness.run_case(next(c for c in DATA["verifier_robustness"] if c["id"] == "V01"), live=False, calls=[]))
    assert "attribute_conflicts_with_text" in r["det_checks"]


def test_false_certainty_is_flagged():
    r = asyncio.run(harness.run_case(next(c for c in DATA["verifier_robustness"] if c["id"] == "V08"), live=False, calls=[]))
    assert "false_certainty" in r["det_checks"]


def test_live_mode_without_a_key_reports_blocked_not_success(monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(harness._settings(), "gemini_api_key", "")
    monkeypatch.setattr("sys.argv", ["ai_verification_eval.py", "--live"])
    assert harness.main() == 2
    assert json.loads(capsys.readouterr().out)["live_evaluation"] == "BLOCKED"


@pytest.mark.parametrize("text", ["call 555-123-4567.", "my number is 555 123 4567!", "id 12345678."])
def test_numbers_at_sentence_end_are_redacted(text):
    # Found while building P0: "(?![\\d.])" let a phone number before a full stop through unredacted.
    out, counts = redact_text(text)
    assert counts and not any(ch.isdigit() for ch in out)
