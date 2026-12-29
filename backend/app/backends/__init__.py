"""Agent backends: where an agent runs, behind one interface.

Loom's first and default backend is Amazon Bedrock AgentCore. Other backends
(for example a self-hosted one) are added as plugins: a package exposes a
factory under the ``loom.backends`` entry point group, and the registry loads
it at startup. See ``FORK_PATCHES.md`` at the repository root.
"""

from app.backends.base import (
    AgentBackend,
    AgentSpec,
    BackendError,
    BackendRef,
    Capabilities,
    Capability,
    Deployment,
    DeploymentState,
    DeploymentStatus,
    InvokeRequest,
    OptionChoice,
    OptionField,
    Pause,
    PendingQuestion,
    PendingToolCall,
    ResumeRequest,
    ToolDecision,
)
from app.backends.registry import (
    DEFAULT_BACKEND,
    BackendRegistry,
    UnknownBackendError,
    backend_for,
    get_registry,
)

__all__ = [
    "AgentBackend",
    "AgentSpec",
    "BackendError",
    "BackendRef",
    "BackendRegistry",
    "Capabilities",
    "Capability",
    "DEFAULT_BACKEND",
    "Deployment",
    "DeploymentState",
    "DeploymentStatus",
    "InvokeRequest",
    "OptionChoice",
    "OptionField",
    "Pause",
    "PendingQuestion",
    "PendingToolCall",
    "ResumeRequest",
    "ToolDecision",
    "UnknownBackendError",
    "backend_for",
    "get_registry",
]
