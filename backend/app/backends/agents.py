"""Agents on a backend other than the default.

The agents and invocations routers hand over to this module when an agent's
backend is not AgentCore, after they have authorized the caller for the agent
(or, on create, for the group it is created in). Everything here goes through ``AgentBackend`` and
knows nothing about any one backend: the request's name, description, model
and system prompt go into an ``AgentSpec``, and ``backend_options`` from the
request is passed through for whatever else that backend reads.

Such an agent is stored with ``source = "backend"``, so the AgentCore-only
branches in the routers (which test for ``deploy`` and ``harness``) never run
for it. The columns AgentCore agents fill (``arn``, ``runtime_id``,
``region``, ``account_id``) are not null in the schema; here ``arn`` holds a
URI built from the backend reference and the others hold the name or nothing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from typing import Any, AsyncGenerator

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.backends.base import (
    AgentSpec,
    BackendError,
    Capability,
    DeploymentState,
    DeploymentStatus,
    InvokeRequest,
    Pause,
    ResumeRequest,
    ToolDecision,
)
from app.backends.options import check_options
from app.backends.registry import DEFAULT_BACKEND, UnknownBackendError, backend_for, get_registry
from app.dependencies.auth import UserInfo
from app.models.agent import Agent
from app.models.config_entry import ConfigEntry
from app.models.invocation import Invocation
from app.models.session import InvocationSession
from app.services.latency import compute_client_duration
from app.services.token_usage import USAGE_SOURCE_AGENT

logger = logging.getLogger(__name__)

SOURCE = "backend"


def is_backend_agent(agent: Agent) -> bool:
    """Whether the agent runs on a backend other than the default."""
    return (agent.backend or DEFAULT_BACKEND) != DEFAULT_BACKEND


def _apply_status(agent: Agent, deployment_status: DeploymentStatus) -> None:
    state = deployment_status.state
    agent.status = state.value.upper()
    agent.status_reason = deployment_status.reason
    agent.deployment_status = "failed" if state == DeploymentState.FAILED else "deployed"
    agent.last_refreshed_at = datetime.utcnow()
    if state == DeploymentState.READY:
        agent.endpoint_name = "DEFAULT"
        agent.endpoint_status = "READY"


def _register(agent: Agent) -> None:
    """Give a ready agent a draft registry record, as an AgentCore agent gets one when it deploys.

    Does nothing without a registry. A failure is logged and tried again at
    the next status read: the agent runs whether or not it is registered.
    """
    if agent.status != "READY" or agent.registry_record_id:
        return
    from app.services.registry import get_registry_client

    client = get_registry_client()
    if not client.registry_id:
        return
    try:
        descriptors = client.build_agent_descriptors(agent)
        # The card Loom builds names AgentCore's invoke URL; this agent is reached at its backend.
        card = json.loads(descriptors["a2aAgentCard"]["data"])
        card["url"] = agent.arn
        descriptors["a2aAgentCard"]["data"] = json.dumps(card)
        created = client.create_record(
            # Names are unique in the registry, and only per backend among agents.
            name=f"{agent.backend}-{agent.name}",
            display_name=agent.name,
            record_type="AGENT",
            descriptors=descriptors,
            record_version="1",
            description=agent.description,
        )
        record_id = created.get("recordId", "")
        if record_id:
            agent.registry_record_id = record_id
            agent.registry_status = client.wait_for_record(record_id).get("status", "DRAFT")
    except Exception as exc:
        logger.warning("Could not register agent %s in the registry: %s", agent.id, exc)


def _unregister(agent: Agent) -> None:
    if not agent.registry_record_id:
        return
    from app.services.registry import get_registry_client

    try:
        get_registry_client().delete_record(agent.registry_record_id)
    except Exception as exc:
        logger.warning("Could not delete the registry record of agent %s: %s", agent.id, exc)


def create(request: Any, system_prompt: str, tags: dict[str, str], db: Session) -> Agent:
    """Deploy the agent an ``AgentCreateRequest`` describes on ``request.backend``."""
    if not request.name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Field 'name' is required")
    try:
        backend = get_registry().get(request.backend)
    except UnknownBackendError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown backend '{request.backend}'. Available: {get_registry().kinds()}",
        ) from None
    managed = request.source == "harness"
    needed = Capability.MANAGED_NO_CODE if managed else Capability.CUSTOM_CODE
    if not backend.capabilities().supports(needed):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{backend.display_name} cannot run {'managed' if managed else 'custom code'} agents",
        )
    existing = db.query(Agent).filter(Agent.name == request.name, Agent.backend == backend.kind).first()
    if existing:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"An agent named '{request.name}' already exists on {backend.display_name} (id={existing.id})",
        )

    if wrong := check_options(backend, managed, request.backend_options or {}):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=wrong)

    options: dict[str, Any] = {
        "model_id": request.model_id,
        "system_prompt": system_prompt,
        "tags": tags,
        **(request.backend_options or {}),
    }
    try:
        deployment = backend.deploy(
            AgentSpec(name=request.name, description=request.description, managed=managed, options=options)
        )
    except BackendError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"Failed to deploy agent: {exc}") from exc

    ref = deployment.ref.data
    agent = Agent(
        arn=f"{backend.kind}://" + "/".join(str(ref[key]) for key in sorted(ref)),
        runtime_id=request.name,
        name=request.name,
        description=request.description,
        region="",
        account_id="",
        source=SOURCE,
        backend=backend.kind,
        backend_ref=json.dumps(ref),
        deployed_at=datetime.utcnow(),
    )
    agent.set_available_qualifiers(["DEFAULT"])
    agent.set_tags(tags)
    if request.model_id:
        agent.set_allowed_model_ids(request.allowed_model_ids or [request.model_id])
    _apply_status(agent, deployment.status)
    db.add(agent)
    db.flush()
    # The agent page reads the model from this entry, as it does for every agent.
    db.add(ConfigEntry(
        agent_id=agent.id,
        key="AGENT_CONFIG_JSON",
        value=json.dumps({"model_id": request.model_id, "managed": managed}),
        is_secret=False,
        source="env_var",
    ))
    _register(agent)
    db.commit()
    db.refresh(agent)
    return agent


def refresh_status(agent: Agent, db: Session) -> None:
    """Read the agent's state from its backend into the row.

    An agent being deleted whose backend no longer has it is removed, and the
    caller gets 404, as for an AgentCore agent.
    """
    backend, ref = backend_for(agent)
    try:
        _apply_status(agent, backend.status(ref))
        _register(agent)
    except Exception as exc:
        logger.warning("Failed to read status of agent %s on %s: %s", agent.id, backend.kind, exc)
        if agent.status == "DELETING":
            _remove(agent, db)
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Agent deleted") from exc
    db.commit()
    db.refresh(agent)


def _remove(agent: Agent, db: Session) -> None:
    session_ids = [
        s.session_id
        for s in db.query(InvocationSession.session_id).filter(InvocationSession.agent_id == agent.id).all()
    ]
    if session_ids:
        db.query(Invocation).filter(Invocation.session_id.in_(session_ids)).delete(synchronize_session="fetch")
    db.query(InvocationSession).filter(InvocationSession.agent_id == agent.id).delete()
    db.delete(agent)
    db.flush()
    db.commit()


def delete(agent: Agent, cleanup: bool, db: Session) -> None:
    """Remove the agent from Loom, and from its backend when ``cleanup`` is set.

    If the backend refuses, the row stays, so Loom never forgets an agent
    that is still running.
    """
    if cleanup:
        backend, ref = backend_for(agent)
        try:
            backend.delete(ref)
        except BackendError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"Failed to delete agent: {exc}") from exc
    _unregister(agent)
    _remove(agent, db)


PAUSE_TIMEOUT_SECONDS = 300.0


async def _ask_person(
    pause: Pause, resume: ResumeRequest, session: InvocationSession
) -> AsyncGenerator[tuple[str, dict[str, Any]], None]:
    """Put a pause to the person through Loom's approval and elicitation dialogs.

    Yields the events those dialogs listen for and fills ``resume`` with what
    the person decided. No answer within the timeout counts as a refusal.
    """
    from app.routers.approvals import create_approval_request, wait_for_approval

    decisions: list[ToolDecision] = []
    for call in pause.tool_calls:
        request_id = create_approval_request(requester_id=session.user_id)
        yield "approval_request", {
            "request_id": request_id,
            "tool_name": call.name,
            "tool_input_summary": (json.dumps(call.arguments) if call.arguments else pause.hint)[:200],
            "policy_name": "",
            "policy_type": "backend",
            "approval_mode": "require_approval",
            "timeout_seconds": int(PAUSE_TIMEOUT_SECONDS),
            "session_id": session.session_id,
        }
        decision = await wait_for_approval(request_id, timeout=PAUSE_TIMEOUT_SECONDS)
        outcome = decision.get("decision", "timeout")
        yield "approval_resolved", {
            "request_id": request_id,
            "status": outcome,
            "decided_by": decision.get("decided_by"),
            "reason": decision.get("reason"),
        }
        decisions.append(ToolDecision(id=call.id, approved=outcome == "approved", reason=decision.get("reason")))
    resume.decisions = tuple(decisions)

    if pause.questions:
        request_id = create_approval_request(requester_id=session.user_id)
        properties: dict[str, Any] = {}
        for index, question in enumerate(pause.questions):
            field: dict[str, Any] = {"type": "string", "description": question.question}
            if question.choices:
                field["enum"] = list(question.choices)
            properties[f"answer_{index}"] = field
        yield "elicitation_request", {
            "elicitation_id": request_id,
            "request_id": request_id,
            # Each question is shown with its own field, so no message repeats them.
            "message": "",
            "schema": {"type": "object", "properties": properties, "required": list(properties)},
        }
        decision = await wait_for_approval(request_id, timeout=PAUSE_TIMEOUT_SECONDS)
        if decision.get("decision") == "approved":
            content = decision.get("content") or {}
            resume.answers = tuple(
                (str(content[key]),) if content.get(key) not in (None, "") else () for key in properties
            )


async def invoke_events(
    agent: Agent,
    session: InvocationSession,
    invocation: Invocation,
    db: Session,
    client_invoke_time: float,
    prompt: str,
    actor_id: str | None,
    access_token: str | None,
    user_access_token: str | None,
) -> AsyncGenerator[tuple[str, dict[str, Any]], None]:
    """Invoke the agent on its backend; yields the (event, data) pairs of Loom's invoke stream."""
    session_id = session.session_id
    invocation.client_invoke_time = client_invoke_time
    invocation.status = "streaming"
    session.status = "streaming"
    db.commit()
    yield "session_start", {
        "session_id": session_id,
        "invocation_id": invocation.invocation_id,
        "client_invoke_time": client_invoke_time,
        "user_id": session.user_id,
        "has_token": bool(access_token or user_access_token),
    }

    response_chunks: list[str] = []
    input_tokens = output_tokens = 0
    try:
        backend, ref = backend_for(agent)
        chunks = backend.invoke(ref, InvokeRequest(
            session_id=session_id,
            prompt=prompt,
            qualifier=session.qualifier,
            actor_id=actor_id,
            access_token=access_token,
            user_access_token=user_access_token,
        ))
        sentinel = object()
        while True:
            chunk = await asyncio.to_thread(next, chunks, sentinel)
            if chunk is sentinel:
                break
            kind, content = chunk.get("type"), chunk.get("content")
            if kind == "text":
                response_chunks.append(content)
                yield "chunk", {"text": content}
            elif kind == "structured" and isinstance(content, dict):
                tool_use = content.get("tool_use")
                if isinstance(tool_use, dict) and tool_use.get("name"):
                    yield "tool_use", {"name": tool_use["name"]}
            elif kind == "metadata" and isinstance(content, dict):
                input_tokens = content.get("input_tokens", 0)
                output_tokens = content.get("output_tokens", 0)
                if backend.capabilities().supports(Capability.USAGE):
                    invocation.usage_source = USAGE_SOURCE_AGENT
            elif kind == "pause" and isinstance(content, Pause):
                # The stream ends after a pause; the turn goes on in a new one.
                resume = ResumeRequest(
                    session_id=session_id,
                    token=content.token,
                    actor_id=actor_id,
                    access_token=access_token,
                    user_access_token=user_access_token,
                )
                async for event in _ask_person(content, resume, session):
                    yield event
                chunks = backend.resume(ref, resume)

        client_done_time = time.time()
        invocation.client_done_time = client_done_time
        invocation.client_duration_ms = compute_client_duration(client_invoke_time, client_done_time)
        invocation.response_text = "".join(response_chunks) or None
        # Only what the backend reported: no estimate is made when it reports none.
        invocation.input_tokens = input_tokens
        invocation.output_tokens = output_tokens
        invocation.cost_source = backend.kind
        invocation.status = "complete"
        session.status = "complete"
        db.commit()
        yield "session_end", {
            "session_id": session_id,
            "invocation_id": invocation.invocation_id,
            "request_id": None,
            "qualifier": session.qualifier,
            "client_invoke_time": client_invoke_time,
            "client_done_time": client_done_time,
            "client_duration_ms": invocation.client_duration_ms,
            "cold_start_latency_ms": None,
            "agent_start_time": None,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "estimated_cost": None,
            "compute_cost": None,
            "compute_cpu_cost": None,
            "compute_memory_cost": None,
            "memory_retrievals": None,
            "memory_events_sent": None,
            "memory_estimated_cost": None,
            "stm_cost": None,
            "ltm_cost": None,
        }
    except Exception as exc:
        logger.error("Invocation failed for agent %s session %s: %s", agent.id, session_id, exc)
        client_done_time = time.time()
        invocation.client_done_time = client_done_time
        invocation.client_duration_ms = compute_client_duration(client_invoke_time, client_done_time)
        invocation.status = "error"
        invocation.error_message = str(exc)
        session.status = "error"
        db.commit()
        yield "error", {"message": f"Invocation failed: {exc}"}
