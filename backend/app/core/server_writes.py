"""The one place that hands out the server-only database client for tables patients must not write directly.

Why: results of an assessment (workflows, agent_event_log, symptom_assessments), the audit log, actions, alerts and the
assistant's chat replies used to be written with the signed-in user's own login. The database therefore had to let a
patient write to them, and a patient who called the database API directly could rewrite their own result or add a
risk-log entry that a clinician would later read. migration_phase12_server_controlled_results.sql removes those rights.
From then on only this server writes those tables, with the server-only key, and only after the caller has shown, with
THEIR login and row-level security, that they can access the patient.

The server-only key bypasses row-level security: never use it for a request without that check, and never return it to
a caller. Read-only requests keep using the user's own client.
"""
from __future__ import annotations

import logging

from fastapi import HTTPException

from app.core import supabase_client
from app.core.config import get_settings

logger = logging.getLogger("neuromas.server_writes")


def server_writer(user_client, patient_id: str):
    """The client to use for protected-table writes about `patient_id`.

    Switched off (returns `user_client` unchanged) only when SERVER_CONTROLLED_RESULTS is false, i.e. local development.
    Raises 404 when the caller's own login cannot see the patient, so it can never be used to write about someone else.
    """
    if not get_settings().results_are_server_controlled:
        return user_client
    if not patient_id or not user_client.table("patients").select("id").eq("id", patient_id).execute().data:
        raise HTTPException(404, "patient not found")
    try:
        return supabase_client.get_supabase_admin_client()
    except RuntimeError:
        logger.error("server_writer_unavailable: SUPABASE_SECRET_KEY is not configured")
        raise HTTPException(503, "The service is not configured to save results.")
