"""Harnesses declared in config instead of code, and what an agent definition adds to any harness.

A harness is whatever drives one coding agent. Six are built in (adapters.py) and a package can add more as a plugin.
This module adds two kinds that need no code, declared under `[harnesses.<name>]` in the hub's config.toml (the app
copies them into the worker.toml of the machine it runs on) or in a worker.toml directly:

    [harnesses.aider]                      # kind = "cli": command-line templates
    binary = "aider"
    headless = ["aider", "--yes-always", "--no-auto-commits", "--model", "{model}", "--message", "{prompt}"]
    interactive = ["aider", "--no-auto-commits", "--model", "{model}"]

    [harnesses.goose]                      # kind = "acp": an Agent Client Protocol agent (see acp.py)
    kind = "acp"
    command = ["goose", "acp"]

Template rules: `{prompt}`, `{model}`, `{effort}`, `{mode}`, `{cwd}`, `{base_url}`, `{key_env}`, `{api_key}` and
`{context}` are replaced in each element. An element whose placeholder has no value is dropped,
together with the flag in front of it (an element starting with `-`), so `["--model", "{model}"]` disappears when no
model is set. With `prompt = "stdin"` the prompt is written to the process's standard input instead.

An agent definition (a profile's lead or coder, the chat agent, an `[agents.*]` table) can also carry `env`, `flags`
and an API endpoint (`base_url`, `api_format`, `key_env`, written there from `[endpoints.<name>]`); `extra_env`
turns the last two into the environment variables the common CLIs read.
"""
from __future__ import annotations

import os
import re
from typing import Any

from . import adapters

KINDS = ("cli", "acp")
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")


class HarnessError(ValueError):
    pass


def endpoint_env(cfg: dict[str, Any]) -> dict[str, str]:
    """The environment variables that point a CLI at the definition's API endpoint. OpenAI-format endpoints set
    OPENAI_BASE_URL / OPENAI_API_BASE / OPENAI_API_KEY; Anthropic-format ones ANTHROPIC_BASE_URL and, when a key is
    configured, ANTHROPIC_AUTH_TOKEN. The key is read from the variable named by `key_env` on this machine."""
    base = str(cfg.get("base_url") or "").strip()
    if not base:
        return {}
    key = os.environ.get(str(cfg.get("key_env") or ""), "") if cfg.get("key_env") else ""
    if (cfg.get("api_format") or "openai") == "anthropic":
        env = {"ANTHROPIC_BASE_URL": base}
        if key:
            env["ANTHROPIC_AUTH_TOKEN"] = key
        return env
    env = {"OPENAI_BASE_URL": base, "OPENAI_API_BASE": base}
    if key:
        env["OPENAI_API_KEY"] = key
    return env


def extra_env(cfg: dict[str, Any]) -> dict[str, str]:
    """Everything an agent definition adds to its harness's environment: the endpoint, then its own `env` table."""
    env = endpoint_env(cfg)
    raw = cfg.get("env")
    if isinstance(raw, dict):
        env.update({str(k): str(v) for k, v in raw.items()})
    return env


def values(cfg: dict[str, Any], prompt: str = "", mode: str = "auto", cwd: str = "", mcp_config: str = "") -> dict[str, str]:
    key_env = str(cfg.get("key_env") or "")
    return {"prompt": prompt, "model": str(cfg.get("model") or ""), "effort": str(cfg.get("effort") or ""),
            "mode": mode, "cwd": cwd, "base_url": str(cfg.get("base_url") or ""), "key_env": key_env,
            "api_key": os.environ.get(key_env, "") if key_env else "", "context": str(cfg.get("context") or ""),
            "mcp_config": mcp_config}


def expand(template: list[Any], vals: dict[str, str]) -> list[str]:
    """Fill a command-line template; see the module docstring for the dropping rule."""
    out: list[str] = []
    for raw in template:
        el = str(raw)
        names = PLACEHOLDER.findall(el)
        known = [n for n in names if n in vals]
        if known and any(not vals[n] for n in known):
            if out and out[-1].startswith("-") and el.strip() == "{" + known[0] + "}":
                out.pop()
            continue
        if not names and el.startswith("~/"):
            el = os.path.expanduser(el)  # a path under the home directory (an agent installed from the ACP registry)
        out.append(PLACEHOLDER.sub(lambda m: vals.get(m.group(1), m.group(0)), el))
    return out


