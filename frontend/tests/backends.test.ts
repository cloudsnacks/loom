// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  agentKinds,
  buildBackendAgentRequest,
  optionFieldsFor,
  alternativesTo,
  leadingFormBackend,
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

test("the other backends are offered beside the one shown", () => {
  assert.deepEqual(alternativesTo([agentcore], "agentcore"), []);
  assert.deepEqual(alternativesTo([agentcore, kagent], "agentcore"), [kagent]);
  assert.deepEqual(alternativesTo([agentcore, kagent], "kagent"), [agentcore]);
});

test("a default backend other than AgentCore leads with its form", () => {
  assert.equal(leadingFormBackend([]), null);
  assert.equal(leadingFormBackend([agentcore, kagent]), null);
  const lead = { ...kagent, default: true };
  assert.equal(leadingFormBackend([{ ...agentcore, default: false }, lead]), lead);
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

test("what is chosen, ticked and switched on becomes backend options", () => {
  const choices = [{ value: "a", label: "A", help: "" }, { value: "b", label: "B", help: "" }];
  const field = { label: "Field", help: "", required: false, managed: null };
  const fields = [
    { ...field, name: "one", kind: "choice" as const, choices },
    { ...field, name: "preset", kind: "choice" as const, choices, default: "a" },
    { ...field, name: "some", kind: "choices" as const, choices },
    { ...field, name: "on", kind: "switch" as const, required: true },
  ];
  const options = (fieldValues: Record<string, string | string[] | boolean>) => {
    const built = buildBackendAgentRequest({ ...form, fields, fieldValues });
    assert.ok(built.ok);
    return built.request.backend_options;
  };
  assert.deepEqual(options({}), { preset: "a" });
  assert.deepEqual(options({ one: "", some: [], on: false }), { preset: "a" });
  // In the order of the choices, whichever was ticked first.
  assert.deepEqual(options({ one: "b", preset: "b", some: ["b", "a"], on: true }), { one: "b", preset: "b", some: ["a", "b"], on: true });

  for (const kind of ["choice", "choices"] as const) {
    const needed = buildBackendAgentRequest({ ...form, fields: [{ ...field, name: "x", kind, choices, required: true }] });
    assert.ok(!needed.ok && needed.error === "Field is needed.");
  }
});

test("the backend's option fields become backend options", () => {
  const fields = [
    { name: "image", label: "Image", kind: "text" as const, help: "", required: true, managed: false },
    { name: "command", label: "Command", kind: "list" as const, help: "", required: true, managed: false },
    { name: "args", label: "Arguments", kind: "list" as const, help: "", required: false, managed: false },
  ];
  const own = { ...form, managed: false, modelId: "", fields };
  const built = buildBackendAgentRequest({ ...own, fieldValues: { image: " r/a@sha256:x ", command: "/agent\n--serve\n" } });
  assert.ok(built.ok);
  assert.deepEqual(built.request.backend_options, { image: "r/a@sha256:x", command: ["/agent", "--serve"] });

  const missing = buildBackendAgentRequest({ ...own, fieldValues: { image: "r/a@sha256:x" } });
  assert.ok(!missing.ok && /Command is needed/.test(missing.error));

  // What is written as JSON wins, and satisfies a required field.
  const json = buildBackendAgentRequest({ ...own, fieldValues: { image: "ignored" }, optionsJson: '{"image": "r/b@sha256:y", "command": ["/b"]}' });
  assert.ok(json.ok);
  assert.deepEqual(json.request.backend_options, { image: "r/b@sha256:y", command: ["/b"] });

  const backend = { kind: "kagent", display_name: "kagent", default: false, capabilities: [], option_fields: fields };
  assert.deepEqual(optionFieldsFor(backend, true), []);
  assert.equal(optionFieldsFor(backend, false).length, 3);
});
