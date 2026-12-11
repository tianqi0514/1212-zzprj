# -*- coding: utf-8 -*-
"""
Black-Box Acceptance & Regression Tests for §8.1 Items 3 & 4:
- 2-worker concurrent ai_queue & run_ai=False/use_ai=False skip
- Crash recovery (running -> queued/failed on startup)
- ai_refine_cache hit/miss deduplication with full cache key (vision_mode, pages, fields_schema_hash, prompt_hash)
- Report L2 ner re-sanitizing reference_chunks/reusable_blocks before skeleton
- Invalid/disabled model_ref fallback to default enabled model (& all-disabled failure)
- Paid external model batch >5 docs interception (async=False & async=True jobs/status, confirm/skip/retry) vs free local non-interception
- standards_engine source_page >= 1 preservation (never reset to 0)
- preview-pdf LibreOffice conversion + .preview_cache/pdf/<sha256>.pdf cache hit + concurrent lock/atomic write + 422 fallback

Strictly isolated:
- Uses tempfile.TemporaryDirectory() SQLite DB & workspace root.
- Zero real paid external LLM calls (uses a local mock OpenAI HTTP server).
- Python >= 3.8 compatible.
"""

from __future__ import annotations

import hashlib
import json
import os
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
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

ADMIN_ACTOR = {"username": "tianqi", "is_admin": True, "department_ids": [], "project_ids": [], "permissions": ["*"]}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _has_working_soffice() -> bool:
    soffice = shutil.which("soffice")
    if not soffice:
        return False
    try:
        proc = subprocess.run(
            [soffice, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _http_json(
    base_url: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    method: str = "POST",
    timeout: int = 60,
) -> Tuple[int, Dict[str, Any]]:
    url = f"{base_url}{path}"
    data = None if method == "GET" else json.dumps(payload if payload is not None else {}, ensure_ascii=False).encode("utf-8")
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


def _make_minimal_pdf(lines_per_page: List[str]) -> bytes:
    page_objs = []
    kids = []
    next_id = 3
    for line in lines_per_page:
        page_id = next_id
        content_id = next_id + 1
        font_id = next_id + 2
        next_id += 3
        kids.append(f"{page_id} 0 R")
        safe_line = line.replace("(", "[").replace(")", "]")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe_line}) Tj ET".encode("latin1", errors="replace")
        page_objs.append(
            (
                page_id,
                f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>\nendobj\n".encode("ascii"),
            )
        )
        page_objs.append(
            (
                content_id,
                f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                + stream
                + b"\nendstream\nendobj\n",
            )
        )
        page_objs.append(
            (
                font_id,
                f"{font_id} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n".encode("ascii"),
            )
        )

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(lines_per_page)} >>\nendobj\n".encode("ascii"),
    ]
    for _, content in page_objs:
        objs.append(content)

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


def _make_docx_with_gray_block(path: Path, paragraphs: List[str], gray_text: str) -> Path:
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    parts = [f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in paragraphs]
    parts.append(
        f'<w:p><w:r><w:rPr><w:highlight w:val="lightGray"/></w:rPr>'
        f"<w:t>{escape(gray_text)}</w:t></w:r></w:p>"
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w_ns}"><w:body>{"".join(parts)}</w:body></w:document>'
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", rels_xml)
        z.writestr("word/document.xml", doc_xml)
    return path


