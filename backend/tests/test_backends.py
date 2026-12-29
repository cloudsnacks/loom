"""Tests for the backend seam (app.backends) and its router."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.backends import (
    AgentBackend,
    AgentSpec,
    BackendError,
    BackendRef,
    BackendRegistry,
    Capabilities,
    Capability,
    DeploymentState,
    InvokeRequest,
    OptionChoice,
    OptionField,
    UnknownBackendError,
    backend_for,
)
from app.backends import registry as registry_module
from app.backends.agentcore import AgentCoreBackend, map_state
from app.backends.registry import ref_for, reset_registry
from app.db import Base, get_db
from app.main import app
from app.models.agent import Agent

RUNTIME_ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/test-abc123"
HARNESS_ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:harness/h-1"


class FakeBackend:
    kind = "fake"
    display_name = "Fake"

    def capabilities(self) -> Capabilities:
        return Capabilities(frozenset({Capability.INVOKE}))

    def deploy(self, spec):
        raise NotImplementedError

    def update(self, ref, spec):
        raise NotImplementedError

    def status(self, ref):
        raise NotImplementedError

    def delete(self, ref):
        raise NotImplementedError

    def invoke(self, ref, request):
        yield {"type": "text", "text": request.prompt}

    def resume(self, ref, request):
        raise NotImplementedError

    def option_fields(self):
        return (
            OptionField(name="image", label="Image", required=True, managed=False),
            OptionField(name="size", label="Size", kind="choice", choices=(OptionChoice("s", "Small", "Cheap"),), default="s"),
        )

    def models(self):
        if self.models_fail:
            raise RuntimeError("unreachable")
        return ["small", "large"]

    models_fail = False


class TestRegistry(unittest.TestCase):
    def test_register_and_get(self) -> None:
        registry = BackendRegistry()
        registry.register(FakeBackend())
        self.assertEqual(registry.get("fake").kind, "fake")
        self.assertEqual(registry.kinds(), ["fake"])

    def test_fake_satisfies_protocol(self) -> None:
        self.assertIsInstance(FakeBackend(), AgentBackend)

    def test_duplicate_kind_is_refused(self) -> None:
        registry = BackendRegistry()
        registry.register(FakeBackend())
        with self.assertRaises(ValueError):
            registry.register(FakeBackend())
        registry.register(FakeBackend(), replace=True)

    def test_non_backend_is_refused(self) -> None:
        with self.assertRaises(TypeError):
            BackendRegistry().register(object())  # type: ignore[arg-type]

    def test_unknown_kind(self) -> None:
        with self.assertRaises(UnknownBackendError):
            BackendRegistry().get("nope")

    def test_none_means_default(self) -> None:
        registry = BackendRegistry()
        registry.register(AgentCoreBackend())
        self.assertEqual(registry.get(None).kind, "agentcore")

    def test_plugins_load_and_broken_one_is_skipped(self) -> None:
        good = MagicMock()
        good.name, good.value = "fake", "pkg:make"
        good.load.return_value = FakeBackend
        bad = MagicMock()
        bad.name, bad.value = "broken", "pkg:broken"
        bad.load.side_effect = ImportError("boom")
        with patch.object(registry_module, "entry_points", return_value=[bad, good]) as eps:
            registry = BackendRegistry()
            loaded = registry.load_plugins()
        eps.assert_called_once_with(group="loom.backends")
        self.assertEqual(loaded, ["fake"])
        self.assertEqual(registry.kinds(), ["fake"])


class TestRefFor(unittest.TestCase):
    def test_legacy_agent_reads_agentcore_columns(self) -> None:
        agent = SimpleNamespace(
            id=1, backend=None, backend_ref=None,
            arn=RUNTIME_ARN, runtime_id="test-abc123", region="us-east-1", harness_id=None,
        )
        ref = ref_for(agent)
        self.assertEqual(ref.kind, "agentcore")
        self.assertEqual(
            ref.data, {"arn": RUNTIME_ARN, "runtime_id": "test-abc123", "region": "us-east-1"}
        )

    def test_stored_ref_wins_over_columns(self) -> None:
        agent = SimpleNamespace(
            id=1, backend="agentcore", backend_ref=json.dumps({"region": "eu-central-1"}),
            arn=RUNTIME_ARN, runtime_id="test-abc123", region="us-east-1", harness_id=None,
        )
        self.assertEqual(ref_for(agent).get("region"), "eu-central-1")

    def test_other_backend_uses_only_its_ref(self) -> None:
        agent = SimpleNamespace(
            id=1, backend="fake", backend_ref=json.dumps({"name": "a"}),
            arn="fake://a", runtime_id="", region="", harness_id=None,
        )
        ref = ref_for(agent)
        self.assertEqual(ref, BackendRef(kind="fake", data={"name": "a"}))

    def test_unreadable_ref_is_ignored(self) -> None:
        agent = SimpleNamespace(
            id=1, backend="fake", backend_ref="{not json", arn="x", runtime_id="", region="", harness_id=None,
        )
        self.assertEqual(ref_for(agent).data, {})


class TestAgentCoreBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = AgentCoreBackend()

    def test_offers_every_capability(self) -> None:
        caps = self.backend.capabilities()
        for capability in Capability:
            self.assertTrue(caps.supports(capability))

    def test_map_state(self) -> None:
        self.assertEqual(map_state("READY"), DeploymentState.READY)
        self.assertEqual(map_state("CREATE_FAILED"), DeploymentState.FAILED)
        self.assertEqual(map_state("updating"), DeploymentState.UPDATING)
        self.assertEqual(map_state(None), DeploymentState.UNKNOWN)
        self.assertEqual(map_state("SOMETHING_NEW"), DeploymentState.UNKNOWN)

    @patch("app.backends.agentcore.deployment_service.get_runtime")
    def test_status_of_runtime(self, get_runtime: MagicMock) -> None:
        get_runtime.return_value = {"status": "CREATE_FAILED", "failureReason": "bad image"}
        ref = BackendRef("agentcore", {"arn": RUNTIME_ARN, "runtime_id": "test-abc123", "region": "us-east-1"})
        status = self.backend.status(ref)
        get_runtime.assert_called_once_with("test-abc123", "us-east-1")
        self.assertEqual(status.state, DeploymentState.FAILED)
        self.assertEqual(status.native_status, "CREATE_FAILED")
        self.assertEqual(status.reason, "bad image")

    @patch("app.backends.agentcore.harness_service.get_harness")
    def test_status_of_harness(self, get_harness: MagicMock) -> None:
        get_harness.return_value = {"status": "READY"}
        ref = BackendRef("agentcore", {"arn": HARNESS_ARN, "harness_id": "h-1", "region": "us-east-1"})
        self.assertEqual(self.backend.status(ref).state, DeploymentState.READY)
        get_harness.assert_called_once_with("h-1", "us-east-1")

    def test_status_needs_region_and_id(self) -> None:
        with self.assertRaises(BackendError):
            self.backend.status(BackendRef("agentcore", {"runtime_id": "x"}))
        with self.assertRaises(BackendError):
            self.backend.status(BackendRef("agentcore", {"region": "us-east-1"}))

    @patch("app.backends.agentcore.deployment_service.create_runtime")
    def test_deploy_runtime(self, create_runtime: MagicMock) -> None:
        create_runtime.return_value = {
            "agentRuntimeArn": RUNTIME_ARN, "agentRuntimeId": "test-abc123", "status": "CREATING",
        }
        spec = AgentSpec(name="a", description="d", options={"role_arn": "r", "region": "us-east-1"})
        deployment = self.backend.deploy(spec)
        create_runtime.assert_called_once_with(name="a", description="d", role_arn="r", region="us-east-1")
        self.assertEqual(
            deployment.ref,
            BackendRef("agentcore", {"arn": RUNTIME_ARN, "runtime_id": "test-abc123", "region": "us-east-1"}),
        )
        self.assertEqual(deployment.status.state, DeploymentState.CREATING)
        self.assertEqual(deployment.raw, create_runtime.return_value)

    @patch("app.backends.agentcore.harness_service.create_harness")
    def test_deploy_managed_agent_creates_a_harness(self, create_harness: MagicMock) -> None:
        create_harness.return_value = {"harnessId": "h-1", "arn": HARNESS_ARN, "status": "READY"}
        spec = AgentSpec(name="a", managed=True, options={"model_id": "m1", "region": "us-east-1"})
        deployment = self.backend.deploy(spec)
        create_harness.assert_called_once_with(name="a", model_id="m1", region="us-east-1")
        self.assertEqual(
            deployment.ref,
            BackendRef("agentcore", {"arn": HARNESS_ARN, "harness_id": "h-1", "region": "us-east-1"}),
        )
        self.assertEqual(deployment.status.state, DeploymentState.READY)

    @patch("app.backends.agentcore.deployment_service.update_runtime")
    def test_update_runtime(self, update_runtime: MagicMock) -> None:
        update_runtime.return_value = {"status": "UPDATING"}
        ref = BackendRef("agentcore", {"arn": RUNTIME_ARN, "runtime_id": "test-abc123", "region": "eu-west-1"})
        deployment = self.backend.update(ref, AgentSpec(description="d", options={"env_vars": {"A": "1"}}))
        update_runtime.assert_called_once_with(
            runtime_id="test-abc123", description="d", region="eu-west-1", env_vars={"A": "1"},
        )
        self.assertEqual(deployment.ref, ref)
        self.assertEqual(deployment.status.state, DeploymentState.UPDATING)

    @patch("app.backends.agentcore.deployment_service.update_runtime")
    def test_update_runtime_keeps_or_removes_a_description(self, update_runtime: MagicMock) -> None:
        """update_runtime keeps what it isn't given and removes what is None."""
        update_runtime.return_value = {"status": "UPDATING"}
        ref = BackendRef("agentcore", {"runtime_id": "test-abc123", "region": "eu-west-1"})
        self.backend.update(ref, AgentSpec())
        self.assertNotIn("description", update_runtime.call_args.kwargs)
        self.backend.update(ref, AgentSpec(description=""))
        self.assertIsNone(update_runtime.call_args.kwargs["description"])

    @patch("app.backends.agentcore.harness_service.update_harness")
    def test_update_harness(self, update_harness: MagicMock) -> None:
        update_harness.return_value = {"status": "READY"}
        ref = BackendRef("agentcore", {"arn": HARNESS_ARN, "harness_id": "h-1", "region": "us-east-1"})
        self.backend.update(ref, AgentSpec(options={"model_id": "m2"}))
        update_harness.assert_called_once_with(harness_id="h-1", region="us-east-1", model_id="m2")

    @patch("app.backends.agentcore.deployment_service.delete_runtime")
    def test_delete_runtime(self, delete_runtime: MagicMock) -> None:
        self.backend.delete(BackendRef("agentcore", {"runtime_id": "test-abc123", "region": "us-east-1"}))
        delete_runtime.assert_called_once_with("test-abc123", "us-east-1")

    @patch("app.backends.agentcore.harness_service.delete_harness")
    def test_delete_harness(self, delete_harness: MagicMock) -> None:
        self.backend.delete(BackendRef("agentcore", {"harness_id": "h-1", "region": "us-east-1"}))
        delete_harness.assert_called_once_with("h-1", "us-east-1")

    def test_delete_needs_an_id(self) -> None:
        with self.assertRaises(BackendError):
            self.backend.delete(BackendRef("agentcore", {"region": "us-east-1"}))

    @patch("app.backends.agentcore.agentcore_service.invoke_agent")
    def test_invoke_runtime_passes_options_through(self, invoke_agent: MagicMock) -> None:
        invoke_agent.return_value = iter([{"type": "text", "text": "hi"}])
        ref = BackendRef("agentcore", {"arn": RUNTIME_ARN, "runtime_id": "test-abc123", "region": "us-east-1"})
        request = InvokeRequest(
            session_id="s1", prompt="hello", qualifier="PROD", actor_id="u1",
            options={"runtime_model_id": "m1", "supports_elicitation": True},
        )
        chunks = list(self.backend.invoke(ref, request))
        self.assertEqual(chunks, [{"type": "text", "text": "hi"}])
        invoke_agent.assert_called_once_with(
            arn=RUNTIME_ARN, qualifier="PROD", session_id="s1", prompt="hello", region="us-east-1",
            access_token=None, actor_id="u1", user_access_token=None,
            runtime_model_id="m1", supports_elicitation=True,
        )

    @patch("app.backends.agentcore.harness_service.invoke_harness_stream")
    def test_invoke_harness(self, invoke_harness_stream: MagicMock) -> None:
        invoke_harness_stream.return_value = iter([])
        ref = BackendRef("agentcore", {"arn": HARNESS_ARN, "harness_id": "h-1", "region": "us-east-1"})
        list(self.backend.invoke(ref, InvokeRequest(session_id="s1", prompt="p", options={"max_tokens": 5})))
        invoke_harness_stream.assert_called_once_with(
            harness_arn=HARNESS_ARN, session_id="s1", prompt="p", region="us-east-1",
            actor_id=None, access_token=None, user_access_token=None, max_tokens=5,
        )

    @patch("app.backends.agentcore.harness_service.resume_harness_stream")
    def test_invoke_harness_with_tool_result_resumes(self, resume_harness_stream: MagicMock) -> None:
        resume_harness_stream.return_value = iter([])
        ref = BackendRef("agentcore", {"arn": HARNESS_ARN, "harness_id": "h-1", "region": "us-east-1"})
        options = {
            "results": [{"tool_use_id": "t1", "tool_name": "approve", "tool_input": {"a": 1}, "content": "{}", "status": "success"}],
            "tools": None, "allowed_tools": ["approve"], "max_iterations": 5,
        }
        list(self.backend.invoke(ref, InvokeRequest(session_id="s1", prompt="", actor_id="u1", options=options)))
        resume_harness_stream.assert_called_once_with(
            harness_arn=HARNESS_ARN, session_id="s1", region="us-east-1",
            access_token=None, actor_id="u1", user_access_token=None, **options,
        )

    def test_invoke_needs_arn(self) -> None:
        with self.assertRaises(BackendError):
            self.backend.invoke(BackendRef("agentcore", {"region": "us-east-1"}), InvokeRequest("s", "p"))


