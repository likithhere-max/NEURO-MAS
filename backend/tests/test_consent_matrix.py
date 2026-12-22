"""Which external AI calls are sent, for which consent, under which owner setting. This table IS the implemented policy
(docs/release/PRIVACY_AND_CONSENT_AUDIT.md section 1); a change of policy must change this file. The network is replaced
at the three functions that touch the provider's SDK; nothing is sent."""
import pytest

from app.ai import gemini_service as gs
from app.core import privacy
from app.core.config import get_settings
from app.services import ai_output_verification as av, gap_recognition as gr
from pydantic import BaseModel


class Out(BaseModel):
    x: str = ""


CALLS = {
    # call: (send function, needs the patient's own consent even when REQUIRE_PATIENT_CONSENT is false: development only,
    # production refuses to start with it)
    "generate_structured (extraction, chat, agent narratives)": (lambda: gs.generate_structured("text", Out), False),
    "embed_text (retrieval query)": (lambda: gs.embed_text("text"), False),
    "AI output verifier": (lambda: av._call_model("text"), True),
    "gap recognition model pass": (lambda: gr._call_model(["my hand shakes"], cancel_event=None, timeout_s=1), True),
}


@pytest.fixture
def sent(monkeypatch):
    out = []

    def record(*a, **k):
        out.append(a)
        raise RuntimeError("test: network replaced")
    for f in ("_call_gemini", "_call_gemini_once", "_call_embed"):
        monkeypatch.setattr(gs, f, record)
    monkeypatch.setattr(get_settings(), "external_processing_mode", "redacted")
    return out


@pytest.mark.parametrize("name", CALLS)
@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("consent,now", [(True, True), (True, False), (False, False)], ids=["consented", "just_withdrawn", "never"])
def test_consent_matrix(sent, monkeypatch, name, flag, consent, now):
    call, _ = CALLS[name]
    monkeypatch.setattr(get_settings(), "require_patient_consent", flag)
    with privacy.processing_scope(purpose="t", consent=consent, consent_probe=lambda: now):
        with pytest.raises(Exception):
            call()
    # `consent` and the probe carry consent.processing_allowed(): under REQUIRE_PATIENT_CONSENT=false that is "yes by the
    # owner's policy, unless the patient opted out". The gate itself is the same for both settings since 22 Dec 2026 evening.
    assert bool(sent) is (consent and now)


@pytest.mark.parametrize("name", CALLS)
def test_disabled_mode_sends_nothing(sent, monkeypatch, name):
    monkeypatch.setattr(get_settings(), "external_processing_mode", "disabled")
    with privacy.processing_scope(purpose="t", consent=True, consent_probe=lambda: True):
        with pytest.raises(Exception):
            CALLS[name][0]()
    assert sent == []


def test_every_provider_call_goes_through_the_one_module():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app"
    users = {p.name for p in root.rglob("*.py") if "genai" in p.read_text() or "generativelanguage" in p.read_text()}
    assert users == {"gemini_service.py"}
    for f in ("chat.py", "workflows.py"):                # every patient-scoped scope can re-read consent
        src = (root / "api" / "routes" / f).read_text()
        assert src.count("processing_scope(") == src.count("consent_probe=consent_probe(") - src.count("await run_workflow(")
