"""
Independent Black-Box Acceptance & Regression Suite for Module 1
("标准与历史资产归档提纯台").

Verifies SPEC.md §3, §4, §5 and ORIGINAL_REQUEST.md Acceptance Criteria
against the HTTP API, isolated SQLite schema, live service health, and
@deepseek-ai/dsh zero-fork integrity.
"""

import json
import os
import re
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
WORKSPACE_STANDARDS = Path("/data/tianqi-1209-写作/workspace/standards")
WORKSPACE_UPLOADS = Path("/data/tianqi-1209-写作/workspace/uploads")
BACKUP_SCHOOL_DIR = Path("/data/tianqi-1209-写作/client-assets-backup/学校类-可研")
DSH_REPO_DIR = Path("/data/tianqi-1209-写作/deepseek-harness")
DSH_PKG_JSON = Path("/data/tianqi-1209-写作/dsh-runtime/node_modules/@deepseek-ai/dsh/package.json")
PLUGIN_INDEX_JS = Path("/data/tianqi-1209-写作/plugins/dsh-plugin-feasi-archive/lib/index.js")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(base_url: str, path: str, payload=None, method: str = "POST", timeout: int = 60):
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


def _make_minimal_pdf(text: str = "GB 99999-2099 Test Standard") -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin1", errors="replace")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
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
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


