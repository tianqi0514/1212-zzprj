"""Offline W01/W02 and file-level W04. No client material or production template."""
from dataclasses import replace
from io import BytesIO
import json
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from v2_publish.gate import Block, Draft, Section
from .documents import _render
from .ooxml import compile_docx, read_comments, verify_package
from .ooxml_parts import W, WATERMARK, add, run, paragraph
from .packs import load_pack, calculate
from .storage import Problem, digest, encode

PROJECT = {
    "id": "fixture",
    "name": "测试学校 & 方案<甲>",
    "pack_id": "edu-school",
    "region": "合成地区",
    "baseline": "2026-11-01",
    "template": "default",
    "evidence": {"testSource/a1": "委托任务书 v2 · 第 1 页"},
}


def snapshot(complete=False):
    pack = load_pack("edu-school")
    inputs = dict(
        classes=32,
        size=43,
        area=21000,
        land=31000,
        price=5400,
        total_floors=6,
        highest_teaching_floor=4,
    )
    if not complete:
        del inputs["highest_teaching_floor"]
    facts = {
        k: dict(
            value=v,
            state="assumed" if k == "price" and not complete else "confirmed",
            source_id="testSource",
            anchor_id="a1",
        )
        for k, v in inputs.items()
    }
    ledger = dict(
        project_id="fixture",
        version=3,
        pack=pack,
        facts=facts,
        input_sha256=digest(facts),
        manifest_sha256=digest("fixture manifest"),
        calculation=calculate(pack, facts),
    )
    ledger["sha256"] = digest(ledger)
    sections = []
    for position, spec in enumerate(pack["sections"]):
        blocks = []
        for n, key in enumerate(spec["fields"] or [None]):
            ident = f"b-{position}-{n}"
            content = [{"type": "text", "text": "本项目的", "marks": [{"type": "bold"}]}]
            if key:
                content += [
                    {"type": "text", "text": key + "为"},
                    {"type": "metric", "attrs": {"field": key}},
                    {
                        "type": "source",
                        "attrs": {"sourceId": "testSource", "anchorId": "a1"},
                    },
                ]
            else:
                content.append({"type": "text", "text": "资料依据见委托文件。"})
            node = {
                "type": "paragraph",
                "attrs": {"blockId": ident, "owner": "human"},
                "content": content,
            }
            blocks.append(
                Block(
                    ident,
                    1,
                    "paragraph",
                    encode(node),
                    _render(node, pack, ledger),
                    False,
                )
            )
        sections.append(
            Section(
                spec["id"],
                spec["title"],
                3,
                ledger["sha256"],
                "FULL" if complete else "CORE",
                "audited" if complete else "partial",
                tuple(blocks),
            )
        )
    draft = Draft(
        "fixture",
        "main",
        5,
        3,
        ledger["sha256"],
        ledger["manifest_sha256"],
        tuple(sections),
    )
    return draft, pack, ledger


def _parts(data):
    with ZipFile(BytesIO(data)) as z:
        return {p: z.read(p) for p in z.namelist()}


def _bytes(files):
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as archive:
        for path, data in files.items():
            archive.writestr(path, data)
    return buf.getvalue()


