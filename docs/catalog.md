# The catalog: specialists you can staff a project with

A **specialist** is a role card plus the skills it needs: a code reviewer, a test engineer, a planner, a security reviewer. It is not another model or another program. It is what one of your agents is told to be for one run, on whichever harness and model you already have.

Specialists come in **packs**. Five ship with Hiveswarm and you can import more. **Nothing is on by default**: a pack does nothing until you turn it on under Control → Catalog, and even then a specialist costs nothing until a run uses it, because its card and skills are loaded into that one run only.

![The catalog on the Control tab, with a pack open](screenshots/23-catalog.png)

## Turning a pack on, and choosing from it

Switching a pack on asks **which of its specialists** you want: all of them are ticked, untick the ones you do not need, or use *all* and *none*. Afterwards each specialist in an open pack has a switch of its own, and *choose* opens the same dialog again. Switching the last one off turns the pack off; turning a pack off and on again keeps your choice.

![Choosing which specialists of a pack are on](screenshots/24-catalog-choose.png)

A specialist that is off is not offered when work is started, is not a candidate in a staffing question, and cannot be named by a lead (`hm_specialists` lists only what is on).

Each specialist has a one-line **summary** in the list (click its name for the whole role card). The packs that ship carry summaries written for them; for an imported pack the summary is the first sentence of the card's description, or `summary = "…"` under `[specialists.<name>]` in its `pack.toml`.

## The packs that ship

