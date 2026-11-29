# Connections: any harness, any API

Three things decide what an agent in Hiveswarm actually is:

- a **harness**: the program that drives the model (Claude Code, Codex, an ACP agent, a command line of your own);
- an **API endpoint**: where that harness sends its model calls, when it is not the vendor's default;
- an **agent definition**: one harness with a model, an effort, optionally an endpoint and a few more settings.

The chat agent, a project's lead and each of its coders are all agent definitions with the same fields. The Control tab's **Connections** section holds the sign-ins, the endpoints and the harnesses; **Profiles** holds the definitions.

![Connections on the Control tab: sign-ins, API endpoints, harnesses](screenshots/22-connections.png)

## API endpoints

An endpoint is a named address that speaks the OpenAI or the Anthropic wire format. It lives in the hub's `config.toml`:

```toml
[endpoints.openrouter]
format = "openai"
base_url = "https://openrouter.ai/api/v1"
key_env = "OPENROUTER_API_KEY"

[endpoints.openrouter.models]
"qwen/qwen3-coder" = 262144
"deepseek/deepseek-chat" = 64000

[endpoints.spark]
format = "openai"
base_url = "http://spark-c686:8080/v1"
```

| key | | |
|---|---|---|
| `format` | `openai` | `openai` or `anthropic`: the wire format the endpoint speaks |
| `base_url` | required | an `http(s)` address |
| `key_env` | none | the **name** of the environment variable that holds the key, on the machine that runs the harness. The key itself is never written to a config file or sent to the hub; put it in `~/.hiveswarm/env` on the worker machine. A local server needs none |
| `models` | none | model id = context length in tokens. The model list fills the model picker of a definition that uses the endpoint, and the context length feeds routing (below) |
| `note` | none | shown in the app |

*Add endpoint* on the Control tab writes the same table and can probe the address first (it asks the endpoint for its model list from the machine the app runs on). `GET/POST /endpoints` and `DELETE /endpoints/<name>` are the API; an endpoint a profile or the chat agent uses cannot be deleted. `hm connections` lists them.

How a harness is pointed at an endpoint:

