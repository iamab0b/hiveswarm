import * as React from "react";
import * as Menu from "@radix-ui/react-dropdown-menu";
import { Check } from "lucide-react";
import { useStore } from "@/lib/store";
import { agentLabel, cn } from "@/lib/utils";
import { PRIORITY_NAME, STATUS_NAME, labelHue, type Issue, type IssueStatus, type Suggestion } from "@/lib/work";
import { AgentDot } from "../bits";

/** An issue's status as a small ring: dashed for what is not accepted or not planned, filling up as work goes on. */
export function StatusIcon({ status, className }: { status: IssueStatus; className?: string }) {
  const c = status === "done" ? "var(--success)" : status === "in_progress" || status === "in_review" || status === "triage" ? "var(--accent)" : status === "todo" ? "var(--muted)" : "var(--dim)";
  const frac = status === "in_progress" ? 0.5 : status === "in_review" ? 0.75 : 0;
  const r = 5.25;
  const pie = (f: number) => {
    const a = 2 * Math.PI * f - Math.PI / 2;
    return `M7 7 L7 ${7 - 3.2} A3.2 3.2 0 ${f > 0.5 ? 1 : 0} 1 ${7 + 3.2 * Math.cos(a)} ${7 + 3.2 * Math.sin(a)} Z`;
  };
  return (
    <svg viewBox="0 0 14 14" className={cn("h-3.5 w-3.5 shrink-0", className)} aria-label={STATUS_NAME[status]} data-status={status}>
      {status === "done" ? (
        <><circle cx="7" cy="7" r="6" fill={c} /><path d="M4.2 7.2 6.2 9.1 9.9 5.2" stroke="var(--surface)" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round" /></>
      ) : status === "canceled" || status === "duplicate" ? (
        <><circle cx="7" cy="7" r="6" fill={c} /><path d={status === "canceled" ? "M4.8 4.8 9.2 9.2 M9.2 4.8 4.8 9.2" : "M4.6 9.4 9.4 4.6"} stroke="var(--surface)" strokeWidth="1.5" strokeLinecap="round" /></>
      ) : (
        <>
          <circle cx="7" cy="7" r={r} fill="none" stroke={c} strokeWidth="1.5" strokeDasharray={status === "backlog" || status === "triage" ? "2 2.1" : undefined} />
          {frac ? <path d={pie(frac)} fill={c} /> : null}
          {status === "triage" ? <circle cx="7" cy="7" r="1.6" fill={c} /> : null}
        </>
      )}
    </svg>
  );
}

/** Priority as signal bars: three for high, down to one for low; an amber block for urgent; dashes for none. */
export function PriorityIcon({ priority, className }: { priority: number; className?: string }) {
  const label = PRIORITY_NAME[priority] || "No priority";
  if (priority === 1) {
    return (
      <svg viewBox="0 0 14 14" className={cn("h-3.5 w-3.5 shrink-0", className)} aria-label={label} data-priority={priority}>
        <rect x="1" y="1" width="12" height="12" rx="3" fill="var(--accent)" /><path d="M7 3.6v4.2M7 9.8v.6" stroke="var(--accent-fg)" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
    );
  }
  const filled = priority === 2 ? 3 : priority === 3 ? 2 : priority === 4 ? 1 : 0;
  return (
    <svg viewBox="0 0 14 14" className={cn("h-3.5 w-3.5 shrink-0", className)} aria-label={label} data-priority={priority}>
      {filled === 0 ? [2, 6, 10].map((x) => <rect key={x} x={x} y="6.4" width="2.4" height="1.4" rx="0.7" fill="var(--dim)" />)
        : [0, 1, 2].map((i) => <rect key={i} x={2 + i * 4} y={9 - i * 3} width="2.4" height={3 + i * 3} rx="0.8" fill={i < filled ? "var(--fg)" : "var(--border-strong)"} />)}
    </svg>
  );
}

export function LabelChip({ name, className }: { name: string; className?: string }) {
  return (
    <span className={cn("inline-flex h-[18px] shrink-0 items-center gap-1 rounded-full border border-border px-1.5 text-[11px] leading-none text-muted", className)} data-label={name}>
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: `hsl(${labelHue(name)} 55% 55%)` }} />{name}
    </span>
  );
}

export function IssueKey({ k, className }: { k: string; className?: string }) {
  return <span className={cn("mono shrink-0 text-[11.5px] text-dim", className)}>{k}</span>;
}

/** Who is doing it: the agent an issue was handed to, or the agent that claimed it. */
export function Delegate({ issue, className }: { issue: Pick<Issue, "delegate" | "claimed_by" | "runs">; className?: string }) {
  const who = issue.delegate || issue.claimed_by || issue.runs?.last?.agent;
  if (!who) return null;
  return <span className={cn("inline-flex shrink-0 items-center gap-1 text-[11.5px] text-muted", className)} title={`delegated to ${who}`}><AgentDot agent={who} />{agentLabel(who)}</span>;
}

export function ProgressBar({ done, total, className }: { done: number; total: number; className?: string }) {
  const pct = total ? Math.round((done / total) * 100) : 0;
  return (
    <span className={cn("inline-flex items-center gap-2", className)} title={`${done} of ${total} done`}>
      <span className="h-1 w-16 overflow-hidden rounded-full bg-surface-3"><span className="block h-full rounded-full bg-success" style={{ width: `${pct}%` }} /></span>
      <span className="num text-[11px] text-dim">{done}/{total}</span>
    </span>
  );
}

