"""Browser tests of what 0.5 adds to the app: the sidebar, shell tiles, find in a terminal and the jump to what needs
you; the Work tab (issues as a list and a board, the peek, the keys, triage, the inbox, reviews, the command menu);
and Connections, agent definitions and the Catalog on the Control tab."""
from __future__ import annotations

import re
import time

import pytest

from conftest import make_repo, needs_tmux
from test_ui import attention, screen, wait_chat_terminal


def _issue(stack, key: str) -> dict:
    return stack.get(f"/issues/{key}")


def _rows(page):
    return page.locator("[data-issue-row]")


def _project(stack, name: str) -> None:
    stack.post("/projects", {"name": name, "repo_path": str(make_repo(stack.home / "repos" / name))})


@needs_tmux
@pytest.mark.e2e
def test_sidebar_shell_tile_find_and_the_jump_to_what_needs_you(stack, page):
    _project(stack, "sidecar")
    tid = None
    try:
        page.goto(page.base + "/", wait_until="load")
        wait_chat_terminal(page)
        assert page.locator("[data-sidebar]").count() == 0, "the window still opens on one terminal"
        page.keyboard.press("Control+Shift+B")
        side = page.locator("[data-sidebar]")
        side.wait_for(timeout=5000)
        assert side.locator("[data-side=inbox]").count() == 1 and side.locator("[data-side-project=sidecar]").count() == 1
        page.keyboard.press("Control+Shift+B")
        side.wait_for(state="detached", timeout=5000)

        page.keyboard.press("Control+Shift+S")
        shell = page.locator("[data-workspace=_home] [data-tile][data-role=shell]")
        shell.locator("[data-term=attach] .xterm-screen").wait_for(timeout=40000)
        sid = shell.get_attribute("data-tile")
        stack.wait_for(lambda: stack.session(sid).get("tmux"), 20, "the shell to open")
        page.wait_for_function("id => document.querySelector(`[data-tile='${id}']`)?.dataset.focused === 'true'", arg=sid, timeout=10000)
        assert page.locator("[data-workspace=_home] [data-tile][data-role=chat]").count() == 1, "the chat agent stays beside it"
        page.wait_for_timeout(800)
        page.keyboard.type("echo find-me-$((6*7))")
        page.keyboard.press("Enter")
        stack.wait_for(lambda: "find-me-42" in screen(stack, sid), 20, "the shell to run what was typed into its tile")

        page.keyboard.press("Control+Shift+F")
        find = page.locator(f"[data-find='{sid}']")
        find.wait_for(timeout=5000)
        page.wait_for_function("id => document.activeElement === document.querySelector(`[data-find='${id}'] input`)", arg=sid, timeout=5000)
        page.keyboard.type("find-me")
        find.locator("[data-find-hits]").wait_for(timeout=10000)
        assert "find-me-42" in find.locator("[data-find-hits]").inner_text()
        assert re.search(r"\d+ lines?", find.locator("[data-find-count]").inner_text())
        assert find.locator("input").input_value() == "find-me", "what you type into the find field does not go to the shell"
        page.keyboard.press("Escape")
        find.wait_for(state="detached", timeout=5000)

        tid = stack.post("/sessions", {"project": "sidecar", "spec": "Session test: it will ask", "permission_mode": "auto", "origin": "test"})["id"]
        stack.wait_for(lambda: attention(stack, tid) == "permission", 60, "a session in another workspace to ask for approval")

        def jumped() -> bool:
            # the page hears of the request a moment after the hub does
            page.keyboard.press("Control+Shift+U")
            page.wait_for_timeout(300)
            return page.url.endswith("/p/sidecar")
        stack.wait_for(jumped, 20, "Ctrl+Shift+U to go to the workspace of the agent that asks")
        page.wait_for_function("id => document.querySelector(`[data-tile='${id}']`)?.dataset.focused === 'true'", arg=tid, timeout=20000)
        stack.post(f"/shells/{sid}/close")
        assert not page.errors
    finally:
        if tid:
            stack.post(f"/tasks/{tid}/cancel")
        for t in stack.get("/sessions", limit=200):
            if (t.get("session") or {}).get("role") == "shell" and t["state"] not in ("done", "failed", "abandoned"):
                stack.post(f"/shells/{t['id']}/close")
        stack.http.delete("/projects/sidecar")


