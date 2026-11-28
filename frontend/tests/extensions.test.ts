// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";

import {
  DEFAULT_BRANDING,
  getBranding,
  getNavItems,
  getPage,
  getSlotComponents,
  isExtensionPageKey,
  registerExtension,
  resetExtensions,
} from "../src/extensions/registry.ts";

const Page = () => null;
const Icon = () => null;

beforeEach(() => resetExtensions());

test("with no extensions Loom is unchanged", () => {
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
  assert.equal(getPage("ext:acme:flows"), Page);
  assert.equal(getPage("ext:acme:missing"), null);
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
