"""Unit & gate tests for P0: std_search FTS5, precedence, mandatory_official, hot-clauses & JSONL interop."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import db as db_mod
import server as server_mod
from std_search import (
    compile_hot_clauses,
    compute_precedence_rank,
    delete_mandatory_official,
    get_clause_bundle,
    get_llm_usage_summary,
    import_standard_jsonl_package,
    list_mandatory_official,
    log_llm_usage,
    rebuild_standard_clauses,
    save_mandatory_official,
    std_query,
    textnorm,
)


class TestStdSearchP0(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="feasi_p0_")
        self.db_path = str(Path(self.tmp.name) / "test.db")
        db_mod.init_db(self.db_path)
        self.conn = db_mod.get_conn(self.db_path)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def _seed_sample_standards(self) -> None:
        now = db_mod.utc_now()
        # 1. Cover-only PDF (no_body=1) -> must produce 0 clauses
        self.conn.execute(
            "INSERT INTO standards (id, name, code, code_norm, industry, region, status, no_body, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("std-cover", "总图制图标准", "GB/T 50103-2010", "GB/T50103-2010", "通用", "全国", "active", 1, now),
        )
        self.conn.execute(
            "INSERT INTO doc_irs (doc_kind, doc_id, no_body, page_count, block_count, ir_json, updated_at) VALUES ('standard','std-cover',1,3,2,?,?)",
            (json.dumps({"no_body": True, "blocks": [{"block_id": "p1-b1", "page": 1, "kind": "cover", "text": "总图制图标准"}]}), now),
        )

        # 2. GB 50099-2011 (Middle/Primary School Design Code)
        self.conn.execute(
            "INSERT INTO standards (id, name, code, code_norm, industry, region, school_stage, discipline, status, no_body, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("std-50099", "中小学校设计规范", "GB 50099-2011", "GB50099-2011", "教育设施", "全国", "中小学", "建筑", "active", 0, now),
        )
        ir_50099 = {
            "no_body": False,
            "blocks": [
                {
                    "block_id": "p17-b1", "page": 17, "pages": [17], "kind": "clause", "clause_no": "4.3.2",
                    "heading_path": ["4 场地和总平面", "4.3 总平面"], "is_mandatory": True, "in_commentary": False,
                    "text": "4.3.2 各类小学的主要教学用房不应设在四层以上，各类中学的主要教学用房不应设在五层以上。",
                    "source": "text_layer",
                },
                {
                    "block_id": "p77-b1", "page": 77, "pages": [77], "kind": "commentary", "clause_no": "4.3.2",
                    "heading_path": ["条文说明", "4.3 总平面"], "in_commentary": True,
                    "text": "4.3.2 经医学测定，4层(小学生)和5层(中学生)是疲劳感转折点，且利于安全疏散。",
                    "source": "text_layer",
                },
                {
                    "block_id": "p26-b1", "page": 26, "pages": [26], "kind": "clause", "clause_no": "5.3.25",
                    "heading_path": ["5 教学用房", "5.3 专用教室"], "in_commentary": False,
                    "text": "5.3.25 综合实验室内宜沿侧墙及后墙设置固定实验桌，实验室中部宜设100m²开敞空间。",
                    "source": "text_layer",
                },
                {
                    "block_id": "p40-b1", "page": 40, "pages": [40], "kind": "clause", "clause_no": "8.1.3",
                    "heading_path": ["8 安全疏散"], "is_mandatory": True, "in_commentary": False,
                    "text": "8.1.3 教学用房安全出口数量不应少于2个，疏散门应向疏散方向开启。",
                    "source": "text_layer",
                },
            ],
        }
        self.conn.execute(
            "INSERT INTO doc_irs (doc_kind, doc_id, no_body, page_count, block_count, ir_json, updated_at) VALUES ('standard','std-50099',0,80,4,?,?)",
            (json.dumps(ir_50099, ensure_ascii=False), now),
        )

        # 3. GB 55037-2022 (Full-mandatory Fire Code superseding GB 50099 8.1.3)
        self.conn.execute(
            "INSERT INTO standards (id, name, code, code_norm, industry, region, discipline, status, no_body, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("std-55037", "建筑防火通用规范", "GB 55037-2022", "GB55037-2022", "通用", "全国", "消防", "active", 0, now),
        )
        ir_55037 = {
            "no_body": False,
            "blocks": [
                {
                    "block_id": "p18-b1", "page": 18, "pages": [18], "kind": "clause", "clause_no": "7.1",
                    "heading_path": ["7 安全疏散与避难设施"], "is_mandatory": True, "in_commentary": False,
                    "text": "7.1.1 公共建筑每个防火分区的安全出口数量不应少于2个，疏散门应向疏散方向开启。",
                    "source": "text_layer",
                },
            ],
        }
        self.conn.execute(
            "INSERT INTO doc_irs (doc_kind, doc_id, no_body, page_count, block_count, ir_json, updated_at) VALUES ('standard','std-55037',0,50,1,?,?)",
            (json.dumps(ir_55037, ensure_ascii=False), now),
        )

        # 4. Hospital standard (建标110-2021) for dynamic hot-clause differentiation
        self.conn.execute(
            "INSERT INTO standards (id, name, code, code_norm, industry, region, discipline, status, no_body, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("std-110", "综合医院建设标准", "建标110-2021", "建标110-2021", "医疗卫生", "全国", "建筑", "active", 0, now),
        )
        ir_110 = {
            "no_body": False,
            "blocks": [
                {
                    "block_id": "p8-b1", "page": 8, "pages": [8], "kind": "clause", "clause_no": "第十五条",
                    "heading_path": ["第三章 建筑面积指标"], "in_commentary": False,
                    "text": "第十五条 综合医院500床位档床均建筑面积指标应按110m²/床控制，并合理设置门诊急诊医技住院用房。",
                    "source": "text_layer",
                },
            ],
        }
        self.conn.execute(
            "INSERT INTO doc_irs (doc_kind, doc_id, no_body, page_count, block_count, ir_json, updated_at) VALUES ('standard','std-110',0,20,1,?,?)",
            (json.dumps(ir_110, ensure_ascii=False), now),
        )
        self.conn.commit()

    def test_01_textnorm_and_precedence(self):
        self.assertEqual(textnorm("实验室中部宜设 100m\n2 开敞空间，容积率 O.90。"), "实验室中部宜设100m²开敞空间,容积率0.90.")
        self.assertEqual(textnorm("28000 ㎡"), "28000m²")

        self.assertEqual(compute_precedence_rank("GB 55037-2022", "active"), 100)
        self.assertEqual(compute_precedence_rank("DB11/ 1234-2020", "active", "北京", "北京"), 80)
        self.assertEqual(compute_precedence_rank("GB 50099-2011", "active"), 60)
        self.assertEqual(compute_precedence_rank("GB/T 50103-2010", "active"), 40)
        self.assertEqual(compute_precedence_rank("GB 50099-2011", "partial"), 10)
        self.assertEqual(compute_precedence_rank("GB 50099-2011", "active", official_status="superseded"), 0)

    def test_02_fts_rebuild_std_query_superseded_and_hot_clauses(self):
        self._seed_sample_standards()
        res = rebuild_standard_clauses(self.conn)
        self.assertTrue(res["ok"])
        self.assertEqual(res["skipped_no_body"], 1)
        self.assertEqual(res["indexed_docs"], 3)

        # Cover-only doc has 0 clauses
        cnt_cov = self.conn.execute("SELECT COUNT(*) FROM std_clauses WHERE doc_id='std-cover'").fetchone()[0]
        self.assertEqual(cnt_cov, 0)

        # Query GB 50099 4.3.2
        q1 = std_query(self.conn, {"query": "中学主要教学用房层数", "specialty": "建筑", "top_k": 5})
        self.assertTrue(q1["ok"])
        self.assertGreaterEqual(len(q1["items"]), 1)
        top = q1["items"][0]
        self.assertEqual(top["clause_no"], "4.3.2")
        self.assertIn("五层以上", top["body_text"])
        self.assertIn("疲劳感转折点", top["commentary_text"])
        self.assertEqual(top["pdf_pages"], [17])
        self.assertEqual(top["formal_citation_status"], "VERIFIED_OFFICIAL")
        self.assertLessEqual(q1["latency_ms"], 100)

        # Superseded clause 8.1.3 must flag superseded_by AND promote active GB 55037-2022#7.1 ahead of it
        q2 = std_query(self.conn, {"query": "安全出口数量不应少于2个 疏散门", "specialty": "消防", "top_k": 5})
        self.assertGreaterEqual(len(q2["items"]), 2)
        self.assertEqual(q2["items"][0]["standard_code"], "GB 55037-2022")
        old_hit = next((x for x in q2["items"] if x["clause_no"] == "8.1.3"), None)
        self.assertIsNotNone(old_hit)
        self.assertTrue(old_hit["superseded_warning"])
        self.assertIn("GB 55037-2022", old_hit["superseded_by"])

        # Dynamic compile_hot_clauses differentiates industry & enforces token budget <= 4000
        hot_edu = compile_hot_clauses(
            self.conn, {"region": "北京", "industry": "教育设施", "stage": "完全中学"}, "sec.05.2.3", token_budget=4000
        )
        hot_med = compile_hot_clauses(
            self.conn, {"region": "全国", "industry": "医疗卫生", "stage": "综合医院"}, "sec.05.2.3", token_budget=4000
        )
        self.assertLessEqual(hot_edu["token_estimate"], 4000)
        self.assertLessEqual(hot_med["token_estimate"], 4000)
        self.assertIn("GB50099-2011#4.3.2", hot_edu["clause_ids"])
        self.assertNotIn("建标110-2021#第十五条", hot_edu["clause_ids"])
        self.assertIn("建标110-2021#第十五条", hot_med["clause_ids"])
        self.assertNotIn("GB50099-2011#4.3.2", hot_med["clause_ids"])

    def test_03_import_standard_jsonl_package_anti_pitfall(self):
        pkg_dir = Path(self.tmp.name) / "pkg_gb50099"
        pkg_dir.mkdir()
        (pkg_dir / "standard.json").write_text(
            json.dumps({"metadata": {"standard_code": "GB 50099-2011", "standard_name": "中小学校设计规范", "package_sha256": "deadbeef12345678"}}),
            "utf-8",
        )
        (pkg_dir / "sources.jsonl").write_text(
            "\n".join([
                json.dumps({
                    "source_text_id": "STX-BODY-5-3-2",
                    "node_id": "Clause:BODY-5-3-2",
                    "source_kind": "BODY_CLAUSE",
                    "clause_no": "5.3.2",
                    "normalized_text_candidate": "5.3.2 实验桌平面尺寸应符合表5.3.2的规定。",
                    "pdf_pages": [23, 24],
                }),
                json.dumps({
                    "source_text_id": "STX-COMM-5-3-2",
                    "node_id": "Clause:COMMENTARY-5-3-2",
                    "source_kind": "COMMENTARY",
                    "clause_no": "5.3.2",
                    "normalized_text_candidate": "条文说明：实验桌尺寸兼顾中小学人体尺度。",
                    "pdf_pages": [82],
                }),
                json.dumps({
                    "source_text_id": "STX-TBL-5-3-2",
                    "node_id": "Table:T-BODY-5.3.2",
                    "source_kind": "TABLE",
                    "normalized_text_candidate": "表5.3.2 双人单侧实验桌 1.20 0.60",
                    "pdf_pages": [23],
                }),
            ]),
            "utf-8",
        )
        # Intentionally polluted rules.jsonl.statement (must NEVER leak into body_text!)
        (pkg_dir / "rules.jsonl").write_text(
            json.dumps({"clause_no": "5.3.2", "clause_node_id": "Clause:BODY-5-3-2", "modality": "REQUIRED", "statement": "POLLUTED_MERGED_2.0.6_2.0.8_GARBAGE"}),
            "utf-8",
        )
        (pkg_dir / "tables.jsonl").write_text(
            json.dumps({"table_id": "Table:T-BODY-5.3.2", "table_no": "表5.3.2", "title": "实验桌尺寸表", "source_text_ids": ["STX-TBL-5-3-2"], "pdf_pages": [23]}),
            "utf-8",
        )
        (pkg_dir / "relations.jsonl").write_text(
            "\n".join([
                json.dumps({"relation": "EXPLAINS", "from": "Clause:COMMENTARY-5-3-2", "to": "Clause:BODY-5-3-2"}),
                json.dumps({"relation": "USES_TABLE", "from": "Clause:BODY-5-3-2", "to": "Table:T-BODY-5.3.2"}),
            ]),
            "utf-8",
        )
        (pkg_dir / "mind_map.jsonl").write_text(
            json.dumps({"node_id": "Clause:BODY-5-3-2", "clause_no": "5.3.2", "business_path": "5 教学用房→5.3 实验室→5.3.2"}),
            "utf-8",
        )

        imp = import_standard_jsonl_package(self.conn, str(pkg_dir))
        self.assertEqual(imp["imported_clauses"], 1)
        bundle = get_clause_bundle(self.conn, {"standard_code": "GB 50099-2011", "clause_no": "5.3.2"})
        self.assertTrue(bundle["found"])
        cl = bundle["clause"]
        self.assertIn("表5.3.2的规定", cl["body_text"])
        self.assertNotIn("POLLUTED_MERGED", cl["body_text"])
        self.assertIn("人体尺度", cl["commentary_text"])
        self.assertEqual(len(cl["tables"]), 1)
        self.assertIn("双人单侧实验桌", cl["tables"][0]["raw_text"])

    def test_04_deepseek_v4_pro_preset_mandatory_crud_and_usage_logs(self):
        # Preset deepseek_v4_pro exists
        m = self.conn.execute("SELECT * FROM model_configs WHERE id='deepseek_v4_pro'").fetchone()
        self.assertIsNotNone(m)
        self.assertEqual(m["model_id"], "deepseek-v4-pro")
        self.assertEqual(m["api_key_ref"], "DEEPSEEK_API_KEY")

        # Mandatory official CRUD
        lst0 = list_mandatory_official(self.conn, {})
        self.assertGreaterEqual(lst0["total"], 10)
        saved = save_mandatory_official(
            self.conn,
            {"standard_code": "DB11/ 9999-2025", "clause_no": "3.1.1", "status": "mandatory", "specialty": "建筑", "note": "北京测试强条"},
            actor="tianqi",
        )
        self.assertTrue(saved["ok"])
        del_res = delete_mandatory_official(self.conn, saved["item"]["id"])
        self.assertTrue(del_res["ok"])

        # Usage accounting
        log_llm_usage(self.conn, project_id="p1", module="writing", stage="draft", model_ref="deepseek_flash", model_id="deepseek-flash", prompt_tokens=1000, completion_tokens=500, latency_ms=800)
        log_llm_usage(self.conn, project_id="p1", module="writing", stage="blind_audit", model_ref="deepseek_v4_pro", model_id="deepseek-v4-pro", prompt_tokens=600, completion_tokens=200, latency_ms=1200)
        summary = get_llm_usage_summary(self.conn, project_id="p1")
        self.assertEqual(summary["grand_total_tokens"], 2300)
        self.assertEqual(summary["deepseek_v4_pro_tokens"], 800)

        # Admin RBAC check via handle_api directly
        old_db = server_mod.DEFAULT_DB_PATH
        try:
            server_mod.DEFAULT_DB_PATH = self.db_path
            with self.assertRaises(PermissionError):
                server_mod.handle_api(
                    "/v1/knowledge/mandatory-official/save",
                    {"standard_code": "GB 1", "clause_no": "1.1", "_actor": {"username": "user1", "isAdmin": False}},
                )
        finally:
            server_mod.DEFAULT_DB_PATH = old_db


if __name__ == "__main__":
    unittest.main()
