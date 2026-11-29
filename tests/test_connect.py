"""Connections: API endpoints and declared harnesses on the hub, one agent definition for every role, the chat agent
on something other than Claude Code, plain shell tiles, and routing that respects a model's context length."""
from __future__ import annotations

import sys
import time
import tomllib
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import make_repo, needs_tmux  # noqa: E402
from hiveswarm import machine  # noqa: E402

HOST = machine.name()
ACP = {"name": "fakeacp", "kind": "acp", "command": ["acp-agent"], "note": "the test suite's ACP agent"}
ROUTER = {"name": "router", "format": "openai", "base_url": "http://127.0.0.1:9/v1", "key_env": "ROUTER_KEY",
          "models": {"qwen/qwen3-coder": 262144, "fake-large": 64000}}
MIXED = {"name": "mixed", "note": "an ACP agent leads and codes, through an endpoint",
         "lead": {"adapter": "fakeacp", "model": "fake-large"},
         "coders": [{"adapter": "fakeacp", "model": "fake-large", "effort": "high", "endpoint": "router",
                     "env": {"FAKE_STEP": "0.01"}, "flags": ["--from-definition"], "timeout": 240, "permission_mode": "ask", "count": 1}]}
CODER = "mixed-fakeacp-fake-large-high-router"


def _screen(stack, tid: str) -> str:
    cid = stack.post(f"/sessions/{tid}/send", {"screen": True, "lines": 80})["command_id"]
    for _ in range(40):
        c = stack.get(f"/sessions/commands/{cid}")
        if c.get("done_at"):
            return c.get("result") or ""
        time.sleep(0.25)
    return ""


def _agent(stack, name: str):
    return next((a for a in stack.get("/agents") if a["agent_id"] == name), None)


def _worker_toml(stack) -> dict:
    return tomllib.loads((stack.home / "worker.toml").read_text())


def test_toml_keys_are_quoted_when_they_must_be(tmp_path):
    from hiveswarm import tomledit
    p = tmp_path / "c.toml"
    p.write_text("[daemon]\nport = 1\n")
    tomledit.write_section(p, "endpoints.router", {"format": "openai", "models": {"qwen/qwen3-coder": 262144, "gpt-5.5": 400000, "plain": 1}})
    doc = tomllib.loads(p.read_text())
    assert doc["endpoints"]["router"]["models"] == {"qwen/qwen3-coder": 262144, "gpt-5.5": 400000, "plain": 1}
    assert 'plain = 1' in p.read_text() and '"qwen/qwen3-coder" = 262144' in p.read_text()
    tomledit.update_section(p, "endpoints.router", {"models": {"a b": 2}})
    assert tomllib.loads(p.read_text())["endpoints"]["router"]["models"] == {"a b": 2}


def test_context_filter_skips_models_that_cannot_hold_the_task(monkeypatch):
    from hiveswarm.router import roundrobin as rr
    monkeypatch.setattr(rr, "load", lambda: type("C", (), {"get": staticmethod(lambda k, d=None: d)})())
    alive = [{"agent_id": "small", "context": 8000}, {"agent_id": "big", "context": 200000}, {"agent_id": "unknown", "context": None}]
    short = {"id": "t1", "spec": "Add a docstring", "acceptance": None}
    long = {"id": "t2", "spec": "x" * 70000, "acceptance": None}
    rr.REASONS.clear()
    assert rr._context_filter(short, ["small", "big", "unknown"], alive) == ["small", "big", "unknown"]
    assert rr._context_filter(long, ["small", "big", "unknown"], alive) == ["big", "unknown"], "an agent that states no length is assumed to fit"
    assert "not small (8000)" in rr.REASONS["t2"]
    rr.REASONS.clear()
    assert rr._context_filter(long, ["small"], alive) == ["small"], "when nothing fits, the roomiest still gets it"
    assert "no agent states that much" in rr.REASONS["t2"]
    assert rr.tokens_needed(long) == 20000 + rr.RESERVE_TOKENS


