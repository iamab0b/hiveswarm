"""The catalog: packs of specialists that are off until you turn them on, loaded into the one run that uses them;
importing a pack; the staffing question; and the limits on security testing."""
from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import make_repo, needs_tmux  # noqa: E402


def _issue(stack, key: str) -> dict:
    return stack.get(f"/issues/{key}")


def _pack(stack, name: str) -> dict:
    return next(p for p in stack.get("/catalog")["packs"] if p["name"] == name)


def test_packs_ship_with_attribution_and_parse():
    from hiveswarm import catalog
    cfg = type("C", (), {"raw": {}, "project": lambda self, n: {}})()
    packs = {p["name"]: p for p in catalog.packs(cfg)}
    assert set(packs) >= {"core", "languages", "security-review", "security-testing", "product-team"}
    assert not any(p["enabled"] for p in packs.values()), "nothing is on by default"
    assert not any(p.get("error") for p in packs.values())
    for name in ("core", "languages", "security-review"):
        p = packs[name]
        assert p["source"] == "https://github.com/affaan-m/ECC" and p["license"] == "MIT" and p["revision"]
        assert (Path(p["path"]) / "LICENSE").read_text().startswith("MIT License"), "ECC's licence travels with what was copied from it"
    assert packs["security-testing"]["scoped"] and not packs["core"]["scoped"]
    assert [s["name"] for s in packs["security-testing"]["specialists"]] == ["mapper", "operator", "reporter", "retester", "verifier"]
    assert [s["name"] for s in packs["product-team"]["specialists"]] == ["architect", "product-manager", "project-manager", "qa-engineer"]
    for p in packs.values():
        assert p["only"] is None and p["on"] == 0
        for s in p["specialists"]:
            assert s["description"] and s["roles"], s["id"]
            assert set(s["skills"]) <= set(p["skills"]), s["id"]
            # one short line for a list: written for every specialist that ships, never the long card text
            assert 20 <= len(s["summary"]) <= 100 and s["summary"].endswith(".") and "PROACTIVELY" not in s["summary"], s["id"]
    long = "Reviews changes. " + "Use PROACTIVELY whenever anything at all happens anywhere in the repository. " * 4
    assert catalog.summarise(long) == "Reviews changes."
    cut = catalog.summarise("A reviewer of every conceivable kind of change that could possibly be made to a codebase by anyone at any time of day or night")
    assert len(cut) <= 111 and cut.endswith("…") and not cut[:-1].endswith(" ")
    assert catalog.summarise("") == ""
    reviewer = catalog.find("core/code-reviewer", cfg)
    assert reviewer["skills"] == ["coding-standards", "error-handling"] and reviewer["suggested"]["model"] == "sonnet"
    text = catalog.card(reviewer)
    assert text.startswith("You are working as a specialist for this run: Code reviewer (core/code-reviewer).") and "---" not in text[:80]
    files = catalog.skills_of(reviewer)
    assert set(files) == {"coding-standards", "error-handling"} and files["coding-standards"]["SKILL.md"].startswith("---")
    op = catalog.find("operator", cfg)
    assert op["id"] == "security-testing/operator"
    scoped = catalog.card(op, ["127.0.0.1:8000"])
    assert "only of these targets: 127.0.0.1:8000" in scoped and "do not exploit" in scoped
    assert "none declared" in catalog.card(op, [])


