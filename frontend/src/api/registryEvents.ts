import { apiFetch } from "./client";
import type { RegistryEvent } from "@/lib/registryEvents";

export function listRegistryEvents(recordId?: string): Promise<RegistryEvent[]> {
  const qs = recordId ? `?record_id=${encodeURIComponent(recordId)}` : "";
  return apiFetch<RegistryEvent[]>(`/api/registry/events${qs}`);
}
