"""The tracker: issues that follow their runs, triage and its rules, goals, waves, pages, mail, the inbox, saved views
and reviews, through the hub's API and through the MCP tools agents use."""
from __future__ import annotations

import asyncio
import os
import sys
import time
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import make_repo, needs_tmux  # noqa: E402


def _mcp_env(stack, role: str | None, **extra: str) -> dict[str, str]:
    env = {**stack.env, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{stack.env['PATH']}", **extra}
    if role:
        env["HIVESWARM_ROLE"] = role
    return env


async def _with_mcp(env: dict[str, str], fn):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable, args=["-m", "hiveswarm.mcp_server"], env=env)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


def _text(res) -> str:
    return "\n".join(c.text for c in res.content if getattr(c, "text", None))


def _issue(stack, key: str) -> dict:
    return stack.get(f"/issues/{key}")


def _patch(stack, key: str, **ch):
    r = stack.http.patch(f"/issues/{key}", json=ch)
    r.raise_for_status()
    return r.json()


def _inbox(stack, tab: str = "all", project: str | None = None) -> list[dict]:
    return stack.get("/notifications", tab=tab, **({"project": project} if project else {}))["items"]


@pytest.fixture(scope="module")
def track(stack):
    repo = make_repo(stack.home / "repos" / "track")
    stack.post("/projects", {"name": "track", "repo_path": str(repo)})
    yield "track"
    stack.http.delete("/projects/track")


def test_issues_relations_ready_and_claim(stack, track):
    meta = stack.get("/work/meta")
    assert {"name": "track", "prefix": "TRA"} in meta["projects"] and [s["id"] for s in meta["statuses"]][0] == "triage"
    a = stack.post("/issues", {"project": "track", "title": "Order model with validation", "description": "What done looks like.",
                               "status": "todo", "priority": "high", "labels": ["backend", "backend", " model "]})
    assert a["key"] == "TRA-1" and a["status"] == "todo" and a["priority"] == 2 and a["labels"] == ["backend", "model"]
    assert a["owner"] == "you" and a["category"] == "unstarted" and a["created_by"] == "you"
    b = stack.post("/issues", {"project": "track", "title": "Orders endpoint", "status": "todo", "blocked_by": ["TRA-1"], "priority": 1})
    c = stack.post("/issues", {"project": "track", "title": "Validation rules", "status": "todo", "parent": "tra-1"})
    d = stack.post("/issues", {"project": "track", "title": "Something for later"})
    assert b["blocked"] and [x["key"] for x in b["blocked_by"]] == ["TRA-1"] and c["parent"]["key"] == "TRA-1"
    assert d["status"] == "backlog", "what you file yourself starts in the backlog"
    assert _issue(stack, "TRA-1")["sub"] == {"total": 1, "done": 0} and _issue(stack, "TRA-1")["blocks"] == 1
    assert stack.http.post("/issues", json={"project": "track", "title": "  "}).status_code == 400
    assert stack.http.post("/issues", json={"project": "nope", "title": "x"}).status_code == 404
    assert stack.http.get("/issues/TRA-999").status_code == 404

    ready = [i["key"] for i in stack.get("/issues/ready", project="track")["issues"]]
    assert ready == ["TRA-1", "TRA-3"], "the blocked one is not ready, the backlog one was not asked for, the urgent one comes first only when free"
    assert [i["key"] for i in stack.get("/issues/ready", project="track", include_backlog="true")["issues"]] == ["TRA-1", "TRA-3", "TRA-4"]
    cyc = stack.http.post("/issues/TRA-1/link", json={"to": "TRA-2", "kind": "blocked_by"})
    assert cyc.status_code == 400 and "cycle" in cyc.json()["detail"]
    assert stack.http.patch("/issues/TRA-1", json={"parent": "TRA-3"}).status_code == 400, "a parent cannot hang below its own child"
    stack.post("/issues/TRA-3/link", {"to": "TRA-4", "kind": "related"})
    assert [x["key"] for x in _issue(stack, "TRA-4")["relations"]["related"]] == ["TRA-3"]

    got = stack.post("/issues/TRA-3/claim", {"actor": "agent-x"})
    assert got["status"] == "in_progress" and got["claimed_by"] == "agent-x"
    again = stack.http.post("/issues/TRA-3/claim", json={"actor": "agent-y"})
    assert again.status_code == 409 and "agent-x" in again.json()["detail"]
    assert stack.post("/issues/TRA-3/claim", {"actor": "agent-x"})["claimed_by"] == "agent-x", "claiming twice is not an error"
    assert "TRA-3" not in [i["key"] for i in stack.get("/issues/ready", project="track")["issues"]]
    rel = stack.post("/issues/TRA-3/release", {"actor": "agent-x", "note": "needs the model first"})
    assert rel["status"] == "todo" and not rel["claimed_by"]
    kinds = [e["kind"] for e in _issue(stack, "TRA-3")["events"]]
    assert kinds[0] == "created" and "claimed" in kinds and "released" in kinds

    p = _patch(stack, "TRA-4", priority="urgent", add_labels=["chore"], estimate=3, title="Something for later, renamed")
    assert p["priority"] == 1 and p["labels"] == ["chore"] and p["estimate"] == 3.0
    assert {e["kind"] for e in p["events"]} >= {"priority", "labels", "estimate", "title"}
    assert [i["key"] for i in stack.get("/issues", project="track", label="backend")["issues"]] == ["TRA-1"]
    assert [i["key"] for i in stack.get("/issues", project="track", q="endpoint")["issues"]] == ["TRA-2"]
    assert [i["key"] for i in stack.get("/issues", project="track", parent="TRA-1")["issues"]] == ["TRA-3"]
    assert stack.get("/issues/labels", project="track")["labels"][:1] == ["backend"] or "backend" in stack.get("/issues/labels", project="track")["labels"]
    assert stack.get("/work/search", q="tra-2")["issues"][0]["key"] == "TRA-2"
    assert stack.get("/work/counts", project="track")["projects"]["track"]["open"] == 4


