"""Budgets: how many turns and how many tokens a run may use before it stops and asks you."""
from __future__ import annotations

import json
import re

import pytest

from conftest import make_repo, needs_tmux


def _attention(stack, tid):
    return (stack.session(tid).get("attention") or {}).get("kind")


def test_where_a_budget_comes_from():
    from hiveswarm import budgets
    from hiveswarm.config import Config
    assert budgets.clean({"turns": 20, "tokens": "2000000"}) == {"turns": 20, "tokens": 2000000}
    assert budgets.clean({"max_turns": 8}) == {"turns": 8}
    assert budgets.clean({}) is None and budgets.clean({"turns": 0, "tokens": ""}) is None and budgets.clean(None) is None
    for bad in ({"turns": -1}, {"tokens": 5}, {"turns": "many"}, "nonsense", [1]):
        with pytest.raises(budgets.BudgetError):
            budgets.clean(bad)

    cfg = Config({"budget": {"turns": 50, "tokens": 5_000_000}, "projects": {"demo": {"budget": {"turns": 30}}, "bare": {}}})
    b = budgets.resolve(cfg, "demo")
    assert (b["turns"], b["tokens"]) == (30, 5_000_000)
    assert b["from"] == {"turns": "project demo", "tokens": "the hub"}
    assert budgets.resolve(cfg, "bare")["turns"] == 50
    assert budgets.resolve(Config({}), "demo") is None, "nothing configured: no budget"

    yours = budgets.resolve(cfg, "demo", explicit={"turns": 200})
    assert yours["turns"] == 200 and yours["from"]["turns"] == "this run", "a budget you give with a run replaces the configured one"
    theirs = budgets.resolve(cfg, "demo", explicit=json.dumps({"turns": 200, "tokens": 1_000_000, "tighten": True}))
    assert (theirs["turns"], theirs["tokens"]) == (30, 1_000_000), "an agent's budget can only make it smaller"
    assert theirs["from"] == {"turns": "project demo", "tokens": "this run"}

    packed = budgets.resolve(cfg, "demo", specialist="security-testing/mapper")
    assert packed["turns"] == 40 and packed["from"]["turns"] == "the security-testing pack", packed

    assert budgets.over({"turns": 3}, 2, 0) is None
    assert budgets.over({"turns": 3}, 3, 0) == "reached its budget of 3 turns"
    assert "2.5M tokens" in budgets.over({"tokens": 2_500_000}, 0, 2_600_000)
    assert budgets.over(None, 99, 10**9) is None
    assert budgets.say({"turns": 40, "tokens": 2_000_000}) == "40 turns and 2M tokens"


def test_one_model_call_is_counted_once():
    from hiveswarm.workers.adapters import TokenCount, claude_parser
    usage = {"input_tokens": 100, "cache_read_input_tokens": 600, "cache_creation_input_tokens": 100, "output_tokens": 200}
    c = TokenCount()
    assert c.add({"id": "msg_1", "usage": usage}) == 1000
    assert c.add({"id": "msg_1", "usage": usage}) == 0, "the second content block of the same call"
    assert c.add({"id": "msg_1", "usage": {**usage, "output_tokens": 300}}) == 100, "its output grew"
    assert c.add({"id": "msg_2", "usage": usage}) == 1000 and c.total == 2100
    assert c.add({"usage": None}) == 0 and c.add("text") == 0
    meta: dict = {}
    parse = claude_parser(meta)
    for mid in ("a", "a", "b"):
        parse(json.dumps({"type": "assistant", "message": {"id": mid, "usage": usage, "content": [{"type": "text", "text": "hi"}]}}))
    assert meta["live_tokens"] == 2000
    parse(json.dumps({"type": "result", "subtype": "error_max_turns", "num_turns": 7, "usage": usage}))
    assert meta["max_turns_hit"] == 7


