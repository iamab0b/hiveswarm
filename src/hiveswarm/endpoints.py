"""API endpoints: named places a harness can send its model calls instead of its vendor's default.

    [endpoints.openrouter]
    format = "openai"                      # or "anthropic": the wire format the endpoint speaks
    base_url = "https://openrouter.ai/api/v1"
    key_env = "OPENROUTER_API_KEY"         # the NAME of the variable that holds the key, on the machine that runs the harness

    [endpoints.openrouter.models]          # optional: model id = context length in tokens (0 when unknown)
    "qwen/qwen3-coder" = 262144

An agent definition names one with `endpoint = "openrouter"`. The key itself is never stored in a config file: it
lives in the environment (`~/.hiveswarm/env`) of the worker machine. A local server (llama.cpp, vLLM, Ollama, LM
Studio) is an endpoint with no key.
"""
from __future__ import annotations

import re
from typing import Any

from .config import Config

FORMATS = ("openai", "anthropic")
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
ENV_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


class EndpointError(ValueError):
    pass


def normalize(name: str, raw: Any) -> dict[str, Any]:
    if not NAME_RE.fullmatch(name or ""):
        raise EndpointError("name: letters, digits, - and _ only, up to 32 characters")
    if not isinstance(raw, dict):
        raise EndpointError("expected a table")
    fmt = str(raw.get("format") or "openai")
    if fmt not in FORMATS:
        raise EndpointError(f"format is one of {', '.join(FORMATS)}")
    base = str(raw.get("base_url") or "").strip().rstrip("/")
    if not re.match(r"https?://[^\s/]+", base):
        raise EndpointError("base_url: an http(s) address is required, for example http://127.0.0.1:8080/v1")
    out: dict[str, Any] = {"format": fmt, "base_url": base}
    key_env = str(raw.get("key_env") or "").strip()
    if key_env:
        if not ENV_RE.fullmatch(key_env):
            raise EndpointError("key_env is the NAME of an environment variable (letters, digits and _), not the key itself")
        out["key_env"] = key_env
    models = raw.get("models") or {}
    if isinstance(models, list):
        models = {str(m.get("id") if isinstance(m, dict) else m): (m.get("context") if isinstance(m, dict) else 0) for m in models}
    if not isinstance(models, dict):
        raise EndpointError("models: expected a table of model id = context length")
    clean: dict[str, int] = {}
    for mid, ctx in models.items():
        mid = str(mid).strip()
        if not mid:
            continue
        try:
            n = int(ctx or 0)
        except (TypeError, ValueError) as e:
            raise EndpointError(f"models.{mid}: the context length is a number of tokens") from e
        if n < 0:
            raise EndpointError(f"models.{mid}: the context length cannot be negative")
        clean[mid] = n
    if clean:
        out["models"] = clean
    note = str(raw.get("note") or "").strip()[:200]
    if note:
        out["note"] = note
    return out


def listing(cfg: Config) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, raw in (cfg.raw.get("endpoints") or {}).items():
        try:
            out[name] = normalize(name, raw)
        except EndpointError as e:
            out[name] = {"format": "openai", "base_url": "", "error": str(e)}
    return out


def resolve(cfg: Config, role: dict[str, Any]) -> dict[str, Any]:
    """What a role's endpoint adds to its agent table: where to send calls, in which format, which variable holds
    the key, and the model's context length when the endpoint knows it and the role does not say."""
    name = role.get("endpoint")
    if not name:
        return {}
    ep = listing(cfg).get(str(name))
    if not ep or ep.get("error"):
        return {}
    out: dict[str, Any] = {"base_url": ep["base_url"], "api_format": ep["format"]}
    if ep.get("key_env"):
        out["key_env"] = ep["key_env"]
    ctx = (ep.get("models") or {}).get(str(role.get("model") or ""))
    if ctx and not role.get("context"):
        out["context"] = int(ctx)
    return out


def users(cfg: Config, name: str) -> list[str]:
    """Where an endpoint is referenced: `profile.role` strings and `chat`."""
    out: list[str] = []
    for pname, p in (cfg.raw.get("profiles") or {}).items():
        if not isinstance(p, dict):
            continue
        if (p.get("lead") or {}).get("endpoint") == name:
            out.append(f"{pname}.lead")
        for key, c in (p.get("coders") or {}).items():
            if isinstance(c, dict) and c.get("endpoint") == name:
                out.append(f"{pname}.{key}")
    if (cfg.raw.get("chat") or {}).get("endpoint") == name:
        out.append("chat")
    return out
