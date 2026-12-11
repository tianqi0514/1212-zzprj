"""
P2 Pure-Python OOXML `.docx` Compiler & Comments-Only Round-Trip Unit Tests (`test_docx_publisher.py`).
- Verifies valid OOXML ZIP parts (`[Content_Types].xml`, `_rels/.rels`, `word/document.xml`, `word/styles.xml`, `word/comments.xml`, `word/_rels/document.xml.rels`)
- Verifies cover convention notice, section/block bookmarks, native Word tables, and system comments
- Injects a reviewer comment + tracked revision (`w:ins`) into a copy of the exported `.docx` and verifies:
  1) `import_docx_comments` maps the reviewer comment back to the exact `block_id`
  2) System-authored comments are filtered out
  3) Tracked revisions are flagged in `revisions_warning` and NEVER auto-merged
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from db import get_conn, init_db, utc_now
from docx_publisher import W_NS, export_project_docx, import_docx_comments
from project_engine import create_project, publish_ledger, upsert_project_facts
from writing_harness import init_section_skeleton


class TestDocxPublisher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test_docx.db")
        self.exports_dir = os.path.join(self.tmp.name, "exports")
        init_db(self.db_path)
        self.conn = get_conn(self.db_path)
        pr = create_project(self.conn, {
            "name": "奶西片区36班完全中学测试导出",
            "region": "北京",
            "industry": "教育设施",
            "sub_industry": "完全中学",
            "pack_id": "pack-edu",
        }, actor="tianqi")
        self.project_id = pr["project"]["id"]
        upsert_project_facts(self.conn, {
            "project_id": self.project_id,
            "facts": [
                {"fact_key": "class_count", "value": 36, "status": "CONFIRMED"},
                {"fact_key": "students_per_class", "value": 50, "status": "CONFIRMED"},
                {"fact_key": "land_area_m2", "value": 32000, "status": "CONFIRMED"},
                {"fact_key": "teaching_building_floors", "value": None, "status": "MISSING"},
            ],
        }, actor="tianqi")
        publish_ledger(self.conn, self.project_id, note="v1", actor="tianqi")
        sk = init_section_skeleton(self.conn, self.project_id, "sec.05.2.3")
        self.sec_id = sk["section"]["id"]
        self.blk_id = sk["blocks"][0]["id"]
        # Add a sample prose block with citation + table block
        self.conn.execute(
            """
            UPDATE section_blocks
            SET markdown_tpl='本项目规划36班，面积满足标准[^std:GB 50099-2011#4.3.2 "各类中学的主要教学用房不应设在五层以上"]。',
                rendered_text='本项目规划36班，面积满足标准[^std:GB 50099-2011#4.3.2 "各类中学的主要教学用房不应设在五层以上"]。',
                citations_json='[{"standard_code":"GB 50099-2011","clause_no":"4.3.2","quote":"各类中学的主要教学用房不应设在五层以上"}]'
            WHERE id=?
            """,
            (self.blk_id,),
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_export_valid_ooxml_and_comments_roundtrip(self):
        exp = export_project_docx(self.conn, self.project_id, self.exports_dir, actor="tianqi", convert_pdf=False)
        self.assertTrue(exp["ok"])
        docx_path = Path(exp["file_path"])
        self.assertTrue(docx_path.exists())
        self.assertEqual(docx_path.read_bytes()[:2], b"PK")

        # 1. Inspect OOXML package structure
        with zipfile.ZipFile(str(docx_path), "r") as zf:
            names = set(zf.namelist())
            for req in ("[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml", "word/comments.xml", "word/_rels/document.xml.rels"):
                self.assertIn(req, names)
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            cm_xml = zf.read("word/comments.xml").decode("utf-8")
            self.assertIn("使用 Word「审阅 → 新建批注」", doc_xml)
            self.assertIn("sec_05_2_3", doc_xml)
            self.assertIn("<w:tbl>", doc_xml)
            self.assertIn("引文溯源锚点", cm_xml)

        # 2. Simulate human reviewer adding a comment on self.blk_id + a tracked insertion w:ins
        annotated_docx = Path(self.tmp.name) / "reviewed_by_expert.docx"
        with zipfile.ZipFile(str(docx_path), "r") as zin, zipfile.ZipFile(str(annotated_docx), "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "word/comments.xml":
                    s = data.decode("utf-8")
                    extra_cm = '<w:comment w:id="999" w:author="张总工" w:date="2026-12-12T10:00:00Z"><w:p><w:r><w:t>请将班数调整为48班并核验消防疏散宽度</w:t></w:r></w:p></w:comment>'
                    s = s.replace("</w:comments>", extra_cm + "</w:comments>")
                    data = s.encode("utf-8")
                elif item.filename == "word/document.xml":
                    s = data.decode("utf-8")
                    blk_bm = self.blk_id.replace("-", "_").replace(".", "_")
                    marker = f'w:name="{blk_bm}"/>'
                    self.assertIn(marker, s)
                    inject = marker + '<w:commentRangeStart w:id="999"/><w:ins w:id="1" w:author="张总工"><w:r><w:t>私自修订的文本</w:t></w:r></w:ins><w:commentRangeEnd w:id="999"/><w:r><w:commentReference w:id="999"/></w:r>'
                    s = s.replace(marker, inject, 1)
                    data = s.encode("utf-8")
                zout.writestr(item, data)

        # 3. Import comments back -> must map to exact block_id, filter system comments, and flag w:ins!
        imp = import_docx_comments(self.conn, self.project_id, str(annotated_docx), actor="tianqi")
        self.assertTrue(imp["ok"])
        self.assertEqual(imp["comments_count"], 1)
        c0 = imp["imported_comments"][0]
        self.assertEqual(c0["author"], "张总工")
        self.assertEqual(c0["block_id"], self.blk_id)
        self.assertIn("48班", c0["comment_text"])
        self.assertTrue(imp["has_tracked_revisions"])
        self.assertEqual(imp["revisions_warning"][0]["kind"], "insertion")


if __name__ == "__main__":
    unittest.main()
