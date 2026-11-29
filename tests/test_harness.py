"""Harnesses declared in config: command-line templates and Agent Client Protocol agents, and what an agent
definition adds to any harness (endpoint, env, flags)."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from hiveswarm.workers import acp, adapters, harness

FAKES = Path(__file__).resolve().parent / "fakes"


def _task(spec: str = "Append a note to add.py") -> dict:
    return {"id": "t1", "project": "demo", "spec": spec, "acceptance": "", "kind": "task", "base_ref": "HEAD", "repo_path": ""}


def test_templates_drop_what_has_no_value():
    t = ["aider", "--yes", "--model", "{model}", "--reasoning={effort}", "--message", "{prompt}"]
    assert harness.expand(t, {"model": "", "effort": "", "prompt": "do it"}) == ["aider", "--yes", "--message", "do it"]
    assert harness.expand(t, {"model": "gpt", "effort": "high", "prompt": "x"}) == \
        ["aider", "--yes", "--model", "gpt", "--reasoning=high", "--message", "x"]
    assert harness.expand(["run", "{unknown}", "{cwd}/x"], {"cwd": "/w"}) == ["run", "{unknown}", "/w/x"]


def test_a_harness_table_is_validated():
    ok = harness.normalize("aider", {"headless": ["aider", "{prompt}"], "models": ["a", "b"], "env": {"X": 1}})
    assert ok == {"kind": "cli", "headless": ["aider", "{prompt}"], "binary": "aider", "models": ["a", "b"], "env": {"X": "1"}}
    assert harness.normalize("goose", {"kind": "acp", "command": ["goose", "acp"]})["binary"] == "goose"
    for name, raw, why in [("Bad Name", {"headless": ["x"]}, "name"), ("codex", {"headless": ["x"]}, "built-in"),
                           ("x", {"kind": "mcp", "command": ["x"]}, "kind"), ("x", {}, "headless"),
                           ("x", {"kind": "acp"}, "command"), ("x", {"headless": "x --y"}, "list")]:
        with pytest.raises(harness.HarnessError, match=why):
            harness.normalize(name, raw)
    listed = harness.listing({"good": {"headless": ["g"]}, "bad": {"kind": "acp"}})
    assert "error" not in listed["good"] and "command" in listed["bad"]["error"]


def test_an_endpoint_becomes_the_environment_the_clis_read(monkeypatch):
    monkeypatch.setenv("ROUTER_KEY", "sk-test")
    openai = harness.extra_env({"base_url": "http://router/v1", "key_env": "ROUTER_KEY", "env": {"EXTRA": "1"}})
    assert openai == {"OPENAI_BASE_URL": "http://router/v1", "OPENAI_API_BASE": "http://router/v1", "OPENAI_API_KEY": "sk-test", "EXTRA": "1"}
    anth = harness.extra_env({"base_url": "http://gw", "api_format": "anthropic", "key_env": "ROUTER_KEY"})
    assert anth == {"ANTHROPIC_BASE_URL": "http://gw", "ANTHROPIC_AUTH_TOKEN": "sk-test"}
    assert harness.extra_env({"model": "x"}) == {}
    assert adapters.codex_endpoint_args({"base_url": "http://router/v1", "key_env": "ROUTER_KEY"})[1] == 'model_provider="hiveswarm"'
    assert adapters.codex_endpoint_args({"base_url": "http://gw", "api_format": "anthropic"}) == []


def test_a_command_line_harness_runs_a_task(tmp_path):
    tool = tmp_path / "mytool"
    tool.write_text("#!/bin/sh\necho \"model=$2 router=$OPENAI_BASE_URL flag=$5\" >> add.py\ncat >> add.py\n")
    tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "add.py").write_text("def add(a, b):\n    return a + b\n")
    added, errors = harness.register({"mytool": {"headless": [str(tool), "--model", "{model}", "--cwd", "{cwd}"], "prompt": "stdin",
                                                 "interactive": [str(tool), "--model", "{model}"]},
                                      "broken": {"kind": "acp"}})
    try:
        assert added == ["mytool"] and "broken" in errors
        fn = adapters.ADAPTERS["mytool"]
        cfg = {"model": "m1", "base_url": "http://router/v1", "flags": ["--fast"]}
        adapters.set_run_env(harness.extra_env(cfg))
        res = fn(_task(), str(wt), "", cfg)
        adapters.set_run_env(None)
        assert res["ok"], res
        text = (wt / "add.py").read_text()
        assert "model=m1 router=http://router/v1 flag=--fast" in text and "## Task" in text, text
        assert fn.session_argv({"model": "m2"}, "hello", "auto") == [str(tool), "--model", "m2", "hello"]
        assert fn.session_argv({}, "", "auto") == [str(tool)]
    finally:
        harness.register({})
    assert "mytool" not in adapters.ADAPTERS and "claude_code" in adapters.ADAPTERS


def test_an_acp_agent_runs_a_task_through_the_protocol(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "add.py").write_text("def add(a, b):\n    return a + b\n")
    harness.register({"fakeacp": {"kind": "acp", "command": [sys.executable, str(FAKES / "acp-agent")]}})
    try:
        seen: list[tuple[str, str]] = []
        res = adapters.ADAPTERS["fakeacp"](_task(), str(wt), "", {"model": "fake-large", "effort": "high"},
                                           emit=lambda kind, text: seen.append((kind, text)))
        assert res["ok"] and res["outcome"] == "done", res
        assert "# acp agent (fake-large, high) was here" in (wt / "add.py").read_text()
        kinds = [k for k, _ in seen]
        assert "tool" in kinds and "result" in kinds and "msg" in kinds and "think" in kinds, seen
        assert any("model=fake-large" in t and "thought_level=high" in t for k, t in seen if k == "status"), seen
        assert "Changed: add.py" in res["log"]
    finally:
        harness.register({})


def test_an_acp_client_keeps_the_agent_inside_its_directory(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    outside = tmp_path / "outside.txt"
    said: list[str] = []
    c = acp.Client([sys.executable, str(FAKES / "acp-agent")], str(wt), on_permission=lambda p: acp.pick(p["options"], acp.ALLOW),
                   on_update=lambda u: said.append(acp.text_of(u.get("content"))) if u.get("sessionUpdate") == "agent_message_chunk" else None)
    c.start()
    try:
        sid, setup = acp.open_session(c, str(wt), acp.mcp_servers({"hiveswarm": {"command": "hiveswarm-mcp", "args": [], "env": {"HIVESWARM_ROLE": "chat"}}}))
        assert [o["category"] for o in setup["configOptions"]] == ["model", "thought_level", "mode"]
        c.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": "mcp?"}]}, timeout=20)
        assert json.loads(said[-1].split(": ", 1)[1]) == [{"name": "hiveswarm", "env": {"HIVESWARM_ROLE": "chat"}}]
        c.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": "write ../outside.txt"}]}, timeout=20)
        assert said[-1] == "could not write it" and not outside.exists()
        c.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": "write inside.txt"}]}, timeout=20)
        assert said[-1] == "wrote it" and (wt / "inside.txt").exists()
    finally:
        c.close()


def test_the_acp_console_holds_a_conversation_and_a_read_only_one_refuses_writes(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    cfg = {"command": [sys.executable, str(FAKES / "acp-agent")], "cwd": str(wt), "label": "fake", "model": "fake-large",
           "system_prompt": "You are the chat agent.", "prompt": "system?", "read_only": True}
    path = tmp_path / "console.json"
    path.write_text(json.dumps(cfg))
    r = subprocess.run([sys.executable, "-m", "hiveswarm.workers.acp", "console", str(path)], input="config?\nwrite x.txt\n/exit\n",
                       capture_output=True, text=True, timeout=60, env={**os.environ, "FAKE_STEP": "0"})
    out = r.stdout
    assert r.returncode == 0, r.stderr
    assert "Agent Client Protocol · new session · model=fake-large · read-only" in out
    assert "began: 'You are the chat agent." in out, out
    assert '"model": "fake-large"' in out
    assert "declined (this agent only reads): Edit x.txt" in out and "could not write it" in out
    assert not (wt / "x.txt").exists()
