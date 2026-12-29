"""Evaluations of agents on a backend other than AgentCore.

Loom keeps what is the same everywhere: the routes, their rights, the test
cases, the runs and their history (``app/routers/evaluations.py``). A backend
with the capability ``evaluations`` asks its agents and scores their answers,
as an ``EvaluationBackend``. Agents on AgentCore never come here.

A run is a row before the backend hears of it, so the rows are the queue. The
backend's worker reports through ``report_run`` and, after a restart, finds
what was left with ``waiting_runs``. No access token is stored, so a run that
is found again has none.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.backends.base import BackendRef, Capability
from app.backends.registry import DEFAULT_BACKEND, backend_for
from app.dependencies.auth import UserInfo
from app.models.agent import Agent
from app.models.evaluation import EVALUATION_MODE_ON_DEMAND, EvaluationRun, EvaluationTestCase
from app.models.invocation import Invocation
from app.models.session import InvocationSession

logger = logging.getLogger(__name__)

IN_PROGRESS = frozenset({"PENDING", "INVOKING", "WAITING_FOR_LOGS", "EVALUATING"})
REPORTED = frozenset({"INVOKING", "EVALUATING", "COMPLETED", "ERROR"})
_SCORE_FIELDS = ("evaluator", "value", "label", "explanation", "level")


@dataclass(frozen=True)
class Evaluator:
    """Something an answer can be scored by, as the form for a test case offers it."""

    id: str
    name: str
    description: str = ""
    group: str = ""


@dataclass(frozen=True)
class SuggestedTestCase:
    """A draft of a test case, for a person to check, change and keep.

    ``expected_response`` is empty when whoever wrote it can't know the right answer.
    """

    name: str
    prompt: str
    evaluator_ids: tuple[str, ...]
    expected_response: str = ""
    expected_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationRequest:
    """One run of a test case.

    With ``ask`` the agent is asked ``prompt`` in the session ``session_id``.
    Without it that session was asked already, and ``answer`` is scored (again).
    ``answer`` is None while nobody knows one. ``expected_tools`` are the names
    of the tools the agent should have used; empty means not checked.
    """

    run_id: int
    agent_id: int
    test_case_id: int
    session_id: str
    prompt: str
    ask: bool
    answer: str | None
    expected_response: str | None
    expected_tools: tuple[str, ...]
    evaluator_ids: tuple[str, ...]
    pass_threshold: float
    model_id: str | None


@dataclass(frozen=True)
class EvaluationCaller:
    """Who started a run. The agent is asked in their name."""

    user: UserInfo
    access_token: str | None = field(default=None, repr=False)

    @property
    def username(self) -> str:
        return self.user.username

    @property
    def groups(self) -> tuple[str, ...]:
        return tuple(self.user.groups or ())


@dataclass(frozen=True)
class WaitingRun:
    """A run that isn't finished, with where its agent lives and who started it.

    Another Loom process may be working on it, as during an update: ``since``
    is when it last changed (UTC, without a timezone). ``username`` is None
    for the moment before the backend was given the run.
    """

    request: EvaluationRequest
    ref: BackendRef
    status: str
    since: datetime
    username: str | None


class EvaluationRefused(Exception):
    """Why an agent may not be asked for a run, as a sentence for a person."""


@runtime_checkable
class EvaluationBackend(Protocol):
    """What a backend with the capability ``evaluations`` offers beside ``AgentBackend``.

    It may also define ``tools(ref) -> Sequence[str]``, the names a test case
    can expect the agent to use, ``before_run(ref) -> str``, a sentence that a
    person has to agree to before a run starts, and ``suggest_test_cases(ref,
    wish, existing) -> Sequence[SuggestedTestCase]``, drafts for what a person
    wishes to test (empty for no wish) that don't repeat the ``existing``
    questions. That one may take minutes.
    """

    def evaluators(self, ref: BackendRef) -> Sequence[Evaluator]:
        """What an answer of this agent can be scored by."""

    def start_evaluations(self, ref: BackendRef, runs: Sequence[EvaluationRequest], caller: EvaluationCaller) -> None:
        """Take these runs and return at once. A ``BackendError`` ends them with its message."""

    def stop_evaluations(self, ref: BackendRef, run_ids: Sequence[int]) -> None:
        """Do no more work for these runs, which are stopped or deleted already."""


def evaluated_elsewhere(agent: Agent) -> bool:
    """Whether the agent is evaluated by a backend other than AgentCore."""
    return (agent.backend or DEFAULT_BACKEND) != DEFAULT_BACKEND


def evaluation_backend_for(agent: Agent) -> tuple[Any, BackendRef]:
    """The agent's backend and its reference there; 409 when it has no evaluations."""
    backend, ref = backend_for(agent)
    if not backend.capabilities().supports(Capability.EVALUATIONS) or not isinstance(backend, EvaluationBackend):
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"{backend.display_name} has no evaluations")
    return backend, ref


