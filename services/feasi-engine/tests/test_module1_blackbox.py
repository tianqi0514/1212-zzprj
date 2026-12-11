"""
Independent Black-Box HTTP Acceptance Test Suite for Module 1
(Stop-the-Bleeding, Ledger Structure, Derivation Rules & 4-Category Linter).

Strictly isolated:
- Runs an ephemeral server.py subprocess backed by tempfile.TemporaryDirectory
  (FEASI_ARCHIVE_DB, FEASI_WORKSPACE_ROOT, ephemeral FEASI_ENGINE_PORT).
- Never touches /data/tianqi-1209-写作/workspace/archive.db or 127.0.0.1:18760.
- Uses use_ai=False / run_ai=False (zero DeepSeek API calls).
"""

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ENGINE_DIR = Path("/data/tianqi-1209-写作/services/feasi-engine")
BACKUP_ROOT = Path("/data/tianqi-1209-写作/client-assets-backup")
JIANGTAI_SRC = (
    BACKUP_ROOT
    / "学校类-可研"
    / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx"
)
STD_304_FILES = [
    BACKUP_ROOT / "可研标准规范依据" / "01编制通用基础" / "1.政府投资项目可行性研究报告编写通用大纲.pdf",
    BACKUP_ROOT / "可研标准规范依据" / "01编制通用基础" / "2.企业投资项目可行性研究报告编写参考大纲.pdf",
    BACKUP_ROOT / "可研标准规范依据" / "01编制通用基础" / "3.关于投资项目可行性研究报告编写大纲的说明.pdf",
]
STD_JGJ450_FILES = [
    BACKUP_ROOT / "可研标准规范依据" / "06行业工艺专项建筑标准" / "06养老服务设施" / "2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2018年原标准.pdf",
    BACKUP_ROOT / "可研标准规范依据" / "06行业工艺专项建筑标准" / "06养老服务设施" / "2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2026年局部修订（JGJ／T 450—2018）.pdf",
]


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(base_url: str, path: str, payload=None, method: str = "POST", timeout: int = 120):
    url = f"{base_url}{path}"
    data = None if method == "GET" else json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"} if method != "GET" else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return e.code, body


