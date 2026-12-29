"""Agents on a backend other than the default: create, status, delete and invoke."""

import json
import unittest
from unittest.mock import patch
from typing import Any, Iterator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.backends import (
    AgentSpec,
    BackendError,
    BackendRef,
    BackendRegistry,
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
from app.backends.agentcore import AgentCoreBackend
from app.backends.registry import reset_registry
from app.db import Base, get_db
from app.main import app
from app.models.agent import Agent
from app.models.config_entry import ConfigEntry
from app.models.invocation import Invocation
from app.models.session import InvocationSession
from app.models.tag_policy import TagPolicy


class RecordingBackend:
    """A backend that keeps what it is asked and answers as it is told."""

    kind = "fake"
    display_name = "Fake"

    def __init__(self) -> None:
        self.supported = {Capability.INVOKE, Capability.MANAGED_NO_CODE}
        self.deployed: list[AgentSpec] = []
        self.deleted: list[BackendRef] = []
        self.invoked: list[tuple[BackendRef, InvokeRequest]] = []
        self.resumed: list[tuple[BackendRef, ResumeRequest]] = []
        self.resume_chunks: list[dict[str, Any]] = []
        self.state = DeploymentState.CREATING
        self.fail: str | None = None
        self.chunks: list[dict[str, Any]] = [
            {"type": "text", "content": "Hel"},
            {"type": "structured", "content": {"tool_use": {"name": "search"}}},
            {"type": "text", "content": "lo"},
            {"type": "metadata", "content": {"input_tokens": 12, "output_tokens": 3}},
        ]

    def capabilities(self) -> Capabilities:
        return Capabilities(frozenset(self.supported))

    def _check(self, operation: str) -> None:
        if self.fail == operation:
            raise BackendError(f"{operation} refused")

    def deploy(self, spec: AgentSpec) -> Deployment:
        self._check("deploy")
        self.deployed.append(spec)
        ref = BackendRef(self.kind, {"namespace": "ns", "name": spec.name})
        return Deployment(ref=ref, status=DeploymentStatus(self.state))

    def update(self, ref: BackendRef, spec: AgentSpec) -> Deployment:
        raise NotImplementedError

    def status(self, ref: BackendRef) -> DeploymentStatus:
        self._check("status")
        return DeploymentStatus(self.state, reason="no model" if self.state == DeploymentState.FAILED else None)

    def delete(self, ref: BackendRef) -> None:
        self._check("delete")
        self.deleted.append(ref)

    def invoke(self, ref: BackendRef, request: InvokeRequest) -> Iterator[dict[str, Any]]:
        self.invoked.append((ref, request))
        for chunk in self.chunks:
            yield chunk
        self._check("invoke")

    def resume(self, ref: BackendRef, request: ResumeRequest) -> Iterator[dict[str, Any]]:
        self.resumed.append((ref, request))
        for chunk in self.resume_chunks:
            yield chunk


def _events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


class TestBackendAgents(unittest.TestCase):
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

        self.db.add(TagPolicy(key="loom:group", required=True))
        self.db.commit()
        app.dependency_overrides[get_db] = override_get_db
        self.backend = RecordingBackend()
        registry = BackendRegistry()
        registry.register(AgentCoreBackend())
        registry.register(self.backend)
        reset_registry(registry)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        reset_registry(None)
        self.db.rollback()
        for model in (Invocation, InvocationSession, ConfigEntry, Agent, TagPolicy):
            self.db.query(model).delete()
        self.db.commit()
        self.db.close()

    def _create(self, **overrides: Any):
        body = {
            "source": "harness",
            "backend": "fake",
            "name": "support_bot",
            "description": "Answers support questions",
            "model_id": "claude",
            "agent_description": "You answer support questions.",
            "tags": {"loom:group": "demo"},
            "backend_options": {"namespace": "acme"},
        }
        body.update(overrides)
        return self.client.post("/api/agents", json=body)

    def test_create_deploys_on_the_backend_and_stores_its_reference(self) -> None:
        response = self._create()
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["name"], "support_bot")
        self.assertEqual(body["source"], "backend")
        self.assertEqual(body["status"], "CREATING")
        self.assertEqual(body["deployment_status"], "deployed")
        self.assertEqual(body["arn"], "fake://support_bot/ns")
        self.assertEqual(body["model_id"], "claude")
        self.assertEqual(body["tags"]["loom:group"], "demo")

        (spec,) = self.backend.deployed
        self.assertTrue(spec.managed)
        self.assertEqual((spec.name, spec.description), ("support_bot", "Answers support questions"))
        self.assertEqual(spec.options["model_id"], "claude")
        self.assertEqual(spec.options["namespace"], "acme")
        self.assertIn("You answer support questions.", spec.options["system_prompt"])

        agent = self.db.query(Agent).one()
        self.assertEqual(agent.backend, "fake")
        self.assertEqual(json.loads(agent.backend_ref), {"namespace": "ns", "name": "support_bot"})
        described = self.client.get(f"/api/agents/{agent.id}/backend").json()
        self.assertEqual(described["kind"], "fake")

    def _with_choices(self) -> None:
        self.backend.supported.add(Capability.CUSTOM_CODE)
        choices = (OptionChoice("small", "Small"), OptionChoice("large", "Large", "Costs more"))
        self.backend.option_fields = lambda: (
            OptionField("note", "Note"),
            OptionField("size", "Size", kind="choice", required=True, managed=True, choices=choices),
            OptionField("sizes", "More sizes", kind="choices", choices=choices),
            OptionField("careful", "Be careful", kind="switch"),
        )

    def test_what_was_chosen_reaches_the_backend_as_it_came(self) -> None:
        self._with_choices()
        chosen = {"note": ["anything"], "size": "large", "sizes": ["large", "small"], "careful": True, "unnamed": 1}
        response = self._create(backend_options=chosen)
        self.assertEqual(response.status_code, 201, response.text)
        (spec,) = self.backend.deployed
        self.assertEqual({key: spec.options[key] for key in chosen}, chosen)
        self.assertEqual(self._create(name="own", source="deploy", backend_options=None).status_code, 201)
        for number, empty in enumerate(({}, {"sizes": [], "careful": False}, {"sizes": None})):
            response = self._create(name=f"empty_{number}", backend_options={"size": "small", **empty})
            self.assertEqual(response.status_code, 201, response.text)

    def test_what_is_not_among_the_choices_is_refused_by_the_fields_name(self) -> None:
        self._with_choices()
        for wrong, why in (
            ({"size": "huge"}, 'Size cannot be "huge". It can be: small, large.'),
            ({"size": ["small"]}, 'Size cannot be ["small"]. It can be: small, large.'),
            ({"size": ""}, 'Size cannot be "". It can be: small, large.'),
            ({"size": None}, "Size is needed."),
            ({"sizes": "small"}, 'More sizes is a list, not "small". It can have: small, large.'),
            ({"sizes": ["small", "huge"]}, 'More sizes cannot have "huge". It can have: small, large.'),
            ({"sizes": [{"a": 1}]}, 'More sizes cannot have {"a": 1}. It can have: small, large.'),
            ({"sizes": ["small", "small"]}, "More sizes names the same choice twice."),
            ({"careful": "on"}, 'Be careful is either true or false, not "on".'),
            ({"careful": 1}, "Be careful is either true or false, not 1."),
        ):
            response = self._create(backend_options={"size": "small", **wrong})
            self.assertEqual((response.status_code, response.json()["detail"]), (422, why))
        response = self._create(source="deploy", backend_options={"size": "small"})
        self.assertEqual((response.status_code, response.json()["detail"]), (422, "Size is only for managed agents."))
        response = self._create(backend_options={"size": "x" * 1000})
        self.assertLess(len(response.json()["detail"]), 200)
        self.assertEqual((self.backend.deployed, self.db.query(Agent).count()), ([], 0))

    def test_a_field_without_any_choice_left_can_be_left_empty_only(self) -> None:
        self.backend.option_fields = lambda: (OptionField("size", "Size", kind="choice"),)
        response = self._create(backend_options={"size": "small"})
        self.assertIn("It can be: nothing at the moment.", response.json()["detail"])
        self.assertEqual(self._create(backend_options={}).status_code, 201)

    def test_create_refuses_what_the_backend_cannot_do(self) -> None:
        self.assertEqual(self._create(backend="nope").status_code, 400)
        response = self._create(source="deploy")
        self.assertEqual(response.status_code, 400)
        self.assertIn("custom code", response.json()["detail"])
        self.assertEqual(self._create(tags=None).status_code, 400)
        self.assertEqual(self.backend.deployed, [])

    def test_a_second_agent_with_the_name_is_refused(self) -> None:
        self.assertEqual(self._create().status_code, 201)
        self.assertEqual(self._create().status_code, 409)
        self.assertEqual(len(self.backend.deployed), 1)

    def test_a_failed_deploy_leaves_no_agent(self) -> None:
        self.backend.fail = "deploy"
        response = self._create()
        self.assertEqual(response.status_code, 502)
        self.assertIn("deploy refused", response.json()["detail"])
        self.assertEqual(self.db.query(Agent).count(), 0)

    def test_status_and_refresh_read_the_backend(self) -> None:
        agent_id = self._create().json()["id"]
        self.backend.state = DeploymentState.READY
        body = self.client.get(f"/api/agents/{agent_id}/status").json()
        self.assertEqual((body["status"], body["endpoint_status"]), ("READY", "READY"))

        self.backend.state = DeploymentState.FAILED
        body = self.client.post(f"/api/agents/{agent_id}/refresh").json()
        self.assertEqual((body["status"], body["deployment_status"], body["status_reason"]),
                         ("FAILED", "failed", "no model"))

        self.backend.fail = "status"
        body = self.client.get(f"/api/agents/{agent_id}/status").json()
        self.assertEqual(body["status"], "FAILED")  # unchanged when the backend cannot be read

    def test_integration_info_is_refused_for_an_agent_on_another_backend(self) -> None:
        agent_id = self._create().json()["id"]
        self.backend.state = DeploymentState.READY
        self.client.get(f"/api/agents/{agent_id}/status")
        response = self.client.get(f"/api/agents/{agent_id}/integration")
        self.assertEqual(response.status_code, 404)
        self.assertIn("runs on fake", response.json()["detail"])

    def test_a_ready_agent_gets_a_draft_registry_record_and_loses_it_when_deleted(self) -> None:
        from app.services.registry_db import DatabaseRegistryClient

        registry = DatabaseRegistryClient(session_factory=self.Session)
        with patch("app.services.registry.get_registry_client", return_value=registry):
            agent_id = self._create().json()["id"]
            self.assertEqual(registry.list_records()["registryRecords"], [])  # still being created

            self.backend.state = DeploymentState.READY
            body = self.client.get(f"/api/agents/{agent_id}/status").json()
            self.assertEqual(body["registry_status"], "DRAFT")
            (record,) = registry.list_records()["registryRecords"]
            self.assertEqual(
                (record["recordId"], record["name"], record["displayName"], record["recordType"]),
                (body["registry_record_id"], "fake-support_bot", "support_bot", "AGENT"),
            )
            self.assertEqual(json.loads(record["descriptors"]["a2aAgentCard"]["data"])["url"], "fake://support_bot/ns")

            # Reading the status again does not register it twice.
            self.client.get(f"/api/agents/{agent_id}/status")
            self.assertEqual(len(registry.list_records()["registryRecords"]), 1)

            self.assertEqual(self.client.delete(f"/api/agents/{agent_id}").status_code, 200)
            self.assertEqual(registry.list_records()["registryRecords"], [])

    def test_without_a_registry_nothing_is_registered(self) -> None:
        agent_id = self._create().json()["id"]
        self.backend.state = DeploymentState.READY
        body = self.client.get(f"/api/agents/{agent_id}/status").json()
        self.assertEqual((body["status"], body["registry_record_id"], body["registry_status"]), ("READY", None, None))

    def test_delete_from_loom_only_leaves_the_backend_alone(self) -> None:
        agent_id = self._create().json()["id"]
        self.assertEqual(self.client.delete(f"/api/agents/{agent_id}").status_code, 200)
        self.assertEqual(self.backend.deleted, [])
        self.assertEqual(self.db.query(Agent).count(), 0)

    def test_delete_with_cleanup_deletes_on_the_backend(self) -> None:
        agent_id = self._create().json()["id"]
        self.assertEqual(self.client.delete(f"/api/agents/{agent_id}?cleanup_aws=true").status_code, 200)
        self.assertEqual(self.backend.deleted, [BackendRef("fake", {"namespace": "ns", "name": "support_bot"})])
        self.assertEqual(self.db.query(Agent).count(), 0)

    def test_a_refused_delete_keeps_the_agent(self) -> None:
        agent_id = self._create().json()["id"]
        self.backend.fail = "delete"
        self.assertEqual(self.client.delete(f"/api/agents/{agent_id}?cleanup_aws=true").status_code, 502)
        self.assertEqual(self.db.query(Agent).count(), 1)

    def test_invoke_streams_the_backends_chunks(self) -> None:
        agent_id = self._create().json()["id"]
        response = self.client.post(f"/api/agents/{agent_id}/invoke", json={"prompt": "Hi", "qualifier": "DEFAULT"})
        self.assertEqual(response.status_code, 200, response.text)
        events = _events(response.text)
        self.assertEqual([name for name, _ in events], ["session_start", "chunk", "tool_use", "chunk", "session_end"])
        self.assertEqual([data["text"] for name, data in events if name == "chunk"], ["Hel", "lo"])
        self.assertEqual(events[2][1], {"name": "search"})
        end = events[-1][1]
        self.assertEqual((end["input_tokens"], end["output_tokens"]), (12, 3))

        (ref, request), = self.backend.invoked
        self.assertEqual(ref, BackendRef("fake", {"namespace": "ns", "name": "support_bot"}))
        self.assertEqual(request.prompt, "Hi")
        self.assertEqual(request.session_id, end["session_id"])

        invocation = self.db.query(Invocation).one()
        self.assertEqual((invocation.status, invocation.response_text), ("complete", "Hello"))
        self.assertEqual((invocation.input_tokens, invocation.output_tokens), (12, 3))

        # The same session continues on the backend under the same id.
        self.client.post(
            f"/api/agents/{agent_id}/invoke",
            json={"prompt": "More", "qualifier": "DEFAULT", "session_id": end["session_id"]},
        )
        self.assertEqual(self.backend.invoked[1][1].session_id, end["session_id"])

    def _turn(self) -> tuple[int, str]:
        self.backend.state = DeploymentState.READY
        agent_id = self._create().json()["id"]
        body = self.client.post(f"/api/agents/{agent_id}/invoke", json={"prompt": "Hi"}).text
        invocation = self.db.query(Invocation).one()
        invocation.client_duration_ms = 3_600_000.0
        invocation.idle_memory_cost = 0.5  # as an earlier version stored it
        self.db.commit()
        return agent_id, _events(body)[0][1]["session_id"]

    def test_a_run_elsewhere_is_not_priced_at_agentcores_rates(self) -> None:
        agent_id, session_id = self._turn()
        for sessions in (self.client.get(f"/api/agents/{agent_id}/sessions").json()[0],
                         self.client.get(f"/api/agents/{agent_id}/sessions/{session_id}").json()):
            (run,) = sessions["invocations"]
            self.assertEqual(run["input_tokens"], 12)
            for cost in ("compute_cpu_cost", "compute_memory_cost", "idle_memory_cost"):
                self.assertIsNone(run[cost], cost)
        costs = self.client.get("/api/dashboard/costs").json()
        (row,) = costs["agents"]
        self.assertFalse(row["priced"])
        self.assertEqual((row["total_invocations"], row["total_input_tokens"]), (1, 12))
        for total in ("total_compute_cpu_cost", "total_compute_memory_cost", "total_idle_memory_cost"):
            self.assertEqual((row[total], costs[total]), (0, 0), total)

    def test_usage_pages_are_for_backends_that_report_usage(self) -> None:
        agent_id, _ = self._turn()

        def seen() -> tuple[bool, bool, int, str | None]:
            return (
                self.client.get("/api/backends/usage").json()["in_use"],
                self.client.get(f"/api/agents/{agent_id}").json()["usage_tracked"],
                len(self.client.get("/api/dashboard/costs/breakdown").json()["rows"]),
                self.db.query(Invocation).order_by(Invocation.id.desc()).first().usage_source,
            )

        with patch.dict("os.environ", {"LOOM_DEFAULT_BACKEND": "fake"}):
            self.assertEqual(seen(), (False, False, 0, None))
            self.backend.supported.add(Capability.USAGE)
            self.client.post(f"/api/agents/{agent_id}/invoke", json={"prompt": "Hi"})
            self.assertEqual(seen(), (True, True, 1, "agent_reported"))
            row = self.client.get("/api/dashboard/costs/breakdown").json()["rows"][0]
            self.assertEqual((row["total_invocations"], row["runtime_cost"]), (2, 0))

    def test_an_agent_on_agentcore_brings_the_usage_pages(self) -> None:
        with patch.dict("os.environ", {"LOOM_DEFAULT_BACKEND": "fake"}):
            self.assertFalse(self.client.get("/api/backends/usage").json()["in_use"])
            self.db.add(Agent(arn="arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/r", runtime_id="r", name="r",
                              region="us-east-1", account_id="123456789012", source="register"))
            self.db.commit()
            self.assertTrue(self.client.get("/api/backends/usage").json()["in_use"])
        self.db.query(Agent).delete()
        self.db.commit()
        self.assertTrue(self.client.get("/api/backends/usage").json()["in_use"], "AgentCore is offered first")

    def test_a_failed_invoke_ends_with_an_error_event(self) -> None:
        agent_id = self._create().json()["id"]
        self.backend.fail = "invoke"
        response = self.client.post(f"/api/agents/{agent_id}/invoke", json={"prompt": "Hi", "qualifier": "DEFAULT"})
        events = _events(response.text)
        self.assertEqual(events[-1][0], "error")
        self.assertIn("invoke refused", events[-1][1]["message"])
        self.assertEqual(self.db.query(Invocation).one().status, "error")

    def test_a_pause_is_put_to_the_person_and_the_turn_resumed(self) -> None:
        agent_id = self._create().json()["id"]
        pause = Pause(
            tool_calls=(PendingToolCall(id="t1", name="delete_file", arguments={"path": "/tmp/x"}),),
            questions=(PendingQuestion("Which colour?", choices=("red", "blue")), PendingQuestion("Why?")),
            hint="Deleting needs approval",
            token={"task": "task-1"},
        )
        self.backend.chunks = [{"type": "text", "content": "Wait. "}, {"type": "pause", "content": pause}]
        self.backend.resume_chunks = [
            {"type": "text", "content": "Done."},
            {"type": "metadata", "content": {"input_tokens": 5, "output_tokens": 2}},
        ]
        answers = iter([
            {"decision": "rejected", "reason": "not that file", "decided_by": "sam"},
            {"decision": "approved", "content": {"answer_0": "blue", "answer_1": ""}},
        ])

        async def decide(request_id: str, timeout: float) -> dict[str, Any]:
            return next(answers)

        with patch("app.routers.approvals.wait_for_approval", decide):
            response = self.client.post(f"/api/agents/{agent_id}/invoke", json={"prompt": "Hi", "qualifier": "DEFAULT"})
        events = _events(response.text)
        self.assertEqual(
            [name for name, _ in events],
            ["session_start", "chunk", "approval_request", "approval_resolved", "elicitation_request", "chunk", "session_end"],
        )
        approval, question = events[2][1], events[4][1]
        self.assertEqual((approval["tool_name"], approval["tool_input_summary"]), ("delete_file", '{"path": "/tmp/x"}'))
        self.assertEqual(events[3][1]["status"], "rejected")
        self.assertEqual(question["schema"]["properties"]["answer_0"], {
            "type": "string", "description": "Which colour?", "enum": ["red", "blue"],
        })
        self.assertNotIn("enum", question["schema"]["properties"]["answer_1"])

        (ref, resume), = self.backend.resumed
        self.assertEqual(resume.token, {"task": "task-1"})
        self.assertEqual(resume.decisions, (ToolDecision(id="t1", approved=False, reason="not that file"),))
        self.assertEqual(resume.answers, (("blue",), ()))
        self.assertEqual(resume.session_id, events[-1][1]["session_id"])
        self.assertEqual(self.db.query(Invocation).one().response_text, "Wait. Done.")
        self.assertEqual(events[-1][1]["input_tokens"], 5)


if __name__ == "__main__":
    unittest.main()
