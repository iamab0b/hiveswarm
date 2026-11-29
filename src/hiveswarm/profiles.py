"""Profiles: a named set of models for a project's swarm, saved in the hub's config.toml.

A profile says which model leads (the goal session) and which coders take the tasks, each with a count of lanes.
The chat agent is not part of a profile: it exists before any project does, so its model is one setting for the
whole app (`[chat]` in config.toml). A `chat` table left in a profile by 0.3 is read without complaint and ignored.

    [profiles.deep]
    note = "Opus leads, two Opus medium lanes, Codex for tests"

    [profiles.deep.lead]
    adapter = "claude_code"
    model = "opus"
    effort = "max"

    [profiles.deep.coders.claude-opus-medium]
    adapter = "claude_code"
    model = "opus"
    effort = "medium"
    count = 2

A project picks a profile (`projects.<name>.profile`) and from its first task on that choice is fixed; only the
lane counts stay editable, per project (`projects.<name>.lanes = { "deep-claude-opus-medium" = 3 }`). The lead
and every coder become `[agents.*]` tables in the worker.toml of the machine running the app, named after the
profile (`deep-lead`, `deep-claude-opus-medium`), which the app writes and keeps in step (`ui_server.materialize`).
A project without a profile works as before: any agent, or the roster in `projects.<name>.agents`.
"""
from __future__ import annotations

import re
from typing import Any

from . import db, endpoints
from .config import Config, load_current

NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,24}")
MAX_COUNT = 32
HUB_ADAPTERS = ("prime_agent", "local_direct")  # lanes the hub runs itself: one each, nothing to write to a worker.toml
SHORT = {"claude_code": "claude", "antigravity": "agy", "prime_agent": "prime", "local_direct": "direct"}


class ProfileError(ValueError):
    pass


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def coder_key(adapter: str, model: str | None, effort: str | None, endpoint: str | None = None) -> str:
    """The table key of a coder inside its profile, from what it runs: `claude-opus-medium`, `codex-gpt-5-5-high`,
    `opencode-qwen3-coder-openrouter` when it goes through an endpoint."""
    parts = [SHORT.get(adapter, adapter).replace("_", "-")]
    if model:
        parts.append(_slug(model))
    if effort:
        parts.append(_slug(effort))
    if endpoint:
        parts.append(_slug(endpoint))
    return "-".join(p for p in parts if p)[:48].strip("-")


def lead_id(profile: str) -> str:
    return f"{profile}-lead"


def coder_id(profile: str, key: str) -> str:
    return f"{profile}-{key}"


# What an agent definition may carry besides adapter, model and effort. One definition describes the chat agent, a
# profile's lead and each of its coders; all of it ends up in the agent's `[agents.*]` table on the worker.
EXTRAS = ("endpoint", "context", "permission_mode", "timeout", "max_turns", "max_tokens", "flags", "env", "mcp_servers")
PERMISSION_MODES = ("auto", "acceptEdits", "bypass", "ask")
CHAT_BUILTIN = ("claude_code", "codex")  # built-in harnesses that can be the chat agent; any ACP harness can too


