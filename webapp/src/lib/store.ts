import { create } from "zustand";
import type { Agent, FeedEntry, InboxItem, LocalInfo, Project, Summary, Task } from "./types";
import { toast } from "sonner";
import { api } from "./api";
import { HOME, firstLine, isSide, isTerminal, liveAttention, sessionOf } from "./utils";
import type { WorkCounts } from "./work";

const FEED_MAX = 6000;
const PER_TASK_MAX = 2500;

export interface Notice {
  id: string;
  kind: string;
  title: string;
  body: string;
  taskId: string;
  ts: number;
}

interface State {
  connected: boolean;
  error: string | null;
  summary: Summary | null;
  tasks: Task[];
  taskById: Record<string, Task>;
  inbox: InboxItem[];
  agents: Agent[];
  projects: Record<string, Project>;
  local: LocalInfo | null;
  feed: FeedEntry[];
  byTask: Record<string, FeedEntry[]>;
  feedVersion: number;
  lastFeedId: number;
  notices: Notice[];
  theme: "dark" | "light";
  seenAttention: Set<string>;
  bootstrapped: boolean;
  /** the task whose details are open over the workspace, and the tab to show */
  detail: { id: string; tab?: string } | null;
  /** the chat agent at Home (the one that belongs to no project) */
  homeChat: string | null;
  /** the tracker's numbers and its change stamp, from the event stream */
  work: WorkCounts | null;
  /** whether the sidebar shows, per tab: hidden over the terminals until you ask, shown beside Work */
  sidebar: { terminals: boolean; work: boolean };
  /** the command menu */
  menu: boolean;
  /** a tile to hand the keyboard as soon as its workspace shows it */
  pendingFocus: string | null;
  /** the new-issue dialog, with what it starts from */
  creating: { project?: string; parent?: string; status?: string; goal?: string } | null;
  /** the issue shown beside a list (Space) */
  peek: string | null;
  /** the project of whatever the Work tab shows when its address does not name one (an issue, a goal, a page) */
  workProject: string | null;
  setWorkProject: (p: string | null) => void;
  setCreating: (c: State["creating"]) => void;
  setPeek: (key: string | null) => void;

  toggleSidebar: (tab: "terminals" | "work") => void;
  setMenu: (open: boolean) => void;
  setPendingFocus: (id: string | null) => void;
  openDetail: (id: string, tab?: string) => void;
  closeDetail: () => void;
  setHomeChat: (id: string | null) => void;
  start: () => void;
  loadProjects: () => Promise<void>;
  setTheme: (t: "dark" | "light") => void;
  dismissNotice: (id: string) => void;
}

let source: EventSource | null = null;

function playChime() {
  try {
    const ctx = new (window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = "sine";
    o.frequency.setValueAtTime(880, ctx.currentTime);
    o.frequency.exponentialRampToValueAtTime(1320, ctx.currentTime + 0.12);
    g.gain.setValueAtTime(0.0001, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.08, ctx.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.35);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.4);
  } catch {
    /* no audio */
  }
}

