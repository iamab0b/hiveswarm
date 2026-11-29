import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Archive, Clock, MailOpen } from "lucide-react";
import { useStore } from "@/lib/store";
import { agentLabel, cn, liveAttention } from "@/lib/utils";
import { ago, catalogApi, useWork, work, type Notification, type StaffingRequest, since } from "@/lib/work";
import { AgentDot, EmptyState } from "../bits";
import { AttentionPanel } from "../Attention";
import { Button } from "../ui/button";
import { Select, Switch, Tip } from "../ui/fields";
import { Markdown } from "../ui/markdown";
import { act } from "../actions";
import { IssueView } from "./IssueView";
import { typingNow } from "./bits";

const KIND: Record<string, string> = { attention: "needs you", review: "review", failed: "failed", triage: "triage", comment: "comment", mail: "mail", staffing: "staffing", approval: "approval", goal: "goal update", status: "status", assigned: "assigned", view: "view", wave: "wave" };
const LOUD = new Set(["attention", "review", "failed", "triage", "staffing", "approval"]);

/** The question a lead asked about who should do a kind of work, with the choices it was given. */
function StaffingCard({ r, onDone }: { r: StaffingRequest; onDone: () => void }) {
  const [choice, setChoice] = useState<string>(r.candidates.specialists[0] ? `s:${r.candidates.specialists[0].id}` : r.candidates.agents[0] ? `a:${r.candidates.agents[0].agent_id}` : "none");
  const [on, setOn] = useState<string>("any");
  const [remember, setRemember] = useState(true);
  const answer = async () => {
    try {
      const body = choice === "none" ? { kind: "none" } : choice.startsWith("s:") ? { kind: "specialist", specialist: choice.slice(2), agent: on === "any" ? null : on } : { kind: "agent", agent: choice.slice(2) };
      const out = await catalogApi.answer(r.id, { ...body, remember });
      toast(out.how || "Answered");
      onDone();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const options = [
    ...r.candidates.specialists.map((s) => ({ value: `s:${s.id}`, label: `${s.title} (specialist)`, hint: s.enabled ? s.pack : `${s.pack}, turns the pack on` })),
    ...r.candidates.agents.map((a) => ({ value: `a:${a.agent_id}`, label: `${agentLabel(a.agent_id)} (your agent)`, hint: [a.model, a.effort].filter(Boolean).join(" · ") })),
    { value: "none", label: "Nobody", hint: "the lead makes do" },
  ];
  const spec = r.candidates.specialists.find((s) => `s:${s.id}` === choice);
  return (
    <div className="mx-auto max-w-[640px] px-6 py-6" data-staffing={r.id}>
      <div className="text-[18px] font-semibold tracking-tight text-fg">Who should do {r.role} work in {r.project}?</div>
      <div className="mt-1 text-[13px] leading-5 text-muted">{r.asked_by ? `${agentLabel(r.asked_by)} asks` : "The lead asks"}{r.need ? `: ${r.need}` : ". It has no agent suited to this."}</div>
      <div className="mt-4 grid gap-3">
        <Select value={choice} onChange={setChoice} options={options} />
        {spec ? <div className="rounded-md border border-border bg-surface-2 px-3 py-2 text-[12px] leading-[18px] text-muted">{spec.summary || spec.description}{spec.scoped ? <span className="text-fg"> This one tests a running system: each run still needs your approval and the project's declared targets.</span> : null}</div> : null}
        {choice.startsWith("s:") ? (
          <div className="grid grid-cols-[110px_1fr] items-center gap-2 text-[12.5px]"><span className="text-muted">on which agent</span>
            <Select value={on} onChange={setOn} options={[{ value: "any", label: "Whichever the router picks" }, ...r.candidates.agents.map((a) => ({ value: a.agent_id, label: agentLabel(a.agent_id), hint: [a.model, a.effort].filter(Boolean).join(" · ") }))]} /></div>
        ) : null}
        <Switch checked={remember} onChange={setRemember} label={`Remember this for ${r.role} work in ${r.project}`} />
        <div><Button variant="primary" onClick={answer} data-staffing-answer>Answer</Button></div>
      </div>
    </div>
  );
}

/** A session that is waiting for you, answered from here without going to its terminal. */
function AttentionCard({ tid, n }: { tid: string; n: Notification }) {
  const t = useStore((s) => s.taskById[tid]);
  const setPendingFocus = useStore((s) => s.setPendingFocus);
  const nav = useNavigate();
  const att = t ? liveAttention(t) : null;
  return (
    <div className="mx-auto max-w-[720px] px-6 py-6" data-attention-card={tid}>
      <div className="text-[18px] font-semibold tracking-tight text-fg">{n.title}</div>
      <div className="mt-1 text-[12.5px] text-muted">{n.project}{n.issue ? <> · <span className="mono">{n.issue.key}</span> {n.issue.title}</> : null}</div>
      <div className="mt-4">
        {att && t ? <AttentionPanel tid={tid} att={att} isSession={t.kind === "session"} onContinue={() => undefined} onFinish={() => act.finish(tid)} onCancel={() => act.cancel(t)} />
          : <div className="rounded-md border border-border bg-surface-2 px-3 py-2 text-[12.5px] text-muted">{n.resolved_at ? "It no longer waits for you." : n.body || "Nothing is pending."}</div>}
      </div>
      {t ? <div className="mt-3"><Button size="sm" variant="secondary" onClick={() => { setPendingFocus(tid); nav(t.project === "_home" ? "/" : `/p/${t.project}`); }}>Open its terminal</Button></div> : null}
    </div>
  );
}

/**
 * Your inbox: what the agents need from you and what they told you. Priority is what waits for an answer; an item
 * there leaves by itself when the thing it is about is dealt with.
 */
export function InboxPage() {
  const [tab, setTab] = useState<"priority" | "all" | "archived">("priority");
  const { data, reload } = useWork(() => work.notifications(tab), [tab]);
  const { data: staffing, reload: reloadStaffing } = useWork(() => catalogApi.staffing(), []);
  const items = useMemo(() => data?.items || [], [data]);
  const [selId, setSelId] = useState<string | null>(null);
  const sel = items.find((n) => n.id === selId) || items[0] || null;
  useEffect(() => { if (sel && sel.unread && tab !== "archived") work.mark([sel.id], "read").then(reload).catch(() => undefined); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [sel?.id]);
  const mark = (action: string, n: Notification | null = sel, hours?: number) => { if (n) work.mark([n.id], action, hours).then(reload).catch((e) => toast.error(String(e.message))); };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingNow(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const i = sel ? items.indexOf(sel) : -1;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); setSelId(items[Math.min(items.length - 1, i + 1)]?.id || null); }
      else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); setSelId(items[Math.max(0, i - 1)]?.id || null); }
      else if (e.key === "e" && sel) { e.preventDefault(); mark(tab === "archived" ? "unarchive" : "archive"); setSelId(items[i + 1]?.id || items[i - 1]?.id || null); }
      else if (e.key === "u" && sel) { e.preventDefault(); mark("unread"); }
      else if (e.key === "h" && sel) { e.preventDefault(); mark("snooze", sel, 4); toast("Snoozed for four hours"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, sel, tab]);
  const request = sel?.kind === "staffing" ? (staffing || []).find((r) => sel.ref === `staffing:${r.id}`) : null;
  return (
    <div className="flex h-full min-h-0" data-inbox>
      <div className="flex w-[380px] shrink-0 flex-col border-r border-border">
        <div className="flex h-11 shrink-0 items-center gap-1 border-b border-border px-3">
          <span className="mr-2 text-[13px] font-semibold text-fg">Inbox</span>
          {(["priority", "all", "archived"] as const).map((t) => (
            <button key={t} type="button" data-inbox-tab={t} onClick={() => { setTab(t); setSelId(null); }}
              className={cn("h-7 rounded-md px-2 text-[12px] capitalize", tab === t ? "bg-surface-2 text-fg" : "text-muted hover:text-fg")}>{t}{t === "priority" && data?.priority ? <span className="num ml-1 text-accent">{data.priority}</span> : t === "all" && data?.unread ? <span className="num ml-1 text-dim">{data.unread}</span> : null}</button>
          ))}
          <span className="flex-1" />
          {tab !== "archived" && items.length ? <Tip label="Archive everything here"><Button size="icon-sm" variant="ghost" className="text-muted" aria-label="archive all" onClick={() => work.mark(items.map((n) => n.id), "archive").then(reload)}><Archive className="h-3.5 w-3.5" /></Button></Tip> : null}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {items.map((n) => (
            <button key={n.id} type="button" data-notification={n.kind} data-selected={sel?.id === n.id ? "true" : "false"} onClick={() => setSelId(n.id)}
              className={cn("flex w-full flex-col gap-0.5 border-b border-border px-3 py-2 text-left", sel?.id === n.id ? "bg-surface-2" : "hover:bg-surface-2/60")}>
              <span className="flex items-center gap-2">
                <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", n.unread ? (LOUD.has(n.kind) && !n.resolved_at ? "bg-accent" : "bg-fg") : "bg-transparent")} />
                <span className={cn("min-w-0 flex-1 truncate text-[12.5px]", n.unread ? "font-medium text-fg" : "text-muted")}>{n.title}</span>
                <span className="num shrink-0 text-[11px] text-dim">{ago(n.ts)}</span>
              </span>
              <span className="flex items-center gap-2 pl-3.5 text-[11.5px] text-dim">
                <span className={cn(LOUD.has(n.kind) && !n.resolved_at ? "text-accent" : "")}>{KIND[n.kind] || n.kind}{n.resolved_at ? " · dealt with" : ""}</span>
                {n.project ? <span>{n.project}</span> : null}
                {n.actor ? <span className="inline-flex items-center gap-1"><AgentDot agent={n.actor} />{agentLabel(n.actor)}</span> : null}
              </span>
            </button>
          ))}
          {!items.length ? <EmptyState title={tab === "priority" ? "Nothing needs you" : tab === "all" ? "Inbox zero" : "Nothing archived"} hint={tab === "priority" ? "When an agent asks for approval, finishes something for review, fails, or files work for triage, it shows here." : undefined} /> : null}
        </div>
        <div className="flex shrink-0 items-center gap-3 border-t border-border px-3 py-1.5 text-[11px] text-dim"><span><kbd className="key">J</kbd><kbd className="key">K</kbd> move</span><span><kbd className="key">E</kbd> archive</span><span><kbd className="key">U</kbd> unread</span><span><kbd className="key">H</kbd> snooze</span></div>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto bg-surface">
        {sel ? (
          <div className="flex h-full min-h-0 flex-col">
            <div className="flex h-11 shrink-0 items-center gap-1 border-b border-border px-3">
              <span className="min-w-0 flex-1 truncate text-[12.5px] text-muted">{KIND[sel.kind] || sel.kind} · {since(sel.ts)}</span>
              <Tip label="Mark unread · U"><Button size="icon-sm" variant="ghost" className="text-muted" aria-label="unread" onClick={() => mark("unread")}><MailOpen className="h-3.5 w-3.5" /></Button></Tip>
              <Tip label="Snooze four hours · H"><Button size="icon-sm" variant="ghost" className="text-muted" aria-label="snooze" onClick={() => mark("snooze", sel, 4)}><Clock className="h-3.5 w-3.5" /></Button></Tip>
              <Tip label="Archive · E"><Button size="icon-sm" variant="ghost" className="text-muted" aria-label="archive" onClick={() => mark("archive")}><Archive className="h-3.5 w-3.5" /></Button></Tip>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {request && request.status === "asked" ? <StaffingCard r={request} onDone={() => { reload(); reloadStaffing(); }} />
                : sel.kind === "attention" && sel.task_id ? <AttentionCard tid={sel.task_id} n={sel} />
                  : sel.issue ? <IssueView issueKey={sel.issue.key} compact />
                    : (
                      <div className="mx-auto max-w-[720px] px-6 py-6">
                        <div className="text-[18px] font-semibold tracking-tight text-fg">{sel.title}</div>
                        {sel.body ? <div className="mt-3"><Markdown text={sel.body} /></div> : null}
                      </div>
                    )}
            </div>
          </div>
        ) : <EmptyState title="Nothing selected" />}
      </div>
    </div>
  );
}