def test_an_issue_follows_its_runs_into_review_and_done(stack, track):
    stack.post("/notifications/mark", {"action": "archive"})
    run = stack.post("/issues/TRA-1/start", {"note": "Keep it small."})
    assert run["ok"] and run["kind"] == "task"
    tid = run["run"]
    assert "TRA-1: Order model with validation" in stack.task(tid)["task"]["spec"] and "Keep it small." in stack.task(tid)["task"]["spec"]
    assert stack.http.post("/issues/TRA-1/start", json={}).status_code == 409, "one run at a time"
    assert stack.http.post("/issues/TRA-2/start", json={}).status_code == 409, "a blocked issue does not start"
    stack.wait_for(lambda: _issue(stack, "TRA-1")["status"] == "in_progress" or stack.state(tid) == "done", 30, "the issue to go In progress")
    stack.wait_for(lambda: stack.state(tid) == "done", 90, "the run to finish")
    stack.wait_for(lambda: _issue(stack, "TRA-1")["status"] == "in_review", 20, "a verified run to put its issue In review")
    issue = _issue(stack, "TRA-1")
    assert issue["run_list"][0]["id"] == tid and issue["run_list"][0]["state"] == "done" and issue["run_list"][0]["branch"]
    reviews = stack.get("/reviews", project="track")["reviews"]
    assert [r["id"] for r in reviews] == [tid] and reviews[0]["issue"]["key"] == "TRA-1" and reviews[0]["diff_stat"]
    pri = _inbox(stack, "priority", "track")
    assert any(n["kind"] == "review" and n["issue"]["key"] == "TRA-1" for n in pri), pri
    assert stack.get("/work/counts")["inbox"]["priority"] >= 1

    back = stack.post(f"/reviews/{tid}/send_back", {"note": "Also handle negative totals."})
    assert back["ok"]
    assert "negative totals" in stack.task(tid)["task"]["spec"]
    stack.wait_for(lambda: stack.state(tid) == "done", 90, "the run to finish again")
    stack.wait_for(lambda: _issue(stack, "TRA-1")["status"] == "in_review", 20, "the issue to be In review again")
    assert any("Sent back: Also handle negative totals." in (e["body"] or "") for e in _issue(stack, "TRA-1")["events"])

    merged = stack.post(f"/tasks/{tid}/merge", acknowledge_untested="true")
    assert merged["ok"], merged
    stack.wait_for(lambda: _issue(stack, "TRA-1")["status"] == "done", 20, "a merged run to close its issue")
    assert _issue(stack, "TRA-1")["completed_at"] and _issue(stack, "TRA-1")["run_list"][0]["merged_at"]
    assert stack.get("/reviews", project="track")["reviews"] == []
    assert not any(n["kind"] == "review" for n in _inbox(stack, "priority", "track")), "the review is no longer waiting"
    assert "TRA-2" in [i["key"] for i in stack.get("/issues/ready", project="track")["issues"]], "what it blocked is ready now"

    loose = stack.post("/tasks", {"project": "track", "spec": "Add a docstring to add()\n\nNothing else.", "acceptance": "python3 -c 'import add'", "origin": "test"})
    assert loose["issue"] and loose["issue"].startswith("TRA-"), "a task enqueued without an issue gets one"
    made = _issue(stack, loose["issue"])
    assert made["title"] == "Add a docstring to add()" and made["source"] == "task" and made["acceptance"] == "python3 -c 'import add'"
    stack.wait_for(lambda: _issue(stack, loose["issue"])["status"] == "in_review", 90, "its issue to follow it")

    bad = stack.post("/tasks", {"project": "track", "spec": "Make the tests fail on purpose", "acceptance": "false", "origin": "test"})
    stack.wait_for(lambda: stack.state(bad["id"]) == "failed", 120, "a run that cannot pass to fail")
    stack.wait_for(lambda: _issue(stack, bad["issue"])["status"] == "todo", 20, "a failed run to put its issue back in Todo")
    assert any(n["kind"] == "failed" and n["issue"]["key"] == bad["issue"] for n in _inbox(stack, "priority", "track"))
    assert stack.http.post("/tasks", json={"project": "track", "spec": "x", "issue": "DEM-1"}).status_code in (400, 404), "an issue of another project"
    stack.post(f"/tasks/{loose['id']}/cancel")


