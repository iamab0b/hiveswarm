# Work: the tracker

Hiveswarm keeps its own issue tracker on the hub. It is built for agents first: the lead plans into it, coders pick up from it and file what they find, and every run is recorded on the issue it worked on. The **Work** tab is where you read and steer the same thing: an inbox, a triage queue, lists and boards, goals, waves and pages.

Nothing is installed and nothing leaves the hub: the tracker is tables in the daemon's database, and the first start after the upgrade creates them.

![The issues of a project as a list](screenshots/14-work-issues.png)

## The pieces

| | |
|---|---|
| **Project** | a Hiveswarm project is the team: its issues share a key prefix taken from its name (`orbit` → `ORB-12`; set `projects.<name>.prefix` before the first issue to choose it) |
| **Issue** | a title, a description, optionally an acceptance command. It has a status, a priority, labels, an estimate, an owner (you), a **delegate** (the agent or specialist that should do it), a parent, relations (blocks, blocked by, related, duplicate of), a goal and milestone, a wave |
| **Run** | a task or a terminal session that worked on the issue. An issue shows its runs with agent, state, branch and diff size; a run opens its record or its terminal |
| **Goal** | a larger outcome with milestones, a target date, a health (`on track`, `at risk`, `off track`) and dated updates. Its progress is its issues, drawn as a graph over time |
| **Wave** | a time box (a week by default). Closing a wave records what it finished and moves the rest to the next one |
| **Page** | a document of the project (a spec, a decision, notes), optionally attached to a goal. Agents read and write pages |
| **Mail** | short messages between you, the chat agent, a lead (`lead:<project>`) and an agent at work (`run:<id>`), optionally about an issue |
| **View** | a saved filter. A subscribed view puts an item in your inbox when a new issue matches it |

Statuses: `triage`, `backlog`, `todo`, `in progress`, `in review`, `done`, `canceled`, `duplicate`. Priorities: urgent, high, medium, low, none.

## Issues follow their runs

You rarely move an agent's issue by hand:

| what happens | the issue becomes |
|---|---|
| a run starts | in progress |
| the run finishes and its check passes; the branch waits | in review, and it shows under **Reviews** |
| the branch is merged | done |
| the run fails or is stopped, and no other run is in flight | todo, with a note and an inbox item |

A status you set yourself stays until a run next changes state. A task or session started without naming an issue (from `hm add`, by a lead that plans the old way) gets an issue made from its own text, so everything the swarm does is in one place.

### What a finished issue leaves behind

When an issue becomes *done*, the hub writes a **recap** of it: who did it and in how many runs, the *Changed*, *Tested* and *Deferred* lines of the run's handoff, the acceptance command, and the last comments. It is put together from what the hub already holds; no model is asked. The recap

- shows on the issue as *What it came to*, and `hm_issue` returns it;
- is stored in the project's [memory](memory.md) when memory is on, so a later plan recalls what was done without reading the history;
- is added to the brief of every issue that was blocked by this one, under *Finished before this, which it builds on*.

## Where issues come from

- **You**: <kbd>C</kbd> anywhere on the Work tab, or the command menu. Yours go to the backlog.
- **The chat agent**, when you ask it to note something. Backlog too.
- **The lead**: it plans a goal into issues (`hm_issue_create`, with `blocked_by` for order), then dispatches them (`hm_delegate`, or `hm_add_tasks` with `issue`). A lead's issues are `todo`.
- **Agents at work**: a coder that finds something outside its task files it instead of fixing it (`hm_issue_create`). Those land in **Triage**, as does every item on the [deferred ledger](craft.md).

## Triage

New work from agents waits in a project's Triage queue until someone says what it is.

![Triage: what agents filed, each with a suggestion, and accept, decline, duplicate and snooze](screenshots/16-work-triage.png)

