import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useStore } from "@/lib/store";
import type { Budget } from "@/lib/types";
import { STATUS_NAME, catalogApi, work, type Goal, type IssueStatus, type Specialist } from "@/lib/work";
import { BudgetFields, budgetOf, sayBudget, type BudgetText } from "../Budget";
import { Button } from "../ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "../ui/dialog";
import { Input, Label, Select, Switch, Textarea } from "../ui/fields";
import { PRIORITY_CHOICES, Pick, PriorityIcon, STATUS_CHOICES, StatusIcon, Ghost, useAgentChoices } from "./bits";

const NONE = "__none__";

/** New issue. Opened by `C` on the Work tab, from the command menu, or from "add sub-issue" on an issue. */
export function CreateIssueDialog() {
  const creating = useStore((s) => s.creating);
  const setCreating = useStore((s) => s.setCreating);
  const projects = useStore((s) => s.projects);
  const nav = useNavigate();
  const names = useMemo(() => Object.keys(projects), [projects]);
  const agents = useAgentChoices();
  const [project, setProject] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [status, setStatus] = useState<IssueStatus>("backlog");
  const [priority, setPriority] = useState(0);
  const [labels, setLabels] = useState("");
  const [delegate, setDelegate] = useState("none");
  const [goal, setGoal] = useState(NONE);
  const [acceptance, setAcceptance] = useState("");
  const [more, setMore] = useState(false);
  const [goals, setGoals] = useState<Goal[]>([]);
  const [busy, setBusy] = useState(false);
  const open = !!creating;

  useEffect(() => {
    if (!creating) return;
    setProject(creating.project && creating.project in projects ? creating.project : names[0] || "");
    setTitle(""); setDescription(""); setLabels(""); setAcceptance(""); setDelegate("none"); setPriority(0); setMore(false);
    setStatus((creating.status as IssueStatus) || "backlog");
    setGoal(creating.goal || NONE);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [creating]);
  useEffect(() => { if (open && project) work.goals(project).then(setGoals).catch(() => setGoals([])); }, [open, project]);

  const create = async (then: "close" | "open" | "again") => {
    if (!title.trim() || !project) return;
    setBusy(true);
    try {
      const made = await work.create({
        project, title, description, status, priority, labels: labels.split(",").map((x) => x.trim()).filter(Boolean),
        delegate: delegate === "none" ? null : delegate, goal: goal === NONE ? null : goal, parent: creating?.parent || null,
        acceptance: acceptance.trim() || null,
      });
      toast(`${made.key} created`, { action: { label: "Open", onClick: () => nav(`/work/issue/${made.key}`) } });
      if (then === "again") { setTitle(""); setDescription(""); } else setCreating(null);
      if (then === "open") nav(`/work/issue/${made.key}`);
    } catch (e) {
      toast.error(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && setCreating(null)}>
      <DialogContent data-create-issue onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); create(e.shiftKey ? "again" : "close"); } }}>
        <DialogHeader title={creating?.parent ? `New sub-issue of ${creating.parent}` : "New issue"}
          description="One piece of work that can be checked on its own. Agents pick up what is in Todo and not blocked; the backlog waits until you move it." />
        <DialogBody className="grid gap-3">
          <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="What should exist when this is done" autoFocus className="h-9 text-[14px] font-medium" data-issue-title />
          <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={5} placeholder="What done looks like, what is out of scope, anything the agent must know. Markdown." data-issue-description />
          <div className="flex flex-wrap items-center gap-1.5">
            {!creating?.parent ? (
              <span className="w-[150px]"><Select value={project} onChange={setProject} options={names.map((n) => ({ value: n, label: n }))} className="h-7 text-[12.5px]" /></span>
            ) : null}
            <Pick value={status} options={STATUS_CHOICES(["backlog", "todo", "in_progress"])} onPick={setStatus}>
              <Ghost className="border border-border" data-issue-status><StatusIcon status={status} />{STATUS_NAME[status]}</Ghost>
            </Pick>
            <Pick value={priority} options={PRIORITY_CHOICES} onPick={setPriority}>
              <Ghost className="border border-border"><PriorityIcon priority={priority} />{PRIORITY_CHOICES[priority].label}</Ghost>
            </Pick>
            <Pick value={delegate} options={agents} onPick={setDelegate} label="Hand it to">
              <Ghost className="border border-border">{delegate === "none" ? <span className="text-muted">no delegate</span> : agents.find((a) => a.value === delegate)?.label || delegate}</Ghost>
            </Pick>
            {goals.length ? (
              <Pick value={goal} options={[{ value: NONE, label: "No goal" }, ...goals.map((g) => ({ value: g.id, label: g.name }))]} onPick={setGoal}>
                <Ghost className="border border-border">{goal === NONE ? <span className="text-muted">no goal</span> : goals.find((g) => g.id === goal)?.name || "goal"}</Ghost>
              </Pick>
            ) : null}
            <Button size="xs" variant="ghost" onClick={() => setMore((v) => !v)}>{more ? "less" : "labels, acceptance"}</Button>
          </div>
          {more ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <div><Label hint="comma separated">Labels</Label><Input value={labels} onChange={(e) => setLabels(e.target.value)} placeholder="bug, backend" /></div>
              <div><Label hint="a shell command that exits 0 when it is done">Acceptance</Label><Input value={acceptance} onChange={(e) => setAcceptance(e.target.value)} placeholder="pytest tests/test_orders.py -q" className="mono" /></div>
            </div>
          ) : null}
        </DialogBody>
        <DialogFooter className="justify-between">
          <span className="text-meta"><kbd className="key">Ctrl+Enter</kbd> creates · <kbd className="key">Ctrl+Shift+Enter</kbd> creates and stays for another</span>
          <span className="flex items-center gap-2">
            <Button variant="ghost" onClick={() => setCreating(null)}>Cancel</Button>
            <Button variant="secondary" disabled={!title.trim() || busy} onClick={() => create("open")}>Create and open</Button>
            <Button variant="primary" disabled={!title.trim() || busy || !project} onClick={() => create("close")} data-create-issue-submit>Create issue</Button>
          </span>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Hand an issue to an agent: a headless task or a session in its own terminal, optionally as a specialist. */