def test_a_headless_task_stops_at_its_turn_budget_and_is_not_retried(stack):
    r = stack.post("/tasks", {"project": "demo", "spec": "Budget test: add a docstring to add()", "agent": "claude_code", "origin": "test",
                              "acceptance": "python3 -c 'import add'", "budget": {"turns": 2}})
    tid = r["id"]
    stack.wait_for(lambda: stack.state(tid) in ("failed", "done"), 90, "the task to stop at its budget")
    d = stack.task(tid)
    assert d["task"]["state"] == "failed", stack.log_text(tid)[-1500:]
    assert len(d["attempts"]) == 1 and d["attempts"][0]["outcome"] == "budget", d["attempts"]
    log = stack.log_text(tid)
    assert "budget: 2 turns (turns from this run)" in log, log[-1500:]
    assert "reached its budget of 2 turns" in log and "Not retried" in log
    issue = stack.get(f"/issues/{r['issue']}")
    assert issue["status"] == "todo"
    assert any("stopped at its budget" in (e.get("body") or "") for e in issue["events"]), issue["events"]
    assert any("stopped at its budget" in n["title"] for n in stack.get("/notifications")["items"])

    resp = stack.http.post(f"/tasks/{tid}/retry", json={"budget": {"turns": "plenty"}})
    assert resp.status_code == 400
    assert stack.post(f"/tasks/{tid}/retry", {"budget": {"turns": 50}})["ok"]
    stack.wait_for(lambda: stack.state(tid) in ("failed", "done"), 90, "the retry with a larger budget")
    assert stack.state(tid) == "done", stack.log_text(tid)[-1500:]
    assert "budget: 50 turns" in stack.log_text(tid)


def test_a_headless_task_stops_at_its_token_budget(stack):
    r = stack.post("/tasks", {"project": "demo", "spec": "[long] Budget test: read add.py many times", "agent": "claude_code",
                              "origin": "test", "acceptance": "python3 -c 'import add'", "budget": {"tokens": 3000}})
    tid = r["id"]
    stack.wait_for(lambda: stack.state(tid) in ("failed", "done"), 90, "the task to stop at its token budget")
    d = stack.task(tid)
    assert d["task"]["state"] == "failed" and d["attempts"][-1]["outcome"] == "budget", stack.log_text(tid)[-1500:]
    assert len(d["attempts"]) == 1
    assert "reached its budget of 3k tokens" in stack.log_text(tid)
    assert (d["attempts"][-1]["tokens_in"] or 0) >= 3000, d["attempts"][-1]


def test_a_project_and_the_hub_can_set_the_budget(stack):
    assert stack.http.post("/projects/demo/settings", json={"budget": {"turns": -4}}).status_code == 400
    s = stack.post("/projects/demo/settings", {"budget": {"turns": 2}})
    assert s["budget"] == {"turns": 2}
    try:
        r = stack.post("/tasks", {"project": "demo", "spec": "Budget test: a project budget", "agent": "claude_code", "origin": "test",
                                  "acceptance": "python3 -c 'import add'"})
        stack.wait_for(lambda: stack.state(r["id"]) in ("failed", "done"), 90, "the task to stop at the project's budget")
        assert stack.state(r["id"]) == "failed"
        assert "budget: 2 turns (turns from project demo)" in stack.log_text(r["id"])
        # a lead may give a run less than that, not more
        r2 = stack.post("/tasks", {"project": "demo", "spec": "Budget test: a lead asks for more", "agent": "claude_code", "origin": "lead",
                                   "acceptance": "python3 -c 'import add'", "budget": {"turns": 500, "tokens": 9_000_000}})
        stack.wait_for(lambda: stack.state(r2["id"]) in ("failed", "done"), 90, "the lead's task")
        assert "budget: 2 turns and 9M tokens" in stack.log_text(r2["id"]), stack.log_text(r2["id"])[-1200:]
    finally:
        assert stack.post("/projects/demo/settings", {"budget": {}})["budget"] == {}
    g = stack.post("/settings", {"budget": {"tokens": 4_000_000}})
    assert g["budget"] == {"tokens": 4_000_000}
    assert stack.get("/projects/demo/settings")["budget_default"] == {"tokens": 4_000_000}
    assert stack.post("/settings", {"budget": {}})["budget"] == {}


