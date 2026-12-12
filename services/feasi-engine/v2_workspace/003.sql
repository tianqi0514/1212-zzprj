-- Workers operate only on proposals. Sealed ledgers and report heads are never
-- advanced by a worker or an event. Acceptance goes through a new user command.
CREATE TABLE v2_jobs (
  project_id TEXT, job_id TEXT, work_revision INTEGER NOT NULL, actor TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('check','write','blind')),
  scope TEXT NOT NULL CHECK(scope IN ('pilot','full')),
  target TEXT, status TEXT NOT NULL CHECK(status IN
    ('queued','running','completed','blocked','manual','cancelled','stale')),
  ledger_version INTEGER NOT NULL, ledger_sha256 TEXT NOT NULL, draft_sha256 TEXT NOT NULL,
  contract_sha256 TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY(project_id,job_id),
  FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands,
  FOREIGN KEY(project_id,ledger_version,ledger_sha256)
    REFERENCES v2_ledgers(project_id,ledger_version,ledger_sha256)
) WITHOUT ROWID;
CREATE TABLE v2_job_tasks (
  project_id TEXT, job_id TEXT, section_id TEXT, position INTEGER NOT NULL,
  wave INTEGER NOT NULL CHECK(wave BETWEEN 1 AND 3), kind TEXT NOT NULL CHECK(kind IN ('check','write','blind')),
  depends TEXT NOT NULL CHECK(json_type(depends)='array'), section_sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN
    ('waiting','queued','running','checked','candidate','reviewed','accepted','manual','blocked','cancelled','stale')),
  lease TEXT, deadline REAL, attempts INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
  result TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(result)), accepted_revision INTEGER,
  PRIMARY KEY(project_id,job_id,section_id), UNIQUE(project_id,job_id,position),
  FOREIGN KEY(project_id,job_id) REFERENCES v2_jobs,
  FOREIGN KEY(project_id,accepted_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TABLE v2_job_events (
  project_id TEXT, job_id TEXT, seq INTEGER NOT NULL, at REAL NOT NULL, section_id TEXT,
  status TEXT NOT NULL, message TEXT NOT NULL,
  PRIMARY KEY(project_id,job_id,seq), FOREIGN KEY(project_id,job_id) REFERENCES v2_jobs
) WITHOUT ROWID;
CREATE TABLE v2_job_usage (
  project_id TEXT, job_id TEXT, section_id TEXT, attempt INTEGER,
  route TEXT NOT NULL CHECK(route IN ('fast','strong')), model TEXT NOT NULL, phase TEXT NOT NULL,
  reserved INTEGER NOT NULL CHECK(reserved>0), input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER,
  created_at REAL NOT NULL, status TEXT NOT NULL CHECK(status IN ('reserved','settled','uncertain')),
  request_sha256 TEXT NOT NULL, plan_json TEXT NOT NULL CHECK(json_valid(plan_json)),
  PRIMARY KEY(project_id,job_id,section_id,attempt),
  FOREIGN KEY(project_id,job_id,section_id) REFERENCES v2_job_tasks
) WITHOUT ROWID;
CREATE INDEX v2_job_dispatch ON v2_job_tasks(status,wave,position);
CREATE INDEX v2_queue_order ON v2_jobs(status,created_at);
CREATE INDEX v2_job_budget ON v2_job_usage(created_at,route);