def test_triage_rules_goals_waves_pages_mail_and_views(stack, track):
    stack.post("/notifications/mark", {"action": "archive"})
    filed = stack.post("/issues", {"project": "track", "title": "The retry helper swallows errors", "actor": "codex", "source": "agent", "labels": ["bug"]})
    assert filed["status"] == "triage" and filed["owner"] is None and filed["created_by"] == "codex"
    assert any(n["kind"] == "triage" and n["issue"]["key"] == filed["key"] for n in _inbox(stack, "priority", "track"))
    assert stack.http.post(f"/issues/{filed['key']}/start", json={}).status_code == 409, "triage first"
    acc = stack.post(f"/issues/{filed['key']}/triage", {"action": "accept", "status": "todo", "priority": "high"})
    assert acc["status"] == "todo" and acc["owner"] == "you" and acc["priority"] == 2
    assert not any(n["kind"] == "triage" for n in _inbox(stack, "priority", "track"))
    assert stack.http.post(f"/issues/{filed['key']}/triage", json={"action": "accept"}).status_code == 409

    dup = stack.post("/issues", {"project": "track", "title": "Retry helper hides failures", "actor": "codex"})
    assert stack.post(f"/issues/{dup['key']}/triage", {"action": "duplicate", "of": filed["key"]})["status"] == "duplicate"
    assert [x["key"] for x in _issue(stack, filed["key"])["relations"]["duplicates"]] == [dup["key"]]
    no = stack.post("/issues", {"project": "track", "title": "Rewrite everything in Rust", "actor": "codex"})
    assert stack.post(f"/issues/{no['key']}/triage", {"action": "decline", "reason": "not now"})["status"] == "canceled"
    later = stack.post("/issues", {"project": "track", "title": "Look at the cache", "actor": "codex"})
    stack.post(f"/issues/{later['key']}/triage", {"action": "snooze", "hours": 2})
    assert later["key"] not in [i["key"] for i in stack.get("/issues", project="track", status="triage")["issues"]]
    assert later["key"] in [i["key"] for i in stack.get("/issues", project="track", status="triage", include_snoozed="1")["issues"]]

    rule = stack.post("/projects/track/triage_rules", {"name": "flaky tests go to the top", "match": {"text": "flaky"},
                                                       "action": {"do": "accept", "status": "todo", "priority": "urgent", "labels": ["flaky"]}})
    assert rule["enabled"] and stack.http.post("/projects/track/triage_rules", json={"name": "x", "match": {}, "action": {"do": "accept"}}).status_code == 400
    auto = stack.post("/issues", {"project": "track", "title": "test_orders is flaky on CI", "actor": "codex"})
    assert auto["status"] == "todo" and auto["priority"] == 1 and auto["labels"] == ["flaky"], "the rule accepted it"
    assert any(e["kind"] == "rule" for e in auto["events"]) and not any(n["issue"] and n["issue"]["key"] == auto["key"] and n["kind"] == "triage" for n in _inbox(stack))
    stack.http.delete(f"/triage_rules/{rule['id']}")
    assert stack.get("/projects/track/triage_rules")["rules"] == []

    g = stack.post("/goals", {"project": "track", "name": "Orders v1", "summary": "Take and list orders", "description": "The brief.",
                              "milestones": ["Design", "Build"], "target_date": "2027-01-31"})
    assert [m["name"] for m in g["milestones"]] == ["Design", "Build"] and g["progress"] == {"total": 0, "done": 0, "started": 0}
    assert stack.http.post("/goals", json={"project": "track", "name": "Orders v1"}).status_code == 409
    build = g["milestones"][1]["id"]
    _patch(stack, "TRA-1", goal=g["id"], milestone=build)
    _patch(stack, "TRA-2", goal="Orders v1")
    g = stack.get(f"/goals/{g['id']}")
    assert g["progress"]["total"] == 2 and g["progress"]["done"] == 1 and g["milestones"][1]["progress"] == {"total": 1, "done": 1}
    assert {i["key"] for i in g["issues"]} == {"TRA-1", "TRA-2"}
    posted = stack.post(f"/goals/{g['id']}/updates", {"body": "The model is in; the endpoint is next.", "health": "at_risk", "actor": "lead"})
    assert posted["health"] == "at_risk" and posted["updates"][0]["actor"] == "lead"
    assert any(n["kind"] == "goal" for n in _inbox(stack, "all", "track"))
    r = stack.http.patch(f"/goals/{g['id']}", json={"status": "started", "milestones": ["Design", "Build", "Test"]})
    assert r.json()["status"] == "started" and r.json()["milestones"][1]["id"] == build, "a milestone that keeps its name keeps its id"

    w1 = stack.post("/waves", {"project": "track", "days": 7})
    w2 = stack.post("/waves", {"project": "track", "days": 7, "name": "Hardening"})
    assert w1["number"] == 1 and w1["status"] == "active" and w2["status"] == "upcoming" and w2["starts_at"] == w1["ends_at"]
    assert stack.http.post("/waves", json={"project": "track", "starts_at": w1["starts_at"] + 60, "days": 1}).status_code == 409
    _patch(stack, "TRA-1", wave="active")
    _patch(stack, "TRA-2", wave="1")
    assert {i["key"] for i in stack.get("/issues", project="track", wave="active", include_snoozed="1")["issues"]} == {"TRA-1", "TRA-2"}
    closed = stack.post(f"/waves/{w1['id']}/close")
    assert closed["status"] == "completed" and closed["summary"] == {"total": 2, "done": 1, "started": 0, "rolled": 1}
    assert _issue(stack, "TRA-2")["wave"]["name"] == "Hardening", "what the wave did not finish rolled into the next"
    assert _issue(stack, "TRA-1")["wave"]["id"] == w1["id"] and any(e["kind"] == "rolled" for e in _issue(stack, "TRA-2")["events"])

    page = stack.post("/pages", {"project": "track", "title": "Design: orders", "body": "# Design\n\nFirst draft.", "goal": g["id"], "actor": "lead"})
    again = stack.post("/pages", {"project": "track", "title": "Design: orders", "body": "# Design\n\nSecond draft."})
    assert again["id"] == page["id"] and again["updated_by"] == "you" and again["created_by"] == "lead"
    assert stack.get("/pages/Design: orders", project="track")["body"].endswith("Second draft.")
    assert [p["title"] for p in stack.get("/pages", project="track")["pages"]] == ["Design: orders"]
    assert [p["title"] for p in stack.get(f"/goals/{g['id']}")["pages"]] == ["Design: orders"]

    stack.post("/mail", {"to": "lead", "project": "track", "subject": "Hold the endpoint", "body": "Wait for the design."})
    box = stack.get("/mail", box="lead:track", unread="true")["mail"]
    assert [m["subject"] for m in box] == ["Hold the endpoint"] and box[0]["sender"] == "you"
    stack.post("/mail", {"to": "you", "sender": "lead:track", "subject": "Design is ready", "body": "See the page.", "issue": "TRA-2"})
    mine = stack.get("/mail", box="you")["mail"]
    assert mine[0]["subject"] == "Design is ready" and mine[0]["issue"] == "TRA-2" and mine[0]["unread"]
    assert any(n["kind"] == "mail" for n in _inbox(stack))
    assert stack.post("/mail/read", {"ids": [mine[0]["id"]]})["read"] == 1 and not stack.get("/mail", box="you", unread="true")["mail"]

    v = stack.post("/views", {"name": "Bugs to do", "project": "track", "filters": {"status": "todo", "label": "bug"}, "display": {"layout": "board"},
                              "starred": True, "subscribed": True})
    assert v["starred"] and v["filters"] == {"status": "todo", "label": "bug"}
    hit = stack.post("/issues", {"project": "track", "title": "Totals are off by one", "labels": ["bug"], "actor": "lead", "source": "plan"})
    assert hit["status"] == "todo", "the lead's plan starts in Todo"
    assert any(n["kind"] == "view" and "Bugs to do" in n["title"] for n in _inbox(stack))
    v2 = stack.post("/views", {"id": v["id"], "name": "Bugs", "filters": v["filters"], "project": "track"})
    assert v2["id"] == v["id"] and v2["name"] == "Bugs" and not v2["starred"]
    stack.http.delete(f"/views/{v['id']}")

    stack.post(f"/issues/{hit['key']}/comment", {"body": "Reproduced with three items.", "actor": "codex"})
    stack.post(f"/issues/{hit['key']}/comment", {"body": "Thanks."})
    comments = [n for n in _inbox(stack) if n["kind"] == "comment"]
    assert len(comments) == 1 and "codex commented" in comments[0]["title"], "your own comment is not news to you"
    assert "you" in _issue(stack, hit["key"])["subscribers"]

    focus = stack.get("/issues/focus", project="track")
    groups = [i["focus"] for i in focus["issues"]]
    assert groups == sorted(groups, key=focus["groups"].index) and "next" in groups
    assert stack.get("/issues/activity", project="track", limit=5)["events"][0]["kind"] == "comment"
    ids = [n["id"] for n in _inbox(stack)]
    assert stack.post("/notifications/mark", {"ids": ids[:1], "action": "snooze", "hours": 1})["changed"] == 1
    assert ids[0] not in [n["id"] for n in _inbox(stack)]
    stack.post("/notifications/mark", {"action": "archive"})
    assert _inbox(stack) == [] and len(stack.get("/notifications", tab="archived")["items"]) >= len(ids) - 1


