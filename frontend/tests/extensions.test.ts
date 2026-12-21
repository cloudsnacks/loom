// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";

import {
  DEFAULT_BRANDING,
  getBranding,
  getHomePage,
  getNavItem,
  getNavItems,
  getSlotComponents,
  getVisibleNavItems,
  isExtensionPageKey,
  notifySignOut,
  registerExtension,
  resetExtensions,
  resolveAvailability,
} from "../src/extensions/registry.ts";

const Page = () => null;
const Icon = () => null;

beforeEach(() => resetExtensions());

test("with no extensions Loom is unchanged", async () => {
  await resolveAvailability();
  assert.equal(getHomePage(() => true), null);
  assert.deepEqual(getNavItems(), []);
  assert.deepEqual(getBranding(), DEFAULT_BRANDING);
  assert.deepEqual(getSlotComponents("anything"), []);
});

test("nav items are keyed by extension and item, and filtered by section", () => {
  registerExtension({
    id: "acme",
    navItems: [
      { id: "flows", section: "build", label: "Flows", icon: Icon, page: Page },
      { id: "audit", section: "operate", label: "Audit", icon: Icon, page: Page, scopes: ["admin:read"] },
    ],
  });
  assert.deepEqual(getNavItems("build").map((i) => i.key), ["ext:acme:flows"]);
  assert.equal(getNavItems().length, 2);
  assert.equal(getNavItem("ext:acme:flows")?.page, Page);
  assert.equal(getNavItem("ext:acme:missing"), null);
  assert.ok(isExtensionPageKey("ext:acme:flows"));
  assert.ok(!isExtensionPageKey("builder"));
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

test("slot components come back in registration order", () => {
  const A = () => null;
  const B = () => null;
  registerExtension({ id: "a", slots: { "wizard.chooser": A } });
  registerExtension({ id: "b", slots: { "wizard.chooser": B, other: A } });
  assert.deepEqual(getSlotComponents("wizard.chooser"), [A, B]);
});

test("the app opens on the first home item the user may see", () => {
  const item = { section: "home" as const, label: "x", icon: Icon, page: Page };
  registerExtension({
    id: "acme",
    navItems: [
      { ...item, id: "plain" },
      { ...item, id: "admins", home: true, scopes: ["admin:read"] },
      { ...item, id: "everyone", home: true },
    ],
  });
  assert.equal(getHomePage((scope) => scope === "admin:read"), "ext:acme:admins");
  assert.equal(getHomePage(() => false), "ext:acme:everyone");
  assert.deepEqual(getVisibleNavItems(() => false, "home").map((i) => i.id), ["plain", "everyone"]);
});

test("an item that is not available, or cannot tell, is left out", async () => {
  const item = { section: "home" as const, label: "x", icon: Icon, page: Page, home: true };
  registerExtension({
    id: "acme",
    navItems: [
      { ...item, id: "no", available: async () => false },
      { ...item, id: "rejects", available: async () => Promise.reject(new Error("down")) },
      { ...item, id: "throws", available: () => { throw new Error("broken"); } },
      { ...item, id: "yes", available: async () => true },
      { ...item, id: "always" },
    ],
  });
  await resolveAvailability();
  assert.deepEqual(getNavItems().map((i) => i.id), ["yes", "always"]);
  assert.equal(getNavItem("ext:acme:no"), null);
  assert.equal(getHomePage(() => true), "ext:acme:yes");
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
