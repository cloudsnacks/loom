"""Routers added by plugins.

A package adds API routes to Loom by exposing an ``APIRouter``, or a callable
that takes no arguments and returns one, under the ``loom.routers`` entry
point group. Loom includes each at startup, after its own routers. A plugin
that fails to load is logged and skipped, so one broken plugin never stops
Loom starting. Backends are loaded the same way from ``loom.backends`` (see
``app.backends.registry``).

A plugin's routes get no authorization from Loom: each must depend on
``require_scopes`` (``app.dependencies.auth``) itself, as Loom's own do.
"""

from __future__ import annotations

import logging
from importlib.metadata import entry_points

from fastapi import APIRouter, FastAPI

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "loom.routers"


def load_router_plugins(app: FastAPI, group: str = ENTRY_POINT_GROUP) -> list[str]:
    """Include every router plugin installed in this environment.

    Returns the names of the entry points that were included.
    """
    loaded: list[str] = []
    for ep in entry_points(group=group):
        try:
            router = ep.load()
            if not isinstance(router, APIRouter):
                router = router()
            if not isinstance(router, APIRouter):
                raise TypeError(f"{ep.value} did not provide an APIRouter")
            app.include_router(router)
        except Exception:
            logger.exception("Could not load router plugin %s (%s)", ep.name, ep.value)
            continue
        loaded.append(ep.name)
        logger.info("Loaded router plugin %s", ep.name)
    return loaded
