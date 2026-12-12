-- Artifacts and their anchor maps are registered atomically, under the same
-- project and sealed draft as 001's v2_exports. No public filesystem paths.
CREATE TABLE v2_artifacts (
 project_id TEXT, document_id TEXT, export_id TEXT, work_revision INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('review','brief','request','final')),
 mapping TEXT NOT NULL CHECK(json_type(mapping)='object'),
 mapping_sha256 TEXT NOT NULL CHECK(length(mapping_sha256)=64),
 issue_sha256 TEXT NOT NULL CHECK(length(issue_sha256)=64),
 bytes BLOB NOT NULL CHECK(length(bytes)>0),
 PRIMARY KEY(project_id, document_id, export_id),
 FOREIGN KEY(project_id,document_id,export_id) REFERENCES v2_exports,
 FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TABLE v2_feedback (
 project_id TEXT,document_id TEXT,export_id TEXT, fingerprint TEXT, work_revision INTEGER NOT NULL,
 content TEXT NOT NULL CHECK(json_type(content)='object'),
 PRIMARY KEY(project_id,fingerprint),
 FOREIGN KEY(project_id,document_id,export_id) REFERENCES v2_artifacts,
 FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TABLE v2_feedback_actions (
 project_id TEXT, fingerprint TEXT, work_revision INTEGER,
 status TEXT NOT NULL CHECK(status IN ('resolved','dismissed','reopened')),
 note TEXT NOT NULL CHECK(length(trim(note))>0), draft_sha256 TEXT NOT NULL, block_id TEXT,
 PRIMARY KEY(project_id,fingerprint,work_revision),
 FOREIGN KEY(project_id,fingerprint) REFERENCES v2_feedback,
 FOREIGN KEY(project_id,work_revision) REFERENCES v2_commands
) WITHOUT ROWID;
CREATE TRIGGER v2_artifact_no_update BEFORE UPDATE ON v2_artifacts
BEGIN SELECT RAISE(ABORT,'immutable artifact'); END;
CREATE TRIGGER v2_artifact_no_delete BEFORE DELETE ON v2_artifacts
BEGIN SELECT RAISE(ABORT,'immutable artifact'); END;
CREATE TRIGGER v2_feedback_no_update BEFORE UPDATE ON v2_feedback
BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
CREATE TRIGGER v2_feedback_no_delete BEFORE DELETE ON v2_feedback
BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
CREATE TRIGGER v2_feedback_actions_no_update BEFORE UPDATE ON v2_feedback_actions
BEGIN SELECT RAISE(ABORT,'immutable feedback_actions'); END;
CREATE TRIGGER v2_feedback_actions_no_delete BEFORE DELETE ON v2_feedback_actions
BEGIN SELECT RAISE(ABORT,'immutable feedback_actions'); END;
CREATE TRIGGER v2_contracts_no_update BEFORE UPDATE ON v2_contracts
BEGIN SELECT RAISE(ABORT,'immutable contracts'); END;
CREATE TRIGGER v2_contracts_no_delete BEFORE DELETE ON v2_contracts
BEGIN SELECT RAISE(ABORT,'immutable contracts'); END;
CREATE TRIGGER v2_results_no_update BEFORE UPDATE ON v2_results
BEGIN SELECT RAISE(ABORT,'immutable results'); END;
CREATE TRIGGER v2_results_no_delete BEFORE DELETE ON v2_results
BEGIN SELECT RAISE(ABORT,'immutable results'); END;