def test_security_scope_is_your_own_network_only():
    from hiveswarm import catalog
    ok = {"127.0.0.1:8000": "127.0.0.1:8000", "localhost": "localhost", "http://localhost:3000/x": "localhost:3000", "10.0.0.0/24": "10.0.0.0/24",
          "192.168.1.5": "192.168.1.5", "[::1]:8080": "[::1]:8080", "172.16.4.4": "172.16.4.4", "app.localhost": "app.localhost"}
    for raw, want in ok.items():
        assert catalog.valid_target(raw) == want
    for bad in ("8.8.8.8", "example.com", "10.0.0.0/8", "0.0.0.0", "169.254.169.254", "http://internal.corp/", "", "127.0.0.1:99999", "224.0.0.1"):
        with pytest.raises(catalog.CatalogError):
            catalog.valid_target(bad)
    targets = ["127.0.0.1:8000", "localhost", "10.0.0.0/24"]
    inside = ["nmap -sV -p 8000 127.0.0.1", "curl -sS http://localhost:8000/api -o report.json", "nmap 10.0.0.7", "pytest tests.test_x -q",
              "pip install requests==2.32.3", "semgrep --config auto --quiet", "python parse.py os.path"]
    for cmd in inside:
        assert catalog.out_of_scope(cmd, targets) == [], cmd
    outside = {"nuclei -u https://example.com": ["example.com"], "nmap 10.0.1.7": ["10.0.1.7"], "nikto -h scanme.nmap.org": ["scanme.nmap.org"],
               "curl http://169.254.169.254/latest/meta-data": ["169.254.169.254"], "ssh admin@prod.internal": ["prod.internal"],
               "curl https://user:pw@evil.example.org:8443/x": ["evil.example.org"], "nmap 10.0.0.0/16": ["10.0.0.0/16"]}
    for cmd, want in outside.items():
        assert catalog.out_of_scope(cmd, targets) == want, cmd


def test_scoped_sessions_check_every_command():
    from hiveswarm.workers.session_host import hook_settings
    plain = json.loads(hook_settings("/x/hook.py", 1, "t1"))["hooks"]
    scoped = json.loads(hook_settings("/x/hook.py", 1, "t1", scoped=True))["hooks"]
    assert [g.get("matcher") for g in plain["PreToolUse"]] == ["AskUserQuestion"]
    assert [g.get("matcher") for g in scoped["PreToolUse"]] == ["AskUserQuestion", "Bash|WebFetch|WebSearch"]