def known_harnesses(cfg: Config | None) -> dict[str, dict[str, Any]]:
    """Every harness a role may name: the built-in adapters and plugins of this installation, plus the ones declared
    under `[harnesses.*]`. Each entry says its kind, whether it takes an effort and which values, and its models."""
    from .workers import adapters, harness
    adapters.load_plugins()
    out: dict[str, dict[str, Any]] = {}
    for name, fn in adapters.ADAPTERS.items():
        if getattr(fn, "harness", None) is not None:
            continue
        out[name] = {"kind": "builtin" if name in adapters.BUILTIN else "plugin", "binary": adapters.BINARIES.get(name, name),
                     "efforts": list(adapters.EFFORTS.get(name) or []), "effort": name in adapters.EFFORT_FLAGS,
                     "models": list(adapters.MODELS.get(name) or []),
                     "sessions": name in adapters.BUILTIN or getattr(fn, "session_argv", None) is not None,
                     "chat": name in CHAT_BUILTIN}
    for name, spec in harness.listing((cfg.raw.get("harnesses") if cfg else None) or {}).items():
        if spec.get("error"):
            out[name] = {"kind": spec.get("kind", "cli"), "error": spec["error"], "declared": True, "effort": False, "efforts": [],
                         "models": [], "sessions": False, "chat": False}
            continue
        acp = spec["kind"] == "acp"
        uses_effort = acp or bool(spec.get("efforts")) or any("{effort}" in str(x) for x in (spec.get("headless") or []) + (spec.get("interactive") or []))
        out[name] = {"kind": spec["kind"], "binary": spec.get("binary"), "efforts": list(spec.get("efforts") or []),
                     "effort": uses_effort, "models": list(spec.get("models") or []), "declared": True,
                     "sessions": acp or bool(spec.get("interactive")), "headless": acp or bool(spec.get("headless")),
                     "chat": acp, "spec": spec}
    return out


def _role(raw: Any, what: str, cfg: Config | None = None, chat: bool = False) -> dict[str, Any]:
    """Validate one agent definition and return its canonical form: adapter, model, effort, then only the extras
    that are set."""
    if not isinstance(raw, dict):
        raise ProfileError(f"{what}: expected a table with adapter, model and effort")
    known = known_harnesses(cfg)
    adapter = str(raw.get("adapter") or raw.get("harness") or "claude_code")
    if adapter not in known and adapter not in HUB_ADAPTERS:
        raise ProfileError(f"{what}: unknown harness {adapter}")
    info = known.get(adapter) or {"effort": False, "efforts": [], "chat": False}
    if info.get("error"):
        raise ProfileError(f"{what}: the {adapter} harness is not valid: {info['error']}")
    if chat and not info.get("chat"):
        raise ProfileError(f"{what}: {adapter} cannot be the chat agent; use Claude Code, Codex or an ACP harness")
    model = (str(raw.get("model") or "").strip() or None)
    effort = (str(raw.get("effort") or "").strip() or None)
    if effort:
        if not info.get("effort"):
            raise ProfileError(f"{what}: {adapter} has no effort setting")
        if info.get("efforts") and effort not in info["efforts"]:
            raise ProfileError(f"{what}: effort for {adapter} is one of {', '.join(info['efforts'])}")
    out: dict[str, Any] = {"adapter": adapter, "model": model, "effort": effort}
    endpoint = str(raw.get("endpoint") or "").strip()
    if endpoint:
        if adapter in HUB_ADAPTERS:
            raise ProfileError(f"{what}: a hub lane has its own endpoint in the hub's config")
        if cfg is not None and endpoint not in (cfg.raw.get("endpoints") or {}):
            raise ProfileError(f"{what}: no endpoint named {endpoint}")
        out["endpoint"] = endpoint
    for key, low, high in (("context", 1000, 100_000_000), ("timeout", 30, 172_800),
                           ("max_turns", 1, 100_000), ("max_tokens", 1_000, 10_000_000_000)):
        v = raw.get(key)
        if v in (None, "", 0):
            continue
        try:
            n = int(v)
        except (TypeError, ValueError) as e:
            raise ProfileError(f"{what}: {key} is a number") from e
        if not low <= n <= high:
            raise ProfileError(f"{what}: {key} is between {low} and {high}")
        out[key] = n
    mode = str(raw.get("permission_mode") or "").strip()
    if mode:
        if mode not in PERMISSION_MODES:
            raise ProfileError(f"{what}: permission_mode is one of {', '.join(PERMISSION_MODES)}")
        out["permission_mode"] = mode
    flags = raw.get("flags")
    if flags:
        if isinstance(flags, str):
            import shlex
            flags = shlex.split(flags)
        if not isinstance(flags, list) or len(flags) > 24:
            raise ProfileError(f"{what}: flags is a list of up to 24 command-line arguments")
        out["flags"] = [str(f) for f in flags]
    env = raw.get("env")
    if env:
        if not isinstance(env, dict) or len(env) > 24 or not all(endpoints.ENV_RE.fullmatch(str(k)) for k in env):
            raise ProfileError(f"{what}: env is a table of up to 24 environment variables")
        out["env"] = {str(k): str(v) for k, v in env.items()}
    servers = raw.get("mcp_servers")
    if servers:
        if not isinstance(servers, dict) or len(servers) > 8:
            raise ProfileError(f"{what}: mcp_servers is a table of up to 8 servers, each with a command")
        clean: dict[str, Any] = {}
        for sname, s in servers.items():
            if not NAME_RE.fullmatch(str(sname)) or not isinstance(s, dict) or not str(s.get("command") or "").strip():
                raise ProfileError(f"{what}: mcp server {sname}: a name of letters, digits, - and _, and a command")
            one: dict[str, Any] = {"command": str(s["command"]).strip()}
            args = s.get("args")
            if args:
                if not isinstance(args, list):
                    raise ProfileError(f"{what}: mcp server {sname}: args is a list")
                one["args"] = [str(a) for a in args]
            senv = s.get("env")
            if senv:
                if not isinstance(senv, dict) or not all(endpoints.ENV_RE.fullmatch(str(k)) for k in senv):
                    raise ProfileError(f"{what}: mcp server {sname}: env is a table of environment variables")
                one["env"] = {str(k): str(v) for k, v in senv.items()}
            clean[str(sname)] = one
        out["mcp_servers"] = clean
    return out