| harness | endpoint format | what Hiveswarm does |
|---|---|---|
| Claude Code | `anthropic` | sets `ANTHROPIC_BASE_URL` and, when `key_env` is set, `ANTHROPIC_AUTH_TOKEN` |
| Codex | `openai` | passes a `model_providers` override (`-c model_provider=…`, base URL and the key's variable name) |
| any other CLI, a declared harness, an ACP agent | `openai` | sets `OPENAI_BASE_URL`, `OPENAI_API_BASE` and `OPENAI_API_KEY` |
| | `anthropic` | sets `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` |
| a declared `cli` harness | either | can also place `{base_url}`, `{api_key}` or `{key_env}` anywhere in its command line or `env` |

Whether a given harness works well with a given model behind a given endpoint is between the two of them. Hiveswarm passes the address and the key and reports what the harness says.

## Harnesses

Six harnesses are built in: `claude_code`, `codex`, `cursor`, `gemini`, `antigravity`, `opencode`. A Python package can add one as a plugin ([adapters.md](adapters.md)). Two more kinds need no code at all; they are declared in the hub's `config.toml`, and the app copies them into the `worker.toml` of the machine it runs on (marked `managed = true`). A worker on another machine takes them from its own `worker.toml`.

### A command line (`kind = "cli"`)

```toml
[harnesses.aider]
binary = "aider"
headless = ["aider", "--yes-always", "--no-auto-commits", "--model", "{model}", "--message", "{prompt}"]
interactive = ["aider", "--no-auto-commits", "--model", "{model}"]
models = ["sonnet", "gpt-5.5"]
```

| key | | |
|---|---|---|
| `headless` | | the command for one task that runs to completion in a worktree and exits. Without it the harness only runs in terminals |
| `interactive` | | the command for a terminal tile. Without it the harness only takes headless tasks. A prompt is appended as the last argument unless the template places `{prompt}` |
| `binary` | first word of the command | what must be on `PATH` for the harness to count as installed |
| `prompt` | `arg` | `stdin` writes the prompt to the process's standard input instead |
| `models`, `efforts` | none | choices offered in the app |
| `env` | none | environment variables for the process; values may use the placeholders |
| `capabilities` | `tools`, `agent_loop` | what the router may assume ([adapters.md](adapters.md)) |

Placeholders, replaced in every element: `{prompt}`, `{model}`, `{effort}`, `{mode}` (the permission mode), `{cwd}`, `{base_url}`, `{key_env}`, `{api_key}`, `{context}`. An element whose placeholder has no value is dropped together with the flag in front of it, so `"--model", "{model}"` disappears when the definition names no model.

A harness like this works in its worktree and must leave committing to Hiveswarm. In a terminal it is watched by the screen monitor (the same one Cursor and Gemini use), which spots a prompt that waits for you; it has no hooks, so approvals are whatever the CLI itself asks on screen.

A multi-agent framework with a command line fits the same shape. MetaGPT, as one example (check `metagpt --help` for the flags of your version):

```toml
[harnesses.metagpt]
binary = "metagpt"
headless = ["metagpt", "{prompt}", "--project-path", "{cwd}", "--inc"]
```

### An Agent Client Protocol agent (`kind = "acp"`)

```toml
[harnesses.goose]
kind = "acp"
command = ["goose", "acp"]

[harnesses.gemini_acp]
kind = "acp"
command = ["gemini", "--experimental-acp"]
```

[ACP](https://agentclientprotocol.com) is JSON-RPC over the agent's standard input and output; Hiveswarm is the client. An ACP harness:

- runs headless tasks: one session per task, the agent's messages, tool calls and results streamed into the task's log;
- gets a **terminal tile** like any CLI. The tile runs Hiveswarm's ACP console: you type a line, the agent's answer and tool calls print, and it reports the same events Claude Code's hooks do, so approvals show as the panel on the tile and standing orders are re-sent between turns;
- answers permission requests through the hub's risk gate in `auto` mode, asks you in `ask` mode, and allows everything in `bypass`;
- reads and writes files only inside its session's directory when it goes through the client (`fs/read_text_file`, `fs/write_text_file`);
- gets the `hiveswarm` MCP server passed in `session/new`, so it can lead a project or be the chat agent;
- takes the definition's `model`, `effort` and permission mode through the agent's own session config options when it offers them, and resumes a conversation with `session/load` when it supports that.

Hiveswarm runs a harness; it does not install one. Install the agent yourself on the machine whose worker should run it; until its binary is on that machine's `PATH` the Connections section shows it as *not installed here* and its lanes do not start.

`GET/POST /harnesses`, `DELETE /harnesses/<name>` are the API. A harness a profile or the chat agent uses cannot be deleted; one whose table does not validate is listed with the reason and cannot be chosen.

## Agent definitions

A profile's `lead`, each of its `coders` and `[chat]` take the same fields:

```toml
[profiles.mixed.coders.codex-qwen-qwen3-coder-openrouter]
adapter = "codex"
model = "qwen/qwen3-coder"
endpoint = "openrouter"
context = 262144
timeout = 2400
permission_mode = "auto"
flags = ["--skip-git-repo-check"]
count = 2

[profiles.mixed.coders.codex-qwen-qwen3-coder-openrouter.env]
RUST_LOG = "warn"
```

| field | |
|---|---|
| `adapter` | the harness: built in, a plugin, or declared |
| `model`, `effort` | passed to the harness. Effort only where the harness has one |
| `endpoint` | an `[endpoints.*]` name |
| `context` | the model's context length in tokens. Taken from the endpoint's model list when it has one and this is unset |
| `permission_mode` | the default for its sessions in a terminal: `auto` (the hub's risk gate decides what asks you), `ask` (every action asks you), `acceptEdits`, `bypass`. A mode asked for with one session wins |
| `timeout` | seconds per headless attempt |
| `flags` | extra command-line arguments, appended |
| `env` | extra environment variables for the process |
| `mcp_servers` | extra MCP servers (`command`, `args`, `env`) for harnesses that take them: Claude Code, Codex in a terminal, and ACP agents |

In the editor these sit behind *more* on each role's row, so a definition that only needs a harness, a model and an effort stays three pickers. A coder's key, and therefore its agent id, includes the endpoint (`mixed-codex-qwen-qwen3-coder-openrouter`).

### The chat agent on another harness

The chat agent can run on Claude Code, Codex or an ACP harness; the harness picker is next to its model on the Control tab (`[chat] adapter`). On Claude Code and on ACP agents that support `session/load` a project's chat agent reopens with its conversation. On Codex it reopens as a new conversation.

### Routing by context length

An agent whose definition states a context length is not given a task that cannot fit: the router estimates the tokens of the task's prompt (its text at about 3.5 characters a token, plus a reserve for the work) and leaves out agents below that, saying so in the task's log. An agent that states no context length is assumed to be large enough. If no agent states enough, the largest one gets the task and the log says that too. A hub lane takes `context` under `[workers.<name>]`.

## Shells

<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> opens a plain shell as a tile in the current workspace: your login shell in the project's local copy (or your home directory at Home), on the worker of the machine the app runs on. It is yours: nothing in it is watched, gated or verified, it has no branch, and it takes no lane from a coder (it runs beside the chat agents). A workspace holds up to eight. Close one with the tile's ×, or exit the shell.

## What is tested

The suite exercises endpoints, a declared command-line harness and an ACP agent (headless, in a terminal, as the lead and as the chat agent) against stand-ins that speak the same protocols, the way it does for Claude Code and Codex. No third-party harness or hosted endpoint is part of the suite, so the first run with a real one is yours: try it on a small task and read the task's log.
