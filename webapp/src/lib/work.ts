/**
 * The tracker, the catalog and the connections as the hub's API gives them, with the calls the app makes.
 * Everything a person writes from here is signed `you` by the hub.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { useStore } from "./store";

async function req<T>(method: string, path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> {
  const url = new URL("/api" + path, window.location.origin);
  if (params) for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  const r = await fetch(url.toString(), { method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!r.ok) {
    let msg = `${r.status}`;
    try {
      const j = await r.json();
      msg = j.detail || j.error || JSON.stringify(j);
    } catch {
      msg = await r.text();
    }
    throw new Error(String(msg).slice(0, 400));
  }
  const text = await r.text();
  return (text ? JSON.parse(text) : null) as T;
}

// ── issues ───────────────────────────────────────────────────────────────

export type IssueStatus = "triage" | "backlog" | "todo" | "in_progress" | "in_review" | "done" | "canceled" | "duplicate";
export const STATUSES: IssueStatus[] = ["triage", "backlog", "todo", "in_progress", "in_review", "done", "canceled", "duplicate"];
export const BOARD_STATUSES: IssueStatus[] = ["backlog", "todo", "in_progress", "in_review", "done"];
export const STATUS_NAME: Record<IssueStatus, string> = { triage: "Triage", backlog: "Backlog", todo: "Todo", in_progress: "In progress", in_review: "In review", done: "Done", canceled: "Canceled", duplicate: "Duplicate" };
export const PRIORITY_NAME = ["No priority", "Urgent", "High", "Medium", "Low"];
export const OPEN: IssueStatus[] = ["backlog", "todo", "in_progress", "in_review"];
export const YOU = "you";

export interface IssueRef { id: string; key: string; title: string; status: IssueStatus; project: string }
export interface IssueRun { id: string; kind: "task" | "session"; state: string; agent: string | null; specialist: string | null; created_at: number; updated_at: number; merged_at: number | null; attempts: number; outcome: string | null; branch: string | null; diff_stat: string | null; name: string | null; turn: string | null; attention: string | null; spec: string }
export interface IssueEvent { id: string; issue_id: string; ts: number; actor: string | null; kind: string; body: string | null; data: Record<string, unknown> | null; key?: string; title?: string; project?: string }
/** What the first pass over triage says should happen to an issue: the hub's own guess, or the lead's. */
export interface Suggestion {
  by: string; action: "accept" | "decline" | "duplicate"; priority: number | null; labels: string[]; duplicate_of: string | null;
  similar: { key: string; title: string; score: number }[]; note: string; ts: number;
}
export interface Issue {
  id: string; project: string; number: number; key: string; title: string; description: string; status: IssueStatus; category: string;
  priority: number; labels: string[]; estimate: number | null; parent_id: string | null; goal_id: string | null; milestone: string | null;
  wave_id: string | null; owner: string | null; delegate: string | null; specialist: string | null; acceptance: string | null; recap?: string | null; suggestion?: Suggestion | null;
  source: string | null; created_by: string | null; duplicate_of: string | null; snoozed_until: number | null; sort: number;
  claimed_by: string | null; subscribers: string[]; created_at: number; updated_at: number; started_at: number | null; completed_at: number | null;
  blocked: boolean; blocked_by: { key: string; title: string; status: IssueStatus }[]; blocks: number;
  sub: { total: number; done: number } | null; runs: { total: number; live: number; last: { id: string; state: string; kind: string; agent: string | null; merged: boolean } | null };
  parent: IssueRef | null; focus?: string;
  // only on a single issue
  relations?: Record<"blocks" | "blocked_by" | "related" | "duplicates" | "duplicate_of", IssueRef[]>;
  children?: Issue[]; run_list?: IssueRun[]; events?: IssueEvent[];
  goal?: { id: string; name: string } | null; milestone_name?: string | null; wave?: { id: string; name: string } | null;
}

