// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  agentKinds,
  buildBackendAgentRequest,
  otherBackends,
  supports,
  unavailableReason,
  type BackendAgentForm,
  type BackendInfo,
} from "../src/lib/backends.ts";

const agentcore: BackendInfo = {
  kind: "agentcore", display_name: "Amazon Bedrock AgentCore", default: true,
  capabilities: ["invoke", "managed_no_code", "custom_code", "evaluations"],
};
const kagent: BackendInfo = {
  kind: "kagent", display_name: "kagent", default: false,
  capabilities: ["invoke", "streaming", "managed_no_code", "custom_code"],
};
const form: BackendAgentForm = {
  backend: "kagent", managed: true, name: " support_bot ", description: " Answers ",
  modelId: "claude", instructions: "Answer support questions.", tags: { "loom:group": "demo" }, optionsJson: "",
};

test("only non-default backends are offered as a choice", () => {
  assert.deepEqual(otherBackends([agentcore]), []);
  assert.deepEqual(otherBackends([agentcore, kagent]), [kagent]);
});

test("a capability the backend lacks has a reason; an unknown backend greys nothing out", () => {
  const info = { agent_id: 1, kind: "kagent", display_name: "kagent", capabilities: kagent.capabilities };
  assert.equal(unavailableReason(info, "evaluations"), "Not available on kagent");
  assert.equal(unavailableReason(info, "invoke"), null);
  assert.equal(unavailableReason(null, "evaluations"), null);
  assert.ok(supports(undefined, "anything"));
});

test("agent kinds follow the backend's capabilities", () => {
  assert.deepEqual(agentKinds(kagent), [true, false]);
  assert.deepEqual(agentKinds({ ...kagent, capabilities: ["custom_code"] }), [false]);
  assert.deepEqual(agentKinds({ ...kagent, capabilities: ["invoke"] }), []);
});

test("a managed agent becomes a harness-source request on the chosen backend", () => {
  assert.deepEqual(buildBackendAgentRequest(form), {
    ok: true,
    request: {
      source: "harness", backend: "kagent", name: "support_bot", description: "Answers",
      model_id: "claude", agent_description: "Answer support questions.", tags: { "loom:group": "demo" },
    },
  });
});

test("an agent with its own code needs no model and passes options through", () => {
  const built = buildBackendAgentRequest({
    ...form, managed: false, modelId: "", optionsJson: '{"image": "r/a@sha256:x", "command": ["/agent"]}',
  });
  assert.ok(built.ok);
  assert.equal(built.request.source, "deploy");
  assert.ok(!("model_id" in built.request));
  assert.deepEqual(built.request.backend_options, { image: "r/a@sha256:x", command: ["/agent"] });
});

test("what the API would refuse is caught first", () => {
  const error = (overrides: Partial<BackendAgentForm>) => {
    const built = buildBackendAgentRequest({ ...form, ...overrides });
    return built.ok ? null : built.error;
  };
  assert.match(error({ name: "  " })!, /name/);
  assert.match(error({ tags: {} })!, /group/);
  assert.match(error({ modelId: "" })!, /model/);
  assert.match(error({ optionsJson: "{not json" })!, /valid JSON/);
  assert.match(error({ optionsJson: "[1]" })!, /JSON object/);
  assert.equal(error({}), null);
});
