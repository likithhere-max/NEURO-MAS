"""
Central configuration for NEURO-MAS.
Follows the "model-agnostic design" and "no hard-coded secrets" requirements:
all provider selection and secrets come from environment variables, never
from source code.
"""
from __future__ import annotations
from functools import lru_cache
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    # --- App ---
    app_name: str = "NEURO-MAS"
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"
    # --- Supabase ---
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_secret_key: str = ""
    # --- Gemini ---
    gemini_api_key: str = ""
    gemini_default_model: str = "gemini-3.5-flash-lite"
    # Used only when the main model answers "overloaded" (503/429) or cannot be reached; stable models from Google's model
    # list, in this order. Empty = no backup model.
    gemini_fallback_models: str = "gemini-3.1-flash-lite,gemini-3.6-flash"
    display_timezone: str = "Asia/Kolkata"      # "yesterday" in the chat means yesterday here
    gemini_embedding_model: str = "gemini-embedding-2"
    gemini_embedding_dimensions: int = 768
    # NOTE (Roadmap item 7 housekeeping): the old local-JWT "--- Auth ---"
    # block (secret_key / jwt_algorithm / access_token_expire_minutes) was
    # removed here -- verified unused anywhere in the codebase. Auth is
    # handled entirely via Supabase JWT verification (JWKS/ES256) in
    # app/services/auth.py now, which needs no local signing secret.
    # --- LLM / model providers (model-agnostic; see app/services/llm_provider.py) ---
    # If no key is configured, the system falls back to a deterministic,
    # template-based reasoning provider and clearly labels output as such.
    # It NEVER silently fabricates a "smarter" answer.
    # NOTE (2026-08-24): in practice get_llm_provider() always returns
    # GeminiLLMProvider since gemini_api_key is always set -- the
    # llm_provider/anthropic_api_key branches below are vestigial but kept
    # working intentionally (Roadmap item 7 housekeeping decision: scoped to
    # removing only the fully-dead openai_api_key field, not retiring this
    # whole abstraction). Revisit later if desired.
    llm_provider: str = "template"  # "template" | "anthropic"
    anthropic_api_key: str | None = None
    # --- AI layer (owner decision, 22 Dec 2026 evening): the agents, models, rules and retrieval stay primary; AI checks their
    # work, helps recover what they could not read, and writes the final explanation. ---
    # MASTER SWITCH. false: no external AI request of any kind (text, embedding, retry, knowledge-base ingestion). Everything
    # deterministic keeps working with fixed text. Checked in app/core/privacy.py immediately before every request.
    ai_processing_enabled: bool = True
    # This server is an experimental prototype holding invented records only. Required to run production without per-patient
    # consent; it also switches on the notice on every screen and the "invented data only" confirmation at sign-up.
    prototype_fictional_data_only: bool = False
    ai_synthesis_enabled: bool = True            # final explanation written by AI from checked evidence (ai_synthesis.py)
    ai_synthesis_timeout_s: float = 25.0
    ai_recovery_enabled: bool = True             # AI help when retrieval finds nothing supported (ai_recovery.py)
    ai_recovery_timeout_s: float = 10.0
    # One AI-written paragraph per agent (8 calls). The final explanation replaces them; false saves those calls.
    agent_ai_summaries_enabled: bool = True
    # --- Safety / consensus tuning (explicitly NOT claimed to be clinically validated) ---
    consensus_disagreement_threshold: float = 0.4
    min_confidence_for_autonomous_action: float = 0.6
    # Research only (2026-12-22): include data/kb_proposals/*.json (unreviewed). Must stay false in production.
    kb_include_proposals: bool = False
    # AI output verification (P0, 2026-12-22). Runs only for patients with recorded external_ai_consent=true, in
    # "redacted" processing mode, with a model key configured. If it does not complete, for ANY reason, model-written text is
    # replaced by fixed templates (app/services/safe_presentation.py).
    ai_output_verification_enabled: bool = True
    ai_verifier_timeout_s: float = 20.0
    ai_verifier_model: str = ""          # empty -> gemini_default_model
    # Per-agent wall-clock limit (seconds). An agent that exceeds it is recorded as FAILED,
    # never allowed to stall the emergency path indefinitely.
    agent_timeout_seconds: float = 60.0
    # Whole-workflow wall-clock budget (seconds). Each agent's timeout is min(agent_timeout_seconds, time left);
    # agents that cannot finish inside the budget are recorded TIMED_OUT and the workflow returns a structured
    # partial result instead of hanging.
    workflow_deadline_seconds: float = 120.0
    # Persist a finished workflow through ONE database transaction (RPC persist_workflow_atomic, see
    # scripts/migration_phase2_persistence.sql). False = sequential inserts with an explicit persist_state marker.
    # Only turn on after the migration has been applied to the target project.
    persist_via_rpc: bool = False
    # Optional owner-supplied interaction-database snapshot (see app/services/ddi.py SnapshotSource). Empty = only the
    # illustrative curated table is used and the medication agent reports interactions as incompletely assessed.
    ddi_snapshot_path: str = ""
    # Also check interactions against openFDA drug labels (sends drug names only). See app/services/openfda.py.
    openfda_enabled: bool = False
    medication_names_path: str = ""  # reviewed brand -> ingredients list (see services/medication_files.py)
    dose_reference_path: str = ""    # reviewed daily-dose limits (see services/dose_check.py)
    risk_model_path: str = ""           # folders written by ml/training/labelled.py; empty = not used
    deterioration_model_path: str = ""
    research_models_dir: str = ""       # one sub-folder per modality (ml/training/modalities.py); empty = none
    risk_model_can_raise: bool = True   # a confident model estimate may raise (never lower) the rule-based level
    diagnosis_model_path: str = ""   # folder written by ml/training/diagnosis.py; empty = not used
    # Models trained on SYNTHETIC data (ml/research/train.py). Off by default: turn on for demonstrations only.
    synthetic_research_enabled: bool = False
    synthetic_research_dir: str = "ml/research_artifacts"
    # Read symptoms with the built-in phrase reader when the language model is unavailable or not permitted
    # (app/services/symptom_extraction.py). On by default since 22 Dec 2026: REQUIRE_PATIENT_CONSENT=true needs it, or a
    # patient without consent could not be assessed at all (the pair is checked at startup below).
    symptom_reader_fallback: bool = True
    # --- External (LLM) processing policy: see app/core/privacy.py ---
    # disabled   : nothing leaves the system; every narrative uses the deterministic template
    # redacted   : (default) best-effort masking of identifiers before sending
    # unredacted : send as-is (only for synthetic data / explicit owner decision)
    external_processing_mode: str = "redacted"
    # Owner decision (2026-12-22, option B; replaces "AI is always on" of 2026-10-24): EVERY patient-data AI call needs the
    # patient's own explicit consent, re-read immediately before each request (app/core/consent.py). Redaction
    # (EXTERNAL_PROCESSING_MODE=redacted) still applies.
    # Owner decision later the same day: the exhibition prototype runs with false, AI on by default, invented records only.
    # Production accepts false ONLY together with PROTOTYPE_FICTIONAL_DATA_ONLY=true. A patient's recorded "no" is still
    # respected, and nothing is ever recorded as consent.
    require_patient_consent: bool = True
    # Consent recorded before this moment (ISO 8601 with time zone) no longer counts and is asked for again. Set it to the
    # release time when the consent wording changes. Empty = no limit.
    ai_consent_valid_from: str = ""
    # --- Notifications (app/services/notification_dispatch.py) ---
    # "none" (default): nothing is ever sent and actions stay 'proposed'. "smtp": real e-mail via the settings below.
    notification_channel: str = "none"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    notification_max_attempts: int = 3
    notification_attempt_timeout_s: float = 10.0
    notification_backoff_base_s: float = 1.0
    # Max agents executing at the same time (bounds LLM/CPU fan-out).
    max_agent_concurrency: int = 4
    # Hard limits on patient-supplied free text (abuse / cost / prompt-injection surface).
    max_free_text_chars: int = 5000
    max_chat_message_chars: int = 2000
    # --- Account security ---
    # Clinicians can approve restricted actions, so self-registering as one must not be open to
    # the internet. If CLINICIAN_INVITE_CODE is set, clinician signup requires it. If it is NOT
    # set, clinician self-signup is allowed only when ENVIRONMENT=development (local demos).
    clinician_invite_code: str = ""
    # Demo/dev convenience ONLY: create accounts pre-confirmed (no email verification). Refused at startup unless
    # ENVIRONMENT=development. Default False: signup goes through Supabase's email-confirmation flow.
    auto_confirm_email: bool = False
    # Owner's choice for a production site that does NOT require email confirmation (Supabase "Confirm email" OFF).
    # False (default): if Supabase hands out a session at sign-up, production deletes the new account and refuses (503).
    # True: the account is kept and the user is signed in at once. Passwords, roles, RLS and data isolation are unchanged;
    # what is lost is proof that the user owns the address. Clinician sign-up still needs the invite code.
    allow_unverified_email_signup: bool = False
    # Session revocation (post-launch hardening 2026-12-22). Tokens are verified locally (signature, expiry, issuer).
    # True: each token is also checked against Supabase Auth, so a signed-out session stops working at once instead of
    # at expiry. Results are cached per token for SESSION_CHECK_TTL_SECONDS. If Supabase Auth cannot be reached the
    # request is refused (fail closed), unless the token was confirmed active within the cache window.
    verify_session_with_auth_server: bool = False
    session_check_ttl_seconds: int = 30
    auth_rate_limit_per_minute: int = 10
    # --- Change-classification thresholds (app/core/metric_semantics.py). PROVISIONAL conventions, not clinical standards.
    metric_stable_band: float = 0.05
    metric_adverse_threshold: float = 0.20
    # Path to a JSON file of clinician-approved MCIDs (see metric_semantics.py). Empty = none; unapproved entries are ignored.
    metric_mcid_path: str = ""
    # Per-authenticated-user limits for expensive endpoints (0 disables).
    workflow_rate_limit_per_minute: int = 6
    export_rate_limit_per_minute: int = 3
    chat_rate_limit_per_minute: int = 20
    # Number of trusted reverse proxies in front of the API (0 = ignore X-Forwarded-For). Wrong values let clients spoof IPs.
    trusted_proxy_count: int = 0
    # Optional shared store (redis://...). Empty = per-process in-memory limiter.
    rate_limit_redis_url: str = ""
    # --- CORS ---
    # Exact browser origins only. A host sets CORS_ORIGINS to its real frontend address.
    frontend_url: str = "http://localhost:3000"   # where password-reset links land
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    # Optional pattern for APPROVED preview sites only (e.g. Netlify deploy previews of this one site). Must be anchored
    # (^...$) and name one host suffix; a bare ".*" or a pattern for all of netlify.app is refused in production.
    cors_origin_regex: str = ""
    # --- Server-controlled results (docs/SUPABASE_PRODUCTION_CHECKLIST.md) ---
    # True  : assessment results, the agent log, audit entries, actions, alerts and assistant chat rows are written with the
    #         server-only key, after the caller has proven access to the patient with their own login. Needed once
    #         migration_phase12_server_controlled_results.sql has removed patients' direct write rights.
    # False : the older behaviour (written with the signed-in user's own login). Local development and the unit tests.
    # unset : True when ENVIRONMENT=production, otherwise False.
    server_controlled_results: bool | None = None
    @property
    def results_are_server_controlled(self) -> bool:
        if self.server_controlled_results is not None:
            return self.server_controlled_results
        return self.environment.lower() == "production"

    @model_validator(mode="after")
    def _refuse_unsafe_combinations(self):
        if self.auto_confirm_email and self.environment.lower() != "development":
            raise ValueError("AUTO_CONFIRM_EMAIL=true is only allowed when ENVIRONMENT=development "
                             "(it disables email verification)")
        if self.require_patient_consent and not self.symptom_reader_fallback:
            raise ValueError("REQUIRE_PATIENT_CONSENT=true needs SYMPTOM_READER_FALLBACK=true "
                             "(otherwise patients without consent cannot be assessed)")
        if self.ai_consent_valid_from:
            from datetime import datetime
            try:
                ok = datetime.fromisoformat(self.ai_consent_valid_from.replace("Z", "+00:00")).tzinfo is not None
            except ValueError:
                ok = False
            if not ok:
                raise ValueError("AI_CONSENT_VALID_FROM must be an ISO 8601 time with a time zone, e.g. 2026-12-23T00:00:00+05:30")
        if self.notification_channel.lower() == "smtp" and not (self.smtp_host and self.smtp_from):
            raise ValueError("NOTIFICATION_CHANNEL=smtp requires SMTP_HOST and SMTP_FROM")
        if not (0.0 <= self.metric_stable_band < self.metric_adverse_threshold <= 10.0):
            raise ValueError("require 0 <= METRIC_STABLE_BAND < METRIC_ADVERSE_THRESHOLD <= 10")
        if self.environment.lower() == "production":
            self._refuse_unsafe_production()
        return self

    def _refuse_unsafe_production(self) -> None:
        """A production server that starts with a missing or unsafe setting fails at once, naming the VARIABLE (never a
        value), instead of answering with confusing errors or running open."""
        missing = [name for name, value in (("SUPABASE_URL", self.supabase_url),
                                            ("SUPABASE_PUBLISHABLE_KEY", self.supabase_publishable_key),
                                            ("SUPABASE_SECRET_KEY", self.supabase_secret_key)) if not value.strip()]
        problems = []
        if missing:
            problems.append("missing: " + ", ".join(missing))
        if self.server_controlled_results is False:
            problems.append("SERVER_CONTROLLED_RESULTS=false is not allowed in production")
        if "*" in self.cors_origins:
            problems.append("CORS_ORIGINS must list exact origins, not \"*\"")
        bad = [o for o in self.cors_origins if not o.startswith("https://") and not _is_local(o)]
        if bad:
            problems.append("CORS_ORIGINS entries must be https:// origins")
        if any(o.rstrip("/") != o or o.count("/") > 2 for o in self.cors_origins if o != "*"):
            problems.append("CORS_ORIGINS entries must be bare origins with no path or trailing slash, e.g. https://site.netlify.app")
        if self.cors_origin_regex and (not self.cors_origin_regex.startswith("^https://")
                                       or not self.cors_origin_regex.endswith("$")
                                       or self.cors_origin_regex.startswith("^https://.*")
                                       or self.cors_origin_regex.count(".*") > 0):
            problems.append("CORS_ORIGIN_REGEX must be anchored, start with ^https:// and name a fixed host (no \".*\")")
        if not self.require_patient_consent and not self.prototype_fictional_data_only:
            problems.append("REQUIRE_PATIENT_CONSENT=false is only allowed in production together with "
                            "PROTOTYPE_FICTIONAL_DATA_ONLY=true (invented records only)")
        if self.external_processing_mode.lower() == "unredacted":
            problems.append("EXTERNAL_PROCESSING_MODE=unredacted is not allowed in production")
        if not self.frontend_url.startswith("https://"):
            problems.append("FRONTEND_URL must be the https:// address of the site (password-reset links)")
        if problems:
            raise ValueError("unsafe production configuration: " + "; ".join(problems))


def _is_local(origin: str) -> bool:
    return origin.startswith(("http://localhost", "http://127.0.0.1"))


@lru_cache
def get_settings() -> Settings:
    return Settings()