def normalize(name: str, body: dict[str, Any], cfg: Config | None = None) -> dict[str, Any]:
    """Validate a profile as the API or config.toml gives it and return the canonical form that is stored:
    coders keyed by what they run (two entries that run the same thing merge, counts added)."""
    if cfg is None:
        try:
            cfg = load_current()
        except Exception:
            cfg = None
    if not NAME_RE.fullmatch(name or ""):
        raise ProfileError("name: letters, digits, - and _ only, up to 24 characters")
    if not isinstance(body, dict):
        raise ProfileError("expected a table")
    lead = _role(body.get("lead") or {}, "lead", cfg)
    if lead["adapter"] in HUB_ADAPTERS:
        raise ProfileError("lead: a hub lane cannot run the goal session; pick a CLI agent")
    if not (known_harnesses(cfg).get(lead["adapter"]) or {}).get("sessions"):
        raise ProfileError(f"lead: {lead['adapter']} cannot run in a terminal, so it cannot lead")
    raw_coders = body.get("coders") or {}
    items: list[Any] = list(raw_coders.values()) if isinstance(raw_coders, dict) else list(raw_coders) if isinstance(raw_coders, list) else []
    coders: dict[str, dict[str, Any]] = {}
    for i, c in enumerate(items):
        role = _role(c, f"coders[{i}]", cfg)
        try:
            count = int((c or {}).get("count", 1))
        except (TypeError, ValueError) as e:
            raise ProfileError(f"coders[{i}]: count must be a number") from e
        if role["adapter"] in HUB_ADAPTERS:
            count = 1
        if not 1 <= count <= MAX_COUNT:
            raise ProfileError(f"coders[{i}]: count is between 1 and {MAX_COUNT}")
        key = coder_key(role["adapter"], role["model"], role["effort"], role.get("endpoint"))
        if key in coders:
            coders[key]["count"] = min(MAX_COUNT, coders[key]["count"] + count) if role["adapter"] not in HUB_ADAPTERS else 1
        else:
            coders[key] = {**role, "count": count}
    if not coders:
        raise ProfileError("a profile needs at least one coder")
    note = str(body.get("note") or "").strip()[:200]
    out: dict[str, Any] = {"lead": lead, "coders": coders}
    if note:
        out["note"] = note
    return out


