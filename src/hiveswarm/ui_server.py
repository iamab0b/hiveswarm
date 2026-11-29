"""hm ui — serves the Hiveswarm web app, proxies the daemon API, and bridges agent terminals (tmux) to the browser."""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import pty
import re
import secrets
import shutil
import signal
import struct
import subprocess
import termios
import threading
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from . import machine, netlog

log = logging.getLogger("hiveswarm.ui")

TMUX_SOCKET = "hm"
TMUX_SESSION = "hm"
DIST = Path(__file__).parent / "ui_dist"


def _worker_cfg() -> dict[str, Any]:
    from .workers.remote import _load_cfg
    try:
        return _load_cfg(None)
    except FileNotFoundError:
        return {}


class Settings:
    def __init__(self) -> None:
        cfg = _worker_cfg()
        self.daemon = (os.environ.get("HIVESWARM_URL") or cfg.get("daemon_url") or "http://127.0.0.1:7778").rstrip("/")
        self.token = os.environ.get("HIVESWARM_TOKEN") or cfg.get("token") or ""
        self.hostname = machine.name()
        self.tmux = bool(shutil.which("tmux"))


S = Settings()
app = FastAPI(title="Hiveswarm UI")
_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        headers = {"Authorization": f"Bearer {S.token}"} if S.token else {}
        _client = netlog.LoggedAsyncClient(netlog.NetLog("ui"), base_url=S.daemon, headers=headers, timeout=120,
                                           limits=httpx.Limits(max_connections=16, max_keepalive_connections=8, keepalive_expiry=120))
    return _client


@app.on_event("shutdown")
async def _shutdown() -> None:
    if _client is not None:
        await _client.aclose()


# ── local facts ──────────────────────────────────────────────────────────

@app.get("/api/local")
async def local() -> dict[str, Any]:
    alive = False
    if S.tmux:
        r = subprocess.run(["tmux", "-L", TMUX_SOCKET, "has-session", "-t", TMUX_SESSION], capture_output=True)
        alive = r.returncode == 0
    from . import __version__
    return {"product": "hiveswarm", "version": __version__, "hostname": S.hostname, "tmux": S.tmux,
            "tmux_alive": alive, "daemon": S.daemon}


# ── SSE: feed + state snapshots ──────────────────────────────────────────

async def _fetch(path: str, **params: Any) -> Any:
    r = await client().get(path, params={k: v for k, v in params.items() if v is not None})
    r.raise_for_status()
    return r.json()


@app.get("/api/events")
async def events(request: Request) -> StreamingResponse:
    async def gen():
        last_feed: int | None = None
        last_state_hash = ""
        last_state_at = 0.0
        last_change_at = time.monotonic()
        yield "retry: 2000\n\n"
        while True:
            if await request.is_disconnected():
                return
            # Poll fast while something is happening, slowly once the swarm has been quiet for a while, so an open
            # tab on an idle swarm costs a request every few seconds rather than several per second.
            idle = time.monotonic() - last_change_at > 30
            feed_every, state_every = (3.0, 6.0) if idle else (1.0, 1.5)
            try:
                if last_feed is None:
                    d = await _fetch("/feed", tail=2000)
                else:
                    d = await _fetch("/feed", since=last_feed)
                entries = d.get("entries", [])
                if entries:
                    last_change_at = time.monotonic()
                    yield f"event: feed\ndata: {json.dumps(entries)}\n\n"
                last_feed = max(last_feed or 0, int(d.get("last_id") or 0), *[int(e["id"]) for e in entries] or [0])
                now = time.monotonic()
                if now - last_state_at >= state_every:
                    last_state_at = now
                    summary, tasks, inbox, agents = await asyncio.gather(
                        _fetch("/summary"), _fetch("/tasks", limit=300, live="true"), _fetch("/inbox"), _fetch("/agents"))
                    try:
                        work = await _fetch("/work/counts")
                    except Exception:
                        work = None  # a hub older than the tracker
                    state = {"summary": summary, "tasks": tasks, "inbox": inbox.get("items", []), "agents": agents,
                             "work": work, "ts": int(time.time())}
                    h = hashlib.md5(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()
                    if h != last_state_hash:
                        if last_state_hash:
                            last_change_at = time.monotonic()
                        last_state_hash = h
                        yield f"event: state\ndata: {json.dumps(state, default=str)}\n\n"
                yield ": ping\n\n"
            except Exception as e:
                yield f"event: error\ndata: {json.dumps({'error': str(e)[:200]})}\n\n"
                await asyncio.sleep(2)
            await asyncio.sleep(feed_every)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── agent profiles (this machine's worker.toml) ───────────────────────────

from .workers.adapters import EFFORTS  # noqa: E402

_MODELS_TTL = 600.0
_models_cache: dict[str, tuple[float, list[str]]] = {}
_models_lock = threading.Lock()
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/\[\]+:-]*")


def parse_model_list(text: str) -> list[str]:
    """Model ids from a CLI's own listing: the first token of every line that looks like one (`<id> - <name>`,
    `provider/model`, a bare id); headings, usage text and blank lines are skipped."""
    out: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#-*=":
            continue
        tok = line.split()[0]
        if tok.endswith(":") or tok.lower() in ("model", "models", "id", "name", "usage", "available", "the", "use", "run"):
            continue
        tok = tok.rstrip(",")
        if _MODEL_ID.fullmatch(tok) and tok not in out:
            out.append(tok)
    return out


def _discover_models(adapter: str, binary: str) -> list[str]:
    """What a CLI says it can run (`cursor-agent --list-models`, `agy --list-models`, `opencode models`), cached for
    ten minutes; an adapter with no listing command, a missing binary or a failed run gives an empty list."""
    from .workers import adapters
    args = adapters.MODEL_LIST_ARGS.get(adapter)
    exe = shutil.which(binary) if args else None
    if not exe:
        return []
    now = time.monotonic()
    with _models_lock:
        hit = _models_cache.get(adapter)
        if hit and now - hit[0] < _MODELS_TTL:
            return hit[1]
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=15,
                           env={**os.environ, "NO_COLOR": "1", "TERM": "dumb"}, stdin=subprocess.DEVNULL)
        models = parse_model_list(r.stdout) if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        models = []
    with _models_lock:
        _models_cache[adapter] = (now, models)
    return models


