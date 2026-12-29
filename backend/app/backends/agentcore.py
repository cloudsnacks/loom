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
    AgentSpec,
    BackendError,
    BackendRef,
    Capabilities,
    Capability,
    Deployment,
    DeploymentState,
    DeploymentStatus,
    InvokeRequest,
    ResumeRequest,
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

    @staticmethod
    def _runtime_id(ref: BackendRef) -> str:
        runtime_id = ref.get("runtime_id")
        if not runtime_id:
            raise BackendError("AgentCore reference has neither runtime_id nor harness_id")
        return runtime_id

    @staticmethod
    def _status_of(raw: dict[str, Any]) -> DeploymentStatus:
        native = raw.get("status")
        return DeploymentStatus(
            state=map_state(native),
            native_status=native,
            reason=raw.get("failureReason") or raw.get("statusReason"),
            raw=raw,
        )

    def deploy(self, spec: AgentSpec) -> Deployment:
        region = spec.options.get("region")
        if spec.managed:
            raw = harness_service.create_harness(name=spec.name, **spec.options)
            data = {"arn": raw.get("arn") or raw.get("harnessArn"), "harness_id": raw.get("harnessId")}
        else:
            raw = deployment_service.create_runtime(name=spec.name, description=spec.description, **spec.options)
            data = {"arn": raw.get("agentRuntimeArn"), "runtime_id": raw.get("agentRuntimeId")}
        data["region"] = region
        ref = BackendRef(self.kind, {k: v for k, v in data.items() if v})
        return Deployment(ref=ref, status=self._status_of(raw), raw=raw)

    def update(self, ref: BackendRef, spec: AgentSpec) -> Deployment:
        region = self._region(ref)
        harness_id = ref.get("harness_id")
        if harness_id:
            raw = harness_service.update_harness(harness_id=harness_id, region=region, **spec.options)
        else:
            options = dict(spec.options)
            # update_runtime keeps a description it isn't given and removes one given as None.
            if spec.description is not None:
                options["description"] = spec.description or None
            raw = deployment_service.update_runtime(runtime_id=self._runtime_id(ref), region=region, **options)
        return Deployment(ref=ref, status=self._status_of(raw), raw=raw)

    def status(self, ref: BackendRef) -> DeploymentStatus:
        region = self._region(ref)
        harness_id = ref.get("harness_id")
        if harness_id:
            raw = harness_service.get_harness(harness_id, region)
        else:
            raw = deployment_service.get_runtime(self._runtime_id(ref), region)
        return self._status_of(raw)

    def delete(self, ref: BackendRef) -> None:
        region = self._region(ref)
        harness_id = ref.get("harness_id")
        if harness_id:
            harness_service.delete_harness(harness_id, region)
        else:
            deployment_service.delete_runtime(self._runtime_id(ref), region)

    def resume(self, ref: BackendRef, request: ResumeRequest) -> Iterator[dict[str, Any]]:
        # AgentCore never yields a pause chunk: its approvals and elicitations are
        # answered by invoking again with the response in the request's options.
        raise BackendError("AgentCore turns are resumed through invoke")

    def invoke(self, ref: BackendRef, request: InvokeRequest) -> Iterator[dict[str, Any]]:
        region = self._region(ref)
        arn = ref.get("arn")
        if not arn:
            raise BackendError("AgentCore reference has no arn")
        if ref.get("harness_id"):
            if "results" in request.options:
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
