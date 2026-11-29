from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

import httpx

from .. import machine, netlog
from . import adapters
from . import harness as harnesses
from .session_host import SessionHost, hook_settings, kill_window, window_alive

log = logging.getLogger("hiveswarm.worker")
SESSION_HOST: SessionHost | None = None


def _cfg_path(path: str | None) -> Path:
    candidates = [path, os.environ.get("HIVESWARM_WORKER_CONFIG"), str(Path.home() / ".hiveswarm" / "worker.toml"),
                  str(Path.home() / ".config" / "hiveswarm" / "worker.toml"), str(Path.home() / ".config" / "hivemind" / "worker.toml")]
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    raise FileNotFoundError("no worker.toml found; run `hm init` or see docs/config.md")


def _load_cfg(path: str | None) -> dict[str, Any]:
    p = _cfg_path(path)
    with open(p, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_path"] = str(p)
    cfg["_mtime"] = p.stat().st_mtime
    return cfg


def agent_profile(agent_id: str, acfg: dict[str, Any], session_host: bool) -> dict[str, Any] | None:
    """What a `[agents.<name>]` table means for registration, or None (with a reason logged) when it cannot run here."""
    if acfg.get("enabled", True) is False:
        return None
    adapter_name = acfg.get("adapter", agent_id)
    if adapter_name not in adapters.ADAPTERS:
        log.warning("skipping %s: unknown adapter %r (available: %s)", agent_id, adapter_name, ", ".join(sorted(adapters.ADAPTERS)))
        return None
    binary = acfg.get("binary") or adapters.BINARIES.get(adapter_name, agent_id)
    if not adapters.which(binary):
        log.warning("skipping %s: %s not on PATH", agent_id, binary)
        return None
    caps = list(adapters.CAPABILITIES.get(adapter_name, []))
    if session_host:
        caps.append("sessions")
    declared = getattr(adapters.ADAPTERS[adapter_name], "harness", None) is not None
    if acfg.get("effort") and adapter_name not in adapters.EFFORT_FLAGS and not declared:
        log.info("%s: the %s CLI has no effort setting; `effort` is ignored", agent_id, adapter_name)
    return {"caps": caps, "provider": adapter_name, "configured": max(0, int(acfg.get("concurrency", 1))),
            "model": acfg.get("model"), "effort": acfg.get("effort"), "profile": acfg.get("profile") or None,
            "context": int(acfg["context"]) if str(acfg.get("context") or "").isdigit() else None}


CHAT_PROFILE = "_chat"
_CHAT_SKIP = {"model", "effort", "concurrency", "enabled", "profile", "timeout"}


def chat_agent_id(host: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (host or "").lower()).strip("-")[:40]
    return f"chat-{slug}" if slug else "chat"


CHAT_BUILTIN = ("claude_code", "codex")


def chat_capable(adapter: str) -> bool:
    """Whether a harness can be the chat agent here: Claude Code, Codex, or a declared ACP harness."""
    fn = adapters.ADAPTERS.get(adapter)
    return adapter in CHAT_BUILTIN or (getattr(fn, "harness", None) or {}).get("kind") == "acp"


def chat_acfg(cfg: dict[str, Any], definition: dict[str, Any] | None = None) -> dict[str, Any]:
    """How this machine runs its chat agent: the harness the hub's definition names (Claude Code when it names
    none), with the sign-in and settings of the machine's own table for that harness (`[agents.claude_code]`, or the
    first table on it), overridden by an optional `[chat]` table here and then by the definition itself. The model,
    effort and the rest of the definition are one setting on the hub and come with each chat session."""
    definition = {k: v for k, v in (definition or {}).items() if v not in (None, "", [], {})}
    adapter = str(definition.get("adapter") or "claude_code")
    agents = cfg.get("agents") or {}
    base: dict[str, Any] = {}
    t = agents.get(adapter)
    if isinstance(t, dict) and t.get("adapter", adapter) == adapter and not t.get("profile"):
        base = t
    else:
        for name, t in agents.items():
            if isinstance(t, dict) and t.get("adapter", name) == adapter and not t.get("profile"):
                base = t
                break
    out = {k: v for k, v in base.items() if k not in _CHAT_SKIP and not isinstance(v, dict)}
    out.update({k: v for k, v in (cfg.get("chat") or {}).items() if k not in _CHAT_SKIP and k != "adapter"})
    out.update(definition)
    out["adapter"] = adapter
    return out


def implicit_agents(cfg: dict[str, Any], host: str, session_host: bool) -> dict[str, dict[str, Any]]:
    """Agents a worker serves without a table in worker.toml. There is one: the chat agent, on a worker that has tmux
    and serves Claude Code (an enabled table on that adapter, or no tables at all), unless `[chat] enabled = false`;
    `[chat] enabled = true` asks for it without such a table. A second worker on the same machine that runs other
    agents therefore does not claim the machine's chat agent. The hub sets how many lanes it runs (one per chat
    agent that is open, plus a spare)."""
    out: dict[str, dict[str, Any]] = {}
    agents = cfg.get("agents") or {}
    enabled = (cfg.get("chat") or {}).get("enabled")
    serves_claude = not agents or any(isinstance(a, dict) and a.get("adapter", n) == "claude_code" and a.get("enabled", True) is not False
                                      for n, a in agents.items())
    if not session_host or enabled is False:
        return out
    provider = None
    if (serves_claude or enabled is True) and shutil.which("claude"):
        provider = "claude_code"
    elif not shutil.which("claude"):
        # A machine without Claude Code still gets a chat agent when it has another harness that can be one: Codex,
        # or an ACP agent declared under [harnesses.*]. Which of them runs is the hub's setting, sent with each chat.
        served = {str(a.get("adapter", n)) for n, a in agents.items() if isinstance(a, dict) and a.get("enabled", True) is not False}
        for name in sorted(adapters.ADAPTERS, key=lambda n: (n != "codex", n)):
            if chat_capable(name) and (not agents or name in served or enabled is True) and adapters.which(adapters.BINARIES.get(name, name)):
                provider = name
                break
    if provider:
        out[chat_agent_id(host)] = {"caps": ["sessions", "chat"], "provider": provider, "configured": 2,
                                    "model": None, "effort": None, "profile": CHAT_PROFILE}
    return out


def agent_cfg(cfg: dict[str, Any], agent_id: str) -> dict[str, Any]:
    acfg = (cfg.get("agents") or {}).get(agent_id)
    if acfg is None and agent_id == chat_agent_id(machine.name()):
        return chat_acfg(cfg)
    return acfg or {}


class Client:
    """One pooled, keep-alive connection set to the hub daemon for the whole worker. Every call used to open a
    fresh TCP connection (and resolve the hostname again); with several lanes shipping logs twice a second that was
    thousands of short-lived connections an hour through WSL2's NAT, which is exactly the kind of churn that upsets
    Windows networking. Now a handful of connections stay open and are reused."""

    def __init__(self, url: str, token: str | None):
        self.url = url.rstrip("/")
        self.h = {"Authorization": f"Bearer {token}"} if token else {}
        self.logs_supported = True
        self._warned = False
        self.netlog = netlog.NetLog("worker")
        self._http = netlog.LoggedClient(self.netlog, base_url=self.url, headers=self.h, timeout=60,
                                         limits=httpx.Limits(max_connections=12, max_keepalive_connections=8, keepalive_expiry=120))

    def post(self, path: str, body: dict[str, Any], timeout: int = 60) -> Any:
        r = self._http.post(path, json=body, timeout=timeout)
        r.raise_for_status()
        return r.json() if r.content else None

    def get(self, path: str, timeout: int = 60, **params: Any) -> Any:
        r = self._http.get(path, params={k: v for k, v in params.items() if v is not None}, timeout=timeout)
        r.raise_for_status()
        return r.json() if r.content else None

    def log_batch(self, task_id: str, entries: list[dict[str, Any]]) -> None:
        if not self.logs_supported or not entries:
            return
        try:
            r = self._http.post(f"/tasks/{task_id}/log", json={"entries": entries}, timeout=10)
            if r.status_code in (404, 405, 422) and "no such task" not in r.text:
                self.logs_supported = False
                if not self._warned:
                    self._warned = True
                    log.warning("the hub daemon doesn't accept live logs yet (HTTP %s); "
                                "update it with the TUI runbook's Phase 1 to see agent output live", r.status_code)
        except Exception:
            pass


class LogShipper:
    def __init__(self, client: Client, task_id: str, agent: str, interval: float = 0.5):
        self.client = client
        self.task_id = task_id
        self.agent = agent
        self.interval = interval
        self._buf: list[dict[str, str]] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def emit(self, kind: str, text: str) -> None:
        with self._lock:
            self._buf.append({"source": f"{self.agent}:{kind}", "chunk": text, "ts": round(time.time(), 3)})

    def _flush(self) -> None:
        with self._lock:
            batch, self._buf = self._buf, []
        for i in range(0, len(batch), 200):
            self.client.log_batch(self.task_id, batch[i:i + 200])

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self._flush()

    def close(self) -> None:
        self._stop.set()
        self._t.join(timeout=2)
        self._flush()


_GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]
_mirror_locks: dict[str, threading.Lock] = {}
_mirror_guard = threading.Lock()


