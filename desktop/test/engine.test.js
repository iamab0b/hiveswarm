"use strict";
const { test } = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { Engine, shQuote, cleanPath, HM_PATH } = require("../src/engine");

test("shell quoting survives single quotes", () => {
  assert.strictEqual(shQuote("it's"), `'it'\\''s'`);
});

test("argv goes through wsl.exe on Windows and a login shell elsewhere", () => {
  const w = new Engine({ resourcesPath: "/x", logPath: null, settings: { distro: "Ubuntu", user: "sam" }, platform: "win32" });
  const a = w.argv("hm --version");
  assert.ok(a.cmd.endsWith("wsl.exe"));
  assert.deepStrictEqual(a.args, ["-d", "Ubuntu", "-u", "sam", "-e", "bash", "-lc", "hm --version"]);
  assert.deepStrictEqual(w.argv("x", { interactive: true }).args.slice(-3), ["bash", "-lic", "x"]);
  const l = new Engine({ resourcesPath: "/x", logPath: null, settings: {}, platform: "linux" });
  assert.deepStrictEqual(l.argv("hm --version"), { cmd: "bash", args: ["-lc", "hm --version"] });
  const custom = new Engine({ resourcesPath: "/x", logPath: null, settings: { shell: "zsh -lic" }, platform: "darwin" });
  assert.deepStrictEqual(custom.argv("x"), { cmd: "zsh", args: ["-lic", "x"] });
});

test("the PATH is read from the user's own shell (zsh on a Mac) while the scripts stay in bash", { skip: process.platform === "win32" }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hs-shell-"));
  const fake = (name, body) => {
    const p = path.join(dir, name);
    fs.writeFileSync(p, `#!/bin/sh\nprintf '%s\\n' "$@" > '${dir}/${name}.args'\n${body}\n`, { mode: 0o755 });
    return p;
  };
  const oldShell = process.env.SHELL;
  try {
    process.env.SHELL = fake("zsh", "printf '__HIVESWARM_PATH__/opt/homebrew/bin:/usr/bin:/opt/homebrew/bin__HIVESWARM_PATH__'");
    const mac = new Engine({ resourcesPath: "/x", logPath: null, settings: {}, platform: "darwin" });
    assert.deepStrictEqual(mac.userShell(), [path.join(dir, "zsh"), "zsh"]);
    assert.strictEqual(await mac.captureUserPath(), "/opt/homebrew/bin:/usr/bin");
    const args = fs.readFileSync(path.join(dir, "zsh.args"), "utf8").split("\n");
    assert.strictEqual(args[0], "-lic", "a login, interactive shell: it reads .zprofile and .zshrc");
    assert.ok(args[1].includes('"$PATH"'));
    assert.deepStrictEqual(mac.argv("hm --version"), { cmd: "bash", args: ["-lc", "hm --version"] }, "everything else runs in bash");
    assert.ok(mac.pre().startsWith("export PATH='/opt/homebrew/bin:/usr/bin':"), "with that PATH in front");

    process.env.SHELL = fake("fish", "printf '__HIVESWARM_PATH__/usr/local/bin:/usr/bin__HIVESWARM_PATH__'");
    assert.strictEqual(await mac.captureUserPath(), "/usr/local/bin:/usr/bin");
    assert.ok(fs.readFileSync(path.join(dir, "fish.args"), "utf8").includes("string join : $PATH"), "fish keeps PATH as a list");

    process.env.SHELL = "/bin/tcsh";
    assert.deepStrictEqual(mac.userShell(), ["bash", "bash"], "a shell that would not run the script is not asked");

    process.env.SHELL = fake("ksh", "exit 3");
    await mac.captureUserPath();
    assert.ok(mac.userPath === "" || mac.userPath.includes("/"), "a shell that prints nothing falls back to bash");

    const forced = new Engine({ resourcesPath: "/x", logPath: null, settings: { shell: "zsh -lic" }, platform: "darwin" });
    assert.deepStrictEqual(forced.argv("x", { shell: ["/bin/bash", "-lic"] }), { cmd: "zsh", args: ["-lic", "x"] }, "the Shell setting overrides all of it");
    const win = new Engine({ resourcesPath: "/x", logPath: null, settings: {}, platform: "win32" });
    assert.deepStrictEqual(win.userShell(), ["bash", "bash"], "in WSL the shell is bash");
  } finally {
    if (oldShell === undefined) delete process.env.SHELL;
    else process.env.SHELL = oldShell;
  }
});

test("Homebrew's directories are on the PATH, after the user's own", () => {
  const i = HM_PATH.indexOf("$PATH");
  assert.ok(i > 0 && HM_PATH.indexOf("/opt/homebrew/bin") > i && HM_PATH.indexOf("/opt/homebrew/sbin") > i);
  assert.ok(HM_PATH.indexOf("$HOME/.hiveswarm/venv/bin") < i, "the engine's own hm still comes first");
});

