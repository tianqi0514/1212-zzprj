"""Real isolated project, versioned writing, roles and Word release. No professional signing."""
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from . import artifacts, documents, ooxml, release
from .ledgers import LedgerService, read_ledger
from .ooxml_parts import W, WATERMARK
from .packs import load_pack
from .storage import Store, access, Problem, uid, encode
from .test_ooxml import feedback_fixture
from .test_packs import SUITE


class Scenario:
    def __init__(self, directory, pack="edu-school"):
        self.store = Store(directory)
        self.service = LedgerService(self.store)
        self.author = "synthetic-writer"
        self.pack = load_pack(pack)
        for name in (
            self.author,
            "synthetic-review",
            "synthetic-approve",
            "synthetic-reader",
        ):
            self.store.create_user(name, uid())
        self.pid = self.store.create_project(
            self.author, {"name": "发布验收（合成资料）", "command_id": uid()}, self.pack
        )["id"]
        for name, role in [
            ("review", "reviewer"),
            ("approve", "approver"),
            ("reader", "reader"),
        ]:
            self.store.membership(
                self.author, self.pid, self.command(user="synthetic-" + name, role=role)
            )

    def command(self, **data):
        return dict(
            command_id=uid(),
            expected_revision=self.store.projects(self.author)[0]["revision"],
            **data
        )

    def get(self):
        with self.store.tx() as db:
            return release.inspect(db, access(db, self.author, self.pid))

    def stamp(self, **data):
        current = self.get()
        return self.command(
            audit_sha256=current.stamp, draft_sha256=current.draft.digest(), **data
        )

    def set_values(self, values):
        proposal = self.command(
            changes=[{"field": k, "value": v} for k, v in values.items()]
        )
        result = self.service.simulate(self.author, self.pid, proposal)
        state = self.service.commit(
            self.author,
            self.pid,
            {
                **proposal,
                "preview": result["preview"],
                "expires": result["expires"],
                "note": "合成隔离项目自行录入",
            },
        )
        self.service.confirm(
            self.author, self.pid, self.command(ledger_sha256=state["sha256"])
        )

    def seed(self, complete=False):
        values = dict(classes=36, size=50, area=28000, price=5500, land=32000)
        if complete:
            values.update(total_floors=6, highest_teaching_floor=4)
        if self.pack["id"] == "demo-park":
            values = dict(buildings=4, unit_area=4900, unit_cost=3600, occupancy=75)
        self.set_values(values)

    def write_book(self):
        for spec in self.pack["sections"]:
            sid = spec["id"]
            with self.store.tx() as db:
                draft = documents.read_draft(db, self.pid)
            section = next(s for s in draft.sections if s.section_id == sid)
            blocks = [
                json.loads(b.source) for b in section.blocks if b.rendered.strip()
            ]
            blocks.append(
                {
                    "type": "paragraph",
                    "content": [
                        {
                            "type": "text",
                            "text": spec["title"].split(" ", 1)[-1]
                            + "采用独立的合成项目边界，仅供隔离验收。",
                        }
                    ],
                }
            )
            body = self.command(
                draft_version=draft.draft_version,
                content={"type": "doc", "content": blocks},
            )

            def edit(ctx):
                doc = documents.edit_section(
                    ctx, self.pack, read_ledger(ctx.db, self.pid), sid, body
                )
                return {"version": doc.draft_version}

            self.store.command(self.author, self.pid, "edit", body, edit)

    def attest(self, op):
        actor = {
            "complete": self.author,
            "review": "synthetic-review",
            "withdraw-review": "synthetic-review",
        }.get(op, "synthetic-approve")
        return release.decide(
            self.store,
            actor,
            self.pid,
            self.stamp(
                action=op, items=[], no_applicable=True, reason="隔离测试无真实适用条款，验证角色门禁。"
            ),
        )

    def approved(self):
        self.seed(True)
        self.write_book()
        for op in ("complete", "review", "approve"):
            self.attest(op)

    def publish(self, kind):
        return artifacts.publish(
            self.store, self.author, self.pid, self.stamp(kind=kind)
        )

    def download(self, eid):
        return artifacts.download(self.store, "synthetic-reader", self.pid, eid)[1]

    def files(self):
        with self.store.tx() as db:
            return artifacts.list_files(db, self.pid)

    def submitted(self, eid):
        with self.store.tx() as db:
            return artifacts._record(db, self.pid, eid)[1]


