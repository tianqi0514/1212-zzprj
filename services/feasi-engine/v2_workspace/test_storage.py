import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from .storage import Store, Problem, access, uid
from pathlib import Path

PACK = {"id": "edu-school", "title": "学校"}


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = Store(self.path)
        self.password = uid()
        self.db.create_user("writer", self.password, first=True)
        self.db.create_user("reader", uid())
        self.payload = {"command_id": uid(), "name": "测试项目"}
        self.pid = self.db.create_project("writer", self.payload, PACK)["id"]

    def test_restart_checks_schema_and_history(self):
        self.assertEqual(
            self.pid,
            Store(self.path).create_project("writer", self.payload, PACK)["id"],
        )
        with self.db.tx(True) as db:
            db.execute("DROP INDEX v2_expiry")
        with self.assertRaisesRegex(RuntimeError, "结构"):
            Store(self.path)

    def test_login_session_and_revocation(self):
        with self.assertRaises(Problem):
            self.db.create_user("ghost", uid(), first=True)
        with self.assertRaises(Problem):
            self.db.login("writer", "wrong")
        token = self.db.login("writer", self.password)
        self.assertEqual(Store(self.path).session(token), "writer")
        self.db.logout(token)
        self.assertIsNone(self.db.session(token))

    def test_scope_and_roles(self):
        self.assertEqual(self.db.projects("reader"), [])
        with self.assertRaises(Problem) as error:
            self.db.members("reader", self.pid)
        self.assertEqual(error.exception.status, 404)
        invite = dict(
            command_id=uid(), expected_revision=0, user="reader", role="reader"
        )
        self.db.membership("writer", self.pid, invite)
        self.assertEqual(self.db.projects("reader")[0]["id"], self.pid)
        with self.assertRaises(Problem) as error:
            self.db.archive(
                "reader",
                self.pid,
                dict(command_id=uid(), expected_revision=1, archived=True),
            )
        self.assertEqual(error.exception.status, 403)
        self.db.archive(
            "writer",
            self.pid,
            dict(command_id=uid(), expected_revision=1, archived=True),
        )
        self.assertFalse(self.db.projects("reader"))
        with self.assertRaises(Problem):
            self.db.membership(
                "writer",
                self.pid,
                {
                    **invite,
                    "role": "remove",
                    "command_id": uid(),
                    "expected_revision": 2,
                },
            )
        self.db.archive(
            "writer",
            self.pid,
            dict(command_id=uid(), expected_revision=2, archived=False),
        )
        self.db.membership(
            "writer",
            self.pid,
            {**invite, "role": "remove", "command_id": uid(), "expected_revision": 3},
        )
        with self.db.tx() as db:
            with self.assertRaises(Problem):
                access(db, "reader", self.pid)

    def test_race_replay_and_rollback(self):
        cmd = dict(command_id=uid(), expected_revision=0, user="reader", role="reader")
        with ThreadPoolExecutor(max_workers=3) as pool:
            out = list(
                pool.map(
                    lambda _: self.db.membership("writer", self.pid, cmd), range(3)
                )
            )
        self.assertEqual([o["revision"] for o in out], [1, 1, 1])
        with self.assertRaises(Problem):
            self.db.membership("writer", self.pid, {**cmd, "role": "editor"})
        with self.assertRaises(Problem):
            self.db.membership("writer", self.pid, {**cmd, "command_id": uid()})
        with self.assertRaises(Problem):
            self.db.membership(
                "writer",
                self.pid,
                {**cmd, "command_id": uid(), "expected_revision": 1, "role": "owner"},
            )
        with self.db.tx() as db:
            self.assertEqual(access(db, "writer", self.pid)["revision"], 1)
            self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE v2_work SET work_revision=5")
