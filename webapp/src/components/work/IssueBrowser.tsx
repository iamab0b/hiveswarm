import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { askText } from "@/lib/ask";
import { Columns3, List, ListFilter, Plus, SlidersHorizontal, Star, X } from "lucide-react";
import { useStore } from "@/lib/store";
import { agentLabel, cn } from "@/lib/utils";
import { BOARD_STATUSES, PRIORITY_NAME, STATUSES, STATUS_NAME, ago, useWork, work, type Issue, type IssueStatus, type SavedView } from "@/lib/work";
import { EmptyState } from "../bits";
import { Button } from "../ui/button";
import { Input, Tip } from "../ui/fields";
import { Delegate, Ghost, IssueKey, LabelChip, PRIORITY_CHOICES, Pick, PriorityIcon, ProgressBar, STATUS_CHOICES, StatusIcon, typingNow, useAgentChoices } from "./bits";

export interface Display { layout: "list" | "board"; group: "status" | "priority" | "delegate" | "goal" | "label" | "project" | "none"; lanes: "none" | "priority" | "delegate" | "project"; order: "priority" | "updated" | "created" | "manual"; closed: boolean; sub: boolean }
export const DEFAULT_DISPLAY: Display = { layout: "list", group: "status", lanes: "none", order: "priority", closed: false, sub: true };
export interface Filters { status?: string; priority?: string; label?: string; delegate?: string; q?: string; goal?: string; wave?: string }

function loadDisplay(key: string, base?: Partial<Display>): Display {
  try {
    return { ...DEFAULT_DISPLAY, ...base, ...(JSON.parse(localStorage.getItem(`hm.work.${key}`) || "{}") as Partial<Display>) };
  } catch {
    return { ...DEFAULT_DISPLAY, ...base };
  }
}

const GROUP_NAME: Record<Display["group"], string> = { status: "Status", priority: "Priority", delegate: "Delegate", goal: "Goal", label: "Label", project: "Project", none: "No grouping" };
const ORDER_NAME: Record<Display["order"], string> = { priority: "Priority", updated: "Last updated", created: "Newest", manual: "Manual" };

function groupKey(i: Issue, by: Display["group"] | Display["lanes"]): string {
  if (by === "status") return i.status;
  if (by === "priority") return String(i.priority);
  if (by === "delegate") return i.delegate || i.claimed_by || "";
  if (by === "goal") return i.goal_id || "";
  if (by === "label") return i.labels[0] || "";
  if (by === "project") return i.project;
  return "";
}