async def _adapter_info() -> list[dict[str, Any]]:
    from .workers import adapters
    names = sorted(adapters.ADAPTERS)
    binaries = {a: adapters.BINARIES.get(a, a) for a in names}
    found = await asyncio.gather(*(asyncio.to_thread(_discover_models, a, binaries[a]) for a in names))
    out = []
    for a, discovered in zip(names, found, strict=True):
        curated = adapters.MODELS.get(a, [])
        out.append({"name": a, "installed": bool(shutil.which(binaries[a])), "efforts": EFFORTS.get(a, []),
                    "effort_supported": a in adapters.EFFORT_FLAGS,
                    "models": curated or discovered,
                    "models_from": "list" if curated else (f"{binaries[a]} {' '.join(adapters.MODEL_LIST_ARGS[a])}" if discovered else None)})
    # harnesses declared on the hub (a command-line template, an ACP agent) are offered next to the built-in ones
    try:
        declared = (await _fetch("/harnesses")).get("harnesses") or []
    except Exception:
        declared = []
    have = {o["name"] for o in out}
    for h in declared:
        if not h.get("declared") or h.get("error") or h["name"] in have:
            continue
        out.append({"name": h["name"], "installed": bool(adapters.which(h.get("binary") or h["name"])), "efforts": h.get("efforts") or [],
                    "effort_supported": bool(h.get("effort")), "models": h.get("models") or [], "models_from": "harness" if h.get("models") else None,
                    "kind": h.get("kind"), "sessions": bool(h.get("sessions")), "chat": bool(h.get("chat")), "declared": True})
    for o in out:
        o.setdefault("kind", "builtin")
        o.setdefault("sessions", True)
        o.setdefault("chat", o["name"] in ("claude_code", "codex"))
    return out


@app.get("/api/local/agents")
@app.get("/api/local/profiles", include_in_schema=False)  # the 0.2 name; the tables were called profiles then
async def local_agents() -> dict[str, Any]:
    """The `[agents.*]` tables of this machine's worker.toml, with what each adapter supports. A table written by
    a profile carries `profile`; the app shows those read-only, since `materialize` keeps them in step."""
    from .workers import adapters
    from .workers.remote import _cfg_path
    adapters.load_plugins()
    try:
        path = _cfg_path(None)
    except FileNotFoundError:
        return {"ok": False, "reason": "no worker.toml on this machine", "profiles": [], "agents": [], "adapters": await _adapter_info()}
    cfg = _worker_cfg()
    rows = []
    for name, acfg in (cfg.get("agents") or {}).items():
        adapter = acfg.get("adapter", name)
        binary = acfg.get("binary") or adapters.BINARIES.get(adapter, name)
        rows.append({"name": name, "adapter": adapter, "model": acfg.get("model"), "effort": acfg.get("effort"),
                     "concurrency": int(acfg.get("concurrency", 1)), "enabled": acfg.get("enabled", True) is not False,
                     "installed": bool(adapters.which(binary)), "binary": binary, "profile": acfg.get("profile") or None})
    return {"ok": True, "path": str(path), "host": S.hostname, "profiles": rows, "agents": rows, "adapters": await _adapter_info()}


