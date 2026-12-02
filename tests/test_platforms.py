"""What differs between Linux and macOS, checked here without a Mac: the machine's name, finding a worker that is
already running, the pty wrapper, and which build of a registry agent a machine takes."""
from __future__ import annotations

import subprocess
import sys

import pytest

MAC_PS = """\
    1 root             /sbin/launchd
  612 sam              /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder
 4410 sam              /Users/sam/.hiveswarm/venv/bin/python3 /Users/sam/.hiveswarm/venv/bin/hm up --no-open --ui-port 7790
 4418 sam              /Users/sam/.hiveswarm/venv/bin/python3 -m hiveswarm.workers.remote --config /Users/sam/.hiveswarm/worker.toml
 4502 alex             /Users/alex/.hiveswarm/venv/bin/python3 /Users/alex/.local/bin/hiveswarm-worker
 4777 sam              ps -axww -o pid=,user=,command=
 4778 sam              grep hiveswarm-worker
"""


@pytest.fixture(autouse=True)
def _fresh_name():
    from hiveswarm import machine
    machine.name.cache_clear()
    yield
    machine.name.cache_clear()


def test_the_machine_name_is_the_host_name_on_linux_and_stable_on_macos(monkeypatch):
    import socket

    from hiveswarm import machine
    monkeypatch.delenv("HIVESWARM_HOST", raising=False)
    if sys.platform != "darwin":
        assert machine.name() == socket.gethostname()
    machine.name.cache_clear()

    monkeypatch.setattr(machine.sys, "platform", "darwin")
    monkeypatch.setattr(machine.socket, "gethostname", lambda: "dhcp-10-0-0-23.example-isp.net")
    calls = []

    def scutil(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="Sams-MacBook-Pro\n", stderr="")
    monkeypatch.setattr(machine.subprocess, "run", scutil)
    assert machine.name() == "Sams-MacBook-Pro", "the name from System Settings, whatever the network calls the machine today"
    assert calls == [["scutil", "--get", "LocalHostName"]]
    assert machine.name() == "Sams-MacBook-Pro" and len(calls) == 1, "asked once"

    machine.name.cache_clear()

    def no_scutil(argv, **kw):
        raise FileNotFoundError("scutil")
    monkeypatch.setattr(machine.subprocess, "run", no_scutil)
    monkeypatch.setattr(machine.socket, "gethostname", lambda: "Sams-MacBook-Pro.local")
    assert machine.name() == "Sams-MacBook-Pro"

    machine.name.cache_clear()
    monkeypatch.setenv("HIVESWARM_HOST", "studio")
    assert machine.name() == "studio", "HIVESWARM_HOST wins"


def test_a_running_worker_is_found_in_ps_output_of_either_system():
    from hiveswarm import setup_cmd
    found = setup_cmd.worker_lines(MAC_PS, me={"4410"})
    assert [(pid, user) for pid, user, _ in found] == [("4418", "sam"), ("4502", "alex")]
    assert found[0][2].endswith("--config /Users/sam/.hiveswarm/worker.toml")
    assert setup_cmd.worker_lines(MAC_PS, me={"4418", "4502"}) == [], "this process and its parent are not another worker"
    linux = "  901 sam      /usr/bin/python3 /home/sam/.local/bin/hiveswarm-worker --config /home/sam/.hiveswarm/worker.toml\n  17 root     [kworker/0:1]\n"
    assert [p for p, _, _ in setup_cmd.worker_lines(linux, me=set())] == ["901"]
    assert setup_cmd.other_worker_running() is None or isinstance(setup_cmd.other_worker_running(), str), "runs on this system's ps"


