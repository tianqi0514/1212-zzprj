-- Every local installation has its own accounts, sessions and source files.
CREATE TABLE v2_accounts (
    user TEXT PRIMARY KEY, salt BLOB NOT NULL, verifier BLOB NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) WITHOUT ROWID;
CREATE TABLE v2_sessions (
    token_sha256 TEXT PRIMARY KEY, user TEXT NOT NULL REFERENCES v2_accounts,
    expires INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE v2_projects (
    project_id TEXT PRIMARY KEY REFERENCES v2_work,
    baseline TEXT NOT NULL, template TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
    owner TEXT NOT NULL REFERENCES v2_accounts, create_id TEXT NOT NULL, create_hash TEXT NOT NULL,
    UNIQUE(owner,create_id)
) WITHOUT ROWID;
CREATE TABLE v2_members (
    project_id TEXT REFERENCES v2_projects, user TEXT REFERENCES v2_accounts,
    role TEXT NOT NULL CHECK(role IN ('editor','reviewer','approver','reader','owner')),
    PRIMARY KEY(project_id,user)
) WITHOUT ROWID;
CREATE TABLE v2_results (
    project_id TEXT, work_revision INTEGER, operation TEXT NOT NULL, result_json TEXT NOT NULL CHECK(json_valid(result_json)),
    PRIMARY KEY(project_id,work_revision),
    FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TABLE v2_assets (
    project_id TEXT, source_id TEXT, name TEXT NOT NULL, version INTEGER NOT NULL,
    work_revision INTEGER NOT NULL, warnings TEXT NOT NULL CHECK(json_valid(warnings)), size INTEGER NOT NULL,
    PRIMARY KEY(project_id,source_id), UNIQUE(project_id,name,version),
    FOREIGN KEY(project_id,source_id) REFERENCES v2_sources,
    FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TABLE v2_anchors (
    project_id TEXT, source_id TEXT, anchor_id TEXT, content TEXT NOT NULL CHECK(json_valid(content)),
    PRIMARY KEY(project_id,source_id,anchor_id), FOREIGN KEY(project_id,source_id) REFERENCES v2_assets
) WITHOUT ROWID;
CREATE TABLE v2_locks (
    project_id TEXT REFERENCES v2_projects, field TEXT, actor TEXT NOT NULL REFERENCES v2_accounts,
    PRIMARY KEY(project_id,field)
) WITHOUT ROWID;
CREATE TABLE v2_disputes (
    project_id TEXT, fact_key TEXT, work_revision INTEGER, candidate_id TEXT,
    PRIMARY KEY(project_id,fact_key,work_revision,candidate_id),
    FOREIGN KEY(project_id,fact_key,work_revision) REFERENCES v2_fact_decisions,
    FOREIGN KEY(project_id,fact_key,candidate_id) REFERENCES v2_candidates
) WITHOUT ROWID;
CREATE TABLE v2_contracts (
    project_id TEXT, work_revision INTEGER, ledger_version INTEGER NOT NULL,
    body TEXT NOT NULL CHECK(json_valid(body)), sha256 TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('confirmed','revoked')),
    PRIMARY KEY(project_id,work_revision),
    FOREIGN KEY(project_id,ledger_version) REFERENCES v2_ledgers,
    FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TABLE v2_preferences (
    project_id TEXT, user TEXT, cursor_json TEXT NOT NULL CHECK(json_valid(cursor_json)),
    PRIMARY KEY(project_id,user), FOREIGN KEY(project_id,user) REFERENCES v2_members ON DELETE CASCADE
) WITHOUT ROWID;
CREATE TABLE v2_transitions (
    id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES v2_work,
    from_writer TEXT NOT NULL, to_writer TEXT NOT NULL, revision INTEGER NOT NULL,
    actor TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX v2_member_list ON v2_members(user, project_id);
CREATE INDEX v2_asset_hash ON v2_sources(project_id, source_sha256);
CREATE INDEX v2_expiry ON v2_sessions(expires);