class _MockLLMServer:
    """Thread-safe local OpenAI-compatible mock server tracking concurrency, step order, and call counts."""

    def __init__(self) -> None:
        self.port = _find_free_port()
        self.lock = threading.Lock()
        self.active = 0
        self.max_concurrent = 0
        self.delay_sec = 0.0
        self.call_count = 0
        self.recorded_steps: List[str] = []
        self.sensitive_entity_to_flag = "星耀测试中学专属名称"
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req_body = json.loads(raw.decode("utf-8"))
                except Exception:
                    req_body = {}
                prompt_text = json.dumps(req_body.get("messages") or [], ensure_ascii=False)

                with outer.lock:
                    outer.call_count += 1
                    outer.active += 1
                    if outer.active > outer.max_concurrent:
                        outer.max_concurrent = outer.active
                    is_ner = ("敏感专名实体识别" in prompt_text or "org_names" in prompt_text)
                    is_skeleton = (
                        not is_ner
                        and (
                            "微观论证结构" in prompt_text
                            or "智库资产提纯专家" in prompt_text
                            or "skeleton" in prompt_text.lower()
                        )
                    )
                    is_derive = (
                        not is_ner
                        and not is_skeleton
                        and ("推导" in prompt_text or "formula" in prompt_text.lower() or "derive" in prompt_text.lower())
                    )
                    if is_ner:
                        outer.recorded_steps.append("ner")
                    elif is_skeleton:
                        outer.recorded_steps.append("skeleton")
                    elif is_derive:
                        outer.recorded_steps.append("derive")
                    else:
                        outer.recorded_steps.append("other")

                try:
                    if outer.delay_sec > 0:
                        time.sleep(outer.delay_sec)

                    if is_ner:
                        content_obj = {
                            "org_names": [outer.sensitive_entity_to_flag],
                            "campus_and_centers": [],
                            "buildings": [],
                            "districts_and_plots": [],
                            "nearby_schools": [],
                            "roads": [],
                        }
                    elif is_skeleton:
                        content_obj = {
                            "sanitized_text": "本项目为<建设单位>新建校区工程，建设规模合理。",
                            "structure": ["总体要求", "教学功能布局"],
                            "dimensions": ["办学规模", "建筑布局"],
                            "tables": ["主要建设指标表"],
                            "wording_patterns": ["结合项目需求合理确定功能分区"],
                        }
                    elif is_derive:
                        content_obj = {"rules": []}
                    elif "元信息" in prompt_text or "issuer" in prompt_text or "meta" in prompt_text.lower():
                        content_obj = {
                            "issuer": "住房和城乡建设部",
                            "summary": "mock standard meta summary",
                            "applicable_chapters": ["sec.05.2.3"],
                        }
                    else:
                        content_obj = {
                            "params": [
                                {
                                    "param_key": "MockAI条文限值",
                                    "param_type": "numeric_limit",
                                    "param_val": "<=24m",
                                    "numeric_limit": "24",
                                    "unit": "m",
                                    "clause_ref": "3.2.1",
                                    "source_page": 2,
                                    "excerpt": "Mock AI excerpt on page 2",
                                    "applicable_chapters": ["sec.05.2.3"],
                                }
                            ]
                        }

                    resp = json.dumps(
                        {
                            "id": "chatcmpl-mock",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": json.dumps(content_obj, ensure_ascii=False),
                                    },
                                }
                            ],
                            "usage": {"total_tokens": 42},
                        },
                        ensure_ascii=False,
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(resp)))
                    self.end_headers()
                    self.wfile.write(resp)
                finally:
                    with outer.lock:
                        outer.active -= 1

        self._srv = ThreadingHTTPServer(("127.0.0.1", self.port), _Handler)
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def reset_stats(self, delay_sec: float = 0.0) -> None:
        with self.lock:
            self.active = 0
            self.max_concurrent = 0
            self.call_count = 0
            self.recorded_steps = []
            self.delay_sec = delay_sec

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()


