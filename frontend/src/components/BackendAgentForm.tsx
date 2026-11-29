import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ResourceTagFields } from "@/components/ResourceTagFields";
import { agentKinds, buildBackendAgentRequest, optionFieldsFor, type BackendAgentRequest, type BackendInfo } from "@/lib/backends";

interface BackendAgentFormProps {
  backend: BackendInfo;
  onSubmit: (request: BackendAgentRequest) => Promise<void>;
  onCancel: () => void;
  groupRestriction?: string;
  ownerRestriction?: string;
}

/** Create an agent on a backend other than AgentCore, which has its own guided wizard. */
export function BackendAgentForm({ backend, onSubmit, onCancel, groupRestriction, ownerRestriction }: BackendAgentFormProps) {
  const kinds = agentKinds(backend);
  const [managed, setManaged] = useState(kinds[0] ?? true);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const models = backend.models ?? [];
  const [chosenModel, setModelId] = useState("");
  // A managed agent needs a model, so the first one offered is preselected.
  const modelId = chosenModel || (managed ? models[0] ?? "" : "");
  const [instructions, setInstructions] = useState("");
  const [optionsJson, setOptionsJson] = useState("");
  const [fieldValues, setFieldValues] = useState<Record<string, string>>({});
  const fields = optionFieldsFor(backend, managed);
  const [tags, setTags] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const submit = async () => {
    const built = buildBackendAgentRequest({
      backend: backend.kind, managed, name, description, modelId, instructions, tags, optionsJson, fields, fieldValues,
    });
    if (!built.ok) {
      setError(built.error);
      return;
    }
    setError("");
    setSubmitting(true);
    try {
      await onSubmit(built.request);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The agent could not be created.");
    } finally {
      setSubmitting(false);
    }
  };

  if (kinds.length === 0) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">{backend.display_name} cannot create agents.</p>
        <Button size="sm" variant="ghost" onClick={onCancel}>Back</Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-sm font-medium">New agent on {backend.display_name}</h3>
        <p className="text-xs text-muted-foreground mt-1">It is created as soon as you press Create.</p>
      </div>

      {kinds.length > 1 && (
        <div className="space-y-1.5">
          <Label className="text-xs">Kind</Label>
          <div className="flex gap-2">
            {kinds.map((kind) => (
              <Button key={String(kind)} size="sm" variant={managed === kind ? "default" : "outline"} onClick={() => setManaged(kind)}>
                {kind ? "Managed (no code)" : "Own code"}
              </Button>
            ))}
          </div>
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="backend-agent-name" className="text-xs">Name</Label>
          <Input id="backend-agent-name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="backend-agent-model" className="text-xs">Model{managed ? "" : " (optional)"}</Label>
          {models.length > 0 ? (
            <Select value={modelId} onValueChange={setModelId}>
              <SelectTrigger id="backend-agent-model" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                {models.map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}
              </SelectContent>
            </Select>
          ) : (
            <Input id="backend-agent-model" value={modelId} onChange={(e) => setModelId(e.target.value)} />
          )}
        </div>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="backend-agent-description" className="text-xs">Description</Label>
        <Input id="backend-agent-description" value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="backend-agent-instructions" className="text-xs">What should the agent do?</Label>
        <Textarea id="backend-agent-instructions" rows={5} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
      </div>

      {fields.map((field) => {
        const id = `backend-option-${field.name}`;
        const set = (value: string) => setFieldValues((current) => ({ ...current, [field.name]: value }));
        return (
          <div key={field.name} className="space-y-1.5">
            <Label htmlFor={id} className="text-xs">{field.label}{field.required ? "" : " (optional)"}</Label>
            {field.kind === "list" ? (
              <Textarea id={id} className="font-mono text-xs" rows={2} value={fieldValues[field.name] ?? ""} onChange={(e) => set(e.target.value)} />
            ) : (
              <Input id={id} value={fieldValues[field.name] ?? ""} onChange={(e) => set(e.target.value)} />
            )}
            {field.help && <p className="text-[11px] text-muted-foreground">{field.help}</p>}
          </div>
        );
      })}

      <details>
        <summary className="cursor-pointer text-xs text-muted-foreground">Advanced: options for {backend.display_name}</summary>
        <Textarea
          className="mt-2 font-mono text-xs"
          rows={5}
          placeholder="{}"
          aria-label={`Options for ${backend.display_name}, as JSON`}
          value={optionsJson}
          onChange={(e) => setOptionsJson(e.target.value)}
        />
      </details>

      <ResourceTagFields onChange={setTags} groupRestriction={groupRestriction} ownerRestriction={ownerRestriction} />

      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}

      <div className="flex items-center gap-2">
        <Button size="sm" className="min-w-[120px]" onClick={submit} disabled={submitting}>
          {submitting ? "Creating..." : "Create"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}
