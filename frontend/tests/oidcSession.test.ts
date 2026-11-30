// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import { endSessionUrl, tokensAfterRefresh } from "../src/lib/oidcSession.ts";

const CURRENT = { idToken: "id-1", accessToken: "access-1", refreshToken: "refresh-1" };

test("a refresh replaces what the provider returned and keeps the rest", () => {
  assert.deepEqual(tokensAfterRefresh(CURRENT, { access_token: "access-2" }), {
    idToken: "id-1", accessToken: "access-2", refreshToken: "refresh-1",
  });
  assert.deepEqual(
    tokensAfterRefresh(CURRENT, { access_token: "access-2", id_token: "id-2", refresh_token: "refresh-2" }),
    { idToken: "id-2", accessToken: "access-2", refreshToken: "refresh-2" },
  );
});

test("the sign-out URL names the client and where to come back to", () => {
  const url = new URL(endSessionUrl("https://id.example/logout?x=1", "kattle", "https://kattle.example", "id-1"));
  assert.equal(url.origin + url.pathname, "https://id.example/logout");
  assert.equal(url.searchParams.get("x"), "1");
  assert.equal(url.searchParams.get("client_id"), "kattle");
  assert.equal(url.searchParams.get("post_logout_redirect_uri"), "https://kattle.example");
  assert.equal(url.searchParams.get("id_token_hint"), "id-1");
});

test("the token is left out of the sign-out URL when withheld", () => {
  const url = new URL(endSessionUrl("https://id.example/logout", "kattle", "https://kattle.example", null));
  assert.equal(url.searchParams.has("id_token_hint"), false);
});
