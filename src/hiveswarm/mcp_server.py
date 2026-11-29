"""hiveswarm-mcp — an MCP server that lets a Claude Code session (the "lead") command Hiveswarm.

Runs over stdio. Talks to the Hiveswarm daemon with HIVESWARM_URL / HIVESWARM_TOKEN.
Register it once:  claude mcp add hiveswarm -e HIVESWARM_URL=http://<hub>:7778 -e HIVESWARM_TOKEN=<token> -- hiveswarm-mcp
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import httpx

try:
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:
    from mcp.server.fastmcp import FastMCP as _Server

URL = os.environ.get("HIVESWARM_URL", "http://127.0.0.1:7778").rstrip("/")
TOKEN = os.environ.get("HIVESWARM_TOKEN", "")
ORIGIN = os.environ.get("HIVESWARM_ORIGIN", "")
# "lead": everything but the chat agent's own tools. "chat": read-only views, the plan, pause/resume and briefs, plus
# hm_start_project / hm_start_lead. "advisor" (0.2-0.3) is the chat role without those two.
ROLE = os.environ.get("HIVESWARM_ROLE", "lead")
CHAT_SESSION = os.environ.get("HIVESWARM_CHAT_SESSION", "")  # the chat agent's own session id, set by the worker
TASK = os.environ.get("HIVESWARM_TASK", "")        # worker role: the task or session this agent is working in
PROJECT = os.environ.get("HIVESWARM_PROJECT", "")  # worker role: its project
# Who this server's writes to the tracker are signed as: the chat agent, an agent at work (shown as its own name), or the lead.
ACTOR = "chat" if ROLE in ("chat", "advisor") else f"run:{TASK}" if ROLE == "worker" and TASK else "lead"
_HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

logging.getLogger("httpx").setLevel(logging.WARNING)

mcp = _Server(
    "hiveswarm",
    log_level="WARNING",
    instructions=(
        "Hiveswarm is a quota-aware task router across coding agents (Claude Code, Codex, Cursor, Gemini, and local models, "
        "Cursor and others on worker machines). Headless TASKS are planned, routed, run in isolated git worktrees, verified "
        "against an acceptance command and land as branches hiveswarm/<id>. Interactive SESSIONS are agents in their own "
        "tmux terminal that the human can watch and steer; you can steer them too (send, approve, deny, answer, finish). "
        "Typical loop: hm_projects → hm_add_tasks (2-8 independent, verifiable tasks) or hm_new_session → hm_wait → "
        "hm_diff / hm_tail → hm_merge, hm_retry with a better spec, or hm_cancel. Keep the human informed: they see "
        "everything you do in the Hiveswarm app. Save the plan with hm_plan; when hm_wait returns briefs from the "
        "chat agent, act on them and hm_resume."
        " Work is tracked as ISSUES (ORB-12): plan as issues (hm_issue_create, with parent / blocks), hand one to an "
        "agent with hm_delegate (or pass `issue` to hm_add_tasks), read what is ready with hm_ready, leave findings "
        "as hm_comment, and file work that is out of scope instead of doing it: it lands in triage for the human. "
        "A task enqueued without an issue gets one."
        + (" This server runs in the CHAT role: read-only views, the plan, pause/resume and briefs, the tracker, and "
           "hm_start_project / hm_start_lead; dispatching and merging are the lead's." if ROLE in ("chat", "advisor") else "")
        + (f" This server runs in the WORKER role for an agent at work on task {TASK[:8]} in project {PROJECT}: you have "
           "the tracker and mail only (read issues, comment, claim, file follow-ups, which go to triage); you cannot "
           "dispatch or merge." if ROLE == "worker" else "")
    ),
)


try:  # the SDK only shows the model the message of its own ToolError; anything else becomes "Error executing tool"
    from mcp.server.mcpserver.exceptions import ToolError as _ToolError
except ImportError:
    try:
        from mcp.server.fastmcp.exceptions import ToolError as _ToolError
    except ImportError:
        _ToolError = Exception  # type: ignore[assignment,misc]


class HmError(_ToolError):  # type: ignore[valid-type,misc]
    """A failure the model should read: the daemon said no (and why), or it cannot be reached."""


def tool(advisor: bool = False, chat_only: bool = False, worker: bool = False):
    """Register a tool for the lead; with advisor=True also for the chat agent (which gets nothing else, apart from
    the chat_only tools that are its alone); with worker=True also for an agent working on a task or in a session
    (which gets only those: the tracker and mail, nothing that dispatches or merges)."""
    if chat_only:
        return mcp.tool() if ROLE == "chat" else (lambda fn: fn)
    if ROLE == "worker":
        return mcp.tool() if worker else (lambda fn: fn)
    if ROLE in ("advisor", "chat") and not advisor:
        return lambda fn: fn
    return mcp.tool()


HOME = "_home"  # where a chat agent lives before it starts a project; not a project, so the views leave it out


def _req(method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 60, **params: Any) -> Any:
    q = {k: v for k, v in params.items() if v is not None}
    try:
        r = httpx.request(method, URL + path, json=body, params=q, headers=_HEADERS, timeout=timeout)
    except httpx.HTTPError as e:
        raise HmError(f"cannot reach the Hiveswarm daemon at {URL}: {type(e).__name__}") from e
    if r.status_code == 401:
        raise HmError("unauthorized: HIVESWARM_TOKEN is missing or wrong")
    if r.status_code >= 400:
        raise HmError(f"{r.status_code}: {r.text[:300]}")
    return r.json() if r.content else None


def _get(path: str, **params: Any) -> Any:
    return _req("GET", path, **params)


def _post(path: str, body: dict[str, Any] | None = None, timeout: float = 60) -> Any:
    return _req("POST", path, body or {}, timeout=timeout)


def _session(t: dict[str, Any]) -> dict[str, Any]:
    s = t.get("session")
    if isinstance(s, dict):
        return s
    try:
        return json.loads(s or "{}")
    except Exception:
        return {}


def _row(t: dict[str, Any]) -> dict[str, Any]:
    s = _session(t)
    out = {"id": t["id"], "kind": t.get("kind", "task"), "state": t["state"], "project": t["project"],
           "agent": t.get("claimed_by") or s.get("agent"), "attempts": f"{t.get('attempts', 0)}/{t.get('max_attempts', 3)}",
           "spec": (t.get("spec") or "").strip().splitlines()[0][:120] if (t.get("spec") or "").strip() else "",
           "acceptance": t.get("acceptance"), "updated_at": t.get("updated_at")}
    if t["state"] == "done":
        out["branch"] = f"hiveswarm/{t['id']}"
    if s:
        if s.get("role") == "chat" or s.get("lead"):
            out["role"] = "chat" if s.get("role") == "chat" else "lead"
        out["turn"] = s.get("turn")
        if s.get("attention") and t["state"] not in ("done", "failed", "abandoned"):
            out["attention"] = s["attention"]
    fl = t.get("flags")
    if fl and t["state"] not in ("failed", "abandoned"):
        try:
            flags = json.loads(fl) if isinstance(fl, str) else list(fl)
        except Exception:
            flags = []
        if t["state"] == "done":  # only the untested flag outlives a task; it blocks hm_merge until reviewed
            flags = [f for f in flags if f.get("kind") == "untested"]
        if flags:
            out["flags"] = flags
            # a standing-order flag outranks "waiting for input"; a pending permission or question stays in front
            if not out.get("attention") or out["attention"].get("kind") == "input":
                out["attention"] = {"kind": flags[-1].get("kind", "directive"), "summary": flags[-1].get("summary", ""),
                                    "detail": flags[-1].get("detail", ""), "ref": flags[-1].get("ref")}
    return out


def _fmt_log(entries: list[dict[str, Any]]) -> str:
    lines = []
    for e in entries:
        ts = time.strftime("%H:%M:%S", time.localtime(int(e.get("ts") or 0)))
        chunk = (e.get("chunk") or "").rstrip()
        lines.append(f"{ts} {e.get('source', ''):<18} {chunk}")
    return "\n".join(lines)


# ── overview ────────────────────────────────────────────────────────────

@tool(advisor=True)
def hm_status() -> dict[str, Any]:
    """Overall state: task counts by state, agents alive (with capacity and busy lanes), and how many items need a human."""
    s = _get("/summary")
    agents = _get("/agents")
    inbox = _get("/inbox")
    return {"tasks": s.get("tasks", {}), "dispatcher_alive": s.get("dispatcher_alive"),
            "agents": [{"agent": a["agent_id"], "host": a.get("host"), "alive": a.get("alive"), "capacity": a.get("capacity", 1),
                        "busy": a.get("busy", 0), "capabilities": a.get("capabilities")} for a in agents],
            "needs_human": inbox.get("count", 0), "attempts_24h": s.get("attempts_24h", {})}


@tool(advisor=True)
def hm_projects() -> dict[str, Any]:
    """List projects Hiveswarm knows (name → repo path on the hub, verify image, acceptance templates)."""
    return _get("/projects")


@tool()
def hm_delete_project(project: str, purge: bool = False) -> dict[str, Any]:
    """Remove a project from Hiveswarm: its tasks, sessions, logs, standing orders and worktrees. Only when the human
    asked for it. purge=True also deletes the repository on the hub (and local copies go to trash) — never
    set it unless the human said to delete the project's files too."""
    return _req("DELETE", f"/projects/{project}?purge={'true' if purge else 'false'}")


