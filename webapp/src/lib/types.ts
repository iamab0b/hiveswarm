export type TaskState =
  | "pending" | "classifying" | "classified" | "assigned" | "claimed" | "running" | "verifying"
  | "done" | "failed" | "blocked" | "abandoned";

export type AttentionKind = "permission" | "question" | "input" | "usage_limit" | "budget" | "handoff" | "failed" | "directive" | "stalled" | "untested";

/** How many turns and tokens a run may use; `from` says where each part was set. */
export interface Budget { turns?: number; tokens?: number; from?: Record<string, string> }

export interface Attention {
  kind: AttentionKind;
  summary: string;
  detail?: string;
  options?: string[];
  risk?: string;
  since?: number;
  ref?: string;
  /** kind "budget": which part ran out, its limit, and whether the turn it was in was stopped */
  part?: "turns" | "tokens";
  limit?: number;
  interrupted?: boolean;
}

export interface TaskFlag {
  kind: string;
  summary: string;
  detail?: string;
  ref?: string;
  since?: number;
}

export interface Directive {
  id: string;
  task_id: string | null;
  project: string | null;
  text: string;
  every_tools: number;
  every_minutes: number;
  check: boolean;
  created_by?: string | null;
  created_at: number;
  active: boolean;
  fires: number;
  violations: number;
  last_fired_at?: number | null;
  last_result?: string | null;
}

export interface SessionInfo {
  agent?: string | null;
  permission_mode?: string;
  turn?: "starting" | "working" | "waiting" | "idle" | "exited";
  attention?: Attention | null;
  host?: string | null;
  tmux?: string | null;
  name?: string | null;
  claude_session_id?: string | null;
  transcript_path?: string | null;
  unread?: number;
  turns?: number;
  /** tokens the model read and wrote so far (Claude Code sessions) */
  tokens?: number;
  budget?: Budget | null;
  /** set while it is at its budget: nothing is approved or sent on for you */
  over_budget?: string | null;
  asks?: number;
  auto_approved?: number;
  lead?: boolean;
  persistent?: boolean;
  /** "chat" for a chat agent's session (the terminal at Home, or beside a project's lead) */
  role?: "chat" | "shell" | null;
  /** the agent definition a chat agent runs with (harness, model, effort, endpoint …), set on the hub */
  definition?: { adapter?: string; model?: string | null; effort?: string | null; endpoint?: string } | null;
  /** the catalog specialist this session works as */
  specialist?: string | null;
  /** security testing: the only targets this session may touch */
  scope?: string[] | null;
  model?: string | null;
  effort?: string | null;
  started_at?: number | null;
  continued_from?: string;
  continued_in?: string;
}

export interface Task {
  id: string;
  project: string;
  spec: string;
  acceptance: string | null;
  repo_path: string;
  base_ref: string;
  state: TaskState;
  kind: "task" | "session";
  session?: string | SessionInfo | null;
  claimed_by: string | null;
  attempts: number;
  max_attempts: number;
  created_at: number;
  updated_at: number;
  worktree?: string | null;
  lease_expires?: number | null;
  preferred_agent?: string | null;
  flags?: string | TaskFlag[] | null;
  /** the budget asked for with this run, as JSON */
  budget?: string | null;
}

export interface Attempt {
  id: string;
  task_id: string;
  agent: string;
  model?: string | null;
  started_at: number;
  ended_at?: number | null;
  outcome?: string | null;
  wall_seconds?: number | null;
  tokens_in?: number | null;
  tokens_out?: number | null;
  diff_stat?: string | null;
  verifier_log?: string | null;
  branch?: string | null;
  steps?: number | null;
  step_avg_s?: number | null;
  step_p90_s?: number | null;
  step_max_s?: number | null;
  slow_steps?: number | null;
  silence_max_s?: number | null;
  first_action_s?: number | null;
}

export interface Classification {
  task_type: string;
  type_conf: number;
  difficulty: number;
  difficulty_conf: number;
  is_multistep?: number;
  needs_tools?: number;
  source: string;
}

export interface TaskDetail {
  task: Task;
  classification: Classification | null;
  attempts: Attempt[];
}