/** One issue as a line of a list. */
export function IssueRow({ issue, selected, onSelect, onOpen, showProject, compact, trailing, onChanged }: {
  issue: Issue; selected?: boolean; onSelect?: () => void; onOpen: () => void; showProject?: boolean; compact?: boolean; trailing?: React.ReactNode; onChanged?: () => void;
}) {
  const [menu, setMenu] = useState<"status" | "priority" | "delegate" | null>(null);
  const agents = useAgentChoices();
  const ref = useRef<HTMLDivElement>(null);
  const change = (ch: Record<string, unknown>) => work.update(issue.key, ch).then(() => onChanged?.()).catch((e) => toast.error(String(e.message)));
  useEffect(() => {
    if (!selected) return;
    ref.current?.scrollIntoView({ block: "nearest" });
    const onKey = (e: Event) => setMenu((e as CustomEvent).detail as "status" | "priority" | "delegate");
    window.addEventListener("hm:issue-menu", onKey);
    return () => window.removeEventListener("hm:issue-menu", onKey);
  }, [selected]);
  const run = issue.runs?.last;
  return (
    <div ref={ref} data-issue-row={issue.key} data-selected={selected ? "true" : "false"} onMouseEnter={onSelect}
      className={cn("group flex h-9 cursor-default items-center gap-2 border-b border-border px-3 text-[13px]", selected ? "bg-surface-2" : "bg-surface")}
      onClick={(e) => { if (!(e.target as HTMLElement).closest("button")) onOpen(); }}>
      <Pick value={issue.priority} options={PRIORITY_CHOICES} onPick={(p) => change({ priority: p })} open={menu === "priority"} onOpenChange={(o) => setMenu(o ? "priority" : null)}>
        <button type="button" aria-label="priority" className="flex h-6 w-5 shrink-0 items-center justify-center rounded-sm hover:bg-surface-3"><PriorityIcon priority={issue.priority} /></button>
      </Pick>
      <IssueKey k={issue.key} className="w-[62px]" />
      <Pick value={issue.status} options={STATUS_CHOICES(issue.status === "triage" ? STATUSES : STATUSES.filter((s) => s !== "triage"))} onPick={(s) => change({ status: s })} open={menu === "status"} onOpenChange={(o) => setMenu(o ? "status" : null)}>
        <button type="button" aria-label="status" className="flex h-6 w-5 shrink-0 items-center justify-center rounded-sm hover:bg-surface-3"><StatusIcon status={issue.status} /></button>
      </Pick>
      <span className={cn("min-w-0 flex-1 truncate", issue.status === "canceled" || issue.status === "duplicate" ? "text-dim line-through" : "text-fg")}>{issue.title}</span>
      {issue.blocked ? <span className="shrink-0 text-[11px] text-danger" title={`blocked by ${issue.blocked_by.map((b) => b.key).join(", ")}`}>blocked</span> : null}
      {issue.sub?.total ? <ProgressBar done={issue.sub.done} total={issue.sub.total} className="hidden shrink-0 lg:inline-flex" /> : null}
      {run && ["running", "claimed", "verifying", "assigned", "classified", "pending", "classifying"].includes(run.state) ? <span className="flex shrink-0 items-center gap-1 text-[11px] text-muted"><span className="h-1.5 w-1.5 rounded-full bg-fg live-dot" />{run.state === "verifying" ? "verifying" : "at work"}</span> : null}
      {!compact ? <span className="hidden shrink-0 items-center gap-1 xl:flex">{issue.labels.slice(0, 3).map((l) => <LabelChip key={l} name={l} />)}</span> : null}
      {showProject ? <span className="shrink-0 text-[11.5px] text-dim">{issue.project}</span> : null}
      <Pick value={issue.delegate || "none"} options={agents} onPick={(a) => change({ delegate: a })} open={menu === "delegate"} onOpenChange={(o) => setMenu(o ? "delegate" : null)} align="end" label="Hand it to">
        <button type="button" aria-label="delegate" className="flex h-6 shrink-0 items-center rounded-sm px-1 hover:bg-surface-3">{issue.delegate || issue.claimed_by ? <Delegate issue={issue} /> : <span className="text-[11.5px] text-dim opacity-0 group-hover:opacity-100">delegate</span>}</button>
      </Pick>
      <span className="num w-8 shrink-0 text-right text-[11px] text-dim">{ago(issue.updated_at)}</span>
      {trailing}
    </div>
  );
}

function Card({ issue, onOpen, selected }: { issue: Issue; onOpen: () => void; selected: boolean }) {
  return (
    <div draggable data-issue-card={issue.key} data-selected={selected ? "true" : "false"}
      onDragStart={(e) => { e.dataTransfer.setData("text/issue", issue.key); e.dataTransfer.effectAllowed = "move"; }}
      onClick={onOpen}
      className={cn("cursor-default rounded-md border bg-surface px-2.5 py-2 text-[12.5px] shadow-[var(--shadow-card)] hover:border-border-strong", selected ? "border-border-strong" : "border-border")}>
      <div className="flex items-center gap-1.5"><IssueKey k={issue.key} /><span className="flex-1" />{issue.blocked ? <span className="text-[11px] text-danger">blocked</span> : null}<PriorityIcon priority={issue.priority} /></div>
      <div className="mt-1 line-clamp-2 leading-[18px] text-fg">{issue.title}</div>
      <div className="mt-1.5 flex flex-wrap items-center gap-1">
        {issue.labels.slice(0, 2).map((l) => <LabelChip key={l} name={l} />)}
        <span className="flex-1" />
        {issue.sub?.total ? <span className="num text-[11px] text-dim">{issue.sub.done}/{issue.sub.total}</span> : null}
        <Delegate issue={issue} />
      </div>
    </div>
  );
}

/**
 * A set of issues as a list or a board, with what Linear and Plane call display options: how it is grouped and
 * ordered, which filters apply, whether closed ones show. `base` is what the page fixes (a project, a goal, a wave);
 * everything else is yours and is remembered per page. A set you filtered can be saved as a view.
 */