export const useStore = create<State>((set, get) => ({
  connected: false,
  error: null,
  summary: null,
  tasks: [],
  taskById: {},
  inbox: [],
  agents: [],
  projects: {},
  local: null,
  feed: [],
  byTask: {},
  feedVersion: 0,
  lastFeedId: 0,
  notices: [],
  theme: (localStorage.getItem("hm.theme") as "dark" | "light") || "dark",
  seenAttention: new Set(),
  bootstrapped: false,
  detail: null,
  homeChat: null,
  work: null,
  sidebar: { terminals: false, work: true },
  menu: false,
  pendingFocus: null,
  creating: null,
  peek: null,
  setCreating: (creating) => set({ creating }),
  setPeek: (peek) => set({ peek }),
  workProject: null,
  setWorkProject: (workProject) => set((s) => (s.workProject === workProject ? s : { workProject })),

  toggleSidebar: (tab) => set((s) => ({ sidebar: { ...s.sidebar, [tab]: !s.sidebar[tab] } })),
  setMenu: (open) => set({ menu: open }),
  setPendingFocus: (id) => set({ pendingFocus: id }),
  openDetail: (id, tab) => set({ detail: { id, tab } }),
  closeDetail: () => set({ detail: null }),
  setHomeChat: (id) => set({ homeChat: id }),

  setTheme: (t) => {
    localStorage.setItem("hm.theme", t);
    document.documentElement.classList.toggle("dark", t === "dark");
    set({ theme: t });
  },

  dismissNotice: (id) => set((s) => ({ notices: s.notices.filter((n) => n.id !== id) })),

  loadProjects: async () => {
    try {
      const projects = await api.projects();
      set({ projects });
    } catch {
      /* keep old */
    }
  },

  start: () => {
    if (source) return;
    document.documentElement.classList.toggle("dark", get().theme === "dark");
    api.local().then((local) => {
      set({ local });
      // An engine upgrade leaves a cached page behind in a browser or the desktop window; load its own page once.
      if (local.version && local.version !== __APP_VERSION__) {
        const key = `hm.reloaded-for.${local.version}`;
        let done = false;
        try { done = sessionStorage.getItem(key) === "1"; sessionStorage.setItem(key, "1"); } catch { /* no storage */ }
        if (!done) window.location.reload();
        else toast(`Hiveswarm ${local.version} is installed; this page is ${__APP_VERSION__}`, { description: "Reload to get the new one.", action: { label: "Reload", onClick: () => window.location.reload() }, duration: 20000 });
      }
    }).catch(() => undefined);
    get().loadProjects();
    api.agents().then((agents) => set({ agents })).catch(() => undefined);
    // Projects change outside the event stream (the chat agent starts one, a pause, a profile): keep them fresh.
    setInterval(() => { if (!document.hidden) get().loadProjects(); }, 10000);

    // A hidden tab drops its event stream (and with it the polling behind it) and reconnects when it is shown again.
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (source) {
          source.close();
          source = null;
        }
      } else if (!source) {
        connect();
      }
    });

    const connect = () => {
      if (document.hidden) return;
      source = new EventSource("/api/events");
      source.onopen = () => set({ connected: true, error: null });
      source.onerror = () => set({ connected: false });
      source.addEventListener("error", () => undefined);
      source.addEventListener("state", (ev) => {
        const d = JSON.parse((ev as MessageEvent).data) as { summary: Summary; tasks: Task[]; inbox: InboxItem[]; agents: Agent[]; work?: WorkCounts | null };
        const prev = get();
        const taskById: Record<string, Task> = {};
        for (const t of d.tasks) taskById[t.id] = t;
        const notices = [...prev.notices];
        const seen = prev.seenAttention;
        if (prev.bootstrapped) {
          for (const t of d.tasks) {
            const was = prev.taskById[t.id];
            if (t.project === HOME || isSide(t)) continue;  // a chat agent or a shell opening or closing is not news
            if (was && was.state !== t.state && isTerminal(t.state)) {
              notices.push({
                id: `${t.id}-${t.state}-${t.updated_at}`,
                kind: t.state,
                title: t.state === "done" ? "Done" : t.state === "failed" ? "Failed" : "Cancelled",
                body: `${t.project} · ${firstLine(t.spec, 60)}`,
                taskId: t.id,
                ts: Date.now(),
              });
            }
          }
          for (const it of d.inbox) {
            const key = `${it.id}:${it.attention.kind}:${it.attention.since || 0}`;
            if (seen.has(key)) continue;
            seen.add(key);
            if (["question", "permission", "usage_limit", "budget"].includes(it.attention.kind)) {
              notices.push({
                id: key,
                kind: it.attention.kind,
                title: it.attention.kind === "permission" ? "Needs approval" : it.attention.kind === "question" ? "Asks you" : it.attention.kind === "budget" ? "Budget reached" : "Usage limit",
                body: `${it.project === HOME ? "Home" : it.project} · ${firstLine(it.attention.summary, 80)}`,
                taskId: it.id,
                ts: Date.now(),
              });
              playChime();
              if ("Notification" in window && Notification.permission === "granted") {
                try {
                  new Notification(`Hiveswarm: ${it.agent || "agent"} ${it.attention.kind === "permission" ? "needs approval" : "asks you"}`, {
                    body: firstLine(it.attention.summary, 100),
                    tag: key,
                  });
                } catch {
                  /* ignore */
                }
              }
            }
          }
        } else {
          for (const it of d.inbox) seen.add(`${it.id}:${it.attention.kind}:${it.attention.since || 0}`);
        }
        const inboxCount = d.inbox.filter((i) => i.attention.kind !== "input").length;
        document.title = inboxCount ? `(${inboxCount}) Hiveswarm` : "Hiveswarm";
        if (d.tasks.some((t) => t.project !== HOME && !(t.project in prev.projects))) get().loadProjects();
        set({
          summary: d.summary,
          tasks: d.tasks,
          taskById,
          inbox: d.inbox,
          agents: d.agents,
          work: d.work && d.work.stamp !== prev.work?.stamp ? d.work : prev.work,
          notices: notices.slice(-30),
          seenAttention: seen,
          bootstrapped: true,
          connected: true,
          error: null,
        });
      });
      source.addEventListener("feed", (ev) => {
        const entries = JSON.parse((ev as MessageEvent).data) as FeedEntry[];
        if (!entries.length) return;
        const s = get();
        let last = s.lastFeedId;
        const fresh = entries.filter((e) => e.id > last);
        if (!fresh.length) return;
        const feed = s.feed.concat(fresh);
        const byTask = { ...s.byTask };
        for (const e of fresh) {
          const arr = byTask[e.task_id] ? byTask[e.task_id].concat(e) : [e];
          byTask[e.task_id] = arr.length > PER_TASK_MAX ? arr.slice(-PER_TASK_MAX) : arr;
          if (e.id > last) last = e.id;
        }
        set({
          feed: feed.length > FEED_MAX ? feed.slice(-FEED_MAX) : feed,
          byTask,
          lastFeedId: last,
          feedVersion: s.feedVersion + 1,
        });
      });
      source.addEventListener("error", (ev) => {
        const me = ev as MessageEvent;
        if (me.data) {
          try {
            set({ error: JSON.parse(me.data).error });
          } catch {
            /* ignore */
          }
        }
      });
    };
    connect();
  },
}));

export function useTask(id: string | undefined): Task | undefined {
  return useStore((s) => (id ? s.taskById[id] : undefined));
}

export function useAttention(id: string | undefined) {
  return useStore((s) => {
    const t = id ? s.taskById[id] : undefined;
    return t ? liveAttention(t) : null;
  });
}

export function useSession(id: string | undefined) {
  return useStore((s) => {
    const t = id ? s.taskById[id] : undefined;
    return t ? sessionOf(t) : {};
  });
}
