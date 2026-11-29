import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { askConfirm, askText } from "@/lib/ask";
import { Bell, BellOff, GitMerge, Play, Plus, Trash2, Undo2, X } from "lucide-react";
import { api } from "@/lib/api";
import { useStore } from "@/lib/store";
import { agentLabel, cn } from "@/lib/utils";
import { PRIORITY_NAME, STATUSES, STATUS_NAME, YOU, ago, useWork, work, type Issue, type IssueEvent, type IssueRef, type IssueStatus, since } from "@/lib/work";
import { AgentDot } from "../bits";
import { Button } from "../ui/button";
import { Input, Textarea, Tip } from "../ui/fields";
import { Markdown } from "../ui/markdown";
import { ConfirmDialog } from "../dialogs";
import { Ghost, IssueKey, LabelChip, PRIORITY_CHOICES, Pick, PriorityIcon, ProgressBar, STATUS_CHOICES, StatusIcon, SuggestionLine, useAgentChoices } from "./bits";
import { StartRunDialog } from "./CreateIssue";

const NONE = "__none__";

function who(actor: string | null): React.ReactNode {
  if (!actor) return "someone";
  if (actor === YOU) return "You";
  if (actor === "hiveswarm") return "Hiveswarm";
  return <span className="inline-flex items-center gap-1"><AgentDot agent={actor} />{agentLabel(actor)}</span>;
}

function eventText(e: IssueEvent): React.ReactNode {
  const d = (e.data || {}) as Record<string, unknown>;
  const v = (x: unknown) => (x === null || x === undefined || x === "" ? "none" : String(x));
  switch (e.kind) {
    case "created": return <>created the issue{d.status === "triage" ? " (in triage)" : ""}</>;
    case "status": return <>moved it from {STATUS_NAME[d.from as IssueStatus] || v(d.from)} to <span className="text-fg">{STATUS_NAME[d.to as IssueStatus] || v(d.to)}</span></>;
    case "priority": return <>set priority to <span className="text-fg">{PRIORITY_NAME[Number(d.to)] || v(d.to)}</span></>;
    case "labels": return <>changed the labels to {Array.isArray(d.to) && d.to.length ? (d.to as string[]).join(", ") : "none"}</>;
    case "delegate": return <>{d.to ? <>handed it to <span className="text-fg">{agentLabel(String(d.to))}</span></> : "removed the delegate"}</>;
    case "owner": return <>{d.to ? `assigned it to ${d.to === YOU ? "you" : d.to}` : "removed the owner"}</>;
    case "relation": return <>{d.removed ? "removed" : "added"} the relation <span className="text-fg">{String(d.kind).replace("_", " ")} {v(d.other)}</span></>;
    case "run": return <>started a run <span className="mono text-dim">{String(d.task || "").slice(0, 8)}</span></>;
    case "merged": return <>merged the branch of run <span className="mono text-dim">{String(d.task || "").slice(0, 8)}</span></>;
    case "claimed": return <>claimed it</>;
    case "released": return <>gave it back{e.body ? `: ${e.body}` : ""}</>;
    case "rolled": return <>rolled it from {v(d.from)} into {d.to ? v(d.to) : "no wave"}</>;
    case "rule": return <>triage rule <span className="text-fg">{v(d.rule)}</span> {d.do === "decline" ? "declined" : "accepted"} it</>;
    case "snoozed": return <>snoozed it</>;
    case "suggested": return <>suggested: <span className="text-fg">{d.action === "duplicate" ? `duplicate of ${v(d.duplicate_of)}` : d.action === "decline" ? "decline" : `accept${d.priority ? ` as ${(PRIORITY_NAME[Number(d.priority)] || "").toLowerCase()}` : ""}`}</span>{e.body ? `: ${e.body}` : ""}</>;
    case "approval": return <span className="text-fg">{e.body}</span>;
    case "description": return <>edited the description</>;
    default: return <>changed {e.kind} to {v(d.to)}</>;
  }
}

