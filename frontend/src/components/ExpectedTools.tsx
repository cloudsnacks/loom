import { useState } from "react";
import { Input } from "@/components/ui/input";

/** The tools the agent should use: chosen from its own where the backend names them, else typed. */
export function ExpectedTools({ tools, value, onChange }: { tools: string[]; value: string[]; onChange: (tools: string[]) => void }) {
  const [text, setText] = useState(value.join(", "));
  const offered = Array.from(new Set([...tools, ...value]));
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-1.5">
        <label className="text-xs text-muted-foreground">Expected tools</label>
        <span className="rounded border px-1 py-0 text-[9px] uppercase tracking-wide text-muted-foreground">Optional</span>
      </div>
      {tools.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {offered.map((tool) => {
            const on = value.includes(tool);
            return (
              <button
                key={tool}
                type="button"
                aria-pressed={on}
                onClick={() => onChange(on ? value.filter((t) => t !== tool) : [...value, tool])}
                className={`rounded-full px-2 py-0.5 font-mono text-[11px] ${on ? "bg-primary text-primary-foreground" : "border hover:bg-accent"}`}
              >
                {on ? "✓ " : ""}{tool}
              </button>
            );
          })}
        </div>
      ) : (
        <Input
          aria-label="Expected tools"
          placeholder="search, read_file"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            onChange(Array.from(new Set(e.target.value.split(",").map((t) => t.trim()).filter(Boolean))));
          }}
          className="font-mono text-sm"
        />
      )}
      <span className="text-[11px] text-muted-foreground">Which tools the agent should use for this. With none, it isn't checked.</span>
    </div>
  );
}
