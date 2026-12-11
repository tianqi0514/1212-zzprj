"""
Isolated unit tests for Milestone M2:
- docx_engine: merged run_highlights, table cell highlights, 17 Word comments, table captions, 6 source categories, benchmark candidates & conflicts
- reference_engine: pre-folding report_citations extraction, discipline mapping, only_confirmed=True gating
- linter_engine: reconcile_report_citations (1283号 etc.), 4-category refactor, prompt-only fix_advice, zero "24个班" hardcoding, all 7 Jiangtaixiang issues

Runs strictly against TemporaryDirectory SQLite DBs with zero live DB writes and zero LLM calls.
"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import docx_engine
import linter_engine
import reference_engine
from db import get_conn, init_db, utc_now

JIANGTAI_CANDIDATES = [
    Path("/data/tianqi-1209-写作/client-assets-backup/学校类-可研/朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx"),
    Path("/data/tianqi-1209-写作/workspace/uploads/1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx"),
    Path("/Users/tianqi/Desktop/1212写作/学校类-可研/朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx"),
]
JIANGTAI_PATH = next((p for p in JIANGTAI_CANDIDATES if p.exists()), None)


class TestM2SyntheticDocxAndCitations(unittest.TestCase):
    def test_merged_highlights_comments_table_captions_and_six_categories(self):
        doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                    xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">
          <w:body>
            <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>第一章 概述</w:t></w:r></w:p>
            <w:p>
              <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>用地面积</w:t></w:r>
              <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>24000平方米</w:t></w:r>
              <w:r><w:t>，</w:t></w:r>
              <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>周边居住区人口约5万人</w:t></w:r>
            </w:p>
            <w:p>
              <w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>按《中小学校设计规范》要求执行</w:t></w:r>
              <w:r><w:rPr><w:highlight w:val="cyan"/></w:rPr><w:t>计算学位=50000×4.2%=2100人</w:t></w:r>
              <w:r><w:rPr><w:highlight w:val="cyan"/></w:rPr><w:t>经验取值指标91.1W/m2</w:t></w:r>
              <w:r><w:rPr><w:highlight w:val="lightGray"/></w:rPr><w:t>本章建设内容同前章总论</w:t></w:r>
            </w:p>
            <w:p>
              <w:commentRangeStart w:id="10"/>
              <w:r><w:t>工程地质条件待地勘补充</w:t></w:r>
              <w:commentRangeEnd w:id="10"/>
              <w:r><w:commentReference w:id="10"/></w:r>
            </w:p>
            <w:p><w:r><w:t>表1-1 主要技术经济指标表</w:t></w:r></w:p>
            <w:tbl>
              <w:tr>
                <w:tc><w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>项目</w:t></w:r></w:p></w:tc>
                <w:tc><w:p><w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>标准值</w:t></w:r></w:p></w:tc>
              </w:tr>
              <w:tr>
                <w:tc><w:p><w:r><w:t>总建筑面积</w:t></w:r></w:p></w:tc>
                <w:tc><w:p><w:r><w:t>32000</w:t></w:r></w:p></w:tc>
              </w:tr>
            </w:tbl>
          </w:body>
        </w:document>"""
        comments_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:comment w:id="10" w:author="tester" w:date="2026-12-10T00:00:00Z">
            <w:p><w:r><w:t>地勘报告核对后补充</w:t></w:r></w:p>
          </w:comment>
        </w:comments>"""
        with tempfile.TemporaryDirectory() as td:
            dpath = Path(td) / "syn.docx"
            with zipfile.ZipFile(dpath, "w") as z:
                z.writestr("word/document.xml", doc_xml)
                z.writestr("word/comments.xml", comments_xml)
            parsed = docx_engine.parse_docx_structure(str(dpath))
            outline = docx_engine.load_yaml("outline-gov304.yaml")
            docx_engine.map_sections_to_canonical(parsed["sections"], outline)

            p0 = parsed["sections"][1]["paragraphs"][0]
            self.assertEqual(
                p0["run_highlights"],
                [
                    {"color": "yellow", "text": "用地面积24000平方米"},
                    {"color": "yellow", "text": "周边居住区人口约5万人"},
                ],
            )
            self.assertEqual(parsed["comments"][0]["canonical_section"], "sec.01")
            self.assertEqual(parsed["comments"][0]["section_heading"], "第一章 概述")
            self.assertEqual(parsed["comments"][0]["anchor_text"], "工程地质条件待地勘补充")

            tables, facts = docx_engine.extract_report_tables_and_facts("rep-syn", parsed)
            self.assertEqual(len(tables), 1)
            self.assertEqual(tables[0]["caption"], "表1-1 主要技术经济指标表")
            self.assertEqual(tables[0]["headers"], ["项目", "标准值"])
            self.assertEqual(tables[0]["row_count"], 1)

            cats = {f["source_category"] for f in facts}
            self.assertTrue({"标准规定", "输入数据", "AI写作推理计算", "可复用段落"}.issubset(cats), cats)
            comment_facts = [f for f in facts if f["fact_kind"] == "comment"]
            self.assertEqual(len(comment_facts), 1)
            self.assertEqual(comment_facts[0]["comment_id"], "10")

    def test_pre_folding_citations_and_reconciliation_rules(self):
        parsed = {
            "file_name": "测试项目.docx",
            "project_nature": "新建",
            "sections": [
                {
                    "heading": "5.2.5 给排水设计",
                    "level": 2,
                    "path": ["第五章 建设方案", "5.2.5 给排水设计"],
                    "canonical_section": "sec.05.2.5",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "1.设计依据", "highlights": []},
                        {"text": "《建筑设计防火规范》GB 50016-2014", "highlights": []},
                        {"text": "《燃气工程项目规范》GB 55010-2021", "highlights": []},
                        {"text": "《消防设施通用规范》GB 5536-2022", "highlights": []},
                        {"text": "《建筑给水排水设计标准》GB 50015-2019", "highlights": []},
                    ],
                    "tables": [],
                },
                {
                    "heading": "7.1.3 工程建设其他费",
                    "level": 3,
                    "path": ["第七章 投资估算", "7.1.3 工程建设其他费"],
                    "canonical_section": "sec.07",
                    "is_appendix": False,
                    "paragraphs": [
                        {
                            "text": "2.项目可研报告编制费：参照《国家计委关于印发〈建设项目前期工作咨询收费暂行规定〉的通知》（计价格〔2002〕1283号）和《关于降低部分建设项目收费标准规范收费行为等有关问题的通知》（计发改价格〔2011〕534号）计取。",
                            "highlights": [],
                        }
                    ],
                    "tables": [],
                },
            ],
        }
        cits = reference_engine.extract_report_citations("rep-cit", parsed)
        # All 4 consecutive citations in 5.2.5 must be extracted BEFORE _fold_standard_citations folds >=3 lines
        c525 = [c for c in cits if c["canonical_section"] == "sec.05.2.5"]
        self.assertEqual(len(c525), 4)
        self.assertTrue(all(c["discipline"] == "给排水" for c in c525))
        c7 = [c for c in cits if c["canonical_section"] == "sec.07"]
        self.assertEqual(len(c7), 2)
        self.assertTrue(all(c["discipline"] == "投资造价" for c in c7))

        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "cit.db")
            init_db(dbp)
            conn = get_conn(dbp)
            now = utc_now()
            conn.execute(
                "INSERT INTO standards (id, name, code, code_norm, code_aliases_json, status, file_linked, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                ("std-50015", "建筑给水排水设计标准", "GB 50015-2019", "GB50015-2019", json.dumps(["GB50015-2019"]), "active", 1, now),
            )
            conn.execute(
                "INSERT INTO standards (id, name, code, code_norm, code_aliases_json, version_group, status, superseded_by, recommended_wording, file_linked, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "std-50016",
                    "建筑设计防火规范",
                    "GB 50016-2014（2018年版）",
                    "GB50016-2014(2018年版)",
                    json.dumps(["GB50016-2014", "GB50016-2014(2018年版)"]),
                    "GB50016-2014",
                    "partial",
                    "GB 55037-2022",
                    "部分条文现行，强制性内容请改引 GB 55037-2022",
                    0,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO standards (id, name, code, code_norm, code_aliases_json, status, superseded_by, recommended_wording, file_linked, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    "std-1283",
                    "建设项目前期工作咨询收费暂行规定",
                    "计价格〔1999〕1283号",
                    "计价格[1999]1283号",
                    json.dumps(["计价格[1999]1283号", "计价格〔1999〕1283号"], ensure_ascii=False),
                    "repealed",
                    "发改价格〔2015〕299号",
                    "已废止，请改引发改价格〔2015〕299号",
                    0,
                    now,
                ),
            )
            conn.commit()
            conn.close()

            reconciled = linter_engine.reconcile_report_citations(cits, db_path=dbp)
            by_code = {c["code_norm"]: c for c in reconciled}
            self.assertEqual(by_code["GB50015-2019"]["match_status"], "active")
            self.assertEqual(by_code["GB50015-2019"]["matched_standard_id"], "std-50015")
            self.assertEqual(by_code["GB50016-2014"]["match_status"], "partial")
            self.assertEqual(by_code["GB50016-2014"]["superseded_by"], "GB 55037-2022")
            self.assertEqual(by_code["GB5536-2022"]["match_status"], "code_error")
            self.assertEqual(by_code["GB55010-2021"]["match_status"], "code_error")
            self.assertEqual(by_code["GB55010-2021"]["superseded_by"], "GB 55009-2021")
            self.assertEqual(by_code["计价格[2002]1283号"]["match_status"], "repealed")
            self.assertEqual(by_code["计价格[2002]1283号"]["superseded_by"], "发改价格〔2015〕299号")
            self.assertIn("1999", by_code["计价格[2002]1283号"]["note"])
            # Same-paragraph 534号 must NOT be mislabeled repealed by 1283号
            self.assertNotEqual(by_code["计发改价格[2011]534号"]["match_status"], "repealed")

    def test_generalized_36_class_student_mismatch_zero_hardcoding(self):
        parsed = {
            "file_name": "某36班完全中学可行性研究报告.docx",
            "project_nature": "新建",
            "sections": [
                {"heading": "封面与目录", "level": 0, "path": ["封面与目录"], "paragraphs": [], "tables": [], "highlights": [], "is_appendix": False, "canonical_section": "sec.00"},
                {
                    "heading": "第三章 需求分析与产出方案",
                    "level": 1,
                    "path": ["第三章 需求分析与产出方案"],
                    "canonical_section": "sec.03",
                    "is_appendix": False,
                    "paragraphs": [{"text": "本项目可容纳36教学班、1620个中学学位。", "highlights": []}],
                    "tables": [],
                },
                {
                    "heading": "第五章 建设方案",
                    "level": 1,
                    "path": ["第五章 建设方案"],
                    "canonical_section": "sec.05",
                    "is_appendix": False,
                    "paragraphs": [{"text": "本项目拟建设36个班（1560人）完全中学。", "highlights": []}],
                    "tables": [],
                },
            ],
        }
        pack = docx_engine.load_industry_pack("教育设施")
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "gen.db")
            init_db(dbp)
            issues = linter_engine.lint_parsed_report("rep-36", parsed, pack, db_path=dbp)
        stu_issues = [i for i in issues if i["check_category"] == "口径与归属" and "1560" in i["snippet"] and "1620" in i["snippet"]]
        self.assertTrue(stu_issues, f"Expected 36-class student mismatch (1560 vs 1620), got: {issues}")
        for iss in issues:
            self.assertNotIn("主口径", iss["fix_advice"])

    def test_phrasing_variants_water_staffing_inline_and_table_student_metric(self):
        parsed = {
            "file_name": "某36班完全中学可行性研究报告.docx",
            "project_nature": "新建",
            "sections": [
                {"heading": "封面与目录", "level": 0, "path": ["封面与目录"], "paragraphs": [], "tables": [], "highlights": [], "is_appendix": False, "canonical_section": "sec.00"},
                {
                    "heading": "1.1 项目概况",
                    "level": 2,
                    "path": ["第一章 概述", "1.1 项目概况"],
                    "canonical_section": "sec.01",
                    "is_appendix": False,
                    "paragraphs": [],
                    "tables": [
                        [
                            ["序号", "指标名称", "单位", "数量"],
                            ["1", "在校学生人数", "人", "1620"],
                        ]
                    ],
                },
                {
                    "heading": "3.2 教职工编制",
                    "level": 2,
                    "path": ["第三章 需求分析", "3.2 教职工编制"],
                    "canonical_section": "sec.03",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "按照定额公式计算，本项目教职工编制为 120×(1+15%)=138人，但后文按实际需求核定共计教职工190人。", "highlights": []},
                        {"text": "另有一处笔误公式：120×(1+15%)=180人。", "highlights": []},
                    ],
                    "tables": [],
                },
                {
                    "heading": "5.2.5 给排水设计",
                    "level": 2,
                    "path": ["第五章 建设方案", "5.2.5 给排水设计"],
                    "canonical_section": "sec.05.2.5",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "经测算，本工程最高日生活用水量185.0立方米，最大时生活用水量28.4立方米。", "highlights": []},
                    ],
                    "tables": [
                        [
                            ["序号", "项目", "数量", "日用水定额", "日用水量", "最大时用水量"],
                            ["1", "教学、实验楼", "1500", "35", "52.5", "8.0"],
                            ["", "合计", "", "", "110.0", "21.5"],
                        ]
                    ],
                },
            ],
        }
        pack = docx_engine.load_industry_pack("教育设施")
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "variants.db")
            init_db(dbp)
            issues = linter_engine.lint_parsed_report("rep-var", parsed, pack, db_path=dbp)

        water = [i for i in issues if i["check_category"] == "同一结果两处" and "110" in i["snippet"] and "185" in i["snippet"] and "21.5" in i["snippet"] and "28.4" in i["snippet"]]
        self.assertTrue(water, f"Expected water prose regex to match 最高日生活用水量/最大时生活用水量, got: {issues}")

        staff = [i for i in issues if i["check_category"] == "章节因果与约束" and "138" in i["snippet"] and ("190" in i["snippet"] or "180" in i["snippet"])]
        self.assertTrue(staff, f"Expected inline staffing formula 120×(1+15%)=138人 check, got: {issues}")

        stu = [i for i in issues if i["check_category"] == "口径与归属" and "1620" in i["snippet"] and "1500" in i["snippet"]]
        self.assertTrue(stu, f"Expected table row 在校学生人数|人|1620 vs 1500 mismatch, got: {issues}")

    def test_two_stage_search_reference_only_confirmed_gating(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "gate.db")
            init_db(dbp)
            conn = get_conn(dbp)
            now = utc_now()
            conn.execute(
                "INSERT INTO history_reports (id, name, file_path, file_sha256, industry, region, outline_type, benchmarks_json, archived, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("rep-1", "示范学校", "/tmp/a.docx", "deadbeef1234", "教育设施", "北京市", "304十章", "{}", 1, now),
            )
            conn.execute(
                "INSERT INTO reference_chunks (id, report_id, canonical_section, sub_key, title, raw_excerpt, sanitized_text, confirmed, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("rc-unconf", "rep-1", "sec.05.2.5", "5.2.5", "给排水设计", "给水系统", "未确认给排水参考段落", 0, now),
            )
            conn.execute(
                "INSERT INTO reference_chunks (id, report_id, canonical_section, sub_key, title, raw_excerpt, sanitized_text, confirmed, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("rc-conf", "rep-1", "sec.05.2.5", "5.2.5", "给排水设计", "给水系统", "已确认给排水参考段落", 1, now),
            )
            conn.commit()
            conn.close()

            res_default = reference_engine.two_stage_search_reference("给排水设计", canonical_section="sec.05.2.5", only_archived=True, db_path=dbp)
            ids_default = [r["id"] for r in res_default["results"]]
            self.assertEqual(ids_default, ["rc-conf"])

            res_admin = reference_engine.two_stage_search_reference("给排水设计", canonical_section="sec.05.2.5", only_archived=True, only_confirmed=False, db_path=dbp)
            ids_admin = {r["id"] for r in res_admin["results"]}
            self.assertEqual(ids_admin, {"rc-conf", "rc-unconf"})


@unittest.skipIf(JIANGTAI_PATH is None, "Jiangtaixiang .docx fixture not found")
class TestM2JiangtaixiangGroundTruth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.db_path = str(Path(cls.td.name) / "jt_m2.db")
        init_db(cls.db_path)
        conn = get_conn(cls.db_path)
        now = utc_now()
        conn.execute(
            "INSERT INTO standards (id, name, code, code_norm, code_aliases_json, status, superseded_by, recommended_wording, file_linked, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "std-1283",
                "建设项目前期工作咨询收费暂行规定",
                "计价格〔1999〕1283号",
                "计价格[1999]1283号",
                json.dumps(["计价格[1999]1283号", "计价格〔1999〕1283号"], ensure_ascii=False),
                "repealed",
                "发改价格〔2015〕299号",
                "已废止，请改引发改价格〔2015〕299号",
                0,
                now,
            ),
        )
        conn.commit()
        conn.close()
        cls.parsed = docx_engine.parse_docx_structure(str(JIANGTAI_PATH))
        cls.outline = docx_engine.load_yaml("outline-gov304.yaml")
        docx_engine.map_sections_to_canonical(cls.parsed["sections"], cls.outline)
        cls.pack = docx_engine.load_industry_pack("教育设施")
        cls.selected, cls.candidates, cls.conflicts = docx_engine.extract_benchmarks_with_candidates(cls.parsed, cls.pack)
        cls.tables, cls.facts = docx_engine.extract_report_tables_and_facts("rep-jt", cls.parsed)
        cls.citations = reference_engine.extract_report_citations("rep-jt", cls.parsed)
        cls.reconciled_cits = linter_engine.reconcile_report_citations(cls.citations, db_path=cls.db_path)
        cls.issues = linter_engine.lint_parsed_report("rep-jt", cls.parsed, cls.pack, db_path=cls.db_path, benchmarks=cls.selected)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_highlights_17_comments_tables_and_6_categories(self):
        self.assertEqual(len(self.parsed["comments"]), 17)
        for c in self.parsed["comments"]:
            self.assertTrue(c.get("canonical_section"), f"Comment {c['id']} missing canonical_section")
            self.assertTrue(c.get("section_heading"), f"Comment {c['id']} missing section_heading")
            self.assertTrue(c.get("anchor_text"), f"Comment {c['id']} missing anchor_text")

        colors = {f["highlight_color"] for f in self.facts if f["highlight_color"]}
        self.assertEqual(colors, {"yellow", "green", "cyan", "lightGray"})
        comment_facts = [f for f in self.facts if f["fact_kind"] == "comment"]
        self.assertEqual(len(comment_facts), 17)
        cats = {f["source_category"] for f in self.facts}
        self.assertEqual(cats, {"标准规定", "输入数据", "可复用段落", "AI写作推理计算", "写作批注/编排指引"})

        water_tbls = [t for t in self.tables if "最高日用水量" in t["caption"] or "表5-4" in t["caption"]]
        self.assertTrue(water_tbls, "Expected 表5-4 caption on water table")

    def test_benchmark_candidates_and_conflicts(self):
        self.assertEqual(docx_engine.extract_benchmarks(self.parsed, self.pack), self.selected)
        self.assertIn("students", self.conflicts)
        self.assertEqual(set(self.conflicts["students"]["distinct_values"]), {1080, 1020})
        self.assertIn("gfa_m2", self.conflicts)
        for v in (27428.57, 27587, 22422.14, 13928.01):
            self.assertIn(v, self.conflicts["gfa_m2"]["distinct_values"])
        self.assertIn("investment_wan", self.conflicts)
        for v in (23209.03, 22652.79, 16087.3):
            self.assertIn(v, self.conflicts["investment_wan"]["distinct_values"])
        for k, clist in self.candidates.items():
            for item in clist:
                self.assertEqual(set(item.keys()), {"value", "location", "source_type", "snippet", "count"})

    def test_all_7_jiangtaixiang_issues_and_4_categories_and_prompt_only(self):
        valid_cats = {"同一结果两处", "口径与归属", "章节因果与约束", "依据"}
        for iss in self.issues:
            self.assertIn(iss["check_category"], valid_cats)
            self.assertEqual(iss["disposition_status"], "open")
            self.assertNotIn("主口径", iss["fix_advice"])
            self.assertNotIn("异常历史残留已隔离", iss["fix_advice"])

        # 1. Water supply 21.2 vs 23.2 and 92.93 vs 168.5 -> 同一结果两处
        water = [i for i in self.issues if i["check_category"] == "同一结果两处" and "21.2" in i["snippet"] and "23.2" in i["snippet"] and "92.93" in i["snippet"] and "168.5" in i["snippet"]]
        self.assertTrue(water, "Missing water supply conflict 21.2/23.2 & 92.93/168.5")

        # 2. Monomer sum 27587 vs 27428.57 -> 同一结果两处
        mono = [i for i in self.issues if i["check_category"] == "同一结果两处" and "27587" in i["snippet"]]
        self.assertTrue(mono, "Missing monomer area sum 27587 conflict")

        # 3. Students 1080 vs 1020 -> 口径与归属
        stu = [i for i in self.issues if i["check_category"] == "口径与归属" and "1080" in i["snippet"] and "1020" in i["snippet"]]
        self.assertTrue(stu, "Missing student count mismatch 1080 vs 1020")

        # 4. Energy / Ch4 / Ch10 GFA carry-over 22422.14 & 13928.01 -> 口径与归属
        drift = [i for i in self.issues if i["check_category"] == "口径与归属" and "22422.1" in i["snippet"] and "沿用其他项目" in i["snippet"]]
        self.assertTrue(drift, "Missing carry-over GFA drift 22422.14")
        self.assertTrue(drift[0]["flagged_refs"], "Carry-over GFA drift must attach flagged_refs for quarantine")

        # 5. Staffing 84*1.1=92 vs 148 -> 章节因果与约束
        staff = [i for i in self.issues if i["check_category"] == "章节因果与约束" and "92" in i["snippet"] and "148" in i["snippet"]]
        self.assertTrue(staff, "Missing staffing formula check 92 vs 148")

        # 6. Parking 40*21=520 vs 13辆 -> 章节因果与约束
        park = [i for i in self.issues if i["check_category"] == "章节因果与约束" and "520" in i["snippet"] and "13" in i["snippet"]]
        self.assertTrue(park, "Missing parking arithmetic check 40x21=520 vs 13")

        # 7. Repealed 1283号文 -> 依据
        cit_1283 = [i for i in self.issues if i["check_category"] == "依据" and "1283号" in i["snippet"]]
        self.assertTrue(cit_1283, "Missing repealed 1283号文 issue")
        rec_1283 = [c for c in self.reconciled_cits if "1283" in c["code_norm"]]
        self.assertTrue(rec_1283 and rec_1283[0]["match_status"] == "repealed")
        self.assertEqual(rec_1283[0]["superseded_by"], "发改价格〔2015〕299号")

        # Verify quarantine map covers 8.3 (sec.08), 10.1 (sec.10), template pollution, placeholders, 1283号
        qmap = linter_engine.extract_quarantined_para_keys(self.issues)
        q_secs = {self.parsed["sections"][s_idx].get("canonical_section") for s_idx, _p in qmap}
        self.assertTrue({"sec.04", "sec.07", "sec.08", "sec.10"}.issubset(q_secs), q_secs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