def test_the_budget_from_a_shell(stack):
    import subprocess
    import sys

    def hm(*argv):
        r = subprocess.run([sys.executable, "-m", "hiveswarm.cli", *argv], env=stack.env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout
    try:
        assert "each run: none" in hm("budget")
        assert "each run: 40 turns and 2M tokens" in hm("budget", "--turns", "40", "--tokens", "2M")
        assert "demo: 500k tokens   (the hub's: 40 turns and 2M tokens)" in hm("budget", "--project", "demo", "--tokens", "500k")
        out = hm("budget")
        assert "each run: 40 turns and 2M tokens" in out and "demo: 500k tokens" in out
        assert "each run: 2M tokens" in hm("budget", "--turns", "0")
        tid = hm("add", "demo", "Budget test: from the shell", "--acceptance", "python3 -c 'import add'", "--turns", "30").strip()
        assert json.loads(stack.task(tid)["task"]["budget"]) == {"turns": 30}
        stack.post(f"/tasks/{tid}/cancel")
    finally:
        stack.post("/projects/demo/settings", {"budget": {}})
        stack.post("/settings", {"budget": {}})


@needs_tmux
def test_a_session_at_its_budget_waits_for_you(stack):
    r = stack.post("/sessions", {"project": "demo", "spec": "[straight] Budget session", "permission_mode": "auto", "origin": "test",
                                 "budget": {"turns": 2}})
    tid = r["id"]
    try:
        stack.wait_for(lambda: _attention(stack, tid) == "input", 60, "the first turn to end")
        s = stack.session(tid)
        assert s["budget"]["turns"] == 2 and s["turns"] == 1 and not s.get("over_budget")
        stack.wait_for(lambda: stack.session(tid).get("tokens", 0) >= 3000, 30, "the worker to report the tokens of the first turn")
        stack.post(f"/sessions/{tid}/send", {"text": "go on", "by": "lead"})
        stack.wait_for(lambda: _attention(stack, tid) == "budget", 60, "the session to reach its budget")
        s = stack.session(tid)
        assert s["over_budget"] == "reached its budget of 2 turns" and "Give it more" in s["attention"]["summary"]
        assert "budget: it has reached its budget of 2 turns" in stack.log_text(tid)
        assert any(i["id"] == tid and i["attention"]["kind"] == "budget" for i in stack.get("/inbox")["items"])

        # nobody but you sends it on, approves for it or hands it over
        for path, body in ((f"/sessions/{tid}/send", {"text": "one more", "by": "lead"}),
                           (f"/sessions/{tid}/answer", {"choice": "text", "text": "carry on", "by": "chat"}),
                           (f"/sessions/{tid}/continue", {"agent": "codex", "by": "lead"})):
            resp = stack.http.post(path, json=body)
            assert resp.status_code == 409 and "only the human" in resp.json()["detail"], (path, resp.text)

        # you can; and what it then asks comes to you, even what would be approved for you otherwise
        stack.post(f"/sessions/{tid}/send", {"text": "ask: ls"})
        stack.wait_for(lambda: _attention(stack, tid) == "permission", 60, "a low-risk action to ask you")
        assert stack.session(tid)["attention"]["risk"] == "low"
        assert stack.http.post(f"/sessions/{tid}/answer", json={"choice": "approve", "by": "lead"}).status_code == 409
        stack.post(f"/sessions/{tid}/answer", {"choice": "approve"})
        stack.wait_for(lambda: _attention(stack, tid) == "budget", 60, "the turn to end, still at its budget")
        assert stack.session(tid)["turns"] == 3

        out = stack.post(f"/sessions/{tid}/budget", {"add_turns": 5})
        assert out["budget"]["turns"] == 8 and out["over_budget"] is None
        s = stack.session(tid)
        assert s["attention"]["kind"] == "input" and not s.get("over_budget") and s["budget"]["from"] == {"turns": "you"}
        stack.post(f"/sessions/{tid}/send", {"text": "thanks", "by": "lead"})
        stack.wait_for(lambda: stack.session(tid)["turns"] == 4 and _attention(stack, tid) == "input", 60, "the lead to send it on again")

        # a token budget stops the turn it is in
        used = stack.session(tid)["tokens"]
        assert used >= 5000, used
        stack.post(f"/sessions/{tid}/budget", {"tokens": used + 4000})
        stack.post(f"/sessions/{tid}/send", {"text": "work: 40"})
        stack.wait_for(lambda: "tokens" in (stack.session(tid).get("over_budget") or ""), 60, "the token budget to run out mid-turn")
        d = stack.get(f"/sessions/{tid}")
        assert any(c["kind"] == "keys" and "Escape" in c["payload"] for c in d["commands"]), d["commands"]
        assert d["session"]["attention"]["kind"] == "budget"
        assert stack.http.post(f"/sessions/{tid}/budget", json={"tokens": 12}).status_code == 400
        assert stack.post(f"/sessions/{tid}/budget", {"tokens": 0, "turns": 0})["budget"] is None, "0 takes a limit away"
        assert not stack.session(tid).get("over_budget")
    finally:
        stack.post(f"/tasks/{tid}/cancel")


@needs_tmux
def test_a_shell_has_no_budget(stack):
    """Budgets are for agents at work on a run: a shell, a chat agent and a lead are not held to one."""
    from hiveswarm import machine
    stack.post("/settings", {"budget": {"turns": 1}})
    sid = stack.post("/shells", {"host": machine.name()})["id"]
    try:
        stack.wait_for(lambda: stack.session(sid).get("tmux"), 40, "the shell to open")
        s = stack.session(sid)
        assert not s.get("budget") and not s.get("over_budget"), s
        assert "budget:" not in stack.log_text(sid)
        assert stack.http.post(f"/sessions/{sid}/budget", json={"add_turns": 3}).status_code == 400
    finally:
        stack.post(f"/shells/{sid}/close")
        stack.post("/settings", {"budget": {}})


@needs_tmux
@pytest.mark.e2e
def test_budgets_in_the_app(stack, page):
    repo = make_repo(stack.home / "repos" / "thrift")
    stack.post("/projects", {"name": "thrift", "repo_path": str(repo)})
    try:
        # the hub's budget and a project's own, on the Control tab
        page.goto(page.base + "/control", wait_until="load")
        hub = page.locator("[data-budget-setting]")
        hub.wait_for(timeout=15000)
        hub.locator("[data-budget-turns]").fill("90")
        hub.locator("[data-budget-turns]").press("Enter")
        stack.wait_for(lambda: stack.get("/settings")["budget"] == {"turns": 90}, 10, "the hub's budget to be saved")
        page.locator("[data-project-settings=thrift]").click()
        dialog = page.locator("[data-project-dialog=thrift]")
        own = dialog.locator("[data-project-budget]")
        own.wait_for(timeout=10000)
        assert own.locator("[data-budget-turns]").get_attribute("placeholder") == "90", "an empty field shows what applies instead"
        own.locator("[data-budget-turns]").fill("1")
        own.locator("[data-budget-tokens]").fill("3M")
        own.locator("[data-budget-tokens]").blur()
        stack.wait_for(lambda: stack.get("/projects/thrift/settings")["budget"] == {"turns": 1, "tokens": 3_000_000}, 10, "the project's budget")
        page.keyboard.press("Escape")

        # a run started from its issue can carry its own
        issue = stack.post("/issues", {"project": "thrift", "title": "Budget from the dialog", "status": "todo"})
        page.goto(page.base + f"/work/issue/{issue['key']}", wait_until="load")
        page.locator("[data-start-work]").click()
        start = page.locator("[data-start-run]")
        start.wait_for(timeout=10000)
        assert start.locator("[data-budget-turns]").get_attribute("placeholder") == "1"
        assert "the usual 1 turns and 3M tokens" in start.locator("[data-run-budget]").inner_text()
        start.locator("[data-budget-turns]").fill("7")
        start.locator("[data-start-run-submit]").click()
        run = stack.wait_for(lambda: (stack.get(f"/issues/{issue['key']}").get("run_list") or [None])[0], 15, "the run to start")
        assert json.loads(stack.task(run["id"])["task"]["budget"]) == {"turns": 7}
        stack.post(f"/tasks/{run['id']}/cancel")

        # a session at its budget says so on its tile, and you give it more there
        sid = stack.post("/sessions", {"project": "thrift", "spec": "[straight] Budget on a tile", "permission_mode": "auto", "origin": "test"})["id"]
        stack.wait_for(lambda: _attention(stack, sid) == "budget", 60, "the session to reach the project's budget")
        page.goto(page.base + "/p/thrift", wait_until="load")
        a = page.locator(f"[data-tile='{sid}']")
        panel = a.locator("[data-attention=budget]")
        panel.wait_for(timeout=20000)
        text = panel.inner_text()
        assert "Budget reached" in text and "reached its budget of 1 turn." in text and "no agent can send it on" in text
        assert panel.get_attribute("data-attention") == "budget" and panel.locator("[data-budget-panel=turns]").count() == 1
        assert panel.locator("[data-budget-more]").input_value() == "1"
        panel.locator("[data-budget-more]").fill("4")
        panel.locator("[data-budget-give]").click()
        stack.wait_for(lambda: (stack.session(sid).get("budget") or {}).get("turns") == 5 and not stack.session(sid).get("over_budget"), 15, "the budget to be raised")
        panel.wait_for(state="detached", timeout=10000)
        a.locator("button[aria-label=details]").click()
        detail = page.locator(f"[data-detail='{sid}']")
        row = detail.locator("[data-budget-row]")
        row.wait_for(timeout=10000)
        assert re.fullmatch(r"1 of 5 turns · \d+k of 3M tokens", row.inner_text()), row.inner_text()
        assert not page.errors
    finally:
        for t in stack.get("/tasks", project="thrift"):
            stack.post(f"/tasks/{t['id']}/cancel")
        stack.http.delete("/projects/thrift")
        stack.post("/settings", {"budget": {}})
