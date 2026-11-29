"""The catalog: specialists a run can work as, in packs you turn on.

A specialist is a role card (a markdown file with a little front matter, the format Claude Code subagents and ECC
use), the skills it relies on (Agent Skills folders: a `SKILL.md` and whatever it refers to), a suggested agent
definition and, sometimes, an acceptance recipe. Nothing is installed anywhere: when a run is given a specialist, the
hub sends its card and skills with that one claim, the worker puts the card at the top of the prompt and the skills
in a folder of the run's worktree that git never adds, and the next run starts clean.

    packs/<pack>/pack.toml               what the pack is, where it came from, and what each specialist needs
    packs/<pack>/agents/<name>.md        role cards
    packs/<pack>/skills/<skill>/SKILL.md skills

Packs that ship with Hiveswarm live next to this file. Packs you import (any repository or folder laid out the same
way, with or without a `pack.toml`) are copied to `<home>/catalog/`. A pack does nothing until it is turned on
(`[catalog] packs = [...]` in the hub's config); no pack is on by default.

A pack marked `scoped` is security testing. Its specialists run only against targets the project declares, only in a
session where every action is approved by you, and the hub refuses any action that names a host outside that scope.
"""
from __future__ import annotations

import ipaddress
import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .. import db, tomledit
from ..config import Config, config_path, home, load, load_current

BUILTIN = Path(__file__).resolve().parent / "packs"
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MAX_SKILL_BYTES = 400_000   # per run: what one specialist's skills may weigh
ROLES = ("planning", "architecture", "review", "testing", "security", "refactor", "build", "docs", "performance", "data",
         "frontend", "backend", "devops", "product")
_ROLE_WORDS = {"planning": ("plan",), "architecture": ("architect", "design"), "review": ("review", "audit"),
               "testing": ("test", "tdd", "e2e", "qa"), "security": ("secur", "vulnerab", "pentest"), "refactor": ("refactor", "simplif", "clean"),
               "build": ("build", "compile"), "docs": ("doc",), "performance": ("perform", "optimi"), "data": ("database", "sql", "data"),
               "frontend": ("frontend", "react", "vue", "ui", "a11y"), "backend": ("backend", "api"), "devops": ("deploy", "docker", "kubernetes", "ci"),
               "product": ("product", "requirement", "prd")}


class CatalogError(ValueError):
    pass


def imported_dir() -> Path:
    return home() / "catalog"


