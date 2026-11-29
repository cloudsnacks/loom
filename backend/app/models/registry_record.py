"""Registry records kept in Loom's own database, and what happened to them.

Used when the registry is the database instead of AWS Agent Registry (see
``app.services.registry_db``).
"""
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.sql import func

from app.db import Base


class RegistryRecord(Base):
    __tablename__ = "registry_records"
    record_id = Column(String, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    display_name = Column(String, nullable=False)
    record_type = Column(String, nullable=False)  # AGENT, MCP, SKILL, CUSTOM
    status = Column(String, nullable=False, default="DRAFT")
    status_reason = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    descriptors = Column(Text, nullable=False, default="{}")  # JSON
    record_version = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class RegistryRecordEvent(Base):
    """One entry of the audit trail. Kept after its record is deleted."""

    __tablename__ = "registry_record_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    record_id = Column(String, nullable=False, index=True)
    record_name = Column(String, nullable=False)
    action = Column(String, nullable=False)  # create, update, submit, approve, reject, deprecate, delete
    from_status = Column(String, nullable=True)
    to_status = Column(String, nullable=True)
    reason = Column(Text, nullable=True)
    actor = Column(String, nullable=True)  # null when Loom did it itself, e.g. registering a deployed agent
    created_at = Column(DateTime, nullable=False, server_default=func.now())
