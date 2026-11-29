"""Budgets for a run: how many turns it may take and how many tokens it may use before it has to stop and ask.

A budget is `{"turns": N, "tokens": M}`, either part optional. It comes from, most specific first:

- the run itself (`budget` when a task, a session or a run of an issue is started),
- the pack of the specialist it works as (`[budget]` in the pack's `pack.toml`),
- its agent's definition (`max_turns`, `max_tokens`),
- the project (`[projects.<name>.budget]`),
- the hub (`[budget]`).

Each part is taken from the first of those that sets it. A turn is one prompt answered: for a session in a terminal,
each time the agent stops and waits; for a headless task on Claude Code, each model turn (its own `--max-turns`).
Tokens are everything the model read and wrote, cached input included, as the harness reports it. A harness that
does not report tokens while it works cannot be held to a token budget; a turn budget still applies to its sessions.

What happens at the limit: a session stops being continued for you (its agent's requests are denied, and nobody but
you can send it on) and asks you for more or to finish; a headless task is stopped and not retried.
"""
from __future__ import annotations

import json
from typing import Any

KEYS = ("turns", "tokens")
_LIMITS = {"turns": (1, 100_000), "tokens": (1_000, 10_000_000_000)}


class BudgetError(ValueError):
    pass


def clean(v: Any) -> dict[str, int] | None:
    """A budget as given by a person, an agent or a config file, or None when it sets nothing. Raises on nonsense."""
    if v in (None, "", {}):
        return None
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError as e:
            raise BudgetError("a budget is {turns, tokens}") from e
    if not isinstance(v, dict):
        raise BudgetError("a budget is {turns, tokens}")
    out: dict[str, int] = {}
    for k in KEYS:
        raw = v.get(k, v.get("max_" + k))
        if raw in (None, "", 0, "0"):
            continue
        try:
            n = int(raw)
        except (TypeError, ValueError) as e:
            raise BudgetError(f"budget {k} must be a whole number") from e
        lo, hi = _LIMITS[k]
        if not lo <= n <= hi:
            raise BudgetError(f"budget {k} must be between {lo} and {hi}")
        out[k] = n
    return out or None


def quiet(v: Any) -> dict[str, int]:
    """A budget from a config file: what is valid in it, and nothing where it is not."""
    try:
        return clean(v) or {}
    except BudgetError:
        return {}


def resolve(cfg: Any, project: str | None, agent_id: str | None = None, specialist: str | None = None, explicit: Any = None) -> dict[str, Any] | None:
    """The budget of a run, each part from the most specific place that sets it, with where it came from in `from`.

    A budget given with the run by you replaces what is configured. One given by an agent (stored with
    `tighten: true`) can only make it smaller: a lead may give a run less than the default, never more."""
    raw = explicit
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    tighten = isinstance(raw, dict) and bool(raw.get("tighten"))
    asked = quiet(raw)
    sources: list[tuple[str, dict[str, int]]] = [] if tighten else [("this run", asked)]
    if specialist:
        try:
            from . import catalog
            spec = catalog.find(specialist, cfg)
            pack = next((p for p in catalog.packs(cfg) if spec and p["name"] == spec["pack"]), None)
            if pack:
                sources.append((f"the {pack['name']} pack", quiet(pack.get("budget"))))
        except Exception:
            pass
    if project and agent_id:
        try:
            from . import profiles
            d = profiles.definition(cfg, project, agent_id) or {}
            sources.append(("the agent's definition", quiet({"turns": d.get("max_turns"), "tokens": d.get("max_tokens")})))
        except Exception:
            pass
    if project:
        sources.append((f"project {project}", quiet((cfg.project(project) or {}).get("budget"))))
    sources.append(("the hub", quiet((getattr(cfg, "raw", {}) or {}).get("budget"))))
    out: dict[str, Any] = {}
    where: dict[str, str] = {}
    for name, b in sources:
        for k in KEYS:
            if k in b and k not in out:
                out[k] = b[k]
                where[k] = name
    if tighten:
        for k, v in asked.items():
            if k not in out or v < out[k]:
                out[k] = v
                where[k] = "this run"
    if not out:
        return None
    out["from"] = where
    return out


def reached(budget: dict[str, Any] | None, turns: int | None, tokens: int | None) -> tuple[str, int] | None:
    """Which part of its budget a run has reached, and that limit: ("turns", 40). None while it is within it."""
    if not budget:
        return None
    if budget.get("turns") and (turns or 0) >= int(budget["turns"]):
        return "turns", int(budget["turns"])
    if budget.get("tokens") and (tokens or 0) >= int(budget["tokens"]):
        return "tokens", int(budget["tokens"])
    return None


def over(budget: dict[str, Any] | None, turns: int | None, tokens: int | None) -> str | None:
    """What a run has reached, in words, or None while it is within its budget."""
    hit = reached(budget, turns, tokens)
    if hit is None:
        return None
    if hit[0] == "turns":
        return f"reached its budget of {hit[1]} turn{'s' if hit[1] != 1 else ''}"
    return f"reached its budget of {say_tokens(hit[1])} tokens ({say_tokens(tokens or 0)} used)"


def say_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(n)


def say(budget: dict[str, Any] | None) -> str:
    if not budget:
        return "no budget"
    parts = []
    if budget.get("turns"):
        parts.append(f"{int(budget['turns'])} turns")
    if budget.get("tokens"):
        parts.append(f"{say_tokens(int(budget['tokens']))} tokens")
    return " and ".join(parts) or "no budget"
