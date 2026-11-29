"""The tracker: issues, goals, waves, pages, mail and the inbox, kept in the hub's database.

It is built for agents first. A lead plans as issues, an agent picks the next one that is ready (`ready`, `claim`),
leaves what it learned as comments, and files follow-up work instead of doing it unasked; that follow-up lands in
Triage, where you (or a rule) accept, decline or merge it. You see the same things in the app's Work tab.

How it lines up with the rest of Hiveswarm:

- A project has an issue prefix (`ORB`), so its issues are `ORB-1`, `ORB-2` …
- A task or a session is a *run* of an issue (`tasks.issue_id`). A task that is enqueued without one gets its own
  issue, so everything the swarm does shows up here. The issue follows its runs: a live run makes it In progress, a
  verified run that is not merged yet In review, a merged one Done, and a run that failed puts it back in Todo.
- A goal is a body of work with a brief, milestones and health updates (what Linear calls a project); a wave is a
  time box (a cycle), and what is not finished when it closes rolls into the next.

Who did something is a short string: `you`, `lead`, `chat`, an agent id, or `hiveswarm` for what the hub did itself.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import logging
import re
import time
from typing import Any

from . import db
from .config import load_current

log = logging.getLogger("hiveswarm.tracker")

YOU = "you"
HUB = "hiveswarm"
STATUSES = ("triage", "backlog", "todo", "in_progress", "in_review", "done", "canceled", "duplicate")
CATEGORY = {"triage": "triage", "backlog": "backlog", "todo": "unstarted", "in_progress": "started", "in_review": "started",
            "done": "completed", "canceled": "canceled", "duplicate": "canceled"}
STATUS_LABEL = {"triage": "Triage", "backlog": "Backlog", "todo": "Todo", "in_progress": "In progress", "in_review": "In review",
                "done": "Done", "canceled": "Canceled", "duplicate": "Duplicate"}
OPEN = ("triage", "backlog", "todo", "in_progress", "in_review")
CLOSED = ("done", "canceled", "duplicate")
PRIORITIES = {0: "No priority", 1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}
RELATIONS = ("blocks", "blocked_by", "related", "duplicate")
GOAL_STATUSES = ("planned", "started", "paused", "completed", "canceled")
HEALTH = ("on_track", "at_risk", "off_track")
LIVE = ("pending", "classifying", "classified", "assigned", "claimed", "running", "verifying")
KEY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]{0,7})-(\d+)$")


class TrackerError(ValueError):
    """Something the caller got wrong; the message is meant to be read by a person or a model."""


class Conflict(TrackerError):
    pass


class NotFound(TrackerError):
    pass


def _j(v: Any, default: Any) -> Any:
    try:
        out = json.loads(v) if isinstance(v, str) else v
        return default if out is None else out
    except Exception:
        return default


# ── keys ─────────────────────────────────────────────────────────────────

def _derive_prefix(project: str, taken: set[str]) -> str:
    letters = re.sub(r"[^A-Za-z0-9]", "", project).upper() or "HS"
    if letters[0].isdigit():
        letters = "P" + letters
    for n in (3, 4, 5, 6):
        cand = letters[:n]
        if cand not in taken:
            return cand
    i = 2
    while f"{letters[:3]}{i}" in taken:
        i += 1
    return f"{letters[:3]}{i}"


def prefix_for(project: str) -> str:
    """The project's issue prefix; chosen the first time it is needed (`projects.<name>.prefix`, else from the name)."""
    row = db.one("SELECT prefix FROM project_counters WHERE project = ?", project)
    if row:
        return str(row["prefix"])
    taken = {r["prefix"] for r in db.all_("SELECT prefix FROM project_counters")}
    want = ""
    try:
        want = re.sub(r"[^A-Za-z0-9]", "", str(load_current().project(project).get("prefix") or "")).upper()[:8]
    except Exception:
        want = ""
    prefix = want if want and want[0].isalpha() and want not in taken else _derive_prefix(project, taken)
    db.run("INSERT OR IGNORE INTO project_counters (project, prefix) VALUES (?, ?)", project, prefix)
    return str(db.one("SELECT prefix FROM project_counters WHERE project = ?", project)["prefix"])


def resolve(ref: str) -> Any:
    """An issue row from its key (`ORB-12`, any case) or its id."""
    ref = (ref or "").strip()
    m = KEY_RE.match(ref)
    row = db.one("SELECT * FROM issues WHERE key = ?", f"{m.group(1).upper()}-{m.group(2)}") if m else None
    row = row or db.one("SELECT * FROM issues WHERE id = ?", ref)
    if row is None:
        raise NotFound(f"no issue {ref}")
    return row


def _maybe(ref: str | None) -> Any:
    return resolve(ref) if ref else None


# ── events and notifications ─────────────────────────────────────────────

def _event(issue_id: str, actor: str | None, kind: str, body: str | None = None, data: dict[str, Any] | None = None, c: Any = None) -> str:
    eid = db.new_id()
    args = (eid, issue_id, db.now(), actor, kind, body, json.dumps(data) if data else None)
    sql = "INSERT INTO issue_events (id, issue_id, ts, actor, kind, body, data) VALUES (?, ?, ?, ?, ?, ?, ?)"
    (c.execute(sql, args) if c is not None else db.run(sql, *args))
    return eid


def notify(kind: str, title: str, body: str = "", project: str | None = None, issue_id: str | None = None,
           task_id: str | None = None, actor: str | None = None, ref: str | None = None) -> str | None:
    """Put something in your inbox. `ref` makes it one item: a second one with the same ref that you have not dealt
    with yet replaces the first instead of piling up."""
    if actor == YOU:
        return None
    if ref:
        old = db.one("SELECT id FROM notifications WHERE ref = ? AND archived_at IS NULL AND resolved_at IS NULL", ref)
        if old:
            db.run("UPDATE notifications SET ts = ?, title = ?, body = ?, actor = ?, read_at = NULL WHERE id = ?",
                   db.now(), title[:300], (body or "")[:2000], actor, old["id"])
            return str(old["id"])
    nid = db.new_id()
    db.run("INSERT INTO notifications (id, ts, project, kind, title, body, issue_id, task_id, ref, actor) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
           nid, db.now(), project, kind, title[:300], (body or "")[:2000], issue_id, task_id, ref, actor)
    return nid


def resolve_notifications(ref: str) -> None:
    """What a notification was about is over (the agent was answered, the review was merged)."""
    db.run("UPDATE notifications SET resolved_at = ?, read_at = COALESCE(read_at, ?) WHERE ref = ? AND resolved_at IS NULL", db.now(), db.now(), ref)


def notifications(tab: str = "all", project: str | None = None, limit: int = 200) -> dict[str, Any]:
    """Your inbox. `priority` is what needs you now (an agent is waiting, a run is ready for review, something
    failed, something is in triage); `all` is everything not archived; `archived` the rest."""
    t = db.now()
    where = ["1=1"]
    params: list[Any] = []
    if project:
        where.append("project = ?")
        params.append(project)
    if tab == "archived":
        where.append("archived_at IS NOT NULL")
    else:
        where.append("archived_at IS NULL AND (snoozed_until IS NULL OR snoozed_until <= ?)")
        params.append(t)
        if tab == "priority":
            where.append("resolved_at IS NULL AND kind IN ('attention', 'review', 'failed', 'triage')")
    rows = db.all_(f"SELECT * FROM notifications WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT ?", *params, limit)
    keys = _keys([r["issue_id"] for r in rows if r["issue_id"]])
    items = [{**dict(r), "issue": keys.get(r["issue_id"]), "unread": r["read_at"] is None} for r in rows]
    unread = db.one("SELECT COUNT(*) AS n FROM notifications WHERE archived_at IS NULL AND read_at IS NULL "
                    "AND (snoozed_until IS NULL OR snoozed_until <= ?)", t)["n"]
    urgent = db.one("SELECT COUNT(*) AS n FROM notifications WHERE archived_at IS NULL AND resolved_at IS NULL "
                    "AND kind IN ('attention', 'review', 'failed', 'triage') AND (snoozed_until IS NULL OR snoozed_until <= ?)", t)["n"]
    return {"items": items, "unread": unread, "priority": urgent}


def notifications_mark(ids: list[str] | None, action: str, hours: float | None = None) -> int:
    """`read`, `unread`, `archive`, `unarchive` or `snooze` the given notifications (all open ones when ids is None)."""
    t = db.now()
    sets = {"read": ("read_at = ?", [t]), "unread": ("read_at = NULL", []), "archive": ("archived_at = ?, read_at = COALESCE(read_at, ?)", [t, t]),
            "unarchive": ("archived_at = NULL", []), "snooze": ("snoozed_until = ?", [t + int((hours or 4) * 3600)])}.get(action)
    if sets is None:
        raise TrackerError("action is one of read, unread, archive, unarchive, snooze")
    if ids is None:
        cur = db.conn().execute(f"UPDATE notifications SET {sets[0]} WHERE archived_at IS NULL", sets[1])
        return int(cur.rowcount)
    n = 0
    for nid in ids:
        n += int(db.conn().execute(f"UPDATE notifications SET {sets[0]} WHERE id = ?", [*sets[1], nid]).rowcount)
    return n


def attention(tid: str, project: str, att: dict[str, Any] | None, agent: str | None = None) -> None:
    """A session started or stopped needing you; the inbox follows."""
    ref = f"attention:{tid}"
    if not att:
        resolve_notifications(ref)
        return
    kind = str(att.get("kind") or "input")
    title = {"permission": "asks for approval", "question": "asks a question", "input": "finished its turn and waits for you",
             "usage_limit": "hit a usage limit", "budget": "reached its budget", "failed": "stopped with an error",
             "handoff": "was handed off"}.get(kind, "needs you")
    issue = db.one("SELECT issue_id FROM tasks WHERE id = ?", tid)
    notify("attention", f"{agent or 'An agent'} {title}", str(att.get("summary") or ""), project=project,
           issue_id=issue["issue_id"] if issue else None, task_id=tid, actor=agent or "agent", ref=ref)


# ── reading issues ───────────────────────────────────────────────────────

def _keys(ids: list[str]) -> dict[str, dict[str, Any]]:
    ids = [i for i in dict.fromkeys(ids) if i]
    if not ids:
        return {}
    rows = db.all_(f"SELECT id, key, title, status, project FROM issues WHERE id IN ({','.join('?' * len(ids))})", *ids)
    return {r["id"]: {"id": r["id"], "key": r["key"], "title": r["title"], "status": r["status"], "project": r["project"]} for r in rows}