def _mirror_lock(project: str) -> threading.Lock:
    with _mirror_guard:
        return _mirror_locks.setdefault(project, threading.Lock())


def _git(*args: str, cwd: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *_GIT_SAFE, *args], cwd=cwd, capture_output=True, text=True, timeout=300, check=check)


_JUNK = ["__pycache__/", "*.pyc", ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", ".venv/", "venv/",
         "node_modules/", ".hiveswarm.*", "*.egg-info/", ".coverage", "htmlcov/", ".cache/"]


def _ensure_mirror(root: Path, project: str, remote: str) -> Path:
    mirror = root / "mirrors" / project
    if not (mirror / ".git").exists():
        mirror.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--no-checkout", remote, str(mirror))
    else:
        _git("fetch", "--prune", "origin", cwd=str(mirror))
    exclude = mirror / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text() if exclude.exists() else ""
    missing = [j for j in _JUNK if j not in existing.splitlines()]
    if missing:
        exclude.write_text(existing.rstrip("\n") + "\n" + "\n".join(missing) + "\n")
    return mirror


def _worktree(root: Path, mirror: Path, task_id: str, base_ref: str, keep: bool = False) -> Path:
    wt = root / "worktrees" / task_id
    if keep and (wt / ".git").exists():
        return wt
    if wt.exists():
        _git("worktree", "remove", "--force", str(wt), cwd=str(mirror), check=False)
        shutil.rmtree(wt, ignore_errors=True)
    wt.parent.mkdir(parents=True, exist_ok=True)
    ref = base_ref if base_ref != "HEAD" else "origin/HEAD"
    if base_ref != "HEAD" and _git("rev-parse", "--verify", "--quiet", ref, cwd=str(mirror), check=False).returncode != 0:
        if _git("rev-parse", "--verify", "--quiet", f"origin/{base_ref}", cwd=str(mirror), check=False).returncode == 0:
            ref = f"origin/{base_ref}"
    _git("worktree", "add", "-B", f"hiveswarm/{task_id}", str(wt), ref, cwd=str(mirror))
    return wt


def _commit_and_push(mirror: Path, wt: Path, task_id: str) -> tuple[str | None, str]:
    _git("add", "-A", cwd=str(wt))
    status = _git("status", "--porcelain", cwd=str(wt)).stdout.strip()
    if not status:
        return None, ""
    _git("-c", "user.name=hiveswarm", "-c", "user.email=hiveswarm@localhost",
         "commit", "-q", "-m", f"hiveswarm: {task_id}", cwd=str(wt))
    branch = f"hiveswarm/{task_id}"
    _git("push", "-f", "origin", f"{branch}:{branch}", cwd=str(wt))
    stat = _git("diff", "--stat", "HEAD~1", cwd=str(wt), check=False).stdout.strip()
    return branch, stat


