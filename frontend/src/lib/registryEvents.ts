/**
 * The registry's audit trail (GET /api/registry/events), kept when the registry is Loom's database.
 *
 * Kept free of React and the API client so it runs under `npm test`.
 */

export interface RegistryEvent {
  id: number;
  record_id: string;
  record_name: string;
  action: string;
  from_status: string | null;
  to_status: string | null;
  reason: string | null;
  /** Null when Loom made the change itself, such as registering a deployed agent. */
  actor: string | null;
  created_at: string;
}

const ACTION_LABELS: Record<string, string> = {
  create: "Registered",
  update: "Updated",
  submit: "Submitted for approval",
  approve: "Approved",
  reject: "Rejected",
  deprecate: "Deprecated",
  delete: "Deleted",
};

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action;
}

export function actorLabel(event: RegistryEvent): string {
  return event.actor ?? "System";
}

/** The database stores UTC without an offset; say so, or the browser reads it as local time. */
export function eventTime(event: RegistryEvent): string {
  return /(Z|[+-]\d\d:?\d\d)$/.test(event.created_at) ? event.created_at : `${event.created_at}Z`;
}