@needs_tmux
def test_a_goal_keeps_the_history_of_its_scope_and_progress(stack, track):
    goal = stack.post("/goals", {"project": track, "name": "Burn up", "target_date": "2031-03-01"})
    gid = goal["id"]
    empty = stack.get(f"/goals/{gid}/progress")
    assert empty["points"] == [] and empty["now"] == {"scope": 0, "started": 0, "done": 0} and empty["target"] > empty["end"]

    def step(fn):
        time.sleep(1.1)   # the history is kept to the second; each step is its own moment
        return fn()

    a = step(lambda: stack.post("/issues", {"project": track, "title": "First of the goal", "status": "todo", "goal": gid}))
    b = step(lambda: stack.post("/issues", {"project": track, "title": "Second of the goal", "status": "todo", "goal": gid}))
    step(lambda: _patch(stack, a["key"], status="in_progress"))
    step(lambda: (_patch(stack, a["key"], status="done"), _patch(stack, b["key"], status="canceled")))
    c = stack.post("/issues", {"project": track, "title": "Joins later", "status": "backlog"})
    step(lambda: _patch(stack, c["key"], goal=gid))
    step(lambda: _patch(stack, c["key"], goal="none"))
    # what agents file waits in triage and does not count until it is accepted
    filed = step(lambda: stack.post("/issues", {"project": track, "title": "Found on the way", "actor": "codex", "source": "agent", "goal": gid}))
    assert filed["status"] == "triage"

    p = stack.get(f"/goals/{gid}/progress")
    seen = [(x["scope"], x["started"], x["done"]) for x in p["points"]]
    assert seen == [(1, 0, 0), (2, 0, 0), (2, 1, 0), (1, 0, 1), (2, 0, 1), (1, 0, 1)], seen
    assert [x["ts"] for x in p["points"]] == sorted({x["ts"] for x in p["points"]}), "one point per moment, in order"
    assert p["start"] <= p["points"][0]["ts"] <= p["points"][-1]["ts"] <= p["end"]
    now = stack.get(f"/goals/{gid}")["progress"]
    assert p["now"] == {"scope": now["total"], "started": now["started"], "done": now["done"]} == {"scope": 1, "started": 0, "done": 1}
    step(lambda: stack.post(f"/issues/{filed['key']}/triage", {"action": "accept"}))
    assert stack.get(f"/goals/{gid}/progress")["now"]["scope"] == 2
    assert stack.http.get("/goals/nope/progress").status_code == 404
    stack.http.delete(f"/goals/{gid}")


