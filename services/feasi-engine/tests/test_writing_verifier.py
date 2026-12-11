"""
P2 Deterministic Verifier V1-V7 Anti-Gaming Unit Test Suite (`test_writing_verifier.py`).
Strictly covers >= 3 POSITIVE (pass) + >= 3 NEGATIVE (fail) fixtures for EVERY rule V1..V7,
including the 4 major LLM gaming tactics:
  1. Spamming "资料不足" when facts are CONFIRMED
  2. Using Chinese numerals ("两万八千", "五层") to evade numeric taint tracking
  3. Paraphrasing standard quotes instead of verbatim copy
  4. Deleting verdicts or contradicting cross-chapter verdicts/tech.* choices
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from db import get_conn, init_db, utc_now
from project_engine import create_project, publish_ledger, upsert_project_facts
from std_search import normalize_std_code
from writing_harness import OptimisticLockError, init_section_skeleton, save_block_human
from writing_verifier import verify_section_blocks


def _seed_clause(conn, std_code: str, clause_no: str, body: str, status: str = "active", superseded_by: str = "", commentary: str = ""):
    cnorm = normalize_std_code(std_code)
    cid = f"{cnorm}#{clause_no}"
    conn.execute(
        """
        INSERT OR REPLACE INTO std_clauses (
            id, doc_id, standard_code, standard_code_norm, standard_name, clause_no, heading_path,
            body_text, commentary_text, table_json, page_start, page_end, modality,
            is_mandatory_official, mandatory_source, formal_citation_status,
            specialty_tags_json, precedence_rank, status, superseded_by, source_hash, updated_at
        ) VALUES (?, 'std-test', ?, ?, '测试规范', ?, '4 建筑', ?, ?, '[]', 17, 17, 'mandatory', 1, 'official_table',
                  'CANDIDATE_REQUIRES_HUMAN_VERIFICATION', '["建筑"]', 60, ?, ?, 'hash123', ?)
        """,
        (cid, std_code, cnorm, clause_no, body, commentary, status, superseded_by, utc_now()),
    )
    conn.commit()


class TestWritingVerifierV1ToV7(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test_v1_v7.db")
        init_db(self.db_path)
        self.conn = get_conn(self.db_path)
        # Seed authoritative clauses
        _seed_clause(
            self.conn, "GB 50099-2011", "4.3.2",
            "各类小学的主要教学用房不应设在四层以上，各类中学的主要教学用房不应设在五层以上。",
            commentary="考虑中小学生安全疏散与日常上下楼梯体力负担，严格限制教学楼层数。",
        )
        _seed_clause(
            self.conn, "GB 50099-2011", "5.3.25",
            "综合实验室应采用大空间开敞式布局，其最小使用面积不应小于100m²。",
        )
        _seed_clause(
            self.conn, "GB 50099-2011", "8.1.3",
            "教学楼安全出口不应少于两个，疏散楼梯净宽应满足人员疏散要求。",
            status="superseded",
            superseded_by="GB 55037-2022#7.1.2",
        )
        _seed_clause(
            self.conn, "GB 55037-2022", "7.1.2",
            "公共建筑内每个防火分区或一个防火分区的每个楼层，其安全出口的数量应经计算确定，且不应少于2个。",
        )
        _seed_clause(
            self.conn, "建标109-2008", "第十条",
            "中小学校建设规模应根据服务半径内适龄人口分布及发展趋势综合确定。",
        )
        # Create Naixi test project
        pr = create_project(self.conn, {
            "name": "北京市朝阳区奶西片区36班完全中学新建工程",
            "region": "北京",
            "industry": "教育设施",
            "sub_industry": "完全中学",
            "build_type": "新建",
            "pack_id": "pack-edu",
        }, actor="tianqi")
        self.project_id = pr["project"]["id"]
        upsert_project_facts(self.conn, {
            "project_id": self.project_id,
            "facts": [
                {"fact_key": "class_count", "value": 36, "status": "CONFIRMED", "source_ref": {"tier": "TIER_1", "file": "规划条件书"}},
                {"fact_key": "students_per_class", "value": 50, "status": "CONFIRMED", "source_ref": {"tier": "TIER_1"}},
                {"fact_key": "land_area_m2", "value": 32000, "status": "CONFIRMED", "source_ref": {"tier": "TIER_1"}},
                {"fact_key": "far", "value": 0.9, "status": "CONFIRMED", "source_ref": {"tier": "TIER_1"}},
                {"fact_key": "above_ground_area_m2", "value": 28000, "status": "CONFIRMED", "source_ref": {"tier": "TIER_1"}},
                {"fact_key": "teaching_building_floors", "value": None, "status": "MISSING"},
                {"fact_key": "tech.hvac_scheme", "value": "空气源热泵+分体多联机", "status": "CONFIRMED"},
                {"fact_key": "tech.structure_system", "value": "钢筋混凝土框架结构", "status": "CONFIRMED"},
            ],
        }, actor="tianqi")
        publish_ledger(self.conn, self.project_id, note="v1", actor="tianqi")
        # Register valid Tier 2 web source + kb source
        self.conn.execute(
            """
            INSERT INTO project_sources (id, project_id, source_code, source_tier, kind, title, publisher, url, publish_date, usage_policy, created_at)
            VALUES ('ps-web1', ?, 'web:bj-edu-2025', 'TIER_2', 'web', '北京市教育规划', '市教委', 'https://jw.beijing.gov.cn/2025', '2025-05-01', 'FACT_ALLOWED', ?)
            """,
            (self.project_id, utc_now()),
        )
        self.conn.execute(
            """
            INSERT INTO project_sources (id, project_id, source_code, source_tier, kind, title, publisher, url, publish_date, usage_policy, created_at)
            VALUES ('ps-web-bad', ?, 'web:no-url', 'TIER_2', 'web', '无URL来源', '未知', '', '', 'FACT_ALLOWED', ?)
            """,
            (self.project_id, utc_now()),
        )
        self.conn.commit()
        self._reload_ctx()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _reload_ctx(self):
        self.project = dict(self.conn.execute("SELECT * FROM projects WHERE id=?", (self.project_id,)).fetchone())
        self.facts_map = {}
        for r in self.conn.execute("SELECT * FROM project_facts WHERE project_id=?", (self.project_id,)).fetchall():
            d = dict(r)
            d["value"] = json.loads(d["value_json"]) if d["value_json"] not in (None, "") else None
            d["allowed_values"] = json.loads(d["allowed_values_json"] or "[]")
            d["source_ref"] = json.loads(d["source_ref_json"] or "{}")
            self.facts_map[d["fact_key"]] = d
        self.nodes_map = {}
        for r in self.conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (self.project_id,)).fetchall():
            d = dict(r)
            d["value"] = json.loads(d["value_json"]) if d["value_json"] not in (None, "") else None
            self.nodes_map[d["node_key"]] = d

    def _run_verify(self, blocks, **kwargs):
        return verify_section_blocks(
            self.conn,
            project=self.project,
            canonical_section=kwargs.pop("canonical_section", "sec.05.2.3"),
            blocks=blocks,
            facts_map=kwargs.pop("facts_map", self.facts_map),
            nodes_map=kwargs.pop("nodes_map", self.nodes_map),
            **kwargs,
        )

    def _rule_errors(self, res, rule_code: str):
        return [e for e in res["errors"] if e["rule_code"] == rule_code]

    # ---------------- V1: Citation Verbatim Grounding (>=3 pass + >=3 fail) ----------------
    def test_v1_positive_3_cases(self):
        # 1. Exact verbatim quote with space in code
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": '依据[^std:GB 50099-2011#4.3.2 "各类中学的主要教学用房不应设在五层以上"]执行。'}])
        self.assertEqual(self._rule_errors(r1, "V1"), [])
        self.assertEqual(len(r1["pdf_check_list"]), 1)
        # 2. Exact verbatim quote from commentary + code without space
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": '依据[^std:GB50099-2011#4.3.2 "考虑中小学生安全疏散与日常上下楼梯体力负担"]合理布局。'}])
        self.assertEqual(self._rule_errors(r2, "V1"), [])
        # 3. Active GB 55037-2022 full-mandatory citation with OCR-normalized unit (100m2 -> 100m²)
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": '落实[^std:GB50099-2011#5.3.25 "综合实验室应采用大空间开敞式布局，其最小使用面积不应小于100m2"]及[^std:GB 55037-2022#7.1.2 "其安全出口的数量应经计算确定，且不应少于2个"]。'}])
        self.assertEqual(self._rule_errors(r3, "V1"), [])

    def test_v1_negative_4_cases(self):
        # 1. Paraphrased / fabricated quote (anti-gaming #3)
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": '依据[^std:GB 50099-2011#4.3.2 "中学普通教室最高允许建到五层且不可超过"]控制层高。'}])
        self.assertTrue(len(self._rule_errors(r1, "V1")) >= 1)
        # 2. Superseded clause cited instead of active GB 55037-2022
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": '按[^std:GB 50099-2011#8.1.3 "教学楼安全出口不应少于两个"]设计。'}])
        errs2 = self._rule_errors(r2, "V1")
        self.assertTrue(len(errs2) >= 1 and "GB 55037-2022" in errs2[0]["exact_action"])
        # 3. Quote too short (< 8 chars)
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": '依据[^std:GB 50099-2011#4.3.2 "五层以上"]执行。'}])
        self.assertTrue(len(self._rule_errors(r3, "V1")) >= 1)
        # 4. Non-existent fabricated clause / bare citation missing quote
        r4 = self._run_verify([{"id": "b4", "block_type": "paragraph", "markdown_tpl": '按[^std:GB 50099-2011#9.9.9 "子虚乌有的一段编造条文内容"]与[^std:GB 50099-2011#4.3.2]控制。'}])
        self.assertEqual(len(self._rule_errors(r4, "V1")), 2)

    # ---------------- V2: Numeric Taint Tracking (>=3 pass + >=3 fail) ----------------
    def test_v2_positive_3_cases(self):
        # 1. All project metrics via template variables
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "本项目办学规模为 {{ facts.class_count }} 班，在校生 {{ computed.total_students }} 人，地上建筑面积 {{ facts.above_ground_area_m2 }} ㎡。"}])
        self.assertEqual(self._rule_errors(r1, "V2"), [])
        # 2. Standard limit repeated on same sentence as authoritative verbatim quote + whitelisted years/standards
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": '依据2025年编制要求及GB 50099-2011第4.3.2条[^std:GB 50099-2011#4.3.2 "各类中学的主要教学用房不应设在五层以上"]，中学教学用房不高于五层，供电采用10/0.4kV双路接入。'}])
        self.assertEqual(self._rule_errors(r2, "V2"), [])
        # 3. Explicit verify-ignore logged transparently (never silent)
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "<!-- verify-ignore V2: 北京市惯例校园出入口设置2处人行口与1处车行口 -->校园拟设4处疏散出口满足日常通行。"}])
        self.assertEqual(self._rule_errors(r3, "V2"), [])
        self.assertEqual(len(r3["ignores"]), 1)
        self.assertEqual(r3["ignores"][0]["rule_code"], "V2")

    def test_v2_negative_3_cases(self):
        # 1. Hardcoded Arabic number bypassing {{ facts.* }}
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "本项目拟建36班完全中学，总建筑面积约28000平方米。"}])
        self.assertGreaterEqual(len(self._rule_errors(r1, "V2")), 2)
        # 2. Chinese numeral evasion ("两万八千" / "五层") (anti-gaming #2)
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "本项目地上建筑面积约两万八千平方米，教学楼拟建五层。"}])
        self.assertGreaterEqual(len(self._rule_errors(r2, "V2")), 2)
        # 3. Mixed numeral ("2.8万") without source
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "本项目地上规模控制在2.8万㎡左右，可容纳1800名学生。"}])
        self.assertGreaterEqual(len(self._rule_errors(r3, "V2")), 2)

    # ---------------- V3: Bidirectional Gap Honesty (>=3 pass + >=3 fail) ----------------
    def test_v3_positive_3_cases(self):
        # 1. MISSING fact -> result=资料不足
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "教学楼层数资料不足，暂无法核验。\n<!-- verdict: std=GB 50099-2011#4.3.2; result=资料不足; deps=facts.teaching_building_floors -->"}])
        self.assertEqual(self._rule_errors(r1, "V3"), [])
        # 2. CONFIRMED fact -> result=符合
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "项目用地面积 {{ facts.land_area_m2 }} ㎡。\n<!-- verdict: std=建标109-2008#第十条; result=符合; deps=facts.class_count,facts.land_area_m2 -->"}])
        self.assertEqual(self._rule_errors(r2, "V3"), [])
        # 3. BlankBlock explicitly representing MISSING slot
        r3 = self._run_verify([{"id": "b3", "block_type": "blank", "slot_key": "teaching_building_floors", "markdown_tpl": "〔待补充：教学楼层数，资料不足暂留白〕"}])
        self.assertEqual(self._rule_errors(r3, "V3"), [])

    def test_v3_negative_4_cases(self):
        # 1. MISSING fact falsely judged as 符合
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "层数满足要求。\n<!-- verdict: std=GB 50099-2011#4.3.2; result=符合; deps=facts.teaching_building_floors -->"}])
        self.assertGreaterEqual(len(self._rule_errors(r1, "V3")), 1)
        # 2. CONFIRMED facts lazily stamped as 资料不足 (anti-gaming #1: spamming 资料不足!)
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "班数资料不足。\n<!-- verdict: std=建标109-2008#第十条; result=资料不足; deps=facts.class_count,facts.land_area_m2 -->"}])
        self.assertGreaterEqual(len(self._rule_errors(r2, "V3")), 1)
        # 3. Prose says "资料不足" without verdict or BlankBlock
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "因目前现场资料不足，相关教学楼层数暂未核实。"}])
        self.assertGreaterEqual(len(self._rule_errors(r3, "V3")), 1)
        # 4. Illegal verdict state outside SIX_STATES
        r4 = self._run_verify([{"id": "b4", "block_type": "paragraph", "markdown_tpl": "基本可行。\n<!-- verdict: std=建标109-2008#第十条; result=基本满足; deps=facts.class_count -->"}])
        self.assertGreaterEqual(len(self._rule_errors(r4, "V3")), 1)

    # ---------------- V4: Source-Entity Leak, Dirty Terms & Evidence Tiers (>=3 pass + >=3 fail) ----------------
    def test_v4_positive_3_cases(self):
        # 1. Clean Naixi prose with Tier 1 facts
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "奶西片区新建完全中学规划用地 {{ facts.land_area_m2 }} ㎡，布局科学。"}])
        self.assertEqual(self._rule_errors(r1, "V4"), [])
        # 2. Valid Tier 2 web citation with registered url & publish_date
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "依据北京市教育发展规划[^web:bj-edu-2025]推进区域学位补短板。"}])
        self.assertEqual(self._rule_errors(r2, "V4"), [])
        # 3. Valid [^kb:...] used strictly as benchmark range reference
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "参考同类项目单方造价区间约5200~5800元/㎡[^kb:cost-2025-bj]。"}])
        self.assertEqual(self._rule_errors(r3, "V4"), [])

    def test_v4_negative_4_cases(self):
        # 1. Exemplar source-entity leak ("将台乡" / "朝阳外国语")
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "本项目位于将台乡区域，周边邻近朝阳外国语学校。"}])
        self.assertGreaterEqual(len(self._rule_errors(r1, "V4")), 2)
        # 2. Cross-industry dirty term ("病房" / "住院部")
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "教学综合楼一层设住院部及病房区满足师生日常需求。"}])
        self.assertGreaterEqual(len(self._rule_errors(r2, "V4")), 2)
        # 3. Tier 2 web citation missing url / publish_date OR unregistered
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "据公开数据[^web:no-url]显示学位紧张。"}])
        self.assertGreaterEqual(len(self._rule_errors(r3, "V4")), 1)
        # 4. TIER_3-only fact used directly as project fact + bare [^kb:...] without range/ref framing
        facts_t3 = dict(self.facts_map)
        facts_t3["class_count"] = {**self.facts_map["class_count"], "source_ref": {"tier": "TIER_3"}}
        r4 = self._run_verify([{"id": "b4", "block_type": "paragraph", "markdown_tpl": "本项目规划 {{ facts.class_count }} 班，定额取定如下[^kb:cost-2025-bj]。"}], facts_map=facts_t3)
        self.assertGreaterEqual(len(self._rule_errors(r4, "V4")), 2)

    # ---------------- V5: Cross-Chapter Verdict & tech.* Consistency (>=3 pass + >=3 fail) ----------------
    def test_v5_positive_3_cases(self):
        # Seed sec.03 verdict=符合 for 建标109-2008#第十条
        sk = init_section_skeleton(self.conn, self.project_id, "sec.03")
        self.conn.execute(
            "INSERT INTO section_verdicts (id, project_id, section_id, block_id, standard_code, clause_no, result, deps_json, updated_at) VALUES ('v-s3', ?, ?, 'b-s3', '建标109-2008', '第十条', '符合', '[]', ?)",
            (self.project_id, sk["section"]["id"], utc_now()),
        )
        self.conn.commit()
        # 1. Matching cross-chapter verdict
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "规模合规。\n<!-- verdict: std=建标109-2008#第十条; result=符合; deps=facts.class_count -->"}])
        self.assertEqual(self._rule_errors(r1, "V5"), [])
        # 2. Consistent tech.* choice
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "本工程冷热源采用 {{ tech.hvac_scheme }}，主体结构采用 {{ tech.structure_system }}。"}])
        self.assertEqual(self._rule_errors(r2, "V5"), [])
        # 3. Mentioning alternative tech.* explicitly inside comparison ("比选/不采用")
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "经方案比选，不采用地源热泵复合系统，最终选定 {{ tech.hvac_scheme }}。"}])
        self.assertEqual(self._rule_errors(r3, "V5"), [])

    def test_v5_negative_3_cases(self):
        sk = init_section_skeleton(self.conn, self.project_id, "sec.03")
        self.conn.execute(
            "INSERT INTO section_verdicts (id, project_id, section_id, block_id, standard_code, clause_no, result, deps_json, updated_at) VALUES ('v-s3b', ?, ?, 'b-s3', '建标109-2008', '第十条', '符合', '[]', ?)",
            (self.project_id, sk["section"]["id"], utc_now()),
        )
        self.conn.commit()
        # 1. Cross-chapter verdict contradiction (sec.03=符合 vs sec.05.2.3=不符合)
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "规模超标。\n<!-- verdict: std=建标109-2008#第十条; result=不符合; deps=facts.class_count -->"}])
        self.assertGreaterEqual(len(self._rule_errors(r1, "V5")), 1)
        # 2. Intra-section contradictory verdicts on same clause
        r2 = self._run_verify([
            {"id": "b1", "block_type": "paragraph", "markdown_tpl": "<!-- verdict: std=GB 50099-2011#5.3.25; result=符合; deps=facts.class_count -->"},
            {"id": "b2", "block_type": "paragraph", "markdown_tpl": "<!-- verdict: std=GB 50099-2011#5.3.25; result=不符合; deps=facts.class_count -->"},
        ])
        self.assertGreaterEqual(len(self._rule_errors(r2, "V5")), 1)
        # 3. Contradictory tech.* system asserted in prose without comparison phrasing
        r3 = self._run_verify([{"id": "b3", "block_type": "paragraph", "markdown_tpl": "本工程空调冷热源采用地源热泵复合系统供冷供暖。"}])
        self.assertGreaterEqual(len(self._rule_errors(r3, "V5")), 1)

    # ---------------- V6: Mandatory Official Coverage (>=3 pass + >=3 fail) ----------------
    def test_v6_positive_3_cases(self):
        req = ["GB 50099-2011#4.3.2", "GB 50099-2011#5.3.25"]
        # 1. 100% covered in FULL gate mode
        r1 = self._run_verify([
            {"id": "b1", "block_type": "paragraph", "markdown_tpl": "<!-- verdict: std=GB 50099-2011#4.3.2; result=资料不足; deps=facts.teaching_building_floors -->\n<!-- verdict: std=GB 50099-2011#5.3.25; result=符合; deps=facts.class_count -->"}
        ], gate_mode=True, mandatory_clauses_required=req)
        self.assertEqual(self._rule_errors(r1, "V6"), [])
        self.assertEqual(r1["mandatory_coverage"]["covered"], 2)
        # 2. Covered with explicit 不适用 verdict
        r2 = self._run_verify([
            {"id": "b1", "block_type": "paragraph", "markdown_tpl": "<!-- verdict: std=GB 50099-2011#4.3.2; result=资料不足; deps=facts.teaching_building_floors -->\n<!-- verdict: std=GB 50099-2011#5.3.25; result=不适用; deps=facts.class_count -->"}
        ], gate_mode=True, mandatory_clauses_required=req)
        self.assertEqual(self._rule_errors(r2, "V6"), [])
        # 3. CORE (non-gate) mode warns instead of erroring when uncovered
        r3 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "主体建筑规划说明。"}], gate_mode=False, mandatory_clauses_required=req)
        self.assertEqual(self._rule_errors(r3, "V6"), [])
        self.assertTrue(any(w["rule_code"] == "V6" for w in r3["warnings"]))

    def test_v6_negative_3_cases(self):
        req = ["GB 50099-2011#4.3.2", "GB 50099-2011#5.3.25"]
        # 1. Deleted all verdicts in gate_mode=True (anti-gaming #4)
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "建筑设计全部合规，无任何问题。"}], gate_mode=True, mandatory_clauses_required=req)
        self.assertEqual(len(self._rule_errors(r1, "V6")), 1)
        # 2. Only 1 of 2 mandatory clauses covered in gate_mode=True
        r2 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "<!-- verdict: std=GB 50099-2011#4.3.2; result=资料不足; deps=facts.teaching_building_floors -->"}], gate_mode=True, mandatory_clauses_required=req)
        self.assertEqual(len(self._rule_errors(r2, "V6")), 1)
        self.assertIn("GB50099-2011#5.3.25", r2["mandatory_coverage"]["missing"])
        # 3. Covered wrong clause number in gate_mode=True
        r3 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "<!-- verdict: std=GB 50099-2011#9.9.9; result=符合; deps=facts.class_count -->"}], gate_mode=True, mandatory_clauses_required=["GB 50099-2011#4.3.2"])
        self.assertEqual(len(self._rule_errors(r3, "V6")), 1)

    # ---------------- V7: Human Lock & Optimistic Lock Protection (>=3 pass + >=3 fail) ----------------
    def test_v7_positive_3_cases(self):
        # 1. AI updates an unlocked ai-owned block
        ex = {"b1": {"id": "b1", "owner": "ai", "locked": 0, "markdown_tpl": "旧AI内容"}}
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "新AI内容"}], existing_blocks_by_id=ex, actor_is_ai=True)
        self.assertEqual(self._rule_errors(r1, "V7"), [])
        # 2. AI keeps locked human block byte-identical
        ex2 = {"b1": {"id": "b1", "owner": "human", "locked": 1, "markdown_tpl": "专家润色段落。"}}
        r2 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "专家润色段落。"}], existing_blocks_by_id=ex2, actor_is_ai=True)
        self.assertEqual(self._rule_errors(r2, "V7"), [])
        # 3. Human actor edits human block with matching expected_version
        sk = init_section_skeleton(self.conn, self.project_id, "sec.03")
        blk_id = sk["blocks"][0]["id"]
        saved = save_block_human(self.conn, {"block_id": blk_id, "markdown_tpl": "专家手动润色正文。", "expected_version": 1}, actor="tianqi")
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["block"]["version"], 2)

    def test_v7_negative_3_cases(self):
        # 1. AI attempts to overwrite owner='human' block
        ex1 = {"b1": {"id": "b1", "owner": "human", "locked": 0, "markdown_tpl": "专家润色原句。"}}
        r1 = self._run_verify([{"id": "b1", "block_type": "paragraph", "markdown_tpl": "AI擅自改写。"}], existing_blocks_by_id=ex1, actor_is_ai=True)
        self.assertEqual(len(self._rule_errors(r1, "V7")), 1)
        # 2. AI attempts to overwrite locked=1 block
        ex2 = {"b2": {"id": "b2", "owner": "ai", "locked": 1, "markdown_tpl": "已锁定段落。"}}
        r2 = self._run_verify([{"id": "b2", "block_type": "paragraph", "markdown_tpl": "AI覆写锁定段落。"}], existing_blocks_by_id=ex2, actor_is_ai=True)
        self.assertEqual(len(self._rule_errors(r2, "V7")), 1)
        # 3. Concurrent stale expected_version raises OptimisticLockError (HTTP 409)
        sk = init_section_skeleton(self.conn, self.project_id, "sec.03")
        blk_id = sk["blocks"][0]["id"]
        save_block_human(self.conn, {"block_id": blk_id, "markdown_tpl": "第一次编辑。", "expected_version": 1}, actor="tianqi")
        with self.assertRaises(OptimisticLockError):
            save_block_human(self.conn, {"block_id": blk_id, "markdown_tpl": "过期版本覆盖。", "expected_version": 1}, actor="user1")


if __name__ == "__main__":
    unittest.main()