def _front(text: str) -> tuple[dict[str, Any], str]:
    """Front matter of a role card or a skill: `key: value` lines between two `---` lines. Lists may be written
    `a, b` or `["a", "b"]`. Anything more elaborate is kept as text."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta: dict[str, Any] = {}
    key = None
    for line in text[3:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            key, val = m.group(1), m.group(2).strip()
            if val.startswith("[") and val.endswith("]"):
                try:
                    meta[key] = [str(x) for x in json.loads(val)]
                    continue
                except Exception:
                    val = val[1:-1]
                    meta[key] = [x.strip().strip("\"'") for x in val.split(",") if x.strip()]
                    continue
            meta[key] = val.strip("\"'")
        elif key and line.strip().startswith("- "):
            cur = meta.get(key)
            meta[key] = ([] if not isinstance(cur, list) else cur) + [line.strip()[2:].strip().strip("\"'")]
        elif key and isinstance(meta.get(key), str):
            meta[key] = (meta[key] + " " + line.strip()).strip()
    body = text[end + 4:].lstrip("\n")
    return meta, body


def _guess_roles(name: str, description: str) -> list[str]:
    text = f"{name} {description}".lower()
    return [r for r, words in _ROLE_WORDS.items() if any(w in text for w in words)][:3]


def summarise(description: str, limit: int = 110) -> str:
    """One line for a list: the first sentence of a description, cut at a word when it is still too long."""
    text = " ".join((description or "").split())
    first = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0] if text else ""
    if len(first) <= limit:
        return first
    cut = first[:limit].rsplit(" ", 1)[0].rstrip(",;:—-")
    return cut + "…"


def _read_pack(path: Path, builtin: bool) -> dict[str, Any] | None:
    if not path.is_dir() or not (path / "agents").is_dir():
        return None
    meta: dict[str, Any] = {}
    if (path / "pack.toml").is_file():
        try:
            meta = tomllib.loads((path / "pack.toml").read_text())
        except Exception as e:
            meta = {"error": f"pack.toml: {e}"}
    name = path.name
    declared = meta.get("specialists") or {}
    skills_dir = path / "skills"
    have_skills = sorted(p.name for p in skills_dir.iterdir() if (p / "SKILL.md").is_file()) if skills_dir.is_dir() else []
    specs = []
    for f in sorted((path / "agents").glob("*.md")):
        try:
            front, body = _front(f.read_text(errors="replace"))
        except OSError:
            continue
        sname = f.stem
        extra = declared.get(sname) or {}
        desc = str(extra.get("description") or front.get("description") or "").strip()
        skills = [s for s in (extra.get("skills") or front.get("skills") or []) if s in have_skills]
        tools = front.get("tools")
        if isinstance(tools, str):
            tools = [t.strip() for t in tools.split(",") if t.strip()]
        specs.append({"id": f"{name}/{sname}", "name": sname, "pack": name, "title": str(extra.get("title") or sname.replace("-", " ").capitalize()),
                      "description": desc[:600], "summary": " ".join(str(extra.get("summary") or "").split())[:160] or summarise(desc),
                      "roles": [str(r) for r in (extra.get("roles") or _guess_roles(sname, desc))],
                      "skills": skills, "tools": tools or [],
                      "suggested": {k: extra[k] for k in ("harness", "model", "effort") if extra.get(k)} or
                                   ({"model": front["model"]} if front.get("model") else {}),
                      "acceptance": str(extra.get("acceptance") or "").strip() or None,
                      "interactive": bool(extra.get("interactive") or meta.get("scoped")), "path": str(f), "chars": len(body)})
    return {"name": name, "title": str(meta.get("title") or name.replace("-", " ").capitalize()), "description": str(meta.get("description") or "").strip(),
            "source": meta.get("source"), "license": meta.get("license"), "revision": meta.get("revision"), "notice": meta.get("notice"),
            "builtin": builtin, "scoped": bool(meta.get("scoped")), "error": meta.get("error"), "path": str(path),
            "budget": _budget(meta.get("budget")), "specialists": specs, "skills": have_skills}


def _budget(v: Any) -> dict[str, int] | None:
    """A pack's `[budget]`: what each run of one of its specialists may use (budgets.py)."""
    from .. import budgets
    return budgets.quiet(v) or None


def enabled(cfg: Config | None = None) -> list[str]:
    cfg = cfg or load_current()
    return [str(p) for p in ((cfg.raw.get("catalog") or {}).get("packs") or [])]


def chosen(cfg: Config | None = None) -> dict[str, list[str]]:
    """Packs of which only some specialists are on: `[catalog.only] core = ["planner", "code-reviewer"]`. A pack that
    is not listed here has all of its specialists on when the pack is."""
    cfg = cfg or load_current()
    only = (cfg.raw.get("catalog") or {}).get("only") or {}
    return {str(k): [str(x) for x in v] for k, v in only.items() if isinstance(v, list)}