@pytest.mark.e2e
def test_work_tab_list_board_peek_keys_triage_and_command_menu(stack, page):
    _project(stack, "worktab")
    try:
        mk = lambda **k: stack.post("/issues", {"project": "worktab", **k})  # noqa: E731
        a = mk(title="Order model", status="todo", priority="high", labels=["backend"])
        b = mk(title="Orders endpoint", status="todo", blocked_by=[a["key"]])
        mk(title="Later thing", status="backlog")
        filed = mk(title="The retry helper swallows errors", actor="codex", source="agent")
        assert filed["status"] == "triage"
        noise = mk(title="Rename every variable", actor="codex", source="agent")
        sug = mk(title="Crash when the orders file is missing", actor="codex", source="agent")

        page.goto(page.base + "/work", wait_until="load")
        page.wait_for_url("**/work/inbox", timeout=10000)
        assert page.locator("[data-sidebar]").count() == 1, "the Work tab shows the sidebar"
        assert page.locator("header [data-tab=work][aria-current=page], header [data-tab=work]").count() >= 1
        page.goto(page.base + "/work/p/worktab/issues", wait_until="load")
        _rows(page).first.wait_for(timeout=15000)
        assert _rows(page).count() == 3, "open issues; triage has its own page"
        assert page.locator(f"[data-issue-row='{b['key']}']").inner_text().count("blocked") == 1
        assert page.locator("[data-sidebar] [data-side='triage-worktab']").inner_text().strip().endswith("3")

        page.keyboard.press("c")
        dialog = page.locator("[data-create-issue]")
        dialog.wait_for(timeout=5000)
        dialog.locator("[data-issue-title]").fill("Made from the keyboard")
        page.keyboard.press("Control+Enter")
        dialog.wait_for(state="detached", timeout=5000)
        page.locator("[data-issue-row]", has_text="Made from the keyboard").wait_for(timeout=10000)
        made = next(i for i in stack.get("/issues", project="worktab")["issues"] if i["title"] == "Made from the keyboard")
        assert made["status"] == "backlog" and made["created_by"] == "you"

        first = _rows(page).first.get_attribute("data-issue-row")
        assert first == a["key"], "Todo comes before the backlog, the urgent before the rest"
        page.locator("[data-issue-browser]").hover()
        page.mouse.move(5, 500)
        page.keyboard.press("j")
        page.keyboard.press("k")
        page.keyboard.press("Space")
        peek = page.locator("[data-peek]")
        peek.wait_for(timeout=5000)
        assert peek.get_attribute("data-peek") == a["key"]
        page.wait_for_function("() => document.querySelector('[data-peek] [data-issue-title-input]')?.value === 'Order model'", timeout=5000)
        page.keyboard.press("j")
        page.wait_for_function("k => document.querySelector('[data-peek]')?.dataset.peek === k", arg=b["key"], timeout=5000)
        page.keyboard.press("Escape")
        peek.wait_for(state="detached", timeout=5000)
        page.keyboard.press("k")
        page.keyboard.press("s")
        page.locator("[role=menu] [data-choice=in_progress]").click()
        stack.wait_for(lambda: _issue(stack, a["key"])["status"] == "in_progress", 10, "S to change the selected issue's status")

        assert page.url.endswith("/work/p/worktab/issues"), "picking from a row's menu does not open the row"
        page.locator("[data-layout=board]").click()
        board = page.locator("[data-issue-board]")
        board.wait_for(timeout=5000)
        assert board.locator(f"[data-column=in_progress] [data-issue-card='{a['key']}']").count() == 1
        assert board.locator(f"[data-column=todo] [data-issue-card='{b['key']}']").count() == 1
        page.locator("[data-layout=list]").click()
        page.locator("[data-issue-list]").wait_for(timeout=5000)

        page.locator(f"[data-issue-row='{a['key']}']").click()
        page.wait_for_url(f"**/work/issue/{a['key']}", timeout=10000)
        view = page.locator(f"[data-issue-view='{a['key']}']")
        view.wait_for(timeout=10000)
        assert view.locator("[data-relation=blocks]").inner_text().count(b["key"]) == 1
        view.locator("[data-comment-input]").fill("Looked at it from the app.")
        page.keyboard.press("Control+Enter")
        view.locator("[data-comment]", has_text="Looked at it from the app.").wait_for(timeout=10000)
        view.locator("[data-prop=priority]").click()
        page.locator("[role=menu] [data-choice='1']").click()
        stack.wait_for(lambda: _issue(stack, a["key"])["priority"] == 1, 10, "the priority picked on the issue page")
        # The app asks its short questions in a dialog of its own: the desktop app has no prompt().
        view.locator("[data-add-label]").click()
        ask = page.locator("[data-ask=text]")
        ask.wait_for(timeout=5000)
        assert ask.locator("[data-ask-ok]").is_disabled(), "an empty label cannot be added"
        page.keyboard.type("needs-design")
        page.keyboard.press("Enter")
        ask.wait_for(state="detached", timeout=5000)
        stack.wait_for(lambda: "needs-design" in _issue(stack, a["key"])["labels"], 10, "the label typed into the dialog")
        view.locator("[data-estimate]").click()
        ask.wait_for(timeout=5000)
        page.keyboard.press("Escape")
        ask.wait_for(state="detached", timeout=5000)
        assert _issue(stack, a["key"])["estimate"] is None, "Esc changes nothing"

        page.locator("[data-activity]").click(position={"x": 5, "y": 5})
        page.keyboard.press("g")
        page.keyboard.press("t")
        page.wait_for_url("**/work/p/worktab/triage", timeout=10000)
        row = page.locator(f"[data-triage-row='{filed['key']}']")
        row.wait_for(timeout=10000)
        page.keyboard.press("1")
        stack.wait_for(lambda: _issue(stack, filed["key"])["status"] == "backlog", 10, "1 to accept what is in triage")
        row.wait_for(state="detached", timeout=10000)
        page.locator(f"[data-triage-row='{noise['key']}']").wait_for(timeout=10000)
        page.keyboard.press("2")
        ask = page.locator("[data-ask=text]")
        ask.wait_for(timeout=5000)
        page.keyboard.type("Not worth the churn")
        page.keyboard.press("Enter")
        stack.wait_for(lambda: _issue(stack, noise["key"])["status"] == "canceled", 10, "2 and a reason to decline")
        assert any("Not worth the churn" in (e["body"] or "") for e in _issue(stack, noise["key"])["events"])
        page.locator(f"[data-triage-row='{noise['key']}']").wait_for(state="detached", timeout=10000)
        # What is left carries the first pass's suggestion; Y does what it says.
        last = page.locator(f"[data-triage-row='{sug['key']}']")
        last.wait_for(timeout=10000)
        assert last.locator("[data-suggestion=accept]").inner_text() == "a first look suggests accept as high · #bug"
        assert page.locator("[data-first-pass=suggest]").count() == 1
        page.keyboard.press("y")
        stack.wait_for(lambda: _issue(stack, sug["key"])["status"] == "backlog", 10, "Y to do what was suggested")
        assert (_issue(stack, sug["key"])["priority"], _issue(stack, sug["key"])["labels"]) == (2, ["bug"])
        last.wait_for(state="detached", timeout=10000)

        page.keyboard.press("Control+k")
        menu = page.locator("[data-command-menu]")
        menu.wait_for(timeout=5000)
        page.keyboard.type(b["key"])
        menu.locator("[data-cmd]", has_text="Orders endpoint").wait_for(timeout=10000)
        page.keyboard.press("Enter")
        page.wait_for_url(f"**/work/issue/{b['key']}", timeout=10000)
        page.keyboard.press("Control+Shift+K")
        menu.wait_for(timeout=5000)
        page.keyboard.type("my iss")
        page.keyboard.press("Enter")
        page.wait_for_url("**/work/my", timeout=10000)
        page.locator("[data-focus-group=progress]").wait_for(timeout=10000)

        # A goal draws how its scope and its finished work moved.
        goal = stack.post("/goals", {"project": "worktab", "name": "Orders v1", "target_date": "2031-03-01"})
        for key in (a["key"], b["key"]):
            stack.http.patch(f"/issues/{key}", json={"goal": goal["id"]}).raise_for_status()
        page.goto(page.base + f"/work/goals/{goal['id']}", wait_until="load")
        graph = page.locator("[data-goal-graph]")
        graph.locator("svg path[data-graph-line=done]").wait_for(state="attached", timeout=15000)
        now = stack.get(f"/goals/{goal['id']}/progress")["now"]
        assert now["scope"] == 2
        assert [graph.locator(f"[data-graph-{k}]").inner_text() for k in ("scope", "started", "done")] == [str(now["scope"]), str(now["started"]), str(now["done"])]
        assert graph.locator("[data-graph-pace]").count() == 1 and "pace for" in graph.inner_text(), "a target date draws the pace to it"
        box = graph.locator("svg").bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] / 2)
        stack.wait_for(lambda: graph.locator("[data-graph-when]").inner_text() != "now", 5, "a date under the pointer")
        assert not page.errors
    finally:
        stack.http.delete("/projects/worktab")


