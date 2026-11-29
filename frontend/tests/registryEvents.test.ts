// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import { actionLabel, actorLabel, eventTime, type RegistryEvent } from "../src/lib/registryEvents.ts";

const event: RegistryEvent = {
  id: 1, record_id: "r", record_name: "search-tools", action: "approve",
  from_status: "PENDING_APPROVAL", to_status: "APPROVED", reason: "Reviewed", actor: "reviewer",
  created_at: "2026-11-29T10:42:50",
};

test("an action reads as what happened, and an unknown one as itself", () => {
  assert.equal(actionLabel("submit"), "Submitted for approval");
  assert.equal(actionLabel("create"), "Registered");
  assert.equal(actionLabel("archive"), "archive");
});

test("a change nobody made is the system's", () => {
  assert.equal(actorLabel(event), "reviewer");
  assert.equal(actorLabel({ ...event, actor: null }), "System");
});

test("a time without an offset is UTC", () => {
  assert.equal(eventTime(event), "2026-11-29T10:42:50Z");
  assert.equal(eventTime({ ...event, created_at: "2026-11-29T10:42:50Z" }), "2026-11-29T10:42:50Z");
  assert.equal(eventTime({ ...event, created_at: "2026-11-29T11:42:50+01:00" }), "2026-11-29T11:42:50+01:00");
});
