-- SQLite reference only. The runner verifies the base schema and SQL checksum.
-- Execute on a fresh connection, never via init_db. Roll back on ANY exception.
PRAGMA foreign_keys = ON;
PRAGMA recursive_triggers = ON;
BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS v2_work (
  project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE RESTRICT,
  writer TEXT NOT NULL CHECK(writer IN ('legacy','paused','v2')),
  work_revision INTEGER NOT NULL DEFAULT 0 CHECK(work_revision>=0)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS v2_commands (
  project_id TEXT REFERENCES v2_work(project_id),
  work_revision INTEGER CHECK(work_revision>0),
  command_id TEXT NOT NULL,
  request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),
  actor TEXT NOT NULL, issued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(project_id,work_revision), UNIQUE(project_id,command_id)
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_revision_guard BEFORE INSERT ON v2_commands
WHEN NOT EXISTS (SELECT 1 FROM v2_work WHERE project_id=NEW.project_id
  AND writer='v2' AND work_revision=NEW.work_revision-1)
BEGIN SELECT RAISE(ABORT,'writer inactive or revision stale'); END;
CREATE TRIGGER IF NOT EXISTS v2_revision_advance AFTER INSERT ON v2_commands
BEGIN
  UPDATE v2_work SET work_revision=NEW.work_revision WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS v2_head_guard BEFORE UPDATE OF work_revision ON v2_work
WHEN NEW.work_revision<>OLD.work_revision+1 OR NOT EXISTS (
  SELECT 1 FROM v2_commands WHERE project_id=OLD.project_id AND work_revision=NEW.work_revision)
BEGIN SELECT RAISE(ABORT,'advance via command'); END;

-- A source is the evidence manifest for one project-scoped asset revision.
CREATE TABLE IF NOT EXISTS v2_sources (
  project_id TEXT REFERENCES v2_work(project_id),
  source_id TEXT,
  origin_kind TEXT NOT NULL CHECK(origin_kind IN ('standard','report','client','decision','pack')),
  origin_ref TEXT NOT NULL, source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
  PRIMARY KEY(project_id,source_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS v2_candidates (
  project_id TEXT, fact_key TEXT, candidate_id TEXT, source_id TEXT NOT NULL,
  locator TEXT NOT NULL CHECK(length(trim(locator))>0),
  quote_sha256 TEXT NOT NULL CHECK(length(quote_sha256)=64),
  value_json TEXT NOT NULL CHECK(json_valid(value_json) AND value_json<>'null'),
  unit TEXT NOT NULL, extractor_version TEXT NOT NULL,
  PRIMARY KEY(project_id,fact_key,candidate_id),
  FOREIGN KEY(project_id,source_id) REFERENCES v2_sources
) WITHOUT ROWID;

-- Append decisions. Current value = latest decision per key joined to its candidate.
CREATE TABLE IF NOT EXISTS v2_fact_decisions (
  project_id TEXT, fact_key TEXT, work_revision INTEGER,
  state TEXT NOT NULL CHECK(state IN ('missing','assumed','confirmed','conflict')),
  candidate_id TEXT, note TEXT NOT NULL,
  PRIMARY KEY(project_id,fact_key,work_revision),
  FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands,
  FOREIGN KEY(project_id,fact_key,candidate_id) REFERENCES v2_candidates,
  CHECK((state IN ('confirmed','assumed'))=(candidate_id IS NOT NULL))
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_fact_guard BEFORE INSERT ON v2_fact_decisions
WHEN NOT EXISTS (SELECT 1 FROM v2_work WHERE project_id=NEW.project_id
    AND writer='v2' AND work_revision=NEW.work_revision)
 OR (NEW.state='conflict' AND (SELECT count(*) FROM v2_candidates
    WHERE project_id=NEW.project_id AND fact_key=NEW.fact_key)<2)
 OR (NEW.state='confirmed' AND EXISTS (
    SELECT 1 FROM v2_candidates c JOIN v2_sources s USING(project_id,source_id)
    WHERE c.project_id=NEW.project_id AND c.fact_key=NEW.fact_key
      AND c.candidate_id=NEW.candidate_id AND s.origin_kind IN ('pack','report')))
BEGIN SELECT RAISE(ABORT,'stale decision, incomplete conflict or unconfirmed source'); END;

-- Only expert-attested rule versions are eligible here. Drafts stay in staging.
CREATE TABLE IF NOT EXISTS v2_rule_approvals (
  project_id TEXT, approval_id TEXT, source_id TEXT NOT NULL, rule_code TEXT NOT NULL,
  rule_json TEXT NOT NULL CHECK(json_valid(rule_json)),
  rule_sha256 TEXT NOT NULL CHECK(length(rule_sha256)=64),
  expert_id TEXT NOT NULL CHECK(length(trim(expert_id))>0),
  approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(project_id,approval_id),
  FOREIGN KEY(project_id,source_id) REFERENCES v2_sources
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS v2_ledgers (
  project_id TEXT, ledger_version INTEGER CHECK(ledger_version>0),
  work_revision INTEGER NOT NULL, ledger_sha256 TEXT NOT NULL CHECK(length(ledger_sha256)=64),
  input_sha256 TEXT NOT NULL CHECK(length(input_sha256)=64),
  snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
  PRIMARY KEY(project_id,ledger_version), UNIQUE(project_id,ledger_version,ledger_sha256),
  FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_ledger_guard BEFORE INSERT ON v2_ledgers
WHEN NOT EXISTS (SELECT 1 FROM v2_work WHERE project_id=NEW.project_id
    AND writer='v2' AND work_revision=NEW.work_revision)
 OR NEW.ledger_version<>(SELECT coalesce(max(ledger_version),0)+1
    FROM v2_ledgers WHERE project_id=NEW.project_id)
BEGIN SELECT RAISE(ABORT,'wrong ledger revision'); END;

-- Build immutable members BEFORE the parent, within one transaction.
CREATE TABLE IF NOT EXISTS v2_ledger_rules (
  project_id TEXT, ledger_version INTEGER, approval_id TEXT,
  PRIMARY KEY(project_id,ledger_version,approval_id),
  FOREIGN KEY(project_id,approval_id) REFERENCES v2_rule_approvals,
  FOREIGN KEY(project_id,ledger_version) REFERENCES v2_ledgers DEFERRABLE INITIALLY DEFERRED
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_rules_sealed BEFORE INSERT ON v2_ledger_rules
WHEN EXISTS (SELECT 1 FROM v2_ledgers WHERE project_id=NEW.project_id AND ledger_version=NEW.ledger_version)
BEGIN SELECT RAISE(ABORT,'sealed ledger'); END;

-- sections_json contains ordered section headers, never a second copy of block text.
CREATE TABLE IF NOT EXISTS v2_drafts (
  project_id TEXT, document_id TEXT, draft_version INTEGER CHECK(draft_version>0),
  work_revision INTEGER NOT NULL, draft_sha256 TEXT NOT NULL CHECK(length(draft_sha256)=64),
  ledger_version INTEGER NOT NULL, ledger_sha256 TEXT NOT NULL,
  manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64),
  sections_json TEXT NOT NULL CHECK(json_type(sections_json)='array'),
  PRIMARY KEY(project_id,document_id,draft_version),
  UNIQUE(project_id,document_id,draft_sha256),
  FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands,
  FOREIGN KEY(project_id,ledger_version,ledger_sha256)
    REFERENCES v2_ledgers(project_id,ledger_version,ledger_sha256)
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_draft_guard BEFORE INSERT ON v2_drafts
WHEN NOT EXISTS (SELECT 1 FROM v2_work WHERE project_id=NEW.project_id
    AND writer='v2' AND work_revision=NEW.work_revision)
 OR NEW.draft_version<>(SELECT coalesce(max(draft_version),0)+1 FROM v2_drafts
    WHERE project_id=NEW.project_id AND document_id=NEW.document_id)
 OR NEW.ledger_version<>(SELECT max(ledger_version) FROM v2_ledgers WHERE project_id=NEW.project_id)
BEGIN SELECT RAISE(ABORT,'wrong draft revision'); END;

CREATE TABLE IF NOT EXISTS v2_blocks (
  project_id TEXT, document_id TEXT, draft_sha256 TEXT, block_id TEXT,
  section_id TEXT NOT NULL, position INTEGER NOT NULL CHECK(position>=0),
  block_version INTEGER NOT NULL CHECK(block_version>0),
  block_sha256 TEXT NOT NULL CHECK(length(block_sha256)=64),
  kind TEXT NOT NULL, source TEXT NOT NULL, rendered TEXT NOT NULL,
  stale INTEGER NOT NULL CHECK(stale IN (0,1)),
  PRIMARY KEY(project_id,document_id,draft_sha256,block_id),
  UNIQUE(project_id,document_id,draft_sha256,section_id,position),
  UNIQUE(project_id,document_id,draft_sha256,block_id,block_version,block_sha256),
  FOREIGN KEY(project_id,document_id,draft_sha256)
    REFERENCES v2_drafts(project_id,document_id,draft_sha256) DEFERRABLE INITIALLY DEFERRED
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_blocks_sealed BEFORE INSERT ON v2_blocks
WHEN EXISTS (SELECT 1 FROM v2_drafts WHERE project_id=NEW.project_id
  AND document_id=NEW.document_id AND draft_sha256=NEW.draft_sha256)
BEGIN SELECT RAISE(ABORT,'sealed draft'); END;

CREATE TABLE IF NOT EXISTS v2_patches (
  project_id TEXT, document_id TEXT, patch_id TEXT,
  draft_sha256 TEXT NOT NULL, block_id TEXT NOT NULL,
  block_version INTEGER NOT NULL, block_sha256 TEXT NOT NULL,
  proposed_source TEXT NOT NULL,
  PRIMARY KEY(project_id,document_id,patch_id),
  FOREIGN KEY(project_id,document_id,draft_sha256,block_id,block_version,block_sha256)
    REFERENCES v2_blocks(project_id,document_id,draft_sha256,block_id,block_version,block_sha256)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS v2_patch_decisions (
  project_id TEXT, document_id TEXT, patch_id TEXT, work_revision INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('accepted','rejected','superseded')),
  PRIMARY KEY(project_id,document_id,patch_id),
  FOREIGN KEY(project_id,document_id,patch_id) REFERENCES v2_patches,
  FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS v2_reviews (
  project_id TEXT, document_id TEXT, review_id TEXT, draft_sha256 TEXT NOT NULL,
  work_revision INTEGER NOT NULL, reviewer_id TEXT NOT NULL CHECK(length(trim(reviewer_id))>0),
  approved INTEGER NOT NULL CHECK(approved IN (0,1)),
  checks_json TEXT NOT NULL CHECK(json_type(checks_json)='object'),
  PRIMARY KEY(project_id,document_id,review_id),
  UNIQUE(project_id,document_id,review_id,draft_sha256,approved),
  FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands,
  FOREIGN KEY(project_id,document_id,draft_sha256)
    REFERENCES v2_drafts(project_id,document_id,draft_sha256)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS v2_exports (
  project_id TEXT, document_id TEXT, export_id TEXT, draft_sha256 TEXT NOT NULL,
  mode TEXT NOT NULL CHECK(mode IN ('review','final')),
  review_id TEXT, approved INTEGER,
  artifact_sha256 TEXT NOT NULL CHECK(length(artifact_sha256)=64),
  artifact_ref TEXT NOT NULL, published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(project_id,document_id,export_id),
  FOREIGN KEY(project_id,document_id,draft_sha256)
    REFERENCES v2_drafts(project_id,document_id,draft_sha256),
  FOREIGN KEY(project_id,document_id,review_id,draft_sha256,approved)
    REFERENCES v2_reviews(project_id,document_id,review_id,draft_sha256,approved),
  CHECK((mode='review' AND review_id IS NULL AND approved IS NULL)
     OR (mode='final' AND review_id IS NOT NULL AND approved IS 1))
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS v2_export_guard BEFORE INSERT ON v2_exports
WHEN NOT EXISTS (
    SELECT 1 FROM v2_drafts d JOIN v2_work w USING(project_id)
     WHERE w.writer='v2' AND d.project_id=NEW.project_id AND d.document_id=NEW.document_id
       AND d.draft_sha256=NEW.draft_sha256
       AND d.ledger_version=(SELECT max(ledger_version) FROM v2_ledgers WHERE project_id=d.project_id)
       AND d.draft_version=(SELECT max(draft_version) FROM v2_drafts
          WHERE project_id=d.project_id AND document_id=d.document_id))
 OR (NEW.mode='final' AND EXISTS (
    SELECT 1 FROM v2_patches p LEFT JOIN v2_patch_decisions a USING(project_id,document_id,patch_id)
    WHERE p.project_id=NEW.project_id AND p.document_id=NEW.document_id AND a.patch_id IS NULL))
BEGIN SELECT RAISE(ABORT,'stale export or pending patches'); END;

-- Append-only rows. Also enable recursive_triggers on EVERY writer connection.
CREATE TRIGGER IF NOT EXISTS v2_commands_no_update BEFORE UPDATE ON v2_commands
BEGIN SELECT RAISE(ABORT,'immutable v2_commands'); END;
CREATE TRIGGER IF NOT EXISTS v2_commands_no_delete BEFORE DELETE ON v2_commands
BEGIN SELECT RAISE(ABORT,'immutable v2_commands'); END;
CREATE TRIGGER IF NOT EXISTS v2_sources_no_update BEFORE UPDATE ON v2_sources
BEGIN SELECT RAISE(ABORT,'immutable v2_sources'); END;
CREATE TRIGGER IF NOT EXISTS v2_sources_no_delete BEFORE DELETE ON v2_sources
BEGIN SELECT RAISE(ABORT,'immutable v2_sources'); END;
CREATE TRIGGER IF NOT EXISTS v2_candidates_no_update BEFORE UPDATE ON v2_candidates
BEGIN SELECT RAISE(ABORT,'immutable v2_candidates'); END;
CREATE TRIGGER IF NOT EXISTS v2_candidates_no_delete BEFORE DELETE ON v2_candidates
BEGIN SELECT RAISE(ABORT,'immutable v2_candidates'); END;
CREATE TRIGGER IF NOT EXISTS v2_fact_decisions_no_update BEFORE UPDATE ON v2_fact_decisions
BEGIN SELECT RAISE(ABORT,'immutable v2_fact_decisions'); END;
CREATE TRIGGER IF NOT EXISTS v2_fact_decisions_no_delete BEFORE DELETE ON v2_fact_decisions
BEGIN SELECT RAISE(ABORT,'immutable v2_fact_decisions'); END;
CREATE TRIGGER IF NOT EXISTS v2_rule_approvals_no_update BEFORE UPDATE ON v2_rule_approvals
BEGIN SELECT RAISE(ABORT,'immutable v2_rule_approvals'); END;
CREATE TRIGGER IF NOT EXISTS v2_rule_approvals_no_delete BEFORE DELETE ON v2_rule_approvals
BEGIN SELECT RAISE(ABORT,'immutable v2_rule_approvals'); END;
CREATE TRIGGER IF NOT EXISTS v2_ledgers_no_update BEFORE UPDATE ON v2_ledgers
BEGIN SELECT RAISE(ABORT,'immutable v2_ledgers'); END;
CREATE TRIGGER IF NOT EXISTS v2_ledgers_no_delete BEFORE DELETE ON v2_ledgers
BEGIN SELECT RAISE(ABORT,'immutable v2_ledgers'); END;
CREATE TRIGGER IF NOT EXISTS v2_ledger_rules_no_update BEFORE UPDATE ON v2_ledger_rules
BEGIN SELECT RAISE(ABORT,'immutable v2_ledger_rules'); END;
CREATE TRIGGER IF NOT EXISTS v2_ledger_rules_no_delete BEFORE DELETE ON v2_ledger_rules
BEGIN SELECT RAISE(ABORT,'immutable v2_ledger_rules'); END;
CREATE TRIGGER IF NOT EXISTS v2_drafts_no_update BEFORE UPDATE ON v2_drafts
BEGIN SELECT RAISE(ABORT,'immutable v2_drafts'); END;
CREATE TRIGGER IF NOT EXISTS v2_drafts_no_delete BEFORE DELETE ON v2_drafts
BEGIN SELECT RAISE(ABORT,'immutable v2_drafts'); END;
CREATE TRIGGER IF NOT EXISTS v2_blocks_no_update BEFORE UPDATE ON v2_blocks
BEGIN SELECT RAISE(ABORT,'immutable v2_blocks'); END;
CREATE TRIGGER IF NOT EXISTS v2_blocks_no_delete BEFORE DELETE ON v2_blocks
BEGIN SELECT RAISE(ABORT,'immutable v2_blocks'); END;
CREATE TRIGGER IF NOT EXISTS v2_patches_no_update BEFORE UPDATE ON v2_patches
BEGIN SELECT RAISE(ABORT,'immutable v2_patches'); END;
CREATE TRIGGER IF NOT EXISTS v2_patches_no_delete BEFORE DELETE ON v2_patches
BEGIN SELECT RAISE(ABORT,'immutable v2_patches'); END;
CREATE TRIGGER IF NOT EXISTS v2_patch_decisions_no_update BEFORE UPDATE ON v2_patch_decisions
BEGIN SELECT RAISE(ABORT,'immutable v2_patch_decisions'); END;
CREATE TRIGGER IF NOT EXISTS v2_patch_decisions_no_delete BEFORE DELETE ON v2_patch_decisions
BEGIN SELECT RAISE(ABORT,'immutable v2_patch_decisions'); END;
CREATE TRIGGER IF NOT EXISTS v2_reviews_no_update BEFORE UPDATE ON v2_reviews
BEGIN SELECT RAISE(ABORT,'immutable v2_reviews'); END;
CREATE TRIGGER IF NOT EXISTS v2_reviews_no_delete BEFORE DELETE ON v2_reviews
BEGIN SELECT RAISE(ABORT,'immutable v2_reviews'); END;
CREATE TRIGGER IF NOT EXISTS v2_exports_no_update BEFORE UPDATE ON v2_exports
BEGIN SELECT RAISE(ABORT,'immutable v2_exports'); END;
CREATE TRIGGER IF NOT EXISTS v2_exports_no_delete BEFORE DELETE ON v2_exports
BEGIN SELECT RAISE(ABORT,'immutable v2_exports'); END;

COMMIT;