@needs_tmux
def test_endpoints_harnesses_and_one_definition(stack, app_server):
    http = httpx.Client(base_url=app_server.url, timeout=60)
    assert stack.http.post("/endpoints", json={**ROUTER, "format": "grpc"}).status_code == 400
    assert stack.http.post("/endpoints", json={**ROUTER, "key_env": "not a name"}).status_code == 400
    e = stack.post("/endpoints", ROUTER)
    assert e["models"]["qwen/qwen3-coder"] == 262144 and e["used_by"] == []
    assert "sk-" not in (stack.home / "config.toml").read_text(), "a key is never written to the hub's config"
    assert stack.http.post("/harnesses", json={"name": "claude_code", "kind": "acp", "command": ["x"]}).status_code == 400
    assert stack.http.post("/harnesses", json={"name": "nothing", "kind": "cli"}).status_code == 400
    assert stack.post("/harnesses", ACP)["spec"]["command"] == ["acp-agent"]
    listed = {h["name"]: h for h in stack.get("/harnesses")["harnesses"]}
    assert listed["claude_code"]["kind"] == "builtin" and listed["claude_code"]["chat"] and listed["codex"]["chat"]
    assert listed["fakeacp"]["kind"] == "acp" and listed["fakeacp"]["chat"] and listed["fakeacp"]["sessions"] and listed["fakeacp"]["declared"]
    assert not listed["cursor"]["chat"]

    bad = stack.http.post("/profiles", json={**MIXED, "coders": [{**MIXED["coders"][0], "endpoint": "nowhere"}]})
    assert bad.status_code == 400 and "no endpoint named nowhere" in bad.json()["detail"]
    r = stack.post("/profiles", MIXED)
    assert [c["agent_id"] for c in r["coders"]] == [CODER] and r["coders"][0]["endpoint"] == "router"
    assert stack.http.delete("/endpoints/router").status_code == 409, "an endpoint a profile uses stays"
    assert stack.http.delete("/harnesses/fakeacp").status_code == 409

    repo = make_repo(stack.home / "repos" / "acpdemo")
    stack.post("/projects", {"name": "acpdemo", "repo_path": str(repo)})
    try:
        stack.post("/projects/acpdemo/settings", {"profile": "mixed"})
        wanted = stack.get("/profiles/wanted")
        assert wanted["harnesses"]["fakeacp"]["command"] == ["acp-agent"]
        t = wanted["tables"][CODER]
        assert t["base_url"] == ROUTER["base_url"] and t["key_env"] == "ROUTER_KEY" and t["api_format"] == "openai"
        assert t["context"] == 64000, "the endpoint knows the model's context length"
        m = http.post("/api/local/materialize").json()
        assert "harness fakeacp added" in m["changes"] and f"{CODER} added ×1" in m["changes"], m
        doc = _worker_toml(stack)
        assert doc["harnesses"]["fakeacp"]["managed"] is True
        table = doc["agents"][CODER]
        assert table["env"] == {"FAKE_STEP": "0.01"} and table["flags"] == ["--from-definition"] and table["timeout"] == 240
        assert set(table["defined"]) >= {"endpoint", "base_url", "context", "env", "flags", "timeout"}
        assert http.post("/api/local/materialize").json()["changes"] == [], "a second run changes nothing"

        stack.wait_for(lambda: (_agent(stack, CODER) or {}).get("alive"), 40, "the worker to register an agent on a declared harness")
        assert _agent(stack, CODER)["context"] == 64000 and _agent(stack, CODER)["provider"] == "fakeacp"

        tid = stack.post("/tasks", {"project": "acpdemo", "spec": "Append a note to add.py", "acceptance": "python3 -c 'import add'", "origin": "test"})["id"]
        stack.wait_for(lambda: stack.state(tid) in ("done", "failed"), 90, "the ACP coder to finish")
        assert stack.state(tid) == "done", stack.log_text(tid)
        assert stack.task(tid)["attempts"][-1]["agent"] == CODER
        log = stack.log_text(tid)
        assert "model=fake-large" in log and "Edit add.py" in log, log

        lead = stack.post("/leads", {"project": "acpdemo"})
        stack.wait_for(lambda: stack.state(lead["id"]) == "running" and stack.session(lead["id"]).get("turn") == "idle", 60, "the ACP lead to finish its first turn")
        assert stack.session(lead["id"])["agent"] == "mixed-lead"
        stack.post(f"/sessions/{lead['id']}/send", {"text": "mcp?"})
        stack.wait_for(lambda: "mcp servers:" in _screen(stack, lead["id"]), 30, "the ACP lead to answer")
        screen = _screen(stack, lead["id"])
        assert "fakeacp" in screen and "Agent Client Protocol" in screen and '"name": "hiveswarm"' in screen, screen
        assert "HIVESWARM_ROLE" not in screen.split("mcp servers:")[1], "a lead's MCP server runs in the lead role"
        stack.post(f"/sessions/{lead['id']}/send", {"text": "write my-secret.txt"})
        stack.wait_for(lambda: (stack.session(lead["id"]).get("attention") or {}).get("kind") == "permission", 30, "a risky ACP permission request to reach you")
        stack.post(f"/sessions/{lead['id']}/answer", {"choice": "approve"})
        stack.wait_for(lambda: "wrote it" in _screen(stack, lead["id"]), 30, "the approved edit to happen")
        stack.post(f"/tasks/{lead['id']}/cancel")

        big = stack.post("/tasks", {"project": "acpdemo", "spec": "Summarise this.\n" + "lorem ipsum " * 22000, "acceptance": "true", "origin": "test"})["id"]
        stack.wait_for(lambda: "context: about" in stack.log_text(big), 60, "the router to say the task does not fit")
        assert "no agent states that much" in stack.log_text(big)
        stack.post(f"/tasks/{big}/cancel")

        own = stack.post("/sessions", {"project": "acpdemo", "spec": "Look around", "agent": CODER, "origin": "test"})["id"]
        assert stack.session(own)["permission_mode"] == "ask", "a definition's permission mode is the default of its sessions"
        said = stack.post("/sessions", {"project": "acpdemo", "spec": "Look around", "agent": CODER, "permission_mode": "bypass", "origin": "test"})["id"]
        assert stack.session(said)["permission_mode"] == "bypass", "one asked for with the session wins"
        for sid in (own, said):
            stack.post(f"/tasks/{sid}/cancel")

    finally:
        stack.http.delete("/projects/acpdemo")
        http.post("/api/local/materialize")
    assert CODER not in _worker_toml(stack).get("agents", {})
    assert stack.http.delete("/profiles/mixed").json()["ok"]
    assert stack.http.delete("/endpoints/router").json()["ok"]
    assert "router" not in (tomllib.loads((stack.home / "config.toml").read_text()).get("endpoints") or {})