def run_case(case, output=None):
    action = case["action"]
    args = case["input"]

    def keep(name, data):
        if output:
            folder = Path(output)
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            (folder / name).write_bytes(data)

    with TemporaryDirectory() as directory:
        app = Scenario(directory)
        if action == "review_partial":
            app.seed()
            if args["missing_sections"]:

                def omit(ctx):
                    draft = documents.read_draft(ctx.db, ctx.pid)
                    partial = replace(
                        draft,
                        draft_version=draft.draft_version + 1,
                        sections=draft.sections[:-1],
                    )
                    return {"sha256": documents._save(ctx, partial).digest()}

                app.store.command(
                    app.author, app.pid, "partial-import", app.command(), omit
                )
            result = app.publish("review")
            data = app.download(result["export_id"])
            keep("review-partial.docx", data)
            for kind in ("brief", "request"):
                keep(kind + ".docx", app.download(app.publish(kind)["export_id"]))
            with ZipFile(BytesIO(data)) as z:
                watermark = all(
                    WATERMARK in z.read(k).decode()
                    for k in ("word/document.xml", "word/header1.xml")
                )
            return dict(watermark=watermark, final_allowed=not app.get().check("final"))
        if action == "comment_roundtrip":
            if args["anchors"] != [
                "paragraph",
                "table_cell",
                "cross_paragraph",
                "deleted",
            ]:
                raise ValueError("未支持的批注样本")
            app.seed()
            eid = app.publish("review")["export_id"]
            data = app.download(eid)
            raw = feedback_fixture(data, app.submitted(eid))
            keep("review.docx", data)
            keep("feedback.docx", raw)
            before = app.get().draft.digest()
            received = [
                artifacts.receive(
                    app.store, app.author, app.pid, eid, app.command(), raw
                )
                for _ in range(args["imports"])
            ]
            with app.store.tx() as db:
                items = release.feedback(db, app.pid)
            keep(
                "feedback.json", encode({"results": received, "items": items}).encode()
            )
            return dict(
                mapped=sum(i["status"] == "located" for i in items),
                manual=sum(i["status"] == "manual" for i in items),
                duplicate_tasks=sum(r["added"] for r in received[1:]),
                auto_applied=int(before != app.get().draft.digest())
                + sum(r["auto_applied"] for r in received),
            )
        if action == "publish_changed_during_compile":
            app.approved()
            original = ooxml.compile_docx
            completed = []

            def interleave(*a, **kw):
                data = original(*a, **kw)
                if args["approval_revoked"]:
                    app.attest("revoke")
                completed.append(True)
                return data

            before = app.files()
            with patch.object(ooxml, "compile_docx", interleave):
                try:
                    app.publish("final")
                except Problem as exc:
                    if exc.status != 409 or not completed:
                        raise
            return dict(
                final_allowed=not app.get().check("final"),
                pointer_updated=before != app.files(),
            )
        if action == "publish_approved":
            if (
                not all(
                    args[k]
                    for k in (
                        "complete_outline",
                        "all_checks_passed",
                        "all_assumptions_resolved",
                        "signoff_current",
                    )
                )
                or args["blockers"]
                or args["pending_patches"]
            ):
                raise ValueError("需要独立构造指定发布场景")
            app.approved()
            eid = app.publish("final")["export_id"]
            data = app.download(eid)
            keep("isolated-approved.docx", data)
            with ZipFile(BytesIO(data)) as z:
                comments = (
                    len(
                        ET.fromstring(z.read("word/comments.xml")).findall(
                            W + "comment"
                        )
                    )
                    if "word/comments.xml" in z.namelist()
                    else 0
                )
                text = "".join(ET.fromstring(z.read("word/document.xml")).itertext())
            current = app.get()
            stale = sum(
                b.stale
                or b.rendered
                != documents._render(json.loads(b.source), app.pack, current.ledger)
                for s in current.draft.sections
                for b in s.blocks
            )
            stale += sum(token not in text for token in ["1,800", "15.56", "15,400"])
            return dict(
                final_allowed=not current.check("final"),
                internal_comments=comments,
                stale_values=stale,
                artifact_registered=any(r["export_id"] == eid for r in app.files()),
            )
    raise ValueError("未知发布动作")


class ReleaseTests(unittest.TestCase):
    def test_cases(self):
        for case in SUITE["cases"]:
            if case["action"] not in (
                "review_partial",
                "comment_roundtrip",
                "publish_changed_during_compile",
                "publish_approved",
            ):
                continue
            with self.subTest(action=case["action"]):
                self.assertEqual(run_case(case), case["expect"])

    def test_second_pack_and_revoked_download(self):
        with TemporaryDirectory() as directory:
            s = Scenario(directory, "demo-park")
            s.approved()
            req = s.stamp(kind="final")
            result = artifacts.publish(s.store, s.author, s.pid, req)
            self.assertEqual(result, artifacts.publish(s.store, s.author, s.pid, req))
            self.assertEqual(len(s.files()), 1)
            self.assertTrue(s.download(result["export_id"]).startswith(b"PK"))
            s.attest("revoke")
            with self.assertRaises(Problem):
                s.download(result["export_id"])
            with self.assertRaises(Problem):
                s.publish("final")

    def test_cannot_self_sign_or_release_incomplete(self):
        with TemporaryDirectory() as directory:
            s = Scenario(directory)
            s.seed()
            for action in ("review", "approve"):
                with self.assertRaises(Problem) as caught:
                    release.decide(
                        s.store, s.author, s.pid, s.stamp(action=action, reason="不允许代签")
                    )
                self.assertEqual(caught.exception.status, 403)
            with self.assertRaises(Problem):
                s.attest("complete")
            with self.assertRaises(Problem):
                s.publish("final")
            self.assertFalse(s.files())
