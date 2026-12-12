"""Synthetic, disposable originals only. No service endpoint or external client."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from v2_knowledge import Binding, Grant
from . import assets, library
from .storage import Problem, Store, digest, uid


class LibraryTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(root.name)
        self.store.create_user("owner", uid(), first=True)
        self.pid = self.store.create_project(
            "owner",
            dict(name="合成检索", command_id=uid()),
            dict(id="edu-school", title="学校"),
        )["id"]
        self.sid = self.upload(
            "合成标准.txt", "2.1.20 其他示例\n2.1.2 教学用房核对示例\n条文说明\n2.1.2 说明示例"
        )

    def command(self):
        return dict(
            command_id=uid(),
            expected_revision=self.store.projects("owner")[0]["revision"],
        )

    def upload(self, name, text, kind="standard"):
        return assets.ingest(
            self.store,
            "owner",
            self.pid,
            {**self.command(), "kind": kind},
            name,
            text.encode(),
        )["source_id"]

    def search(self, **body):
        return library.query(self.store, "owner", self.pid, body)

    def tag(self, sid, **tags):
        return self.search(**self.command(), action="tag", source_id=sid, tags=tags)

    def test_local_exact_original_and_explanation(self):
        self.upload("项目资料.md", "教学用房个人资料", "client")
        report = self.upload("合成报告.txt", "教学用房写法示例", "report")
        r = self.search(query="教学用房")
        self.assertEqual(r["sidecar"], "disabled")
        self.assertEqual([hit["anchor_id"] for hit in r["results"]], ["a2"])
        (hit,) = r["results"]
        self.assertFalse(hit["citable"])
        detail = self.search(
            action="open",
            source_id=self.sid,
            anchor_id="a2",
            text_sha256=hit["text_sha256"],
        )
        self.assertEqual(detail["text"], "2.1.2 教学用房核对示例")
        self.assertEqual(detail["related"][0]["anchor_id"], "a4")
        r = self.search(filters={"article": "2.1.2"})
        self.assertEqual([h["part"] for h in r["results"]], ["正文", "条文说明"])
        r = self.search(kind="report", query="教学用房")
        self.assertEqual([h["source_id"] for h in r["results"]], [report])
        self.assertFalse(r["results"][0]["citable"])
        self.assertEqual(self.command()["expected_revision"], 3)

    def test_tags_do_not_authorize_other_sources_or_cite(self):
        second = self.upload("合成附册.txt", "3.3.3 合成使用示例")
        self.tag(second, common=True)
        self.tag(
            self.sid,
            region="甲地",
            stage="小学",
            industry="学校",
            discipline="建筑",
            edition="合成版",
            applicability="相关",
            reason="人工核对",
        )
        r = self.search(query="教学用房", scope="common")
        self.assertTrue(r["expanded"])
        self.assertEqual(r["total"], 1)
        self.assertFalse(r["results"][0]["citable"])
        self.assertFalse(self.search(query="教学用房", filters={"region": "乙地"})["results"])
        self.assertEqual(
            self.search(
                filters={
                    "stage": "小学",
                    "discipline": "建筑",
                    "coverage": "可检索",
                    "edition": "合成版",
                    "applicability": "相关",
                }
            )["total"],
            4,
        )
        with self.assertRaises(Problem):
            self.tag(self.sid, approved=True)
        with self.assertRaises(Problem):
            self.tag(self.sid, applicability="强制")
        with self.assertRaises(Problem):
            self.search(kind="client")

    def test_permissions_rechecked_at_open_and_expansion(self):
        self.store.create_user("guest", uid())

        def guest(**body):
            return library.query(self.store, "guest", self.pid, body)

        with self.assertRaises(Problem):
            guest()
        self.store.membership(
            "owner", self.pid, dict(self.command(), user="guest", role="reader")
        )
        self.assertEqual(guest()["total"], 4)
        with self.assertRaises(Problem):
            guest(
                **self.command(),
                action="tag",
                source_id=self.sid,
                tags={"common": True}
            )
        self.tag(self.sid, enabled=False)
        self.assertEqual(guest(query="教学用房", scope="common")["documents"], [])
        with self.assertRaises(Problem):
            guest(action="open", source_id=self.sid, anchor_id="a2")
        self.tag(self.sid, enabled=True)
        self.store.membership(
            "owner", self.pid, dict(self.command(), user="guest", role="remove")
        )
        with self.assertRaises(Problem):
            guest(action="open", source_id=self.sid, anchor_id="a2")

    def test_retracted_standard_cannot_create_new_reference_or_support_release(self):
        from . import validation, documents
        from .ledgers import LedgerService, read_ledger
        from .packs import load_pack
        service = LedgerService(self.store)
        body = dict(self.command(), changes=[{"field":"classes", "value":36}])
        preview = service.simulate("owner", self.pid, body)
        service.commit("owner", self.pid, dict(body, preview=preview["preview"],
                                              expires=preview["expires"], note="隔离取值"))
        def insert(ctx):
            d = documents.read_draft(ctx.db, ctx.pid)
            doc = next(s for s in documents.as_json(d)["sections"] if s["id"] == "sec.03")["content"]
            doc["content"].append({"type":"paragraph", "content":[
                {"type":"text", "text":"“2.1.2 教学用房核对示例”"},
                {"type":"source", "attrs":{"sourceId":self.sid, "anchorId":"a2"}}]})
            documents.edit_section(ctx, load_pack("edu-school"), read_ledger(ctx.db, ctx.pid),
                                   "sec.03", dict(draft_version=d.draft_version, content=doc))
            return {}
        self.store.command("owner", self.pid, "edit", self.command(), insert)
        with self.store.tx() as db:
            self.assertTrue(validation._resolve_sources(db, self.pid)(self.sid, "a2")["valid"])
        self.tag(self.sid, enabled=False)
        with self.assertRaises(Problem) as rejected:
            self.store.command("owner", self.pid, "edit", self.command(), insert)
        self.assertEqual(rejected.exception.status, 409)
        with self.store.tx() as db:
            self.assertFalse(validation._resolve_sources(db, self.pid)(self.sid, "a2")["valid"])

    def test_revision_and_source_integrity(self):
        self.tag(self.sid, common=True, region="旧标签")
        sid = self.upload("合成标准.txt", "1.1.1 换版示例")
        r = self.search()
        self.assertEqual(r["total"], 1)
        self.assertFalse(r["documents"][0]["region"])
        with self.assertRaises(Problem):
            self.search(action="open", source_id=self.sid, anchor_id="a1")
        with self.assertRaises(Problem):
            self.search(
                action="open", source_id=sid, anchor_id="a1", text_sha256="0" * 64
            )
        original = (
            Path(self.store.root) / "assets" / self.pid / r["documents"][0]["sha256"]
        )
        original.unlink()
        with self.assertRaises(Problem):
            self.search(action="open", source_id=sid, anchor_id="a1")
        with self.store.tx(True) as db:
            db.execute(
                "UPDATE v2_anchors SET content=json_set(content,'$.text','假摘录') WHERE source_id=?",
                (sid,),
            )
        with self.assertRaises(Problem):
            self.search()

    def test_optional_recall_binds_local_authorized_anchor_and_falls_back(self):
        doc = self.search()["documents"][0]
        source = self.sid

        class Transport:
            def post(self, path, payload, **kw):
                self.payload = payload
                if self.timeout:
                    raise TimeoutError
                hit = dict(knowledge_id="d", id="c", content="合成主题")
                return 200, json.dumps(dict(success=True, data=[hit, hit])).encode()

        transport = Transport()

        def grant(scope, query_id):
            binding = Binding(
                "d", "c", digest("合成主题".encode()), source + ":a2", doc["sha256"]
            )
            return Grant(scope, query_id, "已审主题", "kb", "p1", (binding,))

        def run():
            return library.query(
                self.store,
                "owner",
                self.pid,
                {"query": "其他示例"},
                sidecar=library.Sidecar("scope", "topic", grant, transport),
            )

        transport.timeout = True
        r = run()
        self.assertEqual(r["sidecar"], "timeout")
        self.assertEqual(r["total"], 1)
        transport.timeout = False
        r = run()
        self.assertEqual(transport.payload["query_text"], "已审主题")
        self.assertEqual([h["channel"] for h in r["results"]], ["local", "candidate"])
        self.tag(self.sid, enabled=False)
        self.assertEqual(run()["total"], 0)
        self.assertEqual(run()["sidecar"], "denied")

    def test_paging_and_non_project_source(self):
        with self.assertRaises(Problem):
            self.search(action="open", source_id=uid(), anchor_id="a1")
        for bad in (True, -1, "10"):
            with self.assertRaises(Problem):
                self.search(offset=bad)
        self.upload("合成附册.txt", "\n".join("合成长文第%d行" % i for i in range(31)))
        r = self.search(query="合成长文")
        page = self.search(query="合成长文", offset=len(r["results"]))
        self.assertEqual(len(r["results"]) + len(page["results"]), 31)
        self.assertEqual(page["results"][-1]["anchor_id"], "a31")
