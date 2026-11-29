# Configuration reference

Two TOML files, both written by `hm init` and both optional key by key — anything missing takes the default shown here.

- **`config.toml`** — the hub: read by the daemon, the decide service and `hm`. Found at `$HIVESWARM_CONFIG`, then `~/.hiveswarm/config.toml`, then `~/.config/hiveswarm/config.toml`.
- **`worker.toml`** — one per machine that runs agents: read by `hiveswarm-worker`. Found at `$HIVESWARM_WORKER_CONFIG`, `--config`, then `~/.hiveswarm/worker.toml`, then `~/.config/hiveswarm/worker.toml`.

`$HIVESWARM_HOME` moves the whole `~/.hiveswarm` directory. `~/.hiveswarm/env` (`KEY=value` lines) is loaded into the environment by every Hiveswarm process, which is where `hm init` puts the token. Paths may start with `~`.

## config.toml

### `[paths]`

| key | default | |
|---|---|---|
| `projects_root` | `~/.hiveswarm/repos` | where project repositories live on the hub; `hm project delete --purge` only removes repositories under it |
| `db` | `~/.hiveswarm/db/hiveswarm.db` | SQLite database |
| `worktrees` | `~/.hiveswarm/worktrees` | the daemon's verify worktrees |
| `logs` | `~/.hiveswarm/logs` | log files when run as services |

### `[daemon]`

| key | default | |
|---|---|---|
| `host` | `127.0.0.1` | bind address; `0.0.0.0` (or a VPN address) when workers are on other machines |
| `port` | `7778` | |
| `poll_seconds` | `5` | dispatcher loop interval |
| `lease_seconds` | `1800` | a running attempt whose worker stops heartbeating for this long is requeued |
| `claim_seconds` | `60` | an assignment the worker never claimed goes back to the queue after this |
| `hub_ssh` | `""` | `user@host` remote workers use to clone the hub's repositories (`git clone user@host:/path`); empty on one machine |
| `access_log` | `false` | log every HTTP request |
| `log_level` | `"info"` | |

The token is not in the file: set `HIVESWARM_TOKEN` (in `~/.hiveswarm/env`). Without it the daemon accepts every request.

### `[decide]`

| key | default | |
|---|---|---|
| `backend` | `"mock"` | `openai`, `local`, `jev` or `mock` |
| `fallback` | `"mock"` | tried when the primary backend errors; `""` for none |
| `host` / `port` / `url` | `127.0.0.1` / `9000` / `http://127.0.0.1:9000` | where the decide service listens and where the daemon finds it |
| `timeout_seconds` | `15` | per model call |
| `state_budget_chars` | `12000` | how much context the classifier gets |
| `posture` | `"redacted"` | what the classifier sees: `redacted` (first line of the spec, file extensions, repo summary), `full` (the whole spec), or `local` (force the local backend). Per project: `projects.<name>.posture` |
| `model` | backend's own | overrides the model name used in cache keys and requests |

| section | keys | |
|---|---|---|
| `[decide.openai]` | `url` (`https://api.openai.com/v1`, a base URL or a full `/chat/completions` URL), `model` (`gpt-4o-mini`) | key from `OPENAI_API_KEY` or `HIVESWARM_DECIDE_API_KEY` |
| `[decide.local]` | `url` (`http://127.0.0.1:8080/v1/chat/completions`), `model` (`coder`) | llama.cpp, vLLM, Ollama, LM Studio… anything speaking the OpenAI chat protocol |
| `[decide.jev]` | `url`, `model` | needs `TYPESAFE_API_KEY` |

### `[verify]`

| key | default | |
|---|---|---|
| `mode` | `"auto"` | `docker` (a container per verification), `local` (the acceptance command runs in a worktree on the hub), or `auto` (Docker when `docker` works, else local) |
| `default_image` | `"python:3.12-slim"` | image when the project sets none |
| `network` | `"bridge"` | Docker network for verification containers (`hiveswarm-egress` with the egress guard from `deploy/hub/`) |
| `timeout_seconds` | `600` | |
| `memory` | `"4g"` | container memory limit |

### `[sessions]`

