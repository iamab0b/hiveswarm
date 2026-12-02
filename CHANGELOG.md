# Changelog

All notable changes to Hiveswarm. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [SemVer](https://semver.org/) once 1.0 is reached.

## [Unreleased]

## [0.5.1] — 2026-12-01

macOS, agents from the ACP registry, budgets, and five things the tracker and the catalog were missing. Upgrading: install the 0.5.1 wheel on the hub first, then let the desktop app upgrade the laptop (or `uv tool install --force` the wheel there). The hub's database gains three columns by itself on first start (`issues.recap`, `issues.suggestion`, `tasks.budget`); `config.toml` and `worker.toml` need no change, and every new key is optional. Nothing new is switched on by the upgrade except the first triage pass, which only suggests.

### Added
- **macOS is a supported platform** ([docs/desktop.md](docs/desktop.md#macos), [docs/quickstart.md](docs/quickstart.md)). The desktop app reads the PATH from your own shell (zsh on a Mac), so Homebrew, nvm and the agent CLIs are found when the app is started from the Dock, and it names what is missing with the command that installs it (`brew install tmux`, `xcode-select --install`). The engine no longer depends on Linux-only tools: a running worker is found with `ps`, Antigravity's pty wrapper fits BSD `script`, Claude Code's hooks run on the worker's own interpreter instead of whatever `python3` is on PATH, and a machine's name is the one from System Settings (a Mac's host name follows the network), with `HIVESWARM_HOST` to override it. The macOS build of the app is ad-hoc signed. CI runs the engine's tests and the app's boot on a macOS runner. **This could not be tried on a Mac before release**: see *Not in this release*.
- **Agents from the ACP registry** ([docs/connections.md](docs/connections.md#agents-from-the-acp-registry)). *From the registry* under Control → Connections lists the agents of the public Agent Client Protocol registry and installs one on the machine the app runs on: a binary is downloaded over https, checked against the registry's sha256 and unpacked under `~/.hiveswarm/acp/<id>/`; an agent distributed through npm or PyPI becomes `npx -y <package>` or `uvx <package>`. Either way it is declared on the hub as a harness and can be used in a profile at once. An entry without a checksum needs a second yes. `hm registry [words]`, `hm registry install ID`, `hm registry remove ID`.
- **Budgets** ([docs/budgets.md](docs/budgets.md)): how many turns and how many tokens a run may use before it stops and asks you. Set for the hub, a project, a coder's definition, a specialist's pack, or one run (*Start work*, `hm add --turns --tokens`, `budget` on `hm_add_tasks`, `hm_new_session` and `hm_delegate`); an agent can give a run less than what is configured, never more. A session at its budget waits for you with a panel on its tile: nothing is approved for you, no agent can send it on, and a token budget also stops the turn it is in. A headless task is stopped and not retried. Tokens are counted live for Claude Code; other harnesses are held to turns in sessions only. `hm budget`, `POST /sessions/<id>/budget`.
- **A first pass over triage** ([docs/work.md](docs/work.md#triage)). Every issue that lands in triage gets a suggestion: accept with a priority and labels, decline, or duplicate of another issue. The hub makes one at once from the issue's wording; a project's lead is briefed about new items and replaces it with its own (`hm_triage_suggest`). The suggestion shows beside the issue and <kbd>Y</kbd> carries it out. Per project the pass can also decide by itself or be off (`projects.<name>.triage.first_pass`).
- **A recap on every finished issue**: who did it, what changed, how it was checked and what was left, written from the run's handoff and the issue's comments with no model call. It shows on the issue as *What it came to*, goes into the project's memory when memory is on, and is added to the brief of the issues that were blocked by it.
- **A progress graph for goals**: scope, in progress and done over time, rebuilt from the issues' history, with a pace line to the target date.
- **Split diffs**: every diff in the app (Reviews, a run's Diff tab) has a *unified / split* switch, remembered.
- **Choosing which specialists of a pack are on** ([docs/catalog.md](docs/catalog.md)). Turning a pack on asks which of its specialists to enable, each has its own switch afterwards, and `[catalog.only]` holds the choice. `hm catalog on PACK --only a,b`.

### Changed
- **The catalog's lists read without scrolling sideways.** Each specialist has a one-line summary and its row wraps; the Control tab no longer widens when a pack is opened.
- A harness's command may start with `~/`, which is the home directory of the machine that runs it.
- An ACP agent that `npx` or `uvx` runs gets five minutes to start instead of one, since the first start downloads it.
- The Shell setting of the desktop app is still `bash -lc` by default; the PATH it runs with now comes from your own shell on Linux and macOS (it came from bash).
- Editing a declared harness in the app keeps its `env` table.

### Fixed
- `hm up` did not notice a worker that was already running on macOS (its check read `pgrep -af` output in the Linux format and `/proc`). A worker's own HOME is read on macOS too (from `ps`, as from `/proc` on Linux), so a worker started for another home, as a test or a second install has, is not taken for this install's.
- **A worker took about 35 seconds longer to register on a machine whose name does not resolve** (a Mac off its home network, a CI runner). The listener for Claude Code's hooks asked the resolver for the machine's name every time it opened; it no longer asks. The worker's log says so when starting tmux or opening that listener takes more than two seconds.
- **`hm up` in hub mode took over a minute to start on such a machine**, close to the 90 seconds the desktop app waits for it. Deciding whether the hub's address is this machine no longer waits on the resolver: an IP address is never looked up, and a name is given two seconds.

### Not in this release
- **A run on a real Mac.** The macOS work was written and reviewed against how macOS behaves, unit-tested where that is possible on Linux, and wired into CI on a macOS runner in two jobs: `test-macos` (the engine's tests) and `desktop-macos` (the app's boot from the wheel). Their first run, before this release was tagged, found the two slow starts and the worker check listed under *Fixed*, and stopped before most of the engine's tests had run on macOS. Both jobs report without failing the run until they have been green for a while. Nobody has yet opened the app on a Mac.
- Apple Developer ID signing and notarization of the macOS app: it is ad-hoc signed, so macOS asks before the first start.
- A launchd service for the engine on macOS: the desktop app runs it, or `hm up` in a terminal.
- Token budgets for harnesses other than Claude Code, and any budget for headless tasks on them or on the hub's own lanes.
- Reviewing what the registry lists, signing an installed agent in, and installing on a machine other than the one you ask from.
- Sync with Linear, Plane, Jira or GitHub Issues; recurring loops; more than one human user; a connector to ARTEX.

## [0.5.0] — 2026-11-28

Any harness and any API, a tracker the agents work from, and a catalog of specialists. Upgrading: install the 0.5.0 wheel on the hub first, then let the desktop app upgrade the laptop (or `uv tool install --force` the wheel there). The hub's database gains the tracker's tables and three columns on `tasks` by itself on first start; `config.toml` and `worker.toml` need no change, and every new table in them is optional. Upgrade the hub first and then every worker: only a 0.5 worker runs declared harnesses, shells, specialists and the coders' tracker tools.

### Added
- **API endpoints** ([docs/connections.md](docs/connections.md)). `[endpoints.<name>]` in the hub's config names an address that speaks the OpenAI or Anthropic format, with the name of the variable that holds its key (the key itself stays in the environment of the worker machine) and an optional list of models with their context lengths. Any agent definition can name one. Claude Code is pointed at an Anthropic-format endpoint through its environment, Codex at an OpenAI-format one through a `model_providers` override, everything else through `OPENAI_*` or `ANTHROPIC_*` variables. `GET/POST/DELETE /endpoints`; *Add endpoint* on the Control tab, with a probe from the app's machine.
- **Harnesses without code.** `[harnesses.<name>]` declares a command line (`headless` and `interactive` templates with `{prompt}`, `{model}`, `{effort}`, `{mode}`, `{cwd}`, `{base_url}`, `{key_env}`, `{api_key}`, `{context}`) or an **Agent Client Protocol** agent (`kind = "acp"`, `command`). An ACP agent runs headless tasks and gets a terminal tile through Hiveswarm's ACP console, with approvals through the same gate as Claude Code's, the `hiveswarm` MCP server, and session resume when the agent supports it. The app copies the hub's harnesses into its machine's `worker.toml`. `GET/POST/DELETE /harnesses`.
- **One agent definition for every role.** The chat agent, a profile's lead and each coder take the same fields: `adapter`, `model`, `effort`, and now `endpoint`, `context`, `permission_mode`, `timeout`, `flags`, `env`, `mcp_servers`. In the editor the new ones sit behind *more* on a role's row. A definition's permission mode is the default of its sessions.
- **The chat agent on Codex or an ACP agent** (`[chat] adapter`), read-only on both. A machine without Claude Code still gets a chat agent when it has one of those.
- **Routing by context length.** An agent that states a context length is not given a task whose prompt cannot fit; the task's log says who was left out and why.
- **A permission mode `ask`** for sessions: nothing is approved for you, whatever the risk gate thinks.
- **The tracker** ([docs/work.md](docs/work.md)): issues with a key per project (`ORB-12`), statuses from triage to done, priority, labels, estimates, sub-issues, relations (blocks, related, duplicate), a delegate; goals with milestones, health and updates; waves that roll unfinished work over when they close; pages; mail between you, the chat agent, leads and agents at work; notifications; saved views that can notify; triage rules. A task or session is a run of an issue and the issue follows its runs: in progress while one is live, in review when it passed and waits, done when it is merged, back to todo when it failed. A task started without an issue gets one. Work agents file, and every deferred item, lands in triage.
- **The Work tab**: Inbox (an agent's request can be answered there), My issues in the order to look at them, Reviews (diff, merge, send back), and per project Triage, Issues as a list or a board with filters and grouping, Goals, Waves, Pages. Plain keys that act only on this tab: `C` create, `J`/`K`, `Enter`, `Space` to peek, `S`/`P`/`A` for status, priority and delegate, `G` chords, `1`/`2`/`3`/`H` in triage, `E`/`U`/`H` in the inbox. A command menu on `Ctrl+K` (`Ctrl+Shift+K` from a terminal).
- **Tools for agents.** 27 new MCP tools, 25 of them for the tracker (`hm_issues`, `hm_issue_create`, `hm_ready`, `hm_claim`, `hm_delegate`, `hm_triage`, `hm_goal_post`, `hm_page_write`, `hm_mail`, …). Every coder now gets the `hiveswarm` MCP server for the length of its run in a new **worker role** (17 tools: read the tracker, file, comment, link, claim, write pages, mail), signed with its agent id. `hm_add_tasks` takes `issue` and `specialist`; `hm_wait` returns new `mail`. The lead's skill and prompt and the chat agent's prompt say how to use them.
- **The catalog** ([docs/catalog.md](docs/catalog.md)): packs of specialists (a role card plus skills) that a run can be staffed with. Five ship: `core`, `languages` and `security-review` copied unchanged from [ECC](https://github.com/affaan-m/ECC) (MIT, with its license and revision in each pack), and `product-team` and `security-testing` written for Hiveswarm. None is on by default; a specialist's card and skills are loaded into one run only. Import a pack from a folder or a git URL. `hm_specialists`, and `hm_staffing`: a lead that has no agent suited to a kind of work asks you, and *remember for this project* stores the answer.
- **Scoped security testing** (the `security-testing` pack): a mapper, a scanner operator, a verifier, a reporter and a retester that test your own running system and file findings as issues. Targets are declared per project and must be loopback or private addresses; only you start a run (an agent's request waits for your approval on the issue); the run is a session in `ask` mode; the hub refuses commands that name a host outside the targets. It detects and documents: exploitation, data extraction, credential guessing and denial of service are outside its rules, and tools built for them are not used.
- **The sidebar** (`Ctrl+Shift+B`, hidden when the window opens), **shell tiles** (`Ctrl+Shift+S`: a shell of your own beside the agents), **find in a terminal** (`Ctrl+Shift+F`: on screen and in its history), **jump to what needs you** (`Ctrl+Shift+U`), and `Ctrl+Shift+O` for the Work tab.
- CLI: `hm issues [project | KEY]`, `hm catalog [list|on|off PACK]`, `hm connections`.

### Changed
- The Control tab's *Subscriptions* section is **Connections**: the sign-ins as before, then API endpoints and harnesses. A *Catalog* section sits after Profiles, and a project's settings gained what it remembers about staffing and its security-testing targets.
- The app has three tabs (Terminals, Work, Control).
- `[chat]` is a full agent definition; `model` and `effort` alone keep working.
- A coder's key in a profile includes its endpoint when it has one.
- Removing a project removes its issues, goals, waves and pages.
- The app asks its short questions (a label, a reason, a yes before deleting) in a dialog of its own.

### Not in this release
- Sync with Linear, Plane, Jira or GitHub Issues; recurring loops; customers, SLAs, initiatives, timelines; more than one human user.
- A connector to ARTEX, and MetaGPT embedded as a runtime (its procedure is the `product-team` pack, and it can be declared as a harness).
- Installing agents from the ACP registry (you install the agent, Hiveswarm runs it); turn or token budgets for a run; a network sandbox for security testing (the host check reads the command line).
- Third-party harnesses and hosted endpoints are exercised in the test suite through stand-ins that speak the same protocols, not against the real services.

## [0.4.0] — 2026-11-11

The app is terminals. It opens on one terminal, a chat agent; a project is a workspace of tiles (chat agent, lead, and every agent the lead spawned); everything else is one Control tab. Upgrading: install the 0.4.0 wheel on the hub and let the desktop app upgrade the laptop (or `uv tool install --force` the wheel there). The database and both config files need no change. A 0.3 worker keeps working against a 0.4 hub for tasks and sessions, but only a 0.4 worker runs chat agents, so upgrade the machine the app runs on.

### Added
- **The chat agent** ([docs/chat.md](docs/chat.md)). A real Claude Code session with the `hiveswarm` MCP server in a new chat role (read-only views, the plan, pause/resume, briefs, memory, and two tools of its own). The app opens on a fresh one at Home, bound to no project; if you only chat, nothing is kept and the next launch gets a fresh one. Paste a brief and it calls `hm_start_project`: the hub creates the project, gives it a profile, moves that same chat session with its conversation into the project and starts the project's lead with the brief. In a project it is your interface to the lead: it explains what is going on from the tools, and when the idea or the steps change it pauses the project and hands the lead a brief. A project's chat agent reopens with its conversation; `hm_start_lead` starts or wakes a lead.
- **Workspaces of tiles** ([docs/terminals.md](docs/terminals.md)). One per project: the chat agent, the lead beside it, and a tile per agent the lead spawned, each new one splitting the space again. Splits are weighted: the chat agent and the lead share most of the window, an agent in its own terminal gets a full tile, headless work a small one that streams its output, and a tile that needs you grows and shows the approval or question as a panel. A terminal too small to work in becomes a live miniature of the agent's screen (it never resizes the agent's own terminal); past eight tiles the agents' column becomes two and the quietest shrink to their title line; finished work becomes chips in a strip that open its record. Dividers drag and the dragged size is kept per project; any tile zooms to the whole workspace.
- **Keys.** A workspace is switched with a key or from the Control tab, nowhere else: `Ctrl+Shift+H` Home, `Ctrl+Shift+1…9` projects, `Ctrl+Shift+arrows` focus, `Ctrl+Shift+Z` zoom, `Ctrl+Shift+D` details, `Ctrl+Shift+P` Control. Every other key goes to the focused terminal: the chat agent's when a workspace opens, and once you type or click in a tile, one that appears later never takes the keyboard from you. The desktop app has no menu on Windows and Linux any more, so `Ctrl+W`, `Ctrl+R` and the rest reach the terminal (`F5` reloads, `F12` opens the developer tools).
- **The Control tab.** Projects (with their keys, state, *open*, *settings* and *new project*), Subscriptions (the agent CLIs on this machine and whether each is signed in, from `GET /api/local/subscriptions`), Profiles (with the chat agent's model and a default profile), Agents, and Activity (stats, feed, history). A project's settings hold its profile and lanes or roster, its ruleset, plan, standing orders, deferred ledger and files.
- **A default profile and a chat model** as app-wide settings: `[defaults] profile` and `[chat] model`, `effort` in the hub's `config.toml`, `GET/POST /settings`.
- A worker that has tmux and serves Claude Code registers a **chat agent** by itself (`chat-<host>`; no table in `worker.toml`, `[chat] enabled = false` turns it off). The hub sizes its lanes: one per open chat agent plus a spare. It takes no tasks.
- API: `POST /chats/home`, `POST /chats/project/<name>`, `GET /chats/<id>/prompt`, `POST /chats/<id>/start_project`. MCP: `hm_profiles`, and for the chat role `hm_start_project`, `hm_start_lead`. The terminal websocket has `?mode=mini`.

### Changed
- **Profiles are lead and coders.** The chat agent exists before any project does, so its model is one setting for the app, not part of a profile. A `chat` table left in a profile by 0.3 is read and ignored, and dropped the next time the profile is saved.
- A project's chat agent does not start the project: its profile stays changeable until the first task or lead.
- In a project on a profile, an agent the lead starts in its own terminal (`hm_new_session`) runs on one of the profile's coders: the one behind the CLI it named, else the one with the most free lanes. It used to be sent to the lead's own agent, whose single lane the lead is in, and never started.
- A brief reaches a lead that sits at its prompt at once, typed into its terminal (before, only a lead inside `hm_wait` got it promptly).
- A lead or a session on a profile's agent (`deep-lead`) is no longer watched by the screen monitor meant for CLIs without hooks, which could mark it as waiting for you after ten quiet seconds; approve and deny keys follow the CLI behind the agent id.
- Errors from the daemon reach the model through the MCP server with their reason (the SDK had been reducing them to "Error executing tool").
- The app keeps `worker.toml` in step with the profiles when it starts and every fifteen seconds (was thirty).
- A lead or a chat agent that is closed and reopened within a second or two stays open. The lane still closing the last run could close the window of the new one; a session's runs now follow each other, and each closes only its own window.
- A session whose command line is longer than tmux accepts (about 16 KB: a lead with a long brief, a chat agent whose project has a long plan) is started from a script that only its owner can read, instead of failing with `command too long`.
- A terminal is fitted to its tile again once its renderer and its font have loaded. It used to keep the column count of its first measurement, which left a strip at the right of the terminal unused.

### Removed
- The Swarm, Lead, Inbox, Hive, Tasks and Stats pages and the New goal dialog. What they did is in a project's workspace and on the Control tab; old addresses redirect.
- The single-letter keys of those pages (`g`, `y`, `d`, …) and the command palette. A plain key now always belongs to the terminal that has the focus; approvals and answers are the buttons on a tile's panel, or the agent's own prompt in its terminal.
- The headless advisor (`/advisor/*`, its conversation on the hub, the *Advisor* pane). The chat agent replaces it; plans, pauses and briefs are unchanged, and `HIVESWARM_ROLE=advisor` still gives an MCP client the chat role without the two project tools.

## [0.3.1] — 2026-10-09

### Fixed
- Two processes opening a brand-new database at the same moment (the daemon and the decide service on a first start, every CI run) could fail with "database is locked" or "duplicate column name": switching a fresh file to WAL is retried, and one process at a time migrates, under a lock file next to the database.
- After an engine upgrade the app kept showing the previous version's page until someone pressed reload (the browser, and the desktop window, were allowed to keep `index.html`). The app server now serves `index.html` with `Cache-Control: no-cache` (the hashed files under `assets/` stay cacheable for good), the page reloads itself once when the engine reports a version other than its own and otherwise offers a reload, and the desktop app clears the window's cache before loading the engine's page.

## [0.3.0] — 2026-10-09

Profiles: a named set of models for a project's swarm, fixed once the project starts. Upgrading: install the 0.3.0 wheel on the hub and let the desktop app upgrade the laptop; the database adds one column (`agents.profile`) by itself, `config.toml` and `worker.toml` need no change. What 0.2 called a profile (an `[agents.*]` table in worker.toml) is now called an agent table; the file format and the worker are unchanged, and the app server's `/api/local/profiles` paths still answer under their new name `/api/local/agents`.

### Added
- **Profiles** ([docs/profiles.md](docs/profiles.md)): `[profiles.<name>]` in the hub's `config.toml` names which model **leads** (the goal session), which one **chats** (the advisor) and which ones **code** the tasks, each coder with a lane count. The Agents page shows each profile as a card (lead and chat rows, a row per coder with its lanes and live state) with an editor; `hm profiles` lists them, `hm profiles --project` shows what a project runs on; `GET/POST/DELETE /profiles` is the API.
- **A project runs on one profile.** The New goal dialog has a *Profile* select (the profiles, *Any agent*, *New profile…*); the choice is saved on the project (`projects.<name>.profile`) and applied to a new project right after it is created. From the project's first task on the profile is fixed — the select locks and `POST /projects/<name>/settings` refuses a change — and only the **lane count of each coder** still changes, per project, from the ×n steppers in the dialog and in the new strip at the top of the Lead page (`projects.<name>.lanes`). The lead session starts on the profile's lead agent, the advisor runs with the chat role's model and effort, routing and `hm_advise` use the profile's coders as the roster, and the `hiveswarm-route` skill tells the lead to stay inside them.
- **Profiles write their own agent tables.** The app keeps the `worker.toml` of its machine in step with the profiled projects (`GET /profiles/wanted`, `POST /api/local/materialize`, and every thirty seconds): the lead as `<profile>-lead` with one lane per project on the profile, each coder as `<profile>-<key>` with the largest count any of those projects asks for, each table carrying the adapter settings of the machine's own table for that adapter and a `profile` marker; tables no project needs any more are removed. The worker applies the file live as before and reports `profile` when it registers; an agent a profile wrote shows it on its card and in the table, is read-only there, stays out of the roster chips, and takes work only from projects on that profile.

### Changed
- The table at the bottom of the Agents page is *Agents on &lt;host&gt;* (behind *show*), its rows are agent tables, and its endpoints are `/api/local/agents`.
- `GET /agents` carries `profile`; `hm_advise` carries `profile` and names it in its summary.

## [0.2.1] — 2026-10-01

One lane count per agent, hub lanes on the Agents page, and a model picker. Upgrading: install the 0.2.1 wheel on the hub and let the desktop app upgrade the laptop; the database adds one column (`agents.configured`) by itself. A lane count set from the app in 0.2.0 was a daemon-side override; `hm agents` shows it under `wanted`, and "back to worker.toml" on the card (or `hm agents --set <agent> auto`) clears it.

### Changed
- **One lane count.** The +/− on an agent's card and the lanes column of the profiles table are now the same number: `concurrency` in that agent's `worker.toml`, which the app edits in place when the file is on its machine and the worker applies within ~10 s. In 0.2.0 the card set a daemon-side override that silently won over the file (the two controls could disagree). The override still exists for workers on other machines and for `hm agents --set`, and is now shown as such ("set with hm agents --set; worker.toml says 2") with a link back; `GET /agents` carries `configured` (the file's value, reported by the worker) beside `desired_capacity` (the override), and `hm agents` has a `config` column. The Agents page subtitle and [docs/config.md](docs/config.md#lane-counts) say which is which.
- The **model** column of the profiles table is a dropdown: Claude Code, Codex and Gemini get a published list of aliases and ids, Cursor, Antigravity and OpenCode what their CLI lists (`--list-models` / `opencode models`, read at most every ten minutes), plus "custom…" for anything else and "default" for none. `GET /api/local/profiles` carries `adapters[].models` and `models_from`.
- The effort dropdown showed an empty box for "default"; it now says so.

### Added
- **Hub lanes on the Agents page.** `prime_agent` (a coding agent in a Docker container on the hub) and `local_direct` (a bare model behind `[inference]`) appear on `GET /agents`, `hm agents`, `hm_agents` and the Agents page like a worker's agents: a card with status (*up* when the container is running), host, model and what they can do, marked *hub lane*, and a read-only row in the profiles table. They are configured in the hub's `config.toml` only (`local: true`, `where` on the row), run one lane each, and `POST /agents/<id>/capacity` refuses them. The daemon notices `[workers.*]` changes without a restart, and a missing `docker` no longer errors.

## [0.2.0] — 2026-10-01

The app got a design system, every agent got a way of working, and the swarm got an advisor, profiles and memory. Upgrading: install the 0.2.0 wheel on the hub and let the desktop app upgrade the laptop; the database migrates itself (new columns and tables), existing `worker.toml` and `config.toml` need no change. The Craft ruleset is on by default (`[rulesets] default = "off"` turns it off); memory stays off until `[memory] backend` is set.

### Changed
- The web app has a design system ([DESIGN.md](DESIGN.md)) and was reworked to it: one accent colour for *needs you* and the primary action, green and red only for finished and failed, agents as neutral chips with a hue dot, no glows or coloured borders, a hairline grid, one type scale. The Lead chat reads as a document (speaker labels, GitHub-flavoured markdown, tool calls collapsed to one line), the Stats page has pass-rate and wall-time charts, and the composer has its send button inline. `docs/screenshots/before/` keeps four pages from before the rework.

### Added
- **Hiveswarm Craft** ([docs/craft.md](docs/craft.md)): a ruleset every coding agent works under, in every headless prompt and session and as a `hiveswarm-craft` skill for Claude Code lanes: understand first, a production-code ladder (adapted from Ponytail, MIT), tests required but not excess, and a Changed / Tested / Deferred handoff. The daemon reads the handoff back: Deferred lines fill a per-project ledger (`hm deferred`, `hm_deferred`, the Lead page); an attempt that changed code without touching or running a test is flagged `untested`, stays in the inbox, and is refused by `hm_merge` and the merge button until a reviewer retries it or acknowledges the risk. Attempts record their ruleset and lines changed; `hm stats` and the Stats page compare attempts with and without it. `[rulesets]` and per-project `ruleset` / `ruleset_intensity` (`standard` / `strict` / `off`); the daemon re-reads `config.toml` when it changes.
- **Memory** ([docs/memory.md](docs/memory.md)): `[memory] backend = "local"` (an FTS5 index in the daemon's database) or `"hindsight"` (a Hindsight server, one bank per project plus global). The daemon keeps one line per failed attempt (with the verifier's last lines) and per piece of work that landed; `hm_recall` / `hm_remember` for the lead and the advisor, `hm recall` / `hm remember` from the shell, `GET /memory/recall`. What matches the lead's goal goes into its prompt; what matches your message goes into the advisor's. Off by default.
- **The advisor** ([docs/advisor.md](docs/advisor.md)): a chat beside the lead on the Lead page. Claude Code run headless on a worker with the MCP server in a read-only *advisor* role (`HIVESWARM_ROLE=advisor`) plus `hm_plan` / `hm_plan_get` (the project's plan on file, shown on the Lead page), `hm_pause` / `hm_resume` (no new task starts and nothing merges while paused) and `hm_brief` (an update for the lead, returned by `hm_wait` and typed into an idle lead's terminal; undelivered briefs go into the next lead's prompt). It answers in the i-have-adhd style (MIT). The lead saves its plan with `hm_plan` and resumes after acting on a brief.
- **Agent profiles** ([docs/profiles.md](docs/profiles.md)): any number of `[agents.*]` tables per adapter, each with its own `model`, `effort` (`--effort` for Claude Code, `model_reasoning_effort` for Codex) and lanes. The worker applies changes to `worker.toml` within ~10 s without a restart (new profiles start, removed ones retire, model/effort/lanes update); the Agents page edits the file in place. `GET /agents` reports `provider`, `model` and `effort`; `hm_advise` scores profiles separately, borrows a new profile's history from its siblings, and counts lanes per provider.
- **Project rosters**: `projects.<name>.agents` limits a project's work to the listed agents or adapters; toggle chips in the New goal dialog edit it (`POST /projects/<name>/settings`, which also sets the ruleset).
- Live lane counts: the Agents page (+/− on each card) and `hm agents --set <agent> <n|auto>` change how many parallel lanes an agent runs while the worker runs — new lanes start claiming at once, surplus lanes exit after their current task; `0` pauses an agent; the setting survives worker restarts. `POST /agents/{id}/capacity`, `desired_capacity` and `provider` on `GET /agents`.

## [0.1.1] — 2026-09-27

### Fixed
- `hm up` on a laptop whose worker points at a remote hub started a second, empty daemon locally; it now starts only the worker and the app there (`hm up` prints which mode it is in). The desktop app inherits this.
- `hm init` overwrote an existing `worker.toml`; it now refuses and points at `hm up` or `hm migrate`.
- The desktop app found an older `hm` ahead of its own on PATH and failed or ran the wrong one; the engine's venv now always comes first, and `hm` is re-linked on every start.
- The desktop app ran engine commands through `wsl.exe --`, which let a second shell expand the script; it now uses `wsl.exe -e`.
- The desktop app used a non-interactive shell's PATH, missing agents installed through nvm, npm-global or `.bashrc`; it now captures the interactive shell's PATH (Windows directories under `/mnt` dropped).
- Engine install failed on WSL distros whose `python3` is older than 3.11 (Ubuntu 22.04); it now uses uv (installing it if needed), which fetches a suitable Python.
- A worker exited when the hub was unreachable at start-up; it now waits and retries registration, and `hm up` keeps the app running if the worker stops.
- Workers long-polling an older daemon that answers claims at once polled every second; they now fall back to `poll_seconds`.
- Release builds: the Linux `.deb` failed for lack of a package maintainer; the macOS `.dmg` failed because `dmg-license` (a macOS-only dependency) was missing from a lockfile generated on Linux; the Windows installer and portable `.exe` had the same file name. All three are fixed, CI now builds the desktop app on Windows, macOS and Linux on every push, and a release publishes the platforms that built even if one fails.

### Added
- `hm migrate`: copies a Hivemind laptop setup (`~/.config/hivemind`, the Claude token, the hub URL and token from the old services or shell) into `~/.hiveswarm`, keeps the old mirror and project-copy folders, and disables the old `hivemind-*` user services. The desktop app runs it automatically.
- The daemon diffs and merges task branches pushed as `hivemind/<id>` by workers from before the rename.
- `/api/local` reports `product` and `version`, so the desktop app can tell its own engine from an older one on the same port and replace it.

## [0.1.0] — 2026-09-26

First public release, renamed from the private project "Hivemind" (the name was taken on PyPI).

### Added
- **Hiveswarm Desktop** (`desktop/`): an Electron app for Windows, macOS and Linux that installs the engine on first run (into WSL2 on Windows, from the wheel bundled with the app), starts `hm up`, shows the swarm in its own window with a tray icon, and stops the swarm on quit. Releases are built by `.github/workflows/release.yml` on every `v*` tag; nothing is published to PyPI.
- Long-polled claims (`POST /claim` with `wait`): an idle worker lane makes ~3 requests a minute instead of one every few seconds; local copies sync once a minute and fetch only when the hub's branch moved; the app's event stream slows down on a quiet swarm and stops for hidden tabs.
- Connection log: every request to the daemon is recorded in `~/.hiveswarm/logs/net-*.jsonl`; outages are warned about in the worker log; `hm net` summarises traffic, errors and outages and `hm report` includes it.
- `hm init` / `hm up`: a single-machine setup in two commands; `~/.hiveswarm` as the default home; `~/.hiveswarm/env` for the URL and token.
- `openai` decide backend for any OpenAI-compatible endpoint; `decide.fallback`; `decide.posture` (`redacted` / `full` / `local`).
- `verify.mode = auto | docker | local` so acceptance commands run without Docker.
- Adapter plugin interface: `hiveswarm.adapters` entry-point group, `run_cli`/`task_prompt` helpers, optional `session_argv`; `examples/adapter-plugin`.
- Unclaimed assignments return to the queue after `daemon.claim_seconds`; workers unregister their agents on shutdown.
- `hook_port = 0` picks a free port, so several workers can share a machine.
- A pytest + Playwright suite driven by fake `claude`/`codex` binaries, and GitHub Actions CI (lint, tests on 3.11–3.13, web app build check, e2e, package smoke test).
- Documentation: quickstart, config reference, two-machine guide, lead/MCP/standing orders, architecture, adapters, release plan.

### Changed
- Package, CLI entry points, config paths and environment variables use the `hiveswarm` name; `HIVEMIND_*` variables and the old config locations still work.
- "Jev" is no longer a first-class name in the UI, CLI and MCP tool text: the classifier is "the decide model", one of four backends.
- `sessions.risk_gate` accepts `pattern` (default), `model`, `off`.
- The Claude sign-in token lives at `~/.hiveswarm/claude-token` (the old path is still read).

### Carried over from the private 0.8.x line
- Quota-aware routing with per-agent × task-type performance, probation and stall detection.
- Interactive sessions in tmux with Claude Code hooks, a screen monitor for other agents, a risk gate and an inbox.
- The lead agent with the `hiveswarm` MCP server (32 tools) and five skills.
- Standing orders with hook and typed reminders and audits.
- Project deletion with optional purge; local copies of every project on each worker.
- The web app (React, xterm.js) with Swarm, Lead, Inbox, Hive, Tasks, Stats and Agents pages, PWA install and a light theme.

[Unreleased]: https://github.com/iamab0b/hiveswarm/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/iamab0b/hiveswarm/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/iamab0b/hiveswarm/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/iamab0b/hiveswarm/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/iamab0b/hiveswarm/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/iamab0b/hiveswarm/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/iamab0b/hiveswarm/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/iamab0b/hiveswarm/releases/tag/v0.1.0