class _IsolatedEngineHarness:
    def __init__(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_q_file_")
        self.root = Path(self.tmpdir.name)
        self.ws = self.root / "workspace"
        (self.ws / "standards").mkdir(parents=True, exist_ok=True)
        (self.ws / "uploads").mkdir(parents=True, exist_ok=True)
        self.db_path = self.ws / "archive.db"
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc: Optional[subprocess.Popen] = None

    def start(self) -> None:
        env = os.environ.copy()
        env["FEASI_ENGINE_PORT"] = str(self.port)
        env["FEASI_ARCHIVE_DB"] = str(self.db_path)
        env["FEASI_WORKSPACE_ROOT"] = str(self.ws)
        env["DEEPSEEK_API_KEY"] = "sk-mock-env-00000000"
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
                raise RuntimeError(f"server.py exited early: {out}\n{err}")
            try:
                code, data = _http_json(self.base_url, "/health", method="GET", timeout=3)
                if code == 200 and data.get("ok"):
                    return
            except Exception:
                time.sleep(0.2)
        raise TimeoutError("server.py failed to start")

    def restart(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.start()

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.tmpdir.cleanup()


class TestFileRangeAndAiQueue(unittest.TestCase):
    harness: _IsolatedEngineHarness
    mock_llm: _MockLLMServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.mock_llm = _MockLLMServer()
        cls.mock_llm.start()
        cls.harness = _IsolatedEngineHarness()
        cls.harness.start()
        cls.base = cls.harness.base_url
        # Redirect local_qwen_vl & deepseek_chat base_url to local mock server (zero real external tokens!)
        for mid, is_free, vis in (
            ("local_qwen_vl", True, True),
            ("deepseek_chat", False, False),
        ):
            code, resp = _http_json(
                cls.base,
                "/v1/models/save",
                {
                    "id": mid,
                    "display_name": mid,
                    "model_id": "mock-model" if mid == "local_qwen_vl" else "deepseek-chat",
                    "base_url": cls.mock_llm.base_url,
                    "api_key": "sk-mock-local-123456",
                    "supports_vision": vis,
                    "is_free_local": is_free,
                    "is_enabled": True,
                    "_actor": ADMIN_ACTOR,
                },
            )
            assert code == 200, f"Failed redirecting {mid}: {resp}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.harness.stop()
        cls.mock_llm.stop()

    def _post(self, path: str, payload: Optional[Dict[str, Any]] = None):
        body = dict(payload or {})
        body["_actor"] = ADMIN_ACTOR
        return _http_json(self.base, path, body, method="POST", timeout=60)

    def _wait_standard_ai_done(self, sid: str, targets=("done", "failed", "skipped", "awaiting_confirm"), timeout: int = 30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            code, det = self._post("/v1/archive/standards/detail", {"id": sid})
            if code == 200 and det.get("ai_status") in targets:
                return det
            time.sleep(0.2)
        self.fail(f"Standard {sid} ai_status did not reach {targets} within {timeout}s")

    def _wait_report_ai_done(self, rid: str, targets=("done", "failed", "skipped", "awaiting_confirm"), timeout: int = 30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            code, det = self._post("/v1/archive/reports/detail", {"id": rid})
            if code == 200 and det.get("ai_status") in targets:
                return det
            time.sleep(0.2)
        self.fail(f"Report {rid} ai_status did not reach {targets} within {timeout}s")

    # ------------------------------------------------------------------
    # 1. run_ai=False / use_ai=False skips queue + 2-worker concurrent ai_queue
    # ------------------------------------------------------------------
    def test_01_skip_queue_when_ai_disabled_and_2_worker_concurrency(self):
        self.mock_llm.reset_stats(delay_sec=0.0)
        p_noai = self.harness.ws / "standards" / "noai_skip_test.pdf"
        p_noai.write_bytes(_make_minimal_pdf(["GB 50001-2025 No AI Skip Test"]))
        code, r0 = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(p_noai)], "run_ai": False, "async": False},
        )
        self.assertEqual(code, 200, r0)
        sid0 = (r0.get("results") or [{}])[0].get("standard_id")

        rep_noai = self.harness.ws / "uploads" / "noai_skip_rep.docx"
        _make_docx_with_gray_block(rep_noai, ["第一章 概述", "无AI跳过测试"], "可复用段落无AI")
        code, rr0 = self._post(
            "/v1/archive/reports/ingest-files",
            {"file_paths": [str(rep_noai)], "use_ai": False, "async": False},
        )
        self.assertEqual(code, 200, rr0)
        rid0 = (rr0.get("results") or [{}])[0].get("report_id")

        time.sleep(0.4)
        self.assertEqual(self.mock_llm.call_count, 0, "run_ai=False / use_ai=False must NEVER invoke AI queue")
        conn = sqlite3.connect(self.harness.db_path)
        job_cnt = conn.execute("SELECT COUNT(*) FROM ai_refine_jobs").fetchone()[0]
        conn.close()
        self.assertEqual(job_cnt, 0)

        # Clean up no-ai docs
        self._post("/v1/archive/standards/delete", {"id": sid0})
        self._post("/v1/archive/reports/delete", {"id": rid0})

        # Now submit 4 distinct PDFs with run_ai=True and delay_sec=0.25 to prove 2-worker concurrency
        self.mock_llm.reset_stats(delay_sec=0.25)
        paths = []
        for i in range(4):
            fp = self.harness.ws / "standards" / f"concurrent_q_{i}.pdf"
            fp.write_bytes(_make_minimal_pdf([f"GB 5100{i}-2025 Concurrency Test Doc {i}"]))
            paths.append(str(fp))

        code, batch = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": paths, "run_ai": True, "async": False},
        )
        self.assertEqual(code, 200, batch)
        sids = [r["standard_id"] for r in (batch.get("results") or []) if r.get("standard_id")]
        self.assertEqual(len(sids), 4)

        for sid in sids:
            det = self._wait_standard_ai_done(sid, targets=("done",), timeout=30)
            self.assertEqual(det["ai_status"], "done")

        self.assertEqual(
            self.mock_llm.max_concurrent,
            2,
            f"Expected 2-worker ThreadPoolExecutor concurrency, observed max_concurrent={self.mock_llm.max_concurrent}",
        )
        for sid in sids:
            self._post("/v1/archive/standards/delete", {"id": sid})

    # ------------------------------------------------------------------
    # 2. ai_refine_cache hit deduplication & full cache key invalidation
    # ------------------------------------------------------------------
    def test_02_ai_refine_cache_hit_and_full_key_invalidation(self):
        self.mock_llm.reset_stats(delay_sec=0.0)
        fp = self.harness.ws / "standards" / "cache_dedup_test.pdf"
        fp.write_bytes(_make_minimal_pdf(["GB 52001-2025 Cache Dedup Test", "Clause 4.1 limit 12m"]))

        # First ingest -> populates cache
        code, r1 = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(fp)], "run_ai": True, "async": False},
        )
        self.assertEqual(code, 200, r1)
        sid = (r1.get("results") or [{}])[0]["standard_id"]
        self._wait_standard_ai_done(sid, targets=("done",))
        calls_first = self.mock_llm.call_count
        self.assertGreaterEqual(calls_first, 1)

        conn = sqlite3.connect(self.harness.db_path)
        cache_rows = conn.execute("SELECT cache_key, step_id FROM ai_refine_cache").fetchall()
        conn.close()
        self.assertTrue(cache_rows)
        for ck, _ in cache_rows:
            self.assertRegex(ck, r"^[0-9a-f]{64}$", "cache_key must be sha256 hex digest")

        # Re-extract same document with identical extractor & version -> MUST hit cache (0 new LLM calls)
        before_second = self.mock_llm.call_count
        code, rx = self._post(
            "/v1/extractors/reextract",
            {"id": "std-general", "doc_id": sid, "kind": "standard", "run_ai": True},
        )
        self.assertEqual(code, 200, rx)
        self._wait_standard_ai_done(sid, targets=("done",))
        self.assertEqual(self.mock_llm.call_count, before_second, "Identical file+extractor+version+step+model+prompt must hit ai_refine_cache")

        # Create custom standard extractor and test invalidation across vision_mode / pages / fields / prompt
        _, gdet = self._post("/v1/extractors/get", {"id": "std-general"})
        base_cfg = json.loads(json.dumps(gdet.get("effective_config") or gdet.get("published_config") or {}))
        self._post(
            "/v1/extractors/create",
            {
                "id": "std-cache-mut",
                "name": "缓存键测试抽取器",
                "kind": "standard",
                "inherit_mode": "standalone",
                "config": base_cfg,
            },
        )
        self._post("/v1/extractors/reassign-doc", {"kind": "standard", "doc_id": sid, "extractor_id": "std-cache-mut", "run_ai": True})
        self._wait_standard_ai_done(sid, targets=("done",))

        # Mutate vision_mode + prompt + fields -> publish v2 -> reextract MUST miss cache & call LLM
        mut_cfg = json.loads(json.dumps(base_cfg))
        for st in (mut_cfg.get("ai") or {}).get("steps") or []:
            st["vision_mode"] = "off" if st.get("vision_mode") != "off" else "always"
            st["pages"] = "all_pages"
            st["prompt"] = (st.get("prompt") or "") + "\n# mutated prompt"
        mut_cfg.setdefault("fields", []).append(
            {"key": "extra_cache_field", "name": "新增字段", "type": "string", "synonyms": ["额外"], "section": "sec.05"}
        )
        self._post("/v1/extractors/save-draft", {"id": "std-cache-mut", "config": mut_cfg})
        self._post("/v1/extractors/publish", {"id": "std-cache-mut", "reextract_strategy": "all", "run_ai": True})

        before_mut = self.mock_llm.call_count
        self._post("/v1/extractors/reextract", {"id": "std-cache-mut", "doc_id": sid, "kind": "standard", "run_ai": True})
        self._wait_standard_ai_done(sid, targets=("done",))
        self.assertGreater(
            self.mock_llm.call_count,
            before_mut,
            "Changing vision_mode / pages / fields_schema / prompt / version MUST invalidate ai_refine_cache",
        )
        self._post("/v1/archive/standards/delete", {"id": sid})

    # ------------------------------------------------------------------
    # 3. Report L2 ner re-sanitizes reference_chunks / reusable_blocks BEFORE skeleton
    # ------------------------------------------------------------------
    def test_03_report_l2_ner_resanitizes_chunks_and_blocks_before_skeleton(self):
        self.mock_llm.reset_stats(delay_sec=0.0)
        entity_name = self.mock_llm.sensitive_entity_to_flag
        docx_fp = self.harness.ws / "uploads" / "l2_ner_order_test.docx"
        _make_docx_with_gray_block(
            docx_fp,
            [
                "第一章 概述",
                f"本项目为{entity_name}新建校区工程，建设规模合理。",
                "第五章 建设方案",
                f"设计遵循{entity_name}总体规划要求。",
            ],
            f"{entity_name}可复用设计原则模板段落。",
        )
        code, res = self._post(
            "/v1/archive/reports/ingest-files",
            {"file_paths": [str(docx_fp)], "use_ai": True, "async": False},
        )
        self.assertEqual(code, 200, res)
        rid = (res.get("results") or [{}])[0]["report_id"]
        det = self._wait_report_ai_done(rid, targets=("done",), timeout=30)
        self.assertEqual(det["ai_status"], "done")

        # Step ordering check: ner must appear before skeleton & derive
        steps = self.mock_llm.recorded_steps
        self.assertIn("ner", steps, f"Expected ner step recorded, got {steps}")
        if "skeleton" in steps:
            self.assertLess(steps.index("ner"), steps.index("skeleton"), f"ner must execute before skeleton: {steps}")

        # Entity map updated & chunks/blocks re-sanitized
        self.assertIn(entity_name, json.dumps(det.get("entity_map") or {}, ensure_ascii=False))
        for ch in det.get("reference_chunks") or []:
            self.assertNotIn(entity_name, ch.get("sanitized_text") or "", "Sensitive entity leaked in reference_chunks")
        for blk in det.get("reusable_blocks") or []:
            self.assertNotIn(entity_name, blk.get("template_text") or "", "Sensitive entity leaked in reusable_blocks")

        self._post("/v1/archive/reports/delete", {"id": rid})

    # ------------------------------------------------------------------
    # 4. Invalid/disabled model_ref fallback to default enabled model + all-disabled failure
    # ------------------------------------------------------------------
    def test_04_invalid_or_disabled_model_ref_fallback_and_all_disabled_error(self):
        self.mock_llm.reset_stats(delay_sec=0.0)
        self._post(
            "/v1/models/save",
            {
                "id": "disabled_step_model",
                "display_name": "已停用步骤模型",
                "model_id": "disabled-m",
                "base_url": self.mock_llm.base_url,
                "api_key": "sk-disabled-1234",
                "is_enabled": False,
            },
        )
        _, gdet = self._post("/v1/extractors/get", {"id": "std-general"})
        cfg = json.loads(json.dumps(gdet.get("effective_config") or gdet.get("published_config") or {}))
        for st in (cfg.get("ai") or {}).get("steps") or []:
            st["model_ref"] = "disabled_step_model"
        self._post(
            "/v1/extractors/create",
            {
                "id": "std-fallback-model",
                "name": "失效模型回退测试",
                "kind": "standard",
                "inherit_mode": "standalone",
                "config": cfg,
            },
        )
        fp = self.harness.ws / "standards" / "fallback_model_test.pdf"
        fp.write_bytes(_make_minimal_pdf(["GB 53001-2025 Fallback Model Test"]))
        code, r = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(fp)], "extractor_id": "std-fallback-model", "run_ai": True, "async": False},
        )
        self.assertEqual(code, 200, r)
        sid = (r.get("results") or [{}])[0]["standard_id"]
        det = self._wait_standard_ai_done(sid, targets=("done",))
        self.assertEqual(det["ai_status"], "done")
        self.assertTrue(det.get("ai_model_used"), "Expected fallback default model recorded in ai_model_used")

        # Disable ALL models -> must mark ai_status='failed' with ai_error
        conn = sqlite3.connect(self.harness.db_path)
        with conn:
            conn.execute("UPDATE model_configs SET is_enabled=0")
        conn.close()
        fp2 = self.harness.ws / "standards" / "all_disabled_model_test.pdf"
        fp2.write_bytes(_make_minimal_pdf(["GB 53002-2025 All Disabled Test"]))
        code2, r2 = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(fp2)], "run_ai": True, "async": False},
        )
        self.assertEqual(code2, 200, r2)
        sid2 = (r2.get("results") or [{}])[0]["standard_id"]
        det2 = self._wait_standard_ai_done(sid2, targets=("failed",))
        self.assertEqual(det2["ai_status"], "failed")
        self.assertTrue(det2.get("ai_error"), "Expected non-empty ai_error when all models disabled")

        # Restore enabled models
        conn = sqlite3.connect(self.harness.db_path)
        with conn:
            conn.execute("UPDATE model_configs SET is_enabled=1 WHERE id IN ('local_qwen_vl','deepseek_chat','deepseek_reasoner')")
        conn.close()
        self._post("/v1/models/delete", {"id": "disabled_step_model"})
        self._post("/v1/archive/standards/delete", {"id": sid})
        self._post("/v1/archive/standards/delete", {"id": sid2})

    # ------------------------------------------------------------------
    # 5. Paid external model batch >5 docs interception (sync & async) + confirm/skip/retry vs free local
    # ------------------------------------------------------------------
    def test_05_paid_batch_gate_over_5_vs_free_local_and_queue_controls(self):
        self.mock_llm.reset_stats(delay_sec=0.0)
        # Create paid standard extractor using deepseek_chat (is_free_local=0)
        _, gdet = self._post("/v1/extractors/get", {"id": "std-general"})
        paid_cfg = json.loads(json.dumps(gdet.get("effective_config") or gdet.get("published_config") or {}))
        paid_cfg.setdefault("scope", {})["keywords"] = ["PAID_BATCH_TEST_KW"]
        for st in (paid_cfg.get("ai") or {}).get("steps") or []:
            st["model_ref"] = "deepseek_chat"
        self._post(
            "/v1/extractors/create",
            {
                "id": "std-paid-batch",
                "name": "付费批量门禁测试抽取器",
                "kind": "standard",
                "inherit_mode": "standalone",
                "config": paid_cfg,
            },
        )

        # Create 6 PDFs matching PAID_BATCH_TEST_KW
        sync_paths = []
        for i in range(6):
            fp = self.harness.ws / "standards" / f"PAID_BATCH_TEST_KW_sync_{i}.pdf"
            fp.write_bytes(_make_minimal_pdf([f"GB 5400{i}-2025 PAID_BATCH_TEST_KW sync {i}"]))
            sync_paths.append(str(fp))

        # A) async=False -> immediate requires_paid_ai_confirm: True, 0 LLM calls
        code, sync_resp = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": sync_paths, "run_ai": True, "async": False},
        )
        self.assertEqual(code, 200, sync_resp)
        self.assertTrue(sync_resp.get("requires_paid_ai_confirm"), sync_resp)
        self.assertGreaterEqual(sync_resp.get("doc_count", 0), 6)
        awaiting_ids = sync_resp.get("awaiting_doc_ids") or []
        self.assertEqual(len(awaiting_ids), 6)
        self.assertTrue(sync_resp.get("paid_models"))
        self.assertEqual(self.mock_llm.call_count, 0, "Paid gate interception must spend ZERO LLM calls")

        for sid in awaiting_ids:
            _, det = self._post("/v1/archive/standards/detail", {"id": sid})
            self.assertEqual(det.get("ai_status"), "awaiting_confirm")

        # Skip 4, Confirm 2
        c_skip, _ = self._post(
            "/v1/archive/ai-queue/skip",
            {"doc_kind": "standard", "doc_ids": awaiting_ids[:4]},
        )
        self.assertEqual(c_skip, 200)
        for sid in awaiting_ids[:4]:
            _, det = self._post("/v1/archive/standards/detail", {"id": sid})
            self.assertEqual(det.get("ai_status"), "skipped")

        c_conf, _ = self._post(
            "/v1/archive/ai-queue/confirm",
            {"doc_kind": "standard", "doc_ids": awaiting_ids[4:]},
        )
        self.assertEqual(c_conf, 200)
        for sid in awaiting_ids[4:]:
            det = self._wait_standard_ai_done(sid, targets=("done",))
            self.assertEqual(det["ai_status"], "done")

        # Retry endpoint: mark 1 doc failed then retry
        conn = sqlite3.connect(self.harness.db_path)
        with conn:
            conn.execute("UPDATE standards SET ai_status='failed', ai_error='sim fail' WHERE id=?", (awaiting_ids[0],))
        conn.close()
        c_ret, _ = self._post(
            "/v1/archive/ai-queue/retry",
            {"doc_kind": "standard", "doc_ids": [awaiting_ids[0]]},
        )
        self.assertEqual(c_ret, 200)
        det_ret = self._wait_standard_ai_done(awaiting_ids[0], targets=("done",))
        self.assertEqual(det_ret["ai_status"], "done")

        # B) async=True -> jobs/status exposes requires_paid_ai_confirm: True
        async_paths = []
        for i in range(6):
            fp = self.harness.ws / "standards" / f"PAID_BATCH_TEST_KW_async_{i}.pdf"
            fp.write_bytes(_make_minimal_pdf([f"GB 5410{i}-2025 PAID_BATCH_TEST_KW async {i}"]))
            async_paths.append(str(fp))
        calls_before_async = self.mock_llm.call_count
        code_a, async_resp = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": async_paths, "run_ai": True, "async": True},
        )
        self.assertEqual(code_a, 200, async_resp)
        jid = async_resp["job_id"]
        deadline = time.time() + 30
        job_st = {}
        while time.time() < deadline:
            _, job_st = self._post("/v1/archive/jobs/status", {"job_id": jid})
            if job_st.get("status") in ("completed", "partial_error", "failed"):
                break
            time.sleep(0.2)
        self.assertTrue(job_st.get("requires_paid_ai_confirm"), job_st)
        self.assertEqual(len(job_st.get("awaiting_doc_ids") or []), 6)
        self.assertEqual(self.mock_llm.call_count, calls_before_async)

        # C) Free local model (>5 docs) must NOT intercept
        free_paths = []
        for i in range(6):
            fp = self.harness.ws / "standards" / f"FREE_LOCAL_BATCH_{i}.pdf"
            fp.write_bytes(_make_minimal_pdf([f"GB 5420{i}-2025 Free Local Batch {i}"]))
            free_paths.append(str(fp))
        code_f, free_resp = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": free_paths, "run_ai": True, "async": False},
        )
        self.assertEqual(code_f, 200, free_resp)
        self.assertFalse(free_resp.get("requires_paid_ai_confirm"), free_resp)
        free_sids = [r["standard_id"] for r in (free_resp.get("results") or [])]
        for sid in free_sids:
            det = self._wait_standard_ai_done(sid, targets=("done",), timeout=30)
            self.assertEqual(det["ai_status"], "done")

        for sid in awaiting_ids + (job_st.get("awaiting_doc_ids") or []) + free_sids:
            self._post("/v1/archive/standards/delete", {"id": sid})

    # ------------------------------------------------------------------
    # 6. Crash recovery on server startup (running -> queued / failed)
    # ------------------------------------------------------------------
    def test_06_crash_recovery_running_jobs_on_startup(self):
        self.mock_llm.reset_stats(delay_sec=0.0)
        fp_ok = self.harness.ws / "standards" / "crash_recover_retry.pdf"
        fp_ok.write_bytes(_make_minimal_pdf(["GB 55001-2025 Crash Recover Retry"]))
        fp_fail = self.harness.ws / "standards" / "crash_recover_fail.pdf"
        fp_fail.write_bytes(_make_minimal_pdf(["GB 55002-2025 Crash Recover Fail"]))

        _, r_ok = self._post("/v1/archive/standards/ingest-files", {"file_paths": [str(fp_ok)], "run_ai": False})
        _, r_fail = self._post("/v1/archive/standards/ingest-files", {"file_paths": [str(fp_fail)], "run_ai": False})
        sid_ok = (r_ok.get("results") or [{}])[0]["standard_id"]
        sid_fail = (r_fail.get("results") or [{}])[0]["standard_id"]

        now = "2026-12-10T00:00:00Z"
        conn = sqlite3.connect(self.harness.db_path)
        with conn:
            conn.execute("UPDATE standards SET ai_status='running' WHERE id IN (?, ?)", (sid_ok, sid_fail))
            conn.execute(
                """
                INSERT INTO ai_refine_jobs
                (id, doc_kind, doc_id, file_sha256, extractor_id, extractor_version, status, attempts, error, created_at, updated_at)
                VALUES (?, 'standard', ?, '', 'std-general', 1, 'running', 0, '', ?, ?)
                """,
                ("job-crash-retry", sid_ok, now, now),
            )
            conn.execute(
                """
                INSERT INTO ai_refine_jobs
                (id, doc_kind, doc_id, file_sha256, extractor_id, extractor_version, status, attempts, error, created_at, updated_at)
                VALUES (?, 'standard', ?, '', 'std-general', 1, 'running', 2, '', ?, ?)
                """,
                ("job-crash-fail", sid_fail, now, now),
            )
        conn.close()

        # Restart server -> triggers crash recovery
        self.harness.restart()
        self.__class__.base = self.harness.base_url

        det_ok = self._wait_standard_ai_done(sid_ok, targets=("done",), timeout=30)
        self.assertEqual(det_ok["ai_status"], "done")
        det_fail = self._wait_standard_ai_done(sid_fail, targets=("failed",), timeout=30)
        self.assertEqual(det_fail["ai_status"], "failed")

        self._post("/v1/archive/standards/delete", {"id": sid_ok})
        self._post("/v1/archive/standards/delete", {"id": sid_fail})

    # ------------------------------------------------------------------
    # 7. standards_engine source_page >= 1 preservation (never reset to 0)
    # ------------------------------------------------------------------
    def test_07_source_page_preserved_ge_1_on_reingest_and_confirmed_params(self):
        fp = self.harness.ws / "standards" / "source_page_keep_test.pdf"
        fp.write_bytes(
            _make_minimal_pdf(
                [
                    "GB 56001-2025 Multi-Page Standard Cover",
                    "Clause 3.2.1 Building height limit <= 24m mandatory.",
                    "Clause 4.1.2 Corridor width >= 2.4m.",
                ]
            )
        )
        code, r = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(fp)], "run_ai": False, "async": False},
        )
        self.assertEqual(code, 200, r)
        sid = (r.get("results") or [{}])[0]["standard_id"]

        # Upsert confirmed param with source_page=2
        code_p, up = self._post(
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": sid,
                "param_key": "教学楼建筑高度限值",
                "param_type": "numeric_limit",
                "param_val": "<= 24m",
                "numeric_limit": "24",
                "unit": "m",
                "clause_ref": "3.2.1",
                "source_page": 2,
                "excerpt": "教学楼建筑高度不应大于24m",
                "confirmed": True,
            },
        )
        self.assertEqual(code_p, 200, up)
        pid = up["param"]["id"]

        # Re-ingest same file -> confirmed param source_page MUST remain >= 1 (specifically 2)
        code_re, _ = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(fp)], "run_ai": False, "async": False},
        )
        self.assertEqual(code_re, 200)

        _, det = self._post("/v1/archive/standards/detail", {"id": sid})
        params = det.get("params") or []
        kept = next((p for p in params if p.get("id") == pid), None)
        self.assertIsNotNone(kept, "Confirmed param disappeared after re-ingest")
        self.assertGreaterEqual(int(kept.get("source_page") or 0), 1)
        self.assertEqual(int(kept.get("source_page") or 0), 2, "source_page must NOT be reset to 0")

        self._post("/v1/archive/standards/delete", {"id": sid})

    # ------------------------------------------------------------------
    # 8. preview-pdf LibreOffice conversion, .preview_cache/pdf/<sha256>.pdf cache hit, concurrency & 422 fallback
    # ------------------------------------------------------------------
    def test_08_preview_pdf_cache_hit_fallback_and_libreoffice_conversion(self):
        # A) Non-convertible .ofd -> 422 JSON with fallback="text"
        ofd_path = self.harness.ws / "uploads" / "unsupported_sample.ofd"
        ofd_path.write_bytes(b"fake-ofd-binary-content")
        code_ofd, ofd_resp = self._post("/v1/archive/preview-pdf", {"file_path": str(ofd_path)})
        self.assertEqual(code_ofd, 422, ofd_resp)
        self.assertEqual(ofd_resp.get("fallback"), "text", ofd_resp)

        # B) Pre-seeded .preview_cache/pdf/<sha256>.pdf hit works even without soffice
        docx_cached = self.harness.ws / "uploads" / "preseeded_cache_test.docx"
        _make_docx_with_gray_block(docx_cached, ["第一章 概述", "缓存命中测试"], "可复用")
        sha = hashlib.sha256(docx_cached.read_bytes()).hexdigest()
        cache_dir = self.harness.ws / ".preview_cache" / "pdf"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached_pdf = cache_dir / f"{sha}.pdf"
        cached_pdf.write_bytes(_make_minimal_pdf(["Cached Preview PDF"]))

        code_c, resp_c = self._post("/v1/archive/preview-pdf", {"file_path": str(docx_cached)})
        self.assertEqual(code_c, 200, resp_c)
        self.assertEqual(Path(resp_c["pdf_path"]).resolve(), cached_pdf.resolve())
        self.assertTrue(resp_c.get("cached", True))

    @unittest.skipUnless(_has_working_soffice(), "Working LibreOffice soffice not installed locally (runs on Linux server)")
    def test_09_preview_pdf_real_libreoffice_conversion_and_concurrent_lock(self):
        docx_real = self.harness.ws / "uploads" / "real_soffice_convert_test.docx"
        _make_docx_with_gray_block(
            docx_real,
            ["第一章 项目概述", "本报告用于验证 LibreOffice 实时转 PDF 与缓存并发锁。"],
            "灰色可复用文本段落。",
        )
        sha = hashlib.sha256(docx_real.read_bytes()).hexdigest()
        expected_cache = self.harness.ws / ".preview_cache" / "pdf" / f"{sha}.pdf"
        if expected_cache.exists():
            expected_cache.unlink()

        # Run 2 concurrent preview-pdf requests for the same docx
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [
                pool.submit(self._post, "/v1/archive/preview-pdf", {"file_path": str(docx_real)}),
                pool.submit(self._post, "/v1/archive/preview-pdf", {"file_path": str(docx_real)}),
            ]
            results = [f.result() for f in futs]

        for code, res in results:
            self.assertEqual(code, 200, res)
            self.assertTrue(Path(res["pdf_path"]).exists())
        self.assertTrue(expected_cache.exists(), f"Missing cache file {expected_cache}")
        self.assertTrue(expected_cache.read_bytes().startswith(b"%PDF"), "Converted file is not a valid PDF")

        # Subsequent open hits cache immediately
        t0 = time.time()
        code2, res2 = self._post("/v1/archive/preview-pdf", {"file_path": str(docx_real)})
        dt = time.time() - t0
        self.assertEqual(code2, 200, res2)
        self.assertLess(dt, 1.0, f"Cache hit took unexpectedly long: {dt:.2f}s")


if __name__ == "__main__":
    unittest.main(verbosity=2)