SKILLS_DIR = ".hiveswarm/skills"


def worker_mcp_config(cfg: dict[str, Any], task: dict[str, Any], acfg: dict[str, Any] | None = None) -> str:
    """The MCP servers of a headless run: Hiveswarm's own in the worker role (the issue tracker and mail, nothing
    that dispatches or merges), then the ones the agent's definition names."""
    binary = shutil.which("hiveswarm-mcp")
    servers: dict[str, Any] = {}
    if binary:
        servers["hiveswarm"] = {"type": "stdio", "command": binary, "args": [], "env": {
            "HIVESWARM_URL": cfg.get("daemon_url") or os.environ.get("HIVESWARM_URL") or "http://127.0.0.1:7778",
            "HIVESWARM_TOKEN": cfg.get("token") or os.environ.get("HIVESWARM_TOKEN") or "",
            "HIVESWARM_ROLE": "worker", "HIVESWARM_TASK": task["id"], "HIVESWARM_PROJECT": task["project"],
            "HIVESWARM_ORIGIN": f"worker {task['id'][:8]}"}}
    own = (acfg or {}).get("mcp_servers")
    for name, s in (own.items() if isinstance(own, dict) else []):
        if name != "hiveswarm" and isinstance(s, dict) and s.get("command"):
            servers[str(name)] = {"type": "stdio", "command": str(s["command"]), "args": [str(a) for a in s.get("args") or []],
                                  "env": {str(k): str(v) for k, v in (s.get("env") or {}).items()}}
    return json.dumps({"mcpServers": servers}) if servers else ""


def specialist_setup(wt: Path, mirror: Path, spec: dict[str, Any]) -> str:
    """Give one run its specialist: write the specialist's skills into the worktree (in a folder git never adds) and
    return its role card for the top of the prompt. Nothing is installed for any other run."""
    skills = spec.get("skills") or {}
    card = str(spec.get("card") or "").strip()
    if not skills:
        return card
    try:
        common = _git("rev-parse", "--git-common-dir", cwd=str(wt), check=False).stdout.strip()
        info = (Path(common) if os.path.isabs(common) else Path(wt) / common) / "info"
        info.mkdir(parents=True, exist_ok=True)
        exclude = info / "exclude"
        have = exclude.read_text() if exclude.exists() else ""
        if ".hiveswarm/" not in have.split():
            exclude.write_text(have.rstrip("\n") + ("\n" if have.strip() else "") + ".hiveswarm/\n")
        for name, files in skills.items():
            for rel, text in (files if isinstance(files, dict) else {"SKILL.md": str(files)}).items():
                p = (Path(wt) / SKILLS_DIR / name / rel).resolve()
                if Path(wt).resolve() not in p.parents:
                    continue
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
    except Exception as e:
        log.warning("could not write the specialist's skills into %s: %s", wt, e)
        return card
    return (card + f"\n\nYour skills are in `{SKILLS_DIR}/` in this directory (one folder each, never committed). "
                   "Read a skill's SKILL.md before you do the kind of work its description names.")


def _heartbeat_loop(client: Client, agent_id: str, task_id: str, stop: threading.Event,
                    cancel: threading.Event) -> None:
    while not stop.wait(15):
        try:
            out = client.post("/heartbeat", {"agent_id": agent_id, "task_id": task_id}, timeout=15)
            if isinstance(out, dict) and out.get("cancelled"):
                log.info("task %s cancelled from daemon; stopping %s", task_id, agent_id)
                cancel.set()
                return
        except Exception as e:
            log.warning("heartbeat failed: %s", e)


def _session_of(task: dict[str, Any]) -> dict[str, Any]:
    try:
        return json.loads(task.get("session") or "{}")
    except Exception:
        return {}