def _xml(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def feedback_fixture(data, mapping):
    """Synthesize Word markers on an existing review. The fourth range loses its bookmark."""
    parts = _parts(data)
    doc = ET.fromstring(parts["word/document.xml"])
    comments = ET.fromstring(parts["word/comments.xml"])
    linked = []
    table = None
    for p in doc.iter(W + "p"):
        marker = p.find(W + "bookmarkStart")
        if marker is None:
            continue
        entry = mapping["bookmarks"][marker.get(W + "name")]
        if not entry["block"]:
            continue
        if entry.get("cell"):
            if entry["cell"].startswith("B") and table is None:
                table = p
        elif len(linked) < 4 and any(n.text for n in p.iter(W + "t")):
            linked.append(p)
    a, b, c, d = linked
    assert table is not None
    for cid, first, last, note in [
        ("501", a, a, "请说明这一取值。"),
        ("502", table, table, "请核对表格单位。"),
        ("503", b, c, "两段建议合并核对。"),
        ("504", d, d, "原锚点已被删除。"),
    ]:
        comment = add(
            comments, "comment", id=cid, author="工作台审校" if cid == "501" else "合成审阅人"
        )
        run(paragraph(comment, "CommentText"), note)
        first.insert(1, ET.Element(W + "commentRangeStart", {W + "id": cid}))
        add(last, "commentRangeEnd", id=cid)
        add(add(last, "r"), "commentReference", id=cid)
    d.remove(d.find(W + "bookmarkStart"))
    d.remove(d.find(W + "bookmarkEnd"))
    parts["word/document.xml"] = _xml(doc)
    parts["word/comments.xml"] = _xml(comments)
    return _bytes(parts)


class WordTests(unittest.TestCase):
    def setUp(self):
        self.draft, self.pack, self.ledger = snapshot()
        self.issues = [
            dict(
                id="testIssue",
                rule="V3",
                code="MISSING_FACT",
                severity="warn",
                message="请补充楼层证据。",
                action="请提供逐层平面图",
                section="sec.01",
                fields=["highest_teaching_floor"],
                block="b-0-0",
                draft_sha256=self.draft.digest(),
            )
        ]

    def compile(self, kind="review", export_id="example01"):
        return compile_docx(
            self.draft,
            self.pack,
            self.ledger,
            project=PROJECT,
            issues=self.issues,
            export_id=export_id,
            kind=kind,
        )

    def test_review_and_mechanical_word_checks(self):
        data, mapping = self.compile()
        self.assertEqual(data, self.compile()[0])
        data_parts = _parts(data)
        self.assertEqual(mapping["file_sha256"], digest(data))
        self.assertIn(WATERMARK, data_parts["word/header1.xml"].decode())
        xml = data_parts["word/document.xml"].decode()
        self.assertIn(WATERMARK, xml)
        self.assertIn("TOC ", xml)
        self.assertIn("1,376 个", xml)
        self.assertIn("请提供逐层平面图", xml)
        self.assertIn("委托任务书 v2", data_parts["word/footnotes.xml"].decode())
        markers = list(ET.fromstring(xml).iter(W + "footnoteReference"))
        notes = ET.fromstring(data_parts["word/footnotes.xml"])
        self.assertGreater(len(markers), 0)
        self.assertEqual(len(markers), len(list(notes.iter(W + "footnoteRef"))))
        self.assertNotIn("customMarkFollows", xml)
        self.assertNotIn("〔a1〕", xml)
        self.assertNotIn("〔a1〕", data_parts["word/footnotes.xml"].decode())
        self.assertIn("PAGE", data_parts["word/footer1.xml"].decode())
        root = ET.fromstring(xml)
        self.assertGreater(len(list(root.iter(W + "sectPr"))), 1)
        self.assertIsNotNone(root.find(".//" + W + "tblHeader"))
        self.assertIsNotNone(root.find(".//" + W + "b"))
        self.assertTrue(all(len(mark) <= 40 for mark in mapping["bookmarks"]))
        self.assertEqual(read_comments(data, mapping, self.draft)["comments"], [])

    def test_w02_exact_anchor_cell_cross_range_and_deleted_anchor(self):
        data, manifest = self.compile()
        edited = feedback_fixture(data, manifest)
        result = read_comments(edited, manifest, self.draft)
        self.assertEqual(
            result, read_comments(edited, json.loads(json.dumps(manifest)), self.draft)
        )
        self.assertFalse(result["body_changed"])
        self.assertFalse(result["tracked_changes"])
        items = result["comments"]
        self.assertEqual(
            [i["status"] for i in items], ["located", "located", "located", "manual"]
        )
        self.assertEqual(items[0]["block"], "b-0-0")
        self.assertEqual(items[0]["author"], "工作台审校")
        self.assertEqual(items[1]["cell"], "B2")
        self.assertEqual(items[1]["quote"], "32 班")
        self.assertEqual([t["block"] for t in items[2]["targets"]], ["b-0-1", "b-0-2"])
        self.assertIn("\n", items[2]["quote"])
        self.assertIsNone(items[3]["block"])
        self.assertEqual(len({i["fingerprint"] for i in items}), 4)
        self.assertEqual(manifest["draft_sha256"], self.draft.digest())

    def test_generated_comment_on_deleted_bookmark_is_not_imported(self):
        self.issues.append(dict(self.issues[0], id="other", block="b-0-3"))
        data, manifest = self.compile()
        result = read_comments(feedback_fixture(data, manifest), manifest, self.draft)
        self.assertEqual(
            [i["id"] for i in result["comments"]], ["501", "502", "503", "504"]
        )
        self.assertEqual(result["comments"][-1]["status"], "manual")

    def test_body_changes_and_tracked_revisions_are_not_adopted(self):
        data, manifest = self.compile()
        parts = _parts(feedback_fixture(data, manifest))
        doc = ET.fromstring(parts["word/document.xml"])
        p = next(
            p
            for p in doc.iter(W + "p")
            if any(n.get(W + "id") == "501" for n in p.iter(W + "commentRangeStart"))
        )
        run(add(p, "ins", id="99", author="合成审阅人"), "擅自修改")
        parts["word/document.xml"] = _xml(doc)
        result = read_comments(_bytes(parts), manifest, self.draft)
        self.assertTrue(result["body_changed"] and result["tracked_changes"])
        self.assertEqual(result["comments"][0]["status"], "manual")
        self.assertEqual(result["comments"][1]["status"], "located")
        self.assertNotIn("擅自修改", str(self.draft))

    def test_mismatch_rejection_and_drift_on_current_head(self):
        data, manifest = self.compile()
        edited = feedback_fixture(data, manifest)
        other = self.compile(export_id="example02")[1]
        with self.assertRaises(Problem):
            read_comments(edited, other, self.draft)
        with self.assertRaises(Problem):
            read_comments(edited, manifest, replace(self.draft, project_id="elsewhere"))
        first = self.draft.sections[0]
        changed = replace(first.blocks[0], version=2)
        current = replace(
            self.draft,
            sections=(
                replace(first, blocks=(changed, *first.blocks[1:])),
                *self.draft.sections[1:],
            ),
        )
        result = read_comments(edited, manifest, current)
        self.assertEqual(result["comments"][0]["status"], "manual")
        self.assertEqual(result["comments"][1]["status"], "manual")
        self.assertEqual(result["comments"][2]["status"], "located")

    def test_macro_external_relationship_and_duplicates_rejected(self):
        data, manifest = self.compile()
        with self.assertRaises(Problem):
            read_comments(b"not a zip", manifest, self.draft)
        for path, content in [
            ("word/vbaProject.bin", b"no"),
            (
                "word/_rels/unused.xml.rels",
                b'<Relationships><Relationship TargetMode="External"/></Relationships>',
            ),
        ]:
            with self.assertRaises(Problem):
                read_comments(
                    _bytes({**_parts(data), path: content}), manifest, self.draft
                )
        parts = _parts(data)
        root = ET.fromstring(parts["word/document.xml"])
        p = next(
            p for p in root.iter(W + "p") if p.find(W + "bookmarkStart") is not None
        )
        p.append(p.find(W + "bookmarkStart"))
        parts["word/document.xml"] = _xml(root)
        with self.assertRaises(Problem):
            verify_package(_bytes(parts), manifest)

    def test_customer_request_and_internal_brief_separate(self):
        request = _parts(self.compile("request")[0])["word/document.xml"].decode()
        self.assertIn("客户提资单", request)
        self.assertIn("主要教学用房最高所在层", request)
        self.assertIn("请提供逐层平面图", request)
        self.assertNotIn("请补充楼层证据。", request)
        self.assertNotIn("审校问题清单", request)
        brief = _parts(self.compile("brief")[0])["word/document.xml"].decode()
        self.assertIn("审校简报", brief)
        self.assertIn("请补充楼层证据。", brief)
        self.assertIn("需复核", brief)

    def test_final_structural_guard_not_approval(self):
        with self.assertRaises(Problem):
            self.compile("final")
        self.draft, self.pack, self.ledger = snapshot(True)
        self.issues = []
        data, manifest = self.compile("final")
        parts = _parts(data)
        self.assertNotIn("word/comments.xml", parts)
        self.assertNotIn(WATERMARK, b"".join(parts.values()).decode())
        self.assertNotIn("〔待补〕", parts["word/document.xml"].decode())
        self.assertEqual(manifest["kind"], "final")
        self.ledger["calculation"]["values"]["classes"] = 99
        with self.assertRaises(Problem):
            self.compile("final")

    def test_changed_block_and_old_check_are_rejected(self):
        self.issues[0]["draft_sha256"] = "a" * 64
        with self.assertRaises(Problem):
            self.compile()
        self.issues = []
        first = self.draft.sections[0]
        altered = replace(first.blocks[0], rendered="999 班")
        self.draft = replace(
            self.draft,
            sections=(
                replace(first, blocks=(altered, *first.blocks[1:])),
                *self.draft.sections[1:],
            ),
        )
        with self.assertRaises(Problem):
            self.compile()


if __name__ == "__main__":
    unittest.main()