test("missing tools come with the command that installs them on this system", async () => {
  const mk = (platform, out) => {
    const e = new Engine({ resourcesPath: "/x", logPath: null, settings: {}, platform });
    e.run = async () => ({ code: 0, out });
    return e;
  };
  assert.deepStrictEqual(await mk("linux", "").missingTools(), []);
  assert.deepStrictEqual(await mk("win32", "MISSING:tmux\n").missingTools(), ["tmux is missing, so agents cannot have terminals: sudo apt install -y tmux"]);
  const mac = await mk("darwin", "MISSING:tmux\nMISSING:clt\n").missingTools();
  assert.strictEqual(mac.length, 2);
  assert.ok(mac[0].includes("xcode-select --install") && mac[1].includes("brew install tmux"));
  assert.ok((await mk("linux", "MISSING:git\n").missingTools())[0].includes("sudo apt install -y git"));
});

test("cleanPath drops Windows directories under WSL and duplicates", () => {
  assert.strictEqual(cleanPath("/a:/mnt/c/Windows:/b:/a", "win32"), "/a:/b");
  assert.strictEqual(cleanPath("/a:/mnt/data:/b", "linux"), "/a:/mnt/data:/b");
});

test("installedVersion tells Hiveswarm, a pre-rename hm, and nothing apart", { skip: process.platform === "win32" }, async () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "hs-hm-"));
  const bin = path.join(home, "bin");
  fs.mkdirSync(bin);
  const oldHome = process.env.HOME;
  const oldPath = process.env.PATH;
  process.env.HOME = home;
  process.env.PATH = "/usr/bin:/bin";
  try {
    const e = new Engine({ resourcesPath: "/x", logPath: null, settings: {}, platform: "linux" });
    e.userPath = bin;
    assert.deepStrictEqual(await e.installedVersion(), { ok: true, version: null });
    fs.writeFileSync(path.join(bin, "hm"), "#!/bin/sh\necho 'usage: hm [-h] {add,list}' >&2\nexit 2\n", { mode: 0o755 });
    assert.deepStrictEqual(await e.installedVersion(), { ok: true, version: "other" });
    fs.writeFileSync(path.join(bin, "hm"), "#!/bin/sh\necho hiveswarm 0.1.1\n", { mode: 0o755 });
    assert.deepStrictEqual(await e.installedVersion(), { ok: true, version: "0.1.1" });
  } finally {
    process.env.HOME = oldHome;
    process.env.PATH = oldPath;
  }
});

test("bundledWheel reads the version from the file name", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hs-res-"));
  fs.mkdirSync(path.join(dir, "engine"));
  fs.writeFileSync(path.join(dir, "engine", "hiveswarm-0.1.0-py3-none-any.whl"), "");
  const e = new Engine({ resourcesPath: dir, logPath: null, settings: {}, platform: "linux" });
  assert.deepStrictEqual(e.bundledWheel().version, "0.1.0");
  assert.strictEqual(new Engine({ resourcesPath: "/nope", logPath: null, settings: {} }).bundledWheel(), null);
});

test("health reports false when nothing listens", async () => {
  const e = new Engine({ resourcesPath: "/x", logPath: null, settings: { port: 9 }, platform: "linux" });
  assert.deepStrictEqual(await e.health(), { ui: false, daemon: false, version: null });
});

// An hm already on PATH (a developer's own install, or `pip install -e .` earlier in a CI job) is what the app would
// use, and the boot test below would then have nothing to install.
function engineOnPath() {
  for (const d of (process.env.PATH || "").split(path.delimiter)) {
    const hm = d && path.join(d, "hm");
    if (!hm || !fs.existsSync(hm)) continue;
    try {
      if (/hiveswarm \d/.test(execFileSync(hm, ["--version"], { encoding: "utf8", timeout: 20000, stdio: ["ignore", "pipe", "ignore"] }))) return hm;
    } catch {
      /* some other program called hm: the app installs beside it */
    }
  }
  return null;
}

