"""
Gate 2 Empirical Challenger Regression & Adversarial Probe Suite.

Tests boundary, path-traversal, malformed-input, standards edge cases,
SQLite WAL concurrency, and deep corpus entity-leak checks in isolated
TemporaryDirectory workspaces without mutating live archive.db.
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
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
PLUGIN_INDEX_JS = Path("/data/tianqi-1209-写作/plugins/dsh-plugin-feasi-archive/lib/index.js")
WORKSPACE_UPLOADS = Path("/data/tianqi-1209-写作/workspace/uploads")
EVAL_CORPUS_DIR = Path("/data/tianqi-1209-写作/workspace/eval_corpus")
BACKUP_SCHOOL_DIR = Path("/data/tianqi-1209-写作/client-assets-backup/学校类-可研")
LOCAL_SCHOOL_DIR = ENGINE_DIR.parent.parent / "学校类-可研"


def _first_existing(*paths: Path) -> Path:
    for p in paths:
        if p.exists():
            return p
    return paths[0]

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from db import get_conn, init_db
from server import ingest_single_report
from standards_engine import reconcile_standards_directory


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(base_url: str, path: str, payload=None, method: str = "POST", timeout: int = 30):
    data = None if method == "GET" else json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"} if method != "GET" else {}
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw}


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


def _make_minimal_xlsx(path: Path, rows) -> None:
    sheet_rows = []
    for r_i, row in enumerate(rows, 1):
        cells = []
        for c_i, val in enumerate(row):
            col = chr(65 + c_i)
            cells.append(f'<c r="{col}{r_i}" t="inlineStr"><is><t>{val}</t></is></c>')
        sheet_rows.append(f'<row r="{r_i}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(sheet_rows) + "</sheetData></worksheet>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", wb_xml)
        z.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def _snippet(blob: str, term: str) -> str:
    idx = blob.find(term)
    if idx < 0:
        return ""
    return blob[max(0, idx - 25) : idx + len(term) + 35].replace("\n", " ")


class TestUploadPathTraversalAndEdgeCases(unittest.TestCase):
    def test_lib_index_upload_path_traversal_and_malformed_headers(self):
        if not PLUGIN_INDEX_JS.exists():
            self.skipTest("Plugin index.js not found")
        node_bin = shutil.which("node") or "/root/.nvm/versions/node/v22.23.4/bin/node"
        if not Path(node_bin).exists():
            self.skipTest("Node binary not available")

        script = """
import { apply } from "/data/tianqi-1209-写作/plugins/dsh-plugin-feasi-archive/lib/index.js";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "feasi_ut_js_"));
let uploadHandler = null;
apply({
  inject(deps, fn) {
    if (deps.includes("webServer")) {
      fn({
        connection: {
          rpc: { handle() {} },
          fetch: { register(def) { if (def.path === "/api/feasi/upload") uploadHandler = def.fetch; } }
        }
      });
    }
  }
}, {
  engineUrl: "http://127.0.0.1:1",
  uploadsDir: path.join(tmp, "uploads"),
  standardsDir: path.join(tmp, "standards"),
});

async function probe(name, headers, body = "pdf-bytes") {
  const req = new Request("http://localhost/api/feasi/upload?kind=standard&defer=1", {
    method: "POST",
    headers,
    body: body === null ? undefined : body,
    duplex: "half"
  });
  const res = await uploadHandler(req);
  const data = await res.json().catch(() => ({}));
  return { name, status: res.status, data };
}

