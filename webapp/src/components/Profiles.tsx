import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { connectApi, type Endpoint } from "@/lib/work";
import { useStore } from "@/lib/store";
import type { AdapterInfo, Agent, AppSettings, LocalAgentsInfo, ProfileCoder, ProfileRole, ProjectProfile, SwarmProfile } from "@/lib/types";
import { agentLabel, cn } from "@/lib/utils";
import { AgentChip, EmptyState } from "./bits";
import { budgetOf, budgetText, parseCount, sayBudget, sayTokens, type BudgetText } from "./Budget";
import { DEFAULT, ModelPicker, effortOptions } from "./LocalAgents";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "./ui/dialog";
import { Input, Label, Select, Textarea, Tip } from "./ui/fields";

const MAX_COUNT = 32;
const HUB_ADAPTERS = ["prime_agent", "local_direct"];

/** What a role runs, after the adapter's name: `opus · effort max`. */
export function roleText(r: ProfileRole | null | undefined): string {
  if (!r) return "";
  return [r.model || "default model", r.effort ? `effort ${r.effort}` : null, r.endpoint ? `via ${r.endpoint}` : null].filter(Boolean).join(" · ");
}

/** One line for a whole profile: `Claude Code opus max leads · Claude Code opus medium ×2, Codex ×1`. */
export function profileLine(p: { lead: ProfileRole | null; coders: ProfileCoder[] }): string {
  const role = (r: ProfileRole | null) => (r ? [agentLabel(r.adapter), r.model, r.effort].filter(Boolean).join(" ") : "?");
  const coders = p.coders.map((c) => `${role(c)} ×${c.count}`).join(", ");
  return `${role(p.lead)} leads · ${coders}`;
}

function RoleState({ live, hub, idle }: { live?: Agent | null; hub?: boolean; idle?: string }) {
  if (!live) return <span className="whitespace-nowrap text-meta">{hub ? "hub lane not reachable" : idle || "starts with a project"}</span>;
  const word = hub ? (live.alive ? "up" : "down") : live.alive ? "alive" : "gone";
  return (
    <span className="flex items-center gap-2 whitespace-nowrap">
      <span className={cn("flex items-center gap-1.5 text-[12px]", live.alive ? "text-muted" : "text-danger")}><span className={cn("h-1.5 w-1.5 rounded-full", live.alive ? "bg-success" : "bg-danger")} />{word}</span>
      {live.alive ? <span className="num text-meta">{live.busy || 0} of {live.capacity ?? 1} busy</span> : null}
    </span>
  );
}

function Stepper({ value, onChange, min = 0, max = MAX_COUNT, label }: { value: number; onChange: (n: number) => void; min?: number; max?: number; label: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <Button size="icon-xs" variant="secondary" aria-label={`fewer ${label}`} disabled={value <= min} onClick={() => onChange(value - 1)}>−</Button>
      <span className="num w-6 text-center text-[13px] font-semibold text-fg">{value}</span>
      <Button size="icon-xs" variant="secondary" aria-label={`more ${label}`} disabled={value >= max} onClick={() => onChange(value + 1)}>+</Button>
    </span>
  );
}

export interface ProfileView {
  name: string;
  note?: string;
  error?: string | null;
  lead: ProfileRole | null;
  coders: ProfileCoder[];
}

/** A profile as one card: the lead's row, a hairline, then a row per coder. `onCount` adds a ×n stepper
 *  to each coder (the per-project lane count); `right` goes into the header's action slot. */
