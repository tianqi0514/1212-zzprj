"""Evidence captured from synthetic pages and local text. No external OCR or model."""
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
import shutil
import unittest

from . import assets, manual_evidence
from .httpd import workspace
from .storage import Problem, uid
from .test_intake import Image, _pdf
from .test_release import Scenario


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Scenario(tmp.name)
        self.store, self.user, self.pid = self.app.store, self.app.author, self.app.pid

    def upload(self, name, data, kind="client"):
        with patch("v2_workspace.intake_pages._recognize", return_value=("", None, "")):
            sid = assets.ingest(
                self.store, self.user, self.pid, self.app.command(kind=kind), name, data
            )["source_id"]
        with self.store.tx() as db:
            asset = next(a for a in assets.catalog(db, self.pid) if a["source_id"] == sid)
            anchors = assets.anchors(db, self.pid, sid)
        self.assertTrue(anchors)
        a = anchors[-1]
        command = self.app.command(
            source_id=sid,
            source_sha256=asset["sha256"],
            anchor_id=a["id"],
            anchor_sha256=a["text_sha256"],
            field="classes",
            value=48,
            quote="实用容量48班",
        )
        if a.get("page"):
            command.update(page=a["page"], box=[0.2, 0.25, 0.5, 0.1])
        else:
            command.update(start=a["text"].find(command["quote"]))
        return command, anchors

    def save(self, body):
        return manual_evidence.record(self.store, self.user, self.pid, body)

    def test_text_selection_must_be_exact_authorized_and_current(self):
        cmd, anchors = self.upload("任务书.txt", "😊 实用容量48班".encode())
        self.assertEqual(cmd["start"], 2)
        for change in (
            dict(start=1),
            dict(value=4),
            dict(quote="实用容量4", value=4),
            dict(quote="容量49班", value=49),
            dict(anchor_id="missing"),
            dict(field="seats"),
            dict(value=True),
            dict(value=48.11),
            dict(box=[0, 0, 1, 1]),
            dict(source_sha256="f" * 64),
            dict(anchor_sha256="f" * 64),
            dict(expected_revision=0),
        ):
            with self.subTest(change=change), self.assertRaises(Problem):
                self.save({**cmd, **change})
        for who in ("synthetic-reader", "not-a-member"):
            with self.assertRaises(Problem):
                manual_evidence.record(self.store, who, self.pid, cmd)
        self.save(cmd)
        with self.assertRaises(Problem):
            self.save({**cmd, "value": 1})
        self.upload("任务书.txt", "新项目说明，原值撤销。".encode())
        with self.assertRaises(Problem):
            self.save({**cmd, **self.app.command()})

    def test_clipping_a_decimal_or_unit_does_not_create_false_evidence(self):
        for pos, original in enumerate(("实用容量48人", "实用容量48.6班", "实用容量48,000班")):
            cmd, _ = self.upload(f"边界{pos}.txt", original.encode())
            with self.subTest(original=original), self.assertRaises(Problem):
                self.save({**cmd, "start": 4, "quote": "48"})

    def test_conflict_does_not_replace_ledger_or_lock_in_a_value(self):
        cmd, _ = self.upload("项目说明.txt", "实用容量48班".encode())
        self.app.seed()
        initial = self.app.get().draft.digest()
        self.save({**cmd, **self.app.command()})
        fresh = workspace(self.store, self.user, self.pid)
        self.assertEqual(fresh["facts"]["classes"]["state"], "conflict")
        self.assertIsNone(fresh["working"]["values"]["seats"])
        self.assertEqual(fresh["ledger"]["calculation"]["values"]["seats"], 1800)
        self.assertFalse(fresh["confirmed"])
        self.assertEqual(fresh["draft"]["sha256"], initial)

    def test_standard_or_report_cannot_become_client_evidence(self):
        for kind in ("standard", "report"):
            cmd, _ = self.upload(kind + ".txt", ("实用容量48班 " + kind).encode(), kind)
            with self.assertRaises(Problem):
                self.save(cmd)

    @unittest.skipUnless(Image, "需要 Pillow")
    def test_scanned_pages_bound_to_immutable_evidence_and_reused_in_ledger(self):
        blob = BytesIO()
        Image.new("RGB", (36, 24), "white").save(
            blob, "TIFF", save_all=True, append_images=[Image.new("RGB", (24, 42), "red")]
        )
        cmd, anchors = self.upload("扫描件.tiff", blob.getvalue())
        sid = cmd["source_id"]
        self.assertEqual(cmd["page"], 2)
        self.assertTrue(anchors[1]["manual"])
        image = manual_evidence.page(self.store, "synthetic-reader", self.pid, sid, 2)
        with Image.open(BytesIO(image)) as preview:
            self.assertEqual((preview.format, preview.size), ("PNG", (24, 42)))
        for page in (0, 3, True, -1):
            with self.assertRaises(Problem):
                manual_evidence.page(self.store, self.user, self.pid, sid, page)
        with self.assertRaises(Problem):
            manual_evidence.page(self.store, "not-a-member", self.pid, sid, 2)
        for invalid in (
            dict(page=1),
            dict(page=True),
            dict(box=None),
            dict(box=[0, 0, 1, 0]),
            dict(box=[0, 0.2, 0.4, 0.9]),
            dict(box=[-0.1, 0, 0.1, 0.2]),
            dict(box=[True, 0, 0.1, 0.2]),
            dict(quote="实用容量48人"),
            dict(quote="实用容量148班"),
        ):
            with self.assertRaises(Problem):
                self.save({**cmd, **invalid})
        result = self.save(cmd)
        self.assertEqual(self.save(cmd), result)
        anchor = result["anchor"]
        self.assertEqual(anchor["box"], cmd["box"])
        self.assertEqual(anchor["parent_id"], anchors[-1]["id"])
        with self.store.tx() as db:
            items = assets.anchors(db, self.pid, sid)
            self.assertEqual([a for a in items if not a.get("manual_entry")], anchors)
            self.assertEqual(len(items), 3)
            self.assertEqual(assets.candidates(db, self.pid), [result["candidate"]])
        self.assertEqual(assets.download(self.store, self.user, self.pid, sid)[1], blob.getvalue())
        draft = workspace(self.store, self.user, self.pid)
        self.assertIsNone(draft["ledger"])
        self.assertEqual(draft["facts"]["classes"]["state"], "missing")
        proposal = self.app.command(
            changes=[dict(field="classes", candidate_id=result["candidate"]["candidate_id"])]
        )
        trial = self.app.service.simulate(self.user, self.pid, proposal)
        self.app.service.commit(self.user, self.pid, {**proposal, **trial, "note": "核对合成扫描件"})
        fresh = workspace(self.store, self.user, self.pid)
        self.assertEqual(fresh["ledger"]["facts"]["classes"]["anchor_id"], anchor["id"])
        self.assertEqual(fresh["ledger"]["facts"]["classes"]["value"], 48)
        self.assertFalse(any(i["code"] == "FACT_EVIDENCE_REQUIRED" for i in self.app.get().issues))
        with self.assertRaises(Problem):
            self.save(
                {
                    **cmd,
                    **self.app.command(),
                    "anchor_id": anchor["id"],
                    "anchor_sha256": anchor["text_sha256"],
                }
            )

    @unittest.skipUnless(
        Image and shutil.which("pdfinfo") and shutil.which("pdftoppm"), "需要 Poppler 和 Pillow"
    )
    def test_pdf_uses_only_requested_page(self):
        cmd, anchors = self.upload("合成.pdf", _pdf())
        image = manual_evidence.page(self.store, self.user, self.pid, cmd["source_id"], cmd["page"])
        with Image.open(BytesIO(image)) as preview:
            self.assertEqual(preview.format, "PNG")
            self.assertLessEqual(max(preview.size), 1800)
        self.assertEqual(self.save(cmd)["anchor"]["page"], len(anchors))
