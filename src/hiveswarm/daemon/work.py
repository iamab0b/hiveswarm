"""The tracker's routes: issues, triage, goals, waves, pages, mail, the inbox, saved views and reviews.

Every write takes an `actor`: `you` when it comes from the app (the default), `lead` or `chat` from those agents, and
`run:<task id>` from an agent at work, which is shown as the agent's own name."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import db, tracker
from ..config import load, load_current

router = APIRouter()


def _who(actor: str | None) -> str:
    actor = (actor or "").strip() or tracker.YOU
    if actor.startswith("run:"):
        t = db.task_get(actor[4:]) or db.one("SELECT * FROM tasks WHERE id LIKE ? LIMIT 1", actor[4:] + "%")
        if t is not None:
            s = tracker._j(t["session"], {}) if t["kind"] == "session" else {}
            last = db.one("SELECT agent FROM attempts WHERE task_id = ? ORDER BY started_at DESC LIMIT 1", t["id"])
            return str(t["claimed_by"] or s.get("agent") or (last["agent"] if last else None) or actor)
    return actor


def _guard(fn: Any, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except tracker.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except tracker.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except (tracker.TrackerError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ── the whole picture ────────────────────────────────────────────────────

@router.get("/work/counts")
def work_counts(project: str | None = None) -> dict[str, Any]:
    return tracker.counts(project)


@router.get("/work/search")
def work_search(q: str = "", limit: int = 20) -> dict[str, Any]:
    return tracker.search(q, limit)


@router.get("/work/meta")
def work_meta() -> dict[str, Any]:
    cfg = load_current()
    projects = sorted((cfg.raw.get("projects") or {}).keys())
    return {"statuses": [{"id": s, "name": tracker.STATUS_LABEL[s], "category": tracker.CATEGORY[s]} for s in tracker.STATUSES],
            "priorities": [{"id": k, "name": v} for k, v in tracker.PRIORITIES.items()],
            "relations": list(tracker.RELATIONS), "health": list(tracker.HEALTH), "goal_statuses": list(tracker.GOAL_STATUSES),
            "projects": [{"name": p, "prefix": tracker.prefix_for(p)} for p in projects]}


# ── issues ───────────────────────────────────────────────────────────────

class IssueIn(BaseModel):
    project: str
    title: str
    description: str = ""
    status: str | None = None
    priority: Any = 0
    labels: list[str] | None = None
    estimate: float | None = None
    parent: str | None = None
    goal: str | None = None
    milestone: str | None = None
    wave: str | None = None
    owner: str | None = None
    delegate: str | None = None
    specialist: str | None = None
    acceptance: str | None = None
    source: str | None = None
    blocks: list[str] | None = None
    blocked_by: list[str] | None = None
    actor: str | None = None


@router.get("/issues")
def issues_list(request: Request, limit: int = 500) -> dict[str, Any]:
    f = {k: v for k, v in request.query_params.items() if k != "limit"}
    return {"issues": _guard(tracker.listing, f, max(1, min(limit, 2000)))}


@router.get("/issues/ready")
def issues_ready(project: str | None = None, limit: int = 20, include_backlog: bool = False, delegate: str | None = None) -> dict[str, Any]:
    return {"issues": tracker.ready(project, max(1, min(limit, 200)), include_backlog, delegate)}


@router.get("/issues/focus")
def issues_focus(project: str | None = None) -> dict[str, Any]:
    return {"issues": tracker.focus(project), "groups": list(tracker.FOCUS)}


@router.get("/issues/activity")
def issues_activity(project: str | None = None, mine: bool = False, limit: int = 100) -> dict[str, Any]:
    return {"events": tracker.activity(project, mine, max(1, min(limit, 500)))}


@router.get("/issues/labels")
def issues_labels(project: str | None = None) -> dict[str, Any]:
    return {"labels": tracker.labels(project)}


@router.post("/issues")
def issue_create(b: IssueIn) -> dict[str, Any]:
    actor = _who(b.actor)
    made = _guard(tracker.create, b.project, b.title, b.description, b.status, b.priority, b.labels, b.estimate, b.parent, b.goal,
                  b.milestone, b.wave, b.owner, b.delegate, b.specialist, b.acceptance, b.source, actor)
    for other in b.blocks or []:
        _guard(tracker.link, made["id"], other, "blocks", actor)
    for other in b.blocked_by or []:
        _guard(tracker.link, made["id"], other, "blocked_by", actor)
    return tracker.get(made["id"]) if (b.blocks or b.blocked_by) else made


@router.get("/issues/{ref}")
def issue_get(ref: str) -> dict[str, Any]:
    return _guard(tracker.get, ref)


@router.patch("/issues/{ref}")
async def issue_update(ref: str, request: Request) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="expected an object")
    actor = _who(body.pop("actor", None))
    return _guard(tracker.update, ref, actor, **body)


@router.delete("/issues/{ref}")
def issue_delete(ref: str) -> dict[str, Any]:
    row = _guard(tracker.resolve, ref)
    db.run("UPDATE tasks SET issue_id = NULL WHERE issue_id = ?", row["id"])
    db.run("UPDATE issues SET parent_id = NULL WHERE parent_id = ?", row["id"])
    db.run("DELETE FROM issue_relations WHERE a = ? OR b = ?", row["id"], row["id"])
    db.run("DELETE FROM issue_events WHERE issue_id = ?", row["id"])
    db.run("DELETE FROM notifications WHERE issue_id = ?", row["id"])
    db.run("DELETE FROM issues WHERE id = ?", row["id"])
    return {"ok": True, "key": row["key"]}


class CommentIn(BaseModel):
    body: str
    actor: str | None = None


@router.post("/issues/{ref}/comment")
def issue_comment(ref: str, b: CommentIn) -> dict[str, Any]:
    return _guard(tracker.comment, ref, _who(b.actor), b.body)


class LinkIn(BaseModel):
    to: str
    kind: str = "related"
    remove: bool = False
    actor: str | None = None


@router.post("/issues/{ref}/link")
def issue_link(ref: str, b: LinkIn) -> dict[str, Any]:
    return _guard(tracker.link, ref, b.to, b.kind, _who(b.actor), b.remove)


class ClaimIn(BaseModel):
    actor: str | None = None
    task: str | None = None
    note: str = ""


@router.post("/issues/{ref}/claim")
def issue_claim(ref: str, b: ClaimIn) -> dict[str, Any]:
    task = b.task or ((b.actor or "")[4:] if (b.actor or "").startswith("run:") else None)
    return _guard(tracker.claim, ref, _who(b.actor), task)


@router.post("/issues/{ref}/release")
def issue_release(ref: str, b: ClaimIn) -> dict[str, Any]:
    return _guard(tracker.release, ref, _who(b.actor), b.note)


class TriageIn(BaseModel):
    action: str
    status: str | None = None
    priority: Any = None
    labels: list[str] | None = None
    goal: str | None = None
    wave: str | None = None
    delegate: str | None = None
    of: str | None = None
    reason: str = ""
    hours: float | None = None
    actor: str | None = None


@router.post("/issues/{ref}/triage")
def issue_triage(ref: str, b: TriageIn) -> dict[str, Any]:
    return _guard(tracker.triage, ref, b.action, _who(b.actor), b.status, b.priority, b.labels, b.goal, b.wave, b.delegate, b.of, b.reason, b.hours)


class SuggestIn(BaseModel):
    action: str = "accept"
    priority: Any = None
    labels: list[str] | None = None
    duplicate_of: str | None = None
    note: str = ""
    actor: str | None = None


@router.post("/issues/{ref}/suggest")
def issue_suggest(ref: str, b: SuggestIn) -> dict[str, Any]:
    """What should happen to an issue in triage, said without doing it (the lead's first pass)."""
    return _guard(tracker.suggest, ref, _who(b.actor), b.action, b.priority, b.labels, b.duplicate_of, b.note)


class ApplyIn(BaseModel):
    actor: str | None = None


@router.post("/issues/{ref}/suggestion/apply")
def issue_suggestion_apply(ref: str, b: ApplyIn | None = None) -> dict[str, Any]:
    return _guard(tracker.apply_suggestion, ref, _who(b.actor if b else None))


class FirstPassIn(BaseModel):
    mode: str


@router.get("/projects/{name}/triage_pass")
def triage_pass_get(name: str) -> dict[str, Any]:
    return {"project": name, "mode": tracker.first_pass(name), "modes": list(tracker.FIRST_PASS)}


@router.post("/projects/{name}/triage_pass")
def triage_pass_set(name: str, b: FirstPassIn) -> dict[str, Any]:
    return {"project": name, "mode": _guard(tracker.first_pass_set, name, b.mode)}


class SubscribeIn(BaseModel):
    on: bool = True


@router.post("/issues/{ref}/subscribe")
def issue_subscribe(ref: str, b: SubscribeIn) -> dict[str, Any]:
    return {"subscribers": _guard(tracker.subscribe, ref, b.on)}


class StartIn(BaseModel):
    agent: str | None = None          # the agent (or harness) to give it to; the router picks when none is named
    interactive: bool = False         # a session in its own terminal instead of a headless task
    specialist: str | None = None     # a specialist from the catalog to work as
    note: str = ""
    permission_mode: str = "auto"
    actor: str | None = None
    budget: dict[str, Any] | None = None  # {turns, tokens} for this run


@router.post("/issues/{ref}/start")
def issue_start(ref: str, b: StartIn) -> dict[str, Any]:
    """Give an issue to an agent: a new run (a task, or a session in its own terminal) whose brief is the issue."""
    from . import app as app_mod
    issue = _guard(tracker.get, ref)
    actor = _who(b.actor)
    if issue["status"] in tracker.CLOSED:
        raise HTTPException(status_code=409, detail=f"{issue['key']} is {tracker.STATUS_LABEL[issue['status']].lower()}; reopen it first")
    if issue["status"] == "triage":
        raise HTTPException(status_code=409, detail=f"{issue['key']} is in triage; accept it first")
    if issue["runs"]["live"]:
        raise HTTPException(status_code=409, detail=f"{issue['key']} already has a run in flight")
    if issue["blocked"]:
        raise HTTPException(status_code=409, detail=f"{issue['key']} is blocked by " + ", ".join(x["key"] for x in issue["blocked_by"]))
    spec = tracker.run_spec(issue, b.note)
    agent = b.agent or issue.get("delegate")
    specialist = b.specialist if b.specialist is not None else issue.get("specialist")
    scoped = False
    if specialist and specialist != "none":
        from .. import catalog
        try:
            found = catalog.usable(specialist, issue["project"])
        except catalog.CatalogError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        specialist, scoped = found["id"], bool(found["scoped"])
    if scoped and actor != tracker.YOU:
        # An agent may propose a security-testing run; only you start one. The proposal waits on the issue.
        targets = ", ".join(catalog.scope(None, issue["project"]))
        tracker._event(issue["id"], actor, "approval", f"{actor} asks to run {specialist} against {targets}." + (f" {b.note.strip()}" if b.note.strip() else ""),
                       {"specialist": specialist, "agent": agent, "note": b.note, "targets": targets})
        tracker.notify("approval", f"{actor} asks to run {specialist} on {issue['key']}", f"Targets: {targets}. Open the issue to approve or decline.",
                       project=issue["project"], issue_id=issue["id"], actor=actor, ref=f"approval:{issue['id']}")
        return {"ok": False, "needs_approval": True, "issue": issue["key"],
                "note": "the human was asked to approve this run (it is in their inbox and on the issue); nothing has started"}
    if scoped:
        tracker.resolve_notifications(f"approval:{issue['id']}")
        r = app_mod.session_add(app_mod.SessionAdd(project=issue["project"], spec=spec, acceptance=issue.get("acceptance"),
                                                   agent=agent or "claude_code", permission_mode="ask", origin=actor,
                                                   issue=issue["key"], specialist=specialist, approved=True, budget=b.budget))
        return {"ok": True, "issue": issue["key"], "run": r["id"], "kind": "session", "scoped": True}
    if b.interactive:
        r = app_mod.session_add(app_mod.SessionAdd(project=issue["project"], spec=spec, acceptance=issue.get("acceptance"),
                                                   agent=agent or "claude_code", permission_mode=b.permission_mode, origin=actor,
                                                   issue=issue["key"], specialist=specialist or None, budget=b.budget))
    else:
        r = app_mod.task_add(app_mod.TaskAdd(project=issue["project"], spec=spec, acceptance=issue.get("acceptance"), agent=agent or None,
                                             origin=actor, issue=issue["key"], specialist=specialist or None, budget=b.budget))
    if b.agent and b.agent != issue.get("delegate"):
        tracker.update(issue["id"], actor, delegate=b.agent)
    return {"ok": True, "issue": issue["key"], "run": r["id"], "kind": "session" if b.interactive else "task"}


# ── goals ────────────────────────────────────────────────────────────────

class GoalIn(BaseModel):
    project: str
    name: str
    summary: str = ""
    description: str = ""
    status: str = "planned"
    lead: str | None = None
    target_date: str | None = None
    milestones: list[Any] | None = None
    actor: str | None = None


@router.get("/goals")
def goals_list(project: str | None = None, include_closed: bool = True) -> dict[str, Any]:
    return {"goals": tracker.goals(project, include_closed)}


@router.post("/goals")
def goal_create(b: GoalIn) -> dict[str, Any]:
    return _guard(tracker.goal_create, b.project, b.name, b.summary, b.description, b.status, b.lead, b.target_date, b.milestones, _who(b.actor))


@router.get("/goals/{gid}")
def goal_get(gid: str, project: str | None = None) -> dict[str, Any]:
    return _guard(tracker.goal_get, gid, project)


@router.get("/goals/{gid}/progress")
def goal_progress(gid: str, project: str | None = None) -> dict[str, Any]:
    return _guard(tracker.goal_progress, gid, project)


@router.patch("/goals/{gid}")
async def goal_update(gid: str, request: Request) -> dict[str, Any]:
    body = await request.json()
    actor = _who(body.pop("actor", None)) if isinstance(body, dict) else tracker.YOU
    return _guard(tracker.goal_update, gid, actor, **(body if isinstance(body, dict) else {}))


class GoalUpdateIn(BaseModel):
    body: str
    health: str | None = None
    actor: str | None = None


@router.post("/goals/{gid}/updates")
def goal_post_update(gid: str, b: GoalUpdateIn) -> dict[str, Any]:
    return _guard(tracker.goal_post_update, gid, b.body, b.health, _who(b.actor))


@router.delete("/goals/{gid}")
def goal_delete(gid: str) -> dict[str, Any]:
    tracker.goal_delete(gid)
    return {"ok": True}


# ── waves ────────────────────────────────────────────────────────────────

class WaveIn(BaseModel):
    project: str
    name: str | None = None
    starts_at: int | None = None
    ends_at: int | None = None
    days: float = 7


@router.get("/waves")
def waves_list(project: str) -> dict[str, Any]:
    tracker.roll_waves()
    return {"waves": tracker.waves(project)}


@router.post("/waves")
def wave_create(b: WaveIn) -> dict[str, Any]:
    return _guard(tracker.wave_create, b.project, b.starts_at, b.days, b.name, b.ends_at)


@router.get("/waves/{wid}")
def wave_get(wid: str) -> dict[str, Any]:
    return _guard(tracker.wave_get, wid)


@router.patch("/waves/{wid}")
async def wave_update(wid: str, request: Request) -> dict[str, Any]:
    body = await request.json()
    return _guard(tracker.wave_update, wid, body.get("name"), body.get("starts_at"), body.get("ends_at"))


@router.post("/waves/{wid}/close")
def wave_close(wid: str) -> dict[str, Any]:
    return _guard(tracker.wave_close, wid, tracker.YOU)


@router.delete("/waves/{wid}")
def wave_delete(wid: str) -> dict[str, Any]:
    tracker.wave_delete(wid)
    return {"ok": True}


# ── pages ────────────────────────────────────────────────────────────────

class PageIn(BaseModel):
    project: str
    title: str
    body: str = ""
    id: str | None = None
    goal: str | None = None
    actor: str | None = None


@router.get("/pages")
def pages_list(project: str, goal: str | None = None) -> dict[str, Any]:
    return {"pages": tracker.pages(project, goal)}


@router.post("/pages")
def page_save(b: PageIn) -> dict[str, Any]:
    return _guard(tracker.page_save, b.project, b.title, b.body, _who(b.actor), b.id, b.goal)


@router.get("/pages/{pid}")
def page_get(pid: str, project: str | None = None) -> dict[str, Any]:
    return _guard(tracker.page_get, pid, project)


@router.delete("/pages/{pid}")
def page_delete(pid: str) -> dict[str, Any]:
    tracker.page_delete(pid)
    return {"ok": True}


# ── mail and the inbox ───────────────────────────────────────────────────

class MailIn(BaseModel):
    to: str
    subject: str = ""
    body: str = ""
    sender: str | None = None
    project: str | None = None
    issue: str | None = None
    reply_to: str | None = None


@router.get("/mail")
def mail_list(box: str = tracker.YOU, unread: bool = False, sent: bool = False, limit: int = 100) -> dict[str, Any]:
    return {"box": box, "mail": tracker.mail_list(box, unread, sent, max(1, min(limit, 500)))}


@router.post("/mail")
def mail_send(b: MailIn) -> dict[str, Any]:
    return _guard(tracker.mail_send, (b.sender or tracker.YOU).strip(), b.to, b.subject, b.body, b.project, b.issue, b.reply_to)


class MailRead(BaseModel):
    ids: list[str] | None = None
    box: str | None = None


@router.post("/mail/read")
def mail_read(b: MailRead) -> dict[str, Any]:
    return {"read": tracker.mail_read(b.ids, b.box)}


class MarkIn(BaseModel):
    ids: list[str] | None = None
    action: str = "read"
    hours: float | None = None


@router.get("/notifications")
def notifications_list(tab: str = "all", project: str | None = None, limit: int = 200) -> dict[str, Any]:
    return tracker.notifications(tab, project, max(1, min(limit, 1000)))


@router.post("/notifications/mark")
def notifications_mark(b: MarkIn) -> dict[str, Any]:
    return {"changed": _guard(tracker.notifications_mark, b.ids, b.action, b.hours)}


# ── saved views and triage rules ─────────────────────────────────────────

class ViewIn(BaseModel):
    name: str
    filters: dict[str, Any] = {}
    display: dict[str, Any] = {}
    project: str | None = None
    starred: bool = False
    subscribed: bool = False
    id: str | None = None


@router.get("/views")
def views_list(project: str | None = None) -> dict[str, Any]:
    return {"views": tracker.views(project)}


@router.post("/views")
def view_save(b: ViewIn) -> dict[str, Any]:
    return _guard(tracker.view_save, b.name, b.filters, b.display, b.project, b.starred, b.subscribed, b.id)


@router.delete("/views/{vid}")
def view_delete(vid: str) -> dict[str, Any]:
    tracker.view_delete(vid)
    return {"ok": True}


class RuleIn(BaseModel):
    name: str
    match: dict[str, Any] = {}
    action: dict[str, Any] = {}
    enabled: bool = True
    id: str | None = None


@router.get("/projects/{name}/triage_rules")
def rules_list(name: str) -> dict[str, Any]:
    return {"rules": tracker.rules(name)}


@router.post("/projects/{name}/triage_rules")
def rule_save(name: str, b: RuleIn) -> dict[str, Any]:
    if name not in (load_current().raw.get("projects") or {}):
        raise HTTPException(status_code=404, detail="no such project")
    return _guard(tracker.rule_set, name, b.name, b.match, b.action, b.enabled, b.id)


@router.delete("/triage_rules/{rid}")
def rule_delete(rid: str) -> dict[str, Any]:
    tracker.rule_delete(rid)
    return {"ok": True}


# ── reviews ──────────────────────────────────────────────────────────────

class SendBack(BaseModel):
    note: str = ""
    actor: str | None = None


@router.get("/reviews")
def reviews_list(project: str | None = None) -> dict[str, Any]:
    return {"reviews": tracker.reviews(project)}


@router.post("/reviews/{tid}/send_back")
def review_send_back(tid: str, b: SendBack) -> dict[str, Any]:
    """Not good enough yet: the same run starts again with your note added to what it was asked to do."""
    from . import app as app_mod
    t = db.task_get(tid)
    if not t:
        raise HTTPException(status_code=404, detail="no such task")
    if t["state"] != "done":
        raise HTTPException(status_code=409, detail="only a finished run can be sent back")
    note = b.note.strip()
    spec = t["spec"] + (f"\n\nReview feedback on your last attempt ({_who(b.actor)}):\n{note}" if note else "")
    if t["issue_id"] and note:
        tracker.comment(t["issue_id"], _who(b.actor), "Sent back: " + note)
    if t["kind"] == "session":
        return app_mod.retry(tid, app_mod.Retry(spec=note or "The reviewer sent this back; look at it again."))
    return app_mod.retry(tid, app_mod.Retry(spec=spec))


def install() -> None:
    tracker.install()
    _ = load  # the hub's config is read lazily by the routes above