export interface FeedEntry {
  id: number;
  task_id: string;
  seq: number;
  ts: number;
  source: string;
  chunk: string;
}

export interface LogEntry {
  seq: number;
  ts: number;
  source: string;
  chunk: string;
}

export interface Agent {
  agent_id: string;
  host: string | null;
  capabilities: string[];
  last_seen: number;
  registered_at: number;
  capacity: number;
  desired_capacity?: number | null;
  provider?: string | null;
  model?: string | null;
  effort?: string | null;
  /** lanes the worker's own worker.toml asks for (`concurrency`); null before a 0.2.1 worker registers */
  configured?: number | null;
  /** the profile that wrote this agent's table; its lanes work for the projects on that profile */
  profile?: string | null;
  alive: boolean;
  busy: number;
  /** a lane the hub runs itself ([workers.prime_agent] / [workers.local_direct] in the hub's config.toml): one lane, no live count */
  local?: boolean;
  where?: string;
}

/** An `[agents.<name>]` table in this machine's worker.toml. `profile` names the profile that wrote it. */
export interface LocalAgent {
  name: string;
  adapter: string;
  model: string | null;
  effort: string | null;
  concurrency: number;
  enabled: boolean;
  installed: boolean;
  binary: string;
  profile?: string | null;
}

export interface AdapterInfo {
  name: string;
  installed: boolean;
  efforts: string[];
  effort_supported: boolean;
  /** what `model` may be set to: a published list (claude_code, codex, gemini) or what the CLI itself lists; empty = free text */
  models: string[];
  models_from?: string | null;
  /** builtin, plugin, or a harness declared on the hub: a command-line template (cli) or an Agent Client Protocol agent (acp) */
  kind?: string;
  /** it can run in a terminal, so it can lead and be opened as a session */
  sessions?: boolean;
  /** it can be the chat agent */
  chat?: boolean;
  declared?: boolean;
}

export interface LocalAgentsInfo {
  ok: boolean;
  reason?: string;
  path?: string;
  host?: string;
  agents: LocalAgent[];
  adapters: AdapterInfo[];
}

export interface ProjectSettings {
  name: string;
  agents: string[];
  ruleset: string;
  ruleset_intensity: string;
  ruleset_set: boolean;
  profile: string | null;
  lanes: Record<string, number>;
  started: boolean;
  task_count: number;
  budget: Budget;
  budget_default: Budget;
}

/** One role of a profile: what runs it. */
export interface ProfileRole {
  adapter: string;
  model: string | null;
  effort: string | null;
  agent_id?: string;
  live?: Agent | null;
  /** the rest of an agent definition; all optional */
  endpoint?: string;
  context?: number;
  permission_mode?: string;
  timeout?: number;
  max_turns?: number;
  max_tokens?: number;
  flags?: string[];
  env?: Record<string, string>;
  mcp_servers?: Record<string, { command: string; args?: string[]; env?: Record<string, string> }>;
}

export interface ProfileCoder extends ProfileRole {
  key: string;
  agent_id: string;
  count: number;
  default_count?: number;
  hub: boolean;
}

/** A profile as the hub keeps it: which models lead and code, and the projects on it. */
export interface SwarmProfile {
  name: string;
  note: string;
  error?: string | null;
  lead: ProfileRole | null;
  coders: ProfileCoder[];
  used_by: { project: string; started: boolean }[];
  locked: boolean;
  /** the profile a project started from the chat agent gets when none is named */
  default?: boolean;
}

export interface ProfileInput {
  name: string;
  note?: string;
  lead: Record<string, unknown> & { adapter: string };
  coders: (Record<string, unknown> & { adapter: string; count: number })[];
}

/** App-wide settings kept in the hub's config.toml. */
export interface AppSettings {
  default_profile: string | null;
  chat: ProfileRole & { error?: string | null };
  chat_efforts: string[];
  budget: Budget;
}

/** A chat agent's session as POST /chats/home and /chats/project/{name} return it. */
export interface ChatRef {
  id: string;
  project: string | null;
  state: TaskState;
  agent?: string | null;
  host?: string | null;
  tmux?: string | null;
  created?: boolean;
  reopened?: boolean;
}

