"""Regenerate docs/screenshots against the fake swarm (no model calls, no sign-ins).

    .venv/bin/python tests/screenshots.py            # writes docs/screenshots/*.png

Needs tmux, Playwright with Chromium (`playwright install chromium`, or HIVESWARM_E2E_CHROMIUM=/path/to/chrome),
and `hiveswarm-mcp` on PATH (it is, inside the project's virtualenv) for the chat agent and the lead.

It drives the app the way a person does: the window opens on the Home chat, the chat agent starts a project and the
view follows it, a busy project's workspace tiles its agents, the Work tab shows the tracker the agents work from,
and the Control tab holds the rest.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import Stack, free_port  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"


WIDTH, HEIGHT, SCALE = 1600, 960, 1.25


def attention(stack: Stack, tid: str) -> str | None:
    return (stack.session(tid).get("attention") or {}).get("kind")


def open_window(play, exe: str | None):
    """A window whose page is WIDTH x HEIGHT at a real device scale factor. Playwright's own `device_scale_factor`
    is an emulation under which Chromium reports device-pixel sizes in CSS pixels, and the terminals' WebGL canvases
    then come out the wrong size; a scale factor the browser itself was started with does not have that problem."""
    args = [f"--force-device-scale-factor={SCALE}", f"--window-size={WIDTH},{HEIGHT}"]
    browser = play.chromium.launch(executable_path=exe, args=args) if exe else play.chromium.launch(args=args)
    ctx = browser.new_context(no_viewport=True, color_scheme="dark")
    pg = ctx.new_page()
    pg.goto("about:blank")
    cdp = ctx.new_cdp_session(pg)
    win = cdp.send("Browser.getWindowForTarget")["windowId"]
    for _ in range(8):
        w, h = pg.evaluate("[innerWidth, innerHeight]")
        if (w, h) == (WIDTH, HEIGHT):
            break
        b = cdp.send("Browser.getWindowBounds", {"windowId": win})["bounds"]
        cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"width": b["width"] + WIDTH - w, "height": b["height"] + HEIGHT - h}})
        pg.wait_for_timeout(300)
    return browser, pg


def chat_terminal(pg, workspace: str) -> str:
    """Wait until the chat agent's terminal of this workspace is on the page (not the one of the workspace the page
    is just leaving) and has had a moment to connect and draw. Returns the chat agent's id."""
    tile = pg.locator(f"[data-workspace='{workspace}'] [data-tile][data-role=chat]")
    tile.locator("[data-term=attach] .xterm-screen").wait_for(timeout=40000)
    pg.wait_for_timeout(2500)
    return tile.get_attribute("data-tile")


def screen(stack: Stack, tid: str) -> str:
    """What an agent's terminal shows, read from tmux (the page draws it on a canvas)."""
    cid = stack.post(f"/sessions/{tid}/send", {"screen": True, "lines": 60})["command_id"]
    for _ in range(40):
        c = stack.get(f"/sessions/commands/{cid}")
        if c.get("done_at"):
            return c.get("result") or ""
        time.sleep(0.25)
    return ""


def ask(stack: Stack, pg, tid: str, text: str) -> None:
    """Type a line into the chat agent's terminal and wait for its answer."""
    pg.keyboard.type(text)
    pg.keyboard.press("Enter")
    stack.wait_for(lambda: f"You said: {text}" in screen(stack, tid), 60, "the chat agent's answer")


