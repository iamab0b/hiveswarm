"""Agents from the Agent Client Protocol registry: listed, installed on this machine with their checksum checked,
declared as harnesses, and run. The registry here is a folder served on localhost; the agent in it is the suite's
fake ACP agent under another name."""
from __future__ import annotations

import functools
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import zipfile
from pathlib import Path

import httpx
import pytest

from conftest import FAKES, free_port, make_repo, needs_tmux
from hiveswarm import machine

AGENT = (FAKES / "acp-agent").read_bytes()


def _tar(members: dict[str, bytes], mode: str = "w:gz") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=mode) as t:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o100755 << 16
            z.writestr(info, data)
    return buf.getvalue()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass


class Shelf:
    """A folder served on localhost with a registry.json in it."""

    def __init__(self, root: Path, port: int):
        from hiveswarm import registry
        self.root, self.port = root, port
        self.base = f"http://127.0.0.1:{port}"
        self.here = registry.platform_keys()[0]
        self.other = "windows-x86_64" if not self.here.startswith("windows") else "linux-x86_64"
        handler = functools.partial(Quiet, directory=str(root))
        from hiveswarm.workers.session_host import LoopbackHTTPServer
        self.server = LoopbackHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.write(version="1.2.0")

    def put(self, name: str, data: bytes) -> tuple[str, str]:
        (self.root / name).write_bytes(data)
        return f"{self.base}/{name}", hashlib.sha256(data).hexdigest()

    def write(self, version: str) -> None:
        tgz, tgz_sum = self.put(f"quill-{version}.tar.gz", _tar({"quill/bin/quill": AGENT, "quill/README": b"quill " + version.encode()}))
        tbz, tbz_sum = self.put("ink.tar.bz2", _tar({"ink": AGENT}, "w:bz2"))
        zp, zp_sum = self.put("nib.zip", _zip({"nib-package/nib.exe": AGENT}))
        bare, bare_sum = self.put("blot-linux-x64", AGENT)
        evil, evil_sum = self.put("escape.tar.gz", _tar({"ok": b"x", "../../escaped-by-the-archive": b"no"}))

        def binary(archive: str, cmd: str, sha: str | None, args: list[str] | None = None, platform: str | None = None) -> dict:
            b = {"archive": archive, "cmd": cmd, "args": args or []}
            if sha:
                b["sha256"] = sha
            return {"binary": {platform or self.here: b}}
        agents = [
            {"id": "quill", "name": "Quill", "version": version, "description": "A careful agent that appends notes.", "license": "Apache-2.0",
             "repository": "https://example.org/quill", "authors": ["Quill Works"], "distribution": binary(tgz, "./quill/bin/quill", tgz_sum, ["--acp"])},
            {"id": "ink", "name": "Ink", "version": "0.4.1", "description": "A bzip2 archive with the command at its top.", "license": "MIT",
             "distribution": binary(tbz, "./ink", tbz_sum)},
            {"id": "nib", "name": "Nib", "version": "2.0.0", "description": "A zip with a Windows-style command path.", "license": "MIT",
             "distribution": binary(zp, "./nib-package\\nib.exe", zp_sum)},
            {"id": "blot", "name": "Blot", "version": "0.1.0", "description": "A download that is the executable itself, with no checksum.",
             "license": "LicenseRef-Proprietary", "distribution": binary(bare, "./blot", None)},
            {"id": "smudge", "name": "Smudge", "version": "3.0.0", "description": "Its checksum is wrong.", "license": "MIT",
             "distribution": binary(tgz, "./quill/bin/quill", "0" * 64)},
            {"id": "escape", "name": "Escape", "version": "1.0.0", "description": "Its archive tries to write outside its folder.", "license": "MIT",
             "distribution": binary(evil, "./ok", evil_sum)},
            {"id": "elsewhere", "name": "Elsewhere", "version": "1.0.0", "description": "Built for another platform only.", "license": "MIT",
             "distribution": binary(tgz, "./quill/bin/quill", tgz_sum, platform=self.other)},
            {"id": "gemini", "name": "Gemini CLI", "version": "0.9.0", "description": "Run through npx.", "license": "Apache-2.0",
             "distribution": {"npx": {"package": "@fake/gemini-cli@0.9.0", "args": ["--acp"]}}},
            {"id": "snake", "name": "Snake", "version": "0.3.1", "description": "Run through uvx, with an environment variable.", "license": "proprietary",
             "distribution": {"uvx": {"package": "snake-acp==0.3.1", "args": ["-x"], "env": {"SNAKE_MODEL": "plan"}}}},
        ]
        (self.root / "registry.json").write_text(json.dumps({"version": "1.0.0", "agents": agents, "extensions": []}))

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """A registry of its own and an empty Hiveswarm home, for the tests that need no stack."""
    port = free_port()
    monkeypatch.setenv("HIVESWARM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HIVESWARM_ACP_REGISTRY", f"http://127.0.0.1:{port}/registry.json")
    monkeypatch.setenv("HIVESWARM_WORKER_CONFIG", str(tmp_path / "no-worker.toml"))
    (tmp_path / "shelf").mkdir()
    s = Shelf(tmp_path / "shelf", port)
    try:
        yield s
    finally:
        s.close()


