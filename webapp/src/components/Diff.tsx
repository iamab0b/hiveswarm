import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";

export interface DiffLine { t: string; s: string; old?: number; new?: number }
export interface DiffFile { name: string; add: number; del: number; lines: DiffLine[] }
export type DiffMode = "unified" | "split";

/** A `git diff` as files of lines, each line knowing its number on the old and the new side. */
export function parseDiff(diff: string): DiffFile[] {
  const files: DiffFile[] = [];
  let cur: DiffFile | null = null;
  let o = 0, n = 0;
  const rows = diff.split("\n");
  if (rows[rows.length - 1] === "") rows.pop();  // the text ends with a newline; that is not an empty line of the file
  for (const raw of rows) {
    if (raw.startsWith("diff --git")) {
      const m = raw.match(/ b\/(.+)$/);
      cur = { name: m ? m[1] : raw, add: 0, del: 0, lines: [] };
      files.push(cur);
      continue;
    }
    if (!cur) continue;
    if (raw.startsWith("+++") || raw.startsWith("---") || raw.startsWith("index ") || raw.startsWith("new file") || raw.startsWith("deleted file") || raw.startsWith("similarity") || raw.startsWith("rename ") || raw.startsWith("old mode") || raw.startsWith("new mode") || raw.startsWith("Binary files")) {
      if (raw.startsWith("Binary files")) cur.lines.push({ t: "@", s: "binary file" });
      continue;
    }
    if (raw.startsWith("@@")) {
      const m = raw.match(/@@ -(\d+)(?:,\d+)? \+(\d+)/);
      o = m ? Number(m[1]) : 0;
      n = m ? Number(m[2]) : 0;
      cur.lines.push({ t: "@", s: raw });
      continue;
    }
    if (raw.startsWith("+")) { cur.add++; cur.lines.push({ t: "+", s: raw.slice(1), new: n++ }); continue; }
    if (raw.startsWith("-")) { cur.del++; cur.lines.push({ t: "-", s: raw.slice(1), old: o++ }); continue; }
    if (raw.startsWith("\\")) continue;
    cur.lines.push({ t: " ", s: raw.slice(1), old: o++, new: n++ });
  }
  return files;
}

type Side = DiffLine | null;

/** Pair a file's lines for two columns: a run of removals sits beside the run of additions that replaced it. */
export function sideBySide(lines: DiffLine[]): ({ hunk: string } | { left: Side; right: Side })[] {
  const rows: ({ hunk: string } | { left: Side; right: Side })[] = [];
  let minus: DiffLine[] = [];
  let plus: DiffLine[] = [];
  const flush = () => {
    for (let i = 0; i < Math.max(minus.length, plus.length); i++) rows.push({ left: minus[i] || null, right: plus[i] || null });
    minus = [];
    plus = [];
  };
  for (const l of lines) {
    if (l.t === "-") { if (plus.length) flush(); minus.push(l); }
    else if (l.t === "+") plus.push(l);
    else {
      flush();
      rows.push(l.t === "@" ? { hunk: l.s } : { left: l, right: l });
    }
  }
  flush();
  return rows;
}

const KEY = "hiveswarm.diff";
const EVENT = "hm:diff-mode";