export const HEALTH_NAME: Record<string, string> = { on_track: "On track", at_risk: "At risk", off_track: "Off track" };
export function Health({ health, className }: { health: string | null | undefined; className?: string }) {
  if (!health) return <span className={cn("text-[12px] text-dim", className)}>no update</span>;
  const c = health === "on_track" ? "bg-success" : health === "at_risk" ? "bg-accent" : "bg-danger";
  return <span className={cn("inline-flex items-center gap-1.5 text-[12px] text-fg", className)} data-health={health}><span className={cn("h-1.5 w-1.5 rounded-full", c)} />{HEALTH_NAME[health] || health}</span>;
}

// ── menus ────────────────────────────────────────────────────────────────

const menuContent = "z-[70] min-w-[190px] max-h-[340px] overflow-y-auto rounded-md border border-border-strong bg-surface p-1 text-[12.5px] text-fg shadow-[var(--shadow-pop)]";
const menuItem = "flex cursor-default select-none items-center gap-2 rounded-sm px-2 py-1.5 outline-none data-[highlighted]:bg-surface-2 data-[disabled]:opacity-40";

export interface Choice<T> { value: T; label: React.ReactNode; icon?: React.ReactNode; hint?: string }

/** A small menu that picks one value; the trigger is whatever shows the current one. */
export function Pick<T extends string | number>({ value, options, onPick, children, open, onOpenChange, align = "start", label }: {
  value?: T | null; options: Choice<T>[]; onPick: (v: T) => void; children: React.ReactNode; open?: boolean; onOpenChange?: (o: boolean) => void; align?: "start" | "end"; label?: string;
}) {
  return (
    <Menu.Root open={open} onOpenChange={onOpenChange}>
      <Menu.Trigger asChild>{children}</Menu.Trigger>
      <Menu.Portal>
        {/* a click in the menu is not a click on the row or card it was opened from (React events cross portals) */}
        <Menu.Content align={align} sideOffset={4} className={menuContent} onCloseAutoFocus={(e) => e.preventDefault()} onClick={(e) => e.stopPropagation()}>
          {label ? <div className="px-2 pb-1 pt-0.5 text-[11px] text-dim">{label}</div> : null}
          {options.map((o) => (
            <Menu.Item key={String(o.value)} className={menuItem} onSelect={() => onPick(o.value)} data-choice={String(o.value)}>
              {o.icon}<span className="min-w-0 flex-1 truncate">{o.label}</span>
              {o.hint ? <span className="text-[11px] text-dim">{o.hint}</span> : null}
              {value === o.value ? <Check className="h-3.5 w-3.5 text-fg" /> : null}
            </Menu.Item>
          ))}
          {!options.length ? <div className="px-2 py-1.5 text-dim">nothing to choose from</div> : null}
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  );
}

export const STATUS_CHOICES = (list: IssueStatus[]): Choice<IssueStatus>[] => list.map((s) => ({ value: s, label: STATUS_NAME[s], icon: <StatusIcon status={s} /> }));
export const PRIORITY_CHOICES: Choice<number>[] = [0, 1, 2, 3, 4].map((p) => ({ value: p, label: PRIORITY_NAME[p], icon: <PriorityIcon priority={p} />, hint: String(p) }));

/** The agents an issue can be handed to: the ones that are alive, by name. */
export function useAgentChoices(): Choice<string>[] {
  const agents = useStore((s) => s.agents);
  return React.useMemo(() => [{ value: "none", label: "Nobody (the router picks)" } as Choice<string>,
    ...agents.filter((a) => a.profile !== "_chat" && a.alive).map((a) => ({ value: a.agent_id, label: agentLabel(a.agent_id), icon: <AgentDot agent={a.agent_id} provider={a.provider} />, hint: [a.model, a.effort].filter(Boolean).join(" · ") }))], [agents]);
}

/** A quiet button that looks like a field value and opens a menu or starts an edit. */
export const Ghost = React.forwardRef<HTMLButtonElement, React.ButtonHTMLAttributes<HTMLButtonElement>>(({ className, ...p }, ref) => (
  <button ref={ref} type="button" className={cn("inline-flex h-7 max-w-full items-center gap-1.5 rounded-md px-1.5 text-left text-[12.5px] text-fg hover:bg-surface-2 focus-ring", className)} {...p} />
));
Ghost.displayName = "Ghost";

/** True while the keyboard belongs to a field, a dialog or a terminal: plain-letter keys must not act then. */
export function typingNow(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable || !!el.closest(".xterm") || !!el.closest("[role=dialog]") || !!el.closest("[role=menu]");
}


/** What a suggestion would do, in a few words: "accept as high · #bug", "duplicate of ORB-3", "decline". */
export function suggestionText(s: Suggestion): string {
  if (s.action === "duplicate") return `duplicate of ${s.duplicate_of}`;
  if (s.action === "decline") return "decline";
  return "accept" + (s.priority ? ` as ${PRIORITY_NAME[s.priority].toLowerCase()}` : "") + (s.labels?.length ? ` · ${s.labels.map((l) => `#${l}`).join(" ")}` : "");
}

/** The first pass over an issue in triage: who suggested what and why, and the issues it reads like. */
export function SuggestionLine({ s, className, full }: { s: Suggestion; className?: string; full?: boolean }) {
  const who = s.by === "hiveswarm" ? "a first look" : s.by === "you" ? "you" : agentLabel(s.by);
  const others = (s.similar || []).filter((x) => x.key !== s.duplicate_of);
  return (
    <span className={cn("min-w-0 text-[11.5px] text-muted", !full && "block truncate", className)} data-suggestion={s.action} data-suggested-by={s.by}>
      <span className="text-dim">{who} suggest{s.by === "you" ? "" : "s"} </span><span className="text-fg">{suggestionText(s)}</span>
      {s.note ? <span className="text-muted"> · {s.note}</span> : null}
      {full && others.length ? <span className="text-dim"> · close to {others.map((x) => x.key).join(", ")}</span> : null}
    </span>
  );
}
