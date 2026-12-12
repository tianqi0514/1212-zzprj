"""Project upload, evidence and integrity tests. Every test owns a disposable directory."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .assets import anchors, candidates, catalog, download, ingest, is_current
from .storage import Problem, Store, access, digest, uid

PACK = {"id": "edu-school", "title": "学校"}


class AssetTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.store = Store(self.root)
        self.store.create_user("writer", uid(), first=True)
        self.pid = self.project()

    def project(self, pack=PACK):
        return self.store.create_project(
            "writer", dict(command_id=uid(), name="合成项目"), pack
        )["id"]

    def upload(
        self,
        text="建设规模 31 班",
        name="任务书.txt",
        revision=0,
        kind="client",
        actor="writer",
        key=None,
        pid=None,
    ):
        body = dict(command_id=key or uid(), expected_revision=revision, kind=kind)
        return ingest(self.store, actor, pid or self.pid, body, name, text.encode())

    def choose(self, revision, *fields):
        # Simulate an authorized upstream decision, not an implicit upload confirmation.
        def select(ctx):
            for key in fields:
                cid = next(
                    c["candidate_id"]
                    for c in candidates(ctx.db, ctx.pid)
                    if c["field"] == key
                )
                ctx.db.execute(
                    "INSERT INTO v2_fact_decisions VALUES(?,?,?,'confirmed',?,?)",
                    (ctx.pid, key, ctx.revision, cid, "核对后采用"),
                )
            return {}

        self.store.command(
            "writer",
            self.pid,
            "decisions",
            dict(command_id=uid(), expected_revision=revision),
            select,
        )

    def latest(self, field):
        with self.store.tx() as db:
            row = db.execute(
                """SELECT * FROM v2_fact_decisions WHERE project_id=? AND fact_key=?
                          ORDER BY work_revision DESC LIMIT 1""",
                (self.pid, field),
            ).fetchone()
            disputed = db.execute(
                """SELECT candidate_id FROM v2_disputes
                            WHERE project_id=? AND fact_key=? AND work_revision=?""",
                (self.pid, field, row["work_revision"]),
            ).fetchall()
            return row["state"], row["candidate_id"], len(disputed)

    def test_restart_original_anchor_candidate_and_hash_chain(self):
        text = "\n".join("第 %d 段" % n for n in range(12)) + "\n学校计划办学规模 31 班"
        result = self.upload(text)
        db2 = Store(self.root)
        sid = result["source_id"]
        self.assertEqual(
            download(db2, "writer", self.pid, sid), ("任务书.txt", text.encode())
        )
        with db2.tx() as db:
            files = catalog(db, self.pid)
            self.assertEqual([f["version"] for f in files], [1])
            self.assertEqual(files[0]["sha256"], digest(text.encode()))
            snippets = anchors(db, self.pid, sid)
            self.assertEqual([s["line"] for s in snippets], list(range(1, 14)))
            (candidate,) = candidates(db, self.pid)
            self.assertEqual(candidate["value"], 31)
            row = db.execute(
                "SELECT locator,quote_sha256 FROM v2_candidates"
            ).fetchone()
            loc = json.loads(row["locator"])
            self.assertEqual(snippets[-1]["id"], loc["anchor_id"])
            self.assertEqual(
                snippets[-1]["text"][loc["start"] : loc["end"]], loc["raw"]
            )
            self.assertEqual(digest(loc["raw"].encode()), row["quote_sha256"])
        self.assertEqual(self.latest("classes"), ("missing", None, 0))

    def test_duplicate_replay_does_not_move_head(self):
        key = uid()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.upload(key=key), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertFalse(results[0]["duplicate"])
        duplicate = self.upload(name="重命名.txt", revision=1)
        self.assertEqual(duplicate, dict(results[0], duplicate=True))
        with self.assertRaises(Problem):
            self.upload(name="其他类型.txt", kind="report", revision=1)
        with self.assertRaises(Problem):
            self.upload(text="另一个请求 28 班", key=key)
        with self.store.tx() as db:
            self.assertEqual(len(catalog(db, self.pid)), 1)
            self.assertEqual(access(db, "writer", self.pid)["revision"], 1)
            self.assertEqual(len(candidates(db, self.pid)), 1)
        self.assertEqual(len(list((self.root / "assets" / self.pid).iterdir())), 1)

    def test_version_invalidates_only_selected_source_and_keeps_old_download(self):
        old = self.upload("31班，每班43人，地上建筑面积33,333㎡。")
        self.choose(1, "classes", "size", "area")
        new = self.upload("新意见 28班，每班43人。", revision=2)
        self.assertEqual(self.latest("classes"), ("conflict", None, 2))
        self.assertEqual(self.latest("size"), ("missing", None, 2))
        self.assertEqual(self.latest("area"), ("missing", None, 1))
        with self.store.tx() as db:
            self.assertFalse(is_current(db, self.pid, old["source_id"]))
            self.assertTrue(is_current(db, self.pid, new["source_id"]))
            self.assertEqual([f["version"] for f in catalog(db, self.pid)], [2, 1])
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        self.assertIn(
            "31班",
            download(self.store, "writer", self.pid, old["source_id"])[1].decode(),
        )

    def test_multiple_candidates_and_later_dispute_are_merged(self):
        self.upload("31班，备选28班，每班43人")
        self.assertEqual(self.latest("classes"), ("conflict", None, 2))
        self.choose(1, "classes", "size")
        self.upload("支持31班，每班43人", name="补充意见.txt", revision=2)
        self.assertEqual(self.latest("classes")[0], "confirmed")
        self.upload("40班或41班", name="甲方意见.txt", revision=3)
        self.assertEqual(self.latest("classes"), ("conflict", None, 3))
        self.upload("32班", name="汇报稿.txt", revision=4)
        self.assertEqual(self.latest("classes"), ("conflict", None, 4))
        self.assertEqual(self.latest("size")[0], "confirmed")

    def test_non_client_documents_never_fill_project_facts(self):
        self.upload("某案例16班", name="案例.txt", kind="report")
        self.upload("某样册24班", name="样册.txt", kind="standard", revision=1)
        with self.store.tx() as db:
            self.assertEqual(len(catalog(db, self.pid)), 2)
            self.assertFalse(candidates(db, self.pid))
            self.assertFalse(db.execute("SELECT 1 FROM v2_fact_decisions").fetchone())

    def test_project_and_membership_scope_before_conversion(self):
        self.store.create_user("other", uid())
        sid = self.upload()["source_id"]
        with patch("v2_workspace.assets.parse_source") as convert:
            with self.assertRaises(Problem) as denied:
                self.upload("新材料", actor="other", revision=1)
            self.assertEqual(denied.exception.status, 404)
            convert.assert_not_called()
        with self.assertRaises(Problem):
            download(self.store, "other", self.pid, sid)
        other = self.project()
        with self.assertRaises(Problem):
            download(self.store, "writer", other, sid)
        other_id = self.upload(pid=other)["source_id"]
        self.assertNotEqual(other_id, sid)
        self.store.membership(
            "writer",
            self.pid,
            dict(user="other", role="reader", command_id=uid(), expected_revision=1),
        )
        self.assertEqual(download(self.store, "other", self.pid, sid)[0], "任务书.txt")
        with self.assertRaises(Problem) as blocked:
            self.upload("新增文件", actor="other", revision=2)
        self.assertEqual(blocked.exception.status, 403)

    def test_reject_invalid_bytes_and_rollback_on_storage_error(self):
        for name in ["../任务书.txt", "伪装.docx"]:
            with self.assertRaises(Problem) as invalid:
                self.upload(name=name)
            self.assertEqual(invalid.exception.status, 422)
        with patch("v2_workspace.assets.os.fsync", side_effect=OSError()):
            with self.assertRaises(Problem):
                self.upload()
        self.assertEqual(list((self.root / "assets" / self.pid).iterdir()), [])
        with self.store.tx() as db:
            self.assertEqual(access(db, "writer", self.pid)["revision"], 0)
            self.assertEqual(catalog(db, self.pid), [])
        self.assertEqual(self.upload()["revision"], 1)

    def test_school_and_park_scopes_do_not_cross(self):
        pid = self.project({"id": "demo-park", "title": "产业园区"})
        self.upload(
            "厂房数量 4 栋，每栋建筑面积 2,125 ㎡，预计出租率 0%，厂房建安单价 3,100 元/㎡。旧小学 31 班", pid=pid
        )
        with self.store.tx() as db:
            self.assertEqual(
                [(c["field"], c["value"]) for c in candidates(db, pid)],
                [
                    ("buildings", 4),
                    ("unit_area", 2125),
                    ("occupancy", 0),
                    ("unit_cost", 3100),
                ],
            )
            self.assertEqual(candidates(db, self.pid), [])

    def test_corrupted_or_replaced_blob_is_never_served(self):
        sid = self.upload()["source_id"]
        blob = next((self.root / "assets" / self.pid).iterdir())
        same_size = b"x" * blob.stat().st_size
        blob.write_bytes(same_size)
        with self.assertRaises(Problem):
            download(self.store, "writer", self.pid, sid)
        blob.unlink()
        blob.symlink_to(self.root / "missing")
        with self.assertRaises(Problem):
            download(self.store, "writer", self.pid, sid)
        with self.assertRaises(Problem):
            self.upload(revision=1)

    def test_no_write_through_symlink(self):
        wrong = self.root / "unrelated"
        wrong.mkdir()
        (self.root / "assets").symlink_to(wrong, target_is_directory=True)
        with self.assertRaises(Problem):
            self.upload()
        self.assertEqual(list(wrong.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
