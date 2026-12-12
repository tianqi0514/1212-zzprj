"""Deterministic worker acceptance. The fake completion and token counter never call a model."""
import json
import tempfile
import time
import unittest

from . import documents
from .jobs import JobService, candidate
from .jobs_model import Budget, Bundle, Reply
from .ledgers import LedgerService, read_ledger
from .storage import Problem, Store, uid
from .packs import load_pack
from v2_harness.context import Snippet

VALID = json.dumps(
    {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "请结合任务书复核建设规模。"}]}],
    },
    ensure_ascii=False,
)


class Fake:
    def __init__(self, pid):
        self.allowed_projects = {pid}
        self.budget = Budget(1000000, 400000, 200000, 100000, 0)
        self.calls = []
        self.action = lambda: VALID

    def model(self, route):
        return "fake-" + route

    def count(self, route, messages):
        return sum(len(m.content) + 8 for m in messages) + 5

    def complete(self, route, messages, maximum, timeout):
        self.calls.append((route, messages, maximum))
        return Reply(self.action(), self.count(route, messages), 25, 0)


class JobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.store.create_user("writer", uid(), first=True)
        self.pack = load_pack("edu-school")
        self.pid = self.store.create_project(
            "writer", dict(name="隔离样本", command_id=uid()), self.pack
        )["id"]
        self.revision = 0
        self.ls = LedgerService(self.store)
        self.freeze(
            dict(
                classes=36,
                size=50,
                land=32000,
                area=28000,
                price=5500,
                total_floors=6,
                highest_teaching_floor=4,
            )
        )
        self.fake = Fake(self.pid)
        self.worker = JobService(self.store, gateway=self.fake, isolated=True)

    def body(self, **data):
        return dict(command_id=uid(), expected_revision=self.revision, **data)

    def freeze(self, values):
        body = self.body(
            changes=[{"field": k, "value": v} for k, v in values.items()], note="合成任务书"
        )
        result = self.ls.commit(
            "writer", self.pid, {**body, **self.ls.simulate("writer", self.pid, body)}
        )
        self.revision = result["revision"]
        ok = self.ls.confirm("writer", self.pid, self.body(ledger_sha256=result["sha256"]))
        self.revision = ok["revision"]

    def submit(self, kind="write", section_id="sec.03", scope="pilot"):
        body = self.body(kind=kind, scope=scope, section_id=section_id)
        result = self.worker.submit("writer", self.pid, body)
        self.assertEqual(result, self.worker.submit("writer", self.pid, body))
        self.revision = result["revision"]
        self.jid = result["job_id"]

    def read(self, after=0):
        return self.worker.get("writer", self.pid, self.jid, after=after)

    def drain(self):
        for _ in range(40):
            if not self.worker.run_once():
                return
        self.fail("queue did not drain")

    def accept(self, sid):
        def action(ctx):
            doc = candidate(ctx, self.jid, sid)
            self.assertEqual(doc["type"], "doc")
            d = documents.read_draft(ctx.db, ctx.pid)
            result = documents.edit_section(
                ctx,
                self.pack,
                read_ledger(ctx.db, ctx.pid),
                sid,
                dict(draft_version=d.draft_version, content=doc),
            )
            return {"draft_version": result.draft_version}

        self.revision = self.store.command("writer", self.pid, "accept", self.body(), action)[
            "revision"
        ]

    def test_dependency_recalculation_resume_and_accept_two_siblings(self):
        self.submit(section_id=None)
        self.assertTrue(self.worker.run_once())
        current = self.read()
        self.assertEqual(current["tasks"][0]["status"], "candidate")
        self.assertEqual(current["tasks"][1]["status"], "queued")
        self.assertTrue(current["tasks"][0]["recalculated"])
        last = current["events"][-1]["seq"]
        self.worker = JobService(self.store, gateway=self.fake, isolated=True)
        self.drain()
        result = self.read(after=last)
        self.assertTrue(all(event["seq"] > last for event in result["events"]))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            [t["section_id"] for t in result["tasks"]],
            ["sec.03", "sec.05.2.2", "sec.05.2.3", "sec.07", "sec.09"],
        )
        self.accept("sec.03")
        self.accept("sec.05.2.2")
        with self.assertRaises(Problem):
            self.accept("sec.03")

    def test_reconfirm_invalidates_previous_work_and_binds_both_snapshots(self):
        from .ledgers import contract
        from .storage import digest
        self.submit()
        self.drain()
        with self.store.tx() as db:
            before = contract(db, self.pid)
            ledger = read_ledger(db, self.pid)
        stamps = before["body"]["contracts"]
        self.assertEqual(stamps["facts"]["snapshot"]["facts"], ledger["facts"])
        self.assertEqual(stamps["outline"]["snapshot"]["sections"], self.pack["sections"])
        for stamp in stamps.values():
            self.assertEqual(stamp["sha256"], digest(stamp["snapshot"]))
        for revoked in [True, False]:
            res = self.ls.confirm("writer", self.pid,
                                  self.body(ledger_sha256=ledger["sha256"], revoke=revoked))
            self.revision = res["revision"]
        with self.store.tx() as db:
            after = contract(db, self.pid)
        self.assertNotEqual(before["sha256"], after["sha256"])
        self.assertEqual(stamps, after["body"]["contracts"])
        with self.assertRaises(Problem):
            self.accept("sec.03")

    def test_two_repairs_then_escalate_and_block_descendants(self):
        self.fake.action = lambda: "{}"
        self.submit(section_id=None)
        self.drain()
        result = self.read()
        self.assertEqual([name for name, *_ in self.fake.calls], ["fast", "fast", "fast", "strong"])
        self.assertEqual(result["tasks"][0]["status"], "manual")
        self.assertEqual(result["tasks"][1]["status"], "blocked")
        self.assertEqual(result["usage"]["output_tokens"], 100)
        with self.store.tx() as db:
            self.assertEqual(documents.read_draft(db, self.pid).draft_version, 1)

    def test_cancel_while_request_in_flight_rejects_late_candidate(self):
        self.submit()

        def callback():
            result = self.worker.cancel("writer", self.pid, self.jid, self.body())
            self.revision = result["revision"]
            return VALID

        self.fake.action = callback
        self.drain()
        result = self.read()
        self.assertEqual(result["status"], "cancelled")
        self.assertIsNone(result["tasks"][0]["candidate"])
        with self.assertRaises(Problem):
            self.accept("sec.03")

    def test_budget_and_provider_timeout_preserve_reservation(self):
        def timeout():
            raise TimeoutError("sensitive text must not escape")

        self.fake.action = timeout
        self.submit()
        self.drain()
        result = self.read()
        self.assertEqual(result["status"], "manual")
        self.assertGreater(result["usage"]["reserved"], 0)
        self.assertNotIn("sensitive text", str(result))
        self.fake.budget = Budget(1, 1, 1, 1, 0)
        self.submit()
        self.drain()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(self.read()["status"], "manual")

    def test_offline_and_actor_isolation(self):
        self.worker = JobService(self.store)
        self.submit()
        self.drain()
        self.assertEqual(self.read()["status"], "manual")
        self.submit("check")
        self.drain()
        self.assertEqual(self.read()["status"], "completed")
        self.assertFalse(self.fake.calls)
        with self.assertRaises(Problem):
            self.worker.get("outsider", self.pid, self.jid, after=0)

    def test_changed_ledger_and_rejected_external_scope(self):
        self.submit()
        self.freeze({"classes": 48})
        self.drain()
        self.assertEqual(self.read()["status"], "stale")
        self.fake.allowed_projects.clear()
        self.submit()
        self.drain()
        self.assertEqual(self.read()["status"], "manual")
        self.assertFalse(self.fake.calls)

    def test_real_planner_hard_limit_and_fake_blind_input_isolation(self):
        self.worker = JobService(
            self.store,
            gateway=self.fake,
            isolated=True,
            context_loader=lambda *args: Bundle(
                clauses=(Snippet("c1", "x" * 7000),), required=("c1",)
            ),
        )
        self.submit()
        self.drain()
        self.assertEqual(self.read()["status"], "manual")
        self.assertFalse(self.fake.calls)
        self.worker = JobService(
            self.store,
            gateway=self.fake,
            isolated=True,
            context_loader=lambda *args: Bundle(
                clauses=(Snippet("c1", "模拟规则，最大容量为五组。"),),
                required=("c1",),
                subject="测试对象",
                expected="符合",
            ),
        )
        self.fake.action = lambda: json.dumps(
            {"outcome": "不符合", "evidence": ["c1"], "reason": "超过测试上限"}
        )
        self.submit("blind")
        self.drain()
        self.assertEqual(self.fake.calls[0][0], "strong")
        messages = str(self.fake.calls[0][1])
        self.assertNotIn("合成任务书", messages)
        self.assertNotIn("expected", messages)
        self.assertNotIn("隔离样本", messages)
        self.assertEqual(self.read()["status"], "manual")

    def test_worker_runs_from_service(self):
        self.submit("check")
        self.worker.start()
        self.addCleanup(self.worker.stop)
        for _ in range(80):
            if self.read()["status"] == "completed":
                return
            time.sleep(0.025)
        self.fail("worker timed out")

    def test_stale_candidate_cannot_replace_a_local_edit(self):
        self.submit()
        self.drain()

        def edit(ctx):
            draft = documents.read_draft(ctx.db, ctx.pid)
            return documents.as_json(
                documents.edit_section(
                    ctx,
                    self.pack,
                    read_ledger(ctx.db, ctx.pid),
                    "sec.03",
                    dict(draft_version=draft.draft_version, content=json.loads(VALID)),
                )
            )

        saved = self.store.command("writer", self.pid, "hand", self.body(), edit)
        self.revision = saved["revision"]
        with self.assertRaises(Problem) as conflict:
            self.accept("sec.03")
        self.assertEqual(conflict.exception.status, 409)
        with self.store.tx() as db:
            self.assertEqual(documents.read_draft(db, self.pid).digest(), saved["sha256"])

    def test_single_section_does_not_bypass_failed_prerequisite(self):
        def edit(ctx):
            draft = documents.read_draft(ctx.db, ctx.pid)
            return documents.as_json(
                documents.edit_section(
                    ctx,
                    self.pack,
                    read_ledger(ctx.db, ctx.pid),
                    "sec.03",
                    dict(draft_version=draft.draft_version, content=dict(type="doc", content=[])),
                )
            )

        self.revision = self.store.command("writer", self.pid, "empty", self.body(), edit)[
            "revision"
        ]
        self.submit(section_id="sec.07")
        self.drain()
        result = self.read()
        self.assertEqual(result["tasks"][0]["status"], "blocked")
        self.assertEqual(result["tasks"][-1]["status"], "blocked")
        self.assertFalse(self.fake.calls)

    def test_worker_crash_before_dispatch_recovers_only_safe_work(self):
        self.submit("check")
        self.worker._claim()
        with self.store.tx(True) as db:
            db.execute("UPDATE v2_job_tasks SET deadline=0 WHERE job_id=?", (self.jid,))
        self.worker = JobService(self.store, isolated=True)
        self.drain()
        self.assertEqual(self.read()["status"], "completed")
        self.assertTrue(any("恢复" in e["message"] for e in self.read()["events"]))

    def test_count_drift_and_fake_injection_fail_closed(self):
        with self.assertRaises(ValueError):
            JobService(self.store, gateway=self.fake)
        self.fake.complete = lambda *args: Reply(VALID, 1, 30)
        self.submit()
        self.drain()
        result = self.read()
        self.assertEqual(result["status"], "manual")
        self.assertEqual(result["usage"]["input_tokens"], 1)
        self.assertIsNone(result["tasks"][0]["candidate"])

    def test_reject_model_output_with_raw_operations_or_new_fields(self):
        from .jobs_model import proposal, Repair

        with self.store.tx() as db:
            original = next(
                s for s in documents.read_draft(db, self.pid).sections if s.section_id == "sec.03"
            )
        spec = next(s for s in self.pack["sections"] if s["id"] == "sec.03")
        for part in (
            dict(type="image", attrs={"src": "external"}),
            dict(type="metric", attrs={"field": "price"}),
            dict(type="text", text="本次确定为48班。"),
            dict(type="text", text="</p>"),
            dict(type="source", attrs={"sourceId": "fake", "anchorId": "aa"}),
        ):
            with self.assertRaises(Repair):
                proposal(
                    json.dumps(dict(type="doc", content=[dict(type="paragraph", content=[part])])),
                    spec,
                    original,
                )

    def test_real_authorized_clauses_then_withdrawn_reviewer(self):
        from .assets import ingest
        from .ledgers import freeze, current_facts
        from .storage import digest, encode

        text = "测试条款，容量最多五组。"
        self.store.create_user("expert", uid())
        self.revision = self.store.membership(
            "writer", self.pid, self.body(user="expert", role="reviewer")
        )["revision"]
        record = ingest(
            self.store, "writer", self.pid, self.body(kind="standard"), "示例.txt", text.encode()
        )
        self.revision = record["revision"]

        def bind(ctx):
            sid = ctx.db.execute(
                "SELECT source_id FROM v2_assets WHERE project_id=?", (ctx.pid,)
            ).fetchone()[0]
            rule = dict(
                section_id="sec.03",
                anchor_id="a1",
                text_sha256=digest(text.encode()),
                slot="clause",
                subject="试验对象",
                expected="不符合",
                outbound=True,
            )
            ctx.db.execute(
                """INSERT INTO v2_rule_approvals(project_id,approval_id,source_id,rule_code,
                  rule_json,rule_sha256,expert_id) VALUES(?,?,?,?,?,?,?)""",
                (ctx.pid, "r1", sid, "writing_context", encode(rule), digest(rule), "expert"),
            )
            ctx.db.execute("INSERT INTO v2_ledger_rules VALUES(?,2,'r1')", (ctx.pid,))
            return freeze(ctx, self.pack, current_facts(ctx.db, ctx.pid, self.pack), "已核定范围")

        result = self.store.command("writer", self.pid, "bind", self.body(), bind)
        self.revision = result["revision"]
        self.revision = self.ls.confirm(
            "writer", self.pid, self.body(ledger_sha256=result["sha256"])
        )["revision"]
        self.fake.action = lambda: json.dumps(dict(outcome="不符合", evidence=["r1"], reason="超过限定组数"))
        self.submit("blind")
        self.drain()
        self.assertEqual(self.read()["tasks"][0]["status"], "reviewed")
        self.assertIn(text, str(self.fake.calls[0]))
        self.assertNotIn("expected", str(self.fake.calls[0]))
        self.revision = self.store.membership(
            "writer", self.pid, self.body(user="expert", role="remove")
        )["revision"]
        self.submit("blind")
        self.drain()
        self.assertEqual(self.read()["status"], "manual")
        self.assertEqual(len(self.fake.calls), 1)

    def test_cancellation_discards_unadopted_proposals(self):
        self.submit()
        self.drain()
        self.assertEqual(self.read()["tasks"][0]["status"], "candidate")
        self.revision = self.worker.cancel("writer", self.pid, self.jid, self.body())["revision"]
        with self.assertRaises(Problem):
            self.accept("sec.03")
        self.assertIsNone(self.read()["tasks"][0]["candidate"])
