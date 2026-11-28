"""Amazon Bedrock AgentCore as a backend.

A thin layer over the services Loom already has (``services.agentcore``,
``services.deployment`` and ``services.harness``): it calls them exactly as
the routers do, so moving a call site onto the backend changes no request
that reaches AWS.

An agent deployed as an AgentCore Runtime is found by its ``runtime_id``; a
managed agent deployed through the AgentCore harness has a ``harness_id``,
and its ``arn`` is the harness ARN.
"""

from __future__ import annotations

from typing import Any, Iterator

from app.backends.base import (
    BackendError,
    BackendRef,
    Capabilities,
    Capability,
    DeploymentState,
    DeploymentStatus,
    InvokeRequest,
)
from app.services import agentcore as agentcore_service
from app.services import deployment as deployment_service
from app.services import harness as harness_service

_STATES: dict[str, DeploymentState] = {
    "CREATING": DeploymentState.CREATING,
    "READY": DeploymentState.READY,
    "ACTIVE": DeploymentState.READY,
    "UPDATING": DeploymentState.UPDATING,
    "CREATE_FAILED": DeploymentState.FAILED,
    "UPDATE_FAILED": DeploymentState.FAILED,
    "FAILED": DeploymentState.FAILED,
    "DELETING": DeploymentState.DELETING,
    "DELETE_FAILED": DeploymentState.FAILED,
}


def map_state(native: str | None) -> DeploymentState:
    """AgentCore's runtime or harness status, as a backend-neutral state."""
    if not native:
        return DeploymentState.UNKNOWN
    return _STATES.get(native.upper(), DeploymentState.UNKNOWN)


class AgentCoreBackend:
    """Agents on Amazon Bedrock AgentCore Runtime and harness."""

    kind = "agentcore"
    display_name = "Amazon Bedrock AgentCore"

    def capabilities(self) -> Capabilities:
        return Capabilities(frozenset(Capability))

    @staticmethod
    def _region(ref: BackendRef) -> str:
        region = ref.get("region")
        if not region:
            raise BackendError("AgentCore reference has no region")
        return region

    def status(self, ref: BackendRef) -> DeploymentStatus:
        region = self._region(ref)
        harness_id = ref.get("harness_id")
        if harness_id:
            raw = harness_service.get_harness(harness_id, region)
        else:
            runtime_id = ref.get("runtime_id")
            if not runtime_id:
                raise BackendError("AgentCore reference has neither runtime_id nor harness_id")
            raw = deployment_service.get_runtime(runtime_id, region)
        native = raw.get("status")
        return DeploymentStatus(
            state=map_state(native),
            native_status=native,
            reason=raw.get("failureReason") or raw.get("statusReason"),
            raw=raw,
        )

    def invoke(self, ref: BackendRef, request: InvokeRequest) -> Iterator[dict[str, Any]]:
        region = self._region(ref)
        arn = ref.get("arn")
        if not arn:
            raise BackendError("AgentCore reference has no arn")
        if ref.get("harness_id"):
            if "tool_use_id" in request.options:
                return harness_service.resume_harness_stream(
                    harness_arn=arn,
                    session_id=request.session_id,
                    region=region,
                    access_token=request.access_token,
                    actor_id=request.actor_id,
                    user_access_token=request.user_access_token,
                    **request.options,
                )
            return harness_service.invoke_harness_stream(
                harness_arn=arn,
                session_id=request.session_id,
                prompt=request.prompt,
                region=region,
                actor_id=request.actor_id,
                access_token=request.access_token,
                user_access_token=request.user_access_token,
                **request.options,
            )
        return agentcore_service.invoke_agent(
            arn=arn,
            qualifier=request.qualifier,
            session_id=request.session_id,
            prompt=request.prompt,
            region=region,
            access_token=request.access_token,
            actor_id=request.actor_id,
            user_access_token=request.user_access_token,
            **request.options,
        )
