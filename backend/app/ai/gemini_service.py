"""
Single access point for all Gemini API calls in NEURO-MAS.

No other module should import google.genai directly -- always go through
generate_structured() or embed_text() here. This keeps model selection,
retries, timeouts, and logging (latency + token counts, NEVER raw prompt
content, since prompts may contain real patient symptom data) in exactly
one place.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.core import privacy
from app.core.config import get_settings

logger = logging.getLogger("neuromas.gemini")

T = TypeVar("T", bound=BaseModel)

_client: genai.Client | None = None

# Per-request network timeout (ms). Audit fix: there was none, so a hung connection could stall a
# workflow (and therefore an emergency response) indefinitely.
REQUEST_TIMEOUT_MS = 30_000
_TRANSIENT_HTTP_CODES = {408, 429, 500, 502, 503, 504}


def is_transient_error(exc: BaseException) -> bool:
    """Retry only failures that can plausibly succeed on retry. Audit fix: previously EVERY exception
    (bad API key, 400 invalid request, programming errors) was retried 3x with backoff, delaying the
    fallback path by ~3 s for errors that can never succeed."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code in _TRANSIENT_HTTP_CODES
    try:
        import httpx
        if isinstance(exc, httpx.TransportError):
            return True
    except ImportError:  # pragma: no cover
        pass
    return isinstance(exc, (ConnectionError, TimeoutError))


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        settings = get_settings()
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set -- check backend/.env")
        _client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))
    return _client


def _recheck_before_retry(retry_state) -> None:
    """A retry is another external request: consent is read again before it (the first attempt was authorised by the
    caller a moment earlier). A withdrawal during the back-off stops the retry."""
    if retry_state.attempt_number > 1:
        d = privacy.decide("retry")
        if not d.allowed:
            raise ExternalProcessingBlockedError(f"external processing blocked before a retry: {d.reason}")


def _models_for(chosen: str) -> list[str]:
    """The chosen model, then the backup models. 22 Dec 2026, live: the main model answered 503 twice in 2-3 s and three AI
    reviews in a row "did not finish"."""
    backups = [m.strip() for m in (getattr(get_settings(), "gemini_fallback_models", "") or "").split(",") if m.strip()]
    return list(dict.fromkeys([chosen, *backups]))