def normalize(name: str, raw: Any) -> dict[str, Any]:
    """Validate a `[harnesses.<name>]` table and return its canonical form."""
    if not NAME_RE.fullmatch(name or ""):
        raise HarnessError("name: lower-case letters, digits and _ only, starting with a letter, up to 32 characters")
    if name in adapters.BUILTIN:
        raise HarnessError(f"{name} is a built-in harness; pick another name")
    if not isinstance(raw, dict):
        raise HarnessError("expected a table")
    kind = str(raw.get("kind") or "cli")
    if kind not in KINDS:
        raise HarnessError(f"kind is one of {', '.join(KINDS)}")
    out: dict[str, Any] = {"kind": kind}

    def argv(key: str, required: bool) -> list[str] | None:
        v = raw.get(key)
        if v in (None, "", []):
            if required:
                raise HarnessError(f"{key}: a list with the command and its arguments is required")
            return None
        if not isinstance(v, list) or not all(isinstance(x, (str, int, float)) for x in v) or not str(v[0]).strip():
            raise HarnessError(f"{key}: expected a list of strings, the command first")
        return [str(x) for x in v]

    if kind == "acp":
        out["command"] = argv("command", True)
        out["binary"] = str(raw.get("binary") or out["command"][0])
    else:
        head, inter = argv("headless", False), argv("interactive", False)
        if not head and not inter:
            raise HarnessError("a cli harness needs `headless`, `interactive` or both")
        if head:
            out["headless"] = head
        if inter:
            out["interactive"] = inter
        out["binary"] = str(raw.get("binary") or (head or inter or [""])[0])
        if str(raw.get("prompt") or "arg") not in ("arg", "stdin"):
            raise HarnessError("prompt is `arg` or `stdin`")
        if raw.get("prompt") == "stdin":
            out["prompt"] = "stdin"
    for key in ("models", "efforts", "capabilities"):
        v = raw.get(key)
        if v:
            if not isinstance(v, list):
                raise HarnessError(f"{key}: expected a list")
            out[key] = [str(x) for x in v]
    env = raw.get("env")
    if env:
        if not isinstance(env, dict):
            raise HarnessError("env: expected a table")
        out["env"] = {str(k): str(v) for k, v in env.items()}
    note = str(raw.get("note") or "").strip()[:200]
    if note:
        out["note"] = note
    return out


def listing(raw: Any) -> dict[str, dict[str, Any]]:
    """Every declared harness in canonical form; one that does not validate is kept with an `error`."""
    out: dict[str, dict[str, Any]] = {}
    for name, spec in (raw or {}).items():
        try:
            out[name] = normalize(name, spec)
        except HarnessError as e:
            out[name] = {"kind": str((spec or {}).get("kind") or "cli") if isinstance(spec, dict) else "cli", "error": str(e)}
    return out


def make_cli(name: str, spec: dict[str, Any]) -> Any:
    """An adapter function for a command-line harness."""
    def run(task: dict[str, Any], wt: str, handoff: str, cfg: dict[str, Any], emit: Any = None) -> dict[str, Any]:
        if not spec.get("headless"):
            return {"ok": False, "outcome": "error", "log": f"the {name} harness has no `headless` command; it only runs in a terminal"}
        prompt = adapters.task_prompt(task, handoff, wt)
        stdin = prompt if spec.get("prompt") == "stdin" else None
        vals = values(cfg, "" if stdin is not None else prompt, cwd=wt)
        cmd = expand(spec["headless"], vals) + adapters.extra_flags(cfg)
        env = {k: PLACEHOLDER.sub(lambda m: vals.get(m.group(1), ""), v) for k, v in (spec.get("env") or {}).items()}
        return adapters.run_cli(cmd, wt, env or None, int(cfg.get("timeout", 1800)), stdin=stdin, emit=emit)

    run.capabilities = list(spec.get("capabilities") or [adapters.TOOLS, adapters.LOOP])  # type: ignore[attr-defined]
    run.binary = spec.get("binary") or name  # type: ignore[attr-defined]
    run.harness = spec  # type: ignore[attr-defined]
    if spec.get("interactive"):
        def session_argv(cfg: dict[str, Any], prompt: str, mode: str) -> list[str]:
            vals = values(cfg, prompt, mode)
            argv = expand(spec["interactive"], vals) + adapters.extra_flags(cfg)
            if prompt and not any("{prompt}" in str(x) for x in spec["interactive"]):
                argv.append(prompt)
            return argv
        run.session_argv = session_argv  # type: ignore[attr-defined]
        run.session_env = lambda cfg: {k: PLACEHOLDER.sub(lambda m: values(cfg).get(m.group(1), ""), v)  # type: ignore[attr-defined]
                                       for k, v in (spec.get("env") or {}).items()}
    return run


def register(raw: Any) -> tuple[list[str], dict[str, str]]:
    """Register the harnesses of a worker's `[harnesses.*]` tables as adapters. Returns the names registered and
    the errors of the ones that were not. Safe to call again when the file changes: a harness that is no longer
    declared stops being offered."""
    from . import acp
    specs = listing(raw)
    added: list[str] = []
    errors: dict[str, str] = {}
    for gone in [n for n, fn in list(adapters.ADAPTERS.items()) if getattr(fn, "harness", None) is not None and n not in specs]:
        adapters.ADAPTERS.pop(gone, None)
        adapters.CAPABILITIES.pop(gone, None)
        adapters.BINARIES.pop(gone, None)
        adapters.EFFORTS.pop(gone, None)
        adapters.MODELS.pop(gone, None)
    for name, spec in specs.items():
        if spec.get("error"):
            errors[name] = spec["error"]
            continue
        fn = acp.make(name, spec) if spec["kind"] == "acp" else make_cli(name, spec)
        adapters.ADAPTERS[name] = fn
        adapters.CAPABILITIES[name] = list(fn.capabilities)
        adapters.BINARIES[name] = str(fn.binary)
        if spec.get("efforts"):
            adapters.EFFORTS[name] = list(spec["efforts"])
            adapters.EFFORT_FLAGS.setdefault(name, "{effort}")
        if spec.get("models"):
            adapters.MODELS[name] = list(spec["models"])
        added.append(name)
    return added, errors
