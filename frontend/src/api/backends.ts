import { apiFetch } from "./client";
import type { AgentResponse } from "./types";
import type { AgentBackendInfo, BackendAgentRequest, BackendInfo } from "@/lib/backends";

/** Whether an agent here reports its usage: without one, limits and usage pages say nothing. */
export function usageInUse(): Promise<boolean> {
  return apiFetch<{ in_use: boolean }>("/api/backends/usage").then((r) => r.in_use);
}

export function listBackends(): Promise<BackendInfo[]> {
  return apiFetch<BackendInfo[]>("/api/backends");
}

export function getAgentBackend(agentId: number): Promise<AgentBackendInfo> {
  return apiFetch<AgentBackendInfo>(`/api/agents/${agentId}/backend`);
}

export function createBackendAgent(request: BackendAgentRequest): Promise<AgentResponse> {
  return apiFetch<AgentResponse>("/api/agents", { method: "POST", body: JSON.stringify(request) });
}