<kbd>1</kbd> accepts into the backlog, <kbd>2</kbd> declines (it asks for a reason, which may be empty), <kbd>3</kbd> marks a duplicate of the issue you name, <kbd>H</kbd> snoozes until tomorrow. **Triage rules** (at the bottom of the Triage page, `POST /projects/<name>/triage_rules`) deal with the routine cases by themselves: a rule matches on a word in the text, a label, a source or who filed it, and accepts (with a status, priority, labels, goal or delegate) or declines. The lead and the chat agent can triage (`hm_triage`) when you tell them to; by default it is yours.

### The first pass

Every issue that lands in triage gets a **suggestion** before you look at it: *accept as high, label bug*, *decline*, or *duplicate of ORB-7*, with one line of why. It shows under the issue's title, and <kbd>Y</kbd> (or the *As suggested* button) carries it out. <kbd>1</kbd>, <kbd>2</kbd> and <kbd>3</kbd> still do what you say instead.

Two things make it:

- **The hub**, at once, from the issue's wording alone: an open issue with nearly the same words makes it a duplicate, words such as *crash* or *secret* raise the priority, and a few labels (`bug`, `tests`, `docs`, `security`, `performance`, `chore`) follow from what the text says. It reads *a first look suggests …*. It is a keyword match, so read it as a hint.
- **The project's lead**, when one is running. A few seconds after new items arrive it gets one brief that lists them and asks for a first pass before it goes back to what it was doing. It reads each issue and what is already open, then calls `hm_triage_suggest`; its suggestion replaces the hub's and carries its name. The chat agent has the same tool.

How far the pass goes is a project's choice, in the select at the top of its Triage page:

| `first_pass` | |
|---|---|
| `suggest` (default) | suggestions only; nothing leaves triage without you |
| `decide` | what the lead suggests is carried out at once. The hub's own first look still only suggests |
| `off` | no suggestions, and the lead is not asked |

```toml
[projects.orbit.triage]
first_pass = "decide"
```

`POST /issues/<key>/suggest`, `POST /issues/<key>/suggestion/apply`, `GET/POST /projects/<name>/triage_pass`.

## Giving an issue to an agent

On an issue, *Start work* takes an agent (or leaves it to the router), optionally a [specialist](catalog.md), and whether it runs headless or in its own terminal. The run's brief is the issue: its title, description and acceptance command, the issue it is part of, and the last few comments. An issue that is blocked, in triage or closed does not start; neither does one that already has a run in flight.

Agents choose for themselves with `hm_ready` (accepted, not blocked, not claimed, most urgent first) and `hm_claim`, which is atomic, so two agents that ask at once do not both get the issue. A claim ends when the issue is closed or goes back to todo, or with `hm_release`.

## The Work tab

<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>O</kbd> opens it and goes back to the terminals. Its sidebar (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd>) has:

- **Inbox**: what needs you or changed. An agent waiting on an approval or a question, a run ready for review, a failed run, something new in triage, comments and mail to you, a goal update, a closed wave, a match in a subscribed view. An item about an agent's terminal opens that terminal. Items resolve by themselves when the thing they point at is dealt with; <kbd>E</kbd> archives, <kbd>U</kbd> marks unread, <kbd>H</kbd> snoozes.
- **My issues**: yours in the order to look at them: waiting for your review, in progress, next (the active wave first, then by priority), blocked, backlog.
- **Reviews**: runs that passed their check and wait for a yes. Read the diff, merge, or send back with a note: the same run starts again with your note added to what it was asked. A run flagged `untested` says so and needs the acknowledgement [Craft](craft.md) asks for. The diff reads *unified* (one column) or *split* (before on the left, after on the right); the switch above it is remembered and applies to every diff in the app.

![A review with the diff split](screenshots/26-split-diff.png)

- per project: **Triage**, **Issues** (a list or a board, grouped by status, priority, delegate, goal or label, with filters and saved views), **Goals**, **Waves**, **Pages**.

![An issue: description, relations, runs, activity](screenshots/17-work-issue.png)