def run_session_task(client: Client, cfg: dict[str, Any], agent_id: str, claim: dict[str, Any]) -> None:
    task = claim["task"]
    task["ruleset"] = claim.get("ruleset")
    task["budget"] = claim.get("budget")
    aid = claim["attempt_id"]
    sess = _session_of(task)
    root = Path(os.path.expanduser(cfg.get("root", "~/.hiveswarm"))).resolve()
    hub_ssh = cfg.get("hub_ssh") or cfg.get("spark_ssh") or claim.get("hub_ssh") or claim.get("spark_ssh") or ""
    remote = f"{hub_ssh}:{task['repo_path']}" if hub_ssh else task["repo_path"]
    acfg = agent_cfg(cfg, agent_id)
    if SESSION_HOST is None:
        client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error",
                                  "log": "this worker has no tmux; interactive sessions need tmux installed"})
        return
    stop = threading.Event()
    cancel = adapters.cancel_event()
    cancel.clear()
    ship = LogShipper(client, task["id"], agent_id)
    hb = threading.Thread(target=_heartbeat_loop, args=(client, agent_id, task["id"], stop, cancel), daemon=True)
    hb.start()
    live_ref: dict[str, Any] = {}
    task["specialist"] = claim.get("specialist")
    if sess.get("role") in ("chat", "shell"):
        # A chat agent has no repository: it runs in a directory of its own (kept, so `claude --resume` finds the
        # conversation again) and ends without a branch. A shell is the user's own terminal: it opens in the
        # project's local copy when this machine keeps one, else in the home directory.
        shell = sess.get("role") == "shell"
        home = shell_dir(cfg, task["project"]) if shell else chat_dir(root, task["id"])
        try:
            home.mkdir(parents=True, exist_ok=True)
            if shell:
                acfg = {"adapter": "shell"}
            else:
                acfg = chat_acfg(cfg, sess.get("definition") or {"model": sess.get("model"), "effort": sess.get("effort")})
                binary = acfg.get("binary") or adapters.BINARIES.get(acfg["adapter"], acfg["adapter"])
                if acfg["adapter"] not in adapters.ADAPTERS or not chat_capable(acfg["adapter"]) or not adapters.which(binary):
                    raise RuntimeError(f"the chat agent is set to run on {acfg['adapter']}, which this machine ({machine.name()}) "
                                       f"does not have ({binary} is not on PATH or the harness is not declared); "
                                       "change it under Control → Profiles → Chat agent")
            log.info("chat %s: starting on %s", task["id"], agent_id)
            outcome = SESSION_HOST.run_session(agent_id, acfg, task, sess, aid, home, home, ship, cancel)
            log.info("chat %s: %s", task["id"], outcome)
            _end_session(client, task, aid, agent_id, outcome, home, home, ship, SESSION_HOST.last_window())
        except Exception as e:
            log.error("chat %s: crashed: %s", task["id"], e)
            ship.emit("status", f"session host crashed: {e}")
            try:
                client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error", "log": str(e)[:2000]})
            except Exception:
                pass
        finally:
            stop.set()
            ship.close()
        return
    try:
        with _mirror_lock(task["project"]):
            mirror = _ensure_mirror(root, task["project"], remote)
            wt = _worktree(root, mirror, task["id"], task["base_ref"], keep=bool(sess.get("resume")))
        log.info("session %s: %s starting in %s", task["id"], agent_id, wt)
        if (task.get("specialist") or {}).get("card") and not sess.get("resume"):
            task["specialist_card"] = specialist_setup(wt, mirror, task["specialist"])
        watch_stop = threading.Event()
        threading.Thread(target=adapters.watch_changes, args=(str(wt), ship.emit, watch_stop), daemon=True).start()
        try:
            outcome = SESSION_HOST.run_session(agent_id, acfg, task, sess, aid, wt, mirror, ship, cancel)
        finally:
            watch_stop.set()
        live_ref["win"] = (sess.get("tmux") or "")
        log.info("session %s: %s -> %s", task["id"], agent_id, outcome)
        _end_session(client, task, aid, agent_id, outcome, mirror, wt, ship, SESSION_HOST.last_window())
    except Exception as e:
        log.error("session %s: crashed: %s", task["id"], e)
        ship.emit("status", f"session host crashed: {e}")
        ship.close()
        try:
            client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error", "log": str(e)[:2000]})
        except Exception:
            pass
    finally:
        stop.set()
        ship.close()


def shell_dir(cfg: dict[str, Any], project: str) -> Path:
    """Where a shell tile opens: the project's local copy on this machine when there is one, else the home directory."""
    if project and project != "_home":
        from .local_copy import DEFAULT_ROOT
        raw = cfg.get("local_projects", DEFAULT_ROOT)
        base = Path(os.path.expanduser(raw or DEFAULT_ROOT))
        if raw and (base / project).is_dir():
            return (base / project).resolve()
    return Path.home()


def chat_dir(root: Path, tid: str) -> Path:
    """Where a chat agent runs. It sits beside the task worktrees so a `sandbox_wrapper`, which only lets agents
    run under `worktrees/`, accepts it; the name cannot collide with a task id."""
    return root / "worktrees" / f"chat-{tid}"


def _end_session(client: Client, task: dict[str, Any], aid: str, agent_id: str, outcome: str,
                 mirror: Path, wt: Path, ship: LogShipper, own_win: str | None = None) -> None:
    """Report how a session ended and close its window. `own_win` is the window this lane ran it in; the one on the
    hub's record is used only when that is unknown, because a session reopened in the meantime has a new one there."""
    win = None
    lead = False
    role = None
    home = False
    try:
        got = client.get(f"/sessions/{task['id']}")
        sess_now = got["session"] or {}
        win = sess_now.get("tmux")
        lead = bool(sess_now.get("lead"))
        role = sess_now.get("role")
        home = (got.get("task") or {}).get("project") == "_home"
    except Exception:
        role = _session_of(task).get("role")
    if own_win:
        win = own_win
    if role in ("chat", "shell"):
        # No branch and no verdict. A Home chat that was closed leaves nothing; a project's keeps its directory so
        # it can be reopened with its conversation. A shell leaves the directory it ran in exactly as it is.
        what = "chat agent" if role == "chat" else "shell"
        failed = outcome == "exited" and role == "chat"  # a shell that ends with a non-zero code just ended
        ship.emit("status", f"{what} exited with an error" if failed else f"{what} closed")
        ship.close()
        if outcome != "cancelled":
            try:
                client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error" if failed else "pass",
                                          "log": "the agent exited with a non-zero code" if failed else f"{what} closed"})
            except Exception as e:
                log.warning("%s %s: could not report the end: %s", what, task["id"], e)
        if win:
            kill_window(win)
        if role == "chat" and home and outcome == "cancelled":
            shutil.rmtree(wt, ignore_errors=True)
        return
    if outcome == "cancelled":
        ship.emit("status", "stopped (cancelled)")
        ship.close()
        if win:
            kill_window(win)
        return
    if outcome == "handoff":
        with _mirror_lock(task["project"]):
            branch, stat = _commit_and_push(mirror, wt, task["id"])
        ship.emit("status", f"handing off; saved {branch}" if branch else "handing off; no changes to save")
        ship.close()
        client.post(f"/sessions/{task['id']}/event", {"kind": "handed_off", "branch": branch, "host": machine.name()})
        if win:
            kill_window(win)
        return
    if outcome == "exited":
        ship.emit("status", "agent exited with an error; worktree kept for retry")
        ship.close()
        client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error",
                                  "log": "interactive agent exited with a non-zero code"})
        if win:
            kill_window(win)
        return
    with _mirror_lock(task["project"]):
        branch, stat = _commit_and_push(mirror, wt, task["id"])
    if not branch and lead:
        ship.emit("status", "lead session finished")
        ship.close()
        client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "pass",
                                  "log": "lead session finished (it dispatches work; it does not produce a branch itself)"})
    elif not branch:
        ship.emit("status", "finished, but the session made no changes")
        ship.close()
        client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "fail",
                                  "log": "session finished but made no changes"})
    else:
        ship.emit("status", f"finished; pushed {branch}: {stat.splitlines()[-1].strip() if stat else ''}")
        ship.close()
        out = client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "pass",
                                        "branch": branch, "diff_stat": stat, "log": "interactive session finished"},
                          timeout=900)
        log.info("session %s: pushed %s -> %s", task["id"], branch, (out or {}).get("state"))
    if win:
        kill_window(win)