@needs_tmux
@pytest.mark.e2e
def test_inbox_and_reviews_answer_agents_from_the_work_tab(stack, page):
    _project(stack, "reviewed")
    tid = None
    try:
        stack.post("/notifications/mark", {"action": "archive"})
        issue = stack.post("/issues", {"project": "reviewed", "title": "Docstring for add", "status": "todo", "acceptance": "python3 -c 'import add'"})
        run = stack.post(f"/issues/{issue['key']}/start", {})["run"]
        stack.wait_for(lambda: _issue(stack, issue["key"])["status"] == "in_review", 120, "the run to pass and wait for review")

        page.goto(page.base + "/work/inbox", wait_until="load")
        note = page.locator("[data-notification=review]").first
        note.wait_for(timeout=15000)
        note.click()
        page.locator(f"[data-inbox] [data-issue-view='{issue['key']}']").wait_for(timeout=10000)
        assert page.locator("header [data-work-badge]").count() == 1

        page.goto(page.base + "/work/reviews", wait_until="load")
        page.locator(f"[data-review='{run}']").wait_for(timeout=15000)
        page.locator("[data-diff]").wait_for(timeout=15000)
        assert "+" in page.locator("[data-diff]").inner_text() and "add.py" in page.locator("[data-reviews]").inner_text()
        # The same diff side by side: removed lines on the left, added on the right, and nothing scrolls sideways.
        assert page.locator("[data-diff]").get_attribute("data-diff-view") == "unified"
        page.locator("[data-diff-mode=split]").click()
        page.locator("[data-diff][data-diff-view=split] [data-split-row]").first.wait_for(timeout=5000)
        assert page.locator("[data-split-row] [data-cell='+']").count() >= 1
        assert page.evaluate("() => { const d = document.querySelector('[data-diff]'); return d.scrollWidth - d.clientWidth; }") == 0
        assert page.evaluate("() => localStorage.getItem('hiveswarm.diff')") == "split", "the choice is remembered"
        page.locator("[data-diff-mode=unified]").click()
        page.locator("[data-diff][data-diff-view=unified]").wait_for(timeout=5000)
        untested = next(r for r in stack.get("/reviews")["reviews"] if r["id"] == run)["untested"]
        page.locator("[data-approve-merge]").click()
        if untested:
            page.locator("[data-ask=confirm]").wait_for(timeout=10000)
            page.locator("[data-ask=confirm] [data-ask-ok]").click()
        stack.wait_for(lambda: _issue(stack, issue["key"])["status"] == "done", 30, "approve and merge to close the issue")
        page.locator(f"[data-review='{run}']").wait_for(state="detached", timeout=15000)

        tid = stack.post("/sessions", {"project": "reviewed", "spec": "Session test: it will ask", "permission_mode": "auto", "origin": "test"})["id"]
        stack.wait_for(lambda: attention(stack, tid) == "permission", 60, "a session to ask for approval")
        page.goto(page.base + "/work/inbox", wait_until="load")
        page.locator("[data-notification=attention]").first.click()
        card = page.locator(f"[data-attention-card='{tid}']")
        card.wait_for(timeout=10000)
        card.get_by_role("button", name="Deny", exact=True).click()
        stack.wait_for(lambda: attention(stack, tid) != "permission", 30, "the answer given in the inbox to reach the agent")
        assert not page.errors
    finally:
        if tid:
            stack.post(f"/tasks/{tid}/cancel")
        stack.http.delete("/projects/reviewed")


