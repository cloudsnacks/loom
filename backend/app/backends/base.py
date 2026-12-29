"""The types every agent backend shares.

A backend runs agents somewhere: Amazon Bedrock AgentCore, or a self-hosted
platform added as a plugin. Routers and services talk to a backend through
``AgentBackend`` instead of calling a provider's API directly, so an agent can
move between backends without its callers changing.

The interface covers an agent's lifecycle (deploy, update, status, delete)
and invoking it. What a provider needs around those calls (for AgentCore:
IAM roles, artifacts, credential providers) is still prepared by the agents
router, which then makes the call through the backend.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterator, Protocol, runtime_checkable


class Capability(str, Enum):
    """Something a backend can do that not every backend can.

    The frontend reads these per agent and shows a capability the agent's
    backend lacks as unavailable, with the reason, instead of hiding it.
    """

    INVOKE = "invoke"
    STREAMING = "streaming"
    MANAGED_NO_CODE = "managed_no_code"
    CUSTOM_CODE = "custom_code"
    MEMORY = "memory"
    CODE_INTERPRETER = "code_interpreter"
    BROWSER = "browser"
    GUARDRAILS = "guardrails"
    EVALUATIONS = "evaluations"
    ONLINE_EVALUATIONS = "online_evaluations"
    HUMAN_IN_THE_LOOP = "human_in_the_loop"
    CHECKPOINTS = "checkpoints"
    VPC = "vpc"
    REGISTRY = "registry"
    # Reports the tokens of each turn, so usage limits and the usage pages mean something for its agents.
    USAGE = "usage"


@dataclass(frozen=True)
class Capabilities:
    """The set of capabilities one backend offers."""

    supported: frozenset[Capability] = frozenset()

    def supports(self, capability: Capability | str) -> bool:
        return Capability(capability) in self.supported

    def as_list(self) -> list[str]:
        return sorted(c.value for c in self.supported)


@dataclass(frozen=True)
class BackendRef:
    """Where one agent lives on its backend.

    ``kind`` names the backend. ``data`` is whatever that backend needs to
    find the agent again: an ARN, runtime id and region for AgentCore, a
    namespace and resource names for a Kubernetes backend.
    """

    kind: str
    data: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


class DeploymentState(str, Enum):
    """A backend-neutral reading of an agent's deployment state."""

    CREATING = "creating"
    READY = "ready"
    UPDATING = "updating"
    FAILED = "failed"
    DELETING = "deleting"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class DeploymentStatus:
    """An agent's deployment state on its backend."""

    state: DeploymentState
    native_status: str | None = None
    reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentSpec:
    """What to deploy, or what to change on a deployed agent.

    ``managed`` is true for an agent with no code of its own, which the
    backend runs from a model, a prompt and tools; false for an agent that
    brings its own code. ``options`` carries backend-specific arguments
    through unchanged (for AgentCore, everything ``create_runtime``,
    ``update_runtime``, ``create_harness`` or ``update_harness`` accepts
    beyond the name and description).
    """

    name: str | None = None
    description: str | None = None
    managed: bool = False
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Deployment:
    """The result of deploying or updating an agent.

    ``ref`` is where the agent now lives. ``raw`` is the backend's own
    response, for callers that still read provider fields from it.
    """

    ref: BackendRef
    status: DeploymentStatus
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InvokeRequest:
    """One turn sent to an agent.

    The common fields are what every backend needs. ``options`` carries
    backend-specific arguments through unchanged (for AgentCore, everything
    ``invoke_agent`` or ``invoke_harness_stream`` accepts beyond these), so
    moving a call site onto a backend changes nothing about what it sends.
    Resuming a paused turn is an invoke too: the decision travels in
    ``options`` (for AgentCore, ``interrupt_response``, ``elicitation_response``
    or the harness tool calls' answers in ``results``).
    """

    session_id: str
    prompt: str
    qualifier: str = "DEFAULT"
    actor_id: str | None = None
    access_token: str | None = None
    user_access_token: str | None = None
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OptionChoice:
    """One of the values an ``OptionField`` offers, with a line that says what it means."""

    value: str
    label: str
    help: str = ""


