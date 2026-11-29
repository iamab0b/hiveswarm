import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { askConfirm } from "@/lib/ask";
import { useStore } from "@/lib/store";
import { day, useWork, work } from "@/lib/work";
import { EmptyState } from "../bits";
import { Button } from "../ui/button";
import { Card } from "../ui/card";
import { Input } from "../ui/fields";
import { ProgressBar } from "./bits";
import { IssueBrowser } from "./IssueBrowser";

/** A project's waves: time boxes of a week or two. What one does not finish rolls into the next when it closes. */
export function WavesPage() {
  const { project = "" } = useParams();
  const { data, reload } = useWork(() => work.waves(project), [project]);
  const [days, setDays] = useState("7");
  const [name, setName] = useState("");
  const add = async () => {
    try {
      await work.createWave({ project, days: Number(days) || 7, name: name.trim() || null });
      setName("");
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  const list = data || [];
  return (
    <div className="h-full overflow-y-auto" data-waves>
      <div className="mx-auto max-w-[980px] px-6 py-5">
        <div className="mb-4 flex items-end gap-2">
          <div className="min-w-0 flex-1"><div className="text-title">Waves <span className="num text-[13px] font-normal text-dim">{project}</span></div>
            <div className="text-[12px] text-muted">A wave is a stretch of time with the issues you mean to finish in it. When it ends, what is not done moves to the next one by itself.</div></div>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="name (optional)" className="w-[170px]" />
          <Input value={days} onChange={(e) => setDays(e.target.value)} className="w-[64px] text-center" aria-label="days" />
          <span className="pb-2 text-[12px] text-muted">days</span>
          <Button variant="primary" onClick={add} data-new-wave>{list.some((w) => w.status !== "completed") ? "Add the next wave" : "Start a wave"}</Button>
        </div>
        {list.length ? (
          <Card className="divide-y divide-border overflow-hidden">
            {list.map((w) => (
              <Link key={w.id} to={`/work/waves/${w.id}`} className="flex min-h-11 items-center gap-3 px-4 py-2 hover:bg-surface-2" data-wave-row={w.number}>
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg">{w.name}</span>
                <span className={`w-[84px] shrink-0 text-[12px] ${w.status === "active" ? "text-accent" : "text-muted"}`}>{w.status}</span>
                <span className="w-[130px] shrink-0 text-[12px] text-muted">{day(w.starts_at)} – {day(w.ends_at)}</span>
                <ProgressBar done={w.progress.done} total={w.progress.total} className="shrink-0" />
                <span className="w-[90px] shrink-0 text-right text-[12px] text-dim">{w.progress.rolled ? `${w.progress.rolled} rolled over` : ""}</span>
              </Link>
            ))}
          </Card>
        ) : <Card><EmptyState className="min-h-[140px]" title="No waves" hint="You can run a project without them. Start one when you want a rhythm: a week of work, a look at what got done, the rest carried over." /></Card>}
      </div>
    </div>
  );
}

export function WavePage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { data: w, reload, error } = useWork(() => work.wave(id), [id]);
  const setWorkProject = useStore((s) => s.setWorkProject);
  useEffect(() => { if (w) setWorkProject(w.project); }, [w?.project, setWorkProject]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <div className="p-6 text-[13px] text-muted">{error}</div>;
  if (!w) return <div className="p-6 text-[12px] text-dim">loading</div>;
  return (
    <IssueBrowser base={{ project: w.project, wave: w.id }} storageKey={`wave.${w.id}`} initialDisplay={{ closed: true }}
      title={<><Link to={`/work/p/${w.project}/waves`} className="font-normal text-muted hover:text-fg">{w.project} waves</Link><span className="font-normal text-dim">/</span>{w.name}</>}
      subtitle={<>{w.status} · {day(w.starts_at)} – {day(w.ends_at)} · {w.progress.done} of {w.progress.total} done{w.progress.rolled ? ` · ${w.progress.rolled} rolled over` : ""}</>}
      right={w.status !== "completed" ? (
        <>
          <Button size="sm" variant="ghost" onClick={() => askConfirm({ title: `Close ${w.name} now?`, body: "What is not done moves to the next wave, or out of any wave when there is none.", action: "Close the wave" }).then((yes) => { if (yes) work.closeWave(w.id).then(reload).catch((e) => toast.error(String(e.message))); })} data-close-wave>close now</Button>
          <Button size="sm" variant="ghost" className="hover:text-danger" onClick={() => askConfirm({ title: `Delete ${w.name}?`, body: "Its issues stay, without a wave.", action: "Delete", danger: true }).then((yes) => { if (yes) work.removeWave(w.id).then(() => nav(`/work/p/${w.project}/waves`)); })}>delete</Button>
        </>
      ) : null} />
  );
}
