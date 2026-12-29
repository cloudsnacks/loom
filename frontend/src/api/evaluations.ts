import { apiFetch } from "./client";
import type {
  EvaluationOverviewResponse,
  EvaluationResultsResponse,
  EvaluatedExchangeResponse,
  EvaluationSetup,
  EvaluatorInfo,
  PersonVerdict,
  EvaluationTestCase,
  EvaluationTestCaseRequest,
  RunAllResponse,
  RunTestCaseResponse,
  SuggestedTestCase,
  TestCaseRunDetailResponse,
  TestCaseRunSummary,
} from "./types";

export type EvaluationSourceType = "online" | "batch";

/** Online configs and batch runs that evaluate this agent. */
export function getAgentEvaluations(agentId: number): Promise<EvaluationOverviewResponse> {
  return apiFetch<EvaluationOverviewResponse>(`/api/agents/${agentId}/evaluations`);
}

/** Per-trace scores from one evaluation source. `days` applies to online sources. */
export function getEvaluationResults(
  agentId: number,
  sourceType: EvaluationSourceType,
  sourceId: string,
  days = 7,
): Promise<EvaluationResultsResponse> {
  const qs = new URLSearchParams({ source_type: sourceType, source_id: sourceId, days: String(days) });
  return apiFetch<EvaluationResultsResponse>(`/api/agents/${agentId}/evaluations/results?${qs.toString()}`);
}

/** The prompt and answer of one evaluated trace. */
export function getEvaluatedExchange(agentId: number, traceId: string): Promise<EvaluatedExchangeResponse> {
  return apiFetch<EvaluatedExchangeResponse>(
    `/api/agents/${agentId}/evaluations/traces/${encodeURIComponent(traceId)}/exchange`,
  );
}

/** Modified by cloudsnacks (FORK_PATCHES.md): who scores this agent's test cases, and what to know before a run. */
export function getEvaluationSetup(agentId: number): Promise<EvaluationSetup> {
  return apiFetch<EvaluationSetup>(`/api/agents/${agentId}/evaluations/setup`);
}

/** Modified by cloudsnacks (FORK_PATCHES.md): drafts of test cases, which can take a minute. Nothing is saved. */
export function suggestTestCases(agentId: number, wish: string, seen: string[]): Promise<SuggestedTestCase[]> {
  return apiFetch<SuggestedTestCase[]>(`/api/agents/${agentId}/evaluations/suggest`, {
    method: "POST",
    body: JSON.stringify({ wish, seen }),
  });
}

/** Evaluators available to pick for a test case (built-in + any custom). */
export function listEvaluators(agentId: number): Promise<EvaluatorInfo[]> {
  return apiFetch<EvaluatorInfo[]>(`/api/agents/${agentId}/evaluations/evaluators`);
}

/** Saved test cases for this agent. */
export function listTestCases(agentId: number): Promise<EvaluationTestCase[]> {
  return apiFetch<EvaluationTestCase[]>(`/api/agents/${agentId}/evaluations/test-cases`);
}

export function createTestCase(
  agentId: number,
  request: EvaluationTestCaseRequest,
): Promise<EvaluationTestCase> {
  return apiFetch<EvaluationTestCase>(`/api/agents/${agentId}/evaluations/test-cases`, {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export function updateTestCase(
  agentId: number,
  testCaseId: number,
  request: EvaluationTestCaseRequest,
): Promise<EvaluationTestCase> {
  return apiFetch<EvaluationTestCase>(`/api/agents/${agentId}/evaluations/test-cases/${testCaseId}`, {
    method: "PUT",
    body: JSON.stringify(request),
  });
}

export function deleteTestCase(agentId: number, testCaseId: number): Promise<void> {
  return apiFetch<void>(`/api/agents/${agentId}/evaluations/test-cases/${testCaseId}`, {
    method: "DELETE",
  });
}

/** Invoke the agent with the test case's prompt, then score that session in the test case's evaluation mode. */
export function runTestCase(agentId: number, testCaseId: number): Promise<RunTestCaseResponse> {
  return apiFetch<RunTestCaseResponse>(`/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/run`, {
    method: "POST",
  });
}

/** Run every test case for this agent. Batch-mode test cases with the same evaluators share one batch job. */
export function runAllTestCases(agentId: number): Promise<RunAllResponse> {
  return apiFetch<RunAllResponse>(`/api/agents/${agentId}/evaluations/test-cases/run-all`, {
    method: "POST",
  });
}

/** Status and per-evaluator scores for a test case's latest run. */
export function getTestCaseLastRun(agentId: number, testCaseId: number): Promise<TestCaseRunDetailResponse> {
  return apiFetch<TestCaseRunDetailResponse>(
    `/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/last-run`,
  );
}

/** Re-score the test case's last run's session without re-invoking the agent. */
export function rescoreTestCase(agentId: number, testCaseId: number): Promise<RunTestCaseResponse> {
  return apiFetch<RunTestCaseResponse>(`/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/rescore`, {
    method: "POST",
  });
}

/** Stop a run that's still in progress. Its own batch job (if any) is stopped in AWS too. */
export function stopTestCaseRun(agentId: number, testCaseId: number, runId: string): Promise<TestCaseRunDetailResponse> {
  return apiFetch<TestCaseRunDetailResponse>(
    `/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/runs/${encodeURIComponent(runId)}/stop`,
    { method: "POST" },
  );
}

/** Modified by cloudsnacks (FORK_PATCHES.md): say what you think of a run's answer; null takes it back. */
export function setPersonVerdict(
  agentId: number,
  testCaseId: number,
  runId: string,
  verdict: PersonVerdict["verdict"] | null,
): Promise<TestCaseRunDetailResponse> {
  return apiFetch<TestCaseRunDetailResponse>(
    `/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/runs/${encodeURIComponent(runId)}/verdict`,
    { method: "PUT", body: JSON.stringify({ verdict }) },
  );
}

/** Every past run of this test case, newest first, including failed ones. */
export function listTestCaseRuns(agentId: number, testCaseId: number): Promise<TestCaseRunSummary[]> {
  return apiFetch<TestCaseRunSummary[]>(
    `/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/runs`,
  );
}

/** Status, scores, and failure reasons for one specific past run. */
export function getTestCaseRun(
  agentId: number,
  testCaseId: number,
  batchEvaluationId: string,
): Promise<TestCaseRunDetailResponse> {
  return apiFetch<TestCaseRunDetailResponse>(
    `/api/agents/${agentId}/evaluations/test-cases/${testCaseId}/runs/${encodeURIComponent(batchEvaluationId)}`,
  );
}