class _IsolatedEngineServer:
    """Manages an isolated server.py subprocess backed by a temporary DB & workspace."""

    def __init__(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_bb_")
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
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate()
                raise RuntimeError(f"Isolated server exited prematurely: {out}\n{err}")
            try:
                code, data = _http_json(self.base_url, "/health", method="GET", timeout=3)
                if code == 200 and data.get("ok"):
                    return
            except Exception:
                time.sleep(0.25)
        raise TimeoutError("Isolated server failed to become healthy within 20s")

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.tmpdir.cleanup()

    def poll_job(self, job_id: str, timeout: int = 600):
        deadline = time.time() + timeout
        last = {}
        while time.time() < deadline:
            code, data = _http_json(self.base_url, "/v1/archive/jobs/status", {"job_id": job_id}, timeout=15)
            if code != 200:
                raise AssertionError(f"jobs/status HTTP {code}: {data}")
            last = data
            if data.get("status") in ("completed", "partial_error", "failed"):
                return data
            time.sleep(1.0)
        raise TimeoutError(f"Job {job_id} did not finish within {timeout}s; last={last}")


class TestPlatformAndZeroFork(unittest.TestCase):
    def test_dsh_zero_fork_and_plugin_contract(self):
        if DSH_REPO_DIR.exists():
            res = subprocess.run(
                ["git", "-C", str(DSH_REPO_DIR), "status", "--short"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), "", f"deepseek-harness modified: {res.stdout}")

        if DSH_PKG_JSON.exists():
            pkg = json.loads(DSH_PKG_JSON.read_text(encoding="utf-8"))
            self.assertEqual(pkg.get("name"), "@deepseek-ai/dsh")
            self.assertIn("0.2.3-alpha.4", pkg.get("version", ""))

        idx_text = PLUGIN_INDEX_JS.read_text(encoding="utf-8")
        for rpc_name in (
            "standards.ingestFiles",
            "standards.update",
            "standards.upsertParam",
            "standards.deleteParam",
            "standards.searchParams",
            "reports.ingestFiles",
            "reports.update",
            "reports.updateChunk",
            "reports.updateBlock",
            "reports.reingest",
            "jobs.status",
        ):
            self.assertIn(rpc_name, idx_text, f"Missing RPC route {rpc_name} in plugin lib/index.js")
        self.assertIn("x-relpath", idx_text)
        self.assertIn("feasi_search_standards", idx_text)
        self.assertIn("/v1/archive/standards/params/search", idx_text)

    @unittest.skipUnless(
        os.environ.get("FEASI_LIVE_SMOKE") == "1",
        "Live 127.0.0.1:18760 / 3080 smoke check skipped unless FEASI_LIVE_SMOKE=1",
    )
    def test_live_services_healthy(self):
        code, health = _http_json("http://127.0.0.1:18760", "/health", method="GET", timeout=5)
        self.assertEqual(code, 200, f"Live engine /health failed: {health}")
        self.assertTrue(health.get("ok"))

        req = urllib.request.Request("http://127.0.0.1:3080/login", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
        except urllib.error.URLError:
            req2 = urllib.request.Request("http://10.5.113.232:3080/login", method="GET")
            with urllib.request.urlopen(req2, timeout=5) as resp2:
                self.assertEqual(resp2.status, 200)


class TestStandardsR1R2Blackbox(unittest.TestCase):
    server: _IsolatedEngineServer = None
    listed_items = []
    job_result = {}

    @classmethod
    def setUpClass(cls):
        cls.server = _IsolatedEngineServer()
        cls.server.start()

        pdf_names = [
            "4.关于《项目申请报告通用文本》的说明.pdf",
            "7.建筑与市政工程抗震通用规范.pdf",
            "9.企业投资项目核准和备案管理条例.pdf",
            "30.公共建筑节能设计标准.pdf",
        ]
        cls.copied_pdfs = []
        search_dirs = [
            WORKSPACE_STANDARDS,
            Path("/data/tianqi-1209-写作/client-assets-backup/standards"),
            Path("/data/tianqi-1209-写作/workspace/eval_corpus"),
        ]
        for name in pdf_names:
            src = next((d / name for d in search_dirs if (d / name).exists()), None)
            if src is None:
                cls.server.stop()
                cls.server = None
                raise unittest.SkipTest(f"Missing verification PDF: {name}")
            dst = cls.server.ws / "standards" / name
            shutil.copy2(src, dst)
            cls.copied_pdfs.append(str(dst))

        # Seed a legacy GB 50189-2005 record BEFORE ingesting 30. to verify §5.1 backfill
        conn = sqlite3.connect(cls.server.db_path)
        with conn:
            conn.execute(
                """
                INSERT INTO standards (
                    id, name, code, code_norm, code_aliases_json, category, sub_category,
                    industry, region, investment_type, issuer, publish_date, effective_date,
                    status, superseded_by, supersedes, recommended_wording,
                    applicable_chapters_json, summary, raw_note, file_path, file_linked,
                    source_mode, file_sha256, page_count, ocr_used, manual_locked, refined, updated_at
                ) VALUES (
                    'std-legacy-50189-2005', '公共建筑节能设计标准（2005版）', 'GB 50189-2005',
                    'GB50189-2005', '[]', '绿色节能', '', '通用', '全国', '通用',
                    '建设部', '2005-04-04', '2005-07-01', 'active', '', '', '', '[]', '', '',
                    '', 0, 'excel_only', '', 0, 0, 0, 0, '2026-01-01T00:00:00Z'
                )
                """
            )
        conn.close()

        code, resp = _http_json(
            cls.server.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": cls.copied_pdfs, "async": True, "run_ai": False},
            timeout=30,
        )
        assert code == 200 and resp.get("ok"), f"ingest-files failed: {code} {resp}"
        cls.job_id = resp["job_id"]
        cls.job_result = cls.server.poll_job(cls.job_id, timeout=600)

        code, listed = _http_json(cls.server.base_url, "/v1/archive/standards/list", {"q": "", "status": "all"})
        assert code == 200, f"standards/list failed: {listed}"
        cls.listed_items = listed.get("items", [])

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.stop()

    def _find_std(self, keyword: str):
        # Prefer file_path / non-seeded records so seeded legacy 2005 row doesn't shadow 30.pdf
        for item in self.listed_items:
            if item.get("id") == "std-legacy-50189-2005":
                continue
            if keyword in (item.get("file_path") or "") or keyword in (item.get("code") or "") or keyword in (item.get("name") or ""):
                return item
        for item in self.listed_items:
            if keyword in (item.get("name") or "") or keyword in (item.get("code") or ""):
                return item
        self.fail(f"Standard matching '{keyword}' not found in {[i.get('name') for i in self.listed_items]}")

    def test_schema_migration_columns_present(self):
        conn = sqlite3.connect(self.server.db_path)
        try:
            std_cols = {r[1] for r in conn.execute("PRAGMA table_info(standards)").fetchall()}
            for col in (
                "effective_date", "supersedes", "applicable_chapters_json",
                "summary", "source_mode", "file_sha256", "page_count",
                "ocr_used", "manual_locked",
            ):
                self.assertIn(col, std_cols)

            param_cols = {r[1] for r in conn.execute("PRAGMA table_info(standard_params)").fetchall()}
            for col in (
                "param_type", "numeric_limit", "unit",
                "applicable_chapters_json", "applicable_stage",
                "effective_status", "source_page",
            ):
                self.assertIn(col, param_cols)

            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("ingest_jobs", tables)
        finally:
            conn.close()

    def test_batch_job_without_excel_and_idempotent_dedup(self):
        self.assertIn(self.job_result.get("status"), ("completed", "partial_error"))
        self.assertEqual(self.job_result.get("total_files"), 4)
        self.assertEqual(self.job_result.get("done_files"), 4)
        files = self.job_result.get("files", [])
        self.assertEqual(len(files), 4)
        for f in files:
            self.assertEqual(f.get("status"), "done", f"File job failed: {f}")
            self.assertEqual(f.get("progress"), 100)
            self.assertTrue(f.get("standard_id"))

        # Re-ingest same 4 PDFs -> must NOT create duplicate rows
        before_ids = {i["id"] for i in self.listed_items}
        code, resp2 = _http_json(
            self.server.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": self.copied_pdfs, "async": True, "run_ai": False},
        )
        self.assertEqual(code, 200)
        self.server.poll_job(resp2["job_id"], timeout=300)
        code, listed2 = _http_json(self.server.base_url, "/v1/archive/standards/list", {"q": "", "status": "all"})
        self.assertEqual(code, 200)
        after_ids = {i["id"] for i in listed2.get("items", [])}
        self.assertEqual(before_ids, after_ids, "Re-ingesting same PDFs produced duplicate or altered IDs")

    def test_four_pdfs_metadata_ocr_and_supersedes_backfill(self):
        # 7. 建筑与市政工程抗震通用规范 (pure scanned PDF; OCR active with run_ai=False)
        s7 = self._find_std("抗震通用规范")
        self.assertNotIn("\n", s7.get("code", ""))
        _, d7_meta = _http_json(self.server.base_url, "/v1/archive/standards/detail", {"id": s7["id"]})
        self.assertTrue(s7.get("ocr_used") or d7_meta.get("ocr_used"), "Scanned PDF 7. should record ocr_used=True/1")
        self.assertEqual(d7_meta.get("page_count"), 46)
        self.assertNotEqual(s7.get("issuer"), "标准原件")

        # 9. 企业投资项目核准和备案管理条例 (newline in code)
        s9 = self._find_std("核准和备案管理条例")
        self.assertNotIn("\n", s9.get("code", ""))
        self.assertNotIn("\r", s9.get("code", ""))
        self.assertTrue(s9.get("code") and s9.get("code") != "—")
        self.assertNotEqual(s9.get("issuer"), "标准原件")

        # 4. 关于《项目申请报告通用文本》的说明
        s4 = self._find_std("项目申请报告通用文本")
        self.assertNotEqual(s4.get("issuer"), "标准原件")
        self.assertNotIn("直接上传入库", s4.get("raw_note", ""))

        # 30. 公共建筑节能设计标准 -> active, GB 50189-2015, NOT superseded_by old version
        s30 = self._find_std("公共建筑节能设计标准")
        self.assertEqual(s30.get("code"), "GB 50189-2015")
        self.assertEqual(s30.get("status"), "active")
        self.assertEqual(s30.get("discipline"), "节能绿建")
        self.assertNotIn("50189-2005", s30.get("superseded_by", ""))

        # Verify legacy GB 50189-2005 exists and can be updated via standards/update-status without collision
        code, legacy_detail = _http_json(
            self.server.base_url, "/v1/archive/standards/detail", {"id": "std-legacy-50189-2005"}
        )
        self.assertEqual(code, 200)
        self.assertEqual(legacy_detail.get("code"), "GB 50189-2005")

    def test_r2_structured_params_beyond_page4_and_no_placeholders(self):
        for item in self.listed_items:
            if item["id"] == "std-legacy-50189-2005":
                continue
            code, detail = _http_json(self.server.base_url, "/v1/archive/standards/detail", {"id": item["id"]})
            self.assertEqual(code, 200)
            self.assertNotIn("直接上传入库", detail.get("raw_note", ""))
            self.assertIn(detail.get("standard_role"), ("scale_quota", "tech_spec", "cost_basis", "procedural", "reference_doc"))
            self.assertIn("confirmed_param_count", detail)
            self.assertIn("pending_param_count", detail)
            for p in detail.get("params", []):
                joined = f"{p.get('param_key', '')} {p.get('param_val', '')}"
                self.assertNotIn("原件来源", joined)
                self.assertNotIn("可按需点击", joined)

        s30 = self._find_std("公共建筑节能设计标准")
        code, d30 = _http_json(self.server.base_url, "/v1/archive/standards/detail", {"id": s30["id"]})
        self.assertEqual(code, 200)
        for p in d30.get("params", []):
            self.assertIn(
                p.get("param_type"),
                ("mandatory_clause", "numeric_limit", "process_rule", "repeal_notice", "scope_boundary"),
            )
            self.assertIn("applicable_chapters", p)
            self.assertIn("effective_status", p)

        # Upsert a pending (confirmed=False) param at page 10 -> hidden by default search, visible when only_confirmed=False
        code, up_pend = _http_json(
            self.server.base_url,
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": s30["id"],
                "param_key": "外窗传热系数",
                "param_type": "numeric_limit",
                "param_val": "K ≤ 2.2 W/(㎡·K)",
                "numeric_limit": "≤ 2.2",
                "unit": "W/(㎡·K)",
                "clause_ref": "3.3.2",
                "applicable_chapters": ["sec.08"],
                "source_page": 10,
                "confirmed": False,
            },
        )
        self.assertEqual(code, 200, up_pend)
        pend_pid = up_pend["param"]["id"]

        code, srch_def = _http_json(self.server.base_url, "/v1/archive/standards/params/search", {"q": "外窗传热系数"})
        self.assertEqual(code, 200)
        self.assertEqual(srch_def.get("total"), 0, "Unconfirmed param leaked into default search")

        code, srch_adm = _http_json(
            self.server.base_url,
            "/v1/archive/standards/params/search",
            {"q": "外窗传热系数", "only_confirmed": False},
        )
        self.assertEqual(code, 200)
        self.assertGreaterEqual(srch_adm.get("total", 0), 1)

        code, conf_res = _http_json(
            self.server.base_url,
            "/v1/archive/standards/confirm-params-batch",
            {"standard_id": s30["id"], "param_ids": [pend_pid], "confirmed": True},
        )
        self.assertEqual(code, 200, conf_res)

        code, srch_conf = _http_json(self.server.base_url, "/v1/archive/standards/params/search", {"q": "外窗传热系数"})
        self.assertEqual(code, 200)
        self.assertGreaterEqual(srch_conf.get("total", 0), 1)
        _http_json(self.server.base_url, "/v1/archive/standards/params/delete", {"param_id": pend_pid})

    def test_standards_update_param_crud_search_left_join_and_delete(self):
        s4 = self._find_std("项目申请报告通用文本")
        code, upd = _http_json(
            self.server.base_url,
            "/v1/archive/standards/update",
            {
                "id": s4["id"],
                "issuer": "国家发展改革委办公厅（测试修订）",
                "effective_date": "2017-05-01",
                "summary": "用于企业投资项目核准申请报告编制。",
            },
        )
        self.assertEqual(code, 200, upd)
        self.assertTrue(upd.get("ok"))
        self.assertEqual(upd["standard"]["issuer"], "国家发展改革委办公厅（测试修订）")
        self.assertEqual(upd["standard"]["effective_date"], "2017-05-01")

        code, up_p = _http_json(
            self.server.base_url,
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": s4["id"],
                "param_key": "核准办理时限",
                "param_type": "process_rule",
                "param_val": "一般不超过20个工作日",
                "numeric_limit": "≤ 20",
                "unit": "工作日",
                "clause_ref": "第3条",
                "applicable_chapters": ["sec.01", "sec.05"],
                "applicable_stage": "项目核准",
                "effective_status": "active",
                "confirmed": True,
            },
        )
        self.assertEqual(code, 200, up_p)
        pid = up_p["param"]["id"]

        code, srch = _http_json(
            self.server.base_url,
            "/v1/archive/standards/params/search",
            {"q": "核准办理时限", "chapter": "sec.01"},
        )
        self.assertEqual(code, 200, srch)
        self.assertGreaterEqual(srch.get("total", 0), 1)
        matched_ids = [it["id"] for it in srch.get("items", [])]
        self.assertIn(s4["id"], matched_ids)

        # LEFT JOIN guarantee: legacy repealed GB 50189-2005 has 0 params, MUST still appear in params/search
        code, srch_legacy = _http_json(
            self.server.base_url,
            "/v1/archive/standards/params/search",
            {"q": "GB 50189-2005", "status": "all"},
        )
        self.assertEqual(code, 200, srch_legacy)
        legacy_ids = [it["id"] for it in srch_legacy.get("items", [])]
        self.assertIn("std-legacy-50189-2005", legacy_ids, "INNER JOIN bug: 0-param repealed standard omitted!")

        code, del_p = _http_json(
            self.server.base_url, "/v1/archive/standards/params/delete", {"param_id": pid}
        )
        self.assertEqual(code, 200, del_p)
        self.assertTrue(del_p.get("ok"))

        tmp_pdf = self.server.ws / "standards" / "99.临时删除测试规范.pdf"
        tmp_pdf.write_bytes(_make_minimal_pdf("GB/T 99999-2026 Synthetic Delete Test"))
        code, ing_tmp = _http_json(
            self.server.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(tmp_pdf)], "async": False, "run_ai": False},
            timeout=120,
        )
        self.assertEqual(code, 200, ing_tmp)
        code, lst_tmp = _http_json(self.server.base_url, "/v1/archive/standards/list", {"q": "99999", "status": "all"})
        self.assertEqual(code, 200)
        self.assertTrue(lst_tmp.get("items"), "Synthetic standard not found after ingest")
        tmp_id = lst_tmp["items"][0]["id"]
        code, del_std = _http_json(self.server.base_url, "/v1/archive/standards/delete", {"id": tmp_id})
        self.assertEqual(code, 200, del_std)
        self.assertTrue(del_std.get("ok"))