def test_a_finished_issue_leaves_a_recap(stack, track):
    first = stack.post("/issues", {"project": track, "title": "Docstring for add", "status": "todo", "acceptance": "python3 -c 'import add'"})
    nxt = stack.post("/issues", {"project": track, "title": "Mention the docstring in the README", "status": "todo", "blocked_by": [first["key"]]})
    stack.post(f"/issues/{first['key']}/comment", {"body": "Keep it to one line."})
    assert _issue(stack, first["key"]).get("recap") in (None, "")
    run = stack.post(f"/issues/{first['key']}/start", {"agent": "claude_code"})["run"]
    stack.wait_for(lambda: _issue(stack, first["key"])["status"] == "in_review", 120, "the run to pass")
    assert not _issue(stack, first["key"]).get("recap"), "nothing is summed up before the work is finished"
    assert stack.post(f"/tasks/{run}/merge", {"force": True, "by": "you"})["ok"]
    stack.wait_for(lambda: _issue(stack, first["key"])["status"] == "done", 20, "the merge to close the issue")
    recap = _issue(stack, first["key"])["recap"]
    lines = recap.splitlines()
    assert lines[0] == f"{first['key']} Docstring for add: done by claude_code (1 run, merged)."
    assert any(ln.startswith("Changed: add.py") and "1 file changed" in ln for ln in lines), recap
    assert "Check: python3 -c 'import add'" in lines and "Comment (you): Keep it to one line." in lines, recap

    # the next issue in line is told what the one before it came to
    brief = stack.post(f"/issues/{nxt['key']}/start", {"agent": "claude_code"})
    spec = stack.task(brief["run"])["task"]["spec"]
    assert "Finished before this, which it builds on:" in spec and f"- {first['key']} Docstring for add: done by claude_code" in spec
    stack.post(f"/tasks/{brief['run']}/cancel")

    # an issue closed by hand is summed up too, and closing it again with nothing new writes nothing twice
    by_hand = stack.post("/issues", {"project": track, "title": "Renew the certificate", "status": "todo"})
    done = _patch(stack, by_hand["key"], status="done")
    assert done["recap"] == f"{by_hand['key']} Renew the certificate: done by hand."
    mem = stack.get("/memory/recall", q="Docstring add", project=track)
    if mem["backend"] != "none":
        assert any(first["key"] in it["text"] for it in mem["items"]), "the recap is in the project's memory"