@needs_tmux
def test_a_specialist_is_loaded_into_one_run(stack, tmp_path):
    repo = make_repo(stack.home / "repos" / "staffed")
    stack.post("/projects", {"name": "staffed", "repo_path": str(repo)})
    try:
        assert stack.get("/catalog")["enabled"] == []
        off = stack.http.post("/tasks", json={"project": "staffed", "spec": "Review add.py", "specialist": "core/code-reviewer"})
        assert off.status_code == 400 and "not turned on" in off.json()["detail"]
        assert stack.http.post("/tasks", json={"project": "staffed", "spec": "x", "specialist": "core/nobody"}).status_code == 400
        assert stack.post("/catalog/packs/core", {"enabled": True})["enabled"] == ["core"]
        assert tomllib.loads((stack.home / "config.toml").read_text())["catalog"]["packs"] == ["core"]
        listed = stack.get("/catalog/specialists", role="review", enabled="true")["specialists"]
        assert {"core/code-reviewer", "core/silent-failure-hunter"} <= {s["id"] for s in listed} and all(s["enabled"] for s in listed)
        one = stack.get("/catalog/specialists/core/code-reviewer")
        assert one["card"].startswith("You are working as a specialist") and one["skill_files"]["coding-standards"] == ["SKILL.md"]

        made = stack.post("/issues", {"project": "staffed", "title": "Review add.py", "status": "todo", "specialist": "code-reviewer"})
        run = stack.post(f"/issues/{made['key']}/start", {"agent": "claude_code"})
        tid = run["run"]
        stack.wait_for(lambda: stack.state(tid) in ("done", "failed"), 90, "the specialist's run")
        log = stack.log_text(tid)
        assert "working as core/code-reviewer with skills coding-standards, error-handling" in log, log
        assert "working as the core/code-reviewer specialist" in log
        assert stack.task(tid)["task"]["specialist"] == "core/code-reviewer" and _issue(stack, made["key"])["run_list"][0]["specialist"] == "core/code-reviewer"
        assert stack.state(tid) == "done", log
        tree = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "--name-only", f"hiveswarm/{tid}"], capture_output=True, text=True).stdout
        assert "add.py" in tree and ".hiveswarm" not in tree, "a specialist's skills are never committed"

        plain = stack.post("/tasks", {"project": "staffed", "spec": "Add a docstring to add()", "acceptance": "python3 -c 'import add'", "origin": "test"})["id"]
        stack.wait_for(lambda: stack.state(plain) in ("done", "failed"), 90, "a run without a specialist")
        assert "working as" not in stack.log_text(plain), "the next run starts clean"

        src = tmp_path / "my-pack"
        (src / "agents").mkdir(parents=True)
        (src / "skills" / "house-style").mkdir(parents=True)
        (src / "agents" / "house-reviewer.md").write_text("---\nname: house-reviewer\ndescription: Reviews code against our house style.\n"
                                                           "tools: Read, Grep\nskills: [\"house-style\"]\n---\n\nYou review against the house style.\n")
        (src / "skills" / "house-style" / "SKILL.md").write_text("---\nname: house-style\ndescription: Our rules.\n---\n\nTabs, never spaces.\n")
        assert stack.http.post("/catalog/import", json={"source": str(tmp_path / "nothing")}).status_code == 400
        assert stack.http.post("/catalog/import", json={"source": str(src), "name": "core"}).status_code == 400, "a shipped pack keeps its name"
        imp = stack.post("/catalog/import", {"source": str(src)})
        assert imp["name"] == "my-pack" and not imp["enabled"] and not imp["builtin"] and not imp["scoped"]
        spec = imp["specialists"][0]
        assert spec["id"] == "my-pack/house-reviewer" and spec["skills"] == ["house-style"] and spec["roles"] == ["review"]
        stack.post("/catalog/packs/my-pack", {"enabled": True})
        card = stack.get("/catalog/specialists/my-pack/house-reviewer")["card"]
        assert "You review against the house style." in card
        assert stack.http.delete("/catalog/packs/core").status_code == 400
        assert stack.http.delete("/catalog/packs/my-pack").json()["ok"]
        assert "my-pack" not in [p["name"] for p in stack.get("/catalog")["packs"]] and stack.get("/catalog")["enabled"] == ["core"]

        asked = stack.post("/staffing", {"project": "staffed", "role": "Security", "need": "Someone to review the auth module.", "asked_by": "lead"})
        assert asked["status"] == "asked" and asked["role"] == "security"
        again = stack.post("/staffing", {"project": "staffed", "role": "security", "asked_by": "lead"})
        assert again["request_id"] == asked["request_id"], "one open question per project and kind of work"
        q = stack.get("/staffing", project="staffed")["requests"][0]
        ids = [s["id"] for s in q["candidates"]["specialists"]]
        assert "security-review/security-reviewer" in ids and any(a["agent_id"] == "claude_code" for a in q["candidates"]["agents"])
        assert any(n["kind"] == "staffing" for n in stack.get("/notifications", tab="all", project="staffed")["items"])
        ans = stack.post(f"/staffing/{asked['request_id']}/answer", {"kind": "specialist", "specialist": "security-review/security-reviewer",
                                                                      "agent": "claude_code", "remember": True})
        assert ans["status"] == "answered" and 'specialist="security-review/security-reviewer", agent="claude_code"' in ans["how"]
        assert "security-review" in stack.get("/catalog")["enabled"], "choosing a specialist turns its pack on"
        assert stack.get("/projects/staffed/staffing")["staffing"] == {"security": "specialist:security-review/security-reviewer@claude_code"}
        briefs = stack.get("/projects/staffed/briefs")["briefs"]
        assert any("Staffing for security work" in b["text"] for b in briefs), "the lead hears the answer as a brief"
        known = stack.post("/staffing", {"project": "staffed", "role": "security"})
        assert known["status"] == "decided" and known["remembered"] and known["specialist"] == "security-review/security-reviewer"
        assert stack.get(f"/staffing/{asked['request_id']}")["answer"]["agent"] == "claude_code"
        stack.post("/projects/staffed/staffing", {"role": "security", "choice": None})
        assert stack.get("/projects/staffed/staffing")["staffing"] == {}
        assert not [n for n in stack.get("/notifications", tab="priority", project="staffed")["items"] if n["kind"] == "staffing"]
    finally:
        stack.http.delete("/projects/staffed")
        for p in ("core", "security-review"):
            stack.post(f"/catalog/packs/{p}", {"enabled": False})
    assert stack.get("/catalog")["enabled"] == []


