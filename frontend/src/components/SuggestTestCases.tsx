import { useEffect, useRef, useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/client";
import { createTestCase, suggestTestCases } from "@/api/evaluations";
import type { SuggestedTestCase } from "@/api/types";
import { ExpectedTools } from "@/components/ExpectedTools";
import { withNewDrafts } from "@/lib/evaluations";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

interface Draft extends SuggestedTestCase {
  key: number;
  keep: boolean;
  /** Why it could not be saved. */
  refused?: string;
}

/** Drafts of test cases that a model wrote, for a person to check, change and keep. Nothing is saved or run before that. */
export function SuggestTestCases({ agentId, tools, beforeRun, writing, onWriting, onKept, onClose }: {
  agentId: number;
  tools: string[];
  /** What a run of the agent can do, to know while choosing the questions. */
  beforeRun: string | null;
  /** Whether a model is writing. The page keeps it, since closing this doesn't stop the model, and one at a time is enough. */
  writing: boolean;
  onWriting: (writing: boolean) => void;
  onKept: () => Promise<void>;
  onClose: () => void;
}) {
  const [wish, setWish] = useState("");
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [saving, setSaving] = useState(false);
  const busy = writing || saving;
  const [error, setError] = useState<string | null>(null);
  const seen = useRef<string[]>([]);
  const nextKey = useRef(0);
  const open = useRef(true);
  useEffect(() => { open.current = true; return () => { open.current = false; }; }, []);

  const suggest = async () => {
    onWriting(true);
    setError(null);
    try {
      const questions = new Set([...seen.current, ...(drafts ?? []).map((d) => d.prompt)]);
      const written = await suggestTestCases(agentId, wish, [...questions].slice(-50));
      if (!open.current) return;
      seen.current.push(...written.map((d) => d.prompt));
      if (written.length === 0) {
        setError("The model had no suggestion. Say what you want to test, or try again.");
        return;
      }
      const added = written.map((d) => ({ ...d, key: nextKey.current++, keep: d.expected_response.trim() !== "" }));
      setDrafts((all) => withNewDrafts(all ?? [], added));
    } catch (e) {
      if (open.current) setError(
        // Without a sentence of the backend's, such as a gateway that gave up, there is only a status or a lost connection.
        e instanceof ApiError && e.detail !== `HTTP ${e.status}` ? e.detail : "The suggestions didn't come. Please try again in a moment.",
      );
    } finally {
      onWriting(false);
    }
  };

  // Who changes a draft wants it, so it is ticked, which also keeps it when others come.
  const change = (key: number, part: Partial<Draft>) =>
    setDrafts((all) => all && all.map((d) => (d.key === key ? { ...d, keep: true, ...part } : d)));

  const chosen = (drafts ?? []).filter((d) => d.keep);
  const unfinished = chosen.some((d) => !d.name.trim() || !d.prompt.trim());

  const keep = async () => {
    setSaving(true);
    const refused = new Map<number, string>();
    for (const d of chosen) {
      try {
        await createTestCase(agentId, {
          name: d.name.trim(),
          prompt: d.prompt,
          expected_response: d.expected_response.trim() || null,
          expected_tools: d.expected_tools,
          evaluator_ids: d.evaluator_ids,
          pass_threshold: 0.7,
          evaluation_mode: "on_demand",
        });
      } catch (e) {
        refused.set(d.key, e instanceof Error ? e.message : "It could not be saved.");
      }
    }
    const saved = chosen.length - refused.size;
    if (saved > 0) {
      toast.success(`Kept ${saved} test case${saved === 1 ? "" : "s"}. Run them when you like.`);
      await onKept();
    }
    if (!open.current) return;
    setSaving(false);
    if (refused.size === 0) onClose();
    else setDrafts(chosen.filter((d) => refused.has(d.key)).map((d) => ({ ...d, refused: refused.get(d.key) })));
  };

  return (
    <div className="flex flex-col gap-3 rounded-md border bg-muted/30 p-3">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (!busy) void suggest(); }}>
        <label className="flex min-w-0 flex-1 basis-60 flex-col gap-1 text-xs text-muted-foreground">
          What should it be good at? (optional)
          <Input autoFocus maxLength={2000} value={wish} onChange={(e) => setWish(e.target.value)} disabled={busy} className="text-sm" />
        </label>
        <Button type="submit" size="sm" variant={drafts ? "outline" : "default"} disabled={busy} className="gap-1.5">
          {writing ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
          {drafts ? "Suggest others" : "Suggest"}
        </Button>
        {!drafts && <Button type="button" size="sm" variant="ghost" onClick={onClose}>Cancel</Button>}
      </form>
      {writing && <p role="status" className="text-xs text-muted-foreground">A model is writing. This can take up to two minutes.</p>}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      {drafts && (
        <>
          <p className="text-xs font-medium">A model wrote these. Check the right answers before you keep them: it can be wrong. "Suggest others" replaces only those without a tick.</p>
          {beforeRun && <p className="text-xs text-muted-foreground">{beforeRun}</p>}
          <ul className="flex flex-col gap-2">
            {drafts.map((d) => (
              <li key={d.key} className="flex gap-3 rounded-md border bg-card p-3">
                <input
                  type="checkbox"
                  className="mt-2.5 h-4 w-4 shrink-0 accent-primary"
                  aria-label={`Keep ${d.name}`}
                  checked={d.keep}
                  disabled={busy}
                  onChange={(e) => change(d.key, { keep: e.target.checked })}
                />
                <fieldset disabled={busy} className="flex min-w-0 flex-1 flex-col gap-2">
                  <Input aria-label="Name" maxLength={200} value={d.name} onChange={(e) => change(d.key, { name: e.target.value })} className="text-sm font-medium" />
                  <label className="flex flex-col gap-1 text-xs text-muted-foreground">
                    Question
                    <Textarea rows={2} value={d.prompt} onChange={(e) => change(d.key, { prompt: e.target.value })} className="text-sm text-foreground" />
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-muted-foreground">
                    Right answer
                    <Textarea rows={2} value={d.expected_response} onChange={(e) => change(d.key, { expected_response: e.target.value })} className="text-sm text-foreground" />
                    {!d.expected_response.trim() && <span className="text-warning">The model doesn't know the right answer. Please fill it in.</span>}
                  </label>
                  <ExpectedTools tools={tools} value={d.expected_tools} onChange={(expected_tools) => change(d.key, { expected_tools })} />
                  {d.refused && <p role="alert" className="text-xs text-destructive">Not saved: {d.refused}</p>}
                </fieldset>
              </li>
            ))}
          </ul>
        </>
      )}
      {drafts && (
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" disabled={saving} onClick={onClose}>Cancel</Button>
          <Button size="sm" disabled={busy || chosen.length === 0 || unfinished} onClick={() => void keep()} className="gap-1.5">
            {saving && <Loader2 className="h-3 w-3 animate-spin" />}
            Keep {chosen.length}
          </Button>
        </div>
      )}
    </div>
  );
}