@pytest.mark.e2e
def test_connections_definitions_and_catalog_on_the_control_tab(stack, page):
    try:
        page.goto(page.base + "/control", wait_until="load")
        page.locator("[data-endpoints]").wait_for(timeout=15000)
        page.locator("[data-new-endpoint]").click()
        ep = page.locator("[data-endpoint-dialog]")
        ep.locator("[data-endpoint-name]").fill("uirouter")
        ep.locator("[data-endpoint-url]").fill("http://127.0.0.1:9/v1")
        ep.locator("[data-endpoint-key]").fill("UI_ROUTER_KEY")
        ep.locator("[data-endpoint-models]").fill("qwen/qwen3-coder = 262144\nfake-large = 64k\nno-length-given")
        ep.locator("[data-endpoint-save]").click()
        page.locator("[data-endpoint=uirouter]").wait_for(timeout=10000)
        saved = next(e for e in stack.get("/endpoints")["endpoints"] if e["name"] == "uirouter")
        assert saved["models"] == {"qwen/qwen3-coder": 262144, "fake-large": 64000} and saved["key_env"] == "UI_ROUTER_KEY"

        page.locator("[data-new-harness]").click()
        ha = page.locator("[data-harness-dialog]")
        ha.locator("[data-harness-name]").fill("uiacp")
        ha.locator("[data-harness-command]").fill("acp-agent --stdio")
        ha.locator("[data-harness-save]").click()
        row = page.locator("[data-harness=uiacp]")
        row.wait_for(timeout=10000)
        assert "installed here" in row.inner_text() and "can be the chat agent" in row.inner_text()
        assert next(h for h in stack.get("/harnesses")["harnesses"] if h["name"] == "uiacp")["spec"]["command"] == ["acp-agent", "--stdio"]

        page.locator("[data-new-profile]").click()
        editor = page.locator("[data-profile-editor]")
        editor.wait_for(timeout=10000)
        editor.locator("[data-profile-name]").fill("uimix")
        lead = editor.locator("[data-role-fields=lead]")
        lead.locator("[role=combobox]").first.click()
        page.get_by_role("option", name="uiacp", exact=True).click()
        editor.locator("[data-more=lead]").click()
        more = editor.locator("[data-more-fields]").first
        more.wait_for(timeout=5000)
        more.locator("[role=combobox]").first.click()
        page.get_by_role("option", name=re.compile("^uirouter")).click()
        more.locator("[data-context]").fill("64000")
        more.locator("[data-flags]").fill("--from-the-app")
        lead.locator("[data-model] [role=combobox]").click()
        page.get_by_role("option", name="fake-large", exact=True).click()
        editor.locator("button", has_text="Create profile").click()
        page.locator("[data-profile-card=uimix]").wait_for(timeout=10000)
        prof = next(p for p in stack.get("/profiles")["profiles"] if p["name"] == "uimix")
        assert prof["lead"]["adapter"] == "uiacp" and prof["lead"]["endpoint"] == "uirouter" and prof["lead"]["model"] == "fake-large"
        assert prof["lead"]["context"] == 64000 and prof["lead"]["flags"] == ["--from-the-app"]
        assert "via uirouter" in page.locator("[data-profile-card=uimix]").inner_text()

        page.locator("[data-chat-harness] [role=combobox]").click()
        page.get_by_role("option", name=re.compile("^uiacp")).wait_for(timeout=5000)  # an ACP harness can be the chat agent
        page.keyboard.press("Escape")

        cat = page.locator("[data-catalog]")
        cat.scroll_into_view_if_needed()
        assert cat.locator("[data-pack][data-enabled=true]").count() == 0, "nothing is on by default"
        # Turning a pack on asks which of its specialists you want.
        cat.locator("[data-pack-switch=core] [role=switch]").click()
        pick = page.locator("[data-choose-specialists=core]")
        pick.wait_for(timeout=5000)
        assert pick.locator("[data-chosen-count]").inner_text() == "12 of 12 chosen" and stack.get("/catalog")["enabled"] == []
        pick.locator("[data-choose-none]").click()
        assert pick.locator("[data-choose-save]").is_disabled(), "a pack with nobody in it is not turned on"
        for name in ("code-reviewer", "planner"):
            pick.locator(f"[data-choose={name}] input").check()
        assert pick.locator("[data-choose-save]").inner_text() == "Turn on 2 specialists"
        pick.locator("[data-choose-save]").click()
        pick.wait_for(state="detached", timeout=10000)
        core = lambda: next(p for p in stack.get("/catalog")["packs"] if p["name"] == "core")  # noqa: E731
        stack.wait_for(lambda: stack.get("/catalog")["enabled"] == ["core"] and core()["only"] == ["code-reviewer", "planner"], 10, "the pack on with two specialists")
        cat.locator("[data-pack=core][data-on='2']").wait_for(timeout=10000)
        assert "2 of 12 specialists on" in cat.locator("[data-pack=core] [data-pack-count]").inner_text()

        # Opening a pack lists its specialists with one short line each, and nothing grows sideways.
        cat.locator("[data-pack=core] button[aria-label=specialists]").click()
        spec = cat.locator("[data-specialist='core/code-reviewer']")
        spec.wait_for(timeout=5000)
        assert spec.locator("[data-specialist-summary]").inner_text() == "Reviews a change for quality, security and maintainability."
        assert cat.locator("[data-specialist='core/tdd-guide']").get_attribute("data-specialist-on") == "false"
        for width in (1280, 900):
            page.set_viewport_size({"width": width, "height": 800})
            page.wait_for_timeout(200)
            wide = page.evaluate("""() => { const c = document.querySelector('[data-control]'); const l = document.querySelector('[data-pack-list=core]');
                return [c.scrollWidth - c.clientWidth, l.scrollWidth - l.clientWidth, document.documentElement.scrollWidth - window.innerWidth]; }""")
            assert wide == [0, 0, 0], f"the catalog must not scroll sideways at {width}px: {wide}"
        page.set_viewport_size({"width": 1400, "height": 900})
        cat.locator("[data-specialist-switch='core/tdd-guide'] [role=switch]").click()
        stack.wait_for(lambda: core()["only"] == ["code-reviewer", "planner", "tdd-guide"], 10, "one more specialist switched on from the list")
        cat.locator("[data-pack-choose=core]").click()
        pick.wait_for(timeout=5000)
        assert pick.locator("[data-chosen-count]").inner_text() == "3 of 12 chosen"
        page.keyboard.press("Escape")
        pick.wait_for(state="detached", timeout=5000)
        spec.get_by_role("button", name="read its card").click()
        card = page.locator("[data-specialist-dialog]")
        card.wait_for(timeout=10000)
        stack.wait_for(lambda: "You are working as a specialist" in card.inner_text(), 10, "the role card")
        page.keyboard.press("Escape")
        assert "tests a running system" in cat.locator("[data-pack=security-testing]").inner_text()
        assert not page.errors
    finally:
        time.sleep(0.2)
        stack.http.delete("/profiles/uimix")
        stack.http.delete("/harnesses/uiacp")
        stack.http.delete("/endpoints/uirouter")
        everyone = [s["name"] for p in stack.get("/catalog")["packs"] if p["name"] == "core" for s in p["specialists"]]
        stack.http.post("/catalog/packs/core", json={"enabled": True, "specialists": everyone})
        stack.post("/catalog/packs/core", {"enabled": False})
        import httpx
        httpx.post(page.base + "/api/local/materialize", timeout=60)
