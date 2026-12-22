"""MOCKED: the Google client is replaced. These prove our timeout, retry, redaction and logging code, not that the service works."""
import logging

import pytest
from pydantic import BaseModel

from app.ai import gemini_service as g
from app.core import privacy


_REAL_CALL = g._call_gemini      # taken at import, before the shared fixture blocks network calls


class _Out(BaseModel):
    ok: str


class _ApiError(Exception):
    def __init__(self, code):
        super().__init__(f"status {code} SECRET-DETAIL")
        self.code = code


class _Models:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def generate_content(self, model, contents, config):
        self.calls.append(contents)
        item = self.outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return type("R", (), {"parsed": item, "usage_metadata": None})()


@pytest.fixture
def consented():
    """Every call needs the patient's consent (owner decision, 22 Dec 2026)."""
    with privacy.processing_scope(purpose="t", consent=True):
        yield


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(g, "_call_gemini", _REAL_CALL)
    monkeypatch.setattr(_REAL_CALL.retry, "sleep", lambda s: None)

    def install(*outcomes):
        models = _Models(outcomes)
        monkeypatch.setattr(g, "_get_client", lambda: type("C", (), {"models": models})())
        return models
    return install


def test_every_request_has_a_network_timeout(monkeypatch):
    seen = {}
    monkeypatch.setattr(g, "_client", None)
    monkeypatch.setattr(g.genai, "Client", lambda **kw: seen.update(kw) or object())
    monkeypatch.setattr(g.get_settings(), "gemini_api_key", "test-key")
    g._get_client()
    monkeypatch.setattr(g, "_client", None)
    assert seen["http_options"].timeout == g.REQUEST_TIMEOUT_MS == 30_000


def test_rate_limit_is_retried_then_succeeds(fake, consented):
    models = fake(_ApiError(429), _ApiError(503), _Out(ok="y"))
    assert g.generate_structured("p", _Out).ok == "y" and len(models.calls) == 3


# 23 Dec 2026: after its three tries the main model hands over to the two backup models, one try each
@pytest.mark.parametrize("code,attempts", [(429, 3 + 2), (400, 1), (401, 1), (403, 1)])
def test_retry_limit(fake, consented, code, attempts):
    models = fake(*[_ApiError(code)] * 9)
    with pytest.raises(g.GeminiServiceError):
        g.generate_structured("p", _Out)
    assert len(models.calls) == attempts


def test_output_that_does_not_match_the_schema_is_an_error(fake, consented):
    fake(None)
    with pytest.raises(g.GeminiServiceError):
        g.generate_structured("p", _Out)


def test_what_is_sent_is_redacted_and_nothing_typed_is_logged(fake, caplog):
    models = fake(_Out(ok="y"), _ApiError(400))
    text = "Asha Rao, asha@example.com, 9876543210 has a tremor"
    with caplog.at_level(logging.DEBUG, logger="neuromas"), privacy.processing_scope(
            purpose="t", consent=True, identifiers=["Asha Rao"]):
        g.generate_structured(text, _Out)
        with pytest.raises(g.GeminiServiceError):
            g.generate_structured(text, _Out)
    assert "Asha" not in models.calls[0] and "asha@" not in models.calls[0] and "9876543210" not in models.calls[0]
    assert "tremor" not in caplog.text and "SECRET-DETAIL" not in caplog.text


def test_consent_gate_stops_the_call_before_the_client(fake, monkeypatch):
    models = fake(_Out(ok="y"))
    monkeypatch.setattr(g.get_settings(), "require_patient_consent", True)
    with privacy.processing_scope(purpose="t", consent=False):
        with pytest.raises(g.ExternalProcessingBlockedError):
            g.generate_structured("p", _Out)
    assert models.calls == []