class TestBackendsRouter(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine(
            "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=cls.engine)
        cls.Session = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)

    def setUp(self) -> None:
        self.db = self.Session()

        def override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = override_get_db
        registry = BackendRegistry()
        registry.register(AgentCoreBackend())
        registry.register(FakeBackend())
        reset_registry(registry)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        reset_registry(None)
        self.db.rollback()
        self.db.query(Agent).delete()
        self.db.commit()
        self.db.close()

    def _agent(self, **kwargs) -> Agent:
        values = dict(
            arn=RUNTIME_ARN, runtime_id="test-abc123", name="a", status="READY",
            region="us-east-1", account_id="123456789012",
        )
        values.update(kwargs)
        agent = Agent(**values)
        self.db.add(agent)
        self.db.commit()
        return agent

    def test_list_backends(self) -> None:
        response = self.client.get("/api/backends")
        self.assertEqual(response.status_code, 200)
        body = {b["kind"]: b for b in response.json()}
        self.assertEqual(set(body), {"agentcore", "fake"})
        self.assertTrue(body["agentcore"]["default"])
        self.assertFalse(body["fake"]["default"])
        self.assertEqual(body["fake"]["capabilities"], ["invoke"])
        self.assertEqual(body["fake"]["option_fields"], [{
            "name": "image", "label": "Image", "kind": "text", "help": "", "required": True, "managed": False,
            "choices": [], "default": "",
        }, {
            "name": "size", "label": "Size", "kind": "choice", "help": "", "required": False, "managed": None,
            "choices": [{"value": "s", "label": "Small", "help": "Cheap"}], "default": "s",
        }])
        # A backend that defines no option fields has none.
        self.assertEqual(body["agentcore"]["option_fields"], [])
        self.assertEqual(body["fake"]["models"], ["small", "large"])
        self.assertEqual(body["agentcore"]["models"], [])

    def test_a_backend_that_cannot_list_its_models_offers_none(self) -> None:
        with patch.object(FakeBackend, "models_fail", True):
            body = {b["kind"]: b for b in self.client.get("/api/backends").json()}
        self.assertEqual(body["fake"]["models"], [])

    def test_the_default_backend_is_configurable(self) -> None:
        def default() -> list[str]:
            return [b["kind"] for b in self.client.get("/api/backends").json() if b["default"]]

        with patch.dict("os.environ", {"LOOM_DEFAULT_BACKEND": "fake"}):
            self.assertEqual(default(), ["fake"])
            # It changes what is offered first, not what an agent without a backend runs on.
            agent = self._agent()
            self.assertEqual(self.client.get(f"/api/agents/{agent.id}/backend").json()["kind"], "agentcore")
        with patch.dict("os.environ", {"LOOM_DEFAULT_BACKEND": "not-installed"}):
            self.assertEqual(default(), ["agentcore"])

    def test_new_agent_defaults_to_agentcore(self) -> None:
        agent = self._agent()
        self.assertEqual(agent.backend, "agentcore")
        response = self.client.get(f"/api/agents/{agent.id}/backend")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["kind"], "agentcore")
        self.assertIn("guardrails", response.json()["capabilities"])

    def test_agent_on_plugin_backend(self) -> None:
        agent = self._agent(arn="fake://ns/a", backend="fake", backend_ref=json.dumps({"name": "a"}))
        backend, ref = backend_for(agent)
        self.assertEqual(backend.kind, "fake")
        response = self.client.get(f"/api/agents/{agent.id}/backend")
        self.assertEqual(response.json()["capabilities"], ["invoke"])

    def test_missing_agent(self) -> None:
        self.assertEqual(self.client.get("/api/agents/9999/backend").status_code, 404)


if __name__ == "__main__":
    unittest.main()
