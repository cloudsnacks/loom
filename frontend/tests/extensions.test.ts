// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";

import { DEFAULT_BRANDING, getBranding, notifySignOut, registerExtension, resetExtensions } from "../src/extensions/registry.ts";

beforeEach(() => resetExtensions());

test("with no extensions Loom is unchanged", () => {
  assert.deepEqual(getBranding(), DEFAULT_BRANDING);
});

test("a duplicate extension id is refused", () => {
  registerExtension({ id: "acme" });
  assert.throws(() => registerExtension({ id: "acme" }), /already registered/);
});

test("branding overrides apply in registration order and keep the rest", () => {
  registerExtension({ id: "a", branding: { name: "Acme", logoLight: "/a-light.png" } });
  registerExtension({ id: "b", branding: { name: "Better" } });
  assert.deepEqual(getBranding(), {
    name: "Better",
    logoLight: "/a-light.png",
    logoDark: DEFAULT_BRANDING.logoDark,
  });
});

test("signing out calls every extension at once, whatever the others do", async (t) => {
  const errors = t.mock.method(console, "error", () => {});
  const called: string[] = [];
  registerExtension({ id: "none" });
  registerExtension({ id: "throws", onSignOut: () => { called.push("throws"); throw new Error("broken"); } });
  registerExtension({ id: "rejects", onSignOut: async () => { called.push("rejects"); throw new Error("down"); } });
  registerExtension({ id: "hangs", onSignOut: () => { called.push("hangs"); return new Promise(() => {}); } });
  registerExtension({ id: "works", onSignOut: () => { called.push("works"); } });
  notifySignOut();
  assert.deepEqual(called, ["throws", "rejects", "hangs", "works"]);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(errors.mock.callCount(), 2);
});
