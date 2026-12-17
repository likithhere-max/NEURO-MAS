"""
Each of the seven agents (and the orchestrator's other participants), broken in each way, one at a time: the
assessment still completes, says it is degraded, keeps the emergency, and records no patient words about the fault.
"""
import asyncio
import json

import pytest

import app.orchestrator.orchestrator as orch
from app.agents.registry import AGENT_DEPENDENCIES, get_agent
from app.schemas.agent import AgentStatus
from app.schemas.patient_state import PatientState

SECRET = "my name is Asha and my hands shake"
EMERGENCY = "sudden weakness down one side and slurred speech"


class _Settings:
    agent_timeout_seconds, workflow_deadline_seconds, max_agent_concurrency = 0.5, 20.0, 4


async def _raise(task, state):
    raise ValueError(f"could not read: {SECRET}")


async def _hang(task, state):
    await asyncio.sleep(30)


async def _nothing(task, state):
    return None


async def _wrong_type(task, state):
    return {"status": "completed", "note": SECRET}


FAULTS = {"raises": _raise, "hangs": _hang, "returns_nothing": _nothing, "returns_the_wrong_type": _wrong_type}


@pytest.mark.parametrize("fault", FAULTS)
@pytest.mark.parametrize("agent", AGENT_DEPENDENCIES)
async def test_one_broken_agent(monkeypatch, agent, fault):
    monkeypatch.setattr(orch, "get_settings", lambda: _Settings())
    monkeypatch.setattr(get_agent(agent), "execute", FAULTS[fault])
    state = await orch.run_workflow(patient_id="p", trigger_reason="t", patient_state=PatientState(patient_id="p"),
                                    input_payload={"symptoms": [{"name": "patient report", "free_text": EMERGENCY}]})
    assert state.status == "completed" and state.degraded and agent in state.failed_agents
    assert set(state.agent_results) == set(AGENT_DEPENDENCIES)
    assert state.agent_results[agent].status in (AgentStatus.FAILED, AgentStatus.TIMED_OUT)
    assert state.agent_results[agent].requires_human_review
    assert state.is_emergency
    assert state.proposed_actions[0].action_type == "emergency_escalation"
    fault_records = [e for e in state.audit_events if e["event"] in ("agent_failed", "agent_timed_out")]
    assert fault_records and SECRET not in json.dumps(fault_records)
    assert SECRET not in " ".join(state.agent_results[agent].warnings)
