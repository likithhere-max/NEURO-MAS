"""Entries in the patient's audit history (public.audit_events). Ids and states only: no clinical text."""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def record(client, patient_id: str, event: str, detail: dict, workflow_id: str | None = None,
           actor_id: str | None = None) -> bool:
    """Best effort by default: a caller for which the record is mandatory must check the result.
    `client` is the server writer (app.core.server_writes) once results are server-controlled; the database then cannot
    stamp the actor from a login, so the caller passes it. Without server control the database stamps it itself."""
    row = {"patient_id": patient_id, "event": event, "detail_json": detail}
    if actor_id:
        row["actor_id"] = actor_id
    if workflow_id:
        row["workflow_id"] = workflow_id
    try:
        client.table("audit_events").insert(row).execute()
        return True
    except Exception as exc:
        logger.error("audit_write_failed event=%s error_class=%s", event, type(exc).__name__)
        return False