@app.post("/api/local/agents")
@app.post("/api/local/profiles", include_in_schema=False)
async def local_agent_set(request: Request) -> dict[str, Any]:
    """Create or change an `[agents.<name>]` table; the worker on this machine applies it within ~10 s."""
    from . import tomledit
    from .workers import adapters
    from .workers.remote import _cfg_path
    body = await request.json()
    name = str(body.get("name") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        return {"ok": False, "reason": "name: letters, digits, - and _ only"}
    try:
        path = _cfg_path(None)
    except FileNotFoundError:
        return {"ok": False, "reason": "no worker.toml on this machine"}
    adapters.load_plugins()
    current = (tomledit.read(path).get("agents") or {}).get(name) or {}
    if current.get("profile"):
        return {"ok": False, "reason": f"{name} is written by profile {current['profile']}; change the profile or the project's lane counts instead"}
    adapter = str(body.get("adapter") or current.get("adapter") or name)
    if adapter not in adapters.ADAPTERS:
        return {"ok": False, "reason": f"unknown adapter {adapter}"}
    updates: dict[str, Any] = {"adapter": adapter}
    for key in ("model", "effort"):
        if key in body:
            v = (body.get(key) or "").strip() if isinstance(body.get(key), str) else body.get(key)
            updates[key] = v or None
    if "concurrency" in body:
        updates["concurrency"] = max(0, min(32, int(body.get("concurrency") or 1)))
    if "enabled" in body:
        updates["enabled"] = None if body.get("enabled") else False
    if updates.get("effort") and updates["effort"] not in (EFFORTS.get(adapter) or [updates["effort"]]):
        return {"ok": False, "reason": f"effort for {adapter}: {', '.join(EFFORTS.get(adapter, []))}"}
    tomledit.update_section(path, f"agents.{name}", updates)
    return {"ok": True, "name": name, "path": str(path), "note": "the worker on this machine applies it within about 10 seconds"}


@app.delete("/api/local/agents/{name}")
@app.delete("/api/local/profiles/{name}", include_in_schema=False)
async def local_agent_delete(name: str) -> dict[str, Any]:
    from . import tomledit
    from .workers.remote import _cfg_path
    try:
        path = _cfg_path(None)
    except FileNotFoundError:
        return {"ok": False, "reason": "no worker.toml on this machine"}
    table = (tomledit.read(path).get("agents") or {}).get(name)
    if table is None:
        return {"ok": False, "reason": "no such agent"}
    if table.get("profile"):
        return {"ok": False, "reason": f"{name} is written by profile {table['profile']}; it goes when no project runs on that profile"}
    tomledit.write_section(path, f"agents.{name}", None)
    return {"ok": True, "name": name}


# ── profiles → this machine's worker.toml ───────────────────────────────────

_INHERIT_SKIP = {"adapter", "model", "effort", "concurrency", "enabled", "profile", "binary"}


def _base_table(agents: dict[str, Any], adapter: str) -> dict[str, Any]:
    """The hand-written table a generated one borrows its adapter settings from (`config_dir`, permissions, sandbox…):
    the table named after the adapter, else the first table on that adapter that no profile wrote."""
    t = agents.get(adapter)
    if isinstance(t, dict) and not t.get("profile"):
        return t
    for name, t in agents.items():
        if isinstance(t, dict) and t.get("adapter", name) == adapter and not t.get("profile"):
            return t
    return {}


def _empty(v: Any) -> bool:
    return v in (None, "", [], {})


def materialize(wanted: dict[str, dict[str, Any]], path: Path, harnesses: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Make this machine's worker.toml carry what the hub's profiles need (`GET /profiles/wanted`).

    `[agents.*]`: a missing table is written with the role's definition (harness, model, effort, endpoint, context,
    flags, env …) and lanes, plus the settings of the machine's own table for that harness; a table a profile wrote
    earlier is updated or, once no project needs it, removed. A hand-written table with a wanted name is left alone
    and reported. `[harnesses.*]`: the harnesses declared on the hub are copied here (marked `managed`), kept in step
    and removed again when the hub no longer declares them. The worker applies the file."""
    from . import profiles, tomledit
    doc = tomledit.read(path)
    agents = doc.get("agents") or {}
    changes: list[str] = []
    conflicts: list[str] = []
    if harnesses is not None:
        have = doc.get("harnesses") or {}
        for name, spec in harnesses.items():
            cur = have.get(name)
            if cur is None or (cur.get("managed") and {k: v for k, v in cur.items() if k != "managed"} != spec):
                tomledit.write_section(path, f"harnesses.{name}", {**spec, "managed": True})
                changes.append(f"harness {name} {'added' if cur is None else 'updated'}")
            elif not cur.get("managed") and {k: v for k, v in cur.items()} != spec:
                conflicts.append(f"harnesses.{name}")
        for name, cur in have.items():
            if isinstance(cur, dict) and cur.get("managed") and name not in harnesses:
                tomledit.write_section(path, f"harnesses.{name}", None)
                changes.append(f"harness {name} removed")
    for aid, spec in wanted.items():
        owned = {k: spec.get(k) for k in profiles.TABLE_KEYS if not _empty(spec.get(k))}
        extras = sorted(k for k in owned if k not in ("adapter", "model", "effort"))
        cur = agents.get(aid)
        if cur is None:
            base = {k: v for k, v in _base_table(agents, spec["adapter"]).items() if k not in _INHERIT_SKIP and not isinstance(v, dict)}
            table = {**base, "adapter": spec["adapter"], "model": spec.get("model"), "effort": spec.get("effort"), **owned,
                     "concurrency": int(spec["concurrency"]), "profile": spec["profile"]}
            if extras:
                table["defined"] = extras
            tomledit.write_section(path, f"agents.{aid}", table)
            changes.append(f"{aid} added ×{spec['concurrency']}")
        elif cur.get("profile") != spec["profile"]:
            conflicts.append(aid)
        else:
            diff: dict[str, Any] = {k: spec.get(k) for k in ("model", "effort") if (cur.get(k) or None) != (spec.get(k) or None)}
            if int(cur.get("concurrency", 1)) != int(spec["concurrency"]):
                diff["concurrency"] = int(spec["concurrency"])
            if cur.get("adapter") != spec["adapter"]:
                diff["adapter"] = spec["adapter"]
            before = [str(k) for k in cur.get("defined") or []]
            for k in extras:
                if cur.get(k) != owned[k]:
                    diff[k] = owned[k]
            for k in before:  # a setting the definition wrote earlier and no longer has
                if k not in extras and k in cur:
                    diff[k] = None
            if before != extras:
                diff["defined"] = extras or None
            if diff:
                tomledit.update_section(path, f"agents.{aid}", diff)
                changes.append(f"{aid} " + ", ".join(k if isinstance(v, (dict, list)) else f"{k}={v}" for k, v in diff.items() if k != "defined"))
    for aid, cur in agents.items():
        if isinstance(cur, dict) and cur.get("profile") and aid not in wanted:
            tomledit.write_section(path, f"agents.{aid}", None)
            changes.append(f"{aid} removed")
    return {"ok": True, "path": str(path), "changes": changes, "conflicts": conflicts}


async def _materialize_now() -> dict[str, Any]:
    from .workers.remote import _cfg_path
    try:
        path = _cfg_path(None)
    except FileNotFoundError:
        return {"ok": False, "reason": "no worker.toml on this machine", "changes": [], "conflicts": []}
    got = await _fetch("/profiles/wanted")
    return await asyncio.to_thread(materialize, got.get("tables") or {}, path, got.get("harnesses"))


@app.post("/api/local/materialize")
async def local_materialize() -> dict[str, Any]:
    """Write the tables the profiled projects need into this machine's worker.toml now (the app also does this every
    15 s); returns what changed."""
    try:
        return await _materialize_now()
    except Exception as e:
        return {"ok": False, "reason": str(e)[:200], "changes": [], "conflicts": []}


async def _materialize_loop() -> None:
    """Keep worker.toml in step with the profiles: once when the app starts, then every 15 s (one small request to
    the hub; a project the chat agent just started gets its lead's table without anyone asking)."""
    await asyncio.sleep(1)
    while True:
        try:
            r = await _materialize_now()
            if r.get("changes"):
                log.info("worker.toml follows the profiles: %s", "; ".join(r["changes"]))
            if r.get("conflicts"):
                log.warning("worker.toml has tables a profile wants to write but did not: %s", ", ".join(r["conflicts"]))
        except Exception as e:
            log.debug("materialize skipped: %s", e)
        await asyncio.sleep(15)


@app.on_event("startup")
async def _start_materialize() -> None:
    asyncio.create_task(_materialize_loop())


# ── connections: what this machine has for the hub's harnesses and endpoints ──

@app.get("/api/local/harnesses")
async def local_harnesses() -> dict[str, Any]:
    """Every harness the hub knows, with whether its command is installed on this machine."""
    from .workers import adapters
    try:
        rows = (await _fetch("/harnesses")).get("harnesses") or []
    except Exception as e:
        return {"ok": False, "reason": str(e)[:200], "harnesses": []}
    out = []
    for h in rows:
        binary = h.get("binary") or h["name"]
        out.append({**{k: v for k, v in h.items() if k != "spec"}, "spec": h.get("spec"), "installed": bool(adapters.which(binary))})
    return {"ok": True, "harnesses": out, "host": machine.name()}


# ── the ACP registry: agents this machine can install ──

@app.get("/api/local/registry")
async def local_registry(q: str | None = None, refresh: bool = False) -> dict[str, Any]:
    """The agents the Agent Client Protocol registry lists, with how each would be installed on this machine and
    what is installed already."""
    from . import registry
    try:
        return {"ok": True, "host": machine.name(), **await asyncio.to_thread(registry.listing, q, refresh)}
    except registry.RegistryError as e:
        return {"ok": False, "reason": str(e)[:300], "agents": [], "host": machine.name()}


@app.post("/api/local/registry/install")
async def local_registry_install(request: Request) -> dict[str, Any]:
    """Install an agent from the registry on this machine, declare it on the hub as a harness and bring this
    machine's worker.toml in step, so it can be chosen in a profile at once."""
    from . import registry
    body = await request.json()
    try:
        got = await asyncio.to_thread(registry.install, str(body.get("id") or ""), body.get("how") or None, bool(body.get("allow_unverified")))
    except registry.RegistryError as e:
        return {"ok": False, "reason": str(e)[:400]}
    except Exception as e:
        log.exception("registry install failed")
        return {"ok": False, "reason": f"the install failed: {e}"[:400]}
    name = str(body.get("name") or got["name"])
    r = await client().post("/harnesses", json={"name": name, **got["spec"]})
    if r.status_code >= 400:
        detail = (r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text) or r.reason_phrase
        return {"ok": False, "installed": True, "reason": f"installed here, but the hub did not take it as a harness: {str(detail)[:300]}", **got}
    with contextlib.suppress(Exception):
        await _materialize_now()
    return {"ok": True, **got, "name": name, "host": machine.name()}


@app.delete("/api/local/registry/{agent_id}")
async def local_registry_remove(agent_id: str) -> dict[str, Any]:
    """Take an installed agent off this machine. Its harness stays declared on the hub until you remove it there."""
    from . import registry
    try:
        return await asyncio.to_thread(registry.remove, agent_id)
    except registry.RegistryError as e:
        return {"ok": False, "reason": str(e)[:300]}


@app.post("/api/local/endpoints/probe")
async def local_endpoint_probe(request: Request) -> dict[str, Any]:
    """Ask an API endpoint which models it serves, from this machine and with this machine's key (the variable named
    by `key_env`). Used to fill in an endpoint's model list; the key itself never leaves the machine or the request."""
    body = await request.json()
    base = str(body.get("base_url") or "").strip().rstrip("/")
    fmt_ = str(body.get("format") or "openai")
    key_env = str(body.get("key_env") or "").strip()
    if not re.match(r"^https?://", base):
        return {"ok": False, "error": "base_url starts with http:// or https://", "models": []}
    key = os.environ.get(key_env, "") if key_env else ""
    headers: dict[str, str] = {}
    if fmt_ == "anthropic":
        url = base + ("/models" if base.endswith("/v1") else "/v1/models")
        headers["anthropic-version"] = "2023-06-01"
        if key:
            headers["x-api-key"] = key
    else:
        url = base + "/models"
        if key:
            headers["Authorization"] = f"Bearer {key}"
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(url, headers=headers)
    except httpx.HTTPError as e:
        return {"ok": False, "error": f"no answer from {url}: {type(e).__name__}", "models": [], "key_present": bool(key)}
    if r.status_code >= 400:
        hint = f" ({key_env} is not set on this machine)" if key_env and not key and r.status_code in (401, 403) else ""
        return {"ok": False, "error": f"{url} answered {r.status_code}{hint}", "models": [], "key_present": bool(key)}
    try:
        data = r.json()
    except Exception:
        return {"ok": False, "error": f"{url} did not answer with JSON", "models": [], "key_present": bool(key)}
    rows = data.get("data") if isinstance(data, dict) else data
    models = []
    for m in rows if isinstance(rows, list) else []:
        if isinstance(m, dict) and m.get("id"):
            ctx = m.get("context_length") or m.get("context_window") or (m.get("top_provider") or {}).get("context_length") \
                or m.get("max_context_length") or m.get("max_model_len")
            models.append({"id": str(m["id"]), "context": int(ctx) if isinstance(ctx, (int, float)) and ctx else None})
    return {"ok": True, "models": models[:500], "key_present": bool(key), "url": url}


# ── subscriptions: the agent CLIs on this machine and their sign-ins ──────

_SUBS_TTL = 20.0
_subs_cache: tuple[float, list[dict[str, Any]]] | None = None


def subscriptions() -> list[dict[str, Any]]:
    """One row per agent CLI Hiveswarm can drive on this machine: installed or not, signed in or not (read from the
    files each CLI keeps its login in; nothing is sent anywhere), and the command that fixes it."""
    from .workers import adapters, claude_auth
    cfg = _worker_cfg()
    agents = cfg.get("agents") or {}
    home = Path.home()

    def tables(adapter: str) -> list[str]:
        return [n for n, a in agents.items() if isinstance(a, dict) and a.get("adapter", n) == adapter and a.get("enabled", True) is not False]

    rows: list[dict[str, Any]] = []

    def row(adapter: str, label: str, plan: str, signed: bool | None, detail: str, fix: str) -> None:
        binary = adapters.BINARIES.get(adapter, adapter)
        installed = bool(shutil.which(binary))
        rows.append({"id": adapter, "label": label, "plan": plan, "binary": binary, "installed": installed,
                     "signed_in": signed if installed else None, "detail": detail if installed else f"{binary} is not on PATH",
                     "fix": fix, "tables": tables(adapter)})

    st = claude_auth.status(agents.get("claude_code") if isinstance(agents.get("claude_code"), dict) else {})
    if st["token"]:
        cdetail = "signed in for every lane (one-year token)"
    elif st["login_in_config_dir"]:
        cdetail = "using a /login that expires; hm login claude stores a one-year token"
    else:
        cdetail = "not signed in"
    row("claude_code", "Claude Code", "Claude subscription", bool(st["token"] or st["login_in_config_dir"]), cdetail, "claude setup-token, then: hm login claude")
    codex = (home / ".codex" / "auth.json").is_file()
    row("codex", "Codex", "ChatGPT subscription", codex, "signed in" if codex else "not signed in", "codex login")
    gem = any((home / ".gemini" / f).is_file() for f in ("oauth_creds.json", "google_accounts.json"))
    row("gemini", "Gemini CLI", "Google account", gem, "signed in" if gem else "not signed in", "gemini (once, and pick your login)")
    cur = any(p.is_file() for p in (home / ".cursor" / "cli-config.json", home / ".config" / "cursor" / "auth.json"))
    row("cursor", "Cursor", "Cursor subscription", cur if cur else None, "signed in" if cur else "sign-in not checked; run cursor-agent status", "cursor-agent login")
    agy = (home / ".antigravity").is_dir() or (home / ".config" / "antigravity").is_dir()
    row("antigravity", "Antigravity", "Google account", agy if agy else None, "configured" if agy else "sign-in not checked", "agy (once, and sign in)")
    known = {r["id"] for r in rows}
    for name in sorted(adapters.ADAPTERS):
        if name not in known and name not in ("prime_agent", "local_direct"):
            row(name, name, "plugin", None, "plugin adapter", "")
    return rows


@app.get("/api/local/subscriptions")
async def local_subscriptions() -> dict[str, Any]:
    global _subs_cache
    now = time.monotonic()
    if _subs_cache is None or now - _subs_cache[0] > _SUBS_TTL:
        _subs_cache = (now, await asyncio.to_thread(subscriptions))
    return {"host": S.hostname, "subscriptions": _subs_cache[1]}


# ── local project copies (this machine) ───────────────────────────────────

@app.post("/api/local/open")
async def local_open(request: Request) -> dict[str, Any]:
    """Reveal a project's local copy in the file manager (Explorer from WSL)."""
    from .workers.local_copy import open_folder
    body = await request.json()
    name = str(body.get("project") or "")
    projects = await _fetch("/projects")
    local = (projects.get(name) or {}).get("local") or {}
    path = local.get("path")
    if not path or local.get("host") != S.hostname:
        return {"ok": False, "reason": "no copy of this project on this machine yet"}
    if not os.path.isdir(path):
        return {"ok": False, "reason": f"{path} does not exist"}
    return {"ok": open_folder(path), "path": path, "win_path": local.get("win_path")}


@app.post("/api/local/sync")
async def local_sync(request: Request) -> dict[str, Any]:
    """Fast-forward this machine's copy of a project now instead of waiting for the worker's next pass."""
    from .workers.local_copy import LocalCopies

    class _Client:
        def get(self, path: str, timeout: int = 30, **params: Any) -> Any:
            import httpx as _h
            r = _h.get(S.daemon + path, params=params, headers={"Authorization": f"Bearer {S.token}"} if S.token else {}, timeout=timeout)
            r.raise_for_status()
            return r.json()

        def post(self, path: str, body: dict[str, Any], timeout: int = 30) -> Any:
            import httpx as _h
            r = _h.post(S.daemon + path, json=body, headers={"Authorization": f"Bearer {S.token}"} if S.token else {}, timeout=timeout)
            r.raise_for_status()
            return r.json()

    body = await request.json()
    name = str(body.get("project") or "")
    copies = LocalCopies(_Client(), _worker_cfg(), S.hostname)
    if not copies.enabled:
        return {"ok": False, "reason": "local copies are off in worker.toml"}
    projects = await _fetch("/projects")
    if name not in projects:
        return {"ok": False, "reason": "no such project"}
    return await asyncio.to_thread(copies.sync_one, name, projects[name], True)


# ── planning (runs Claude Code on this machine) ──────────────────────────

@app.post("/api/plan")
async def plan(request: Request) -> dict[str, Any]:
    from .tui import decompose as _decompose
    body = await request.json()
    goal = str(body.get("goal") or "").strip()
    project = str(body.get("project") or "")
    new_repo = bool(body.get("new_repo"))
    if not goal:
        return {"tasks": [], "error": "empty goal"}
    repo = ""
    templates: list[str] = []
    try:
        projects = await _fetch("/projects")
        p = projects.get(project) or {}
        repo = p.get("repo_path") or ""
        templates = list(p.get("acceptance_templates") or [])
    except Exception:
        pass
    tasks, err = await _decompose.decompose(goal, project, repo, templates, new_repo=new_repo)
    return {"tasks": tasks, "error": err}


# ── API proxy ────────────────────────────────────────────────────────────

@app.api_route("/api/{path:path}", methods=["GET", "POST", "DELETE", "PUT", "PATCH"])
async def proxy(path: str, request: Request) -> Response:
    body = await request.body()
    try:
        r = await client().request(request.method, "/" + path, params=dict(request.query_params), content=body or None,
                                   headers={"Content-Type": request.headers.get("content-type", "application/json")})
    except httpx.HTTPError as e:
        return JSONResponse({"detail": f"cannot reach the daemon at {S.daemon}: {type(e).__name__}"}, status_code=502)
    return Response(content=r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))


