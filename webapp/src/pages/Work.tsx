import { useEffect, useMemo, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { askConfirm, askText } from "@/lib/ask";
import { useStore } from "@/lib/store";
import { agentLabel, cn } from "@/lib/utils";
import { STATUS_NAME, ago, useWork, work, type Issue, type IssueEvent, type TriageRule, since } from "@/lib/work";
import { EmptyState } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/fields";
import { IssueBrowser, IssueRow } from "@/components/work/IssueBrowser";
import { IssueView } from "@/components/work/IssueView";
import { IssueKey, StatusIcon, SuggestionLine, suggestionText, typingNow } from "@/components/work/bits";

/**
 * The Work tab: the tracker the agents plan and report in, for you to read and steer. This is the frame every page
 * of it sits in: the page, the peek beside it, and the keys that work anywhere on the tab.
 */
export function WorkLayout() {
  const nav = useNavigate();
  const loc = useLocation();
  const peek = useStore((s) => s.peek);
  const setPeek = useStore((s) => s.setPeek);
  const setCreating = useStore((s) => s.setCreating);
  const projects = useStore((s) => s.projects);
  const workProject = useStore((s) => s.workProject);
  const setWorkProject = useStore((s) => s.setWorkProject);
  const chord = useRef(0);
  const here = loc.pathname.match(/^\/work\/p\/([^/]+)/)?.[1];
  // on an issue, a goal or a page the project is the one it belongs to
  const scoped = /^\/work\/(issue|goals|waves|pages)\//.test(loc.pathname);
  const project = here ? decodeURIComponent(here) : scoped ? workProject || undefined : undefined;
  useEffect(() => { setPeek(null); if (!scoped) setWorkProject(here ? decodeURIComponent(here) : null); }, [loc.pathname, setPeek, scoped, here, setWorkProject]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingNow(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (Date.now() - chord.current < 1200) {
        chord.current = 0;
        const p = project || Object.keys(projects)[0];
        const to: Record<string, string | null> = { i: "/work/inbox", m: "/work/my", r: "/work/reviews", a: "/work/all",
          t: p ? `/work/p/${p}/triage` : null, b: p ? `/work/p/${p}/issues` : null, g: p ? `/work/p/${p}/goals` : null, w: p ? `/work/p/${p}/waves` : null, d: p ? `/work/p/${p}/pages` : null };
        if (k in to) { e.preventDefault(); if (to[k]) nav(to[k]!); else toast("There is no project yet"); }
        return;
      }
      if (k === "g") { chord.current = Date.now(); return; }
      if (k === "c") { e.preventDefault(); setCreating({ project }); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav, project, projects, setCreating]);
  return (
    <div className="flex h-full min-h-0" data-work>
      <div className="min-h-0 min-w-0 flex-1"><Outlet /></div>
      {peek ? <div className="hidden w-[min(560px,46%)] shrink-0 lg:block" data-peek={peek}><IssueView issueKey={peek} compact onClose={() => setPeek(null)} /></div> : null}
    </div>
  );
}

export function IssuesPage() {
  const { project } = useParams();
  return project
    ? <IssueBrowser base={{ project }} storageKey={`issues.${project}`} title={<>{project}<span className="font-normal text-dim">issues</span></>} />
    : <IssueBrowser base={{}} storageKey="issues.all" title="All issues" showProject initialDisplay={{ group: "project" }} />;
}

export function IssuePage() {
  const { key = "" } = useParams();
  return <IssueView issueKey={key} />;
}

export function ViewPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { data, reload } = useWork(() => work.views(), []);
  const v = (data || []).find((x) => x.id === id);
  if (data && !v) return <EmptyState title="That view is gone" action={<Button size="sm" variant="secondary" onClick={() => nav("/work/all")}>All issues</Button>} />;
  if (!v) return null;
  const { status, priority, label, delegate, q, goal, ...rest } = v.filters;
  const save = (patch: Record<string, unknown>) => work.saveView({ ...v, ...patch }).then(reload).catch((e) => toast.error(String(e.message)));
  return (
    <IssueBrowser key={v.id} base={{ ...rest, project: v.project || undefined }} storageKey={`view.${v.id}`} view={v} showProject={!v.project} title={v.name}
      initialFilters={{ status, priority, label, delegate, q, goal }} initialDisplay={v.display}
      right={(
        <>
          <Button size="sm" variant="ghost" onClick={() => save({ starred: !v.starred })} data-star-view>{v.starred ? "unstar" : "star"}</Button>
          <Button size="sm" variant="ghost" onClick={() => save({ subscribed: !v.subscribed })} data-subscribe-view>{v.subscribed ? "subscribed" : "subscribe"}</Button>
          <Button size="sm" variant="ghost" className="hover:text-danger" onClick={() => askConfirm({ title: `Delete the view ${v.name}?`, body: "The issues it shows are not touched.", action: "Delete", danger: true }).then((yes) => { if (yes) work.removeView(v.id).then(() => nav("/work/all")); })}>delete</Button>
        </>
      )} />
  );
}

const FOCUS_NAME: Record<string, string> = { review: "Waiting for your review", progress: "In progress", next: "Up next", blocked: "Blocked", backlog: "Backlog" };

/** Your issues in the order to look at them, and the other ways to slice what is yours. */
export function MyIssuesPage() {
  const nav = useNavigate();
  const setPeek = useStore((s) => s.setPeek);
  const peek = useStore((s) => s.peek);
  const [tab, setTab] = useState<"assigned" | "created" | "subscribed" | "activity">("assigned");
  const { data: focus, reload } = useWork(() => work.focus(), []);
  const { data: created } = useWork(() => (tab === "created" ? work.issues({ created_by: "you", sort: "updated" }) : Promise.resolve([] as Issue[])), [tab]);
  const { data: subscribed } = useWork(() => (tab === "subscribed" ? work.issues({ subscribed: "1", sort: "updated" }) : Promise.resolve([] as Issue[])), [tab]);
  const { data: activity } = useWork(() => (tab === "activity" ? work.activity({ mine: "true", limit: 150 }) : Promise.resolve([] as IssueEvent[])), [tab]);
  const list = useMemo(() => (tab === "assigned" ? focus?.issues || [] : tab === "created" ? created || [] : tab === "subscribed" ? subscribed || [] : []), [tab, focus, created, subscribed]);
  const [sel, setSel] = useState(0);
  const selected = list[Math.min(sel, list.length - 1)];
  useEffect(() => { setSel(0); }, [tab]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingNow(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(list.length - 1, s + 1)); }
      else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
      else if (e.key === "Enter" && selected) { e.preventDefault(); nav(`/work/issue/${selected.key}`); }
      else if (e.key === " " && selected) { e.preventDefault(); setPeek(peek === selected.key ? null : selected.key); }
      else if (e.key === "Escape" && peek) setPeek(null);
      else if (["s", "p", "a"].includes(e.key) && selected) { e.preventDefault(); window.dispatchEvent(new CustomEvent("hm:issue-menu", { detail: e.key === "s" ? "status" : e.key === "p" ? "priority" : "delegate" })); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [list.length, selected, nav, setPeek, peek]);
  let last = "";
  return (
    <div className="flex h-full min-h-0 flex-col" data-my-issues>
      <div className="flex h-11 shrink-0 items-center gap-1 border-b border-border px-4">
        <span className="mr-2 text-[13px] font-semibold text-fg">My issues</span>
        {(["assigned", "created", "subscribed", "activity"] as const).map((t) => <button key={t} type="button" data-my-tab={t} onClick={() => setTab(t)} className={cn("h-7 rounded-md px-2 text-[12px] capitalize", tab === t ? "bg-surface-2 text-fg" : "text-muted hover:text-fg")}>{t}</button>)}
        <span className="flex-1" />
        <span className="text-meta">{tab === "assigned" ? "what waits for you first, then what is being worked on, then what is next" : ""}</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {tab === "activity" ? (
          <div className="mx-auto max-w-[860px] px-6 py-4">
            {(activity || []).map((e) => (
              <Link key={e.id} to={`/work/issue/${e.key}`} className="flex items-baseline gap-2 border-b border-border py-1.5 text-[12.5px] hover:bg-surface-2">
                <IssueKey k={e.key || ""} className="w-[64px]" /><span className="shrink-0 text-fg">{e.actor === "you" ? "You" : agentLabel(e.actor)}</span>
                <span className="min-w-0 flex-1 truncate text-muted">{e.kind === "comment" ? `commented: ${(e.body || "").slice(0, 140)}` : e.kind === "status" ? `moved it to ${STATUS_NAME[(e.data?.to as Issue["status"])] || e.data?.to}` : e.kind}<span className="text-dim"> · {e.title}</span></span>
                <span className="num shrink-0 text-[11px] text-dim">{ago(e.ts)}</span>
              </Link>
            ))}
            {!(activity || []).length ? <EmptyState title="Nothing has happened yet" /> : null}
          </div>
        ) : (
          <>
            {list.map((i, n) => {
              const head = tab === "assigned" && i.focus && i.focus !== last ? i.focus : null;
              if (i.focus) last = i.focus;
              return (
                <div key={i.id}>
                  {head ? <div className="sticky top-0 z-[1] flex h-8 items-center gap-2 border-b border-border bg-surface-2 px-3 text-[12px] font-medium text-fg" data-focus-group={head}>{FOCUS_NAME[head]}</div> : null}
                  <IssueRow issue={i} selected={selected?.id === i.id} onSelect={() => setSel(n)} onOpen={() => nav(`/work/issue/${i.key}`)} showProject onChanged={reload} />
                </div>
              );
            })}
            {!list.length ? <EmptyState title={tab === "assigned" ? "Nothing is yours right now" : tab === "created" ? "You have not filed anything" : "You follow nothing yet"} hint={tab === "assigned" ? "An issue is yours once it is accepted: yours to review, to answer for, to hand to an agent." : undefined} /> : null}
          </>
        )}
      </div>
    </div>
  );
}

function RuleEditor({ project, rules, reload }: { project: string; rules: TriageRule[]; reload: () => void }) {
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [doing, setDoing] = useState("accept:todo");
  const add = async () => {
    try {
      const [act, status] = doing.split(":");
      await work.saveRule(project, { name: name || `${act} “${text}”`, match: { text }, action: act === "decline" ? { do: "decline", reason: `rule: ${name || text}` } : { do: "accept", status } });
      setName(""); setText("");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <div className="border-t border-border px-4 py-3" data-triage-rules>
      <div className="mb-1.5 text-[12px] font-medium text-fg">Rules</div>
      <div className="mb-2 text-[12px] leading-[18px] text-muted">A rule deals with a new triage issue by itself: the first one whose words appear in the title or the text decides.</div>
      {rules.map((r) => (
        <div key={r.id} className="flex h-8 items-center gap-2 text-[12.5px]" data-rule={r.name}>
          <span className="min-w-0 flex-1 truncate text-fg">{r.name}</span>
          <span className="text-muted">when it says “{r.match.text || r.match.label || r.match.source || r.match.created_by}” → {String(r.action.do)}{r.action.status ? ` into ${STATUS_NAME[r.action.status as Issue["status"]] || r.action.status}` : ""}</span>
          <Button size="xs" variant="ghost" className="hover:text-danger" onClick={() => work.removeRule(r.id).then(reload)}>remove</Button>
        </div>
      ))}
      <div className="mt-1 flex items-center gap-2">
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="words to look for" className="h-7 w-[200px]" data-rule-text />
        <span className="w-[190px]"><Select value={doing} onChange={setDoing} options={[{ value: "accept:todo", label: "accept into Todo" }, { value: "accept:backlog", label: "accept into Backlog" }, { value: "decline", label: "decline" }]} className="h-7 text-[12.5px]" /></span>
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="name (optional)" className="h-7 w-[180px]" />
        <Button size="sm" variant="secondary" disabled={!text.trim()} onClick={add} data-add-rule>Add rule</Button>
      </div>
    </div>
  );
}

/** Work that agents filed or deferred and nobody has said yes to: accept it, decline it, fold it into another, or look later. */
export function TriagePage() {
  const { project = "" } = useParams();
  const nav = useNavigate();
  const setPeek = useStore((s) => s.setPeek);
  const peek = useStore((s) => s.peek);
  const { data, reload } = useWork(() => work.issues({ project, status: "triage", sort: "created" }), [project]);
  const { data: rules, reload: reloadRules } = useWork(() => work.rules(project), [project]);
  const list = useMemo(() => data || [], [data]);
  const [sel, setSel] = useState(0);
  const [pass, setPass] = useState("suggest");
  useEffect(() => { work.triagePass(project).then(setPass).catch(() => undefined); }, [project]);
  const selected = list[Math.min(sel, list.length - 1)];
  /** Carry out what the first pass suggested for an issue. */
  const asSuggested = (i: Issue | undefined) => {
    if (!i?.suggestion) { if (i) toast(`Nothing was suggested for ${i.key}`); return; }
    const said = suggestionText(i.suggestion);
    work.applySuggestion(i.key).then(() => { toast(`${i.key}: ${said}`); reload(); }).catch((e) => toast.error(String(e.message)));
  };
  const decide = async (i: Issue | undefined, action: string) => {
    if (!i) return;
    const body: Record<string, unknown> = { action };
    if (action === "decline") {
      const reason = await askText({ title: `Decline ${i.key}`, body: i.title, label: "Why not?", optional: true, action: "Decline" });
      if (reason === null) return;
      body.reason = reason;
    }
    if (action === "duplicate") {
      const of = await askText({ title: `${i.key} repeats which issue?`, body: i.title, label: "Its key", placeholder: `${i.key.split("-")[0]}-1`, action: "Mark duplicate" });
      if (!of) return;
      body.of = of;
    }
    if (action === "snooze") body.hours = 24;
    work.triage(i.key, body).then(() => { toast(action === "accept" ? `${i.key} accepted into the backlog` : action === "decline" ? `${i.key} declined` : action === "duplicate" ? `${i.key} marked a duplicate` : `${i.key} snoozed until tomorrow`); reload(); })
      .catch((e) => toast.error(String(e.message)));
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingNow(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(list.length - 1, s + 1)); }
      else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
      else if (e.key === "Enter" && selected) { e.preventDefault(); nav(`/work/issue/${selected.key}`); }
      else if (e.key === " " && selected) { e.preventDefault(); setPeek(peek === selected.key ? null : selected.key); }
      else if (e.key === "Escape" && peek) setPeek(null);
      else if (e.key === "1") { e.preventDefault(); decide(selected, "accept"); }
      else if (e.key === "2") { e.preventDefault(); decide(selected, "decline"); }
      else if (e.key === "3") { e.preventDefault(); decide(selected, "duplicate"); }
      else if (e.key.toLowerCase() === "y") { e.preventDefault(); asSuggested(selected); }
      else if (e.key.toLowerCase() === "h") { e.preventDefault(); decide(selected, "snooze"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.length, selected, peek]);
  useEffect(() => { if (peek && selected && peek !== selected.key) setPeek(selected.key); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [selected?.key]);
  return (
    <div className="@container flex h-full min-h-0 flex-col" data-triage>
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-4">
        <span className="shrink-0 whitespace-nowrap text-[13px] font-semibold text-fg">{project}<span className="ml-1.5 font-normal text-dim">triage</span></span><span className="num text-[13px] text-dim">{list.length}</span>
        <span className="flex-1" />
        <span className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[11.5px] text-dim" data-first-pass={pass}>first pass
          <span className="w-[150px]"><Select value={pass} onChange={(m) => work.setTriagePass(project, m).then((v) => { setPass(v); toast(v === "off" ? "No first pass: issues wait as they were filed" : v === "decide" ? "The lead decides what it can; you see the rest" : "The lead suggests; you decide"); }).catch((e) => toast.error(String(e.message)))}
            options={[{ value: "suggest", label: "lead suggests" }, { value: "decide", label: "lead decides" }, { value: "off", label: "off" }]} className="h-7 text-[12px]" /></span></span>
        <span className="flex shrink-0 items-center gap-3 whitespace-nowrap text-[11px] text-dim @max-[1120px]:hidden" data-triage-keys><span><kbd className="key">Y</kbd> as suggested</span><span><kbd className="key">1</kbd> accept</span><span><kbd className="key">2</kbd> decline</span><span><kbd className="key">3</kbd> duplicate</span><span><kbd className="key">H</kbd> snooze</span><span><kbd className="key">Space</kbd> peek</span></span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {list.map((i, n) => (
          <div key={i.id} data-triage-row={i.key} data-selected={selected?.id === i.id ? "true" : "false"} onMouseEnter={() => setSel(n)}
            className={cn("flex min-h-12 items-center gap-3 border-b border-border px-4 py-1.5", selected?.id === i.id ? "bg-surface-2" : "bg-surface")}>
            <StatusIcon status="triage" /><IssueKey k={i.key} className="w-[62px]" />
            <button type="button" className="min-w-0 flex-1 text-left" onClick={() => nav(`/work/issue/${i.key}`)}>
              <div className="truncate text-[13px] text-fg">{i.title}</div>
              <div className="truncate text-[11.5px] text-dim">filed by {agentLabel(i.created_by)} {since(i.created_at)}{i.source ? ` · ${i.source === "deferred" ? "deferred by a run" : i.source}` : ""}</div>
              {i.suggestion ? <SuggestionLine s={i.suggestion} /> : null}
            </button>
            {i.suggestion ? <Button size="xs" variant="secondary" onClick={() => asSuggested(i)} data-as-suggested>As suggested</Button> : null}
            <Button size="xs" variant="primary" onClick={() => decide(i, "accept")} data-accept>Accept</Button>
            <Button size="xs" variant="secondary" onClick={() => decide(i, "decline")}>Decline</Button>
            <Button size="xs" variant="ghost" onClick={() => decide(i, "duplicate")}>Duplicate</Button>
            <Button size="xs" variant="ghost" onClick={() => decide(i, "snooze")}>Snooze</Button>
          </div>
        ))}
        {!list.length ? <EmptyState title="Triage is empty" hint="When an agent finds work outside its task, it files it instead of doing it, and it waits here for your yes. What a run lists under Deferred lands here too." /> : null}
      </div>
      <RuleEditor project={project} rules={rules || []} reload={reloadRules} />
    </div>
  );
}