@needs_tmux
def test_choosing_which_specialists_of_a_pack_are_on(stack):
    import subprocess
    import sys

    def cfg() -> dict:
        return tomllib.loads((stack.home / "config.toml").read_text()).get("catalog") or {}

    def core() -> dict:
        return next(p for p in stack.get("/catalog")["packs"] if p["name"] == "core")

    everyone = [s["name"] for s in core()["specialists"]]
    repo = make_repo(stack.home / "repos" / "picky")
    stack.post("/projects", {"name": "picky", "repo_path": str(repo)})
    try:
        r = stack.post("/catalog/packs/core", {"enabled": True, "specialists": ["planner", "code-reviewer"]})
        assert r["enabled"] == ["core"] and r["pack"]["only"] == ["code-reviewer", "planner"] and r["pack"]["on"] == 2
        assert cfg() == {"packs": ["core"], "only": {"core": ["code-reviewer", "planner"]}}
        on = {s["name"]: s["enabled"] for s in core()["specialists"]}
        assert [n for n, v in on.items() if v] == ["code-reviewer", "planner"]
        listed = [s["id"] for s in stack.get("/catalog/specialists", enabled="true")["specialists"]]
        assert listed == ["core/code-reviewer", "core/planner"], "only the chosen ones are offered"
        off = stack.http.post("/tasks", json={"project": "picky", "spec": "Write tests first", "specialist": "core/tdd-guide"})
        assert off.status_code == 400 and "switched off in the core pack" in off.json()["detail"]
        assert stack.http.post("/tasks", json={"project": "picky", "spec": "Review", "specialist": "core/code-reviewer"}).status_code == 200

        bad = stack.http.post("/catalog/packs/core", json={"enabled": True, "specialists": ["planner", "nobody"]})
        assert bad.status_code == 400 and "nobody" in bad.json()["detail"]
        none = stack.http.post("/catalog/packs/core", json={"enabled": True, "specialists": []})
        assert none.status_code == 400 and "at least one" in none.json()["detail"]

        # off keeps the choice, and on without a choice brings it back
        assert stack.post("/catalog/packs/core", {"enabled": False})["enabled"] == []
        assert cfg()["only"] == {"core": ["code-reviewer", "planner"]} and core()["on"] == 0
        assert stack.post("/catalog/packs/core", {"enabled": True})["pack"]["on"] == 2

        # a staffing answer that picks a specialist which is off turns that one on, and only that one
        asked = stack.post("/staffing", {"project": "picky", "role": "testing", "need": "tests first", "asked_by": "lead"})
        stack.post(f"/staffing/{asked['request_id']}/answer", {"kind": "specialist", "specialist": "core/tdd-guide"})
        assert core()["only"] == ["code-reviewer", "planner", "tdd-guide"]

        env = stack.env
        out = subprocess.run([sys.executable, "-m", "hiveswarm.cli", "catalog", "on", "core", "--only", "planner"], env=env, capture_output=True, text=True)
        assert out.returncode == 0 and "core: only planner" in out.stdout, out.stderr
        listing = subprocess.run([sys.executable, "-m", "hiveswarm.cli", "catalog", "list", "core"], env=env, capture_output=True, text=True).stdout
        assert "(1 of 12 on)" in listing and "on  core/planner" in listing and "off core/tdd-guide" in listing
        assert "Breaks a feature or refactor into an ordered" in listing, "the list shows the one-line summaries"

        # naming every specialist is the same as naming none: the choice is dropped
        assert stack.post("/catalog/packs/core", {"enabled": True, "specialists": everyone})["pack"]["only"] is None
        assert cfg() == {"packs": ["core"]}
    finally:
        stack.http.post("/catalog/packs/core", json={"enabled": True, "specialists": everyone})
        stack.http.post("/catalog/packs/core", json={"enabled": False})
        stack.http.delete("/projects/picky")