def run_one(client: Client, cfg: dict[str, Any], agent_id: str, claim: dict[str, Any]) -> None:
    task = claim["task"]
    if task.get("kind") == "session":
        run_session_task(client, cfg, agent_id, claim)
        return
    aid = claim["attempt_id"]
    task["ruleset"] = claim.get("ruleset")
    task["budget"] = claim.get("budget")  # as the hub worked it out for this run (budgets.py), not the raw column
    handoff = claim.get("handoff", "")
    try:
        from .. import directives as _directives
        block = _directives.prompt_block(client.get("/directives", for_task=task["id"]) or [])
        if block:
            handoff = block + "\n" + handoff
    except Exception as e:
        log.debug("directives for %s: %s", task["id"][:8], e)
    root = Path(os.path.expanduser(cfg.get("root", "~/.hiveswarm"))).resolve()
    hub_ssh = cfg.get("hub_ssh") or cfg.get("spark_ssh") or claim.get("hub_ssh") or claim.get("spark_ssh") or ""
    remote = f"{hub_ssh}:{task['repo_path']}" if hub_ssh else task["repo_path"]
    adapter_cfg = (cfg.get("agents") or {}).get(agent_id, {})
    adapter = adapters.ADAPTERS.get(adapter_cfg.get("adapter", agent_id))
    if adapter is None:
        client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error",
                                  "log": f"{agent_id} runs on the {adapter_cfg.get('adapter', agent_id)} harness, which this worker "
                                         "does not have (not built in, not a plugin, not declared under [harnesses.*])"})
        return
    spec = claim.get("specialist") or {}

    stop = threading.Event()
    cancel = adapters.cancel_event()
    cancel.clear()
    ship = LogShipper(client, task["id"], agent_id)
    hb = threading.Thread(target=_heartbeat_loop, args=(client, agent_id, task["id"], stop, cancel), daemon=True)
    hb.start()
    started = time.monotonic()
    try:
        with _mirror_lock(task["project"]):
            mirror = _ensure_mirror(root, task["project"], remote)
            wt = _worktree(root, mirror, task["id"], task["base_ref"])
        log.info("task %s: %s started in %s", task["id"], agent_id, wt)
        ship.emit("status", f"started on {machine.name()} in {str(wt).replace(str(Path.home()), '~', 1)}")
        watch_stop = threading.Event()
        threading.Thread(target=adapters.watch_changes, args=(str(wt), ship.emit, watch_stop), daemon=True).start()
        try:
            if spec.get("card"):
                handoff = specialist_setup(wt, mirror, spec) + "\n" + handoff
                ship.emit("status", f"working as the {spec.get('name')} specialist")
            adapters.set_run_env(harnesses.extra_env(adapter_cfg))
            res = adapter(task, str(wt), handoff, adapter_cfg, emit=ship.emit)
        finally:
            adapters.set_run_env(None)
            watch_stop.set()
        secs = time.monotonic() - started
        if res.get("outcome") == "cancelled" or cancel.is_set():
            log.info("task %s: %s cancelled; discarding", task["id"], agent_id)
            ship.emit("status", "stopped (cancelled)")
            return
        if res.get("outcome") == "budget":
            why = ((res.get("log") or "").strip().splitlines() or ["reached its budget"])[0]
            log.info("task %s: %s stopped at its budget after %.0fs: %s", task["id"], agent_id, secs, why)
            ship.emit("status", f"stopped after {secs:.0f}s: {why}")
            ship.close()
            client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "budget", "log": res.get("log"),
                                      "tokens_in": res.get("tokens_in"), "tokens_out": res.get("tokens_out")})
            return
        if not res.get("ok"):
            log.warning("task %s: %s reported %s after %.0fs", task["id"], agent_id, res.get("outcome"), secs)
            ship.emit("status", f"exited with {res.get('outcome')} after {secs:.0f}s")
            ship.close()
            client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": res.get("outcome", "error"),
                                      "log": res.get("log"), "tokens_in": res.get("tokens_in"),
                                      "tokens_out": res.get("tokens_out")})
            return
        ship.emit("status", f"finished in {secs:.0f}s; committing and pushing")
        with _mirror_lock(task["project"]):
            branch, stat = _commit_and_push(mirror, wt, task["id"])
        if not branch:
            log.warning("task %s: %s produced no changes", task["id"], agent_id)
            ship.emit("status", "finished but made no changes")
            ship.close()
            client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "fail",
                                      "log": "agent finished but made no changes\n" + (res.get("log") or "")[-2000:],
                                      "tokens_in": res.get("tokens_in"), "tokens_out": res.get("tokens_out")})
            return
        ship.emit("status", f"pushed {branch}: {stat.splitlines()[-1].strip() if stat else ''}")
        ship.close()
        out = client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "pass",
                                        "branch": branch, "diff_stat": stat, "log": (res.get("log") or "")[-2000:],
                                        "tokens_in": res.get("tokens_in"), "tokens_out": res.get("tokens_out")},
                          timeout=900)
        log.info("task %s: %s pushed %s -> %s", task["id"], agent_id, branch, (out or {}).get("state"))
    except Exception as e:
        log.error("task %s: %s crashed: %s", task["id"], agent_id, e)
        ship.emit("status", f"worker crashed: {e}")
        ship.close()
        try:
            client.post("/complete", {"task_id": task["id"], "attempt_id": aid, "outcome": "error", "log": str(e)[:2000]})
        except Exception:
            pass
    finally:
        stop.set()
        ship.close()
        if cfg.get("keep_worktrees", False) is False:
            wt_path = root / "worktrees" / task["id"]
            with _mirror_lock(task["project"]):
                _git("worktree", "remove", "--force", str(wt_path), cwd=str(root / "mirrors" / task["project"]), check=False)