@tool()
def hm_new_project(name: str) -> dict[str, Any]:
    """Create a new empty git project on the hub under projects_root and register it. Name: letters, digits, - and _."""
    return _post("/projects", {"name": name}, timeout=120)


@tool(advisor=True)
def hm_agents() -> list[dict[str, Any]]:
    """Agents registered with the daemon and the lanes the hub runs itself (`local: true`): liveness, host, capacity
    (lanes running), `configured` (lanes in the worker's worker.toml), busy lanes, provider/model/effort, capabilities
    (e.g. 'sessions')."""
    return _get("/agents")


@tool(advisor=True)
def hm_stats() -> dict[str, Any]:
    """How each agent performs, per kind of work: pass rate, average wall time, average and p90 seconds per tool
    step, slow steps (over 120s), trend, and a status — healthy, slow, failing, unknown. `agents` is the per-agent
    summary with its probation list; `cells` is agent × task_type. A slow or failing agent is on probation for that
    task type: Hiveswarm stops routing it hard work of that type but keeps giving it easy pieces so it can recover —
    do the same when you pick agents, and prefer another agent for anything that matters."""
    return _get("/stats/agents")


@tool(advisor=True)
def hm_live(task_id: str) -> dict[str, Any]:
    """What a running lane is doing right now: its open tool step (and how long it has taken), when it last
    produced output, and how many steps it has done. Use it when hm_wait reports a `stalled` lane before deciding
    to cancel it."""
    return _get(f"/tasks/{task_id}/live")


# ── headless tasks ──────────────────────────────────────────────────────

