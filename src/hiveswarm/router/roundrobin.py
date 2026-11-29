from __future__ import annotations

import json
import threading
from typing import Any

from .. import db, perf
from ..classify import diff_band
from ..config import load, load_current
from ..workers import local_direct, prime_agent

_lock = threading.Lock()
_cursor = 0
REASONS: dict[str, str] = {}


def _probation_filter(task_id: str, candidates: list[str], cls: dict[str, Any] | None) -> list[str]:
    """Agents that are slow or failing on this kind of work lose the hard tasks of that type but keep the easy
    ones (difficulty band <= 2), so their numbers can recover without risking the important work."""
    cfg = load()
    if not cls or not cfg.get("routing.probation", True):
        return candidates
    try:
        table = perf.statuses()
    except Exception:
        return candidates
    tt = cls.get("task_type") or "unknown"
    band = diff_band(float(cls.get("difficulty") or 2.5))
    demoted = {a: table[(a, tt)] for a in candidates if (a, tt) in table and table[(a, tt)]["probation"]}
    if not demoted:
        return candidates
    if band <= 2:
        REASONS[task_id] = "probation: " + ", ".join(f"{a} is {c['status']} on {tt}, easy task so it stays in the pool" for a, c in demoted.items())
        return candidates
    kept = [a for a in candidates if a not in demoted]
    if not kept:
        REASONS[task_id] = "probation: every candidate is slow or failing on " + tt + "; using them anyway"
        return candidates
    REASONS[task_id] = "probation: skipped " + ", ".join(f"{a} ({c['status']} on {tt}: {c['why']})" for a, c in demoted.items())
    return kept


def _local_lanes(cls: dict[str, Any] | None) -> list[str]:
    cfg = load()
    lanes: list[str] = []
    if prime_agent.available():
        lanes.append(prime_agent.AGENT)
    if cfg.get("workers.local_direct.enabled", False):
        simple = True
        if cls and ((cls.get("is_multistep") or 0) > 0.7 or (cls.get("needs_tools") or 0) > 0.7):
            simple = False
        if simple:
            lanes.append(local_direct.AGENT)
    return lanes


def _capable(agent_row: Any, cls: dict[str, Any] | None) -> bool:
    caps = set(json.loads(agent_row["capabilities"] or "[]"))
    if not cls:
        return True
    if (cls.get("needs_vision") or 0) > 0.5 and "vision" not in caps:
        return False
    if (cls.get("is_multistep") or 0) > 0.7 and "agent_loop" not in caps:
        return False
    if (cls.get("needs_tools") or 0) > 0.7 and "tools" not in caps:
        return False
    return True


def roster(project: str) -> list[str]:
    """Which agents take the project's work: its profile's coders when it has a profile, else `projects.<name>.agents`
    (agent ids or adapters), else anyone."""
    from .. import profiles
    try:
        return profiles.roster_for(load_current(), project)
    except Exception:
        return []


def _on_roster(agent_id: str, names: list[str], providers: dict[str, str]) -> bool:
    return agent_id in names or providers.get(agent_id, agent_id) in names


RESERVE_TOKENS = 6000  # room a harness needs beside the task text: its own instructions, the first files, a reply


def tokens_needed(task: Any) -> int:
    """A floor for the context a task needs: its text at about 3.5 characters a token, plus a reserve."""
    text = (task["spec"] or "") + (task["acceptance"] or "")
    return int(len(text) / 3.5) + RESERVE_TOKENS


def contexts(alive: list[Any] | None = None) -> dict[str, int]:
    """The context length of each agent whose definition states one (hub lanes: `[workers.<name>] context`)."""
    out: dict[str, int] = {}
    for a in (alive if alive is not None else db.agents_alive()):
        if "context" in a.keys() and a["context"]:
            out[a["agent_id"]] = int(a["context"])
    cfg = load()
    for name in (prime_agent.AGENT, local_direct.AGENT):
        v = cfg.get(f"workers.{name}.context")
        if v:
            out[name] = int(v)
    return out


def _context_filter(task: Any, candidates: list[str], alive: list[Any]) -> list[str]:
    """Leave out the agents whose model cannot hold the task. An agent that states no context length is assumed
    to fit; when none fits, the one with the most room gets it and the log says so."""
    ctx = contexts(alive)
    if not any(c in ctx for c in candidates):
        return candidates
    need = tokens_needed(task)
    small = [c for c in candidates if c in ctx and ctx[c] < need]
    if not small:
        return candidates
    kept = [c for c in candidates if c not in small]
    note = f"context: about {need} tokens needed, so not " + ", ".join(f"{c} ({ctx[c]})" for c in small)
    if not kept:
        kept = [max(small, key=lambda c: ctx[c])]
        note = f"context: about {need} tokens needed and no agent states that much; using {kept[0]} ({ctx[kept[0]]})"
    REASONS[task["id"]] = (REASONS[task["id"]] + "; " if task["id"] in REASONS else "") + note
    return kept


def choose(task: Any, cls: dict[str, Any] | None, busy: set[str] | None = None) -> str | None:
    global _cursor
    busy = busy or set()
    alive = [a for a in db.agents_alive() if a["profile"] != "_chat"]  # the chat agent talks; it never takes a task
    candidates = [a["agent_id"] for a in alive if _capable(a, cls)]
    candidates += _local_lanes(cls)

    names = roster(task["project"])
    if names and candidates:
        providers = db.agent_providers()
        kept = [c for c in candidates if _on_roster(c, names, providers)]
        if kept:
            candidates = kept
        else:
            REASONS[task["id"]] = "roster: none of " + ", ".join(names) + " is alive; using any agent"
    if not names:
        owned = {a["agent_id"] for a in alive if ("profile" in a.keys()) and a["profile"]}  # a profile's lanes serve its projects
        free = [c for c in candidates if c not in owned]
        if free:
            candidates = free

    if not candidates:
        candidates = [prime_agent.AGENT] if prime_agent.available() else [local_direct.AGENT]
    candidates = _context_filter(task, candidates, alive)

    tried = {a["agent"] for a in db.attempts_for(task["id"]) if a["outcome"] in ("fail", "error", "timeout")}
    preferred = task["preferred_agent"] if "preferred_agent" in task.keys() else None
    if preferred and preferred not in tried:
        if preferred in candidates:
            return None if preferred in busy else preferred
    note = REASONS.get(task["id"])
    candidates = _probation_filter(task["id"], candidates, cls)
    if note and task["id"] in REASONS and REASONS[task["id"]] != note:
        REASONS[task["id"]] = note + "; " + REASONS[task["id"]]
    elif note:
        REASONS[task["id"]] = note
    untried = [c for c in candidates if c not in tried]
    pool = untried if untried else candidates
    idle = [c for c in pool if c not in busy]
    if not idle:
        return None
    with _lock:
        pick = idle[_cursor % len(idle)]
        _cursor += 1
    return pick
