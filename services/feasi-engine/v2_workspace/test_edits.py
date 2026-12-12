"""One decision changes one UTF-16 range, even on repeated text or concurrent edits."""
import tempfile
import unittest
from . import documents, edits
from .storage import Problem
from .ledgers import read_ledger
from .test_release import Scenario


class TestPatches(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.app = s = Scenario(home.name)
        s.seed()
        self.sid = "sec.05.2.3"
        self.append("🏫 按 36 班复核空间。按 36 班复核空间。")
        s.set_values({"classes": 48})

    def append(self, text):
        s = self.app
        draft = s.get().draft
        content = next(
            row["content"]
            for row in documents.as_json(draft)["sections"]
            if row["id"] == self.sid
        )
        content["content"].append(
            {"type": "paragraph", "content": [{"type": "text", "text": text}]}
        )
        body = s.command(draft_version=draft.draft_version, content=content)

        def apply(ctx):
            result = documents.edit_section(
                ctx, s.pack, read_ledger(ctx.db, s.pid), self.sid, body
            )
            return {"draft_version": result.draft_version}

        s.store.command(s.author, s.pid, "edit", body, apply)

    def proposals(self):
        s = self.app
        return [
            edits.preview(s.store, s.author, s.pid, i["id"])
            for i in s.get().issues
            if i["code"] == "MANUAL_VALUE"
        ]

    def test_one_range_and_restore(self):
        s = self.app
        first, last = self.proposals()
        self.assertIn("按 48 班复核空间。按 36 班", first["proposed"])
        self.assertIn("按 36 班复核空间。按 48 班", last["proposed"])
        old = s.get().draft
        body = s.command(decision="bind", proposal_sha256=last["sha256"])
        result = edits.decide(s.store, s.author, s.pid, last["id"], body)
        self.assertEqual(
            result, edits.decide(s.store, s.author, s.pid, last["id"], body)
        )
        self.assertEqual(len(self.proposals()), 1)
        after = s.get().draft
        restored = edits.restore(
            s.store,
            s.author,
            s.pid,
            old.draft_version,
            s.command(
                confirmed=True,
                reason="撤销误选",
                draft_sha256=after.digest(),
                restore_sha256=old.digest(),
            ),
        )
        self.assertEqual(restored["version"], after.draft_version + 1)
        self.assertEqual(len(self.proposals()), 2)
        original = documents.as_json(s.get().draft)["sections"]
        self.assertEqual(
            [x["content"] for x in original],
            [x["content"] for x in documents.as_json(old)["sections"]],
        )

    def test_stale_and_reason(self):
        s = self.app
        p = self.proposals()[0]

        def choose(note):
            return edits.decide(
                s.store,
                s.author,
                s.pid,
                p["id"],
                s.command(proposal_sha256=p["sha256"], decision="keep", note=note),
            )

        with self.assertRaises(Problem):
            choose("")
        self.assertEqual(choose("待核早期方案")["action"], "keep")
        self.append("新增意见不得被覆盖。")
        with self.assertRaises(Problem) as caught:
            choose("过期")
        self.assertEqual(caught.exception.status, 409)
        self.assertIn("新增意见", str(s.get().draft))

    def test_restore_old_draft_keeps_latest_ledger_and_stale_protection(self):
        s = self.app
        before = s.get()
        with s.store.tx() as db:
            old = documents.read_draft(db, s.pid, 2)
        after = edits.restore(
            s.store,
            s.author,
            s.pid,
            2,
            s.command(
                confirmed=True,
                reason="修订",
                draft_sha256=before.draft.digest(),
                restore_sha256=old.digest(),
            ),
        )
        self.assertEqual(after["ledger_version"], 2)
        self.assertEqual(s.get().ledger["facts"]["classes"]["value"], 48)
        self.assertTrue(
            any(b.stale for sec in s.get().draft.sections for b in sec.blocks)
        )