def test_security_testing_runs_only_in_scope_and_only_with_your_yes(stack):
    repo = make_repo(stack.home / "repos" / "guarded")
    stack.post("/projects", {"name": "guarded", "repo_path": str(repo)})
    try:
        stack.post("/catalog/packs/security-testing", {"enabled": True})
        made = stack.post("/issues", {"project": "guarded", "title": "Scan the local API", "status": "todo"})
        none = stack.http.post(f"/issues/{made['key']}/start", json={"specialist": "security-testing/operator"})
        assert none.status_code == 400 and "declares no targets" in none.json()["detail"]
        assert stack.http.post("/projects/guarded/security", json={"targets": ["127.0.0.1:8000", "scanme.nmap.org"]}).status_code == 400
        assert stack.http.post("/projects/guarded/security", json={"targets": ["8.8.8.8"]}).status_code == 400
        assert stack.post("/projects/guarded/security", {"targets": ["http://127.0.0.1:8000/", "127.0.0.1:8000"]})["targets"] == ["127.0.0.1:8000"]
        assert tomllib.loads((stack.home / "config.toml").read_text())["projects"]["guarded"]["security"]["targets"] == ["127.0.0.1:8000"]

        headless = stack.http.post("/tasks", json={"project": "guarded", "spec": "scan", "specialist": "security-testing/operator"})
        assert headless.status_code == 400 and "only as a session" in headless.json()["detail"]
        direct = stack.http.post("/sessions", json={"project": "guarded", "spec": "scan", "specialist": "security-testing/operator", "origin": "lead 1234"})
        assert direct.status_code == 403 and "approval" in direct.json()["detail"]

        asked = stack.post(f"/issues/{made['key']}/start", {"specialist": "security-testing/operator", "actor": "lead", "note": "Before the release."})
        assert asked == {"ok": False, "needs_approval": True, "issue": made["key"], "note": asked["note"]} and "nothing has started" in asked["note"]
        issue = _issue(stack, made["key"])
        assert issue["runs"]["total"] == 0 and issue["events"][-1]["kind"] == "approval" and "127.0.0.1:8000" in issue["events"][-1]["body"]
        assert any(n["kind"] == "approval" for n in stack.get("/notifications", tab="all", project="guarded")["items"])

        run = stack.post(f"/issues/{made['key']}/start", {"specialist": "security-testing/operator"})
        assert run["ok"] and run["kind"] == "session" and run["scoped"]
        tid = run["run"]
        sess = stack.session(tid)
        assert sess["permission_mode"] == "ask" and sess["scope"] == ["127.0.0.1:8000"] and sess["specialist"] == "security-testing/operator"
        stack.wait_for(lambda: (stack.session(tid).get("attention") or {}).get("kind") == "permission", 60, "its first action to wait for you")
        assert stack.session(tid)["auto_approved"] == 0 and "auto-approved" not in stack.log_text(tid), "nothing is approved for you in a scoped run"
        assert "working as security-testing/operator" in stack.log_text(tid)

        out = stack.post(f"/sessions/{tid}/event", {"kind": "scope", "tool": "Bash", "tool_input": {"command": "nuclei -u https://example.com -severity high"}})
        assert out["decision"] == "deny" and "example.com is outside this project's declared targets (127.0.0.1:8000)" in out["message"]
        assert stack.post(f"/sessions/{tid}/event", {"kind": "scope", "tool": "Bash", "tool_input": {"command": "nmap -sV -p 8000 127.0.0.1"}})["decision"] == "pass"
        perm = stack.post(f"/sessions/{tid}/event", {"kind": "permission", "tool": "Bash", "tool_input": {"command": "curl http://10.9.9.9/admin"}, "can_decide": True})
        assert perm["decision"] == "deny" and "10.9.9.9" in perm["message"], "an out-of-scope action is refused before it reaches you"
        assert "refused (outside the declared targets: example.com)" in stack.log_text(tid)
        ask = stack.post(f"/sessions/{tid}/event", {"kind": "permission", "tool": "Bash", "tool_input": {"command": "ls"}, "can_decide": True})
        assert ask["decision"] == "ask", "even a harmless command waits for you"
        stack.post(f"/tasks/{tid}/cancel")

        other = stack.post("/sessions", {"project": "guarded", "spec": "Session test", "origin": "test"})["id"]
        stack.wait_for(lambda: stack.state(other) == "running", 40, "an ordinary session")
        free = stack.post(f"/sessions/{other}/event", {"kind": "scope", "tool": "Bash", "tool_input": {"command": "curl https://example.com"}})
        assert free["decision"] == "pass", "scope applies to security-testing runs only"
        stack.post(f"/tasks/{other}/cancel")
    finally:
        stack.http.delete("/projects/guarded")
        stack.post("/catalog/packs/security-testing", {"enabled": False})