export interface Milestone { id: string; name: string; target_date?: string | null; progress?: { total: number; done: number } }
export interface GoalUpdate { id: string; goal_id: string; ts: number; actor: string | null; health: string | null; body: string }
export interface Goal {
  id: string; project: string; name: string; summary: string; description: string; status: string; health: string | null; lead: string | null;
  target_date: string | null; milestones: Milestone[]; created_at: number; updated_at: number;
  progress: { total: number; done: number; started: number }; last_update: GoalUpdate | null;
  updates?: GoalUpdate[]; pages?: PageRow[]; issues?: Issue[];
}
/** A goal's history as steps: one point each time a count changed. */
export interface GoalProgress {
  goal: string; name: string; start: number; end: number; target: number | null; status: string;
  points: { ts: number; scope: number; started: number; done: number }[]; now: { scope: number; started: number; done: number };
}
export interface Wave { id: string; project: string; number: number; name: string; starts_at: number; ends_at: number; closed_at: number | null; status: "active" | "upcoming" | "completed"; progress: { total: number; done: number; started: number; rolled?: number }; issues?: Issue[] }
export interface PageRow { id: string; project: string; goal_id: string | null; title: string; updated_at: number; updated_by: string | null; created_by?: string | null }
export interface Page extends PageRow { body: string }
export interface Mail { id: string; project: string | null; sender: string; recipient: string; subject: string; body: string; issue: string | null; created_at: number; unread: boolean }
export interface Notification { id: string; ts: number; project: string | null; kind: string; title: string; body: string | null; issue_id: string | null; task_id: string | null; ref: string | null; actor: string | null; read_at: number | null; resolved_at: number | null; archived_at: number | null; issue: IssueRef | null; unread: boolean }
export interface SavedView { id: string; project: string | null; name: string; filters: Record<string, string>; display: Record<string, string>; starred: boolean; subscribed: boolean }
export interface TriageRule { id: string; project: string; name: string; match: Record<string, string>; action: Record<string, unknown>; enabled: boolean }
export interface Review { id: string; project: string; kind: string; spec: string; acceptance: string | null; agent: string; branch: string; diff_stat: string | null; finished_at: number; verifier_log: string; untested: boolean; issue: { id: string; key: string; title: string; status: IssueStatus; priority: number } | null }
export interface WorkCounts { projects: Record<string, { open: number; triage: number; review: number; active: number }>; inbox: { unread: number; priority: number }; mine: number; reviews: number; staffing: number; stamp: string }
export interface WorkMeta { projects: { name: string; prefix: string }[] }

// ── catalog and staffing ─────────────────────────────────────────────────

export interface Specialist { id: string; name: string; pack: string; title: string; summary?: string; description: string; roles: string[]; skills: string[]; tools?: string[]; suggested: Record<string, string>; acceptance?: string | null; enabled?: boolean; scoped?: boolean; card?: string; skill_files?: Record<string, string[]>; budget?: { turns?: number; tokens?: number } | null }
export interface Pack { name: string; title: string; only?: string[] | null; on?: number; description: string; source: string | null; license: string | null; revision: string | null; notice: string | null; builtin: boolean; scoped: boolean; enabled: boolean; error: string | null; specialists: Specialist[]; skills: string[]; budget?: { turns?: number; tokens?: number } | null }
export interface StaffingRequest {
  id: string; project: string; role: string; need: string | null; asked_by: string | null; created_at: number; status: "asked" | "answered";
  candidates: { specialists: { id: string; title: string; summary?: string; description: string; enabled: boolean; pack: string; scoped: boolean }[]; agents: { agent_id: string; harness: string; model: string | null; effort: string | null }[] };
  answer: { kind: string; specialist?: string; agent?: string | null } | null;
}

// ── connections ──────────────────────────────────────────────────────────

