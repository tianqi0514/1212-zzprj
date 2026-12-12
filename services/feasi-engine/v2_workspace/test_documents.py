"""Real SQLite command transactions and immutable gate snapshots, no customer material."""
import json
import tempfile
import unittest

from v2_publish.gate import Draft

from .documents import as_json, edit_section, held_bindings, read_draft
from .ledgers import freeze, read_ledger
from .packs import load_pack
from .storage import Problem, Store, digest, encode, uid


def content(draft, sid="sec.03"):
    return next(s["content"] for s in as_json(draft)["sections"] if s["id"] == sid)


def section(draft, sid="sec.03"):
    return next(s for s in draft.sections if s.section_id == sid)


def block(draft, block_id):
    return next(b for s in draft.sections for b in s.blocks if b.block_id == block_id)


def source_node(source_id, anchor="a1"):
    return {"type": "source", "attrs": {"sourceId": source_id, "anchorId": anchor}}


class DraftTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.store = Store(self.folder)
        self.store.create_user("consultant", uid(), first=True)
        self.pack = load_pack("edu-school")
        self.pid = self.project()
        self.facts = {key: {"value": value, "state": "assumed" if key == "price" else "confirmed"}
                      for key, value in dict(classes=36, size=50, area=28000, land=32000, price=5500).items()}

    def project(self):
        return self.store.create_project("consultant", {"command_id": uid(), "name": "合成测试"}, self.pack)["id"]

    def command(self, name, action, **data):
        with self.store.tx() as db:
            revision = db.execute("SELECT work_revision FROM v2_work WHERE project_id=?", (self.pid,)).fetchone()[0]
        payload = dict(data, command_id=uid(), expected_revision=revision)
        return self.store.command("consultant", self.pid, name, payload, action)

    def freeze(self):
        self.command("freeze", lambda ctx: freeze(ctx, self.pack, self.facts, "隔离试算"))
        return self.read()

    def read(self, version=None):
        with self.store.tx() as db:
            return read_draft(db, self.pid, version)

    def edit(self, draft, doc, sid="sec.03", **extra):
        body = dict(draft_version=draft.draft_version, content=doc, **extra)
        def apply(ctx):
            ledger = read_ledger(ctx.db, ctx.pid)
            return as_json(edit_section(ctx, self.pack, ledger, sid, body))
        self.command("edit", apply, **body)
        return self.read()

    def test_extra_metric_in_out_of_scope_cell_is_in_preview_and_protected(self):
        from .documents import change_index
        first = self.freeze()
        sid = "sec.07"
        doc = content(first, sid)
        row, cell = uid(), uid()
        para = {"type": "paragraph", "content": [{"type":"metric", "attrs":{"field":"classes"}}]}
        data_cell = {"type":"tableCell","attrs":{"cellId":cell},"content":[para]}
        data_row = {"type":"tableRow","attrs":{"rowId":row},"content":[data_cell]}
        doc["content"].append({"type":"table","content":[data_row]})
        saved = self.edit(first, doc, sid)
        effects = change_index(self.pack, ["classes"], saved)
        self.assertIn(sid, effects["direct"])
        ref, = [x for x in effects["bindings"] if x.get("cell") == cell]
        self.assertTrue(ref["protected"])
        self.assertEqual(ref["row"], row)
        self.facts["classes"]["value"] = 48
        self.assertTrue(block(self.freeze(), ref["block"]).stale)

    def test_restart_replay_and_binding_changes(self):
        self.assertIsNone(self.read())
        first = self.freeze()
        self.assertIsInstance(first, Draft)
        self.assertIn("1,800", " ".join(b.rendered for b in section(first).blocks))
        self.assertIn("待补", " ".join(b.rendered for b in section(first, "sec.05.2.3").blocks))
        self.assertIn("假设", " ".join(b.rendered for b in section(first, "sec.07").blocks))
        self.facts["classes"]["value"] = 48
        later = self.freeze()
        self.store = Store(self.folder)
        self.assertEqual(self.read(), later)
        self.assertEqual(self.read(1), first)
        self.assertNotEqual(later.digest(), first.digest())
        self.assertIn("2,400", " ".join(b.rendered for b in section(later).blocks))
        self.assertIn("15,400", " ".join(b.rendered for b in section(later, "sec.07").blocks))
        self.assertEqual(section(first, "sec.07").blocks, section(later, "sec.07").blocks)
        self.assertEqual([s.section_id for s in later.sections], [s["id"] for s in self.pack["sections"]])

    def test_human_binding_kept_until_resolved_and_unrelated_edit_allowed(self):
        first = self.freeze()
        doc = content(first)
        item = doc["content"][0]
        bid = item["attrs"]["blockId"]
        item["attrs"]["owner"] = "system"
        item["content"].append({"type":"text", "text":" 总工意见", "marks":[{"type":"bold"}]})
        saved = self.edit(first, doc)
        original = block(saved, bid)
        self.assertEqual(json.loads(original.source)["attrs"]["owner"], "human")
        self.assertEqual(original.version, 2)
        self.assertEqual(section(saved).blocks[1:], section(first).blocks[1:])
        self.facts["classes"]["value"] = 48
        later = self.freeze()
        old = block(later, bid)
        self.assertEqual(old.source, original.source)
        self.assertEqual(old.rendered, original.rendered)
        self.assertTrue(old.stale)
        with self.store.tx() as db:
            ledger = read_ledger(db, self.pid)
        self.assertEqual(held_bindings(later, self.pack, ledger), [bid])
        bad = content(later)
        bad["content"].pop(0)
        with self.assertRaises(Problem) as raised:
            self.edit(later, bad)
        self.assertEqual(raised.exception.status, 409)
        doc = content(later)
        doc["content"].append({"type":"paragraph", "content":[{"type":"text", "text":"另一处人工复核。"}]})
        more = self.edit(later, doc)
        self.assertEqual(block(more, bid), old)
        merged = self.edit(more, content(more), resolve_block_ids=[bid])
        done = block(merged, bid)
        self.assertFalse(done.stale)
        self.assertIn("48 班", done.rendered)
        self.assertIn("总工意见", done.rendered)
        self.assertEqual(done.source, original.source)
        self.assertFalse(held_bindings(merged, self.pack, ledger))
        self.assertEqual(self.read(first.draft_version), first)

    def test_stale_edit_duplicate_or_foreign_block_id_not_committed(self):
        initial = self.freeze()
        doc = content(initial)
        doc["content"][0]["content"].append({"type":"text","text":"补充。"})
        updated = self.edit(initial, doc)
        with self.assertRaises(Problem) as raised:
            self.edit(initial, doc)
        self.assertEqual(raised.exception.status, 409)
        for item in [doc["content"][1],content(initial,"sec.07")["content"][0]]:
            with self.assertRaises(Problem):
                self.edit(updated, {"type":"doc","content":[*doc["content"],item]})
        self.assertEqual(self.read(), updated)

    def test_cross_project_source_invalid_field_and_unsupported_ast(self):
        initial = self.freeze()
        another = self.project()
        def upload(ctx):
            db = ctx.db
            db.execute("INSERT INTO v2_sources VALUES(?,?,?,?,?)",(ctx.pid,"src","client","raw",digest("x")))
            db.execute("INSERT INTO v2_assets VALUES(?,?,?,?,?,?,?)",(ctx.pid,"src","test.txt",1,ctx.revision,"[]",1))
            db.execute("INSERT INTO v2_anchors VALUES(?,?,?,?)",(ctx.pid,"src","a1",encode({"label":"第 1 行"})))
            return {}
        self.store.command("consultant",another,"upload",dict(command_id=uid(),expected_revision=0),upload)
        for item in (source_node("src"), {"type":"metric","attrs":{"field":"foreign"}},
                     {"type":"image"}, {"type":"text","text":"x","marks":[{"type":"link"}]}):
            doc = content(initial)
            doc["content"][0]["content"].append(item)
            with self.assertRaises(Problem):
                self.edit(initial, doc)
        self.assertEqual(self.read(), initial)
        self.command("upload", upload)
        doc = {"type":"doc","content":[{"type":"paragraph","content":[source_node("src")]}]}
        cited = self.edit(initial, doc)
        self.assertEqual(section(cited).maturity, "SKELETON")
        self.assertNotIn(section(cited).status, ("ready","audited"))

    def test_checksum_mismatch_rejected(self):
        self.freeze()
        with self.store.tx(True) as db:
            db.execute("DROP TRIGGER v2_blocks_no_update")
            db.execute("UPDATE v2_blocks SET rendered='篡改' WHERE project_id=?",(self.pid,))
        with self.assertRaises(Problem) as raised:
            self.read()
        self.assertEqual(raised.exception.status, 409)

    def test_independent_outline(self):
        self.pack = load_pack("demo-park")
        self.pid = self.project()
        self.facts = {"buildings":{"state":"confirmed","value":4}}
        result = self.freeze()
        self.assertNotIn("学校",encode(as_json(result)))
        self.assertIn("4 栋",section(result,"park.scope").blocks[0].rendered)