def serve_registry(root: Path, port: int):
    """A stand-in for the ACP registry on localhost: three entries with the names, versions and licenses the public
    registry listed for them when this was written, and an archive of the suite's fake agent as the binary."""
    import functools
    import hashlib
    import http.server
    import io
    import tarfile
    import threading

    from hiveswarm import registry
    root.mkdir(parents=True, exist_ok=True)
    data = (Path(__file__).resolve().parent / "fakes" / "acp-agent").read_bytes()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        info = tarfile.TarInfo("goose")
        info.size, info.mode = len(data), 0o755
        t.addfile(info, io.BytesIO(data))
    (root / "goose.tar.gz").write_bytes(buf.getvalue())
    here = (registry.platform_keys() or ["linux-x86_64"])[0]
    agents = [
        {"id": "goose", "name": "goose", "version": "1.61.1", "license": "Apache-2.0", "authors": ["Block"],
         "description": "A local, extensible, open source AI agent that automates engineering tasks",
         "distribution": {"binary": {here: {"archive": f"http://127.0.0.1:{port}/goose.tar.gz", "cmd": "./goose", "args": ["acp"],
                                            "sha256": hashlib.sha256(buf.getvalue()).hexdigest()}}}},
        {"id": "gemini", "name": "Gemini CLI", "version": "0.71.1", "license": "Apache-2.0", "authors": ["Google"],
         "description": "Google's official CLI for Gemini", "distribution": {"npx": {"package": "@google/gemini-cli@0.71.1", "args": ["--acp"]}}},
        {"id": "fast-agent", "name": "fast-agent", "version": "0.10.66", "license": "Apache 2.0", "authors": ["enquiries@fast-agent.ai"],
         "description": "Code and build agents with comprehensive multi-provider support",
         "distribution": {"uvx": {"package": "fast-agent-acp==0.10.66", "args": ["-x"]}}},
    ]
    (root / "registry.json").write_text(json.dumps({"version": "1.0.0", "agents": agents, "extensions": []}))

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a) -> None:
            pass
    from hiveswarm.workers.session_host import LoopbackHTTPServer
    server = LoopbackHTTPServer(("127.0.0.1", port), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def backdate(home: Path, goal_id: str) -> None:
    """Spread a goal's history over the last twelve days, so its progress graph has something to draw. The hub
    stamps events with the time they happened; a screenshot cannot wait twelve days."""
    import sqlite3
    c = sqlite3.connect(next(home.rglob("*.db")))
    now, day = int(time.time()), 86400
    c.execute("UPDATE goals SET created_at = ? WHERE id = ?", (now - 12 * day, goal_id))
    rows = c.execute("SELECT id FROM issues WHERE goal_id = ? ORDER BY number", (goal_id,)).fetchall()
    for n, (iid,) in enumerate(rows):
        created = now - (12 - min(n, 7)) * day + n * 3000
        c.execute("UPDATE issues SET created_at = ? WHERE id = ?", (created, iid))
        c.execute("UPDATE issue_events SET ts = ? WHERE issue_id = ? AND kind IN ('created', 'goal')", (created, iid))
        for eid, raw in c.execute("SELECT id, data FROM issue_events WHERE issue_id = ? AND kind = 'status' ORDER BY ts, rowid", (iid,)).fetchall():
            to = json.loads(raw or "{}").get("to")
            ago = {"in_progress": 9 - n, "in_review": 5 - n * 0.5, "done": 6 - n, "canceled": 3}.get(to, 1)
            c.execute("UPDATE issue_events SET ts = ? WHERE id = ?", (max(int(now - max(ago, 0.2) * day), created + 600), eid))
    c.commit()
    c.close()


def main() -> int:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="hs-shots-"))
    stack = Stack(home)
    venv_bin = Path(sys.executable).parent
    stack.env["PATH"] = f"{venv_bin}{os.pathsep}{stack.env['PATH']}"
    stack.env["FAKE_STEP"] = "0.5"
    wt = home / "worker.toml"
    wt.write_text(wt.read_text().replace("concurrency = 2", "concurrency = 8").replace("concurrency = 1", "concurrency = 3"))
    stack.start()
    shelf = serve_registry(home / "registry", stack.registry_port)
    ui_port = free_port()
    ui_log = open(home / "ui.log", "ab")
    ui = subprocess.Popen([sys.executable, "-c", f"from hiveswarm.ui_server import main; main(port={ui_port}, open_browser=False)"],
                          env=stack.env, stdout=ui_log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{ui_port}"
    live: list[str] = []
    try:
        # ── history: finished tasks on both agents (the stats, and the chips of finished work) ──
        done = []
        for i, spec in enumerate(["Add a docstring to add()", "Add type hints to add.py", "Add subtract() with a test",
                                  "Write a module docstring", "Add __all__ to add.py", "Add a multiply() with a test"]):
            r = stack.post("/tasks", {"project": "demo", "spec": spec, "acceptance": "python3 -c 'import add'",
                                      "origin": "you", "agent": ["claude_code", "codex"][i % 2]})
            done.append(r["id"])
        for tid in done:
            stack.wait_for(lambda t=tid: stack.state(t) in ("done", "failed"), 120, "history task")
        untested = stack.post("/tasks", {"project": "demo", "spec": "Tidy the imports in add.py [skip tests]", "acceptance": "python3 -c 'import add'",
                                         "origin": "you", "agent": "claude_code"})["id"]
        failing = stack.post("/tasks", {"project": "demo", "spec": "Make the tests fail on purpose", "acceptance": "false", "origin": "you"})["id"]
        stack.wait_for(lambda: stack.state(untested) == "done", 120, "the untested task")
        stack.wait_for(lambda: stack.state(failing) == "failed", 200, "the failing task")
        stack.post("/directives", {"project": "demo", "text": "Never copy code from a repository we do not have permission to copy from.",
                                   "every_tools": 8, "every_minutes": 10, "check": True, "created_by": "you"})
        stack.put("/projects/demo/plan", {"text": "## Plan\n1. divide() that raises on zero\n2. tests for both branches\n3. README section\n\nDecisions: keep add.py a single module.", "by": "lead"})

        # ── a profile, the default one: what a project the chat agent starts runs on ──
        stack.post("/profiles", {"name": "deep", "note": "Opus leads and reviews, two Opus medium lanes, Codex for tests",
                                 "lead": {"adapter": "claude_code", "model": "opus", "effort": "max"},
                                 "coders": [{"adapter": "claude_code", "model": "opus", "effort": "medium", "count": 2},
                                            {"adapter": "codex", "model": "gpt-5.5", "effort": "high", "count": 1}]})
        stack.post("/settings", {"default_profile": "deep", "chat_model": "sonnet", "budget": {"turns": 60, "tokens": 4_000_000}})

        # ── connections and the catalog: an endpoint, a declared harness, one pack turned on ──
        stack.post("/endpoints", {"name": "openrouter", "format": "openai", "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
                                  "models": {"qwen/qwen3-coder": 262144, "moonshotai/kimi-k2": 131072}, "note": "open models for the cheap lanes"})
        stack.post("/endpoints", {"name": "spark", "format": "openai", "base_url": "http://spark:8080/v1", "models": {"coder": 131072}, "note": "the local model box"})
        stack.post("/harnesses", {"name": "aider", "kind": "cli", "headless": ["aider", "--yes-always", "--no-auto-commits", "--model", "{model}", "--message", "{prompt}"],
                                  "interactive": ["aider", "--no-auto-commits", "--model", "{model}"]})
        stack.post("/catalog/packs/core", {"enabled": True, "specialists": ["planner", "architect", "code-reviewer", "tdd-guide", "e2e-runner",
                                                                           "refactor-cleaner", "performance-optimizer", "doc-updater"]})

        # ── the tracker: what the lead planned, what agents filed, a run that waits for review ──
        goal = stack.post("/goals", {"project": "demo", "name": "Arithmetic v1", "summary": "divide, power and modulo, with tests and docs",
                                     "description": "## What\nThe four missing operations, each with a test.\n\n## Out of scope\n- a CLI\n- complex numbers",
                                     "milestones": ["Design", "Build", "Docs"], "actor": "lead",
                                     "target_date": time.strftime("%Y-%m-%d", time.gmtime(time.time() + 9 * 86400))})
        stack.post("/waves", {"project": "demo", "days": 7})
        stack.post("/waves", {"project": "demo", "days": 7, "name": "Hardening"})

        def issue(**k):
            return stack.post("/issues", {"project": "demo", "actor": "lead", **k})
        first = issue(title="divide() that raises on zero", status="todo", priority="high", labels=["feature"], goal=goal["id"], wave="active",
                      description="Add `divide(a, b)` to `add.py`.\n\n- raise `ZeroDivisionError` with a clear message when `b` is 0\n- keep the module a single file",
                      acceptance="python3 -c 'import add'")
        issue(title="Tests for both branches of divide()", status="todo", priority="medium", labels=["tests"], goal=goal["id"], wave="active", blocked_by=[first["key"]])
        issue(title="Reject non-numeric input", status="backlog", priority="low", labels=["bug"], parent=first["key"])
        issue(title="README section for divide()", status="backlog", labels=["docs"], goal=goal["id"], specialist="core/doc-updater")
        issue(title="Publish to the package index", status="backlog", actor="you")
        # the goal's earlier work, so its graph has a history: finished, in progress, and one piece cut from scope
        for title, status in (("power() with a test", "done"), ("modulo() with a test", "done"), ("Type hints for the module", "done"),
                              ("A changelog entry", "in_progress"), ("Benchmark the four operations", "in_progress"), ("Complex numbers", "canceled")):
            made = issue(title=title, status="todo", goal=goal["id"], labels=["feature"])
            if status != "canceled":
                stack.http.patch(f"/issues/{made['key']}", json={"status": "in_progress", "actor": "lead"})
            if status != "in_progress":
                stack.http.patch(f"/issues/{made['key']}", json={"status": status, "actor": "lead"})
        strings = stack.post("/issues", {"project": "demo", "title": "add() silently accepts strings", "actor": "claude_code", "source": "agent", "labels": ["bug"],
                                         "description": "Found while adding type hints: `add('1', '2')` returns `'12'`."})
        stack.post("/issues", {"project": "demo", "title": "The test file has no failing case for subtract()", "actor": "codex", "source": "agent"})
        stack.post("/issues", {"project": "demo", "title": "Reject input that is not a number", "actor": "codex", "source": "agent",
                               "description": "add('1', '2') should raise instead of joining the strings."})
        stack.post(f"/issues/{strings['key']}/suggest", {"action": "accept", "priority": "high", "labels": ["bug"], "actor": "lead",
                                                         "note": "Callers pass form input straight in, so this is live."})
        stack.post(f"/issues/{first['key']}/comment", {"body": "Raise, do not return `None`: callers check with `try`.", "actor": "lead"})
        stack.post("/pages", {"project": "demo", "title": "Design: arithmetic", "goal": goal["id"], "actor": "lead",
                              "body": "# Design\n\n## Approach\nPure functions in one module.\n\n```python\ndef divide(a: float, b: float) -> float: ...\n```"})
        stack.post(f"/goals/{goal['id']}/updates", {"body": "divide() is in review; its tests are next.", "health": "on_track", "actor": "lead"})
        stack.post("/mail", {"to": "you", "sender": "lead:demo", "subject": "The design page is ready", "body": "Two open questions at the bottom.", "project": "demo"})
        stack.post("/staffing", {"project": "demo", "role": "review", "need": "A second pair of eyes on the error handling.", "asked_by": "lead"})
        stack.post("/views", {"name": "Bugs", "project": "demo", "filters": {"label": "bug"}, "starred": True})
        review = stack.post(f"/issues/{first['key']}/start", {"agent": "claude_code"})["run"]
        stack.wait_for(lambda: stack.state(review) == "done", 120, "the run that waits for review")
        backdate(home, goal["id"])

        with sync_playwright() as play:
            browser, pg = open_window(play, os.environ.get("HIVESWARM_E2E_CHROMIUM"))
            errors: list[str] = []
            pg.on("pageerror", lambda e: errors.append(str(e)))

            def shot(name: str, wait: int = 1200) -> None:
                pg.wait_for_timeout(wait)
                pg.screenshot(path=str(OUT / name))
                print("wrote", name, flush=True)

            # ── the app opens on one terminal: a fresh chat agent ──
            pg.goto(base + "/", wait_until="load")
            home_chat = chat_terminal(pg, "_home")
            ask(stack, pg, home_chat, "What can you do from here?")
            shot("01-home-chat.png", 1500)

            # ── it starts a project; the view follows it and the lead appears beside it ──
            pg.keyboard.type("start orbit: Build a small orbit calculator: period and velocity from altitude, with tests")
            pg.keyboard.press("Enter")
            pg.wait_for_url("**/p/orbit", timeout=40000)
            lead = stack.wait_for(lambda: next((x["lead"] for x in stack.get("/leads") if x["project"] == "orbit" and x["lead"]), None), 30, "orbit's lead")
            live.append(lead["id"])
            stack.wait_for(lambda: attention(stack, lead["id"]) == "question", 90, "the lead's plan question")
            shot("02-project-started.png", 2500)

            # ── a busy project: its lead asks, one agent needs an approval, others work, headless tasks stream ──
            dlead = stack.post("/leads", {"project": "demo", "message": "Add a divide() that raises on zero, with tests"})["id"]
            a = stack.post("/sessions", {"project": "demo", "spec": "Add input validation to the signup form and cover it with tests",
                                         "permission_mode": "auto", "origin": "lead"})["id"]
            b = stack.post("/sessions", {"project": "demo", "spec": "Refactor add.py into a small arithmetic module with a CLI",
                                         "permission_mode": "auto", "agent": "codex", "origin": "lead"})["id"]
            live += [dlead, a, b]
            stack.wait_for(lambda: attention(stack, a) == "permission", 60, "the agent's permission request")
            stack.wait_for(lambda: attention(stack, dlead) == "question", 90, "demo's lead to ask")
            for spec in ["Write the README section for divide()", "Add type hints to the arithmetic module"]:
                live.append(stack.post("/tasks", {"project": "demo", "spec": spec, "acceptance": "sleep 240; python3 -c 'import add'", "origin": "lead"})["id"])
            names = list(stack.get("/projects").keys())
            pg.keyboard.press(f"Control+Shift+Digit{names.index('demo') + 1}")
            pg.wait_for_url("**/p/demo", timeout=10000)
            ask(stack, pg, chat_terminal(pg, "demo"), "What is the lead waiting for?")
            shot("03-workspace.png", 3000)

            pg.locator(f"[data-tile='{b}']").click()
            pg.keyboard.press("Control+Shift+KeyZ")
            shot("04-zoom.png", 1500)
            pg.keyboard.press("Control+Shift+KeyZ")

            pg.locator(f"[data-done-chip='{done[2]}']").click()
            pg.locator(f"[data-detail='{done[2]}'] button", has_text="Diff").click()
            shot("05-details.png", 1500)
            pg.keyboard.press("Escape")

            # ── many agents: two columns of tiles, small terminals as live miniatures, the quietest as title lines ──
            for spec in ["Add a power() with a test", "Add a modulo() with a test", "Document the CLI flags", "Add a changelog entry",
                         "Add a benchmark script", "Check the edge cases of subtract()"]:
                live.append(stack.post("/tasks", {"project": "demo", "spec": spec, "acceptance": "sleep 240; python3 -c 'import add'", "origin": "lead"})["id"])
            for spec in ["Port the test suite to pytest fixtures", "Write the packaging metadata"]:
                live.append(stack.post("/sessions", {"project": "demo", "spec": spec, "permission_mode": "auto", "origin": "lead"})["id"])
            stack.wait_for(lambda: sum(1 for t in stack.get("/tasks", project="demo", limit=100) if t["state"] in ("running", "verifying")) >= 10, 90, "the swarm to fill up")
            shot("06-many-agents.png", 5000)

            # ── the sidebar, a shell of your own beside the agents, and find in a terminal ──
            pg.keyboard.press(f"Control+Shift+Digit{names.index('orbit') + 1}")
            pg.wait_for_url("**/p/orbit", timeout=10000)
            chat_terminal(pg, "orbit")
            pg.keyboard.press("Control+Shift+KeyB")
            pg.locator("[data-sidebar]").wait_for(timeout=5000)
            pg.keyboard.press("Control+Shift+KeyS")
            sh = pg.locator("[data-workspace=orbit] [data-tile][data-role=shell]")
            sh.locator("[data-term=attach] .xterm-screen").wait_for(timeout=40000)
            sid = sh.get_attribute("data-tile")
            stack.wait_for(lambda: stack.session(sid).get("tmux"), 20, "the shell to open")
            pg.wait_for_function("id => document.querySelector(`[data-tile='${id}']`)?.dataset.focused === 'true'", arg=sid, timeout=10000)
            pg.wait_for_timeout(1000)
            pg.keyboard.type("git log --oneline | head -3; echo period-ok")
            pg.keyboard.press("Enter")
            stack.wait_for(lambda: "period-ok" in screen(stack, sid), 20, "the shell to run a command")
            pg.keyboard.press("Control+Shift+KeyF")
            pg.locator(f"[data-find='{sid}']").wait_for(timeout=5000)
            pg.wait_for_function("id => document.activeElement === document.querySelector(`[data-find='${id}'] input`)", arg=sid, timeout=5000)
            pg.keyboard.type("period")
            pg.locator(f"[data-find='{sid}'] [data-find-hits]").wait_for(timeout=10000)
            shot("12-sidebar-shell-find.png", 1200)
            pg.keyboard.press("Escape")
            stack.post(f"/shells/{sid}/close")
            pg.keyboard.press("Control+Shift+KeyB")
            pg.locator("[data-sidebar]").wait_for(state="detached", timeout=5000)

            # ── the Work tab: the tracker the agents work from ──
            pg.goto(base + "/work/inbox", wait_until="load")
            pg.locator("[data-notification=attention]", has_text="asks for approval").first.click()
            pg.locator("[data-attention-card]").first.wait_for(timeout=10000)
            shot("13-work-inbox.png", 1500)
            pg.goto(base + "/work/p/demo/issues", wait_until="load")
            pg.locator("[data-issue-row]").first.wait_for(timeout=15000)
            shot("14-work-issues.png", 1200)
            pg.locator("[data-layout=board]").click()
            pg.locator("[data-issue-board]").wait_for(timeout=5000)
            shot("15-work-board.png", 1200)
            pg.locator("[data-layout=list]").click()
            pg.goto(base + "/work/p/demo/triage", wait_until="load")
            pg.locator("[data-triage-row]").first.wait_for(timeout=15000)
            pg.keyboard.press("Space")
            shot("16-work-triage.png", 1500)
            pg.keyboard.press("Escape")
            pg.goto(base + f"/work/issue/{first['key']}", wait_until="load")
            pg.locator(f"[data-issue-view='{first['key']}']").wait_for(timeout=15000)
            shot("17-work-issue.png", 1500)
            pg.goto(base + "/work/reviews", wait_until="load")
            pg.locator(f"[data-review='{review}']").click()
            pg.locator("[data-diff]").wait_for(timeout=15000)
            shot("18-work-reviews.png", 1200)
            pg.locator("[data-diff-mode=split]").click()
            pg.locator("[data-diff-view=split]").first.wait_for(timeout=5000)
            shot("26-split-diff.png", 800)
            pg.locator("[data-diff-mode=unified]").click()
            pg.goto(base + f"/work/goals/{goal['id']}", wait_until="load")
            pg.locator("[data-goal]").wait_for(timeout=15000)
            pg.locator("[data-goal-graph] svg").wait_for(timeout=15000)
            shot("19-work-goal.png", 1200)
            pg.goto(base + "/work/my", wait_until="load")
            pg.locator("[data-focus-group]").first.wait_for(timeout=15000)
            pg.keyboard.press("Control+KeyK")
            pg.locator("[data-command-menu]").wait_for(timeout=5000)
            pg.keyboard.type("div")
            pg.locator("[data-command-menu] [data-cmd]", has_text="divide()").first.wait_for(timeout=10000)
            shot("20-command-menu.png", 800)
            pg.keyboard.press("Escape")
            pg.goto(base + "/p/demo", wait_until="load")
            chat_terminal(pg, "demo")

            # ── the other tab ──
            pg.keyboard.press("Control+Shift+KeyP")
            pg.wait_for_url("**/control", timeout=10000)
            shot("07-control.png", 3000)
            pg.evaluate("document.getElementById('agents').scrollIntoView({block: 'start'})")
            shot("08-control-agents.png", 1200)
            pg.evaluate("document.getElementById('activity').scrollIntoView({block: 'start'})")
            shot("09-control-activity.png", 2500)
            scroll_to = "id => { document.getElementById(id).scrollIntoView({block: 'start'}); document.querySelector('[data-control]').scrollBy(0, -20); }"
            # an agent from the ACP registry: listed, installed with one click, declared as a harness
            pg.evaluate(scroll_to, "connections")
            pg.locator("[data-open-registry]").click()
            reg = pg.locator("[data-registry-dialog]")
            reg.locator("[data-registry-agent=goose] [data-registry-install]").click()
            reg.locator("[data-registry-agent=goose][data-installed=true]").wait_for(timeout=30000)
            shot("28-registry.png", 1200)
            reg.locator("button", has_text="Done").click()
            pg.locator("[data-sonner-toast]").first.wait_for(state="detached", timeout=20000)  # its note has said its piece
            pg.locator("[data-harness=goose]").wait_for(timeout=10000)
            shot("22-connections.png", 1500)
            # the catalog with a pack open, and choosing which of its specialists are on
            pg.evaluate(scroll_to, "catalog")
            pg.locator("[data-pack=core] button[aria-label=specialists]").click()
            pg.locator("[data-pack-list=core]").wait_for(timeout=5000)
            shot("23-catalog.png", 1200)
            pg.locator("[data-pack-choose=core]").click()
            pg.locator("[data-choose-specialists=core]").wait_for(timeout=5000)
            shot("24-catalog-choose.png", 800)
            pg.keyboard.press("Escape")
            pg.locator("[data-pack=core] button[aria-label=specialists]").click()
            pg.evaluate("document.querySelector('[data-control]').scrollTo(0, 0)")
            pg.locator("[data-project-settings=demo]").click()
            pg.locator("[data-project-dialog=demo] [data-plan] button").click()
            shot("10-project-settings.png", 1500)
            pg.keyboard.press("Escape")

            # ── a session at its budget: it waits for you, and the panel on its tile is where you give it more ──
            spent = stack.post("/sessions", {"project": "orbit", "spec": "Tighten the error messages of the period calculation\n\n[straight]",
                                             "permission_mode": "auto", "origin": "lead", "budget": {"turns": 1}})["id"]
            live.append(spent)
            stack.wait_for(lambda: attention(stack, spent) == "budget", 90, "the session to reach its budget")
            pg.goto(base + "/p/orbit", wait_until="load")
            chat_terminal(pg, "orbit")
            pg.locator(f"[data-tile='{spent}'] [data-attention=budget]").wait_for(timeout=20000)
            shot("27-budget.png", 2500)
            stack.post(f"/tasks/{spent}/cancel")
            pg.wait_for_timeout(1500)

            pg.evaluate("localStorage.setItem('hm.theme','light')")
            pg.goto(base + "/p/orbit", wait_until="load")
            chat_terminal(pg, "orbit")
            shot("11-workspace-light.png", 2500)
            pg.evaluate("localStorage.setItem('hm.theme','dark')")
            browser.close()
            if errors:
                print("page errors:", errors)
        for tid in live:
            try:
                stack.post(f"/tasks/{tid}/cancel")
            except Exception:
                pass
        time.sleep(1)
        return 0
    except Exception:
        for t in stack.get("/tasks", limit=12):
            if t.get("kind") == "session":
                print(f"--- {t['id']} ({t['state']}):\n" + stack.log_text(t["id"])[-1500:])
        raise
    finally:
        ui.terminate()
        shelf.shutdown()
        stack.stop()
        if os.environ.get("KEEP"):
            print("kept", home)
        else:
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