export interface Endpoint { name: string; format: "openai" | "anthropic"; base_url: string; key_env?: string; models: Record<string, number>; note?: string; used_by: string[] }
export interface HarnessSpec { kind: "cli" | "acp"; command?: string[]; headless?: string[]; interactive?: string[]; binary?: string; prompt?: string; models?: string[]; efforts?: string[]; env?: Record<string, string>; note?: string }
export interface Harness { name: string; kind: "builtin" | "plugin" | "cli" | "acp"; binary?: string | null; efforts: string[]; effort: boolean; models: string[]; sessions: boolean; chat: boolean; declared?: boolean; headless?: boolean; error?: string; spec?: HarnessSpec | null; used_by?: string[]; installed?: boolean }
/** An agent in the Agent Client Protocol registry, as this machine would install it. */
export interface RegistryAgent {
  id: string; name: string; version: string; description: string; license: string | null; license_url?: string | null; open: boolean;
  repository?: string | null; website?: string | null; authors: string[]; ways: string[];
  how: "binary" | "npx" | "uvx" | null; platform?: string | null; checksum: boolean | null; available: boolean; why_not: string | null;
  harness: string | null; installed: { version: string; how: string; verified: boolean | null; at: number } | null; update: boolean;
}
export interface RegistryListing { ok: boolean; reason?: string; agents: RegistryAgent[]; host?: string; platform?: string; source?: string; fetched_at?: number; stale?: boolean; count?: number }
export interface RegistryInstall { ok: boolean; reason?: string; installed?: boolean; name?: string; version?: string; how?: string; verified?: boolean | null; path?: string | null; note?: string; first_start?: string | null }
/** One agent definition: what a profile's lead, a coder and the chat agent each are. */
export interface Definition {
  adapter: string; model?: string | null; effort?: string | null; endpoint?: string; context?: number; permission_mode?: string; timeout?: number;
  flags?: string[]; env?: Record<string, string>; mcp_servers?: Record<string, { command: string; args?: string[]; env?: Record<string, string> }>;
}

type Q = Record<string, unknown>;

