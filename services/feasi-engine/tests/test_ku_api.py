"""
Unit tests for downstream Knowledge Query APIs (`knowledge_api.py`) and Variable Dictionary CRUD (`variables.py`).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from db import get_conn, init_db, utc_now
from knowledge_api import (
    get_knowledge_unit,
    list_knowledge_units,
    lookup_quota,
    query_constraints,
    query_facts_benchmark,
    query_formula_graph,
    query_section_patterns,
    recommend_citations,
    review_knowledge_unit,
    update_knowledge_unit,
)
from ku_linker import persist_knowledge_units
from variables import delete_variable, list_variables, merge_proposed_variable, save_variable


class TestKnowledgeApiAndVariables(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="feasi_ku_api_")
        self.db_path = str(Path(self.tmp.name) / "api.db")
        init_db(self.db_path)
        self.conn = get_conn(self.db_path)
        now = utc_now()
        with self.conn:
            self.conn.execute(
                "INSERT INTO standards (id, name, code, code_norm, status, superseded_by, industry, region, updated_at) "
                "VALUES ('std-109', '农村普通中小学校建设标准', '建标 109-2008', '建标109-2008', 'active', '', '教育设施', '全国', ?)",
                (now,),
            )
            self.conn.execute(
                "INSERT INTO standards (id, name, code, code_norm, status, superseded_by, industry, region, updated_at) "
                "VALUES ('std-old', '民用建筑设计通则', 'GB 50352-2005', 'GB503522005', 'repealed', 'GB 50352-2019', '通用', '全国', ?)",
                (now,),
            )
            for i in range(1, 4):
                self.conn.execute(
                    "INSERT INTO history_reports (id, name, file_path, file_sha256, industry, region, project_nature, archived, updated_at) "
                    "VALUES (?, ?, ?, ?, '教育设施', '北京市', '新建', 1, ?)",
                    (f"rep-{i}", f"学校可研{i}", f"/tmp/r{i}.docx", f"sha{i}", now),
                )

        persist_knowledge_units(
            self.conn,
            "standard",
            "std-109",
            [
                {
                    "id": "ku-qt-1",
                    "unit_type": "quota_table",
                    "title": "表3-2 农村普通初级中学校舍建筑面积总指标",
                    "variables": ["teaching_room_area_m2"],
                    "condition": {"industry": ["教育设施"], "stage": ["初中"]},
                    "payload": {
                        "table_id": "表3-2",
                        "dims": [{"key": "tier", "label": "指标等级"}, {"key": "class_count", "label": "班数"}],
                        "measures": [{"key": "teaching_room_area_m2", "label": "教学及教学辅助用房使用面积", "unit": "m²"}],
                        "cells": [
                            {"dims": {"tier": "规划指标", "class_count": 12}, "measure": "teaching_room_area_m2", "value": 2557},
                            {"dims": {"tier": "规划指标", "class_count": 18}, "measure": "teaching_room_area_m2", "value": 3317},
                            {"dims": {"tier": "规划指标", "class_count": 24}, "measure": "teaching_room_area_m2", "value": 4208},
                        ],
                        "interpolation": "linear",
                        "notes": ["不含学生宿舍"],
                    },
                    "evidence": [{"anchor": "p11-b02", "page": 11, "clause_no": "第二十三条", "table_id": "表3-2", "quote": "表3-2"}],
                    "confidence": 0.96,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-c-mand",
                    "unit_type": "constraint",
                    "title": "临空防护栏杆高度",
                    "variables": ["railing_height_m"],
                    "condition": {"industry": ["教育设施"]},
                    "payload": {"var": "railing_height_m", "op": ">=", "value": 1.1, "unit": "m", "strength": "mandatory"},
                    "evidence": [{"anchor": "p44-b02", "page": 44, "clause_no": "8.1.6", "quote": "防护栏杆高度不应低于1.10m"}],
                    "confidence": 0.98,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-c-should",
                    "unit_type": "constraint",
                    "title": "小学服务半径",
                    "variables": ["service_radius_m"],
                    "condition": {"stage": ["小学"]},
                    "payload": {"var": "service_radius_m", "op": "=", "value": 500, "unit": "m", "strength": "should"},
                    "evidence": [{"anchor": "p15-b01", "page": 15, "clause_no": "4.1.4", "quote": "服务半径宜为500m"}],
                    "confidence": 0.94,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-c-failed",
                    "unit_type": "constraint",
                    "title": "未落地编造值",
                    "variables": ["railing_height_m"],
                    "condition": {},
                    "payload": {"var": "railing_height_m", "op": ">=", "value": 9.9, "unit": "m", "strength": "mandatory"},
                    "evidence": [{"anchor": "p1-b01", "page": 1, "clause_no": "1.0.1", "quote": "编造"}],
                    "confidence": 0.5,
                    "verify_status": "failed",
                    "verify_notes": ["引句未命中原文"],
                },
            ],
            doc_meta={"name": "农村普通中小学校建设标准"},
        )

        # Report formulas, facts, section pattern, citation usages
        persist_knowledge_units(
            self.conn,
            "report",
            "rep-1",
            [
                {
                    "id": "ku-f-pop",
                    "unit_type": "formula",
                    "title": "服务人口测算",
                    "variables": ["service_population", "households", "persons_per_household"],
                    "condition": {},
                    "payload": {
                        "output_var": "service_population",
                        "expr": "households * persons_per_household",
                        "inputs": [{"var": "households", "unit": "户"}, {"var": "persons_per_household", "unit": "人/户"}],
                        "output_unit": "人",
                        "rounding": "round",
                    },
                    "evidence": [{"anchor": "sec.03/para:1", "page": 3, "quote": "服务人口=户数*户均人口"}],
                    "confidence": 0.95,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-f-cls",
                    "unit_type": "formula",
                    "title": "应配班数测算",
                    "variables": ["required_class_count", "service_population", "seats_per_1000", "students_per_class"],
                    "condition": {},
                    "payload": {
                        "output_var": "required_class_count",
                        "expr": "ceil(service_population * seats_per_1000 / 1000 / students_per_class)",
                        "inputs": [
                            {"var": "service_population", "unit": "人"},
                            {"var": "seats_per_1000", "unit": "座/千人"},
                            {"var": "students_per_class", "unit": "人/班"},
                        ],
                        "output_unit": "班",
                        "rounding": "ceil",
                    },
                    "evidence": [{"anchor": "sec.03/para:2", "page": 3, "quote": "班数=学位/班额"}],
                    "confidence": 0.95,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-pf-1",
                    "unit_type": "project_fact",
                    "title": "总建筑面积",
                    "variables": ["gfa_m2"],
                    "condition": {},
                    "payload": {"var": "gfa_m2", "value": 24000, "unit": "m²", "basis": "新建校舍", "role": "derived"},
                    "evidence": [{"anchor": "sec.01/tbl:0", "page": 1, "quote": "总建筑面积 24000 m²"}],
                    "confidence": 0.95,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-sp-522",
                    "unit_type": "section_pattern",
                    "title": "5.2.2 总平面设计骨架",
                    "variables": ["land_area_m2", "green_rate"],
                    "condition": {},
                    "payload": {
                        "canonical_section": "sec.05.2.2",
                        "moves": ["布置原则", "功能分区", "交通流线", "消防车道", "绿化景观"],
                        "slots": [{"name": "总用地面积", "var": "land_area_m2"}],
                        "tables": ["总平面主要经济技术指标表"],
                        "citations": ["GB 50099-2011"],
                        "reusable_sentences": ["校园总平面布局遵循功能分区明确、动静分离、人车分流的原则。"],
                    },
                    "evidence": [{"anchor": "sec.05.2.2/para:0", "page": 12, "quote": "功能分区明确"}],
                    "confidence": 0.92,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
                {
                    "id": "ku-cit-old",
                    "unit_type": "citation_usage",
                    "title": "引用旧民用建筑设计通则",
                    "variables": [],
                    "condition": {},
                    "payload": {"section": "sec.05.2.3", "claim": "建筑设计通则依据", "standard_code": "GB 50352-2005", "clause_no": "4.2.1"},
                    "evidence": [{"anchor": "sec.05.2.3/para:1", "page": 13, "quote": "GB 50352-2005"}],
                    "confidence": 0.9,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
            ],
            doc_meta={"name": "学校可研1"},
        )
        # Add 2nd report fact (still < 3 reports -> no mean!)
        persist_knowledge_units(
            self.conn,
            "report",
            "rep-2",
            [
                {
                    "id": "ku-pf-2",
                    "unit_type": "project_fact",
                    "title": "总建筑面积",
                    "variables": ["gfa_m2"],
                    "condition": {},
                    "payload": {"var": "gfa_m2", "value": 18000, "unit": "m²", "basis": "新建", "role": "derived"},
                    "evidence": [{"anchor": "sec.01/tbl:0", "page": 1, "quote": "总建筑面积 18000 m²"}],
                    "confidence": 0.95,
                    "verify_status": "verified",
                    "verify_notes": [],
                },
            ],
            doc_meta={"name": "学校可研2"},
        )

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_quota_lookup_exact_and_linear_interpolation(self):
        exact = lookup_quota(self.conn, {"measure_var": "teaching_room_area_m2", "dims": {"tier": "规划指标", "class_count": 12}, "context": {"industry": "教育设施", "stage": "初中"}})
        self.assertEqual(exact["total"], 1)
        self.assertEqual(exact["items"][0]["value"], 2557)
        self.assertFalse(exact["items"][0]["interpolated"])

        interp = lookup_quota(self.conn, {"measure_var": "teaching_room_area_m2", "dims": {"tier": "规划指标", "class_count": 15}, "context": {"industry": "教育设施", "stage": "初中"}})
        self.assertEqual(interp["total"], 1)
        self.assertTrue(interp["items"][0]["interpolated"])
        self.assertAlmostEqual(interp["items"][0]["value"], (2557 + 3317) / 2.0, places=2)

    def test_constraints_applicability_and_failed_excluded(self):
        res = query_constraints(self.conn, {"variables": ["railing_height_m", "service_radius_m"], "context": {"industry": "教育设施", "stage": "初中"}})
        self.assertEqual(res["total_applicable"], 1)
        self.assertEqual(res["applicable"][0]["id"], "ku-c-mand")
        # Failed unit must never appear
        all_ids = [x["id"] for x in res["applicable"] + res["uncertain"] + res["not_applicable"]]
        self.assertNotIn("ku-c-failed", all_ids)
        # 小学 constraint is not_applicable for 初中
        self.assertEqual(len(res["not_applicable"]), 1)

    def test_formula_graph_and_required_leaf_inputs(self):
        g = query_formula_graph(self.conn, {"target_var": "required_class_count"})
        self.assertEqual(len(g["edges"]), 2)
        self.assertEqual(set(g["required_inputs"]), {"households", "persons_per_household", "seats_per_1000", "students_per_class"})

    def test_facts_benchmark_suppresses_mean_below_3_reports(self):
        b2 = query_facts_benchmark(self.conn, {"var": "gfa_m2", "profile": {"industry": "教育设施"}})
        self.assertEqual(b2["summary"]["distinct_report_count"], 2)
        self.assertFalse(b2["summary"]["has_statistical_summary"])
        self.assertIsNone(b2["summary"]["mean"])

        # Add 3rd report -> mean unlocked
        persist_knowledge_units(
            self.conn,
            "report",
            "rep-3",
            [{
                "id": "ku-pf-3", "unit_type": "project_fact", "title": "总建筑面积", "variables": ["gfa_m2"],
                "condition": {}, "payload": {"var": "gfa_m2", "value": 21000, "unit": "m²", "basis": "新建", "role": "derived"},
                "evidence": [{"anchor": "sec.01/tbl:0", "page": 1, "quote": "21000"}], "confidence": 0.95,
                "verify_status": "verified", "verify_notes": [],
            }],
            doc_meta={"name": "学校可研3"},
        )
        b3 = query_facts_benchmark(self.conn, {"var": "gfa_m2", "profile": {"industry": "教育设施"}})
        self.assertTrue(b3["summary"]["has_statistical_summary"])
        self.assertEqual(b3["summary"]["mean"], 21000.0)

    def test_section_pattern_and_citation_replaces_repealed(self):
        sp = query_section_patterns(self.conn, {"canonical_section": "sec.05.2.2", "industry": "教育设施"})
        self.assertEqual(sp["total"], 1)
        self.assertIn("功能分区", sp["items"][0]["payload"]["moves"])

        cit = recommend_citations(self.conn, {"canonical_section": "sec.05.2.3"})
        self.assertEqual(cit["total"], 1)
        self.assertEqual(cit["items"][0]["standard_code"], "GB 50352-2019")
        self.assertEqual(cit["items"][0]["replaced_repealed_code"], "GB 50352-2005")

    def test_review_queue_sorted_by_formula_impact_and_crud(self):
        # Add a partial constraint referencing a formula variable (households) vs non-formula variable (green_rate)
        persist_knowledge_units(
            self.conn,
            "standard",
            "std-109",
            [
                {
                    "id": "ku-p-low", "unit_type": "constraint", "title": "绿地率", "variables": ["green_rate"],
                    "condition": {}, "payload": {"var": "green_rate", "op": ">=", "value": 30, "unit": "%", "strength": "should"},
                    "evidence": [{"anchor": "p1", "page": 1, "quote": "30%"}], "confidence": 0.9,
                    "verify_status": "partial", "verify_notes": ["需复核"],
                },
                {
                    "id": "ku-p-high", "unit_type": "constraint", "title": "班额上限", "variables": ["students_per_class"],
                    "condition": {}, "payload": {"var": "students_per_class", "op": "<=", "value": 45, "unit": "人/班", "strength": "should"},
                    "evidence": [{"anchor": "p1", "page": 1, "quote": "45人/班"}], "confidence": 0.9,
                    "verify_status": "partial", "verify_notes": ["需复核"],
                },
            ],
            doc_meta={"name": "std"},
        )
        lst = list_knowledge_units(self.conn, {"verify_status": "partial", "sort": "impact"})
        self.assertGreaterEqual(lst["total"], 2)
        self.assertEqual(lst["items"][0]["id"], "ku-p-high", "Formula-referenced variable unit must sort ahead in review queue")
        self.assertIn("students_per_class", lst["items"][0]["formula_referenced_vars"])

        rev = review_knowledge_unit(self.conn, {"id": "ku-p-high", "action": "confirm"})
        self.assertEqual(rev["unit"]["review_status"], "confirmed")
        upd = update_knowledge_unit(self.conn, {"id": "ku-p-high", "title": "初中班额上限"})
        self.assertEqual(upd["unit"]["title"], "初中班额上限")
        got = get_knowledge_unit(self.conn, "ku-p-high")
        self.assertEqual(got["unit"]["title"], "初中班额上限")

    def test_variables_crud_and_system_delete_guard(self):
        res = list_variables(self.conn, q="绿地")
        self.assertTrue(any(v["id"] == "green_rate" for v in res["items"]))
        saved = save_variable(self.conn, {"id": "custom_pool_m2", "name_zh": "游泳池面积", "aliases": ["泳池面积"], "unit": "㎡", "domain_tags": ["体育设施"]}, actor="tianqi")
        self.assertEqual(saved["variable"]["unit"], "m²")
        self.assertTrue(delete_variable(self.conn, "custom_pool_m2")["ok"])
        with self.assertRaises(ValueError):
            delete_variable(self.conn, "green_rate")


if __name__ == "__main__":
    unittest.main(verbosity=2)
