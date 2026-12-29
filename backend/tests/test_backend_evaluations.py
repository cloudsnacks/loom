"""Evaluations of an agent on a backend other than AgentCore: the routes, and what the backend's worker calls."""

import unittest
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.backends import BackendError, BackendRef, BackendRegistry, Capabilities, Capability
from app.backends import evaluations as seam
from app.backends.agentcore import AgentCoreBackend
from app.backends.registry import reset_registry
from app.db import Base, get_db
from app.dependencies.auth import UserInfo, derive_scopes, get_current_user
from app.main import app
from app.models.agent import Agent
from app.models.evaluation import EvaluationRun, EvaluationTestCase
from app.models.invocation import Invocation
from app.models.session import InvocationSession
from app.services.usage_limits import UsageDecision

GROUPS = ["t-admin", "g-admins-super"]
ADA = UserInfo(sub="1", username="ada", groups=GROUPS, scopes=derive_scopes(GROUPS))
STRANGER = UserInfo(sub="2", username="eve", groups=["t-admin", "g-admins-other"], scopes=derive_scopes(["t-admin", "g-admins-other"]))
CASE = {"name": "capital", "prompt": "What is the capital of France?", "expected_response": "Paris",
        "evaluator_ids": ["right"], "pass_threshold": 0.5, "expected_tools": ["search"]}
GOOD = {"evaluator": "right", "value": 1.0, "label": "Yes", "explanation": "It says Paris.", "level": "Trace", "more": "dropped"}


class ScoringBackend:
    """Keeps what it is given. The tests do the worker's part."""

    kind = "fake"
    display_name = "Fake"

    def __init__(self) -> None:
        self.can = {Capability.INVOKE, Capability.EVALUATIONS}
        self.started: list[tuple[BackendRef, list[seam.EvaluationRequest], seam.EvaluationCaller]] = []
        self.stopped: list[int] = []
        self.wished: list[tuple] = []
        self.held = lambda: False
        self.fails: dict[str, Exception] = {}

    def capabilities(self) -> Capabilities:
        return Capabilities(frozenset(self.can))

    def _at(self, method: str) -> None:
        if method in self.fails:
            raise self.fails[method]

    def _not_here(self, *args):
        raise NotImplementedError

    deploy = update = status = delete = invoke = resume = _not_here

    def evaluators(self, ref):
        self._at("evaluators")
        return [seam.Evaluator("right", "Right answer", "Does it say what was expected?", "Answer"), seam.Evaluator("kind", "Kind")]

    def tools(self, ref):
        return ["search", "read"]

    def before_run(self, ref):
        self._at("before_run")
        return "This agent can change files."

    def suggest_test_cases(self, ref, wish, existing):
        self._at("suggest")
        self.wished.append((ref.get("name"), wish, list(existing), self.held()))
        return [seam.SuggestedTestCase("capital", "What is the capital of France?", ("right",), "Paris", ("search",)),
                seam.SuggestedTestCase("news", "What happened today?", ("right",))]

    def start_evaluations(self, ref, runs, caller):
        self._at("start")
        self.started.append((ref, list(runs), caller))

    def stop_evaluations(self, ref, run_ids):
        self.stopped += run_ids
        self._at("stop")