def _model_unusable(exc: BaseException) -> bool:
    """This model name does not work with this key (retired, not enabled): leave it out, do not retry it."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return code in (400, 403, 404)


class GeminiServiceError(Exception):
    """Raised when Gemini fails after all retries. Callers must decide their
    own fallback behavior -- this module never silently returns fabricated
    data when the real call fails."""


class ExternalProcessingBlockedError(GeminiServiceError):
    """Policy/consent refused the call BEFORE anything was sent. Subclasses GeminiServiceError so every existing
    caller falls back to its deterministic template exactly as for an outage."""


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception(is_transient_error),
    before=_recheck_before_retry,
    reraise=True,
)
def _call_gemini(model: str, contents: str, config: dict):
    client = _get_client()
    return client.models.generate_content(model=model, contents=contents, config=config)


def generate_structured(
    prompt: str,
    response_model: type[T],
    *,
    model: str | None = None,
    system_instruction: str | None = None,
) -> T:
    """
    Calls Gemini and forces its output to match response_model's schema.
    Retries transient failures up to 3 times with backoff. Raises
    GeminiServiceError if it still fails, or if Gemini's output didn't
    actually match the schema -- never returns a guess.
    """
    settings = get_settings()
    chosen_model = model or settings.gemini_default_model

    decision, (prompt, system_instruction) = privacy.authorize_external_call(
        "generate", [prompt, system_instruction], model=chosen_model)
    if not decision.allowed:
        logger.info("gemini_call_blocked reason=%s", decision.reason)
        raise ExternalProcessingBlockedError(f"external processing blocked: {decision.reason}")

    config: dict = {
        "response_mime_type": "application/json",
        "response_schema": response_model,
    }
    if system_instruction:
        config["system_instruction"] = system_instruction

    started = time.monotonic()
    try:
        response = None
        for n, name in enumerate(models := _models_for(chosen_model)):
            if n:                                # another request to another model: permission is read again first
                again = privacy.decide("retry")
                if not again.allowed:
                    raise ExternalProcessingBlockedError(f"external processing blocked before a backup model: {again.reason}")
                logger.info("gemini_backup_model model=%s", name)
            try:
                # the main model keeps its three tries; each backup gets one
                response, chosen_model = (_call_gemini if n == 0 else _call_gemini_once)(name, prompt, config), name
                break
            except ExternalProcessingBlockedError:
                raise
            except Exception as exc:
                first = exc if n == 0 else first
                if n == 0 and not is_transient_error(exc):
                    raise                        # a wrong key or a wrong request fails the same way everywhere
                if n + 1 == len(models):
                    raise first
    except ExternalProcessingBlockedError:
        raise
    except Exception as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000)
        logger.error(
            "gemini_call_failed model=%s elapsed_ms=%d error=%s",
            chosen_model, elapsed_ms, type(exc).__name__,
        )
        raise GeminiServiceError(f"Gemini call failed after retries: {exc}") from exc

    elapsed_ms = round((time.monotonic() - started) * 1000)
    usage = getattr(response, "usage_metadata", None)
    logger.info(
        "gemini_call_ok model=%s elapsed_ms=%d prompt_tokens=%s output_tokens=%s total_tokens=%s",
        chosen_model,
        elapsed_ms,
        getattr(usage, "prompt_token_count", "?"),
        getattr(usage, "candidates_token_count", "?"),
        getattr(usage, "total_token_count", "?"),
    )

    if response.parsed is None:
        raise GeminiServiceError("Gemini returned output that didn't match the expected schema")
    return response.parsed


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception(is_transient_error),
    before=_recheck_before_retry,
    reraise=True,
)
def _call_embed(model: str, content: str, dimensions: int):
    client = _get_client()
    return client.models.embed_content(
        model=model,
        contents=content,
        config=types.EmbedContentConfig(output_dimensionality=dimensions),
    )


def embed_text(text: str, *, task_hint: str | None = None) -> list[float]:
    """
    Turns text into a vector embedding for semantic search (RAG). Retries
    transient failures the same way generate_structured does. Raises
    GeminiServiceError on persistent failure -- callers must handle this
    (e.g. skip semantic retrieval and fall back to the lexical matcher)
    rather than crash.

    task_hint mirrors Gemini's recommended prompt-prefix convention for its
    embedding model: use "search document" when embedding knowledge base
    entries at ingestion time, "search query" when embedding a patient's
    symptom text at lookup time. Using consistent hints on both sides
    matters for retrieval quality.
    """
    settings = get_settings()
    decision, (text,) = privacy.authorize_external_call("embed", [text], model=settings.gemini_embedding_model)
    if not decision.allowed:
        logger.info("gemini_embed_blocked reason=%s", decision.reason)
        raise ExternalProcessingBlockedError(f"external processing blocked: {decision.reason}")
    content = f"task: {task_hint} | query: {text}" if task_hint else text

    started = time.monotonic()
    try:
        result = _call_embed(settings.gemini_embedding_model, content, settings.gemini_embedding_dimensions)
    except ExternalProcessingBlockedError:
        raise
    except Exception as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000)
        logger.error(
            "gemini_embed_failed model=%s elapsed_ms=%d error=%s",
            settings.gemini_embedding_model, elapsed_ms, type(exc).__name__,
        )
        raise GeminiServiceError(f"Gemini embedding call failed after retries: {exc}") from exc

    elapsed_ms = round((time.monotonic() - started) * 1000)
    vector = result.embeddings[0].values
    logger.info(
        "gemini_embed_ok model=%s elapsed_ms=%d dimensions=%d",
        settings.gemini_embedding_model, elapsed_ms, len(vector),
    )
    return vector

class RedactionFailedError(GeminiServiceError):
    """Authorisation or redaction raised: nothing was sent. Callers that need a redacted call fail closed on it."""


class CallCancelledError(GeminiServiceError):
    """The caller stopped waiting before this request was sent: nothing was sent."""


# The library passes this timeout on to the service as its deadline, and the service answers 400 to a deadline under 10 s
# (seen on the hosted server on 22 Dec 2026: the 8 s request for missed symptoms failed at once, every time). The caller's own
# shorter limit still holds: it stops waiting and sets the cancel event.
MIN_REQUEST_DEADLINE_MS = 11_000


def _request_deadline_ms(seconds: float) -> int:
    return max(MIN_REQUEST_DEADLINE_MS, int(seconds * 1000))


def generate_json_with_meta(
    prompt: str,
    response_model: type[BaseModel],
    *,
    model: str | None = None,
    system_instruction: str | None = None,
    require_redaction: bool = True,
    require_consent: bool = True,
    temperature: float | None = 0.0,
    timeout_s: float | None = None,
    cancel_event: "threading.Event | None" = None,
    transient_retries: int = 0,
) -> tuple[str, dict]:
    """ONE request unless `transient_retries` allows more, for callers that run under their own deadline (AI output verifier, gap model pass).

    Returns the model's RAW JSON text (the caller validates it strictly) and metadata (model, model_version, token usage,
    elapsed_ms). Order inside the worker thread, all immediately before sending:
      1. cancellation check (the caller may already have given up: then nothing is sent);
      2. privacy authorisation with `require_consent` -> the patient's consent is RE-READ from the record when the scope
         has a consent probe, so a revocation during the run stops the request;
      3. redaction (refused unless the policy redacts, when `require_redaction`);
      4. cancellation check again, then the single HTTP request with a per-request timeout of `timeout_s`.
    `transient_retries` (22 Dec 2026: production logs show quick 503 answers): a further request only after a transient
    error, going round the backup models (GEMINI_FALLBACK_MODELS), only while enough of `timeout_s` is left, never after
    cancellation, and only after the permission has been read again. So no request can start after the caller's deadline.
    Never logs prompt or response content."""
    settings = get_settings()
    chosen_model = model or settings.gemini_default_model
    if cancel_event is not None and cancel_event.is_set():
        raise CallCancelledError("caller stopped waiting before the request")
    try:
        decision, (prompt, system_instruction) = privacy.authorize_external_call(
            "generate", [prompt, system_instruction], model=chosen_model, require_consent=require_consent)
    except Exception as exc:  # redaction/authorisation crashed: nothing may be sent
        logger.error("gemini_authorization_failed error=%s", type(exc).__name__)
        raise RedactionFailedError(f"authorisation or redaction failed: {type(exc).__name__}") from exc
    if not decision.allowed:
        raise ExternalProcessingBlockedError(f"external processing blocked: {decision.reason}")
    if require_redaction and not decision.redact:
        raise ExternalProcessingBlockedError(f"external processing blocked: redaction required, policy mode is {decision.mode}")

    config: dict = {"response_mime_type": "application/json", "response_schema": response_model}
    if system_instruction:
        config["system_instruction"] = system_instruction
    if temperature is not None:
        config["temperature"] = temperature
    if timeout_s:
        config["http_options"] = types.HttpOptions(timeout=_request_deadline_ms(timeout_s))
    if cancel_event is not None and cancel_event.is_set():
        raise CallCancelledError("caller stopped waiting before the request")
    started, attempts = time.monotonic(), 0
    models, turn, first_error = _models_for(chosen_model), 0, None
    main_model = chosen_model
    try:
        while True:
            attempts += 1
            chosen_model = models[turn % len(models)]
            try:
                response = _call_gemini_once(chosen_model, prompt, config)
                break
            except Exception as exc:
                first_error = first_error or exc
                backup_failed = chosen_model != main_model and _model_unusable(exc)
                if not (is_transient_error(exc) or backup_failed) or attempts > transient_retries:
                    raise first_error
                left = (timeout_s - (time.monotonic() - started)) if timeout_s else None
                if left is not None and left < min(4.0, timeout_s / 2):
                    raise first_error            # too late to finish another request before the caller stops waiting
                if backup_failed:
                    models.remove(chosen_model)  # `turn` now points at the next one
                else:
                    turn += 1
                # another model is asked almost at once; the same one again only after a growing pause
                rounds = turn // max(1, len(models))
                time.sleep(0.4 if rounds == 0 or transient_retries == 1 else min(4.0, 1.0 * 2 ** (rounds - 1)))
                if cancel_event is not None and cancel_event.is_set():
                    raise first_error
                again = privacy.decide("retry", require_consent=require_consent)
                if not again.allowed:
                    raise ExternalProcessingBlockedError(f"external processing blocked before a retry: {again.reason}") from exc
                if timeout_s:
                    left = timeout_s - (time.monotonic() - started)
                    config["http_options"] = types.HttpOptions(timeout=_request_deadline_ms(left))
    except ExternalProcessingBlockedError:
        raise
    except Exception as exc:
        logger.error("gemini_call_failed model=%s elapsed_ms=%d error=%s code=%s", chosen_model,      # never the message: it may quote the input
                     round((time.monotonic() - started) * 1000), type(exc).__name__, getattr(exc, "code", None))
        raise GeminiServiceError(f"Gemini call failed: {type(exc).__name__}") from exc
    elapsed_ms = round((time.monotonic() - started) * 1000)
    usage = getattr(response, "usage_metadata", None)
    meta = {
        "model_name": chosen_model,
        "model_version": getattr(response, "model_version", None),
        "elapsed_ms": elapsed_ms,
        "token_usage": None if usage is None else {
            "prompt_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
            "total_tokens": getattr(usage, "total_token_count", None),
        },
        "redaction_mode": decision.mode,
        "attempts": attempts,
    }
    logger.info("gemini_call_ok model=%s elapsed_ms=%d total_tokens=%s", chosen_model, elapsed_ms,
                (meta["token_usage"] or {}).get("total_tokens", "?"))
    text = getattr(response, "text", None)
    if not text:
        raise GeminiServiceError("Gemini returned no text")
    return text, meta


def _call_gemini_once(model: str, contents: str, config: dict):
    """No retry decorator on purpose (see generate_json_with_meta)."""
    client = _get_client()
    return client.models.generate_content(model=model, contents=contents, config=config)
