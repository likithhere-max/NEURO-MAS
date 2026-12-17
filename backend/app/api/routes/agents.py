from __future__ import annotations

from fastapi import APIRouter, Depends

from app.agents.registry import WORKFLOW_STAGES, all_agents
from app.services.auth import get_current_user

router = APIRouter(prefix="/agents", tags=["agents"], dependencies=[Depends(get_current_user)])


@router.get("/status")
def agents_status():
    agents = all_agents()
    return {
        "agents": [
            {
                "name": a.name,
                "capabilities": a.capabilities,
                "reliability_weight": a.reliability_weight,
            }
            for a in agents.values()
        ],
        "workflow_stages": WORKFLOW_STAGES,
    }
