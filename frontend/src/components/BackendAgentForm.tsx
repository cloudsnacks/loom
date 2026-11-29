import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ResourceTagFields } from "@/components/ResourceTagFields";
import { agentKinds, buildBackendAgentRequest, type BackendAgentRequest, type BackendInfo } from "@/lib/backends";

interface BackendAgentFormProps {
  backend: BackendInfo;
  onSubmit: (request: BackendAgentRequest) => Promise<void>;
  onCancel: () => void;
  groupRestriction?: string;
  ownerRestriction?: string;
}

/** Create an agent on a backend other than the default, which has its own guided wizard. */
export function BackendAgentForm({ backend, onSubmit, onCancel, groupRestriction, ownerRestriction }: BackendAgentFormProps) {
  const kinds = agentKinds(backend);
  const [managed, setManaged] = useState(kinds[0] ?? true);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [modelId, setModelId] = useState("");
  const [instructions, setInstructions] = useState("");
  const [optionsJson, setOptionsJson] = useState("");
  const [tags, setTags] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const submit = async () => {
    const built = buildBackendAgentRequest({
      backend: backend.kind, managed, name, description, modelId, instructions, tags, optionsJson,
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
          <Input id="backend-agent-model" value={modelId} onChange={(e) => setModelId(e.target.value)} />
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
