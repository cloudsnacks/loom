"""Tests for router plugins (app.plugins)."""

import unittest
from unittest.mock import MagicMock, patch

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app import plugins


def _router(path: str) -> APIRouter:
    router = APIRouter()

    @router.get(path)
    def hello() -> dict[str, str]:
        return {"path": path}

    return router


def _entry_point(name: str, loaded: object = None, error: Exception | None = None) -> MagicMock:
    ep = MagicMock()
    ep.name, ep.value = name, f"pkg:{name}"
    if error:
        ep.load.side_effect = error
    else:
        ep.load.return_value = loaded
    return ep


class TestRouterPlugins(unittest.TestCase):
    def _load(self, eps: list[MagicMock]) -> tuple[FastAPI, list[str]]:
        app = FastAPI()
        with patch.object(plugins, "entry_points", return_value=eps) as entry_points:
            loaded = plugins.load_router_plugins(app)
        entry_points.assert_called_once_with(group="loom.routers")
        return app, loaded

    def test_no_plugins(self) -> None:
        app, loaded = self._load([])
        self.assertEqual(loaded, [])

    def test_router_and_factory_are_both_included(self) -> None:
        app, loaded = self._load([
            _entry_point("direct", _router("/api/direct")),
            _entry_point("factory", lambda: _router("/api/factory")),
        ])
        self.assertEqual(loaded, ["direct", "factory"])
        client = TestClient(app)
        self.assertEqual(client.get("/api/direct").json(), {"path": "/api/direct"})
        self.assertEqual(client.get("/api/factory").json(), {"path": "/api/factory"})

    def test_broken_plugins_are_skipped(self) -> None:
        app, loaded = self._load([
            _entry_point("missing", error=ImportError("boom")),
            _entry_point("wrong", lambda: "not a router"),
            _entry_point("good", _router("/api/good")),
        ])
        self.assertEqual(loaded, ["good"])
        self.assertEqual(TestClient(app).get("/api/good").status_code, 200)

    def test_loom_starts_with_plugin_loading_wired_in(self) -> None:
        from app.main import app as loom_app

        self.assertEqual(TestClient(loom_app).get("/health").status_code, 200)


if __name__ == "__main__":
    unittest.main()