def test_home_is_read_from_the_environment_ps_prints_on_macos():
    from hiveswarm import setup_cmd
    line = ("/Users/sam/.hiveswarm/venv/bin/python3 -m hiveswarm.workers.remote --config /Users/sam/.hiveswarm/worker.toml "
            "TERM=xterm-256color SHELL=/bin/zsh HOME=/Users/sam LOGNAME=sam PATH=/opt/homebrew/bin:/usr/bin\n")
    assert setup_cmd.home_in_ps_env(line) == "/Users/sam"
    assert setup_cmd.home_in_ps_env("python3 -m x A=1 HOME=/Volumes/My Disk/sam B=2") == "/Volumes/My Disk/sam"
    assert setup_cmd.home_in_ps_env("python3 -m x A=1 HOME=/Users/sam") == "/Users/sam"
    assert setup_cmd.home_in_ps_env("python3 -m hiveswarm.workers.remote --config /x/worker.toml") is None


def test_a_worker_of_another_home_is_not_this_installs_worker(tmp_path, monkeypatch):
    """Runs on this system's own `ps` (and /proc where there is one): a worker started with another HOME, as a test
    stack or a second install has, does not stop `hm up` from starting this one's; a worker with this HOME does."""
    import os
    import time

    from hiveswarm import setup_cmd
    mine, theirs = tmp_path / "mine", tmp_path / "theirs"
    mine.mkdir()
    theirs.mkdir()
    monkeypatch.setenv("HOME", str(mine))
    monkeypatch.setenv("COLUMNS", "80")  # ps cuts its lines to this width unless it is asked not to

    def stand_in(home):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "hiveswarm-worker"], env={**os.environ, "HOME": str(home)})
        deadline = time.time() + 20
        while time.time() < deadline:
            out = subprocess.run(["ps", "-axww", "-o", "pid=,user=,command="], capture_output=True, text=True).stdout
            if any(pid == str(p.pid) for pid, _, _ in setup_cmd.worker_lines(out, set())):
                return p
            time.sleep(0.2)
        p.kill()
        raise AssertionError("the stand-in worker never showed in ps")

    other = stand_in(theirs)
    try:
        assert setup_cmd.process_home(str(other.pid)) == str(theirs), "the stand-in's HOME can be read on this system"
        assert setup_cmd.other_worker_running() is None, "a worker with another HOME is passed over"
        own = stand_in(mine)
        try:
            found = setup_cmd.other_worker_running()
            assert found and "hiveswarm-worker" in found, "a worker with this HOME is found"
        finally:
            own.kill()
            own.wait()
    finally:
        other.kill()
        other.wait()


def test_the_pty_wrapper_fits_the_systems_script():
    from hiveswarm.workers import adapters
    argv = ["agy", "-p", "fix the bug; don't break it", "--add-dir", "/w t"]
    assert adapters.pty_wrap(argv, "linux") == ["script", "-qec", "agy -p 'fix the bug; don'\"'\"'t break it' --add-dir '/w t'", "/dev/null"]
    assert adapters.pty_wrap(argv, "darwin") == ["script", "-q", "/dev/null", *argv], "BSD script takes the command as arguments"


@pytest.mark.parametrize("system,machine_,libc,want", [
    ("darwin", "arm64", "", ["darwin-aarch64"]),
    ("darwin", "x86_64", "", ["darwin-x86_64"]),
    ("linux", "x86_64", "glibc", ["linux-x86_64", "linux-x86_64-musl"]),
    ("linux", "aarch64", "glibc", ["linux-aarch64", "linux-aarch64-musl"]),
    ("linux", "x86_64", "", ["linux-x86_64-musl"]),
    ("linux", "riscv64", "glibc", []),
])
def test_which_registry_build_a_machine_takes(monkeypatch, system, machine_, libc, want):
    from hiveswarm import registry
    monkeypatch.setattr(registry.sys, "platform", system)
    monkeypatch.setattr(registry.platform, "machine", lambda: machine_)
    monkeypatch.setattr(registry.platform, "libc_ver", lambda: (libc, "2.39" if libc else ""))
    assert registry.platform_keys() == want