def packs(cfg: Config | None = None) -> list[dict[str, Any]]:
    """Every pack there is, shipped ones first, each saying whether it is on and which of its specialists are."""
    on = set(enabled(cfg))
    only = chosen(cfg)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base, builtin in ((BUILTIN, True), (imported_dir(), False)):
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if p.name in seen or p.name.startswith("."):
                continue
            pack = _read_pack(p, builtin)
            if pack:
                pack["enabled"] = pack["name"] in on
                names = {s["name"] for s in pack["specialists"]}
                pick = [n for n in only.get(pack["name"], []) if n in names] if pack["name"] in only else None
                pack["only"] = pick if pick and len(pick) < len(names) else None
                for s in pack["specialists"]:
                    s["enabled"] = pack["enabled"] and (pack["only"] is None or s["name"] in pack["only"])
                pack["on"] = sum(1 for s in pack["specialists"] if s["enabled"])
                out.append(pack)
                seen.add(p.name)
    return out


def specialists(cfg: Config | None = None, role: str | None = None, q: str | None = None, only_enabled: bool = False) -> list[dict[str, Any]]:
    out = []
    ql = (q or "").strip().lower()
    for pack in packs(cfg):
        if only_enabled and not pack["enabled"]:
            continue
        for s in pack["specialists"]:
            if only_enabled and not s["enabled"]:
                continue
            if role and role not in s["roles"]:
                continue
            if ql and ql not in f"{s['id']} {s['title']} {s['description']}".lower():
                continue
            out.append({**{k: v for k, v in s.items() if k != "path"}, "scoped": pack["scoped"], "pack_title": pack["title"], "pack_enabled": pack["enabled"],
                        "budget": pack.get("budget")})
    out.sort(key=lambda s: (not s["enabled"], s["pack"], s["name"]))
    return out


def find(name: str, cfg: Config | None = None) -> dict[str, Any] | None:
    """A specialist by `pack/name`, or by its bare name when only one pack has it (packs that are on win)."""
    name = (name or "").strip()
    if not name:
        return None
    hits = []
    for pack in packs(cfg):
        for s in pack["specialists"]:
            if s["id"] == name or s["name"] == name:
                hits.append({**s, "scoped": pack["scoped"], "pack_path": pack["path"], "pack_enabled": pack["enabled"]})
    pick = hits if "/" in name else ([h for h in hits if h["enabled"]] or hits)
    return pick[0] if pick else None


def card(spec: dict[str, Any], scope: list[str] | None = None) -> str:
    """The text a run starts with when it works as this specialist."""
    try:
        _, body = _front(Path(spec["path"]).read_text(errors="replace"))
    except OSError as e:
        raise CatalogError(f"cannot read the role card of {spec['id']}: {e}") from e
    parts = [f"You are working as a specialist for this run: {spec['title']} ({spec['id']}).",
             body.strip()]
    if spec.get("acceptance"):
        parts.append(f"Before you report that you are done, run this and make it pass: `{spec['acceptance']}`.")
    if spec.get("scoped"):
        targets = ", ".join(scope or []) or "(none declared: stop and say so)"
        parts.append("SCOPE. This is authorised testing of the project's own system, and only of these targets: " + targets + ". "
                     "Every command you run is shown to the human for approval first, and Hiveswarm refuses any that names another "
                     "host. Detect and document; do not exploit: no payloads meant to gain access, no reading or copying of data you "
                     "find exposed, no changing or deleting anything on the target, no denial of service, no persistence, nothing "
                     "aimed at people. If a finding can only be confirmed by going further than that, report it as unconfirmed.")
    parts.append("The task follows. Work as this specialist would, and stay inside the task.")
    return "\n\n".join(p for p in parts if p)


def skills_of(spec: dict[str, Any]) -> dict[str, dict[str, str]]:
    """The files of a specialist's skills: `{skill: {relative path: text}}`, text files only, within a size limit."""
    out: dict[str, dict[str, str]] = {}
    total = 0
    base = Path(spec["pack_path"]) / "skills"
    for skill in spec.get("skills") or []:
        root = base / skill
        files: dict[str, str] = {}
        for f in sorted(root.rglob("*")):
            if not f.is_file() or f.stat().st_size > 200_000:
                continue
            try:
                text = f.read_text()
            except (UnicodeDecodeError, OSError):
                continue
            total += len(text)
            if total > MAX_SKILL_BYTES:
                break
            files[f.relative_to(root).as_posix()] = text
        if files:
            out[skill] = files
    return out


