from __future__ import annotations

import logging
import os

import httpx
from postgrest.exceptions import APIError
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import agents, alerts, auth, caregivers, chat, cohort, knowledge, ml_demo, monitoring, patients, reports, research_models, signals, system, workflows
from app.core.config import get_settings
from app.core.supabase_client import get_authed_client
from app.services.auth import get_current_user
settings = get_settings()
# Render shows whatever is written to the console. Our log lines carry ids, states and error class names only (never patient
# text, names, e-mail addresses or keys); LOG_LEVEL=WARNING quietens them further.
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("neuromas").info(
    "startup environment=%s server_controlled_results=%s cors_origins=%d cors_pattern=%s notification_channel=%s "
    "unverified_email_signup=%s",
    settings.environment, settings.results_are_server_controlled, len(settings.cors_origins),
    bool(settings.cors_origin_regex), settings.notification_channel, settings.allow_unverified_email_signup)
# The interactive API reference (/docs, /redoc, /openapi.json) maps every endpoint for whoever asks. It stays available for
# local development and tests, and is switched off in production (pre-deployment audit 2026-12-21).
_api_docs = settings.environment.lower() != "production"
app = FastAPI(
    title="NEURO-MAS API",
    description=(
        "A Multi-Agent Collaborative System for Autonomous and Personalized "
        "Neurological Healthcare. See /docs for the interactive API reference (not served in production)."
    ),
    version="0.1.0",
    docs_url="/docs" if _api_docs else None,
    redoc_url="/redoc" if _api_docs else None,
    openapi_url="/openapi.json" if _api_docs else None,
)
# Audit fix: "*" origins combined with allow_credentials=True. This API authenticates with a Bearer
# header (no cookies), so credentials mode is not needed and stays off.
_wildcard_cors = "*" in settings.cors_origins
if _wildcard_cors and settings.environment.lower() != "development":
    logging.getLogger("neuromas").warning("CORS allows any origin (\"*\") in a non-development environment; pin CORS_ORIGINS")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
logger = logging.getLogger("neuromas.api")


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    """API responses can hold health information: browsers and proxies must not store, sniff or leak them."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith(settings.api_v1_prefix):
        response.headers.setdefault("Cache-Control", "no-store")
    return response



@app.exception_handler(httpx.TransportError)
async def _database_unreachable(request: Request, exc: httpx.TransportError):
    """An outage must be visible as one: never an empty result, and no hostnames or driver text to the caller."""
    logger.error("database_unreachable error_class=%s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "The database cannot be reached. Nothing was saved."})


@app.exception_handler(APIError)
async def _database_refused(request: Request, exc: APIError):
    status_code, detail = {
        "42501": (403, "You do not have access to do that."),
        "23505": (409, "That record already exists."),
        "23514": (422, "The database rejected a value."),
        "22P02": (422, "The database rejected a value."),
    }.get(str(exc.code), (503, "The database could not complete the request. It may need a migration."))
    logger.error("database_error code=%s", exc.code)
    return JSONResponse(status_code=status_code, content={"detail": detail})


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError):
    """Audit fix: FastAPI's default handler JSON-encodes the rejected `input`, which (a) crashes with a 500
    when the input is NaN/Infinity ("Out of range float values are not JSON compliant") and (b) echoes
    patient-supplied text back in error bodies. Return only location, message and type."""
    errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(patients.router, prefix=settings.api_v1_prefix)
app.include_router(workflows.router, prefix=settings.api_v1_prefix)
app.include_router(knowledge.router, prefix=settings.api_v1_prefix)
app.include_router(alerts.router, prefix=settings.api_v1_prefix)
app.include_router(agents.router, prefix=settings.api_v1_prefix)
app.include_router(ml_demo.router, prefix=settings.api_v1_prefix)
app.include_router(chat.router, prefix=settings.api_v1_prefix)
app.include_router(reports.router, prefix=settings.api_v1_prefix)
app.include_router(monitoring.router, prefix=settings.api_v1_prefix)
app.include_router(signals.router, prefix=settings.api_v1_prefix)
app.include_router(research_models.router, prefix=settings.api_v1_prefix)
app.include_router(caregivers.router, prefix=settings.api_v1_prefix)
app.include_router(cohort.router, prefix=settings.api_v1_prefix)
app.include_router(system.router, prefix=settings.api_v1_prefix)
@app.get("/")
def root():
    return {
        "system": "NEURO-MAS",
        "title": "A Multi-Agent Collaborative System for Autonomous and Personalized Neurological Healthcare",
        "docs": "/docs",
        "status": "ok",
    }
@app.get("/health")
def health():
    return {"status": "ok"}
@app.get("/ready")
def ready():
    """Can this server reach its database service? For a person or the smoke test to call; Render's health check stays
    on the cheap /health so that a database hiccup does not restart the server. Says yes or no, never why."""
    try:
        reply = httpx.get(f"{settings.supabase_url.rstrip('/')}/auth/v1/health",
                          headers={"apikey": settings.supabase_publishable_key}, timeout=3.0)
        if reply.status_code == 200:
            return {"status": "ready"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ready_check_failed error_class=%s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"status": "not_ready"})


@app.get("/version")
def version():
    """Which code is running, so a deployment can be checked. Render sets RENDER_GIT_COMMIT itself."""
    return {"commit": os.getenv("RENDER_GIT_COMMIT") or os.getenv("GIT_COMMIT") or "unknown"}
@app.get(f"{settings.api_v1_prefix}/whoami")
def whoami(user: dict = Depends(get_current_user)):
    """Who this session belongs to. `role` is read from the database (not from the token or the browser); null means it
    could not be read."""
    role = None
    try:
        rows = get_authed_client(user["_access_token"]).table("profiles").select("role").eq("id", user["sub"]).execute().data
        role = rows[0]["role"] if rows else "patient"
    except Exception as exc:
        logger.warning("whoami_role_unavailable error_class=%s", type(exc).__name__)
    return {"user_id": user["sub"], "email": user.get("email"), "role": role}