# ── terminal bridge ──────────────────────────────────────────────────────

def _tmux(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["tmux", "-L", TMUX_SOCKET, *args], capture_output=True, text=True, timeout=10)


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", max(rows, 2), max(cols, 10), 0, 0))


_ANSI_RE = __import__("re").compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[()][A-Za-z0-9]|\x1b[=>]")


def _crop_ansi(line: str, cols: int) -> str:
    out: list[str] = []
    visible = 0
    i = 0
    n = len(line)
    while i < n:
        m = _ANSI_RE.match(line, i)
        if m:
            out.append(m.group(0))
            i = m.end()
            continue
        ch = line[i]
        w = 2 if __import__("unicodedata").east_asian_width(ch) in ("W", "F") else 1
        if visible + w > cols:
            break
        out.append(ch)
        visible += w
        i += 1
    return "".join(out) + "\x1b[0m"


async def _snapshot_loop(ws: WebSocket, win: str, cols: int, rows: int, mini: bool = False) -> None:
    """A read-only view of a tmux window, re-sent when it changes. Cropped to the viewer's size by default. With
    `mini`, the whole visible screen is sent as it is, preceded by its size whenever that changes, so the viewer can
    draw the terminal at its real dimensions and scale the picture down: a live miniature that never resizes the
    agent's own terminal."""
    last = ""
    size = (0, 0)
    every = 0.7 if mini else 0.45
    while True:
        try:
            msg = await asyncio.wait_for(ws.receive(), timeout=every)
            if msg.get("type") == "websocket.disconnect":
                return
            if msg.get("text"):
                try:
                    m = json.loads(msg["text"])
                    if m.get("type") == "resize":
                        cols, rows = int(m["cols"]), int(m["rows"])
                        last = ""
                except Exception:
                    pass
        except TimeoutError:
            pass
        if mini:
            r = await asyncio.to_thread(_tmux, "display-message", "-p", "-t", win, "#{pane_width} #{pane_height}", ";",
                                        "capture-pane", "-e", "-p", "-t", win)
            if r.returncode != 0:
                await ws.send_text(json.dumps({"type": "error", "message": "the terminal window is gone"}))
                return
            head, _, body = r.stdout.partition("\n")
            try:
                w, h = (int(x) for x in head.split())
            except ValueError:
                continue
            if (w, h) != size:
                size = (w, h)
                last = ""
                await ws.send_text(json.dumps({"type": "size", "cols": w, "rows": h}))
            lines = body.rstrip("\n").split("\n")[:h]
            frame = "\x1b[2J\x1b[H" + "\r\n".join(ln + "\x1b[0m" for ln in lines)
        else:
            r = await asyncio.to_thread(_tmux, "capture-pane", "-e", "-p", "-t", win, "-S", f"-{max(rows * 3, 60)}")
            if r.returncode != 0:
                await ws.send_text(json.dumps({"type": "error", "message": "the terminal window is gone"}))
                return
            lines = r.stdout.rstrip("\n").split("\n")
            while lines and not _ANSI_RE.sub("", lines[-1]).strip():
                lines.pop()
            shown = lines[-rows:] if rows > 0 else lines
            frame = "\x1b[2J\x1b[H" + "\r\n".join(_crop_ansi(ln, cols) for ln in shown)
        if frame != last:
            last = frame
            await ws.send_bytes(frame.encode())