def roles_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two canonical profiles run the same thing (the note aside)."""
    return a.get("lead") == b.get("lead") and a.get("coders") == b.get("coders")


# ── reading what is on file ─────────────────────────────────────────────

def listing(cfg: Config) -> dict[str, dict[str, Any]]:
    """Every `[profiles.*]` table in canonical form; a table that does not validate is kept with an `error`."""
    out: dict[str, dict[str, Any]] = {}
    for name, raw in (cfg.raw.get("profiles") or {}).items():
        try:
            out[name] = normalize(name, raw if isinstance(raw, dict) else {}, cfg)
        except ProfileError as e:
            out[name] = {"lead": {}, "coders": {}, "error": str(e)}
    return out


def get(cfg: Config, name: str) -> dict[str, Any] | None:
    return listing(cfg).get(name)


def users(cfg: Config, name: str) -> list[dict[str, Any]]:
    """The projects that reference a profile, with whether each has started."""
    out = []
    for pname, p in (cfg.raw.get("projects") or {}).items():
        if (p or {}).get("profile") == name:
            out.append({"project": pname, "started": started(pname)})
    return out


def started(project: str) -> bool:
    """A project has started once it has a task (a goal session counts, its chat agent does not); from then on
    its profile is fixed."""
    return db.one(f"SELECT 1 FROM tasks WHERE project = ? AND {db.NOT_CHAT} LIMIT 1", project) is not None


def task_count(project: str) -> int:
    r = db.one(f"SELECT COUNT(*) AS n FROM tasks WHERE project = ? AND {db.NOT_CHAT}", project)
    return int(r["n"]) if r else 0


def for_project(cfg: Config, project: str) -> dict[str, Any] | None:
    """The project's profile resolved to agent ids and effective lane counts, or None when it has no profile."""
    p = cfg.project(project)
    name = p.get("profile")
    if not name:
        return None
    prof = get(cfg, name)
    if prof is None:
        return {"name": name, "error": f"no profile named {name} in config.toml", "lead": None, "coders": []}
    if prof.get("error"):
        return {"name": name, "error": prof["error"], "lead": None, "coders": []}
    overrides = p.get("lanes") or {}
    coders = []
    for key, c in prof["coders"].items():
        hub = c["adapter"] in HUB_ADAPTERS
        aid = c["adapter"] if hub else coder_id(name, key)
        count = c["count"]
        if not hub and aid in overrides:
            try:
                count = max(0, min(MAX_COUNT, int(overrides[aid])))
            except (TypeError, ValueError):
                pass
        coders.append({**{k: c[k] for k in EXTRAS if k in c},
                       "key": key, "agent_id": aid, "adapter": c["adapter"], "model": c["model"], "effort": c["effort"],
                       "count": count, "default_count": c["count"], "hub": hub})
    return {"name": name, "note": prof.get("note") or "",
            "lead": {"agent_id": lead_id(name), **prof["lead"]},
            "coders": coders}


def definition(cfg: Config, project: str, agent_id: str) -> dict[str, Any] | None:
    """The agent definition behind one of a profiled project's agents (its lead or a coder), or None."""
    r = for_project(cfg, project)
    if not r or r.get("error"):
        return None
    if r.get("lead") and r["lead"]["agent_id"] == agent_id:
        return dict(r["lead"])
    return next((dict(c) for c in r["coders"] if c["agent_id"] == agent_id), None)


def session_mode(cfg: Config, project: str, agent_id: str, asked: str) -> str:
    """The permission mode of a session: the one asked for, else (when nothing but the default was asked) the one
    its agent's definition names."""
    if asked != "auto":
        return asked
    mode = (definition(cfg, project, agent_id) or {}).get("permission_mode")
    return str(mode) if mode else asked


def roster_for(cfg: Config, project: str) -> list[str]:
    """Which agents may take a project's work: its profile's coders, else `projects.<name>.agents`, else anyone."""
    r = for_project(cfg, project)
    if r and not r.get("error"):
        return [c["agent_id"] for c in r["coders"] if c["count"] > 0]
    return [str(a) for a in (cfg.project(project).get("agents") or [])]


def lead_agent(cfg: Config, project: str) -> str | None:
    """The agent id a profiled project's goal session runs on, or None when the project has no profile."""
    r = for_project(cfg, project)
    return r["lead"]["agent_id"] if r and r.get("lead") else None