def claim_payload(name: str | None, project: str | None = None) -> dict[str, Any] | None:
    """What goes to the worker with a claim when the run has a specialist."""
    spec = find(name or "")
    if spec is None:
        return None
    targets = scope(load_current(), project) if (spec.get("scoped") and project) else None
    return {"name": spec["id"], "card": card(spec, targets), "skills": skills_of(spec), "scoped": bool(spec.get("scoped")), "scope": targets or []}


def usable(name: str, project: str | None = None, cfg: Config | None = None) -> dict[str, Any]:
    """The specialist, or a CatalogError that says what is missing before it can be used."""
    cfg = cfg or load_current()
    spec = find(name, cfg)
    if spec is None:
        raise CatalogError(f"no specialist named {name}")
    if not spec["pack_enabled"]:
        raise CatalogError(f"{spec['id']} is in the {spec['pack']} pack, which is not turned on (Control → Catalog)")
    if not spec["enabled"]:
        raise CatalogError(f"{spec['id']} is switched off in the {spec['pack']} pack (Control → Catalog → choose which specialists are on)")
    if spec["scoped"] and project and not scope(cfg, project):
        raise CatalogError(f"{spec['id']} tests a running system and {project} declares no targets; "
                           "set them under the project's settings (security targets) first")
    return spec


# ── turning packs on, importing, removing ─────────────────────────────────

def set_enabled(name: str, on: bool, only: list[str] | None = None) -> list[str]:
    """Turn a pack on or off. `only` names the specialists that are on (all of them when it is left out or names
    every one). The choice is kept when the pack is turned off, so turning it on again brings it back."""
    pack = next((p for p in packs() if p["name"] == name), None)
    if pack is None:
        raise CatalogError(f"no pack named {name}")
    cfg = load_current()
    picks = chosen(cfg)
    if only is not None:
        names = [s["name"] for s in pack["specialists"]]
        want = [str(x).split("/")[-1].strip() for x in only if str(x).strip()]
        unknown = sorted(set(want) - set(names))
        if unknown:
            raise CatalogError(f"{name} has no specialist named {', '.join(unknown)}")
        if on and not want:
            raise CatalogError("choose at least one specialist, or turn the pack off")
        keep = [n for n in names if n in want]
        if keep and len(keep) < len(names):
            picks[name] = keep
        else:
            picks.pop(name, None)
    cur = [p for p in enabled(cfg) if p != name] + ([name] if on else [])
    table: dict[str, Any] = {k: v for k, v in (cfg.raw.get("catalog") or {}).items() if k not in ("packs", "only")}
    table["packs"] = cur
    if picks:
        table["only"] = picks
    tomledit.write_section(config_path(), "catalog", table)
    load.cache_clear()
    return cur


