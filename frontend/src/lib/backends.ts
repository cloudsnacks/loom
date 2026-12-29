/**
 * Backends an agent can run on (GET /api/backends), and what each can do.
 *
 * Kept free of React and the API client so it runs under `npm test`.
 */

/** An option the backend asks the create form to show as a field. */
export interface OptionChoice {
  value: string;
  label: string;
  /** One line that says what it means. */
  help: string;
}

export interface OptionField {
  name: string;
  label: string;
  /** "list" is one entry per line; "choice" is one of the choices, "choices" several, "switch" on or off. */
  kind: "text" | "list" | "choice" | "choices" | "switch";
  help: string;
  required: boolean;
  /** Only for managed agents (true) or agents with their own code (false); null for both. */
  managed: boolean | null;
  choices?: OptionChoice[];
  /** What a "choice" starts with. */
  default?: string;
}

/** What was entered: text, the values of "choices", or whether a "switch" is on. */
export type FieldValue = string | string[] | boolean;

export interface BackendInfo {
  kind: string;
  display_name: string;
  default: boolean;
  capabilities: string[];
  option_fields?: OptionField[];
  /** The models an agent on it can use; empty when the backend lists none. */
  models?: string[];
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
  /** The backend's option fields and what was typed into them, by field name. */
  fields?: OptionField[];
  fieldValues?: Record<string, FieldValue>;
}

/** The option fields that apply to the kind of agent being created. */
export function optionFieldsFor(backend: BackendInfo, managed: boolean): OptionField[] {
  return (backend.option_fields ?? []).filter((f) => f.managed === null || f.managed === managed);
}

/** What goes into the request for a field, or undefined when nothing was entered. */
export function optionValue(field: OptionField, entered: FieldValue | undefined): unknown {
  switch (field.kind) {
    case "switch":
      return entered === true ? true : undefined;
    case "choices": {
      const ticked = (field.choices ?? []).map((c) => c.value).filter((v) => Array.isArray(entered) && entered.includes(v));
      return ticked.length > 0 ? ticked : undefined;
    }
    case "choice":
      return (typeof entered === "string" ? entered : field.default) || undefined;
    case "list": {
      const lines = String(entered ?? "").split("\n").map((line) => line.trim()).filter(Boolean);
      return lines.length > 0 ? lines : undefined;
    }
    default:
      return String(entered ?? "").trim() || undefined;
  }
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

/** The backend whose agents are created with the guided wizard; every other one uses BackendAgentForm. */
export const GUIDED_BACKEND = "agentcore";

/** The backend "Add Agent" opens a form for, or null when it opens the guided wizard. */
export function leadingFormBackend(backends: BackendInfo[]): BackendInfo | null {
  const lead = backends.find((b) => b.default);
  return lead && lead.kind !== GUIDED_BACKEND ? lead : null;
}

/** The backends offered beside the one being shown. */
export function alternativesTo(backends: BackendInfo[], kind: string): BackendInfo[] {
  return backends.filter((b) => b.kind !== kind);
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

  // Fields first, so what is written as JSON under Advanced wins.
  const fromFields: Record<string, unknown> = {};
  for (const field of form.fields ?? []) {
    const value = optionValue(field, form.fieldValues?.[field.name]);
    if (value === undefined) {
      if (field.required && field.kind !== "switch" && !(options && field.name in options)) {
        return { ok: false, error: `${field.label} is needed.` };
      }
      continue;
    }
    fromFields[field.name] = value;
  }
  if (Object.keys(fromFields).length > 0) options = { ...fromFields, ...options };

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