def _plain(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["labels"] = _j(d.get("labels"), [])
    d["subscribers"] = _j(d.get("subscribers"), [])
    d["suggestion"] = _j(d.get("suggestion"), None)
    d["category"] = CATEGORY.get(d["status"], "backlog")
    d.pop("run_sig", None)
    return d


def _decorate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add what a list needs without a query per row: who blocks an issue, its sub-issue progress, its runs."""
    if not items:
        return items
    ids = [i["id"] for i in items]
    marks = ",".join("?" * len(ids))
    blocked: dict[str, list[dict[str, Any]]] = {}
    for r in db.all_(f"""SELECT r.b AS target, i.key, i.title, i.status FROM issue_relations r JOIN issues i ON i.id = r.a
                         WHERE r.kind = 'blocks' AND r.b IN ({marks})""", *ids):
        if r["status"] in OPEN:
            blocked.setdefault(r["target"], []).append({"key": r["key"], "title": r["title"], "status": r["status"]})
    blocks: dict[str, int] = {r["a"]: r["n"] for r in db.all_(
        f"SELECT a, COUNT(*) AS n FROM issue_relations WHERE kind = 'blocks' AND a IN ({marks}) GROUP BY a", *ids)}
    subs: dict[str, dict[str, int]] = {}
    for r in db.all_(f"SELECT parent_id, status, COUNT(*) AS n FROM issues WHERE parent_id IN ({marks}) GROUP BY parent_id, status", *ids):
        s = subs.setdefault(r["parent_id"], {"total": 0, "done": 0})
        if r["status"] not in ("canceled", "duplicate"):
            s["total"] += r["n"]
        if r["status"] == "done":
            s["done"] += r["n"]
    runs: dict[str, dict[str, Any]] = {}
    for r in db.all_(f"SELECT id, issue_id, state, kind, claimed_by, merged_at, updated_at FROM tasks WHERE issue_id IN ({marks}) ORDER BY created_at", *ids):
        s = runs.setdefault(r["issue_id"], {"total": 0, "live": 0, "last": None})
        s["total"] += 1
        s["live"] += 1 if r["state"] in LIVE else 0
        s["last"] = {"id": r["id"], "state": r["state"], "kind": r["kind"], "agent": r["claimed_by"], "merged": bool(r["merged_at"])}
    parents = _keys([i["parent_id"] for i in items if i.get("parent_id")])
    for i in items:
        i["blocked_by"] = blocked.get(i["id"], [])
        i["blocked"] = bool(i["blocked_by"])
        i["blocks"] = blocks.get(i["id"], 0)
        i["sub"] = subs.get(i["id"])
        i["runs"] = runs.get(i["id"], {"total": 0, "live": 0, "last": None})
        i["parent"] = parents.get(i["parent_id"]) if i.get("parent_id") else None
    return items


def listing(f: dict[str, Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
    """Issues that match a filter. Keys (all optional): project, status (a name or a list), open, category, priority,
    label, owner, delegate, goal, wave (`active`, `none` or an id), parent (`none` or a key), q, created_by, subscribed,
    source, ids, include_snoozed, sort (`priority`, `updated`, `created`, `manual`)."""
    f = {k: v for k, v in (f or {}).items() if v not in (None, "", [])}
    where: list[str] = []
    params: list[Any] = []

    def many(col: str, v: Any, conv: Any = str) -> None:
        vals = [conv(x) for x in (v if isinstance(v, (list, tuple)) else str(v).split(",")) if str(x) != ""]
        if vals:
            where.append(f"{col} IN ({','.join('?' * len(vals))})")
            params.extend(vals)

    if f.get("project"):
        many("project", f["project"])
    if f.get("status"):
        many("status", f["status"])
    if f.get("category"):
        cats = f["category"] if isinstance(f["category"], (list, tuple)) else str(f["category"]).split(",")
        many("status", [s for s, c in CATEGORY.items() if c in cats])
    if str(f.get("open", "")).lower() in ("1", "true", "yes"):
        many("status", [s for s in OPEN if s != "triage"])
    if f.get("priority") not in (None, ""):
        many("priority", f["priority"], int)
    for col in ("owner", "delegate", "created_by", "source", "specialist"):
        if f.get(col):
            if f[col] == "none":
                where.append(f"{col} IS NULL")
            else:
                many(col, f[col])
    if f.get("goal"):
        if f["goal"] == "none":
            where.append("goal_id IS NULL")
        else:
            many("goal_id", f["goal"])
    if f.get("milestone"):
        many("milestone", f["milestone"])
    if f.get("wave"):
        if f["wave"] == "none":
            where.append("wave_id IS NULL")
        elif f["wave"] == "active":
            t = db.now()
            where.append("wave_id IN (SELECT id FROM waves WHERE starts_at <= ? AND ends_at > ? AND closed_at IS NULL)")
            params += [t, t]
        else:
            many("wave_id", f["wave"])
    if f.get("parent"):
        if f["parent"] == "none":
            where.append("parent_id IS NULL")
        else:
            where.append("parent_id = ?")
            params.append(resolve(str(f["parent"]))["id"])
    for lab in (f["label"] if isinstance(f.get("label"), (list, tuple)) else str(f.get("label") or "").split(",")):
        if lab:
            where.append("labels LIKE ?")
            params.append(f'%{json.dumps(str(lab))}%')
    if f.get("q"):
        q = f"%{str(f['q']).strip()}%"
        where.append("(title LIKE ? OR description LIKE ? OR key LIKE ?)")
        params += [q, q, q]
    if str(f.get("subscribed", "")).lower() in ("1", "true", "yes"):
        where.append("subscribers LIKE ?")
        params.append(f'%"{YOU}"%')
    if f.get("ids"):
        many("id", f["ids"])
    if str(f.get("include_snoozed", "")).lower() not in ("1", "true", "yes"):
        where.append("(snoozed_until IS NULL OR snoozed_until <= ?)")
        params.append(db.now())
    order = {"updated": "updated_at DESC", "created": "created_at DESC", "manual": "sort ASC, created_at ASC",
             "priority": "CASE priority WHEN 0 THEN 5 ELSE priority END ASC, updated_at DESC"}.get(str(f.get("sort") or "priority"),
                                                                                              "updated_at DESC")
    rows = db.all_(f"SELECT * FROM issues {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY {order} LIMIT ?", *params, int(limit))
    return _decorate([_plain(r) for r in rows])


FOCUS = ("review", "progress", "next", "blocked", "backlog")


def focus(project: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
    """Your issues in the order to look at them: what waits for your review, what is being worked on, what is next
    (the active wave first, then by priority), what is blocked, then the backlog. Each item says which group it is in."""
    items = listing({"owner": YOU, "project": project, "status": ["backlog", "todo", "in_progress", "in_review"]}, limit=1000)
    t = db.now()
    active = {r["id"] for r in db.all_("SELECT id FROM waves WHERE starts_at <= ? AND ends_at > ? AND closed_at IS NULL", t, t)}

    def group(i: dict[str, Any]) -> str:
        if i["status"] == "in_review":
            return "review"
        if i["status"] == "in_progress":
            return "progress"
        if i["blocked"]:
            return "blocked"
        return "next" if i["status"] == "todo" else "backlog"

    def rank(i: dict[str, Any]) -> tuple[Any, ...]:
        return (FOCUS.index(i["focus"]), 0 if i.get("wave_id") in active else 1, i["priority"] or 5, -i["updated_at"])
    for i in items:
        i["focus"] = group(i)
    return sorted(items, key=rank)[:limit]


def ready(project: str | None = None, limit: int = 20, include_backlog: bool = False, delegate: str | None = None) -> list[dict[str, Any]]:
    """Issues an agent can pick up now: accepted, not blocked by anything open, not claimed, no run in flight; the
    most urgent first. `delegate` narrows to the ones handed to that agent (and the ones handed to nobody)."""
    statuses = ["todo", "backlog"] if include_backlog else ["todo"]
    out = []
    for i in listing({"project": project, "status": statuses}, limit=1000):
        if i["blocked"] or i.get("claimed_by") or i["runs"]["live"]:
            continue
        if delegate and i.get("delegate") not in (None, "", delegate):
            continue
        out.append(i)
    out.sort(key=lambda i: (0 if i["status"] == "todo" else 1, i["priority"] or 5, i["sort"], i["created_at"]))
    return out[:limit]


def relations(issue_id: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {"blocks": [], "blocked_by": [], "related": [], "duplicates": [], "duplicate_of": []}
    rows = db.all_("SELECT * FROM issue_relations WHERE a = ? OR b = ?", issue_id, issue_id)
    keys = _keys([r["a"] for r in rows] + [r["b"] for r in rows])
    for r in rows:
        other = keys.get(r["b"] if r["a"] == issue_id else r["a"])
        if not other:
            continue
        if r["kind"] == "blocks":
            out["blocks" if r["a"] == issue_id else "blocked_by"].append(other)
        elif r["kind"] == "related":
            out["related"].append(other)
        elif r["kind"] == "duplicate":
            out["duplicate_of" if r["a"] == issue_id else "duplicates"].append(other)
    return out


def runs(issue_id: str) -> list[dict[str, Any]]:
    """The tasks and sessions that worked on an issue, oldest first."""
    out = []
    for t in db.all_("SELECT * FROM tasks WHERE issue_id = ? ORDER BY created_at", issue_id):
        s = _j(t["session"], {}) if t["kind"] == "session" else {}
        att = db.one("SELECT agent, outcome, branch, diff_stat, ended_at FROM attempts WHERE task_id = ? ORDER BY started_at DESC LIMIT 1", t["id"])
        n = db.one("SELECT COUNT(*) AS n FROM attempts WHERE task_id = ?", t["id"])["n"]
        out.append({"id": t["id"], "kind": t["kind"], "state": t["state"], "agent": t["claimed_by"] or s.get("agent") or (att["agent"] if att else None),
                    "specialist": t["specialist"], "created_at": t["created_at"], "updated_at": t["updated_at"], "merged_at": t["merged_at"],
                    "attempts": n, "outcome": att["outcome"] if att else None, "branch": att["branch"] if att else None,
                    "diff_stat": att["diff_stat"] if att else None, "name": s.get("name"), "turn": s.get("turn"),
                    "attention": (s.get("attention") or {}).get("kind"), "spec": (t["spec"] or "")[:300]})
    return out


def events(issue_id: str, limit: int = 300) -> list[dict[str, Any]]:
    return [{**dict(r), "data": _j(r["data"], None)} for r in
            db.all_("SELECT * FROM issue_events WHERE issue_id = ? ORDER BY ts ASC, rowid ASC LIMIT ?", issue_id, limit)]


def get(ref: str) -> dict[str, Any]:
    """One issue with everything its page shows."""
    row = resolve(ref)
    i = _decorate([_plain(row)])[0]
    i["relations"] = relations(row["id"])
    i["children"] = _decorate([_plain(r) for r in db.all_("SELECT * FROM issues WHERE parent_id = ? ORDER BY sort, created_at", row["id"])])
    i["run_list"] = runs(row["id"])
    i["events"] = events(row["id"])
    g = db.one("SELECT id, name, milestones FROM goals WHERE id = ?", row["goal_id"]) if row["goal_id"] else None
    i["goal"] = {"id": g["id"], "name": g["name"]} if g else None
    if g and row["milestone"]:
        i["milestone_name"] = next((m.get("name") for m in _j(g["milestones"], []) if m.get("id") == row["milestone"]), None)
    w = db.one("SELECT id, number, name FROM waves WHERE id = ?", row["wave_id"]) if row["wave_id"] else None
    i["wave"] = {"id": w["id"], "name": w["name"] or f"Wave {w['number']}"} if w else None
    return i


def activity(project: str | None = None, mine: bool = False, limit: int = 100) -> list[dict[str, Any]]:
    """What happened lately across issues, newest first."""
    where, params = ["1=1"], []
    if project:
        where.append("i.project = ?")
        params.append(project)
    if mine:
        where.append("(i.owner = ? OR i.created_by = ? OR i.subscribers LIKE ?)")
        params += [YOU, YOU, f'%"{YOU}"%']
    rows = db.all_(f"""SELECT e.*, i.key, i.title, i.project FROM issue_events e JOIN issues i ON i.id = e.issue_id
                       WHERE {' AND '.join(where)} ORDER BY e.ts DESC, e.rowid DESC LIMIT ?""", *params, limit)
    return [{**dict(r), "data": _j(r["data"], None)} for r in rows]


# ── writing issues ───────────────────────────────────────────────────────

def _labels(v: Any) -> list[str]:
    if v is None:
        return []
    items = v if isinstance(v, (list, tuple)) else str(v).split(",")
    out = []
    for x in items:
        x = re.sub(r"\s+", " ", str(x)).strip()[:40]
        if x and x not in out:
            out.append(x)
    return out[:20]


def _priority(v: Any) -> int:
    if isinstance(v, str) and not v.strip().lstrip("-").isdigit():
        names = {n.split()[0].lower(): k for k, n in PRIORITIES.items()}
        names["none"] = 0
        if v.strip().lower() not in names:
            raise TrackerError("priority is urgent, high, medium, low or none (or 0 to 4)")
        return names[v.strip().lower()]
    n = int(v or 0)
    if n not in PRIORITIES:
        raise TrackerError("priority is 0 (none), 1 (urgent), 2 (high), 3 (medium) or 4 (low)")
    return n


def _goal_id(project: str, ref: Any) -> str | None:
    if ref in (None, "", "none"):
        return None
    g = db.one("SELECT id FROM goals WHERE (id = ? OR name = ?) AND project = ?", str(ref), str(ref), project)
    if not g:
        raise NotFound(f"no goal {ref} in {project}")
    return str(g["id"])


def _wave_id(project: str, ref: Any) -> str | None:
    if ref in (None, "", "none"):
        return None
    if ref == "active":
        w = wave_current(project)
        if not w:
            raise NotFound(f"{project} has no active wave")
        return str(w["id"])
    if ref == "next":
        w = db.one("SELECT id FROM waves WHERE project = ? AND starts_at > ? AND closed_at IS NULL ORDER BY starts_at LIMIT 1", project, db.now())
        if not w:
            raise NotFound(f"{project} has no upcoming wave")
        return str(w["id"])
    w = db.one("SELECT id FROM waves WHERE project = ? AND (id = ? OR CAST(number AS TEXT) = ?)", project, str(ref), str(ref))
    if not w:
        raise NotFound(f"no wave {ref} in {project}")
    return str(w["id"])


def default_status(actor: str | None, source: str | None) -> str:
    """Where a new issue starts when nobody says. Yours, and the ones the chat agent files for you, go to the backlog;
    the lead's plan goes to Todo; work that anyone else files (an agent's follow-up, something a run deferred) waits
    in Triage for a yes."""
    if actor == YOU or (actor or "").startswith("chat"):
        return "backlog"
    if (actor or "").startswith("lead") and source in (None, "", "plan", "lead"):
        return "todo"
    if source == "task":
        return "todo"
    return "triage"


def create(project: str, title: str, description: str = "", status: str | None = None, priority: Any = 0,
           labels: Any = None, estimate: float | None = None, parent: str | None = None, goal: Any = None,
           milestone: str | None = None, wave: Any = None, owner: str | None = None, delegate: str | None = None,
           specialist: str | None = None, acceptance: str | None = None, source: str | None = None,
           actor: str | None = YOU, quiet: bool = False) -> dict[str, Any]:
    title = re.sub(r"\s+", " ", (title or "")).strip()[:300]
    if not title:
        raise TrackerError("an issue needs a title")
    if project not in (load_current().raw.get("projects") or {}):
        raise NotFound(f"no project {project}")
    status = status or default_status(actor, source)
    if status not in STATUSES:
        raise TrackerError("status is one of " + ", ".join(STATUSES))
    prio = _priority(priority)
    par = _maybe(parent)
    if par is not None and par["project"] != project:
        raise TrackerError("a sub-issue lives in its parent's project")
    gid = _goal_id(project, goal) if goal else (par["goal_id"] if par is not None else None)
    wid = _wave_id(project, wave) if wave else None
    prefix = prefix_for(project)
    iid = db.new_id()
    t = db.now()
    if owner is None and status != "triage":
        owner = YOU
    with db.tx() as c:
        n = c.execute("SELECT next_number FROM project_counters WHERE project = ?", (project,)).fetchone()["next_number"]
        c.execute("UPDATE project_counters SET next_number = ? WHERE project = ?", (n + 1, project))
        key = f"{prefix}-{n}"
        c.execute("""INSERT INTO issues (id, project, number, key, title, description, status, priority, labels, estimate, parent_id, goal_id,
                                         milestone, wave_id, owner, delegate, specialist, acceptance, source, created_by, sort, subscribers,
                                         created_at, updated_at, started_at, completed_at)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (iid, project, n, key, title, (description or "").strip(), status, prio, json.dumps(_labels(labels)), estimate,
                   par["id"] if par is not None else None, gid, milestone or None, wid, owner, delegate or None, specialist or None,
                   (acceptance or "").strip() or None, source, actor, float(n), json.dumps([YOU] if actor == YOU else []),
                   t, t, t if status in ("in_progress", "in_review") else None, t if status == "done" else None))
        _event(iid, actor, "created", None, {"status": status}, c=c)
    if status == "triage":
        applied = apply_rules(iid)
        if not applied:
            try:
                first_look(iid)
            except Exception as e:  # a suggestion is a convenience; filing an issue never fails over it
                log.warning("no first look at %s: %s", key, e)
        if not applied and not quiet:
            notify("triage", f"{key} is in triage: {title}", (description or "")[:400], project=project, issue_id=iid, actor=actor, ref=f"triage:{iid}")
    _views_notify(iid)
    return get(iid)


