"""The catalog's routes: packs and their specialists, importing a pack, staffing questions, and the targets a
project's security testing is allowed to touch."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import advisor, catalog
from ..config import load_current

router = APIRouter()


def _guard(fn: Any, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except catalog.CatalogError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def _pack_view(p: dict[str, Any]) -> dict[str, Any]:
    return {**{k: v for k, v in p.items() if k != "path"},
            "specialists": [{k: v for k, v in s.items() if k != "path"} for s in p["specialists"]]}


@router.get("/catalog")
def catalog_get() -> dict[str, Any]:
    cfg = load_current()
    return {"packs": [_pack_view(p) for p in catalog.packs(cfg)], "enabled": catalog.enabled(cfg), "roles": list(catalog.ROLES)}


@router.get("/catalog/specialists")
def catalog_specialists(role: str | None = None, q: str | None = None, project: str | None = None, enabled: bool = False) -> dict[str, Any]:
    cfg = load_current()
    rows = catalog.specialists(cfg, role, q, only_enabled=enabled)
    out = [{"id": s["id"], "title": s["title"], "summary": s["summary"], "description": s["description"][:300], "roles": s["roles"], "skills": s["skills"],
            "pack": s["pack"], "enabled": s["enabled"], "scoped": s["scoped"], "suggested": s.get("suggested") or {}} for s in rows]
    res: dict[str, Any] = {"specialists": out}
    if project:
        res["staffing"] = catalog.staffing_memory(cfg, project)
    return res


@router.get("/catalog/specialists/{pack}/{name}")
def catalog_specialist(pack: str, name: str, project: str | None = None) -> dict[str, Any]:
    spec = catalog.find(f"{pack}/{name}")
    if spec is None:
        raise HTTPException(status_code=404, detail="no such specialist")
    scope = catalog.scope(None, project) if spec["scoped"] and project else None
    skills = catalog.skills_of(spec)
    return {**{k: v for k, v in spec.items() if k not in ("path", "pack_path")}, "card": catalog.card(spec, scope),
            "skill_files": {k: sorted(v) for k, v in skills.items()}}


class PackToggle(BaseModel):
    enabled: bool = True
    specialists: list[str] | None = None   # which of the pack's specialists are on; left out keeps the choice on file


@router.post("/catalog/packs/{name}")
def catalog_toggle(name: str, b: PackToggle) -> dict[str, Any]:
    on = _guard(catalog.set_enabled, name, b.enabled, b.specialists)
    pack = next(p for p in catalog.packs(load_current()) if p["name"] == name)
    return {"enabled": on, "pack": _pack_view(pack)}


class ImportIn(BaseModel):
    source: str
    name: str | None = None


@router.post("/catalog/import")
def catalog_import(b: ImportIn) -> dict[str, Any]:
    return _pack_view(_guard(catalog.import_pack, b.source, b.name))


@router.delete("/catalog/packs/{name}")
def catalog_remove(name: str) -> dict[str, Any]:
    _guard(catalog.remove_pack, name)
    return {"ok": True}


# ── staffing ─────────────────────────────────────────────────────────────

class StaffAsk(BaseModel):
    project: str
    role: str
    need: str = ""
    asked_by: str | None = None


class StaffAnswer(BaseModel):
    kind: str                      # specialist | agent | none
    specialist: str | None = None
    agent: str | None = None
    remember: bool = False


@router.get("/staffing")
def staffing_list(project: str | None = None, all: bool = False) -> dict[str, Any]:
    return {"requests": catalog.staffing_list(project, open_only=not all)}


@router.post("/staffing")
def staffing_ask(b: StaffAsk) -> dict[str, Any]:
    return _guard(catalog.staffing_ask, b.project, b.role, b.need, b.asked_by)


@router.get("/staffing/{rid}")
def staffing_get(rid: str) -> dict[str, Any]:
    return _guard(catalog.staffing_get, rid)


@router.post("/staffing/{rid}/answer")
def staffing_answer(rid: str, b: StaffAnswer) -> dict[str, Any]:
    """Your answer. It goes to the project's lead as a brief, so a lead that is waiting hears it at once."""
    out = _guard(catalog.staffing_answer, rid, b.kind, b.specialist, b.agent, b.remember)
    try:
        from . import app as app_mod
        app_mod.brief_create(out["project"], app_mod.BriefIn(text=out["brief"], by="you"))
    except Exception:
        advisor.brief_add(out["project"], out["brief"], "you")
    return out


class StaffMemory(BaseModel):
    role: str
    choice: str | None = None      # `specialist:<id>[@agent]`, `agent:<id>`, `none`; null forgets


@router.get("/projects/{name}/staffing")
def staffing_memory(name: str) -> dict[str, Any]:
    return {"project": name, "staffing": catalog.staffing_memory(load_current(), name)}


@router.post("/projects/{name}/staffing")
def staffing_remember(name: str, b: StaffMemory) -> dict[str, Any]:
    if name not in (load_current().raw.get("projects") or {}):
        raise HTTPException(status_code=404, detail="no such project")
    return {"project": name, "staffing": _guard(catalog.staffing_remember, name, b.role, b.choice)}


# ── what security testing may touch ──────────────────────────────────────

class ScopeIn(BaseModel):
    targets: list[str] = []


@router.get("/projects/{name}/security")
def security_get(name: str) -> dict[str, Any]:
    cfg = load_current()
    if name not in (cfg.raw.get("projects") or {}):
        raise HTTPException(status_code=404, detail="no such project")
    return {"project": name, "targets": catalog.scope(cfg, name)}


@router.post("/projects/{name}/security")
def security_set(name: str, b: ScopeIn) -> dict[str, Any]:
    return {"project": name, "targets": _guard(catalog.scope_set, name, b.targets)}