def agent_ids(cfg: Config, project: str) -> set[str]:
    r = for_project(cfg, project)
    if not r or r.get("error"):
        return set()
    return {r["lead"]["agent_id"], *(c["agent_id"] for c in r["coders"])}


def wanted(cfg: Config) -> dict[str, dict[str, Any]]:
    """The `[agents.*]` tables every profiled project needs, as the machine running the app should have them:
    the lead with one lane per project on the profile, each coder with the largest count any of those projects
    asks for. Hub lanes are not tables and are left out."""
    tables: dict[str, dict[str, Any]] = {}
    for pname in (cfg.raw.get("projects") or {}):
        r = for_project(cfg, pname)
        if not r or r.get("error"):
            continue
        lead = r["lead"]
        t = tables.get(lead["agent_id"])
        if t is None:
            tables[lead["agent_id"]] = {**table_fields(cfg, lead), "concurrency": 1, "profile": r["name"], "role": "lead"}
        else:
            t["concurrency"] = min(MAX_COUNT, t["concurrency"] + 1)
        for c in r["coders"]:
            if c["hub"]:
                continue
            t = tables.get(c["agent_id"])
            if t is None:
                tables[c["agent_id"]] = {**table_fields(cfg, c), "concurrency": c["count"], "profile": r["name"], "role": "coder"}
            else:
                t["concurrency"] = max(t["concurrency"], c["count"])
    return tables


# The keys of an `[agents.*]` table that a definition owns: the app writes them and takes them away again.
TABLE_KEYS = ("adapter", "model", "effort", "endpoint", "base_url", "api_format", "key_env", "context", "permission_mode",
              "timeout", "max_turns", "max_tokens", "flags", "env", "mcp_servers")


def table_fields(cfg: Config, role: dict[str, Any]) -> dict[str, Any]:
    """An agent definition as the keys of its worker table, with its endpoint resolved to an address."""
    out: dict[str, Any] = {"adapter": role["adapter"], "model": role.get("model"), "effort": role.get("effort")}
    for k in EXTRAS:
        if role.get(k) not in (None, "", [], {}):
            out[k] = role[k]
    out.update(endpoints.resolve(cfg, role))
    return out


def wanted_harnesses(cfg: Config) -> dict[str, dict[str, Any]]:
    """The declared harnesses, valid ones only, as the worker should have them under `[harnesses.*]`."""
    from .workers import harness
    return {n: s for n, s in harness.listing(cfg.raw.get("harnesses") or {}).items() if not s.get("error")}


def describe(r: dict[str, Any]) -> str:
    """One line for logs and the CLI: `deep: lead claude opus max · claude opus medium ×2, codex ×1`."""
    def role(x: dict[str, Any] | None) -> str:
        if not x:
            return "?"
        via = f"via {x['endpoint']}" if x.get("endpoint") else None
        return " ".join(s for s in (x.get("adapter"), x.get("model"), x.get("effort"), via) if s)
    if r.get("error"):
        return f"{r.get('name')}: {r['error']}"
    coders = ", ".join(f"{role(c)} ×{c['count']}" for c in r.get("coders") or [])
    return f"{r['name']}: lead {role(r.get('lead'))} · {coders}"


def chat_role(cfg: Config) -> dict[str, Any]:
    """The chat agent's definition: `[chat]` in config.toml, validated like a profile role. It runs on Claude Code
    unless `adapter` names Codex or an ACP harness."""
    raw = dict(cfg.raw.get("chat") or {})
    raw.pop("enabled", None)
    try:
        return _role(raw, "chat", cfg, chat=True)
    except ProfileError as e:
        return {"adapter": "claude_code", "model": None, "effort": None, "error": str(e)}


def default_profile(cfg: Config) -> str | None:
    """The profile a project started from the chat agent gets when none is named (`[defaults] profile`)."""
    name = str((cfg.raw.get("defaults") or {}).get("profile") or "").strip()
    return name if name and name in (cfg.raw.get("profiles") or {}) else None