function RefChip({ r, onRemove }: { r: IssueRef; onRemove?: () => void }) {
  return (
    <span className="group inline-flex h-6 max-w-full items-center gap-1.5 rounded-md border border-border bg-surface pl-1.5 pr-1 text-[12px]">
      <StatusIcon status={r.status} /><Link to={`/work/issue/${r.key}`} className="mono text-[11.5px] text-muted hover:text-fg">{r.key}</Link>
      <span className="min-w-0 truncate text-fg">{r.title}</span>
      {onRemove ? <button type="button" aria-label="remove" className="text-dim opacity-0 hover:text-danger group-hover:opacity-100" onClick={onRemove}><X className="h-3 w-3" /></button> : null}
    </span>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="grid grid-cols-[86px_minmax(0,1fr)] items-center gap-1"><span className="text-[12px] text-dim">{label}</span><div className="min-w-0">{children}</div></div>;
}

/**
 * One issue: what it is, who has it, what blocks it, the runs that worked on it and everything said about it.
 * `compact` is the peek beside a list; the page is the same thing with more room.
 */
export function IssueView({ issueKey, compact, onClose }: { issueKey: string; compact?: boolean; onClose?: () => void }) {
  const nav = useNavigate();
  const openDetail = useStore((s) => s.openDetail);
  const setCreating = useStore((s) => s.setCreating);
  const setPendingFocus = useStore((s) => s.setPendingFocus);
  const setWorkProject = useStore((s) => s.setWorkProject);
  const agents = useAgentChoices();
  const { data: issue, error, reload } = useWork(() => work.issue(issueKey), [issueKey]);
  useEffect(() => { if (issue && !compact) setWorkProject(issue.project); }, [issue?.project, compact, setWorkProject]);  // eslint-disable-line react-hooks/exhaustive-deps
  const { data: goals } = useWork(() => (issue ? work.goals(issue.project) : Promise.resolve([])), [issue?.project]);
  const { data: waves } = useWork(() => (issue ? work.waves(issue.project) : Promise.resolve([])), [issue?.project]);
  const [title, setTitle] = useState("");
  const [editing, setEditing] = useState(false);
  const [desc, setDesc] = useState("");
  const [comment, setComment] = useState("");
  const [starting, setStarting] = useState<null | { agent?: string | null; specialist?: string | null; note?: string }>(null);
  const [linking, setLinking] = useState<string | null>(null);
  const [linkTo, setLinkTo] = useState("");
  const [del, setDel] = useState(false);
  const [back, setBack] = useState<string | null>(null);
  const [note, setNote] = useState("");
  useEffect(() => { if (issue) { setTitle(issue.title); if (!editing) setDesc(issue.description); } /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [issue?.id, issue?.title, issue?.description]);
  const events = useMemo(() => (issue?.events || []).filter((e) => e.kind !== "description" || true), [issue?.events]);
  if (error) return <div className="p-6 text-[13px] text-muted">{error}</div>;
  if (!issue) return <div className="p-6 text-[12px] text-dim">loading</div>;

  const change = (ch: Record<string, unknown>) => work.update(issue.key, ch).then(reload).catch((e) => toast.error(String(e.message)));
  const say = async () => {
    if (!comment.trim()) return;
    try {
      await work.comment(issue.key, comment);
      setComment("");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const addLink = async () => {
    if (!linking || !linkTo.trim()) return;
    try {
      await work.link(issue.key, linkTo.trim(), linking);
      setLinking(null); setLinkTo("");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const merge = async (tid: string, ack = false) => {
    try {
      const r = await api.merge(tid, ack);
      if (r.ok) { toast.success(`Merged into ${r.into}`); reload(); }
      else if (r.untested && await askConfirm({ title: "This run changed code without touching or running a test", body: r.reason, action: "Merge anyway" })) merge(tid, true);
      else if (!r.untested) toast.error(r.error || r.reason || "merge failed");
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const rel = issue.relations;
  const live = (issue.run_list || []).some((r) => !["done", "failed", "abandoned"].includes(r.state));
  const approval = !live ? [...events].reverse().find((e) => e.kind === "approval") : null;
  const pendingApproval = approval && !(issue.run_list || []).some((r) => r.created_at >= approval.ts) ? approval : null;
  const closed = ["done", "canceled", "duplicate"].includes(issue.status);
  const subscribed = issue.subscribers.includes(YOU);
  const ms = (goals || []).find((g) => g.id === issue.goal_id)?.milestones || [];

  const props = (
    <div className="grid content-start gap-1.5" data-issue-props>
      <Field label="Status">
        <Pick value={issue.status} options={STATUS_CHOICES(issue.status === "triage" ? STATUSES : STATUSES.filter((s) => s !== "triage"))} onPick={(s) => change({ status: s })}><Ghost data-prop="status"><StatusIcon status={issue.status} />{STATUS_NAME[issue.status]}</Ghost></Pick>
      </Field>
      <Field label="Priority">
        <Pick value={issue.priority} options={PRIORITY_CHOICES} onPick={(p) => change({ priority: p })}><Ghost data-prop="priority"><PriorityIcon priority={issue.priority} />{PRIORITY_NAME[issue.priority]}</Ghost></Pick>
      </Field>
      <Field label="Owner"><Ghost onClick={() => change({ owner: issue.owner === YOU ? "none" : YOU })}>{issue.owner === YOU ? "You" : issue.owner || <span className="text-dim">nobody yet</span>}</Ghost></Field>
      <Field label="Delegate">
        <Pick value={issue.delegate || "none"} options={agents} onPick={(a) => change({ delegate: a })} label="The agent that does the work">
          <Ghost data-prop="delegate">{issue.delegate ? <><AgentDot agent={issue.delegate} />{agentLabel(issue.delegate)}</> : issue.claimed_by ? <><AgentDot agent={issue.claimed_by} />{agentLabel(issue.claimed_by)} <span className="text-dim">(claimed)</span></> : <span className="text-dim">no agent</span>}</Ghost>
        </Pick>
      </Field>
      {issue.specialist ? <Field label="Specialist"><Ghost onClick={() => change({ specialist: "none" })} title="click to clear">{issue.specialist}</Ghost></Field> : null}
      <Field label="Labels">
        <div className="flex flex-wrap items-center gap-1 px-1.5 py-1">
          {issue.labels.map((l) => <button key={l} type="button" title="remove" onClick={() => change({ remove_labels: [l] })}><LabelChip name={l} /></button>)}
          <button type="button" className="text-[12px] text-dim hover:text-fg" onClick={() => askText({ title: `Add a label to ${issue.key}`, placeholder: "bug", action: "Add" }).then((l) => { if (l) change({ add_labels: [l] }); })} data-add-label>+ label</button>
        </div>
      </Field>
      <Field label="Goal">
        <Pick value={issue.goal_id || NONE} options={[{ value: NONE, label: "No goal" }, ...(goals || []).map((g) => ({ value: g.id, label: g.name }))]} onPick={(g) => change({ goal: g === NONE ? "none" : g })}>
          <Ghost>{issue.goal ? issue.goal.name : <span className="text-dim">no goal</span>}</Ghost>
        </Pick>
      </Field>
      {ms.length ? (
        <Field label="Milestone">
          <Pick value={issue.milestone || NONE} options={[{ value: NONE, label: "No milestone" }, ...ms.map((m) => ({ value: m.id, label: m.name }))]} onPick={(m) => change({ milestone: m === NONE ? "none" : m })}>
            <Ghost>{issue.milestone_name || <span className="text-dim">no milestone</span>}</Ghost>
          </Pick>
        </Field>
      ) : null}
      <Field label="Wave">
        <Pick value={issue.wave_id || NONE} options={[{ value: NONE, label: "No wave" }, ...(waves || []).filter((w) => w.status !== "completed" || w.id === issue.wave_id).map((w) => ({ value: w.id, label: w.name, hint: w.status }))]} onPick={(w) => change({ wave: w === NONE ? "none" : w })}>
          <Ghost>{issue.wave ? issue.wave.name : <span className="text-dim">no wave</span>}</Ghost>
        </Pick>
      </Field>
      <Field label="Estimate"><Ghost onClick={() => askText({ title: `Estimate of ${issue.key}`, body: "In points. Leave it empty for none.", initial: issue.estimate ? String(issue.estimate) : "", optional: true }).then((v) => { if (v === null) return; if (v !== "" && !Number.isFinite(Number(v))) { toast.error("An estimate is a number"); return; } change({ estimate: v === "" ? null : Number(v) }); })} data-estimate>{issue.estimate ?? <span className="text-dim">none</span>}</Ghost></Field>
      <Field label="Acceptance"><Ghost className="mono h-auto min-h-7 whitespace-normal break-all py-1 text-[11.5px]" onClick={() => askText({ title: `Acceptance of ${issue.key}`, body: "A shell command that exits 0 when this is done. Leave it empty for none.", initial: issue.acceptance || "", placeholder: "pytest -q", optional: true }).then((v) => { if (v !== null) change({ acceptance: v }); })} data-acceptance>{issue.acceptance || <span className="font-sans text-[12.5px] text-dim">none</span>}</Ghost></Field>
      <div className="mt-1 px-1.5 text-[11px] leading-4 text-dim">created by {issue.created_by === YOU ? "you" : agentLabel(issue.created_by)} {since(issue.created_at)}{issue.source ? ` · ${issue.source}` : ""}</div>
    </div>
  );

  return (
    <div className={cn("flex h-full min-h-0 flex-col bg-surface", compact && "border-l border-border")} data-issue-view={issue.key}>
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-4">
        <Link to={`/work/p/${issue.project}/issues`} className="text-[12px] text-muted hover:text-fg">{issue.project}</Link>
        <span className="text-dim">/</span>
        {issue.parent ? <><Link to={`/work/issue/${issue.parent.key}`} className="mono text-[11.5px] text-muted hover:text-fg">{issue.parent.key}</Link><span className="text-dim">/</span></> : null}
        <IssueKey k={issue.key} className="text-fg" />
        <span className="flex-1" />
        {!closed && issue.status !== "triage" ? <Button size="sm" variant={live ? "ghost" : "primary"} disabled={live || issue.blocked} onClick={() => setStarting({ agent: issue.delegate, specialist: issue.specialist })} data-start-work><Play className="h-3.5 w-3.5" />{live ? "A run is at work" : issue.run_list?.length ? "Run again" : "Start work"}</Button> : null}
        <Tip label={subscribed ? "Stop following this issue" : "Follow: agent comments reach your inbox"}><Button size="icon-sm" variant="ghost" aria-label="subscribe" className="text-muted" onClick={() => work.subscribe(issue.key, !subscribed).then(reload)}>{subscribed ? <Bell className="h-3.5 w-3.5" /> : <BellOff className="h-3.5 w-3.5" />}</Button></Tip>
        <Tip label="Delete this issue"><Button size="icon-sm" variant="ghost" aria-label="delete" className="text-muted hover:text-danger" onClick={() => setDel(true)}><Trash2 className="h-3.5 w-3.5" /></Button></Tip>
        {compact ? <Button size="sm" variant="ghost" onClick={() => nav(`/work/issue/${issue.key}`)}>open</Button> : null}
        {onClose ? <Button size="icon-sm" variant="ghost" aria-label="close" className="text-muted" onClick={onClose}><X className="h-3.5 w-3.5" /></Button> : null}
      </div>
      <div className={cn("min-h-0 flex-1 overflow-y-auto", !compact && "grid grid-cols-[minmax(0,1fr)_268px]")}>
        <div className={cn("min-w-0 px-6 py-5", !compact && "border-r border-border")}>
          <div className={cn("mx-auto", !compact && "max-w-[780px]")}>
            {issue.status === "triage" ? (
              <div className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-accent/50 bg-surface-2 px-3 py-2 text-[12.5px]" data-triage-banner>
                <span className="text-fg">In triage: filed by {agentLabel(issue.created_by)} and not accepted yet.</span><span className="flex-1" />
                {issue.suggestion ? <Button size="xs" variant="secondary" onClick={() => work.applySuggestion(issue.key).then(reload).catch((e) => toast.error(String(e.message)))} data-as-suggested>As suggested</Button> : null}
                <Button size="xs" variant="primary" onClick={() => work.triage(issue.key, { action: "accept" }).then(reload)}>Accept</Button>
                <Button size="xs" variant="secondary" onClick={() => askText({ title: `Decline ${issue.key}`, label: "Why not?", optional: true, action: "Decline" }).then((r) => { if (r !== null) work.triage(issue.key, { action: "decline", reason: r }).then(reload); })}>Decline</Button>
                {issue.suggestion ? <SuggestionLine s={issue.suggestion} full className="basis-full" /> : null}
              </div>
            ) : null}
            {pendingApproval ? (
              <div className="mb-4 rounded-md border border-accent/50 bg-surface-2 px-3 py-2 text-[12.5px]" data-approval-banner>
                <div className="text-fg">{pendingApproval.body}</div>
                <div className="mt-0.5 text-[12px] text-muted">A security-testing run starts only when you say so. It will ask before every action and can touch nothing but the declared targets.</div>
                <div className="mt-2 flex gap-2">
                  <Button size="xs" variant="primary" onClick={() => setStarting({ agent: String(pendingApproval.data?.agent || "") || null, specialist: String(pendingApproval.data?.specialist || ""), note: String(pendingApproval.data?.note || "") })}>Review and approve</Button>
                  <Button size="xs" variant="ghost" onClick={() => work.comment(issue.key, "Declined the request to run a security test.").then(() => work.mark(null, "read")).then(reload)}>Decline</Button>
                </div>
              </div>
            ) : null}
            <input value={title} onChange={(e) => setTitle(e.target.value)} onBlur={() => { if (title.trim() && title !== issue.title) change({ title }); }}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} data-issue-title-input
              className="w-full bg-transparent text-[20px] font-semibold leading-7 tracking-tight text-fg placeholder:text-dim focus:outline-none" />
            {editing ? (
              <div className="mt-3">
                <Textarea value={desc} onChange={(e) => setDesc(e.target.value)} rows={10} autoFocus className="font-mono text-[12.5px]" data-issue-description-edit
                  onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { change({ description: desc }); setEditing(false); } if (e.key === "Escape") { setDesc(issue.description); setEditing(false); } }} />
                <div className="mt-2 flex gap-2"><Button size="sm" variant="primary" onClick={() => { change({ description: desc }); setEditing(false); }}>Save</Button><Button size="sm" variant="ghost" onClick={() => { setDesc(issue.description); setEditing(false); }}>Cancel</Button></div>
              </div>
            ) : (
              <div className="mt-3 min-h-10 cursor-text rounded-md" onDoubleClick={() => setEditing(true)} data-issue-description>
                {issue.description ? <Markdown text={issue.description} /> : <button type="button" className="text-[13px] text-dim hover:text-muted" onClick={() => setEditing(true)}>Add a description…</button>}
                {issue.description ? <button type="button" className="mt-1 text-[11.5px] text-dim hover:text-fg" onClick={() => setEditing(true)}>edit</button> : null}
              </div>
            )}

            {issue.recap && issue.status === "done" ? (
              <div className="mt-5 rounded-md border border-border bg-surface-2/60 px-3 py-2" data-issue-recap>
                <div className="mb-1 text-[12px] font-medium text-fg">What it came to</div>
                <div className="whitespace-pre-wrap break-words text-[12.5px] leading-[19px] text-muted">{issue.recap}</div>
              </div>
            ) : null}

            {compact ? <div className="mt-5 rounded-md border border-border p-2">{props}</div> : null}

            <div className="mt-6" data-sub-issues>
              <div className="mb-1.5 flex items-center gap-2 text-[12px] font-medium text-fg">Sub-issues{issue.sub ? <ProgressBar done={issue.sub.done} total={issue.sub.total} /> : null}<span className="flex-1" />
                <Button size="xs" variant="ghost" onClick={() => setCreating({ project: issue.project, parent: issue.key, goal: issue.goal_id || undefined, status: "todo" })}><Plus className="h-3 w-3" />add</Button></div>
              {(issue.children || []).length ? (
                <div className="overflow-hidden rounded-md border border-border">
                  {(issue.children || []).map((c) => (
                    <Link key={c.id} to={`/work/issue/${c.key}`} className="flex h-8 items-center gap-2 border-b border-border px-2.5 text-[12.5px] last:border-b-0 hover:bg-surface-2">
                      <StatusIcon status={c.status} /><IssueKey k={c.key} /><span className="min-w-0 flex-1 truncate text-fg">{c.title}</span>{c.delegate ? <span className="text-[11.5px] text-muted">{agentLabel(c.delegate)}</span> : null}
                    </Link>
                  ))}
                </div>
              ) : null}
            </div>

            <div className="mt-5" data-relations>
              <div className="mb-1.5 flex items-center gap-1 text-[12px] font-medium text-fg">Relations<span className="flex-1" />
                {(["blocked_by", "blocks", "related", "duplicate"] as const).map((k) => <Button key={k} size="xs" variant="ghost" onClick={() => { setLinking(k); setLinkTo(""); }}>{k === "blocked_by" ? "blocked by" : k === "duplicate" ? "duplicate of" : k}</Button>)}</div>
              {linking ? (
                <div className="mb-2 flex items-center gap-2">
                  <span className="text-[12px] text-muted">{linking.replace("_", " ")}</span>
                  <Input value={linkTo} onChange={(e) => setLinkTo(e.target.value)} placeholder="ORB-12" autoFocus className="h-7 w-[140px] mono" onKeyDown={(e) => { if (e.key === "Enter") addLink(); if (e.key === "Escape") setLinking(null); }} data-link-input />
                  <Button size="xs" variant="primary" onClick={addLink}>Add</Button><Button size="xs" variant="ghost" onClick={() => setLinking(null)}>Cancel</Button>
                </div>
              ) : null}
              <div className="grid gap-1.5">
                {rel && ([["blocked_by", "Blocked by"], ["blocks", "Blocks"], ["related", "Related"], ["duplicate_of", "Duplicate of"], ["duplicates", "Duplicated by"]] as const).map(([k, label]) => rel[k]?.length ? (
                  <div key={k} className="flex flex-wrap items-center gap-1.5" data-relation={k}><span className={cn("w-[86px] shrink-0 text-[12px]", k === "blocked_by" && rel[k].some((r) => !["done", "canceled", "duplicate"].includes(r.status)) ? "text-danger" : "text-dim")}>{label}</span>
                    {rel[k].map((r) => <RefChip key={r.id} r={r} onRemove={k === "duplicate_of" || k === "duplicates" ? undefined : () => work.link(issue.key, r.key, k, true).then(reload)} />)}</div>
                ) : null)}
              </div>
            </div>

            <div className="mt-5" data-runs>
              <div className="mb-1.5 text-[12px] font-medium text-fg">Runs</div>
              {(issue.run_list || []).length ? (
                <div className="overflow-hidden rounded-md border border-border">
                  {(issue.run_list || []).map((r) => {
                    const ready = r.state === "done" && !r.merged_at && !!r.branch;
                    return (
                      <div key={r.id} className="flex min-h-9 flex-wrap items-center gap-2 border-b border-border px-2.5 py-1 text-[12.5px] last:border-b-0" data-run={r.id}>
                        <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", r.merged_at ? "bg-success" : r.state === "done" ? "bg-accent" : r.state === "failed" ? "bg-danger" : ["abandoned"].includes(r.state) ? "bg-dim" : "bg-fg live-dot")} />
                        <button type="button" className="mono text-[11.5px] text-muted hover:text-fg hover:underline" onClick={() => openDetail(r.id)}>{r.id.slice(0, 8)}</button>
                        <span className="inline-flex items-center gap-1 text-fg"><AgentDot agent={r.agent} />{agentLabel(r.agent)}</span>
                        {r.specialist ? <span className="rounded-sm border border-border px-1 text-[11px] text-muted">{r.specialist}</span> : null}
                        <span className="text-muted">{r.merged_at ? "merged" : r.state === "done" ? "passed its check, not merged" : r.attention ? `needs you: ${r.attention}` : r.state}</span>
                        {r.diff_stat ? <span className="mono hidden text-[11px] text-dim lg:inline">{r.diff_stat.split("\n").pop()?.trim()}</span> : null}
                        <span className="flex-1" />
                        <span className="num text-[11px] text-dim">{ago(r.updated_at)}</span>
                        {r.kind === "session" && !["done", "failed", "abandoned"].includes(r.state) ? <Button size="xs" variant="ghost" onClick={() => { setPendingFocus(r.id); nav(`/p/${issue.project}`); }}>terminal</Button> : null}
                        {ready ? <Button size="xs" variant="ghost" onClick={() => openDetail(r.id, "diff")}>diff</Button> : null}
                        {ready ? <Button size="xs" variant="ghost" onClick={() => { setBack(r.id); setNote(""); }}><Undo2 className="h-3 w-3" />send back</Button> : null}
                        {ready ? <Button size="xs" variant="secondary" onClick={() => merge(r.id)} data-merge-run><GitMerge className="h-3 w-3" />merge</Button> : null}
                      </div>
                    );
                  })}
                </div>
              ) : <div className="rounded-md border border-dashed border-border px-3 py-2 text-[12px] text-dim">No agent has worked on this yet.</div>}
              {back ? (
                <div className="mt-2 flex items-center gap-2">
                  <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What to do differently" autoFocus className="h-7" onKeyDown={(e) => { if (e.key === "Enter") work.sendBack(back, note).then(() => { setBack(null); reload(); }).catch((er) => toast.error(String(er.message))); if (e.key === "Escape") setBack(null); }} />
                  <Button size="xs" variant="primary" onClick={() => work.sendBack(back, note).then(() => { setBack(null); reload(); }).catch((er) => toast.error(String(er.message)))}>Send back</Button>
                  <Button size="xs" variant="ghost" onClick={() => setBack(null)}>Cancel</Button>
                </div>
              ) : null}
            </div>

            <div className="mt-6" data-activity>
              <div className="mb-2 text-[12px] font-medium text-fg">Activity</div>
              <div className="grid gap-2">
                {events.map((e) => e.kind === "comment" ? (
                  <div key={e.id} className="rounded-md border border-border bg-surface px-3 py-2" data-comment>
                    <div className="mb-1 flex items-center gap-2 text-[12px] text-muted"><span className="font-medium text-fg">{who(e.actor)}</span><span className="num text-dim">{ago(e.ts)}</span></div>
                    <Markdown text={e.body || ""} />
                  </div>
                ) : (
                  <div key={e.id} className="flex items-baseline gap-2 px-1 text-[12px] text-muted" data-event={e.kind}><span className="text-fg">{who(e.actor)}</span><span className="min-w-0">{eventText(e)}</span><span className="num shrink-0 text-dim">{ago(e.ts)}</span></div>
                ))}
              </div>
              <div className="mt-3">
                <Textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={2} placeholder="Leave a comment. Agents working on this issue read the last few." data-comment-input
                  onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); say(); } }} />
                <div className="mt-1.5 flex items-center justify-end gap-2"><span className="text-meta"><kbd className="key">Ctrl+Enter</kbd></span><Button size="sm" variant="secondary" disabled={!comment.trim()} onClick={say} data-comment-submit>Comment</Button></div>
              </div>
            </div>
          </div>
        </div>
        {!compact ? <div className="px-3 py-4">{props}</div> : null}
      </div>
      <StartRunDialog issueKey={issue.key} project={issue.project} open={!!starting} onOpenChange={(o) => !o && setStarting(null)} initial={starting || undefined} onStarted={reload} />
      <ConfirmDialog open={del} onOpenChange={setDel} title={`Delete ${issue.key}?`} body="The issue, its comments and its relations go. Runs that worked on it stay, unlinked." confirmLabel="Delete" danger
        onConfirm={() => { work.remove(issue.key).then(() => { toast(`${issue.key} deleted`); if (onClose) onClose(); else nav(`/work/p/${issue.project}/issues`); }).catch((e) => toast.error(String(e.message))); }} />
    </div>
  );
}

export type { Issue };
