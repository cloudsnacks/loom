// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import { cognitoSignOutUrl, endSessionUrl, isCognitoIssuer, isRefused, onceAtATime, RefreshFailed, tokensAfterRefresh } from "../src/lib/oidcSession.ts";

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

test("everybody who asks while a refresh runs gets that one, and the next asks anew", async () => {
  const answers: ((value: string) => void)[] = [];
  const renew = onceAtATime(() => new Promise<string>((resolve) => answers.push(resolve)));
  const waiting = [renew(), renew(), renew()];
  assert.equal(answers.length, 1);
  answers[0]!("access-2");
  assert.deepEqual(await Promise.all(waiting), ["access-2", "access-2", "access-2"]);
  const next = renew();
  assert.equal(answers.length, 2);
  answers[1]!("access-3");
  assert.equal(await next, "access-3");
});

test("a refresh that failed is told to all who waited, and can be tried again", async () => {
  let runs = 0;
  const renew = onceAtATime(async () => {
    if (++runs === 1) throw new TypeError("no network");
    return "access-2";
  });
  const waiting = await Promise.allSettled([renew(), renew()]);
  assert.deepEqual(waiting.map((w) => w.status), ["rejected", "rejected"]);
  assert.equal(await renew(), "access-2");
  assert.equal(runs, 2);
});

test("only the provider's refusal ends a session", () => {
  for (const status of [400, 401]) assert.equal(isRefused(new RefreshFailed(status)), true);
  for (const status of [403, 404, 408, 429, 500, 502, 503]) assert.equal(isRefused(new RefreshFailed(status)), false);
  assert.equal(isRefused(new TypeError("NetworkError")), false);
  assert.equal(isRefused(new SyntaxError("not JSON")), false);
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

test("Cognito's sign-out URL is on the pool's domain and has Cognito's own parameters", () => {
  const url = new URL(cognitoSignOutUrl("https://pool.auth.eu-west-1.amazoncognito.com/oauth2/authorize", "kattle", "https://kattle.example"));
  assert.equal(url.origin + url.pathname, "https://pool.auth.eu-west-1.amazoncognito.com/logout");
  assert.deepEqual(Object.fromEntries(url.searchParams), { client_id: "kattle", logout_uri: "https://kattle.example" });
});

test("only a user pool is Cognito", () => {
  assert.equal(isCognitoIssuer("https://cognito-idp.eu-west-1.amazonaws.com/eu-west-1_Pool"), true);
  for (const issuer of [undefined, "", "https://id.example", "https://cognito-idp.eu-west-1.amazonaws.com.example/p"]) {
    assert.equal(isCognitoIssuer(issuer), false);
  }
});