def _asked(db: Session, session_id: str) -> Invocation | None:
    return db.query(Invocation).filter(Invocation.session_id == session_id).order_by(Invocation.created_at).first()


def request_for(db: Session, run: EvaluationRun, tc: EvaluationTestCase) -> EvaluationRequest:
    asked = _asked(db, run.session_id)
    return EvaluationRequest(
        run_id=run.id,
        agent_id=tc.agent_id,
        test_case_id=tc.id,
        session_id=run.session_id,
        # The test case can have changed since its question was asked.
        prompt=(asked.prompt_text if asked else None) or tc.prompt,
        ask=asked is None,
        answer=asked.response_text if asked else None,
        expected_response=tc.expected_response,
        expected_tools=tuple(tc.get_expected_tools()),
        evaluator_ids=tuple(tc.get_evaluator_ids()),
        pass_threshold=tc.pass_threshold,
        model_id=tc.model_id,
    )


def _score(score: Mapping[str, Any]) -> dict[str, Any]:
    value = score.get("value")
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
        raise ValueError("A score's value is a number or None")
    return {key: score.get(key) for key in _SCORE_FIELDS}


def report_run(run_id: int, status: str, scores: Sequence[Mapping[str, Any]] | None = None,
               errors: Sequence[str] | None = None) -> bool:
    """Say how far a run is. False when it was stopped, deleted or finished meanwhile, so there is nothing left to do for it.

    ``status`` is INVOKING, EVALUATING, COMPLETED or ERROR. A run without a
    number to judge by is an ERROR, which the page shows as "couldn't score"
    and counts neither as passed nor as failed; an ERROR keeps no scores.
    """
    from app.db import SessionLocal

    if status not in REPORTED:
        raise ValueError(f"{status!r} is none of {sorted(REPORTED)}")
    values: dict[Any, Any] = {EvaluationRun.status: status, EvaluationRun.updated_at: datetime.utcnow()}
    if status in ("COMPLETED", "ERROR"):
        found, wrong = [_score(s) for s in scores or ()], list(errors or ())
        if status == "ERROR" or all(score["value"] is None for score in found):
            values[EvaluationRun.status], found = "ERROR", []
            wrong = wrong or ["No evaluator returned a score for this session."]
        values |= {EvaluationRun.results_json: json.dumps(found), EvaluationRun.errors_json: json.dumps(wrong)}
    db = SessionLocal()
    try:
        # One statement, so a stop that comes at the same moment isn't overwritten.
        changed = db.query(EvaluationRun).filter(
            EvaluationRun.id == run_id, EvaluationRun.status.in_(IN_PROGRESS),
        ).update(values, synchronize_session=False)
        db.commit()
        return changed == 1
    finally:
        db.close()


def _runs_of(db: Session, kind: str):
    return db.query(EvaluationRun, EvaluationTestCase, Agent).join(
        EvaluationTestCase, EvaluationRun.test_case_id == EvaluationTestCase.id,
    ).join(Agent, EvaluationTestCase.agent_id == Agent.id).filter(Agent.backend == kind)