@tool()
def hm_add_tasks(project: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Enqueue headless tasks. Each item: {"spec": "...", "acceptance": "shell command that exits 0 when done" | null,
    "agent": "claude_code" | "codex" | ... | null}. Pass the agent hm_advise recommended; the router honors it while
    that agent is alive and has a free lane, otherwise it picks. Tasks run independently in their own worktree from the
    same base commit, so they must not depend on each other. The acceptance command runs in a clean container checkout
    (python 3.12+pytest, node 22, rust, C/C++; it must install its own dependencies, e.g. "npm ci && npm test").
    Optional per task: "issue": "ORB-12" makes it a run of that issue (without it the task gets an issue of its own),
    "specialist": "core/code-reviewer" has the agent work as that specialist from the catalog (hm_specialists),
    "budget": {"turns": 30, "tokens": 2000000} gives the run less than the configured budget (never more).
    Returns the task ids and the issue each one runs."""
    ids = []
    issues: list[str | None] = []
    for t in tasks:
        spec = (t.get("spec") or "").strip()
        if not spec:
            continue
        r = _post("/tasks", {"project": project, "spec": spec, "acceptance": t.get("acceptance") or None,
                             "agent": t.get("agent") or None, "origin": ORIGIN or None,
                             "issue": t.get("issue") or None, "specialist": t.get("specialist") or None,
                             "budget": t.get("budget") or None})
        ids.append(r["id"])
        issues.append(r.get("issue"))
    return {"ids": ids, "count": len(ids), "issues": issues}


@tool()
def hm_advise(project: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Size the swarm before dispatching. For each planned task ({"spec": "..."}), the decide model classifies
    it and Hiveswarm's routing data picks the agent: returns per task the mode (headless or interactive), the recommended
    agent with a pass estimate and the reason, alternatives, plus how many lanes are free per agent right now and how
    many waves the plan needs. `profile` names the project's profile when it has one: its coders are the only agents
    that take the project's tasks, so pick from them. Call this after planning and before hm_add_tasks / hm_new_session."""
    return _post("/advise", {"project": project, "tasks": [{"spec": t.get("spec") or ""} for t in tasks][:20]}, timeout=180)


@tool(advisor=True)
def hm_list(project: str | None = None, state: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """List tasks and sessions (newest first). state: pending|classified|assigned|running|verifying|done|failed|abandoned."""
    rows = _get("/tasks", project=project, state=state, limit=limit)
    return [_row(t) for t in rows if t.get("project") != HOME]


@tool(advisor=True)
def hm_get(task_id: str) -> dict[str, Any]:
    """Full detail for one task or session: spec, acceptance, classification, every attempt (agent, outcome,
    verifier log excerpt, branch), and the session state if it is a session."""
    d = _get(f"/tasks/{task_id}")
    t = d["task"]
    out = {"task": _row(t), "spec": t.get("spec"), "classification": d.get("classification"),
           "attempts": [{"agent": a.get("agent"), "outcome": a.get("outcome"), "wall_seconds": a.get("wall_seconds"),
                         "branch": a.get("branch"), "diff_stat": a.get("diff_stat"),
                         "verifier_log": (a.get("verifier_log") or "")[-1500:]} for a in d.get("attempts", [])]}
    if t.get("kind") == "session":
        out["session"] = _session(t)
    return out


@tool(advisor=True)
def hm_tail(task_id: str, lines: int = 60) -> str:
    """The last N lines of a task's or session's live log: what the agent said, tools it ran, verifier output,
    routing decisions and handoffs."""
    d = _get(f"/tasks/{task_id}/log", since=0)
    entries = d.get("entries", [])[-max(1, min(lines, 500)):]
    return _fmt_log(entries) or "(no log yet)"


@tool(advisor=True)
def hm_feed(tail: int = 80) -> str:
    """The Hive feed: the most recent coordination events across all tasks and agents."""
    d = _get("/feed", tail=max(1, min(tail, 1000)))
    entries = d.get("entries", [])
    lines = []
    for e in entries:
        ts = time.strftime("%H:%M:%S", time.localtime(int(e.get("ts") or 0)))
        lines.append(f"{ts} {e['task_id'][:8]} {e.get('source', ''):<18} {(e.get('chunk') or '').rstrip()[:300]}")
    return "\n".join(lines) or "(empty)"


_seen_flags: set[tuple[str, str]] = set()


@tool()
def hm_wait(task_ids: list[str], timeout_seconds: int = 120, stop_on_attention: bool = True) -> dict[str, Any]:
    """Block until every listed task/session is terminal (done/failed/abandoned), or one of them needs attention
    (a question, an approval, a session waiting for input, a `directive` flag from a standing-order audit, or a
    `stalled` lane stuck on one step) when stop_on_attention is true, or the chat agent sends a brief, or the timeout
    passes. Call it again to keep waiting. Returns each id's state and, when relevant, its attention item; `briefs`
    carries the chat agent's updates (act on them, then hm_resume) and `paused` the projects on hold."""
    deadline = time.time() + max(5, min(timeout_seconds, 290))
    while True:
        rows = {t["id"]: t for t in _get("/tasks", limit=500)}
        out: dict[str, Any] = {}
        pending = False
        attention = False
        briefs: list[dict[str, Any]] = []
        projects = {rows[t]["project"] for t in task_ids if t in rows}
        for proj in sorted(projects):
            for b in (_get(f"/projects/{proj}/briefs", undelivered="true") or {}).get("briefs", []):
                _post(f"/briefs/{b['id']}/delivered")
                briefs.append({"project": proj, "text": b["text"], "from": b.get("created_by"), "at": b.get("created_at")})
        paused = sorted(p for p in projects if (_get("/projects") or {}).get(p, {}).get("paused"))
        for tid in task_ids:
            t = rows.get(tid)
            if t is None:
                out[tid] = {"state": "unknown"}
                continue
            r = _row(t)
            out[tid] = {"state": r["state"], "agent": r.get("agent"), "branch": r.get("branch")}
            if r.get("flags"):
                out[tid]["flags"] = r["flags"]
            if t["state"] not in ("done", "failed", "abandoned"):
                pending = True
            att = r.get("attention")
            if att and att.get("kind") in ("question", "permission", "input", "usage_limit", "budget", "directive", "stalled"):
                out[tid]["attention"] = att
                if att.get("kind") in ("directive", "stalled"):
                    # a standing-order flag interrupts the wait once; afterwards it is still listed but the lead
                    # decides (correct, cancel, or hm_clear_flag) without hm_wait returning instantly every call
                    key = (tid, str(att.get("summary", ""))[:200])
                    if key not in _seen_flags:
                        _seen_flags.add(key)
                        attention = True
                else:
                    attention = True
        mail: list[dict[str, Any]] = []
        for proj in sorted(projects):
            for m in (_get("/mail", box=f"lead:{proj}", unread="true") or {}).get("mail", []):
                mail.append({"id": m["id"], "from": m["sender"], "subject": m["subject"], "body": m["body"], "issue": m.get("issue"), "project": proj})
        if mail:
            _post("/mail/read", {"ids": [m["id"] for m in mail]})
        if briefs or mail or not pending or (attention and stop_on_attention) or time.time() >= deadline:
            res = {"done": not pending, "needs_attention": attention, "timed_out": pending and time.time() >= deadline and not briefs,
                   "tasks": out}
            if mail:
                res["mail"] = mail
            if briefs:
                res["briefs"] = briefs
                res["note"] = "the chat agent briefed you for the human: read it, adjust the plan (hm_plan) and the swarm, then hm_resume(project)"
            if paused:
                res["paused"] = paused
            return res
        time.sleep(3)


@tool(advisor=True)
def hm_diff(task_id: str, max_chars: int = 20000) -> dict[str, Any]:
    """The diff a done task produced on its branch (base...hiveswarm/<id>): stat plus the patch, truncated."""
    r = _get(f"/tasks/{task_id}/diff")
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error")}
    diff = r.get("diff") or ""
    return {"ok": True, "branch": r.get("branch"), "stat": r.get("stat"),
            "diff": diff[:max_chars] + ("\n… (truncated)" if len(diff) > max_chars else "")}


@tool()
def hm_merge(task_id: str, acknowledge_untested: bool = False) -> dict[str, Any]:
    """Merge a done task's branch into the project's current branch on the hub. Review hm_diff first. A task flagged
    `untested` (code changed without a test touched or run) is refused unless acknowledge_untested=True; prefer
    hm_retry asking for the test, and when you do acknowledge, tell the human why it is safe."""
    return _req("POST", f"/tasks/{task_id}/merge", {}, timeout=180, acknowledge_untested="true" if acknowledge_untested else None,
                by=ACTOR)


@tool(advisor=True)
def hm_deferred(project: str, include_resolved: bool = False) -> dict[str, Any]:
    """The project's deferred ledger: shortcuts and loose ends agents reported under Deferred in their handoffs,
    newest first. Fold the ones that matter into the next wave; hm_deferred_resolve closes an item."""
    r = _get(f"/projects/{project}/deferred", include_resolved="true" if include_resolved else None)
    items = [{"id": i["id"], "text": i["text"], "task_id": i["task_id"], "agent": i["agent"], "created_at": i["created_at"],
              "resolved": bool(i["resolved_at"])} for i in r.get("items", [])]
    return {"project": project, "open": r.get("open", 0), "items": items}


@tool()
def hm_deferred_resolve(deferred_id: str, note: str | None = None) -> dict[str, Any]:
    """Close a deferred item (it was done, or decided against); say why in note."""
    return _post(f"/deferred/{deferred_id}/resolve", {"by": ORIGIN or "lead", "note": note})


@tool(advisor=True)
def hm_plan_get(project: str) -> dict[str, Any]:
    """The project's stored plan (markdown) and when it was last saved, plus whether the project is paused."""
    r = _get(f"/projects/{project}/plan")
    paused = (_get("/projects") or {}).get(project, {}).get("paused")
    return {"project": project, "plan": (r.get("plan") or {}).get("text"), "updated_at": (r.get("plan") or {}).get("updated_at"),
            "updated_by": (r.get("plan") or {}).get("updated_by"), "paused": bool(paused)}


@tool(advisor=True)
def hm_plan(project: str, text: str) -> dict[str, Any]:
    """Save the project's plan (markdown): goals, the waves and their tasks, decisions taken, what is deferred. The
    lead saves it after planning and updates it as things change; the chat agent updates it when the human changes
    it; the human asks the chat agent to show it."""
    return _req("PUT", f"/projects/{project}/plan", {"text": text, "by": ORIGIN or ROLE})


@tool(advisor=True)
def hm_pause(project: str, reason: str) -> dict[str, Any]:
    """Pause the project: no new task or session of it starts and nothing merges until hm_resume. Agents already
    working keep going. Use it before changing course so the brief reaches the lead before more work starts."""
    return _post(f"/projects/{project}/pause", {"by": ORIGIN or ROLE, "reason": reason})


@tool(advisor=True)
def hm_resume(project: str) -> dict[str, Any]:
    """Resume a paused project. The lead calls this once it has read a brief and adjusted; the chat agent or the
    human can call it too."""
    return _post(f"/projects/{project}/resume")


@tool(advisor=True)
def hm_brief(project: str, text: str) -> dict[str, Any]:
    """Hand the lead an update, in five short sections: What happened, What is in flight, Waiting on, The human's
    update, How to proceed. The lead receives it from hm_wait (and in its terminal when it is idle) and is told to
    hm_resume once it has acted on it."""
    return _post(f"/projects/{project}/briefs", {"text": text, "by": ORIGIN or ROLE})


@tool(advisor=True)
def hm_profiles() -> dict[str, Any]:
    """The saved profiles (which model leads a project and which coders take its tasks, with lane counts) and the
    default one. A project's profile is fixed once it has started."""
    r = _get("/profiles") or {}
    out = []
    for p in r.get("profiles") or []:
        if p.get("error"):
            continue
        lead = p.get("lead") or {}
        out.append({"name": p["name"], "default": bool(p.get("default")), "note": p.get("note") or "",
                    "lead": " ".join(x for x in (lead.get("adapter"), lead.get("model"), lead.get("effort")) if x),
                    "coders": [" ".join(x for x in (c.get("adapter"), c.get("model"), c.get("effort")) if x) + f" x{c.get('count', 1)}"
                               for c in p.get("coders") or []],
                    "used_by": [u["project"] for u in p.get("used_by") or []]})
    return {"profiles": out, "default": next((p["name"] for p in out if p["default"]), None)}


@tool(chat_only=True)
def hm_start_project(name: str, brief: str, profile: str | None = None) -> dict[str, Any]:
    """Start a project from this chat: create it (name: letters, digits, dashes), give it a profile (omit for the
    default one; hm_profiles lists them), make this chat agent the project's chat agent and start the project's
    lead with the brief. Naming an existing project that has no chat agent attaches to it instead and hands its
    lead the brief. Works once per chat agent; ask the human to confirm the name and profile first."""
    if not CHAT_SESSION:
        raise HmError("this chat agent was not started by Hiveswarm (no HIVESWARM_CHAT_SESSION), so it cannot be moved into a project")
    return _post(f"/chats/{CHAT_SESSION}/start_project", {"name": name, "brief": brief, "profile": profile})


@tool(chat_only=True)
def hm_start_lead(project: str, message: str | None = None) -> dict[str, Any]:
    """Start the project's lead when none is running (it reopens with its previous conversation if it had one and
    reads the briefs waiting for it), or hand a running lead a message. To change the course of work in flight use
    hm_pause and hm_brief instead."""
    r = _post("/leads", {"project": project, "message": message})
    return {"lead": r.get("id"), "started": bool(r.get("created") or r.get("reopened")), "state": r.get("state")}


@tool(advisor=True)
def hm_recall(query: str, project: str | None = None, limit: int = 8) -> dict[str, Any]:
    """What the swarm learned before that matches the query: failed attempts and why, work that landed, lessons
    the human or the lead stored. The project's memories and the global ones, best first. Empty when memory is
    off ([memory] backend in config.toml)."""
    return _get("/memory/recall", q=query, project=project, limit=limit)


@tool(advisor=True)
def hm_remember(text: str, project: str | None = None, global_scope: bool = False) -> dict[str, Any]:
    """Keep a lesson for next time (one or two sentences: the situation and what to do). Project-scoped unless
    global_scope is true; the daemon already stores failures and finished work on its own."""
    return _post("/memory/remember", {"text": text, "project": project, "global_scope": global_scope, "by": ORIGIN or ROLE})


@tool()
def hm_briefs(project: str) -> list[dict[str, Any]]:
    """Briefs for the lead on this project, newest first, with whether each was delivered."""
    return (_get(f"/projects/{project}/briefs") or {}).get("briefs", [])


@tool()
def hm_retry(task_id: str, spec: str | None = None, acceptance: str | None = None) -> dict[str, Any]:
    """Retry a failed/abandoned task (optionally with an amended spec or acceptance), or reopen an ended session
    (a Claude Code session resumes with its previous context and files; spec becomes the new instruction). A run
    that stopped at its budget starts with the same budget: a larger one is the human's to give."""
    return _post(f"/tasks/{task_id}/retry", {"spec": spec, "acceptance": acceptance, "by": ACTOR})


@tool()
def hm_cancel(task_id: str) -> dict[str, Any]:
    """Cancel a running task or session (kills the agent)."""
    return _post(f"/tasks/{task_id}/cancel")


@tool()
def hm_delete(task_id: str) -> dict[str, Any]:
    """Delete a task or session and its worktree. Cannot be undone."""
    return _req("DELETE", f"/tasks/{task_id}")


# ── interactive sessions ────────────────────────────────────────────────

@tool()
def hm_new_session(project: str, prompt: str, agent: str = "claude_code", permission_mode: str = "auto",
                   acceptance: str | None = None, count: int = 1, issue: str | None = None,
                   specialist: str | None = None, budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Open interactive agent session(s) in their own tmux terminal on a worker machine. The human can watch and steer
    them in the TUI; so can you (hm_send / hm_approve / hm_deny / hm_answer / hm_finish). permission_mode:
    auto (low-risk actions approved automatically, risky ones and questions come to the inbox), acceptEdits, bypass.
    count > 1 opens several copies of the same prompt (parallel attempts). `issue` makes it a run of that issue;
    `specialist` has it work as a specialist from the catalog; `budget` ({"turns": 20, "tokens": 2000000}) gives it
    less than the configured budget (never more). A session that reaches its budget waits for the human: you cannot
    send it on (hm_wait reports it as attention kind "budget"). Returns the session ids."""
    r = _post("/sessions", {"project": project, "spec": prompt, "agent": agent, "permission_mode": permission_mode,
                            "acceptance": acceptance, "count": max(1, min(count, 12)), "origin": ORIGIN or None,
                            "issue": issue or None, "specialist": specialist or None, "budget": budget or None})
    return {"ids": r.get("ids") or [r.get("id")]}


@tool(advisor=True)
def hm_sessions() -> list[dict[str, Any]]:
    """List interactive sessions with their turn (starting/working/waiting/idle/exited) and any pending attention item."""
    return [_row(t) for t in _get("/sessions", limit=100) if t.get("project") != HOME]


@tool(advisor=True)
def hm_inbox() -> list[dict[str, Any]]:
    """Everything that needs a decision: questions (with options), permission requests (with risk), sessions waiting
    for input, usage limits, failures. Ordered by urgency."""
    return [i for i in _get("/inbox").get("items", []) if i.get("project") != HOME]


@tool()
def hm_send(session_id: str, text: str) -> dict[str, Any]:
    """Send a message (an instruction or a free-text answer) to a live session."""
    return _post(f"/sessions/{session_id}/send", {"text": text, "by": ACTOR})


@tool()
def hm_approve(session_id: str) -> dict[str, Any]:
    """Approve the action a session is asking permission for. Check hm_inbox first and think about the risk."""
    return _post(f"/sessions/{session_id}/answer", {"choice": "approve", "by": ACTOR})


@tool()
def hm_deny(session_id: str, message: str | None = None) -> dict[str, Any]:
    """Deny the action a session is asking permission for, optionally telling it what to do instead."""
    if message:
        return _post(f"/sessions/{session_id}/answer", {"choice": "text", "text": message, "by": ACTOR})
    return _post(f"/sessions/{session_id}/answer", {"choice": "deny", "by": ACTOR})


@tool()
def hm_answer(session_id: str, option: int | None = None, text: str | None = None) -> dict[str, Any]:
    """Answer a session's multiple-choice question by option number (1-based) or with free text."""
    if option is not None:
        return _post(f"/sessions/{session_id}/answer", {"choice": str(option), "by": ACTOR})
    return _post(f"/sessions/{session_id}/answer", {"choice": "text", "text": text or "", "by": ACTOR})


@tool()
def hm_finish(session_id: str) -> dict[str, Any]:
    """Finish a session: its worktree is committed, pushed as hiveswarm/<id>, verified, and the terminal closes."""
    return _post(f"/sessions/{session_id}/finish")


@tool()
def hm_directive(text: str, task_id: str | None = None, project: str | None = None, every_tools: int = 8,
                 every_minutes: int = 10, check: bool = True) -> dict[str, Any]:
    """Set a standing order — a paramount rule the agent must keep following (e.g. "never copy code from a repository
    we do not have permission to copy from; write it yourself", "never touch files outside src/billing"). Attach it to
    one task/session (task_id) or to every current and future agent in a project (project). Hiveswarm re-injects it into
    the agent every `every_tools` tool calls or `every_minutes` minutes, whichever comes first (Claude Code agents get it
    mid-turn through hooks; other agents get it between turns), and with check=True asks the decide model after each reminder whether
    the agent's recent activity breaks the order — a likely violation is flagged to you and the human (hm_wait reports
    it as attention kind "directive"). Returns the directive id."""
    return _post("/directives", {"text": text, "task_id": task_id, "project": project, "every_tools": every_tools,
                                 "every_minutes": every_minutes, "check": check, "created_by": ORIGIN or "lead"})


@tool(advisor=True)
def hm_directives(project: str | None = None, task_id: str | None = None) -> list[dict[str, Any]]:
    """List active standing orders for a project or a task, with how often each fired and the last audit result."""
    return _get("/directives", project=project, task_id=task_id)


@tool()
def hm_directive_clear(directive_id: str) -> dict[str, Any]:
    """Remove a standing order."""
    return _req("DELETE", f"/directives/{directive_id}")


@tool()
def hm_clear_flag(task_id: str, kind: str | None = None) -> dict[str, Any]:
    """Clear a task's or session's flags: kind "directive" (a standing-order audit you reviewed and corrected or
    judged a false alarm), "stalled" (a long step you decided is legitimate), or omit kind to clear all of them."""
    return _post(f"/tasks/{task_id}/flags/clear" + (f"?kind={kind}" if kind else ""))


@tool()
def hm_continue(session_id: str, agent: str = "codex", permission_mode: str | None = None) -> dict[str, Any]:
    """Hand a session over to another agent (e.g. after a usage limit): its worktree is saved, the new agent starts
    from those changes with a summary of what happened, and the old session closes."""
    return _post(f"/sessions/{session_id}/continue", {"agent": agent, "permission_mode": permission_mode, "by": ACTOR})


@tool(advisor=True)
def hm_screen(session_id: str, lines: int = 40) -> str:
    """What a session's terminal currently shows (last N lines), fetched from the worker that hosts it."""
    r = _post(f"/sessions/{session_id}/send", {"screen": True, "lines": max(5, min(lines, 200))})
    cid = r.get("command_id")
    if not cid:
        return "(no screen)"
    for _ in range(20):
        time.sleep(0.5)
        c = _get(f"/sessions/commands/{cid}")
        if c.get("done_at"):
            return c.get("result") or "(empty screen)"
    return "(the session host did not answer in time)"


# ── the tracker: issues, triage, goals, waves, pages, mail ────────────────

_PRIO = {0: "none", 1: "urgent", 2: "high", 3: "medium", 4: "low"}


def _issue_row(i: dict[str, Any]) -> dict[str, Any]:
    out = {"key": i["key"], "title": i["title"], "status": i["status"], "priority": _PRIO.get(i.get("priority") or 0, "none"),
           "project": i["project"]}
    if i.get("labels"):
        out["labels"] = i["labels"]
    if i.get("delegate"):
        out["delegate"] = i["delegate"]
    if i.get("claimed_by"):
        out["claimed_by"] = i["claimed_by"]
    if i.get("blocked_by"):
        out["blocked_by"] = [b["key"] for b in i["blocked_by"]]
    if i.get("parent"):
        out["parent"] = i["parent"]["key"]
    if i.get("sub"):
        out["sub_issues"] = f"{i['sub']['done']}/{i['sub']['total']} done"
    if (i.get("runs") or {}).get("last"):
        out["last_run"] = {"id": i["runs"]["last"]["id"], "state": i["runs"]["last"]["state"], "agent": i["runs"]["last"]["agent"]}
    return out


def _mailbox(project: str | None = None) -> str:
    if ROLE in ("chat", "advisor"):
        return "chat"
    if ROLE == "worker":
        return f"run:{TASK[:8]}" if TASK else "agent"
    if not (project or PROJECT):
        raise HmError("which project's lead are you? pass project")
    return f"lead:{project or PROJECT}"


@tool(advisor=True, worker=True)
def hm_issues(project: str | None = None, status: str | None = None, q: str | None = None, label: str | None = None,
              goal: str | None = None, wave: str | None = None, delegate: str | None = None, open_only: bool = True,
              limit: int = 50) -> list[dict[str, Any]]:
    """List issues, most urgent first. status: triage, backlog, todo, in_progress, in_review, done, canceled (several
    with commas); without it, every open issue (open_only=False for closed ones too). q searches title, text and key;
    wave is `active`, `none` or a wave number; goal is a goal id."""
    f = {"project": project or (PROJECT or None), "status": status, "q": q, "label": label, "goal": goal, "wave": wave,
         "delegate": delegate, "open": "1" if (open_only and not status) else None}
    return [_issue_row(i) for i in (_get("/issues", limit=max(1, min(limit, 300)), **f) or {}).get("issues", [])]


@tool(advisor=True, worker=True)
def hm_issue(key: str) -> dict[str, Any]:
    """One issue in full: its text, acceptance command, relations, sub-issues, runs and the comments on it. A
    finished issue also carries `recap`: who did it, what changed and how it was checked, in a few lines."""
    i = _get(f"/issues/{key}")
    out = _issue_row(i)
    if i.get("recap"):
        out["recap"] = i["recap"]
    out.update({"description": i.get("description") or "", "acceptance": i.get("acceptance"), "owner": i.get("owner"),
                "specialist": i.get("specialist"), "estimate": i.get("estimate"), "goal": (i.get("goal") or {}).get("name"),
                "wave": (i.get("wave") or {}).get("name"),
                "relations": {k: [x["key"] for x in v] for k, v in (i.get("relations") or {}).items() if v},
                "sub_issue_list": [{"key": c["key"], "title": c["title"], "status": c["status"]} for c in i.get("children") or []],
                "runs": [{"id": r["id"], "kind": r["kind"], "state": r["state"], "agent": r["agent"], "merged": bool(r["merged_at"])}
                         for r in i.get("run_list") or []],
                "comments": [{"by": e["actor"], "at": e["ts"], "text": e["body"]} for e in i.get("events") or [] if e["kind"] == "comment"][-30:]})
    return out


@tool(advisor=True, worker=True)
def hm_issue_create(project: str, title: str, description: str = "", priority: str = "none", labels: list[str] | None = None,
                    parent: str | None = None, goal: str | None = None, blocks: list[str] | None = None,
                    blocked_by: list[str] | None = None, acceptance: str | None = None, status: str | None = None,
                    delegate: str | None = None, specialist: str | None = None, estimate: float | None = None) -> dict[str, Any]:
    """File an issue. One issue is one piece of work that can be verified on its own; say what done looks like in the
    description and give an `acceptance` shell command when there is one. `parent` makes it a sub-issue; `blocks` /
    `blocked_by` are issue keys (an issue is not ready while something that blocks it is open). The lead's issues
    start in Todo; an issue filed by an agent at work is a proposal and starts in Triage, where the human (or a
    rule) accepts or declines it. priority: urgent, high, medium, low or none."""
    i = _post("/issues", {"project": project or PROJECT, "title": title, "description": description, "priority": priority, "labels": labels,
                          "parent": parent, "goal": goal, "blocks": blocks, "blocked_by": blocked_by, "acceptance": acceptance,
                          "status": status if ROLE != "worker" else None, "delegate": delegate, "specialist": specialist, "estimate": estimate,
                          "actor": ACTOR, "source": "plan" if ROLE == "lead" else "agent" if ROLE == "worker" else "chat"})
    return _issue_row(i)


@tool(advisor=True, worker=True)
def hm_issue_update(key: str, title: str | None = None, description: str | None = None, status: str | None = None,
                    priority: str | None = None, add_labels: list[str] | None = None, remove_labels: list[str] | None = None,
                    parent: str | None = None, goal: str | None = None, milestone: str | None = None, wave: str | None = None,
                    delegate: str | None = None, specialist: str | None = None, estimate: float | None = None,
                    acceptance: str | None = None) -> dict[str, Any]:
    """Change an issue; only what you pass changes. status: backlog, todo, in_progress, in_review, done, canceled
    (an issue with runs follows them by itself: a live run is in progress, a verified one in review, a merged one
    done). wave: `active`, `next`, a wave number or `none`. Use `none` to clear parent, goal, delegate or specialist."""
    ch = {k: v for k, v in {"title": title, "description": description, "status": status, "priority": priority, "add_labels": add_labels,
                            "remove_labels": remove_labels, "parent": parent, "goal": goal, "milestone": milestone, "wave": wave,
                            "delegate": delegate, "specialist": specialist, "estimate": estimate, "acceptance": acceptance}.items() if v is not None}
    if not ch:
        raise HmError("nothing to change")
    return _issue_row(_req("PATCH", f"/issues/{key}", {**ch, "actor": ACTOR}))


@tool(advisor=True, worker=True)
def hm_comment(key: str, body: str) -> dict[str, Any]:
    """Comment on an issue: what you found, what you decided and why, what the next person must know. The human sees
    agent comments in their inbox."""
    return _post(f"/issues/{key}/comment", {"body": body, "actor": ACTOR})


@tool(advisor=True, worker=True)
def hm_link(key: str, other: str, kind: str = "blocks", remove: bool = False) -> dict[str, Any]:
    """Relate two issues: `key` blocks `other`, `key` blocked_by `other`, related, or duplicate (`key` is closed as a
    duplicate of `other`)."""
    return _post(f"/issues/{key}/link", {"to": other, "kind": kind, "remove": remove, "actor": ACTOR})


@tool(advisor=True, worker=True)
def hm_ready(project: str | None = None, limit: int = 10, include_backlog: bool = False) -> list[dict[str, Any]]:
    """The issues that can be worked on now: accepted, nothing open blocks them, nobody has claimed them and no run
    is in flight; the most urgent first. This is the queue to plan from."""
    return [_issue_row(i) for i in (_get("/issues/ready", project=project or (PROJECT or None), limit=limit,
                                         include_backlog="true" if include_backlog else None) or {}).get("issues", [])]


@tool(advisor=True, worker=True)
def hm_claim(key: str) -> dict[str, Any]:
    """Take an issue for yourself. It moves to In progress and nobody else can claim it; if someone already has, you
    are told who. An agent at work that claims an issue makes its current run a run of that issue."""
    return _issue_row(_post(f"/issues/{key}/claim", {"actor": ACTOR, "task": TASK or None}))


@tool(advisor=True, worker=True)
def hm_release(key: str, note: str = "") -> dict[str, Any]:
    """Give a claimed issue back (it returns to Todo), with a note on why."""
    return _issue_row(_post(f"/issues/{key}/release", {"actor": ACTOR, "note": note}))


@tool()
def hm_delegate(key: str, agent: str | None = None, interactive: bool = False, specialist: str | None = None,
                note: str = "", budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Give an issue to an agent: starts a run whose brief is the issue (title, text, acceptance, recent comments).
    agent: an agent id or harness (the router picks when you name none). interactive=True opens it as a session in
    its own terminal. specialist: a catalog specialist to work as (hm_specialists). budget ({"turns": 30,
    "tokens": 2000000}) gives the run less than the configured budget, never more. Returns the run's id for hm_wait."""
    return _post(f"/issues/{key}/start", {"agent": agent, "interactive": interactive, "specialist": specialist, "note": note, "actor": ACTOR,
                                          "budget": budget or None})


@tool(advisor=True)
def hm_triage_list(project: str | None = None) -> list[dict[str, Any]]:
    """What waits in triage: work that agents filed or deferred and nobody has accepted yet."""
    return [{**_issue_row(i), "filed_by": i.get("created_by"), "source": i.get("source"), "text": (i.get("description") or "")[:400],
             "suggested": {k: v for k, v in (i.get("suggestion") or {}).items() if k in ("by", "action", "priority", "labels", "duplicate_of", "note", "similar") and v}}
            for i in (_get("/issues", project=project, status="triage") or {}).get("issues", [])]


@tool(advisor=True)
def hm_triage_suggest(key: str, action: str = "accept", priority: str | None = None, labels: list[str] | None = None,
                      duplicate_of: str | None = None, note: str = "") -> dict[str, Any]:
    """The first pass over an issue in triage: say what should happen to it, without doing it. action is accept
    (with a priority: urgent, high, medium, low; and labels), decline, or duplicate (duplicate_of the issue it
    repeats). note is one line of why. The human sees it beside the issue and carries it out with one key. Read the
    issue (hm_issue) and what is already open (hm_issues) first; `suggested.similar` in hm_triage_list names issues
    with close wording. If the project lets its lead decide, the result says `applied`."""
    r = _post(f"/issues/{key}/suggest", {"action": action, "priority": priority, "labels": labels, "duplicate_of": duplicate_of, "note": note,
                                         "actor": ACTOR})
    return {**_issue_row(r), "applied": bool(r.get("applied")), "suggested": {k: v for k, v in (r.get("suggestion") or {}).items() if k in ("action", "priority", "labels", "duplicate_of", "note") and v}}


@tool(advisor=True)
def hm_triage(key: str, action: str, status: str | None = None, priority: str | None = None, of: str | None = None,
              reason: str = "", hours: float | None = None) -> dict[str, Any]:
    """Decide a triage issue: accept (into `status`: backlog or todo), decline (with a reason), duplicate (`of` the
    issue it repeats) or snooze (for `hours`). Do this for the human only when they asked you to or a standing rule
    covers it; otherwise leave triage to them."""
    return _issue_row(_post(f"/issues/{key}/triage", {"action": action, "status": status, "priority": priority, "of": of, "reason": reason,
                                                      "hours": hours, "actor": ACTOR}))


@tool(advisor=True, worker=True)
def hm_goals(project: str | None = None) -> list[dict[str, Any]]:
    """The goals of a project: bodies of work with a brief, milestones and progress."""
    return [{"id": g["id"], "name": g["name"], "project": g["project"], "status": g["status"], "health": g.get("health"),
             "summary": g.get("summary"), "target_date": g.get("target_date"), "progress": g.get("progress"),
             "milestones": [{"id": m["id"], "name": m["name"], "progress": m.get("progress")} for m in g.get("milestones") or []]}
            for g in (_get("/goals", project=project or (PROJECT or None)) or {}).get("goals", [])]


@tool(advisor=True, worker=True)
def hm_goal(goal_id: str) -> dict[str, Any]:
    """One goal in full: its brief, milestones, status updates, pages and issues."""
    g = _get(f"/goals/{goal_id}")
    return {"id": g["id"], "name": g["name"], "project": g["project"], "status": g["status"], "health": g.get("health"),
            "summary": g.get("summary"), "brief": g.get("description"), "target_date": g.get("target_date"), "progress": g.get("progress"),
            "milestones": g.get("milestones"), "updates": [{"by": u["actor"], "at": u["ts"], "health": u["health"], "text": u["body"]} for u in (g.get("updates") or [])[:10]],
            "pages": g.get("pages"), "issues": [_issue_row(i) for i in g.get("issues") or []]}


@tool(advisor=True)
def hm_goal_create(project: str, name: str, summary: str = "", brief: str = "", milestones: list[str] | None = None,
                   target_date: str | None = None, status: str = "planned") -> dict[str, Any]:
    """Create a goal: a body of work larger than one issue. `brief` is its description (what and why, what is out of
    scope); `milestones` are names of the stages it goes through; target_date is YYYY-MM-DD."""
    g = _post("/goals", {"project": project, "name": name, "summary": summary, "description": brief, "milestones": milestones,
                         "target_date": target_date, "status": status, "actor": ACTOR})
    return {"id": g["id"], "name": g["name"], "milestones": g.get("milestones")}


@tool(advisor=True)
def hm_goal_update(goal_id: str, name: str | None = None, summary: str | None = None, brief: str | None = None,
                   status: str | None = None, milestones: list[str] | None = None, target_date: str | None = None) -> dict[str, Any]:
    """Change a goal. status: planned, started, paused, completed, canceled. `milestones` replaces the list (a
    milestone that keeps its name keeps its issues)."""
    ch = {k: v for k, v in {"name": name, "summary": summary, "description": brief, "status": status, "milestones": milestones,
                            "target_date": target_date}.items() if v is not None}
    g = _req("PATCH", f"/goals/{goal_id}", {**ch, "actor": ACTOR})
    return {"id": g["id"], "name": g["name"], "status": g["status"], "milestones": g.get("milestones")}


@tool(advisor=True)
def hm_goal_post(goal_id: str, text: str, health: str | None = None) -> dict[str, Any]:
    """Post a status update on a goal: a few lines on where it stands and what is next. health: on_track, at_risk or
    off_track. The human sees it in their inbox."""
    g = _post(f"/goals/{goal_id}/updates", {"body": text, "health": health, "actor": ACTOR})
    return {"ok": True, "goal": g["name"], "health": g.get("health")}


@tool(advisor=True, worker=True)
def hm_waves(project: str | None = None) -> list[dict[str, Any]]:
    """A project's waves (time boxes): which is active, what each holds. What a wave does not finish rolls into the next."""
    return [{"id": w["id"], "number": w["number"], "name": w["name"], "status": w["status"], "starts_at": w["starts_at"],
             "ends_at": w["ends_at"], "progress": w.get("progress")} for w in (_get("/waves", project=project or PROJECT) or {}).get("waves", [])]


@tool(advisor=True)
def hm_wave_create(project: str, days: float = 7, name: str | None = None) -> dict[str, Any]:
    """Start a wave of `days` days when the last one ends (now, when there is none). Put issues in it with
    hm_issue_update(wave="active" | "next" | its number)."""
    w = _post("/waves", {"project": project, "days": days, "name": name})
    return {"id": w["id"], "number": w["number"], "name": w["name"], "status": w["status"]}


@tool(advisor=True, worker=True)
def hm_pages(project: str | None = None) -> list[dict[str, Any]]:
    """The pages of a project: briefs, decisions and notes kept next to its issues."""
    return (_get("/pages", project=project or PROJECT) or {}).get("pages", [])


@tool(advisor=True, worker=True)
def hm_page(page: str, project: str | None = None) -> dict[str, Any]:
    """Read a page by id or by title."""
    p = _get(f"/pages/{page}", project=project or (PROJECT or None))
    return {"id": p["id"], "title": p["title"], "body": p["body"], "updated_by": p.get("updated_by"), "updated_at": p.get("updated_at")}


@tool(advisor=True, worker=True)
def hm_page_write(project: str, title: str, body: str, goal: str | None = None) -> dict[str, Any]:
    """Write a page (markdown): creates it, or replaces the one with this title. For decisions and context that
    outlive one issue."""
    p = _post("/pages", {"project": project or PROJECT, "title": title, "body": body, "goal": goal, "actor": ACTOR})
    return {"id": p["id"], "title": p["title"]}


@tool(advisor=True, worker=True)
def hm_mail(to: str, subject: str, body: str = "", project: str | None = None, issue: str | None = None) -> dict[str, Any]:
    """Send a message. to: `you` (the human: it shows in their inbox), `lead` (the project's lead: it reads it the
    next time it waits), `chat`, or `run:<task id>` for an agent at work. Keep it to what the reader must do or know."""
    sender = _mailbox(project) if ROLE != "lead" or (project or PROJECT) else "lead"
    return _post("/mail", {"to": to, "subject": subject, "body": body, "project": project or (PROJECT or None), "issue": issue, "sender": sender})


@tool(advisor=True, worker=True)
def hm_mail_read(project: str | None = None, unread_only: bool = True, mark_read: bool = True) -> list[dict[str, Any]]:
    """Read your mail (a lead passes its project)."""
    box = _mailbox(project)
    rows = (_get("/mail", box=box, unread="true" if unread_only else None) or {}).get("mail", [])
    if mark_read and rows:
        _post("/mail/read", {"ids": [m["id"] for m in rows if m.get("unread")]})
    return [{"id": m["id"], "from": m["sender"], "subject": m["subject"], "body": m["body"], "issue": m.get("issue"), "at": m["created_at"]} for m in rows]


@tool(advisor=True)
def hm_reviews(project: str | None = None) -> list[dict[str, Any]]:
    """Runs that passed their check and wait to be merged or sent back."""
    return [{"task": r["id"], "issue": (r.get("issue") or {}).get("key"), "title": (r.get("issue") or {}).get("title") or r["spec"][:100],
             "agent": r["agent"], "branch": r["branch"], "diff_stat": r.get("diff_stat"), "untested": r.get("untested")}
            for r in (_get("/reviews", project=project) or {}).get("reviews", [])]


@tool(advisor=True)
def hm_specialists(role: str | None = None, q: str | None = None, project: str | None = None) -> list[dict[str, Any]]:
    """The catalog's specialists: ready-made role cards with skills (a code reviewer, a test engineer, a security
    reviewer, a product manager …). Each says which pack it is in and whether it is turned on (`enabled`); only
    those can be used. role filters by kind of work (review, testing, security, planning,
    architecture, frontend, backend, docs, devops, data, product)."""
    return (_get("/catalog/specialists", role=role, q=q, project=project) or {}).get("specialists", [])


@tool()
def hm_staffing(project: str, role: str, need: str = "", request_id: str | None = None) -> dict[str, Any]:
    """Ask who should do a kind of work in this project when no agent you have is suited to it: a specialist from
    the catalog on one of the connected agents, an agent of the human's own, or nobody. If the human already chose
    for this project and role, you get that choice at once; otherwise they are asked (it shows in their inbox) and
    you get `asked` with a request_id: carry on with other work, and call again with request_id (the answer also
    arrives as a brief in hm_wait). role is the kind of work: review, testing, security, planning, docs …"""
    if request_id:
        return _get(f"/staffing/{request_id}")
    return _post("/staffing", {"project": project, "role": role, "need": need, "asked_by": ACTOR})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
