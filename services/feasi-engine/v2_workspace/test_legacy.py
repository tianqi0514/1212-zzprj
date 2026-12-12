"""Disposable synthetic legacy rehearsal. No prior customer database is accepted."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from . import legacy, legacy_backup as vault, assets, documents, ledgers
from .storage import Problem, Store, uid


class LegacyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.live = legacy.fixture(self.root / "old")
        self.addCleanup(self.live.close)
        self.key = vault.key()
        self.bundle = self.root / "sealed"
        self.old = self.root / "restored"
        self.pid = legacy.PILOT

    def prepare(self):
        self.snapshot = vault.backup(self.root / "old", self.bundle, self.key)
        restored = vault.restore(self.bundle, self.old, self.key)
        self.assertEqual(self.snapshot, restored)
        self.store = Store(self.root / "shadow")
        self.store.create_user("owner", uid(), first=True)
        self.drill = legacy.Migration(self.store, "owner", self.old, restored)
        self.drill.stage(self.pid)

    def test_wal_files_hashes_authentication_and_fresh_paths(self):
        self.assertGreater((self.root / "old" / "archive.db-wal").stat().st_size, 0)
        self.prepare()
        self.assertEqual(self.snapshot["rows"][self.pid]["project_facts"], 4)
        self.assertEqual(len(self.snapshot["files"]), 4)
        for sealed in self.bundle.iterdir():
            self.assertNotIn("合成任务书".encode(), sealed.read_bytes())
        with self.assertRaises(Problem):
            vault.restore(self.bundle, self.root / "wrong", vault.key())
        with self.assertRaises(Problem):
            vault.restore(self.bundle, self.old, self.key)
        encrypted = next(f for f in self.bundle.iterdir() if f.name != "manifest")
        encrypted.write_bytes(encrypted.read_bytes()[:-1] + bytes([encrypted.read_bytes()[-1] ^ 1]))
        with self.assertRaises(Problem):
            vault.restore(self.bundle, self.root / "tampered", self.key)
        self.assertFalse((self.root / "tampered").exists())

    def test_cutover_only_after_pause_and_replay(self):
        self.prepare()
        epoch = self.drill.epoch(self.pid)
        self.assertTrue(self.drill.check_legacy_job(self.pid, epoch))
        with self.assertRaises(Problem):
            self.drill.convert(self.pid)
        self.drill.pause(self.pid)
        with self.assertRaises(Problem):
            self.drill.check_legacy_job(self.pid, epoch)
        with ThreadPoolExecutor(2) as pool:
            first, retry = pool.map(self.drill.convert, [self.pid, self.pid])
        self.assertEqual(first, retry)
        self.assertEqual(first["revision"], 1)
        self.assertEqual(first["seats"], 1800)
        self.assertGreaterEqual(len(first["pending"]), 2)
        with self.store.tx() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM v2_commands").fetchone()[0], 1)
            ledger = ledgers.read_ledger(db, self.pid)
            self.assertEqual(ledger["facts"]["size"]["state"], "assumed")
            self.assertEqual(ledger["facts"]["classes"]["state"], "confirmed")
            self.assertEqual(ledger["facts"]["land"]["state"], "missing")
            self.assertEqual(ledger["facts"]["area"]["state"], "missing")
            self.assertIsNone(ledger["calculation"]["values"]["cost"])
            section = next(
                s for s in documents.read_draft(db, self.pid).sections if s.section_id == "sec.03"
            )
            self.assertEqual([b.rendered for b in section.blocks], ["合成旧稿正文", "合成受保护段落"])
            self.assertEqual(section.blocks[-1].version, 3)
            self.assertTrue(
                all(
                    b.stale and json.loads(b.source)["attrs"]["owner"] == "human"
                    for b in section.blocks
                )
            )
            self.assertEqual(
                [r[0] for r in db.execute("SELECT to_writer FROM v2_transitions ORDER BY id")],
                ["paused", "v2"],
            )
            for table in (
                "v2_rule_approvals",
                "v2_reviews",
                "v2_contracts",
                "v2_exports",
                "v2_patches",
            ):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)
        source = ledger["facts"]["classes"]["source_id"]
        self.assertIn("36 班", assets.download(self.store, "owner", self.pid, source)[1].decode())
        self.drill.pause(self.pid)
        self.drill.rollback(self.pid)
        with self.assertRaises(Problem):
            self.drill.check_legacy_job(self.pid, epoch)
        self.assertTrue(self.drill.check_legacy_job(self.pid, self.drill.epoch(self.pid)))
        with self.assertRaises(Problem):
            self.store.archive(
                "owner", self.pid, dict(expected_revision=1, command_id=uid(), archived=True)
            )

    def test_new_write_blocks_reversal_and_verified_rescue(self):
        self.prepare()
        self.drill.pause(self.pid)
        self.drill.convert(self.pid)
        ledgers.LedgerService(self.store).lock(
            "owner", self.pid, "classes", dict(expected_revision=1, command_id=uid(), locked=True)
        )
        self.drill.pause(self.pid)
        with self.assertRaises(Problem):
            self.drill.rollback(self.pid)
        with self.assertRaises(Problem):
            ledgers.LedgerService(self.store).lock(
                "owner", self.pid, "size", dict(expected_revision=2, command_id=uid(), locked=True)
            )
        restored = self.drill.rescue(
            self.pid, self.root / "rescue", self.root / "verify", vault.key()
        )
        self.assertEqual(restored["rows"][self.pid]["v2_commands"], 2)
        with Store(self.root / "verify").tx() as db:
            self.assertEqual(ledgers.list_locks(db, self.pid), {"classes": "owner"})
            self.assertEqual(db.execute("SELECT writer FROM v2_work").fetchone()[0], "paused")

    def test_midway_failure_rolls_back_only_this_project(self):
        self.prepare()
        self.drill.stage(legacy.OTHER)
        self.drill.pause(self.pid)
        with patch.object(documents, "_save", side_effect=RuntimeError("模拟中止")):
            with self.assertRaises(RuntimeError):
                self.drill.convert(self.pid)
        with self.store.tx() as db:
            self.assertEqual(
                dict(db.execute("SELECT project_id,writer FROM v2_work")),
                {self.pid: "paused", legacy.OTHER: "legacy"},
            )
            self.assertEqual(db.execute("SELECT count(*) FROM v2_sources").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM v2_commands").fetchone()[0], 0)
        self.assertEqual(self.drill.convert(self.pid)["revision"], 1)

    def test_drift_and_unauthorized_owner(self):
        self.prepare()
        with self.assertRaises(Problem):
            legacy.Migration(self.store, "stranger", self.old, self.snapshot).pause(self.pid)
        self.drill.pause(self.pid)
        with closing(sqlite3.connect(self.old / "archive.db")) as db, db:
            db.execute("UPDATE section_blocks SET locked=0")
        with self.assertRaises(Problem):
            self.drill.convert(self.pid)

    def test_replay_rejects_changed_script_or_target_schema(self):
        self.prepare()
        self.drill.pause(self.pid)
        self.drill.convert(self.pid)
        with patch.object(self.drill, "script", "0" * 64), self.assertRaises(Problem):
            self.drill.convert(self.pid)
        with self.store.tx(True) as db:
            db.execute("CREATE TABLE accidental_leftover(id TEXT)")
        with self.assertRaises(RuntimeError):
            self.drill.convert(self.pid)

    def test_changed_legacy_schema_never_stages(self):
        self.live.execute("ALTER TABLE project_sources ADD COLUMN extra TEXT")
        self.live.commit()
        with self.assertRaises(Problem):
            self.prepare()
        self.assertFalse(self.store.projects("owner"))

    def test_broken_ledger_never_upgrades(self):
        self.live.execute("UPDATE project_ledgers SET ledger_sha256=?", ("0" * 64,))
        self.live.commit()
        self.prepare()
        self.drill.pause(self.pid)
        with self.assertRaises(Problem):
            self.drill.convert(self.pid)


def run_case(case: dict) -> dict:
    if case["action"] != "rollback_writer":
        raise ValueError("Unsupported migration operation")
    result = legacy.exercise(**case["input"])
    return {
        key: result[key]
        for key in ("dual_write", "late_job_committed", "old_snapshot_readable", "history_preserved")
    }


class WriterTests(unittest.TestCase):
    def test_late_command_and_routes(self):
        for n in (0, 1):
            result = legacy.exercise(committed_v2_writes=n)
            self.assertTrue(result["history_preserved"] and result["old_snapshot_readable"])
            self.assertFalse(result["late_job_committed"] or result["dual_write"])
            gates = [(p["legacy"], p["v2"]) for p in result["permissions"]]
            self.assertEqual(gates, [(False, True), (False, False), (n == 0, False)])