export function StartRunDialog({ issueKey, project, open, onOpenChange, initial, onStarted }: {
  issueKey: string; project: string; open: boolean; onOpenChange: (o: boolean) => void;
  initial?: { agent?: string | null; specialist?: string | null; note?: string }; onStarted?: () => void;
}) {
  const agents = useAgentChoices();
  const setPendingFocus = useStore((s) => s.setPendingFocus);
  const nav = useNavigate();
  const [agent, setAgent] = useState("none");
  const [interactive, setInteractive] = useState(false);
  const [specialist, setSpecialist] = useState(NONE);
  const [note, setNote] = useState("");
  const [specs, setSpecs] = useState<Specialist[]>([]);
  const [targets, setTargets] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [budget, setBudget] = useState<BudgetText>({ turns: "", tokens: "" });
  const [usual, setUsual] = useState<Budget | null>(null);
  useEffect(() => {
    if (!open) return;
    setBudget({ turns: "", tokens: "" });
    api.projectSettings(project).then((s) => setUsual({ ...s.budget_default, ...s.budget })).catch(() => setUsual(null));
    setAgent(initial?.agent || "none");
    setSpecialist(initial?.specialist || NONE);
    setNote(initial?.note || "");
    setInteractive(false);
    catalogApi.specialists({ enabled: "true" }).then(setSpecs).catch(() => setSpecs([]));
    catalogApi.scope(project).then(setTargets).catch(() => setTargets([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, issueKey]);
  const spec = specs.find((s) => s.id === specialist);
  const scoped = !!spec?.scoped;
  const usualNow = { ...(usual || {}), ...(spec?.budget || {}) };  // a specialist's pack sets a closer budget than the project
  const start = async () => {
    const asked = budgetOf(budget);
    if (asked.error) { toast.error(asked.error); return; }
    setBusy(true);
    try {
      const r = await work.start(issueKey, { agent: agent === "none" ? null : agent, interactive: interactive || scoped, specialist: specialist === NONE ? "none" : specialist, note,
        budget: asked.budget.turns || asked.budget.tokens ? asked.budget : null });
      if (r.ok) {
        toast(`${issueKey} is with ${agent === "none" ? "the router's pick" : agent}`, r.kind === "session" && r.run ? { action: { label: "Open its terminal", onClick: () => { setPendingFocus(r.run!); nav(`/p/${project}`); } } } : undefined);
        onStarted?.();
        onOpenChange(false);
      } else toast.warning(r.note || "not started");
    } catch (e) {
      toast.error(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-start-run>
        <DialogHeader title={`Start work on ${issueKey}`} description="A run is one attempt by one agent. Its brief is the issue: title, text, acceptance and the latest comments. The issue follows the run: In progress while it works, In review when it passed its check." />
        <DialogBody className="grid gap-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <Label hint="the router picks when you name none">Agent</Label>
              <Select value={agent} onChange={setAgent} options={agents.map((a) => ({ value: a.value, label: String(a.value === "none" ? "Router's pick" : a.value), hint: a.hint }))} />
            </div>
            <div>
              <Label hint={specs.length ? "from the packs that are on" : "turn a pack on under Control → Catalog"}>Specialist</Label>
              <Select value={specialist} onChange={setSpecialist} options={[{ value: NONE, label: "None" }, ...specs.map((s) => ({ value: s.id, label: s.title, hint: s.pack }))]} />
            </div>
          </div>
          {spec ? <div className="rounded-md border border-border bg-surface-2 px-3 py-2 text-[12px] leading-[18px] text-muted">{spec.summary || spec.description}{spec.skills.length ? <span className="text-dim"> · skills: {spec.skills.join(", ")}</span> : null}</div> : null}
          {scoped ? (
            <div className="rounded-md border border-accent/50 bg-surface-2 px-3 py-2 text-[12px] leading-[18px] text-fg" data-scope-note>
              This specialist tests a running system. It runs as a session in which every action waits for your approval, and only against this project's declared targets:{" "}
              {targets.length ? <span className="mono">{targets.join(", ")}</span> : <span className="text-danger">none declared yet (set them in the project's settings on the Control tab)</span>}.
              Anything that names another host is refused before it reaches you.
            </div>
          ) : (
            <Switch checked={interactive} onChange={setInteractive} label="In its own terminal (a session you can watch and steer) instead of a headless task" />
          )}
          <div><Label hint="added to the brief">Note for this run</Label><Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder="Anything this attempt should do differently" /></div>
          <div data-run-budget>
            <BudgetFields value={budget} onChange={setBudget} placeholder={usualNow} />
            <div className="mt-1 text-[11.5px] leading-4 text-dim">The budget of this run. At it the run stops and asks you for more{sayBudget(usualNow) ? `; left empty it gets the usual ${sayBudget(usualNow)}` : "; left empty it has none"}.</div>
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={busy || (scoped && !targets.length)} onClick={start} data-start-run-submit>{scoped ? "Approve and start" : "Start"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
