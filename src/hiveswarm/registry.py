"""Agents from the Agent Client Protocol registry: find one, install it on this machine, declare it as a harness.

The registry (https://agentclientprotocol.com) is a public list of agents that speak ACP. Each entry says how the
agent is distributed:

- `binary`: an archive per platform with the command inside it and, usually, a sha256;
- `npx`:    an npm package that `npx` fetches and runs;
- `uvx`:    a Python package that `uvx` fetches and runs.

`install()` puts an agent where this machine's worker can start it and returns the `[harnesses.<name>]` table to
declare on the hub. A binary is downloaded over https, checked against the registry's sha256 when it gives one,
and unpacked under `<home>/acp/<id>/<version>/` with `<home>/acp/<id>/current` pointing at it; nothing in it is run
at install time. An npx or uvx agent needs no download here: its command is `npx -y <package>` or `uvx <package>`,
and that tool fetches the package the first time the agent starts.

What Hiveswarm does not do: it does not vouch for what the registry lists, it does not sign an agent in (each one has
its own way, usually running it once in a shell), and it installs only on the machine where you ask.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import sys
import tarfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from .config import home

URL = "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json"
CACHE_SECONDS = 3600
MAX_ARCHIVE = 2 * 1024 ** 3      # an agent's archive is tens of megabytes; this only stops a runaway download
MAX_UNPACKED = 6 * 1024 ** 3
KINDS = ("binary", "npx", "uvx")
NOT_OPEN = ("proprietary", "commercial", "unlicensed", "all rights reserved", "custom", "eula", "closed")  # words in a license that is not an open one
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
RUNNERS = {"npx": "npx", "uvx": "uvx"}


class RegistryError(Exception):
    pass


def url() -> str:
    """Where the registry is read from: `$HIVESWARM_ACP_REGISTRY`, else `acp_registry` in worker.toml, else the
    public one."""
    env = os.environ.get("HIVESWARM_ACP_REGISTRY", "").strip()
    if env:
        return env
    try:
        from .workers.remote import _load_cfg
        got = str(_load_cfg(None).get("acp_registry") or "").strip()
        if got:
            return got
    except Exception:
        pass
    return URL


def _local(host: str | None) -> bool:
    return (host or "") in ("127.0.0.1", "localhost", "::1")


def _check_url(u: str, what: str) -> str:
    p = urllib.parse.urlparse(u)
    if p.scheme == "https" or (p.scheme == "http" and _local(p.hostname)):
        return u
    raise RegistryError(f"{what} is not an https address: {u[:120]}")


def acp_dir() -> Path:
    return home() / "acp"


def platform_keys() -> list[str]:
    """The registry's names for this machine, best first: `linux-x86_64`, `darwin-aarch64`, `linux-aarch64-musl`…"""
    system = {"linux": "linux", "darwin": "darwin", "win32": "windows", "cygwin": "windows"}.get(sys.platform)
    machine = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}.get(platform.machine().lower())
    if not system or not machine:
        return []
    base = f"{system}-{machine}"
    if system != "linux":
        return [base]
    musl = platform.libc_ver()[0] != "glibc"
    # a static musl build runs on a glibc system too; a glibc build does not run on a musl one
    return [base + "-musl"] if musl else [base, base + "-musl"]


def harness_name(agent_id: str) -> str:
    """The harness an agent is declared as: its id in the harness alphabet. An id that is also a built-in harness
    (`gemini`, `opencode`) gets `_acp`, since the built-in one drives that CLI another way."""
    from .workers import adapters
    name = re.sub(r"[^a-z0-9_]+", "_", agent_id.lower()).strip("_")
    if not name or not name[0].isalpha():
        name = "a_" + name
    if name in adapters.BUILTIN:
        name += "_acp"
    return name[:32]


# ── reading the registry ─────────────────────────────────────────────────

def _cache_path() -> Path:
    return home() / "cache" / "acp-registry.json"