export function ProfileCard({ p, agents, right, onCount, className, compact, idle }: { p: ProfileView; agents: Agent[]; right?: React.ReactNode; onCount?: (c: ProfileCoder, n: number) => void; className?: string; compact?: boolean; idle?: string }) {
  const live = (id?: string) => (id ? agents.find((a) => a.agent_id === id) : undefined);
  const row = (role: string, r: ProfileRole | null, opts: { lead?: boolean; coder?: ProfileCoder } = {}) => (
    <div key={role + (opts.coder?.key || "")} className="flex h-9 items-center gap-3 px-4 text-[12.5px]" data-role={role}>
      <span className="w-10 shrink-0 text-label">{role}</span>
      <span className="shrink-0">{r ? <AgentChip agent={r.agent_id || r.adapter} provider={r.adapter} label={agentLabel(r.adapter)} lead={opts.lead} size="sm" /> : <span className="text-meta">—</span>}</span>
      <span className="min-w-0 flex-1 truncate text-muted">{r?.model ? <span className="mono text-fg">{r.model}</span> : <span>default model</span>}{r?.effort ? <> · effort {r.effort}</> : null}
        {r?.endpoint ? <> · via <span className="text-fg">{r.endpoint}</span></> : null}{r?.context ? <> · {Math.round(r.context / 1000)}k context</> : null}
        {r?.max_turns || r?.max_tokens ? <> · budget {sayBudget({ turns: r.max_turns, tokens: r.max_tokens })}</> : null}
        {r && (r.flags?.length || r.env || r.mcp_servers || r.permission_mode || r.timeout) ? <span className="text-dim"> · more set</span> : null}</span>
      {opts.coder ? (
        <span className="num shrink-0 text-[12px] text-fg">
          {onCount && !opts.coder.hub ? <Stepper value={opts.coder.count} onChange={(n) => onCount(opts.coder!, n)} label={`${agentLabel(opts.coder.adapter)} lanes`} /> : <>×{opts.coder.count}</>}
        </span>
      ) : null}
      <span className="shrink-0"><RoleState live={live(r?.agent_id)} hub={opts.coder?.hub} idle={idle} /></span>
    </div>
  );
  return (
    <Card className={cn("overflow-hidden", className)} data-profile-card={p.name}>
      {!compact ? (
        <div className="flex min-h-9 items-center gap-2 border-b border-border px-4">
          <span className="shrink-0 text-[13px] font-medium text-fg">{p.name}</span>
          {p.note ? <span className="min-w-0 truncate text-[12px] text-muted">{p.note}</span> : null}
          {right ? <div className="ml-auto flex shrink-0 items-center gap-1 whitespace-nowrap">{right}</div> : null}
        </div>
      ) : null}
      {p.error ? <div className="px-4 py-3 text-[12px] text-danger">{p.error}</div> : (
        <>
          {row("lead", p.lead, { lead: true })}
          <div className="border-t border-border" />
          {p.coders.map((c) => row("coder", c, { coder: c }))}
        </>
      )}
    </Card>
  );
}

// ── editor ──────────────────────────────────────────────────────────────

/** The part of an agent definition beyond harness, model and effort, as the text you type into its fields. */
export interface Extra { endpoint: string; context: string; permission_mode: string; timeout: string; max_turns: string; max_tokens: string; flags: string; env: string; mcp: string }
const NO_EXTRA: Extra = { endpoint: "", context: "", permission_mode: "", timeout: "", max_turns: "", max_tokens: "", flags: "", env: "", mcp: "" };
type RoleDraft = { adapter: string; model: string; effort: string; extra: Extra };
type CoderDraft = RoleDraft & { count: number; id: number };
let nextId = 1;
const NONE = "__none__";

export function extraFrom(r: ProfileRole | null | undefined): Extra {
  if (!r) return { ...NO_EXTRA };
  return {
    endpoint: r.endpoint || "", context: r.context ? String(r.context) : "", permission_mode: r.permission_mode || "", timeout: r.timeout ? String(r.timeout) : "",
    max_turns: r.max_turns ? String(r.max_turns) : "", max_tokens: r.max_tokens ? sayTokens(r.max_tokens) : "",
    flags: (r.flags || []).map((f) => (/\s/.test(f) ? JSON.stringify(f) : f)).join(" "),
    env: Object.entries(r.env || {}).map(([k, v]) => `${k}=${v}`).join("\n"),
    mcp: Object.entries(r.mcp_servers || {}).map(([n, s]) => `${n} = ${[s.command, ...(s.args || [])].join(" ")}`).join("\n"),
  };
}

/** The fields of an Extra as the hub wants them; what is empty is left out. */
export function extraTo(x: Extra): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (x.endpoint) out.endpoint = x.endpoint;
  if (x.context.trim()) out.context = Number(x.context.replace(/[, _]/g, "").replace(/k$/i, "000"));
  if (x.permission_mode) out.permission_mode = x.permission_mode;
  if (x.timeout.trim()) out.timeout = Number(x.timeout);
  if (x.max_turns.trim()) out.max_turns = parseCount(x.max_turns) ?? x.max_turns;
  if (x.max_tokens.trim()) out.max_tokens = parseCount(x.max_tokens) ?? x.max_tokens;
  if (x.flags.trim()) out.flags = x.flags.trim();
  const env: Record<string, string> = {};
  for (const line of x.env.split("\n")) {
    const m = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/);
    if (m) env[m[1]] = m[2];
  }
  if (Object.keys(env).length) out.env = env;
  const mcp: Record<string, { command: string; args: string[] }> = {};
  for (const line of x.mcp.split("\n")) {
    const m = line.match(/^\s*([A-Za-z0-9_-]+)\s*=\s*(\S+)\s*(.*)$/);
    if (m) mcp[m[1]] = { command: m[2], args: m[3].trim() ? m[3].trim().split(/\s+/) : [] };
  }
  if (Object.keys(mcp).length) out.mcp_servers = mcp;
  return out;
}

