"""Connections: the API endpoints and the harnesses declared in the hub's config, as routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import endpoints, profiles, tomledit
from ..config import config_path, load, load_current
from ..workers import harness

router = APIRouter()


class EndpointIn(BaseModel):
    name: str
    format: str = "openai"
    base_url: str
    key_env: str | None = None
    models: dict[str, int] | None = None
    note: str | None = None


def _endpoint_view(cfg: Any, name: str, e: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, **e, "models": e.get("models") or {}, "used_by": endpoints.users(cfg, name)}


@router.get("/endpoints")
def endpoints_list() -> dict[str, Any]:
    cfg = load_current()
    return {"endpoints": [_endpoint_view(cfg, n, e) for n, e in endpoints.listing(cfg).items()], "formats": list(endpoints.FORMATS)}


@router.post("/endpoints")
def endpoint_set(b: EndpointIn) -> dict[str, Any]:
    """Create or replace an endpoint. The key is not part of it: `key_env` names the variable that holds it on the
    machine that runs the harness."""
    try:
        new = endpoints.normalize(b.name, b.model_dump(exclude={"name"}, exclude_none=True))
    except endpoints.EndpointError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    tomledit.write_section(config_path(), f"endpoints.{b.name}", new)
    load.cache_clear()
    return _endpoint_view(load_current(), b.name, new)


@router.delete("/endpoints/{name}")
def endpoint_delete(name: str) -> dict[str, Any]:
    cfg = load_current()
    if name not in (cfg.raw.get("endpoints") or {}):
        raise HTTPException(status_code=404, detail="no such endpoint")
    used = endpoints.users(cfg, name)
    if used:
        raise HTTPException(status_code=409, detail=f"{name} is used by {', '.join(used)}")
    tomledit.write_section(config_path(), f"endpoints.{name}", None)
    load.cache_clear()
    return {"ok": True, "name": name}


class HarnessIn(BaseModel):
    name: str
    kind: str = "cli"
    command: list[str] | None = None
    headless: list[str] | None = None
    interactive: list[str] | None = None
    binary: str | None = None
    prompt: str | None = None
    models: list[str] | None = None
    efforts: list[str] | None = None
    env: dict[str, str] | None = None
    note: str | None = None


def _harness_users(cfg: Any, name: str) -> list[str]:
    out: list[str] = []
    for pname, p in (cfg.raw.get("profiles") or {}).items():
        if not isinstance(p, dict):
            continue
        if (p.get("lead") or {}).get("adapter") == name:
            out.append(f"{pname}.lead")
        out += [f"{pname}.{k}" for k, c in (p.get("coders") or {}).items() if isinstance(c, dict) and c.get("adapter") == name]
    if (cfg.raw.get("chat") or {}).get("adapter") == name:
        out.append("chat")
    return out


@router.get("/harnesses")
def harnesses_list() -> dict[str, Any]:
    """Every harness a role can name: built in, added by a plugin, or declared under `[harnesses.*]`."""
    cfg = load_current()
    out = []
    for name, info in profiles.known_harnesses(cfg).items():
        row = {"name": name, **{k: v for k, v in info.items() if k != "spec"}}
        if info.get("declared"):
            row["spec"] = info.get("spec") or (cfg.raw.get("harnesses") or {}).get(name)
            row["used_by"] = _harness_users(cfg, name)
        out.append(row)
    return {"harnesses": out, "kinds": list(harness.KINDS)}


@router.post("/harnesses")
def harness_set(b: HarnessIn) -> dict[str, Any]:
    try:
        new = harness.normalize(b.name, b.model_dump(exclude={"name"}, exclude_none=True))
    except harness.HarnessError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    tomledit.write_section(config_path(), f"harnesses.{b.name}", new)
    load.cache_clear()
    return {"ok": True, "name": b.name, "spec": new}


@router.delete("/harnesses/{name}")
def harness_delete(name: str) -> dict[str, Any]:
    cfg = load_current()
    if name not in (cfg.raw.get("harnesses") or {}):
        raise HTTPException(status_code=404, detail="no such declared harness")
    used = _harness_users(cfg, name)
    if used:
        raise HTTPException(status_code=409, detail=f"{name} is used by {', '.join(used)}")
    tomledit.write_section(config_path(), f"harnesses.{name}", None)
    load.cache_clear()
    return {"ok": True, "name": name}
