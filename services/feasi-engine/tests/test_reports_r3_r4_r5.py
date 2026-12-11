import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import docx_engine
import linter_engine
import reference_engine
from db import init_db

UPLOADS_DIR = Path("/data/tianqi-1209-写作/workspace/uploads")
EVAL_CORPUS_DIR = Path("/data/tianqi-1209-写作/workspace/eval_corpus")
BACKUP_DIR = Path("/data/tianqi-1209-写作/client-assets-backup/学校类-可研")
LOCAL_DIR = Path(__file__).resolve().parent.parent.parent.parent / "学校类-可研"


def _pick(*paths: Path) -> Path:
    for p in paths:
        if p.exists():
            return p
    return paths[0]


REPORT_PATHS = {
    "sh_uploads": _pick(
        UPLOADS_DIR / "1796828236192-2上海财经大学中山北一路校区大数据研究中心可行性研究报告（还原稿）.docx",
        EVAL_CORPUS_DIR / "shufe.docx",
    ),
    "jt_uploads": _pick(
        UPLOADS_DIR / "1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
        BACKUP_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
        EVAL_CORPUS_DIR / "jiangtai_2025.docx",
        LOCAL_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
    ),
    "jt_backup": _pick(
        BACKUP_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
        EVAL_CORPUS_DIR / "jiangtai_2025.docx",
        LOCAL_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
    ),
    "wy_backup": _pick(
        BACKUP_DIR / "可研-朝阳外国语20220919.docx",
        EVAL_CORPUS_DIR / "cywgy_2022.docx",
        LOCAL_DIR / "可研-朝阳外国语20220919.docx",
    ),
    "sy_backup": _pick(
        BACKUP_DIR / "可研-朝阳实验小学20230331.docx",
        EVAL_CORPUS_DIR / "cysyxx_2023.docx",
        LOCAL_DIR / "可研-朝阳实验小学20230331.docx",
    ),
}