@app.websocket("/ws/term/{tid}")
async def term(ws: WebSocket, tid: str) -> None:
    await ws.accept()
    try:
        d = await _fetch(f"/sessions/{tid}")
    except Exception as e:
        await ws.send_text(json.dumps({"type": "error", "message": f"no such session: {e}"}))
        await ws.close()
        return
    sess = d.get("session") or {}
    win = sess.get("tmux")
    if not S.tmux or not win:
        await ws.send_text(json.dumps({"type": "error", "message": "this session has no terminal yet"}))
        await ws.close()
        return
    if sess.get("host") != S.hostname:
        await ws.send_text(json.dumps({"type": "error", "message": f"terminal lives on {sess.get('host')}; run hm ui there"}))
        await ws.close()
        return
    if _tmux("display-message", "-p", "-t", str(win), "#{window_id}").returncode != 0:
        await ws.send_text(json.dumps({"type": "error", "message": "the terminal window is gone"}))
        await ws.close()
        return
    if ws.query_params.get("mode") in ("snapshot", "mini"):
        cols = int(ws.query_params.get("cols") or 80)
        rows = int(ws.query_params.get("rows") or 24)
        try:
            await _snapshot_loop(ws, str(win), cols, rows, mini=ws.query_params.get("mode") == "mini")
        except WebSocketDisconnect:
            pass
        finally:
            try:
                await ws.close()
            except Exception:
                pass
        return
    view = f"v-{secrets.token_hex(3)}"
    r = _tmux("new-session", "-d", "-t", TMUX_SESSION, "-s", view)
    if r.returncode != 0:
        await ws.send_text(json.dumps({"type": "error", "message": f"tmux: {r.stderr.strip()[:200]}"}))
        await ws.close()
        return
    _tmux("select-window", "-t", f"{view}:{win}")
    _tmux("set-option", "-t", view, "status", "off")
    _tune_tmux()
    cols, rows = 120, 36
    try:
        first = await asyncio.wait_for(ws.receive_text(), timeout=2)
        m = json.loads(first)
        if m.get("type") == "resize":
            cols, rows = int(m["cols"]), int(m["rows"])
    except Exception:
        pass
    pid, fd = pty.fork()
    if pid == 0:
        env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor", "LANG": os.environ.get("LANG") or "C.UTF-8"}
        env.pop("TMUX", None)
        os.execvpe("tmux", ["tmux", "-L", TMUX_SOCKET, "attach-session", "-t", view], env)
    _set_winsize(fd, rows, cols)
    loop = asyncio.get_running_loop()
    reader_done = asyncio.Event()

    def _on_readable() -> None:
        try:
            data = os.read(fd, 65536)
        except OSError:
            data = b""
        if not data:
            loop.remove_reader(fd)
            reader_done.set()
            return
        asyncio.ensure_future(ws.send_bytes(data))

    loop.add_reader(fd, _on_readable)
    try:
        while not reader_done.is_set():
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=0.5)
            except TimeoutError:
                continue
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                os.write(fd, msg["bytes"])
            elif msg.get("text") is not None:
                t = msg["text"]
                if t.startswith("{"):
                    try:
                        m = json.loads(t)
                    except Exception:
                        m = {}
                    if m.get("type") == "resize":
                        _set_winsize(fd, int(m["rows"]), int(m["cols"]))
                        continue
                    if m.get("type") == "input":
                        os.write(fd, m.get("data", "").encode())
                        continue
                os.write(fd, t.encode())
    except WebSocketDisconnect:
        pass
    finally:
        try:
            loop.remove_reader(fd)
        except Exception:
            pass
        try:
            os.kill(pid, signal.SIGHUP)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass
        _tmux("kill-session", "-t", view)
        try:
            await ws.close()
        except Exception:
            pass


