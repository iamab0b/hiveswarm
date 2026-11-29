# The app: terminals, Work and the Control tab

The app has three tabs. **Terminals** is the app: real terminals, one workspace at a time. **Work** is the tracker the agents work from ([work.md](work.md)). **Control** is everything else.

![The app on launch: one terminal, a fresh chat agent](screenshots/01-home-chat.png)

## Home

The window opens on one terminal: a fresh [chat agent](chat.md). No project is needed to talk to it. Paste a brief and it starts a project; the window follows it into that project's workspace.

![The chat agent started a project: the same terminal, with the lead beside it](screenshots/02-project-started.png)

## A project's workspace

One per project. From left to right:

- the **chat agent**, your interface to the lead and to the project's progress;
- the **lead**, which plans, spawns the agents, reviews and merges;
- a tile for **every agent the lead spawned**. Each new agent splits the space again.

![A project's workspace: chat agent, lead, and the agents it spawned](screenshots/03-workspace.png)

The splits are weighted, not equal. The chat agent and the lead share most of the window. An agent in its own terminal gets a full tile, headless work a small one that streams its output. A tile that needs you (an approval, a question, a flag, a [budget](budgets.md) it has reached) grows and says so in its title line; that panel is the only accent-coloured thing in the workspace. Everything stays viewable:

| | |
|---|---|
| a terminal tile too small to work in | a live miniature of the agent's screen at its real size, scaled down; it never resizes the agent's own terminal |
| more than about eight tiles | the agents' column becomes two, and the quietest headless tiles shrink to their title line |
| a finished agent or task | leaves the tiles and becomes a chip in the strip at the bottom; the chip opens its record (events, diff, merge or retry) |
| an agent on another machine, or a hub lane | a tile with its output as a stream; real terminals exist for agents on the machine the app runs on |

![Many agents: two columns, miniatures, title lines, and the strip of finished work](screenshots/06-many-agents.png)

Drag a divider to resize; the size you dragged is kept for that project (double-click a divider to give it back). Double-click a title line, or press <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Z</kbd>, to zoom a tile to the whole workspace and back.

## The sidebar, shells and find

![The sidebar, a shell tile and find in a terminal](screenshots/12-sidebar-shell-find.png)

- **The sidebar** is hidden when the window opens, so the app still opens on one terminal. <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd> shows and hides it. It lists Home and every project with what it is doing and whether it needs you, and the pages of the Work tab with their counts. On the Work tab it is shown unless you hide it; each tab remembers its own.
- **A shell** of your own opens as a tile with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>: your login shell in the project's local copy (your home directory at Home). No agent runs in it and nothing in it is watched or verified. Up to eight per workspace; the tile's × or `exit` closes one.
- **Find** in the focused terminal with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>F</kbd>: matches on screen are highlighted as you type (<kbd>Enter</kbd> and <kbd>Shift</kbd>+<kbd>Enter</kbd> step through them), and the lines of the terminal's history that match are listed under the field, from the last 3000 lines tmux kept. <kbd>Esc</kbd> closes it and gives the keyboard back to the terminal.
- **Jump to what needs you** with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>U</kbd>: the newest tile that waits for an approval or an answer, in whichever workspace it is.

Each tile's title line has three buttons: zoom, details, stop. *Details* opens the agent's record over the workspace: what it was asked, its attempts, its events, its diff, its standing orders, and the actions on it (finish, continue on another agent, merge, retry).

![The record of a finished task, opened from its chip](screenshots/05-details.png)

## Keys

A workspace is switched with a key, from the sidebar or from the Control tab's project list. Every combination is <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+something, so no key an agent's terminal needs is taken; every other key goes to the terminal that has the focus.

| key | does |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>H</kbd> | the Home chat |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>1</kbd> … <kbd>9</kbd> | a project's workspace, numbered as on the Control tab |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>←</kbd> <kbd>→</kbd> <kbd>↑</kbd> <kbd>↓</kbd> | move focus to the tile on that side |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Z</kbd> | zoom the focused tile, and back |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>D</kbd> | details of the focused tile |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>U</kbd> | jump to the newest tile that needs you |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>F</kbd> | find in the focused terminal |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> | open a shell as a tile |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd> | show or hide the sidebar |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>K</kbd> | the command menu: go anywhere, open an issue, create one (<kbd>Ctrl</kbd>+<kbd>K</kbd> outside a terminal) |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>O</kbd> | the Work tab, and back |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd> | the Control tab, and back |
| <kbd>Shift</kbd>+<kbd>Esc</kbd> | leave a terminal without sending it a key |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>C</kbd>, right-click | copy the selection, paste |

The header says which workspace you are in and, when an agent in another one is waiting for you, which one and its key. <kbd>?</kbd> outside a terminal lists the keys. The Work tab has plain keys of its own (<kbd>C</kbd> to create, <kbd>J</kbd>/<kbd>K</kbd>, <kbd>Space</kbd> to peek, <kbd>G</kbd> chords), which act only there and never in a terminal; [work.md](work.md#the-work-tab) lists them.

The chat agent has the keyboard when a workspace opens. Once you type or click anywhere in it, a tile that appears later never takes the keyboard from you. To answer an agent without the mouse, move focus to its tile and answer in its terminal; a miniature becomes the real terminal when you zoom it.

In the desktop app there is no menu on Windows and Linux, so <kbd>Ctrl</kbd>+<kbd>W</kbd>, <kbd>Ctrl</kbd>+<kbd>R</kbd> and the rest reach the terminal; <kbd>F5</kbd> reloads the page and <kbd>F12</kbd> opens the developer tools.

## The Control tab

![The Control tab](screenshots/07-control.png)

- **Projects.** Every project with its key, its profile, what it is doing and whether anything in it needs you. *open* goes to its workspace. *settings* holds the rest of a project: its [profile](profiles.md) and lane counts (or its roster when it has no profile), its [ruleset](craft.md), the plan on file, its standing orders, who it remembers for which kind of work and its security-testing targets ([catalog.md](catalog.md)), the [budget](budgets.md) of each of its runs, the deferred ledger, where its files are, and removing it. *new project* makes an empty one and opens its workspace.
- **Connections.** The agent CLIs on this machine, whether each is signed in, the command that fixes it when it is not, and how many lanes share that sign-in; hub lanes (a local model); and below them the API endpoints and the harnesses you declared ([connections.md](connections.md)).
- **Profiles.** The chat agent's harness and model, and the profiles: which agent definition leads a project and which ones code its tasks, with lanes per coder. *more* on a row opens the rest of a definition (endpoint, context length, permission mode, timeout, flags, environment). One profile can be the default.
- **Catalog.** The packs of specialists, which are on, and importing one ([catalog.md](catalog.md)).
- **Agents.** Every agent a worker registered, with its lanes, and this machine's `worker.toml` as a table you can edit.
- **Activity.** Pass rate and timings per agent, the feed of how the agents coordinate, and the history of every task with a filter.

## What changed from 0.3

The Swarm, Lead, Inbox, Hive, Tasks and Stats pages are gone, and so is the New goal dialog. What they did is here: the lead and the sessions are tiles; the inbox is the panel on the tile that needs you (and the header line for other workspaces); the lead's and advisor's chat is the chat agent's terminal; the hive feed, the task list and the stats are the Activity section of the Control tab. Old addresses redirect.