class TestR3R4R5Unit(unittest.TestCase):
    def test_clean_report_title(self):
        self.assertEqual(
            docx_engine.clean_report_title(
                "1796828236192-2上海财经大学中山北一路校区大数据研究中心可行性研究报告（还原稿）.docx"
            ),
            "上海财经大学中山北一路校区大数据研究中心",
        )
        self.assertEqual(
            docx_engine.clean_report_title(
                "1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx"
            ),
            "朝阳区将台乡 1016-031 地块完全中学建设项目",
        )
        self.assertEqual(docx_engine.clean_report_title("可研-朝阳外国语20220919.docx"), "朝阳外国语")
        self.assertEqual(docx_engine.clean_report_title("可研-朝阳实验小学20230331.docx"), "朝阳实验小学")
        self.assertEqual(docx_engine.clean_report_title("12.某研究院实验楼可行性研究报告(还原稿).docx"), "某研究院实验楼")
        self.assertEqual(docx_engine.clean_report_title("2025年某小学可研.docx"), "2025年某小学可研")

    def test_strip_heading_prefix_and_dimensions(self):
        self.assertEqual(reference_engine.strip_heading_prefix("1.1　项目概况"), "项目概况")
        self.assertEqual(reference_engine.strip_heading_prefix("4.2.1　自然条件"), "自然条件")
        self.assertEqual(reference_engine.strip_heading_prefix("6.7　暖通设计"), "暖通设计")
        self.assertEqual(reference_engine.strip_heading_prefix("15.2　主要结论"), "主要结论")
        self.assertEqual(reference_engine.strip_heading_prefix("第五章　项目建设内容及规模"), "项目建设内容及规模")
        dims = reference_engine._extract_auto_dimensions([], ["4.2.1　自然条件", "4.2.2　外部配套条件"])
        self.assertEqual(dims, ["自然条件", "外部配套条件"])

    def test_clean_trace_artifacts(self):
        dirty = (
            "依据标准〔E3〕〔E3、E4〕〔E1, E2〕〔E1-E4〕[E3、E4]〔P-123〕[E12][P-abc]进行设计。$$\n"
            "🔍 依据复核（B-04）：核对条文。\n"
            "依据复核：维度存在缺环。\n"
            "【待补充·无数据】"
        )
        cleaned = reference_engine.clean_trace_artifacts(dirty)
        self.assertNotIn("〔E3〕", cleaned)
        self.assertNotIn("〔E3、E4〕", cleaned)
        self.assertNotIn("〔E1, E2〕", cleaned)
        self.assertNotIn("〔E1-E4〕", cleaned)
        self.assertNotIn("[E3、E4]", cleaned)
        self.assertNotIn("〔P-123〕", cleaned)
        self.assertNotIn("[E12]", cleaned)
        self.assertNotIn("[P-abc]", cleaned)
        self.assertNotIn("$$", cleaned)
        self.assertNotIn("🔍", cleaned)
        self.assertNotIn("依据复核", cleaned)
        self.assertNotIn("【待补充", cleaned)
        self.assertIn("依据标准进行设计。", cleaned)

    def test_openxml_mc_fallback_and_txbx_dedup(self):
        doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                    xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
                    xmlns:v="urn:schemas-microsoft-com:vml">
          <w:body>
            <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>第一章 概述</w:t></w:r></w:p>
            <w:p>
              <w:r><w:t>管理架构如下</w:t></w:r>
              <mc:AlternateContent>
                <mc:Choice Requires="wps">
                  <w:drawing>
                    <w:txbxContent>
                      <w:p><w:r><w:t>项目建设领导小组</w:t></w:r></w:p>
                      <w:p><w:r><w:t>办公室</w:t></w:r></w:p>
                      <w:p><w:r><w:t>技术部</w:t></w:r></w:p>
                    </w:txbxContent>
                  </w:drawing>
                </mc:Choice>
                <mc:Fallback>
                  <w:pict><v:textbox><w:txbxContent>
                    <w:p><w:r><w:t>项目建设领导小组</w:t></w:r></w:p>
                    <w:p><w:r><w:t>办公室</w:t></w:r></w:p>
                    <w:p><w:r><w:t>技术部</w:t></w:r></w:p>
                  </w:txbxContent></v:textbox></w:pict>
                </mc:Fallback>
              </mc:AlternateContent>
            </w:p>
            <w:p><w:r><w:t>附录一 说明</w:t></w:r></w:p>
            <w:p><w:r><w:t>说明正文：待补充机制解释。</w:t></w:r></w:p>
          </w:body>
        </w:document>"""
        with tempfile.TemporaryDirectory() as td:
            dpath = Path(td) / "synthetic.docx"
            with zipfile.ZipFile(dpath, "w") as z:
                z.writestr("word/document.xml", doc_xml)
            parsed = docx_engine.parse_docx_structure(str(dpath))
            outline = docx_engine.load_yaml("outline-gov304.yaml")
            docx_engine.map_sections_to_canonical(parsed["sections"], outline)

            p_txt = parsed["sections"][1]["paragraphs"][0]["text"]
            self.assertEqual(p_txt.count("技术部"), 1)
            self.assertEqual(p_txt.count("项目建设领导小组"), 1)
            self.assertIn("项目建设领导小组；办公室；技术部", p_txt)

            # Plain-text 附录一 must be detected as L1 appendix and isolated
            app_sec = parsed["sections"][2]
            self.assertEqual(app_sec["heading"], "附录一 说明")
            self.assertTrue(app_sec["is_appendix"])
            self.assertEqual(app_sec["canonical_section"], "sec.unmapped")

    def test_ai_refiner_frozen_contract_fallback(self):
        # Verify reference_engine safely handles AI returning {} or raising
        parsed = {
            "file_name": "测试大学实验中心.docx",
            "project_nature": "新建",
            "sections": [
                {"heading": "封面与目录", "level": 0, "path": ["封面与目录"], "paragraphs": [], "tables": [], "highlights": [], "is_appendix": False, "canonical_section": "sec.00"},
                {"heading": "第一章 概述", "level": 1, "path": ["第一章 概述"], "paragraphs": [], "tables": [], "highlights": [], "is_appendix": False, "canonical_section": "sec.01"},
                {"heading": "1.1 项目概况", "level": 2, "path": ["第一章 概述", "1.1 项目概况"], "paragraphs": [{"text": "本项目位于上海市徐汇区，由测试大学建设，总投资12000万元，工期18个月，预计于2025年9月开工。", "highlights": []}], "tables": [], "highlights": [], "is_appendix": False, "canonical_section": "sec.01"},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "test.db")
            init_db(dbp)
            pack = docx_engine.load_industry_pack("高校科研")
            issues = linter_engine.lint_parsed_report("rep-x", parsed, pack, db_path=dbp)
            fake_ai = mock.MagicMock()
            fake_ai.extract_report_entities_with_ai.side_effect = RuntimeError("timeout")
            fake_ai.distill_reference_chunk_with_ai.return_value = {}
            with mock.patch.dict("sys.modules", {"ai_refiner": fake_ai}):
                chunks, _ = reference_engine.build_reference_chunks(
                    "rep-x", "测试大学实验中心", parsed, {}, pack, lint_issues=issues, use_ai=True
                )
            self.assertEqual(len(chunks), 1)
            txt = chunks[0]["sanitized_text"]
            self.assertNotIn("测试大学", txt)
            self.assertNotIn("12000万元", txt)
            self.assertNotIn("2025年9月", txt)
            self.assertNotIn("18个月", txt)


class TestRealReportsR3R4R5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.db_path = str(Path(cls.td.name) / "test_archive.db")
        init_db(cls.db_path)
        cls.outline = docx_engine.load_yaml("outline-gov304.yaml")
        cls.results = {}
        for key, path in REPORT_PATHS.items():
            if not path.exists():
                continue
            parsed = docx_engine.parse_docx_structure(str(path))
            mapped = docx_engine.map_sections_to_canonical(parsed["sections"], cls.outline)
            title = docx_engine.clean_report_title(parsed["file_name"])
            region = docx_engine.detect_report_region(parsed, parsed["file_name"])
            industry = docx_engine.detect_report_industry(parsed, parsed["file_name"])
            pack = docx_engine.load_industry_pack(industry)
            benchmarks = docx_engine.extract_benchmarks(parsed, pack)
            issues = linter_engine.lint_parsed_report(f"rep-{key}", parsed, pack, db_path=cls.db_path, benchmarks=benchmarks)
            emap = reference_engine.extract_report_entities(title, parsed, benchmarks, use_ai=False)
            chunks, fterms = reference_engine.build_reference_chunks(
                f"rep-{key}", title, parsed, benchmarks, pack,
                lint_issues=issues, entity_map=emap, use_ai=False, outline_pack=cls.outline,
            )
            blocks = docx_engine.extract_gray_reusable_blocks(parsed, cls.outline, title, entity_map=emap, benchmarks=benchmarks)
            cls.results[key] = {
                "parsed": parsed,
                "mapped": mapped,
                "title": title,
                "region": region,
                "industry": industry,
                "pack": pack,
                "benchmarks": benchmarks,
                "issues": issues,
                "emap": emap,
                "chunks": chunks,
                "blocks": blocks,
            }

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_all_five_paths_loaded(self):
        for k in ("jt_uploads", "jt_backup", "wy_backup", "sy_backup"):
            self.assertIn(k, self.results, f"Missing report sample: {k}")

    def test_r3_titles_regions_industries_benchmarks(self):
        if "sh_uploads" in self.results:
            sh = self.results["sh_uploads"]
            self.assertEqual(sh["title"], "上海财经大学中山北一路校区大数据研究中心")
            self.assertEqual(sh["region"], "上海市")
            self.assertEqual(sh["industry"], "高校科研")
            self.assertNotEqual(sh["region"], "北京市")
            self.assertNotEqual(sh["industry"], "教育设施")
            self.assertEqual(sh["benchmarks"].get("gfa_m2"), 18319)
            self.assertEqual(sh["benchmarks"].get("demolition_m2"), 2758)
            self.assertEqual(sh["benchmarks"].get("investment_wan"), 13032)
            self.assertEqual(sh["benchmarks"].get("power_kw"), 952)
            self.assertIn("2000kVA", str(sh["benchmarks"].get("transformer_kva", "")))

        for k in ("jt_uploads", "jt_backup", "wy_backup", "sy_backup"):
            r = self.results[k]
            self.assertFalse(re.match(r"^\d", r["title"]), f"Title still has leading number: {r['title']}")
            self.assertEqual(r["region"], "北京市")
            self.assertEqual(r["industry"], "教育设施")
            self.assertGreater(r["benchmarks"].get("gfa_m2", 0), 5000)
            self.assertGreater(r["benchmarks"].get("classes", 0), 10)
            self.assertGreater(r["benchmarks"].get("students", 0), 400)

        self.assertEqual(self.results["wy_backup"]["benchmarks"].get("gfa_m2"), 22422.14)
        self.assertEqual(self.results["sy_backup"]["benchmarks"].get("gfa_m2"), 8019.4)
        self.assertEqual(self.results["sy_backup"]["benchmarks"].get("students"), 560)

    def test_r4_shanghai_appendix_no_false_positives_and_trace_cleanup(self):
        if "sh_uploads" not in self.results:
            self.skipTest("SHUFE report sample not available")
        sh = self.results["sh_uploads"]
        # Appendix / attachment sections must NOT trigger linter false positives
        for iss in sh["issues"]:
            self.assertNotIn("附录", iss["location"])
            self.assertNotIn("附件", iss["location"])
        # Trace artifacts & entities must be absent from all sanitized chunks and blocks
        for c in sh["chunks"]:
            txt = c["sanitized_text"]
            self.assertFalse(re.search(r"[〔\[]E\d+(?:[、,，\-–~到至]\s*E?\d+)*[〕\]]|〔P-|🔍|【待补充|依据复核", txt), f"Trace leak in {c['title']}")
            self.assertNotIn("$$", txt)
            for sensitive in ("上海财经大学", "中山北一路校区", "大数据研究中心", "第五教学楼", "虹口区", "13032万元", "2758平方米"):
                self.assertNotIn(sensitive, txt, f"Entity leak '{sensitive}' in {c['title']}: {txt[:180]}")
        for b in sh["blocks"]:
            for sensitive in ("上海财经大学", "中山北一路校区", "大数据研究中心", "虹口区"):
                self.assertNotIn(sensitive, b["template_text"])

    def test_r4_jiangtaixiang_quarantine_txbx_and_masking(self):
        for k in ("jt_uploads", "jt_backup"):
            jt = self.results[k]
            # 1. txbxContent flowchart must not have adjacent duplicate words
            all_raw = "\n".join(p["text"] for s in jt["parsed"]["sections"] for p in s["paragraphs"])
            self.assertNotIn("技术部技术部", all_raw)
            self.assertNotIn("项目建设领导小组项目建设领导小组", all_raw)

            # 2. Quarantine: 10.1 conflict numbers & dirty pollution terms must NOT appear in sanitized chunks
            all_san = "\n".join(c["sanitized_text"] for c in jt["chunks"])
            for dirty in ("13928.01", "16087.30", "22422.14", "22652.79", "病房", "诊察室", "病人活动中心", "机申工程"):
                self.assertNotIn(dirty, all_san, f"Quarantined dirty token '{dirty}' leaked into sanitized_text!")

            c10_1 = [c for c in jt["chunks"] if c["sub_key"] == "10.1"]
            self.assertTrue(c10_1)
            self.assertTrue(
                any(any(tag in n for tag in ("口径与归属", "同一结果两处", "数字打架")) for n in c10_1[0]["quarantined_notes"]),
                f"Unexpected quarantined_notes on 10.1: {c10_1[0]['quarantined_notes']}",
            )

            # 3. Sensitive entities & areas masked (including 酒仙桥/驼房营/19200)
            for sensitive in ("朝阳区", "将台乡", "1016-031", "日坛中学东润分校", "2025年9月", "28个月", "酒仙桥", "驼房营", "19200"):
                self.assertNotIn(sensitive, all_san, f"Sensitive token '{sensitive}' leaked in {k}")
            for b in jt["blocks"]:
                for sensitive in ("朝阳区", "将台乡", "1016-031", "23209.03万元"):
                    self.assertNotIn(sensitive, b["template_text"])

    def test_r4_post_masking_zero_entity_leak_all_reports(self):
        for k, res in self.results.items():
            for c in res["chunks"]:
                for cat, ents in res["emap"].items():
                    for ent in ents:
                        self.assertNotIn(ent, c["sanitized_text"], f"Entity '{ent}' leaked in {k}/{c['title']}")
            for b in res["blocks"]:
                for cat, ents in res["emap"].items():
                    for ent in ents:
                        self.assertNotIn(ent, b["template_text"], f"Entity '{ent}' leaked in block {k}/{b['title']}")

    def test_r5_shanghai_304_mapping_no_double_numbering_and_no_jumps(self):
        if "sh_uploads" not in self.results:
            self.skipTest("SHUFE report sample not available")
        sh = self.results["sh_uploads"]
        chunks = sh["chunks"]
        titles = [c["title"] for c in chunks]
        # No double numbering like "1.1 1.1 ..." or "3.2 5.1 ..." or "9.2 10.1 ..."
        for t in titles:
            self.assertFalse(re.match(r"^\d+(?:\.\d+)*\s+\d+(?:\.\d+)*\b", t), f"Double numbering in '{t}'")
        # No 4.2.1 -> 2.1 truncation in dimensions
        for c in chunks:
            for d in c["dimensions"]:
                self.assertFalse(re.match(r"^\d+\.\d+", d), f"Broken number prefix in dimension '{d}' of '{c['title']}'")
        # Ch12 编制依据 & Ch15 指标复述 must NOT attach to sec.01
        sec01_titles = [c["title"] for c in chunks if c["canonical_section"] == "sec.01"]
        self.assertFalse(any("主要技术经济指标复述" in t for t in sec01_titles))
        self.assertFalse(any(re.search(r"\s编制依据$", t) for t in sec01_titles))
        sec05_titles = [c["title"] for c in chunks if c["canonical_section"] == "sec.05"]
        self.assertTrue(any("招标" in t for t in sec05_titles))
        # All 10 canonical chapters covered (01..10), including Ch2 (学校简介/背景) & Ch6 (运营/安全)
        chapters = {c["canonical_section"].split(".")[1] for c in chunks if c["canonical_section"].startswith("sec.")}
        self.assertEqual(chapters, {"01", "02", "03", "04", "05", "06", "07", "08", "09", "10"})
        # Ch 6.2 建筑设计 & 6.3 结构设计 merged non-empty
        c523 = [c for c in chunks if c["canonical_section"] == "sec.05.2.3"]
        c524 = [c for c in chunks if c["canonical_section"] == "sec.05.2.4"]
        self.assertTrue(c523 and len(c523[0]["sanitized_text"]) > 800)
        self.assertTrue(c524 and len(c524[0]["sanitized_text"]) > 300)

    def test_r5_523_rich_excerpt_and_orthogonal_structure_dimensions(self):
        jt = self.results["jt_uploads"]
        c523 = [c for c in jt["chunks"] if c["canonical_section"] == "sec.05.2.3"][0]
        self.assertGreater(len(c523["sanitized_text"]), 1200)
        self.assertIn("耐火等级", c523["sanitized_text"])
        self.assertIn("无障碍", c523["sanitized_text"])
        self.assertIn("绿建三星", c523["sanitized_text"])
        self.assertIn("设计依据涵盖", c523["sanitized_text"])

        # Also check wy_backup & sy_backup 5.2.3 rich excerpts (> 2000 chars) & no sibling jumps
        for k in ("wy_backup", "sy_backup"):
            c523_other = [c for c in self.results[k]["chunks"] if c["canonical_section"] == "sec.05.2.3"][0]
            self.assertGreater(len(c523_other["sanitized_text"]), 2000)
            # L3 subheadings inside 5.2.3 / 5.2.9 must NOT jump to sibling sec.05.2.1 / sec.05.2.5 / sec.05.2.3
            for s in self.results[k]["parsed"]["sections"]:
                path_str = " > ".join(s.get("path", []))
                if s["level"] >= 3 and "建筑设计说明" in path_str:
                    self.assertEqual(s["canonical_section"], "sec.05.2.3", f"Sibling jump in {k}: {path_str} -> {s['canonical_section']}")
                if s["level"] >= 3 and "项目建设方案 > 室外工程" in path_str:
                    self.assertEqual(s["canonical_section"], "sec.05.2.9", f"Sibling jump in {k}: {path_str} -> {s['canonical_section']}")

        # Check 将台乡 sec.05.2.7 retains full 100+ paragraphs (浅层地热能 / 冷热平衡)
        jt_527_secs = [s for s in jt["parsed"]["sections"] if s.get("canonical_section") == "sec.05.2.7"]
        jt_527_paras = sum(len(s["paragraphs"]) for s in jt_527_secs)
        self.assertGreaterEqual(jt_527_paras, 100, f"将台乡 5.2.7 lost L4 paragraphs: {jt_527_paras}")
        c527 = [c for c in jt["chunks"] if c["canonical_section"] == "sec.05.2.7"][0]
        self.assertIn("浅层地热能", c527["sanitized_text"])
        self.assertIn("冷热平衡", c527["sanitized_text"])

        # Orthogonal non-empty structure vs dimensions across ALL chunks of ALL 5 reports
        for k, res in self.results.items():
            for c in res["chunks"]:
                self.assertTrue(c["structure"], f"Empty structure in {k}/{c['title']}")
                self.assertTrue(c["dimensions"], f"Empty dimensions in {k}/{c['title']}")
                self.assertNotEqual(
                    set(c["structure"]),
                    set(c["dimensions"]),
                    f"Mechanical duplicate structure==dimensions in {k}/{c['title']}",
                )


if __name__ == "__main__":
    unittest.main()
