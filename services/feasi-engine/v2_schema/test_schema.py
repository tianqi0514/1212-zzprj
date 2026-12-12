"""Run on synthetic in-memory SQLite only. No file paths are opened as databases."""
import sqlite3
import unittest
from pathlib import Path

SQL = Path(__file__).with_name("001.sql").read_text(encoding="utf-8")
A, B, C, D = (letter * 64 for letter in "abcd")


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.q = self.db.execute
        self.db.executescript("""
            CREATE TABLE projects(id TEXT PRIMARY KEY);
            INSERT INTO projects VALUES('p'),('other');
        """)
        self.db.executescript(SQL)
        self.q("INSERT INTO v2_work VALUES('p','v2',0), ('other','legacy',0)")
        self.command(1)
        self.db.commit()

    def command(self, rev):
        self.q("INSERT INTO v2_commands VALUES('p',?,?,?,'u','t')", (rev, str(rev), A))

    def reject(self, sql, args=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.q(sql, args)

    def ledger(self):
        self.q("INSERT INTO v2_ledgers VALUES('p',1,1,?,?,'{}')", (A, B))

    def draft(self):
        self.ledger()
        self.q("INSERT INTO v2_blocks VALUES('p','d',?,'b','s',0,1,?,'table','{}','text',0)", (C, D))
        self.q("INSERT INTO v2_drafts VALUES('p','d',1,1,?,1,?,?,'[{}]')", (C, A, B))
        self.db.commit()

    def test_retry_and_foreign_keys(self):
        self.db.executescript(SQL)
        self.assertEqual(self.q("PRAGMA foreign_keys").fetchone(), (1,))
        self.assertEqual(self.q("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertEqual(self.q("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.q("SELECT count(*) FROM projects").fetchone(), (2,))
        self.assertEqual(self.q("SELECT count(*) FROM v2_commands").fetchone(), (1,))

    def test_revision_writer_and_transaction_rollback(self):
        self.reject("INSERT INTO v2_commands VALUES('other',1,'z',?,'u','t')", (A,))
        self.reject("INSERT INTO v2_commands VALUES('p',1,'new',?,'u','t')", (A,))
        self.reject("INSERT INTO v2_commands VALUES('p',2,'1',?,'u','t')", (B,))
        self.reject("UPDATE v2_work SET work_revision=3 WHERE project_id='p'")
        self.command(2)
        self.db.rollback()
        self.assertEqual(self.q("SELECT work_revision FROM v2_work WHERE project_id='p'").fetchone(), (1,))

    def test_evidence_and_scope(self):
        self.q("INSERT INTO v2_sources VALUES('p','s','pack','ref',?)", (A,))
        insert = "INSERT INTO v2_candidates VALUES(?, 'x',?,'s','t:r1',?,'36','班','v1')"
        self.reject(insert, ("other", "a", A))
        self.q(insert, ("p", "a", A))
        fact = "INSERT INTO v2_fact_decisions VALUES('p','x',?,?,?,'reason')"
        self.reject(fact, (1, "confirmed", "a"))
        self.reject(fact, (1, "conflict", None))
        self.q(fact, (1, "assumed", "a"))
        self.command(2)
        self.q("INSERT INTO v2_sources VALUES('p','m','client','ref',?)", (B,))
        self.q("INSERT INTO v2_candidates VALUES('p','x','b','m','p1',?,'48','班','v1')", (B,))
        self.q(fact, (2, "conflict", None))
        self.command(3)
        self.q(fact, (3, "confirmed", "b"))
        self.reject("DELETE FROM v2_candidates")

    def test_approved_rules_only_and_sealed_ledger(self):
        link = "INSERT INTO v2_ledger_rules VALUES('p',1,'r')"
        self.reject(link)
        self.q("INSERT INTO v2_sources VALUES('p','s','standard','ref',?)", (A,))
        rule = "INSERT INTO v2_rule_approvals VALUES('p','r','s','r1','{}',?,?,'t')"
        self.reject(rule, (A, ""))
        self.q(rule, (A, "expert"))
        self.q(link)
        self.ledger()
        self.db.commit()
        self.reject("UPDATE v2_ledgers SET snapshot_json='[]'")
        self.reject("DELETE FROM v2_ledgers")
        self.reject("INSERT OR REPLACE INTO v2_ledgers VALUES('p',1,1,?,?,'{}')", (B, B))
        self.reject("INSERT INTO v2_ledger_rules VALUES('p',1,'more')")

    def test_orphan_block_rejected_at_commit(self):
        self.q("INSERT INTO v2_blocks VALUES('p','d',?,'x','s',0,1,?,'table','{}','x',0)", (C, D))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_patch_identity_and_final_review(self):
        self.draft()
        self.reject("UPDATE v2_blocks SET rendered='changed'")
        self.reject("INSERT INTO v2_blocks VALUES('p','d',?,'y','s',1,1,?,'table','{}','x',0)", (C, D))
        patch = "INSERT INTO v2_patches VALUES('p','d','a',?,'b',1,?,'new')"
        self.reject(patch, (C, A))
        self.q(patch, (C, D))
        self.q("INSERT INTO v2_exports VALUES('p','d','r',?,'review',NULL,NULL,?,'file','t')", (C, B))
        final = "INSERT INTO v2_exports VALUES('p','d','f',?,'final','sign',1,?,'file','t')"
        self.q("INSERT INTO v2_reviews VALUES('p','d','sign',?,1,'expert',1,'{}')", (C,))
        self.reject(final, (C, B))
        self.q("INSERT INTO v2_patch_decisions VALUES('p','d','a',1,'rejected')")
        self.reject(final.replace("'sign'", "'unknown'"), (C, B))
        self.reject(final.replace("'sign',1", "'sign',NULL"), (C, B))
        self.q(final, (C, B))
        self.reject("DELETE FROM v2_exports")

    def test_stale_draft_cannot_export(self):
        self.draft()
        self.command(2)
        self.q("INSERT INTO v2_ledgers VALUES('p',2,2,?,?,'{}')", (C, A))
        self.reject("INSERT INTO v2_exports VALUES('p','d','r',?,'review',NULL,NULL,?,'file','t')", (C, B))
        self.reject("INSERT INTO v2_drafts VALUES('p','d',2,2,?,2,?,?,'[]')", (D, A, B))