def import_pack(source: str, name: str | None = None) -> dict[str, Any]:
    """Copy a pack into the catalog from a folder on the hub or a git URL. The source needs an `agents/` folder of
    role cards; `skills/` and `pack.toml` are optional. Imported packs start turned off."""
    source = (source or "").strip()
    if not source:
        raise CatalogError("where from? give a folder on the hub or a git URL")
    dest_root = imported_dir()
    dest_root.mkdir(parents=True, exist_ok=True)
    tmp = dest_root / ".import"
    shutil.rmtree(tmp, ignore_errors=True)
    is_url = re.match(r"^(https?://|git@|ssh://)", source) is not None
    try:
        if is_url:
            r = subprocess.run(["git", "clone", "--depth", "1", "--quiet", source, str(tmp)], capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise CatalogError(f"git clone failed: {(r.stderr or r.stdout).strip()[:300]}")
            rev = subprocess.run(["git", "-C", str(tmp), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20).stdout.strip()
            src = tmp
        else:
            src = Path(source).expanduser()
            rev = ""
            if not src.is_dir():
                raise CatalogError(f"{source} is not a folder on the hub")
        if not (src / "agents").is_dir() or not any((src / "agents").glob("*.md")):
            raise CatalogError("that has no agents/ folder with role cards (*.md) in it")
        default = re.sub(r"\.git$", "", source.rstrip("/").split("/")[-1])
        pname = re.sub(r"[^a-z0-9_-]+", "-", (name or default).lower()).strip("-")[:40]
        if not NAME_RE.fullmatch(pname or ""):
            raise CatalogError("name: lower-case letters, digits, - and _")
        if (BUILTIN / pname).exists():
            raise CatalogError(f"{pname} is a pack that ships with Hiveswarm; import under another name")
        dest = dest_root / pname
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True)
        shutil.copytree(src / "agents", dest / "agents", ignore=shutil.ignore_patterns(".git"))
        if (src / "skills").is_dir():
            shutil.copytree(src / "skills", dest / "skills", ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
        meta: dict[str, Any] = {}
        if (src / "pack.toml").is_file():
            try:
                meta = tomllib.loads((src / "pack.toml").read_text())
            except Exception:
                meta = {}
        meta.pop("scoped", None)  # only the pack that ships with Hiveswarm is security testing
        meta.setdefault("title", pname.replace("-", " ").capitalize())
        meta["source"] = source
        if rev:
            meta["revision"] = rev
        for lic in ("LICENSE", "LICENSE.md", "LICENSE.txt", "NOTICE"):
            if (src / lic).is_file():
                shutil.copy2(src / lic, dest / lic)
        specs = meta.pop("specialists", None) or {}
        lines = [f"{tomledit.key(k)} = {tomledit.fmt(v)}" for k, v in meta.items() if not isinstance(v, dict)]
        text = "\n".join(lines) + "\n"
        for sname, s in specs.items():
            if isinstance(s, dict):
                text += "\n" + tomledit.render_section(f"specialists.{tomledit.key(sname)}", {k: v for k, v in s.items() if not isinstance(v, dict)})
        (dest / "pack.toml").write_text(text)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    pack = next((p for p in packs() if p["name"] == pname), None)
    if pack is None:
        raise CatalogError("the import produced no pack")
    return pack


def remove_pack(name: str) -> None:
    if (BUILTIN / name).exists():
        raise CatalogError(f"{name} ships with Hiveswarm; turn it off instead")
    dest = imported_dir() / name
    if not NAME_RE.fullmatch(name or "") or not dest.is_dir():
        raise CatalogError(f"no imported pack named {name}")
    if name in enabled() or name in chosen():
        set_enabled(name, False, [s["name"] for p in packs() if p["name"] == name for s in p["specialists"]])
    shutil.rmtree(dest, ignore_errors=True)


# ── the scope of security testing ─────────────────────────────────────────

_TLDS = set("com net org io dev app ai co uk de fr jp cn ru us ca au in br it es nl se no fi ch at be pl cz eu info biz xyz me tv cc gov edu "
            "mil int cloud tech site online store local lan internal test example invalid home corp kr tw hk sg nz ie pt gr tr il mx ar".split())


_OWN_NETS = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")]


def _private(ip: Any) -> bool:
    """Loopback or a private network of your own. Link-local (which is where cloud metadata services live), public,
    multicast and unspecified addresses are not."""
    return any(ip.version == n.version and ip in n for n in _OWN_NETS)


def valid_target(raw: str) -> str:
    """A target as it is stored: `localhost`, a loopback or private address, or a network inside those, with an
    optional port (`127.0.0.1:8000`, `10.0.0.0/24`, `http://localhost:3000`). Anything on the public internet, and
    any name that is not localhost, is refused: this is for testing your own system on your own network."""
    t = (raw or "").strip().lower()
    if not t:
        raise CatalogError("an empty target")
    host, port = t, ""
    if "://" in t:
        u = urlsplit(t)
        host, port = (u.hostname or ""), (str(u.port) if u.port else "")
    elif t.startswith("["):
        m = re.match(r"^\[([0-9a-f:]+)\](?::(\d+))?$", t)
        if not m:
            raise CatalogError(f"{raw}: not an address")
        host, port = m.group(1), m.group(2) or ""
    elif "/" not in t and t.count(":") == 1:
        host, port = t.split(":")
    if port and not (port.isdigit() and 0 < int(port) < 65536):
        raise CatalogError(f"{raw}: not a port")
    if host == "localhost" or host.endswith(".localhost"):
        return host + (f":{port}" if port else "")
    try:
        if "/" in host:
            net = ipaddress.ip_network(host, strict=False)
            if not (_private(net.network_address) and _private(net.broadcast_address)):
                raise CatalogError(f"{raw}: only loopback and private networks can be targets")
            if net.num_addresses > 65536:
                raise CatalogError(f"{raw}: at most a /16")
            return str(net)
        ip = ipaddress.ip_address(host)
    except CatalogError:
        raise
    except ValueError as e:
        raise CatalogError(f"{raw}: a target is localhost, a loopback or private IP address, or a network of those "
                           "(names and public addresses are not accepted)") from e
    if not _private(ip):
        raise CatalogError(f"{raw}: only loopback and private addresses can be targets")
    text = f"[{ip}]" if ip.version == 6 and port else str(ip)
    return text + (f":{port}" if port else "")


def scope(cfg: Config | None, project: str | None) -> list[str]:
    if not project:
        return []
    cfg = cfg or load_current()
    raw = ((cfg.project(project).get("security") or {}).get("targets") or [])
    out = []
    for t in raw:
        try:
            out.append(valid_target(str(t)))
        except CatalogError:
            continue
    return out


def scope_set(project: str, targets: list[str]) -> list[str]:
    cfg = load_current()
    if project not in (cfg.raw.get("projects") or {}):
        raise CatalogError(f"no project {project}")
    clean = []
    for t in targets or []:
        v = valid_target(t)
        if v not in clean:
            clean.append(v)
    if len(clean) > 32:
        raise CatalogError("at most 32 targets")
    tomledit.update_section(config_path(), f"projects.{project}.security", {"targets": clean})
    load.cache_clear()
    return clean


def hosts_in(text: str) -> set[str]:
    """Every host a command or a tool input names: addresses, the hosts of URLs, and bare names that look like
    domains (file names are not taken for hosts)."""
    text = text or ""
    found: set[str] = set()
    for m in re.finditer(r"\b[a-z][a-z0-9+.-]*://([^\s/'\"<>]+)", text, re.I):
        netloc = m.group(1).rsplit("@", 1)[-1]
        host = netloc[1:netloc.index("]")] if netloc.startswith("[") and "]" in netloc else netloc.split(":")[0]
        if host:
            found.add(host.lower())
    for m in re.finditer(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3})(/\d{1,2})?(?![\w.])", text):
        try:
            ipaddress.ip_address(m.group(1))
        except ValueError:
            continue
        found.add(m.group(1) + (m.group(2) or ""))
    for m in re.finditer(r"(?<![\w./\\-])((?:[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?\.)+[a-z]{2,24})(?![\w-])", text, re.I):
        name = m.group(1).lower()
        if name.rsplit(".", 1)[-1] in _TLDS:  # a bare name counts as a host only under a top-level domain people use
            found.add(name)
    if re.search(r"(?<![\w.-])localhost(?![\w-])", text, re.I):
        found.add("localhost")
    return found


def _in_scope(host: str, targets: list[str]) -> bool:
    for t in targets:
        base = t
        if "/" not in t:
            if t.startswith("["):
                base = t[1:t.index("]")]
            elif t.count(":") == 1:
                base = t.split(":")[0]
        if host == base or (base == "localhost" and host.endswith(".localhost")):
            return True
        try:
            h = ipaddress.ip_network(host, strict=False) if "/" in host else ipaddress.ip_address(host)
            net = ipaddress.ip_network(base, strict=False)
            if (h.subnet_of(net) if "/" in host else h in net):  # type: ignore[union-attr,arg-type]
                return True
        except (ValueError, TypeError):
            continue
    return False


def out_of_scope(text: str, targets: list[str]) -> list[str]:
    """The hosts named in `text` that are not among the declared targets."""
    return sorted(h for h in hosts_in(text) if not _in_scope(h, targets))


# ── staffing: who does a kind of work in a project ────────────────────────

def staffing_memory(cfg: Config | None, project: str) -> dict[str, str]:
    cfg = cfg or load_current()
    return {str(k): str(v) for k, v in (cfg.project(project).get("staffing") or {}).items()}


def staffing_remember(project: str, role: str, choice: str | None) -> dict[str, str]:
    """Remember (or, with None, forget) who does a kind of work in a project: `specialist:<id>[@<agent>]`,
    `agent:<id>` or `none`."""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", role or ""):
        raise CatalogError("role: one lower-case word (review, testing, security …)")
    tomledit.update_section(config_path(), f"projects.{project}.staffing", {role: choice})
    load.cache_clear()
    return staffing_memory(load_current(), project)


def _choice_view(choice: str) -> dict[str, Any]:
    if choice == "none":
        return {"kind": "none"}
    kind, _, rest = choice.partition(":")
    if kind == "specialist":
        sid, _, agent = rest.partition("@")
        return {"kind": "specialist", "specialist": sid, "agent": agent or None}
    return {"kind": "agent", "agent": rest}


def _agents_for(cfg: Config, project: str) -> list[dict[str, Any]]:
    from .. import profiles
    names = profiles.roster_for(cfg, project)
    out = []
    for a in db.agents_alive():
        if a["profile"] == "_chat":
            continue
        if names and a["agent_id"] not in names and (a["provider"] or "") not in names:
            continue
        out.append({"agent_id": a["agent_id"], "harness": a["provider"] or a["agent_id"], "model": a["model"], "effort": a["effort"]})
    return out


def staffing_view(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["candidates"] = json.loads(d.get("candidates") or "{}")
    d["answer"] = _choice_view(d["answer"]) if d.get("answer") else None
    d["status"] = "answered" if d.get("answered_at") else "asked"
    return d


def staffing_ask(project: str, role: str, need: str = "", asked_by: str | None = None) -> dict[str, Any]:
    """Who should do `role` work in `project`? Answers at once when you already decided for this project; otherwise
    files the question for the human and returns its id."""
    cfg = load_current()
    if project not in (cfg.raw.get("projects") or {}):
        raise CatalogError(f"no project {project}")
    role = re.sub(r"[^a-z0-9_-]+", "-", (role or "").strip().lower()).strip("-")[:32]
    if not role:
        raise CatalogError("which kind of work? (review, testing, security, planning, docs …)")
    known = staffing_memory(cfg, project).get(role)
    if known:
        return {"status": "decided", "remembered": True, "project": project, "role": role, **_choice_view(known),
                "how": _how(_choice_view(known))}
    open_ = db.one("SELECT * FROM staffing_requests WHERE project = ? AND role = ? AND answered_at IS NULL", project, role)
    if open_:
        return {"status": "asked", "request_id": open_["id"], "project": project, "role": role,
                "note": "already asked; the human has not answered yet. Carry on with other work."}
    cands = {"specialists": [{"id": s["id"], "title": s["title"], "summary": s["summary"], "description": s["description"][:240], "enabled": s["enabled"], "pack": s["pack"],
                              "scoped": s["scoped"], "suggested": s.get("suggested") or {}}
                             for s in specialists(cfg, role=role)][:12],
             "agents": _agents_for(cfg, project)}
    rid = db.new_id()
    db.run("INSERT INTO staffing_requests (id, project, role, need, candidates, asked_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
           rid, project, role, (need or "").strip()[:1000], json.dumps(cands), asked_by, db.now())
    from .. import tracker
    tracker.notify("staffing", f"Who should do {role} work in {project}?", (need or "").strip()[:400] or
                   f"{asked_by or 'The lead'} has no agent suited to this.", project=project, actor=asked_by or "lead", ref=f"staffing:{rid}")
    return {"status": "asked", "request_id": rid, "project": project, "role": role,
            "note": "the human was asked (it is in their inbox). Carry on with other work; the answer arrives as a brief, "
                    "or call hm_staffing again with this request_id."}


def _how(choice: dict[str, Any]) -> str:
    if choice["kind"] == "none":
        return "Nobody: do not staff this; do the work with the agents you have, or leave it."
    if choice["kind"] == "agent":
        return f"Use the agent {choice['agent']} (hm_delegate(key, agent=\"{choice['agent']}\") or the `agent` of a task)."
    on = f", agent=\"{choice['agent']}\"" if choice.get("agent") else ""
    return (f"Use the specialist {choice['specialist']}: hm_delegate(key, specialist=\"{choice['specialist']}\"{on}) "
            f"or pass \"specialist\": \"{choice['specialist']}\" with a task.")


def staffing_get(rid: str) -> dict[str, Any]:
    r = db.one("SELECT * FROM staffing_requests WHERE id = ?", rid)
    if r is None:
        raise CatalogError("no such staffing question")
    v = staffing_view(r)
    if v["answer"]:
        v["how"] = _how(v["answer"])
    return v


def staffing_list(project: str | None = None, open_only: bool = True) -> list[dict[str, Any]]:
    where, params = ["1=1"], []
    if project:
        where.append("project = ?")
        params.append(project)
    if open_only:
        where.append("answered_at IS NULL")
    return [staffing_view(r) for r in db.all_(f"SELECT * FROM staffing_requests WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT 100", *params)]


def staffing_answer(rid: str, kind: str, specialist: str | None = None, agent: str | None = None, remember: bool = False) -> dict[str, Any]:
    """Your answer to a staffing question: a `specialist` (optionally on a named agent), an `agent` of your own, or
    `none`. Choosing a specialist turns its pack on. `remember` keeps the answer for this project and role."""
    r = db.one("SELECT * FROM staffing_requests WHERE id = ?", rid)
    if r is None:
        raise CatalogError("no such staffing question")
    if kind == "specialist":
        spec = find(specialist or "")
        if spec is None:
            raise CatalogError(f"no specialist named {specialist}")
        if not spec["enabled"]:
            # choosing a specialist turns it on, and no more of its pack than that
            pack = next(p for p in packs() if p["name"] == spec["pack"])
            already = pack["only"] if pack["enabled"] else (chosen().get(pack["name"]) or [])
            set_enabled(pack["name"], True, sorted({*(already or []), spec["name"]}))
        choice = f"specialist:{spec['id']}" + (f"@{agent}" if agent else "")
    elif kind == "agent":
        if not agent:
            raise CatalogError("which agent?")
        choice = f"agent:{agent}"
    elif kind == "none":
        choice = "none"
    else:
        raise CatalogError("kind is specialist, agent or none")
    db.run("UPDATE staffing_requests SET answer = ?, remembered = ?, answered_at = ? WHERE id = ?", choice, 1 if remember else 0, db.now(), rid)
    if remember:
        staffing_remember(r["project"], r["role"], choice)
    from .. import tracker
    tracker.resolve_notifications(f"staffing:{rid}")
    out = staffing_get(rid)
    out["brief"] = f"Staffing for {r['role']} work in {r['project']}: {out['how']}" + (" (remembered for this project)" if remember else "")
    return out
