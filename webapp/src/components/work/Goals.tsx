import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { askConfirm, askText } from "@/lib/ask";
import { Plus } from "lucide-react";
import { useStore } from "@/lib/store";
import { agentLabel, cn } from "@/lib/utils";
import { ago, useWork, work, type Goal } from "@/lib/work";
import { EmptyState } from "../bits";
import { Button } from "../ui/button";
import { Card } from "../ui/card";
import { ProgressGraph } from "./ProgressGraph";
import { Input, Select, Textarea } from "../ui/fields";
import { Markdown } from "../ui/markdown";
import { Ghost, HEALTH_NAME, Health, Pick, ProgressBar } from "./bits";
import { IssueBrowser } from "./IssueBrowser";

const STATUS = ["planned", "started", "paused", "completed", "canceled"];

/** A project's goals: bodies of work larger than one issue, each with a brief, milestones and where it stands. */
export function GoalsPage() {
  const { project = "" } = useParams();
  const nav = useNavigate();
  const { data, reload } = useWork(() => work.goals(project), [project]);
  const [name, setName] = useState("");
  const add = async () => {
    if (!name.trim()) return;
    try {
      const g = await work.createGoal({ project, name });
      setName("");
      reload();
      nav(`/work/goals/${g.id}`);
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <div className="h-full overflow-y-auto" data-goals>
      <div className="mx-auto max-w-[980px] px-6 py-5">
        <div className="mb-4 flex items-end gap-3">
          <div className="min-w-0 flex-1"><div className="text-title">Goals <span className="num text-[13px] font-normal text-dim">{project}</span></div>
            <div className="text-[12px] text-muted">A goal holds the brief, the milestones and the status updates for a body of work; its issues carry the work itself.</div></div>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="New goal" className="w-[240px]" onKeyDown={(e) => { if (e.key === "Enter") add(); }} data-goal-name />
          <Button variant="primary" disabled={!name.trim()} onClick={add}><Plus className="h-3.5 w-3.5" />Create</Button>
        </div>
        {(data || []).length ? (
          <Card className="divide-y divide-border overflow-hidden">
            {(data || []).map((g) => (
              <Link key={g.id} to={`/work/goals/${g.id}`} className="flex min-h-12 items-center gap-3 px-4 py-2 hover:bg-surface-2" data-goal-row={g.name}>
                <div className="min-w-0 flex-1"><div className="truncate text-[13px] font-medium text-fg">{g.name}</div>{g.summary ? <div className="truncate text-[12px] text-muted">{g.summary}</div> : null}</div>
                <span className="w-[80px] shrink-0 text-[12px] capitalize text-muted">{g.status}</span>
                <Health health={g.health} className="w-[90px] shrink-0" />
                <ProgressBar done={g.progress.done} total={g.progress.total} className="shrink-0" />
                <span className="w-[86px] shrink-0 text-right text-[12px] text-dim">{g.target_date || ""}</span>
              </Link>
            ))}
          </Card>
        ) : <Card><EmptyState className="min-h-[140px]" title="No goals yet" hint="The lead creates one when a brief is bigger than a handful of issues; the product-team specialists start from one. Or name one above." /></Card>}
      </div>
    </div>
  );
}

export function GoalPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { data: g, reload, error } = useWork(() => work.goal(id), [id]);
  const setWorkProject = useStore((s) => s.setWorkProject);
  useEffect(() => { if (g) setWorkProject(g.project); }, [g?.project, setWorkProject]);  // eslint-disable-line react-hooks/exhaustive-deps
  const [editing, setEditing] = useState(false);
  const [brief, setBrief] = useState("");
  const [update, setUpdate] = useState("");
  const [health, setHealth] = useState("on_track");
  const [tab, setTab] = useState<"overview" | "issues">("overview");
  if (error) return <div className="p-6 text-[13px] text-muted">{error}</div>;
  if (!g) return <div className="p-6 text-[12px] text-dim">loading</div>;
  const change = (ch: Record<string, unknown>) => work.updateGoal(g.id, ch).then(reload).catch((e) => toast.error(String(e.message)));
  const post = async () => {
    try {
      await work.postGoalUpdate(g.id, update, health);
      setUpdate("");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const ask = (title: string, cur: string, optional = false) => askText({ title, initial: cur, optional });
  return (
    <div className="flex h-full min-h-0 flex-col" data-goal={g.name}>
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-4">
        <Link to={`/work/p/${g.project}/goals`} className="text-[12px] text-muted hover:text-fg">{g.project} goals</Link><span className="text-dim">/</span>
        <span className="truncate text-[13px] font-semibold text-fg">{g.name}</span>
        <span className="flex-1" />
        {(["overview", "issues"] as const).map((t) => <button key={t} type="button" onClick={() => setTab(t)} data-goal-tab={t} className={cn("h-7 rounded-md px-2 text-[12px] capitalize", tab === t ? "bg-surface-2 text-fg" : "text-muted hover:text-fg")}>{t}{t === "issues" ? <span className="num ml-1 text-dim">{g.progress.total}</span> : null}</button>)}
        <Button size="sm" variant="ghost" className="hover:text-danger" onClick={() => askConfirm({ title: `Delete the goal ${g.name}?`, body: "Its issues stay.", action: "Delete", danger: true }).then((yes) => { if (yes) work.removeGoal(g.id).then(() => nav(`/work/p/${g.project}/goals`)); })}>delete</Button>
      </div>
      {tab === "issues" ? (
        <div className="min-h-0 flex-1"><IssueBrowser base={{ project: g.project, goal: g.id }} storageKey={`goal.${g.id}`} title={g.name} initialDisplay={{ closed: true }} /></div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto grid max-w-[1080px] gap-8 px-6 py-5 lg:grid-cols-[minmax(0,1fr)_300px]">
            <div className="min-w-0">
              <button type="button" className="text-left text-[20px] font-semibold tracking-tight text-fg" onClick={() => ask("Name of the goal", g.name).then((v) => { if (v) change({ name: v }); })}>{g.name}</button>
              <button type="button" className="mt-1 block text-left text-[13px] text-muted hover:text-fg" onClick={() => ask("One line on what this goal is", g.summary, true).then((v) => { if (v !== null) change({ summary: v }); })}>{g.summary || "Add a one-line summary…"}</button>
              <div className="mt-5 mb-1.5 text-[12px] font-medium text-fg">Progress</div>
              <ProgressGraph goalId={g.id} stamp={`${g.progress.total}.${g.progress.started}.${g.progress.done}.${g.target_date || ""}.${g.status}`} />
              <div className="mt-6 text-[12px] font-medium text-fg">Brief</div>
              {editing ? (
                <div className="mt-1.5"><Textarea value={brief} onChange={(e) => setBrief(e.target.value)} rows={12} autoFocus className="font-mono text-[12.5px]" data-goal-brief-edit />
                  <div className="mt-2 flex gap-2"><Button size="sm" variant="primary" onClick={() => { change({ description: brief }); setEditing(false); }}>Save</Button><Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button></div></div>
              ) : (
                <div className="mt-1.5 rounded-md border border-border px-3 py-2" onDoubleClick={() => { setBrief(g.description); setEditing(true); }} data-goal-brief>
                  {g.description ? <Markdown text={g.description} /> : <span className="text-[12.5px] text-dim">What this is and why, and what is out of scope. Agents read it before they plan.</span>}
                  <div><button type="button" className="mt-1 text-[11.5px] text-dim hover:text-fg" onClick={() => { setBrief(g.description); setEditing(true); }}>edit</button></div>
                </div>
              )}
              <div className="mt-6 text-[12px] font-medium text-fg">Updates</div>
              <div className="mt-1.5 flex items-start gap-2">
                <span className="w-[130px] shrink-0"><Select value={health} onChange={setHealth} options={Object.entries(HEALTH_NAME).map(([value, label]) => ({ value, label }))} className="h-8" /></span>
                <Textarea value={update} onChange={(e) => setUpdate(e.target.value)} rows={2} placeholder="Where it stands and what is next" data-goal-update />
                <Button variant="secondary" disabled={!update.trim()} onClick={post}>Post</Button>
              </div>
              <div className="mt-3 grid gap-2">
                {(g.updates || []).map((u) => (
                  <div key={u.id} className="rounded-md border border-border px-3 py-2" data-goal-update-row>
                    <div className="mb-1 flex items-center gap-2 text-[12px] text-muted"><Health health={u.health} /><span className="text-fg">{u.actor === "you" ? "You" : agentLabel(u.actor)}</span><span className="num text-dim">{ago(u.ts)}</span></div>
                    <Markdown text={u.body} />
                  </div>
                ))}
                {!(g.updates || []).length ? <div className="text-[12px] text-dim">No updates yet. The lead posts one when a milestone is reached.</div> : null}
              </div>
            </div>
            <div className="grid content-start gap-5">
              <div className="grid gap-1.5 text-[12.5px]">
                <div className="flex items-center justify-between"><span className="text-dim">Status</span><Pick value={g.status} options={STATUS.map((s) => ({ value: s, label: s }))} onPick={(s) => change({ status: s })} align="end"><Ghost className="capitalize">{g.status}</Ghost></Pick></div>
                <div className="flex items-center justify-between"><span className="text-dim">Health</span><Health health={g.health} /></div>
                <div className="flex items-center justify-between"><span className="text-dim">Progress</span><ProgressBar done={g.progress.done} total={g.progress.total} /></div>
                <div className="flex items-center justify-between"><span className="text-dim">Target</span><Ghost onClick={() => askText({ title: "Target date", body: "As YYYY-MM-DD. Leave it empty for none.", initial: g.target_date || "", placeholder: "2027-01-31", optional: true }).then((v) => { if (v !== null) change({ target_date: v }); })} data-goal-target>{g.target_date || <span className="text-dim">none</span>}</Ghost></div>
              </div>
              <div data-milestones>
                <div className="mb-1.5 flex items-center text-[12px] font-medium text-fg">Milestones<span className="flex-1" /><Button size="xs" variant="ghost" onClick={() => ask("Name of the milestone", "").then((v) => { if (v) change({ milestones: [...g.milestones.map((m) => ({ id: m.id, name: m.name, target_date: m.target_date })), { name: v }] }); })} data-add-milestone><Plus className="h-3 w-3" />add</Button></div>
                <div className="grid gap-1">
                  {g.milestones.map((m) => (
                    <div key={m.id} className="group flex items-center gap-2 rounded-md border border-border px-2.5 py-1.5 text-[12.5px]" data-milestone={m.name}>
                      <span className="min-w-0 flex-1 truncate text-fg">{m.name}</span>
                      {m.progress ? <ProgressBar done={m.progress.done} total={m.progress.total} /> : null}
                      <button type="button" className="text-[11px] text-dim opacity-0 hover:text-danger group-hover:opacity-100" onClick={() => change({ milestones: g.milestones.filter((x) => x.id !== m.id).map((x) => ({ id: x.id, name: x.name, target_date: x.target_date })) })}>remove</button>
                    </div>
                  ))}
                  {!g.milestones.length ? <div className="text-[12px] text-dim">None. Milestones are the stages a goal goes through; an issue can belong to one.</div> : null}
                </div>
              </div>
              <div>
                <div className="mb-1.5 text-[12px] font-medium text-fg">Pages</div>
                <div className="grid gap-1">
                  {(g.pages || []).map((p) => <Link key={p.id} to={`/work/pages/${p.id}`} className="truncate rounded-md border border-border px-2.5 py-1.5 text-[12.5px] text-fg hover:bg-surface-2">{p.title}</Link>)}
                  <Link to={`/work/p/${g.project}/pages?goal=${g.id}`} className="text-[12px] text-dim hover:text-fg">+ new page</Link>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export type { Goal };
