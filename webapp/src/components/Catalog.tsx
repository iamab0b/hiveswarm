import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { ChevronDown, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { catalogApi, type Pack, type Specialist } from "@/lib/work";
import { EmptyState } from "./bits";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { Dialog, DialogBody, DialogContent, DialogHeader } from "./ui/dialog";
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

/**
 * The catalog: specialists the lead can staff a run with when no agent of yours is suited to the work. A pack does
 * nothing until it is turned on, and a specialist is loaded only into the run that uses it.
 */
export function CatalogSection() {
  const [packs, setPacks] = useState<Pack[] | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [view, setView] = useState<string | null>(null);
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const reload = useCallback(() => catalogApi.get().then((r) => setPacks(r.packs)).catch(() => setPacks([])), []);
  useEffect(() => { reload(); }, [reload]);
  const toggle = async (p: Pack, on: boolean) => {
    try {
      await catalogApi.toggle(p.name, on);
      toast(on ? `${p.title} is on: the lead can use its ${p.specialists.length} specialist${p.specialists.length === 1 ? "" : "s"}` : `${p.title} is off`);
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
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
    <div data-catalog>
      <div className="mb-2">
        <div className="text-label text-fg">Catalog</div>
        <div className="max-w-4xl text-[12px] text-muted">Ready-made specialists: a role card, the skills it relies on and a suggested model. When the lead needs a kind of work none of your agents is suited to, it asks you who should do it and offers these beside your own agents. Nothing here is on by default, and a specialist is loaded into the one run that uses it.</div>
      </div>
      {packs === null ? null : (
        <Card className="divide-y divide-border overflow-hidden">
          {packs.map((p) => (
            <div key={p.name} data-pack={p.name} data-enabled={p.enabled ? "true" : "false"}>
              <div className="flex min-h-12 items-center gap-3 px-3 py-2">
                <button type="button" aria-label="specialists" className="flex h-6 w-6 shrink-0 items-center justify-center rounded-sm text-dim hover:bg-surface-2 hover:text-fg" onClick={() => setOpen((o) => ({ ...o, [p.name]: !o[p.name] }))}>{open[p.name] ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}</button>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-[13px] font-medium text-fg">{p.title}<span className="num text-[12px] font-normal text-dim">{p.specialists.length} specialist{p.specialists.length === 1 ? "" : "s"} · {p.skills.length} skill{p.skills.length === 1 ? "" : "s"}</span>
                    {p.scoped ? <span className="rounded-sm border border-accent/60 px-1 text-[11px] font-normal text-accent">tests a running system</span> : null}{!p.builtin ? <span className="rounded-sm border border-border px-1 text-[11px] font-normal text-muted">imported</span> : null}</div>
                  <div className="text-[12px] leading-[18px] text-muted">{p.description}</div>
                  {p.notice || p.source ? <div className="text-[11.5px] leading-4 text-dim">{p.notice || `from ${p.source}`}{p.license ? ` · ${p.license}` : ""}</div> : null}
                  {p.error ? <div className="text-[12px] text-danger">{p.error}</div> : null}
                </div>
                {!p.builtin ? <Button size="xs" variant="ghost" className="hover:text-danger" onClick={() => catalogApi.remove(p.name).then(reload).catch((e) => toast.error(String(e.message)))}>remove</Button> : null}
                <span data-pack-switch={p.name}><Switch checked={p.enabled} onChange={(v) => toggle(p, v)} /></span>
              </div>
              {open[p.name] ? (
                <div className="border-t border-border bg-surface-2/50">
                  {p.specialists.map((s) => (
                    <div key={s.id} className={cn("flex min-h-9 items-center gap-3 border-b border-border px-3 py-1 pl-12 text-[12.5px] last:border-b-0")} data-specialist={s.id}>
                      <span className="w-[190px] shrink-0 truncate font-medium text-fg">{s.title}</span>
                      <span className="min-w-0 flex-1 truncate text-muted" title={s.description}>{s.description}</span>
                      <span className="hidden w-[150px] shrink-0 truncate text-meta lg:block">{s.roles.join(", ")}</span>
                      <span className="hidden w-[170px] shrink-0 truncate text-meta xl:block" title={s.skills.join(", ")}>{s.skills.length ? s.skills.join(", ") : "no skills"}</span>
                      <Button size="xs" variant="ghost" onClick={() => setView(s.id)}>read its card</Button>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
          {!packs.length ? <EmptyState className="min-h-[100px]" title="No packs" /> : null}
          <div className="flex flex-wrap items-center gap-2 px-3 py-2" data-catalog-import>
            <span className="text-[12.5px] text-fg">Import a pack</span>
            <Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="a git URL, or a folder on the hub" className="h-7 min-w-[260px] flex-1 mono" onKeyDown={(e) => { if (e.key === "Enter" && source.trim()) importPack(); }} />
            <Button size="sm" variant="secondary" disabled={!source.trim() || busy} onClick={importPack}>Import</Button>
            <span className="basis-full text-[11.5px] leading-4 text-dim">Any repository laid out as <span className="mono">agents/*.md</span> (role cards with front matter) and, optionally, <span className="mono">skills/*/SKILL.md</span>: the formats Claude Code subagents, Agent Skills and ECC use. Read what you import; a role card is instructions an agent will follow.</span>
          </div>
        </Card>
      )}
      <SpecialistDialog id={view} onClose={() => setView(null)} />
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
