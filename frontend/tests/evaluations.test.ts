import assert from "node:assert/strict";
import { test } from "node:test";
import { classifyResult, decidingScore, disagrees, withNewDrafts } from "../src/lib/evaluations.ts";

const run = (...values: (number | null)[]) => ({ status: "COMPLETED", scores: values.map((value) => ({ value })) });

test("on another backend a wrong answer fails, however good the other scores are", () => {
  const wrong = run(0, 1, 1, 1);
  assert.equal(classifyResult(true, wrong, 0.7, true), "fail");
  assert.equal(decidingScore(wrong.scores, true), 0);
  assert.equal(classifyResult(true, run(0.7, 1), 0.7, true), "pass");
});

test("AgentCore's runs go by the average", () => {
  assert.equal(classifyResult(true, run(0, 1, 1, 1), 0.7), "pass");
  assert.equal(decidingScore(run(0, 1, 1, 1).scores, false), 0.75);
});

test("a run that nobody scored is neither passed nor failed", () => {
  for (const every of [true, false]) {
    assert.equal(classifyResult(true, run(), 0.7, every), "error");
    assert.equal(classifyResult(true, run(null), 0.7, every), "error");
  }
  assert.equal(classifyResult(true, run(null, 0.9), 0.7, true), "pass");
});

test("a person disagrees only with a judge who said something", () => {
  assert.equal(disagrees("pass", "bad"), true);
  assert.equal(disagrees("fail", "good"), true);
  assert.equal(disagrees("pass", "good"), false);
  assert.equal(disagrees("error", "good"), false);
  assert.equal(disagrees("fail", undefined), false);
});

test("new drafts replace only those that a person didn't tick", () => {
  const drafts = [{ keep: true, answer: "corrected" }, { keep: false, answer: "" }];
  assert.deepEqual(withNewDrafts(drafts, [{ keep: false, answer: "new" }]), [{ keep: true, answer: "corrected" }, { keep: false, answer: "new" }]);
});
