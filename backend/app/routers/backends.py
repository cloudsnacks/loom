"""Which backends this installation has, and what each can do.

The frontend reads these to offer a backend when an agent is created and to
show a capability an agent's backend lacks as unavailable.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.backends import DEFAULT_BACKEND, backend_for, get_registry
from app.db import get_db
from app.dependencies.auth import UserInfo, require_scopes
from app.routers.utils import get_agent_or_404

router = APIRouter(tags=["backends"])


class BackendInfo(BaseModel):
    kind: str
    display_name: str
    default: bool
    capabilities: list[str]


class AgentBackendInfo(BaseModel):
    agent_id: int
    kind: str
    display_name: str
    capabilities: list[str]


@router.get("/api/backends", response_model=list[BackendInfo])
def list_backends(user: UserInfo = Depends(require_scopes("agent:read"))) -> list[BackendInfo]:
    return [
        BackendInfo(
            kind=b.kind,
            display_name=b.display_name,
            default=b.kind == DEFAULT_BACKEND,
            capabilities=b.capabilities().as_list(),
        )
        for b in get_registry().all()
    ]


@router.get("/api/agents/{agent_id}/backend", response_model=AgentBackendInfo)
def get_agent_backend(
    agent_id: int,
    db: Session = Depends(get_db),
    user: UserInfo = Depends(require_scopes("agent:read")),
) -> AgentBackendInfo:
    agent = get_agent_or_404(agent_id, db, user)
    backend, ref = backend_for(agent)
    return AgentBackendInfo(
        agent_id=agent.id,
        kind=ref.kind,
        display_name=backend.display_name,
        capabilities=backend.capabilities().as_list(),
    )
