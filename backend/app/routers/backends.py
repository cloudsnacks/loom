"""Which backends this installation has, and what each can do.

The frontend reads these to offer a backend when an agent is created and to
show a capability an agent's backend lacks as unavailable.
"""

import logging
from dataclasses import asdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.backends import backend_for, get_registry
from app.backends.options import option_fields
from app.backends.registry import offered_first
from app.backends.usage import usage_in_use
from app.db import get_db
from app.dependencies.auth import UserInfo, get_current_user, require_scopes
from app.routers.utils import get_agent_or_404

router = APIRouter(tags=["backends"])
logger = logging.getLogger(__name__)


class OptionChoiceInfo(BaseModel):
    value: str
    label: str
    help: str


class OptionFieldInfo(BaseModel):
    name: str
    label: str
    kind: str
    help: str
    required: bool
    managed: bool | None
    choices: list[OptionChoiceInfo] = []
    default: str = ""


class BackendInfo(BaseModel):
    kind: str
    display_name: str
    default: bool
    capabilities: list[str]
    option_fields: list[OptionFieldInfo] = []
    models: list[str] = []


class AgentBackendInfo(BaseModel):
    agent_id: int
    kind: str
    display_name: str
    capabilities: list[str]


def _models(backend: object) -> list[str]:
    """The models the backend offers. None when it lists none or cannot be reached,
    so the form falls back to a free-text model."""
    try:
        return list(getattr(backend, "models", lambda: ())())
    except Exception:
        logger.warning("Backend %s could not list its models", getattr(backend, "kind", "?"), exc_info=True)
        return []


@router.get("/api/backends", response_model=list[BackendInfo])
def list_backends(user: UserInfo = Depends(require_scopes("agent:read"))) -> list[BackendInfo]:
    default = offered_first()
    return [
        BackendInfo(
            kind=b.kind,
            display_name=b.display_name,
            default=b.kind == default,
            capabilities=b.capabilities().as_list(),
            option_fields=[OptionFieldInfo(**asdict(f)) for f in option_fields(b)],
            models=_models(b),
        )
        for b in get_registry().all()
    ]


class UsageInfo(BaseModel):
    in_use: bool


@router.get("/api/backends/usage", response_model=UsageInfo)
def get_usage_in_use(user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)) -> UsageInfo:
    """Whether the frontend shows usage limits, the cost breakdown and "My usage"."""
    return UsageInfo(in_use=usage_in_use(db))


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
