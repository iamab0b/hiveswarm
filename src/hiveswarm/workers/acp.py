"""Agent Client Protocol: run any ACP agent as a Hiveswarm harness.

ACP (agentclientprotocol.com) is JSON-RPC 2.0 over an agent subprocess's stdin and stdout, one message per line.
Hiveswarm is the client. Three things live here:

- `Client`: the connection (requests, notifications, the file and permission requests an agent makes of its client);
- `make(name, spec)`: the adapter for a `[harnesses.<name>] kind = "acp"` table, which runs one headless task;
- the console (`python -m hiveswarm.workers.acp console <config.json>`): a small terminal program that holds a
  conversation with an ACP agent, so that such an agent gets a real terminal tile like any CLI. It reports to the
  worker's hook endpoint the same events Claude Code's hooks do, so approvals, attention and resume work unchanged.

An ACP agent only ever touches files through its own tools or through `fs/read_text_file` / `fs/write_text_file`,
which this client serves inside the session's directory and nowhere else.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = 1
ALLOW = ("allow_once", "allow_always")
REJECT = ("reject_once", "reject_always")
WRITING_KINDS = ("edit", "delete", "move", "execute")


class AcpError(RuntimeError):
    pass


class Client:
    """One ACP agent process. `on_update(update)` gets every `session/update`; `on_permission(params)` returns the
    chosen `optionId`, or None to cancel. Both run on threads of their own, never on the reader."""

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str] | None = None,
                 on_update: Callable[[dict[str, Any]], None] | None = None,
                 on_permission: Callable[[dict[str, Any]], str | None] | None = None,
                 root: str | None = None, allow_write: bool = True):
        self.argv, self.cwd, self.env = argv, cwd, env
        self.on_update, self.on_permission = on_update, on_permission
        self.root = Path(root or cwd).resolve()
        self.allow_write = allow_write
        self.proc: subprocess.Popen[str] | None = None
        self._id = 0
        self._lock = threading.Lock()
        self._pending: dict[int, dict[str, Any]] = {}
        self.stderr_tail: list[str] = []
        self.closed = threading.Event()

    # ── wire ──
    def start(self) -> None:
        try:
            self.proc = subprocess.Popen(self.argv, cwd=self.cwd, env={**os.environ, **(self.env or {})},
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, bufsize=1, errors="replace")
        except FileNotFoundError as e:
            raise AcpError(f"{self.argv[0]} not found on PATH") from e
        threading.Thread(target=self._read, daemon=True, name="acp-read").start()
        threading.Thread(target=self._read_err, daemon=True, name="acp-err").start()

    def _send(self, msg: dict[str, Any]) -> None:
        if not self.proc or not self.proc.stdin:
            raise AcpError("the agent is not running")
        line = json.dumps(msg, separators=(",", ":"))
        with self._lock:
            try:
                self.proc.stdin.write(line + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, ValueError, OSError) as e:
                raise AcpError("the agent closed its input") from e

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = 60) -> Any:
        with self._lock:
            self._id += 1
            rid = self._id
            slot: dict[str, Any] = {"event": threading.Event()}
            self._pending[rid] = slot
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        deadline = None if timeout is None else time.monotonic() + timeout
        while not slot["event"].wait(0.25):
            if self.closed.is_set():
                raise AcpError(f"the agent exited during {method}" + self._why())
            if deadline is not None and time.monotonic() > deadline:
                self._pending.pop(rid, None)
                raise AcpError(f"{method} timed out after {timeout:.0f}s")
        if "error" in slot:
            e = slot["error"] or {}
            raise AcpError(f"{method}: {e.get('message') or e}")
        return slot.get("result")

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def _why(self) -> str:
        tail = " ".join(x.strip() for x in self.stderr_tail[-3:] if x.strip())
        return f": {tail[:300]}" if tail else ""

    def _read_err(self) -> None:
        assert self.proc and self.proc.stderr
        for line in self.proc.stderr:
            self.stderr_tail.append(line)
            del self.stderr_tail[:-40]

    def _read(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "method" in msg:
                if "id" in msg:
                    threading.Thread(target=self._serve, args=(msg,), daemon=True, name="acp-serve").start()
                elif msg["method"] == "session/update" and self.on_update:
                    try:
                        self.on_update((msg.get("params") or {}).get("update") or {})
                    except Exception:
                        pass
            elif "id" in msg:
                slot = self._pending.pop(msg["id"], None)
                if slot is not None:
                    if "error" in msg:
                        slot["error"] = msg["error"]
                    else:
                        slot["result"] = msg.get("result")
                    slot["event"].set()
        self.closed.set()
        for slot in list(self._pending.values()):
            slot["event"].set()

    # ── what the agent asks of its client ──
    def _inside(self, path: str) -> Path:
        p = Path(path)
        p = (p if p.is_absolute() else self.root / p).resolve()
        if p != self.root and self.root not in p.parents:
            raise AcpError(f"{path} is outside the session's directory")
        return p

    def _serve(self, msg: dict[str, Any]) -> None:
        method, params, rid = msg["method"], msg.get("params") or {}, msg["id"]
        try:
            if method == "session/request_permission":
                choice = self.on_permission(params) if self.on_permission else None
                outcome = {"outcome": "selected", "optionId": choice} if choice else {"outcome": "cancelled"}
                result: Any = {"outcome": outcome}
            elif method == "fs/read_text_file":
                text = self._inside(str(params.get("path") or "")).read_text(errors="replace")
                line, limit = params.get("line"), params.get("limit")
                if line or limit:
                    lines = text.splitlines(keepends=True)
                    start = max(0, int(line or 1) - 1)
                    text = "".join(lines[start:start + int(limit)] if limit else lines[start:])
                result = {"content": text}
            elif method == "fs/write_text_file":
                if not self.allow_write:
                    raise AcpError("this session is read-only")
                p = self._inside(str(params.get("path") or ""))
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(str(params.get("content") or ""))
                result = None
            else:
                self._send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"{method} is not supported by this client"}})
                return
            self._send({"jsonrpc": "2.0", "id": rid, "result": result})
        except Exception as e:
            try:
                self._send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": str(e)[:300]}})
            except AcpError:
                pass

    def close(self) -> None:
        p = self.proc
        if not p:
            return
        try:
            if p.stdin:
                p.stdin.close()
        except Exception:
            pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def pick(options: list[dict[str, Any]], kinds: tuple[str, ...]) -> str | None:
    """The `optionId` of the first permission option of one of these kinds, in the order of `kinds`."""
    for kind in kinds:
        for o in options or []:
            if o.get("kind") == kind:
                return str(o.get("optionId"))
    return None


def text_of(content: Any) -> str:
    """The text in a content block or a list of tool-call content."""
    if isinstance(content, dict):
        if content.get("type") == "text":
            return str(content.get("text") or "")
        if content.get("type") == "content":
            return text_of(content.get("content"))
        if content.get("type") == "diff":
            return f"diff {content.get('path') or ''}"
        return ""
    if isinstance(content, list):
        return "\n".join(t for t in (text_of(c) for c in content) if t)
    return ""


def open_session(c: Client, cwd: str, mcp_servers: list[dict[str, Any]] | None = None, resume: str | None = None,
                 writable: bool = True) -> tuple[str, dict[str, Any]]:
    """Initialize and open (or load) a session. Returns the session id and the setup result (config options, modes)."""
    # an agent that npx or uvx runs is downloaded the first time it starts, which can take minutes on a slow line
    fetched = os.path.basename(str(c.argv[0])) in ("npx", "uvx", "bunx", "pnpm", "uv")
    init = c.request("initialize", {"protocolVersion": PROTOCOL_VERSION,
                                    "clientCapabilities": {"fs": {"readTextFile": True, "writeTextFile": bool(writable)}, "terminal": False},
                                    "clientInfo": {"name": "hiveswarm", "title": "Hiveswarm", "version": _version()}},
                     timeout=300 if fetched else 60) or {}
    caps = init.get("agentCapabilities") or {}
    if resume and caps.get("loadSession"):
        try:
            res = c.request("session/load", {"sessionId": resume, "cwd": cwd, "mcpServers": mcp_servers or []}, timeout=120) or {}
            return resume, res
        except AcpError:
            pass
    res = c.request("session/new", {"cwd": cwd, "mcpServers": mcp_servers or []}, timeout=120) or {}
    sid = res.get("sessionId")
    if not sid:
        raise AcpError("the agent opened no session")
    return str(sid), res


def configure(c: Client, sid: str, setup: dict[str, Any], cfg: dict[str, Any]) -> list[str]:
    """Apply the definition's model, effort and mode through the agent's own config options. Returns what was set."""
    done: list[str] = []
    wanted = {"model": cfg.get("model"), "thought_level": cfg.get("effort"), "mode": cfg.get("mode")}
    for opt in setup.get("configOptions") or []:
        want = wanted.get(str(opt.get("category") or ""))
        if not want or opt.get("currentValue") == want:
            continue
        try:
            c.request("session/set_config_option", {"sessionId": sid, "configId": opt.get("id"), "value": want}, timeout=30)
            done.append(f"{opt.get('category')}={want}")
            wanted[str(opt.get("category"))] = None
        except AcpError:
            pass
    if wanted.get("mode") and (setup.get("modes") or {}).get("availableModes"):
        try:
            c.request("session/set_mode", {"sessionId": sid, "modeId": wanted["mode"]}, timeout=30)
            done.append(f"mode={wanted['mode']}")
        except AcpError:
            pass
    return done


def _version() -> str:
    try:
        from .. import __version__
        return str(__version__)
    except Exception:
        return "0"


def mcp_servers(servers: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Claude-style `{name: {command, args, env}}` as ACP's list of stdio servers."""
    out = []
    for name, s in (servers or {}).items():
        out.append({"name": name, "command": str(s.get("command") or ""), "args": [str(a) for a in s.get("args") or []],
                    "env": [{"name": str(k), "value": str(v)} for k, v in (s.get("env") or {}).items()]})
    return out


