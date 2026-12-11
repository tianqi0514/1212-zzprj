"""
Unit test suite for the Knowledge Unit (KU) extraction pipeline (Section 13).
Uses mocked LLM responses and isolated temp SQLite DBs — zero network dependency.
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

from chunker import build_chunks
from db import get_conn, init_db, utc_now
from doc_ir import (
    _merge_continuation_tables,
    _parse_layout_table,
    _parse_markdown_table,
    _split_page_into_blocks,
    build_pdf_doc_ir,
    detect_fragmented_digits,
)
from knowledge_schema import (
    cn_num_to_arabic,
    eval_formula_safe,
    normalize_fullwidth,
    normalize_op,
    normalize_strength,
    normalize_unit,
    parse_and_validate_formula,
    parse_numeric_value,
    values_equivalent,
)
from ku_extractor import expand_compact_quota_table, extract_and_verify_doc_ir
from ku_linker import persist_knowledge_units
from ku_verifier import best_quote_match_ratio, detect_within_doc_conflicts, verify_knowledge_unit
from variables import VariableResolver, merge_proposed_variable, save_variable


def _make_minimal_pdf(text: str, pages: int = 1) -> bytes:
    """Create a tiny valid multi-page PDF with Helvetica ASCII text."""
    objs: list[bytes] = []
    kids = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Font
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(b"")  # placeholder for Pages
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    next_id = 4
    for i in range(pages):
        p_id = next_id
        c_id = next_id + 1
        next_id += 2
        kids.append(f"{p_id} 0 R")
        stream = f"BT /F1 12 Tf 72 720 Td ({text} p{i+1}) Tj ET".encode("latin1", errors="replace")
        objs.append(
            f"{p_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {c_id} 0 R /Resources << /Font << /F1 3 0 R >> >> >>\nendobj\n".encode("ascii")
        )
        objs.append(f"{c_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n")
    objs[1] = f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(kids)}] /Count {pages} >>\nendobj\n".encode("ascii")

    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(buf)


class TestKnowledgeSchemaAndNormalizers(unittest.TestCase):
    def test_strength_op_unit_and_numbers(self):
        self.assertEqual(normalize_strength("必须"), "mandatory")
        self.assertEqual(normalize_strength("严禁"), "mandatory")
        self.assertEqual(normalize_strength("宜", is_mandatory_clause=True), "mandatory")
        self.assertEqual(normalize_strength("不应"), "shall")
        self.assertEqual(normalize_strength("宜"), "should")
        self.assertEqual(normalize_strength("可"), "may")

        self.assertEqual(normalize_op("不应小于"), ">=")
        self.assertEqual(normalize_op("不低于"), ">=")
        self.assertEqual(normalize_op("不超过"), "<=")
        self.assertEqual(normalize_op("≥"), ">=")
        self.assertEqual(normalize_op("≤"), "<=")
        self.assertEqual(normalize_op("～"), "range")

        self.assertEqual(normalize_unit("㎡"), "m²")
        self.assertEqual(normalize_unit("m2"), "m²")
        self.assertEqual(normalize_unit("平方米"), "m²")
        self.assertEqual(normalize_unit("公顷"), "ha")
        self.assertEqual(normalize_unit("个工作日"), "工作日")

        self.assertEqual(cn_num_to_arabic("二十"), 20.0)
        self.assertEqual(cn_num_to_arabic("四"), 4.0)
        self.assertEqual(parse_numeric_value("１，２３４．５"), 1234.5)
        self.assertAlmostEqual(parse_numeric_value("1:8"), 0.125, places=4)
        self.assertTrue(values_equivalent(150, "mm", 0.15, "m"))
        self.assertTrue(values_equivalent(2.4, "ha", 24000, "m²"))

    def test_safe_formula_parsing_and_eval(self):
        ok, vars_, err = parse_and_validate_formula("ceil(households * persons_per_household * ratio / 100 / 45)")
        self.assertTrue(ok, err)
        self.assertEqual(vars_, {"households", "persons_per_household", "ratio"})
        val = eval_formula_safe("ceil(households * persons_per_household * ratio / 100 / 45)", {
            "households": 10000, "persons_per_household": 2.45, "ratio": 4.2,
        })
        self.assertEqual(val, 23.0)

        # Reject unsafe code injection
        bad_ok, _, _ = parse_and_validate_formula("__import__('os').system('echo 1')")
        self.assertFalse(bad_ok)
        bad_ok2, _, _ = parse_and_validate_formula("eval('1+1')")
        self.assertFalse(bad_ok2)


class TestDocIRAndChunker(unittest.TestCase):
    def test_clause_splitting_and_table_grid_and_continuation(self):
        p13_txt = (
            "第五章 校舍建筑面积指标\n"
            "第二十五条 农村普通初级中学教学及教学辅助用房使用面积指标应符合表5-1的规定。\n"
            "表5-1 初级中学教学用房规划指标\n"
            "| 用房名称 | 12班 | 18班 |\n"
            "| --- | --- | --- |\n"
            "| 普通教室 | 793 | 1220 |\n"
            "| 音乐教室 | 93 | 93 |\n"
        )
        p14_txt = (
            "续表5-1\n"
            "| 用房名称 | 12班 | 18班 |\n"
            "| --- | --- | --- |\n"
            "| 图书室 | 155 | 218 |\n"
            "| 合计 | 1041 | 1531 |\n"
            "注：表中指标适用于相同办学规模的全寄宿制初级中学。\n"
        )
        hstack = []
        b13 = _split_page_into_blocks(13, p13_txt, "vision", hstack, False, set())
        b14 = _split_page_into_blocks(14, p14_txt, "vision", hstack, False, set())
        merged = _merge_continuation_tables(b13 + b14)
        tbls = [b for b in merged if b["kind"] == "table"]
        self.assertEqual(len(tbls), 1, "续表5-1 should merge into 表5-1")
        self.assertEqual(len(tbls[0]["table"]["rows"]), 4)
        self.assertEqual(tbls[0]["pages"], [13, 14])
        self.assertTrue(any("全寄宿制" in n for n in tbls[0]["table"]["notes"]))

        # Layout table parsing
        hdr, rows, md = _parse_layout_table([
            "用房类别       500床   400床",
            "入住服务用房    0.26    0.32",
            "合计           25.87   26.52",
        ])
        self.assertEqual(len(hdr), 1)
        self.assertEqual(len(rows), 2)
        self.assertIn("25.87", md)

    def test_fragmented_digits_and_cover_only_pdf(self):
        frag = "\n".join(["６", "７０", "５", "５８", "２", "２２８", "４", "２１５", "１", "０２７"])
        self.assertTrue(detect_fragmented_digits(frag))
        self.assertFalse(detect_fragmented_digits("4.1.4 城镇完全小学服务半径宜为500m。"))

        with tempfile.TemporaryDirectory() as tmp:
            pdf_p = Path(tmp) / "cover_only.pdf"
            pdf_p.write_bytes(_make_minimal_pdf("GB/T 50103-2010 ISBN 978-7-80242", pages=3))
            ir = build_pdf_doc_ir(str(pdf_p), doc_id="std-cov", model_cfg=None)
            self.assertTrue(ir["no_body"], f"Expected cover-only no_body=True, got {ir}")
            self.assertEqual(build_chunks(ir), [])


class TestVerifierLinkerAndCompat(unittest.TestCase):
    def test_quote_grounding_hit_paraphrase_hallucination_and_numeric_grounding(self):
        blocks_by_id = {
            "p44-b02": {
                "block_id": "p44-b02",
                "page": 44,
                "pages": [44],
                "kind": "clause",
                "text": "8.1.5 临空窗台的高度不应低于0.90m。\n8.1.6 上人屋面、外廊、楼梯、平台、阳台等临空部位必须设防护栏杆，高度不应低于1.10m。",
            }
        }
        doc_by_page = {44: blocks_by_id["p44-b02"]["text"]}

        # 1. Exact hit + grounded number -> verified
        u_ok = {
            "id": "ku-1", "unit_type": "constraint", "doc_kind": "standard", "doc_id": "s1",
            "title": "临空窗台高度", "variables": ["window_sill_height_m"], "condition": {},
            "payload": {"var": "window_sill_height_m", "op": ">=", "value": 0.9, "value_max": None, "unit": "m", "strength": "mandatory"},
            "evidence": [{"anchor": "p44-b02", "page": 44, "clause_no": "8.1.5", "quote": "临空窗台的高度不应低于0.90m。"}],
        }
        v_ok = verify_knowledge_unit(u_ok, blocks_by_id, doc_by_page)
        self.assertEqual(v_ok["verify_status"], "verified", v_ok["verify_notes"])

        # 2. Paraphrased quote (below 0.90 similarity) -> failed!
        u_para = dict(u_ok, id="ku-2", evidence=[{"anchor": "p44-b02", "page": 44, "clause_no": "8.1.5", "quote": "学校建筑中临空窗户台面距离地面至少九十厘米以上"}])
        v_para = verify_knowledge_unit(u_para, blocks_by_id, doc_by_page)
        self.assertEqual(v_para["verify_status"], "failed")

        # 3. Hallucinated number (1.50m not in quote/block) -> failed!
        u_hal = dict(u_ok, id="ku-3", payload={**u_ok["payload"], "value": 1.50})
        v_hal = verify_knowledge_unit(u_hal, blocks_by_id, doc_by_page)
        self.assertEqual(v_hal["verify_status"], "failed")
        self.assertTrue(any("未在引句" in n for n in v_hal["verify_notes"]))

    def test_conflict_detection_variable_alias_and_compat_preserve_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "test.db")
            init_db(db_path)
            conn = get_conn(db_path)
            try:
                # Seed variables check (>= 60)
                cnt = conn.execute("SELECT COUNT(*) FROM variables").fetchone()[0]
                self.assertGreaterEqual(cnt, 60)

                # Variable alias resolution & proposed merge
                vr = VariableResolver(conn)
                self.assertEqual(vr.resolve_deterministic("用地面积"), "land_area_m2")
                self.assertEqual(vr.resolve_deterministic("green_rate"), "green_rate")
                pid, mode = vr.resolve_or_propose("custom_roof_k", name_zh="特殊屋顶导热参数", unit="W/(m²·K)")
                self.assertEqual(mode, "proposed")
                self.assertEqual(pid, "custom_roof_k")

                # Conflict detection
                u_a = {
                    "id": "ku-a", "unit_type": "constraint", "verify_status": "verified", "verify_notes": [],
                    "title": "绿地率要求", "condition": {"stage": ["中学"], "text": "新建"},
                    "payload": {"var": "green_rate", "op": ">=", "value": 30, "unit": "%"},
                }
                u_b = {
                    "id": "ku-b", "unit_type": "constraint", "verify_status": "verified", "verify_notes": [],
                    "title": "绿地率要求", "condition": {"stage": ["中学"], "text": "新建"},
                    "payload": {"var": "green_rate", "op": ">=", "value": 35, "unit": "%"},
                }
                detect_within_doc_conflicts([u_a, u_b])
                self.assertEqual(u_a["verify_status"], "partial")
                self.assertEqual(u_b["verify_status"], "partial")
                self.assertIn("ku-b", u_a["conflict_ids"])

                # Compat projection into standard_params MUST NOT overwrite confirmed=1
                now = utc_now()
                with conn:
                    conn.execute(
                        "INSERT INTO standards (id, name, code, code_norm, updated_at) VALUES ('std-t1', '测试规范', 'GB 99999-2025', 'GB999992025', ?)",
                        (now,),
                    )
                    conn.execute(
                        """
                        INSERT INTO standard_params (
                            id, standard_id, param_key, param_type, param_val, numeric_limit,
                            unit, clause_ref, confirmed, source_tier, updated_at
                        ) VALUES ('std-t1-ku-ku-c1', 'std-t1', '绿地率下限', 'numeric_limit', '人工锁定旧值', '>= 35', '%', '4.2.1', 1, 'ku', ?)
                        """,
                        (now,),
                    )
                persist_knowledge_units(
                    conn,
                    "standard",
                    "std-t1",
                    [
                        {
                            "id": "ku-c1", "unit_type": "constraint", "title": "绿地率下限",
                            "variables": ["green_rate"], "condition": {},
                            "payload": {"var": "green_rate", "op": ">=", "value": 30, "unit": "%", "strength": "shall"},
                            "evidence": [{"anchor": "p1-b01", "page": 1, "clause_no": "4.2.1", "quote": "绿地率不应低于30%"}],
                            "confidence": 0.95, "verify_status": "verified", "verify_notes": [], "review_status": "pending",
                        }
                    ],
                    doc_meta={"name": "测试规范"},
                )
                row = conn.execute("SELECT param_val, confirmed, diff_flag, pending_diff_json FROM standard_params WHERE id='std-t1-ku-ku-c1'").fetchone()
                self.assertEqual(row["confirmed"], 1)
                self.assertEqual(row["param_val"], "人工锁定旧值")
                self.assertEqual(row["diff_flag"], 1)
                self.assertIn("30", row["pending_diff_json"])

                # Merge proposed variable
                merge_res = merge_proposed_variable(conn, "custom_roof_k", "heat_transfer_k_roof")
                self.assertTrue(merge_res["ok"])
                self.assertIsNone(conn.execute("SELECT 1 FROM variables WHERE id='custom_roof_k'").fetchone())
            finally:
                conn.close()

    def test_mock_end_to_end_extract_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "e2e.db")
            init_db(db_path)
            conn = get_conn(db_path)
            try:
                doc_ir = {
                    "doc_id": "std-mock",
                    "doc_kind": "standard",
                    "page_count": 2,
                    "no_body": False,
                    "blocks": [
                        {
                            "block_id": "p1-b01", "page": 1, "pages": [1], "kind": "clause",
                            "heading_path": ["4 场地"], "clause_no": "4.1.4", "is_mandatory": False,
                            "in_commentary": False, "text": "4.1.4 城镇完全小学的服务半径宜为500m。", "table": None, "source": "text_layer",
                        },
                        {
                            "block_id": "p2-b01", "page": 2, "pages": [2], "kind": "table",
                            "heading_path": ["5 指标"], "clause_no": "", "is_mandatory": False,
                            "in_commentary": False,
                            "text": "表1 指标\n| 用房 | 12班 | 18班 |\n| --- | --- | --- |\n| 教学用房 | 1817 | 2277 |",
                            "table": {
                                "table_id": "表1", "caption": "表1 指标",
                                "header_rows": [["用房", "12班", "18班"]],
                                "rows": [["教学用房", "1817", "2277"]], "notes": [],
                                "raw_markdown": "表1 指标\n| 用房 | 12班 | 18班 |\n| --- | --- | --- |\n| 教学用房 | 1817 | 2277 |",
                            },
                            "source": "vision",
                        },
                    ],
                }
                chunks = build_chunks(doc_ir)

                def mock_llm(sys_p, usr_p, **kw):
                    if "知识分类器" in sys_p:
                        return {"types": ["constraint"], "is_boilerplate": False, "reason": "含服务半径数值"}
                    if "数值审核员" in sys_p:
                        return {"checks": [{"idx": 0, "ok": True, "note": ""}]}
                    if "定额表结构化" in sys_p:
                        return {
                            "tables": [{
                                "table_id": "表1", "title": "表1 指标", "page": 2, "quote": "表1 指标",
                                "dims": [{"key": "room_name", "label": "用房"}, {"key": "class_count", "label": "班数"}],
                                "measures": [{"key": "teaching_room_area_m2", "label": "教学用房", "unit": "m²"}],
                                "col_specs": [
                                    {"dims": {"class_count": 12}, "measure": "teaching_room_area_m2"},
                                    {"dims": {"class_count": 18}, "measure": "teaching_room_area_m2"},
                                ],
                                "rows": [{"row_dims": {"room_name": "教学用房"}, "values": [1817, 2277]}],
                            }]
                        }
                    return {
                        "units": [{
                            "unit_type": "constraint", "title": "城镇完全小学服务半径", "variables": ["service_radius_m"],
                            "condition": {"stage": ["小学"], "text": "城镇完全小学"},
                            "payload": {"var": "service_radius_m", "op": "=", "value": 500, "value_max": None, "unit": "m", "strength": "should"},
                            "evidence": [{"anchor": "p1-b01", "page": 1, "clause_no": "4.1.4", "quote": "城镇完全小学的服务半径宜为500m。"}],
                            "confidence": 0.96,
                        }]
                    }

                res = extract_and_verify_doc_ir(
                    conn, doc_ir, chunks, {"name": "MockStd", "code": "GB 1"},
                    max_workers=1, dual_pass=True, llm_fn=mock_llm,
                )
                self.assertEqual(res["stats"]["verified"], 2)
                self.assertEqual(res["stats"]["failed"], 0)
                qt = [u for u in res["units"] if u["unit_type"] == "quota_table"][0]
                self.assertEqual(len(qt["payload"]["cells"]), 2)
            finally:
                conn.close()

    def test_1211_audit_regressions(self):
        from doc_ir import detect_page_has_table
        from knowledge_schema import is_valid_canonical_unit, parse_and_validate_formula, sanitize_formula_expr
        from standards_engine import infer_industry
        from variables import VariableResolver, batch_delete_variables, is_valid_proposed_variable, list_variables, save_variable
        from knowledge_api import batch_review_knowledge_units

        # 1. Government appendix fee table triggers broken_tbl -> Vision
        has_t, broken_t = detect_page_has_table("附:招标代理服务收费标准\n服\n务\n类\n率\n100以下 1.5%")
        self.assertTrue(has_t)
        self.assertTrue(broken_t)
        has_t2, broken_t2 = detect_page_has_table("附件 2\n项目建设管理费总额控制数费率表 单位:元\n工程总概算 费率(%)\n1000以下 2")
        self.assertTrue(has_t2)
        self.assertTrue(broken_t2)

        # 2. Industry precedence: folder & title MUST beat preface university mention
        ind = infer_industry("行业工艺专项建筑标准", "05医疗卫生设施", "综合医院 - 建设标准 - 建标110—2021", "05医疗卫生设施/1.综合医院.pdf", fallback_text="主编单位：清华大学建筑设计院")
        self.assertEqual(ind, "医疗卫生")

        # 3. Formula superscript cleaning, preserving _m2/_m3 variable names, & canonical compound units
        self.assertEqual(sanitize_formula_expr("usable_area_m2 / usable_area_ratio"), "usable_area_m2 / usable_area_ratio")
        self.assertEqual(sanitize_formula_expr("gfa_m2 / far + water_m3 * 2"), "gfa_m2 / far + water_m3 * 2")
        self.assertEqual(sanitize_formula_expr("a² + b³ × 2m²"), "a**2 + b**3 * 2")
        ok_f, ref_v, err_f = parse_and_validate_formula("radius² * 3.14")
        self.assertTrue(ok_f, err_f)
        self.assertEqual(ref_v, {"radius"})
        for u in ("部", "N", "次", "m²/学员", "m²/床", "车位/百人"):
            self.assertTrue(is_valid_canonical_unit(u), u)

        # 4. Variable admission gate + sub-room non-hijack + batch_delete + suggested_merge
        self.assertFalse(is_valid_proposed_variable("over_scale", "严禁超规模超标准超投资建设", "", has_numeric=False))
        self.assertFalse(is_valid_proposed_variable("guard_personnel", "guard_personnel", "人", has_numeric=True))
        self.assertTrue(is_valid_proposed_variable("custom_area_m2", "专用实验室面积", "m²", has_numeric=True))

        with tempfile.TemporaryDirectory() as td:
            dbp = str(Path(td) / "t_1211.db")
            init_db(dbp)
            conn = get_conn(dbp)
            try:
                resv = VariableResolver(conn)
                # Sub-room area must resolve to garage_gfa_m2, NEVER hijack gfa_m2!
                v_gar, _ = resv.resolve_or_propose("car_garage_area_m2", name_zh="汽车库建筑面积", unit="m²")
                self.assertEqual(v_gar, "garage_gfa_m2")
                # Qualitative rule without numeric/unit stays anonymous and does NOT pollute DB
                _, mode_q = resv.resolve_or_propose("no_hall", name_zh="办公区域禁建会堂报告厅", unit="", has_numeric=False)
                self.assertEqual(mode_q, "anonymous")
                self.assertIsNone(conn.execute("SELECT id FROM variables WHERE id='no_hall'").fetchone())
                # Proposed variable gets suggested merge & batch delete skips system vars
                save_variable(conn, {"id": "prop_gfa_tmp", "name_zh": "总建筑面积测算值", "unit": "m²", "status": "proposed"}, actor="extractor_auto")
                vlist = list_variables(conn, status="proposed")["items"]
                hit_p = [x for x in vlist if x["id"] == "prop_gfa_tmp"][0]
                self.assertEqual(hit_p.get("suggested_merge_id"), "gfa_m2")
                bd = batch_delete_variables(conn, ["prop_gfa_tmp", "gfa_m2"])
                self.assertEqual(bd["deleted"], 1)
                self.assertEqual(bd["skipped_system"], ["gfa_m2"])

                # 5. Scope-aware conflict detection: adult vs child handrail is NOT a conflict!
                u_adult = {
                    "id": "ku-a", "unit_type": "constraint", "title": "成人扶手高度", "verify_status": "verified",
                    "condition": {"text": ""}, "payload": {"var": "railing_height_m", "op": "=", "value": 0.85, "unit": "m"},
                    "evidence": [{"quote": "上层扶手高度应为0.85m"}], "verify_notes": [],
                }
                u_child = {
                    "id": "ku-c", "unit_type": "constraint", "title": "儿童扶手高度", "verify_status": "verified",
                    "condition": {"text": ""}, "payload": {"var": "railing_height_m", "op": "=", "value": 0.65, "unit": "m"},
                    "evidence": [{"quote": "下层儿童扶手高度应为0.65m"}], "verify_notes": [],
                }
                detect_within_doc_conflicts([u_adult, u_child])
                self.assertEqual(u_adult["verify_status"], "verified")
                self.assertEqual(u_child["verify_status"], "verified")

                # 6. Batch review verified units
                conn.execute("INSERT INTO standards (id, name, code, code_norm, updated_at) VALUES ('std-b', '测试规范B', 'GB T-1', 'GBT1', '2026-12-11T00:00:00Z')")
                persist_knowledge_units(conn, "standard", "std-b", [u_adult, u_child])
                br = batch_review_knowledge_units(conn, {"doc_kind": "standard", "doc_id": "std-b", "action": "confirm", "only_verified": True})
                self.assertEqual(br["updated"], 2)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
