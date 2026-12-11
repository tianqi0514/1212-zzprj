"""
P2 Module 3 Writing Harness Full-Lifecycle Unit Tests (`test_module3_writing.py`, 100% Mock LLM, 0 external tokens):
- Context assembly <= 28K & byte-identical prefix_sha256 across sections
- Ledger-freeze precondition, 3-Wave ordering gate, FULL open_blanks==0 hard block
- Self-healing state machine: R1-R2 deepseek_flash -> R3 deepseek_v4_pro -> escalation_md
- Zero-history mandatory blind re-derivation (`blind_match=0` conflict flagging)
- In-memory metamorphic testing (`4层 -> 6层`: 4.3.2 changes, 5.3.25 stays stable)
- 20 review_cases regression + expert_edit_rate north-star metric
- Diff-Audit LOOP (`class_count: 36->48` 0-LLM table/unlocked refresh + human lock PatchSuggestion + `tech.hvac_scheme` dirtying)
- BudgetExceededError token guard & server.py `module.write` RBAC 403 enforcement
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import server
from context_assembler import assemble_section_context
from db import get_conn, init_db, utc_now
from model_router import BudgetExceededError, check_token_budget
from project_engine import create_project, get_ledger, publish_ledger, upsert_project_facts
from std_search import normalize_std_code
from writing_harness import (
    build_review_brief,
    generate_section,
    init_section_skeleton,
    list_project_sections,
    resolve_patch,
    run_blind_rederive,
    run_change_loop,
    run_metamorphic_tests,
    run_review_cases,
    run_wave_pipeline_sync,
    save_block_human,
    toggle_block_lock,
)
from xref_engine import get_impacted_targets


def _seed_clause(conn, std_code: str, clause_no: str, body: str, is_mand: int = 1):
    cnorm = normalize_std_code(std_code)
    conn.execute(
        """
        INSERT OR REPLACE INTO std_clauses (
            id, doc_id, standard_code, standard_code_norm, standard_name, clause_no, heading_path,
            body_text, commentary_text, table_json, page_start, page_end, modality,
            is_mandatory_official, mandatory_source, formal_citation_status,
            specialty_tags_json, precedence_rank, status, superseded_by, source_hash, updated_at
        ) VALUES (?, 'std-edu-1', ?, ?, '中小学校设计规范', ?, '4 建筑', ?, '保障学生疏散安全', '[]', 17, 17, 'mandatory', ?, 'official_table',
                  'CANDIDATE_REQUIRES_HUMAN_VERIFICATION', '["建筑","总图"]', 60, 'active', '', 'h1', ?)
        """,
        (f"{cnorm}#{clause_no}", std_code, cnorm, clause_no, body, is_mand, utc_now()),
    )
    conn.commit()


class TestModule3WritingHarness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test_m3.db")
        init_db(self.db_path)
        self.conn = get_conn(self.db_path)
        _seed_clause(self.conn, "GB 50099-2011", "4.3.2", "各类小学的主要教学用房不应设在四层以上，各类中学的主要教学用房不应设在五层以上。")
        _seed_clause(self.conn, "GB 50099-2011", "5.3.25", "综合实验室应采用大空间开敞式布局，其最小使用面积不应小于100m²。")
        _seed_clause(self.conn, "GB 50099-2011", "4.2.3", "中小学校用地面积应按国家现行有关学校建设标准确定，建筑容积率应符合控制要求。")
        _seed_clause(self.conn, "建标109-2008", "第十条", "中小学校建设规模应根据服务半径内适龄人口分布及发展趋势综合确定。")
        _seed_clause(self.conn, "建标109-2008", "第十三条", "中小学校建设用地应满足教学、运动场地和绿化等基本功能需求。")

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
                {"fact_key": "class_count", "value": 36, "status": "CONFIRMED"},
                {"fact_key": "students_per_class", "value": 50, "status": "CONFIRMED"},
                {"fact_key": "land_area_m2", "value": 32000, "status": "CONFIRMED"},
                {"fact_key": "far", "value": 0.9, "status": "CONFIRMED"},
                {"fact_key": "above_ground_area_m2", "value": 28000, "status": "CONFIRMED"},
                {"fact_key": "unit_construction_cost", "value": 5500, "status": "CONFIRMED"},
                {"fact_key": "teaching_building_floors", "value": None, "status": "MISSING"},
                {"fact_key": "tech.structure_system", "value": "钢筋混凝土框架结构", "status": "CONFIRMED"},
                {"fact_key": "tech.hvac_scheme", "value": "空气源热泵+分体多联机", "status": "CONFIRMED"},
                {"fact_key": "tech.green_building_star", "value": "二星级", "status": "CONFIRMED"},
            ],
        }, actor="tianqi")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _mock_clean_draft(self, *, stage, role, model_id, system_prompt, user_prompt):
        usr_p = user_prompt
        if stage == "blind_rederive_mandatory":
            if "4.3.2" in usr_p and ("6 层" in usr_p or "6.0 层" in usr_p or "teaching_building_floors=6" in usr_p or ": 6 " in usr_p):
                return {"result": "不符合", "reason": "中学主要教学用房6层超出GB 50099-2011#4.3.2规定的五层上限"}
            if "MISSING" in usr_p:
                return {"result": "资料不足", "reason": "缺少层数事实"}
            return {"result": "符合", "reason": "满足标准限值要求"}
        if stage == "section_screen_r2_p5":
            return {"issues": [], "pass": True}
        if stage == "surgical_patch":
            return {"markdown_tpl": "【修补建议】本项目采用 {{ tech.hvac_scheme }} 方案，按 {{ facts.class_count }} 班（{{ computed.total_students }} 人）配置。", "summary": "同步最新方案与规模"}
        if "## 本次写作任务：sec.05.2.6" in usr_p:
            return {
                "claim_outline": ["冷热源系统方案"],
                "blocks": [
                    {
                        "id": "blk_sec_05_2_6_01",
                        "block_type": "paragraph",
                        "markdown_tpl": "本工程空调冷热源采用 {{ tech.hvac_scheme }}，服务 {{ facts.class_count }} 班教学楼。",
                    }
                ],
            }
        if "## 本次写作任务：sec.05.2.3" in usr_p:
            return {
                "claim_outline": ["教学楼规模与指标说明", "教学楼层数缺失留白", "综合实验室合规性"],
                "blocks": [
                    {
                        "id": "blk_sec_05_2_3_01",
                        "block_type": "paragraph",
                        "markdown_tpl": '本项目拟建 {{ facts.class_count }} 班完全中学，在校生 {{ computed.total_students }} 人，地上建筑面积 {{ facts.above_ground_area_m2 }} ㎡，绿建目标为 {{ tech.green_building_star }}。依据[^std:GB 50099-2011#5.3.25 "综合实验室应采用大空间开敞式布局，其最小使用面积不应小于100m²"]合理布置实验室。\n<!-- verdict: std=GB 50099-2011#5.3.25; result=符合; deps=facts.class_count -->',
                    },
                    {
                        "id": "blk_sec_05_2_3_02",
                        "block_type": "blank",
                        "slot_key": "teaching_building_floors",
                        "markdown_tpl": '〔待补充：教学楼层数，资料不足暂留白〕\n<!-- verdict: std=GB 50099-2011#4.3.2; result=资料不足; deps=facts.teaching_building_floors -->',
                    },
                ],
            }
        return {
            "claim_outline": ["规模指标核验", "合规结论"],
            "blocks": [
                {
                    "id": "blk_auto_01",
                    "block_type": "paragraph",
                    "markdown_tpl": '本项目规划办学规模为 {{ facts.class_count }} 班，总学位 {{ computed.total_students }} 人，用地面积 {{ facts.land_area_m2 }} ㎡，依据[^std:建标109-2008#第十条 "中小学校建设规模应根据服务半径内适龄人口分布及发展趋势综合确定"]统筹建设。\n<!-- verdict: std=建标109-2008#第十条; result=符合; deps=facts.class_count -->',
                },
                {
                    "id": "blk_auto_tbl",
                    "block_type": "table",
                    "slot_key": "tech_econ_summary",
                    "markdown_tpl": "<!-- include: tech_econ_summary -->",
                },
            ],
        }

    def test_preconditions_wave_gate_and_full_blank_gate(self):
        # 1. Un-published ledger MUST reject writing
        with self.assertRaises(ValueError) as ctx:
            generate_section(self.conn, self.project_id, "sec.03", maturity="CORE", mock_fn=self._mock_clean_draft)
        self.assertIn("底账", str(ctx.exception))

        # Publish ledger v1
        publish_ledger(self.conn, self.project_id, note="v1", actor="tianqi")

        # 2. Wave 2 MUST be blocked before Wave 1 passes
        with self.assertRaises(ValueError) as ctx2:
            run_wave_pipeline_sync(self.conn, self.project_id, waves=[2], target_sections=["sec.07"], mock_fn=self._mock_clean_draft)
        self.assertIn("波次依赖门禁拦截", str(ctx2.exception))

        # 3. FULL mode MUST be blocked when teaching_building_floors is MISSING
        with self.assertRaises(ValueError) as ctx3:
            generate_section(self.conn, self.project_id, "sec.05.2.3", maturity="FULL", mock_fn=self._mock_clean_draft)
        self.assertIn("完整终稿（FULL）", str(ctx3.exception))
        self.assertIn("teaching_building_floors", str(ctx3.exception))

    def test_context_prefix_cache_and_28k_budget(self):
        publish_ledger(self.conn, self.project_id, note="v1", actor="tianqi")
        proj = dict(self.conn.execute("SELECT * FROM projects WHERE id=?", (self.project_id,)).fetchone())
        ledger = get_ledger(self.conn, self.project_id)["ledger"]

        hashes = set()
        for csec in ["sec.03", "sec.05.2.2", "sec.05.2.3", "sec.05.2.6", "sec.07", "sec.09", "sec.01", "sec.10"]:
            ctx = assemble_section_context(self.conn, proj, ledger, csec, maturity="CORE")
            self.assertLessEqual(ctx["token_estimate"], 28000)
            hashes.add(ctx["prefix_sha256"])
        # All 8 sections share byte-identical prefix_sha256 (Slot 1 charter + Slot 2 frozen ledger)!
        self.assertEqual(len(hashes), 1)

    def test_r1_r2_flash_to_r3_pro_and_escalation_exit(self):
        publish_ledger(self.conn, self.project_id, note="v1", actor="tianqi")
        stages_seen = []

        def _always_bad_mock(*, stage, role, model_id, system_prompt, user_prompt):
            stages_seen.append((stage, model_id))
            # Intentionally return hardcoded number + fabricated quote to fail V1/V2 every round
            return {
                "claim_outline": ["坏草稿"],
                "blocks": [{"id": "blk_bad_01", "block_type": "paragraph", "markdown_tpl": '本项目拟建36班完全中学，总建面两万八千㎡，依据[^std:GB 50099-2011#4.3.2 "完全编造的一段假标准摘录"]设计。'}],
            }

        res = generate_section(self.conn, self.project_id, "sec.03", maturity="CORE", mock_fn=_always_bad_mock)
        # Verify routing: Draft (flash) -> R1 (flash) -> R2 (flash) -> R3 escalate (deepseek-v4-pro)
        self.assertEqual([s[0] for s in stages_seen], ["chapter_drafting", "verify_self_heal_r1", "verify_self_heal_r2", "verify_self_heal_r3"])
        self.assertEqual(stages_seen[0][1], "deepseek-flash")
        self.assertEqual(stages_seen[1][1], "deepseek-flash")
        self.assertEqual(stages_seen[2][1], "deepseek-flash")
        self.assertEqual(stages_seen[3][1], "deepseek-v4-pro")
        # Graceful escalation exit!
        self.assertEqual(res["section"]["status"], "escalated")
        self.assertIn("硬门禁自愈升级单", res["section"]["escalation_md"])

    def test_blind_rederive_metamorphic_and_change_loop(self):
        publish_ledger(self.conn, self.project_id, note="v1", actor="tianqi")
        # Generate sec.03, sec.05.2.3, sec.05.2.6 in Wave 1
        wres = run_wave_pipeline_sync(
            self.conn, self.project_id, waves=[1],
            target_sections=["sec.03", "sec.05.2.3", "sec.05.2.6"],
            maturity="CORE", mock_fn=self._mock_clean_draft,
        )
        self.assertIn(1, wres["completed_waves"])

        # Confirm 0 exemplar leaks across all blocks
        all_blks = [dict(r) for r in self.conn.execute("SELECT * FROM section_blocks WHERE project_id=?", (self.project_id,)).fetchall()]
        full_txt = "\n".join(b["rendered_text"] for b in all_blks)
        for bad in ("将台乡", "朝阳外国语", "朝阳实验小学"):
            self.assertNotIn(bad, full_txt)
        self.assertIn("1800", full_txt)  # 36 * 50 = 1800

        # ---- AT-C4: Blind re-derivation catches false "符合" on 6 floors ----
        upsert_project_facts(self.conn, {
            "project_id": self.project_id,
            "facts": [{"fact_key": "teaching_building_floors", "value": 6, "status": "CONFIRMED"}],
        }, actor="tianqi")
        sec523 = self.conn.execute("SELECT id FROM project_sections WHERE project_id=? AND canonical_section='sec.05.2.3'", (self.project_id,)).fetchone()["id"]
        # Inject an intentionally wrong draft verdict "符合" for 4.3.2
        self.conn.execute(
            "UPDATE section_verdicts SET result='符合' WHERE project_id=? AND section_id=? AND clause_no='4.3.2'",
            (self.project_id, sec523),
        )
        self.conn.commit()
        blind = run_blind_rederive(self.conn, self.project_id, section_id=sec523, mock_fn=self._mock_clean_draft)
        self.assertGreaterEqual(blind["conflict_count"], 1)
        brief = build_review_brief(self.conn, self.project_id)
        self.assertGreaterEqual(len(brief["tier1_blind_conflicts"]), 1)

        # ---- Metamorphic testing (4层 -> 6层) ----
        meta_res = run_metamorphic_tests(self.conn, self.project_id, mock_fn=self._mock_clean_draft)
        self.assertEqual(meta_res["passed"], meta_res["total"])
        self.assertTrue(meta_res["cases"][0]["clause_change"]["changed"])
        self.assertTrue(meta_res["cases"][0]["clause_stable"]["stable"])

        # ---- AT-C5: Human lock + Diff-Audit LOOP (36 -> 48) + tech.hvac_scheme dirtying ----
        blk_523_01 = self.conn.execute("SELECT * FROM section_blocks WHERE id='blk_sec_05_2_3_01'").fetchone()
        self.assertIsNotNone(blk_523_01)
        toggle_block_lock(self.conn, "blk_sec_05_2_3_01", True, actor="tianqi")
        locked_before = dict(self.conn.execute("SELECT * FROM section_blocks WHERE id='blk_sec_05_2_3_01'").fetchone())["rendered_text"]

        loop1 = run_change_loop(self.conn, {
            "project_id": self.project_id,
            "facts": [{"fact_key": "class_count", "value": 48, "status": "CONFIRMED"}],
            "reason": "客户扩班 36->48",
        }, actor="tianqi", mock_fn=self._mock_clean_draft)
        # 1) Unlocked sec.03 block & table refreshed with 0 LLM -> 0 residual "1800", now "2400"!
        s03_blks = [dict(r) for r in self.conn.execute(
            "SELECT * FROM section_blocks WHERE project_id=? AND locked=0", (self.project_id,)
        ).fetchall()]
        s03_txt = "\n".join(b["rendered_text"] for b in s03_blks)
        self.assertNotIn("1800", s03_txt)
        self.assertIn("2400", s03_txt)
        # 2) Locked block NOT overwritten; PatchSuggestion generated!
        locked_after = dict(self.conn.execute("SELECT * FROM section_blocks WHERE id='blk_sec_05_2_3_01'").fetchone())["rendered_text"]
        self.assertEqual(locked_before, locked_after)
        self.assertTrue(any(p["block_id"] == "blk_sec_05_2_3_01" for p in loop1["patches_created"]))

        # Accept patch & verify north-star expert_edit_rate updated
        pid_patch = [p["id"] for p in loop1["patches_created"] if p["block_id"] == "blk_sec_05_2_3_01"][0]
        racc = resolve_patch(self.conn, pid_patch, "accept", actor="tianqi")
        self.assertEqual(racc["status"], "accepted")
        sec523_row = dict(self.conn.execute("SELECT * FROM project_sections WHERE id=?", (sec523,)).fetchone())
        self.assertIsNotNone(sec523_row["expert_edit_rate"])

        # 3) Non-numeric tech.hvac_scheme mutation flags sec.05.2.6 via xref_index!
        imp_hvac = get_impacted_targets(self.conn, self.project_id, ["facts.tech.hvac_scheme"])
        self.assertTrue(any(b["canonical_section"] == "sec.05.2.6" for b in imp_hvac["affected_blocks"]))
        loop_hvac = run_change_loop(self.conn, {
            "project_id": self.project_id,
            "facts": [{"fact_key": "tech.hvac_scheme", "value": "地源热泵复合系统", "status": "CONFIRMED"}],
        }, actor="tianqi", mock_fn=self._mock_clean_draft)
        self.assertTrue(any(p["block_id"] == "blk_sec_05_2_6_01" for p in loop_hvac["patches_created"]))

        # ---- 20 review_cases seeded & deterministic regression on generated sections ----
        total_seeded = self.conn.execute("SELECT COUNT(*) FROM review_cases").fetchone()[0]
        self.assertGreaterEqual(total_seeded, 20)
        rc_res = run_review_cases(self.conn, self.project_id, run_llm_judge=False)
        self.assertGreaterEqual(rc_res["total"], 5)

    def test_budget_guard_and_rbac_403(self):
        # Insert 450K deepseek-v4-pro tokens into llm_usage_logs -> MUST raise BudgetExceededError!
        self.conn.execute(
            "INSERT INTO llm_usage_logs (id, project_id, module, stage, model_ref, model_id, prompt_tokens, completion_tokens, total_tokens, latency_ms, ok, created_at) VALUES ('u1', ?, 'writing', 'blind', 'deepseek_v4_pro', 'deepseek-v4-pro', 300000, 150000, 450000, 100, 1, ?)",
            (self.project_id, utc_now()),
        )
        self.conn.commit()
        with self.assertRaises(BudgetExceededError):
            check_token_budget(self.conn, {"model_id": "deepseek-v4-pro", "provider_type": "cloud"})

        # RBAC: actor missing `module.write` gets PermissionError (HTTP 403)
        with mock.patch.object(server, "DEFAULT_DB_PATH", self.db_path):
            no_write_actor = {"username": "guest", "is_admin": False, "permissions": ["module.deduct"]}
            with self.assertRaises(PermissionError):
                server.handle_api("/v1/writing/sections/list", {"project_id": self.project_id, "_actor": no_write_actor})


if __name__ == "__main__":
    unittest.main()