/** An agent CLI on the machine running the app: installed or not, signed in or not. */
export interface Subscription {
  id: string;
  label: string;
  plan: string;
  binary: string;
  installed: boolean;
  signed_in: boolean | null;
  detail: string;
  fix: string;
  tables: string[];
}

/** A project's profile resolved to agent ids, effective lane counts and live rows. */
export interface ProjectProfile {
  project: string;
  profile: string | null;
  started: boolean;
  task_count: number;
  locked: boolean;
  resolved: { name: string; note?: string; error?: string | null; lead: ProfileRole | null; coders: ProfileCoder[] } | null;
}

export interface InboxItem {
  id: string;
  kind: "task" | "session";
  project: string;
  state: TaskState;
  agent: string | null;
  spec: string;
  updated_at: number;
  turn?: string;
  unread?: number;
  attention: Attention;
}

export interface Summary {
  tasks: Record<string, number>;
  attempts_24h: Record<string, number>;
  by_agent_24h?: Record<string, Record<string, number>>;
  dispatcher_alive: boolean;
  agents_alive: string[];
  cache?: { hits?: number; entries?: number };
}

export interface LocalCopy {
  host: string;
  path: string;
  win_path?: string | null;
  head?: string | null;
  synced_at?: number | null;
  dirty: boolean;
  ahead: number;
  behind: number;
  note?: string | null;
}

export interface Project {
  repo_path: string;
  verify_image?: string;
  acceptance_templates?: string[];
  posture?: string;
  head?: string | null;
  branch?: string | null;
  local?: LocalCopy | null;
  ruleset?: string;
  deferred_open?: number;
  paused?: boolean;
  profile?: string | null;
  started?: boolean;
}

export interface Plan {
  project: string;
  text: string;
  updated_at: number;
  updated_by: string | null;
}

export interface Pause {
  project: string;
  paused_at: number;
  paused_by: string | null;
  reason: string | null;
}

export interface DeferredItem {
  id: string;
  project: string;
  task_id: string | null;
  attempt_id: string | null;
  agent: string | null;
  text: string;
  created_at: number;
  resolved_at: number | null;
  resolved_by: string | null;
  note: string | null;
}

export interface RulesetRow {
  ruleset: string;
  n: number;
  passes: number;
  pass_rate: number | null;
  avg_lines: number | null;
  avg_wall_s: number | null;
  untested: number;
}

export interface LocalInfo {
  product?: string;
  version?: string;
  hostname: string;
  tmux: boolean;
  tmux_alive: boolean;
  daemon: string;
}

export interface StatRow {
  agent: string;
  task_type: string;
  diff_band: number;
  n: number;
  pass_rate?: number;
  passes?: number;
  fails?: number;
  avg_seconds?: number;
  avg_usd?: number;
  [k: string]: unknown;
}

export type AgentStatus = "healthy" | "slow" | "failing" | "unknown";

export interface AgentCell {
  agent: string;
  task_type: string;
  n: number;
  passes: number;
  fails: number;
  pass_rate: number | null;
  pass_estimate: number | null;
  avg_wall_s: number | null;
  avg_step_s: number | null;
  p90_step_s: number | null;
  max_step_s: number | null;
  steps: number;
  slow_steps: number;
  slow_step_rate: number | null;
  silence_max_s: number | null;
  first_action_s: number | null;
  trend: number | null;
  last_at: number;
  status: AgentStatus;
  why: string;
  probation: boolean;
}

export interface AgentSummary {
  agent: string;
  n: number;
  passes: number;
  pass_rate: number | null;
  avg_wall_s: number | null;
  avg_step_s: number | null;
  steps: number;
  slow_steps: number;
  slow_step_rate: number | null;
  status: AgentStatus;
  probation: { task_type: string; status: AgentStatus; why: string }[];
}

export interface AgentTable {
  cells: AgentCell[];
  agents: AgentSummary[];
  slow_step_s: number;
  at: number;
}

export interface LiveStep {
  open_step: { tool: string; since: number; seq: number; seconds: number } | null;
  last_activity: number | null;
  idle_s: number | null;
  steps?: number;
  slow_steps?: number;
}
