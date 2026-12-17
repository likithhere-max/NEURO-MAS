"""The hardening migration can be re-run and rolled back, and the earlier (weaker) behaviour is what rollback restores."""
from __future__ import annotations

import uuid

import httpx
import pytest

from tests.local_db import stack as S


@pytest.fixture(scope="module")
def stack():
    if S.missing_requirement():
        pytest.skip(f"local database tests need: {S.missing_requirement()}")
    s = S.LocalStack().start()
    yield s
    s.stop()


def forge(stack, patient_id, token):
    return httpx.post(f"{stack.url}/rest/v1/actions", trust_env=False,
                      headers={"apikey": stack.anon_key, "Authorization": f"Bearer {token}"},
                      json={"patient_id": patient_id, "action_type": "x", "status": "executed",
                            "requires_human_approval": True}).status_code


def test_hardening_can_be_rerun_rolled_back_and_reapplied(stack):
    user = stack.create_user("p@local.test", role="patient")
    pid = str(uuid.uuid4())
    stack.sql(f"insert into patients (id, full_name, user_id) values ('{pid}', 'p', '{user}')")
    token = stack.token(user, "p@local.test")
    stack.apply("migration_phase9_access_hardening")            # second run
    assert forge(stack, pid, token) == 403
    stack.apply("rollback_phase9_access_hardening")
    assert forge(stack, pid, token) == 201                      # documents exactly what is open without the migration
    stack.apply("migration_phase9_access_hardening")
    assert forge(stack, pid, token) == 403