@dataclass(frozen=True)
class OptionField:
    """An entry of ``AgentSpec.options`` that the create form should ask for.

    A backend may define ``option_fields() -> Sequence[OptionField]``. The form
    renders one input per field and sends what was entered as backend options,
    so a person does not write them as JSON. ``managed`` limits a field to managed
    agents (``True``) or to agents with their own code (``False``). ``kind`` is
    one of:

    - ``text``: a string.
    - ``list``: a list of strings, one entry per line.
    - ``choice``: the value of one of ``choices``. The form starts with
      ``default``; without it and not ``required``, "None" can be chosen too.
    - ``choices``: a list with the values of some of ``choices``.
    - ``switch``: ``True`` when it is on.

    An option that is left empty, or a switch that is off, is not sent. What is
    sent for the last three is checked against the field before the backend is
    called (``app/backends/options.py``).

    A backend may also define ``models() -> Sequence[str]``: the models an agent
    on it can use. The form then offers them instead of a free-text model.
    """

    name: str
    label: str
    kind: str = "text"
    help: str = ""
    required: bool = False
    managed: bool | None = None
    choices: tuple[OptionChoice, ...] = ()
    default: str = ""


@dataclass(frozen=True)
class PendingToolCall:
    """A tool call the agent may not make until a person allows it."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PendingQuestion:
    """A question the agent asks the person. No choices means a free answer."""

    question: str
    choices: tuple[str, ...] = ()
    multiple: bool = False


@dataclass(frozen=True)
class Pause:
    """A turn that stopped to wait for a person.

    A backend yields it as the content of a ``pause`` chunk and ends the
    stream. The turn continues with ``AgentBackend.resume``, which gets
    ``token`` back unchanged: whatever the backend needs to find the paused
    turn again.
    """

    tool_calls: tuple[PendingToolCall, ...] = ()
    questions: tuple[PendingQuestion, ...] = ()
    hint: str = ""
    token: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolDecision:
    """A person's decision on one pending tool call."""

    id: str
    approved: bool
    reason: str | None = None


@dataclass
class ResumeRequest:
    """A person's answer to a ``Pause``.

    ``decisions`` answers its tool calls. ``answers`` has one entry per
    question, in order, each the values chosen or typed; it is ``None`` when
    the person declined to answer.
    """

    session_id: str
    token: dict[str, Any]
    decisions: tuple[ToolDecision, ...] = ()
    answers: tuple[tuple[str, ...], ...] | None = None
    actor_id: str | None = None
    access_token: str | None = None
    user_access_token: str | None = None


class BackendError(Exception):
    """A backend could not do what was asked."""


@runtime_checkable
class AgentBackend(Protocol):
    """What a backend provides to Loom."""

    kind: str
    display_name: str

    def capabilities(self) -> Capabilities:
        """What this backend can do."""
        ...

    def deploy(self, spec: AgentSpec) -> Deployment:
        """Create the agent on the backend."""
        ...

    def update(self, ref: BackendRef, spec: AgentSpec) -> Deployment:
        """Change a deployed agent in place."""
        ...

    def status(self, ref: BackendRef) -> DeploymentStatus:
        """Read the agent's deployment state from the backend."""
        ...

    def delete(self, ref: BackendRef) -> None:
        """Remove the agent from the backend."""
        ...

    def invoke(self, ref: BackendRef, request: InvokeRequest) -> Iterator[dict[str, Any]]:
        """Send one turn to the agent and stream the chunks it returns."""
        ...

    def resume(self, ref: BackendRef, request: ResumeRequest) -> Iterator[dict[str, Any]]:
        """Continue a turn that ended in a ``pause`` chunk, with the person's answer.

        Only called on a backend with ``Capability.HUMAN_IN_THE_LOOP``.
        """
        ...