| key | default | |
|---|---|---|
| `risk_gate` | `"pattern"` | how a session's tool call is rated before auto-approval: `pattern` (built-in rules: force pushes, `rm -rf`, secrets… are high), `model` (ask the decide service; high patterns still short-circuit), `off` (everything is medium) |
| `auto_approve_max_risk` | `"low"` | in `auto` permission mode, calls at or below this risk are approved without asking |

### `[watch]`

| key | default | |
|---|---|---|
| `stall_minutes` | `3` | one tool call with no result for this long flags the lane as stalled |
| `silence_minutes` | `6` | no output at all for this long does the same |

### `[routing]`

| key | default | |
|---|---|---|
| `probation` | `true` | keep `slow`/`failing` agents off hard tasks of that type (see [architecture.md](architecture.md#processes)) |

### `[projects.<name>]`

| key | | |
|---|---|---|
| `repo_path` | required | repository on the hub (bare or with a checkout); `hm init` and `hm project`/the app write these entries |
| `verify_image` | `verify.default_image` | Docker image for this project's acceptance commands |
| `verify_mode`, `verify_network` | from `[verify]` | per-project overrides |
| `posture` | `decide.posture` | |
| `acceptance_templates` | `[]` | acceptance commands the lead is offered for this project |
| `ruleset`, `ruleset_intensity` | from `[rulesets]` | `"craft"` or `"off"`; `"standard"` or `"strict"` (see [craft.md](craft.md)) |
| `profile` | none | the profile the project runs on ([profiles.md](profiles.md)); set when the project is created (by the chat agent or the *new project* dialog) or in its settings, fixed once the project has a task |
| `lanes` | `{}` | per-project lane counts for the profile's coders, by agent id (`[projects.<name>.lanes]`, `deep-claude-opus-medium = 3`); the ×n steppers write it |
| `agents` | `[]` | the roster of a project without a profile: only these agent ids (or adapters) take its work; the project's settings edit it ([profiles.md](profiles.md)) |
| `prefix` | from the name | the key prefix of the project's issues (`ORB` gives `ORB-12`): letters and digits, up to eight, starting with a letter. Read once, when the project gets its first issue ([work.md](work.md)) |
| `staffing` | `{}` | who does which kind of work, remembered from your answers to the lead's staffing question (`[projects.<name>.staffing]`, `review = "specialist:core/code-reviewer"`); the project's settings list them ([catalog.md](catalog.md)) |
| `security.targets` | `[]` | what the security-testing pack may touch in this project: `localhost`, loopback and private addresses or networks, with an optional port. Empty means security testing cannot run ([catalog.md](catalog.md#security-testing)) |
| `budget.turns`, `budget.tokens` | from `[budget]` | how much each run of this project may use before it stops and asks you (`[projects.<name>.budget]`; [budgets.md](budgets.md)) |
| `triage.first_pass` | `suggest` | what the first pass over this project's triage does: `suggest`, `decide` (the lead's suggestion is carried out) or `off` (`[projects.<name>.triage]`; [work.md](work.md#the-first-pass)) |

### `[profiles.<name>]`

Which models a project's swarm runs on ([profiles.md](profiles.md)); the Control tab writes these tables, `hm profiles` lists them.

| key | | |
|---|---|---|
| `note` | `""` | shown on the profile's card |
| `lead` | required | an agent definition on a harness that runs sessions: runs the project's lead, in a lane of its own |
| `coders.<key>` | at least one | an agent definition per thing that codes, plus `count` (lanes, 1–32; a hub lane is always 1). The key is what it runs (`claude-opus-medium`, with the endpoint's name at the end when it has one); the app derives it |

An **agent definition** is the same set of keys wherever it appears (a profile's `lead`, each of its `coders`, `[chat]`):

| key | | |
|---|---|---|
| `adapter` | `claude_code` | the harness: built in, a plugin, or one declared under `[harnesses.*]` |
| `model`, `effort` | the harness's own | `effort` only where the harness has one |
| `endpoint` | none | an `[endpoints.*]` name: where the harness sends its model calls |
| `context` | from the endpoint's model list | the model's context length in tokens; the router does not give the agent a task that cannot fit |
| `permission_mode` | `auto` | the default for its sessions: `auto`, `ask`, `acceptEdits`, `bypass` |
| `timeout` | `1800` | seconds per headless attempt |
| `flags` | `[]` | extra command-line arguments |
| `env` | `{}` | extra environment variables for the process |
| `mcp_servers` | `{}` | extra MCP servers (`command`, `args`, `env`), up to eight |

The lead runs as agent `<name>-lead`, each coder as `<name>-<key>`; the app writes those `[agents.*]` tables into the worker.toml of its own machine and keeps them in step with the projects' lane counts. Changes to `config.toml` are picked up without a restart.

### `[defaults]`, `[chat]`

App-wide settings the Control tab writes (`GET/POST /settings`).

| key | default | |
|---|---|---|
| `defaults.profile` | none | the profile a project gets when the [chat agent](chat.md) starts it without naming one, and what the *new project* dialog preselects |
| `chat.adapter` | `claude_code` | the harness of every chat agent: Claude Code, Codex or an ACP harness |
| `chat.model`, `chat.effort` | the harness's own | its model and reasoning effort |
| `chat.endpoint`, `chat.context`, `chat.flags`, `chat.env`, `chat.mcp_servers` | none | the rest of an agent definition, as above |

### `[budget]`

| key | default | |
|---|---|---|
| `turns` | none | how many turns a run may take before it stops and asks you ([budgets.md](budgets.md)) |
| `tokens` | none | how many tokens it may use: everything the model reads and writes, so think in millions |

A project (`[projects.<name>.budget]`), a coder's definition (`max_turns`, `max_tokens`), a specialist's pack and a single run can each set a closer one. `hm budget` and Control → Profiles write this table.

### `[endpoints.<name>]`, `[harnesses.<name>]`

API endpoints and harnesses declared without code; the Control tab's Connections section writes them ([connections.md](connections.md) has every key and examples).

| table | keys |
|---|---|
| `[endpoints.<name>]` | `format` (`openai` or `anthropic`), `base_url`, `key_env` (the name of the variable that holds the key on the worker machine; the key is never in a config file), `note`, and `[endpoints.<name>.models]` with model id = context length |
| `[harnesses.<name>]` with `kind = "cli"` | `headless` and/or `interactive` (command-line templates), `binary`, `prompt` (`arg` or `stdin`), `models`, `efforts`, `env`, `capabilities`, `note` |
| `[harnesses.<name>]` with `kind = "acp"` | `command` (what starts the agent in Agent Client Protocol mode), `binary`, `models`, `efforts`, `env`, `note` |

### `[catalog]`

| key | default | |
|---|---|---|
| `packs` | `[]` | the packs of specialists that are turned on ([catalog.md](catalog.md)). Nothing is on by default |
| `only` | `{}` | per pack, the specialists that are on when not all of them are (`[catalog.only]`, `core = ["planner", "code-reviewer"]`). A pack without a line has all of its specialists on |

### `[rulesets]`

| key | default | |
|---|---|---|
| `default` | `"craft"` | the ruleset every project's agents work under unless the project says otherwise; `"off"` for none |
| `intensity` | `"standard"` | `"strict"` adds: no new dependencies, no new files unless named, stop rather than widen the scope |

Changes to `config.toml` are picked up without a restart. [craft.md](craft.md) has the rules, the handoff format, the deferred ledger and the `untested` flag.

### `[memory]`

| key | default | |
|---|---|---|
| `backend` | `"none"` | `"local"` (full-text index in the daemon's database) or `"hindsight"` (a Hindsight server); see [memory.md](memory.md) |
| `hindsight.url` | `http://127.0.0.1:8888` | |
| `hindsight.token` | none | bearer token if the server requires one |
| `hindsight.budget` | `"low"` | recall effort: `low`, `mid`, `high` |
| `hindsight.bank_prefix` | `"hiveswarm"` | banks are `<prefix>-<project>` and `<prefix>-global` |

### `[workers.prime_agent]`, `[workers.local_direct]`, `[inference]`

Optional hub-local lanes for a machine that runs a model itself. Either takes `context` (the model's context length in tokens) for routing. `prime_agent` drives a coding agent inside a Docker container (`container`, `worktree_mount`, `timeout_seconds`, `extra_args`); `local_direct` asks a bare model at `inference.url` (`model`, `max_tokens`, `timeout_seconds`) for a diff. `prime_agent` is considered whenever its container is running unless `enabled = false`; `local_direct` only with `enabled = true`. Both appear on `GET /agents`, `hm agents` and the Agents page as *hub lanes* (`local: true`), with `alive` telling whether the container is up; they run one lane each and are configured only here, never from the app. The daemon re-reads this file on change.

## worker.toml

| key | default | |
|---|---|---|
| `daemon_url` | `http://127.0.0.1:7778` | |
| `token` | `$HIVESWARM_TOKEN` | |
| `hub_ssh` | `""` | `user@host` for cloning the hub's repositories; empty when the worker is on the hub |
| `root` | `~/.hiveswarm` | mirrors and worktrees (`hm init` uses `~/.hiveswarm/work`) |
| `local_projects` | `~/hiveswarm` | a fast-forwarded copy of every project's branch on this machine; `""` turns it off |
| `sandbox_wrapper` | none | a command that wraps every agent process (see `scripts/hm-sandbox`) |
| `poll_seconds` | `10` | wait between claims after an error, or when `claim_wait_seconds` is 0 |
| `claim_wait_seconds` | `20` | the daemon holds an idle claim this long before answering; 0 = plain polling every `poll_seconds` |
| `local_sync_seconds` | `60` | how often local copies check the hub for moved branches |
| `keep_worktrees` | `false` | keep finished worktrees for inspection |
| `hook_port` | `7791` | Claude Code hooks call back here; `0` picks a free port |
| `acp_registry` | the public registry | where `hm registry` and the app read the list of ACP agents from; another registry of the same format ([connections.md](connections.md#agents-from-the-acp-registry)) |

### `[agents.<name>]`

The table name is the agent id shown everywhere; `adapter` picks the implementation (defaults to the name). Several tables may share one adapter: each is a **profile** with its own model, effort and lanes (`[agents.opus_max]` with `adapter = "claude_code"`, `model = "opus"`, `effort = "max"`). The worker re-reads this file when it changes and starts, stops or re-labels lanes to match, so profiles can be added, changed and removed while it runs; the Agents page edits them. See [profiles.md](profiles.md).

| key | default | applies to | |
|---|---|---|---|
| `adapter` | the table name | all | `claude_code`, `codex`, `cursor`, `gemini`, `antigravity`, `opencode`, a harness declared under `[harnesses.*]` ([connections.md](connections.md)), or a plugin ([adapters.md](adapters.md)) |
| `enabled` | `true` | all | |
| `binary` | adapter's default | all | executable to look for on PATH |
| `concurrency` | `1` | all | parallel lanes for this agent; the Control tab edits it in place and the worker resizes within ~10 s (see below) |
| `timeout` | `1800` | all | seconds per headless attempt |
| `model` | agent's default | all | passed through to the CLI (`--model`) |
| `effort` | agent's default | claude_code, codex | reasoning effort: `low`/`medium`/`high`/`xhigh`/`max` for Claude Code (`--effort`), `minimal`…`xhigh` for Codex (`model_reasoning_effort`); other CLIs have no such setting and the worker says so once |
| `config_dir` | `~/.claude-worker` | claude_code | a separate Claude config so swarm sessions never touch your own |
| `oauth_token_file` | `~/.hiveswarm/claude-token` | claude_code | written by `hm login claude` |
| `dangerously_skip_permissions` | `false` | claude_code, antigravity | headless runs skip permission prompts |
| `permission_mode` | `acceptEdits` | claude_code | when not skipping permissions |
| `sandbox` | `workspace-write` | codex | `codex exec --sandbox …` |
| `force` | `false` | cursor | `cursor-agent --force` |
| `yolo` | `true` | gemini | `gemini --yolo` |
| `pty` | `true` | antigravity | run under a pseudo-terminal (`script`, in the form the system has: util-linux or BSD) |
| `base_url`, `api_format`, `key_env` | none | all | an API endpoint for this agent. A profile writes them from `[endpoints.*]`; in a hand-written table set them yourself |
| `context`, `flags`, `env`, `mcp_servers` | none | all | as in an agent definition (above) |

`[harnesses.<name>]` tables are read from `worker.toml` too, with the same keys as on the hub. The app copies the hub's into the `worker.toml` of the machine it runs on and marks them `managed = true`; one you write yourself is left alone.

### `[chat]` (worker.toml)

A worker that has tmux and serves Claude Code registers a chat agent by itself (`chat-<host>`, one lane per open chat agent plus a spare, sized by the hub; see [chat.md](chat.md#where-it-runs)). It needs no table. This optional one changes it:

| key | default | |
|---|---|---|
| `enabled` | unset | `false`: this worker runs no chat agents and no shells; `true`: it does even without a Claude Code table |
| `config_dir`, `oauth_token_file`, … | from `[agents.claude_code]` | Claude Code settings for chat agents only; the harness, model and effort are not set here but on the hub (`[chat]` in `config.toml`) |

### Lane counts

An agent has one lane count: `concurrency` in its `worker.toml`. The worker watches the file and resizes within about ten seconds, without a restart: new lanes start claiming at once, surplus lanes stop claiming and exit after the task they are on finishes; `0` pauses the agent. The Agents page edits that key in place, both from the +/− on the agent's card and from the lanes column of the profiles table, when the file is on the machine running the app (the laptop in a laptop-plus-hub setup); the two controls are the same number. The limit is 32 lanes per agent. The page shows "applying…" until the worker has caught up and warns when more than six lanes share one provider sign-in, since the provider's rate limits apply to all of them together.

For a worker whose `worker.toml` the app cannot reach (a worker on another machine), and from the shell, there is an **override** kept by the daemon:

```bash
hm agents --set claude_code 5
hm agents --set codex 0
hm agents --set claude_code auto
```

Every worker running that agent checks for it every 10 seconds and sizes its lanes to the override instead of `concurrency` until it is cleared (`auto`, `config` or `reset`; the "back to worker.toml" link on the card). The override survives worker restarts: a worker that starts asks the daemon for it before starting its lanes. While one is in force, the card says so ("set with hm agents --set; worker.toml says 2") and the profiles table shows the running count beside the configured one; `hm agents` lists both (`config` and `wanted`). `GET /agents` carries `configured` (the file's value, reported by the worker) and `desired_capacity` (the override, or null). Hub lanes (`[workers.prime_agent]`, `[workers.local_direct]`) run one lane each and take no override.

## Environment variables

| variable | |
|---|---|
| `HIVESWARM_HOME` | the state directory (default `~/.hiveswarm`) |
| `HIVESWARM_CONFIG`, `HIVESWARM_WORKER_CONFIG` | explicit config paths |
| `HIVESWARM_URL`, `HIVESWARM_TOKEN` | how `hm`, the app and the MCP server reach the daemon |
| `HIVESWARM_DECIDE_API_KEY` / `OPENAI_API_KEY`, `TYPESAFE_API_KEY` | decide backends |
| `HIVESWARM_ORIGIN` | label the MCP server puts on tasks it creates |
| `HIVESWARM_ROLE` | which tools `hiveswarm-mcp` offers: unset for the lead's full set, `chat` for the [chat agent](chat.md#tools-of-the-chat-role)'s, `worker` for what a coder gets during a run (with `HIVESWARM_TASK` and `HIVESWARM_PROJECT`, which the worker sets) |
| the variable an endpoint's `key_env` names | the API key of that endpoint, on the machine that runs the harness (put it in `~/.hiveswarm/env`) |
| `HIVESWARM_NETLOG` | `0` turns off the per-request connection log (`~/.hiveswarm/logs/net-*.jsonl`) |
| `HIVESWARM_HOST` | this machine's name in agent ids and on its sessions. By default the host name, and on macOS the name from System Settings (`scutil --get LocalHostName`), which does not change with the network. Set it only when that name is not stable either; changing it makes the hub see a new machine |
| `HIVESWARM_ACP_REGISTRY` | the same as `acp_registry` in `worker.toml`, and wins over it |
| `HIVEMIND_*` | the pre-rename names still work |
