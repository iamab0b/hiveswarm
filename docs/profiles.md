# Profiles, agent tables and rosters

A **profile** names the models a project's swarm runs on: which one **leads** and which ones **code** the tasks, each with a number of lanes. You make profiles on the Control tab or in the hub's `config.toml`; a project gets one when it is created, and from the project's first task on it stays: only the lane counts of its coders can change, per project. Below the profiles, the **agent tables** (`[agents.*]` in a worker's `worker.toml`) are what actually runs; a profile writes the tables it needs by itself.

The [chat agent](chat.md) is not part of a profile. It exists before any project does, so its harness and model are one setting for the whole app (`[chat]` in `config.toml`, next to the profiles on the Control tab). A `chat` table left in a profile by 0.3 is read without complaint and ignored.

The lead, each coder and the chat agent are written the same way: an **agent definition**, which is a harness with a model and an effort and, when you need them, an API endpoint, a context length, a permission mode, a timeout, a [budget](budgets.md) per run (coders only), flags, environment variables and extra MCP servers. [connections.md](connections.md) describes harnesses, endpoints and those fields; this page is about profiles.

## A profile

```toml
[profiles.deep]
note = "Opus leads and reviews, two Opus medium lanes, Codex for tests"

[profiles.deep.lead]
adapter = "claude_code"
model = "opus"
effort = "max"

[profiles.deep.coders.claude-opus-medium]
adapter = "claude_code"
model = "opus"
effort = "medium"
count = 2

[profiles.deep.coders.codex-gpt-5-5-high]
adapter = "codex"
model = "gpt-5.5"
effort = "high"
count = 1
```

- **lead**: any harness that runs sessions in a terminal (Claude Code, Codex, Cursor, Gemini, Antigravity, OpenCode, an ACP agent, or a declared command line with an `interactive` template); a hub lane cannot lead. A lead needs the `hiveswarm` MCP server, so in practice it is Claude Code, Codex or an ACP agent. The project's lead (`hm lead`, the chat agent's `hm_start_project`) runs on it, in a lane of its own.
- **coders**: one table per thing that runs (harness, model, effort, endpoint), keyed by it: `claude-opus-medium`, `codex-gpt-5-5-high`, `codex-qwen-qwen3-coder-openrouter`. `count` is the lanes. They take the project's headless tasks and the agents the lead starts in their own terminal (`hm_new_session`: the coder behind the CLI the lead named, else the one with the most free lanes). Two entries that run the same thing merge into one with the counts added. A hub lane (`prime_agent`, `local_direct`) can be a coder with `count = 1`.
- `model` is passed to the CLI as `--model`; `effort` goes to Claude Code as `--effort` (`low` … `max`) and to Codex as `model_reasoning_effort` (`minimal` … `xhigh`); the other CLIs have no effort setting and a profile cannot give them one.

The Control tab shows each profile as a card: the lead's row, then a row per coder with its lanes and live state; *new profile* and *edit* open an editor with the same model pickers the agent tables use; *more* on a role's row opens the rest of its definition, and a role that names an endpoint picks its model from that endpoint's list. `hm profiles` lists them; `hm profiles --project <name>` shows what a project runs on. `GET /profiles`, `POST /profiles` (create or replace) and `DELETE /profiles/<name>` are the API; a profile that a started project runs on refuses every change but its note (save a different setup under a new name), and one that any project references cannot be deleted.

## The default profile

One profile can be the default (*make default* on its card, or `[defaults] profile = "deep"` in `config.toml`). It is what a project gets when the chat agent starts it without naming another, and what the *new project* dialog preselects. With no default, such a project runs on any connected agent.

## A project on a profile

```toml
[projects.web]
repo_path = "/home/me/repos/web"
profile = "deep"

[projects.web.lanes]
deep-claude-opus-medium = 3
```

A project gets its profile in one of three places: the chat agent names it (or takes the default) when it starts the project; the *new project* dialog on the Control tab has a *Profile* select; and a project's *settings* (Control tab, Projects) has the same select: the profiles, *Any agent* (whoever is alive, or the roster), and *New profile…*. Under the select the profile's card shows what will run, with ×n steppers on the coders.

**Fixed once started.** A project has started once it has a task (its lead counts; its chat agent does not). From then on its profile, including *Any agent*, cannot change: the settings show the select locked and `POST /projects/<name>/settings` answers 409. What still changes, per project, is the **lane count of each coder**: the ×n steppers in the project's settings write `projects.<name>.lanes` (by agent id), next to each role's live state.

**Agent ids.** The lead runs as `<profile>-lead` and each coder as `<profile>-<key>`: `deep-lead`, `deep-claude-opus-medium`, `deep-codex-gpt-5-5-high`. Those are the agents you see on the Control tab, in `hm agents` and in the task log, and they are the project's roster: only they take the project's tasks (`hm_advise` reports the profile and scores only its coders), and they take no other project's tasks unless that project names them in its own roster. Two projects on the same profile share its lanes; a coder's table gets the larger of the two counts.

## How a profile becomes running lanes