def _adopt_sessions(client: Client, cfg: dict[str, Any], root: Path, host: str) -> None:
    try:
        rows = client.get("/sessions", limit=200)
    except Exception as e:
        log.warning("could not list sessions to re-adopt: %s", e)
        return
    for r in rows or []:
        sess = r.get("session") or {}
        if sess.get("host") != host or r.get("state") not in ("claimed", "running"):
            continue
        win = sess.get("tmux")
        tid = r["id"]
        if not win or not window_alive(win):
            log.info("session %s: tmux window gone; reporting exit", tid[:8])
            try:
                client.post(f"/sessions/{tid}/event", {"kind": "exited", "exit_code": 1, "host": host,
                                                      "summary": "worker restarted and the tmux window was gone"})
            except Exception:
                pass
            continue
        mirror = root / "mirrors" / r["project"]
        wt = root / "worktrees" / tid
        if sess.get("role") == "chat":
            mirror = wt = chat_dir(root, tid)
        elif sess.get("role") == "shell":
            mirror = wt = shell_dir(cfg, r["project"])
        agent = sess.get("agent") or r.get("claimed_by") or "agent"
        aid = ""
        try:
            attempts = client.get(f"/sessions/{tid}").get("attempts") or []
            open_ = [x for x in attempts if not x.get("ended_at")]
            aid = (open_ or attempts or [{}])[-1].get("id") or ""
        except Exception:
            pass

        def _run(task=dict(r), sess=sess, mirror=mirror, wt=wt, agent=agent, aid=aid):
            stop = threading.Event()
            cancel = adapters.cancel_event()
            cancel.clear()
            ship = LogShipper(client, task["id"], agent)
            hb = threading.Thread(target=_heartbeat_loop, args=(client, agent, task["id"], stop, cancel), daemon=True)
            hb.start()
            try:
                outcome = SESSION_HOST.adopt(task, sess, str(wt), str(mirror), ship, cancel)
                _end_session(client, task, aid, agent, outcome, mirror, wt, ship, SESSION_HOST.last_window())
            finally:
                stop.set()
                ship.close()

        threading.Thread(target=_run, daemon=True, name=f"adopt-{tid[:8]}").start()
        log.info("session %s: re-adopted tmux window %s", tid[:8], win)


def _register(client: Client, body: dict[str, Any]) -> dict[str, Any]:
    """Register an agent, waiting for the hub if it is not reachable yet (a laptop that just woke up, a Wi-Fi
    reconnect, the hub rebooting) instead of exiting. Returns the daemon's answer (it carries `desired_capacity`)."""
    delay = 2.0
    while True:
        try:
            out = client.post("/register", body, timeout=30)
            return out if isinstance(out, dict) else {}
        except Exception as e:
            log.warning("hub not reachable to register %s (%s); retrying in %.0f s", body["agent_id"], str(e)[:120], delay)
            time.sleep(delay)
            delay = min(delay * 2, 60.0)


CLAIM_WAIT = 20  # seconds the daemon holds an idle claim before answering "nothing"; keeps idle traffic to ~3 requests/min/lane


def _lane(client: Client, cfg: dict[str, Any], agent_id: str, poll: int, once: bool,
          retire: threading.Event | None = None) -> None:
    """One polling lane. `retire` (set by the lane manager when capacity shrinks) ends the loop at the next idle
    moment: a task that was already claimed still runs to completion."""
    wait = 0 if once else int(cfg.get("claim_wait_seconds", CLAIM_WAIT))
    retire = retire or threading.Event()
    while not retire.is_set():
        t0 = time.monotonic()
        try:
            claim = client.post("/claim", {"agent_id": agent_id, "wait": wait}, timeout=wait + 30)
        except Exception as e:
            log.warning("claim failed for %s: %s", agent_id, e)
            claim = None
            if once:
                return
            retire.wait(poll)
            continue
        if claim:
            run_one(client, cfg, agent_id, claim)
            if once:
                return
            continue
        if once:
            return
        held = time.monotonic() - t0
        # A daemon from before long-polling answers at once; fall back to plain polling instead of hammering it.
        retire.wait(1.0 if (wait and held >= wait / 2) else poll)


