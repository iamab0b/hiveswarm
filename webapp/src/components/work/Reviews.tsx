import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { askConfirm } from "@/lib/ask";
import { GitMerge, Undo2 } from "lucide-react";
import { api } from "@/lib/api";
import { useStore } from "@/lib/store";
import { agentLabel, cn, firstLine } from "@/lib/utils";
import { ago, useWork, work } from "@/lib/work";
import { AgentDot, EmptyState } from "../bits";
import { Button } from "../ui/button";
import { Textarea } from "../ui/fields";
import { IssueKey, PriorityIcon, typingNow } from "./bits";

/** A diff with its additions and removals tinted. */
export function Diff({ text }: { text: string }) {
  const lines = useMemo(() => text.split("\n").slice(0, 4000), [text]);
  return (
    <pre className="mono overflow-x-auto text-[12px] leading-[18px]" data-diff>
      {lines.map((l, i) => (
        <div key={i} className={cn("px-3", l.startsWith("+++") || l.startsWith("---") || l.startsWith("diff ") ? "bg-surface-2 text-fg" : l.startsWith("@@") ? "text-dim" : l.startsWith("+") ? "bg-success/10 text-fg" : l.startsWith("-") ? "bg-danger/10 text-fg" : "text-muted")}>{l || " "}</div>
      ))}
    </pre>
  );
}

/**
 * Work that passed its check and waits for your yes: the diff, what the verifier said, and two answers. Merging
 * closes the issue; sending back starts the same run again with your note.
 */
export function ReviewsPage() {
  const openDetail = useStore((s) => s.openDetail);
  const { data, reload } = useWork(() => work.reviews(), []);
  const list = useMemo(() => data || [], [data]);
  const [selId, setSelId] = useState<string | null>(null);
  const sel = list.find((r) => r.id === selId) || list[0] || null;
  const [diff, setDiff] = useState<{ id: string; stat?: string; diff?: string; error?: string } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!sel) { setDiff(null); return; }
    let live = true;
    setNote("");
    api.diff(sel.id).then((d) => { if (live) setDiff({ id: sel.id, stat: d.stat, diff: d.diff, error: d.ok ? undefined : d.error }); }).catch((e) => live && setDiff({ id: sel.id, error: String(e.message) }));
    return () => { live = false; };
  }, [sel?.id]);  // eslint-disable-line react-hooks/exhaustive-deps
  const merge = async (ack = false) => {
    if (!sel) return;
    setBusy(true);
    try {
      const r = await api.merge(sel.id, ack);
      if (r.ok) { toast.success(`Merged into ${r.into}`); reload(); }
      else if (r.untested && await askConfirm({ title: "This run changed code without touching or running a test", body: r.reason, action: "Merge anyway" })) { setBusy(false); return merge(true); }
      else if (!r.untested) toast.error(r.error || r.reason || "merge failed");
    } catch (e) {
      toast.error(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const sendBack = async () => {
    if (!sel) return;
    try {
      await work.sendBack(sel.id, note);
      toast("Sent back with your note");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingNow(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const i = sel ? list.indexOf(sel) : -1;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); setSelId(list[Math.min(list.length - 1, i + 1)]?.id || null); }
      else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); setSelId(list[Math.max(0, i - 1)]?.id || null); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [list, sel]);
  return (
    <div className="flex h-full min-h-0" data-reviews>
      <div className="flex w-[360px] shrink-0 flex-col border-r border-border">
        <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-3 text-[13px] font-semibold text-fg">Reviews<span className="num font-normal text-dim">{list.length}</span></div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.map((r) => (
            <button key={r.id} type="button" data-review={r.id} onClick={() => setSelId(r.id)} className={cn("flex w-full flex-col gap-0.5 border-b border-border px-3 py-2 text-left", sel?.id === r.id ? "bg-surface-2" : "hover:bg-surface-2/60")}>
              <span className="flex items-center gap-2">{r.issue ? <><PriorityIcon priority={r.issue.priority} /><IssueKey k={r.issue.key} /></> : null}<span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-fg">{r.issue?.title || firstLine(r.spec, 80)}</span><span className="num shrink-0 text-[11px] text-dim">{ago(r.finished_at)}</span></span>
              <span className="flex items-center gap-2 text-[11.5px] text-dim"><span>{r.project}</span><span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap"><AgentDot agent={r.agent} />{agentLabel(r.agent)}</span>{r.untested ? <span className="shrink-0 text-accent">untested</span> : null}<span className="mono min-w-0 truncate">{(r.diff_stat || "").split("\n").pop()?.trim()}</span></span>
            </button>
          ))}
          {!list.length ? <EmptyState title="Nothing to review" hint="A run that passes its acceptance command lands here until you merge it or send it back." /> : null}
        </div>
      </div>
      <div className="flex min-w-0 flex-1 flex-col bg-surface">
        {sel ? (
          <>
            <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-2 border-b border-border px-4 py-1.5">
              {sel.issue ? <Link to={`/work/issue/${sel.issue.key}`} className="mono text-[12px] text-muted hover:text-fg">{sel.issue.key}</Link> : null}
              <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg">{sel.issue?.title || firstLine(sel.spec, 100)}</span>
              <Button size="sm" variant="ghost" onClick={() => openDetail(sel.id)}>events</Button>
              <Button size="sm" variant="primary" disabled={busy} onClick={() => merge()} data-approve-merge><GitMerge className="h-3.5 w-3.5" />Approve and merge</Button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              <div className="grid gap-3 border-b border-border px-4 py-3 text-[12.5px]">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-muted">
                  <span className="inline-flex items-center gap-1.5 text-fg"><AgentDot agent={sel.agent} />{agentLabel(sel.agent)}</span>
                  <span>branch <span className="mono text-fg">{sel.branch}</span></span>
                  {sel.acceptance ? <span>passed <span className="mono text-fg">{sel.acceptance}</span></span> : <span>no acceptance command</span>}
                  {sel.untested ? <span className="text-accent">untested: code changed without a test touched or run</span> : null}
                </div>
                {sel.verifier_log ? <details className="rounded-md border border-border bg-surface-2 px-3 py-1.5"><summary className="cursor-default text-[12px] text-muted">what the check printed</summary><pre className="mono mt-1 max-h-[200px] overflow-auto whitespace-pre-wrap text-[11.5px] text-muted">{sel.verifier_log}</pre></details> : null}
                <div className="flex items-start gap-2">
                  <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Not right yet? Say what to change and send it back to the same agent." data-send-back-note />
                  <Button size="sm" variant="secondary" disabled={!note.trim()} onClick={sendBack} data-send-back><Undo2 className="h-3.5 w-3.5" />Send back</Button>
                </div>
              </div>
              {diff && diff.id === sel.id ? (diff.error ? <div className="px-4 py-3 text-[12.5px] text-danger">{diff.error}</div> : (
                <div className="py-2">{diff.stat ? <pre className="mono border-b border-border px-4 pb-2 text-[11.5px] leading-[18px] text-muted">{diff.stat}</pre> : null}<Diff text={diff.diff || ""} /></div>
              )) : <div className="px-4 py-3 text-[12px] text-dim">loading the diff</div>}
            </div>
          </>
        ) : <EmptyState title="Nothing selected" />}
      </div>
    </div>
  );
}
