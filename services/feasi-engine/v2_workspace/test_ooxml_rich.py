"""Synthetic Tiptap -> SQLite -> Word -> feedback integration."""
from io import BytesIO
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from . import documents
from . import test_documents as fixtures
from . import test_ooxml as word
from .assets import ingest
from .ledgers import read_ledger
from .ooxml import compile_docx, read_comments, verify_package
from .ooxml_parts import W, add, paragraph, run
from .storage import Problem, uid
from .validation import validate, can_promote


def text(value):
    return dict(type="text", text=value)


def para(*items):
    return dict(type="paragraph", attrs={"blockId": None}, content=list(items))


def token(kind, **attrs):
    return dict(type=kind, attrs=attrs)


def cell(*items, header=False, **attrs):
    return dict(
        type="tableHeader" if header else "tableCell",
        attrs=attrs,
        content=[para(*items)],
    )


def row(*cells):
    return dict(type="tableRow", content=list(cells))


def table():
    return dict(
        type="table",
        attrs={"caption": "容量测算"},
        content=[
            row(cell(text("合成测算"), header=True, colspan=2, colwidth=[180, 220])),
            row(
                cell(text("规模"), rowspan=2),
                cell(token("metric", field="classes"), cellId="cell-classes"),
            ),
            row(cell(text("核对48班"), cellId="cell-proposal")),
        ],
    )


def sequence(ordered=True):
    return dict(
        type="orderedList" if ordered else "bulletList",
        attrs=dict(start=3, type=None) if ordered else {},
        content=[
            dict(
                type="listItem",
                content=[para(text("校核依据"), token("footnote", text="按任务书核对。"))],
            ),
            dict(
                type="listItem",
                content=[
                    para(
                        token(
                            "blank",
                            label="分层平面图",
                            owner="内部人",
                            reason="内部跟进",
                            field="total_floors",
                        )
                    ),
                    para(token("crossReference", sectionId="sec.03")),
                ],
            ),
        ],
    )


def png(color):
    try:
        from PIL import Image
    except ImportError:
        raise unittest.SkipTest("Pillow unavailable")
    buf = BytesIO()
    Image.new("RGB", (150, 65), color).save(buf, format="PNG")
    return buf.getvalue()


def inject_feedback(data, mapping, cell_id):
    parts = word._parts(data)
    doc = ET.fromstring(parts["word/document.xml"])
    comments = ET.fromstring(parts["word/comments.xml"])
    name = next(k for k, v in mapping["bookmarks"].items() if v.get("cell") == cell_id)
    p = next(
        p
        for p in doc.iter(W + "p")
        if any(n.get(W + "name") == name for n in p.iter(W + "bookmarkStart"))
    )
    p.insert(1, ET.Element(W + "commentRangeStart", {W + "id": "909"}))
    add(p, "commentRangeEnd", id="909")
    add(add(p, "r"), "commentReference", id="909")
    run(paragraph(add(comments, "comment", id="909", author="合成复核人")), "这一格，请复核。")
    parts["word/document.xml"] = word._xml(doc)
    parts["word/comments.xml"] = word._xml(comments)
    return word._bytes(parts)


class RichTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.DraftTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def append(self, draft, *nodes):
        doc = fixtures.content(draft)
        doc["content"].extend(nodes)
        return self.fx.edit(draft, doc)

    def inspect(self, draft):
        with self.fx.store.tx() as db:
            ledger = read_ledger(db, self.fx.pid)
            return ledger, validate(db, self.fx.pid, self.fx.pack, ledger, draft)

    def compile(self, draft, images=None, kind="review"):
        ledger, issues = self.inspect(draft)
        return compile_docx(
            draft,
            self.fx.pack,
            ledger,
            project=dict(
                id=self.fx.pid,
                name="合成学校",
                pack_id=self.fx.pack["id"],
                images=images or {},
            ),
            issues=issues,
            export_id="testDoc",
            kind=kind,
        )

    def upload(self, data, name="图.png", pid=None):
        pid = pid or self.fx.pid
        with self.fx.store.tx() as db:
            rev = db.execute(
                "SELECT work_revision FROM v2_work WHERE project_id=?", (pid,)
            ).fetchone()[0]
        with patch("v2_workspace.intake_pages._recognize", return_value=("", None, "")):
            return ingest(
                self.fx.store,
                "consultant",
                pid,
                dict(command_id=uid(), expected_revision=rev, kind="client"),
                name,
                data,
            )["source_id"]

    def test_table_revision_reorder_and_retired_cell(self):
        start = self.fx.freeze()
        initial = self.append(start, table())
        doc = fixtures.content(initial)
        grid = doc["content"][-1]
        initial_ids = [r["attrs"]["rowId"] for r in grid["content"]]
        self.assertEqual(len(set(initial_ids)), 3)
        self.assertEqual(self.fx.edit(initial, doc), initial)
        grid["content"].append(row(cell(text("另案"), colspan=2)))
        newer = self.fx.edit(initial, doc)
        self.assertEqual(
            [
                r["attrs"]["rowId"]
                for r in fixtures.content(newer)["content"][-1]["content"]
            ][:3],
            initial_ids,
        )
        doc = fixtures.content(newer)
        rows = doc["content"][-1]["content"]
        rows[1], rows[2] = rows[2], rows[1]
        with self.assertRaises(Problem):
            self.fx.edit(newer, doc)
        doc = fixtures.content(newer)
        doc["content"].pop()
        empty = self.fx.edit(newer, doc)
        with self.assertRaises(Problem):
            self.append(empty, grid)

    def test_nested_bindings_and_manual_values_are_isolated(self):
        first = self.append(self.fx.freeze(), table(), sequence(), sequence(False))
        block = fixtures.section(first).blocks[-3]
        self.assertEqual(block.kind, "table")
        self.assertIn("36 班", block.rendered)
        _, issues = self.inspect(first)
        handwritten = [i for i in issues if i["code"] == "MANUAL_VALUE"]
        self.assertEqual([i["cell"] for i in handwritten], ["cell-proposal"])
        self.assertEqual(
            [i["item"] for i in issues if i["code"] == "OPEN_PLACEHOLDER"], [1, 1]
        )
        self.assertFalse(can_promote(fixtures.section(first).blocks, [], "FULL"))
        self.fx.facts["classes"]["value"] = 48
        updated = self.fx.freeze()
        ledger, issues = self.inspect(updated)
        self.assertIn(
            block.block_id, documents.held_bindings(updated, self.fx.pack, ledger)
        )
        self.assertIn("HELD_BINDING", {i["code"] for i in issues})
        with self.assertRaises(Problem):
            self.compile(updated)

    def test_nested_quotations_and_notes_never_inherit_adjacent_cell_evidence(self):
        sid = self.upload("合成测试句。".encode(), "依据.txt")
        value = table()
        value["content"].append(
            row(
                cell(fixtures.source_node(sid)),
                cell(
                    text("“合成测试句。”"), token("footnote", text="现采用64班。"), cellId="note"
                ),
            )
        )
        current = self.append(self.fx.freeze(), value)
        _, issues = self.inspect(current)
        self.assertTrue(
            any(i.get("cell") == "note" and i["rule"] == "V1" for i in issues)
        )
        self.assertTrue(
            any(i.get("footnote") == 1 and i["rule"] == "V2" for i in issues)
        )

    def test_native_cells_numbering_notes_links_and_feedback(self):
        current = self.append(self.fx.freeze(), table(), sequence(), sequence(False))
        data, mapping = self.compile(current)
        parts = word._parts(data)
        doc = ET.fromstring(parts["word/document.xml"])
        self.assertEqual(
            [n.get(W + "val") for n in doc.iter(W + "vMerge")], ["restart", "continue"]
        )
        self.assertIn("2", {n.get(W + "val") for n in doc.iter(W + "gridSpan")})
        self.assertEqual(len(list(doc.iter(W + "numPr"))), 4)
        nums = ET.fromstring(parts["word/numbering.xml"])
        self.assertIn("3", {n.get(W + "val") for n in nums.iter(W + "startOverride")})
        self.assertIn("按任务书核对。", parts["word/footnotes.xml"].decode())
        links = [a.get(W + "anchor") for a in doc.iter(W + "hyperlink")]
        self.assertTrue(all(k in mapping["bookmarks"] for k in links))
        self.assertIn("〔待补　分层平面图〕", parts["word/document.xml"].decode())
        self.assertFalse(read_comments(data, mapping, current)["comments"])
        feedback = inject_feedback(data, mapping, "cell-classes")
        (entry,) = read_comments(feedback, mapping, current)["comments"]
        self.assertEqual(
            (entry["status"], entry["cell"], entry["quote"]),
            ("located", "cell-classes", "36 班"),
        )
        self.assertEqual(
            entry["row"],
            fixtures.content(current)["content"][-3]["content"][1]["attrs"]["rowId"],
        )
        updated = fixtures.content(current)
        updated["content"][-3]["attrs"]["caption"] = "变更题注"
        later = self.fx.edit(current, updated)
        self.assertEqual(
            read_comments(feedback, mapping, later)["comments"][0]["status"], "manual"
        )
        request, _ = self.compile(later, kind="request")
        xml = word._parts(request)["word/document.xml"].decode()
        self.assertEqual(xml.count("分层平面图"), 1)
        self.assertNotIn("内部人", xml)
        self.assertNotIn("内部跟进", xml)

    def test_duplicate_id_invalid_target_and_nested_payloads_are_atomic(self):
        current = self.fx.freeze()
        grid = table()
        grid["content"][1]["content"][0]["attrs"]["cellId"] = "cell-classes"
        for bad in (
            grid,
            para(token("crossReference", sectionId="sec.bad")),
            para(token("crossReference", sectionId="sec.03", blockId="other")),
            para(token("footnote", text="")),
            para(token("blank", label="计划", field="unknown")),
            token("image", sourceId="source", caption="示意", src="file:///denied"),
            dict(
                type="bulletList", content=[dict(type="listItem", content=[sequence()])]
            ),
            dict(type="table", content=[row(cell(text("越界"), rowspan=3))]),
        ):
            with self.assertRaises(Problem):
                self.append(current, bad)
        self.assertEqual(self.fx.read(), current)

    def test_referenced_target_cannot_be_deleted(self):
        current = self.fx.freeze()
        target = fixtures.section(current).blocks[0].block_id
        updated = self.append(
            current, para(token("crossReference", sectionId="sec.03", blockId=target))
        )
        doc = fixtures.content(updated)
        doc["content"].pop(0)
        with self.assertRaises(Problem):
            self.fx.edit(updated, doc)

    def test_images_are_single_project_local_archives_and_round_trip(self):
        raw = png("red")
        image = self.upload(raw)
        foreign = self.upload(raw, pid=self.fx.project())
        txt = self.upload("一段合成文本".encode(), "说明.txt")
        first = self.fx.freeze()
        for source in (foreign, txt):
            with self.assertRaises(Problem):
                self.append(first, token("image", sourceId=source, caption="合成示意"))
        node = token("image", sourceId=image, caption="合成校舍示意图", alt="图示")
        draft = self.append(first, node, node)
        self.assertEqual(documents.image_sources(draft), {image})
        for images in ({}, {image: b"bad"}):
            with self.assertRaises(Problem):
                self.compile(draft, images)
        data, mapping = self.compile(draft, {image: raw})
        files = word._parts(data)
        self.assertEqual(len(mapping["media"]), 1)
        self.assertEqual(files["word/document.xml"].decode().count("<wp:inline "), 2)
        self.assertFalse(read_comments(data, mapping, draft)["body_changed"])
        files["word/media/image1.png"] = png("blue")
        changed = word._bytes(files)
        self.assertTrue(read_comments(changed, mapping, draft)["body_changed"])
        with self.assertRaises(Problem):
            verify_package(changed, mapping)
        self.upload(png("green"))
        _, issues = self.inspect(draft)
        self.assertIn("OLD_EVIDENCE", {i["code"] for i in issues})