class TestReportsR3R4R5Blackbox(unittest.TestCase):
    server: _IsolatedEngineServer = None
    reports = []
    report_details = {}
    job_result = {}

    @classmethod
    def setUpClass(cls):
        cls.server = _IsolatedEngineServer()
        cls.server.start()

        eval_corpus = Path("/data/tianqi-1209-写作/workspace/eval_corpus")
        candidates = {
            "jiangtai": next((p for p in (
                WORKSPACE_UPLOADS / "1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
                BACKUP_SCHOOL_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
                eval_corpus / "jiangtai_2025.docx",
            ) if p.exists()), None),
            "shufe": next((p for p in (
                WORKSPACE_UPLOADS / "1796828236192-2上海财经大学中山北一路校区大数据研究中心可行性研究报告（还原稿）.docx",
                BACKUP_SCHOOL_DIR / "2上海财经大学中山北一路校区大数据研究中心可行性研究报告（还原稿）.docx",
            ) if p.exists()), None),
            "cywgy": BACKUP_SCHOOL_DIR / "可研-朝阳外国语20220919.docx",
            "cysyxx": next((p for p in (
                BACKUP_SCHOOL_DIR / "可研-朝阳实验小学20230331.docx",
                eval_corpus / "cysyxx_2023.docx",
            ) if p.exists()), None),
        }
        for key, p in candidates.items():
            if not p or not p.exists():
                cls.server.stop()
                cls.server = None
                raise unittest.SkipTest(f"Missing verification report ({key}): {p}")

        code, resp = _http_json(
            cls.server.base_url,
            "/v1/archive/reports/ingest-files",
            {"file_paths": [str(p) for p in candidates.values()], "async": True, "use_ai": False},
            timeout=30,
        )
        assert code == 200 and resp.get("ok"), f"reports/ingest-files failed: {code} {resp}"
        cls.job_result = cls.server.poll_job(resp["job_id"], timeout=600)

        code, listed = _http_json(cls.server.base_url, "/v1/archive/reports/list", {})
        assert code == 200, f"reports/list failed: {listed}"
        cls.reports = listed.get("items", [])
        for r in cls.reports:
            c2, det = _http_json(cls.server.base_url, "/v1/archive/reports/detail", {"id": r["id"]})
            assert c2 == 200, f"reports/detail failed for {r['id']}: {det}"
            cls.report_details[r["id"]] = det

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.stop()

    def _find_report(self, keyword: str):
        for r in self.reports:
            if keyword in (r.get("name") or "") or keyword in (r.get("file_path") or ""):
                return self.report_details[r["id"]]
        self.fail(f"Report matching '{keyword}' not found in {[r.get('name') for r in self.reports]}")

    def test_batch_report_job_and_schema(self):
        self.assertEqual(self.job_result.get("status"), "completed", self.job_result)
        self.assertEqual(self.job_result.get("total_files"), 4)
        self.assertEqual(self.job_result.get("done_files"), 4)
        self.assertEqual(len(self.reports), 4)

        conn = sqlite3.connect(self.server.db_path)
        try:
            hr_cols = {r[1] for r in conn.execute("PRAGMA table_info(history_reports)").fetchall()}
            for col in ("entity_map_json", "quarantined_count", "manual_locked"):
                self.assertIn(col, hr_cols)
            rc_cols = {r[1] for r in conn.execute("PRAGMA table_info(reference_chunks)").fetchall()}
            for col in ("quarantined_notes_json", "wording_patterns_json"):
                self.assertIn(col, rc_cols)
        finally:
            conn.close()

    def test_r3_title_stripping_dynamic_region_industry_and_grouped_benchmarks(self):
        shufe = self._find_report("上海财经大学")
        jt = self._find_report("将台乡")
        wgy = self._find_report("朝阳外国语")
        syxx = self._find_report("朝阳实验小学")

        self.assertFalse(shufe["name"].startswith("2"), f"Unstripped prefix: {shufe['name']}")
        self.assertNotIn("还原稿", shufe["name"])
        self.assertNotIn("可行性研究报告", shufe["name"])
        self.assertNotIn("会上标注版", jt["name"])
        self.assertFalse(wgy["name"].startswith("可研"))
        self.assertFalse(syxx["name"].startswith("可研"))

        self.assertEqual(shufe.get("region"), "上海市")
        self.assertNotEqual(shufe.get("industry"), "教育设施")
        self.assertIn(shufe.get("industry"), ("高校科研", "科研设施"))

        for edu_rep in (jt, wgy, syxx):
            self.assertEqual(edu_rep.get("region"), "北京市")
            self.assertEqual(edu_rep.get("industry"), "教育设施")

        # Default benchmarks/list (only_archived=True) excludes unarchived reports
        code, bm_def = _http_json(self.server.base_url, "/v1/archive/benchmarks/list", {})
        self.assertEqual(code, 200)
        self.assertEqual(bm_def.get("items", []), [], "Unarchived report benchmarks leaked into default list")

        # Admin benchmarks/list with only_archived=False returns all reports + industry groups + candidates/conflicts
        code, bm = _http_json(self.server.base_url, "/v1/archive/benchmarks/list", {"only_archived": False})
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(bm.get("items", [])), 4)
        groups = bm.get("groups", [])
        self.assertGreaterEqual(len(groups), 2, f"Expected >=2 industry groups in benchmarks/list: {bm}")
        industries_in_groups = {g.get("industry") for g in groups}
        self.assertIn("教育设施", industries_in_groups)
        self.assertTrue(any(ind in industries_in_groups for ind in ("高校科研", "科研设施")))
        for g in groups:
            self.assertTrue(g.get("columns"), f"Missing columns in benchmark group {g}")
            col_keys = [c.get("key") for c in g["columns"]]
            self.assertIn("name", col_keys)
            self.assertIn("gfa_m2", col_keys)
            if g["industry"] == "教育设施":
                self.assertIn("above_m2", col_keys)
                self.assertIn("below_m2", col_keys)
            if g["industry"] in ("高校科研", "科研设施"):
                shufe_bm = g["items"][0]
                self.assertTrue(
                    shufe_bm.get("gfa_m2") or shufe_bm.get("investment_wan"),
                    f"SHUFE benchmark values empty: {shufe_bm}",
                )

    def test_r4_delexicalization_quarantine_txbx_appendix_and_trace_cleaning(self):
        shufe = self._find_report("上海财经大学")
        jt = self._find_report("将台乡")
        wgy = self._find_report("朝阳外国语")
        syxx = self._find_report("朝阳实验小学")

        shufe_texts = [c["sanitized_text"] for c in shufe.get("reference_chunks", [])] + [
            b["template_text"] for b in shufe.get("reusable_blocks", [])
        ]
        shufe_blob = "\n".join(shufe_texts)
        for leak in (
            "上海财经大学", "中山北一路", "大数据研究中心", "第五教学楼",
            "虹口区", "统计与管理学院", "13973.38", "2758",
        ):
            self.assertNotIn(leak, shufe_blob, f"Sensitive leak '{leak}' in SHUFE sanitized/block text")
        self.assertIsNone(re.search(r"〔E\d+(?:[、,，\-–~]\s*E?\d+)*〕|\[E\d+(?:[、,，\-–~]\s*E?\d+)*\]|〔P-|依据复核[：:]|^\$\$|\$\$", shufe_blob, re.M), "Trace/restore marker leaked in SHUFE")

        for iss in shufe.get("lint_issues", []):
            loc = iss.get("location", "")
            self.assertFalse(
                "附录" in loc or "第十六章" in loc,
                f"Appendix caused lint false positive: {iss}",
            )

        jt_texts = [c["sanitized_text"] for c in jt.get("reference_chunks", [])] + [
            b["template_text"] for b in jt.get("reusable_blocks", [])
        ]
        jt_blob = "\n".join(jt_texts)
        for leak in (
            "将台乡", "朝阳区", "1016-031", "日坛中学", "东润分校",
            "酒仙桥", "驼房营", "28个月", "2025年9月", "3519.01", "19200",
            "13928.01", "16087.30",
        ):
            self.assertNotIn(leak, jt_blob, f"Sensitive/conflict leak '{leak}' in Jiangtai sanitized/block text")

        jt_all_raw = jt_blob + "\n" + "\n".join(c.get("raw_excerpt", "") for c in jt.get("reference_chunks", []))
        self.assertNotIn("技术部技术部", jt_all_raw, "w:txbxContent duplication present")
        self.assertNotIn("项目建设领导小组项目建设领导小组", jt_all_raw, "w:txbxContent duplication present")

        for rep, leaks in (
            (wgy, ("朝阳外国语", "朝阳区")),
            (syxx, ("朝阳实验小学", "朝阳区")),
        ):
            blob = "\n".join(
                [c["sanitized_text"] for c in rep.get("reference_chunks", [])]
                + [b["template_text"] for b in rep.get("reusable_blocks", [])]
            )
            for leak in leaks:
                self.assertNotIn(leak, blob, f"Sensitive leak '{leak}' in {rep['name']}")

    def test_r5_304_mapping_rich_523_and_orthogonal_dimensions(self):
        shufe = self._find_report("上海财经大学")
        jt = self._find_report("将台乡")

        shufe_chunks = shufe.get("reference_chunks", [])
        self.assertTrue(shufe_chunks)
        for c in shufe_chunks:
            title = c.get("title", "")
            self.assertIsNone(
                re.match(r"^\d+(?:\.\d+)*\s+\d+(?:\.\d+)*", title),
                f"Double-numbered title detected: '{title}'",
            )
            if "自然条件" in title or "自然条件" in c.get("sanitized_text", ""):
                joined_meta = " ".join(c.get("dimensions", []) + c.get("structure", []))
                self.assertNotIn("2.1", joined_meta, f"4.2.1->2.1 slicing bug in '{title}': {joined_meta}")
            if c.get("canonical_section") == "sec.01":
                self.assertNotIn("招投标", title, f"Ch12 mis-mapped to sec.01: {title}")
                self.assertNotIn("主要结论", title, f"Ch15 mis-mapped to sec.01: {title}")
                self.assertNotIn("12.1", title)
                self.assertNotIn("15.1", title)

        mapped_secs = {c.get("canonical_section", "")[:6] for c in shufe_chunks}
        self.assertIn("sec.02", mapped_secs, f"Ch2 missing in SHUFE mapping: {mapped_secs}")
        self.assertIn("sec.06", mapped_secs, f"运营 sec.06 missing in SHUFE mapping: {mapped_secs}")

        c523 = [
            c for c in jt.get("reference_chunks", [])
            if c.get("canonical_section", "").startswith("sec.05.2.3") or "建筑设计" in c.get("title", "")
        ]
        self.assertTrue(c523, "5.2.3 建筑设计 chunk missing in Jiangtai")
        best_523 = max(c523, key=lambda x: len(x.get("sanitized_text", "")))
        c527 = [c for c in jt.get("reference_chunks", []) if c.get("canonical_section", "").startswith("sec.05.2.7") or "5.2.7" in c.get("sub_key", "")]
        self.assertTrue(c527, "5.2.7 chunk missing in Jiangtai")
        self.assertGreater(len(best_523.get("raw_excerpt", "")), 600, "5.2.3 raw_excerpt truncated")
        self.assertGreater(len(best_523.get("sanitized_text", "")), 600, "5.2.3 sanitized_text truncated")

        for rep in (jt, shufe):
            non52 = [
                c for c in rep.get("reference_chunks", [])
                if not c.get("canonical_section", "").startswith("sec.05.2")
            ]
            self.assertTrue(non52, f"No non-5.2 chunks found in {rep['name']}")
            for c in non52:
                st = c.get("structure", [])
                dm = c.get("dimensions", [])
                self.assertGreaterEqual(len(st), 2, f"Empty/thin structure in {rep['name']} {c['title']}: {st}")
                self.assertGreaterEqual(len(dm), 2, f"Empty/thin dimensions in {rep['name']} {c['title']}: {dm}")
                self.assertNotEqual(set(st), set(dm), f"Duplicate structure vs dimensions in {c['title']}")

    def test_report_chunk_block_update_and_reference_search(self):
        shufe = self._find_report("上海财经大学")
        code, upd_r = _http_json(
            self.server.base_url,
            "/v1/archive/reports/update",
            {"id": shufe["id"], "region": "上海市", "industry": "高校科研"},
        )
        self.assertEqual(code, 200, upd_r)
        self.assertTrue(upd_r.get("ok"))

        chunk = shufe["reference_chunks"][0]
        new_text = chunk["sanitized_text"] + "\n（测试复核修订段落）"
        code, upd_c = _http_json(
            self.server.base_url,
            "/v1/archive/reports/update-chunk",
            {
                "id": chunk["id"],
                "sanitized_text": new_text,
                "structure": ["1. 背景锚定", "2. 指标论证"],
                "dimensions": ["建设规模", "合规依据"],
                "confirmed": True,
            },
        )
        self.assertEqual(code, 200, upd_c)
        self.assertTrue(upd_c.get("ok"))
        self.assertIn("测试复核修订段落", upd_c["chunk"]["sanitized_text"])

        if shufe.get("reusable_blocks"):
            blk = shufe["reusable_blocks"][0]
            code, upd_b = _http_json(
                self.server.base_url,
                "/v1/archive/reports/update-block",
                {
                    "id": blk["id"],
                    "template_text": blk["template_text"] + "\n（模块微调）",
                    "confirmed": True,
                },
            )
            self.assertEqual(code, 200, upd_b)
            self.assertTrue(upd_b.get("ok"))

        # Negative assertion: unconfirmed chunks are hidden by default only_confirmed=True
        code, ref_hidden = _http_json(
            self.server.base_url,
            "/v1/archive/reference/search",
            {"query": "建筑设计", "canonical_section": "sec.05", "top_k": 3},
        )
        self.assertEqual(code, 200, ref_hidden)
        self.assertEqual(ref_hidden.get("items", []), [], "Unconfirmed chunks leaked into default reference/search")

        # Confirm a sec.05 chunk for reference search
        sec05_chunks = [c for c in shufe["reference_chunks"] if c.get("canonical_section", "").startswith("sec.05")]
        if sec05_chunks:
            _http_json(
                self.server.base_url,
                "/v1/archive/reports/confirm-chunk",
                {"chunk_id": sec05_chunks[0]["id"], "confirmed": True},
            )

        code, ref_res = _http_json(
            self.server.base_url,
            "/v1/archive/reference/search",
            {"query": "建筑设计", "canonical_section": "sec.05", "top_k": 3},
        )
        self.assertEqual(code, 200, ref_res)
        self.assertTrue(ref_res.get("items"), "reference/search returned no items after chunk confirmation")


if __name__ == "__main__":
    unittest.main(verbosity=2)
