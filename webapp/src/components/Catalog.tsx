import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { ChevronDown, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { catalogApi, type Pack, type Specialist } from "@/lib/work";
import { EmptyState } from "./bits";
import { sayBudget } from "./Budget";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "./ui/dialog";
import { Input, Switch } from "./ui/fields";
import { Markdown } from "./ui/markdown";

function SpecialistDialog({ id, onClose }: { id: string | null; onClose: () => void }) {
  const [s, setS] = useState<Specialist | null>(null);
  useEffect(() => { setS(null); if (id) catalogApi.specialist(id).then(setS).catch((e) => toast.error(String(e.message))); }, [id]);
  return (
    <Dialog open={!!id} onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide data-specialist-dialog>
        <DialogHeader title={s ? `${s.title} · ${s.id}` : id || ""} description={s ? s.description : undefined} />
        <DialogBody className="max-h-[70vh] overflow-y-auto">
          {s ? (
            <div className="grid gap-4">
              <div className="flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-muted">
                <span>suits: <span className="text-fg">{s.roles.join(", ") || "anything"}</span></span>
                <span>skills: <span className="text-fg">{s.skills.join(", ") || "none"}</span></span>
                {Object.keys(s.suggested || {}).length ? <span>suggested: <span className="text-fg">{Object.values(s.suggested).join(" · ")}</span></span> : null}
                {s.acceptance ? <span>must pass: <span className="mono text-fg">{s.acceptance}</span></span> : null}
              </div>
              <div><div className="mb-1.5 text-[12px] font-medium text-fg">What a run is told when it works as this specialist</div>
                <div className="rounded-md border border-border bg-surface-2 px-4 py-3"><Markdown text={s.card || ""} /></div></div>
            </div>
          ) : <div className="text-[12px] text-dim">loading</div>}
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

/** Which of a pack's specialists are on: asked when the pack is turned on, and from "choose" afterwards. */
function ChooseDialog({ pack, onClose, onSave }: { pack: Pack | null; onClose: () => void; onSave: (p: Pack, names: string[]) => Promise<void> }) {
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!pack) return;
    setPicked(new Set(pack.only?.length ? pack.only : pack.specialists.map((x) => x.name)));
  }, [pack]);
  if (!pack) return null;
  const all = pack.specialists.map((x) => x.name);
  const flip = (name: string) => setPicked((cur) => { const n = new Set(cur); if (n.has(name)) n.delete(name); else n.add(name); return n; });
  const save = async () => {
    setBusy(true);
    try { await onSave(pack, all.filter((n) => picked.has(n))); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl" data-choose-specialists={pack.name}>
        <DialogHeader title={pack.enabled ? `Specialists of ${pack.title}` : `Turn on ${pack.title}`}
          description="Tick the specialists the lead may use. The others stay off. A specialist costs nothing until a run works as it." />
        <DialogBody className="grid gap-2">
          <div className="flex items-center gap-2 text-[12px] text-muted">
            <span className="num" data-chosen-count>{picked.size} of {all.length} chosen</span>
            <span className="ml-auto flex items-center gap-1">
              <Button size="xs" variant="ghost" onClick={() => setPicked(new Set(all))} data-choose-all>all</Button>
              <Button size="xs" variant="ghost" onClick={() => setPicked(new Set())} data-choose-none>none</Button>
            </span>
          </div>
          <div className="max-h-[52vh] overflow-y-auto rounded-md border border-border">
            {pack.specialists.map((x) => (
              <label key={x.id} className="flex cursor-pointer items-start gap-2.5 border-b border-border px-3 py-2 last:border-b-0 hover:bg-surface-2" data-choose={x.name}>
                <input type="checkbox" className="mt-[3px] h-3.5 w-3.5 shrink-0 accent-[var(--color-fg)]" checked={picked.has(x.name)} onChange={() => flip(x.name)} />
                <span className="min-w-0 flex-1">
                  <span className="block text-[12.5px] font-medium text-fg">{x.title}</span>
                  <span className="block break-words text-[12px] leading-[18px] text-muted">{x.summary || x.description}</span>
                </span>
              </label>
            ))}
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!picked.size || busy} onClick={save} data-choose-save>
            {pack.enabled ? "Save" : picked.size === all.length ? `Turn on all ${all.length}` : `Turn on ${picked.size} specialist${picked.size === 1 ? "" : "s"}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/**
 * The catalog: specialists the lead can staff a run with when no agent of yours is suited to the work. A pack does
 * nothing until it is turned on, you choose which of its specialists are, and one is loaded only into the run that
 * uses it.
 */
export function CatalogSection() {
  const [packs, setPacks] = useState<Pack[] | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [view, setView] = useState<string | null>(null);
  const [choose, setChoose] = useState<Pack | null>(null);
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const reload = useCallback(() => catalogApi.get().then((r) => setPacks(r.packs)).catch(() => setPacks([])), []);
  useEffect(() => { reload(); }, [reload]);
  const said = (p: Pack, n: number) => (n === p.specialists.length ? `all ${n} specialist${n === 1 ? "" : "s"}` : `${n} of its ${p.specialists.length} specialists`);
  const set = async (p: Pack, on: boolean, names?: string[]) => {
    try {
      await catalogApi.toggle(p.name, on, names);
      if (!on) toast(`${p.title} is off`);
      else toast(`${p.title} is on: the lead can use ${said(p, names ? names.length : p.specialists.length)}`);
      await reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  /** One specialist of a pack that is on: switching the last one off turns the pack off. */
  const flip = (p: Pack, name: string, on: boolean) => {
    const cur = p.specialists.filter((x) => x.enabled).map((x) => x.name);
    const next = on ? [...cur, name] : cur.filter((n) => n !== name);
    return next.length ? set(p, true, next) : set(p, false);
  };
  const importPack = async () => {
    setBusy(true);
    try {
      const p = await catalogApi.importPack(source.trim());
      toast(`Imported ${p.title}: ${p.specialists.length} specialist${p.specialists.length === 1 ? "" : "s"}. It is off until you turn it on.`);
      setSource("");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="min-w-0" data-catalog>
      <div className="mb-2">
        <div className="text-label text-fg">Catalog</div>
        <div className="max-w-4xl text-[12px] text-muted">Ready-made specialists: a role card, the skills it relies on and a suggested model. When the lead needs a kind of work none of your agents is suited to, it asks you who should do it and offers these beside your own agents. Nothing here is on by default; turning a pack on asks which of its specialists you want, and a specialist is loaded only into the run that uses it.</div>
      </div>
      {packs === null ? null : (
        <Card className="divide-y divide-border overflow-hidden">
          {packs.map((p) => {
            const on = p.on ?? p.specialists.filter((x) => x.enabled).length;
            return (
              <div key={p.name} className="min-w-0" data-pack={p.name} data-enabled={p.enabled ? "true" : "false"} data-on={on}>
                <div className="flex min-h-12 items-start gap-3 px-3 py-2">
                  <button type="button" aria-label="specialists" aria-expanded={!!open[p.name]} className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-sm text-dim hover:bg-surface-2 hover:text-fg" onClick={() => setOpen((o) => ({ ...o, [p.name]: !o[p.name] }))}>{open[p.name] ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}</button>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[13px] font-medium text-fg">{p.title}
                      <span className="num text-[12px] font-normal text-dim" data-pack-count>{p.enabled && on < p.specialists.length ? `${on} of ${p.specialists.length} specialists on` : `${p.specialists.length} specialist${p.specialists.length === 1 ? "" : "s"}`} · {p.skills.length} skill{p.skills.length === 1 ? "" : "s"}</span>
                      {p.scoped ? <span className="rounded-sm border border-accent/60 px-1 text-[11px] font-normal text-accent">tests a running system</span> : null}{!p.builtin ? <span className="rounded-sm border border-border px-1 text-[11px] font-normal text-muted">imported</span> : null}</div>
                    <div className="break-words text-[12px] leading-[18px] text-muted">{p.description}</div>
                    {p.notice || p.source ? <div className="break-words text-[11.5px] leading-4 text-dim">{p.notice || `from ${p.source}`}{p.license ? ` · ${p.license}` : ""}</div> : null}
                    {sayBudget(p.budget) ? <div className="text-[11.5px] leading-4 text-dim" data-pack-budget>Each run of one of its specialists may use {sayBudget(p.budget)}, then it asks you.</div> : null}
                    {p.error ? <div className="text-[12px] text-danger">{p.error}</div> : null}
                  </div>
                  <div className="flex shrink-0 items-center gap-1 pt-0.5">
                    {p.enabled ? <Button size="xs" variant="ghost" onClick={() => setChoose(p)} data-pack-choose={p.name}>choose</Button> : null}
                    {!p.builtin ? <Button size="xs" variant="ghost" className="hover:text-danger" onClick={() => catalogApi.remove(p.name).then(reload).catch((e) => toast.error(String(e.message)))}>remove</Button> : null}
                    <span data-pack-switch={p.name}><Switch checked={p.enabled} onChange={(v) => (v ? setChoose(p) : set(p, false))} /></span>
                  </div>
                </div>
                {open[p.name] ? (
                  <div className="border-t border-border bg-surface-2/50" data-pack-list={p.name}>
                    {p.specialists.map((x) => (
                      <div key={x.id} className={cn("grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 border-b border-border px-3 py-2 pl-12 last:border-b-0", p.enabled && !x.enabled && "opacity-60")} data-specialist={x.id} data-specialist-on={x.enabled ? "true" : "false"}>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-baseline gap-x-2 text-[12.5px]"><span className="font-medium text-fg">{x.title}</span><span className="text-[11.5px] text-dim">{x.roles.join(" · ")}</span></div>
                          <div className="break-words text-[12px] leading-[18px] text-muted" data-specialist-summary>{x.summary || x.description}</div>
                        </div>
                        <div className="flex items-center gap-2">
                          <Button size="xs" variant="ghost" onClick={() => setView(x.id)}>read its card</Button>
                          {p.enabled ? <span data-specialist-switch={x.id}><Switch checked={!!x.enabled} onChange={(v) => flip(p, x.name, v)} /></span> : null}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })}
          {!packs.length ? <EmptyState className="min-h-[100px]" title="No packs" /> : null}
          <div className="flex flex-wrap items-center gap-2 px-3 py-2" data-catalog-import>
            <span className="text-[12.5px] text-fg">Import a pack</span>
            <Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="a git URL, or a folder on the hub" className="h-7 min-w-[220px] flex-1 mono" onKeyDown={(e) => { if (e.key === "Enter" && source.trim()) importPack(); }} />
            <Button size="sm" variant="secondary" disabled={!source.trim() || busy} onClick={importPack}>Import</Button>
            <span className="basis-full break-words text-[11.5px] leading-4 text-dim">Any repository laid out as <span className="mono">agents/*.md</span> (role cards with front matter) and, optionally, <span className="mono">skills/*/SKILL.md</span>: the formats Claude Code subagents, Agent Skills and ECC use. Read what you import; a role card is instructions an agent will follow.</span>
          </div>
        </Card>
      )}
      <SpecialistDialog id={view} onClose={() => setView(null)} />
      <ChooseDialog pack={choose} onClose={() => setChoose(null)} onSave={async (p, names) => { await set(p, true, names); setChoose(null); }} />
    </div>
  );
}

/** A project's part of the catalog: who does which kind of work here, and what its security testing may touch. */
export function ProjectStaffing({ project }: { project: string }) {
  const [memory, setMemory] = useState<Record<string, string>>({});
  const [targets, setTargets] = useState("");
  const [saved, setSaved] = useState("");
  useEffect(() => {
    catalogApi.memory(project).then(setMemory).catch(() => setMemory({}));
    catalogApi.scope(project).then((t) => { setTargets(t.join(", ")); setSaved(t.join(", ")); }).catch(() => undefined);
  }, [project]);
  const saveScope = async () => {
    try {
      const t = await catalogApi.setScope(project, targets.split(/[,\s]+/).map((x) => x.trim()).filter(Boolean));
      setTargets(t.join(", ")); setSaved(t.join(", "));
      toast(t.length ? `Security testing of ${project} may touch ${t.join(", ")}` : "No targets: security testing cannot run in this project");
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const say = (c: string) => (c === "none" ? "nobody" : c.startsWith("specialist:") ? c.slice(11).replace("@", " on ") : c.replace("agent:", "your agent "));
  return (
    <div className="grid gap-4" data-project-staffing>
      <div>
        <div className="text-label mb-1.5">Staffing</div>
        {Object.keys(memory).length ? (
          <div className="grid gap-1">
            {Object.entries(memory).map(([role, choice]) => (
              <div key={role} className="flex items-center gap-2 rounded-md border border-border px-2.5 py-1.5 text-[12.5px]" data-staffing-memory={role}>
                <span className="w-[90px] shrink-0 capitalize text-muted">{role}</span><span className="min-w-0 flex-1 truncate text-fg">{say(choice)}</span>
                <Button size="xs" variant="ghost" onClick={() => catalogApi.remember(project, role, null).then(setMemory)}>forget</Button>
              </div>
            ))}
          </div>
        ) : <div className="rounded-md border border-dashed border-border px-2.5 py-2 text-[12px] text-dim">Nothing remembered. When the lead asks who should do a kind of work here and you tick remember, your answer is kept here.</div>}
      </div>
      <div>
        <div className="text-label mb-1.5 flex items-baseline justify-between"><span>Security testing targets</span><span className="text-meta font-normal">localhost and private addresses only</span></div>
        <div className="flex items-center gap-2">
          <Input value={targets} onChange={(e) => setTargets(e.target.value)} placeholder="127.0.0.1:8000, 10.0.0.12" className="mono" data-security-targets onKeyDown={(e) => { if (e.key === "Enter") saveScope(); }} />
          <Button size="sm" variant="secondary" disabled={targets === saved} onClick={saveScope}>Save</Button>
        </div>
        <div className="mt-1 text-[11.5px] leading-4 text-dim">What the security-testing specialists may touch in this project. Every run of theirs needs your approval, asks before each action, and is refused anything that names another host.</div>
      </div>
    </div>
  );
}
