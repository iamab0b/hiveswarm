"""This machine's name as Hiveswarm uses it: in agent ids (`chat-<name>`), on the sessions it hosts, in the app.

It has to stay the same from one start to the next, or a worker that restarts does not find its own sessions again
and the hub sees a second chat agent. On Linux and in WSL that is the host name. On macOS the host name follows
the network (`Sams-MacBook-Pro.local` at home, something the router made up elsewhere), so the name the machine
was given in System Settings is used instead (`scutil --get LocalHostName`). `HIVESWARM_HOST` overrides both.
"""
from __future__ import annotations

import functools
import os
import socket
import subprocess
import sys


@functools.lru_cache(maxsize=1)
def name() -> str:
    env = os.environ.get("HIVESWARM_HOST", "").strip()
    if env:
        return env
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        host = socket.gethostname()
        return host[:-len(".local")] if host.endswith(".local") else host
    return socket.gethostname()
