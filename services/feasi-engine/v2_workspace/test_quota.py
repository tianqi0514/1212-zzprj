"""One exact, synthetic XLSX quota through the real project, ledger, report and DOCX."""
from io import BytesIO
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from . import artifacts, assets, documents, ledgers, library, quota, release
from .packs import load_pack
from .storage import Problem, Store, access, uid
from .test_intake import _bundle, _xlsx


def sample(value=31001, metric="地上建筑面积（m²）", formula=False):
    parts = _xlsx()
    number = ("<f>1+1</f>" if formula else "") + f"<v>{value}</v>"
    parts[
        "xl/worksheets/sheet3.xml"
    ] = f"""<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
    <sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>班数</t></is></c>
      <c r="B1" t="inlineStr"><is><t>{metric}</t></is></c></row>
    <row r="2"><c r="A2"><v>36</v></c><c r="B2">{number}</c></row>
    <row r="3"><c r="A3"><v>48</v></c><c r="B3"><v>39000</v></c></row>
    </sheetData></worksheet>"""
    return _bundle(parts)


class QuotaTests(unittest.TestCase):
    def setUp(self):
        token = quota._isolated.set(True)
        self.addCleanup(quota._isolated.reset, token)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.writer = "writer"
        self.reviewer = "review"
        for account in (self.writer, self.reviewer):
            self.store.create_user(account, uid())
        self.pack = load_pack("edu-school")
        self.pid = self.store.create_project(
            self.writer,
            dict(
                command_id=uid(), name="合成项目", region="杭州", stage="小学", build_type="新建", baseline="2026-12-12"
            ),
            self.pack,
        )["id"]
        self.store.membership(self.writer, self.pid, self.command(user=self.reviewer, role="reviewer"))
        self.service = ledgers.LedgerService(self.store)
        self.commit([{"field": k, "value": v} for k, v in dict(classes=36, size=50, price=5500).items()])
        self.sid = self.table()

    def command(self, **kwargs):
        return dict(
            command_id=uid(), expected_revision=self.store.projects(self.writer)[0]["revision"], **kwargs
        )

    def table(self, name="合成定额.xlsx", region="杭州", **options):
        sid = assets.ingest(
            self.store, self.writer, self.pid, self.command(kind="standard"), name, sample(**options)
        )["source_id"]
        library.query(
            self.store,
            self.writer,
            self.pid,
            self.command(
                action="tag",
                source_id=sid,
                tags={
                    "region": region,
                    "stage": "小学",
                    "edition": "合成版",
                    "applicability": "相关",
                    "reason": "合成表，用于隔离测试",
                },
            ),
        )
        return sid

    def test_standard_preserves_table_headers_without_introducing_client_values(self):
        with self.store.tx() as db:
            stored = assets.anchors(db, self.pid, self.sid)
            self.assertFalse(any(c["source_id"] == self.sid for c in assets.candidates(db, self.pid)))
        self.assertEqual(stored[1]["header_anchor"], stored[0]["id"])
        client = assets.parse_source("合成定额.xlsx", sample(), pack_id=self.pack["id"])
        reference = assets.parse_source("合成定额.xlsx", sample(), pack_id=self.pack["id"], extract=False)
        self.assertEqual(client["anchors"], reference["anchors"])
        self.assertEqual(stored, reference["anchors"])
        self.assertTrue(client["candidates"])
        self.assertEqual(reference["warnings"], [])
        self.assertEqual(reference["candidates"], [])

    def grant(self, sid=None, **kwargs):
        body = self.command(
            action="approve",
            source_id=sid or self.sid,
            sheet="校舍表",
            nature="新建",
            effective_from="2026-01-01",
            effective_to="",
            reason="仅限本地合成测算",
        )
        return quota.query(self.store, self.reviewer, self.pid, {**body, **kwargs})

    def check(self, **body):
        return quota.query(self.store, self.writer, self.pid, body)

    def commit(self, changes):
        body = self.command(changes=changes)
        preview = self.service.simulate(self.writer, self.pid, body)
        return self.service.commit(
            self.writer,
            self.pid,
            {**body, "preview": preview["preview"], "expires": preview["expires"], "note": "合成试算"},
        )

    def use(self):
        match = self.check()["result"]
        self.assertTrue(match["found"])
        item = match["items"][0]
        return dict(field=match["field"], candidate_id=item["candidate_id"], state="confirmed")

    def test_exact_original_publish_word_replay_and_numeric_replacement(self):
        self.assertFalse(self.check()["result"]["found"])
        self.grant()
        chosen = self.use()
        before = self.command()["expected_revision"]
        trial = self.service.simulate(self.writer, self.pid, self.command(changes=[chosen]))
        self.assertEqual(trial["after"]["values"]["area"], 31001)
        self.assertEqual(trial["after"]["values"]["cost"], 17050.55)
        self.assertEqual(before, self.command()["expected_revision"])
        self.commit([chosen])
        with self.store.tx() as db:
            old = ledgers.read_ledger(db, self.pid)
            self.assertEqual(old["quota"]["cell"], "B2")
            self.assertEqual(old["quota"]["source_id"], self.sid)
            draft = documents.read_draft(db, self.pid)
            section = next(s for s in draft.sections if s.section_id == "sec.03")
            self.assertTrue(any(self.sid in b.source and "31,001" in b.rendered for b in section.blocks))
            audit = release.inspect(db, access(db, self.writer, self.pid))
        emitted = artifacts.publish(
            self.store,
            self.writer,
            self.pid,
            self.command(kind="review", draft_sha256=draft.digest(), audit_sha256=audit.stamp),
        )
        _, data = artifacts.download(self.store, self.writer, self.pid, emitted["export_id"])
        with ZipFile(BytesIO(data)) as docx:
            xml = docx.read("word/document.xml").decode()
            self.assertIn("31,001", xml)
            self.assertIn("合成定额.xlsx", xml)
            self.assertIn("校舍表", xml)
            self.assertIn("B2", xml)
            self.assertIn("合成版", xml)
        self.grant(self.table(value=32000))
        self.commit([self.use()])
        self.assertEqual(self.check(action="replay", version=old["version"])["value"], 31001)
        self.commit([dict(field="area", value=32222)])
        with self.store.tx() as db:
            self.assertNotIn("quota", ledgers.read_ledger(db, self.pid))

    def test_requires_project_scope_date_and_review(self):
        with self.assertRaises(Problem):
            self.check(**self.command(action="approve", source_id=self.sid))
        for patch in ({"nature": "改建"}, {"effective_to": "2026-01-05"}, {"effective_from": "2027-01-01"}):
            with self.assertRaises(Problem):
                self.grant(**patch)
        with self.assertRaises(Problem):
            self.grant(self.table("异地.xlsx", region="北京", value=27500))
        self.assertIsNone(self.check()["result"]["value"])

    def test_cancelled_selection_and_conflict_are_not_usable(self):
        self.grant()
        selected = self.use()
        self.grant(self.table("合成表二.xlsx", value=35000))
        self.assertEqual(self.check()["result"]["state"], "conflict")
        with self.assertRaises(Problem):
            self.commit([selected])
        with self.assertRaises(Problem):
            self.commit([dict(field="classes", value=48), selected])

    def test_revoke_remove_and_reinstate_do_not_revive_approval(self):
        self.grant()
        selected = self.use()
        self.commit([selected])
        with self.store.tx() as db:
            prior = ledgers.read_ledger(db, self.pid)
        self.store.membership(self.writer, self.pid, self.command(user=self.reviewer, role="remove"))
        self.store.membership(self.writer, self.pid, self.command(user=self.reviewer, role="reviewer"))
        with self.assertRaises(Problem):
            self.commit([selected])
        with self.store.tx() as db:
            self.assertNotEqual(
                prior["manifest_sha256"], ledgers.manifest(db, access(db, self.writer, self.pid), self.pack)
            )
        self.grant()
        quota.query(
            self.store,
            self.reviewer,
            self.pid,
            self.command(action="revoke", source_id=self.sid, reason="撤销合成核定"),
        )
        self.assertFalse(self.check()["result"]["found"])
        self.assertEqual(self.check(action="replay", version=2)["value"], 31001)

    def test_scope_and_pending_client_candidate_are_isolated(self):
        library.query(
            self.store,
            self.writer,
            self.pid,
            self.command(action="tag", source_id=self.sid, tags={"industry": "医疗设施"}),
        )
        with self.assertRaises(Problem):
            self.grant()
        library.query(
            self.store,
            self.writer,
            self.pid,
            self.command(action="tag", source_id=self.sid, tags={"industry": self.pack["title"]}),
        )
        self.grant()
        assets.ingest(
            self.store,
            self.writer,
            self.pid,
            self.command(kind="client"),
            "项目方案.txt",
            "项目地上建筑面积 28000 ㎡".encode(),
        )
        with self.store.tx() as db:
            facts = ledgers.current_facts(db, self.pid, self.pack)
            self.assertEqual(facts["area"]["state"], "missing")
            self.assertTrue(
                any(c["field"] == "area" and c["value"] == 28000 for c in assets.candidates(db, self.pid))
            )

    def test_modified_original_stops_preview_and_commit(self):
        self.grant()
        selected = self.use()
        body = self.command(changes=[selected])
        view = self.service.simulate(self.writer, self.pid, body)
        with self.store.tx() as db:
            source = next(s for s in assets.catalog(db, self.pid) if s["source_id"] == self.sid)
        path = self.store.root / "assets" / self.pid / source["sha256"]
        original = path.read_bytes()
        path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        with self.assertRaises(Problem):
            self.service.commit(
                self.writer,
                self.pid,
                {**body, "preview": view["preview"], "expires": view["expires"], "note": "模拟拒绝"},
            )
        path.write_bytes(original)
        with self.store.tx(True) as db:
            db.execute(
                "UPDATE v2_anchors SET content=json_set(content,'$.text','更改的行') WHERE source_id=? AND anchor_id='a2'",
                (self.sid,),
            )
        with self.assertRaises(Problem):
            self.commit([selected])

    def test_hidden_authorization_and_uncertain_rows_not_usable(self):
        self.grant()
        selected = self.use()
        library.query(
            self.store,
            self.writer,
            self.pid,
            self.command(action="tag", source_id=self.sid, tags={"enabled": False}),
        )
        with self.assertRaises(Problem):
            self.commit([selected])
        for opts in ({"metric": "总建筑面积（㎡）"}, {"metric": "地上建筑面积（公顷）"}, {"formula": True}):
            sid = self.table("无效.xlsx", **opts)
            with self.assertRaises(Problem):
                self.grant(sid)