def fetch(force: bool = False) -> dict[str, Any]:
    """The registry document, read at most once an hour. When it cannot be reached, the last copy is used and the
    result says so (`stale`)."""
    src = url()
    cache = _cache_path()
    cached: dict[str, Any] | None = None
    with contextlib.suppress(Exception):
        cached = json.loads(cache.read_text())
    if cached and cached.get("source") == src and not force and time.time() - float(cached.get("fetched_at") or 0) < CACHE_SECONDS:
        return cached
    try:
        req = urllib.request.Request(_check_url(src, "the registry address"), headers={"User-Agent": "hiveswarm", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            doc = json.loads(r.read(32 * 1024 * 1024).decode("utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("agents"), list):
            raise RegistryError("the registry did not answer with a list of agents")
    except RegistryError:
        raise
    except Exception as e:
        if cached and cached.get("source") == src:
            return {**cached, "stale": True, "error": str(e)[:200]}
        raise RegistryError(f"the registry could not be read from {src}: {e}") from e
    out = {"source": src, "fetched_at": time.time(), "version": doc.get("version"), "agents": doc["agents"]}
    with contextlib.suppress(Exception):
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out))
    return out


def choose(entry: dict[str, Any], how: str | None = None) -> dict[str, Any] | None:
    """How this machine would install an entry: its binary for this platform, else npx, else uvx (or the one asked
    for). None when the registry offers nothing this machine can use."""
    dist = entry.get("distribution") or {}
    order = [how] if how else list(KINDS)
    for kind in order:
        d = dist.get(kind)
        if not isinstance(d, dict):
            continue
        if kind == "binary":
            for key in platform_keys():
                b = d.get(key)
                if isinstance(b, dict) and b.get("archive") and b.get("cmd"):
                    return {"kind": "binary", "platform": key, "archive": str(b["archive"]), "cmd": str(b["cmd"]),
                            "args": [str(a) for a in b.get("args") or []], "env": {str(k): str(v) for k, v in (b.get("env") or {}).items()},
                            "sha256": str(b.get("sha256") or "").lower() or None}
        elif d.get("package"):
            return {"kind": kind, "package": str(d["package"]), "args": [str(a) for a in d.get("args") or []],
                    "env": {str(k): str(v) for k, v in (d.get("env") or {}).items()}, "runner": RUNNERS[kind]}
    return None


def receipt(agent_id: str) -> dict[str, Any] | None:
    """What was installed here for an agent, or None."""
    if not ID_RE.fullmatch(agent_id or ""):
        return None
    with contextlib.suppress(Exception):
        r = json.loads((acp_dir() / agent_id / "installed.json").read_text())
        if isinstance(r, dict):
            return r
    return None


def _view(entry: dict[str, Any]) -> dict[str, Any]:
    aid = str(entry.get("id") or "")
    dist = entry.get("distribution") or {}
    pick = choose(entry)
    why = None
    if pick is None:
        binary = dist.get("binary") if isinstance(dist.get("binary"), dict) else {}
        why = (f"no build for this machine ({', '.join(platform_keys()) or sys.platform}); it has {', '.join(sorted(binary))}"
               if binary else "the registry lists no way to install it")
    elif pick["kind"] != "binary" and not shutil.which(pick["runner"]):
        why = f"needs {pick['runner']} on this machine ({'Node.js' if pick['kind'] == 'npx' else 'uv'})"
    got = receipt(aid)
    lic = str(entry.get("license") or "").strip()
    return {"id": aid, "name": str(entry.get("name") or aid), "version": str(entry.get("version") or ""),
            "description": " ".join(str(entry.get("description") or "").split())[:300],
            "license": lic or None, "license_url": entry.get("license_url"), "open": bool(lic) and not any(w in lic.lower() for w in NOT_OPEN),
            "repository": entry.get("repository"), "website": entry.get("website"), "authors": [str(a) for a in entry.get("authors") or []][:4],
            "ways": [k for k in KINDS if isinstance(dist.get(k), dict)],
            "how": pick["kind"] if pick else None, "platform": (pick or {}).get("platform"),
            "checksum": bool(pick and pick.get("sha256")) if pick and pick["kind"] == "binary" else None,
            "available": pick is not None and why is None, "why_not": why,
            "harness": harness_name(aid) if ID_RE.fullmatch(aid) else None,
            "installed": {k: got.get(k) for k in ("version", "how", "command", "verified", "at")} if got else None,
            "update": bool(got and entry.get("version") and got.get("version") != entry.get("version"))}


def listing(q: str | None = None, force: bool = False) -> dict[str, Any]:
    doc = fetch(force)
    words = [w for w in (q or "").lower().split() if w]
    rows = []
    for e in doc["agents"]:
        if not isinstance(e, dict) or not ID_RE.fullmatch(str(e.get("id") or "")):
            continue
        v = _view(e)
        hay = f"{v['id']} {v['name']} {v['description']} {' '.join(v['authors'])}".lower()
        if all(w in hay for w in words):
            rows.append(v)
    rows.sort(key=lambda v: (not v["installed"], not v["available"], v["name"].lower()))
    return {"agents": rows, "source": doc["source"], "fetched_at": doc["fetched_at"], "stale": bool(doc.get("stale")),
            "platform": (platform_keys() or [sys.platform])[0], "count": len(doc["agents"])}


def find(agent_id: str, force: bool = False) -> dict[str, Any]:
    for e in fetch(force)["agents"]:
        if isinstance(e, dict) and e.get("id") == agent_id:
            return e
    raise RegistryError(f"the registry has no agent with the id {agent_id}")


# ── installing ───────────────────────────────────────────────────────────

def portable(path: Path) -> str:
    """A path as it goes into the harness's command: `~/…` when it is under the home directory, so the declaration
    on the hub fits every machine that installed the agent the same way."""
    with contextlib.suppress(ValueError):
        return "~/" + path.relative_to(Path.home()).as_posix()
    return str(path)


def _download(src: str, dest: Path, progress: Any = None) -> str:
    """Fetch an archive to `dest`; returns its sha256."""
    req = urllib.request.Request(_check_url(src, "the download address"), headers={"User-Agent": "hiveswarm"})
    h = hashlib.sha256()
    done = 0
    with urllib.request.urlopen(req, timeout=60) as r:
        final = r.geturl()
        if final != src:
            _check_url(final, "the address the download was redirected to")
        total = int(r.headers.get("Content-Length") or 0)
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_ARCHIVE:
                    raise RegistryError("the download is larger than 2 GB; stopped")
                h.update(chunk)
                f.write(chunk)
                if progress:
                    progress(done, total)
    return h.hexdigest()


def _inside(root: Path, name: str) -> Path:
    """Where an archive member lands, refused when that is outside `root`."""
    clean = name.replace("\\", "/")
    target = (root / clean).resolve()
    if os.path.isabs(clean) or clean.startswith("/") or not target.is_relative_to(root.resolve()):
        raise RegistryError(f"the archive has an entry that would be written outside its folder: {name[:120]}")
    return target


_TAR = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tbz", ".tar.xz", ".txz")


def _unpack(archive: Path, dest: Path, name: str, cmd: str = "") -> None:
    """Unpack a tar (gz, bz2, xz), a zip or a bare executable into `dest`, going by the download's file name.
    Nothing may land outside `dest`: absolute names, `..`, and links that point out are refused, and devices are
    never created. A download that is the executable itself is stored under the name the registry's `cmd` gives
    it, whatever the file was called on the server."""
    dest.mkdir(parents=True, exist_ok=True)
    low = name.lower()
    if low.endswith(".zip"):
        if not zipfile.is_zipfile(archive):
            raise RegistryError("the download is named .zip and is not a zip archive")
        total = 0
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = _inside(dest, info.filename)
                mode = (info.external_attr >> 16) & 0o7777
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise RegistryError(f"the archive has a symbolic link ({info.filename[:80]}); not unpacked")
                total += info.file_size
                if total > MAX_UNPACKED:
                    raise RegistryError("the archive unpacks to more than 6 GB; stopped")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                if mode & 0o111:
                    target.chmod(0o755)
        return
    if low.endswith(_TAR):
        if not tarfile.is_tarfile(archive):
            raise RegistryError("the download is named as a tar archive and is not one")
        total = 0
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                _inside(dest, m.name)
                if m.isdev():
                    raise RegistryError(f"the archive has a device file ({m.name[:80]}); not unpacked")
                total += max(0, m.size)
                if total > MAX_UNPACKED:
                    raise RegistryError("the archive unpacks to more than 6 GB; stopped")
            try:
                t.extractall(dest, filter="data")   # refuses links and names that leave the folder, drops odd modes
            except tarfile.TarError as e:
                raise RegistryError(f"the archive was refused: {e}") from e
        return
    if low.endswith((".7z", ".rar", ".tar.zst", ".dmg", ".pkg", ".msi", ".deb", ".rpm")):
        raise RegistryError(f"Hiveswarm does not unpack {os.path.basename(name)}; install this agent the way its own page says")
    # not an archive: the download is the executable itself
    rel = cmd.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    target = _inside(dest, rel or os.path.basename(name.replace("\\", "/")) or "agent")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(archive, target)


def _command_path(root: Path, cmd: str) -> Path:
    rel = cmd.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    target = _inside(root, rel)
    if not target.is_file():
        # some archives wrap everything in one folder the registry's `cmd` does not name
        tops = [p for p in root.iterdir() if p.is_dir()]
        if len(tops) == 1 and (tops[0] / rel).is_file():
            target = tops[0] / rel
        else:
            raise RegistryError(f"the archive does not contain {cmd}")
    target.chmod(target.stat().st_mode | 0o755)
    return target


def install(agent_id: str, how: str | None = None, allow_unverified: bool = False, progress: Any = None) -> dict[str, Any]:
    """Install one agent on this machine. Returns `{name, spec, version, how, verified, path, note}`: `spec` is the
    `[harnesses.<name>]` table to declare on the hub."""
    if not ID_RE.fullmatch(agent_id or ""):
        raise RegistryError("an agent id is letters, digits, dots and dashes")
    if how and how not in KINDS:
        raise RegistryError(f"how is one of {', '.join(KINDS)}")
    entry = find(agent_id)
    pick = choose(entry, how)
    if pick is None:
        raise RegistryError(_view(entry)["why_not"] or f"{agent_id} cannot be installed on this machine")
    version = str(entry.get("version") or "0")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", version):
        raise RegistryError(f"the registry gives {agent_id} a version that is not a version: {version[:40]}")
    name = harness_name(agent_id)
    base = acp_dir() / agent_id
    verified: bool | None = None
    where: str | None = None
    if pick["kind"] == "binary":
        if not pick["sha256"] and not allow_unverified:
            raise RegistryError(f"the registry gives no checksum for {agent_id} on {pick['platform']}, so the download cannot be checked. "
                                "Install it anyway only if you trust where it comes from (allow_unverified).")
        base.mkdir(parents=True, exist_ok=True)
        tmp = base / f".download-{os.getpid()}"
        part = base / f".{version}.partial"
        try:
            digest = _download(pick["archive"], tmp, progress)
            if pick["sha256"]:
                if digest != pick["sha256"]:
                    raise RegistryError(f"the download does not match the registry's checksum (expected {pick['sha256'][:16]}…, got {digest[:16]}…); "
                                        "nothing was installed")
                verified = True
            else:
                verified = False
            shutil.rmtree(part, ignore_errors=True)
            _unpack(tmp, part, urllib.parse.urlparse(pick["archive"]).path, pick["cmd"])
            _command_path(part, pick["cmd"])
            final = base / version
            shutil.rmtree(final, ignore_errors=True)
            part.rename(final)
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()
            shutil.rmtree(part, ignore_errors=True)
        exe = _command_path(final, pick["cmd"])
        current = base / "current"
        with contextlib.suppress(OSError):
            if current.is_symlink() or current.exists():
                current.unlink()
        try:
            current.symlink_to(version, target_is_directory=True)
            stable = current / exe.resolve().relative_to(final.resolve())
        except OSError:
            stable = exe  # no symlinks here: the command names the version's folder
        command = [portable(stable), *pick["args"]]
        where = portable(stable)
        for old in base.iterdir():   # one version is kept
            if old.is_dir() and not old.is_symlink() and old.name not in (version,) and not old.name.startswith("."):
                shutil.rmtree(old, ignore_errors=True)
    else:
        if not shutil.which(pick["runner"]):
            raise RegistryError(f"{agent_id} is run with {pick['runner']}, which is not on this machine's PATH "
                                f"(install {'Node.js' if pick['kind'] == 'npx' else 'uv'} first)")
        base.mkdir(parents=True, exist_ok=True)
        command = [pick["runner"], *(["-y"] if pick["kind"] == "npx" else []), pick["package"], *pick["args"]]
    lic = str(entry.get("license") or "").strip()
    note = f"{entry.get('name') or agent_id} {version} from the ACP registry" + (f" ({lic})" if lic else "")
    spec: dict[str, Any] = {"kind": "acp", "command": command, "note": note[:200]}
    if pick["env"]:
        spec["env"] = pick["env"]
    got = {"id": agent_id, "name": str(entry.get("name") or agent_id), "version": version, "how": pick["kind"], "harness": name,
           "command": command, "env": pick["env"], "verified": verified, "sha256": pick.get("sha256"), "at": int(time.time()),
           "source": pick.get("archive") or pick.get("package")}
    (base / "installed.json").write_text(json.dumps(got, indent=1))
    return {"name": name, "spec": spec, "version": version, "how": pick["kind"], "verified": verified, "path": where,
            "license": lic or None, "note": note,
            "first_start": None if pick["kind"] == "binary" else f"{pick['runner']} downloads {pick['package']} the first time it starts"}


def remove(agent_id: str) -> dict[str, Any]:
    """Take an installed agent off this machine. Its harness on the hub is left alone: remove that under Connections."""
    if not ID_RE.fullmatch(agent_id or ""):
        raise RegistryError("an agent id is letters, digits, dots and dashes")
    base = acp_dir() / agent_id
    got = receipt(agent_id)
    if not base.exists():
        raise RegistryError(f"{agent_id} is not installed here")
    shutil.rmtree(base, ignore_errors=True)
    return {"ok": True, "id": agent_id, "harness": (got or {}).get("harness") or harness_name(agent_id)}
