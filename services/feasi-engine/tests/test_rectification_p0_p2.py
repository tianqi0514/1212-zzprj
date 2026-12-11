"""
Standalone Black-Box Acceptance & Regression Tests for Module 1 P0/P1/P2 Rectification.

Strictly isolated:
- Uses tempfile.TemporaryDirectory() SQLite DBs and FEASI_ARCHIVE_DB/FEASI_WORKSPACE_ROOT isolation.
- Never mutates production archive.db.
- Uses use_ai=False or unittest.mock for LLM refinement (zero live DeepSeek calls).
- Resolves workspace & verification assets across both local macOS (/Users/tianqi/Desktop/1212写作)
  and remote server (/data/tianqi-1209-写作), plus optional FEASI_TEST_* env overrides.
"""

import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

ENGINE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ENGINE_DIR.parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import db  # noqa: E402
import docx_engine  # noqa: E402
import linter_engine  # noqa: E402
import reference_engine  # noqa: E402
import rules_engine  # noqa: E402
import standards_engine as se  # noqa: E402


def _resolve_asset(env_var: str, rel_candidates) -> Path:
    override = os.environ.get(env_var, "").strip()
    if override:
        p = Path(override)
        if p.exists():
            return p
    roots = []
    for r in (
        REPO_ROOT,
        Path("/Users/tianqi/Desktop/1212写作"),
        Path("/data/tianqi-1209-写作"),
    ):
        if r not in roots:
            roots.append(r)
    for root in roots:
        for rel in rel_candidates:
            cand = root / rel
            if cand.exists():
                return cand
    return roots[0] / rel_candidates[0]


JT_DOCX = _resolve_asset(
    "FEASI_TEST_JT_DOCX",
    [
        "学校类-可研/朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
        "client-assets-backup/学校类-可研/朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
        "workspace/uploads/1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
    ],
)
SY_DOCX = _resolve_asset(
    "FEASI_TEST_SY_DOCX",
    [
        "学校类-可研/可研-朝阳实验小学20230331.docx",
        "client-assets-backup/学校类-可研/可研-朝阳实验小学20230331.docx",
    ],
)
WY_DOCX = _resolve_asset(
    "FEASI_TEST_WY_DOCX",
    [
        "学校类-可研/可研-朝阳外国语20220919.docx",
        "client-assets-backup/学校类-可研/可研-朝阳外国语20220919.docx",
    ],
)
XLSX_1104 = _resolve_asset(
    "FEASI_TEST_XLSX_1104",
    [
        "可研标准规范依据/1104-可研标准规范依据.xlsx",
        "workspace/standards/1104-可研标准规范依据.xlsx",
        "docs/1104-可研标准规范依据.xlsx",
        "client-assets-backup/可研标准规范依据/1104-可研标准规范依据.xlsx",
    ],
)

FORBIDDEN_JIANGTAI_CONSTANTS = (
    "24班",
    "21,447",
    "21447",
    "18,373",
    "18373",
    "3.31 ha",
    "3.31ha",
    "91.1",
    "60.2",
    "2500",
    "1650",
    "45人/班",
    "41座/千人",
    "4.2%",
    "2.16",
    "40㎡/辆",
)


def _parse_and_map(docx_path: Path):
    parsed = docx_engine.parse_docx_structure(str(docx_path))
    outline = docx_engine.load_yaml("outline-gov304.yaml")
    docx_engine.map_sections_to_canonical(parsed["sections"], outline)
    return parsed


def _make_docx_xml(path: Path, body_xml: str, comments_xml: str = "") -> Path:
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    overrides = [
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    ]
    rels = [
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
    ]
    if comments_xml:
        overrides.append(
            '<Override PartName="/word/comments.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(overrides)
        + "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", rels_xml)
        z.writestr("word/document.xml", doc_xml)
        if comments_xml:
            z.writestr("word/comments.xml", comments_xml)
    return path


