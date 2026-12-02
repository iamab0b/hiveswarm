# Hiveswarm Desktop

The desktop app is Hiveswarm in its own window. It starts the engine for you, keeps it running while the app is open (or sits in the tray), and stops it when you quit. There is nothing to type and no browser tab to keep open. The window opens on one terminal, a fresh chat agent; [terminals.md](terminals.md) describes what you see from there.

The window is a terminal first, so on Windows and Linux it has no menu: <kbd>Ctrl</kbd>+<kbd>W</kbd>, <kbd>Ctrl</kbd>+<kbd>R</kbd> and every other key reach the agent you are typing to. <kbd>F5</kbd> reloads the page and <kbd>F12</kbd> opens the developer tools.

## Install

Download from the [Releases page](https://github.com/iamab0b/hiveswarm/releases):

| platform | file | notes |
|---|---|---|
| Windows 10/11 | `Hiveswarm-Setup-<version>-win-x64.exe` | the installer; `Hiveswarm-<version>-win-x64-portable.exe` runs without installing. The engine runs inside WSL2. Unsigned: SmartScreen → More info → Run anyway |
| macOS | `Hiveswarm-<version>-mac-arm64.dmg` (Apple silicon) / `-mac-x64.dmg` (Intel) | not notarized by Apple, so macOS asks before the first start: see [macOS](#macos) |
| Linux | `Hiveswarm-<version>-linux-x86_64.AppImage` or `.deb` | `chmod +x` the AppImage |

Inside the environment where the engine runs (your WSL2 distro on Windows, the machine itself elsewhere) you need Python 3.11+ with `venv`, git and tmux, and the agent CLIs you want to use, signed in. In WSL2 and on Linux:

```bash
sudo apt update && sudo apt install -y python3 python3-venv git tmux
```

On a Mac the two commands are different; they are in the next section.

## macOS

Supported from 0.5.1, on Apple silicon and Intel. The engine runs on the Mac itself; there is nothing like WSL in between.

**1. What the engine needs.** In Terminal:

```bash
xcode-select --install
```

That installs Apple's command line tools, which is where `git` comes from. Then install [Homebrew](https://brew.sh) if you do not have it, and:

```bash
brew install tmux
```

Python does not have to be there: when the Mac has no Python 3.11 or newer, the app installs [uv](https://docs.astral.sh/uv/), which brings one for the engine alone.

**2. The agent CLIs**, signed in, the same as anywhere. For Claude Code and Codex:

```bash
brew install node
npm install -g @anthropic-ai/claude-code @openai/codex
```

**3. The app.** Download the `.dmg` for your chip (`arm64` for Apple silicon, `x64` for Intel), open it and drag Hiveswarm to Applications.

**4. The first start.** The app is signed ad hoc and not notarized by Apple, so macOS stops it once:

- macOS 15 and later: open Hiveswarm (macOS refuses), then System Settings → Privacy & Security, scroll down to the line about Hiveswarm and press **Open Anyway**.
- macOS 14 and earlier: right-click the app → Open → Open.

If macOS says the app *is damaged and can't be opened*, it means the same thing less politely. Remove the mark the browser put on the download:

```bash
xattr -dr com.apple.quarantine /Applications/Hiveswarm.app
```

**5. Once**, in Terminal, so sessions never stop at Claude's sign-in screen:

```bash
hm login claude
```

What is different on a Mac:

- **PATH.** An app started from the Dock does not get your shell's PATH. Hiveswarm reads it from your login shell at every start (`zsh -lic` by default; bash and fish too), so what Terminal finds the app finds: Homebrew, nvm, `~/.local/bin`. If an agent shows as *not installed here* but runs in Terminal, its directory is being added somewhere your login shell does not read; put it in `~/.zprofile` and restart the app. `/opt/homebrew/bin` is on the PATH even when that reading fails.
- **The machine's name** in the app and in agent ids is the one under System Settings → General → Sharing (Local hostname), because a Mac's host name changes with the network. `HIVESWARM_HOST` overrides it.
- **No background service.** The engine runs while the app is open, or after you quit with *keep the swarm running*. There is no launchd unit; the systemd units in `deploy/` are for Linux hubs.
- **The sandbox wrapper** (`scripts/hm-sandbox`, bubblewrap) is Linux only.
- **Docker** is optional as everywhere: with Docker Desktop or colima running, acceptance commands run in a container; without, in the task's worktree.

Without the app, the engine alone works the same way as on Linux ([quickstart.md](quickstart.md)): `brew install tmux uv`, install the wheel with `uv tool install`, `hm init`, `hm up`.

**How far this has been tested.** The macOS support was written against how macOS behaves, its logic is unit-tested on Linux, and CI runs the engine's tests and the app's boot on a macOS runner (the `test-macos` and `desktop-macos` jobs). Nobody had opened the app on a Mac when 0.5.1 was released. If something does not work, the boot screen's log (also `~/Library/Application Support/Hiveswarm/logs/engine.log`) and the output of `hm report` say why; please open an issue with both.

## First run

The boot screen shows what the app is doing and its log:

![First run: installing the engine](screenshots/40-desktop-boot.png)

1. **Checking** — it runs a login shell (through `wsl.exe` on Windows) and looks for `hm`. It also notes in the log when `git` or `tmux` is missing, with the command that installs it on your system.
2. **Installing** — when there is none, or an older version than the app ships, it creates `~/.hiveswarm/venv`, installs the bundled wheel into it, and links `hm`, `hiveswarm-worker`, `hiveswarm-mcp`, `hiveswarm-daemon` and `hiveswarm-decide` into `~/.local/bin`. About a minute.
3. **Initialising** — when there is no `~/.hiveswarm/config.toml`, it runs `hm init --project demo`, which detects your agents and creates a demo repository.
4. **Starting** — `hm up --no-open` starts the decide service, the daemon, a worker and the app server on `127.0.0.1:7790`; the window switches to the app as soon as it answers.

Every later launch skips to step 4, or to nothing at all if the engine is already running (for example under systemd, or left running by "keep the swarm running when I close the app").

Then, once, in a terminal in the same environment: `hm login claude` so sessions never stop at Claude's sign-in screen.

## Coming from Hivemind

A laptop that ran the pre-rename Hivemind (`uv tool install hivemind`, `~/.config/hivemind/worker.toml`, the `hivemind-worker` and `hivemind-ui` user services) is picked up automatically on first run. The app runs `hm migrate`, which **copies** `worker.toml`, the Claude token and the hub URL and token into `~/.hiveswarm`. It keeps the existing mirrors (`~/hivemind-work`) and project copies (`~/hivemind`), so nothing is cloned again. It also stops and disables the old services so they don't run a second worker next to the app. Nothing is deleted. Afterwards `uv tool uninstall hivemind` removes the old program, and `~/.config/hivemind` can go once the app works.

The hub has to run the same version: upgrade its daemon and decide service to the same release's wheel first. The new daemon reads the old `/opt/hivemind/config/config.toml`, database and `HIVEMIND_TOKEN` as they are, and still merges branches that older workers pushed as `hivemind/<id>`.

## Settings

Open the boot screen from the tray menu ("Restart engine" shows it) or when the engine fails.

| setting | meaning |
|---|---|
| WSL distro / user (Windows) | which distro runs the engine; blank means the default distro and its default user |
| App port | where the app listens on `127.0.0.1` (default 7790) |
| Shell | the login shell the engine commands run in; default `bash -lc`. On Linux and macOS the PATH is read first from your own login shell (zsh on a Mac), so the engine sees what your terminal sees; in WSL it is read from bash. The app then prepends `~/.hiveswarm/venv/bin`, `~/.local/bin`, `~/.bun/bin`, `~/.cargo/bin`, appends Homebrew's directories and sources nvm. Setting a shell here replaces all of that with one command, for example `zsh -lic` |
| keep the swarm running when I close the app | quit leaves `hm up` running; the next launch attaches to it |
| open Hiveswarm when I sign in | registers the app as a login item |

Settings live in the app's user-data folder (`%APPDATA%\Hiveswarm\settings.json` on Windows, `~/.config/Hiveswarm/settings.json` on Linux, `~/Library/Application Support/Hiveswarm/settings.json` on macOS), next to `logs/engine.log`.

## The tray

Closing the window hides the app in the tray (macOS: the Dock) and keeps the swarm running. The tray menu has Open, Restart engine, Stop engine, Engine log, and two ways to quit: **Quit and stop the swarm** or **Quit, keep the swarm running**.

## With a hub

The app runs whatever `hm up` runs. `hm up` looks at `daemon_url` in `worker.toml`. If it points at another machine, only this machine's worker and the app start; the daemon and decide service are the hub's. Put `daemon_url` and `hub_ssh` in `~/.hiveswarm/worker.toml` and the hub's URL and token in `~/.hiveswarm/env` (see [two-machines.md](two-machines.md)), or let `hm migrate` do it from a Hivemind setup. If the hub is unreachable when the app starts (Wi-Fi still connecting, hub rebooting), the worker waits and retries instead of exiting, and the app shows "reconnecting" until it is back. A hub with no desktop uses the wheel from the same release and the systemd units in `deploy/systemd/`.

## Troubleshooting

- **"WSL is not installed"** — from an admin PowerShell: `wsl --install`, reboot, open the distro once to create your user.
- **"Python 3.11+ is missing" / "python3-venv is missing"** — run the `apt install` line above inside WSL and press *Start / retry*.
- **The engine starts but the app says no agents** — the CLIs are not on the engine's PATH. Check with `hm agents` in a WSL terminal; if they are installed through nvm, make sure `~/.nvm/nvm.sh` exists, or put their directory in the Shell setting as `bash -lic` (interactive, loads your full `.bashrc`).
- **Port already in use** — change *App port* and save; the app restarts the engine on the new port.
- **Stuck at "starting"** — open the engine log (button on the boot screen); the usual causes are a wrong daemon URL/token in `~/.hiveswarm/env` for a hub setup, or a firewall between the laptop and the hub. `hm net` in a terminal shows what the worker and the app could and could not reach.
- **The app is up but shows the old version after an update** — quit with *Quit and stop the swarm* and reopen; the new app upgrades the engine on start.

## Building it yourself

```bash
pip install build && python -m build --wheel        # ../dist/hiveswarm-<version>-py3-none-any.whl
cd desktop && npm ci && npm run dist:linux           # or dist:win / dist:mac
```

The release workflow (`.github/workflows/release.yml`) does the same on GitHub's Windows, macOS and Linux runners for every `v*` tag and attaches the installers, the wheel and a `SHA256SUMS.txt` to the release.
