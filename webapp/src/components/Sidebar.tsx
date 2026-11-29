import { useMemo, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { ChevronDown, ChevronRight, CircleUser, FileText, GitPullRequest, Hash, Home, Inbox, Layers, Settings2, Star, Target, TerminalSquare, Waves } from "lucide-react";
import { useStore } from "@/lib/store";
import type { Task } from "@/lib/types";
import { HOME, cn, firstLine, isLive, isSide, loudAttention, roleOf, sessionOf } from "@/lib/utils";
import { useWork, work as workApi } from "@/lib/work";

function Row({ to, icon, children, count, strong, sub, data, end }: { to: string; icon?: React.ReactNode; children: React.ReactNode; count?: number | null; strong?: boolean; sub?: boolean; data?: string; end?: boolean }) {
  return (
    <NavLink to={to} end={end} data-side={data}
      className={({ isActive }) => cn("group flex h-7 items-center gap-2 rounded-md px-2 text-[12.5px] transition-colors duration-100", sub && "pl-7",
        isActive ? "bg-surface-2 text-fg" : "text-muted hover:bg-surface-2 hover:text-fg")}>
      {icon ? <span className="flex h-3.5 w-3.5 shrink-0 items-center justify-center text-dim group-hover:text-muted">{icon}</span> : null}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {count ? <span className={cn("num shrink-0 text-[11px]", strong ? "rounded-full bg-accent px-1.5 font-semibold leading-4 text-accent-fg" : "text-dim")}>{count}</span> : null}
    </NavLink>
  );
}

/** What a workspace is doing in a few words, and the last thing in it that asked for you. */
function statusOf(tasks: Task[]): { text: string; needs: number; last: string | null } {
  const live = tasks.filter((t) => isLive(t) && !isSide(t));
  const lead = live.find((t) => roleOf(t) === "lead");
  const agents = live.filter((t) => roleOf(t) !== "lead");
  const asking = live.filter((t) => loudAttention(t));
  const parts: string[] = [];
  if (lead) parts.push(`lead ${sessionOf(lead).turn === "working" ? "working" : sessionOf(lead).tmux ? "idle" : "starting"}`);
  if (agents.length) parts.push(`${agents.length} at work`);
  const newest = asking.sort((a, b) => (loudAttention(b)?.since || 0) - (loudAttention(a)?.since || 0))[0];
  return { text: parts.join(" · ") || "quiet", needs: asking.length, last: newest ? firstLine(loudAttention(newest)?.summary || "", 60) : null };
}

/**
 * Everything in one column: what waits for you, your issues, the reviews, then every workspace with its terminals
 * and its tracker. It is hidden over the terminals until you press Ctrl+Shift+B; the Work tab shows it.
 */
export function Sidebar({ current }: { current: string | null }) {
  const projects = useStore((s) => s.projects);
  const tasks = useStore((s) => s.tasks);
  const counts = useStore((s) => s.work);
  const loc = useLocation();
  const names = useMemo(() => Object.keys(projects), [projects]);
  const [closed, setClosed] = useState<Record<string, boolean>>({});
  const { data: views } = useWork(() => workApi.views(), []);
  const byProject = useMemo(() => {
    const m: Record<string, Task[]> = {};
    for (const t of tasks) (m[t.project] ||= []).push(t);
    return m;
  }, [tasks]);
  const workProject = useStore((s) => s.workProject);
  const inWork = loc.pathname.match(/^\/work\/p\/([^/]+)/)?.[1];
  const here = current && current !== HOME ? current : inWork ? decodeURIComponent(inWork) : loc.pathname.startsWith("/work") ? workProject : null;
  const starred = (views || []).filter((v) => v.starred);
  const home = statusOf(byProject[HOME] || []);
  return (
    <aside className="flex w-[236px] shrink-0 flex-col border-r border-border bg-surface" data-sidebar>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        <div className="grid gap-px">
          <Row to="/work/inbox" icon={<Inbox className="h-3.5 w-3.5" />} count={counts?.inbox.priority || counts?.inbox.unread || 0} strong={!!counts?.inbox.priority} data="inbox">Inbox</Row>
          <Row to="/work/my" icon={<CircleUser className="h-3.5 w-3.5" />} count={counts?.mine || 0} data="my">My issues</Row>
          <Row to="/work/reviews" icon={<GitPullRequest className="h-3.5 w-3.5" />} count={counts?.reviews || 0} strong={!!counts?.reviews} data="reviews">Reviews</Row>
          <Row to="/work/all" icon={<Layers className="h-3.5 w-3.5" />} data="all">All issues</Row>
        </div>

        <div className="mb-1 mt-4 px-2 text-[11px] font-medium text-dim">Workspaces</div>
        <div className="grid gap-px">
          <Row to="/" end icon={<Home className="h-3.5 w-3.5" />} count={home.needs} strong data="home">Home</Row>
          {names.map((name, i) => {
            const st = statusOf(byProject[name] || []);
            const c = counts?.projects[name];
            const open = closed[name] === undefined ? name === here : !closed[name];
            return (
              <div key={name} data-side-project={name}>
                <div className={cn("group flex h-7 items-center gap-1 rounded-md pr-2 text-[12.5px]", name === here ? "text-fg" : "text-muted")}>
                  <button type="button" aria-label={open ? "collapse" : "expand"} className="flex h-7 w-6 shrink-0 items-center justify-center rounded-md text-dim hover:text-fg"
                    onClick={() => setClosed((m) => ({ ...m, [name]: open }))}>{open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}</button>
                  <NavLink to={`/p/${name}`} className="min-w-0 flex-1 truncate font-medium hover:text-fg" title={st.last || st.text}>{name}</NavLink>
                  {st.needs ? <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" title={`${st.needs} need you`} data-side-needs /> : null}
                  {i < 9 ? <kbd className="key shrink-0 opacity-0 group-hover:opacity-100">{i + 1}</kbd> : null}
                </div>
                {open ? (
                  <div className="grid gap-px">
                    <Row sub to={`/p/${name}`} icon={<TerminalSquare className="h-3.5 w-3.5" />} count={(byProject[name] || []).filter((t) => isLive(t) && !isSide(t)).length}>Terminals</Row>
                    <Row sub to={`/work/p/${name}/triage`} icon={<Inbox className="h-3.5 w-3.5" />} count={c?.triage || 0} strong={!!c?.triage} data={`triage-${name}`}>Triage</Row>
                    <Row sub to={`/work/p/${name}/issues`} icon={<Hash className="h-3.5 w-3.5" />} count={c?.open || 0} data={`issues-${name}`}>Issues</Row>
                    <Row sub to={`/work/p/${name}/goals`} icon={<Target className="h-3.5 w-3.5" />}>Goals</Row>
                    <Row sub to={`/work/p/${name}/waves`} icon={<Waves className="h-3.5 w-3.5" />}>Waves</Row>
                    <Row sub to={`/work/p/${name}/pages`} icon={<FileText className="h-3.5 w-3.5" />}>Pages</Row>
                    <div className="truncate pb-1 pl-7 pr-2 text-[11px] leading-4 text-dim" title={st.last || undefined}>{st.last ? <span className="text-accent">{st.last}</span> : st.text}</div>
                  </div>
                ) : null}
              </div>
            );
          })}
          {!names.length ? <div className="px-2 py-1 text-[11.5px] leading-4 text-dim">No projects yet. Tell the chat agent at Home what to build.</div> : null}
        </div>

        {starred.length ? (
          <>
            <div className="mb-1 mt-4 px-2 text-[11px] font-medium text-dim">Views</div>
            <div className="grid gap-px">
              {starred.map((v) => <Row key={v.id} to={`/work/views/${v.id}`} icon={<Star className="h-3.5 w-3.5" />}>{v.name}</Row>)}
            </div>
          </>
        ) : null}
      </div>
      <div className="shrink-0 border-t border-border px-2 py-1.5">
        <Row to="/control" icon={<Settings2 className="h-3.5 w-3.5" />}>Control</Row>
        <div className="px-2 pt-1 text-[10.5px] leading-4 text-dim"><kbd className="key">Ctrl+Shift+B</kbd> hides this · <kbd className="key">Ctrl+Shift+K</kbd> goes anywhere</div>
      </div>
    </aside>
  );
}
