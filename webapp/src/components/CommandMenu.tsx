import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useStore } from "@/lib/store";
import { HOME, cn } from "@/lib/utils";
import { work as workApi, type IssueRef } from "@/lib/work";
import { StatusIcon } from "./work/bits";

interface Cmd { id: string; label: string; hint?: string; group: string; run: () => void; icon?: React.ReactNode; keys?: string }

/**
 * The command menu: type a few letters to go to any page or workspace, open an issue by its key or title, or do
 * something (new issue, a shell, the sidebar). Ctrl+Shift+K anywhere; Ctrl+K when you are not in a terminal.
 */
export function CommandMenu({ onHelp }: { onHelp: () => void }) {
  const open = useStore((s) => s.menu);
  const setOpen = useStore((s) => s.setMenu);
  const projects = useStore((s) => s.projects);
  const theme = useStore((s) => s.theme);
  const setTheme = useStore((s) => s.setTheme);
  const toggleSidebar = useStore((s) => s.toggleSidebar);
  const setCreating = useStore((s) => s.setCreating);
  const nav = useNavigate();
  const loc = useLocation();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [found, setFound] = useState<{ issues: (IssueRef & { priority: number })[]; goals: { id: string; name: string; project: string }[]; pages: { id: string; title: string; project: string }[] }>({ issues: [], goals: [], pages: [] });
  const listRef = useRef<HTMLDivElement>(null);
  const names = useMemo(() => Object.keys(projects), [projects]);
  const here = loc.pathname.match(/^\/(?:work\/)?p\/([^/]+)/)?.[1];
  const project = here ? decodeURIComponent(here) : names[0];

  useEffect(() => { if (open) { setQ(""); setSel(0); setFound({ issues: [], goals: [], pages: [] }); } }, [open]);
  useEffect(() => {
    if (!open || q.trim().length < 2) { setFound({ issues: [], goals: [], pages: [] }); return; }
    let live = true;
    const t = setTimeout(() => { workApi.search(q.trim()).then((r) => { if (live) setFound(r); }).catch(() => undefined); }, 120);
    return () => { live = false; clearTimeout(t); };
  }, [q, open]);

  const cmds = useMemo<Cmd[]>(() => {
    const go = (to: string) => () => nav(to);
    const out: Cmd[] = [
      { id: "new", label: "New issue", group: "Do", keys: "C", run: () => setCreating({ project }) },
      { id: "inbox", label: "Inbox", group: "Go to", keys: "G I", run: go("/work/inbox") },
      { id: "my", label: "My issues", group: "Go to", keys: "G M", run: go("/work/my") },
      { id: "reviews", label: "Reviews", group: "Go to", keys: "G R", run: go("/work/reviews") },
      { id: "all", label: "All issues", group: "Go to", run: go("/work/all") },
      { id: "home", label: "Home", hint: "the chat agent that belongs to no project", group: "Go to", keys: "Ctrl+Shift+H", run: go("/") },
      { id: "control", label: "Control", hint: "projects, connections, profiles, catalog", group: "Go to", keys: "Ctrl+Shift+P", run: go("/control") },
      { id: "catalog", label: "Catalog", hint: "specialists and packs", group: "Go to", run: go("/control#catalog") },
      { id: "connections", label: "Connections", hint: "subscriptions, API endpoints, harnesses", group: "Go to", run: go("/control#connections") },
    ];
    names.forEach((n, i) => {
      out.push({ id: `ws-${n}`, label: `${n}: terminals`, group: "Workspaces", keys: i < 9 ? `Ctrl+Shift+${i + 1}` : undefined, run: go(`/p/${n}`) });
      out.push({ id: `is-${n}`, label: `${n}: issues`, group: "Workspaces", run: go(`/work/p/${n}/issues`) });
      out.push({ id: `tr-${n}`, label: `${n}: triage`, group: "Workspaces", run: go(`/work/p/${n}/triage`) });
      out.push({ id: `go-${n}`, label: `${n}: goals`, group: "Workspaces", run: go(`/work/p/${n}/goals`) });
      out.push({ id: `wa-${n}`, label: `${n}: waves`, group: "Workspaces", run: go(`/work/p/${n}/waves`) });
      out.push({ id: `pa-${n}`, label: `${n}: pages`, group: "Workspaces", run: go(`/work/p/${n}/pages`) });
    });
    out.push({ id: "sidebar", label: "Show or hide the sidebar", group: "Do", keys: "Ctrl+Shift+B", run: () => toggleSidebar(loc.pathname.startsWith("/work") ? "work" : "terminals") });
    out.push({ id: "theme", label: theme === "dark" ? "Light theme" : "Dark theme", group: "Do", run: () => setTheme(theme === "dark" ? "light" : "dark") });
    out.push({ id: "keys", label: "Keys", group: "Do", keys: "?", run: onHelp });
    return out;
  }, [names, nav, project, setCreating, theme, setTheme, toggleSidebar, loc.pathname, onHelp]);

  const items = useMemo<Cmd[]>(() => {
    const needle = q.trim().toLowerCase();
    const words = needle.split(/\s+/).filter(Boolean);
    const match = (c: Cmd) => words.every((w) => `${c.label} ${c.hint || ""} ${c.group}`.toLowerCase().includes(w));
    const base = needle ? cmds.filter(match) : cmds.filter((c) => c.group !== "Workspaces" || c.id.startsWith("ws-"));
    const dyn: Cmd[] = [
      ...found.issues.map((i) => ({ id: `i-${i.id}`, label: i.title, hint: i.key, group: "Issues", icon: <StatusIcon status={i.status} />, run: () => nav(`/work/issue/${i.key}`) })),
      ...found.goals.map((g) => ({ id: `g-${g.id}`, label: g.name, hint: `goal · ${g.project}`, group: "Goals", run: () => nav(`/work/goals/${g.id}`) })),
      ...found.pages.map((p) => ({ id: `p-${p.id}`, label: p.title, hint: `page · ${p.project}`, group: "Pages", run: () => nav(`/work/pages/${p.id}`) })),
    ];
    return [...dyn, ...base].slice(0, 60);
  }, [q, cmds, found, nav]);

  useEffect(() => { setSel(0); }, [q]);
  useEffect(() => { listRef.current?.querySelector<HTMLElement>(`[data-cmd-index="${sel}"]`)?.scrollIntoView({ block: "nearest" }); }, [sel]);
  const run = (c: Cmd | undefined) => { if (!c) return; setOpen(false); c.run(); };
  let lastGroup = "";
  return (
    <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-[80] bg-black/40" />
        <DialogPrimitive.Content aria-describedby={undefined} data-command-menu
          className="fixed left-1/2 top-[12vh] z-[80] w-[min(620px,92vw)] -translate-x-1/2 overflow-hidden rounded-xl border border-border-strong bg-surface text-fg shadow-[var(--shadow-pop)] outline-none">
          <DialogPrimitive.Title className="sr-only">Command menu</DialogPrimitive.Title>
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Go to, open an issue, or do something…" spellCheck={false}
            className="h-11 w-full border-b border-border bg-transparent px-4 text-[14px] text-fg placeholder:text-dim focus:outline-none" data-command-input
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
              else if (e.key === "Enter") { e.preventDefault(); run(items[sel]); }
            }} />
          <div ref={listRef} className="max-h-[52vh] overflow-y-auto p-1">
            {items.map((c, i) => {
              const head = c.group !== lastGroup ? c.group : null;
              lastGroup = c.group;
              return (
                <div key={c.id}>
                  {head ? <div className="px-3 pb-0.5 pt-2 text-[11px] font-medium text-dim">{head}</div> : null}
                  <button type="button" data-cmd-index={i} data-cmd={c.id} onMouseEnter={() => setSel(i)} onClick={() => run(c)}
                    className={cn("flex h-8 w-full items-center gap-2.5 rounded-md px-3 text-left text-[13px]", i === sel ? "bg-surface-2 text-fg" : "text-muted")}>
                    {c.icon}
                    <span className="min-w-0 truncate text-fg">{c.label}</span>
                    {c.hint ? <span className="min-w-0 shrink truncate text-[12px] text-dim">{c.hint}</span> : null}
                    <span className="flex-1" />
                    {c.keys ? <kbd className="key shrink-0">{c.keys}</kbd> : null}
                  </button>
                </div>
              );
            })}
            {!items.length ? <div className="px-3 py-6 text-center text-[12.5px] text-muted">Nothing matches “{q}”.</div> : null}
          </div>
          <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-[11px] text-dim">
            <span><kbd className="key">↑↓</kbd> move</span><span><kbd className="key">Enter</kbd> open</span><span><kbd className="key">Esc</kbd> close</span>
            <span className="flex-1" /><span>{project && project !== HOME ? `new issues go to ${project}` : ""}</span>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