_TUNED = False


def _tune_tmux() -> None:
    """Same viewer options the worker sets, in case this app is talking to a tmux server an older worker started."""
    global _TUNED
    if _TUNED:
        return
    _tmux("set-option", "-g", "mouse", "on")
    _tmux("set-option", "-as", "terminal-features", "xterm-256color:clipboard")
    _tmux("set-option", "-ga", "terminal-overrides", "xterm-256color:Ms=\\E]52;%p1%s;%p2%s\\007")
    _tmux("unbind", "-n", "MouseDown3Pane")
    _tmux("unbind", "-n", "M-MouseDown3Pane")
    _TUNED = True


# ── static app ───────────────────────────────────────────────────────────

@app.api_route("/{path:path}", methods=["GET", "HEAD"])
async def static(path: str) -> Response:
    """The built app. `index.html` (and the manifest) must be checked against the server on every load, so an
    upgraded engine shows its own page the moment the window opens; the hashed files under `assets/` never change
    under one name, so the browser may keep those for good."""
    if not DIST.exists():
        return JSONResponse({"detail": "the web app is not built into this install (missing ui_dist)"}, status_code=503)
    target = (DIST / path).resolve() if path else DIST / "index.html"
    if path and target.is_file() and str(target).startswith(str(DIST.resolve())):
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})


def _open_browser(url: str) -> None:
    for cmd in (["wslview", url], ["xdg-open", url], ["cmd.exe", "/c", "start", "", url], ["open", url]):
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                continue


def main(port: int = 7790, host: str = "127.0.0.1", open_browser: bool = True) -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    url = f"http://{host}:{port}"
    log.info("Hiveswarm app on %s (daemon %s, terminals on %s)", url, S.daemon, S.hostname)
    if open_browser:
        _open_browser(url)
    uvicorn.run(app, host=host, port=port, log_level="warning")
