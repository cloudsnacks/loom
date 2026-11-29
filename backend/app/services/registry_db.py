"""The registry in Loom's own database.

An installation without AWS Agent Registry sets ``LOOM_REGISTRY=database``.
Records then live in ``registry_records`` with the same lifecycle (draft,
submit, approve or reject, deprecate), and every change is written to
``registry_record_events`` with who made it.

``DatabaseRegistryClient`` answers the calls ``RegistryClient`` does, with
the same dictionaries and the same botocore errors, so the routers do not
know which one they hold.
"""

from __future__ import annotations

import json
import os
import uuid
from contextvars import ContextVar
from typing import Any, Callable

from botocore.exceptions import ClientError
from fastapi import Depends
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies.auth import UserInfo, get_current_user
from app.models.registry_record import RegistryRecord, RegistryRecordEvent
from app.services.registry import RegistryClient

REGISTRY_ENV = "LOOM_REGISTRY"
DATABASE_REGISTRY_ID = "database"

# The status a record may move to, and the statuses it may move there from.
TRANSITIONS: dict[str, tuple[str, set[str]]] = {
    "PENDING_APPROVAL": ("submit", {"DRAFT", "REJECTED"}),
    "APPROVED": ("approve", {"PENDING_APPROVAL"}),
    "REJECTED": ("reject", {"PENDING_APPROVAL"}),
    "DEPRECATED": ("deprecate", {"APPROVED"}),
}

_actor: ContextVar[str | None] = ContextVar("registry_actor", default=None)


def database_registry_selected() -> bool:
    return os.getenv(REGISTRY_ENV, "").strip().lower() == "database"


async def note_registry_actor(user: UserInfo = Depends(get_current_user)) -> None:
    """Remember who is making this request, for the audit trail.

    Async on purpose: it then runs in the request's own context, which the
    endpoint's worker thread copies.
    """
    _actor.set(user.username or user.sub)


def _error(code: str, message: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}}, operation)


def _as_dict(record: RegistryRecord) -> dict[str, Any]:
    return {
        "recordId": record.record_id,
        "name": record.name,
        "displayName": record.display_name,
        "recordType": record.record_type,
        "status": record.status,
        "statusReason": record.status_reason,
        "description": record.description,
        "descriptors": json.loads(record.descriptors or "{}"),
        "recordVersion": record.record_version,
        "createdAt": record.created_at,
        "updatedAt": record.updated_at,
    }