# ── the adapter: one headless task ───────────────────────────────────────

def make(name: str, spec: dict[str, Any]) -> Any:
    from . import adapters, harness

    def run(task: dict[str, Any], wt: str, handoff: str, cfg: dict[str, Any], emit: Any = None) -> dict[str, Any]:
        emit = emit or (lambda kind, text: None)
        vals = harness.values(cfg, cwd=wt)
        argv = harness.expand(spec["command"], vals) + adapters.extra_flags(cfg)
        env = {**getattr(adapters._ctx, "env", {}),
               **{k: harness.PLACEHOLDER.sub(lambda m: vals.get(m.group(1), ""), v) for k, v in (spec.get("env") or {}).items()}}
        buf: list[str] = []
        said: list[str] = []
        titles: dict[str, str] = {}

        def flush() -> None:
            text = "".join(buf).strip()
            buf.clear()
            if text:
                said.append(text)
                emit("msg", text)

        def on_update(u: dict[str, Any]) -> None:
            kind = u.get("sessionUpdate")
            if kind == "agent_message_chunk":
                buf.append(text_of(u.get("content")))
                if "\n\n" in buf[-1]:
                    flush()
                return
            flush()
            if kind == "agent_thought_chunk":
                t = text_of(u.get("content")).strip()
                if t:
                    emit("think", t)
            elif kind == "tool_call":
                titles[str(u.get("toolCallId"))] = str(u.get("title") or u.get("kind") or "tool")
                emit("tool", titles[str(u.get("toolCallId"))])
            elif kind == "tool_call_update" and u.get("status") in ("completed", "failed"):
                out = text_of(u.get("content")).strip()
                emit("result", (("failed: " if u.get("status") == "failed" else "") + (out or titles.get(str(u.get("toolCallId")), "done")))[:1500])
            elif kind == "plan":
                emit("status", "plan: " + "; ".join(str(e.get("content") or "") for e in (u.get("entries") or [])[:8]))

        c = Client(argv, wt, env, on_update=on_update,
                   on_permission=lambda p: pick(p.get("options") or [], ALLOW), root=wt)
        cancel = adapters.cancel_event()
        result: dict[str, Any] = {}

        def work() -> None:
            try:
                c.start()
                sid, setup = open_session(c, wt, mcp_servers(cfg.get("mcp_servers") if isinstance(cfg.get("mcp_servers"), dict) else None))
                result["sid"] = sid
                set_ = configure(c, sid, setup, cfg)
                if set_:
                    emit("status", f"{name}: " + ", ".join(set_))
                res = c.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": adapters.task_prompt(task, handoff, wt)}]},
                                timeout=None) or {}
                result["stop"] = res.get("stopReason") or "end_turn"
            except AcpError as e:
                result["error"] = str(e)

        t = threading.Thread(target=work, daemon=True, name=f"acp-{name}")
        t.start()
        deadline = time.monotonic() + int(cfg.get("timeout", 1800))
        outcome = None
        while t.is_alive():
            t.join(timeout=1)
            if cancel.is_set():
                outcome = "cancelled"
            elif time.monotonic() > deadline:
                outcome = "timeout"
            if outcome:
                try:
                    if result.get("sid"):
                        c.notify("session/cancel", {"sessionId": result["sid"]})
                except AcpError:
                    pass
                break
        c.close()
        flush()
        log = "\n".join(said)[-4000:]
        if outcome:
            return {"ok": False, "outcome": outcome, "log": log}
        if result.get("error"):
            return {"ok": False, "outcome": "error", "log": (log + "\n" + result["error"]).strip()}
        stop = result.get("stop")
        if stop == "cancelled":
            return {"ok": False, "outcome": "cancelled", "log": log}
        if stop != "end_turn":
            return {"ok": False, "outcome": "error", "log": (log + f"\nthe agent stopped: {stop}").strip()}
        return {"ok": True, "outcome": "done", "log": log}

    run.capabilities = list(spec.get("capabilities") or [adapters.TOOLS, adapters.LOOP])  # type: ignore[attr-defined]
    run.binary = spec.get("binary") or spec["command"][0]  # type: ignore[attr-defined]
    run.harness = spec  # type: ignore[attr-defined]
    return run