def test_triage_gets_a_first_pass(stack, track):
    def filed(title: str, **k) -> dict:
        return stack.post("/issues", {"project": track, "title": title, "actor": "codex", "source": "agent", **k})

    assert stack.get(f"/projects/{track}/triage_pass")["mode"] == "suggest"
    known = stack.post("/issues", {"project": track, "title": "Order totals reject negative amounts", "status": "todo"})

    # the hub's own look: wording that repeats an open issue, and a label and a priority from what the text says
    again = filed("Order totals reject negative amounts too")
    s1 = again["suggestion"]
    assert s1["by"] == "hiveswarm" and s1["action"] == "duplicate" and s1["duplicate_of"] == known["key"] and known["key"] in s1["note"]
    crash = filed("Crash when the config file is missing", description="Traceback on start without config.toml.")
    s2 = crash["suggestion"]
    assert (s2["action"], s2["priority"], s2["labels"], s2["duplicate_of"]) == ("accept", 2, ["bug"], None)
    typo = filed("Typo in the README heading")
    assert typo["suggestion"]["priority"] == 4 and typo["suggestion"]["labels"] == ["docs", "chore"]
    assert all(_issue(stack, i["key"])["status"] == "triage" for i in (again, crash, typo)), "a suggestion decides nothing"

    # one call carries a suggestion out
    done = stack.post(f"/issues/{crash['key']}/suggestion/apply", {})
    assert (done["status"], done["priority"], done["labels"]) == ("backlog", 2, ["bug"])
    dup = stack.post(f"/issues/{again['key']}/suggestion/apply", {})
    assert dup["status"] == "duplicate" and dup["duplicate_of"] == known["id"]

    # the lead's suggestion replaces the hub's, shows in the activity, and still decides nothing
    said = stack.post(f"/issues/{typo['key']}/suggest", {"action": "decline", "note": "The heading is spelled that way on purpose.", "actor": "lead"})
    assert said["status"] == "triage" and said["suggestion"]["by"] == "lead" and said["suggestion"]["action"] == "decline"
    assert any(e["kind"] == "suggested" and e["actor"] == "lead" for e in said["events"])
    assert stack.http.post(f"/issues/{typo['key']}/suggest", json={"action": "duplicate"}).status_code == 400
    assert stack.http.post(f"/issues/{typo['key']}/suggest", json={"action": "merge"}).status_code == 400
    assert stack.http.post(f"/issues/{known['key']}/suggest", json={"action": "accept"}).status_code == 409, "only what is in triage"
    gone = stack.post(f"/issues/{typo['key']}/suggestion/apply", {})
    assert gone["status"] == "canceled" and any("Declined: The heading is spelled that way on purpose." in (e["body"] or "") for e in gone["events"])

    # a project can let its lead decide, or have no first pass at all
    assert stack.post(f"/projects/{track}/triage_pass", {"mode": "decide"})["mode"] == "decide"
    assert tomllib.loads((stack.home / "config.toml").read_text())["projects"][track]["triage"] == {"first_pass": "decide"}
    auto = filed("Retry helper hides the last error")
    decided = stack.post(f"/issues/{auto['key']}/suggest", {"action": "accept", "priority": "high", "labels": ["bug"], "note": "Real.", "actor": "lead"})
    assert decided["applied"] is True and decided["status"] == "backlog" and decided["priority"] == 2
    mine = filed("Something only a person should judge")
    kept = stack.post(f"/issues/{mine['key']}/suggest", {"action": "accept", "priority": "low"})
    assert kept["status"] == "triage", "your own suggestion is a note to yourself, not a decision"
    assert stack.post(f"/projects/{track}/triage_pass", {"mode": "off"})["mode"] == "off"
    assert filed("Nobody looks at this first")["suggestion"] is None
    assert stack.http.post(f"/projects/{track}/triage_pass", json={"mode": "sometimes"}).status_code == 400
    stack.post(f"/projects/{track}/triage_pass", {"mode": "suggest"})

    # with a lead running, the tracker asks it to make the pass: one brief for everything new
    lead = stack.post("/leads", {"project": track})["id"]
    try:
        a = filed("Pagination skips the last page")
        b = filed("Search ignores accents")
        briefs = stack.wait_for(lambda: [x for x in stack.get(f"/projects/{track}/briefs")["briefs"] if x["created_by"] == "tracker"], 40,
                                "the tracker to ask the lead for a first pass")
        text = briefs[0]["text"]
        assert a["key"] in text and b["key"] in text and "hm_triage_suggest" in text and "the human decides" in text
        assert _issue(stack, a["key"])["suggestion"]["asked"], "it is asked once"
        time.sleep(7)
        assert len([x for x in stack.get(f"/projects/{track}/briefs")["briefs"] if x["created_by"] == "tracker"]) == len(briefs)
    finally:
        stack.post(f"/tasks/{lead}/cancel")


def test_a_session_that_needs_you_is_in_the_inbox(stack, track):
    stack.post("/notifications/mark", {"action": "archive"})
    tid = stack.post("/sessions", {"project": "track", "spec": "Session test: improve add.py", "permission_mode": "auto", "origin": "test"})["id"]
    stack.wait_for(lambda: (stack.session(tid).get("attention") or {}).get("kind") == "permission", 60, "the permission request")
    item = next(n for n in _inbox(stack, "priority") if n["kind"] == "attention")
    assert item["task_id"] == tid and "asks for approval" in item["title"] and item["issue"], "a session is a run of an issue too"
    stack.post(f"/sessions/{tid}/answer", {"choice": "deny"})
    stack.wait_for(lambda: (stack.session(tid).get("attention") or {}).get("kind") == "question", 60, "the question")
    att = [n for n in _inbox(stack, "priority") if n["kind"] == "attention"]
    assert len(att) == 1 and "asks a question" in att[0]["title"], "one line per session, not one per event"
    stack.post(f"/tasks/{tid}/cancel")
    stack.wait_for(lambda: not [n for n in _inbox(stack, "priority") if n["kind"] == "attention"], 20, "the inbox to let go of a session that ended")


