# Budgets: how much a run may use before it asks

A **budget** is two numbers for one run: how many **turns** it may take and how many **tokens** it may use. When a run reaches either, it stops and asks you. Nothing has a budget until you set one.

```toml
[budget]
turns = 60
tokens = 4_000_000
```

That is the hub's `config.toml`, and it applies to every run that has no closer budget. `hm budget --turns 60 --tokens 4M` writes the same, and so does *Budget of a run* under Control → Profiles.

## Where a budget comes from

Each of the two numbers is taken from the first of these that sets it:

| | where | set with |
|---|---|---|
| 1 | the run itself | *Start work* on an issue, *Retry* and *Reopen*, `hm add --turns 30 --tokens 2M`, `budget` on `hm_add_tasks`, `hm_new_session`, `hm_delegate` |
| 2 | the pack of the specialist it works as | `[budget]` in the pack's `pack.toml`. The `security-testing` pack ships with 40 turns |
| 3 | its agent's definition | *Turn budget* and *Token budget* behind *more* on a coder's row of a profile (`max_turns`, `max_tokens`) |
| 4 | the project | `[projects.<name>.budget]`; Control → Projects → settings; `hm budget --project NAME` |
| 5 | the hub | `[budget]`; `hm budget` |

So a project can allow 80 turns while the hub allows 60, and one run can be given 10.

**A budget an agent gives can only tighten.** A lead that passes `budget` gets the smaller of what it asked for and what is configured, part by part. It can give a run less than the default and never more; more is yours to give.

A lead, a chat agent and a shell have no budget. Budgets are for agents at work on a run.

## What a turn and a token are

- A **turn** in a session is one prompt answered: each time the agent stops and waits. For a headless task on Claude Code a turn is one model call with its tool use, the same thing Claude Code's own `--max-turns` counts, and that flag is how the limit is applied.
- **Tokens** are everything the model read and wrote, cached input included, as the harness reports it. A long session re-reads its context on every call, so the total grows fast: think in millions. It is the same measure an attempt's `tok` figure shows.

## What happens at the limit

**A session in a terminal** keeps its terminal and its work. From that moment:

- nothing is approved for you, not even what the risk gate would call low: every action it asks for comes to you (a session in `bypass` mode asks for nothing, at its budget or before it);
- no agent can send it on, answer it or hand it to another agent. The lead's tools are refused with the reason, so it tells you and carries on with other work;
- when it was a token budget that ran out, the turn it was in is stopped the way you would stop it (Escape);
- its tile shows a panel, **Budget reached**, with a field for how much more to give and a *Finish* button. Give it more and it is an ordinary session again; if its turn was stopped, it is told to carry on.

You are not held to the budget: typing in its terminal works as always, and the panel returns when that turn ends.

![A session at its budget](screenshots/27-budget.png)

**A headless task** is stopped and **not retried**: trying again would spend the same again. Its issue goes back to *Todo* with a note that says so and an item in your inbox. *Retry* takes a new budget. What the task had changed up to that point goes with its worktree (`keep_worktrees = true` in `worker.toml` keeps worktrees for inspection); a session, by contrast, keeps everything.

A reopened session keeps the turns and tokens it has used.

## What is enforced where

| | turns | tokens |
|---|---|---|
| Claude Code, session | yes | yes, read from its transcript every few seconds |
| Claude Code, headless task | yes (`--max-turns`) | yes, counted from its output as it runs |
| Codex, an ACP agent, any other harness: session | yes | no: they do not report tokens while they work |
| any other harness, headless task; the hub's own lanes | no | no |

Where a budget is not enforced, the run's log still says which budget it was given. A token budget is checked a few seconds behind the model, so a run can end a little over it. A session's count includes what its sub-agents used when Claude Code writes their calls into the session's own transcript; a headless task's count is what its output stream reports.

## What a budget is not

- **Not a cap on a project or a day.** It is per run. A lead can start another run of the same issue, and that run has its own budget. The lead is told to split the work or ask you instead of retrying a run that stopped at its budget, but nothing stops it.
- **Not money.** It counts tokens, not what they cost.
- **Not exact.** See the last paragraph above.

## API

`POST /tasks`, `POST /sessions` and `POST /issues/<key>/start` take `budget: {turns, tokens}`; `POST /tasks/<id>/retry` takes a new one. `POST /sessions/<id>/budget` sets a session's limits (`turns`, `tokens`; `0` takes one away) or gives it more than it has used (`add_turns`, `add_tokens`), with `resume: true` to tell the agent to carry on. `GET/POST /settings` and `GET/POST /projects/<name>/settings` carry `budget`. A session's record has `budget`, `turns`, `tokens` and, while it is at its limit, `over_budget`.