// Full boot against a real wheel: installs into a scratch HOME, runs hm init and hm up, then stops. Linux only,
// needs python3 and network for pip; skipped unless HIVESWARM_WHEEL_DIR points at a directory with the wheel.
// Runs on Linux and on macOS (CI has a job for each): the same boot the app does on that system. Both boot tests stop
// the engine in a `finally`: a failed assertion that left `hm up` running would keep the test runner from ever exiting.
test("installs the engine from the wheel, initialises and starts the app", { skip: process.platform === "win32" || !process.env.HIVESWARM_WHEEL_DIR, timeout: 15 * 60 * 1000 }, async (t) => {
  const already = engineOnPath();
  if (already) {
    const why = `an engine is already installed at ${already}, so the app would use it and install nothing; this test needs a PATH without hm`;
    if (process.env.CI) assert.fail(why);
    t.skip(why);
    return;
  }
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "hs-home-"));
  const res = fs.mkdtempSync(path.join(os.tmpdir(), "hs-res-"));
  fs.mkdirSync(path.join(res, "engine"));
  for (const f of fs.readdirSync(process.env.HIVESWARM_WHEEL_DIR)) {
    if (f.endsWith(".whl")) fs.copyFileSync(path.join(process.env.HIVESWARM_WHEEL_DIR, f), path.join(res, "engine", f));
  }
  const oldHome = process.env.HOME;
  process.env.HOME = home;
  delete process.env.HIVESWARM_HOME;
  delete process.env.HIVESWARM_CONFIG;
  delete process.env.HIVESWARM_URL;
  delete process.env.HIVESWARM_TOKEN;
  const port = 17000 + Math.floor(Math.random() * 1000);
  const e = new Engine({ resourcesPath: res, logPath: path.join(home, "engine.log"), settings: { port }, platform: process.platform });
  e.on("log", (l) => process.stdout.write("  | " + l + "\n"));
  try {
    const ok = await e.start();
    assert.strictEqual(ok, true, "engine started");
    assert.ok(fs.existsSync(path.join(home, ".hiveswarm", "venv", "bin", "hm")), "the engine was installed into the home's own venv");
    assert.ok(fs.existsSync(path.join(home, ".hiveswarm", "config.toml")));
    assert.ok(fs.existsSync(path.join(home, ".local", "bin", "hm")));
    const h = await e.health();
    assert.ok(h.ui, "app answers");
    await e.stop();
    assert.strictEqual(e.proc, null);
    assert.strictEqual(e.state, "stopped");
  } finally {
    await e.stop();
    process.env.HOME = oldHome;
  }
});

// A laptop coming from Hivemind: ~/.config/hivemind/worker.toml points at a hub (unreachable here). The app installs the
// engine, migrates the config (reusing the old folders), and runs hm up in hub mode: worker + app, no local daemon.
test("migrates a Hivemind laptop and starts in hub mode", { skip: process.platform === "win32" || !process.env.HIVESWARM_WHEEL_DIR, timeout: 15 * 60 * 1000 }, async () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "hs-legacy-"));
  const res = fs.mkdtempSync(path.join(os.tmpdir(), "hs-res-"));
  fs.mkdirSync(path.join(res, "engine"));
  for (const f of fs.readdirSync(process.env.HIVESWARM_WHEEL_DIR)) {
    if (f.endsWith(".whl")) fs.copyFileSync(path.join(process.env.HIVESWARM_WHEEL_DIR, f), path.join(res, "engine", f));
  }
  fs.mkdirSync(path.join(home, ".config", "hivemind"), { recursive: true });
  fs.mkdirSync(path.join(home, "hivemind-work"));
  fs.mkdirSync(path.join(home, "hivemind"));
  fs.writeFileSync(path.join(home, ".config", "hivemind", "worker.toml"),
    'daemon_url = "http://192.0.2.1:7778"\nspark_ssh = "me@192.0.2.1"\n\n[agents.codex]\nadapter = "codex"\n');
  const oldHome = process.env.HOME;
  process.env.HOME = home;
  process.env.HIVEMIND_TOKEN = "legacy-token";
  for (const k of ["HIVESWARM_HOME", "HIVESWARM_CONFIG", "HIVESWARM_URL", "HIVESWARM_TOKEN"]) delete process.env[k];
  const port = 18000 + Math.floor(Math.random() * 1000);
  const e = new Engine({ resourcesPath: res, logPath: path.join(home, "engine.log"), settings: { port }, platform: process.platform });
  e.on("log", (l) => process.stdout.write("  | " + l + "\n"));
  try {
    assert.strictEqual(await e.start(), true, "engine started");
    const w = fs.readFileSync(path.join(home, ".hiveswarm", "worker.toml"), "utf8");
    assert.match(w, /root = "~\/hivemind-work"/);
    assert.match(w, /local_projects = "~\/hivemind"/);
    assert.match(fs.readFileSync(path.join(home, ".hiveswarm", "env"), "utf8"), /HIVESWARM_TOKEN=legacy-token/);
    assert.ok(!fs.existsSync(path.join(home, ".hiveswarm", "config.toml")), "no local hub config was created");
    assert.ok(e.lines.some((l) => /hub mode/.test(l)), "hm up ran in hub mode");
    assert.ok(!e.lines.some((l) => /\[daemon\]/.test(l)), "no local daemon was started");
    const h = await e.health();
    assert.ok(h.ui && h.version, "the app answers and says which version it is");
    await e.stop();
  } finally {
    await e.stop();
    process.env.HOME = oldHome;
    delete process.env.HIVEMIND_TOKEN;
  }
});
