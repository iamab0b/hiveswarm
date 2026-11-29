PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS tasks (
  id            TEXT PRIMARY KEY,
  project       TEXT NOT NULL,
  spec          TEXT NOT NULL,
  acceptance    TEXT,
  repo_path     TEXT NOT NULL,
  base_ref      TEXT NOT NULL,
  worktree      TEXT,
  state         TEXT NOT NULL DEFAULT 'pending',
  claimed_by    TEXT,
  lease_expires INTEGER,
  attempts      INTEGER NOT NULL DEFAULT 0,
  max_attempts  INTEGER NOT NULL DEFAULT 3,
  vault_refs    TEXT,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project);

CREATE TABLE IF NOT EXISTS classifications (
  task_id         TEXT PRIMARY KEY REFERENCES tasks(id),
  task_type       TEXT NOT NULL,
  type_conf       REAL NOT NULL,
  difficulty      REAL NOT NULL,
  difficulty_conf REAL NOT NULL,
  reasoning       REAL,
  needs_tools     REAL,
  needs_vision    REAL,
  is_multistep    REAL,
  source          TEXT NOT NULL,
  raw             TEXT,
  created_at      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS attempts (
  id            TEXT PRIMARY KEY,
  task_id       TEXT NOT NULL REFERENCES tasks(id),
  agent         TEXT NOT NULL,
  model         TEXT,
  started_at    INTEGER NOT NULL,
  ended_at      INTEGER,
  outcome       TEXT,
  tokens_in     INTEGER,
  tokens_out    INTEGER,
  usd_cost      REAL,
  quota_units   REAL,
  wall_seconds  REAL,
  verifier_log  TEXT,
  diff_stat     TEXT,
  branch        TEXT
);

CREATE INDEX IF NOT EXISTS idx_attempts_task ON attempts(task_id);

CREATE TABLE IF NOT EXISTS agent_stats (
  agent         TEXT NOT NULL,
  task_type     TEXT NOT NULL,
  diff_band     INTEGER NOT NULL,
  alpha         REAL NOT NULL DEFAULT 1.0,
  beta          REAL NOT NULL DEFAULT 1.0,
  n             INTEGER NOT NULL DEFAULT 0,
  mean_usd      REAL,
  mean_quota    REAL,
  mean_seconds  REAL,
  updated_at    INTEGER,
  PRIMARY KEY (agent, task_type, diff_band)
);

CREATE TABLE IF NOT EXISTS quota_windows (
  agent           TEXT PRIMARY KEY,
  window_kind     TEXT NOT NULL,
  window_start    INTEGER NOT NULL,
  window_end      INTEGER NOT NULL,
  limit_units     REAL,
  used_units      REAL NOT NULL DEFAULT 0,
  reserve_frac    REAL NOT NULL DEFAULT 0.15,
  source          TEXT NOT NULL,
  updated_at      INTEGER
);

CREATE TABLE IF NOT EXISTS task_logs (
  task_id     TEXT NOT NULL REFERENCES tasks(id),
  seq         INTEGER NOT NULL,
  ts          INTEGER NOT NULL,
  source      TEXT NOT NULL,
  chunk       TEXT NOT NULL,
  PRIMARY KEY (task_id, seq)
);

CREATE TABLE IF NOT EXISTS agents (
  agent_id      TEXT PRIMARY KEY,
  host          TEXT,
  capabilities  TEXT NOT NULL,
  last_seen     INTEGER NOT NULL,
  registered_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS decision_cache (
  key         TEXT PRIMARY KEY,
  model       TEXT NOT NULL,
  answers     TEXT NOT NULL,
  source      TEXT NOT NULL,
  created_at  INTEGER NOT NULL,
  hits        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS session_commands (
  id          TEXT PRIMARY KEY,
  task_id     TEXT NOT NULL REFERENCES tasks(id),
  host        TEXT,
  kind        TEXT NOT NULL,
  payload     TEXT,
  created_at  INTEGER NOT NULL,
  taken_at    INTEGER,
  done_at     INTEGER,
  result      TEXT
);

CREATE INDEX IF NOT EXISTS idx_session_commands_pending ON session_commands(host, taken_at);

CREATE TABLE IF NOT EXISTS directives (
  id            TEXT PRIMARY KEY,
  task_id       TEXT REFERENCES tasks(id),
  project       TEXT,
  text          TEXT NOT NULL,
  every_tools   INTEGER NOT NULL DEFAULT 8,
  every_minutes INTEGER NOT NULL DEFAULT 10,
  check_jev     INTEGER NOT NULL DEFAULT 1,
  created_by    TEXT,
  created_at    INTEGER NOT NULL,
  active        INTEGER NOT NULL DEFAULT 1,
  fires         INTEGER NOT NULL DEFAULT 0,
  violations    INTEGER NOT NULL DEFAULT 0,
  last_fired_at INTEGER,
  last_result   TEXT
);

CREATE INDEX IF NOT EXISTS idx_directives_task ON directives(task_id, active);
CREATE INDEX IF NOT EXISTS idx_directives_project ON directives(project, active);

CREATE TABLE IF NOT EXISTS project_local (
  project     TEXT PRIMARY KEY,
  host        TEXT,
  path        TEXT,
  win_path    TEXT,
  head        TEXT,
  synced_at   INTEGER,
  dirty       INTEGER NOT NULL DEFAULT 0,
  ahead       INTEGER NOT NULL DEFAULT 0,
  behind      INTEGER NOT NULL DEFAULT 0,
  note        TEXT
);

CREATE TABLE IF NOT EXISTS project_tombstones (
  name        TEXT PRIMARY KEY,
  purge       INTEGER NOT NULL DEFAULT 0,
  repo_path   TEXT,
  at          INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS deferred (
  id          TEXT PRIMARY KEY,
  project     TEXT NOT NULL,
  task_id     TEXT,
  attempt_id  TEXT,
  agent       TEXT,
  text        TEXT NOT NULL,
  created_at  INTEGER NOT NULL,
  resolved_at INTEGER,
  resolved_by TEXT,
  note        TEXT
);

CREATE INDEX IF NOT EXISTS idx_deferred_project ON deferred(project, resolved_at);

CREATE TABLE IF NOT EXISTS plans (
  project     TEXT PRIMARY KEY,
  text        TEXT NOT NULL,
  updated_at  INTEGER NOT NULL,
  updated_by  TEXT
);

CREATE TABLE IF NOT EXISTS pauses (
  project     TEXT PRIMARY KEY,
  paused_at   INTEGER NOT NULL,
  paused_by   TEXT,
  reason      TEXT
);

CREATE TABLE IF NOT EXISTS briefs (
  id            TEXT PRIMARY KEY,
  project       TEXT NOT NULL,
  text          TEXT NOT NULL,
  created_by    TEXT,
  created_at    INTEGER NOT NULL,
  delivered_at  INTEGER,
  delivered_via TEXT
);

CREATE INDEX IF NOT EXISTS idx_briefs_project ON briefs(project, delivered_at);

CREATE TABLE IF NOT EXISTS advisor_messages (
  id          TEXT PRIMARY KEY,
  project     TEXT NOT NULL,
  turn_id     TEXT,
  role        TEXT NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'text',
  text        TEXT NOT NULL,
  ts          REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_advisor_messages_project ON advisor_messages(project, ts);

CREATE TABLE IF NOT EXISTS advisor_turns (
  id                TEXT PRIMARY KEY,
  project           TEXT NOT NULL,
  text              TEXT NOT NULL,
  created_at        INTEGER NOT NULL,
  taken_at          INTEGER,
  host              TEXT,
  done_at           INTEGER,
  error             TEXT
);

CREATE TABLE IF NOT EXISTS advisors (
  project            TEXT PRIMARY KEY,
  claude_session_id  TEXT,
  host               TEXT,
  updated_at         INTEGER NOT NULL
);

-- ── the tracker: issues, goals, waves, pages, mail, the inbox ─────────────

CREATE TABLE IF NOT EXISTS project_counters (
  project      TEXT PRIMARY KEY,
  prefix       TEXT NOT NULL,
  next_number  INTEGER NOT NULL DEFAULT 1,
  next_wave    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS issues (
  id            TEXT PRIMARY KEY,
  project       TEXT NOT NULL,
  number        INTEGER NOT NULL,
  key           TEXT NOT NULL UNIQUE,
  title         TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'backlog',
  priority      INTEGER NOT NULL DEFAULT 0,
  labels        TEXT NOT NULL DEFAULT '[]',
  estimate      REAL,
  parent_id     TEXT,
  goal_id       TEXT,
  milestone     TEXT,
  wave_id       TEXT,
  owner         TEXT,
  delegate      TEXT,
  specialist    TEXT,
  acceptance    TEXT,
  source        TEXT,
  created_by    TEXT,
  duplicate_of  TEXT,
  snoozed_until INTEGER,
  sort          REAL NOT NULL DEFAULT 0,
  claimed_by    TEXT,
  claimed_at    INTEGER,
  subscribers   TEXT NOT NULL DEFAULT '[]',
  run_sig       TEXT,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  started_at    INTEGER,
  completed_at  INTEGER,
  canceled_at   INTEGER
);

CREATE INDEX IF NOT EXISTS idx_issues_project ON issues(project, status);
CREATE INDEX IF NOT EXISTS idx_issues_parent ON issues(parent_id);
CREATE INDEX IF NOT EXISTS idx_issues_goal ON issues(goal_id);
CREATE INDEX IF NOT EXISTS idx_issues_wave ON issues(wave_id);

CREATE TABLE IF NOT EXISTS issue_relations (
  a           TEXT NOT NULL,
  b           TEXT NOT NULL,
  kind        TEXT NOT NULL,
  created_at  INTEGER NOT NULL,
  PRIMARY KEY (a, b, kind)
);

CREATE INDEX IF NOT EXISTS idx_issue_relations_b ON issue_relations(b);

CREATE TABLE IF NOT EXISTS issue_events (
  id        TEXT PRIMARY KEY,
  issue_id  TEXT NOT NULL,
  ts        INTEGER NOT NULL,
  actor     TEXT,
  kind      TEXT NOT NULL,
  body      TEXT,
  data      TEXT
);

CREATE INDEX IF NOT EXISTS idx_issue_events_issue ON issue_events(issue_id, ts);

CREATE TABLE IF NOT EXISTS goals (
  id            TEXT PRIMARY KEY,
  project       TEXT NOT NULL,
  name          TEXT NOT NULL,
  summary       TEXT NOT NULL DEFAULT '',
  description   TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'planned',
  health        TEXT,
  lead          TEXT,
  target_date   TEXT,
  milestones    TEXT NOT NULL DEFAULT '[]',
  created_by    TEXT,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  completed_at  INTEGER
);

CREATE INDEX IF NOT EXISTS idx_goals_project ON goals(project);

CREATE TABLE IF NOT EXISTS goal_updates (
  id       TEXT PRIMARY KEY,
  goal_id  TEXT NOT NULL,
  ts       INTEGER NOT NULL,
  actor    TEXT,
  health   TEXT,
  body     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS waves (
  id            TEXT PRIMARY KEY,
  project       TEXT NOT NULL,
  number        INTEGER NOT NULL,
  name          TEXT,
  starts_at     INTEGER NOT NULL,
  ends_at       INTEGER NOT NULL,
  closed_at     INTEGER,
  summary       TEXT,
  created_at    INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_waves_project ON waves(project, starts_at);

CREATE TABLE IF NOT EXISTS pages (
  id          TEXT PRIMARY KEY,
  project     TEXT NOT NULL,
  goal_id     TEXT,
  title       TEXT NOT NULL,
  body        TEXT NOT NULL DEFAULT '',
  created_by  TEXT,
  updated_by  TEXT,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS mail (
  id          TEXT PRIMARY KEY,
  project     TEXT,
  sender      TEXT NOT NULL,
  recipient   TEXT NOT NULL,
  subject     TEXT NOT NULL DEFAULT '',
  body        TEXT NOT NULL DEFAULT '',
  issue_id    TEXT,
  reply_to    TEXT,
  created_at  INTEGER NOT NULL,
  read_at     INTEGER
);

CREATE INDEX IF NOT EXISTS idx_mail_recipient ON mail(recipient, read_at);

CREATE TABLE IF NOT EXISTS notifications (
  id            TEXT PRIMARY KEY,
  ts            INTEGER NOT NULL,
  project       TEXT,
  kind          TEXT NOT NULL,
  title         TEXT NOT NULL,
  body          TEXT,
  issue_id      TEXT,
  task_id       TEXT,
  ref           TEXT,
  actor         TEXT,
  read_at       INTEGER,
  snoozed_until INTEGER,
  archived_at   INTEGER,
  resolved_at   INTEGER
);

CREATE INDEX IF NOT EXISTS idx_notifications_open ON notifications(archived_at, ts);

CREATE TABLE IF NOT EXISTS views (
  id          TEXT PRIMARY KEY,
  project     TEXT,
  name        TEXT NOT NULL,
  filters     TEXT NOT NULL DEFAULT '{}',
  display     TEXT NOT NULL DEFAULT '{}',
  starred     INTEGER NOT NULL DEFAULT 0,
  subscribed  INTEGER NOT NULL DEFAULT 0,
  created_by  TEXT,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS triage_rules (
  id          TEXT PRIMARY KEY,
  project     TEXT NOT NULL,
  name        TEXT NOT NULL,
  match       TEXT NOT NULL DEFAULT '{}',
  action      TEXT NOT NULL DEFAULT '{}',
  enabled     INTEGER NOT NULL DEFAULT 1,
  sort        REAL NOT NULL DEFAULT 0,
  created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS staffing_requests (
  id           TEXT PRIMARY KEY,
  project      TEXT NOT NULL,
  role         TEXT NOT NULL,
  need         TEXT,
  candidates   TEXT,
  asked_by     TEXT,
  answer       TEXT,
  remembered   INTEGER NOT NULL DEFAULT 0,
  created_at   INTEGER NOT NULL,
  answered_at  INTEGER
);
