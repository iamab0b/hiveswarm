import { Input, Label } from "./ui/fields";
import { cn } from "@/lib/utils";
import type { Budget } from "@/lib/types";

/** "40", "2M", "500k", "1,000,000" → a whole number; null for anything else. Empty text is 0 (no limit). */
export function parseCount(text: string): number | null {
  const s = text.trim().replace(/[, _]/g, "");
  if (!s) return 0;
  const m = s.match(/^(\d+(?:\.\d+)?)([kKmM]?)$/);
  if (!m) return null;
  const n = Number(m[1]) * (m[2] ? (m[2].toLowerCase() === "k" ? 1e3 : 1e6) : 1);
  return Number.isFinite(n) ? Math.round(n) : null;
}

export function sayTokens(n: number): string {
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 1e3) return `${Math.round(n / 1e3)}k`;
  return String(n);
}

export function sayBudget(b: Budget | null | undefined): string {
  const parts: string[] = [];
  if (b?.turns) parts.push(`${b.turns} turns`);
  if (b?.tokens) parts.push(`${sayTokens(b.tokens)} tokens`);
  return parts.join(" and ");
}

export interface BudgetText { turns: string; tokens: string }

export function budgetText(b: Budget | null | undefined): BudgetText {
  return { turns: b?.turns ? String(b.turns) : "", tokens: b?.tokens ? sayTokens(b.tokens) : "" };
}

/** What the two fields say, as the hub takes it; `error` names the field that does not read as a number. */
export function budgetOf(t: BudgetText): { budget: Budget; error?: string } {
  const turns = parseCount(t.turns);
  const tokens = parseCount(t.tokens);
  if (turns === null) return { budget: {}, error: "turns is a whole number" };
  if (tokens === null) return { budget: {}, error: "tokens is a number such as 2M or 500k" };
  const budget: Budget = {};
  if (turns) budget.turns = turns;
  if (tokens) budget.tokens = tokens;
  return { budget };
}

/** Two small fields: how many turns and how many tokens a run may use. Both optional; empty means no limit here. */
export function BudgetFields({ value, onChange, onCommit, placeholder, className }: {
  value: BudgetText; onChange: (v: BudgetText) => void; onCommit?: () => void;
  placeholder?: Budget | null; className?: string;
}) {
  return (
    <div className={cn("grid grid-cols-2 gap-2", className)} data-budget-fields>
      <div>
        <Label hint="prompts answered">Turns</Label>
        <Input value={value.turns} onChange={(e) => onChange({ ...value, turns: e.target.value })} onBlur={onCommit}
          placeholder={placeholder?.turns ? String(placeholder.turns) : "no limit"} inputMode="numeric" data-budget-turns />
      </div>
      <div>
        <Label hint="read and written">Tokens</Label>
        <Input value={value.tokens} onChange={(e) => onChange({ ...value, tokens: e.target.value })} onBlur={onCommit}
          placeholder={placeholder?.tokens ? sayTokens(placeholder.tokens) : "no limit"} data-budget-tokens />
      </div>
    </div>
  );
}
