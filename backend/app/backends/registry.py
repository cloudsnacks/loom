"""Finding the backend an agent runs on.

Built-in backends are registered here. Plugins are loaded from the
``loom.backends`` entry point group: each entry point names a callable that
takes no arguments and returns an ``AgentBackend``. A plugin that fails to
load is logged and skipped, so one broken plugin never stops Loom starting.
"""

from __future__ import annotations

import json
import logging
import os
from importlib.metadata import entry_points
from threading import Lock
from typing import Any, Callable

from app.backends.base import AgentBackend, BackendRef

logger = logging.getLogger(__name__)

# The backend of an agent row that names none, and of a create request that names none.
DEFAULT_BACKEND = "agentcore"
DEFAULT_BACKEND_ENV = "LOOM_DEFAULT_BACKEND"
ENTRY_POINT_GROUP = "loom.backends"

BackendFactory = Callable[[], AgentBackend]


class UnknownBackendError(KeyError):
    """No backend of the requested kind is registered."""


class BackendRegistry:
    """The backends this installation knows, by kind."""

    def __init__(self) -> None:
        self._backends: dict[str, AgentBackend] = {}

    def register(self, backend: AgentBackend, *, replace: bool = False) -> None:
        if not isinstance(backend, AgentBackend):
            raise TypeError(f"{backend!r} does not implement AgentBackend")
        if backend.kind in self._backends and not replace:
            raise ValueError(f"A backend of kind {backend.kind!r} is already registered")
        self._backends[backend.kind] = backend

    def get(self, kind: str | None) -> AgentBackend:
        key = kind or DEFAULT_BACKEND
        try:
            return self._backends[key]
        except KeyError:
            raise UnknownBackendError(key) from None

    def kinds(self) -> list[str]:
        return sorted(self._backends)

    def all(self) -> list[AgentBackend]:
        return [self._backends[k] for k in self.kinds()]

    def load_plugins(self, group: str = ENTRY_POINT_GROUP) -> list[str]:
        """Register every backend plugin installed in this environment."""
        loaded: list[str] = []
        for ep in entry_points(group=group):
            try:
                factory: BackendFactory = ep.load()
                backend = factory()
                self.register(backend)
            except Exception:
                logger.exception("Could not load backend plugin %s (%s)", ep.name, ep.value)
                continue
            loaded.append(backend.kind)
            logger.info("Loaded backend plugin %s as kind %r", ep.name, backend.kind)
        return loaded


_registry: BackendRegistry | None = None
_lock = Lock()


def _build_default_registry() -> BackendRegistry:
    from app.backends.agentcore import AgentCoreBackend

    registry = BackendRegistry()
    registry.register(AgentCoreBackend())
    registry.load_plugins()
    return registry


def get_registry() -> BackendRegistry:
    """The process-wide registry, built on first use."""
    global _registry
    if _registry is None:
        with _lock:
            if _registry is None:
                _registry = _build_default_registry()
    return _registry


def reset_registry(registry: BackendRegistry | None = None) -> None:
    """Replace the process-wide registry; for tests."""
    global _registry
    with _lock:
        _registry = registry


def offered_first() -> str:
    """The kind of backend a new agent is offered first.

    ``LOOM_DEFAULT_BACKEND`` names it, for an installation that leads with a
    backend other than AgentCore. It changes what the create form opens with,
    not what an agent row or a request without a backend means.
    """
    kind = os.getenv(DEFAULT_BACKEND_ENV, "").strip()
    if not kind:
        return DEFAULT_BACKEND
    if kind not in get_registry().kinds():
        logger.warning("%s names %r, which is not a registered backend; using %r", DEFAULT_BACKEND_ENV, kind, DEFAULT_BACKEND)
        return DEFAULT_BACKEND
    return kind


def ref_for(agent: Any) -> BackendRef:
    """Build an agent's backend reference from its database row.

    An agent row without a ``backend`` is an AgentCore agent, as every agent
    created before backends existed is. Its reference is then read from the
    AgentCore columns Loom has always kept.
    """
    kind = getattr(agent, "backend", None) or DEFAULT_BACKEND
    stored = getattr(agent, "backend_ref", None)
    data: dict[str, Any] = {}
    if stored:
        try:
            parsed = json.loads(stored)
            if isinstance(parsed, dict):
                data = parsed
        except (TypeError, ValueError):
            logger.warning("Agent %s has an unreadable backend_ref; ignoring it", getattr(agent, "id", "?"))
    if kind == DEFAULT_BACKEND:
        for key in ("arn", "runtime_id", "region", "harness_id"):
            value = getattr(agent, key, None)
            if value is not None and key not in data:
                data[key] = value
    return BackendRef(kind=kind, data=data)


def backend_for(agent: Any) -> tuple[AgentBackend, BackendRef]:
    """The backend an agent runs on, and its reference there."""
    ref = ref_for(agent)
    return get_registry().get(ref.kind), ref