The machine running the app keeps its `worker.toml` in step with the profiles: when the app starts, on every change from the app and every fifteen seconds, the app asks the daemon for the tables the profiled projects need (`GET /profiles/wanted`) and writes them (`POST /api/local/materialize`, `materialize` in `ui_server.py`):

- a missing table is written with the role's definition (`adapter`, `model`, `effort`, and whichever of `endpoint`, `context`, `permission_mode`, `timeout`, `max_turns`, `max_tokens`, `flags`, `env`, `mcp_servers` it sets, the endpoint resolved to `base_url`, `api_format` and `key_env`) and `concurrency`, plus the adapter settings of the machine's own table for that adapter (`config_dir`, `dangerously_skip_permissions`, `sandbox`, `timeout` …: the table named after the adapter, else the first one on it) and `profile = "<name>"`;
- a table a profile wrote earlier is updated when the profile or a count changed, and removed once no project needs it (a `defined` list in the table records which keys the profile owns, so a key you added by hand stays);
- the `[harnesses.*]` tables the profiles and the chat agent use are copied from the hub, marked `managed = true`;
- a hand-written table with a wanted name is left alone and reported.

The worker then applies the file as it does for any edit: new tables start lanes and register within about ten seconds (the project's settings say *lanes start within a minute* until they do), changed counts grow or shrink the lanes, removed tables retire. The lead's table has one lane per project on the profile, so each project's lead has its own.

This happens on the machine running the app, which in a laptop-plus-hub setup is the laptop that also runs the worker. A worker on another machine does not get the tables by itself; copy them from the app machine's `worker.toml` if that worker should take part.

## Agent tables

An agent table is an `[agents.<name>]` table in `worker.toml`: one CLI (the `adapter`) with its own model, reasoning effort and number of lanes. The table name is the agent id everywhere else: the router routes to it, the app shows it, `hm_advise` scores it, a task can prefer it. Several tables may share one adapter; they also share that provider's sign-in and rate limits, which the app and the advice point out.

```toml
[agents.opus_medium]
adapter = "claude_code"
model = "opus"
effort = "medium"
concurrency = 2

[agents.codex]
adapter = "codex"
effort = "high"
concurrency = 1
```

The worker watches `worker.toml` and applies a change within about ten seconds, without a restart: a new or newly enabled table starts its lanes and registers with the daemon; a removed or `enabled = false` table retires its lanes (each finishes the task it is on) and unregisters; a changed `model` or `effort` applies to the next task; a changed `concurrency` resizes the lanes unless `hm agents --set` has set a count for that agent, which keeps winning until it is cleared (see [config.md](config.md#lane-counts)).

The **Agents on &lt;host&gt;** table under the agent cards on the Control tab (behind *show*) edits the file on the machine that runs the app: model (a dropdown of the adapter's models, or what its CLI lists, with *custom…*), effort, lanes, an on/off switch, and *add agent*. Tables a profile wrote are shown read-only there, as *written by profile deep*. It uses `GET/POST /api/local/agents` and `DELETE /api/local/agents/<name>` on the app server (the 0.2 paths under `/api/local/profiles` still answer), which edit `worker.toml` in place and leave the rest of the file (comments included) alone.

The **+/−** on each agent's card is the same number as the table's lanes column: `concurrency` in that agent's `worker.toml`. For an agent a profile wrote, the card says so and the count is changed on the project instead.

## Hub lanes

`[workers.prime_agent]` and `[workers.local_direct]` in the hub's `config.toml` are lanes the hub runs itself (a coding agent in a Docker container, or a bare model behind `[inference]`). They are not tables: `GET /agents` lists them with `local: true` (and `where`, the config section behind them) when they are enabled, with `alive` meaning the container is running, and the Control tab shows them as cards marked *hub lane*, as read-only rows in the table, and under Subscriptions. They run one lane each; `POST /agents/<id>/capacity` refuses them, and nothing about them can be changed from the app. See [config.md](config.md#workersprime_agent-workerslocal_direct-inference).

## How routing and advice treat agents

- `GET /agents` carries `provider`, `model`, `effort`, `configured` (lanes in the file) and `profile` per agent; the Control tab shows them.
- `hm_advise` scores each agent separately. One with no history of its own borrows the history of the other agents behind the same adapter, then the adapter's prior, so a new `deep-claude-opus-medium` is not treated as an unknown agent. Its summary counts free lanes per agent and, when several share an adapter, per provider.
- Performance (the stats under Activity, probation) stays per agent id, which is the point of running several side by side.

## Rosters: projects without a profile

`projects.<name>.agents` in `config.toml` restricts a project's work to the listed agent ids or adapters:

```toml
[projects.myapp]
repo_path = "/home/me/repos/myapp"
agents = ["opus_medium", "codex"]
```

The router only considers agents on the roster (by id, or by adapter when an adapter name is listed); `hm_advise` scores only those and reports the roster in its summary; a task's explicit `agent` still wins. If nothing on the roster is alive, routing falls back to any agent and says so in the task log. A project's settings show the roster as toggle chips under the profile select when the project runs on *Any agent* ("any" clears it); agents a profile wrote are not offered, since their lanes belong to the projects on that profile, and neither is the chat agent. A project on a profile has no roster of its own: its agents come from the profile.