class TestBackendEvaluations(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        Base.metadata.create_all(bind=engine)
        self.Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        self.db = self.Session()
        self.user = ADA
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.backend = ScoringBackend()
        registry = BackendRegistry()
        registry.register(AgentCoreBackend())
        registry.register(self.backend)
        reset_registry(registry)
        # Nothing here may ask AWS.
        for patcher in (patch("app.db.SessionLocal", self.Session),
                        patch("boto3.client", side_effect=AssertionError("AWS was asked")),
                        patch("boto3.Session", side_effect=AssertionError("AWS was asked"))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.agent = self._agent("fake", "helper")
        self.client = TestClient(app)
        self.url = f"/api/agents/{self.agent.id}/evaluations"

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        reset_registry(None)
        self.db.close()

    def _agent(self, backend: str, name: str) -> Agent:
        agent = Agent(arn=f"{backend}://{name}", runtime_id=name, name=name, region="", account_id="", source="backend", status="READY",
                      backend=backend, backend_ref=f'{{"name": "{name}"}}')
        agent.set_tags({"loom:group": "demo"})
        self.db.add(agent)
        self.db.commit()
        return agent

    def _case(self, **change: Any) -> dict[str, Any]:
        made = self.client.post(f"{self.url}/test-cases", json=CASE | change)
        self.assertEqual(made.status_code, 201, made.text)
        return made.json()

    def _run(self, case: dict[str, Any], how: str = "run") -> int:
        started = self.client.post(f"{self.url}/test-cases/{case['id']}/{how}")
        self.assertEqual(started.status_code, 200, started.text)
        return int(started.json()["batch_evaluation_id"])

    def _last(self, case: dict[str, Any]) -> dict[str, Any]:
        self.db.expire_all()
        return self.client.get(f"{self.url}/test-cases/{case['id']}/last-run").json()

    def _answered(self, run_id: int, answer: str | None = "Paris", error: str | None = None) -> None:
        caller = self.backend.started[-1][2]
        self.assertTrue(seam.report_run(run_id, "INVOKING"))
        seam.finish_invocation(seam.begin_invocation(run_id, caller), answer, error, 10, 5)

    # The routes

    def test_the_backend_says_what_there_is_to_choose(self) -> None:
        self.assertEqual(self.client.get(f"{self.url}/setup").json(), {
            "scored_by": "Fake", "checks_tools": True, "tools": ["search", "read"], "before_run": "This agent can change files.",
            "suggests": True})
        self.assertEqual(self.client.get(f"{self.url}/evaluators").json()[0], {
            "id": "right", "name": "Right answer", "description": "Does it say what was expected?", "type": None, "group": "Answer"})
        self.assertEqual(self.client.get(self.url).json(), {"online": [], "batch": []})
        self.assertEqual(self.client.get(f"{self.url}/results?source_type=online&source_id=abc").status_code, 404)
        self.assertEqual(self.client.get(f"{self.url}/traces/{'a' * 32}/exchange").json(), {"prompt": None, "answer": None})

    def test_what_a_backend_does_not_offer_is_empty(self) -> None:
        with patch.object(ScoringBackend, "tools", None), patch.object(ScoringBackend, "before_run", None):
            setup = self.client.get(f"{self.url}/setup").json()
        self.assertEqual((setup["checks_tools"], setup["tools"], setup["before_run"]), (True, [], None))

    def test_suggestions_are_drafts_and_nothing_is_saved(self) -> None:
        self._case(prompt="What is 1 + 1?")
        self.backend.held = lambda: self.db.in_transaction()
        drafts = self.client.post(f"{self.url}/suggest", json={"wish": "  geography ", "seen": ["Where is Rome?"]})
        self.assertEqual(drafts.json(), [
            {"name": "capital", "prompt": "What is the capital of France?", "expected_response": "Paris", "expected_tools": ["search"], "evaluator_ids": ["right"]},
            {"name": "news", "prompt": "What happened today?", "expected_response": "", "expected_tools": [], "evaluator_ids": ["right"]}])
        self.assertEqual(self.backend.wished, [("helper", "geography", ["What is 1 + 1?", "Where is Rome?"], False)])
        self.assertEqual(self.db.query(EvaluationTestCase).count(), 1)

    def test_who_may_ask_for_suggestions_and_when_there_are_none(self) -> None:
        url = f"{self.url}/suggest"
        self.assertEqual(self.client.post(url, json={"wish": "x" * 2001}).status_code, 422)
        self.backend.fails = {"suggest": BackendError("The model is busy.")}
        failed = self.client.post(url, json={})
        self.assertEqual((failed.status_code, failed.json()["detail"]), (502, "Fake: The model is busy."))
        for user in (STRANGER, UserInfo(sub="4", username="reader", groups=GROUPS, scopes={"agent:read"})):
            self.user = user
            self.assertEqual(self.client.post(url, json={}).status_code, 403)
        self.user = ADA
        with patch.object(ScoringBackend, "suggest_test_cases", None):
            self.assertFalse(self.client.get(f"{self.url}/setup").json()["suggests"])
            self.assertEqual(self.client.post(url, json={}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/agents/{self._agent('agentcore', 'aws').id}/evaluations/suggest", json={}).status_code, 409)
        self.assertEqual(self.backend.wished, [])

    def test_a_backend_that_fails_says_so_only_with_its_own_words(self) -> None:
        self.backend.fails = {"before_run": BackendError("the agent is gone"), "evaluators": KeyError("secret-detail")}
        failed = self.client.get(f"{self.url}/setup")
        self.assertEqual((failed.status_code, failed.json()["detail"]), (502, "Fake: the agent is gone"))
        failed = self.client.get(f"{self.url}/evaluators")
        self.assertEqual((failed.status_code, failed.json()["detail"]), (502, "Fake: it did not answer as expected"))

    def test_a_test_case_can_only_name_what_the_backend_scores_by(self) -> None:
        case = self._case()
        self.assertEqual((case["evaluation_mode"], case["expected_tools"]), ("on_demand", ["search"]))
        refused = self.client.post(f"{self.url}/test-cases", json=CASE | {"evaluator_ids": ["right", "Builtin.Correctness"]})
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(refused.json()["detail"], 'There is no check "Builtin.Correctness". It can be: kind, right.')
        changed = self.client.put(f"{self.url}/test-cases/{case['id']}", json=CASE | {"expected_tools": []}).json()
        self.assertEqual(changed["expected_tools"], [])

    def test_a_run_reaches_the_backend_and_its_scores_the_page(self) -> None:
        case = self._case()
        run_id = self._run(case)
        (ref, (request,), caller), = self.backend.started
        self.assertEqual((ref.get("name"), caller.username, caller.groups, caller.access_token), ("helper", "ada", tuple(GROUPS), None))
        self.assertEqual(
            (request.run_id, request.ask, request.answer, request.prompt, request.expected_response, request.expected_tools, request.evaluator_ids,
             request.pass_threshold), (run_id, True, None, CASE["prompt"], "Paris", ("search",), ("right",), 0.5))
        self.assertEqual(self._last(case)["status"], "PENDING")
        self._answered(run_id)
        self.assertEqual(self._last(case)["status"], "INVOKING")
        self.assertTrue(seam.report_run(run_id, "EVALUATING"))
        self.assertTrue(seam.report_run(run_id, "COMPLETED", [GOOD], ["kind: not judged"]))
        last = self._last(case)
        self.assertEqual((last["status"], last["scores"], last["errors"]),
                         ("COMPLETED", [{k: v for k, v in GOOD.items() if k != "more"}], ["kind: not judged"]))
        session = self.client.get(f"/api/agents/{self.agent.id}/sessions/{last['session_id']}").json()
        self.assertEqual((session["user_id"], session["invocations"][0]["response_text"], session["invocations"][0]["input_tokens"],
                          session["invocations"][0]["cost_source"]), ("ada", "Paris", 10, "fake"))

    def test_run_all_hands_over_every_test_case_at_once(self) -> None:
        self.assertEqual(self.client.post(f"{self.url}/test-cases/run-all").json(), {"runs": [], "batch_jobs": 0})
        cases = [self._case(name=name) for name in ("a", "b")]
        started = self.client.post(f"{self.url}/test-cases/run-all").json()
        ((_, requests, _),) = self.backend.started
        self.assertEqual([r.test_case_id for r in requests], [c["id"] for c in cases])
        self.assertEqual(([r["batch_evaluation_id"] for r in started["runs"]], started["batch_jobs"]), ([str(r.run_id) for r in requests], 0))

    def test_a_run_that_the_backend_does_not_take_ends_with_the_reason(self) -> None:
        case = self._case()
        for wrong, why in ((BackendError("The judge is away."), "The judge is away."), (KeyError("detail"), "Fake could not start this run.")):
            self.backend.fails = {"start": wrong}
            self._run(case)
            last = self._last(case)
            self.assertEqual((last["status"], last["errors"], last["scores"]), ("ERROR", [why], []))

    def test_score_again_brings_the_question_and_answer_of_then(self) -> None:
        case = self._case()
        self._answered(run_id := self._run(case))
        busy = self.client.post(f"{self.url}/test-cases/{case['id']}/rescore")
        self.assertEqual(busy.status_code, 409)
        seam.report_run(run_id, "ERROR", errors=["The judge was away."])
        self.client.put(f"{self.url}/test-cases/{case['id']}", json=CASE | {"prompt": "Another question", "expected_response": "Paris!"})
        again = self._run(case, "rescore")
        request = self.backend.started[-1][1][0]
        self.assertEqual((request.run_id, request.ask, request.prompt, request.answer, request.expected_response),
                         (again, False, CASE["prompt"], "Paris", "Paris!"))
        with self.assertRaisesRegex(seam.EvaluationRefused, "asked already"):
            seam.begin_invocation(again, self.backend.started[-1][2])

    def test_without_an_answer_there_is_nothing_to_score_again(self) -> None:
        case = self._case()
        self._answered(run_id := self._run(case), None, "no model")
        seam.report_run(run_id, "ERROR", errors=["The agent did not answer."])
        refused = self.client.post(f"{self.url}/test-cases/{case['id']}/rescore")
        self.assertEqual((refused.status_code, refused.json()["detail"]), (400, "There is no answer to score. Run the test case again"))

    def test_a_stopped_run_stays_stopped(self) -> None:
        case = self._case()
        run_id = self._run(case)
        self.backend.fails = {"stop": RuntimeError("away")}
        stopped = self.client.post(f"{self.url}/test-cases/{case['id']}/runs/{run_id}/stop").json()
        self.assertEqual((stopped["status"], stopped["errors"], self.backend.stopped), ("STOPPED", ["Stopped by ada."], [run_id]))
        self.assertFalse(seam.report_run(run_id, "COMPLETED", [GOOD]))
        self.assertEqual((self._last(case)["status"], self._last(case)["scores"]), ("STOPPED", []))
        with self.assertRaisesRegex(seam.EvaluationRefused, "over"):
            seam.begin_invocation(run_id, self.backend.started[0][2])

    def test_a_deleted_test_case_ends_its_run(self) -> None:
        case = self._case()
        run_id = self._run(case)
        self.assertEqual(self.client.delete(f"{self.url}/test-cases/{case['id']}").status_code, 204)
        self.assertEqual((self.backend.stopped, seam.report_run(run_id, "EVALUATING")), ([run_id], False))

    def test_a_persons_verdict_stands_beside_the_scores(self) -> None:
        case = self._case()
        self._answered(run_id := self._run(case))
        url = f"{self.url}/test-cases/{case['id']}/runs/{run_id}/verdict"
        self.assertEqual(self.client.put(url, json={"verdict": "bad"}).status_code, 409)
        seam.report_run(run_id, "COMPLETED", [GOOD])
        before = self._last(case)
        ended = self.db.get(EvaluationRun, run_id).updated_at
        self.assertEqual((before["answered"], before["person_verdict"]), (True, None))
        after = self.client.put(url, json={"verdict": "bad"}).json()
        self.assertEqual((after["person_verdict"]["verdict"], after["person_verdict"]["by"]), ("bad", "ada"))
        self.assertEqual({**after, "person_verdict": None}, before)
        self.assertEqual(self._last(case), after)
        self.assertEqual(self.client.get(f"{self.url}/test-cases/{case['id']}/runs").json()[0]["person_verdict"], after["person_verdict"])
        self.assertEqual(self.db.get(EvaluationRun, run_id).updated_at, ended)
        self.user = UserInfo(sub="3", username="bob", groups=GROUPS, scopes=ADA.scopes)
        self.assertEqual(self.client.put(url, json={"verdict": "good"}).json()["person_verdict"]["by"], "bob")
        for wrong in ({"verdict": "maybe"}, {}):
            self.assertEqual(self.client.put(url, json=wrong).status_code, 422)
        self.user = STRANGER
        self.assertEqual(self.client.put(url, json={"verdict": "bad"}).status_code, 403)
        self.user = UserInfo(sub="4", username="reader", groups=GROUPS, scopes={"agent:read"})
        self.assertEqual(self.client.put(url, json={"verdict": "bad"}).status_code, 403)
        self.user = ADA
        self.assertEqual(self.client.put(url, json={"verdict": None}).json(), before)

    def test_a_person_can_judge_what_the_judge_could_not_but_not_nothing(self) -> None:
        for name, answer, status in (("answered", "Paris", 200), ("silent", None, 409)):
            case = self._case(name=name)
            self._answered(run_id := self._run(case), answer)
            seam.report_run(run_id, "ERROR", errors=["Not judged."])
            put = self.client.put(f"{self.url}/test-cases/{case['id']}/runs/{run_id}/verdict", json={"verdict": "good"})
            self.assertEqual(put.status_code, status, put.text)

    def test_a_backend_without_evaluations_has_none(self) -> None:
        case = self._case()
        self.backend.can.discard(Capability.EVALUATIONS)
        for method, path in (("GET", "/setup"), ("GET", "/evaluators"), ("POST", "/test-cases/run-all"), ("POST", f"/test-cases/{case['id']}/run")):
            refused = self.client.request(method, self.url + path)
            self.assertEqual((refused.status_code, refused.json()["detail"]), (409, "Fake has no evaluations"), path)
        self.assertEqual((self.db.query(EvaluationRun).count(), self.client.get(self.url).json()), (0, {"online": [], "batch": []}))

    def test_another_group_reaches_none_of_it(self) -> None:
        case = self._case()
        self.user = STRANGER
        for method, path in (("GET", "/setup"), ("GET", "/evaluators"), ("POST", f"/test-cases/{case['id']}/run"), ("POST", "/test-cases/run-all")):
            self.assertEqual(self.client.request(method, self.url + path).status_code, 403, path)
        self.assertEqual(self.backend.started, [])

    def test_an_agent_on_agentcore_keeps_its_own(self) -> None:
        url = f"/api/agents/{self._agent('agentcore', 'aws-AbCdEf1234').id}/evaluations"
        self.assertEqual(self.client.get(f"{url}/setup").json(), {"scored_by": "AgentCore", "checks_tools": False, "tools": [], "before_run": None, "suggests": False})
        case = CASE | {"evaluator_ids": ["Builtin.Correctness"]}
        self.assertEqual(self.client.post(f"{url}/test-cases", json=case).status_code, 422)
        made = self.client.post(f"{url}/test-cases", json=case | {"expected_tools": []})
        self.assertEqual((made.status_code, made.json()["evaluation_mode"]), (201, "batch"))
        self.assertEqual(self.backend.started, [])

    # What the worker calls

    def test_what_a_worker_may_report(self) -> None:
        run_id = self._run(case := self._case())
        for wrong in ("PENDING", "STOPPED", "done"):
            with self.assertRaises(ValueError):
                seam.report_run(run_id, wrong)
        for value in (float("nan"), float("inf"), True, "1"):
            with self.assertRaises(ValueError):
                seam.report_run(run_id, "COMPLETED", [GOOD | {"value": value}])
        self.assertEqual(self._last(case)["status"], "PENDING")
        self.assertTrue(seam.report_run(run_id, "COMPLETED", []))
        self.assertEqual((self._last(case)["status"], self._last(case)["errors"]), ("ERROR", ["No evaluator returned a score for this session."]))
        self.assertFalse(seam.report_run(run_id, "COMPLETED", [GOOD]))

    def test_a_run_that_could_not_be_scored_has_no_scores(self) -> None:
        for status, score in (("ERROR", GOOD), ("COMPLETED", GOOD | {"value": None})):
            run_id = self._run(case := self._case(name=status))
            self.assertTrue(seam.report_run(run_id, status, [score], ["Not judged."]))
            last = self._last(case)
            self.assertEqual((last["status"], last["scores"], last["errors"]), ("ERROR", [], ["Not judged."]))

    def test_after_a_restart_the_unfinished_runs_are_found(self) -> None:
        first, second, third = (self._run(self._case(name=name)) for name in "abc")
        self._answered(second)
        seam.report_run(third, "COMPLETED", [GOOD])
        waiting = seam.waiting_runs("fake")
        self.assertEqual([(w.request.run_id, w.status, w.request.ask, w.request.answer, w.username, w.ref.get("name")) for w in waiting],
                         [(first, "PENDING", True, None, "ada", "helper"), (second, "INVOKING", False, "Paris", "ada", "helper")])
        self.assertLess(abs(datetime.utcnow() - waiting[1].since), timedelta(minutes=1))
        self.assertEqual(seam.waiting_runs("agentcore"), [])

    def test_who_may_not_ask_the_agent_is_refused_when_it_comes_to_it(self) -> None:
        run_id = self._run(self._case(model_id="large"))
        with self.assertRaisesRegex(seam.EvaluationRefused, "^Not asked: "):
            seam.begin_invocation(run_id, seam.EvaluationCaller(STRANGER))
        with patch("app.services.usage_limits.check_agent_usage_limits", return_value=UsageDecision(enforcement="block")), \
                self.assertRaises(seam.EvaluationRefused):
            seam.begin_invocation(run_id, seam.EvaluationCaller(ADA))
        self.agent.set_allowed_model_ids(["small"])
        self.db.commit()
        with self.assertRaisesRegex(seam.EvaluationRefused, "allowed models"):
            seam.begin_invocation(run_id, seam.EvaluationCaller(ADA))
        self.assertEqual(self.db.query(InvocationSession).count(), 0)
        self.assertNotIn("the-token", repr(seam.EvaluationCaller(ADA, "the-token")))

    def test_old_runs_are_forgotten_with_what_they_asked(self) -> None:
        cases = [self._case(name=name) for name in ("old", "running", "shared", "went-on")]
        old, running, shared, went_on = (self._run(c) for c in cases)
        for run_id in (old, shared, went_on):
            self._answered(run_id)
            seam.report_run(run_id, "COMPLETED", [GOOD])
        newer = self._run(cases[2], "rescore")
        runs = {r.id: r for r in self.db.query(EvaluationRun)}
        for run_id in (old, running, shared, went_on):
            runs[run_id].created_at = datetime.utcnow() - timedelta(days=100)
        self.db.add(Invocation(session_id=runs[went_on].session_id, invocation_id="more", status="complete", created_at=datetime.utcnow()))
        self.db.commit()
        kept = {runs[shared].session_id, runs[went_on].session_id}
        before = datetime.now(timezone(timedelta(hours=9))) - timedelta(days=90)
        self.assertEqual((seam.forget_runs("agentcore", before), seam.forget_runs("fake", before), seam.forget_runs("fake", before)), (0, 3, 0))
        self.db.expire_all()
        self.assertEqual({r.id for r in self.db.query(EvaluationRun)}, {running, newer})
        self.assertEqual({s.session_id for s in self.db.query(InvocationSession)}, kept)
        last = {tc.name: tc.last_batch_evaluation_id for tc in self.db.query(EvaluationTestCase)}
        self.assertEqual(last, {"old": None, "running": str(running), "shared": str(newer), "went-on": None})


if __name__ == "__main__":
    unittest.main()