class LaneManager:
    """Keeps each agent at its target number of lanes while the worker runs, so the count can be changed from the
    app (POST /agents/{id}/capacity) without a restart. Growing starts threads; shrinking retires the newest lanes,
    each of which finishes its current task before exiting. Every change is re-registered with the daemon."""

    def __init__(self, client: Client, cfg: dict[str, Any], host: str, poll: int, once: bool):
        self.client = client
        self.cfg = cfg
        self.host = host
        self.poll = poll
        self.once = once
        self.lanes: dict[str, list[tuple[threading.Thread, threading.Event]]] = {}
        self.meta: dict[str, dict[str, Any]] = {}  # agent_id -> {"caps": [...], "provider": str, "configured": int}
        self.lock = threading.Lock()

    def add_agent(self, agent_id: str, caps: list[str], provider: str, configured: int,
                  model: str | None = None, effort: str | None = None, profile: str | None = None,
                  context: int | None = None) -> None:
        self.meta[agent_id] = {"caps": caps, "provider": provider, "configured": configured, "model": model, "effort": effort,
                               "profile": profile, "context": context}
        self.lanes.setdefault(agent_id, [])

    def count(self, agent_id: str) -> int:
        return sum(1 for t, r in self.lanes.get(agent_id, []) if t.is_alive() and not r.is_set())

    def register(self, agent_id: str) -> dict[str, Any]:
        m = self.meta[agent_id]
        return _register(self.client, {"agent_id": agent_id, "host": self.host, "capabilities": m["caps"],
                                       "capacity": self.count(agent_id), "provider": m["provider"],
                                       "model": m.get("model"), "effort": m.get("effort"), "configured": m["configured"],
                                       "profile": m.get("profile"), "context": m.get("context")})

    def reload(self) -> list[str]:
        """Re-read worker.toml's `[agents.*]` tables and apply the difference: new profiles start lanes and
        register, removed or disabled ones retire and unregister, changed ones (model, effort, lanes) take effect
        for the next task. Returns a list of what changed."""
        try:
            fresh = _load_cfg(self.cfg.get("_path"))
        except Exception as e:
            log.warning("worker.toml reload failed: %s", e)
            return []
        new_agents = fresh.get("agents") or {}
        changes: list[str] = []
        with self.lock:
            self.cfg.setdefault("agents", {})
            self.cfg["agents"].clear()
            self.cfg["agents"].update(new_agents)
            self.cfg["_mtime"] = fresh.get("_mtime")
        with self.lock:
            self.cfg["chat"] = fresh.get("chat") or {}
            if (fresh.get("harnesses") or {}) != (self.cfg.get("harnesses") or {}):
                self.cfg["harnesses"] = fresh.get("harnesses") or {}
                added, errors = harnesses.register(self.cfg["harnesses"])
                changes.append("harnesses: " + (", ".join(added) or "none"))
                for name, err in errors.items():
                    log.warning("harness %s is not valid: %s", name, err)
        want: dict[str, dict[str, Any]] = {}
        for aid, acfg in new_agents.items():
            prof = agent_profile(aid, acfg, SESSION_HOST is not None)
            if prof:
                want[aid] = prof
        for aid, prof in implicit_agents(self.cfg, self.host, SESSION_HOST is not None).items():
            want.setdefault(aid, prof)
        for aid in list(self.meta):
            if aid not in want:
                self.set_target(aid, 0)
                try:
                    self.client.post("/unregister", {"agent_id": aid})
                except Exception:
                    pass
                self.meta.pop(aid, None)
                changes.append(f"{aid} removed")
        try:
            rows = self.client.get("/agents", timeout=20) or []
            desired_by_agent = {r.get("agent_id"): r.get("desired_capacity") for r in rows}
        except Exception:
            desired_by_agent = {}
        for aid, prof in want.items():
            old = self.meta.get(aid)
            desired = desired_by_agent.get(aid)
            if old is None:
                self.add_agent(aid, prof["caps"], prof["provider"], prof["configured"], prof["model"], prof["effort"], prof["profile"],
                               prof.get("context"))
                self.set_target(aid, int(desired) if desired is not None else prof["configured"])
                self.register(aid)
                changes.append(f"{aid} added ×{self.count(aid)}")
                continue
            diff = {k: prof.get(k) for k in ("model", "effort", "configured", "profile", "context") if old.get(k) != prof.get(k)}
            if diff:
                old.update(prof)
                if "configured" in diff:
                    self.set_target(aid, int(desired) if desired is not None else prof["configured"])
                self.register(aid)
                changes.append(f"{aid} " + ", ".join(f"{k}={v}" for k, v in diff.items()))
        if changes:
            log.info("worker.toml changed: %s", "; ".join(changes))
        return changes

    def set_target(self, agent_id: str, target: int) -> None:
        target = max(0, min(int(target), 32))
        with self.lock:
            live = [(t, r) for t, r in self.lanes.get(agent_id, []) if t.is_alive() and not r.is_set()]
            while len(live) < target:
                r = threading.Event()
                i = len(live)
                t = threading.Thread(target=_lane, args=(self.client, self.cfg, agent_id, self.poll, self.once, r),
                                     name=f"lane-{agent_id}-{i}", daemon=True)
                t.start()
                live.append((t, r))
                time.sleep(0.2)
            while len(live) > target:
                t, r = live.pop()
                r.set()
            self.lanes[agent_id] = live

    def apply(self, agent_id: str, desired: int | None, announce: bool = True) -> None:
        target = int(desired) if desired is not None else int(self.meta[agent_id]["configured"])
        before = self.count(agent_id)
        if before == target:
            return
        self.set_target(agent_id, target)
        self.register(agent_id)
        if announce:
            log.info("%s: %d → %d lanes (%s)", agent_id, before, target,
                     "set from the app" if desired is not None else "back to worker.toml")

    def watch(self, stop: threading.Event, every: float = 10.0) -> None:
        """Poll the daemon for desired capacities (one small request every `every` seconds) and re-read
        worker.toml when its modification time changes."""
        path = self.cfg.get("_path")
        while not stop.wait(every):
            try:
                now_m = os.path.getmtime(path) if path else None
            except OSError:
                now_m = None
            if path and now_m != self.cfg.get("_mtime"):
                self.reload()  # records the new mtime itself, so a half-written file is retried next tick
            try:
                rows = self.client.get("/agents", timeout=20) or []
            except Exception:
                continue
            for row in rows:
                aid = row.get("agent_id")
                if aid in self.meta:
                    self.apply(aid, row.get("desired_capacity"))

    def threads(self) -> list[threading.Thread]:
        return [t for ls in self.lanes.values() for t, _ in ls]


