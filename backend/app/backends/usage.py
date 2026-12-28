"""Whose usage Loom can measure, and whose running time it can price.

Usage limits, the cost breakdown and "My usage" are for agents whose backend
reports usage (``Capability.USAGE``). AgentCore's rates for CPU and memory are
for agents on AgentCore; a run on another backend has no such cost.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.backends.base import Capability
from app.backends.registry import DEFAULT_BACKEND, UnknownBackendError, get_registry, offered_first
from app.models.agent import Agent


def backend_reports_usage(kind: str | None) -> bool:
    try:
        return get_registry().get(kind).capabilities().supports(Capability.USAGE)
    except UnknownBackendError:
        return False


def usage_in_use(db: Session) -> bool:
    """Whether an agent here reports usage, or the backend a new agent is offered first does."""
    kinds = {kind for (kind,) in db.query(Agent.backend).distinct().all()}
    return any(backend_reports_usage(kind) for kind in {offered_first(), *kinds})


def agents_without_usage(db: Session) -> list[int]:
    return [i for i, kind in db.query(Agent.id, Agent.backend).all() if not backend_reports_usage(kind)]


def agents_without_agentcore_rates(db: Session) -> list[int]:
    return [i for i, kind in db.query(Agent.id, Agent.backend).all() if (kind or DEFAULT_BACKEND) != DEFAULT_BACKEND]