export const work = {
  meta: () => req<WorkMeta>("GET", "/work/meta"),
  counts: () => req<WorkCounts>("GET", "/work/counts"),
  search: (q: string) => req<{ issues: (IssueRef & { priority: number })[]; goals: { id: string; name: string; project: string }[]; pages: { id: string; title: string; project: string }[] }>("GET", "/work/search", undefined, { q }),
  issues: (f: Q) => req<{ issues: Issue[] }>("GET", "/issues", undefined, f).then((r) => r.issues),
  focus: (project?: string) => req<{ issues: Issue[]; groups: string[] }>("GET", "/issues/focus", undefined, { project }),
  activity: (p: Q) => req<{ events: IssueEvent[] }>("GET", "/issues/activity", undefined, p).then((r) => r.events),
  labels: (project?: string) => req<{ labels: string[] }>("GET", "/issues/labels", undefined, { project }).then((r) => r.labels),
  issue: (key: string) => req<Issue>("GET", `/issues/${encodeURIComponent(key)}`),
  create: (b: Q) => req<Issue>("POST", "/issues", b),
  update: (key: string, b: Q) => req<Issue>("PATCH", `/issues/${encodeURIComponent(key)}`, b),
  remove: (key: string) => req<{ ok: boolean }>("DELETE", `/issues/${encodeURIComponent(key)}`),
  comment: (key: string, body: string) => req<{ id: string }>("POST", `/issues/${encodeURIComponent(key)}/comment`, { body }),
  link: (key: string, to: string, kind: string, remove = false) => req<{ ok: boolean }>("POST", `/issues/${encodeURIComponent(key)}/link`, { to, kind, remove }),
  triage: (key: string, b: Q) => req<Issue>("POST", `/issues/${encodeURIComponent(key)}/triage`, b),
  applySuggestion: (key: string) => req<Issue>("POST", `/issues/${encodeURIComponent(key)}/suggestion/apply`, {}),
  triagePass: (project: string) => req<{ mode: string }>("GET", `/projects/${project}/triage_pass`).then((r) => r.mode),
  setTriagePass: (project: string, mode: string) => req<{ mode: string }>("POST", `/projects/${project}/triage_pass`, { mode }).then((r) => r.mode),
  subscribe: (key: string, on: boolean) => req<{ subscribers: string[] }>("POST", `/issues/${encodeURIComponent(key)}/subscribe`, { on }),
  start: (key: string, b: Q) => req<{ ok: boolean; run?: string; kind?: string; needs_approval?: boolean; note?: string }>("POST", `/issues/${encodeURIComponent(key)}/start`, b),
  goals: (project?: string) => req<{ goals: Goal[] }>("GET", "/goals", undefined, { project }).then((r) => r.goals),
  goal: (id: string) => req<Goal>("GET", `/goals/${id}`),
  goalProgress: (id: string) => req<GoalProgress>("GET", `/goals/${id}/progress`),
  createGoal: (b: Q) => req<Goal>("POST", "/goals", b),
  updateGoal: (id: string, b: Q) => req<Goal>("PATCH", `/goals/${id}`, b),
  postGoalUpdate: (id: string, body: string, health?: string) => req<Goal>("POST", `/goals/${id}/updates`, { body, health: health || null }),
  removeGoal: (id: string) => req<{ ok: boolean }>("DELETE", `/goals/${id}`),
  waves: (project: string) => req<{ waves: Wave[] }>("GET", "/waves", undefined, { project }).then((r) => r.waves),
  wave: (id: string) => req<Wave>("GET", `/waves/${id}`),
  createWave: (b: Q) => req<Wave>("POST", "/waves", b),
  closeWave: (id: string) => req<Wave>("POST", `/waves/${id}/close`),
  removeWave: (id: string) => req<{ ok: boolean }>("DELETE", `/waves/${id}`),
  pages: (project: string) => req<{ pages: PageRow[] }>("GET", "/pages", undefined, { project }).then((r) => r.pages),
  page: (id: string) => req<Page>("GET", `/pages/${id}`),
  savePage: (b: Q) => req<Page>("POST", "/pages", b),
  removePage: (id: string) => req<{ ok: boolean }>("DELETE", `/pages/${id}`),
  mail: (p: Q) => req<{ mail: Mail[] }>("GET", "/mail", undefined, p).then((r) => r.mail),
  sendMail: (b: Q) => req<{ id: string }>("POST", "/mail", b),
  readMail: (ids: string[]) => req<{ read: number }>("POST", "/mail/read", { ids }),
  notifications: (tab: string) => req<{ items: Notification[]; unread: number; priority: number }>("GET", "/notifications", undefined, { tab }),
  mark: (ids: string[] | null, action: string, hours?: number) => req<{ changed: number }>("POST", "/notifications/mark", { ids, action, hours }),
  views: (project?: string) => req<{ views: SavedView[] }>("GET", "/views", undefined, { project }).then((r) => r.views),
  saveView: (b: Q) => req<SavedView>("POST", "/views", b),
  removeView: (id: string) => req<{ ok: boolean }>("DELETE", `/views/${id}`),
  rules: (project: string) => req<{ rules: TriageRule[] }>("GET", `/projects/${project}/triage_rules`).then((r) => r.rules),
  saveRule: (project: string, b: Q) => req<TriageRule>("POST", `/projects/${project}/triage_rules`, b),
  removeRule: (id: string) => req<{ ok: boolean }>("DELETE", `/triage_rules/${id}`),
  reviews: (project?: string) => req<{ reviews: Review[] }>("GET", "/reviews", undefined, { project }).then((r) => r.reviews),
  sendBack: (tid: string, note: string) => req<{ ok: boolean }>("POST", `/reviews/${tid}/send_back`, { note }),
};