export function extraCount(x: Extra): number {
  return Object.values(x).filter((v) => v.trim()).length;
}

/** Everything else an agent definition can say: where its model is served, how much context it has, and how its
 *  harness is started. All of it is optional. */
export function MoreFields({ x, onChange, endpoints, harness, budget }: { x: Extra; onChange: (x: Extra) => void; endpoints: Endpoint[]; harness?: AdapterInfo; budget?: boolean }) {
  const ep = endpoints.find((e) => e.name === x.endpoint);
  return (
    <div className="grid gap-3 rounded-md border border-border bg-surface-2/60 p-3 sm:grid-cols-2 lg:grid-cols-4" data-more-fields>
      <div>
        <Label hint={ep ? ep.format : "the harness's own"}>API endpoint</Label>
        <Select value={x.endpoint || NONE} onChange={(v) => onChange({ ...x, endpoint: v === NONE ? "" : v })} className="h-8"
          options={[{ value: NONE, label: "The harness's own sign-in" }, ...endpoints.map((e) => ({ value: e.name, label: e.name, hint: e.base_url.replace(/^https?:\/\//, "") }))]} />
      </div>
      <div><Label hint="tokens; routing skips a task that will not fit">Context length</Label><Input value={x.context} onChange={(e) => onChange({ ...x, context: e.target.value })} placeholder="e.g. 200000" data-context /></div>
      <div>
        <Label hint="for its sessions">Permission mode</Label>
        <Select value={x.permission_mode || NONE} onChange={(v) => onChange({ ...x, permission_mode: v === NONE ? "" : v })} className="h-8"
          options={[{ value: NONE, label: "auto (risky actions ask you)" }, { value: "ask", label: "ask (every action asks you)" }, { value: "acceptEdits", label: "accept edits" }, { value: "bypass", label: "bypass (asks nothing)" }]} />
      </div>
      <div><Label hint="seconds, headless tasks">Timeout</Label><Input value={x.timeout} onChange={(e) => onChange({ ...x, timeout: e.target.value })} placeholder="1800" /></div>
      {budget ? <div><Label hint="per run, then it asks you">Turn budget</Label><Input value={x.max_turns} onChange={(e) => onChange({ ...x, max_turns: e.target.value })} placeholder="no limit" data-max-turns /></div> : null}
      {budget ? <div><Label hint="per run, e.g. 2M">Token budget</Label><Input value={x.max_tokens} onChange={(e) => onChange({ ...x, max_tokens: e.target.value })} placeholder="no limit" data-max-tokens /></div> : null}
      <div className="sm:col-span-2"><Label hint="added to the harness's command line">Flags</Label><Input value={x.flags} onChange={(e) => onChange({ ...x, flags: e.target.value })} placeholder="--add-dir ../shared" className="mono" data-flags /></div>
      <div><Label hint="one KEY=value per line">Environment</Label><Textarea value={x.env} onChange={(e) => onChange({ ...x, env: e.target.value })} rows={2} className="mono text-[12px]" placeholder="HTTPS_PROXY=http://proxy:3128" /></div>
      <div><Label hint="one name = command per line">MCP servers</Label><Textarea value={x.mcp} onChange={(e) => onChange({ ...x, mcp: e.target.value })} rows={2} className="mono text-[12px]" placeholder="docs = npx -y @acme/docs-mcp" /></div>
      {harness && harness.kind && !["builtin", "plugin"].includes(harness.kind) ? <div className="text-[11.5px] leading-4 text-dim sm:col-span-2 lg:col-span-4">{harness.name} is a harness declared under Connections ({harness.kind === "acp" ? "an Agent Client Protocol agent" : "a command-line template"}).</div> : null}
    </div>
  );
}

function RoleFields({ r, onChange, adapters, adapterOptions, disabled, endpoints }: { r: RoleDraft; onChange: (r: RoleDraft) => void; adapters: AdapterInfo[]; adapterOptions: { value: string; label: string }[]; disabled?: boolean; endpoints?: Endpoint[] }) {
  const base = adapters.find((a) => a.name === r.adapter);
  const hub = HUB_ADAPTERS.includes(r.adapter);
  // through an endpoint, the models to choose from are the endpoint's
  const ep = (endpoints || []).find((e) => e.name === r.extra.endpoint);
  const info = ep && base && Object.keys(ep.models).length ? { ...base, models: Object.keys(ep.models) } : base;
  return (
    <>
      <Select value={r.adapter} onChange={(v) => onChange({ adapter: v, model: "", effort: "", extra: r.extra })} options={adapterOptions} className={cn("h-8", disabled && "pointer-events-none opacity-60")} />
      {hub ? <span className="flex h-8 items-center text-[12px] text-muted">the hub's own model</span> : (
        <span className={cn(disabled && "pointer-events-none opacity-60")}><ModelPicker adapter={info} value={r.model} onChange={(v) => onChange({ ...r, model: v })} className="h-8 w-full" /></span>
      )}
      {info?.effort_supported && !hub ? (
        <Select value={r.effort || DEFAULT} placeholder="default" onChange={(v) => onChange({ ...r, effort: v === DEFAULT ? "" : v })} options={effortOptions(info)} className={cn("h-8", disabled && "pointer-events-none opacity-60")} />
      ) : <span className="flex h-8 items-center text-meta">{hub ? "" : "no effort setting"}</span>}
    </>
  );
}

function fromProfile(p: SwarmProfile | null): { name: string; note: string; lead: RoleDraft; coders: CoderDraft[] } {
  const role = (r: ProfileRole | null | undefined, adapter = "claude_code"): RoleDraft => ({ adapter: r?.adapter || adapter, model: r?.model || "", effort: r?.effort || "", extra: extraFrom(r) });
  return {
    name: p?.name || "",
    note: p?.note || "",
    lead: role(p?.lead),
    coders: p?.coders.length ? p.coders.map((c) => ({ ...role(c), count: c.count, id: nextId++ })) : [{ adapter: "claude_code", model: "", effort: "", extra: { ...NO_EXTRA }, count: 1, id: nextId++ }],
  };
}

/** Create or change a profile. One a started project runs on can only change its note; "save as a copy" makes a new one. */
export function ProfileEditor({ open, onOpenChange, initial, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; initial: SwarmProfile | null; onSaved: (p: SwarmProfile) => void }) {
  const agents = useStore((s) => s.agents);
  const [info, setInfo] = useState<LocalAgentsInfo | null>(null);
  const [d, setD] = useState(() => fromProfile(initial));
  const [copy, setCopy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [endpoints, setEndpoints] = useState<Endpoint[]>([]);
  const [more, setMore] = useState<Record<string, boolean>>({});
  useEffect(() => {
    if (!open) return;
    setD(fromProfile(initial));
    setCopy(false);
    setMore({});
    api.localAgents().then(setInfo).catch(() => setInfo({ ok: false, agents: [], adapters: [] }));
    connectApi.endpoints().then(setEndpoints).catch(() => setEndpoints([]));
  }, [open, initial]);
  const adapters = info?.adapters || [];
  const cli = adapters.filter((a) => a.installed);
  const hubLanes = agents.filter((a) => a.local);
  const allOptions = useMemo(() => (cli.length ? cli : adapters).map((a) => ({ value: a.name, label: agentLabel(a.name), sessions: a.sessions !== false })), [cli, adapters]);
  const leadOptions = useMemo(() => allOptions.filter((a) => a.sessions), [allOptions]);  // a lead runs in a terminal
  const coderOptions = useMemo(() => [...allOptions, ...hubLanes.map((a) => ({ value: a.agent_id, label: `${agentLabel(a.agent_id)} (hub lane)` }))], [allOptions, hubLanes]);
  const locked = !!initial?.locked && !copy;
  const nameOk = /^[A-Za-z0-9_-]{1,24}$/.test(d.name);
  const save = async () => {
    setSaving(true);
    try {
      const r = await api.setProfile({
        name: d.name.trim(), note: d.note.trim(),
        lead: { adapter: d.lead.adapter, model: d.lead.model || null, effort: d.lead.effort || null, ...extraTo(d.lead.extra) },
        coders: d.coders.map((c) => ({ adapter: c.adapter, model: c.model || null, effort: c.effort || null, count: c.count, ...(HUB_ADAPTERS.includes(c.adapter) ? {} : extraTo(c.extra)) })),
      });
      toast(initial && !copy ? `Profile ${r.name} saved` : `Profile ${r.name} created`);
      onSaved(r);
      onOpenChange(false);
    } catch (e) {
      toast.error(String((e as Error).message));
    } finally {
      setSaving(false);
    }
  };
  const setCoder = (id: number, patch: Partial<CoderDraft>) => setD({ ...d, coders: d.coders.map((c) => (c.id === id ? { ...c, ...patch } : c)) });
  const grid = "grid grid-cols-[48px_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_92px_56px_64px] items-center gap-2";
  const moreButton = (key: string, x: Extra) => (
    <Button size="xs" variant="ghost" onClick={() => setMore((m) => ({ ...m, [key]: !m[key] }))} data-more={key} className={cn(extraCount(x) ? "text-fg" : "")}>{more[key] ? "less" : extraCount(x) ? `more · ${extraCount(x)}` : "more"}</Button>
  );
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide data-profile-editor>
        <DialogHeader title={initial && !copy ? `Profile ${initial.name}` : copy ? `Copy of ${initial?.name}` : "New profile"}
          description="Which agent leads and which coders take the tasks, with lanes per coder. Each is one agent definition: a harness, a model, an effort and, under more, the endpoint its model is served from, its context length and how its harness is started. A project runs on one profile from its first task on." />
        <DialogBody className="max-h-[70vh] overflow-y-auto">
          {locked ? (
            <div className="mb-4 flex items-center gap-3 rounded-md bg-surface-2 px-3 py-2 text-[12px]" data-profile-locked>
              <span className="text-fg">In use by {initial!.used_by.filter((u) => u.started).map((u) => u.project).join(", ")}, which started: only the note can change.</span>
              <span className="flex-1" />
              <Button size="xs" variant="secondary" onClick={() => { setCopy(true); setD({ ...d, name: `${d.name}-2`.slice(0, 24) }); }}>save as a copy</Button>
            </div>
          ) : null}
          <div className="grid gap-4">
            <div className="grid grid-cols-[260px_1fr] gap-3">
              <div>
                <Label hint="letters, digits, - and _">Name</Label>
                <Input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} placeholder="deep" disabled={!!initial && !copy} autoFocus={!initial} data-profile-name />
              </div>
              <div>
                <Label>Note</Label>
                <Input value={d.note} onChange={(e) => setD({ ...d, note: e.target.value })} placeholder="Opus leads, two Opus medium lanes, Codex for tests" />
              </div>
            </div>
            <div className={grid + " text-meta"}>
              <span /><span>harness</span><span>model</span><span>effort</span><span /><span /><span />
            </div>
            <div className={grid} data-role-fields="lead">
              <Label className="mb-0">Lead</Label>
              <RoleFields r={d.lead} onChange={(r) => setD({ ...d, lead: r })} adapters={adapters} adapterOptions={leadOptions} disabled={locked} endpoints={endpoints} />
              <span />{moreButton("lead", d.lead.extra)}<span />
            </div>
            {more.lead ? <div className={cn(locked && "pointer-events-none opacity-60")}><MoreFields x={d.lead.extra} onChange={(x) => setD({ ...d, lead: { ...d.lead, extra: x } })} endpoints={endpoints} harness={adapters.find((a) => a.name === d.lead.adapter)} /></div> : null}
            {d.coders.map((c, i) => (
              <div key={c.id} className="grid gap-2">
                <div className={grid} data-role-fields="coder">
                  <Label className="mb-0">{i === 0 ? "Coders" : ""}</Label>
                  <RoleFields r={c} onChange={(r) => setCoder(c.id, { ...r, count: HUB_ADAPTERS.includes(r.adapter) ? 1 : c.count })} adapters={adapters} adapterOptions={coderOptions} disabled={locked} endpoints={endpoints} />
                  <span className={cn(locked && "pointer-events-none opacity-60")}>{HUB_ADAPTERS.includes(c.adapter) ? <span className="num text-[13px] text-muted">×1</span> : <Stepper value={c.count} onChange={(n) => setCoder(c.id, { count: n })} min={1} label="lanes" />}</span>
                  {HUB_ADAPTERS.includes(c.adapter) ? <span /> : moreButton(`c${c.id}`, c.extra)}
                  <Button size="xs" variant="ghost" className="hover:text-danger" disabled={locked || d.coders.length === 1} onClick={() => setD({ ...d, coders: d.coders.filter((x) => x.id !== c.id) })}>remove</Button>
                </div>
                {more[`c${c.id}`] ? <div className={cn(locked && "pointer-events-none opacity-60")}><MoreFields x={c.extra} onChange={(x) => setCoder(c.id, { extra: x })} endpoints={endpoints} harness={adapters.find((a) => a.name === c.adapter)} budget /></div> : null}
              </div>
            ))}
            <div>
              <Button size="sm" variant="secondary" disabled={locked} onClick={() => setD({ ...d, coders: [...d.coders, { adapter: d.coders[d.coders.length - 1]?.adapter || "claude_code", model: "", effort: "", extra: { ...NO_EXTRA }, count: 1, id: nextId++ }] })}>add coder</Button>
              <span className="ml-3 text-meta">Two coders that run the same thing merge into one with the lanes added.</span>
            </div>
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={!nameOk || saving} onClick={save}>{saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}{copy ? "Create copy" : initial ? "Save" : "Create profile"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ── the Control tab's section ───────────────────────────────────────────

/** The chat agent's definition: one setting for the whole app, because a chat agent exists before any project does.
 *  It can run on Claude Code, on Codex, or on any Agent Client Protocol agent declared under Connections. */
export function ChatSetting({ settings, onChange }: { settings: AppSettings | null; onChange: (s: AppSettings) => void }) {
  const [info, setInfo] = useState<LocalAgentsInfo | null>(null);
  const [endpoints, setEndpoints] = useState<Endpoint[]>([]);
  const [open, setOpen] = useState(false);
  const [x, setX] = useState<Extra>(extraFrom(settings?.chat));
  useEffect(() => {
    const load = () => {
      api.localAgents().then(setInfo).catch(() => setInfo({ ok: false, agents: [], adapters: [] }));
      connectApi.endpoints().then(setEndpoints).catch(() => setEndpoints([]));
    };
    load();
    window.addEventListener("hm:connections", load);
    return () => window.removeEventListener("hm:connections", load);
  }, []);
  useEffect(() => { if (!open) setX(extraFrom(settings?.chat)); }, [settings, open]);
  const harness = settings?.chat.adapter || "claude_code";
  const able = (info?.adapters || []).filter((a) => a.chat && (a.installed || a.name === harness));
  const base = info?.adapters.find((a) => a.name === harness);
  const ep = endpoints.find((e) => e.name === (settings?.chat.endpoint || ""));
  const cur = ep && base && Object.keys(ep.models).length ? { ...base, models: Object.keys(ep.models) } : base;
  const set = async (p: { chat_model?: string; chat_effort?: string; chat?: Record<string, unknown> }) => {
    try {
      onChange(await api.setSettings(p));
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <Card className="px-4 py-2" data-chat-setting>
      <div className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-2">
        <span className="text-[13px] font-medium text-fg">Chat agent</span>
        <span className="w-[170px]" data-chat-harness>
          <Select value={harness} onChange={(v) => set({ chat: { adapter: v } })} className="h-8"
            options={(able.length ? able : [{ name: "claude_code" } as AdapterInfo]).map((a) => ({ value: a.name, label: agentLabel(a.name), hint: a.kind === "acp" ? "ACP" : undefined }))} />
        </span>
        <span className="w-[220px]" data-chat-model><ModelPicker adapter={cur} value={settings?.chat.model || ""} onChange={(v) => set({ chat_model: v })} className="h-8 w-full" /></span>
        <span className="w-[130px]" data-chat-effort>
          <Select value={settings?.chat.effort || DEFAULT} placeholder="default" onChange={(v) => set({ chat_effort: v === DEFAULT ? "" : v })}
            options={[{ value: DEFAULT, label: "default" }, ...(settings?.chat_efforts || []).map((e) => ({ value: e, label: e }))]} className="h-8" />
        </span>
        <Button size="xs" variant="ghost" onClick={() => setOpen((v) => !v)} data-chat-more className={cn(extraCount(extraFrom(settings?.chat)) ? "text-fg" : "")}>{open ? "less" : extraCount(extraFrom(settings?.chat)) ? `more · ${extraCount(extraFrom(settings?.chat))}` : "more"}</Button>
        <span className="min-w-0 flex-1 text-[12px] text-muted">One definition for every chat agent: the one at Home and the one beside each project's lead. It applies to chat agents opened from now on; one that sits idle uses nothing.</span>
      </div>
      {settings?.chat.error ? <div className="pb-1 text-[12px] text-danger">{settings.chat.error}</div> : null}
      {open ? (
        <div className="grid gap-2 pb-2 pt-1">
          <MoreFields x={x} onChange={setX} endpoints={endpoints} harness={base} />
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button size="sm" variant="primary" data-chat-save onClick={() => set({ chat: { adapter: harness, model: settings?.chat.model || null, effort: settings?.chat.effort || null, ...extraTo(x) } }).then(() => setOpen(false))}>Save</Button>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

/** The budget of every run that has no closer one: how many turns and tokens before it stops and asks you. */
export function BudgetSetting({ settings, onChange }: { settings: AppSettings | null; onChange: (s: AppSettings) => void }) {
  const [t, setT] = useState<BudgetText>(budgetText(settings?.budget));
  useEffect(() => { setT(budgetText(settings?.budget)); }, [settings?.budget?.turns, settings?.budget?.tokens]);
  const save = async () => {
    const { budget, error } = budgetOf(t);
    if (error) { toast.error(error); return; }
    if ((budget.turns || 0) === (settings?.budget?.turns || 0) && (budget.tokens || 0) === (settings?.budget?.tokens || 0)) return;
    try {
      onChange(await api.setSettings({ budget }));
      toast(sayBudget(budget) ? `Each run may use ${sayBudget(budget)}` : "Runs have no budget");
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <Card className="px-4 py-2" data-budget-setting>
      <form className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <span className="text-[13px] font-medium text-fg">Budget of a run</span>
        <span className="flex items-center gap-1.5"><Input value={t.turns} onChange={(e) => setT({ ...t, turns: e.target.value })} onBlur={save} placeholder="no limit" className="h-8 w-[92px]" aria-label="turns" data-budget-turns /><span className="text-[12px] text-muted">turns</span></span>
        <span className="flex items-center gap-1.5"><Input value={t.tokens} onChange={(e) => setT({ ...t, tokens: e.target.value })} onBlur={save} placeholder="no limit" className="h-8 w-[92px]" aria-label="tokens" data-budget-tokens /><span className="text-[12px] text-muted">tokens</span></span>
        <button type="submit" className="hidden" />
        <span className="min-w-0 flex-1 text-[12px] text-muted">At its budget a run stops and asks you for more. A project, a coder's definition, a specialist's pack or the run itself can set a closer one. Tokens are everything the model reads and writes, so think in millions.</span>
      </form>
    </Card>
  );
}

export function ProfilesSection({ reloadLocal }: { reloadLocal?: () => Promise<void> }) {
  const agents = useStore((s) => s.agents);
  const [list, setList] = useState<SwarmProfile[] | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [editing, setEditing] = useState<SwarmProfile | null>(null);
  const [open, setOpen] = useState(false);
  const reload = useCallback(() => api.profiles().then((r) => setList(r.profiles)).catch(() => setList([])), []);
  useEffect(() => { reload(); api.settings().then(setSettings).catch(() => undefined); }, [reload]);
  const remove = async (p: SwarmProfile) => {
    try {
      await api.deleteProfile(p.name);
      toast(`Profile ${p.name} removed`);
      await reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const makeDefault = async (name: string) => {
    try {
      setSettings(await api.setSettings({ default_profile: name }));
      await reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <div data-profiles>
      <div className="mb-2 flex items-end justify-between gap-3">
        <div>
          <div className="text-label text-fg">Profiles</div>
          <div className="text-[12px] text-muted">A profile fixes which agent leads a project and which coders take its tasks, with lanes per coder; the chat agent is one more definition, for the whole app. Any harness and any API endpoint under Connections can be used in any of them. The default profile is what a project gets when the chat agent starts it without naming another. From a project's first task on its profile stays; only lane counts change.</div>
        </div>
        <Button size="sm" variant="secondary" onClick={() => { setEditing(null); setOpen(true); }} data-new-profile>new profile</Button>
      </div>
      <div className="mb-4 grid gap-2"><ChatSetting settings={settings} onChange={setSettings} /><BudgetSetting settings={settings} onChange={setSettings} /></div>
      {list === null ? null : list.length ? (
        <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(520px, 1fr))" }}>
          {list.map((p) => {
            const isDefault = settings?.default_profile === p.name;
            return (
              <ProfileCard key={p.name} p={p} agents={agents} right={
                <>
                  {p.used_by.length ? <span className="mr-1 text-meta">on {p.used_by.map((u) => u.project).join(", ")}</span> : null}
                  {isDefault ? <span className="mr-1 text-[12px] text-fg" data-default-profile={p.name}>default</span>
                    : <Button size="xs" variant="ghost" disabled={!!p.error} onClick={() => makeDefault(p.name)} data-make-default={p.name}>make default</Button>}
                  {isDefault ? <Button size="xs" variant="ghost" onClick={() => makeDefault("")}>unset</Button> : null}
                  <Button size="xs" variant="ghost" onClick={() => { setEditing(p); setOpen(true); }}>edit</Button>
                  {p.used_by.length ? <Tip label={`In use by ${p.used_by.map((u) => u.project).join(", ")}`}><span><Button size="xs" variant="ghost" disabled>remove</Button></span></Tip>
                    : <Button size="xs" variant="ghost" className="hover:text-danger" onClick={() => remove(p)}>remove</Button>}
                </>
              } />
            );
          })}
        </div>
      ) : (
        <Card><EmptyState className="min-h-[120px]" title="No profiles yet" hint="Without one, a project runs on whatever agents are connected. A profile names the model that leads and the coders, so a project always gets the same swarm." /></Card>
      )}
      <ProfileEditor open={open} onOpenChange={setOpen} initial={editing} onSaved={async () => { await reload(); await api.materialize().catch(() => undefined); await reloadLocal?.(); }} />
    </div>
  );
}

// ── a project's picker ──────────────────────────────────────────────────

export const NO_PROFILE = "__none__";
const NEW_PROFILE = "__new__";

/** Which profile a project runs on. For an existing project the choice is saved at once and locked once the project
 *  has a task (its coders' lane counts stay editable here); for a project about to be created the choice is kept by
 *  the dialog and applied after creation. */
export function ProfilePicker({ project, value, onChange }: { project: string | null; value: string; onChange: (v: string) => void }) {
  const agents = useStore((s) => s.agents);
  const [list, setList] = useState<SwarmProfile[]>([]);
  const [view, setView] = useState<ProjectProfile | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  const reloadList = useCallback(() => api.profiles().then((r) => setList(r.profiles)).catch(() => setList([])), []);
  const reloadView = useCallback(() => {
    if (!project) { setView(null); return Promise.resolve(); }
    return api.projectProfile(project).then((v) => { setView(v); onChange(v.profile || NO_PROFILE); }).catch(() => setView(null));
  }, [project, onChange]);
  useEffect(() => { reloadList(); }, [reloadList]);
  useEffect(() => { reloadView(); }, [reloadView]);
  const chosen = value === NO_PROFILE ? null : list.find((p) => p.name === value) || null;
  const locked = !!view?.locked;
  const select = async (v: string) => {
    if (v === NEW_PROFILE) { setEditorOpen(true); return; }
    onChange(v);
    if (!project) return;
    try {
      await api.setProjectSettings(project, { profile: v === NO_PROFILE ? "" : v });
      api.materialize().catch(() => undefined);
      await reloadView();
    } catch (e) {
      toast.error(String((e as Error).message));
      await reloadView();
    }
  };
  const setCount = async (c: ProfileCoder, n: number) => {
    if (!project || !view?.resolved) return;
    const lanes: Record<string, number> = {};
    for (const x of view.resolved.coders) if (!x.hub) lanes[x.agent_id] = x.agent_id === c.agent_id ? n : x.count;
    try {
      await api.setProjectSettings(project, { lanes });
      api.materialize().catch(() => undefined);
      await reloadView();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const options = [{ value: NO_PROFILE, label: "Any agent", hint: "whatever is alive, or the roster below" }, ...list.map((p) => ({ value: p.name, label: p.name, hint: p.note || profileLine(p) })), { value: NEW_PROFILE, label: "New profile…" }];
  const shown: ProfileView | null = view?.resolved && view.profile === value ? view.resolved : chosen;
  return (
    <div data-profile-picker data-locked={locked ? "true" : "false"}>
      <Label hint={locked ? (view!.profile ? `fixed since ${project} started (${view!.task_count} task${view!.task_count === 1 ? "" : "s"}); lanes still change` : `fixed since ${project} started: it runs on any agent`) : "the model that leads and the coders"}>Profile</Label>
      <div className={cn(locked && "pointer-events-none opacity-60")}>
        <Select value={value} onChange={select} options={options} />
      </div>
      {shown ? (
        <div className="mt-2">
          <ProfileCard p={shown} agents={agents} compact onCount={project && view?.resolved ? setCount : undefined} idle={project && view?.profile === value ? "lanes start within a minute" : undefined} />
        </div>
      ) : null}
      <ProfileEditor open={editorOpen} onOpenChange={setEditorOpen} initial={null} onSaved={async (p) => { await reloadList(); await select(p.name); }} />
    </div>
  );
}
