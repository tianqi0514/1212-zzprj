"""Authorization and blind-job integration with an offline fake, never a model."""
import json
import unittest

from . import assets, curation, jobs_model, library, test_jobs
from .ledgers import read_ledger
from .storage import Problem, digest, uid

CLAUSE = "2.1.1 合成条文，测试样本最多三十个班。"
EXAMPLE = "先说明边界，再复核专业接口。"
PRIVATE = "范本内容不得发送"


class CurationTests(unittest.TestCase):
    def setUp(self):
        fx = self.fx = test_jobs.JobTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        fx.store.create_user("expert", uid())
        self.role("reviewer")
        self.standard = self.upload(
            "测试标准.txt", "standard", CLAUSE + "\n条文说明\n2.1.1 仅为说明。"
        )
        self.report = self.upload(
            "示例报告.txt", "report", PRIVATE + EXAMPLE + " test@example.com"
        )
        self.spec = next(s for s in fx.pack["sections"] if s["id"] == "sec.03")
        self.clause = dict(
            action="approve",
            slot="clause",
            source_id=self.standard,
            anchor_id="a1",
            text_sha256=digest(CLAUSE.encode()),
            section_id="sec.03",
            edition="合成版",
            subject_key="classes",
            expected="不符合",
            outbound=True,
            reason="仅供复核人查看",
        )
        self.example = dict(
            action="approve",
            slot="example",
            source_id=self.report,
            anchor_id="a1",
            text_sha256=digest((PRIVATE + EXAMPLE + " test@example.com").encode()),
            section_id="sec.03",
            edition="试用版",
            excerpt=EXAMPLE,
            redacted=True,
            outbound=True,
            reason="人工复核范例",
        )

    def role(self, role):
        fx = self.fx
        fx.revision = fx.store.membership(
            "writer", fx.pid, fx.body(user="expert", role=role)
        )["revision"]

    def upload(self, name, kind, value):
        fx = self.fx
        reply = assets.ingest(
            fx.store, "writer", fx.pid, fx.body(kind=kind), name, value.encode()
        )
        fx.revision = reply["revision"]
        return reply["source_id"]

    def call(self, **kwargs):
        fx = self.fx
        return curation.query(fx.store, "expert", fx.pid, kwargs or {"action": "list"})

    def approve(self, body):
        fx = self.fx
        cmd = fx.body(**body)
        reply = self.call(**cmd)
        self.assertEqual(reply, self.call(**cmd))
        fx.revision = reply["revision"]
        return reply["approval_id"]

    def bundle(self, version=None):
        fx = self.fx
        with fx.store.tx() as db:
            ledger = read_ledger(db, fx.pid, version)
            return ledger, jobs_model.default_bundle(db, fx.pid, ledger, self.spec)

    def test_real_seal_write_vs_blind_and_revoke(self):
        fx = self.fx
        with fx.store.tx() as db:
            self.assertEqual(curation.binding(db, fx.pid), {})
        clause = self.approve(self.clause)
        self.approve(self.example)
        self.assertEqual([r["state"] for r in self.call()["items"]], ["pending"] * 2)
        self.assertNotIn("expected", json.dumps(self.call()))
        with self.assertRaises(jobs_model.Manual):
            self.bundle()
        fx.freeze({})
        ledger, bundle = self.bundle()
        self.assertNotIn("expected", str(ledger))
        self.assertEqual(bundle.required, (clause,))
        self.assertEqual(bundle.examples[0].text, EXAMPLE)
        self.assertEqual([r["state"] for r in self.call()["items"]], ["sealed"] * 2)
        write = jobs_model.plan(fx.fake, "fast", "write", ledger, self.spec, bundle, "")
        self.assertIn(EXAMPLE, str(write.messages))
        self.assertNotIn(PRIVATE, str(write.messages))
        fx.fake.action = lambda: json.dumps(
            dict(outcome="不符合", evidence=[clause], reason="测试上限")
        )
        fx.submit("blind")
        fx.drain()
        self.assertEqual(fx.read()["tasks"][0]["status"], "reviewed")
        prompt = str(fx.fake.calls[0])
        self.assertIn(CLAUSE, prompt)
        for forbidden in (
            PRIVATE,
            EXAMPLE,
            "仅供复核人查看",
            "合成任务书",
            "测试标准.txt",
            "expected",
            "隔离样本",
        ):
            self.assertNotIn(forbidden, prompt)
        fx.submit("blind")
        fx.revision = self.call(
            **fx.body(action="revoke", approval_id=clause, reason="收回许可")
        )["revision"]
        with self.assertRaises(jobs_model.Manual):
            self.bundle()
        fx.drain()
        self.assertEqual(len(fx.fake.calls), 1)
        with fx.store.tx() as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM v2_ledger_rules WHERE project_id=? AND ledger_version=2",
                    (fx.pid,),
                ).fetchone()[0],
                2,
            )

    def test_only_authorized_reviewer_specific_current_body(self):
        fx = self.fx
        other = fx.store.create_project(
            "writer", dict(command_id=uid(), name="隔离乙"), fx.pack
        )["id"]
        foreign = assets.ingest(
            fx.store,
            "writer",
            other,
            dict(command_id=uid(), expected_revision=0, kind="standard"),
            "测试标准.txt",
            CLAUSE.encode(),
        )["source_id"]
        for body in ({"action": "list"}, fx.body(**self.clause)):
            with self.assertRaises(Problem) as failure:
                curation.query(fx.store, "writer", fx.pid, body)
            self.assertEqual(failure.exception.status, 403)
        for bad in (
            dict(source_id=foreign),
            dict(source_id=self.report),
            dict(section_id="bad"),
            dict(text_sha256="x"),
            dict(subject_key="正文粘贴"),
            dict(outbound=False),
            dict(anchor_id="a3", text_sha256=digest("2.1.1 仅为说明。".encode())),
        ):
            with self.assertRaises(Problem):
                self.approve({**self.clause, **bad})
        for bad in (
            dict(redacted=False),
            dict(excerpt="非原文"),
            dict(excerpt="test@example.com"),
        ):
            with self.assertRaises(Problem):
                self.approve({**self.example, **bad})
        self.assertFalse(self.call()["items"])

    def test_file_version_change_and_missing_original(self):
        self.approve(self.clause)
        fx = self.fx
        fx.freeze({})
        with fx.store.tx() as db:
            sha = next(
                d["sha256"]
                for d in assets.catalog(db, fx.pid)
                if d["source_id"] == self.standard
            )
        (fx.store.root / "assets" / fx.pid / sha).write_bytes(b"damaged")
        with self.assertRaises(jobs_model.Manual):
            self.bundle()
        self.upload("测试标准.txt", "standard", "2.1.1 合成修订条文。")
        self.assertEqual(self.call()["items"][0]["state"], "invalid")
        with self.assertRaises(Problem):
            self.approve(self.clause)

    def test_removal_and_reinstatement_do_not_revive_grants(self):
        self.approve(self.clause)
        self.fx.freeze({})
        self.role("remove")
        self.role("reviewer")
        self.assertEqual(self.call()["items"][0]["state"], "invalid")
        with self.assertRaises(jobs_model.Manual):
            self.bundle()
        self.approve(self.clause)
        self.fx.freeze({})
        self.assertTrue(self.bundle()[1].clauses)
        for enabled in (False, True):
            fx = self.fx
            result = library.query(
                fx.store,
                "writer",
                fx.pid,
                fx.body(
                    action="tag", source_id=self.standard, tags={"enabled": enabled}
                ),
            )
            fx.revision = result["revision"]
        with self.assertRaises(jobs_model.Manual):
            self.bundle()

    def test_ledger_renewal_is_explicit_and_no_resurrection(self):
        fx = self.fx
        self.approve(self.clause)
        fx.freeze({})
        fx.freeze({"classes": 48})
        with self.assertRaises(jobs_model.Manual):
            self.bundle(2)
        with self.assertRaises(jobs_model.Manual):
            self.bundle()
        replacement = self.approve(self.clause)
        fx.freeze({})
        self.assertEqual(self.bundle()[1].required, (replacement,))
        fx.revision = self.call(
            **fx.body(action="revoke", approval_id=replacement, reason="撤销")
        )["revision"]
        self.assertEqual(self.call()["items"], [])
        fx.freeze({})
        self.assertEqual(self.bundle()[1].required, ())
