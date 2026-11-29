"""The audit trail of the registry in Loom's database.

Empty when the registry is AWS Agent Registry, which keeps its own.
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies.auth import UserInfo, require_scopes
from app.models.registry_record import RegistryRecordEvent

router = APIRouter(prefix="/api/registry", tags=["registry"])


class RegistryEventResponse(BaseModel):
    id: int
    record_id: str
    record_name: str
    action: str
    from_status: str | None
    to_status: str | None
    reason: str | None
    actor: str | None
    created_at: str


@router.get("/events", response_model=list[RegistryEventResponse])
def list_registry_events(
    record_id: str | None = Query(None, description="Only this record's events"),
    limit: int = Query(200, ge=1, le=1000),
    user: UserInfo = Depends(require_scopes("registry:read")),
    db: Session = Depends(get_db),
) -> list[RegistryEventResponse]:
    """What happened to registry records, newest first."""
    query = db.query(RegistryRecordEvent)
    if record_id:
        query = query.filter(RegistryRecordEvent.record_id == record_id)
    events = query.order_by(RegistryRecordEvent.id.desc()).limit(limit).all()
    return [
        RegistryEventResponse(
            id=e.id, record_id=e.record_id, record_name=e.record_name, action=e.action,
            from_status=e.from_status, to_status=e.to_status, reason=e.reason, actor=e.actor,
            created_at=e.created_at.isoformat() if e.created_at else "",
        )
        for e in events
    ]