A goal's page has a **progress graph**: how many issues count towards the goal (its scope), how many are in progress or in review, and how many are done, from the goal's first issue to today. It is rebuilt from the issues' own history, so it steps at the moment something changed and shows scope that was added or cut along the way; issues in triage, canceled ones and duplicates do not count. With a target date, a dashed line shows the pace that would finish the current scope on that day. Hover for the numbers at a point. `GET /goals/<id>/progress` returns the points.

![A goal with its progress graph](screenshots/19-work-goal.png)

| key | does |
|---|---|
| <kbd>C</kbd> | create an issue |
| <kbd>Ctrl</kbd>+<kbd>K</kbd> | the command menu: go anywhere, find an issue, a goal or a page, create (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>K</kbd> from inside a terminal) |
| <kbd>/</kbd> | filter the list |
| <kbd>J</kbd> <kbd>K</kbd> or <kbd>↓</kbd> <kbd>↑</kbd> | move down and up |
| <kbd>Enter</kbd> | open the selected issue |
| <kbd>Space</kbd> | peek at it beside the list |
| <kbd>Esc</kbd> | close the peek, or go back |
| <kbd>S</kbd> <kbd>P</kbd> <kbd>A</kbd> | status, priority, delegate of the selected issue |
| <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> <kbd>H</kbd> <kbd>Y</kbd> | in Triage: accept, decline, duplicate, snooze, do as suggested |
| <kbd>G</kbd> then <kbd>I</kbd> <kbd>M</kbd> <kbd>R</kbd> <kbd>A</kbd> | Inbox, My issues, Reviews, All issues |
| <kbd>G</kbd> then <kbd>T</kbd> <kbd>B</kbd> <kbd>G</kbd> <kbd>W</kbd> <kbd>D</kbd> | Triage, Issues, Goals, Waves, Pages of the current project |

These are plain keys, so they act only on the Work tab and only while you are not typing in a field. In a terminal every plain key still belongs to the terminal.

## What agents use

The `hiveswarm` MCP server carries the tracker. Every coder gets the server in a **worker role** (17 of its 72 tools) for the length of its run, signed with its own agent id; the lead has all of them, and the chat agent all but dispatch (`hm_delegate`, `hm_add_tasks`) and merging.

| | tools |
|---|---|
| read | `hm_issues`, `hm_issue`, `hm_ready`, `hm_goals`, `hm_goal`, `hm_waves`, `hm_pages`, `hm_page`; for the lead and the chat agent also `hm_triage_list` and `hm_reviews` |
| issues and pages | `hm_issue_create`, `hm_issue_update`, `hm_comment`, `hm_link`, `hm_claim`, `hm_release`, `hm_page_write` |
| dispatch (lead) | `hm_delegate` (start a run of an issue), `hm_add_tasks` with `issue` |
| plan and triage (lead, chat agent) | `hm_goal_create`, `hm_goal_update`, `hm_goal_post`, `hm_wave_create`, `hm_triage`, `hm_triage_suggest` |
| mail | `hm_mail`, `hm_mail_read`; a lead also gets new mail from `hm_wait` |

A worker cannot dispatch, merge, triage or change goals, and what it files goes to triage whatever status it asks for.

From a shell: `hm issues <project>` lists the open ones (`--triage`, `--status`, `--all`), `hm issues ORB-12` prints one.

## API

All on the daemon, behind the same token: `/issues` (`GET` with filters, `POST`), `/issues/<key>` (`GET`, `PATCH`, `DELETE`) and under it `/comment`, `/link`, `/claim`, `/release`, `/triage`, `/subscribe`, `/start`; `/issues/ready`, `/issues/focus`, `/issues/activity`; `/goals` (and `/goals/<id>/progress`), `/waves`, `/pages`, `/mail`, `/notifications`, `/views`, `/reviews`, `/projects/<name>/triage_rules`, `/projects/<name>/triage_pass`; `/work/counts`, `/work/search`.

## What it is not

It is one person's tracker for a swarm, not a team product. There are no other human users, assignees or permissions; no customers, SLAs, initiatives or timelines; no attachments; and no sync with Linear, Plane, Jira or GitHub Issues. Removing a project removes its issues, goals, waves and pages.