export function IssueBrowser({ base, storageKey, title, subtitle, showProject, view, right, initialDisplay, initialFilters }: {
  base: Record<string, string | undefined>; storageKey: string; title: React.ReactNode; subtitle?: React.ReactNode; showProject?: boolean;
  view?: SavedView | null; right?: React.ReactNode; initialDisplay?: Partial<Display>; initialFilters?: Filters;
}) {
  const nav = useNavigate();
  const setPeek = useStore((s) => s.setPeek);
  const peek = useStore((s) => s.peek);
  const setCreating = useStore((s) => s.setCreating);
  const agents = useStore((s) => s.agents);
  const [display, setDisplayState] = useState<Display>(() => loadDisplay(storageKey, initialDisplay));
  const [filters, setFilters] = useState<Filters>(initialFilters || {});
  const [sel, setSel] = useState(0);
  const [showFilter, setShowFilter] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  useEffect(() => { setDisplayState(loadDisplay(storageKey, initialDisplay)); setFilters(initialFilters || {}); setSel(0); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [storageKey]);
  const setDisplay = (patch: Partial<Display>) => setDisplayState((d) => {
    const n = { ...d, ...patch };
    try { localStorage.setItem(`hm.work.${storageKey}`, JSON.stringify(n)); } catch { /* no storage */ }
    return n;
  });
  const baseKey = JSON.stringify(base);
  const { data, reload, loading } = useWork(() => work.issues({ ...base, sort: display.order, ...(display.closed || base.status ? {} : { open: "1" }) }), [baseKey, display.order, display.closed]);
  const { data: goals } = useWork(() => (base.project ? work.goals(base.project) : Promise.resolve([])), [base.project]);
  const goalName = useCallback((id: string) => (goals || []).find((g) => g.id === id)?.name || "Goal", [goals]);

  const issues = useMemo(() => {
    let list = data || [];
    if (!display.sub) list = list.filter((i) => !i.parent_id);
    if (filters.status) list = list.filter((i) => filters.status!.split(",").includes(i.status));
    if (filters.priority) list = list.filter((i) => filters.priority!.split(",").includes(String(i.priority)));
    if (filters.label) list = list.filter((i) => i.labels.includes(filters.label!));
    if (filters.delegate) list = list.filter((i) => (i.delegate || i.claimed_by || "") === (filters.delegate === "none" ? "" : filters.delegate));
    if (filters.goal) list = list.filter((i) => i.goal_id === filters.goal);
    if (filters.q) {
      const q = filters.q.toLowerCase();
      list = list.filter((i) => `${i.key} ${i.title}`.toLowerCase().includes(q));
    }
    return list;
  }, [data, filters, display.sub]);

  const groups = useMemo(() => {
    const by = display.layout === "board" ? "status" : display.group;
    const order: string[] = by === "status" ? (display.layout === "board" ? BOARD_STATUSES.concat(display.closed ? ["canceled", "duplicate"] as IssueStatus[] : []) : ["in_review", "in_progress", "todo", "backlog", "triage", "done", "canceled", "duplicate"])
      : by === "priority" ? ["1", "2", "3", "4", "0"] : [];
    const map = new Map<string, Issue[]>();
    if (display.layout === "board") for (const s of order) map.set(s, []);
    for (const i of issues) {
      const k = groupKey(i, by);
      if (!map.has(k)) map.set(k, []);
      map.get(k)!.push(i);
    }
    const keys = Array.from(map.keys()).sort((a, b) => {
      const ia = order.indexOf(a), ib = order.indexOf(b);
      if (ia >= 0 || ib >= 0) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      return a === "" ? 1 : b === "" ? -1 : a.localeCompare(b);
    });
    const name = (k: string) => by === "status" ? STATUS_NAME[k as IssueStatus] : by === "priority" ? PRIORITY_NAME[Number(k)] : by === "delegate" ? (k ? agentLabel(k) : "No delegate")
      : by === "goal" ? (k ? goalName(k) : "No goal") : by === "label" ? (k || "No label") : by === "project" ? k : "";
    return keys.map((k) => ({ key: k, name: name(k), issues: map.get(k)!, by }));
  }, [issues, display.group, display.layout, display.closed, goalName]);

  const flat = useMemo(() => groups.flatMap((g) => g.issues), [groups]);
  const selected = flat[Math.min(sel, flat.length - 1)];
  const open = useCallback((i: Issue) => nav(`/work/issue/${i.key}`), [nav]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingNow(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key;
      if (k === "j" || k === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(flat.length - 1, s + 1)); }
      else if (k === "k" || k === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
      else if (k === "Enter" && selected) { e.preventDefault(); open(selected); }
      else if (k === " " && selected) { e.preventDefault(); setPeek(peek === selected.key ? null : selected.key); }
      else if (k === "Escape" && peek) { e.preventDefault(); setPeek(null); }
      else if (k === "/") { e.preventDefault(); setShowFilter(true); requestAnimationFrame(() => searchRef.current?.focus()); }
      else if (k === "s" && selected) { e.preventDefault(); window.dispatchEvent(new CustomEvent("hm:issue-menu", { detail: "status" })); }
      else if (k === "p" && selected) { e.preventDefault(); window.dispatchEvent(new CustomEvent("hm:issue-menu", { detail: "priority" })); }
      else if (k === "a" && selected) { e.preventDefault(); window.dispatchEvent(new CustomEvent("hm:issue-menu", { detail: "delegate" })); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [flat.length, selected, open, setPeek, peek]);
  // while a peek is open it follows the selection
  useEffect(() => { if (peek && selected && peek !== selected.key) setPeek(selected.key); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [selected?.key]);

  const labels = useMemo(() => Array.from(new Set((data || []).flatMap((i) => i.labels))).sort(), [data]);
  const delegates = useMemo(() => Array.from(new Set((data || []).map((i) => i.delegate || i.claimed_by || "").filter(Boolean))).sort(), [data]);
  const active = Object.entries(filters).filter(([, v]) => v);
  const saveView = async () => {
    const name = await askText({ title: view ? "Save this view" : "Save these filters as a view", label: "Name", initial: view?.name || "" });
    if (!name) return;
    try {
      const v = await work.saveView({ id: view?.id, name, project: base.project || null, filters: { ...base, ...filters, project: undefined }, display, starred: view?.starred ?? true, subscribed: view?.subscribed ?? false });
      toast(`View ${v.name} saved`);
      nav(`/work/views/${v.id}`);
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const drop = (status: string, lane?: { by: Display["lanes"]; key: string }) => (e: React.DragEvent) => {
    const key = e.dataTransfer.getData("text/issue");
    if (!key) return;
    e.preventDefault();
    const ch: Record<string, unknown> = { status };
    if (lane?.by === "priority") ch.priority = Number(lane.key);
    if (lane?.by === "delegate") ch.delegate = lane.key || "none";
    work.update(key, ch).then(reload).catch((err) => toast.error(String(err.message)));
  };
  const laneKeys = useMemo(() => {
    if (display.layout !== "board" || display.lanes === "none") return [""];
    const ks = Array.from(new Set(issues.map((i) => groupKey(i, display.lanes))));
    return display.lanes === "priority" ? ["1", "2", "3", "4", "0"].filter((k) => ks.includes(k)) : ks.sort((a, b) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
  }, [issues, display.layout, display.lanes]);
  const laneName = (k: string) => display.lanes === "priority" ? PRIORITY_NAME[Number(k)] : display.lanes === "delegate" ? (k ? agentLabel(k) : "No delegate") : k;
  void agents;

  return (
    <div className="flex h-full min-h-0 flex-col" data-issue-browser={storageKey}>
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-fg">{title}<span className="num font-normal text-dim">{issues.length}</span></div>
        </div>
        {subtitle ? <div className="hidden min-w-0 truncate text-[12px] text-muted lg:block">{subtitle}</div> : null}
        <span className="flex-1" />
        {right}
        <Tip label="Filter · /"><Button size="sm" variant={showFilter || active.length ? "secondary" : "ghost"} onClick={() => setShowFilter((v) => !v)} data-filter-toggle><ListFilter className="h-3.5 w-3.5" />Filter{active.length ? <span className="num text-dim">{active.length}</span> : null}</Button></Tip>
        <Pick value={display.layout === "board" ? "status" : display.group} options={(Object.keys(GROUP_NAME) as Display["group"][]).filter((g) => showProject || g !== "project").map((g) => ({ value: g, label: GROUP_NAME[g] }))} onPick={(g) => setDisplay({ group: g })} label="Group by" align="end">
          <Button size="sm" variant="ghost" disabled={display.layout === "board"}><SlidersHorizontal className="h-3.5 w-3.5" />{display.layout === "board" ? "Status" : GROUP_NAME[display.group]}</Button>
        </Pick>
        {display.layout === "board" ? (
          <Pick value={display.lanes} options={[{ value: "none", label: "No swimlanes" }, { value: "priority", label: "Priority" }, { value: "delegate", label: "Delegate" }, ...(showProject ? [{ value: "project" as const, label: "Project" }] : [])]} onPick={(l) => setDisplay({ lanes: l as Display["lanes"] })} label="Swimlanes" align="end">
            <Button size="sm" variant="ghost" data-lanes>{display.lanes === "none" ? "Swimlanes" : `Lanes: ${display.lanes}`}</Button>
          </Pick>
        ) : null}
        <Pick value={display.order} options={(Object.keys(ORDER_NAME) as Display["order"][]).map((o) => ({ value: o, label: ORDER_NAME[o] }))} onPick={(o) => setDisplay({ order: o })} label="Order by" align="end">
          <Button size="sm" variant="ghost">{ORDER_NAME[display.order]}</Button>
        </Pick>
        <Pick value={undefined as unknown as string} options={[{ value: "closed", label: display.closed ? "Hide closed issues" : "Show closed issues" }, { value: "sub", label: display.sub ? "Hide sub-issues" : "Show sub-issues" }, { value: "save", label: view ? "Save changes to this view" : "Save as a view…" }]}
          onPick={(v) => (v === "closed" ? setDisplay({ closed: !display.closed }) : v === "sub" ? setDisplay({ sub: !display.sub }) : saveView())} align="end">
          <Button size="sm" variant="ghost" aria-label="more display options" data-display-more><Star className="h-3.5 w-3.5" /></Button>
        </Pick>
        <div className="flex items-center rounded-md border border-border p-0.5">
          <button type="button" aria-label="list" data-layout="list" onClick={() => setDisplay({ layout: "list" })} className={cn("flex h-6 w-7 items-center justify-center rounded-sm", display.layout === "list" ? "bg-surface-2 text-fg" : "text-dim hover:text-fg")}><List className="h-3.5 w-3.5" /></button>
          <button type="button" aria-label="board" data-layout="board" onClick={() => setDisplay({ layout: "board" })} className={cn("flex h-6 w-7 items-center justify-center rounded-sm", display.layout === "board" ? "bg-surface-2 text-fg" : "text-dim hover:text-fg")}><Columns3 className="h-3.5 w-3.5" /></button>
        </div>
        <Button size="sm" variant="primary" onClick={() => setCreating({ project: base.project, goal: base.goal })} kbd="C" data-new-issue><Plus className="h-3.5 w-3.5" />New issue</Button>
      </div>
      {showFilter || active.length ? (
        <div className="flex min-h-10 shrink-0 flex-wrap items-center gap-1.5 border-b border-border bg-surface px-4 py-1.5" data-filter-bar>
          <Input ref={searchRef} value={filters.q || ""} onChange={(e) => setFilters({ ...filters, q: e.target.value })} placeholder="title or key" className="h-7 w-[200px] text-[12.5px]"
            onKeyDown={(e) => { if (e.key === "Escape") { (e.target as HTMLInputElement).blur(); if (!filters.q) setShowFilter(false); } }} data-filter-q />
          <Pick value={filters.status} options={STATUS_CHOICES(STATUSES)} onPick={(s) => setFilters({ ...filters, status: filters.status === s ? undefined : s })} label="Status">
            <Ghost className="border border-border">{filters.status ? <><StatusIcon status={filters.status as IssueStatus} />{STATUS_NAME[filters.status as IssueStatus]}</> : <span className="text-muted">status</span>}</Ghost>
          </Pick>
          <Pick value={filters.priority ? Number(filters.priority) : undefined} options={PRIORITY_CHOICES} onPick={(p) => setFilters({ ...filters, priority: filters.priority === String(p) ? undefined : String(p) })} label="Priority">
            <Ghost className="border border-border">{filters.priority ? <><PriorityIcon priority={Number(filters.priority)} />{PRIORITY_NAME[Number(filters.priority)]}</> : <span className="text-muted">priority</span>}</Ghost>
          </Pick>
          {labels.length ? (
            <Pick value={filters.label} options={labels.map((l) => ({ value: l, label: l }))} onPick={(l) => setFilters({ ...filters, label: filters.label === l ? undefined : l })} label="Label">
              <Ghost className="border border-border">{filters.label ? <LabelChip name={filters.label} className="border-0 px-0" /> : <span className="text-muted">label</span>}</Ghost>
            </Pick>
          ) : null}
          {delegates.length ? (
            <Pick value={filters.delegate} options={[{ value: "none", label: "No delegate" }, ...delegates.map((d) => ({ value: d, label: agentLabel(d) }))]} onPick={(d) => setFilters({ ...filters, delegate: filters.delegate === d ? undefined : d })} label="Delegate">
              <Ghost className="border border-border">{filters.delegate ? agentLabel(filters.delegate) : <span className="text-muted">delegate</span>}</Ghost>
            </Pick>
          ) : null}
          {(goals || []).length && !base.goal ? (
            <Pick value={filters.goal} options={(goals || []).map((g) => ({ value: g.id, label: g.name }))} onPick={(g) => setFilters({ ...filters, goal: filters.goal === g ? undefined : g })} label="Goal">
              <Ghost className="border border-border">{filters.goal ? goalName(filters.goal) : <span className="text-muted">goal</span>}</Ghost>
            </Pick>
          ) : null}
          {active.length ? <Button size="xs" variant="ghost" onClick={() => setFilters({})}><X className="h-3 w-3" />clear</Button> : null}
          {active.length ? <Button size="xs" variant="ghost" onClick={saveView} data-save-view>save as a view</Button> : null}
        </div>
      ) : null}
      {display.layout === "list" ? (
        <div className="min-h-0 flex-1 overflow-y-auto" data-issue-list>
          {groups.map((g) => (
            <div key={g.key} data-group={g.key}>
              {g.by !== "none" ? (
                <div className="sticky top-0 z-[1] flex h-8 items-center gap-2 border-b border-border bg-surface-2 px-3 text-[12px] font-medium text-fg">
                  {g.by === "status" ? <StatusIcon status={g.key as IssueStatus} /> : g.by === "priority" ? <PriorityIcon priority={Number(g.key)} /> : null}
                  {g.name}<span className="num font-normal text-dim">{g.issues.length}</span>
                  <span className="flex-1" />
                  <button type="button" aria-label={`new issue in ${g.name}`} className="flex h-6 w-6 items-center justify-center rounded-sm text-dim hover:bg-surface-3 hover:text-fg"
                    onClick={() => setCreating({ project: base.project, goal: base.goal, status: g.by === "status" && ["backlog", "todo", "in_progress"].includes(g.key) ? g.key : undefined })}><Plus className="h-3.5 w-3.5" /></button>
                </div>
              ) : null}
              {g.issues.map((i) => <IssueRow key={i.id} issue={i} selected={selected?.id === i.id} onSelect={() => setSel(flat.indexOf(i))} onOpen={() => open(i)} showProject={showProject} onChanged={reload} />)}
            </div>
          ))}
          {!flat.length && !loading ? (
            <EmptyState title={active.length ? "No issue matches these filters" : "No issues here yet"}
              hint={active.length ? undefined : "Agents file issues as they plan and as they find things; a task enqueued without one gets its own. Or create one yourself."}
              action={<Button size="sm" variant="secondary" onClick={() => (active.length ? setFilters({}) : setCreating({ project: base.project }))}>{active.length ? "Clear filters" : "New issue"}</Button>} />
          ) : null}
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto bg-bg p-3" data-issue-board>
          {laneKeys.map((lk) => (
            <div key={lk || "all"} data-lane={lk}>
              {display.lanes !== "none" ? <div className="mb-1.5 mt-1 flex items-center gap-2 px-1 text-[12px] font-medium text-fg">{display.lanes === "priority" ? <PriorityIcon priority={Number(lk)} /> : null}{laneName(lk)}</div> : null}
              <div className="mb-3 flex gap-3">
                {groups.map((g) => {
                  const cards = g.issues.filter((i) => display.lanes === "none" || groupKey(i, display.lanes) === lk);
                  return (
                    <div key={g.key} data-column={g.key} className="flex w-[272px] shrink-0 flex-col rounded-lg bg-surface-2/60"
                      onDragOver={(e) => { if (e.dataTransfer.types.includes("text/issue")) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } }}
                      onDrop={drop(g.key, display.lanes !== "none" ? { by: display.lanes, key: lk } : undefined)}>
                      <div className="flex h-8 items-center gap-2 px-2.5 text-[12px] font-medium text-fg">
                        <StatusIcon status={g.key as IssueStatus} />{g.name}<span className="num font-normal text-dim">{cards.length}</span><span className="flex-1" />
                        {["backlog", "todo", "in_progress"].includes(g.key) ? <button type="button" aria-label={`new issue in ${g.name}`} className="flex h-6 w-6 items-center justify-center rounded-sm text-dim hover:bg-surface-3 hover:text-fg" onClick={() => setCreating({ project: base.project, goal: base.goal, status: g.key })}><Plus className="h-3.5 w-3.5" /></button> : null}
                      </div>
                      <div className="grid min-h-[48px] content-start gap-1.5 px-1.5 pb-1.5">
                        {cards.map((i) => <Card key={i.id} issue={i} onOpen={() => open(i)} selected={selected?.id === i.id} />)}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
