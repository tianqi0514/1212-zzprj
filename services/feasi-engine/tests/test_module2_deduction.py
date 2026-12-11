"""Unit & Gate tests for P1: Module 2 Deduction Workbench, Jiangtai Replay, Missing Propagation, Sensitivity, Replay & Medical 2nd-industry."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import db as db_mod
import server as server_mod
from project_engine import (
    create_project,
    diff_ledgers,
    export_decisions_jsonl,
    freeze_all_facts,
    get_facts_matrix,
    get_ledger,
    get_project,
    intake_project_file,
    publish_ledger,
    replay_decisions,
    resolve_project_check,
    toggle_fact_lock,
    trace_project_node,
    upsert_project_facts,
)


class TestModule2DeductionP1(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="feasi_p1_")
        self.db_path = str(Path(self.tmp.name) / "test.db")
        db_mod.init_db(self.db_path)
        self.conn = db_mod.get_conn(self.db_path)
        # Seed a mock Jiangtai archived report in history_reports for replay testing
        now = db_mod.utc_now()
        self.conn.execute(
            """
            INSERT INTO history_reports (
                id, name, file_path, file_sha256, industry, region, archived, space_type, space_id, owner_user, updated_at
            ) VALUES ('rep-jt', '朝阳区将台乡 1016-031 地块完全中学建设项目', '/tmp/jt.docx', 'sha256-jt-mock', '教育设施', '北京市', 1, 'project', 'proj-chaoyang', 'tianqi', ?)
            """,
            (now,),
        )
        self.conn.commit()

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_01_jiangtai_replay_exact_recalculation_and_8_discrepancies(self):
        t0 = time.time()
        res = create_project(
            self.conn,
            {
                "name": "将台乡完全中学·回放验证",
                "region": "北京",
                "industry": "教育设施",
                "sub_industry": "初级中学",
                "mode": "replay",
                "replay_report_id": "rep-jt",
            },
            actor="tianqi",
        )
        elapsed = time.time() - t0
        self.assertLess(elapsed, 0.5, f"Deterministic replay took too long: {elapsed:.3f}s")

        nodes = {n["node_key"]: n for n in res["nodes"]}
        # Check all 11 deterministic expectations
        self.assertEqual(nodes["service_population"]["value"], 88871)
        self.assertEqual(nodes["seat_demand"]["value"], 3733)
        self.assertEqual(nodes["required_classes"]["value"], 83)
        self.assertEqual(nodes["class_gap"]["value"], 74)
        self.assertEqual(nodes["total_students"]["value"], 1080)
        self.assertEqual(nodes["standard_gfa_m2"]["value"], 21447)
        self.assertAlmostEqual(nodes["standard_land_ha"]["value"], 3.31, places=2)
        self.assertAlmostEqual(nodes["actual_land_ha"]["value"], 2.40, places=2)
        self.assertAlmostEqual(nodes["above_gfa_limit_m2"]["value"], 19200.0, places=1)
        self.assertAlmostEqual(nodes["civil_defense_area_m2"]["value"], 1728.0, places=1)
        self.assertEqual(nodes["staff_count_est"]["value"], 92)
        self.assertEqual(nodes["parking_spaces_est"]["value"], 21)
        self.assertAlmostEqual(nodes["cooling_load_kw"]["value"], 2500.0, delta=30.0)
        self.assertAlmostEqual(nodes["heating_load_kw"]["value"], 1650.0, delta=25.0)

        # Verify all 8 original-report discrepancies + land shortage causal check surfaced
        titles_joined = "\n".join(c["title"] for c in res["checks"])
        for kw in ("21.2", "92.93", "1,080", "22,422.14", "92 人", "21 辆", "27,587", "1283", "标准核定建设用地超出规划实有用地"):
            self.assertIn(kw, titles_joined, f"Missing expected check keyword {kw} in:\n{titles_joined}")

        # Caliber check MUST refuse blind sync_value without explicit resolution note
        caliber_chk = next(c for c in res["checks"] if c["check_type"] == "caliber")
        with self.assertRaises(ValueError):
            resolve_project_check(self.conn, {"id": caliber_chk["id"], "action": "sync_value", "status": "resolved", "resolution": ""}, actor="tianqi")

        # Node trace works
        tr = trace_project_node(self.conn, res["project"]["id"], "seat_demand")
        self.assertTrue(tr["ok"])
        self.assertEqual(tr["node"]["value"], 3733)
        self.assertGreaterEqual(len(tr["inputs_trace"]), 2)

    def test_02_missing_propagation_and_data_request_ranking(self):
        p = create_project(
            self.conn,
            {
                "name": "奶西片区36班完全中学",
                "region": "北京",
                "industry": "教育设施",
                "sub_industry": "完全中学",
                "initial_facts": {
                    "class_count": 36,
                    "students_per_class": 50,
                    "land_area_m2": 32000,
                    "far": 0.9,
                    "above_ground_area_m2": 28000,
                    "households": None,
                    "teaching_building_floors": None,
                },
            },
            actor="tianqi",
        )
        nodes = {n["node_key"]: n for n in p["nodes"]}
        # Missing households must propagate MISSING (NEVER 0!) to service_population, seat_demand, required_classes, class_gap
        for nk in ("service_population", "seat_demand", "required_classes", "class_gap"):
            self.assertEqual(nodes[nk]["status"], "MISSING")
            self.assertIsNone(nodes[nk]["value"])
            self.assertIn("households", nodes[nk]["missing_deps"])

        # Confirmed branch still calculates cleanly
        self.assertEqual(nodes["total_students"]["value"], 1800)
        self.assertAlmostEqual(nodes["area_per_student_m2"]["value"], 15.56, places=2)

        # Data request ranks households & teaching_building_floors cleanly
        dr_keys = [d["fact_key"] for d in p["data_request"]]
        self.assertIn("households", dr_keys)
        self.assertIn("teaching_building_floors", dr_keys)

    def test_03_sensitivity_ledger_diff_decision_replay_matrix_and_intake(self):
        p = create_project(
            self.conn,
            {
                "name": "敏感性与底账测试项目",
                "initial_facts": {
                    "class_count": 36,
                    "students_per_class": 50,
                    "land_area_m2": 32000,
                    "far": 0.9,
                    "above_ground_area_m2": 28000,
                    "total_gfa_m2": 34000,
                    "unit_construction_cost": 5500,
                    "households": 40000,
                    "existing_classes": 12,
                },
            },
            actor="tianqi",
        )
        pid = p["project"]["id"]
        self.assertGreaterEqual(len(p["sensitivity"]), 3)
        self.assertLessEqual(len(p["sensitivity"]), 5)

        # Tabular Review Matrix & cell locking
        mat = get_facts_matrix(self.conn, pid)
        self.assertTrue(mat["ok"])
        self.assertGreaterEqual(len(mat["columns"]), 5)
        lk = toggle_fact_lock(self.conn, pid, "class_count", True, actor="tianqi")
        self.assertTrue(lk["locked"])
        fr = freeze_all_facts(self.conn, pid, actor="tianqi")
        self.assertGreaterEqual(fr["frozen_count"], 5)

        # Publish v1
        l1 = publish_ledger(self.conn, pid, note="初始底账v1", actor="tianqi")
        self.assertEqual(l1["ledger"]["version"], 1)
        sha1 = l1["ledger"]["ledger_sha256"]
        self.assertEqual(len(sha1), 64)

        # Update class_count 36 -> 48 & publish v2
        up = upsert_project_facts(
            self.conn,
            {"project_id": pid, "facts": [{"fact_key": "class_count", "value": 48}], "reason": "规划局扩至48班"},
            actor="tianqi",
        )
        self.assertIsNotNone(up["decision"])
        l2 = publish_ledger(self.conn, pid, note="扩至48班底账v2", actor="tianqi")
        self.assertEqual(l2["ledger"]["version"], 2)
        self.assertNotEqual(sha1, l2["ledger"]["ledger_sha256"])

        # Ledger diff catches class_count 36->48 and total_students 1800->2400
        df = diff_ledgers(self.conn, pid, 1, 2)
        self.assertTrue(any(d["key"] == "class_count" and d["old"] == 36 and d["new"] == 48 for d in df["fact_diffs"]))
        self.assertTrue(any(d["key"] == "total_students" and d["old"] == 1800 and d["new"] == 2400 for d in df["node_diffs"]))

        # Replay decisions back to D-001 restores 36 classes / 1800 students in memory without mutating DB!
        rep = replay_decisions(self.conn, pid, "D-001")
        self.assertEqual(rep["facts"]["class_count"]["value"], 36)
        self.assertEqual(rep["nodes"]["total_students"]["value"], 1800)
        # DB still has 48!
        self.assertEqual(get_project(self.conn, pid)["project"]["current_ledger_version"], 2)

        # JSONL decision export
        exp = export_decisions_jsonl(self.conn, pid)
        self.assertGreaterEqual(exp["count"], 3)

        # Client file intake extracts proposed candidates & flags conflict against confirmed class_count=48
        sample_txt = Path(self.tmp.name) / "规划条件书.txt"
        sample_txt.write_text("规划办学规模36个教学班，教学楼拟建6层，总用地面积3.2万平方米。", "utf-8")
        intake = intake_project_file(self.conn, pid, str(sample_txt), actor="tianqi")
        self.assertTrue(intake["ok"])
        by_k = {c["fact_key"]: c for c in intake["candidates"]}
        self.assertIn("class_count", by_k)
        self.assertTrue(by_k["class_count"]["conflict"])
        self.assertEqual(by_k["teaching_building_floors"]["value"], 6)

    def test_04_second_industry_medical_pack_zero_core_change_and_rbac(self):
        p = create_project(
            self.conn,
            {
                "name": "某市综合医院新建工程（500床）",
                "region": "全国",
                "industry": "医疗卫生",
                "sub_industry": "综合医院",
                "pack_id": "pack-medical-demo",
                "initial_facts": {
                    "bed_count": 500,
                    "land_area_m2": 45000,
                    "far": 1.1,
                    "unit_construction_cost": 9000,
                },
            },
            actor="tianqi",
        )
        nodes = {n["node_key"]: n for n in p["nodes"]}
        self.assertEqual(nodes["outpatient_daily"]["value"], 1500)
        self.assertEqual(nodes["standard_gfa_m2"]["value"], 55000)
        self.assertAlmostEqual(nodes["standard_land_ha"]["value"], 5.60, places=2)
        self.assertAlmostEqual(nodes["actual_land_ha"]["value"], 4.50, places=2)
        self.assertEqual(nodes["medical_staff_est"]["value"], 750)
        self.assertAlmostEqual(nodes["construction_cost_wan"]["value"], 49500.0, places=1)
        # Land shortage + GFA over FAR limit both caught generically!
        chk_titles = " ".join(c["title"] for c in p["checks"])
        self.assertIn("综合医院标准用地超出规划实有用地", chk_titles)
        self.assertIn("综合医院标准建面突破规划容积率地上上限", chk_titles)

        ldg = publish_ledger(self.conn, p["project"]["id"], actor="tianqi")
        self.assertEqual(ldg["ledger"]["version"], 1)

        # RBAC check: actor lacking module.deduct gets PermissionError (403)
        old_db = server_mod.DEFAULT_DB_PATH
        try:
            server_mod.DEFAULT_DB_PATH = self.db_path
            with self.assertRaises(PermissionError):
                server_mod.handle_api(
                    "/v1/projects/list",
                    {"_actor": {"username": "viewer1", "is_admin": False, "permissions": {"module.deduct": False}}},
                )
        finally:
            server_mod.DEFAULT_DB_PATH = old_db


if __name__ == "__main__":
    unittest.main()