export const catalogApi = {
  get: () => req<{ packs: Pack[]; enabled: string[]; roles: string[] }>("GET", "/catalog"),
  specialists: (p: Q = {}) => req<{ specialists: Specialist[] }>("GET", "/catalog/specialists", undefined, p).then((r) => r.specialists),
  specialist: (id: string, project?: string) => req<Specialist>("GET", `/catalog/specialists/${id}`, undefined, { project }),
  /** Turn a pack on or off; `specialists` names the ones that are on (all of them when it is left out). */
  toggle: (name: string, enabled: boolean, specialists?: string[]) => req<{ enabled: string[]; pack: Pack }>("POST", `/catalog/packs/${name}`, specialists ? { enabled, specialists } : { enabled }),
  importPack: (source: string, name?: string) => req<Pack>("POST", "/catalog/import", { source, name: name || null }),
  remove: (name: string) => req<{ ok: boolean }>("DELETE", `/catalog/packs/${name}`),
  staffing: (project?: string) => req<{ requests: StaffingRequest[] }>("GET", "/staffing", undefined, { project }).then((r) => r.requests),
  answer: (id: string, b: Q) => req<StaffingRequest & { how?: string }>("POST", `/staffing/${id}/answer`, b),
  memory: (project: string) => req<{ staffing: Record<string, string> }>("GET", `/projects/${project}/staffing`).then((r) => r.staffing),
  remember: (project: string, role: string, choice: string | null) => req<{ staffing: Record<string, string> }>("POST", `/projects/${project}/staffing`, { role, choice }).then((r) => r.staffing),
  scope: (project: string) => req<{ targets: string[] }>("GET", `/projects/${project}/security`).then((r) => r.targets),
  setScope: (project: string, targets: string[]) => req<{ targets: string[] }>("POST", `/projects/${project}/security`, { targets }).then((r) => r.targets),
};

export const connectApi = {
  endpoints: () => req<{ endpoints: Endpoint[]; formats: string[] }>("GET", "/endpoints").then((r) => r.endpoints),
  saveEndpoint: (b: Q) => req<Endpoint>("POST", "/endpoints", b),
  removeEndpoint: (name: string) => req<{ ok: boolean }>("DELETE", `/endpoints/${name}`),
  probe: (b: Q) => req<{ ok: boolean; error?: string; models: { id: string; context: number | null }[]; key_present?: boolean }>("POST", "/local/endpoints/probe", b),
  harnesses: () => req<{ ok: boolean; harnesses: Harness[]; host?: string }>("GET", "/local/harnesses").then((r) => r.harnesses),
  saveHarness: (b: Q) => req<{ ok: boolean }>("POST", "/harnesses", b),
  removeHarness: (name: string) => req<{ ok: boolean }>("DELETE", `/harnesses/${name}`),
  registry: (refresh = false) => req<RegistryListing>("GET", "/local/registry", undefined, refresh ? { refresh: "true" } : undefined),
  registryInstall: (id: string, allow_unverified = false) => req<RegistryInstall>("POST", "/local/registry/install", { id, allow_unverified }),
  shell: (project: string | null, host: string | null) => req<{ id: string }>("POST", "/shells", { project, host }),
  closeShell: (id: string) => req<{ ok: boolean }>("POST", `/shells/${id}/close`),
};

/**
 * Load something the Work tab shows and keep it fresh: again whenever the hub says the tracker changed (the `stamp`
 * that rides on the event stream), and again when `deps` change. `reload` is for right after a write of your own.
 */
export function useWork<T>(load: () => Promise<T>, deps: unknown[]): { data: T | undefined; error: string | null; reload: () => Promise<void>; loading: boolean } {
  const stamp = useStore((s) => s.work?.stamp || "");
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const seq = useRef(0);
  const loadRef = useRef(load);
  loadRef.current = load;
  const reload = useCallback(async () => {
    const n = ++seq.current;
    try {
      const d = await loadRef.current();
      if (n === seq.current) { setData(d); setError(null); }
    } catch (e) {
      if (n === seq.current) setError(String((e as Error).message || e));
    } finally {
      if (n === seq.current) setLoading(false);
    }
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setLoading(true); reload(); }, deps);
  useEffect(() => { if (stamp) reload(); }, [stamp, reload]);
  return { data, error, reload, loading };
}

export function ago(ts: number | null | undefined, now = Date.now() / 1000): string {
  if (!ts) return "";
  const s = Math.max(0, now - ts);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)}d`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** `3m ago`, `2d ago`, `just now`. */
export function since(ts: number | null | undefined): string {
  const a = ago(ts);
  return !a ? "" : a === "now" ? "just now" : /^\d/.test(a) ? `${a} ago` : `on ${a}`;
}

export function day(ts: number): string {
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** A stable, quiet colour for a label, from its name. */
export function labelHue(name: string): number {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 360;
  return h;
}