/** Unified or side by side: one choice for every diff in the app, remembered on this machine. */
export function useDiffMode(): [DiffMode, (m: DiffMode) => void] {
  const read = (): DiffMode => { try { return localStorage.getItem(KEY) === "split" ? "split" : "unified"; } catch { return "unified"; } };
  const [mode, setMode] = useState<DiffMode>(read);
  useEffect(() => {
    const on = () => setMode(read());
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  return [mode, (m) => { try { localStorage.setItem(KEY, m); } catch { /* private window */ } setMode(m); window.dispatchEvent(new Event(EVENT)); }];
}

export function DiffModeToggle({ className }: { className?: string }) {
  const [mode, setMode] = useDiffMode();
  return (
    <span className={cn("inline-flex shrink-0 overflow-hidden rounded-md border border-border text-[11.5px]", className)} data-diff-toggle>
      {(["unified", "split"] as const).map((m) => (
        <button key={m} type="button" aria-pressed={mode === m} data-diff-mode={m} onClick={() => setMode(m)}
          className={cn("h-6 px-2 capitalize", mode === m ? "bg-surface-2 text-fg" : "text-muted hover:text-fg")}>{m}</button>
      ))}
    </span>
  );
}

function Cell({ line, side }: { line: Side; side: "old" | "new" }) {
  if (!line) return <div className="bg-surface-2/50" />;
  const changed = line.t === "+" || line.t === "-";
  return (
    <div className={cn("flex min-w-0", line.t === "+" && "bg-success/10", line.t === "-" && "bg-danger/10")} data-cell={changed ? line.t : "="}>
      <span className="num w-10 shrink-0 select-none pr-2 text-right text-dim">{(side === "old" ? line.old : line.new) ?? ""}</span>
      <span className={cn("min-w-0 flex-1 whitespace-pre-wrap break-all pr-2", line.t === "+" && "text-success", line.t === "-" && "text-danger")}>{line.s}</span>
    </div>
  );
}

/** A diff, file by file. Lines wrap, so neither layout scrolls sideways. */
export function DiffFiles({ text, mode, className, maxLines = 6000 }: { text: string; mode?: DiffMode; className?: string; maxLines?: number }) {
  const [stored] = useDiffMode();
  const view = mode || stored;
  const files = useMemo(() => {
    let left = maxLines;
    return parseDiff(text).map((f) => { const lines = f.lines.slice(0, Math.max(left, 0)); left -= f.lines.length; return { ...f, cut: f.lines.length - lines.length, lines }; });
  }, [text, maxLines]);
  if (!files.length) return <div className={cn("px-3 py-2 text-[12px] text-dim", className)} data-diff>no changes</div>;
  return (
    <div className={cn("grid gap-3", className)} data-diff data-diff-view={view}>
      {files.map((f) => (
        <div key={f.name} className="min-w-0 overflow-hidden rounded-md border border-border" data-diff-file={f.name}>
          <div className="mono flex items-center gap-2 border-b border-border bg-surface-2 px-3 py-1.5 text-[12px]">
            <span className="min-w-0 break-all text-fg">{f.name}</span>
            <span className="shrink-0 text-success">+{f.add}</span>
            <span className="shrink-0 text-danger">−{f.del}</span>
          </div>
          <div className="mono bg-surface text-[12px] leading-[19px]">
            {view === "split" ? sideBySide(f.lines).map((r, i) => "hunk" in r
              ? <div key={i} className="bg-surface-2 px-3 text-muted">{r.hunk}</div>
              : <div key={i} className="grid grid-cols-2 divide-x divide-border" data-split-row><Cell line={r.left} side="old" /><Cell line={r.right} side="new" /></div>)
              : f.lines.map((l, i) => (
                <div key={i} className={cn("flex", l.t === "+" && "bg-success/10", l.t === "-" && "bg-danger/10", l.t === "@" && "bg-surface-2 text-muted")}>
                  <span className="num w-10 shrink-0 select-none pr-2 text-right text-dim">{l.old ?? ""}</span>
                  <span className="num w-10 shrink-0 select-none pr-2 text-right text-dim">{l.new ?? ""}</span>
                  <span className={cn("w-4 shrink-0 select-none", l.t === "+" && "text-success", l.t === "-" && "text-danger")}>{l.t === "@" ? "" : l.t}</span>
                  <span className={cn("min-w-0 flex-1 whitespace-pre-wrap break-all pr-3", l.t === "+" && "text-success", l.t === "-" && "text-danger")}>{l.s}</span>
                </div>
              ))}
            {f.cut > 0 ? <div className="bg-surface-2 px-3 py-1 text-muted">{f.cut} more lines not shown</div> : null}
          </div>
        </div>
      ))}
    </div>
  );
}