const out = [
  await probe("dotdot_rel", { "x-filename": "passwd", "x-relpath": "../etc/passwd" }),
  await probe("mid_dotdot_rel", { "x-filename": "b.pdf", "x-relpath": "a/../b.pdf" }),
  await probe("pct_dotdot_rel", { "x-filename": "b.pdf", "x-relpath": "%2e%2e%2fetc%2fpasswd" }),
  await probe("space_dotdot_rel", { "x-filename": "b.pdf", "x-relpath": "a/%20..%20/b.pdf" }),
  await probe("backslash_rel", { "x-filename": "b.pdf", "x-relpath": "a\\\\b.pdf" }),
  await probe("abs_rel", { "x-filename": "b.pdf", "x-relpath": "/etc/passwd" }),
  await probe("drive_rel", { "x-filename": "b.pdf", "x-relpath": "C:/foo.pdf" }),
  await probe("dotdot_filename", { "x-filename": ".." }),
  await probe("dot_filename", { "x-filename": "." }),
  await probe("empty_filename", { "x-filename": "" }),
  await probe("empty_body", { "x-filename": "a.pdf" }, null),
  await probe("valid_nested", { "x-filename": "a.pdf", "x-relpath": encodeURIComponent("06行业/04教育/a.pdf") }),
  await probe("bad_pct_filename", { "x-filename": "%E0%A4%A" }),
];
console.log(JSON.stringify(out));
fs.rmSync(tmp, { recursive: true, force: true });
"""
        res = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        results = {r["name"]: r for r in json.loads(res.stdout.strip().splitlines()[-1])}
        for bad in (
            "dotdot_rel", "mid_dotdot_rel", "pct_dotdot_rel", "space_dotdot_rel",
            "backslash_rel", "abs_rel", "drive_rel", "dotdot_filename", "dot_filename", "empty_body",
        ):
            self.assertEqual(results[bad]["status"], 400, f"Expected 400 for {bad}: {results[bad]}")
        self.assertEqual(results["empty_filename"]["status"], 200)
        self.assertEqual(results["empty_filename"]["data"]["fileName"], "upload.bin")
        self.assertEqual(results["valid_nested"]["status"], 200)
        self.assertIn("06行业/04教育/a.pdf", results["valid_nested"]["data"]["savedPath"])
        # Reproducible bug: malformed % in x-filename causes uncaught URIError -> HTTP 500
        self.assertLess(
            results["bad_pct_filename"]["status"],
            500,
            f"Malformed percent-encoding in x-filename returned 500: {results['bad_pct_filename']}",
        )


class TestIsolatedServerEdgeCasesAndConcurrency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_ch_srv_")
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
                c, d = _http_json(cls.base_url, "/health", method="GET", timeout=2)
                if c == 200 and d.get("ok"):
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

    def _poll_job(self, jid: str, timeout: int = 30):
        dl = time.time() + timeout
        last = {}
        while time.time() < dl:
            c, last = _http_json(self.base_url, "/v1/archive/jobs/status", {"job_id": jid})
            self.assertEqual(c, 200, last)
            if last.get("status") != "running":
                return last
            time.sleep(0.2)
        self.fail(f"Job {jid} hung in running: {last}")

    def test_malformed_reports_fail_cleanly_without_hanging(self):
        empty_docx = self.ws / "uploads" / "empty.docx"
        empty_docx.write_bytes(b"")
        corrupt_docx = self.ws / "uploads" / "corrupt.docx"
        corrupt_docx.write_bytes(b"not-a-zip")
        non_docx = self.ws / "uploads" / "plain.txt"
        non_docx.write_text("hello", encoding="utf-8")
        missing = str(self.ws / "uploads" / "does_not_exist.docx")

        for fp in (str(empty_docx), str(corrupt_docx), str(non_docx), missing):
            c, r = _http_json(
                self.base_url,
                "/v1/archive/reports/ingest-files",
                {"file_paths": [fp], "async": True, "use_ai": False},
            )
            self.assertEqual(c, 200, r)
            st = self._poll_job(r["job_id"])
            self.assertEqual(st["status"], "failed", st)
            self.assertEqual(st["done_files"], 1)
            self.assertEqual(st["files"][0]["status"], "error")

    def test_non_pdf_and_missing_standard_must_not_report_completed_with_queued_files(self):
        non_pdf = self.ws / "standards" / "readme.txt"
        non_pdf.write_text("not a pdf", encoding="utf-8")
        c, r = _http_json(
            self.base_url,
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(non_pdf)], "async": True, "run_ai": False},
        )
        self.assertEqual(c, 200, r)
        st = self._poll_job(r["job_id"])
        # Bug: standards_engine skips non-pdf without calling progress_cb -> status="completed", done=0/1, file="queued"
        self.assertEqual(st["done_files"], st["total_files"], f"Skipped standard left file incomplete: {st}")
        self.assertIn(st["status"], ("failed", "partial_error"), f"Unsupported file job marked completed: {st}")

    def test_corrupt_and_empty_pdf_must_not_silently_ingest_as_done(self):
        empty_pdf = self.ws / "standards" / "empty.pdf"
        empty_pdf.write_bytes(b"")
        corrupt_pdf = self.ws / "standards" / "corrupt.pdf"
        corrupt_pdf.write_bytes(b"%PDF-1.4\ncorrupted-payload")
        for fp in (str(empty_pdf), str(corrupt_pdf)):
            c, r = _http_json(
                self.base_url,
                "/v1/archive/standards/ingest-files",
                {"file_paths": [fp], "async": True, "run_ai": False},
            )
            self.assertEqual(c, 200, r)
            st = self._poll_job(r["job_id"])
            # Bug: pdf_extractor swallows pdfinfo/pdftotext errors -> status="completed", file="done"
            self.assertEqual(st["status"], "failed", f"Corrupt/empty PDF silently succeeded: {st}")

    def test_duplicate_upload_single_vs_relpath_and_folder_hint(self):
        pdf_bytes = _make_minimal_pdf("GB 50099-2011 School Design Code")
        p_single = self.ws / "standards" / "school_dup.pdf"
        p_single.write_bytes(pdf_bytes)
        p_folder = self.ws / "standards" / "06行业工艺专项建筑标准" / "04教育" / "school_dup.pdf"
        p_folder.parent.mkdir(parents=True, exist_ok=True)
        p_folder.write_bytes(pdf_bytes)

        _http_json(self.base_url, "/v1/archive/standards/ingest-files", {"file_paths": [str(p_single)], "async": False, "run_ai": False})
        _http_json(self.base_url, "/v1/archive/standards/ingest-files", {"file_paths": [str(p_folder)], "async": False, "run_ai": False})
        c, lst = _http_json(self.base_url, "/v1/archive/standards/list", {"q": "50099", "status": "all"})
        self.assertEqual(c, 200)
        self.assertEqual(len(lst["items"]), 1, f"Duplicate upload created multiple rows: {lst['items']}")
        # Bug: ingest_standard_files passes rel_path=p.name instead of path relative to standards root, losing folder industry hint
        self.assertIn(
            lst["items"][0]["industry"],
            ("教育设施", "教育"),
            f"Folder x-relpath industry hint lost in ingest-files: {lst['items'][0]}",
        )
        self.assertEqual(lst["items"][0]["category"], "行业工艺专项建筑标准")

    def test_manual_locked_and_confirmed_preserved_across_xlsx_reconcile(self):
        sdir = self.root / "xlsx_reconcile_std"
        sdir.mkdir(parents=True, exist_ok=True)
        db = str(self.root / "xlsx_reconcile.db")
        xlsx = sdir / "list.xlsx"
        _make_minimal_xlsx(
            xlsx,
            [
                ["序号", "名称", "文号", "发布单位", "状态", "备注"],
                ["1", "人工锁定测试规范", "GB 50002-2020", "住建部", "现行", "初始备注"],
            ],
        )
        reconcile_standards_directory(str(sdir), str(xlsx), db, run_ai=False)
        conn = get_conn(db)
        sid = conn.execute("SELECT id FROM standards").fetchone()["id"]
        with conn:
            conn.execute("UPDATE standards SET issuer='LOCKED_ISSUER', manual_locked=1 WHERE id=?", (sid,))
            conn.execute(
                "INSERT INTO standard_params (id, standard_id, param_key, param_val, confirmed, source_tier, updated_at) "
                "VALUES (?, ?, '人工确认条款', '自定义数值', 1, 'manual', '2026-01-01T00:00:00Z')",
                (f"{sid}-m-1", sid),
            )
        conn.close()

        reconcile_standards_directory(str(sdir), str(xlsx), db, run_ai=False)
        conn = get_conn(db)
        row = conn.execute("SELECT issuer, manual_locked FROM standards WHERE id=?", (sid,)).fetchone()
        pkeys = [r["param_key"] for r in conn.execute("SELECT param_key FROM standard_params WHERE standard_id=?", (sid,)).fetchall()]
        conn.close()
        self.assertEqual(row["issuer"], "LOCKED_ISSUER")
        self.assertEqual(row["manual_locked"], 1)
        self.assertIn("人工确认条款", pkeys)

    def test_zero_param_repealed_standard_search_left_join(self):
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO standards (
                    id, name, code, code_norm, code_aliases_json, category, sub_category,
                    industry, region, investment_type, issuer, publish_date, effective_date,
                    status, superseded_by, supersedes, recommended_wording,
                    applicable_chapters_json, summary, raw_note, file_path, file_linked,
                    source_mode, file_sha256, page_count, ocr_used, manual_locked, refined, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "std-ch-zero-rep", "民用建筑热工设计规范（废止测试）", "GB 50176-93",
                    "GB50176-93", json.dumps(["GB 50176-93", "GB50176-93"]), "热工", "", "通用", "全国", "通用",
                    "建设部", "1993-01-01", "1993-10-01", "repealed", "GB 50176-2016", "",
                    "已废止", json.dumps(["sec.05.2.3"]), "旧版热工", "",
                    "", 0, "excel_only", "", 0, 0, 1, 0, "2026-01-01T00:00:00Z",
                ),
            )
        conn.close()
        for q in ("GB 50176-93", "GB50176-93", "热工"):
            c, res = _http_json(self.base_url, "/v1/archive/standards/params/search", {"q": q, "status": "all"})
            self.assertEqual(c, 200, res)
            self.assertIn("std-ch-zero-rep", [i["id"] for i in res["items"]], f"0-param repealed standard missing for q={q}")

    def test_parallel_wal_concurrency_no_database_locked(self):
        errors = []

        def worker(idx: int):
            try:
                p = self.ws / "standards" / f"wal_conc_{idx}.pdf"
                p.write_bytes(_make_minimal_pdf(f"GB {61000 + idx}-2025 WAL Concurrency {idx}"))
                c1, r1 = _http_json(
                    self.base_url,
                    "/v1/archive/standards/ingest-files",
                    {"file_paths": [str(p)], "async": False, "run_ai": False},
                    timeout=30,
                )
                if c1 != 200 or not r1.get("ok"):
                    errors.append(f"w{idx} ingest: {c1} {r1}")
                    return
                sid = r1["results"][0]["standard_id"]
                c2, r2 = _http_json(
                    self.base_url,
                    "/v1/archive/standards/update",
                    {"id": sid, "summary": f"wal_sum_{idx}"},
                    timeout=30,
                )
                if c2 != 200 or not r2.get("ok"):
                    errors.append(f"w{idx} update: {c2} {r2}")
                c3, r3 = _http_json(
                    self.base_url,
                    "/v1/archive/standards/params/upsert",
                    {"standard_id": sid, "param_key": f"pk_{idx}", "param_val": f"pv_{idx}", "confirmed": True},
                    timeout=30,
                )
                if c3 != 200 or not r3.get("ok"):
                    errors.append(f"w{idx} upsert: {c3} {r3}")
                c4, r4 = _http_json(
                    self.base_url,
                    "/v1/archive/standards/params/search",
                    {"q": str(61000 + idx)},
                    timeout=30,
                )
                if c4 != 200 or r4.get("total", 0) < 1:
                    errors.append(f"w{idx} search: {c4} {r4}")
            except Exception as e:
                errors.append(f"w{idx} exc: {e}")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [], f"Concurrent WAL failures: {errors}")


class TestCorpusDeepEntityLeakAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_ch_corp_")
        cls.db_path = str(Path(cls.tmpdir.name) / "corpus.db")
        init_db(cls.db_path)

        candidates = {
            "jiangtai": _first_existing(
                WORKSPACE_UPLOADS / "1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
                BACKUP_SCHOOL_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
                EVAL_CORPUS_DIR / "jiangtai_2025.docx",
                LOCAL_SCHOOL_DIR / "朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx",
            ),
            "shufe": _first_existing(
                WORKSPACE_UPLOADS / "1796828236192-2上海财经大学中山北一路校区大数据研究中心可行性研究报告（还原稿）.docx",
                EVAL_CORPUS_DIR / "shufe.docx",
            ),
            "cywgy": _first_existing(
                BACKUP_SCHOOL_DIR / "可研-朝阳外国语20220919.docx",
                EVAL_CORPUS_DIR / "cywgy_2022.docx",
                LOCAL_SCHOOL_DIR / "可研-朝阳外国语20220919.docx",
            ),
            "cysyxx": _first_existing(
                BACKUP_SCHOOL_DIR / "可研-朝阳实验小学20230331.docx",
                EVAL_CORPUS_DIR / "cysyxx_2023.docx",
                LOCAL_SCHOOL_DIR / "可研-朝阳实验小学20230331.docx",
            ),
        }
        cls.results = {}
        for k, p in candidates.items():
            if not p.exists():
                continue
            cls.results[k] = ingest_single_report(str(p), cls.db_path, force_reingest=True, use_ai=False)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmpdir", None) is not None:
            cls.tmpdir.cleanup()

    def _get_blob_and_rows(self, key: str):
        rid = self.results[key]["report_id"]
        conn = get_conn(self.db_path)
        rep = conn.execute("SELECT * FROM history_reports WHERE id=?", (rid,)).fetchone()
        chunks = conn.execute("SELECT * FROM reference_chunks WHERE report_id=?", (rid,)).fetchall()
        blocks = conn.execute("SELECT * FROM reusable_blocks WHERE report_id=?", (rid,)).fetchall()
        issues = conn.execute("SELECT * FROM report_lint_issues WHERE report_id=?", (rid,)).fetchall()
        conn.close()
        blob = "\n".join([c["sanitized_text"] for c in chunks] + [b["template_text"] for b in blocks])
        return rep, chunks, blocks, issues, blob

    def test_structural_and_quarantine_invariants_across_all_4_reports(self):
        loaded = [k for k in ("jiangtai", "shufe", "cywgy", "cysyxx") if k in self.results]
        if not loaded:
            self.skipTest("No corpus report files available")
        for k in loaded:
            rep, chunks, blocks, issues, blob = self._get_blob_and_rows(k)
            self.assertTrue(chunks, f"No chunks for {k}")
            for c in chunks:
                title = c["title"]
                self.assertIsNone(re.match(r"^\d+(?:\.\d+)*\s+\d+(?:\.\d+)*", title), f"Double numbering: {title}")
                self.assertNotEqual(c["structure_json"], c["dimensions_json"], f"structure == dimensions in {title}")
                if "自然条件" in title:
                    self.assertNotIn("2.1", c["dimensions_json"] + c["structure_json"])
            self.assertIsNone(re.search(r"〔E\d+〕|\[E\d+\]|〔P-|\$\$|【待补充", blob), f"Trace artifact leaked in {k}")
            self.assertNotIn("技术部技术部", blob)
            self.assertNotIn("项目建设领导小组项目建设领导小组", blob)
            for bad in ("病房", "诊察室", "机申工程", "13928.01", "16087.30"):
                self.assertNotIn(bad, blob, f"Dirty/conflict leak {bad} in {k}")
            for iss in issues:
                self.assertNotIn("附录", iss["location"], f"Appendix false positive in {k}: {dict(iss)}")

    def test_jiangtai_sensitive_entity_and_area_delexicalization(self):
        if "jiangtai" not in self.results:
            self.skipTest("Jiangtai corpus file not found")
        _, _, _, _, blob = self._get_blob_and_rows("jiangtai")
        # Bug: road-prefix chopping leaves 驼房营 / 酒仙桥; area regex misses 上限为19200m2 / 最大计容面积19200 ㎡
        for leak in ("将台乡", "朝阳区", "1016-031", "日坛中学", "东润分校", "28个月", "2025年9月", "3519.01", "酒仙桥", "驼房营", "19200"):
            self.assertNotIn(leak, blob, f"Entity/number leak '{leak}' in Jiangtai: ...{_snippet(blob, leak)}...")

    def test_shufe_trace_review_and_entity_delexicalization(self):
        if "shufe" not in self.results:
            self.skipTest("SHUFE corpus file not found")
        _, _, _, _, blob = self._get_blob_and_rows("shufe")
        for leak in ("上海财经大学", "中山北一路", "大数据研究中心", "第五教学楼", "虹口区", "统计与管理学院", "13973.38", "2758"):
            self.assertNotIn(leak, blob, f"Entity leak '{leak}' in SHUFE: ...{_snippet(blob, leak)}...")
        # Bug: clean_trace_artifacts only strips 依据复核 when preceded by emoji
        self.assertNotIn("依据复核", blob, f"Unstripped '依据复核' trace note in SHUFE: ...{_snippet(blob, '依据复核')}...")

    def test_chaoyang_wgy_and_syxx_nearby_entities_and_stopword_leak(self):
        if "cywgy" not in self.results or "cysyxx" not in self.results:
            self.skipTest("Chaoyang WGY/SYXX corpus files not found")
        _, _, _, _, blob_wgy = self._get_blob_and_rows("cywgy")
        for leak in ("朝阳外国语", "朝阳区", "慧忠里小学", "北苑中学"):
            self.assertNotIn(leak, blob_wgy, f"Entity leak '{leak}' in Chaoyang WGY: ...{_snippet(blob_wgy, leak)}...")

        rep_syxx, _, _, _, blob_syxx = self._get_blob_and_rows("cysyxx")
        emap = json.loads(rep_syxx["entity_map_json"])
        self.assertNotIn("分区", emap.get("districts_and_plots", []), "Generic word '分区' polluted entity_map")
        for leak in ("朝阳实验小学", "朝阳区", "三里屯小学", "柳芳北里西区"):
            self.assertNotIn(leak, blob_syxx, f"Entity leak '{leak}' in Chaoyang SYXX: ...{_snippet(blob_syxx, leak)}...")


class TestR1R3ChallengerRegressions(unittest.TestCase):
    """Gate 2 Challenger regressions for R1-R3 (extractors, ai_queue RBAC, batch gate)."""

    def test_create_extractor_rejects_invalid_regex_and_non_ascii_empty_id(self):
        import extractor_engine as ee

        with tempfile.TemporaryDirectory(prefix="feasi_ch_ext_") as tmp:
            db_path = str(Path(tmp) / "test.db")
            init_db(db_path)
            conn = get_conn(db_path)
            try:
                # 1. Invalid regex in create_extractor must raise SchemaValidationError just like save_extractor_draft/import_yaml
                with self.assertRaises(ee.SchemaValidationError):
                    ee.create_extractor(
                        conn,
                        {
                            "id": "rep-bad-regex",
                            "kind": "report",
                            "name": "Bad Regex Create",
                            "parent_id": "rep-gov",
                            "inherit_mode": "inherit",
                            "config": {
                                "rules": {
                                    "outline": [
                                        {
                                            "id": "r-bad-re",
                                            "when": [
                                                {
                                                    "subject": "heading_text",
                                                    "op": "匹配正则",
                                                    "values": ["[unclosed"],
                                                }
                                            ],
                                            "then": {"action": "map_section", "target": "sec.01"},
                                        }
                                    ]
                                }
                            },
                        },
                    )

                # 2. Purely non-ASCII custom id must fall back to generated non-empty id, never ""
                res = ee.create_extractor(
                    conn,
                    {
                        "id": "纯中文",
                        "kind": "report",
                        "name": "Non-ASCII ID",
                        "parent_id": "rep-gov",
                    },
                )
                self.assertTrue(
                    res["extractor"]["id"],
                    f"create_extractor generated empty id: {res['extractor']!r}",
                )
            finally:
                conn.close()

    def test_publish_extractor_syncs_parent_id_when_extends_changed_in_yaml(self):
        import extractor_engine as ee

        with tempfile.TemporaryDirectory(prefix="feasi_ch_pub_") as tmp:
            db_path = str(Path(tmp) / "test.db")
            init_db(db_path)
            conn = get_conn(db_path)
            try:
                ee.create_extractor(
                    conn,
                    {"id": "ext-reparent", "kind": "report", "name": "Reparent Test", "parent_id": "rep-gov"},
                )
                yaml_txt = "id: ext-reparent\nkind: report\nname: Reparent Test\nextends: rep-edu\n"
                ee.import_extractor_yaml(conn, yaml_txt, extractor_id="ext-reparent", save_to_draft=True)
                ee.publish_extractor(conn, "ext-reparent", reextract_strategy="none", run_ai=False, db_path=db_path)

                row = conn.execute("SELECT parent_id FROM extractors WHERE id='ext-reparent'").fetchone()
                self.assertEqual(row["parent_id"], "rep-edu", "publish_extractor did not sync extractors.parent_id")
                eff = ee.resolve_effective_extractor(conn, "ext-reparent", use_draft=False)
                self.assertTrue(
                    any(f.get("key") == "classes" for f in eff.get("fields", [])),
                    "Reparented extractor failed to inherit rep-edu fields after publish",
                )
            finally:
                conn.close()

    def test_paid_batch_gate_respects_zero_threshold(self):
        import ai_queue as aq
        import extractor_engine as ee

        with tempfile.TemporaryDirectory(prefix="feasi_ch_gate_") as tmp:
            db_path = str(Path(tmp) / "test.db")
            init_db(db_path)
            conn = get_conn(db_path)
            try:
                eff = ee.resolve_effective_extractor(conn, "rep-gov")
                eff["ai"]["paid_batch_confirm_over"] = 0
                eff["ai"]["steps"][0]["model_ref"] = "deepseek_chat"
                gate = aq.check_paid_batch_gate(conn, eff, doc_count=1, confirm_paid_ai=False)
                self.assertTrue(gate["requires_confirm"], "paid_batch_confirm_over=0 should require confirm for doc_count=1")
            finally:
                conn.close()

    def test_ai_queue_job_id_only_must_not_bypass_space_rbac(self):
        from server import handle_api

        with tempfile.TemporaryDirectory(prefix="feasi_ch_rb_") as tmp:
            db_path = str(Path(tmp) / "test.db")
            old_db = os.environ.get("FEASI_ARCHIVE_DB")
            try:
                init_db(db_path)
                conn = get_conn(db_path)
                with conn:
                    conn.execute(
                        """
                        INSERT INTO history_reports (
                            id, name, file_path, file_sha256, space_type, space_id, owner_user, ai_status, updated_at
                        ) VALUES ('rep-tianqi-priv', 'Tianqi Private', '/tmp/fake.docx', 'deadbeef', 'personal', '', 'tianqi', 'awaiting_confirm', '2026-12-10T00:00:00Z')
                        """
                    )
                    conn.execute(
                        """
                        INSERT INTO ingest_jobs (
                            job_id, job_type, status, total_files, done_files, files_json,
                            requires_paid_ai_confirm, paid_models_json, awaiting_doc_ids_json, doc_count,
                            created_at, updated_at
                        ) VALUES ('job-tianqi-1', 'reports_batch', 'completed', 1, 1, '[]', 1, '[]', '["rep-tianqi-priv"]', 1, '2026-12-10T00:00:00Z', '2026-12-10T00:00:00Z')
                        """
                    )
                conn.close()

                import server as srv
                orig_default_db = srv.DEFAULT_DB_PATH
                srv.DEFAULT_DB_PATH = db_path
                try:
                    user1_actor = {"username": "user1", "is_admin": False, "department_ids": ["dept-edu"], "project_ids": ["proj-chaoyang"]}
                    with self.assertRaises(PermissionError):
                        handle_api("/v1/archive/ai-queue/skip", {"kind": "report", "job_id": "job-tianqi-1", "_actor": user1_actor})
                finally:
                    srv.DEFAULT_DB_PATH = orig_default_db
            finally:
                if old_db is not None:
                    os.environ["FEASI_ARCHIVE_DB"] = old_db


if __name__ == "__main__":
    unittest.main(verbosity=2)
