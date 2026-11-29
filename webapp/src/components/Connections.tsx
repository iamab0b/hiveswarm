import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";
import { age, agentLabel, cn } from "@/lib/utils";
import { connectApi, type Endpoint, type Harness, type RegistryAgent, type RegistryListing } from "@/lib/work";
import { AgentDot, EmptyState } from "./bits";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "./ui/dialog";
import { Input, Label, Segmented, Select, Textarea } from "./ui/fields";

function parseModels(text: string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const line of text.split("\n")) {
    const m = line.trim().match(/^(\S+?)(?:\s*[=:,\s]\s*([\d_,.]+)\s*(k|m)?)?$/i);
    if (!m) continue;
    const n = m[2] ? Math.round(Number(m[2].replace(/[_,]/g, "")) * (m[3]?.toLowerCase() === "k" ? 1000 : m[3]?.toLowerCase() === "m" ? 1_000_000 : 1)) : 0;
    out[m[1]] = n || 0;
  }
  return out;
}

function EndpointDialog({ open, onOpenChange, initial, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; initial: Endpoint | null; onSaved: () => void }) {
  const [name, setName] = useState("");
  const [format, setFormat] = useState<"openai" | "anthropic">("openai");
  const [url, setUrl] = useState("");
  const [keyEnv, setKeyEnv] = useState("");
  const [models, setModels] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [probe, setProbe] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setName(initial?.name || ""); setFormat(initial?.format || "openai"); setUrl(initial?.base_url || ""); setKeyEnv(initial?.key_env || "");
    setModels(Object.entries(initial?.models || {}).map(([k, v]) => (v ? `${k} = ${v}` : k)).join("\n")); setNote(initial?.note || ""); setProbe(null);
  }, [open, initial]);
  const fetchModels = async () => {
    setBusy(true);
    try {
      const r = await connectApi.probe({ base_url: url, format, key_env: keyEnv });
      if (!r.ok) { setProbe(r.error || "no answer"); return; }
      const have = parseModels(models);
      const lines = r.models.map((m) => `${m.id}${m.context || have[m.id] ? ` = ${m.context || have[m.id]}` : ""}`);
      setModels(lines.join("\n"));
      setProbe(`${r.models.length} model${r.models.length === 1 ? "" : "s"} found${r.models.some((m) => m.context) ? "" : "; this API does not say their context length, add it after = where you know it"}`);
    } catch (e) {
      setProbe(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    try {
      const m = Object.fromEntries(Object.entries(parseModels(models)).filter(([, v]) => v > 0));
      await connectApi.saveEndpoint({ name: name.trim(), format, base_url: url.trim(), key_env: keyEnv.trim() || null, models: Object.keys(m).length ? m : null, note: note.trim() || null });
      toast(`Endpoint ${name} saved`);
      onSaved();
      onOpenChange(false);
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-endpoint-dialog>
        <DialogHeader title={initial ? `Endpoint ${initial.name}` : "New API endpoint"} description="Somewhere a model is served: a router, a gateway, a local server. An agent definition that names it starts its harness pointed there. The key is never stored here: you name the environment variable that holds it on the machine that runs the harness." />
        <DialogBody className="grid gap-4">
          <div className="grid gap-3 sm:grid-cols-[180px_1fr]">
            <div><Label hint="letters, digits, - _">Name</Label><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="openrouter" disabled={!!initial} autoFocus={!initial} data-endpoint-name /></div>
            <div><Label hint="what the harness is pointed at">Base URL</Label><Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://openrouter.ai/api/v1" className="mono" data-endpoint-url /></div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div><Label>API format</Label>
              <Segmented value={format} onChange={setFormat} options={[{ value: "openai", label: "OpenAI", hint: "/chat/completions, /responses" }, { value: "anthropic", label: "Anthropic", hint: "/v1/messages" }]} className="p-0.5" /></div>
            <div><Label hint="the variable's name, not the key">Key variable</Label><Input value={keyEnv} onChange={(e) => setKeyEnv(e.target.value)} placeholder="OPENROUTER_API_KEY" className="mono" data-endpoint-key />
              <div className="mt-1 text-[11.5px] leading-4 text-dim">Set it where the worker runs (its shell, or the environment of its service).</div></div>
          </div>
          <div>
            <Label hint="one per line: model id = context length in tokens">Models</Label>
            <Textarea value={models} onChange={(e) => setModels(e.target.value)} rows={5} className="mono text-[12px]" placeholder={"qwen/qwen3-coder = 262144\nmoonshotai/kimi-k2 = 131072"} data-endpoint-models />
            <div className="mt-1.5 flex items-center gap-2"><Button size="sm" variant="secondary" disabled={!url.trim() || busy} onClick={fetchModels}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}Ask the endpoint for its models</Button>
              {probe ? <span className="min-w-0 truncate text-[12px] text-muted" title={probe}>{probe}</span> : <span className="text-[12px] text-dim">asked from this machine with this machine's key; only models with a context length are saved</span>}</div>
          </div>
          <div><Label>Note</Label><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="what it is for" /></div>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim() || !url.trim()} onClick={save} data-endpoint-save>Save endpoint</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const CLI_EXAMPLE = "aider --yes-always --no-auto-commits --model {model} --message {prompt}";

/** The command behind a declared harness, as one line. */
function harnessCommand(h: Harness): string {
  const argv = h.spec?.command || h.spec?.headless || h.spec?.interactive;
  return argv ? argv.join(" ") : "";
}

function HarnessDialog({ open, onOpenChange, initial, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; initial: Harness | null; onSaved: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"acp" | "cli">("acp");
  const [command, setCommand] = useState("");
  const [headless, setHeadless] = useState("");
  const [interactive, setInteractive] = useState("");
  const [stdin, setStdin] = useState(false);
  const [models, setModels] = useState("");
  const [efforts, setEfforts] = useState("");
  const [note, setNote] = useState("");
  const words = (s: string) => (s.match(/"[^"]*"|'[^']*'|\S+/g) || []).map((w) => w.replace(/^(["'])(.*)\1$/, "$2"));
  const join = (a?: string[]) => (a || []).map((w) => (/\s/.test(w) ? JSON.stringify(w) : w)).join(" ");
  useEffect(() => {
    if (!open) return;
    const s = initial?.spec;
    setName(initial?.name || ""); setKind((s?.kind as "acp" | "cli") || "acp"); setCommand(join(s?.command)); setHeadless(join(s?.headless)); setInteractive(join(s?.interactive));
    setStdin(s?.prompt === "stdin"); setModels((s?.models || []).join(", ")); setEfforts((s?.efforts || []).join(", ")); setNote(s?.note || "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initial]);
  const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
  const save = async () => {
    try {
      await connectApi.saveHarness({
        name: name.trim(), kind, note: note.trim() || null, models: list(models).length ? list(models) : null, efforts: list(efforts).length ? list(efforts) : null,
        env: initial?.spec?.env && Object.keys(initial.spec.env).length ? initial.spec.env : null,  // set when it was installed from the registry; kept
        ...(kind === "acp" ? { command: words(command) } : { headless: headless.trim() ? words(headless) : null, interactive: interactive.trim() ? words(interactive) : null, prompt: stdin ? "stdin" : null }),
      });
      toast(`Harness ${name} saved. This machine's worker picks it up within a few seconds.`);
      onSaved();
      onOpenChange(false);
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-harness-dialog>
        <DialogHeader title={initial ? `Harness ${initial.name}` : "New harness"} description="A harness is whatever drives a coding agent. Claude Code, Codex, Gemini, Antigravity, Cursor and OpenCode are built in. Anything else is added here without code, one of two ways." />
        <DialogBody className="grid gap-4">
          <div className="grid gap-3 sm:grid-cols-[180px_1fr]">
            <div><Label hint="lower case, digits, _">Name</Label><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="goose" disabled={!!initial} autoFocus={!initial} data-harness-name /></div>
            <div><Label>Kind</Label>
              <Segmented value={kind} onChange={setKind} className="p-0.5" options={[
                { value: "acp", label: "Agent Client Protocol", hint: "an agent that speaks ACP over stdio: full sessions, approvals, MCP" },
                { value: "cli", label: "Command line", hint: "templates for a headless run and for a terminal session" }]} /></div>
          </div>
          {kind === "acp" ? (
            <div><Label hint="the command that starts the agent in ACP mode">Command</Label><Input value={command} onChange={(e) => setCommand(e.target.value)} placeholder="goose acp" className="mono" data-harness-command />
              <div className="mt-1 text-[11.5px] leading-[17px] text-dim">Hiveswarm starts it, gives it a terminal tile of its own, passes it the session's model, effort and MCP servers, and routes its permission requests to you. It can lead, code and be the chat agent.</div></div>
          ) : (
            <>
              <div><Label hint="runs one task and exits">Headless command</Label><Input value={headless} onChange={(e) => setHeadless(e.target.value)} placeholder={CLI_EXAMPLE} className="mono" data-harness-headless /></div>
              <div><Label hint="optional: opens in a terminal tile">Session command</Label><Input value={interactive} onChange={(e) => setInteractive(e.target.value)} placeholder="aider --no-auto-commits --model {model}" className="mono" /></div>
              <div className="text-[11.5px] leading-[17px] text-dim">Placeholders: <span className="mono">{"{prompt} {model} {effort} {mode} {cwd} {base_url} {key_env} {api_key} {context}"}</span>. A piece whose placeholder has no value is left out together with the flag in front of it.
                <label className="ml-2 inline-flex items-center gap-1 text-muted"><input type="checkbox" checked={stdin} onChange={(e) => setStdin(e.target.checked)} /> the prompt goes to standard input instead</label></div>
            </>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div><Label hint="optional, comma separated">Models to offer</Label><Input value={models} onChange={(e) => setModels(e.target.value)} placeholder="gpt-5.5, qwen3-coder" /></div>
            <div><Label hint="optional, comma separated">Effort levels</Label><Input value={efforts} onChange={(e) => setEfforts(e.target.value)} placeholder="low, medium, high" /></div>
          </div>
          <div><Label>Note</Label><Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={1} placeholder="what it is" /></div>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim() || (kind === "acp" ? !command.trim() : !headless.trim() && !interactive.trim())} onClick={save} data-harness-save>Save harness</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function registryWay(a: RegistryAgent): string {
  if (a.how === "binary") return `a download for ${a.platform || "this machine"}, ${a.checksum ? "checked against the registry's checksum" : "with no checksum to check it against"}`;
  if (a.how === "npx") return "run by npx, which fetches it the first time it starts";
  if (a.how === "uvx") return "run by uvx, which fetches it the first time it starts";
  return a.why_not || "cannot be installed on this machine";
}

/** The Agent Client Protocol registry: pick an agent, and Hiveswarm installs it on this machine and declares it as
 *  a harness. Rows wrap; nothing in this dialog scrolls sideways. */
function RegistryDialog({ open, onOpenChange, onInstalled }: { open: boolean; onOpenChange: (o: boolean) => void; onInstalled: () => void }) {
  const [data, setData] = useState<RegistryListing | null>(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [unchecked, setUnchecked] = useState<string | null>(null);
  const load = useCallback((refresh = false) => {
    connectApi.registry(refresh).then(setData).catch((e) => setData({ ok: false, reason: String((e as Error).message), agents: [] }));
  }, []);
  useEffect(() => { if (open) { setData(null); setQ(""); setUnchecked(null); load(); } }, [open, load]);
  const install = async (a: RegistryAgent, allow = false) => {
    if (a.how === "binary" && a.checksum === false && !allow) { setUnchecked(a.id); return; }
    setBusy(a.id);
    setUnchecked(null);
    try {
      const r = await connectApi.registryInstall(a.id, allow);
      if (r.ok) {
        toast.success(`${a.name} ${r.version} is installed and declared as the harness ${r.name}`, {
          description: [r.first_start, "Sign it in the way its own page says, usually by running it once in a shell (Ctrl+Shift+S)."].filter(Boolean).join(" "), duration: 12000 });
        onInstalled();
        load();
      } else {
        toast.error(r.reason || "the install failed", { duration: 12000 });
        if (r.installed) { onInstalled(); load(); }
      }
    } catch (e) {
      toast.error(String((e as Error).message));
    } finally {
      setBusy(null);
    }
  };
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = (data?.agents || []).filter((a) => words.every((w) => `${a.id} ${a.name} ${a.description} ${a.authors.join(" ")}`.toLowerCase().includes(w)));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide data-registry-dialog>
        <DialogHeader title="Agents from the ACP registry" description={`The public list of agents that speak the Agent Client Protocol. Installing one puts it on this machine${data?.host ? ` (${data.host})` : ""}, where its worker runs it, and declares it as a harness you can use in any profile.`} />
        <DialogBody className="grid gap-3">
          <div className="flex items-center gap-2">
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or what it does" autoFocus data-registry-search />
            <Button size="sm" variant="ghost" onClick={() => { setData(null); load(true); }}>read again</Button>
          </div>
          {data === null ? <div className="flex min-h-[160px] items-center justify-center text-[12px] text-muted"><Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />reading the registry</div>
            : !data.ok ? <EmptyState className="min-h-[160px]" title="The registry could not be read" hint={data.reason || "Check this machine's connection and try again."} />
            : rows.length === 0 ? <EmptyState className="min-h-[160px]" title="Nothing matches" hint="Try another word, or declare the agent yourself with new harness." />
            : (
              <div className="max-h-[56vh] divide-y divide-border overflow-y-auto overflow-x-hidden rounded-md border border-border" data-registry-list>
                {rows.map((a) => (
                  <div key={a.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 gap-y-1 px-3 py-2.5" data-registry-agent={a.id} data-installed={a.installed ? "true" : "false"}>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                        <span className="text-[13px] font-medium text-fg">{a.name}</span>
                        <span className="num text-[12px] text-muted">{a.version}</span>
                        {a.license ? <span className={cn("text-[11.5px]", a.open ? "text-dim" : "text-accent")}>{a.license}</span> : <span className="text-[11.5px] text-accent">no license stated</span>}
                        {a.authors.length ? <span className="text-[11.5px] text-dim">by {a.authors.join(", ")}</span> : null}
                      </div>
                      <div className="break-words text-[12.5px] leading-[18px] text-muted">{a.description}</div>
                      <div className={cn("break-words text-[11.5px] leading-4", a.available ? "text-dim" : "text-muted")} data-registry-way>{registryWay(a)}{a.harness && a.harness !== a.id ? ` · declared as ${a.harness}` : ""}</div>
                      {unchecked === a.id ? (
                        <div className="mt-1.5 rounded-md border border-accent/50 bg-surface-2 px-2.5 py-2 text-[12px] leading-[18px] text-fg" data-registry-unchecked>
                          The registry gives no checksum for this download, so Hiveswarm cannot check that it is what the registry meant. Install it only if you trust where it comes from.
                          <span className="ml-2 inline-flex gap-1.5"><Button size="xs" variant="secondary" onClick={() => install(a, true)}>Install anyway</Button><Button size="xs" variant="ghost" onClick={() => setUnchecked(null)}>Cancel</Button></span>
                        </div>
                      ) : null}
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      {busy === a.id ? <span className="flex items-center text-[12px] text-muted"><Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />installing</span>
                        : a.installed ? <>
                          <span className="flex items-center gap-1.5 text-[12px] text-muted"><span className="h-1.5 w-1.5 rounded-full bg-success" />installed {a.installed.version}</span>
                          {a.update && a.available ? <Button size="xs" variant="secondary" disabled={!!busy} onClick={() => install(a)} data-registry-update>update to {a.version}</Button> : null}
                        </> : a.available ? <Button size="sm" variant="secondary" disabled={!!busy} onClick={() => install(a)} data-registry-install>Install</Button>
                        : <span className="max-w-[180px] text-right text-[11.5px] leading-4 text-dim">not for this machine</span>}
                    </div>
                  </div>
                ))}
              </div>
            )}
          <div className="text-[11.5px] leading-[17px] text-dim">
            {data?.ok ? <>{data.count} agents from <span className="mono break-all">{data.source}</span>{data.fetched_at ? `, read ${age(data.fetched_at)} ago` : ""}{data.stale ? " (it could not be reached just now; this is the last copy)" : ""}. </> : null}
            Hiveswarm downloads what the registry names and checks a download against the registry's checksum when there is one. It does not review the agents, and it does not sign them in.
          </div>
        </DialogBody>
        <DialogFooter><Button variant="primary" onClick={() => onOpenChange(false)}>Done</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Where models are served from, and the harnesses that can drive them. Any agent definition may use any of them. */
export function EndpointsAndHarnesses() {
  const [endpoints, setEndpoints] = useState<Endpoint[] | null>(null);
  const [harnesses, setHarnesses] = useState<Harness[] | null>(null);
  const [ep, setEp] = useState<Endpoint | null>(null);
  const [epOpen, setEpOpen] = useState(false);
  const [ha, setHa] = useState<Harness | null>(null);
  const [haOpen, setHaOpen] = useState(false);
  const [regOpen, setRegOpen] = useState(false);
  const load = useCallback(() => {
    connectApi.endpoints().then(setEndpoints).catch(() => setEndpoints([]));
    connectApi.harnesses().then(setHarnesses).catch(() => setHarnesses([]));
  }, []);
  // whoever offers harnesses and endpoints to choose from (the chat agent's setting, a profile) looks again
  const reload = useCallback(() => { load(); window.dispatchEvent(new Event("hm:connections")); }, [load]);
  useEffect(() => { load(); }, [load]);
  const remove = (fn: () => Promise<unknown>) => fn().then(reload).catch((e) => toast.error(String(e.message)));
  const declared = (harnesses || []).filter((h) => h.declared);
  const builtin = (harnesses || []).filter((h) => !h.declared);
  return (
    <div className="grid gap-6">
      <div data-endpoints>
        <div className="mb-2 flex items-end justify-between gap-3">
          <div><div className="text-label text-fg">API endpoints</div>
            <div className="text-[12px] text-muted">A router or a gateway you pay for, or a model server of your own. Each has a name, an address, the format it speaks and the context length of its models. The lead, a coder or the chat agent can each run through one.</div></div>
          <Button size="sm" variant="secondary" onClick={() => { setEp(null); setEpOpen(true); }} data-new-endpoint>new endpoint</Button>
        </div>
        {endpoints === null ? null : endpoints.length ? (
          <Card className="divide-y divide-border overflow-hidden">
            {endpoints.map((e) => (
              <div key={e.name} className="flex min-h-10 flex-wrap items-center gap-x-3 gap-y-0.5 px-3 py-1.5 text-[12.5px]" data-endpoint={e.name}>
                <span className="w-[130px] shrink-0 truncate font-medium text-fg">{e.name}</span>
                <span className="w-[76px] shrink-0 text-muted">{e.format === "anthropic" ? "Anthropic" : "OpenAI"}</span>
                <span className="mono min-w-0 flex-1 truncate text-muted" title={e.base_url}>{e.base_url}</span>
                <span className="shrink-0 text-muted">{e.key_env ? <>key in <span className="mono text-fg">{e.key_env}</span></> : "no key"}</span>
                <span className="num w-[84px] shrink-0 text-right text-meta">{Object.keys(e.models).length} model{Object.keys(e.models).length === 1 ? "" : "s"}</span>
                <span className="w-[150px] shrink-0 truncate text-right text-meta" title={e.used_by.join(", ")}>{e.used_by.length ? `used by ${e.used_by.join(", ")}` : "not used yet"}</span>
                <Button size="xs" variant="ghost" onClick={() => { setEp(e); setEpOpen(true); }}>edit</Button>
                <Button size="xs" variant="ghost" className="hover:text-danger" disabled={!!e.used_by.length} onClick={() => remove(() => connectApi.removeEndpoint(e.name))}>remove</Button>
              </div>
            ))}
          </Card>
        ) : <Card><EmptyState className="min-h-[96px]" title="No API endpoints" hint="Without one, every harness uses its own sign-in. Add one to run an agent through OpenRouter, LiteLLM, a company gateway, vLLM or Ollama." /></Card>}
      </div>
      <div data-harnesses>
        <div className="mb-2 flex items-end justify-between gap-3">
          <div><div className="text-label text-fg">Harnesses</div>
            <div className="text-[12px] text-muted">What drives an agent. Six are built in; install one from the Agent Client Protocol registry, or declare any other ACP agent or command-line tool yourself. Each can then be a lead, a coder or, for ACP agents, the chat agent.</div></div>
          <div className="flex shrink-0 gap-2">
            <Button size="sm" variant="secondary" onClick={() => setRegOpen(true)} data-open-registry>from the registry</Button>
            <Button size="sm" variant="secondary" onClick={() => { setHa(null); setHaOpen(true); }} data-new-harness>new harness</Button>
          </div>
        </div>
        <Card className="divide-y divide-border overflow-hidden">
          {[...declared, ...builtin].map((h) => (
            <div key={h.name} className="flex min-h-9 flex-wrap items-center gap-x-3 px-3 py-1.5 text-[12.5px]" data-harness={h.name}>
              <span className="flex w-[150px] shrink-0 items-center gap-2 font-medium text-fg"><AgentDot agent={h.name} />{agentLabel(h.name)}</span>
              <span className="w-[130px] shrink-0 text-muted">{h.kind === "acp" ? "Agent Client Protocol" : h.kind === "cli" ? "command line" : h.kind === "plugin" ? "plugin" : "built in"}</span>
              <span className={cn("flex w-[120px] shrink-0 items-center gap-1.5", h.error ? "text-danger" : "text-muted")}><span className={cn("h-1.5 w-1.5 rounded-full", h.error ? "bg-danger" : h.installed ? "bg-success" : "bg-dim")} />{h.error ? "not valid" : h.installed ? "installed here" : "not installed here"}</span>
              <span className="min-w-0 flex-1 truncate text-muted" title={h.error || undefined}>{h.error || [h.sessions ? "terminal sessions" : "headless only", h.declared && h.headless === false ? "no headless tasks" : null, h.chat ? "can be the chat agent" : null, h.effort ? "effort" : null].filter(Boolean).join(" · ")}{harnessCommand(h) ? <span className="mono ml-2 text-dim">{harnessCommand(h)}</span> : null}</span>
              {h.declared ? <><span className="shrink-0 text-meta">{h.used_by?.length ? `used by ${h.used_by.join(", ")}` : ""}</span>
                <Button size="xs" variant="ghost" onClick={() => { setHa(h); setHaOpen(true); }}>edit</Button>
                <Button size="xs" variant="ghost" className="hover:text-danger" disabled={!!h.used_by?.length} onClick={() => remove(() => connectApi.removeHarness(h.name))}>remove</Button></> : null}
            </div>
          ))}
        </Card>
      </div>
      <EndpointDialog open={epOpen} onOpenChange={setEpOpen} initial={ep} onSaved={reload} />
      <HarnessDialog open={haOpen} onOpenChange={setHaOpen} initial={ha} onSaved={reload} />
      <RegistryDialog open={regOpen} onOpenChange={setRegOpen} onInstalled={reload} />
    </div>
  );
}