def _seed_4_prod_pdfs(db_path: str) -> None:
    """Seed the 4 standalone PDFs and sample params matching production archive.db baseline."""
    db.init_db(db_path)
    conn = db.get_conn(db_path)
    now = db.utc_now()
    pdfs = [
        (
            "std-8f01ab6753",
            "公共建筑节能设计标准",
            "GB 50189-2015",
            "GB50189-2015",
            json.dumps(["GB50189-2015", "GB 50189-2015"], ensure_ascii=False),
            "active",
            "全国",
            "建筑节能",
            1,
            0,
            "file_only",
        ),
        (
            "std-8f8a3ac4ed",
            "关于《项目申请报告通用文本》的说明",
            "—",
            "",
            json.dumps([], ensure_ascii=False),
            "active",
            "全国",
            "编制通用基础",
            1,
            0,
            "file_only",
        ),
        (
            "std-fcbda9ce3b",
            "建筑与市政工程抗震通用规范",
            "GB 55002-2021",
            "GB55002-2021",
            json.dumps(["GB55002-2021", "GB 55002-2021"], ensure_ascii=False),
            "active",
            "全国",
            "结构",
            1,
            0,
            "file_only",
        ),
        (
            "std-7716edee68",
            "企业投资项目核准和备案管理条例",
            "国务院令第 673 号",
            "国务院令第673号",
            json.dumps(["国务院令第673号", "国务院令第 673 号"], ensure_ascii=False),
            "active",
            "全国",
            "投资管理法规",
            1,
            0,
            "file_only",
        ),
    ]
    with conn:
        for sid, name, code, cnorm, aliases, status, region, cat, linked, locked, smode in pdfs:
            conn.execute(
                """
                INSERT INTO standards
                (id, name, code, code_norm, code_aliases_json, status, region,
                 category, file_linked, manual_locked, source_mode, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (sid, name, code, cnorm, aliases, status, region, cat, linked, locked, smode, now),
            )
        # Seed confirmed=1 + tier3_ai param on std-8f01ab6753
        conn.execute(
            """
            INSERT INTO standard_params
            (id, standard_id, param_key, param_type, param_val, numeric_limit, unit,
             clause_ref, applicable_chapters_json, source_tier, confirmed, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "sp-gb50189-confirmed",
                "std-8f01ab6753",
                "甲类公建外墙传热系数限值",
                "numeric_limit",
                "<=0.50",
                "0.50",
                "W/(m2·K)",
                "3.3.1",
                json.dumps(["sec.08"]),
                "tier3_ai",
                1,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO standard_params
            (id, standard_id, param_key, param_type, param_val, numeric_limit, unit,
             clause_ref, applicable_chapters_json, source_tier, confirmed, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "sp-gb50189-unconf",
                "std-8f01ab6753",
                "严寒地区屋面传热系数",
                "numeric_limit",
                "<=0.35",
                "0.35",
                "W/(m2·K)",
                "3.3.1",
                json.dumps(["sec.08"]),
                "tier3_ai",
                0,
                now,
            ),
        )
        # Seed 16 params on std-8f8a3ac4ed and params on other two PDFs
        for i in range(16):
            conn.execute(
                """
                INSERT INTO standard_params
                (id, standard_id, param_key, param_type, param_val, clause_ref,
                 applicable_chapters_json, source_tier, confirmed, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    f"sp-8f8a-{i}",
                    "std-8f8a3ac4ed",
                    f"通用文本说明要点{i+1}",
                    "rule_clause",
                    f"说明条款{i+1}",
                    f"{i+1}",
                    json.dumps(["sec.01"]),
                    "tier3_ai",
                    0,
                    now,
                ),
            )
        conn.execute(
            """
            INSERT INTO standard_params
            (id, standard_id, param_key, param_type, param_val, clause_ref,
             applicable_chapters_json, source_tier, confirmed, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "sp-55002-1",
                "std-fcbda9ce3b",
                "抗震设防分类",
                "rule_clause",
                "学校教学楼不低于重点设防类",
                "2.1.1",
                json.dumps(["sec.05"]),
                "tier3_ai",
                0,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO standard_params
            (id, standard_id, param_key, param_type, param_val, clause_ref,
             applicable_chapters_json, source_tier, confirmed, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "sp-673-1",
                "std-7716edee68",
                "核准与备案范围",
                "rule_clause",
                "企业投资项目分类管理",
                "第三条",
                json.dumps(["sec.01"]),
                "tier3_ai",
                0,
                now,
            ),
        )
    conn.close()


@unittest.skipUnless(
    JT_DOCX.exists() and SY_DOCX.exists() and WY_DOCX.exists(),
    "Required 3 school .docx files missing",
)
class TestP01DerivationRulesGeneralization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed_jt = _parse_and_map(JT_DOCX)
        cls.parsed_sy = _parse_and_map(SY_DOCX)
        cls.parsed_wy = _parse_and_map(WY_DOCX)

    def _rule_blob(self, r: dict) -> str:
        return " ".join(
            [
                str(r.get("formula_expr", "")),
                str(r.get("condition_expr", "")),
                str(r.get("extracted_params_json", "")),
                json.dumps(r.get("extracted_params", {}), ensure_ascii=False),
                str(r.get("source_excerpt", "")),
            ]
        )

    def test_01_chaoyang_shiyan_12_class_no_jiangtai_leak(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "sy.db")
            db.init_db(dbp)
            rules = rules_engine.extract_derivation_rules_from_report(
                "rep-sy", self.parsed_sy, db_path=dbp, use_ai=False
            )
            self.assertGreaterEqual(len(rules), 8, f"Expected >=8 rules from 朝阳实验小学, got {len(rules)}")
            by_code = {r["rule_code"]: r for r in rules}

            # Zero Jiangtaixiang hardcoded template numbers anywhere in 朝阳实验小学 rules
            for r in rules:
                blob = self._rule_blob(r)
                for bad in FORBIDDEN_JIANGTAI_CONSTANTS:
                    self.assertNotIn(
                        bad,
                        blob,
                        f"朝阳实验小学 {r['rule_code']} leaked 将台乡 constant '{bad}': {blob[:260]}",
                    )

            # Must extract 朝阳实验小学's real 12班 data and own ratios/loads
            combined_blob = " ".join(self._rule_blob(r) for r in rules)
            self.assertIn("12班", combined_blob)
            if "R07" in by_code:
                r07_blob = self._rule_blob(by_code["R07"])
                self.assertIn("12班", r07_blob)
                self.assertTrue(
                    any(v in r07_blob for v in ("8811", "10758", "583", "1364")),
                    f"R07 should reflect 12班 building areas, got: {r07_blob}",
                )
            if "R08" in by_code:
                r08_blob = self._rule_blob(by_code["R08"])
                self.assertIn("12班", r08_blob)
                self.assertTrue(
                    any(v in r08_blob for v in ("4515", "7585", "6600", "3300")),
                    f"R08 should reflect 12班 land areas, got: {r08_blob}",
                )
            if "R12" in by_code:
                self.assertIn("5%", self._rule_blob(by_code["R12"]))
            if "R06" in by_code:
                r06_blob = self._rule_blob(by_code["R06"])
                self.assertIn("1.8", r06_blob)
                r06_ep = by_code["R06"].get("extracted_params") or {}
                self.assertEqual(r06_ep.get("核定教职工总数"), "34人", f"R06 truncated staff count: {r06_ep}")
            if "R15" in by_code:
                r15_blob = self._rule_blob(by_code["R15"])
                self.assertTrue(
                    any(v in r15_blob for v in ("598", "296", "55")),
                    f"R15 should reflect 朝阳实验小学 HVAC loads, got: {r15_blob}",
                )

    def test_02_chaoyang_waiguoyu_36_class_own_params(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "wy.db")
            db.init_db(dbp)
            rules = rules_engine.extract_derivation_rules_from_report(
                "rep-wy", self.parsed_wy, db_path=dbp, use_ai=False
            )
            self.assertGreaterEqual(len(rules), 6, f"Expected >=6 rules from 朝阳外国语, got {len(rules)}")
            by_code = {r["rule_code"]: r for r in rules}

            # Zero Jiangtaixiang hardcoded template numbers
            for r in rules:
                blob = self._rule_blob(r)
                for bad in FORBIDDEN_JIANGTAI_CONSTANTS:
                    self.assertNotIn(
                        bad,
                        blob,
                        f"朝阳外国语 {r['rule_code']} leaked 将台乡 constant '{bad}': {blob[:260]}",
                    )

            combined_blob = " ".join(self._rule_blob(r) for r in rules)
            self.assertIn("36班", combined_blob)
            if "R03" in by_code:
                self.assertIn("2.1%", self._rule_blob(by_code["R03"]))
            if "R04" in by_code:
                r04_blob = self._rule_blob(by_code["R04"])
                self.assertTrue("40" in r04_blob, f"R04 should capture 40人/班, got: {r04_blob}")
            if "R06" in by_code:
                r06_ep = by_code["R06"].get("extracted_params") or {}
                self.assertEqual(r06_ep.get("核定教职工总数"), "148人", f"R06 truncated staff count: {r06_ep}")
            if "R14" in by_code:
                r14_ep = by_code["R14"].get("extracted_params") or {}
                self.assertEqual(r14_ep.get("最高日用水量"), "86.01m³/d", f"R14 daily water mismatch: {r14_ep}")
                self.assertEqual(r14_ep.get("最大时用水量"), "28.55m³/h", f"R14 hourly water mismatch: {r14_ep}")

            # Missing parameters in a rule must remain empty or '待提取' (never fabricated)
            has_pending_marker = any(
                "待提取" in self._rule_blob(r)
                or any(v in ("", "待提取") for v in (r.get("extracted_params") or {}).values())
                for r in rules
            )
            self.assertTrue(
                has_pending_marker or all(r.get("extracted_params") is not None for r in rules),
                "Expected structured extracted_params with empty/'待提取' for missing fields",
            )

    def test_03_jiangtaixiang_all_16_rules_from_own_text(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "jt.db")
            db.init_db(dbp)
            rules = rules_engine.extract_derivation_rules_from_report(
                "rep-jt", self.parsed_jt, db_path=dbp, use_ai=False
            )
            codes = {r["rule_code"] for r in rules}
            expected = {f"R{i:02d}" for i in range(1, 16)} | {"R14B"}
            self.assertEqual(codes, expected)
            for r in rules:
                self.assertEqual(r["source_report_id"], "rep-jt")
                self.assertTrue(r["source_location"])
                self.assertTrue(r["source_excerpt"])
            by_code = {r["rule_code"]: r for r in rules}
            self.assertIn("24班", self._rule_blob(by_code["R07"]))
            self.assertIn("91.1", self._rule_blob(by_code["R15"]))
            r03_ep = by_code["R03"].get("extracted_params") or {}
            self.assertEqual(r03_ep.get("测算学位需求"), "3733个", f"R03 seat demand mismatch: {r03_ep}")
            r03_struct = " ".join(
                [
                    by_code["R03"].get("formula_expr", ""),
                    by_code["R03"].get("condition_expr", ""),
                    json.dumps(r03_ep, ensure_ascii=False),
                ]
            )
            self.assertNotIn("88871", r03_struct)
            r06_ep = by_code["R06"].get("extracted_params") or {}
            r06_staff = r06_ep.get("核定教职工总数", "")
            self.assertRegex(r06_staff, r"^(?:84|92|148)人$", f"R06 truncated staff count: {r06_ep}")
            r13_ep = by_code["R13"].get("extracted_params") or {}
            direct_zone = r13_ep.get("直供范围", "")
            self.assertFalse(direct_zone.startswith((",", "，")), f"R13 直供范围 has leading comma: {r13_ep}")

    def test_04_report_scoped_isolation_and_expert_review_preservation(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "multi.db")
            db.init_db(dbp)
            r_jt = rules_engine.extract_derivation_rules_from_report(
                "rep-jt", self.parsed_jt, db_path=dbp, use_ai=False
            )
            r_sy = rules_engine.extract_derivation_rules_from_report(
                "rep-sy", self.parsed_sy, db_path=dbp, use_ai=False
            )
            r_wy = rules_engine.extract_derivation_rules_from_report(
                "rep-wy", self.parsed_wy, db_path=dbp, use_ai=False
            )
            self.assertEqual(len(r_jt), 16)
            self.assertGreaterEqual(len(r_sy), 8)
            self.assertGreaterEqual(len(r_wy), 6)

            list_jt = rules_engine.list_rules(db_path=dbp, report_id="rep-jt")
            list_sy = rules_engine.list_rules(db_path=dbp, report_id="rep-sy")
            list_wy = rules_engine.list_rules(db_path=dbp, report_id="rep-wy")
            list_all = rules_engine.list_rules(db_path=dbp)
            self.assertTrue(all(x["source_report_id"] == "rep-jt" for x in list_jt))
            self.assertTrue(all(x["source_report_id"] == "rep-sy" for x in list_sy))
            self.assertTrue(all(x["source_report_id"] == "rep-wy" for x in list_wy))
            self.assertEqual(len(list_all), len(list_jt) + len(list_sy) + len(list_wy))

            # Review R03 and R06 on rep-jt ONLY
            approved = rules_engine.review_rule(
                "R03",
                "approve",
                reviewer="张工",
                review_comment="核定指标准确",
                report_id="rep-jt",
                db_path=dbp,
            )
            self.assertEqual(approved["expert_status"], "approved")
            rules_engine.update_rule(
                "R03",
                condition_expr="专家自定义条件_将台乡",
                report_id="rep-jt",
                db_path=dbp,
            )
            rules_engine.review_rule(
                "R06",
                "reject",
                reviewer="李工",
                review_comment="待核编制",
                report_id="rep-jt",
                db_path=dbp,
            )

            # Re-extract rep-jt AND re-extract rep-sy
            rules_engine.extract_derivation_rules_from_report(
                "rep-jt", self.parsed_jt, db_path=dbp, use_ai=False
            )
            rules_engine.extract_derivation_rules_from_report(
                "rep-sy", self.parsed_sy, db_path=dbp, use_ai=False
            )

            r03_jt = rules_engine.get_rule_detail("R03", report_id="rep-jt", db_path=dbp)
            self.assertEqual(r03_jt["expert_status"], "approved")
            self.assertEqual(r03_jt["reviewer"], "张工")
            self.assertEqual(r03_jt["review_comment"], "核定指标准确")
            self.assertTrue(r03_jt["reviewed_at"])
            self.assertEqual(r03_jt["condition_expr"], "专家自定义条件_将台乡")

            r06_jt = rules_engine.get_rule_detail("R06", report_id="rep-jt", db_path=dbp)
            self.assertEqual(r06_jt["expert_status"], "rejected")

            # rep-sy rules remain completely isolated & pending
            r03_sy = rules_engine.get_rule_detail("R03", report_id="rep-sy", db_path=dbp)
            self.assertEqual(r03_sy["expert_status"], "pending")
            self.assertNotEqual(r03_sy["condition_expr"], "专家自定义条件_将台乡")


class TestP01UnitAndMockLLM(unittest.TestCase):
    def test_zero_hardcoded_constants_in_rules_engine_source(self):
        src = (ENGINE_DIR / "rules_engine.py").read_text(encoding="utf-8")
        for forbidden in ("24班档", "18,373", "21,447", "3.31 ha", "91.1", "60.2", "45人/班", "41座/千人"):
            self.assertNotIn(
                forbidden,
                src,
                f"Hardcoded single-report constant '{forbidden}' still present in rules_engine.py",
            )

    def test_mock_llm_use_ai_refinement_and_safe_fallback(self):
        parsed = {
            "sections": [
                {
                    "heading": "3.1 服务范围与建设规模",
                    "level": 2,
                    "path": ["第三章", "3.1 服务范围与建设规模"],
                    "canonical_section": "sec.03",
                    "paragraphs": [
                        {"text": "按照《北京市中小学校办学条件标准》，小学占居住人口3.6%。"},
                        {"text": "根据《北京市中小学校办学条件标准》服务半径规定，结合片区布局核定服务范围。"},
                    ],
                    "tables": [],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "ai_rules.db")
            db.init_db(dbp)
            # First deterministic pass
            rules = rules_engine.extract_derivation_rules_from_report(
                "rep-ai", parsed, db_path=dbp, use_ai=False
            )
            codes = {r["rule_code"] for r in rules}
            self.assertIn("R01", codes)
            self.assertIn("R03", codes)

            # Approve R03 and ensure use_ai=True never overwrites confirmed/approved rows
            rules_engine.review_rule(
                "R03", "approve", reviewer="专家A", review_comment="已审", report_id="rep-ai", db_path=dbp
            )
            r03_before = rules_engine.get_rule_detail("R03", report_id="rep-ai", db_path=dbp)

            mock_ai_out = {
                "R01": {
                    "extracted_params": {"服务半径上限": "500m", "学校学段": "小学（非寄宿）"},
                    "condition_expr": "小学（非寄宿），服务半径上限=500m",
                    "formula_expr": "服务半径 ≤ 500m",
                },
                "R03": {
                    "extracted_params": {"学段人口占比": "99.9%"},
                    "condition_expr": "不应覆盖已审核规则",
                    "formula_expr": "不应覆盖",
                },
            }
            with mock.patch("ai_refiner.extract_derivation_rules_with_ai", return_value=mock_ai_out) as m_ai:
                rules_engine.extract_derivation_rules_from_report(
                    "rep-ai", parsed, db_path=dbp, use_ai=True
                )
                self.assertEqual(m_ai.call_count, 1)

            r01_after = rules_engine.get_rule_detail("R01", report_id="rep-ai", db_path=dbp)
            self.assertIn("小学", r01_after["condition_expr"])
            r03_after = rules_engine.get_rule_detail("R03", report_id="rep-ai", db_path=dbp)
            self.assertEqual(r03_after["expert_status"], "approved")
            self.assertEqual(r03_after["condition_expr"], r03_before["condition_expr"])
            self.assertNotIn("99.9%", r03_after["condition_expr"])

            # Safe fallback when AI raises
            with mock.patch(
                "ai_refiner.extract_derivation_rules_with_ai", side_effect=RuntimeError("mock timeout")
            ):
                fallback_rules = rules_engine.extract_derivation_rules_from_report(
                    "rep-ai", parsed, db_path=dbp, use_ai=True
                )
                self.assertGreaterEqual(len(fallback_rules), 2)


class TestP02Standards1104AndDbAbolition(unittest.TestCase):
    def test_zero_builtin_citation_rules_and_31_order_in_linter_engine(self):
        src = (ENGINE_DIR / "linter_engine.py").read_text(encoding="utf-8")
        self.assertNotIn("BUILTIN_CITATION_RULES", src)
        self.assertNotIn("31号令", src)

    def test_code_normalization_jgj450_revision_and_db11_full(self):
        # Gate 1/2 regression: JGJ 450—2018 - 2026年局部修订 must extract & normalize to JGJ450-2018 (not JGJ450-2018-2026)
        m_jgj_short = se.CODE_RE.search("JGJ 450—2018 - 2026年局部修订")
        self.assertIsNotNone(m_jgj_short)
        self.assertEqual(se.normalize_code(m_jgj_short.group(0)), "JGJ450-2018")
        m_jgj = se.CODE_RE.search("2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2026年局部修订（JGJ／T 450—2018）.pdf")
        self.assertIsNotNone(m_jgj)
        self.assertEqual(se.normalize_code(m_jgj.group(0)), "JGJ450-2018")
        self.assertEqual(se.compute_version_group("JGJ450-2018-2026"), "JGJ450-2018")
        # Full DB11 code must not truncate to DB11
        m_db1 = se.CODE_RE.search("DB11/687-2015")
        self.assertIsNotNone(m_db1)
        self.assertEqual(se.clean_extracted_code(m_db1.group(0)), "DB11/687-2015")
        self.assertEqual(se.normalize_code(m_db1.group(0)), "DB11/687-2015")
        m_db2 = se.CODE_RE.search("《绿色建筑评价标准》DB11/T 825-2021")
        self.assertIsNotNone(m_db2)
        self.assertEqual(se.normalize_code(m_db2.group(0)), "DB11/T825-2021")

    @unittest.skipUnless(XLSX_1104.exists(), "1104-可研标准规范依据.xlsx missing")
    def test_import_1104_xlsx_preserves_4_pdfs_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "std1104.db")
            _seed_4_prod_pdfs(dbp)

            res1 = se.import_standards_xlsx(str(XLSX_1104), db_path=dbp)
            self.assertTrue(res1.get("ok", True))

            conn = db.get_conn(dbp)
            total_rows = conn.execute("SELECT COUNT(*) FROM standards").fetchone()[0]
            # 86 Excel rows with Row 32/84 deduplicated -> 85 unique Excel rows + std-8f8a3ac4ed = 86
            self.assertEqual(total_rows, 86)

            # All 4 pre-seeded PDFs keep exact IDs & file_linked=1
            for sid in ("std-8f01ab6753", "std-8f8a3ac4ed", "std-fcbda9ce3b", "std-7716edee68"):
                row = conn.execute("SELECT id, file_linked FROM standards WHERE id=?", (sid,)).fetchone()
                self.assertIsNotNone(row, f"Pre-seeded PDF {sid} missing after 1104 import")
                self.assertEqual(row[1], 1)

            # All pre-seeded standard_params (including confirmed=1 and 16 rows on std-8f8a3ac4ed) intact
            c_conf = conn.execute(
                "SELECT confirmed, source_tier FROM standard_params WHERE id='sp-gb50189-confirmed'"
            ).fetchone()
            self.assertEqual(tuple(c_conf), (1, "tier3_ai"))
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM standard_params WHERE standard_id='std-8f01ab6753'").fetchone()[0],
                2,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM standard_params WHERE standard_id='std-8f8a3ac4ed'").fetchone()[0],
                16,
            )

            # Repealed & partial statuses properly imported from Excel
            r_1283 = conn.execute(
                "SELECT status, superseded_by FROM standards WHERE code_norm='计价格[1999]1283号'"
            ).fetchone()
            self.assertIsNotNone(r_1283)
            self.assertEqual(r_1283[0], "repealed")
            self.assertEqual(r_1283[1], "发改价格〔2015〕299号")

            r_10 = conn.execute(
                "SELECT COUNT(*), MAX(status) FROM standards WHERE code_norm='计价格[2002]10号'"
            ).fetchone()
            self.assertEqual(r_10[0], 1, "Duplicate Row 32 & Row 84 (计价格〔2002〕10号) must be merged")
            self.assertEqual(r_10[1], "repealed")

            r_50016 = conn.execute(
                "SELECT status, superseded_by FROM standards WHERE code_norm LIKE 'GB50016-2014%'"
            ).fetchone()
            self.assertIsNotNone(r_50016)
            self.assertEqual(r_50016[0], "partial")
            self.assertIn("GB 55037-2022", r_50016[1])

            # Lock one row manually and verify idempotency on second run
            conn.execute("UPDATE standards SET manual_locked=1, raw_note='人工锁定备注' WHERE code_norm='计价格[1999]1283号'")
            conn.commit()
            conn.close()

            res2 = se.import_standards_xlsx(str(XLSX_1104), db_path=dbp)
            self.assertTrue(res2.get("ok", True))
            conn2 = db.get_conn(dbp)
            self.assertEqual(conn2.execute("SELECT COUNT(*) FROM standards").fetchone()[0], 86)
            locked_note = conn2.execute(
                "SELECT raw_note FROM standards WHERE code_norm='计价格[1999]1283号'"
            ).fetchone()[0]
            self.assertEqual(locked_note, "人工锁定备注")
            self.assertEqual(
                conn2.execute("SELECT confirmed FROM standard_params WHERE id='sp-gb50189-confirmed'").fetchone()[0],
                1,
            )
            conn2.close()

    @unittest.skipUnless(XLSX_1104.exists(), "1104-可研标准规范依据.xlsx missing")
    def test_db_driven_reconciliation_1283_typo_and_10_non_collision(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "reconcile.db")
            _seed_4_prod_pdfs(dbp)
            se.import_standards_xlsx(str(XLSX_1104), db_path=dbp)

            parsed = {
                "file_name": "测试校.docx",
                "sections": [
                    {
                        "heading": "5.2 工程建设依据",
                        "level": 2,
                        "path": ["第五章", "5.2 工程建设依据"],
                        "canonical_section": "sec.05",
                        "is_appendix": False,
                        "paragraphs": [
                            {"text": "《建筑设计防火规范》GB 50016-2014"},
                            {"text": "《北京市中小学校办学条件标准（建设部分－试行）》（京教建〔2018〕10号）"},
                        ],
                        "tables": [],
                    },
                    {
                        "heading": "7.1.3 工程建设其他费",
                        "level": 3,
                        "path": ["第七章", "7.1.3 工程建设其他费"],
                        "canonical_section": "sec.07",
                        "is_appendix": False,
                        "paragraphs": [
                            {
                                "text": "可研编制费参照《建设项目前期工作咨询收费暂行规定》（计价格〔2002〕1283号）计取。"
                            },
                            {
                                "text": "参考《关于进一步放开建设项目专业服务价格的通知》（发改价格〔2015〕299号）。"
                            },
                        ],
                        "tables": [],
                    },
                ],
            }
            cits = reference_engine.extract_report_citations("rep-rec", parsed)
            reconciled = linter_engine.reconcile_report_citations(cits, db_path=dbp)
            by_code = {c["code_norm"]: c for c in reconciled}

            # 计价格〔2002〕1283号 -> matches DB 计价格〔1999〕1283号 -> 发改价格〔2015〕299号
            c1283 = by_code["计价格[2002]1283号"]
            self.assertEqual(c1283["match_status"], "repealed")
            self.assertEqual(c1283["superseded_by"], "发改价格〔2015〕299号")
            self.assertIn("1999", c1283["note"])
            self.assertNotIn("31号令", c1283["note"])

            # 京教建〔2018〕10号 MUST NOT falsely match 计价格〔2002〕10号
            c10_edu = by_code["京教建[2018]10号"]
            self.assertNotEqual(c10_edu["match_status"], "repealed")
            self.assertEqual(c10_edu.get("matched_standard_id", ""), "")

            # GB 50016-2014 -> partial (GB 55037-2022 not co-cited)
            c50016 = by_code["GB50016-2014"]
            self.assertEqual(c50016["match_status"], "partial")
            self.assertIn("GB 55037-2022", c50016["superseded_by"])

            # 发改价格〔2015〕299号 -> not repealed
            c299 = by_code["发改价格[2015]299号"]
            self.assertIn(c299["match_status"], ("active", "missing_file"))

            # lint_parsed_report detects 1283号 dynamically from DB
            pack = docx_engine.load_industry_pack("教育设施")
            issues = linter_engine.lint_parsed_report("rep-rec", parsed, pack, db_path=dbp)
            rep_issues = [i for i in issues if i["check_category"] == "依据" and "1283" in i["snippet"]]
            self.assertTrue(rep_issues, f"Expected DB-driven repealed issue for 1283号, got: {issues}")
            self.assertNotIn("31号令", rep_issues[0]["fix_advice"])


class TestP1P2BackendRectifications(unittest.TestCase):
    def test_01_p1_1_highlight_legend_and_fact_role_separation(self):
        body_xml = """
        <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>第一章 概述</w:t></w:r></w:p>
        <w:p>
          <w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>按《中小学校设计规范》要求服务半径500m</w:t></w:r>
          <w:r><w:t>；</w:t></w:r>
          <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>本项目总用地面积15016.43平方米</w:t></w:r>
          <w:r><w:t>；</w:t></w:r>
          <w:r><w:rPr><w:highlight w:val="lightGray"/></w:rPr><w:t>项目区位交通条件良好，周边市政配套齐全。</w:t></w:r>
          <w:r><w:t>；</w:t></w:r>
          <w:r><w:rPr><w:highlight w:val="cyan"/></w:rPr><w:t>计算学位需求为1440个。</w:t></w:r>
        </w:p>
        <w:p>
          <w:commentRangeStart w:id="1"/><w:r><w:t>图例说明锚点</w:t></w:r><w:commentRangeEnd w:id="1"/><w:r><w:commentReference w:id="1"/></w:r>
          <w:commentRangeStart w:id="2"/><w:r><w:t>总结段落锚点</w:t></w:r><w:commentRangeEnd w:id="2"/><w:r><w:commentReference w:id="2"/></w:r>
          <w:commentRangeStart w:id="3"/><w:r><w:t>地质条件锚点</w:t></w:r><w:commentRangeEnd w:id="3"/><w:r><w:commentReference w:id="3"/></w:r>
          <w:commentRangeStart w:id="4"/><w:r><w:t>公式计算锚点</w:t></w:r><w:commentRangeEnd w:id="4"/><w:r><w:commentReference w:id="4"/></w:r>
        </w:p>
        """
        comments_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:comment w:id="1" w:author="tester"><w:p><w:r><w:t>绿色为标准、黄色为输入、灰色为可复用、蓝色为AI写作推理计算</w:t></w:r></w:p></w:comment>
          <w:comment w:id="2" w:author="tester"><w:p><w:r><w:t>最后总结写，可根据文章内容推演得出。与第十章基本一致</w:t></w:r></w:p></w:comment>
          <w:comment w:id="3" w:author="tester"><w:p><w:r><w:t>地勘报告关于地震断裂带的影响判断。</w:t></w:r></w:p></w:comment>
          <w:comment w:id="4" w:author="tester"><w:p><w:r><w:t>需要计算，参考公式</w:t></w:r></w:p></w:comment>
        </w:comments>"""
        with tempfile.TemporaryDirectory() as td:
            dpath = _make_docx_xml(Path(td) / "p1_1.docx", body_xml, comments_xml)
            parsed = _parse_and_map(dpath)
            _, facts = docx_engine.extract_report_tables_and_facts("rep-p11", parsed)

            by_color = {f["highlight_color"]: f for f in facts if f["fact_kind"] == "annotation"}
            self.assertEqual(by_color["green"]["source_category"], "标准规定")
            self.assertEqual(by_color["yellow"]["source_category"], "输入数据")
            self.assertEqual(by_color["lightGray"]["source_category"], "可复用段落")
            self.assertEqual(by_color["cyan"]["source_category"], "AI写作推理计算")
            for f in by_color.values():
                self.assertEqual(f.get("fact_role"), "data_source")
                self.assertNotEqual(f["source_category"], "引用前章")

            by_cid = {f["comment_id"]: f for f in facts if f["fact_kind"] == "comment"}
            self.assertEqual(by_cid["1"]["source_category"], "写作批注/编排指引")
            self.assertEqual(by_cid["1"]["fact_role"], "writing_guide")
            self.assertEqual(by_cid["2"]["source_category"], "写作批注/编排指引")
            self.assertEqual(by_cid["2"]["fact_role"], "writing_guide")
            self.assertEqual(by_cid["3"]["fact_role"], "data_source")
            self.assertEqual(by_cid["4"]["fact_role"], "data_source")

            # Verify DB schema default & column presence
            dbp = str(Path(td) / "schema.db")
            db.init_db(dbp)
            conn = db.get_conn(dbp)
            cols = {r[1]: r for r in conn.execute("PRAGMA table_info(report_facts)").fetchall()}
            conn.close()
            self.assertIn("fact_role", cols)
            self.assertIn("可复用段落", str(cols["source_category"][4]))

    def test_02_p1_3_investment_drift_and_null_safe_eng_val(self):
        parsed = {
            "file_name": "投资口径测试.docx",
            "sections": [
                {
                    "heading": "1.1 投资估算概况",
                    "level": 2,
                    "path": ["第一章", "1.1 投资估算概况"],
                    "canonical_section": "sec.01",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "本项目总投资23209.03万元，其中工程费20491.64万元，工程建设其他费1600万元。"}
                    ],
                    "tables": [],
                },
                {
                    "heading": "7.1 投资估算说明",
                    "level": 2,
                    "path": ["第七章", "7.1 投资估算说明"],
                    "canonical_section": "sec.07",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "经估算，项目总投资22652.79万元，其中工程费19950.00万元。"}
                    ],
                    "tables": [],
                },
                {
                    "heading": "9.2 社会评价及风险",
                    "level": 2,
                    "path": ["第九章", "9.2 社会评价及风险"],
                    "canonical_section": "sec.09",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "本项目总投资16087.30万元，其中工程费13973.38万元，工程建设其他费1347.86万元。"}
                    ],
                    "tables": [],
                },
            ],
        }
        pack = docx_engine.load_industry_pack("教育设施")
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "p13.db")
            db.init_db(dbp)
            issues = linter_engine.lint_parsed_report("rep-p13", parsed, pack, db_path=dbp)
            drift_16087 = [
                i for i in issues if "16087.3" in (i.get("right_value", "") + i.get("snippet", ""))
            ]
            self.assertTrue(drift_16087, f"Expected issue for 16087.30万元, got: {issues}")
            self.assertEqual(drift_16087[0]["check_category"], "口径与归属")
            self.assertIn("禁止直接同步改数", drift_16087[0]["fix_advice"])

            minor_22652 = [
                i
                for i in issues
                if "22652" in (i.get("left_value", "") + i.get("right_value", "") + i.get("snippet", ""))
            ]
            self.assertTrue(minor_22652, f"Expected minor investment drift issue for 22652.79, got: {issues}")
            self.assertEqual(minor_22652[0]["check_category"], "同一结果两处")

            # Null-safe eng_val=None (>20% drift without co-occurring 工程费)
            parsed_no_eng = {
                "file_name": "无工程费口径测试.docx",
                "sections": [
                    {
                        "heading": "1.1 概况",
                        "level": 2,
                        "path": ["第一章", "1.1 概况"],
                        "canonical_section": "sec.01",
                        "is_appendix": False,
                        "paragraphs": [{"text": "本项目估算总投资23209.03万元，资金由区财政安排。"}],
                        "tables": [],
                    },
                    {
                        "heading": "9.1 总结",
                        "level": 2,
                        "path": ["第九章", "9.1 总结"],
                        "canonical_section": "sec.09",
                        "is_appendix": False,
                        "paragraphs": [{"text": "本项目预计总投资15000.00万元，具备建设条件。"}],
                        "tables": [],
                    },
                ],
            }
            issues_no_eng = linter_engine.lint_parsed_report("rep-p13-none", parsed_no_eng, pack, db_path=dbp)
            drift_none = [
                i for i in issues_no_eng if "15000" in (i.get("right_value", "") + i.get("snippet", ""))
            ]
            self.assertTrue(drift_none)
            self.assertEqual(drift_none[0]["check_category"], "口径与归属")

    def test_03_p2_1_detect_block_risks(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "risks.db")
            db.init_db(dbp)
            conn = db.get_conn(dbp)
            with conn:
                conn.execute(
                    """
                    INSERT INTO standards
                    (id, name, code, code_norm, code_aliases_json, status, superseded_by, recommended_wording, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        "std-1283",
                        "建设项目前期工作咨询收费暂行规定",
                        "计价格〔1999〕1283号",
                        "计价格[1999]1283号",
                        json.dumps(["计价格[1999]1283号", "计价格〔1999〕1283号"], ensure_ascii=False),
                        "repealed",
                        "发改价格〔2015〕299号",
                        "已废止，建议改引发改价格〔2015〕299号",
                        db.utc_now(),
                    ),
                )
            conn.close()

            r_ab = linter_engine.detect_block_risks(
                "可研编制费参照计价格〔2002〕1283号文规定计取。", db_path=dbp
            )
            self.assertTrue(r_ab["has_abolished_warning"])
            self.assertTrue(r_ab["has_risk_warning"])
            self.assertTrue(any("1283" in x.get("code", "") for x in r_ab["abolished_refs"]))
            self.assertTrue(
                any("299" in x.get("superseded_by", "") for x in r_ab["abolished_refs"])
            )

            r_blk = linter_engine.detect_block_risks(
                "本项目总建筑面积为【待补充】平方米，参照《消防设施通用规范》GB 5536-2022。",
                db_path=dbp,
            )
            self.assertTrue(r_blk["has_blocker_warning"])
            self.assertTrue(r_blk["has_risk_warning"])
            self.assertTrue(len(r_blk["blocker_risks"]) >= 1)

            r_ok = linter_engine.detect_block_risks(
                "学校选址应符合国土空间规划要求，周边市政配套条件良好。", db_path=dbp
            )
            self.assertFalse(r_ok["has_abolished_warning"])
            self.assertFalse(r_ok["has_blocker_warning"])
            self.assertFalse(r_ok["has_risk_warning"])
            self.assertEqual(r_ok["abolished_refs"], [])
            self.assertEqual(r_ok["blocker_risks"], [])

    def test_04_p2_3_fact_noise_filtering_and_age_year_guards(self):
        body_xml = """
        <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>1.2 项目背景和建设必要性</w:t></w:r></w:p>
        <w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>项目背景和建设必要性</w:t></w:r></w:p>
        <w:p><w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>。按照《中小学校设计规范GB 50099-2011》的要求，建筑间距满足规范</w:t></w:r></w:p>
        <w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>（9）建筑高度：建筑高度：24m</w:t></w:r></w:p>
        <w:p><w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>依据《北京市中小学校办学条件标准》（2018 年）执行</w:t></w:r></w:p>
        <w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>场地内有1株古树树龄约260 年，需原址保护</w:t></w:r></w:p>
        <w:tbl>
          <w:tr>
            <w:tc><w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>数量</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>日用水定额</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>—</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>40L/(人·d)</w:t></w:r></w:p></w:tc>
          </w:tr>
        </w:tbl>
        """
        with tempfile.TemporaryDirectory() as td:
            dpath = _make_docx_xml(Path(td) / "noise.docx", body_xml)
            parsed = _parse_and_map(dpath)
            _, facts = docx_engine.extract_report_tables_and_facts("rep-noise", parsed)

            spans = [f.get("span_text", "") for f in facts]
            keys = [f.get("fact_key", "") for f in facts]
            vals = [f.get("fact_value", "") for f in facts]

            # 1) Pure title skipped
            self.assertNotIn("项目背景和建设必要性", spans)
            # 2) Punctuation-start fragment skipped
            self.assertFalse(any(s.lstrip().startswith(("。", "，", "、")) for s in spans), spans)
            # 3) Empty table headers/cells skipped
            self.assertNotIn("数量", keys)
            self.assertNotIn("日用水定额", keys)
            self.assertNotIn("—", spans)
            # 4) Duplicate prefix collapsed
            self.assertFalse(any("建筑高度：建筑高度：" in s for s in spans), spans)
            self.assertTrue(any("建筑高度：24m" in s for s in spans), spans)
            # 5) 2018 年 and 260 年 NOT extracted as numeric engineering metrics
            for v in vals:
                self.assertNotIn("2018", v)
                self.assertNotIn("260", v)

    def test_05_p2_4_db11_regex_paren_and_merged_abolished_citations(self):
        parsed = {
            "file_name": "文号括号与合并测试.docx",
            "sections": [
                {
                    "heading": "5.2 节能与环保设计依据",
                    "level": 2,
                    "path": ["第五章", "5.2 节能与环保设计依据"],
                    "canonical_section": "sec.05",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "《公共建筑节能设计标准》DB11/687-2015"},
                        {"text": "《雨水控制与利用工程设计规范》DB11/685-2013"},
                        {"text": "《绿色建筑评价标准》DB11/T 825-2021"},
                        {"text": "《装配式建筑评价标准》DB11T 1831-2021"},
                        {"text": "《北京市中小学校办学条件标准（建设部分－试行）》"},
                        {"text": "《投资项目可行性研究指南（试用版）》"},
                        {"text": "《饮食业油烟排放标准（试行）》"},
                    ],
                    "tables": [],
                },
                {
                    "heading": "7.1.3 工程建设其他费",
                    "level": 3,
                    "path": ["第七章", "7.1.3 工程建设其他费"],
                    "canonical_section": "sec.07",
                    "is_appendix": False,
                    "paragraphs": [
                        {"text": "2.可研编制费：参照计价格〔2002〕1283号计取。"},
                        {"text": "4.社会稳定风险评估费：参照计价格〔2002〕1283号计取。"},
                    ],
                    "tables": [],
                },
            ],
        }
        cits = reference_engine.extract_report_citations("rep-db11", parsed)
        codes = {c["code_norm"] for c in cits}
        for expected_code in ("DB11/687-2015", "DB11/685-2013"):
            self.assertIn(expected_code, codes, f"Missing full DB11 code {expected_code}, got {codes}")
        self.assertNotIn("DB11", codes, "DB11 code was truncated")
        self.assertTrue(any("825-2021" in c for c in codes), codes)
        self.assertTrue(any("1831-2021" in c for c in codes), codes)

        titles = [c["raw_title"] for c in cits]
        for expected_title in (
            "北京市中小学校办学条件标准（建设部分－试行）",
            "投资项目可行性研究指南（试用版）",
            "饮食业油烟排放标准（试行）",
        ):
            self.assertIn(expected_title, titles, f"Title missing trailing '）': {titles}")

        # Duplicate abolished citations in same chapter merge into 1 issue with hit_count=2
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "merge.db")
            db.init_db(dbp)
            conn = db.get_conn(dbp)
            with conn:
                conn.execute(
                    """
                    INSERT INTO standards
                    (id, name, code, code_norm, code_aliases_json, status, superseded_by, recommended_wording, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        "std-1283",
                        "建设项目前期工作咨询收费暂行规定",
                        "计价格〔1999〕1283号",
                        "计价格[1999]1283号",
                        json.dumps(["计价格[1999]1283号", "计价格〔1999〕1283号"], ensure_ascii=False),
                        "repealed",
                        "发改价格〔2015〕299号",
                        "已废止，请改引发改价格〔2015〕299号",
                        db.utc_now(),
                    ),
                )
            conn.close()
            pack = docx_engine.load_industry_pack("教育设施")
            issues = linter_engine.lint_parsed_report("rep-db11", parsed, pack, db_path=dbp)
            ab_1283 = [i for i in issues if i["check_category"] == "依据" and "1283" in i["snippet"]]
            self.assertEqual(len(ab_1283), 1, f"Expected merged single issue for 1283号 in same chapter, got: {ab_1283}")
            self.assertEqual(ab_1283[0].get("hit_count"), 2)
            locs = ab_1283[0].get("hit_locations")
            if locs is None:
                locs = json.loads(ab_1283[0].get("hit_locations_json") or "[]")
            self.assertEqual(len(locs), 2)

    @unittest.skipUnless(JT_DOCX.exists(), "将台乡 .docx missing")
    def test_06_p2_2_p2_3_p2_4_real_jiangtaixiang(self):
        parsed = _parse_and_map(JT_DOCX)
        outline = docx_engine.load_yaml("outline-gov304.yaml")
        title = docx_engine.clean_report_title(parsed["file_name"])
        pack = docx_engine.load_industry_pack("教育设施")
        benchmarks = docx_engine.extract_benchmarks(parsed, pack)

        # 1) Facts: P1-1 & P2-3
        _, facts = docx_engine.extract_report_tables_and_facts("rep-jt", parsed)
        gray_facts = [f for f in facts if f.get("highlight_color") == "lightGray"]
        self.assertTrue(gray_facts)
        self.assertTrue(all(f["source_category"] == "可复用段落" for f in gray_facts))
        self.assertFalse(any(f["source_category"] == "引用前章" for f in facts))
        self.assertTrue(any(f.get("fact_role") == "writing_guide" for f in facts))

        for f in facts:
            st = f.get("span_text", "")
            self.assertFalse(st.lstrip().startswith(("。", "，", "、")), f"Punctuation-start fact leaked: {st}")
            self.assertNotIn("建筑高度：建筑高度：", st)
            if f.get("fact_kind") == "annotation":
                self.assertNotIn(st.strip(), ("项目背景和建设必要性", "选址的基本原则", "选址确定"))
            fv = f.get("fact_value", "")
            self.assertNotIn("260", fv, f"Ancient tree age leaked as metric: {f}")

        # 2) Desensitization & Dimensions: P2-2
        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "jt_p2.db")
            db.init_db(dbp)
            issues = linter_engine.lint_parsed_report(
                "rep-jt", parsed, pack, db_path=dbp, benchmarks=benchmarks
            )
            emap = reference_engine.extract_report_entities(title, parsed, benchmarks, use_ai=False)
            chunks, _ = reference_engine.build_reference_chunks(
                "rep-jt",
                title,
                parsed,
                benchmarks,
                pack,
                lint_issues=issues,
                entity_map=emap,
                use_ai=False,
                outline_pack=outline,
            )
        self.assertTrue(chunks)
        for ch in chunks:
            txt = ch["sanitized_text"]
            for leak in ("亮马J", "亮马住宅小区", "坝河", "基建规划处"):
                self.assertNotIn(leak, txt, f"Entity leak '{leak}' in chunk {ch['title']}: {txt[:200]}")
            dims = ch.get("dimensions") or []
            self.assertNotIn("指标表：序号", dims)
            self.assertNotIn("指标表：数量", dims)
            self.assertNotIn("指标表：单位", dims)

        # 3) Reusable blocks: P2-4 选址的基本原则 1..5 & zero org-chart fragment
        blocks = docx_engine.extract_gray_reusable_blocks(
            parsed, outline, title, entity_map=emap, benchmarks=benchmarks
        )
        site_blocks = [
            b
            for b in blocks
            if "选址" in (b.get("title") or "")
            or "选址的基本原则" in (b.get("template_text") or "")
            or "拟选址" in (b.get("template_text") or "")
        ]
        self.assertTrue(site_blocks, "Expected reusable block covering 选址的基本原则")
        site_txt = "\n".join(b["template_text"] for b in site_blocks)
        for n in ("1.", "2.", "3.", "4.", "5."):
            self.assertTrue(
                re.search(rf"(?:^|\n|\s){re.escape(n[0])}[.．、]", site_txt),
                f"Missing numbered item {n} in 选址的基本原则: {site_txt}",
            )
        for b in blocks:
            bt = b["template_text"]
            self.assertNotIn("技术部；项目建设领导小组；办公室", bt)


if __name__ == "__main__":
    unittest.main()