class DatabaseRegistryClient(RegistryClient):
    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        if session_factory is None:
            from app.db import SessionLocal

            session_factory = SessionLocal
        self._session_factory = session_factory
        self.registry_id = DATABASE_REGISTRY_ID
        self.region = ""
        self.control = None
        self.data = None

    def _run(self, work: Callable[[Session], dict[str, Any]]) -> dict[str, Any]:
        db = self._session_factory()
        try:
            result = work(db)
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _get(db: Session, record_id: str, operation: str) -> RegistryRecord:
        record = db.query(RegistryRecord).filter(RegistryRecord.record_id == record_id).first()
        if record is None:
            raise _error("ResourceNotFoundException", f"Registry record {record_id} not found", operation)
        return record

    @staticmethod
    def _log(db: Session, record: RegistryRecord, action: str, from_status: str | None, reason: str | None = None) -> None:
        db.add(RegistryRecordEvent(
            record_id=record.record_id,
            record_name=record.display_name,
            action=action,
            from_status=from_status,
            to_status=None if action == "delete" else record.status,
            reason=reason,
            actor=_actor.get(),
        ))

    def get_registry(self) -> dict[str, Any]:
        return {"registryId": self.registry_id, "name": "Database", "status": "READY"}

    def create_record(
        self,
        name: str,
        display_name: str,
        record_type: str,
        descriptors: dict[str, Any],
        record_version: str,
        description: str | None = None,
    ) -> dict[str, Any]:
        def work(db: Session) -> dict[str, Any]:
            record = RegistryRecord(
                record_id=uuid.uuid4().hex,
                name=name,
                display_name=display_name,
                record_type=record_type,
                status="DRAFT",
                description=description,
                descriptors=json.dumps(descriptors),
                record_version=record_version,
            )
            db.add(record)
            try:
                db.flush()
            except IntegrityError:
                raise _error("ConflictException", f"A registry record named {name!r} already exists", "CreateRegistryRecord") from None
            self._log(db, record, "create", None)
            db.flush()
            db.refresh(record)
            return _as_dict(record)

        return self._run(work)

    def get_record(self, record_id: str) -> dict[str, Any]:
        return self._run(lambda db: _as_dict(self._get(db, record_id, "GetRegistryRecord")))

    def wait_for_record(self, record_id: str, poll_interval: int = 5) -> dict[str, Any]:
        return self.get_record(record_id)

    def list_records(self) -> dict[str, Any]:
        return self._run(lambda db: {
            "registryRecords": [_as_dict(r) for r in db.query(RegistryRecord).order_by(RegistryRecord.created_at).all()],
        })

    def update_record_status(self, record_id: str, status: str, reason: str) -> dict[str, Any]:
        if status not in TRANSITIONS:
            raise _error("ValidationException", f"A record cannot be moved to {status}", "UpdateRegistryRecordStatus")
        action, sources = TRANSITIONS[status]

        def work(db: Session) -> dict[str, Any]:
            record = self._get(db, record_id, "UpdateRegistryRecordStatus")
            if record.status not in sources:
                raise _error(
                    "ConflictException",
                    f"A record that is {record.status} cannot be moved to {status}; it must be {' or '.join(sorted(sources))}",
                    "UpdateRegistryRecordStatus",
                )
            previous = record.status
            record.status = status
            record.status_reason = reason or None
            self._log(db, record, action, previous, reason or None)
            db.flush()
            db.refresh(record)
            return _as_dict(record)

        return self._run(work)

    def submit_for_approval(self, record_id: str) -> dict[str, Any]:
        return self.update_record_status(record_id, "PENDING_APPROVAL", "")

    def approve_record(self, record_id: str, reason: str = "Approved via Loom") -> dict[str, Any]:
        return self.update_record_status(record_id, "APPROVED", reason)

    def reject_record(self, record_id: str, reason: str) -> dict[str, Any]:
        return self.update_record_status(record_id, "REJECTED", reason)

    def update_record(
        self,
        record_id: str,
        display_name: str,
        descriptors: dict[str, Any],
        record_version: str,
        description: str | None = None,
    ) -> dict[str, Any]:
        def work(db: Session) -> dict[str, Any]:
            record = self._get(db, record_id, "UpdateRegistryRecord")
            record.display_name = display_name
            record.descriptors = json.dumps(descriptors)
            record.record_version = record_version
            if description:
                record.description = description
            self._log(db, record, "update", record.status)
            db.flush()
            db.refresh(record)
            return _as_dict(record)

        return self._run(work)

    def delete_record(self, record_id: str) -> dict[str, Any]:
        def work(db: Session) -> dict[str, Any]:
            record = self._get(db, record_id, "DeleteRegistryRecord")
            self._log(db, record, "delete", record.status)
            db.delete(record)
            return {}

        return self._run(work)

    def search_records(self, query: str, max_results: int = 10) -> dict[str, Any]:
        """Approved records whose name or description contains every word of the query."""
        words = query.lower().split()

        def work(db: Session) -> dict[str, Any]:
            approved = db.query(RegistryRecord).filter(RegistryRecord.status == "APPROVED").order_by(RegistryRecord.display_name).all()
            hits = [
                r for r in approved
                if all(w in f"{r.name} {r.display_name} {r.description or ''}".lower() for w in words)
            ]
            return {"results": [_as_dict(r) for r in hits[:max_results]]}

        return self._run(work)
