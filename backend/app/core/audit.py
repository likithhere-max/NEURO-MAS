"""Entries in the patient's audit history (public.audit_events). Ids and states only: no clinical text."""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def record(client, patient_id: str, event: str, detail: dict, workflow_id: str | None = None) -> bool:
    """Best effort by default: a caller for which the record is mandatory must check the result."""
    row = {"patient_id": patient_id, "event": event, "detail_json": detail}
    if workflow_id:
        row["workflow_id"] = workflow_id
    try:
        client.table("audit_events").insert(row).execute()
        return True
    except Exception as exc:
        logger.error("audit_write_failed event=%s error_class=%s", event, type(exc).__name__)
        return False
