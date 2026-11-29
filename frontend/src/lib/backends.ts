/**
 * Backends an agent can run on (GET /api/backends), and what each can do.
 *
 * Kept free of React and the API client so it runs under `npm test`.
 */

export interface BackendInfo {
  kind: string;
  display_name: string;
  default: boolean;
  capabilities: string[];
}

export interface AgentBackendInfo {
  agent_id: number;
  kind: string;
  display_name: string;
  capabilities: string[];
}

export interface BackendAgentForm {
  backend: string;
  /** A managed agent runs from a model, a prompt and tools; otherwise it brings its own code. */
  managed: boolean;
  name: string;
  description: string;
  modelId: string;
  instructions: string;
  tags: Record<string, string>;
  /** JSON object of options for the backend; empty for none. */
  optionsJson: string;
}

export interface BackendAgentRequest {
  source: "harness" | "deploy";
  backend: string;
  name: string;
  description: string;
  model_id?: string;
  agent_description: string;
  tags: Record<string, string>;
  backend_options?: Record<string, unknown>;
}

/** The backends other than the default one. The wizard offers a choice only when there are any. */
export function otherBackends(backends: BackendInfo[]): BackendInfo[] {
  return backends.filter((b) => !b.default);
}

export function supports(backend: { capabilities: string[] } | null | undefined, capability: string): boolean {
  // Until the backend is known nothing is greyed out: AgentCore, the default, supports everything.
  return !backend || backend.capabilities.includes(capability);
}

/** Why a capability is unavailable for an agent, or null when it is available. */
export function unavailableReason(
  backend: AgentBackendInfo | null | undefined,
  capability: string,
): string | null {
  return supports(backend, capability) ? null : `Not available on ${backend!.display_name}`;
}

/** The kinds of agent a backend can create, as `managed` values, managed first. */
export function agentKinds(backend: BackendInfo): boolean[] {
  return [
    ...(backend.capabilities.includes("managed_no_code") ? [true] : []),
    ...(backend.capabilities.includes("custom_code") ? [false] : []),
  ];
}

export type BuildResult =
  | { ok: true; request: BackendAgentRequest }
  | { ok: false; error: string };

/** Validate the form and build the create request. */
export function buildBackendAgentRequest(form: BackendAgentForm): BuildResult {
  const name = form.name.trim();
  if (!name) return { ok: false, error: "Give the agent a name." };
  if (!form.tags["loom:group"]) return { ok: false, error: "Choose a tag profile, so the agent belongs to a group." };
  if (form.managed && !form.modelId.trim()) return { ok: false, error: "A managed agent needs a model." };

  let options: Record<string, unknown> | undefined;
  if (form.optionsJson.trim()) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(form.optionsJson);
    } catch {
      return { ok: false, error: "Backend options are not valid JSON." };
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { ok: false, error: "Backend options must be a JSON object." };
    }
    options = parsed as Record<string, unknown>;
  }

  return {
    ok: true,
    request: {
      source: form.managed ? "harness" : "deploy",
      backend: form.backend,
      name,
      description: form.description.trim(),
      ...(form.modelId.trim() ? { model_id: form.modelId.trim() } : {}),
      agent_description: form.instructions.trim(),
      tags: form.tags,
      ...(options ? { backend_options: options } : {}),
    },
  };
}