FIELDS = ("title", "description", "status", "priority", "labels", "estimate", "parent", "goal", "milestone", "wave", "owner",
          "delegate", "specialist", "acceptance", "sort", "snoozed_until")


def update(ref: str, actor: str | None = YOU, **changes: Any) -> dict[str, Any]:
    """Change an issue. Only the keys given change; `add_labels` / `remove_labels` edit the label list in place."""
    row = resolve(ref)
    project = row["project"]
    sets: dict[str, Any] = {}
    evs: list[tuple[str, dict[str, Any]]] = []
    cur_labels = _j(row["labels"], [])
    if "add_labels" in changes or "remove_labels" in changes:
        new = [x for x in cur_labels if x not in _labels(changes.get("remove_labels"))]
        new += [x for x in _labels(changes.get("add_labels")) if x not in new]
        changes = {**changes, "labels": new}
    for k, v in changes.items():
        if k in ("add_labels", "remove_labels") or k not in FIELDS:
            continue
        if k == "title":
            v = re.sub(r"\s+", " ", str(v or "")).strip()[:300]
            if not v:
                raise TrackerError("an issue needs a title")
            col = "title"
        elif k == "status":
            if v not in STATUSES:
                raise TrackerError("status is one of " + ", ".join(STATUSES))
            col = "status"
        elif k == "priority":
            v, col = _priority(v), "priority"
        elif k == "labels":
            v, col = json.dumps(_labels(v)), "labels"
        elif k == "parent":
            p = _maybe(v) if v not in (None, "", "none") else None
            if p is not None and (p["id"] == row["id"] or p["project"] != project):
                raise TrackerError("a parent is another issue in the same project")
            hop = p
            for _ in range(20):  # no cycles
                if hop is None or not hop["parent_id"]:
                    break
                if hop["parent_id"] == row["id"]:
                    raise TrackerError(f"{p['key']} is already below {row['key']}")
                hop = db.one("SELECT * FROM issues WHERE id = ?", hop["parent_id"])
            v, col = (p["id"] if p is not None else None), "parent_id"
        elif k == "goal":
            v, col = _goal_id(project, v), "goal_id"
        elif k == "wave":
            v, col = _wave_id(project, v), "wave_id"
        elif k in ("owner", "delegate", "specialist", "milestone", "acceptance"):
            v, col = (str(v).strip() or None) if v not in (None, "none") else None, k
        elif k == "estimate":
            v, col = (float(v) if v not in (None, "") else None), "estimate"
        elif k == "sort":
            v, col = float(v), "sort"
        elif k == "snoozed_until":
            v, col = (int(v) if v else None), "snoozed_until"
        else:
            v, col = str(v or ""), k
        old = row[col]
        if old == v:
            continue
        sets[col] = v
        if col not in ("sort", "description"):
            evs.append((k, {"from": _j(old, old) if col == "labels" else old, "to": _j(v, v) if col == "labels" else v}))
        elif col == "description":
            evs.append(("description", {}))
    if not sets:
        return get(row["id"])
    t = db.now()
    if "status" in sets:
        new = sets["status"]
        if new in ("in_progress", "in_review") and not row["started_at"]:
            sets["started_at"] = t
        sets["completed_at"] = t if new == "done" else None
        sets["canceled_at"] = t if new in ("canceled", "duplicate") else None
        if new in CLOSED or new in ("backlog", "todo"):
            sets["claimed_by"], sets["claimed_at"] = None, None
        if new != "triage" and row["status"] == "triage":
            if not row["owner"] and "owner" not in sets:
                sets["owner"] = YOU
            resolve_notifications(f"triage:{row['id']}")
        if new != "in_review":
            resolve_notifications(f"review:{row['id']}")
    sets["updated_at"] = t
    with db.tx() as c:
        c.execute(f"UPDATE issues SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), row["id"]))
        for kind, data in evs:
            _event(row["id"], actor, kind, None, data, c=c)
    if "status" in sets and actor not in (YOU, None, HUB):
        new = sets["status"]
        if new == "in_review":
            notify("review", f"{row['key']} is ready for review: {row['title']}", "", project=project, issue_id=row["id"], actor=actor,
                   ref=f"review:{row['id']}")
        elif new in ("done", "canceled"):
            notify("status", f"{row['key']} was {'completed' if new == 'done' else 'canceled'} by {actor}: {row['title']}", "", project=project,
                   issue_id=row["id"], actor=actor)
    if sets.get("owner") == YOU and actor not in (YOU, None, HUB) and row["status"] != "triage":
        notify("assigned", f"{row['key']} was assigned to you by {actor}: {row['title']}", "", project=project, issue_id=row["id"], actor=actor)
    if sets.get("status") == "done":
        try:
            close_out(row["id"])
        except Exception as e:  # the recap is a convenience; closing an issue never fails over it
            log.warning("could not write the recap of %s: %s", row["key"], e)
    return get(row["id"])


def comment(ref: str, actor: str | None, body: str) -> dict[str, Any]:
    row = resolve(ref)
    body = (body or "").strip()
    if not body:
        raise TrackerError("an empty comment says nothing")
    eid = _event(row["id"], actor, "comment", body[:20000])
    db.run("UPDATE issues SET updated_at = ? WHERE id = ?", db.now(), row["id"])
    if actor == YOU:
        subscribe(row["id"], True)
    else:
        notify("comment", f"{actor or 'An agent'} commented on {row['key']}: {row['title']}", body[:600], project=row["project"],
               issue_id=row["id"], actor=actor)
    return {"id": eid, "issue": row["key"]}


def subscribe(ref: str, on: bool = True, who: str = YOU) -> list[str]:
    row = resolve(ref)
    subs = [s for s in _j(row["subscribers"], []) if s != who] + ([who] if on else [])
    db.run("UPDATE issues SET subscribers = ? WHERE id = ?", json.dumps(subs), row["id"])
    return subs


def link(a_ref: str, b_ref: str, kind: str, actor: str | None = YOU, remove: bool = False) -> dict[str, Any]:
    """Relate two issues: `a blocks b`, `a blocked_by b`, `a related b`, or `a duplicate b` (a is closed as a
    duplicate of b). `remove` takes the relation away again."""
    if kind not in RELATIONS:
        raise TrackerError("kind is one of " + ", ".join(RELATIONS))
    a, b = resolve(a_ref), resolve(b_ref)
    if a["id"] == b["id"]:
        raise TrackerError("an issue cannot be related to itself")
    if kind == "blocked_by":
        a, b, kind = b, a, "blocks"
    if kind == "related" and a["id"] > b["id"]:
        a, b = b, a
    if remove:
        db.run("DELETE FROM issue_relations WHERE a = ? AND b = ? AND kind = ?", a["id"], b["id"], kind)
        _event(a["id"], actor, "relation", None, {"kind": kind, "other": b["key"], "removed": True})
        return {"ok": True, "removed": True}
    if kind == "blocks":
        seen, todo = set(), [a["id"]]
        while todo:  # b must not already (transitively) block a
            x = todo.pop()
            for r in db.all_("SELECT a FROM issue_relations WHERE b = ? AND kind = 'blocks'", x):
                if r["a"] == b["id"]:
                    raise TrackerError(f"{b['key']} already blocks {a['key']}; that would be a cycle")
                if r["a"] not in seen:
                    seen.add(r["a"])
                    todo.append(r["a"])
    db.run("INSERT OR IGNORE INTO issue_relations (a, b, kind, created_at) VALUES (?, ?, ?, ?)", a["id"], b["id"], kind, db.now())
    _event(a["id"], actor, "relation", None, {"kind": kind, "other": b["key"]})
    _event(b["id"], actor, "relation", None, {"kind": {"blocks": "blocked_by", "duplicate": "duplicated_by"}.get(kind, kind), "other": a["key"]})
    if kind == "duplicate":
        update(a["id"], actor, status="duplicate")
        db.run("UPDATE issues SET duplicate_of = ? WHERE id = ?", b["id"], a["id"])
    return {"ok": True, "a": a["key"], "b": b["key"], "kind": kind}


def claim(ref: str, actor: str, task_id: str | None = None) -> dict[str, Any]:
    """Take an issue: nobody else can claim it until it is released or closed. Atomic, so two agents that ask at the
    same moment do not both get it."""
    row = resolve(ref)
    if not actor:
        raise TrackerError("who is claiming?")
    t = db.now()
    with db.tx() as c:
        cur = c.execute("""UPDATE issues SET claimed_by = ?, claimed_at = ?, status = 'in_progress', started_at = COALESCE(started_at, ?),
                           owner = COALESCE(owner, ?), updated_at = ?
                           WHERE id = ? AND (claimed_by IS NULL OR claimed_by = ?) AND status IN ('backlog', 'todo', 'in_progress')""",
                        (actor, t, t, YOU, t, row["id"], actor))
        if cur.rowcount == 0:
            now_ = c.execute("SELECT claimed_by, status FROM issues WHERE id = ?", (row["id"],)).fetchone()
            if now_["claimed_by"] and now_["claimed_by"] != actor:
                raise Conflict(f"{row['key']} is already claimed by {now_['claimed_by']}")
            raise Conflict(f"{row['key']} is {STATUS_LABEL.get(now_['status'], now_['status']).lower()}; only accepted, open issues can be claimed")
        if row["claimed_by"] != actor:
            _event(row["id"], actor, "claimed", None, {"from": row["status"]}, c=c)
        if task_id:
            c.execute("UPDATE tasks SET issue_id = ? WHERE id = ? AND (issue_id IS NULL OR issue_id = ?)", (row["id"], task_id, row["id"]))
    return get(row["id"])


def release(ref: str, actor: str | None, note: str = "") -> dict[str, Any]:
    row = resolve(ref)
    if row["claimed_by"] and actor not in (row["claimed_by"], YOU) and not (actor or "").startswith("lead"):
        raise Conflict(f"{row['key']} is claimed by {row['claimed_by']}")
    db.run("UPDATE issues SET claimed_by = NULL, claimed_at = NULL, status = CASE WHEN status = 'in_progress' THEN 'todo' ELSE status END, "
           "updated_at = ? WHERE id = ?", db.now(), row["id"])
    _event(row["id"], actor, "released", note.strip() or None)
    return get(row["id"])


def triage(ref: str, action: str, actor: str | None = YOU, status: str | None = None, priority: Any = None, labels: Any = None,
           goal: Any = None, wave: Any = None, delegate: str | None = None, of: str | None = None, reason: str = "",
           hours: float | None = None) -> dict[str, Any]:
    """Deal with an issue in triage: `accept` it (into the backlog, or `status`), `decline` it (canceled, with a
    reason), mark it a `duplicate` of another, or `snooze` it for some hours."""
    row = resolve(ref)
    if action == "snooze":
        until = db.now() + int((hours or 24) * 3600)
        db.run("UPDATE issues SET snoozed_until = ? WHERE id = ?", until, row["id"])
        _event(row["id"], actor, "snoozed", None, {"until": until})
        resolve_notifications(f"triage:{row['id']}")
        return get(row["id"])
    if row["status"] != "triage":
        raise Conflict(f"{row['key']} is not in triage (it is {STATUS_LABEL[row['status']].lower()})")
    if action == "accept":
        ch: dict[str, Any] = {"status": status or "backlog", "owner": YOU}
        if ch["status"] not in ("backlog", "todo", "in_progress"):
            raise TrackerError("an accepted issue goes to backlog, todo or in_progress")
        for k, v in (("priority", priority), ("goal", goal), ("wave", wave), ("delegate", delegate)):
            if v not in (None, ""):
                ch[k] = v
        if labels:
            ch["add_labels"] = labels
        db.run("UPDATE issues SET snoozed_until = NULL WHERE id = ?", row["id"])
        return update(row["id"], actor, **ch)
    if action == "decline":
        if reason.strip():
            _event(row["id"], actor, "comment", "Declined: " + reason.strip())
        return update(row["id"], actor, status="canceled")
    if action == "duplicate":
        if not of:
            raise TrackerError("duplicate of which issue?")
        link(row["id"], of, "duplicate", actor)
        return get(row["id"])
    raise TrackerError("action is accept, decline, duplicate or snooze")


# ── the first pass over triage ───────────────────────────────────────────
#
# Everything that lands in triage gets a first look before you do: the hub's own (likely duplicates by wording, a
# label and a priority from what the text says), and then the project's lead when one is running, which reads the
# issue and replaces the hub's guess with its own. Both only suggest. You decide, with one key; a project can
# instead let its lead decide, or switch the pass off.

FIRST_PASS = ("suggest", "decide", "off")
_STOP = set("the a an and or of to in on for with by from at is are was were be been it its this that these those as into not no do does "
            "did has have had can could should would will when while if then than so we you they them our your their add adds added "
            "make makes use uses using new fix fixes fixed file files code issue".split())
_LABEL_WORDS = {"bug": ("bug", "crash", "crashes", "error", "errors", "exception", "traceback", "broken", "fails", "failure", "wrong",
                        "regression", "swallows", "silently"),
                "tests": ("test", "tests", "testing", "coverage", "untested", "flaky"),
                "docs": ("docs", "doc", "readme", "documentation", "docstring", "changelog", "comment"),
                "security": ("security", "vulnerability", "vulnerable", "injection", "secret", "secrets", "token", "password", "xss", "csrf",
                             "leak", "leaks", "unsafe"),
                "performance": ("slow", "performance", "latency", "memory", "timeout", "bottleneck"),
                "chore": ("rename", "cleanup", "refactor", "tidy", "lint", "typo", "dead", "unused", "deprecated")}
_URGENT = ("crash", "crashes", "data loss", "corrupt", "security", "vulnerab", "secret", "leak", "injection", "outage", "production")
_MINOR = ("typo", "rename", "cleanup", "tidy", "nit", "wording", "cosmetic", "comment")


def first_pass(project: str, cfg: Any = None) -> str:
    """How a project's triage gets its first pass: `suggest` (the default), `decide` (the lead's suggestion is
    carried out at once) or `off`."""
    cfg = cfg or load_current()
    mode = str(((cfg.project(project) or {}).get("triage") or {}).get("first_pass") or "suggest")
    return mode if mode in FIRST_PASS else "suggest"


def first_pass_set(project: str, mode: str) -> str:
    if mode not in FIRST_PASS:
        raise TrackerError("the first pass is one of " + ", ".join(FIRST_PASS))
    from . import tomledit
    from .config import config_path, load
    if not load_current().project(project):
        raise NotFound(f"no project {project}")
    tomledit.update_section(config_path(), f"projects.{project}.triage", {"first_pass": mode})
    load.cache_clear()
    return mode


def _words(text: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]{3,}", (text or "").lower()) if w not in _STOP}


def similar(issue_id: str, limit: int = 3) -> list[dict[str, Any]]:
    """Open issues of the same project whose wording is close to this one's, closest first: `score` is 0 to 1."""
    row = db.one("SELECT * FROM issues WHERE id = ?", issue_id)
    if row is None:
        return []
    mine_t, mine_all = _words(row["title"]), _words(f"{row['title']} {row['description']}")
    if not mine_t:
        return []
    out = []
    for o in db.all_("SELECT id, key, title, description, status FROM issues WHERE project = ? AND id != ? AND status NOT IN ('canceled', 'duplicate') "
                     "ORDER BY created_at DESC LIMIT 400", row["project"], issue_id):
        t, a = _words(o["title"]), _words(f"{o['title']} {o['description']}")
        if not t:
            continue
        title = len(mine_t & t) / len(mine_t | t)
        body = len(mine_all & a) / len(mine_all | a) if mine_all and a else 0.0
        score = round(max(title, 0.6 * title + 0.4 * body), 2)
        if score >= 0.34:
            out.append({"key": o["key"], "title": o["title"], "status": o["status"], "score": score})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def first_look(issue_id: str) -> dict[str, Any] | None:
    """The hub's own suggestion for an issue in triage, from its wording alone. Kept on the issue until the lead or
    you say something better."""
    row = db.one("SELECT * FROM issues WHERE id = ?", issue_id)
    if row is None or row["status"] != "triage" or first_pass(row["project"]) == "off":
        return None
    text = f"{row['title']} {row['description']}".lower()
    words = _words(text)
    close = similar(issue_id)
    dup = close[0] if close and close[0]["score"] >= 0.72 else None
    have = set(_j(row["labels"], []))
    labels = [name for name, ws in _LABEL_WORDS.items() if name not in have and words & set(ws)][:2]
    prio = 2 if any(w in text for w in _URGENT) else 4 if any(w in words for w in _MINOR) else 3
    note = (f"Reads like {dup['key']} ({dup['title']})." if dup else
            f"Close to {', '.join(c['key'] for c in close)}; not the same." if close else "")
    sug = {"by": HUB, "action": "duplicate" if dup else "accept", "priority": None if dup else prio, "labels": [] if dup else labels,
           "duplicate_of": dup["key"] if dup else None, "similar": [{"key": c["key"], "title": c["title"], "score": c["score"]} for c in close],
           "note": note, "ts": db.now()}
    db.run("UPDATE issues SET suggestion = ? WHERE id = ?", json.dumps(sug), issue_id)
    return sug


def suggest(ref: str, actor: str | None, action: str = "accept", priority: Any = None, labels: Any = None, duplicate_of: str | None = None,
            note: str = "") -> dict[str, Any]:
    """Say what should happen to an issue in triage without doing it: accept (with a priority and labels), decline,
    or duplicate of another. It shows beside the issue and you carry it out with one key. In a project whose first
    pass is set to `decide`, a suggestion from an agent is carried out at once."""
    row = resolve(ref)
    if row["status"] != "triage":
        raise Conflict(f"{row['key']} is not in triage (it is {STATUS_LABEL[row['status']].lower()})")
    if action not in ("accept", "decline", "duplicate"):
        raise TrackerError("a suggestion is accept, decline or duplicate")
    dup = None
    if action == "duplicate":
        if not duplicate_of:
            raise TrackerError("duplicate of which issue?")
        dup = resolve(duplicate_of)
        if dup["id"] == row["id"] or dup["project"] != row["project"]:
            raise TrackerError("a duplicate is of another issue in the same project")
    old = _j(row["suggestion"], {}) or {}
    sug = {"by": actor or YOU, "action": action, "priority": _priority(priority) if priority not in (None, "") and action == "accept" else None,
           "labels": _labels(labels) if action == "accept" else [], "duplicate_of": dup["key"] if dup is not None else None,
           "similar": old.get("similar") or [], "note": _one_line(note, 400), "ts": db.now(), "asked": old.get("asked")}
    db.run("UPDATE issues SET suggestion = ?, updated_at = ? WHERE id = ?", json.dumps(sug), db.now(), row["id"])
    _event(row["id"], actor, "suggested", sug["note"] or None, {k: sug[k] for k in ("action", "priority", "labels", "duplicate_of")})
    if actor not in (YOU, HUB, None) and first_pass(row["project"]) == "decide":
        out = apply_suggestion(row["id"], actor)
        out["applied"] = True
        return out
    return get(row["id"])


def apply_suggestion(ref: str, actor: str | None = YOU) -> dict[str, Any]:
    """Carry out what was suggested for an issue in triage."""
    row = resolve(ref)
    sug = _j(row["suggestion"], None)
    if not sug:
        raise TrackerError(f"nothing was suggested for {row['key']}")
    if sug["action"] == "duplicate":
        return triage(row["id"], "duplicate", actor, of=sug.get("duplicate_of"))
    if sug["action"] == "decline":
        return triage(row["id"], "decline", actor, reason=sug.get("note") or "")
    return triage(row["id"], "accept", actor, priority=sug.get("priority"), labels=sug.get("labels") or None)


def triage_waiting(min_age: int = 6) -> dict[str, list[dict[str, Any]]]:
    """Per project, the issues in triage that the lead has not been asked to look at yet. A few seconds old at
    least, so a burst of filings is one request."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in db.all_("SELECT id, key, title, project, created_by, suggestion FROM issues WHERE status = 'triage' AND created_at <= ? "
                     "AND (snoozed_until IS NULL OR snoozed_until <= ?) ORDER BY created_at LIMIT 200", db.now() - min_age, db.now()):
        sug = _j(r["suggestion"], {}) or {}
        if sug.get("asked") or sug.get("by") not in (None, HUB):
            continue
        out.setdefault(r["project"], []).append(dict(r))
    return {p: rows for p, rows in out.items() if first_pass(p) != "off"}


def triage_asked(ids: list[str]) -> None:
    for iid in ids:
        row = db.one("SELECT suggestion FROM issues WHERE id = ?", iid)
        if row is not None:
            sug = _j(row["suggestion"], {}) or {}
            sug["asked"] = db.now()
            db.run("UPDATE issues SET suggestion = ? WHERE id = ?", json.dumps(sug), iid)


def triage_brief(project: str, rows: list[dict[str, Any]]) -> str:
    """What the lead is told when new work waits in triage."""
    mode = first_pass(project)
    listed = "\n".join(f"- {r['key']}: {r['title']} (filed by {r['created_by'] or 'someone'})" for r in rows[:12])
    more = f"\n- and {len(rows) - 12} more (hm_triage_list)" if len(rows) > 12 else ""
    tail = ("This project lets you decide: what you suggest is carried out at once." if mode == "decide" else
            "Suggest only: the human decides, and sees your suggestion beside each issue.")
    return (f"{len(rows)} new item{'s' if len(rows) != 1 else ''} in {project}'s triage:\n{listed}{more}\n\n"
            "Make the first pass now, before going back to what you were doing: read each one (hm_issue), check it against what is already "
            "open (hm_issues), then hm_triage_suggest(key, action, priority, labels, duplicate_of, note) with accept, decline or duplicate "
            f"and one line of why. {tail}")


# ── triage rules ─────────────────────────────────────────────────────────

def rules(project: str) -> list[dict[str, Any]]:
    return [{**dict(r), "match": _j(r["match"], {}), "action": _j(r["action"], {}), "enabled": bool(r["enabled"])}
            for r in db.all_("SELECT * FROM triage_rules WHERE project = ? ORDER BY sort, created_at", project)]


def rule_set(project: str, name: str, match: dict[str, Any], action: dict[str, Any], enabled: bool = True, rid: str | None = None) -> dict[str, Any]:
    """A rule that deals with new triage issues by itself. `match` may have `text` (a word or phrase in the title or
    description), `label`, `source` and `created_by`; all that are given must hold. `action` is `{"do": "accept",
    "status", "priority", "labels", "goal", "delegate"}` or `{"do": "decline", "reason"}`."""
    name = (name or "").strip()[:80]
    if not name:
        raise TrackerError("a rule needs a name")
    match = {k: str(v).strip() for k, v in (match or {}).items() if k in ("text", "label", "source", "created_by") and str(v).strip()}
    if not match:
        raise TrackerError("a rule matches on text, label, source or created_by")
    do = (action or {}).get("do")
    if do not in ("accept", "decline"):
        raise TrackerError('a rule\'s action is {"do": "accept", …} or {"do": "decline", …}')
    action = {k: v for k, v in action.items() if k in ("do", "status", "priority", "labels", "goal", "delegate", "reason") and v not in (None, "", [])}
    if rid:
        db.run("UPDATE triage_rules SET name = ?, match = ?, action = ?, enabled = ? WHERE id = ? AND project = ?",
               name, json.dumps(match), json.dumps(action), 1 if enabled else 0, rid, project)
    else:
        rid = db.new_id()
        db.run("INSERT INTO triage_rules (id, project, name, match, action, enabled, sort, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
               rid, project, name, json.dumps(match), json.dumps(action), 1 if enabled else 0, float(db.now()), db.now())
    return next(r for r in rules(project) if r["id"] == rid)


def rule_delete(rid: str) -> None:
    db.run("DELETE FROM triage_rules WHERE id = ?", rid)


def apply_rules(issue_id: str) -> str | None:
    """Run a new triage issue through its project's rules; the first that matches decides. Returns its name."""
    row = db.one("SELECT * FROM issues WHERE id = ?", issue_id)
    if row is None or row["status"] != "triage":
        return None
    text = f"{row['title']}\n{row['description']}".lower()
    labels = [x.lower() for x in _j(row["labels"], [])]
    for r in rules(row["project"]):
        m = r["match"]
        if not r["enabled"]:
            continue
        if m.get("text") and m["text"].lower() not in text:
            continue
        if m.get("label") and m["label"].lower() not in labels:
            continue
        if m.get("source") and m["source"] != (row["source"] or ""):
            continue
        if m.get("created_by") and not (row["created_by"] or "").startswith(m["created_by"]):
            continue
        a = r["action"]
        try:
            if a.get("do") == "decline":
                triage(issue_id, "decline", HUB, reason=a.get("reason") or f"rule: {r['name']}")
            else:
                triage(issue_id, "accept", HUB, status=a.get("status"), priority=a.get("priority"), labels=a.get("labels"),
                       goal=a.get("goal"), delegate=a.get("delegate"))
            _event(issue_id, HUB, "rule", None, {"rule": r["name"], "do": a.get("do")})
            return str(r["name"])
        except TrackerError:
            continue
    return None


# ── runs ─────────────────────────────────────────────────────────────────

def _one_line(text: str | None, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def recap(issue_id: str) -> str:
    """What a finished issue came to, in a few lines: who did it, what changed, how it was checked, and what the
    agent and the people around it said. Written from what the hub already holds; no model is asked."""
    row = db.one("SELECT * FROM issues WHERE id = ?", issue_id)
    if row is None:
        return ""
    rs = runs(issue_id)
    good = [r for r in rs if r["state"] == "done"] or rs
    agents = list(dict.fromkeys(r["agent"] for r in good if r["agent"]))
    how = "done" + (f" by {', '.join(agents)}" if agents else " by hand")
    facts = []
    if rs:
        facts.append(f"{len(rs)} run{'s' if len(rs) != 1 else ''}")
    if any(r["merged_at"] for r in rs):
        facts.append("merged")
    lines = [f"{row['key']} {row['title']}: {how}" + (f" ({', '.join(facts)})" if facts else "") + "."]
    last = good[-1] if good else None
    handoff: dict[str, Any] = {}
    if last:
        att = db.one("SELECT diff_stat, handoff FROM attempts WHERE task_id = ? ORDER BY started_at DESC LIMIT 1", last["id"])
        stat = (att["diff_stat"] if att else None) or ""
        files = [ln.split("|")[0].strip() for ln in stat.splitlines() if "|" in ln]
        total = next((ln.strip() for ln in reversed(stat.splitlines()) if "changed" in ln), "")
        if files:
            lines.append("Changed: " + ", ".join(files[:8]) + (f" and {len(files) - 8} more" if len(files) > 8 else "") + (f" ({total})" if total else ""))
        handoff = _j(att["handoff"] if att else None, {}) or {}
    for label, k in (("The agent says it changed", "changed"), ("Tested", "tested"), ("Left for later", "deferred")):
        items = [str(x) for x in (handoff.get(k) or []) if str(x).strip()]
        if items:
            lines.append(f"{label}: " + _one_line("; ".join(items), 320))
    if (row["acceptance"] or "").strip():
        lines.append(f"Check: {_one_line(row['acceptance'], 160)}")
    said = [e for e in events(issue_id) if e["kind"] == "comment" and e["actor"] != HUB][-2:]
    for e in said:
        lines.append(f"Comment ({e['actor'] or 'someone'}): {_one_line(e['body'], 220)}")
    return "\n".join(lines)[:1600]


def close_out(issue_id: str) -> str:
    """Keep the recap of an issue that was just finished: on the issue, and in the project's memory when memory
    is on, so a later plan recalls what was done without reading the whole history."""
    text = recap(issue_id)
    row = db.one("SELECT key, project, labels, recap FROM issues WHERE id = ?", issue_id)
    if row is None or not text or text == (row["recap"] or ""):
        return text
    db.run("UPDATE issues SET recap = ? WHERE id = ?", text, issue_id)
    from . import memory
    if memory.enabled():
        memory.remember(text, row["project"], False, [row["project"], "issue", row["key"], *_j(row["labels"], [])], "tracker")
    return text


def run_spec(issue: dict[str, Any], note: str = "") -> str:
    """What an agent is told when it is given an issue."""
    parts = [f"{issue['key']}: {issue['title']}"]
    if (issue.get("description") or "").strip():
        parts.append(issue["description"].strip())
    par = issue.get("parent")
    if par:
        parts.append(f"This is part of {par['key']}: {par['title']}.")
    before = []
    for b in ((issue.get("relations") or {}).get("blocked_by") or [])[:4]:
        done = db.one("SELECT recap FROM issues WHERE key = ? AND status = 'done'", b["key"])
        if done and (done["recap"] or "").strip():
            before.append("- " + done["recap"].strip().replace("\n", "\n  "))
    if before:
        parts.append("Finished before this, which it builds on:\n" + "\n".join(before))
    last = [e for e in (issue.get("events") or []) if e["kind"] == "comment"][-5:]
    if last:
        parts.append("Comments on the issue so far:\n" + "\n".join(f"- {e['actor'] or 'someone'}: {(e['body'] or '').strip()[:600]}" for e in last))
    if note.strip():
        parts.append(note.strip())
    parts.append(f"This work is tracked as issue {issue['key']}. If you find something the next person needs to know, leave it as a "
                 f"comment on the issue (hm_comment, when you have the Hiveswarm tools). Work that is outside this issue is not yours to do: "
                 "file it (hm_issue_create) or list it under `Deferred:` in your summary, and it goes to triage.")
    return "\n\n".join(parts)


def attach_task(tid: str, issue_ref: str | None = None, actor: str | None = None) -> dict[str, Any] | None:
    """Make a task a run of an issue: the one named, or a new one made from the task's own text."""
    t = db.task_get(tid)
    if t is None:
        return None
    if issue_ref:
        row = resolve(issue_ref)
        if row["project"] != t["project"]:
            raise TrackerError(f"{row['key']} belongs to {row['project']}, not {t['project']}")
    else:
        lines = [ln.strip() for ln in (t["spec"] or "").strip().splitlines() if ln.strip()]
        title = re.sub(r"^[#*\-\s]+", "", lines[0] if lines else "Untitled work")[:140]
        whole = (t["spec"] or "").strip()
        made = create(t["project"], title, description=whole if whole != title else "", status="todo", acceptance=t["acceptance"],
                      source="task", actor=actor or HUB, quiet=True)
        row = resolve(made["id"])
    db.run("UPDATE tasks SET issue_id = ? WHERE id = ?", row["id"], tid)
    _event(row["id"], actor or HUB, "run", None, {"task": tid, "kind": t["kind"]})
    sync_issue(row["id"])
    return _plain(resolve(row["id"]))


def sync_issue(issue_id: str) -> str | None:
    """Make an issue's status follow its runs. Acts only when the runs changed since the last look, so a status you
    set by hand stays until a run does something. Returns the new status when it changed."""
    row = db.one("SELECT * FROM issues WHERE id = ?", issue_id)
    if row is None:
        return None
    rs = db.all_("SELECT id, state, merged_at, claimed_by, kind FROM tasks WHERE issue_id = ? ORDER BY created_at", issue_id)
    sig = ",".join(f"{r['id'][:8]}:{r['state']}:{1 if r['merged_at'] else 0}" for r in rs)
    if sig == (row["run_sig"] or ""):
        return None
    db.run("UPDATE issues SET run_sig = ? WHERE id = ?", sig, issue_id)
    if not rs or row["status"] in ("canceled", "duplicate"):
        return None
    live = [r for r in rs if r["state"] in LIVE]
    merged = [r for r in rs if r["state"] == "done" and r["merged_at"]]
    review = [r for r in rs if r["state"] == "done" and not r["merged_at"]]
    want = None
    if live:
        want = "in_progress"
    elif review:
        want = "in_review"
    elif merged:
        want = "done"
    elif row["status"] in ("in_progress", "in_review"):
        want = "todo"
    if want is None or want == row["status"]:
        return None
    if row["status"] == "done" and want != "in_progress":
        return None
    update(issue_id, HUB, status=want)
    last = rs[-1]
    if want == "in_review":
        notify("review", f"{row['key']} is ready for review: {row['title']}", f"{last['claimed_by'] or 'An agent'} finished and the result passed its check.",
               project=row["project"], issue_id=issue_id, task_id=review[-1]["id"], actor=last["claimed_by"] or HUB, ref=f"review:{issue_id}")
    elif want == "todo":
        att = db.one("SELECT agent, outcome FROM attempts WHERE task_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1", last["id"])
        budget = bool(att and att["outcome"] == "budget")
        who = last["claimed_by"] or (att["agent"] if att else None) or "its agent"
        _event(issue_id, HUB, "comment", f"The run on {who} stopped at its budget and was not retried; back to Todo. Start it again "
                                         "with a larger budget, or split the issue." if budget else
               f"The run on {who} ended as {last['state']}; back to Todo.")
        notify("failed", f"{row['key']}: the run {'stopped at its budget' if budget else 'failed' if last['state'] == 'failed' else 'was stopped'}: {row['title']}", "",
               project=row["project"], issue_id=issue_id, task_id=last["id"], actor=last["claimed_by"] or HUB, ref=f"failed:{issue_id}")
    elif want == "done":
        resolve_notifications(f"review:{issue_id}")
        resolve_notifications(f"failed:{issue_id}")
    elif want == "in_progress":
        resolve_notifications(f"failed:{issue_id}")
    return want


def on_task_state(tid: str, state: str) -> None:
    row = db.one("SELECT issue_id FROM tasks WHERE id = ?", tid)
    if row and row["issue_id"]:
        sync_issue(row["issue_id"])


_last_reconcile = 0.0


def reconcile(every: float = 5.0) -> None:
    """Catch what the state hook did not see (a lease that expired, a merge) and close waves that ended. Cheap; the
    dispatcher calls it on every pass and it does its work at most every few seconds."""
    global _last_reconcile
    if time.monotonic() - _last_reconcile < every:
        return
    _last_reconcile = time.monotonic()
    for r in db.all_("SELECT DISTINCT issue_id FROM tasks WHERE issue_id IS NOT NULL AND updated_at >= ?", db.now() - 180):
        sync_issue(r["issue_id"])
    roll_waves()


def merged(tid: str, actor: str | None = None) -> None:
    """A run's branch was merged."""
    db.run("UPDATE tasks SET merged_at = ?, updated_at = ? WHERE id = ?", db.now(), db.now(), tid)
    row = db.one("SELECT issue_id FROM tasks WHERE id = ?", tid)
    if row and row["issue_id"]:
        _event(row["issue_id"], actor or YOU, "merged", None, {"task": tid})
        sync_issue(row["issue_id"])


def deferred(project: str, task_id: str, agent: str | None, items: list[str]) -> list[str]:
    """Follow-up work a run listed under `Deferred:` becomes issues in triage, related to the issue it came from."""
    src = db.one("SELECT issue_id FROM tasks WHERE id = ?", task_id)
    out = []
    for text in items:
        text = (text or "").strip()
        if not text or text.lower() in ("none", "nothing", "n/a", "-"):
            continue
        try:
            made = create(project, text[:140], description=text if len(text) > 140 else "", status="triage", source="deferred",
                          actor=agent or "agent")
        except TrackerError:
            continue
        out.append(made["key"])
        if src and src["issue_id"]:
            try:
                link(made["id"], src["issue_id"], "related", HUB)
            except TrackerError:
                pass
    return out


# ── goals ────────────────────────────────────────────────────────────────

def _goal_view(g: Any, full: bool = False) -> dict[str, Any]:
    d = dict(g)
    d["milestones"] = _j(d.get("milestones"), [])
    rows = db.all_("SELECT status, milestone, estimate FROM issues WHERE goal_id = ?", g["id"])
    scope = [r for r in rows if r["status"] not in ("canceled", "duplicate", "triage")]
    d["progress"] = {"total": len(scope), "done": sum(1 for r in scope if r["status"] == "done"),
                     "started": sum(1 for r in scope if r["status"] in ("in_progress", "in_review"))}
    for m in d["milestones"]:
        ms = [r for r in scope if r["milestone"] == m.get("id")]
        m["progress"] = {"total": len(ms), "done": sum(1 for r in ms if r["status"] == "done")}
    last = db.one("SELECT * FROM goal_updates WHERE goal_id = ? ORDER BY ts DESC LIMIT 1", g["id"])
    d["last_update"] = dict(last) if last else None
    if full:
        d["updates"] = [dict(r) for r in db.all_("SELECT * FROM goal_updates WHERE goal_id = ? ORDER BY ts DESC LIMIT 100", g["id"])]
        d["pages"] = [dict(r) for r in db.all_("SELECT id, title, updated_at, updated_by FROM pages WHERE goal_id = ? ORDER BY updated_at DESC", g["id"])]
        d["issues"] = listing({"goal": g["id"], "include_snoozed": "1", "sort": "manual"})
    return d


def goal_get(ref: str, project: str | None = None) -> dict[str, Any]:
    g = db.one("SELECT * FROM goals WHERE id = ?", ref) or (db.one("SELECT * FROM goals WHERE name = ? AND project = ?", ref, project) if project else None)
    if not g:
        raise NotFound(f"no goal {ref}")
    return _goal_view(g, full=True)


_OUT_OF_SCOPE = ("canceled", "duplicate", "triage")


def goal_progress(ref: str, project: str | None = None) -> dict[str, Any]:
    """How a goal's scope and its finished work moved over time, rebuilt from the issues' own history: one point at
    each moment a count changed (a step graph, not a daily sample). `scope` is the issues that count towards the
    goal, `started` those in progress or in review, `done` those finished."""
    g = db.one("SELECT * FROM goals WHERE id = ?", ref) or (db.one("SELECT * FROM goals WHERE name = ? AND project = ?", ref, project) if project else None)
    if not g:
        raise NotFound(f"no goal {ref}")
    gid = g["id"]
    ids = {r["id"] for r in db.all_("SELECT id FROM issues WHERE goal_id = ?", gid)}
    ids |= {r["issue_id"] for r in db.all_("SELECT DISTINCT issue_id FROM issue_events WHERE kind = 'goal' AND data LIKE ?", f"%{gid}%")}
    moves: list[tuple[int, int, str, bool, str]] = []   # ts, order, issue, in the goal, status
    n = 0
    for iid in ids:
        row = db.one("SELECT id, status, goal_id, created_at FROM issues WHERE id = ?", iid)
        if not row:
            continue
        evs = [(e["ts"], e["kind"], _j(e["data"], {})) for e in
               db.all_("SELECT ts, kind, data FROM issue_events WHERE issue_id = ? AND kind IN ('created', 'status', 'goal') ORDER BY ts, rowid", iid)]
        first_status = next((d.get("from") for _, k, d in evs if k == "status"), None)
        status = next((d.get("status") for _, k, d in evs if k == "created"), None) or first_status or row["status"]
        goal = next((d.get("from") for _, k, d in evs if k == "goal"), row["goal_id"]) if any(k == "goal" for _, k, _ in evs) else row["goal_id"]
        moves.append((row["created_at"], n, iid, goal == gid, status))
        for ts, kind, d in evs:
            if kind == "status" and d.get("to"):
                status = d["to"]
            elif kind == "goal":
                goal = d.get("to")
            else:
                continue
            n += 1
            moves.append((ts, n, iid, goal == gid, status))
        n += 1
    moves.sort()
    state: dict[str, tuple[bool, str]] = {}
    points: list[dict[str, int]] = []
    last: tuple[int, int, int] | None = None
    for i, (ts, _, iid, inside, status) in enumerate(moves):
        state[iid] = (inside, status)
        if i + 1 < len(moves) and moves[i + 1][0] == ts:
            continue  # several changes in the same second are one step
        live = [s for inside_, s in state.values() if inside_ and s not in _OUT_OF_SCOPE]
        now = (len(live), sum(1 for s in live if s in ("in_progress", "in_review")), sum(1 for s in live if s == "done"))
        if now != last:
            points.append({"ts": ts, "scope": now[0], "started": now[1], "done": now[2]})
            last = now
    start = min([g["created_at"], *(p["ts"] for p in points)])
    target = None
    if g["target_date"]:
        with contextlib.suppress(ValueError):
            target = int(datetime.datetime.strptime(str(g["target_date"])[:10], "%Y-%m-%d").replace(tzinfo=datetime.UTC).timestamp()) + 86399
    end = g["completed_at"] if g["status"] == "completed" and g["completed_at"] else db.now()
    return {"goal": gid, "name": g["name"], "start": start, "end": max(end, start), "target": target, "status": g["status"], "points": points,
            "now": {"scope": last[0], "started": last[1], "done": last[2]} if last else {"scope": 0, "started": 0, "done": 0}}


def goals(project: str | None = None, include_closed: bool = True) -> list[dict[str, Any]]:
    where, params = ["1=1"], []
    if project:
        where.append("project = ?")
        params.append(project)
    if not include_closed:
        where.append("status NOT IN ('completed', 'canceled')")
    return [_goal_view(g) for g in db.all_(f"SELECT * FROM goals WHERE {' AND '.join(where)} ORDER BY CASE status WHEN 'started' THEN 0 "
                                           "WHEN 'planned' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END, created_at DESC", *params)]


def _milestones(v: Any, old: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    out = []
    by_name = {m.get("name"): m for m in old or []}
    for m in v or []:
        if isinstance(m, str):
            m = {"name": m}
        name = str((m or {}).get("name") or "").strip()[:100]
        if not name:
            continue
        mid = m.get("id") or (by_name.get(name) or {}).get("id") or db.new_id()[:8]
        out.append({"id": mid, "name": name, "target_date": str(m.get("target_date") or "") or None})
    return out


def goal_create(project: str, name: str, summary: str = "", description: str = "", status: str = "planned", lead: str | None = None,
                target_date: str | None = None, milestones: Any = None, actor: str | None = YOU) -> dict[str, Any]:
    name = (name or "").strip()[:120]
    if not name:
        raise TrackerError("a goal needs a name")
    if project not in (load_current().raw.get("projects") or {}):
        raise NotFound(f"no project {project}")
    if status not in GOAL_STATUSES:
        raise TrackerError("status is one of " + ", ".join(GOAL_STATUSES))
    if db.one("SELECT 1 FROM goals WHERE project = ? AND name = ?", project, name):
        raise Conflict(f"{project} already has a goal named {name}")
    gid = db.new_id()
    t = db.now()
    db.run("""INSERT INTO goals (id, project, name, summary, description, status, lead, target_date, milestones, created_by, created_at, updated_at)
              VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", gid, project, name, (summary or "").strip()[:300], (description or "").strip(), status,
           lead, target_date or None, json.dumps(_milestones(milestones)), actor, t, t)
    return goal_get(gid)


def goal_update(ref: str, actor: str | None = YOU, **ch: Any) -> dict[str, Any]:
    g = db.one("SELECT * FROM goals WHERE id = ?", ref)
    if not g:
        raise NotFound(f"no goal {ref}")
    sets: dict[str, Any] = {}
    for k, v in ch.items():
        if k in ("name", "summary", "description", "lead", "target_date") and v is not None:
            sets[k] = str(v).strip() or (None if k in ("lead", "target_date") else "")
        elif k == "status" and v is not None:
            if v not in GOAL_STATUSES:
                raise TrackerError("status is one of " + ", ".join(GOAL_STATUSES))
            sets["status"] = v
            sets["completed_at"] = db.now() if v == "completed" else None
        elif k == "health" and v is not None:
            if v not in (*HEALTH, ""):
                raise TrackerError("health is one of " + ", ".join(HEALTH))
            sets["health"] = v or None
        elif k == "milestones" and v is not None:
            sets["milestones"] = json.dumps(_milestones(v, _j(g["milestones"], [])))
    if sets.get("name") == "":
        raise TrackerError("a goal needs a name")
    if sets:
        sets["updated_at"] = db.now()
        db.run(f"UPDATE goals SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", *sets.values(), g["id"])
    return goal_get(g["id"])


def goal_post_update(ref: str, body: str, health: str | None = None, actor: str | None = YOU) -> dict[str, Any]:
    """A status update on a goal: a few lines on where it stands, with its health."""
    g = db.one("SELECT * FROM goals WHERE id = ?", ref)
    if not g:
        raise NotFound(f"no goal {ref}")
    if health and health not in HEALTH:
        raise TrackerError("health is one of " + ", ".join(HEALTH))
    if not (body or "").strip():
        raise TrackerError("an update needs a few words")
    db.run("INSERT INTO goal_updates (id, goal_id, ts, actor, health, body) VALUES (?, ?, ?, ?, ?, ?)", db.new_id(), g["id"], db.now(), actor,
           health or None, body.strip()[:10000])
    if health:
        db.run("UPDATE goals SET health = ?, updated_at = ? WHERE id = ?", health, db.now(), g["id"])
    notify("goal", f"{actor or 'An agent'} posted an update on {g['name']}" + (f" ({health.replace('_', ' ')})" if health else ""), body[:600],
           project=g["project"], actor=actor, ref=None)
    return goal_get(g["id"])


def goal_delete(ref: str) -> None:
    db.run("UPDATE issues SET goal_id = NULL, milestone = NULL WHERE goal_id = ?", ref)
    db.run("UPDATE pages SET goal_id = NULL WHERE goal_id = ?", ref)
    db.run("DELETE FROM goal_updates WHERE goal_id = ?", ref)
    db.run("DELETE FROM goals WHERE id = ?", ref)


# ── waves ────────────────────────────────────────────────────────────────

def _wave_view(w: Any, full: bool = False) -> dict[str, Any]:
    d = dict(w)
    t = db.now()
    d["name"] = w["name"] or f"Wave {w['number']}"
    d["status"] = "completed" if w["closed_at"] else "upcoming" if w["starts_at"] > t else "active"
    d["summary"] = _j(w["summary"], None)
    rows = db.all_("SELECT status FROM issues WHERE wave_id = ?", w["id"])
    scope = [r for r in rows if r["status"] not in ("canceled", "duplicate")]
    d["progress"] = d["summary"] or {"total": len(scope), "done": sum(1 for r in scope if r["status"] == "done"),
                                     "started": sum(1 for r in scope if r["status"] in ("in_progress", "in_review"))}
    if full:
        d["issues"] = listing({"wave": w["id"], "include_snoozed": "1"})
    return d


def waves(project: str) -> list[dict[str, Any]]:
    return [_wave_view(w) for w in db.all_("SELECT * FROM waves WHERE project = ? ORDER BY starts_at DESC", project)]


def wave_get(wid: str) -> dict[str, Any]:
    w = db.one("SELECT * FROM waves WHERE id = ?", wid)
    if not w:
        raise NotFound(f"no wave {wid}")
    return _wave_view(w, full=True)


def wave_current(project: str) -> Any:
    t = db.now()
    return db.one("SELECT * FROM waves WHERE project = ? AND starts_at <= ? AND ends_at > ? AND closed_at IS NULL ORDER BY starts_at LIMIT 1", project, t, t)


def wave_create(project: str, starts_at: int | None = None, days: float = 7, name: str | None = None, ends_at: int | None = None) -> dict[str, Any]:
    """A time box. Without a start it begins when the last one ends (now, when there is none)."""
    if project not in (load_current().raw.get("projects") or {}):
        raise NotFound(f"no project {project}")
    prefix_for(project)
    last = db.one("SELECT MAX(ends_at) AS e FROM waves WHERE project = ? AND closed_at IS NULL", project)
    start = int(starts_at) if starts_at else max(db.now(), int(last["e"] or 0))
    end = int(ends_at) if ends_at else start + int(max(0.01, float(days)) * 86400)
    if end <= start:
        raise TrackerError("a wave ends after it starts")
    if db.one("SELECT 1 FROM waves WHERE project = ? AND closed_at IS NULL AND starts_at < ? AND ends_at > ?", project, end, start):
        raise Conflict("that overlaps another wave of this project")
    wid = db.new_id()
    with db.tx() as c:
        n = c.execute("SELECT next_wave FROM project_counters WHERE project = ?", (project,)).fetchone()["next_wave"]
        c.execute("UPDATE project_counters SET next_wave = ? WHERE project = ?", (n + 1, project))
        c.execute("INSERT INTO waves (id, project, number, name, starts_at, ends_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                  (wid, project, n, (name or "").strip()[:80] or None, start, end, db.now()))
    return wave_get(wid)


def wave_update(wid: str, name: str | None = None, starts_at: int | None = None, ends_at: int | None = None) -> dict[str, Any]:
    w = db.one("SELECT * FROM waves WHERE id = ?", wid)
    if not w:
        raise NotFound(f"no wave {wid}")
    start, end = int(starts_at or w["starts_at"]), int(ends_at or w["ends_at"])
    if end <= start:
        raise TrackerError("a wave ends after it starts")
    db.run("UPDATE waves SET name = ?, starts_at = ?, ends_at = ? WHERE id = ?", (name.strip()[:80] or None) if name is not None else w["name"],
           start, end, wid)
    return wave_get(wid)


def wave_close(wid: str, actor: str | None = HUB) -> dict[str, Any]:
    """End a wave: record what it finished, and move what it did not into the next wave (the backlog of none exists)."""
    w = db.one("SELECT * FROM waves WHERE id = ?", wid)
    if not w:
        raise NotFound(f"no wave {wid}")
    if w["closed_at"]:
        return wave_get(wid)
    rows = db.all_("SELECT id, status FROM issues WHERE wave_id = ?", wid)
    scope = [r for r in rows if r["status"] not in ("canceled", "duplicate")]
    left = [r for r in scope if r["status"] != "done"]
    nxt = db.one("SELECT id, number, name FROM waves WHERE project = ? AND closed_at IS NULL AND id != ? AND ends_at > ? ORDER BY starts_at LIMIT 1",
                 w["project"], wid, db.now())
    for r in left:
        db.run("UPDATE issues SET wave_id = ?, updated_at = ? WHERE id = ?", nxt["id"] if nxt else None, db.now(), r["id"])
        _event(r["id"], actor, "rolled", None, {"from": w["name"] or f"Wave {w['number']}",
                                                "to": (nxt["name"] or f"Wave {nxt['number']}") if nxt else None})
    summary = {"total": len(scope), "done": len(scope) - len(left), "started": 0, "rolled": len(left)}
    db.run("UPDATE waves SET closed_at = ?, summary = ?, ends_at = MIN(ends_at, ?) WHERE id = ?", db.now(), json.dumps(summary), db.now(), wid)
    if scope:
        notify("wave", f"{w['name'] or 'Wave ' + str(w['number'])} of {w['project']} closed: {summary['done']} of {summary['total']} done"
               + (f", {len(left)} rolled over" if left else ""), "", project=w["project"], actor=actor)
    return wave_get(wid)


def wave_delete(wid: str) -> None:
    db.run("UPDATE issues SET wave_id = NULL WHERE wave_id = ?", wid)
    db.run("DELETE FROM waves WHERE id = ?", wid)


def roll_waves() -> int:
    n = 0
    for w in db.all_("SELECT id FROM waves WHERE closed_at IS NULL AND ends_at <= ?", db.now()):
        wave_close(w["id"])
        n += 1
    return n


# ── pages ────────────────────────────────────────────────────────────────

def pages(project: str, goal: str | None = None) -> list[dict[str, Any]]:
    if goal:
        return [dict(r) for r in db.all_("SELECT id, project, goal_id, title, updated_at, updated_by, created_by FROM pages WHERE project = ? AND goal_id = ? "
                                         "ORDER BY updated_at DESC", project, goal)]
    return [dict(r) for r in db.all_("SELECT id, project, goal_id, title, updated_at, updated_by, created_by FROM pages WHERE project = ? ORDER BY updated_at DESC", project)]


def page_get(pid: str, project: str | None = None) -> dict[str, Any]:
    p = db.one("SELECT * FROM pages WHERE id = ?", pid) or (db.one("SELECT * FROM pages WHERE title = ? AND project = ?", pid, project) if project else None)
    if not p:
        raise NotFound(f"no page {pid}")
    return dict(p)


def page_save(project: str, title: str, body: str, actor: str | None = YOU, pid: str | None = None, goal: Any = None) -> dict[str, Any]:
    """Write a page (a brief, a decision, notes): create it, or replace the one with this id or title."""
    title = (title or "").strip()[:160]
    if not title:
        raise TrackerError("a page needs a title")
    if project not in (load_current().raw.get("projects") or {}):
        raise NotFound(f"no project {project}")
    gid = _goal_id(project, goal) if goal else None
    old = db.one("SELECT * FROM pages WHERE id = ?", pid) if pid else db.one("SELECT * FROM pages WHERE project = ? AND title = ?", project, title)
    t = db.now()
    if old:
        db.run("UPDATE pages SET title = ?, body = ?, goal_id = COALESCE(?, goal_id), updated_by = ?, updated_at = ? WHERE id = ?",
               title, body or "", gid, actor, t, old["id"])
        return page_get(old["id"])
    pid = db.new_id()
    db.run("INSERT INTO pages (id, project, goal_id, title, body, created_by, updated_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
           pid, project, gid, title, body or "", actor, actor, t, t)
    return page_get(pid)


def page_delete(pid: str) -> None:
    db.run("DELETE FROM pages WHERE id = ?", pid)


# ── mail ─────────────────────────────────────────────────────────────────

def address(role: str, project: str | None = None, task: str | None = None, agent: str | None = None) -> str:
    """The mailbox of whoever is calling: `you`, `lead:<project>`, `chat`, or `run:<task id>` for an agent at work."""
    if role == "lead" and project:
        return f"lead:{project}"
    if role in ("chat", "advisor"):
        return "chat"
    if task:
        return f"run:{task[:8]}"
    return agent or role or "agent"


def mail_send(sender: str, to: str, subject: str, body: str, project: str | None = None, issue: str | None = None,
              reply_to: str | None = None) -> dict[str, Any]:
    """Send a message. `to` is `you`, `lead:<project>` (or just `lead` with a project), `chat`, an agent id, or
    `run:<task id>`. Mail to you shows in your inbox; a lead finds its mail the next time it waits."""
    to = (to or "").strip()
    if to == "lead" and project:
        to = f"lead:{project}"
    if not to:
        raise TrackerError("who is this for?")
    if not (subject or "").strip() and not (body or "").strip():
        raise TrackerError("a message needs a subject or a body")
    iss = _maybe(issue)
    mid = db.new_id()
    db.run("INSERT INTO mail (id, project, sender, recipient, subject, body, issue_id, reply_to, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
           mid, project or (iss["project"] if iss is not None else None), sender, to, (subject or "").strip()[:200], (body or "").strip()[:20000],
           iss["id"] if iss is not None else None, reply_to, db.now())
    if to == YOU:
        notify("mail", f"{sender}: {(subject or body).strip()[:160]}", (body or "")[:600], project=project, issue_id=iss["id"] if iss is not None else None,
               actor=sender, ref=f"mail:{mid}")
    return {"id": mid, "to": to}


def mail_list(box: str, unread_only: bool = False, sent: bool = False, limit: int = 100) -> list[dict[str, Any]]:
    col = "sender" if sent else "recipient"
    where = f"{col} = ?" + (" AND read_at IS NULL" if unread_only and not sent else "")
    rows = db.all_(f"SELECT * FROM mail WHERE {where} ORDER BY created_at DESC LIMIT ?", box, limit)
    keys = _keys([r["issue_id"] for r in rows if r["issue_id"]])
    return [{**dict(r), "issue": (keys.get(r["issue_id"]) or {}).get("key"), "unread": r["read_at"] is None} for r in rows]


def mail_read(ids: list[str] | None = None, box: str | None = None) -> int:
    t = db.now()
    if ids:
        n = 0
        for mid in ids:
            n += int(db.conn().execute("UPDATE mail SET read_at = ? WHERE id = ? AND read_at IS NULL", (t, mid)).rowcount)
            resolve_notifications(f"mail:{mid}")
        return n
    if box:
        return int(db.conn().execute("UPDATE mail SET read_at = ? WHERE recipient = ? AND read_at IS NULL", (t, box)).rowcount)
    return 0


# ── saved views ──────────────────────────────────────────────────────────

def views(project: str | None = None) -> list[dict[str, Any]]:
    rows = db.all_("SELECT * FROM views WHERE project IS NULL OR project = ? ORDER BY starred DESC, name", project) if project \
        else db.all_("SELECT * FROM views ORDER BY starred DESC, name")
    return [{**dict(r), "filters": _j(r["filters"], {}), "display": _j(r["display"], {}), "starred": bool(r["starred"]),
             "subscribed": bool(r["subscribed"])} for r in rows]


def view_save(name: str, filters: dict[str, Any], display: dict[str, Any] | None = None, project: str | None = None, starred: bool = False,
              subscribed: bool = False, vid: str | None = None, actor: str | None = YOU) -> dict[str, Any]:
    name = (name or "").strip()[:80]
    if not name:
        raise TrackerError("a view needs a name")
    t = db.now()
    if vid and db.one("SELECT 1 FROM views WHERE id = ?", vid):
        db.run("UPDATE views SET name = ?, filters = ?, display = ?, project = ?, starred = ?, subscribed = ?, updated_at = ? WHERE id = ?",
               name, json.dumps(filters or {}), json.dumps(display or {}), project, 1 if starred else 0, 1 if subscribed else 0, t, vid)
    else:
        vid = db.new_id()
        db.run("INSERT INTO views (id, project, name, filters, display, starred, subscribed, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               vid, project, name, json.dumps(filters or {}), json.dumps(display or {}), 1 if starred else 0, 1 if subscribed else 0, actor, t, t)
    return next(v for v in views() if v["id"] == vid)


def view_delete(vid: str) -> None:
    db.run("DELETE FROM views WHERE id = ?", vid)


def _views_notify(issue_id: str) -> None:
    """A new issue that falls into a view you subscribed to is worth a line in your inbox."""
    rows = db.all_("SELECT * FROM views WHERE subscribed = 1")
    if not rows:
        return
    issue = db.one("SELECT * FROM issues WHERE id = ?", issue_id)
    if issue is None or issue["created_by"] == YOU:
        return
    for v in rows:
        f = {**_j(v["filters"], {}), "ids": [issue_id], "include_snoozed": "1"}
        if v["project"]:
            f["project"] = v["project"]
        try:
            if listing(f, limit=1):
                notify("view", f"New in {v['name']}: {issue['key']} {issue['title']}", "", project=issue["project"], issue_id=issue_id,
                       actor=issue["created_by"], ref=f"view:{v['id']}:{issue_id}")
        except TrackerError:
            continue


# ── the whole picture ────────────────────────────────────────────────────

def counts(project: str | None = None) -> dict[str, Any]:
    """Numbers for the sidebar: per project how many issues are open and in triage, and what waits in your inbox."""
    t = db.now()
    per: dict[str, dict[str, int]] = {}
    for r in db.all_("SELECT project, status, COUNT(*) AS n FROM issues WHERE (snoozed_until IS NULL OR snoozed_until <= ?) GROUP BY project, status", t):
        p = per.setdefault(r["project"], {"open": 0, "triage": 0, "review": 0, "active": 0})
        if r["status"] == "triage":
            p["triage"] += r["n"]
        elif r["status"] in OPEN:
            p["open"] += r["n"]
        if r["status"] == "in_review":
            p["review"] += r["n"]
        if r["status"] in ("in_progress", "in_review"):
            p["active"] += r["n"]
    inbox = notifications("priority", limit=1)
    mine = db.one("SELECT COUNT(*) AS n FROM issues WHERE owner = ? AND status IN ('todo', 'in_progress', 'in_review')", YOU)["n"]
    n_reviews = db.one(f"SELECT COUNT(*) AS n FROM tasks WHERE state = 'done' AND merged_at IS NULL AND issue_id IS NOT NULL AND {db.NOT_CHAT} "
                       "AND EXISTS (SELECT 1 FROM attempts a WHERE a.task_id = tasks.id AND a.branch IS NOT NULL)")["n"]
    staffing = db.one("SELECT COUNT(*) AS n FROM staffing_requests WHERE answered_at IS NULL")["n"]
    # one string that changes whenever anything the Work tab shows may have changed, so pages know when to look again
    s = db.one("""SELECT (SELECT COALESCE(MAX(updated_at), 0) FROM issues) AS a, (SELECT COUNT(*) FROM issues) AS b,
                         (SELECT COUNT(*) FROM issue_events) AS c, (SELECT COALESCE(MAX(ts), 0) FROM notifications) AS d,
                         (SELECT COUNT(*) FROM notifications WHERE archived_at IS NULL AND read_at IS NULL) AS e,
                         (SELECT COUNT(*) FROM notifications WHERE resolved_at IS NOT NULL OR archived_at IS NOT NULL) AS f,
                         (SELECT COUNT(*) FROM mail) AS g, (SELECT COALESCE(MAX(updated_at), 0) FROM goals) AS h,
                         (SELECT COUNT(*) FROM goal_updates) AS i, (SELECT COALESCE(MAX(updated_at), 0) FROM pages) AS j,
                         (SELECT COUNT(*) FROM waves) AS k, (SELECT COUNT(*) FROM waves WHERE closed_at IS NOT NULL) AS l,
                         (SELECT COUNT(*) FROM views) AS m, (SELECT COALESCE(MAX(merged_at), 0) FROM tasks) AS n""")
    stamp = ".".join(str(s[k]) for k in s.keys()) + f".{n_reviews}.{staffing}"
    return {"projects": per if not project else {project: per.get(project, {"open": 0, "triage": 0, "review": 0, "active": 0})},
            "inbox": {"unread": inbox["unread"], "priority": inbox["priority"]}, "mine": mine,
            "reviews": n_reviews, "staffing": staffing, "stamp": stamp}


def reviews(project: str | None = None) -> list[dict[str, Any]]:
    """Runs that passed their check and wait for a yes: the branch is there, nothing is merged yet. Only runs of an
    issue are listed, which every run is since the tracker exists; work from before it stays in the history."""
    where, params = ["t.state = 'done'", "t.merged_at IS NULL", "t.issue_id IS NOT NULL"], []
    if project:
        where.append("t.project = ?")
        params.append(project)
    out = []
    for t in db.all_(f"SELECT t.* FROM tasks t WHERE {' AND '.join(where)} AND {db.NOT_CHAT.replace('session', 't.session')} ORDER BY t.updated_at DESC LIMIT 200", *params):
        att = db.one("SELECT * FROM attempts WHERE task_id = ? ORDER BY started_at DESC LIMIT 1", t["id"])
        if not att or not att["branch"]:
            continue
        issue = db.one("SELECT id, key, title, status, priority FROM issues WHERE id = ?", t["issue_id"]) if t["issue_id"] else None
        flags = _j(t["flags"], [])
        out.append({"id": t["id"], "project": t["project"], "kind": t["kind"], "spec": (t["spec"] or "")[:400], "acceptance": t["acceptance"],
                    "agent": att["agent"], "branch": att["branch"], "diff_stat": att["diff_stat"], "finished_at": att["ended_at"] or t["updated_at"],
                    "verifier_log": (att["verifier_log"] or "")[-1500:], "untested": any(f.get("kind") == "untested" for f in flags),
                    "flags": flags, "issue": dict(issue) if issue else None})
    return out


def search(q: str, limit: int = 20) -> dict[str, list[dict[str, Any]]]:
    """Find issues, goals and pages by a few letters: for the command menu."""
    q = (q or "").strip()
    if not q:
        return {"issues": [], "goals": [], "pages": []}
    like = f"%{q}%"
    issues = [dict(r) for r in db.all_("""SELECT id, key, title, status, project, priority FROM issues WHERE key LIKE ? OR title LIKE ?
                                          ORDER BY CASE WHEN key LIKE ? THEN 0 ELSE 1 END, updated_at DESC LIMIT ?""", like, like, f"{q}%", limit)]
    gs = [dict(r) for r in db.all_("SELECT id, name, project, status FROM goals WHERE name LIKE ? ORDER BY updated_at DESC LIMIT ?", like, limit)]
    ps = [dict(r) for r in db.all_("SELECT id, title, project FROM pages WHERE title LIKE ? ORDER BY updated_at DESC LIMIT ?", like, limit)]
    return {"issues": issues, "goals": gs, "pages": ps}


def labels(project: str | None = None) -> list[str]:
    seen: dict[str, int] = {}
    rows = db.all_("SELECT labels FROM issues WHERE project = ?", project) if project else db.all_("SELECT labels FROM issues")
    for r in rows:
        for x in _j(r["labels"], []):
            seen[x] = seen.get(x, 0) + 1
    return [k for k, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))]


def forget_project(project: str) -> None:
    """A project was removed; so is everything the tracker held for it."""
    ids = [r["id"] for r in db.all_("SELECT id FROM issues WHERE project = ?", project)]
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        marks = ",".join("?" * len(chunk))
        db.run(f"DELETE FROM issue_events WHERE issue_id IN ({marks})", *chunk)
        db.run(f"DELETE FROM issue_relations WHERE a IN ({marks}) OR b IN ({marks})", *chunk, *chunk)
    gids = [r["id"] for r in db.all_("SELECT id FROM goals WHERE project = ?", project)]
    for g in gids:
        db.run("DELETE FROM goal_updates WHERE goal_id = ?", g)
    for table in ("issues", "goals", "waves", "pages", "notifications", "triage_rules", "project_counters"):
        db.run(f"DELETE FROM {table} WHERE project = ?", project)
    db.run("DELETE FROM views WHERE project = ?", project)
    db.run("DELETE FROM mail WHERE project = ?", project)


def install() -> None:
    """Follow task states from now on (the hub calls this once when it starts)."""
    if on_task_state not in db.STATE_HOOKS:
        db.STATE_HOOKS.append(on_task_state)