| pack | what is in it | from |
|---|---|---|
| `core` | 12 specialists: planner, architect, code reviewer, silent-failure hunter, TDD guide, end-to-end runner, build-error resolver, refactor cleaner, code simplifier, performance optimizer, database reviewer, doc updater; 12 skills | [ECC](https://github.com/affaan-m/ECC) by Affaan Mustafa, MIT, copied unchanged |
| `languages` | 9 reviewers and build resolvers for Python, TypeScript, React, Go, Rust, Java and C++; 12 skills | ECC, MIT, copied unchanged |
| `security-review` | a security reviewer that reads code and configuration; 1 skill | ECC, MIT, copied unchanged |
| `security-testing` | mapper, scanner operator, finding verifier, reporter, retester: tests your own running system and files what it finds (see below) | written for Hiveswarm |
| `product-team` | product manager, architect, project manager, QA engineer: takes an idea to requirements, a design and issues in dependency order, then tests what gets built | written for Hiveswarm; the order of work follows the procedure [MetaGPT](https://github.com/FoundationAgents/MetaGPT) describes, with none of its code or prompts |

Each ECC pack carries ECC's license file and the revision it was copied from in its `pack.toml`; `scripts/build-catalog.py` rebuilds them from an ECC checkout. `hm catalog` lists the packs, `hm catalog list core` its specialists with what is on, `hm catalog on core` and `hm catalog off core` switch one, and `hm catalog on core --only planner,code-reviewer` turns on those two. In `config.toml` on the hub:

```toml
[catalog]
packs = ["core", "product-team"]

[catalog.only]
core = ["planner", "code-reviewer"]
```

A pack that has no line under `[catalog.only]` has all of its specialists on. `POST /catalog/packs/<name>` takes `{"enabled": true, "specialists": ["planner", "code-reviewer"]}`.

A pack can also set a [budget](budgets.md) for every run of its specialists, with `[budget]` in its `pack.toml`. `security-testing` ships with `turns = 40`.

## Using a specialist

- **You**: *Start work* on an issue has a specialist picker, and an issue can name the specialist its runs should use.
- **The lead**: `hm_specialists` lists what is on (optionally by kind of work), and `hm_add_tasks`, `hm_new_session` and `hm_delegate` take `specialist: "core/code-reviewer"`.

When the run is claimed, the worker writes the specialist's skills into `.hiveswarm/skills/` in the run's worktree (excluded from git, so they never reach a branch) and puts the role card at the top of what the agent is asked. The tile of a session that works as a specialist shows its name. Each card suggests a harness and a model; they are suggestions, and the run uses the agent it was routed to.

## The staffing question

A lead that needs a kind of work none of its agents is suited to asks instead of guessing: `hm_staffing(project, role, need)`. You get it in the inbox with the candidates: the specialists for that kind of work, the project's agents, or nobody. Your answer goes to the lead as a brief, so a waiting lead hears it at once.

*Remember for this project* stores the answer, and the next time the lead asks for that kind of work in that project it gets the same answer without asking you:

```toml
[projects.orbit.staffing]
review = "specialist:core/code-reviewer"
security = "none"
```

A project's settings (Control → Projects → settings) list what is remembered and let you forget a choice.

## Importing a pack

*Import* on the Catalog section takes a folder on the hub or a git URL (`POST /catalog/import`). The source needs an `agents/` folder of role cards (one `*.md` per specialist, with a `description` in its front matter); `skills/<name>/SKILL.md` and a `pack.toml` are optional. The pack is copied into `catalog/<name>` under the hub's Hiveswarm home (`$HIVESWARM_HOME`, by default `~/.hiveswarm`) and starts turned off. Read what you import: a role card is text that goes into your agents' prompts.

An imported pack can be removed again; the packs that ship cannot, only turned off.

## Security testing

The `security-testing` pack is for testing **your own running system** for weaknesses and writing down what it finds. It detects and documents. It does not exploit.

What Hiveswarm enforces, whatever a prompt says:

1. **Targets are declared per project, and only on your own network.** A project's settings take the targets: `localhost`, loopback and private addresses (`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `::1`, `fc00::/7`), a network of those no larger than a /16, each with an optional port. Public addresses, link-local addresses and host names other than `localhost` are refused. With no targets, no security-testing run starts.
2. **Only you start a run.** An agent, the lead included, can propose one on an issue; the proposal waits in your inbox and on the issue until you approve it there. Nothing starts before that.
3. **Actions ask you.** The run is always a session in its own terminal, never a headless task, and it is in `ask` mode: nothing is approved for you, not even what the risk gate would call low. It runs on Claude Code, Codex or an ACP agent, the harnesses that ask before they act. What counts as an action is the harness's own rule: reading a file, and on some harnesses a short list of read-only commands such as `ls` and `cat`, runs without asking.
4. **Commands that name another host are refused.** The hub looks for the hosts an action names (addresses, URL hosts, plain host names) and denies it when one is outside the declared targets: on Claude Code before every shell command and web request, through a hook; on Codex and ACP agents when the action asks for permission. This is a backstop that reads names in a command line; it is not a network sandbox, and a command that reaches another host without naming it would pass it. The approval in point 3 is the control; read what you approve.

What the role cards and the pack's `rules-of-engagement` skill tell the agents:

- the scanners to use and the settings to use them in: `nmap` service detection with safe scripts, `nuclei` without its intrusive, fuzzing, brute-force and denial-of-service templates, `nikto`, `testssl.sh` or `sslyze`, the ZAP passive baseline, and for the repository `semgrep`, `gitleaks`, `pip-audit`, `npm audit`, `osv-scanner`, `trivy`;
- what is out of bounds: exploitation, reading or downloading exposed data, credential guessing, denial of service, writing to the target, persistence, pivoting, custom exploit code. `sqlmap`, exploitation frameworks, password crackers and stress tools are not used;
- that a finding counts only with evidence: the exact command, the lines that show the condition (secrets redacted), seen twice. The verifier rejects one without it; the reporter files each as an issue; the retester re-runs the same command after a fix.

The scanners are not installed by Hiveswarm. Install the ones you want on the worker machine; the agents use what they find.

Only the pack that ships can be a security-testing pack: an imported pack is never treated as one, so importing cannot widen what these rules allow.

```toml
[projects.orbit.security]
targets = ["127.0.0.1:8000", "10.0.0.12"]
```

## Not built

- A connector to ARTEX. The pack above is Hiveswarm's own and deliberately smaller in what it does.
- MetaGPT itself is not embedded. Its procedure is the `product-team` pack; to run MetaGPT as it is, declare it as a harness ([connections.md](connections.md#a-command-line-kind--cli)).
