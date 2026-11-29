import { useEffect, useMemo, useRef, useState } from "react";
import { work, day, type GoalProgress } from "@/lib/work";

const PAD = { l: 30, r: 14, t: 10, b: 22 };
const H = 176;

type Point = GoalProgress["points"][number];

/** The value of a step series at time `t`: the last point at or before it. */
function at(points: Point[], t: number): Point | null {
  let hit: Point | null = null;
  for (const p of points) {
    if (p.ts > t) break;
    hit = p;
  }
  return hit;
}

function niceMax(v: number): number {
  if (v <= 4) return Math.max(v, 1);
  const step = v <= 10 ? 2 : v <= 25 ? 5 : v <= 60 ? 10 : v <= 150 ? 25 : 50;
  return Math.ceil(v / step) * step;
}

/**
 * A goal's burn-up: how many issues are in scope, how many are being worked on and how many are done, as steps over
 * time. With a target date it also draws the pace that would finish today's scope on that day.
 */
export function ProgressGraph({ goalId, stamp }: { goalId: string; stamp: string }) {
  const [data, setData] = useState<GoalProgress | null>(null);
  const [w, setW] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { work.goalProgress(goalId).then(setData).catch(() => setData(null)); }, [goalId, stamp]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const read = () => setW(el.clientWidth);
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const g = useMemo(() => {
    if (!data || !data.points.length || w < 120) return null;
    const t0 = data.start;
    const t1 = Math.max(data.end, data.target || 0, t0 + 3600);
    const top = niceMax(Math.max(...data.points.map((p) => p.scope), 1));
    const x = (t: number) => PAD.l + ((t - t0) / (t1 - t0)) * (w - PAD.l - PAD.r);
    const y = (v: number) => PAD.t + (1 - v / top) * (H - PAD.t - PAD.b);
    const steps = (pick: (p: Point) => number) => {
      let d = `M${x(t0).toFixed(1)},${y(0).toFixed(1)}`;
      for (const p of data.points) d += `H${x(p.ts).toFixed(1)}V${y(pick(p)).toFixed(1)}`;
      return d + `H${x(data.end).toFixed(1)}`;
    };
    const done = steps((p) => p.done);
    return {
      t0, t1, top, x, y,
      scope: steps((p) => p.scope),
      started: steps((p) => p.done + p.started),
      done,
      area: `${done}V${y(0).toFixed(1)}H${x(t0).toFixed(1)}Z`,
    };
  }, [data, w]);

  const read = hover != null && data ? at(data.points, hover) : null;
  const shown = read || (data ? { ts: data.end, ...data.now } : null);
  return (
    <div data-goal-graph>
      <div className="mb-1 flex flex-wrap items-center gap-x-4 gap-y-0.5 text-[11.5px] text-muted">
        <span className="num text-dim" data-graph-when>{hover != null ? day(hover) : "now"}</span>
        <span className="flex items-center gap-1.5"><span className="h-[2px] w-3 bg-dim" />scope <span className="num text-fg" data-graph-scope>{shown?.scope ?? 0}</span></span>
        <span className="flex items-center gap-1.5"><span className="h-[2px] w-3 bg-accent" />in progress <span className="num text-fg" data-graph-started>{shown?.started ?? 0}</span></span>
        <span className="flex items-center gap-1.5"><span className="h-[2px] w-3 bg-fg" />done <span className="num text-fg" data-graph-done>{shown?.done ?? 0}</span></span>
        {data?.target ? <span className="flex items-center gap-1.5"><span className="h-0 w-3 border-t border-dashed border-dim" />pace for {day(data.target)}</span> : null}
      </div>
      <div ref={box} className="rounded-md border border-border">
        {g && data ? (
          <svg width={w} height={H} role="img" aria-label="Scope, work in progress and finished issues over time" className="block"
            onMouseMove={(e) => {
              const r = e.currentTarget.getBoundingClientRect();
              const f = (e.clientX - r.left - PAD.l) / (w - PAD.l - PAD.r);
              setHover(f < 0 || f > 1 ? null : Math.min(g.t0 + f * (g.t1 - g.t0), data.end));
            }}
            onMouseLeave={() => setHover(null)}>
            {[0, g.top / 2, g.top].filter((v, i, a) => Number.isInteger(v) && a.indexOf(v) === i).map((v) => (
              <g key={v}>
                <line x1={PAD.l} x2={w - PAD.r} y1={g.y(v)} y2={g.y(v)} stroke="var(--border)" />
                <text x={PAD.l - 6} y={g.y(v) + 3.5} textAnchor="end" fontSize="10.5" fill="var(--dim)">{v}</text>
              </g>
            ))}
            {data.target ? <line x1={g.x(g.t0)} y1={g.y(0)} x2={g.x(data.target)} y2={g.y(data.now.scope)} stroke="var(--dim)" strokeDasharray="3 4" data-graph-pace /> : null}
            {data.target ? <line x1={g.x(data.target)} x2={g.x(data.target)} y1={PAD.t} y2={H - PAD.b} stroke="var(--border-strong)" /> : null}
            <path d={g.area} fill="var(--fg)" opacity="0.1" />
            <path d={g.scope} fill="none" stroke="var(--dim)" strokeWidth="1.25" data-graph-line="scope" />
            <path d={g.started} fill="none" stroke="var(--accent)" strokeWidth="1.25" data-graph-line="started" />
            <path d={g.done} fill="none" stroke="var(--fg)" strokeWidth="1.5" data-graph-line="done" />
            {hover != null ? <line x1={g.x(hover)} x2={g.x(hover)} y1={PAD.t} y2={H - PAD.b} stroke="var(--border-strong)" /> : null}
            <text x={PAD.l} y={H - 6} fontSize="10.5" fill="var(--dim)">{day(g.t0)}</text>
            {data.target && data.target > data.end
              ? <><text x={Math.min(Math.max(g.x(data.end), PAD.l + 60), w - PAD.r - 70)} y={H - 6} textAnchor="middle" fontSize="10.5" fill="var(--dim)">today</text>
                <text x={w - PAD.r} y={H - 6} textAnchor="end" fontSize="10.5" fill="var(--dim)">{day(data.target)}</text></>
              : <text x={w - PAD.r} y={H - 6} textAnchor="end" fontSize="10.5" fill="var(--dim)">{data.status === "completed" ? day(data.end) : "today"}</text>}
          </svg>
        ) : (
          <div className="flex items-center justify-center px-4 text-center text-[12px] text-dim" style={{ height: H }}>
            {data && !data.points.length ? "No issues count towards this goal yet. The graph starts with the first one." : ""}
          </div>
        )}
      </div>
    </div>
  );
}