def waiting_runs(kind: str) -> list[WaitingRun]:
    """The runs of this backend's agents that aren't finished, the oldest first."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        rows = _runs_of(db, kind).filter(EvaluationRun.status.in_(IN_PROGRESS)).order_by(EvaluationRun.id).all()
        return [
            WaitingRun(request_for(db, run, tc), backend_for(agent)[1], run.status, run.updated_at or run.created_at, run.started_by)
            for run, tc, agent in rows
        ]
    finally:
        db.close()


def begin_invocation(run_id: int, caller: EvaluationCaller) -> str:
    """Record a run's question as a session of the caller, before the agent is asked; returns the invocation's id.

    Raises ``EvaluationRefused`` when the run is over, was asked already, or
    the caller may not ask the agent (any more), not with that model, or has
    reached a usage limit.
    """
    from app.db import SessionLocal
    from app.routers.evaluations import _model_not_allowed, _start_invocation
    from app.routers.utils import get_agent_or_404
    from app.services.usage_limits import check_agent_usage_limits

    db = SessionLocal()
    try:
        run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id, EvaluationRun.status.in_(IN_PROGRESS)).first()
        if run is None:
            raise EvaluationRefused("This run is over.")
        tc = run.test_case
        try:
            agent = get_agent_or_404(tc.agent_id, db, caller.user)
        except HTTPException as exc:
            raise EvaluationRefused(f"Not asked: {exc.detail}") from None
        if refused := _model_not_allowed(tc.model_id, agent.get_allowed_model_ids()):
            raise EvaluationRefused(refused)
        decision = check_agent_usage_limits(db, agent, caller.username, list(caller.groups), tc.model_id)
        if decision.enforcement in ("block", "throttle"):
            raise EvaluationRefused(decision.block_message())
        try:
            return _start_invocation(db, agent.id, run.session_id, tc.prompt, caller.username,
                                     tc.model_id or agent.get_default_model_id(), groups=list(caller.groups))
        except IntegrityError:
            db.rollback()
            raise EvaluationRefused("This run was asked already.") from None
    finally:
        db.close()


def finish_invocation(invocation_id: str, answer: str | None, error: str | None = None,
                      input_tokens: int | None = None, output_tokens: int | None = None) -> None:
    """Record what the agent answered, or why it didn't, and the tokens if the backend knows them."""
    from app.db import SessionLocal
    from app.services.token_usage import USAGE_SOURCE_AGENT

    db = SessionLocal()
    try:
        invocation = db.query(Invocation).filter(Invocation.invocation_id == invocation_id).first()
        if invocation is None:
            return
        invocation.status = invocation.session.status = "complete" if error is None else "error"
        invocation.response_text = answer
        invocation.error_message = error
        invocation.cost_source = invocation.session.agent.backend
        if input_tokens is not None or output_tokens is not None:
            invocation.input_tokens, invocation.output_tokens = input_tokens or 0, output_tokens or 0
            if backend_for(invocation.session.agent)[0].capabilities().supports(Capability.USAGE):
                invocation.usage_source = USAGE_SOURCE_AGENT
        db.commit()
    finally:
        db.close()


def forget_runs(kind: str, before: datetime) -> int:
    """Delete this backend's finished runs that started before then, with the sessions they made; returns how many runs.

    A session stays while another run needs it, or when a person went on with
    the conversation.
    """
    from app.db import SessionLocal

    if before.tzinfo is not None:
        before = before.astimezone(timezone.utc).replace(tzinfo=None)
    db = SessionLocal()
    try:
        old = _runs_of(db, kind).filter(EvaluationRun.created_at < before, EvaluationRun.status.notin_(IN_PROGRESS)).all()
        sessions = {run.session_id for run, _, _ in old}
        for run, tc, _ in old:
            if tc.last_batch_evaluation_id == str(run.id):
                tc.last_batch_evaluation_id = tc.last_run_at = None
            db.delete(run)
        db.flush()
        for session_id in sessions:
            if db.query(EvaluationRun.id).filter(EvaluationRun.session_id == session_id).first():
                continue
            session = db.query(InvocationSession).filter(InvocationSession.session_id == session_id).first()
            if session is not None and len(session.invocations) <= 1:
                db.delete(session)
        db.commit()
        return len(old)
    finally:
        db.close()


def start_runs(db: Session, agent: Agent, runs: Sequence[tuple[EvaluationRun, EvaluationTestCase]],
               caller: EvaluationCaller) -> None:
    """Hand runs that were just written to the agent's backend. If it doesn't take them, they end with the reason."""
    from app.backends.base import BackendError

    backend, ref = evaluation_backend_for(agent)
    run_ids = [run.id for run, _ in runs]
    for run, _ in runs:
        run.started_by = caller.username
        run.evaluation_mode = EVALUATION_MODE_ON_DEMAND
    db.commit()
    try:
        backend.start_evaluations(ref, [request_for(db, run, tc) for run, tc in runs], caller)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, BackendError) else f"{backend.display_name} could not start this run."
        logger.warning("%s did not take the evaluation runs %s: %s", backend.kind, run_ids, exc,
                       exc_info=not isinstance(exc, BackendError))
        for run_id in run_ids:
            report_run(run_id, "ERROR", errors=[reason])
    db.expire_all()


def stop_runs(agent: Agent, run_ids: Sequence[int]) -> None:
    """Tell the backend that nobody waits for these runs. They are over in Loom whether or not it hears it."""
    try:
        backend, ref = evaluation_backend_for(agent)
        backend.stop_evaluations(ref, list(run_ids))
    except Exception as exc:
        logger.warning("Could not tell %s to stop the evaluation runs %s: %s", agent.backend, list(run_ids), exc)