# ── the console: an ACP agent in a terminal ──────────────────────────────

DIM, BOLD, RESET = "\x1b[2m", "\x1b[1m", "\x1b[0m"


def _hook(url: str | None, event: str, timeout: float = 20, **fields: Any) -> dict[str, Any] | None:
    """Tell the worker what Claude Code's hooks would: session start, a prompt, a tool call, a turn's end."""
    if not url:
        return None
    import urllib.request
    body = json.dumps({"hook_event_name": event, **fields}).encode()
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw.strip() else None
    except Exception:
        return None


def console(cfg: dict[str, Any]) -> int:
    """Hold a conversation with an ACP agent on this terminal. `cfg` comes from the session host: the command, the
    session's directory, MCP servers, the first prompt, an optional system prompt (sent ahead of the first message),
    the worker's hook URL, and whether this session may change anything (`read_only` for a chat agent)."""
    out = sys.stdout
    hook = cfg.get("hook_url")
    read_only = bool(cfg.get("read_only"))
    name = cfg.get("label") or cfg["command"][0]
    state: dict[str, Any] = {"line_open": False, "titles": {}}

    def say(text: str = "", end: str = "\n") -> None:
        out.write(text + end)
        out.flush()
        state["line_open"] = not (text + end).endswith("\n")

    def newline() -> None:
        if state["line_open"]:
            say()

    def on_update(u: dict[str, Any]) -> None:
        kind = u.get("sessionUpdate")
        if kind == "agent_message_chunk":
            say(text_of(u.get("content")), end="")
        elif kind == "agent_thought_chunk":
            t = text_of(u.get("content")).strip()
            if t:
                newline()
                say(f"{DIM}{t}{RESET}")
        elif kind == "tool_call":
            newline()
            title = str(u.get("title") or u.get("kind") or "tool")
            state["titles"][str(u.get("toolCallId"))] = title
            say(f"● {title}")
        elif kind == "tool_call_update" and u.get("status") in ("completed", "failed"):
            text = text_of(u.get("content")).strip()
            first = (text.splitlines() or [""])[0][:200]
            say(f"  ⎿ {'failed' if u.get('status') == 'failed' else 'done'}" + (f": {first}" if first else ""))
            _hook(hook, "PostToolUse", tool_name=state["titles"].get(str(u.get("toolCallId")), "tool"))
        elif kind == "plan":
            newline()
            for e in (u.get("entries") or [])[:12]:
                say(f"  {DIM}[{e.get('status') or 'pending'}]{RESET} {e.get('content') or ''}")

    def on_permission(p: dict[str, Any]) -> str | None:
        call = p.get("toolCall") or {}
        options = p.get("options") or []
        title = str(call.get("title") or state["titles"].get(str(call.get("toolCallId"))) or call.get("kind") or "tool")
        if read_only and call.get("kind") in WRITING_KINDS:
            newline()
            say(f"{DIM}declined (this agent only reads): {title}{RESET}")
            return pick(options, REJECT)
        if cfg.get("auto_allow"):
            return pick(options, ALLOW)
        newline()
        say(f"{BOLD}? Permission: {title}{RESET}")
        if hook:
            res = _hook(hook, "PermissionRequest", timeout=7200, tool_name=title,
                        tool_input=call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {"input": call.get("rawInput")})
            behavior = (((res or {}).get("hookSpecificOutput") or {}).get("decision") or {}).get("behavior")
            if behavior in ("allow", "deny"):
                say(f"  {DIM}{'approved' if behavior == 'allow' else 'denied'} in Hiveswarm{RESET}")
                return pick(options, ALLOW if behavior == "allow" else REJECT)
        say("  Allow? [y/n] ", end="")
        try:
            answer = sys.stdin.readline().strip().lower()
        except Exception:
            answer = "n"
        return pick(options, ALLOW if answer.startswith("y") else REJECT)

    c = Client(list(cfg["command"]), cfg["cwd"], cfg.get("env") or {}, on_update=on_update, on_permission=on_permission,
               root=cfg.get("root") or cfg["cwd"], allow_write=not read_only)
    try:
        c.start()
        sid, setup = open_session(c, cfg["cwd"], cfg.get("mcp_servers") or [], resume=cfg.get("resume"), writable=not read_only)
        applied = configure(c, sid, setup, cfg)
    except AcpError as e:
        say(f"{name}: {e}")
        return 1
    resumed = bool(cfg.get("resume")) and sid == cfg.get("resume")
    say(f"{BOLD}{name}{RESET} {DIM}· Agent Client Protocol · {'resumed' if resumed else 'new session'}"
        + (" · " + ", ".join(applied) if applied else "") + (" · read-only" if read_only else "") + RESET)
    _hook(hook, "SessionStart", session_id=sid)
    system = str(cfg.get("system_prompt") or "").strip()
    prompt = str(cfg.get("prompt") or "").strip()
    code = 0
    try:
        while True:
            if not prompt:
                say("> ", end="")
                line = sys.stdin.readline()
                if not line:
                    break
                prompt = line.strip()
                if not prompt:
                    continue
                if prompt in ("/exit", "/quit"):
                    break
            else:
                say(f"> {prompt.splitlines()[0][:200]}")
            text = f"{system}\n\n{prompt}" if system else prompt
            system = ""
            prompt = ""
            _hook(hook, "UserPromptSubmit")
            try:
                res = c.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": text}]}, timeout=None) or {}
            except AcpError as e:
                newline()
                say(f"{name}: {e}")
                code = 1
                break
            newline()
            stop = res.get("stopReason") or "end_turn"
            if stop != "end_turn":
                say(f"{DIM}(stopped: {stop}){RESET}")
            _hook(hook, "Stop")
    except KeyboardInterrupt:
        try:
            c.notify("session/cancel", {"sessionId": sid})
        except AcpError:
            pass
    finally:
        _hook(hook, "SessionEnd", reason="exit")
        c.close()
    return code


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "console":
        cfg = json.loads(Path(sys.argv[2]).read_text())
        raise SystemExit(console(cfg))
    print("usage: python -m hiveswarm.workers.acp console <config.json>", file=sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    main()
