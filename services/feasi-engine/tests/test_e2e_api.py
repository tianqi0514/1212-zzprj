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

ENGINE_DIR = Path(__file__).resolve().parent.parent
SHUFE_DOCX = Path(
    "/data/tianqi-1209-写作/workspace/uploads/1796828236192-2上海财经大学中山北一路校区大数据研究中心可行性研究报告（还原稿）.docx"
)
JT_DOCX = Path(
    "/data/tianqi-1209-写作/workspace/uploads/1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx"
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(base_url: str, path: str, payload=None, method: str = "POST", timeout: int = 30):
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


def _make_minimal_pdf(text: str) -> bytes:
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


class TestM3E2EApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_e2e_")
        cls.root = Path(cls.tmpdir.name)
        cls.ws = cls.root / "workspace"
        (cls.ws / "standards").mkdir(parents=True, exist_ok=True)
        (cls.ws / "uploads").mkdir(parents=True, exist_ok=True)
        cls.db_path = cls.ws / "archive.db"
        cls.port = _find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        env = os.environ.copy()
        env["FEASI_ENGINE_PORT"] = str(cls.port)
        env["FEASI_ARCHIVE_DB"] = str(cls.db_path)
        env["FEASI_WORKSPACE_ROOT"] = str(cls.ws)
        cls.proc = subprocess.Popen(
            [sys.executable, str(ENGINE_DIR / "server.py")],
            cwd=str(ENGINE_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                out, err = cls.proc.communicate()
                raise RuntimeError(f"server.py exited prematurely: {out}\n{err}")
            try:
                code, data = _http_json(cls.base_url, "/health", method="GET", timeout=3)
                if code == 200 and data.get("ok"):
                    return
            except Exception:
                time.sleep(0.2)
        raise TimeoutError("server.py failed to start")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "proc", None) is not None and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        if getattr(cls, "tmpdir", None) is not None:
            cls.tmpdir.cleanup()

    def _poll_job(self, job_id: str, timeout: int = 120):
        deadline = time.time() + timeout
        while time.time() < deadline:
            code, data = _http_json(self.base_url, "/v1/archive/jobs/status", {"job_id": job_id})
            self.assertEqual(code, 200, data)
            if data.get("status") in ("completed", "partial_error", "failed"):
                return data
            time.sleep(0.25)
        self.fail(f"Job {job_id} timed out")

    def test_01_standards_batch_update_params_left_join_and_delete(self):
        # Seed a 0-param standard to verify LEFT JOIN behavior in params/search
        conn = sqlite3.connect(self.db_path)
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
                    'std-zero-param', '历史零参数规范测试', 'GB 50189-2005', 'GB50189-2005', '[]',
                    '节能', '', '通用', '全国', '通用', '建设部', '2005-04-04', '2005-07-01',
                    'repealed', 'GB 50189-2015', '', '应改引GB 50189-2015', '["sec.08"]',
                    '旧版标准', '', '', 0, 'excel_only', '', 0, 0, 0, 0, '2026-01-01T00:00:00Z'
                )
                """
            )
        conn.close()

        pdf1 = self.ws / "standards" / "10.公共建筑节能测试规范.pdf"
        pdf1.write_bytes(_make_minimal_pdf("GB 50189-2015 Public Building Energy Standard"))
        pdf2 = self.ws / "standards" / "11.绿色建筑测试规范.pdf"
        pdf2.write_bytes(_make_minimal_pdf("GB/T 50378-2019 Green Building Standard"))

        code, job_resp = _http_json(
            self.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(pdf1), str(pdf2)], "async": True, "run_ai": False},
        )
        self.assertEqual(code, 200, job_resp)
        self.assertTrue(job_resp.get("ok"))
        st = self._poll_job(job_resp["job_id"])
        self.assertEqual(st["status"], "completed", st)
        self.assertEqual(st["done_files"], 2)

        code, lst = _http_json(self.base_url, "/v1/archive/standards/list", {"q": "50378", "status": "all"})
        self.assertEqual(code, 200, lst)
        self.assertTrue(lst["items"])
        sid = lst["items"][0]["id"]

        # Update standard metadata (including R2 role/stage/discipline/region_level/version_group) -> locks manual_locked=1
        code, upd = _http_json(
            self.base_url,
            "/v1/archive/standards/update",
            {
                "id": sid,
                "issuer": "住房和城乡建设部",
                "publish_date": "2019-03-13",
                "effective_date": "2019-08-01",
                "supersedes": "GB/T 50378-2014",
                "applicable_chapters": ["sec.05.2.3", "sec.08"],
                "summary": "适用于民用建筑绿色性能评价。",
                "standard_role": "tech_spec",
                "school_stage": "中小学",
                "discipline": "节能绿建",
                "region_level": "national",
                "version_group": "GB/T 50378",
            },
        )
        self.assertEqual(code, 200, upd)
        self.assertTrue(upd["standard"]["manual_locked"])
        self.assertEqual(upd["standard"]["effective_date"], "2019-08-01")
        self.assertEqual(upd["standard"]["supersedes"], "GB/T 50378-2014")
        self.assertIn("sec.08", upd["standard"]["applicable_chapters"])
        self.assertEqual(upd["standard"]["discipline"], "节能绿建")

        # Upsert unconfirmed param -> MUST be hidden by default only_confirmed=True
        code, p_unconf = _http_json(
            self.base_url,
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": sid,
                "param_key": "未确认AI候选指标",
                "param_type": "numeric_limit",
                "param_val": "仅测试未确认隐藏",
                "confirmed": False,
            },
        )
        self.assertEqual(code, 200, p_unconf)
        pid_unconf = p_unconf["param"]["id"]

        code, srch_hidden = _http_json(
            self.base_url,
            "/v1/archive/standards/params/search",
            {"q": "未确认AI候选指标"},
        )
        self.assertEqual(code, 200, srch_hidden)
        self.assertEqual(srch_hidden["total"], 0, f"Unconfirmed param leaked into default search: {srch_hidden}")

        # Admin preview with only_confirmed=False MUST see the pending param
        code, srch_admin = _http_json(
            self.base_url,
            "/v1/archive/standards/params/search",
            {"q": "未确认AI候选指标", "only_confirmed": False},
        )
        self.assertEqual(code, 200, srch_admin)
        self.assertGreaterEqual(srch_admin["total"], 1)

        # standards/list returns pending_param_count / confirmed_param_count and supports filters
        code, lst_pend = _http_json(
            self.base_url,
            "/v1/archive/standards/list",
            {"discipline": "节能绿建", "confirm_status": "pending"},
        )
        self.assertEqual(code, 200, lst_pend)
        self.assertTrue(any(i["id"] == sid and i["pending_param_count"] >= 1 for i in lst_pend["items"]))

        # Batch confirm pending param
        code, batch_conf = _http_json(
            self.base_url,
            "/v1/archive/standards/confirm-params-batch",
            {"standard_id": sid, "param_ids": [pid_unconf], "confirmed": True},
        )
        self.assertEqual(code, 200, batch_conf)
        self.assertEqual(batch_conf["updated"], 1)

        # Upsert confirmed param
        code, p_up = _http_json(
            self.base_url,
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": sid,
                "param_key": "绿建星级评价控制",
                "param_type": "mandatory_clause",
                "param_val": "学校建筑应按绿色建筑二星级及以上标准设计",
                "numeric_limit": "≥ 二星级",
                "unit": "星级",
                "clause_ref": "第3.2.1条",
                "applicable_chapters": ["sec.05.2.3", "sec.08"],
                "applicable_stage": "方案设计",
                "effective_status": "active",
                "source_page": 12,
                "confirmed": True,
            },
        )
        self.assertEqual(code, 200, p_up)
        pid = p_up["param"]["id"]

        # Search params (filtered by chapter & param_type & discipline)
        code, srch = _http_json(
            self.base_url,
            "/v1/archive/standards/params/search",
            {"q": "绿建星级", "chapter": "sec.05.2.3", "param_type": "mandatory_clause", "discipline": "节能绿建"},
        )
        self.assertEqual(code, 200, srch)
        self.assertGreaterEqual(srch["total"], 1)
        self.assertEqual(srch["items"][0]["id"], sid)
        self.assertTrue(srch["items"][0]["params"])

        # LEFT JOIN check: 0-param standard MUST appear
        code, srch_zero = _http_json(
            self.base_url,
            "/v1/archive/standards/params/search",
            {"q": "GB 50189-2005", "status": "all"},
        )
        self.assertEqual(code, 200, srch_zero)
        self.assertIn("std-zero-param", [i["id"] for i in srch_zero["items"]])

        # Delete params & delete standard
        _http_json(self.base_url, "/v1/archive/standards/params/delete", {"param_id": pid_unconf})
        code, del_p = _http_json(self.base_url, "/v1/archive/standards/params/delete", {"param_id": pid})
        self.assertEqual(code, 200, del_p)
        code, del_s = _http_json(self.base_url, "/v1/archive/standards/delete", {"id": sid})
        self.assertEqual(code, 200, del_s)

        # Report-as-standard interception returns HTTP 400 in sync ingest-files
        if JT_DOCX.exists():
            fake_rep_std = self.ws / "standards" / "误传学校项目可行性研究报告.docx"
            shutil.copy2(JT_DOCX, fake_rep_std)
            code, err_rep = _http_json(
                self.base_url,
                "/v1/archive/standards/ingest-files",
                {"file_paths": [str(fake_rep_std)], "async": False, "run_ai": False},
            )
            self.assertEqual(code, 400, err_rep)
            self.assertIn("可行性研究报告", err_rep.get("error") or err_rep.get("detail") or "")

    def test_02_reports_batch_update_chunk_block_reingest_and_grouped_benchmarks(self):
        if not SHUFE_DOCX.exists():
            self.skipTest(f"Sample docx missing: {SHUFE_DOCX}")
        dst = self.ws / "uploads" / SHUFE_DOCX.name
        shutil.copy2(SHUFE_DOCX, dst)

        code, job_resp = _http_json(
            self.base_url,
            "/v1/archive/reports/ingest-files",
            {"file_paths": [str(dst)], "async": True, "use_ai": False},
        )
        self.assertEqual(code, 200, job_resp)
        st = self._poll_job(job_resp["job_id"])
        self.assertEqual(st["status"], "completed", st)

        code, r_list = _http_json(self.base_url, "/v1/archive/reports/list", {})
        self.assertEqual(code, 200, r_list)
        self.assertEqual(len(r_list["items"]), 1)
        rep = r_list["items"][0]
        rid = rep["id"]
        self.assertEqual(rep["region"], "上海市")
        self.assertEqual(rep["industry"], "高校科研")
        self.assertFalse(rep["name"].startswith("2"))

        code, det = _http_json(self.base_url, "/v1/archive/reports/detail", {"id": rid})
        self.assertEqual(code, 200, det)
        self.assertTrue(det["reference_chunks"])

        # Benchmarks default gating: only_archived=True excludes unarchived report
        code, bm_def = _http_json(self.base_url, "/v1/archive/benchmarks/list", {})
        self.assertEqual(code, 200, bm_def)
        self.assertEqual(bm_def["items"], [], f"Unarchived benchmarks leaked into default list: {bm_def}")

        # Admin benchmarks view with only_archived=False returns grouped benchmarks + candidates/conflicts
        code, bm = _http_json(self.base_url, "/v1/archive/benchmarks/list", {"only_archived": False})
        self.assertEqual(code, 200, bm)
        self.assertTrue(bm["items"])
        self.assertIn("candidates", bm["items"][0])
        self.assertIn("conflicts", bm["items"][0])
        self.assertTrue(bm["groups"])
        grp = bm["groups"][0]
        self.assertEqual(grp["industry"], "高校科研")
        col_keys = [c["key"] for c in grp["columns"]]
        self.assertIn("research_m2", col_keys)
        self.assertIn("demolition_m2", col_keys)

        # Reference search default only_confirmed=True hides unconfirmed chunks
        code, ref_hidden = _http_json(
            self.base_url,
            "/v1/archive/reference/search",
            {"query": "建筑设计", "canonical_section": "sec.05", "top_k": 2},
        )
        self.assertEqual(code, 200, ref_hidden)
        self.assertEqual(ref_hidden.get("items", []), [], "Unconfirmed chunks leaked into default reference/search")

        # Update report -> locks manual_locked=1
        code, upd_r = _http_json(
            self.base_url,
            "/v1/archive/reports/update",
            {"id": rid, "name": "上财科研中心测试修订"},
        )
        self.assertEqual(code, 200, upd_r)
        self.assertEqual(upd_r["report"]["name"], "上财科研中心测试修订")
        self.assertTrue(upd_r["report"]["manual_locked"])

        # Update chunk (also verify newline-only splitting preserves commas inside lines)
        ch = det["reference_chunks"][0]
        code, upd_c = _http_json(
            self.base_url,
            "/v1/archive/reports/update-chunk",
            {
                "id": ch["id"],
                "sanitized_text": ch["sanitized_text"] + "\n（E2E测试微调）",
                "structure": "1. 背景定位，含区位条件\n2. 指标收敛, 含投资估算",
                "dimensions": "建设规模，含地上/地下\n选址约束, 含红线退距",
                "tables": "指标表（单位：㎡, 万元）",
                "confirmed": True,
            },
        )
        self.assertEqual(code, 200, upd_c)
        self.assertIn("E2E测试微调", upd_c["chunk"]["sanitized_text"])
        self.assertEqual(
            upd_c["chunk"]["structure"],
            ["1. 背景定位，含区位条件", "2. 指标收敛, 含投资估算"],
        )
        self.assertEqual(
            upd_c["chunk"]["dimensions"],
            ["建设规模，含地上/地下", "选址约束, 含红线退距"],
        )
        self.assertEqual(upd_c["chunk"]["tables"], ["指标表（单位：㎡, 万元）"])

        # Confirming report shell without confirm_chunks=True must NOT auto-confirm remaining chunks
        code, conf_rep = _http_json(self.base_url, "/v1/archive/reports/confirm", {"id": rid, "archived": True})
        self.assertEqual(code, 200, conf_rep)
        self.assertTrue(conf_rep["archived"])
        code, det_after_conf = _http_json(self.base_url, "/v1/archive/reports/detail", {"id": rid})
        unconf_after = [c for c in det_after_conf["reference_chunks"] if not c["confirmed"]]
        self.assertTrue(unconf_after, "reports/confirm silently auto-confirmed chunks without confirm_chunks=True")

        # Now default benchmarks/list includes the archived report
        code, bm_arch = _http_json(self.base_url, "/v1/archive/benchmarks/list", {})
        self.assertEqual(code, 200, bm_arch)
        self.assertEqual(len(bm_arch["items"]), 1)

        # Reusable blocks MUST default to confirmed=False; confirm-block confirms one
        if det["reusable_blocks"]:
            self.assertTrue(all(not b["confirmed"] for b in det["reusable_blocks"]), "reusable_blocks must default confirmed=False")
            blk = det["reusable_blocks"][0]
            code, upd_b = _http_json(
                self.base_url,
                "/v1/archive/reports/update-block",
                {"id": blk["id"], "template_text": blk["template_text"] + "\n（块测试）"},
            )
            self.assertEqual(code, 200, upd_b)
            self.assertIn("块测试", upd_b["block"]["template_text"])
            code, cb = _http_json(
                self.base_url,
                "/v1/archive/reports/confirm-block",
                {"block_id": blk["id"], "confirmed": True},
            )
            self.assertEqual(code, 200, cb)
            self.assertTrue(cb["confirmed"])

        # Confirm a sec.05 chunk so reference/search(canonical_section="sec.05") finds it
        sec05_chunks = [c for c in det_after_conf["reference_chunks"] if c.get("canonical_section", "").startswith("sec.05")]
        if sec05_chunks:
            _http_json(
                self.base_url,
                "/v1/archive/reports/confirm-chunk",
                {"chunk_id": sec05_chunks[0]["id"], "confirmed": True},
            )

        # Reference search returns confirmed chunks
        code, ref_s = _http_json(
            self.base_url,
            "/v1/archive/reference/search",
            {"query": "建筑设计", "canonical_section": "sec.05", "top_k": 2},
        )
        self.assertEqual(code, 200, ref_s)
        self.assertTrue(ref_s.get("items"))
        self.assertTrue(ref_s.get("results"))

        # Confirm chunk & batch confirm chunks
        if len(det["reference_chunks"]) >= 2:
            c2_id = det["reference_chunks"][1]["id"]
            code, cc = _http_json(self.base_url, "/v1/archive/reports/confirm-chunk", {"chunk_id": c2_id, "confirmed": True})
            self.assertEqual(code, 200, cc)
            self.assertTrue(cc["confirmed"])
            code, ccb = _http_json(self.base_url, "/v1/archive/reports/confirm-chunks-batch", {"report_id": rid, "chunk_ids": [c2_id], "confirmed": False})
            self.assertEqual(code, 200, ccb)
            self.assertEqual(ccb["updated"], 1)

        # Reingest resets manual_locked and restores parsed title
        code, re_r = _http_json(
            self.base_url,
            "/v1/archive/reports/reingest",
            {"id": rid, "use_ai": False},
        )
        self.assertEqual(code, 200, re_r)
        self.assertNotEqual(re_r["name"], "上财科研中心测试修订")

        # Delete report
        code, del_r = _http_json(self.base_url, "/v1/archive/reports/delete", {"id": rid})
        self.assertEqual(code, 200, del_r)

    def test_03_path_boundary_and_job_terminal_states(self):
        # 1. Path boundary: sibling prefix workspace_other must be rejected by /v1/archive/preview
        sibling_ws = self.root / "workspace_other"
        sibling_ws.mkdir(parents=True, exist_ok=True)
        secret_file = sibling_ws / "secret.pdf"
        secret_file.write_bytes(_make_minimal_pdf("Secret"))
        code, prev_res = _http_json(
            self.base_url,
            "/v1/archive/preview",
            {"file_path": str(secret_file)},
        )
        self.assertEqual(code, 400, prev_res)

        # Sibling dir standards_other must NOT be unlinked by standards/delete
        sib_std_dir = self.ws / "standards_other"
        sib_std_dir.mkdir(parents=True, exist_ok=True)
        sib_pdf = sib_std_dir / "keep_me.pdf"
        sib_pdf.write_bytes(_make_minimal_pdf("GB 88888-2026 Sibling"))
        code, ing_sib = _http_json(
            self.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(sib_pdf)], "async": False, "run_ai": False},
        )
        self.assertEqual(code, 200, ing_sib)
        sid_sib = ing_sib["results"][0]["standard_id"]
        code, del_sib = _http_json(self.base_url, "/v1/archive/standards/delete", {"id": sid_sib})
        self.assertEqual(code, 200, del_sib)
        self.assertTrue(sib_pdf.exists(), "standards/delete unlinked file in sibling standards_other dir!")

        # 2. Unsupported & missing paths in standards/ingest-files must finish cleanly as failed/partial_error
        bad_txt = self.ws / "standards" / "bad.txt"
        bad_txt.write_text("not a pdf", encoding="utf-8")
        missing_pdf = self.ws / "standards" / "missing.pdf"
        good_pdf = self.ws / "standards" / "valid_mix.pdf"
        good_pdf.write_bytes(_make_minimal_pdf("GB 77777-2026 Valid Mix"))

        code, j_all_bad = _http_json(
            self.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(bad_txt), str(missing_pdf)], "async": True, "run_ai": False},
        )
        self.assertEqual(code, 200, j_all_bad)
        st_bad = self._poll_job(j_all_bad["job_id"])
        self.assertEqual(st_bad["status"], "failed", st_bad)
        self.assertEqual(st_bad["done_files"], 2)
        for f in st_bad["files"]:
            self.assertEqual(f["status"], "error", f)
            self.assertEqual(f["progress"], 100)

        code, j_mix = _http_json(
            self.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(good_pdf), str(bad_txt)], "async": True, "run_ai": False},
        )
        self.assertEqual(code, 200, j_mix)
        st_mix = self._poll_job(j_mix["job_id"])
        self.assertEqual(st_mix["status"], "partial_error", st_mix)
        self.assertEqual(st_mix["done_files"], 2)
        statuses = {Path(f["file_path"]).name: f["status"] for f in st_mix["files"]}
        self.assertEqual(statuses["valid_mix.pdf"], "done")
        self.assertEqual(statuses["bad.txt"], "error")

    def test_04_jiangtaixiang_r2_r3_citations_facts_lint_action_and_rules(self):
        if not JT_DOCX.exists():
            self.skipTest(f"Jiangtaixiang sample missing: {JT_DOCX}")
        # Seed DB-driven repealed 1283号 & partial GB 50016-2014
        conn = sqlite3.connect(self.db_path)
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
        dst = self.ws / "uploads" / JT_DOCX.name
        shutil.copy2(JT_DOCX, dst)

        code, ing = _http_json(
            self.base_url,
            "/v1/archive/reports/ingest",
            {"file_path": str(dst), "use_ai": False},
            timeout=120,
        )
        self.assertEqual(code, 200, ing)
        rid = ing["report_id"]

        code, det = _http_json(self.base_url, "/v1/archive/reports/detail", {"id": rid})
        self.assertEqual(code, 200, det)
        self.assertTrue(det["report_tables"])
        self.assertTrue(det["facts"])
        self.assertEqual(len(det["comments"]), 17)
        self.assertGreaterEqual(det["fact_counts"]["total"], 50)
        self.assertIn("yellow", det["fact_counts"]["by_highlight_color"])
        self.assertIn("green", det["fact_counts"]["by_highlight_color"])
        self.assertIn("cyan", det["fact_counts"]["by_highlight_color"])
        self.assertTrue(det["citations"])
        self.assertTrue(det["candidates"])
        self.assertTrue(det["conflicts"])
        self.assertTrue(det["has_conflicts"])
        self.assertTrue(det["lint_issues"])
        self.assertIsInstance(det["lint_issues"][0].get("flagged_refs"), list)
        self.assertIn(det["lint_issues"][0].get("check_category"), ("同一结果两处", "口径与归属", "章节因果与约束", "依据"))

        # Benchmarks for 教育设施 include above_m2 and below_m2 right after gfa_m2
        code, bm = _http_json(self.base_url, "/v1/archive/benchmarks/list", {"only_archived": False})
        self.assertEqual(code, 200, bm)
        edu_grp = [g for g in bm["groups"] if g["industry"] == "教育设施"][0]
        col_keys = [c["key"] for c in edu_grp["columns"]]
        gfa_idx = col_keys.index("gfa_m2")
        self.assertEqual(col_keys[gfa_idx + 1 : gfa_idx + 3], ["above_m2", "below_m2"])
        self.assertTrue(edu_grp["items"][0]["has_conflicts"])

        # Citations & reconcile-citations: 1283号文 is flagged repealed
        code, cits = _http_json(self.base_url, "/v1/archive/reports/citations", {"report_id": rid, "match_status": "repealed"})
        self.assertEqual(code, 200, cits)
        self.assertTrue(any("1283" in (c.get("raw_code") or "") for c in cits["items"]))
        code, rec = _http_json(self.base_url, "/v1/archive/reports/reconcile-citations", {"report_id": rid})
        self.assertEqual(code, 200, rec)
        self.assertGreaterEqual(rec["summary"]["by_status"].get("repealed", 0), 1)

        # Facts filter & update-fact
        code, f_list = _http_json(self.base_url, "/v1/archive/reports/facts", {"report_id": rid, "fact_kind": "comment"})
        self.assertEqual(code, 200, f_list)
        self.assertEqual(len(f_list["items"]), 17)
        fid = f_list["items"][0]["id"]
        code, f_upd = _http_json(self.base_url, "/v1/archive/reports/update-fact", {"id": fid, "source_category": "标准规定", "confirmed": True})
        self.assertEqual(code, 200, f_upd)
        self.assertEqual(f_upd["fact"]["source_category"], "标准规定")
        self.assertTrue(f_upd["fact"]["confirmed"])

        # Lint-action updates disposition_status, quarantined, and history_reports.quarantined_count
        orig_q = det["quarantined_count"]
        q_issue = [i for i in det["lint_issues"] if i["quarantined"] == 1][0]
        code, la1 = _http_json(
            self.base_url,
            "/v1/archive/reports/lint-action",
            {"report_id": rid, "issue_id": q_issue["id"], "action": "confirm_master", "master_value": "27428.57", "note": "人工核定"},
        )
        self.assertEqual(code, 200, la1)
        self.assertEqual(la1["issue"]["disposition_status"], "confirmed_master")
        self.assertEqual(la1["issue"]["quarantined"], 0)
        self.assertEqual(la1["quarantined_count"], orig_q - 1)

        code, la2 = _http_json(
            self.base_url,
            "/v1/archive/reports/lint-action",
            {"report_id": rid, "issue_id": q_issue["id"], "action": "restore"},
        )
        self.assertEqual(code, 200, la2)
        self.assertEqual(la2["issue"]["disposition_status"], "open")
        self.assertEqual(la2["issue"]["quarantined"], 1)
        self.assertEqual(la2["quarantined_count"], orig_q)

        # Derivation rules auto-extracted & review workflow preserves non-pending across re-extract
        code, r_lst = _http_json(self.base_url, "/v1/archive/rules/list", {})
        self.assertEqual(code, 200, r_lst)
        self.assertGreaterEqual(r_lst["total"], 15)
        r01 = r_lst["items"][0]
        code, r_det = _http_json(self.base_url, "/v1/archive/rules/detail", {"id": r01["id"]})
        self.assertEqual(code, 200, r_det)
        self.assertEqual(r_det["rule"]["rule_code"], r01["rule_code"])

        code, r_rev = _http_json(
            self.base_url,
            "/v1/archive/rules/review",
            {"id": r01["id"], "action": "approve", "reviewer": "测试专家", "review_comment": "核对无误"},
        )
        self.assertEqual(code, 200, r_rev)
        self.assertEqual(r_rev["rule"]["expert_status"], "approved")

        code, r_upd = _http_json(
            self.base_url,
            "/v1/archive/rules/update",
            {"id": r01["id"], "basis_clause": "3.1（修订测试）"},
        )
        self.assertEqual(code, 200, r_upd)
        self.assertEqual(r_upd["rule"]["basis_clause"], "3.1（修订测试）")

        code, r_ext = _http_json(self.base_url, "/v1/archive/rules/extract", {"report_id": rid, "use_ai": False})
        self.assertEqual(code, 200, r_ext)
        code, r_det2 = _http_json(self.base_url, "/v1/archive/rules/detail", {"id": r01["id"]})
        self.assertEqual(r_det2["rule"]["expert_status"], "approved", "rules/extract overwrote approved review!")

        code, r_wdr = _http_json(self.base_url, "/v1/archive/rules/review", {"id": r01["id"], "action": "withdraw"})
        self.assertEqual(code, 200, r_wdr)
        self.assertEqual(r_wdr["rule"]["expert_status"], "pending")

        # Cleanup
        _http_json(self.base_url, "/v1/archive/reports/delete", {"id": rid})


if __name__ == "__main__":
    unittest.main()