def main() -> None:
    p = argparse.ArgumentParser(prog="hiveswarm-worker")
    p.add_argument("--config")
    p.add_argument("--agent", action="append", help="agent id to serve (repeatable); default: all with a binary on PATH")
    p.add_argument("--once", action="store_true")
    a = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    cfg = _load_cfg(a.config)
    extra = adapters.load_plugins()
    if extra:
        log.info("adapter plugins: %s", ", ".join(extra))
    adapters.MCP_CONFIG = lambda task, acfg=None: worker_mcp_config(cfg, task, acfg)
    declared, bad = harnesses.register(cfg.get("harnesses") or {})
    if declared:
        log.info("declared harnesses: %s", ", ".join(declared))
    for name, err in bad.items():
        log.warning("harness %s is not valid: %s", name, err)
    client = Client(cfg["daemon_url"], cfg.get("token") or os.environ.get("HIVESWARM_TOKEN"))
    host = machine.name()
    poll = int(cfg.get("poll_seconds", 10))

    root = Path(os.path.expanduser(cfg.get("root", "~/.hiveswarm"))).resolve()
    root.mkdir(parents=True, exist_ok=True)
    wrapper = cfg.get("sandbox_wrapper")
    if wrapper:
        wpath = os.path.expanduser(wrapper)
        if not (os.path.isfile(wpath) and os.access(wpath, os.X_OK)):
            log.error("sandbox_wrapper %s is missing or not executable; refusing to run agents unisolated", wpath)
            sys.exit(1)
        if not shutil.which("bwrap"):
            log.error("sandbox_wrapper is set but bwrap is not installed (sudo apt install -y bubblewrap)")
            sys.exit(1)
        os.environ["HM_WORK_ROOT"] = str(root)
        adapters.SANDBOX = [wpath]
        log.info("isolation on: agents can write only %s/worktrees/<task> (wrapper %s)", root, wpath)
    else:
        log.warning("isolation off: agents run with your full user permissions (set sandbox_wrapper in worker.toml)")

    if shutil.which("claude"):
        from . import claude_auth
        st = claude_auth.status((cfg.get("agents") or {}).get("claude_code") or {})
        if st["token"]:
            log.info("claude_code: signed in for every lane (token from %s)", st["token_source"] == "env" and "CLAUDE_CODE_OAUTH_TOKEN" or st["token_file"])
        elif st["login_in_config_dir"]:
            log.info("claude_code: using the login stored in %s (hm login claude gives lanes a one-year token instead)", st["config_dir"])
        else:
            log.warning("claude_code: no sign-in for lanes — sessions will stop at Claude's login screen; run: hm login claude")

    global SESSION_HOST
    if shutil.which("tmux"):
        try:
            SESSION_HOST = SessionHost(client, cfg, root, host, int(cfg.get("hook_port", 7791)))
            SESSION_HOST.start()
            _sh = SESSION_HOST
            adapters.HOOK_SETTINGS = lambda tid: hook_settings(_sh.script, _sh.hook_port, tid, headless=True)
        except Exception as e:
            log.warning("session host disabled: %s", e)
            SESSION_HOST = None
    else:
        log.warning("tmux not found; interactive sessions disabled on this machine (install tmux)")

    wanted = a.agent or list((cfg.get("agents") or {}).keys()) or list(adapters.ADAPTERS.keys())
    implicit = {} if (a.agent or a.once) else implicit_agents(cfg, host, SESSION_HOST is not None)
    serving: list[str] = []
    manager = LaneManager(client, cfg, host, poll, a.once)
    for agent_id in [*wanted, *(i for i in implicit if i not in wanted)]:
        acfg = (cfg.get("agents") or {}).get(agent_id, {})
        prof = implicit[agent_id] if (agent_id in implicit and agent_id not in (cfg.get("agents") or {})) else agent_profile(agent_id, acfg, SESSION_HOST is not None)
        if prof is None:
            continue
        caps, adapter_name, cap = prof["caps"], prof["provider"], prof["configured"]
        manager.add_agent(agent_id, caps, adapter_name, cap, prof["model"], prof["effort"], prof["profile"], prof.get("context"))
        ans = _register(client, {"agent_id": agent_id, "host": host, "capabilities": caps, "capacity": cap, "provider": adapter_name,
                                 "model": prof["model"], "effort": prof["effort"], "configured": cap, "profile": prof["profile"],
                                 "context": prof.get("context")})
        desired = ans.get("desired_capacity")
        if desired is not None and int(desired) != cap:
            log.info("%s: %d lanes in worker.toml, %d set from the app; using %d", agent_id, cap, int(desired), int(desired))
            cap = int(desired)
        manager.meta[agent_id]["start"] = cap
        serving.append(agent_id)
        label = adapter_name + (f" {prof['model']}" if prof["model"] else "") + (f" effort={prof['effort']}" if prof["effort"] else "")
        log.info("registered %s ×%d (%s; %s)", agent_id, cap, label, ", ".join(caps))

    if not serving:
        log.error("no agents available; nothing to do")
        return

    if SESSION_HOST is not None:
        _adopt_sessions(client, cfg, root, host)

    total = sum(int(manager.meta[aid]["start"]) for aid in serving)
    log.info("polling %s every %ss; %d parallel lanes: %s", cfg["daemon_url"], poll, total,
             ", ".join(f"{aid}×{manager.meta[aid]['start']}" for aid in serving))
    from .local_copy import LocalCopies
    copies = LocalCopies(client, cfg, host)
    if copies.enabled and not a.once:
        log.info("local copies of every project under %s (fast-forwarded when the hub's branch moves)", copies.root)
        threading.Thread(target=copies.loop, kwargs={"every": float(cfg.get("local_sync_seconds", 60))},
                         name="local-copies", daemon=True).start()
    else:
        log.info("local project copies are off (local_projects = \"\" in worker.toml)")
    def _retire(*_: Any) -> None:
        for agent_id in list(manager.meta):
            try:
                client.post("/unregister", {"agent_id": agent_id})
            except Exception:
                pass

    def _on_term(*_: Any) -> None:
        log.info("stopping")
        _retire()
        os._exit(0)

    import signal as _signal
    _signal.signal(_signal.SIGTERM, _on_term)
    try:
        for agent_id in serving:
            manager.set_target(agent_id, int(manager.meta[agent_id]["start"]))
            manager.register(agent_id)
        stop_watch = threading.Event()
        if not a.once:
            threading.Thread(target=manager.watch, args=(stop_watch,), name="lane-manager", daemon=True).start()
        if a.once:
            for t in manager.threads():
                t.join()
        else:
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        log.info("stopping")
        _retire()


if __name__ == "__main__":
    main()