def test_agents_use_the_tracker_through_mcp(stack, track):
    async def lead(s):
        names = {t.name for t in (await s.list_tools()).tools}
        assert {"hm_issue_create", "hm_delegate", "hm_ready", "hm_claim", "hm_comment", "hm_link", "hm_triage", "hm_goal_create", "hm_wave_create",
                "hm_page_write", "hm_mail", "hm_mail_read", "hm_reviews", "hm_specialists", "hm_staffing", "hm_add_tasks", "hm_merge"} <= names, names
        import json
        a = json.loads(_text(await s.call_tool("hm_issue_create", {"project": "track", "title": "Receipt formatter", "description": "Format a receipt.",
                                                                 "priority": "high", "acceptance": "python3 -c 'import add'"})))
        b = json.loads(_text(await s.call_tool("hm_issue_create", {"project": "track", "title": "Receipt endpoint", "blocked_by": [a["key"]]})))
        assert a["status"] == "todo" and b["blocked_by"] == [a["key"]]
        ready = _text(await s.call_tool("hm_ready", {"project": "track"}))
        assert a["key"] in ready and b["key"] not in ready
        run = json.loads(_text(await s.call_tool("hm_delegate", {"key": a["key"], "note": "Use add.py."})))
        assert run["ok"] and run["kind"] == "task"
        full = json.loads(_text(await s.call_tool("hm_issue", {"key": a["key"]})))
        assert full["runs"][0]["id"] == run["run"] and full["acceptance"]
        await s.call_tool("hm_comment", {"key": a["key"], "body": "Delegated to the router's pick."})
        await s.call_tool("hm_mail", {"to": "you", "subject": "Receipts are planned", "project": "track", "issue": a["key"]})
        waited = json.loads(_text(await s.call_tool("hm_wait", {"task_ids": [run["run"]], "timeout_seconds": 60})))
        assert waited["mail"][0]["subject"] == "Hold the endpoint", "mail for the lead arrives when it waits"
        again = json.loads(_text(await s.call_tool("hm_wait", {"task_ids": [run["run"]], "timeout_seconds": 90})))
        assert "mail" not in again and again["tasks"][run["run"]]["state"] in ("done", "running", "verifying", "claimed", "assigned", "classified", "pending")
        return a["key"], b["key"], run["run"]

    a_key, b_key, run_id = asyncio.run(_with_mcp(_mcp_env(stack, None, HIVESWARM_ORIGIN="lead test"), lead))
    assert _issue(stack, a_key)["created_by"] == "lead" and any(e["actor"] == "lead" and e["kind"] == "comment" for e in _issue(stack, a_key)["events"])
    assert stack.get("/mail", box="you", unread="true")["mail"][0]["sender"] == "lead:track"
    stack.wait_for(lambda: stack.state(run_id) == "done", 90, "the delegated run")

    async def worker(s):
        import json
        names = {t.name for t in (await s.list_tools()).tools}
        assert {"hm_issues", "hm_issue", "hm_issue_create", "hm_comment", "hm_claim", "hm_ready", "hm_mail", "hm_page_write"} <= names
        assert not names & {"hm_add_tasks", "hm_merge", "hm_delegate", "hm_new_session", "hm_triage", "hm_triage_suggest", "hm_cancel", "hm_send", "hm_staffing"}, names
        filed = json.loads(_text(await s.call_tool("hm_issue_create", {"project": "", "title": "The formatter needs a locale", "status": "done"})))
        assert filed["status"] == "triage" and filed["project"] == "track", "an agent at work proposes; it cannot skip triage"
        await s.call_tool("hm_comment", {"key": a_key, "body": "Used the stdlib; no new dependency."})
        return filed["key"]

    filed = asyncio.run(_with_mcp(_mcp_env(stack, "worker", HIVESWARM_TASK=run_id, HIVESWARM_PROJECT="track"), worker))
    agent = stack.task(run_id)["attempts"][-1]["agent"]
    assert _issue(stack, filed)["created_by"] == agent, "an agent at work signs with its own name"
    assert any(e["actor"] == agent and "stdlib" in (e["body"] or "") for e in _issue(stack, a_key)["events"])

    async def chat(s):
        import json
        names = {t.name for t in (await s.list_tools()).tools}
        assert "hm_issue_create" in names and "hm_triage" in names and "hm_delegate" not in names and "hm_merge" not in names
        made = json.loads(_text(await s.call_tool("hm_issue_create", {"project": "track", "title": "Tidy the README"})))
        assert made["status"] == "backlog", "what the chat agent files for you goes to the backlog"
        assert filed in _text(await s.call_tool("hm_triage_list", {"project": "track"}))
        first = json.loads(_text(await s.call_tool("hm_triage_suggest", {"key": filed, "action": "accept", "priority": "low", "labels": ["chore"], "note": "Small."})))
        assert first["status"] == "triage" and not first["applied"] and first["suggested"] == {"action": "accept", "priority": 4, "labels": ["chore"], "note": "Small."}
        assert json.loads(_text(await s.call_tool("hm_triage", {"key": filed, "action": "accept", "status": "todo"})))["status"] == "todo"

    asyncio.run(_with_mcp(_mcp_env(stack, "chat"), chat))
    assert _issue(stack, filed)["owner"] == "you"
    time.sleep(0.2)
    stack.post(f"/tasks/{run_id}/cancel")


def test_removing_a_project_removes_its_tracker(stack):
    repo = make_repo(stack.home / "repos" / "gone")
    stack.post("/projects", {"name": "gone", "repo_path": str(repo)})
    made = stack.post("/issues", {"project": "gone", "title": "Soon gone"})
    assert made["key"] == "GON-1"
    stack.post("/goals", {"project": "gone", "name": "G"})
    stack.http.delete("/projects/gone")
    assert stack.http.get("/issues/GON-1").status_code == 404
    assert stack.get("/goals", project="gone")["goals"] == [] and "gone" not in stack.get("/work/counts")["projects"]