def _tools(tmp_path: Path, monkeypatch, *names: str) -> None:
    """Put stand-ins for `npx` / `uvx` on PATH, and nothing else that answers to those names."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for n in names:
        (bin_dir / n).write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / n).chmod(0o755)
    keep = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and not any((Path(d) / t).exists() for t in ("npx", "uvx"))]
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), *keep]))


def test_the_registry_is_listed_for_this_machine(shelf, tmp_path, monkeypatch):
    from hiveswarm import registry
    _tools(tmp_path, monkeypatch, "npx")
    got = registry.listing()
    by = {a["id"]: a for a in got["agents"]}
    assert got["count"] == 9 and got["platform"] == shelf.here and not got["stale"]
    assert by["quill"]["how"] == "binary" and by["quill"]["available"] and by["quill"]["checksum"] is True and by["quill"]["harness"] == "quill"
    assert by["blot"]["checksum"] is False, "an entry without a checksum says so"
    assert by["quill"]["open"] and not by["blot"]["open"], "a license that is not an open one is marked"
    assert not by["elsewhere"]["available"] and shelf.other in by["elsewhere"]["why_not"]
    assert by["gemini"]["how"] == "npx" and by["gemini"]["available"] and by["gemini"]["checksum"] is None
    assert by["gemini"]["harness"] == "gemini_acp", "an id that is a built-in harness gets a name of its own"
    assert not by["snake"]["available"] and "needs uvx" in by["snake"]["why_not"] and not by["snake"]["open"]
    assert [a["id"] for a in registry.listing("careful notes")["agents"]] == ["quill"]
    assert registry.listing("nothing like this")["agents"] == []
    assert registry.harness_name("codex-acp") == "codex_acp" and registry.harness_name("9lives") == "a_9lives"
    assert registry.harness_name("opencode") == "opencode_acp"


def test_an_agent_is_installed_checked_and_updated(shelf, tmp_path):
    from hiveswarm import registry
    from hiveswarm.workers import adapters, harness
    got = registry.install("quill")
    home = tmp_path / "home" / "acp" / "quill"
    exe = home / "current" / "quill" / "bin" / "quill"
    assert got["name"] == "quill" and got["version"] == "1.2.0" and got["how"] == "binary" and got["verified"] is True
    assert got["spec"] == {"kind": "acp", "command": [str(exe), "--acp"], "note": "Quill 1.2.0 from the ACP registry (Apache-2.0)"}
    assert exe.is_file() and os.access(exe, os.X_OK) and (home / "current").resolve() == (home / "1.2.0").resolve()
    assert adapters.which(str(exe)) == str(exe), "a command given as a path is found as that path"
    assert harness.normalize(got["name"], got["spec"])["binary"] == str(exe)
    # the installed agent answers the protocol
    out = subprocess.run([str(exe), "--acp"], input='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n', capture_output=True, text=True, timeout=20)
    assert '"agentInfo"' in out.stdout, out.stderr
    row = next(a for a in registry.listing()["agents"] if a["id"] == "quill")
    assert row["installed"]["version"] == "1.2.0" and row["installed"]["verified"] is True and not row["update"]
    assert registry.listing()["agents"][0]["id"] == "quill", "what is installed is listed first"

    shelf.write(version="1.3.0")
    assert next(a for a in registry.listing(force=True)["agents"] if a["id"] == "quill")["update"]
    again = registry.install("quill")
    assert again["version"] == "1.3.0" and again["spec"]["command"] == got["spec"]["command"], "the command does not change with the version"
    assert (home / "current").resolve() == (home / "1.3.0").resolve() and not (home / "1.2.0").exists(), "one version is kept"
    assert (home / "current" / "quill" / "README").read_text() == "quill 1.3.0"

    assert registry.remove("quill")["harness"] == "quill" and not home.exists()
    with pytest.raises(registry.RegistryError, match="not installed here"):
        registry.remove("quill")


def test_a_home_reached_through_a_symlink_installs(shelf, tmp_path, monkeypatch):
    """A Hiveswarm home under a linked folder (macOS keeps /tmp and /var behind /private) installs like any other."""
    from hiveswarm import registry
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real", target_is_directory=True)
    monkeypatch.setenv("HIVESWARM_HOME", str(tmp_path / "link" / "home"))
    got = registry.install("quill")
    exe = tmp_path / "link" / "home" / "acp" / "quill" / "current" / "quill" / "bin" / "quill"
    assert got["spec"]["command"] == [str(exe), "--acp"] and exe.is_file()
    registry.remove("quill")


def test_archives_of_every_kind_and_what_is_refused(shelf, tmp_path):
    from hiveswarm import registry
    acp = tmp_path / "home" / "acp"
    assert registry.install("ink")["spec"]["command"] == [str(acp / "ink" / "current" / "ink")]
    nib = registry.install("nib")["spec"]["command"][0]
    assert nib == str(acp / "nib" / "current" / "nib-package" / "nib.exe") and os.access(nib, os.X_OK), "a Windows-style path in the registry is read as a path"

    with pytest.raises(registry.RegistryError, match="no checksum"):
        registry.install("blot")
    assert not (acp / "blot").exists()
    blot = registry.install("blot", allow_unverified=True)
    assert blot["verified"] is False and os.access(blot["spec"]["command"][0], os.X_OK)
    assert blot["spec"]["command"] == [str(acp / "blot" / "current" / "blot")], "a bare download is stored under the name the registry's cmd gives it"

    with pytest.raises(registry.RegistryError, match="does not match the registry's checksum"):
        registry.install("smudge")
    assert not any(p.is_dir() for p in (acp / "smudge").iterdir()), "nothing is left of a download that failed its check"
    assert registry.receipt("smudge") is None

    with pytest.raises(registry.RegistryError, match="outside its folder|refused"):
        registry.install("escape")
    assert not (tmp_path / "home" / "escaped-by-the-archive").exists() and not (acp / "escaped-by-the-archive").exists()
    assert not (acp / "escape" / "1.0.0").exists()

    with pytest.raises(registry.RegistryError, match="no build for this machine"):
        registry.install("elsewhere")
    with pytest.raises(registry.RegistryError, match="no agent with the id"):
        registry.install("no-such-agent")
    with pytest.raises(registry.RegistryError, match="letters, digits"):
        registry.install("../../etc")


def test_agents_that_npx_or_uvx_run(shelf, tmp_path, monkeypatch):
    from hiveswarm import registry
    _tools(tmp_path, monkeypatch)
    with pytest.raises(registry.RegistryError, match="npx, which is not on this machine's PATH"):
        registry.install("gemini")
    _tools(tmp_path, monkeypatch, "npx", "uvx")
    g = registry.install("gemini")
    assert g["name"] == "gemini_acp" and g["spec"]["command"] == ["npx", "-y", "@fake/gemini-cli@0.9.0", "--acp"] and g["verified"] is None
    assert "the first time it starts" in g["first_start"]
    s = registry.install("snake")
    assert s["spec"]["command"] == ["uvx", "snake-acp==0.3.1", "-x"] and s["spec"]["env"] == {"SNAKE_MODEL": "plan"}
    assert "(proprietary)" in s["spec"]["note"]
    assert registry.receipt("snake")["how"] == "uvx"


def test_only_https_and_the_last_copy_when_offline(shelf, monkeypatch):
    from hiveswarm import registry
    assert registry._check_url("https://example.org/a.tar.gz", "x") and registry._check_url("http://127.0.0.1:9/a", "x")
    for bad in ("http://example.org/a.tar.gz", "ftp://example.org/a", "file:///etc/passwd"):
        with pytest.raises(registry.RegistryError, match="not an https address"):
            registry._check_url(bad, "the download address")
    assert registry.listing()["count"] == 9
    shelf.close()
    stale = registry.listing(force=True)
    assert stale["stale"] and stale["count"] == 9, "the last copy is used when the registry cannot be reached"
    monkeypatch.setenv("HIVESWARM_ACP_REGISTRY", "http://127.0.0.1:9/registry.json")
    with pytest.raises(registry.RegistryError, match="could not be read"):
        registry.listing(force=True)


def test_a_home_path_in_a_command_is_this_machines_home(tmp_path, monkeypatch):
    from hiveswarm import registry
    from hiveswarm.workers import adapters, harness
    monkeypatch.setenv("HOME", str(tmp_path))
    exe = tmp_path / ".hiveswarm" / "acp" / "quill" / "current" / "quill"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert registry.portable(exe) == "~/.hiveswarm/acp/quill/current/quill"
    assert registry.portable(Path("/opt/agents/quill")) == "/opt/agents/quill"
    assert adapters.which("~/.hiveswarm/acp/quill/current/quill") == str(exe)
    assert adapters.which("~/.hiveswarm/acp/nothing") is None and adapters.which("") is None
    assert harness.expand(["~/.hiveswarm/acp/quill/current/quill", "--acp", "{model}"], {"model": "m"}) == [str(exe), "--acp", "m"]
    assert harness.expand(["tool", "{prompt}"], {"prompt": "~/notes is where to look"}) == ["tool", "~/notes is where to look"], "a prompt is left as it is"


@needs_tmux
def test_install_from_the_app_declares_a_harness_that_runs(stack, app_server):
    """The whole way: the app server installs the agent, the hub gets the harness, the worker takes it and a task
    runs on it."""
    http = httpx.Client(base_url=app_server.url, timeout=120)
    root = stack.home / "shelf"
    root.mkdir(exist_ok=True)
    shelf = Shelf(root, stack.registry_port)
    coder = "inked-quill"
    try:
        listed = http.get("/api/local/registry", params={"refresh": "true"}).json()
        assert listed["ok"] and listed["host"] == machine.name(), listed
        quill = next(a for a in listed["agents"] if a["id"] == "quill")
        assert quill["available"] and not quill["installed"]
        assert http.post("/api/local/registry/install", json={"id": "smudge"}).json()["ok"] is False
        assert "smudge" not in {h["name"] for h in stack.get("/harnesses")["harnesses"]}, "a failed install declares nothing"

        r = http.post("/api/local/registry/install", json={"id": "quill"}).json()
        assert r["ok"] and r["name"] == "quill" and r["verified"] is True, r
        exe = stack.home / "acp" / "quill" / "current" / "quill" / "bin" / "quill"
        declared = {h["name"]: h for h in stack.get("/harnesses")["harnesses"]}["quill"]
        assert declared["kind"] == "acp" and declared["spec"]["command"] == [str(exe), "--acp"]
        assert "Quill 1.2.0 from the ACP registry" in declared["spec"]["note"]
        local = {h["name"]: h for h in http.get("/api/local/harnesses").json()["harnesses"]}
        assert local["quill"]["installed"] is True
        assert next(a for a in http.get("/api/local/registry").json()["agents"] if a["id"] == "quill")["installed"]["version"] == "1.2.0"

        stack.post("/profiles", {"name": "inked", "lead": {"adapter": "claude_code"}, "coders": [{"adapter": "quill", "count": 1}]})
        repo = make_repo(stack.home / "repos" / "inkdemo")
        stack.post("/projects", {"name": "inkdemo", "repo_path": str(repo)})
        stack.post("/projects/inkdemo/settings", {"profile": "inked"})
        http.post("/api/local/materialize")
        stack.wait_for(lambda: any(a["agent_id"] == coder and a["alive"] for a in stack.get("/agents")), 40, "the worker to take the installed agent")
        tid = stack.post("/tasks", {"project": "inkdemo", "spec": "Append a note to add.py", "acceptance": "python3 -c 'import add'", "origin": "test"})["id"]
        stack.wait_for(lambda: stack.state(tid) in ("done", "failed"), 90, "the installed agent to finish a task")
        assert stack.state(tid) == "done", stack.log_text(tid)[-2000:]
        assert stack.task(tid)["attempts"][-1]["agent"] == coder and "Edit add.py" in stack.log_text(tid)

        out = subprocess.run([sys.executable, "-m", "hiveswarm.cli", "registry", "quill"], env=stack.env, capture_output=True, text=True)
        assert out.returncode == 0 and "installed 1.2.0" in out.stdout and "1 of 9 agents" in out.stdout, out.stdout + out.stderr
        ink = subprocess.run([sys.executable, "-m", "hiveswarm.cli", "registry", "install", "ink", "--name", "inkwell"], env=stack.env, capture_output=True, text=True)
        assert ink.returncode == 0 and "as the harness inkwell (checksum matched)" in ink.stdout, ink.stdout + ink.stderr
        assert "inkwell" in {h["name"] for h in stack.get("/harnesses")["harnesses"]}
        bad = subprocess.run([sys.executable, "-m", "hiveswarm.cli", "registry", "install", "blot"], env=stack.env, capture_output=True, text=True)
        assert bad.returncode == 1 and "no checksum" in bad.stderr
        gone = subprocess.run([sys.executable, "-m", "hiveswarm.cli", "registry", "remove", "ink"], env=stack.env, capture_output=True, text=True)
        assert gone.returncode == 0 and "still declared on the hub" in gone.stdout
        assert http.delete("/api/local/registry/ink").json()["ok"] is False
    finally:
        shelf.close()
        for t in stack.get("/tasks", project="inkdemo"):
            stack.post(f"/tasks/{t['id']}/cancel")
        stack.http.delete("/projects/inkdemo")
        stack.http.delete("/profiles/inked")
        http.post("/api/local/materialize")
        for name in ("quill", "inkwell"):
            stack.http.delete(f"/harnesses/{name}")
        http.post("/api/local/materialize")
        shutil.rmtree(stack.home / "acp", ignore_errors=True)


@pytest.mark.e2e
def test_the_registry_dialog_installs_and_never_scrolls_sideways(stack, page):
    root = stack.home / "shelf-ui"
    root.mkdir(exist_ok=True)
    shelf = Shelf(root, stack.registry_port)
    try:
        httpx.get(page.base + "/api/local/registry", params={"refresh": "true"}, timeout=30)
        page.goto(page.base + "/control", wait_until="load")
        page.locator("[data-open-registry]").click()
        dialog = page.locator("[data-registry-dialog]")
        rows = dialog.locator("[data-registry-agent]")
        rows.first.wait_for(timeout=15000)
        assert rows.count() == 9
        lst = dialog.locator("[data-registry-list]")
        assert lst.evaluate("e => e.scrollWidth - e.clientWidth") == 0, "the list wraps instead of scrolling sideways"
        quill = dialog.locator("[data-registry-agent=quill]")
        assert "checked against the registry's checksum" in quill.locator("[data-registry-way]").inner_text()
        assert "Apache-2.0" in quill.inner_text() and "by Quill Works" in quill.inner_text()
        assert "declared as gemini_acp" in dialog.locator("[data-registry-agent=gemini] [data-registry-way]").inner_text()
        assert dialog.locator("[data-registry-agent=elsewhere] [data-registry-install]").count() == 0
        assert "not for this machine" in dialog.locator("[data-registry-agent=elsewhere]").inner_text()

        dialog.locator("[data-registry-search]").fill("careful")
        page.wait_for_timeout(200)
        assert rows.count() == 1
        quill.locator("[data-registry-install]").click()
        dialog.locator("[data-registry-agent=quill][data-installed=true]").wait_for(timeout=30000)
        assert "installed 1.2.0" in quill.inner_text()
        stack.wait_for(lambda: "quill" in {h["name"] for h in stack.get("/harnesses")["harnesses"]}, 10, "the harness to be declared")

        dialog.locator("[data-registry-search]").fill("blot")
        page.wait_for_timeout(200)
        blot = dialog.locator("[data-registry-agent=blot]")
        assert "no checksum" in blot.locator("[data-registry-way]").inner_text()
        blot.locator("[data-registry-install]").click()
        warn = blot.locator("[data-registry-unchecked]")
        warn.wait_for(timeout=5000)
        assert not (stack.home / "acp" / "blot").exists(), "nothing is installed before you say so"
        warn.locator("button", has_text="Cancel").click()
        warn.wait_for(state="detached", timeout=5000)
        blot.locator("[data-registry-install]").click()
        blot.locator("[data-registry-unchecked] button", has_text="Install anyway").click()
        dialog.locator("[data-registry-agent=blot][data-installed=true]").wait_for(timeout=30000)
        dialog.locator("button", has_text="Done").click()
        row = page.locator("[data-harness=quill]")
        row.wait_for(timeout=10000)
        assert "installed here" in row.inner_text() and "Agent Client Protocol" in row.inner_text()
        assert not page.errors
    finally:
        shelf.close()
        for name in ("quill", "blot"):
            stack.http.delete(f"/harnesses/{name}")
        httpx.post(page.base + "/api/local/materialize", timeout=30)
        shutil.rmtree(stack.home / "acp", ignore_errors=True)
