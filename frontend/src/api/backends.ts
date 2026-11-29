import { apiFetch } from "./client";
import type { AgentResponse } from "./types";
import type { AgentBackendInfo, BackendAgentRequest, BackendInfo } from "@/lib/backends";

export function listBackends(): Promise<BackendInfo[]> {
  return apiFetch<BackendInfo[]>("/api/backends");
}

export function getAgentBackend(agentId: number): Promise<AgentBackendInfo> {
  return apiFetch<AgentBackendInfo>(`/api/agents/${agentId}/backend`);
}

export function createBackendAgent(request: BackendAgentRequest): Promise<AgentResponse> {
  return apiFetch<AgentResponse>("/api/agents", { method: "POST", body: JSON.stringify(request) });
}