def test_the_cli_reads_the_tracker_the_catalog_and_connections(stack):
    import subprocess

    def hm(*argv: str) -> str:
        r = subprocess.run([sys.executable, "-m", "hiveswarm.cli", *argv], env=stack.env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout

    repo = make_repo(stack.home / "repos" / "cliproj")
    stack.post("/projects", {"name": "cliproj", "repo_path": str(repo)})
    try:
        assert "no issues in cliproj" in hm("issues", "cliproj")
        a = stack.post("/issues", {"project": "cliproj", "title": "Print me", "priority": 2, "labels": ["cli"], "description": "A body.", "acceptance": "It prints."})
        b = stack.post("/issues", {"project": "cliproj", "title": "Comes first"})
        stack.post(f"/issues/{a['key']}/link", {"to": b["key"], "kind": "blocked_by"})
        stack.post(f"/issues/{a['key']}/comment", {"body": "Said from a test."})
        listed = hm("issues", "cliproj")
        assert a["key"] in listed and "Print me" in listed and "high" in listed and "#cli" in listed and "blocked" in listed
        one = hm("issues", a["key"])
        assert "Print me" in one and f"blocked by: {b['key']}" in one and "A body." in one and "acceptance: It prints." in one and "Said from a test." in one
        stack.http.patch(f"/issues/{b['key']}", json={"status": "done"}).raise_for_status()
        assert b["key"] not in hm("issues", "cliproj") and b["key"] in hm("issues", "cliproj", "--all")
        cat = hm("catalog")
        assert "core" in cat and "security-testing" in cat and "needs targets and your approval" in cat
        assert "core/" in hm("catalog", "list", "core")
        assert "core" in hm("catalog", "on", "core")
        assert any(line.startswith("on  core") for line in hm("catalog").splitlines())
        hm("catalog", "off", "core")
        conn = hm("connections")
        assert "Harnesses" in conn and "claude_code" in conn and "codex" in conn
    finally:
        stack.http.post("/catalog/packs/core", json={"enabled": False})
        stack.http.delete("/projects/cliproj")


def test_a_database_from_before_the_tracker_is_upgraded_in_place(tmp_path):
    """A hub that ran 0.4: its tasks table has no issue, merge or specialist columns, and a merge is a line in a log."""
    import json
    import sqlite3
    import subprocess

    home = tmp_path / "old"
    (home / "db").mkdir(parents=True)
    dbp = home / "db" / "hiveswarm.db"
    (home / "config.toml").write_text(f'[paths]\ndb = "{dbp}"\nprojects_root = "{home / "repos"}"\n\n'
                                      f'[projects.legacy]\nrepo_path = "{home / "repos" / "legacy"}"\n')
    c = sqlite3.connect(dbp)
    c.executescript("""
        CREATE TABLE tasks (id TEXT PRIMARY KEY, project TEXT NOT NULL, spec TEXT NOT NULL, acceptance TEXT, repo_path TEXT NOT NULL,
          base_ref TEXT NOT NULL, worktree TEXT, state TEXT NOT NULL DEFAULT 'pending', claimed_by TEXT, lease_expires INTEGER,
          attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3, vault_refs TEXT, created_at INTEGER NOT NULL,
          updated_at INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'task', session TEXT, preferred_agent TEXT, flags TEXT);
        CREATE TABLE attempts (id TEXT PRIMARY KEY, task_id TEXT NOT NULL, agent TEXT NOT NULL, model TEXT, started_at INTEGER NOT NULL,
          ended_at INTEGER, outcome TEXT, tokens_in INTEGER, tokens_out INTEGER, usd_cost REAL, quota_units REAL, wall_seconds REAL,
          verifier_log TEXT, diff_stat TEXT, branch TEXT);
        CREATE TABLE task_logs (task_id TEXT NOT NULL, seq INTEGER NOT NULL, ts INTEGER NOT NULL, source TEXT NOT NULL, chunk TEXT NOT NULL,
          PRIMARY KEY (task_id, seq));
    """)
    for tid, merged in (("aaaa1111", True), ("bbbb2222", False)):
        c.execute("INSERT INTO tasks (id, project, spec, repo_path, base_ref, state, created_at, updated_at) "
                  "VALUES (?, 'legacy', 'Old work', '/x', 'HEAD', 'done', 100, 200)", (tid,))
        c.execute("INSERT INTO attempts (id, task_id, agent, started_at, ended_at, outcome, branch) VALUES (?, ?, 'claude_code', 100, 190, 'done', ?)",
                  ("att-" + tid, tid, "hiveswarm/" + tid))
        if merged:
            c.execute("INSERT INTO task_logs VALUES (?, 1, 200, 'daemon', ?)", (tid, f"merged hiveswarm/{tid} into main"))
    c.commit()
    c.close()
    code = ("import json; from hiveswarm import db, tracker; db.migrate(); db.migrate(); "
            "made = tracker.create('legacy', 'First issue after the upgrade'); "
            "print(json.dumps({'merged': {r['id']: r['merged_at'] for r in db.all_('SELECT id, merged_at FROM tasks')}, "
            "'reviews': tracker.reviews(), 'count': tracker.counts()['reviews'], 'key': made['key'], "
            "'tables': [r['name'] for r in db.all_(\"SELECT name FROM sqlite_master WHERE type IN ('table', 'index')\")]}))")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HIVESWARM_", "HIVEMIND_"))}
    env.update(HIVESWARM_HOME=str(home), HIVESWARM_CONFIG=str(home / "config.toml"), PYTHONPATH=str(Path(__file__).resolve().parent.parent / "src"))
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["merged"] == {"aaaa1111": 200, "bbbb2222": None}, "a merge from before 0.5 is carried over from the task's log"
    assert out["reviews"] == [] and out["count"] == 0, "work from before the tracker does not flood Reviews"
    assert out["key"] == "LEG-1" and {"issues", "goals", "waves", "pages", "mail", "notifications", "staffing_requests", "idx_tasks_issue"} <= set(out["tables"])
