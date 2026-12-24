// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import { returnPathFor, sameOriginPath, shouldAutoSignIn } from "../src/lib/oidcAutoSignIn.ts";

const FRESH_TAB = { signedIn: false, attempted: false, signedOut: false, pathname: "/", search: "" };

test("a tab without a session tries the provider once, by itself", () => {
  assert.equal(shouldAutoSignIn(FRESH_TAB), true);
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, pathname: "/agents", search: "?c=abc" }), true);
});

test("a tab tries at most once", () => {
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, attempted: true }), false);
});

test("a tab with a session does not try", () => {
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, signedIn: true }), false);
});

test("the provider's answer is handled, not answered with another attempt", () => {
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, pathname: "/oauth/callback", search: "?error=login_required&state=s" }), false);
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, pathname: "/oauth/callback", search: "?code=c&state=s" }), false);
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, pathname: "/oauth/link-callback", search: "?code=c" }), false);
});

test("after a sign-out the next sign-in is by hand", () => {
  assert.equal(shouldAutoSignIn({ ...FRESH_TAB, signedOut: true }), false);
});

const ORIGIN = "https://kattle.example";
const at = (pathname: string, search = "", hash = "") => ({ origin: ORIGIN, pathname, search, hash });

test("a deep link is where the round trip comes back to", () => {
  assert.equal(returnPathFor(at("/", "?c=abc", "#top")), "/?c=abc#top");
  assert.equal(returnPathFor(at("/agents")), "/agents");
});

test("the provider's callback paths are never the place to come back to", () => {
  assert.equal(returnPathFor(at("/oauth/callback", "?code=c")), null);
  assert.equal(returnPathFor(at("/oauth/link-callback")), null);
});

test("a location that would leave the site is not recorded", () => {
  assert.equal(returnPathFor(at("//evil.example/x")), null);
  assert.equal(returnPathFor(at("/\\evil.example")), null);
  assert.equal(returnPathFor(at("/%2F%2Fevil.example")), "/%2F%2Fevil.example");
});

test("a stored return path is read back only as a path on this site", () => {
  assert.equal(sameOriginPath("/?c=abc#top", ORIGIN), "/?c=abc#top");
  assert.equal(sameOriginPath("/%2F%2Fevil.example", ORIGIN), "/%2F%2Fevil.example");
  assert.equal(sameOriginPath("//evil.example/x", ORIGIN), null);
  assert.equal(sameOriginPath("/\\evil.example", ORIGIN), null);
  assert.equal(sameOriginPath("https://evil.example", ORIGIN), null);
  assert.equal(sameOriginPath("/.//evil.example/x", ORIGIN), null);
  assert.equal(sameOriginPath("/a/..//evil.example/x", ORIGIN), null);
  assert.equal(sameOriginPath("/%2e//evil.example", ORIGIN), null);
  assert.equal(sameOriginPath("javascript:alert(1)", ORIGIN), null);
  assert.equal(sameOriginPath(null, ORIGIN), null);
  assert.equal(sameOriginPath("", ORIGIN), null);
});
