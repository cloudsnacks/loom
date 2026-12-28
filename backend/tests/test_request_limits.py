"""What anybody may ask of the backend before a sign-in: the code exchange, the API's documentation, and what a token leaves in the log."""
import base64
import json
import logging
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.dependencies import auth as auth_dependency
from app.main import app
from app.routers import auth
from app.services import jwt_validator

BODY = {"code": "c", "code_verifier": "v", "redirect_uri": "https://loom.example/callback"}


@pytest.fixture
def database(monkeypatch):
    """A provider in the database, and how many of its connections are open."""
    held = SimpleNamespace(open=0)
    provider = SimpleNamespace(token_endpoint="https://idp.example/token", client_id="loom", client_secret_arn=None)

    def connect():
        held.open += 1
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = provider
        db.close.side_effect = lambda: setattr(held, "open", held.open - 1)
        return db

    monkeypatch.setattr("app.db.SessionLocal", connect)
    return held


def test_the_exchange_holds_no_database_connection_while_it_waits(database, monkeypatch) -> None:
    seen = []

    def provider(url, data, **_):
        seen.append((database.open, url, data["client_id"], data["code"]))
        return SimpleNamespace(status_code=200, json=lambda: {"access_token": "t"})

    monkeypatch.setattr(auth, "safe_post", provider)
    client = TestClient(app)
    for _ in range(auth._MAX_EXCHANGES * 3):
        assert client.post("/api/auth/token", json=BODY).json() == {"access_token": "t"}
    assert set(seen) == {(0, "https://idp.example/token", "loom", "c")}


def test_only_so_many_exchanges_wait_for_the_provider(database, monkeypatch) -> None:
    go, waiting = threading.Event(), threading.Semaphore(0)

    def provider(*_, **__):
        waiting.release()
        assert go.wait(20)
        return SimpleNamespace(status_code=200, json=lambda: {"access_token": "t"})

    monkeypatch.setattr(auth, "safe_post", provider)
    with TestClient(app) as client, ThreadPoolExecutor(auth._MAX_EXCHANGES) as many:
        held = [many.submit(client.post, "/api/auth/token", json=BODY) for _ in range(auth._MAX_EXCHANGES)]
        for _ in held:
            assert waiting.acquire(timeout=20)
        refused = client.post("/api/auth/token", json=BODY)
        assert refused.status_code == 429 and refused.headers["retry-after"]
        go.set()
        assert {one.result().status_code for one in held} == {200}
        assert client.post("/api/auth/token", json=BODY).status_code == 200


def test_an_exchange_that_fails_gives_its_place_back(database, monkeypatch) -> None:
    client = TestClient(app, raise_server_exceptions=False)
    monkeypatch.setattr(auth, "safe_post", MagicMock(side_effect=OSError("down")))
    for _ in range(auth._MAX_EXCHANGES + 1):
        assert client.post("/api/auth/token", json=BODY).status_code == 500
    monkeypatch.setattr(auth, "safe_post", lambda *_, **__: SimpleNamespace(status_code=400, text="no\nsuch code"))
    for _ in range(auth._MAX_EXCHANGES + 1):
        assert client.post("/api/auth/token", json=BODY).status_code == 400


@pytest.mark.parametrize("value, status", [(None, 404), ("", 404), ("false", 404), ("true", 200)])
def test_the_documentation_is_there_only_when_asked_for(value, status, tmp_path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "LOOM_API_DOCS"} | {"LOOM_DATABASE_URL": f"sqlite:///{tmp_path}/loom.db"}
    if value is not None:
        env["LOOM_API_DOCS"] = value
    code = (
        "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); "
        "print([c.get(p).status_code for p in ('/api/docs', '/api/redoc', '/api/openapi.json')], c.get('/health').status_code)"
    )
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert done.stdout.strip().endswith(f"{[status] * 3} 200"), done.stderr[-2000:]


def test_a_token_writes_no_line_of_its_own_in_the_log(monkeypatch, caplog) -> None:
    def part(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    monkeypatch.setattr(auth_dependency, "_get_active_idp_cached", lambda: {"jwks_uri": "https://idp.example/keys", "issuer_url": "https://idp.example", "client_id": "loom"})
    monkeypatch.setattr(jwt_validator, "_get_jwks", lambda url: {"keys": []})
    token = ".".join([part({"alg": "RS256", "kid": "k\n2026-01-01 INFO signed in\u202e\u200b" + "x" * 5000}), part({}), "AA"])
    with caplog.at_level(logging.DEBUG), patch.dict(os.environ, {"LOOM_COGNITO_USER_POOL_ID": ""}):
        assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        os.environ["LOOM_COGNITO_USER_POOL_ID"] = "pool"
        assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    lines = [r.getMessage() for r in caplog.records if r.name == "app.dependencies.auth"]
    assert len(lines) >= 3
    for line in lines:
        assert line.isprintable() and len(line) < 1000