@needs_tmux
def test_chat_agent_on_an_acp_harness_and_shell_tiles(stack, app_server):
    http = httpx.Client(base_url=app_server.url, timeout=60)
    stack.post("/harnesses", ACP)
    http.post("/api/local/materialize")
    stack.wait_for(lambda: "harnesses: fakeacp" in stack.logs.read_text(), 40, "the worker to load the declared harness")
    assert stack.http.post("/settings", json={"chat": {"adapter": "cursor"}}).status_code == 400
    s = stack.post("/settings", {"chat": {"adapter": "fakeacp", "model": "fake-large", "effort": "high"}})
    assert s["chat"]["adapter"] == "fakeacp" and s["chat"]["model"] == "fake-large" and not s["chat"].get("error")
    try:
        chat = stack.post("/chats/home", {"fresh": True, "host": HOST})
        tid = chat["id"]
        stack.wait_for(lambda: stack.state(tid) == "running" and stack.session(tid).get("turn") == "idle", 60, "the ACP chat agent to open at its prompt")
        sess = stack.session(tid)
        assert sess["definition"]["adapter"] == "fakeacp" and sess.get("claude_session_id"), sess
        assert not sess.get("attention"), "a chat agent at its prompt is not waiting for anyone"
        first = _screen(stack, tid)
        assert "read-only" in first and "model=fake-large" in first, first
        stack.post(f"/sessions/{tid}/send", {"text": "mcp?"})
        stack.wait_for(lambda: "mcp servers:" in _screen(stack, tid), 30, "the chat agent to answer")
        assert '"HIVESWARM_ROLE": "chat"' in _screen(stack, tid) and tid in _screen(stack, tid)
        stack.post(f"/sessions/{tid}/send", {"text": "system?"})
        stack.wait_for(lambda: "first prompt was" in _screen(stack, tid), 30, "the system prompt to have gone ahead of the first message")
        stack.post(f"/sessions/{tid}/send", {"text": "write notes.txt"})
        stack.wait_for(lambda: "could not write it" in _screen(stack, tid), 30, "a chat agent's edit to be refused")
        assert "this agent only reads" in _screen(stack, tid)
        assert not (stack.session(tid).get("attention") or {}), "a refused edit asks nobody"

        shell = stack.post("/shells", {"host": HOST})
        sid = shell["id"]
        stack.wait_for(lambda: stack.state(sid) == "running" and stack.session(sid).get("tmux"), 40, "the shell tile to open")
        assert stack.session(sid)["role"] == "shell" and stack.session(sid)["agent"] == chat["agent"]
        stack.post(f"/sessions/{sid}/send", {"text": "echo shell-$((40+2)) && pwd"})
        stack.wait_for(lambda: "shell-42" in _screen(stack, sid), 30, "the shell to run a command")
        assert not (stack.session(sid).get("attention") or {}), "nothing a shell prints asks for attention"
        stack.post(f"/shells/{sid}/close")
        stack.wait_for(lambda: stack.state(sid) == "abandoned", 20, "the shell to close")
        own = stack.post("/shells", {"host": HOST})["id"]
        stack.wait_for(lambda: stack.state(own) == "running" and stack.session(own).get("tmux"), 40, "a second shell")
        stack.post(f"/sessions/{own}/send", {"text": "exit"})
        stack.wait_for(lambda: stack.state(own) == "done", 30, "a shell that exits by itself to end cleanly")
    finally:
        stack.post("/settings", {"chat": {"adapter": "claude_code"}})
        for t in stack.get("/sessions", limit=200):
            if (t.get("session") or {}).get("role") in ("chat", "shell") and t["state"] not in ("done", "failed", "abandoned"):
                stack.post(f"/tasks/{t['id']}/cancel")
    assert stack.get("/settings")["chat"]["adapter"] == "claude_code"
    stack.http.delete("/harnesses/fakeacp")
    http.post("/api/local/materialize")
    assert "fakeacp" not in (_worker_toml(stack).get("harnesses") or {})