class _IsolatedEngineServer:
    def __init__(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_m1_bb_")
        self.root = Path(self.tmpdir.name)
        self.ws = self.root / "workspace"
        (self.ws / "standards").mkdir(parents=True, exist_ok=True)
        (self.ws / "uploads").mkdir(parents=True, exist_ok=True)
        self.db_path = self.ws / "archive.db"
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc = None

    def start(self):
        env = os.environ.copy()
        env["FEASI_ENGINE_PORT"] = str(self.port)
        env["FEASI_ARCHIVE_DB"] = str(self.db_path)
        env["FEASI_WORKSPACE_ROOT"] = str(self.ws)
        env.setdefault("DSH_HOME", "/data/tianqi-1209-写作/dsh-home")
        self.proc = subprocess.Popen(
            [sys.executable, str(ENGINE_DIR / "server.py")],
            cwd=str(ENGINE_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + 25
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate()
                raise RuntimeError(f"Isolated server exited prematurely:\n{out}\n{err}")
            try:
                code, data = _http_json(self.base_url, "/health", method="GET", timeout=3)
                if code == 200 and data.get("ok"):
                    return
            except Exception:
                time.sleep(0.25)
        raise TimeoutError("Isolated server failed to become healthy within 25s")

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.tmpdir.cleanup()


@unittest.skipUnless(
    JIANGTAI_SRC.exists() and all(p.exists() for p in STD_304_FILES + STD_JGJ450_FILES),
    "Required real fixture files missing under client-assets-backup",
)
class TestModule1BlackBoxAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = _IsolatedEngineServer()
        cls.srv.start()
        cls.base = cls.srv.base_url

        # Copy Jiangtaixiang .docx into isolated workspace
        cls.jt_copy = cls.srv.ws / "uploads" / JIANGTAI_SRC.name
        shutil.copy2(JIANGTAI_SRC, cls.jt_copy)

        # Copy same-code standards into isolated workspace (preserving directory structure)
        cls.std_304_copies = []
        for src in STD_304_FILES:
            dst = cls.srv.ws / "standards" / "01编制通用基础" / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            cls.std_304_copies.append(dst)

        cls.std_jgj_copies = []
        for src in STD_JGJ450_FILES:
            dst = cls.srv.ws / "standards" / "06行业工艺专项建筑标准" / "06养老服务设施" / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            cls.std_jgj_copies.append(dst)

        # Ingest Jiangtaixiang report with use_ai=False
        code, rep_res = _http_json(
            cls.base,
            "/v1/archive/reports/ingest-files",
            {"file_paths": [str(cls.jt_copy)], "use_ai": False, "async": False},
            timeout=180,
        )
        if code != 200 or not rep_res.get("ok"):
            raise RuntimeError(f"Failed to ingest Jiangtaixiang report: HTTP {code} {rep_res}")
        cls.report_id = rep_res["results"][0]["report_id"]

        # Ingest same-code standards with run_ai=False
        code, std_res = _http_json(
            cls.base,
            "/v1/archive/standards/ingest-files",
            {
                "file_paths": [str(p) for p in (cls.std_304_copies + cls.std_jgj_copies)],
                "run_ai": False,
                "async": False,
            },
            timeout=120,
        )
        if code != 200 or not std_res.get("ok"):
            raise RuntimeError(f"Failed to ingest standards: HTTP {code} {std_res}")
        cls.std_ingest_res = std_res

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()

    def _post(self, path: str, payload=None, expected_code: int = 200):
        code, data = _http_json(self.base, path, payload or {}, method="POST")
        if expected_code is not None:
            self.assertEqual(code, expected_code, f"{path} expected HTTP {expected_code}, got {code}: {data}")
        return code, data

    # ------------------------------------------------------------------
    # R1: Stop-the-Bleeding
    # ------------------------------------------------------------------

    def test_01_r1_unconfirmed_defaults_and_confirm_endpoints(self):
        _, detail = self._post("/v1/archive/reports/detail", {"id": self.report_id})
        blocks = detail.get("reusable_blocks") or []
        chunks = detail.get("reference_chunks") or []
        self.assertGreater(len(blocks), 0, "Expected reusable_blocks on report ingest")
        self.assertGreater(len(chunks), 0, "Expected reference_chunks on report ingest")

        # Freshly ingested reusable_blocks and reference_chunks MUST default to confirmed=False
        self.assertTrue(all(not b.get("confirmed") for b in blocks), "reusable_blocks must default to confirmed=0")
        self.assertTrue(all(not c.get("confirmed") for c in chunks), "reference_chunks must default to confirmed=0")
        self.assertFalse(detail.get("archived"), "report must default to archived=False")

        # Default benchmarks/list and reference/search MUST exclude unarchived/unconfirmed items
        _, bm_default = self._post("/v1/archive/benchmarks/list", {})
        self.assertEqual(
            [x for x in bm_default.get("items", []) if x["id"] == self.report_id],
            [],
            "Default benchmarks/list must exclude unarchived reports",
        )
        _, bm_admin = self._post("/v1/archive/benchmarks/list", {"only_archived": False})
        self.assertEqual(
            len([x for x in bm_admin.get("items", []) if x["id"] == self.report_id]),
            1,
            "benchmarks/list with only_archived=false must include unarchived report",
        )

        target_chunk = next((c for c in chunks if c.get("canonical_section") == "sec.05.2.5"), chunks[0])
        _, ref_default = self._post(
            "/v1/archive/reference/search",
            {"query": target_chunk["title"] or "给排水", "canonical_section": target_chunk["canonical_section"]},
        )
        self.assertEqual(
            [x for x in ref_default.get("items", []) if x["id"] == target_chunk["id"]],
            [],
            "Default reference/search must exclude unconfirmed chunks",
        )
        _, ref_admin = self._post(
            "/v1/archive/reference/search",
            {
                "query": target_chunk["title"] or "给排水",
                "canonical_section": target_chunk["canonical_section"],
                "only_confirmed": False,
                "only_archived": False,
            },
        )
        self.assertTrue(
            any(x["id"] == target_chunk["id"] for x in ref_admin.get("items", [])),
            "reference/search with only_confirmed=false, only_archived=false must return unconfirmed chunk",
        )

        # Archiving report WITHOUT confirm_chunks=True must NOT auto-confirm chunks
        _, conf_rep = self._post("/v1/archive/reports/confirm", {"id": self.report_id, "archived": True})
        self.assertTrue(conf_rep.get("archived"))
        _, detail_after_arch = self._post("/v1/archive/reports/detail", {"id": self.report_id})
        self.assertTrue(detail_after_arch.get("archived"))
        self.assertTrue(
            all(not c.get("confirmed") for c in detail_after_arch.get("reference_chunks", [])),
            "reports/confirm without confirm_chunks=True must NOT auto-confirm chunks",
        )

        # Now benchmarks/list default includes the archived report
        _, bm_after_arch = self._post("/v1/archive/benchmarks/list", {})
        self.assertEqual(len([x for x in bm_after_arch.get("items", []) if x["id"] == self.report_id]), 1)

        # Still excluded from reference/search default until chunk itself is confirmed
        _, ref_still_excluded = self._post(
            "/v1/archive/reference/search",
            {"query": target_chunk["title"] or "给排水", "canonical_section": target_chunk["canonical_section"], "only_archived": True},
        )
        self.assertEqual([x for x in ref_still_excluded.get("items", []) if x["id"] == target_chunk["id"]], [])

        # Per-chunk confirm endpoint
        _, c_res = self._post("/v1/archive/reports/confirm-chunk", {"chunk_id": target_chunk["id"], "confirmed": True})
        self.assertTrue((c_res.get("chunk") or c_res).get("confirmed"))

        _, ref_after_confirm = self._post(
            "/v1/archive/reference/search",
            {"query": target_chunk["title"] or "给排水", "canonical_section": target_chunk["canonical_section"], "only_archived": True},
        )
        self.assertTrue(any(x["id"] == target_chunk["id"] for x in ref_after_confirm.get("items", [])))

        # Batch chunk confirm & unconfirm
        other_chunks = [c["id"] for c in chunks if c["id"] != target_chunk["id"]][:2]
        if other_chunks:
            self._post(
                "/v1/archive/reports/confirm-chunks-batch",
                {"report_id": self.report_id, "chunk_ids": other_chunks, "confirmed": True},
            )
            _, d2 = self._post("/v1/archive/reports/detail", {"id": self.report_id})
            by_cid = {c["id"]: c for c in d2["reference_chunks"]}
            for ocid in other_chunks:
                self.assertTrue(by_cid[ocid]["confirmed"])

        # Per-block confirm endpoint
        blk = blocks[0]
        _, b_res = self._post("/v1/archive/reports/confirm-block", {"block_id": blk["id"], "confirmed": True})
        self.assertTrue((b_res.get("block") or b_res).get("confirmed"))

        # Standard params confirmation & default only_confirmed=True gating
        _, std_list = self._post("/v1/archive/standards/list", {})
        sid = std_list["items"][0]["id"]
        _, up1 = self._post(
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": sid,
                "param_key": "黑盒测试未确认参数A",
                "param_val": "99.9",
                "confirmed": False,
            },
        )
        _, up2 = self._post(
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": sid,
                "param_key": "黑盒测试未确认参数B",
                "param_val": "88.8",
                "confirmed": False,
            },
        )
        p1_id = up1["param"]["id"]
        p2_id = up2["param"]["id"]

        _, psearch_default = self._post("/v1/archive/standards/params/search", {"q": "黑盒测试未确认参数"})
        default_pids = {p["id"] for it in psearch_default.get("items", []) for p in it.get("params", [])}
        self.assertNotIn(p1_id, default_pids, "Default params/search must exclude unconfirmed param A")
        self.assertNotIn(p2_id, default_pids, "Default params/search must exclude unconfirmed param B")

        _, psearch_admin = self._post(
            "/v1/archive/standards/params/search",
            {"q": "黑盒测试未确认参数", "only_confirmed": False},
        )
        admin_pids = {p["id"] for it in psearch_admin.get("items", []) for p in it.get("params", [])}
        self.assertTrue({p1_id, p2_id}.issubset(admin_pids))

        # Confirm p1 individually, then p2 via batch
        self._post("/v1/archive/standards/confirm-param", {"param_id": p1_id, "confirmed": True})
        _, psearch_mid = self._post("/v1/archive/standards/params/search", {"q": "黑盒测试未确认参数"})
        mid_pids = {p["id"] for it in psearch_mid.get("items", []) for p in it.get("params", [])}
        self.assertIn(p1_id, mid_pids)
        self.assertNotIn(p2_id, mid_pids)

        self._post(
            "/v1/archive/standards/confirm-params-batch",
            {"standard_id": sid, "param_ids": [p2_id], "confirmed": True},
        )
        _, psearch_done = self._post("/v1/archive/standards/params/search", {"q": "黑盒测试未确认参数"})
        done_pids = {p["id"] for it in psearch_done.get("items", []) for p in it.get("params", [])}
        self.assertTrue({p1_id, p2_id}.issubset(done_pids))

        # Clean up test params so other tests see clean counts
        self._post("/v1/archive/standards/params/delete", {"param_id": p1_id})
        self._post("/v1/archive/standards/params/delete", {"param_id": p2_id})

    def test_02_r1_same_code_non_collision_and_report_interception(self):
        # Verify all 5 ingested same-code standards received distinct IDs and were not overwritten
        results = self.std_ingest_res.get("results", [])
        self.assertEqual(len(results), 5)
        self.assertTrue(all(r.get("ok") for r in results), f"Standard ingest failed: {results}")
        std_ids = [r["standard_id"] for r in results]
        self.assertEqual(len(set(std_ids)), 5, f"Same-code standards collided/overwrote: {results}")

        _, std_list = self._post("/v1/archive/standards/list", {})
        items = std_list.get("items", [])
        self.assertEqual(len(items), 5, f"Expected 5 distinct standards in DB, got {len(items)}")

        # Uploading a feasibility report .docx to standards/ingest-files MUST fail with HTTP 400 and insert 0 rows
        code, err_body = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(self.jt_copy)], "run_ai": False, "async": False},
            expected_code=400,
        )
        self.assertEqual(code, 400)
        self.assertIn("可行性研究报告", json.dumps(err_body, ensure_ascii=False))

        _, std_list_after = self._post("/v1/archive/standards/list", {})
        self.assertEqual(len(std_list_after.get("items", [])), 5, "Rejected report must insert 0 rows into standards")

    # ------------------------------------------------------------------
    # R2: Ledger Structure (Standards Metadata, Facts/Comments/Tables, Citations, Benchmarks)
    # ------------------------------------------------------------------

    def test_03_r2_standard_classification_filtering_and_manual_update(self):
        _, std_list = self._post("/v1/archive/standards/list", {})
        items = std_list.get("items", [])
        for it in items:
            self.assertIn("standard_role", it)
            self.assertIn("school_stage", it)
            self.assertIn("discipline", it)
            self.assertIn("region_level", it)
            self.assertIn("version_group", it)
            self.assertIn("confirmed_param_count", it)
            self.assertIn("pending_param_count", it)

        # Filter by standard_role='procedural' -> 304 3件套
        _, proc_list = self._post("/v1/archive/standards/list", {"standard_role": "procedural"})
        self.assertGreaterEqual(len(proc_list.get("items", [])), 3)
        self.assertTrue(all(x["standard_role"] == "procedural" for x in proc_list["items"]))

        # Filter by region_level='national'
        _, nat_list = self._post("/v1/archive/standards/list", {"region_level": "national"})
        self.assertEqual(len(nat_list.get("items", [])), 5)

        # JGJ 450 pair shares a non-empty version_group
        jgj_items = [x for x in items if "450" in (x.get("code_norm") or "") or "老年人照料设施" in (x.get("name") or "")]
        self.assertEqual(len(jgj_items), 2)
        self.assertTrue(all(x.get("version_group") for x in jgj_items))
        self.assertEqual(jgj_items[0]["version_group"], jgj_items[1]["version_group"])

        # Manual update sets manual_locked=1 and filters on params/search respect updated attributes
        target_sid = jgj_items[0]["id"]
        _, upd = self._post(
            "/v1/archive/standards/update",
            {
                "id": target_sid,
                "standard_role": "scale_quota",
                "school_stage": "完全中学",
                "discipline": "建筑",
                "region_level": "municipal_district",
                "version_group": "JGJ450-CUSTOM",
            },
        )
        std_det = upd["standard"]
        self.assertTrue(std_det["manual_locked"])
        self.assertEqual(std_det["standard_role"], "scale_quota")
        self.assertEqual(std_det["school_stage"], "完全中学")
        self.assertEqual(std_det["discipline"], "建筑")
        self.assertEqual(std_det["region_level"], "municipal_district")
        self.assertEqual(std_det["version_group"], "JGJ450-CUSTOM")

        _, ps = self._post(
            "/v1/archive/standards/params/search",
            {"standard_role": "scale_quota", "school_stage": "完全中学", "discipline": "建筑", "region_level": "municipal_district"},
        )
        self.assertTrue(any(x["id"] == target_sid for x in ps.get("items", [])))

    def test_04_r2_jiangtaixiang_tables_facts_highlights_and_17_comments(self):
        _, detail = self._post("/v1/archive/reports/detail", {"id": self.report_id})
        tables = detail.get("report_tables") or []
        self.assertGreaterEqual(len(tables), 10)
        water_tbls = [t for t in tables if "表5-4" in (t.get("caption") or "") or "最高日用水量" in (t.get("caption") or "")]
        self.assertTrue(water_tbls, "Expected 表5-4 water table in report_tables")
        self.assertGreater(water_tbls[0].get("row_count", 0), 0)

        facts = detail.get("facts") or []
        comments = detail.get("comments") or [f for f in facts if f.get("fact_kind") == "comment"]
        self.assertGreaterEqual(len(facts), 50, f"Expected >=50 clean merged facts (after P2-3 noise filtering), got {len(facts)}")
        self.assertEqual(len(comments), 17, f"Expected all 17 Word comments, got {len(comments)}")
        color_counts = {}
        for f in facts:
            hc = f.get("highlight_color") or ""
            if hc:
                color_counts[hc] = color_counts.get(hc, 0) + 1
        self.assertGreaterEqual(color_counts.get("yellow", 0), 10, color_counts)
        self.assertGreaterEqual(color_counts.get("green", 0), 5, color_counts)
        self.assertGreaterEqual(color_counts.get("cyan", 0), 5, color_counts)
        self.assertGreaterEqual(color_counts.get("lightGray", 0), 10, color_counts)
        for c in comments:
            self.assertTrue(c.get("comment_id"))
            self.assertTrue(c.get("comment_text"))
            self.assertTrue(c.get("canonical_section"))

        colors = {f.get("highlight_color") for f in facts if f.get("highlight_color")}
        self.assertEqual(colors, {"yellow", "green", "cyan", "lightGray"})

        cats = {f.get("source_category") for f in facts}
        self.assertEqual(cats, {"标准规定", "输入数据", "可复用段落", "AI写作推理计算", "写作批注/编排指引"})

        # Dedicated /v1/archive/reports/facts filter & update-fact
        _, f_res = self._post(
            "/v1/archive/reports/facts",
            {"report_id": self.report_id, "highlight_color": "green"},
        )
        f_items = f_res.get("items") or f_res.get("facts") or []
        self.assertGreaterEqual(len(f_items), 5)
        self.assertTrue(all(x["highlight_color"] == "green" for x in f_items))

        sample_fact = f_items[0]
        _, uf = self._post(
            "/v1/archive/reports/update-fact",
            {"id": sample_fact["id"], "source_category": "标准规定", "confirmed": True},
        )
        uf_obj = uf.get("fact") or uf
        self.assertTrue(uf_obj.get("confirmed"))

    def test_05_r2_citations_pre_folding_and_1283_reconciliation(self):
        # Seed DB-driven repealed 1283号 & partial GB 50016-2014 (after test_02/test_03 5-standard count checks)
        conn = sqlite3.connect(self.srv.db_path)
        with conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO standards
                (id, name, code, code_norm, code_aliases_json, status, superseded_by, recommended_wording, file_linked, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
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
                    0,
                    "2026-01-01T00:00:00Z",
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO standards
                (id, name, code, code_norm, code_aliases_json, version_group, status, superseded_by, recommended_wording, file_linked, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "std-50016",
                    "建筑设计防火规范",
                    "GB 50016-2014（2018年版）",
                    "GB50016-2014(2018年版)",
                    json.dumps(["GB50016-2014", "GB50016-2014(2018年版)"], ensure_ascii=False),
                    "GB50016-2014",
                    "partial",
                    "GB 55037-2022",
                    "部分条文现行，强制性内容请改引 GB 55037-2022",
                    0,
                    "2026-01-01T00:00:00Z",
                ),
            )
        conn.close()
        self._post("/v1/archive/reports/reingest", {"id": self.report_id, "use_ai": False})

        _, detail = self._post("/v1/archive/reports/detail", {"id": self.report_id})
        cits = detail.get("citations") or []
        self.assertGreaterEqual(len(cits), 15, "Expected pre-folding citations from Jiangtaixiang")

        c_1283 = [c for c in cits if "1283" in (c.get("code_norm") or "") or "1283号" in (c.get("raw_text") or "")]
        self.assertTrue(c_1283, "Expected 计价格〔2002〕1283号 in report_citations")
        self.assertEqual(c_1283[0]["match_status"], "repealed")
        self.assertEqual(c_1283[0]["superseded_by"], "发改价格〔2015〕299号")

        # Dedicated citations filter & reconcile-citations endpoint
        _, cit_res = self._post(
            "/v1/archive/reports/citations",
            {"report_id": self.report_id, "match_status": "repealed"},
        )
        cit_items = cit_res.get("items") or cit_res.get("citations") or []
        self.assertTrue(any("1283" in (x.get("code_norm") or x.get("raw_text") or "") for x in cit_items))

        _, rec_res = self._post("/v1/archive/reports/reconcile-citations", {"report_id": self.report_id})
        self.assertTrue(rec_res.get("ok", True))

    def test_06_r2_benchmark_candidates_conflicts_and_manual_override(self):
        _, detail = self._post("/v1/archive/reports/detail", {"id": self.report_id})
        _, bm_list = self._post("/v1/archive/benchmarks/list", {"only_archived": False})

        edu_groups = [g for g in bm_list.get("groups", []) if g.get("industry") == "教育设施"]
        self.assertTrue(edu_groups, "Expected 教育设施 group in benchmarks/list")
        col_keys = [c["key"] for c in edu_groups[0]["columns"]]
        self.assertIn("above_m2", col_keys)
        self.assertIn("below_m2", col_keys)
        self.assertEqual(col_keys[col_keys.index("gfa_m2") + 1 : col_keys.index("gfa_m2") + 3], ["above_m2", "below_m2"])

        bm_item = next(x for x in bm_list["items"] if x["id"] == self.report_id)
        self.assertTrue(bm_item.get("has_conflicts"))
        cands = bm_item.get("candidates") or detail.get("benchmarks_candidates") or detail.get("candidates") or {}
        confs = bm_item.get("conflicts") or detail.get("benchmark_conflicts") or detail.get("conflicts") or {}

        self.assertIn("students", confs)
        self.assertEqual(set(confs["students"]["distinct_values"]), {1080, 1020})
        self.assertIn("gfa_m2", confs)
        for val in (27428.57, 27587, 22422.14):
            self.assertIn(val, confs["gfa_m2"]["distinct_values"])
        self.assertIn("investment_wan", confs)
        self.assertTrue(cands.get("students") and cands.get("gfa_m2") and cands.get("investment_wan"))

        # Manual override via /v1/archive/reports/update sets manual_locked=True
        orig_bm = dict(detail["benchmarks"])
        patched_bm = dict(orig_bm)
        patched_bm["students"] = 1080
        patched_bm["gfa_m2"] = 27428.57
        _, upd = self._post(
            "/v1/archive/reports/update",
            {"id": self.report_id, "benchmarks": patched_bm},
        )
        self.assertTrue(upd["report"]["manual_locked"])
        self.assertEqual(upd["report"]["benchmarks"]["students"], 1080)
        self.assertEqual(upd["report"]["benchmarks"]["gfa_m2"], 27428.57)

    # ------------------------------------------------------------------
    # R3: Derivation Rules Closure & 4-Category Linter
    # ------------------------------------------------------------------

    def test_07_r3_derivation_rules_review_and_reingest_preservation(self):
        _, rlist = self._post("/v1/archive/rules/list", {})
        rules = rlist.get("items") or rlist.get("rules") or []
        self.assertGreaterEqual(len(rules), 15, f"Expected >=15 Jiangtaixiang Ch3+Ch5 rules, got {len(rules)}")
        codes = {r["rule_code"] for r in rules}
        self.assertTrue({"R01", "R03", "R06", "R11", "R14", "R15"}.issubset(codes), codes)

        # Filter by chapter
        _, ch5 = self._post("/v1/archive/rules/list", {"chapter": "第5章"})
        ch5_rules = ch5.get("items") or ch5.get("rules") or []
        self.assertTrue(ch5_rules and all(r["chapter"] == "第5章" for r in ch5_rules))

        # Detail
        _, rdet = self._post("/v1/archive/rules/detail", {"rule_code": "R03"})
        r03 = rdet.get("rule") or rdet
        self.assertEqual(r03["rule_code"], "R03")
        self.assertEqual(r03["source_report_id"], self.report_id)

        # Review lifecycle: approve -> withdraw -> approve, and reject on R06
        _, rev_app = self._post(
            "/v1/archive/rules/review",
            {"rule_code": "R03", "action": "approve", "reviewer": "陈专家", "review_comment": "核对通过"},
        )
        r03_app = rev_app.get("rule") or rev_app
        self.assertEqual(r03_app["expert_status"], "approved")
        self.assertEqual(r03_app["reviewer"], "陈专家")

        _, rev_wd = self._post(
            "/v1/archive/rules/review",
            {"rule_code": "R03", "action": "withdraw"},
        )
        r03_wd = rev_wd.get("rule") or rev_wd
        self.assertEqual(r03_wd["expert_status"], "pending")

        _, rev_rej = self._post(
            "/v1/archive/rules/review",
            {"rule_code": "R03", "action": "reject", "reviewer": "王专家", "review_comment": "系数待复核"},
        )
        self.assertEqual((rev_rej.get("rule") or rev_rej)["expert_status"], "rejected")

        _, rev_app2 = self._post(
            "/v1/archive/rules/review",
            {"rule_code": "R06", "action": "approve", "reviewer": "陈专家", "review_comment": "编制公式核定"},
        )
        self.assertEqual((rev_app2.get("rule") or rev_app2)["expert_status"], "approved")

        # Update rule formula/condition
        _, upd_r = self._post(
            "/v1/archive/rules/update",
            {"id": r03["id"], "condition_expr": "完全中学4.2%（复核标记）"},
        )
        self.assertEqual((upd_r.get("rule") or upd_r)["condition_expr"], "完全中学4.2%（复核标记）")

        # Re-ingest report MUST preserve reviewed rules (approved/rejected, reviewer, comment)
        self._post("/v1/archive/reports/reingest", {"id": self.report_id, "use_ai": False})
        _, r03_after = self._post("/v1/archive/rules/detail", {"rule_code": "R03"})
        r03_a = r03_after.get("rule") or r03_after
        self.assertEqual(r03_a["expert_status"], "rejected")
        self.assertEqual(r03_a["reviewer"], "王专家")
        self.assertEqual(r03_a["review_comment"], "系数待复核")

        _, r06_after = self._post("/v1/archive/rules/detail", {"rule_code": "R06"})
        self.assertEqual((r06_after.get("rule") or r06_after)["expert_status"], "approved")

        # Explicit extract endpoint works (offline use_ai=False)
        _, ext_res = self._post("/v1/archive/rules/extract", {"report_id": self.report_id, "use_ai": False})
        self.assertTrue(ext_res.get("ok", True))

    def test_08_r3_all_7_jiangtaixiang_issues_4_categories_and_lint_actions(self):
        _, detail = self._post("/v1/archive/reports/detail", {"id": self.report_id})
        issues = detail.get("lint_issues") or []
        self.assertGreaterEqual(len(issues), 7)

        valid_cats = {"同一结果两处", "口径与归属", "章节因果与约束", "依据"}
        for iss in issues:
            self.assertIn(iss.get("check_category"), valid_cats, f"Invalid category on {iss}")
            self.assertNotIn("主口径", iss.get("fix_advice", ""), f"Auto-master forbidden: {iss}")

        # 1. Water supply 21.2 vs 23.2 and 92.93 vs 168.5 -> 同一结果两处
        water = [
            i for i in issues
            if i["check_category"] == "同一结果两处"
            and "21.2" in i["snippet"] and "23.2" in i["snippet"]
            and "92.93" in i["snippet"] and "168.5" in i["snippet"]
        ]
        self.assertTrue(water, "Missing water supply conflict (21.2/23.2 & 92.93/168.5)")

        # 2. Monomer sum 27587 vs 27428 -> 同一结果两处
        mono = [i for i in issues if i["check_category"] == "同一结果两处" and "27587" in i["snippet"]]
        self.assertTrue(mono, "Missing monomer sum 27587 vs 27428")

        # 3. Students 1080 vs 1020 -> 口径与归属
        stu = [i for i in issues if i["check_category"] == "口径与归属" and "1080" in i["snippet"] and "1020" in i["snippet"]]
        self.assertTrue(stu, "Missing students 1080 vs 1020")

        # 4. Carry-over GFA 22422.14 -> 口径与归属
        drift = [i for i in issues if i["check_category"] == "口径与归属" and "22422.1" in i["snippet"]]
        self.assertTrue(drift, "Missing carry-over GFA 22422.14")

        # 5. Staffing 92 vs 148 -> 章节因果与约束
        staff = [i for i in issues if i["check_category"] == "章节因果与约束" and "92" in i["snippet"] and "148" in i["snippet"]]
        self.assertTrue(staff, "Missing staffing 92 vs 148")

        # 6. Parking 40x21=520 vs 13 -> 章节因果与约束
        park = [i for i in issues if i["check_category"] == "章节因果与约束" and "520" in i["snippet"] and "13" in i["snippet"]]
        self.assertTrue(park, "Missing parking 40x21=520 vs 13")

        # 7. Repealed 1283号文 -> 依据
        cit_1283 = [i for i in issues if i["check_category"] == "依据" and "1283号" in i["snippet"]]
        self.assertTrue(cit_1283, "Missing repealed 1283号文")

        # Test /v1/archive/reports/lint-action workflow & quarantined_count updates
        q_issues = [i for i in issues if i.get("quarantined")]
        self.assertGreaterEqual(len(q_issues), 2)
        q_before = int(detail["quarantined_count"])
        iss1_id = water[0]["id"]
        iss2_id = mono[0]["id"]

        # confirm_master
        _, a1 = self._post(
            "/v1/archive/reports/lint-action",
            {
                "report_id": self.report_id,
                "issue_id": iss1_id,
                "action": "confirm_master",
                "master_value": "21.2 m³/h",
                "note": "以表5-4为准",
            },
        )
        self.assertEqual(a1.get("quarantined_count"), q_before - 1)
        iss1_obj = a1.get("issue") or {}
        self.assertEqual(iss1_obj.get("disposition_status"), "confirmed_master")
        self.assertEqual(iss1_obj.get("master_value"), "21.2 m³/h")
        self.assertFalse(bool(iss1_obj.get("quarantined")))

        # restore
        _, a2 = self._post(
            "/v1/archive/reports/lint-action",
            {"report_id": self.report_id, "issue_id": iss1_id, "action": "restore", "note": "重新核查"},
        )
        self.assertEqual(a2.get("quarantined_count"), q_before)
        self.assertEqual((a2.get("issue") or {}).get("disposition_status"), "open")
        self.assertTrue(bool((a2.get("issue") or {}).get("quarantined")))

        # mark_false_positive
        _, a3 = self._post(
            "/v1/archive/reports/lint-action",
            {"report_id": self.report_id, "issue_id": iss1_id, "action": "mark_false_positive", "note": "误报"},
        )
        self.assertEqual(a3.get("quarantined_count"), q_before - 1)
        self.assertEqual((a3.get("issue") or {}).get("disposition_status"), "false_positive")

        # resolve on iss2_id
        _, a4 = self._post(
            "/v1/archive/reports/lint-action",
            {"report_id": self.report_id, "issue_id": iss2_id, "action": "resolve", "note": "已修改原稿"},
        )
        self.assertEqual(a4.get("quarantined_count"), q_before - 2)
        self.assertEqual((a4.get("issue") or {}).get("disposition_status"), "resolved")


if __name__ == "__main__":
    unittest.main(verbosity=2)
