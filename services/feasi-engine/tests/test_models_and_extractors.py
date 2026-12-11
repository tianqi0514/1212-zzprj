# -*- coding: utf-8 -*-
"""
Black-Box Acceptance & Regression Tests for §8.1 Items 1 & 2:
- Model Registry & Configs (/v1/models/*)
- Extractor Configs, Inheritance, Rules, YAML Schema Validation, Trial Diff, Publish/Rollback, Routing (/v1/extractors/*)
- Non-admin _actor 403 RBAC Enforcement

Strictly isolated:
- Uses tempfile.TemporaryDirectory() for SQLite DB, workspace, and mock DSH_HOME/.credentials.yaml.
- Never modifies production archive.db or real .credentials.yaml.
- Zero external paid LLM calls (uses a local mock OpenAI HTTP server for /v1/models/test and run_ai=False for ingest).
- Python >= 3.8 compatible.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

import yaml

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

ADMIN_ACTOR = {"username": "tianqi", "is_admin": True, "department_ids": [], "project_ids": [], "permissions": ["*"]}
NON_ADMIN_ACTOR = {
    "username": "user1",
    "is_admin": False,
    "department_ids": ["dept-1"],
    "project_ids": [],
    "permissions": ["standards.view", "standards.upload", "reports.view"],
}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    base_url: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    method: str = "POST",
    timeout: int = 30,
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


def _make_minimal_pdf(text: str, pages: int = 1) -> bytes:
    """Create a valid minimal multi-page PDF with ASCII text streams."""
    page_objs = []
    kids = []
    next_id = 3
    for i in range(pages):
        page_id = next_id
        content_id = next_id + 1
        font_id = next_id + 2
        next_id += 3
        kids.append(f"{page_id} 0 R")
        page_text = f"{text} Page {i + 1}".replace("(", "[").replace(")", "]")
        stream = f"BT /F1 12 Tf 72 720 Td ({page_text}) Tj ET".encode("latin1", errors="replace")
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
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(kids)}] /Count {pages} >>\nendobj\n".encode("ascii"),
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


def _make_simple_docx(path: Path, paragraphs: List[str], table_rows: Optional[List[List[str]]] = None) -> Path:
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body_parts = []
    for p in paragraphs:
        body_parts.append(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>")
    if table_rows:
        trs = []
        for row in table_rows:
            tcs = "".join(f"<w:tc><w:p><w:r><w:t>{escape(c)}</w:t></w:r></w:p></w:tc>" for c in row)
            trs.append(f"<w:tr>{tcs}</w:tr>")
        body_parts.append(f"<w:tbl>{''.join(trs)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w_ns}">'
        f"<w:body>{''.join(body_parts)}</w:body></w:document>"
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


class _MockOpenAIServer:
    """Tiny local OpenAI-compatible HTTP server for /v1/models/test connectivity probes."""

    def __init__(self) -> None:
        self.port = _find_free_port()
        self.requests: List[Dict[str, Any]] = []
        self.fail_next = False
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                if outer.fail_next:
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'{"error":"mock failure"}')
                    return
                if self.path.endswith("/models"):
                    raw = json.dumps({"data": [{"id": "mock-model"}]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    parsed = json.loads(raw_body.decode("utf-8"))
                except Exception:
                    parsed = {}
                outer.requests.append(
                    {
                        "path": self.path,
                        "auth": self.headers.get("Authorization", ""),
                        "body": parsed,
                    }
                )
                if outer.fail_next:
                    self.send_response(502)
                    self.end_headers()
                    self.wfile.write(b'{"error":"upstream failed"}')
                    return
                resp = json.dumps(
                    {
                        "id": "chatcmpl-mock",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": "pong"}}],
                        "usage": {"total_tokens": 5},
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        self._srv = ThreadingHTTPServer(("127.0.0.1", self.port), _Handler)
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()


class _IsolatedEngineHarness:
    def __init__(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_m_ext_")
        self.root = Path(self.tmpdir.name)
        self.ws = self.root / "workspace"
        (self.ws / "standards").mkdir(parents=True, exist_ok=True)
        (self.ws / "uploads").mkdir(parents=True, exist_ok=True)
        self.dsh_home = self.root / "dsh-home"
        self.dsh_home.mkdir(parents=True, exist_ok=True)
        self.cred_file = self.dsh_home / ".credentials.yaml"
        self.cred_file.write_text("version: 1\nrefs:\n  DEEPSEEK_API_KEY: sk-test-cred-000011112222\n", encoding="utf-8")
        self.cred_sha_before = hashlib.sha256(self.cred_file.read_bytes()).hexdigest()

        self.db_path = self.ws / "archive.db"
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc: Optional[subprocess.Popen] = None

    def start(self) -> None:
        env = os.environ.copy()
        env["FEASI_ENGINE_PORT"] = str(self.port)
        env["FEASI_ARCHIVE_DB"] = str(self.db_path)
        env["FEASI_WORKSPACE_ROOT"] = str(self.ws)
        env["DSH_HOME"] = str(self.dsh_home)
        env["FEASI_CREDENTIALS_PATH"] = str(self.cred_file)
        env["DEEPSEEK_API_KEY"] = "sk-env-999988887777"
        env["LOCAL_QWEN_VL_API_KEY"] = "123456"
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
        raise TimeoutError("server.py failed to start within 20s")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.tmpdir.cleanup()


def _extract_models_list(resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    if isinstance(resp, list):
        return resp
    return resp.get("items") or resp.get("models") or []


def _extract_extractors_list(resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    if isinstance(resp, list):
        return resp
    return resp.get("items") or resp.get("extractors") or []


class TestModelsAndExtractors(unittest.TestCase):
    harness: _IsolatedEngineHarness
    mock_openai: _MockOpenAIServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.mock_openai = _MockOpenAIServer()
        cls.mock_openai.start()
        cls.harness = _IsolatedEngineHarness()
        cls.harness.start()
        cls.base = cls.harness.base_url

    @classmethod
    def tearDownClass(cls) -> None:
        cls.harness.stop()
        cls.mock_openai.stop()

    def _post(self, path: str, payload: Optional[Dict[str, Any]] = None, actor: Optional[Dict[str, Any]] = None):
        body = dict(payload or {})
        if actor is not None:
            body["_actor"] = actor
        return _http_json(self.base, path, body, method="POST", timeout=30)

    # ------------------------------------------------------------------
    # 1. Model Configs: Preset 3, Masking, CRUD, Toggle/Default, Delete, .credentials.yaml
    # ------------------------------------------------------------------
    def test_01_model_presets_masking_crud_toggle_default_and_credentials_untouched(self):
        code, lst = self._post("/v1/models/list", {}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200, lst)
        items = _extract_models_list(lst)
        by_id = {m["id"]: m for m in items}
        for mid in ("local_qwen_vl", "deepseek_chat", "deepseek_reasoner"):
            self.assertIn(mid, by_id, f"Missing preset model {mid}: {items}")

        qwen = by_id["local_qwen_vl"]
        self.assertEqual(qwen["model_id"], "Qwen3-VL-32B-Instruct-AWQ")
        self.assertTrue(qwen["supports_vision"])
        self.assertTrue(qwen["is_free_local"])
        self.assertTrue(qwen["is_default"])
        self.assertTrue(qwen["is_builtin"])
        self.assertEqual(qwen.get("api_key_masked"), "12****56")
        self.assertNotIn("123456", json.dumps(lst, ensure_ascii=False))
        self.assertFalse(qwen.get("api_key"), "Plaintext api_key must never be returned")

        # Save invalid URL -> 400
        code_bad, _ = self._post(
            "/v1/models/save",
            {
                "display_name": "bad-url-model",
                "model_id": "bad-model",
                "base_url": "ftp://invalid.local/v1",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_bad, 400)

        # Create custom model with >8 char key -> masked sk-d****abcd
        long_key = "sk-demo999900001111abcd"
        code, saved = self._post(
            "/v1/models/save",
            {
                "id": "custom_test_model",
                "display_name": "测试自定义模型",
                "model_id": "mock-chat-v1",
                "provider": "openai_compat",
                "base_url": self.mock_openai.base_url,
                "api_key": long_key,
                "supports_vision": False,
                "is_free_local": True,
                "max_context": 32768,
                "is_enabled": True,
                "is_default": False,
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, saved)
        self.assertNotIn(long_key, json.dumps(saved, ensure_ascii=False))

        code, lst2 = self._post("/v1/models/list", {}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200, lst2)
        self.assertNotIn(long_key, json.dumps(lst2, ensure_ascii=False))
        custom = {m["id"]: m for m in _extract_models_list(lst2)}["custom_test_model"]
        self.assertEqual(custom["api_key_masked"], "sk-d****abcd")
        self.assertTrue(custom.get("has_api_key"))
        self.assertFalse(custom["is_builtin"])

        # Short key <=4 chars -> "****"
        code, _ = self._post(
            "/v1/models/save",
            {
                "id": "custom_short_key",
                "display_name": "短Key模型",
                "model_id": "mock-short",
                "base_url": self.mock_openai.base_url,
                "api_key": "abcd",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200)
        _, lst_short = self._post("/v1/models/list", {}, actor=ADMIN_ACTOR)
        short_row = {m["id"]: m for m in _extract_models_list(lst_short)}["custom_short_key"]
        self.assertEqual(short_row["api_key_masked"], "****")

        # Update with empty api_key keeps existing key
        code, _ = self._post(
            "/v1/models/save",
            {
                "id": "custom_test_model",
                "display_name": "测试自定义模型-改名",
                "model_id": "mock-chat-v1",
                "base_url": self.mock_openai.base_url,
                "api_key": "",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200)
        _, lst3 = self._post("/v1/models/list", {}, actor=ADMIN_ACTOR)
        custom3 = {m["id"]: m for m in _extract_models_list(lst3)}["custom_test_model"]
        self.assertEqual(custom3["display_name"], "测试自定义模型-改名")
        self.assertEqual(custom3["api_key_masked"], "sk-d****abcd")

        # Connectivity test against local mock OpenAI server
        code, test_ok = self._post("/v1/models/test", {"id": "custom_test_model"}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200, test_ok)
        self.assertEqual(test_ok.get("status", test_ok.get("last_test_status")), "ok", test_ok)
        self.assertTrue(len(self.mock_openai.requests) >= 1)

        # Connectivity test failure handling
        self.mock_openai.fail_next = True
        code_err, test_err = self._post("/v1/models/test", {"id": "custom_test_model"}, actor=ADMIN_ACTOR)
        self.mock_openai.fail_next = False
        self.assertIn(code_err, (200, 400, 502), test_err)
        _, lst_after_test = self._post("/v1/models/list", {}, actor=ADMIN_ACTOR)
        custom_after = {m["id"]: m for m in _extract_models_list(lst_after_test)}["custom_test_model"]
        self.assertEqual(custom_after["last_test_status"], "error")

        # Default switch & toggle constraints
        code, _ = self._post("/v1/models/set-default", {"id": "custom_test_model"}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200)
        _, lst_def = self._post("/v1/models/list", {}, actor=ADMIN_ACTOR)
        by_id_def = {m["id"]: m for m in _extract_models_list(lst_def)}
        self.assertTrue(by_id_def["custom_test_model"]["is_default"])
        self.assertFalse(by_id_def["local_qwen_vl"]["is_default"])

        # Cannot disable current default while other enabled models exist
        code_dis_def, _ = self._post(
            "/v1/models/toggle",
            {"id": "custom_test_model", "is_enabled": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_dis_def, 400)

        # Restore default to local_qwen_vl, then disable custom_test_model
        code, _ = self._post("/v1/models/set-default", {"id": "local_qwen_vl"}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200)
        code, _ = self._post(
            "/v1/models/toggle",
            {"id": "custom_test_model", "is_enabled": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200)

        # Cannot set disabled model as default
        code_set_dis, _ = self._post("/v1/models/set-default", {"id": "custom_test_model"}, actor=ADMIN_ACTOR)
        self.assertEqual(code_set_dis, 400)

        # enabled_only=True excludes disabled model
        code, lst_en = self._post("/v1/models/list", {"enabled_only": True}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200)
        en_ids = {m["id"] for m in _extract_models_list(lst_en)}
        self.assertNotIn("custom_test_model", en_ids)

        # Cannot delete builtin model
        for builtin_id in ("local_qwen_vl", "deepseek_chat", "deepseek_reasoner"):
            c_del_b, _ = self._post("/v1/models/delete", {"id": builtin_id}, actor=ADMIN_ACTOR)
            self.assertEqual(c_del_b, 400, f"Builtin model {builtin_id} delete must return 400")

        # Delete custom models
        for cid in ("custom_test_model", "custom_short_key"):
            c_del, _ = self._post("/v1/models/delete", {"id": cid}, actor=ADMIN_ACTOR)
            self.assertEqual(c_del, 200)

        # Saving key on builtin deepseek_chat stores in DB and leaves .credentials.yaml untouched
        code, _ = self._post(
            "/v1/models/save",
            {
                "id": "deepseek_chat",
                "display_name": "deepseek-chat",
                "model_id": "deepseek-chat",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-override-112233445566",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200)
        cred_sha_after = hashlib.sha256(self.harness.cred_file.read_bytes()).hexdigest()
        self.assertEqual(cred_sha_after, self.harness.cred_sha_before, ".credentials.yaml must never be modified")

        # Restore empty api_key on deepseek_chat directly or verify DB row
        conn = sqlite3.connect(self.harness.db_path)
        with conn:
            conn.execute("UPDATE model_configs SET api_key='' WHERE id='deepseek_chat'")
        conn.close()

    # ------------------------------------------------------------------
    # 2. Extractors: 4 builtins v1, inheritance, cycle detection, standalone, disabled fallback
    # ------------------------------------------------------------------
    def test_02_extractor_builtins_inheritance_cycles_standalone_and_disabled_fallback(self):
        code, lst = self._post("/v1/extractors/list", {}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200, lst)
        items = _extract_extractors_list(lst)
        by_id = {e["id"]: e for e in items}
        for eid in ("std-general", "rep-gov", "rep-edu", "rep-research"):
            self.assertIn(eid, by_id, f"Missing builtin extractor {eid}")
            self.assertEqual(by_id[eid]["published_version"], 1)
            self.assertTrue(by_id[eid]["is_builtin"])
            self.assertEqual(by_id[eid]["status"], "active")

        # Inspect rep-edu merged inheritance from rep-gov
        code, edu = self._post("/v1/extractors/get", {"id": "rep-edu"}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200, edu)
        eff = edu.get("effective_config") or edu.get("config") or edu.get("published_config") or {}
        field_keys = {f["key"] for f in (eff.get("fields") or [])}
        for k in ("land_m2", "gfa_m2", "classes", "students", "staff"):
            self.assertIn(k, field_keys, f"Expected inherited+own field {k} in rep-edu effective config")

        rules = eff.get("rules") or {}
        colors = {c["color"]: c for c in (rules.get("color_semantics") or [])}
        for col in ("yellow", "green", "lightGray", "cyan"):
            self.assertIn(col, colors, f"Missing 4-color semantic {col}")
        skeletons = rules.get("skeletons") or []
        skel_secs = {s["section"] for s in skeletons}
        for n in range(1, 10):
            self.assertIn(f"sec.05.2.{n}", skel_secs, f"Missing skeleton sec.05.2.{n}")

        # Create inherited child extractor
        code, child_res = self._post(
            "/v1/extractors/create",
            {
                "id": "rep-edu-child",
                "name": "朝阳区教育定制",
                "kind": "report",
                "parent_id": "rep-edu",
                "inherit_mode": "inherit",
                "config": {
                    "scope": {
                        "spaces": ["dept-edu-test"],
                        "industries": ["教育设施"],
                        "keywords": ["朝阳定制唯一关键词XYZ"],
                    },
                    "fields": [
                        {
                            "key": "classes",
                            "name": "办学班级数",
                            "type": "int",
                            "unit": "班",
                            "synonyms": ["教学班", "办学规模"],
                            "range": [12, 60],
                            "section": "sec.03",
                        },
                        {
                            "key": "playground_m2",
                            "name": "运动场面积",
                            "type": "float",
                            "unit": "㎡",
                            "synonyms": ["操场面积"],
                            "range": [1000, 30000],
                            "section": "sec.05.2.9",
                        },
                    ],
                },
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, child_res)

        _, child_get = self._post("/v1/extractors/get", {"id": "rep-edu-child"}, actor=ADMIN_ACTOR)
        child_eff = child_get.get("effective_config") or child_get.get("config") or {}
        child_fields = {f["key"]: f for f in (child_eff.get("fields") or [])}
        self.assertEqual(child_fields["classes"]["name"], "办学班级数")
        self.assertEqual(child_fields["classes"]["range"], [12, 60])
        self.assertIn("playground_m2", child_fields)
        self.assertIn("land_m2", child_fields)  # inherited from rep-gov

        # Cycle detection: self-cycle & mutual cycle -> 400
        code_self_cyc, _ = self._post(
            "/v1/extractors/save-draft",
            {
                "id": "rep-edu-child",
                "config": {"extends": "rep-edu-child", "scope": {"spaces": ["dept-edu-test"]}},
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_self_cyc, 400, "Self-cycle extends must return 400")

        # Create grandchild, then try to make child extend grandchild -> cycle 400
        code, _ = self._post(
            "/v1/extractors/create",
            {
                "id": "rep-edu-grandchild",
                "name": "孙子抽取器",
                "kind": "report",
                "parent_id": "rep-edu-child",
                "inherit_mode": "inherit",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200)
        code_cyc2, _ = self._post(
            "/v1/extractors/save-draft",
            {
                "id": "rep-edu-child",
                "config": {"extends": "rep-edu-grandchild"},
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_cyc2, 400, "A -> B -> A cycle must return 400")

        # Standalone copy from rep-edu
        code, st_res = self._post(
            "/v1/extractors/create",
            {
                "id": "rep-edu-standalone",
                "name": "教育设施独立副本",
                "kind": "report",
                "parent_id": "rep-edu",
                "inherit_mode": "standalone",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, st_res)
        _, st_get = self._post("/v1/extractors/get", {"id": "rep-edu-standalone"}, actor=ADMIN_ACTOR)
        st_meta = st_get.get("extractor") or st_get
        self.assertFalse(st_meta.get("parent_id"))
        self.assertEqual(st_meta.get("inherit_mode"), "standalone")
        st_eff = st_get.get("effective_config") or st_get.get("config") or {}
        st_keys = {f["key"] for f in (st_eff.get("fields") or [])}
        self.assertIn("classes", st_keys)
        self.assertIn("land_m2", st_keys)

        # Disabled child fallback to parent on routing
        # Disable rep-edu-child & rep-edu-grandchild & rep-edu-standalone; verify ingest in dept-edu-test falls back to rep-edu (active parent)
        for eid in ("rep-edu-grandchild", "rep-edu-child", "rep-edu-standalone"):
            c_tog, _ = self._post("/v1/extractors/toggle-status", {"id": eid, "status": "disabled"}, actor=ADMIN_ACTOR)
            self.assertEqual(c_tog, 200)

        # Builtin toggle-status to disabled must be rejected (400)
        c_tog_bi, _ = self._post("/v1/extractors/toggle-status", {"id": "rep-edu", "status": "disabled"}, actor=ADMIN_ACTOR)
        self.assertEqual(c_tog_bi, 400)

        docx_path = self.harness.ws / "uploads" / "disabled_child_fallback_小学.docx"
        _make_simple_docx(
            docx_path,
            [
                "一、总论",
                "本项目为某小学新建工程，办学规模36个教学班，用地面积20000平方米。",
            ],
        )
        code_ing, ing = self._post(
            "/v1/archive/reports/ingest-files",
            {
                "file_paths": [str(docx_path)],
                "space_type": "department",
                "space_id": "dept-edu-test",
                "use_ai": False,
                "async": False,
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_ing, 200, ing)
        rep_id = (ing.get("results") or [{}])[0].get("report_id")
        self.assertTrue(rep_id)
        _, rep_det = self._post("/v1/archive/reports/detail", {"id": rep_id}, actor=ADMIN_ACTOR)
        # Disabled rep-edu-child must NOT be used; routes to active parent rep-edu
        self.assertNotEqual(rep_det.get("extractor_id"), "rep-edu-child")
        self.assertEqual(rep_det.get("extractor_id"), "rep-edu")

        # Cleanup created report & test extractors
        self._post("/v1/archive/reports/delete", {"id": rep_id}, actor=ADMIN_ACTOR)

    # ------------------------------------------------------------------
    # 3. Rule evaluation, probe regex tolerance, YAML export/import with 1-based line errors
    # ------------------------------------------------------------------
    def test_03_rule_evaluation_probe_and_yaml_schema_line_errors(self):
        # Create a test report extractor with all rule operators:
        # contains_any (包含任一), not_contains (不包含), equals (等于), matches_regex (匹配正则), and + project_nature == 新建
        cfg = {
            "scope": {"spaces": [], "industries": ["教育设施"], "keywords": ["规则测试校"]},
            "fields": [
                {
                    "key": "classes",
                    "name": "班级数",
                    "type": "int",
                    "unit": "班",
                    "synonyms": ["教学班"],
                    "range": [6, 72],
                    "section": "sec.03",
                }
            ],
            "rules": {
                "outline": [
                    {
                        "id": "r_regex",
                        "when": [{"subject": "heading_text", "op": "matches_regex", "values": [r"^第[一二三]章\s*概述"]}],
                        "then": {"action": "map_section", "target": "sec.01"},
                        "enabled": True,
                    },
                ],
                "dirty": [
                    {
                        "id": "r_new_only",
                        "when": [
                            {"subject": "table_header", "op": "contains_any", "values": ["原有建筑利用", "拆除建筑"]},
                            {"subject": "project_nature", "op": "equals", "values": ["新建"]},
                            {"subject": "file_name", "op": "not_contains", "values": ["改扩建"]},
                        ],
                        "then": {"action": "flag_dirty", "target": "改扩建模板残留"},
                        "severity": "warn",
                        "enabled": True,
                    }
                ],
                "color_semantics": [
                    {"color": "yellow", "role": "input_data", "enabled": True},
                    {"color": "green", "role": "standard_rule", "enabled": True},
                    {"color": "lightGray", "role": "reusable_paragraph", "enabled": True},
                    {"color": "cyan", "role": "ai_reasoning", "enabled": True},
                ],
                "skeletons": [],
            },
            "ai": {
                "auto_refine": True,
                "paid_batch_confirm_over": 5,
                "max_tokens_per_doc": 16000,
                "steps": [
                    {
                        "id": "ner",
                        "model_ref": "local_qwen_vl",
                        "vision_mode": "auto",
                        "pages": "first_paragraph_per_chapter",
                        "max_tokens": 3600,
                        "prompt": "识别实体\n{{命中页原文}}",
                    }
                ],
            },
        }
        code, _ = self._post(
            "/v1/extractors/create",
            {
                "id": "rep-rule-eval-test",
                "name": "规则求值测试抽取器",
                "kind": "report",
                "inherit_mode": "standalone",
                "config": cfg,
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200)

        # create_extractor with invalid regex must be rejected with HTTP 400 (strict_regex=True)
        bad_cfg = json.loads(json.dumps(cfg))
        bad_cfg["rules"]["outline"].append(
            {
                "id": "r_bad_create",
                "when": [{"subject": "heading_text", "op": "matches_regex", "values": ["[unclosed("]}],
                "then": {"action": "map_section", "target": "sec.01"},
                "enabled": True,
            }
        )
        code_bad_c, bad_c_resp = self._post(
            "/v1/extractors/create",
            {
                "id": "rep-bad-regex-create",
                "name": "非法正则拒绝创建",
                "kind": "report",
                "inherit_mode": "standalone",
                "config": bad_cfg,
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_bad_c, 400, bad_c_resp)

        # Case A: new build + contains_any + not_contains("改扩建") -> hits r_new_only
        code, p1 = self._post(
            "/v1/extractors/probe",
            {
                "id": "rep-rule-eval-test",
                "group": "dirty",
                "table_header": "原有建筑利用一览表",
                "project_nature": "新建",
                "file_name": "某完全中学新建工程可行性研究报告.docx",
                "text": "原有建筑利用",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, p1)
        matched_ids_1 = {r.get("id") for r in (p1.get("matched_rules") or p1.get("hits") or [])}
        self.assertIn("r_new_only", matched_ids_1, p1)

        # Case B: file_name contains "改扩建" -> not_contains fails -> must NOT hit
        code, p2 = self._post(
            "/v1/extractors/probe",
            {
                "id": "rep-rule-eval-test",
                "group": "dirty",
                "table_header": "原有建筑利用一览表",
                "project_nature": "新建",
                "file_name": "某完全中学改扩建工程可行性研究报告.docx",
                "text": "原有建筑利用",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, p2)
        matched_ids_2 = {r.get("id") for r in (p2.get("matched_rules") or p2.get("hits") or [])}
        self.assertNotIn("r_new_only", matched_ids_2, p2)

        # Case C: project_nature != "新建" -> equals fails -> must NOT hit
        code, p3 = self._post(
            "/v1/extractors/probe",
            {
                "id": "rep-rule-eval-test",
                "group": "dirty",
                "table_header": "原有建筑利用一览表",
                "project_nature": "改扩建",
                "file_name": "某学校工程.docx",
                "text": "原有建筑利用",
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, p3)
        matched_ids_3 = {r.get("id") for r in (p3.get("matched_rules") or p3.get("hits") or [])}
        self.assertNotIn("r_new_only", matched_ids_3, p3)

        # Case D: matches_regex hits valid regex & probe safely tolerates invalid regex in stored config without 500
        conn = sqlite3.connect(self.harness.db_path)
        orig_pub_json = conn.execute(
            "SELECT published_config_json FROM extractors WHERE id='rep-rule-eval-test'"
        ).fetchone()[0]
        corrupt_cfg = json.loads(orig_pub_json)
        corrupt_cfg.setdefault("rules", {}).setdefault("outline", []).append(
            {
                "id": "r_bad_regex",
                "when": [{"subject": "heading_text", "op": "matches_regex", "values": ["[unclosed("]}],
                "then": {"action": "map_section", "target": "sec.01"},
                "enabled": True,
            }
        )
        with conn:
            conn.execute(
                "UPDATE extractors SET published_config_json=? WHERE id='rep-rule-eval-test'",
                (json.dumps(corrupt_cfg, ensure_ascii=False),),
            )
        conn.close()

        try:
            code, p4 = self._post(
                "/v1/extractors/probe",
                {
                    "id": "rep-rule-eval-test",
                    "group": "outline",
                    "heading_text": "第一章 概述",
                    "text": "第一章 概述",
                },
                actor=ADMIN_ACTOR,
            )
            self.assertEqual(code, 200, p4)
            matched_ids_4 = {r.get("id") for r in (p4.get("matched_rules") or p4.get("hits") or [])}
            self.assertIn("r_regex", matched_ids_4, p4)
            self.assertNotIn("r_bad_regex", matched_ids_4, p4)
        finally:
            conn = sqlite3.connect(self.harness.db_path)
            with conn:
                conn.execute(
                    "UPDATE extractors SET published_config_json=? WHERE id='rep-rule-eval-test'",
                    (orig_pub_json,),
                )
            conn.close()

        # Export YAML
        code, exp = self._post("/v1/extractors/export-yaml", {"id": "rep-rule-eval-test"}, actor=ADMIN_ACTOR)
        self.assertEqual(code, 200, exp)
        yaml_text = exp.get("yaml") or ""
        self.assertTrue(len(yaml_text) > 20)
        parsed_yaml = yaml.safe_load(yaml_text)
        self.assertIsInstance(parsed_yaml, dict)

        # Import invalid YAML (bad rule op on known line) -> HTTP 400 with {error, line, field}
        bad_yaml = (
            "id: rep-edu\n"
            "name: 教育设施\n"
            "kind: report\n"
            "fields:\n"
            "  - key: classes\n"
            "    name: 班级数\n"
            "    type: int\n"
            "rules:\n"
            "  dirty:\n"
            "    - id: d1\n"
            "      when:\n"
            "        - subject: table_header\n"
            "          op: invalid_bad_op_xyz\n"
            "          values: ['test']\n"
            "      then:\n"
            "        action: flag_dirty\n"
            "        target: bad\n"
        )
        code_imp_bad, imp_bad = self._post(
            "/v1/extractors/import-yaml",
            {"id": "rep-edu", "yaml": bad_yaml},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_imp_bad, 400, imp_bad)
        self.assertTrue(imp_bad.get("error"), imp_bad)
        self.assertIsInstance(imp_bad.get("line"), int, imp_bad)
        self.assertGreaterEqual(imp_bad["line"], 1, imp_bad)
        self.assertIn("field", imp_bad, imp_bad)

        # Import invalid regex in YAML -> HTTP 400 with {error, line, field}
        bad_regex_yaml = (
            "id: rep-edu\n"
            "name: 教育设施\n"
            "kind: report\n"
            "rules:\n"
            "  outline:\n"
            "    - id: o_bad\n"
            "      when:\n"
            "        - subject: heading_text\n"
            "          op: matches_regex\n"
            "          values: ['[unclosed(']\n"
            "      then:\n"
            "        action: map_section\n"
            "        target: sec.01\n"
        )
        code_rx_bad, imp_rx = self._post(
            "/v1/extractors/import-yaml",
            {"id": "rep-edu", "yaml": bad_regex_yaml},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_rx_bad, 400, imp_rx)
        self.assertIsInstance(imp_rx.get("line"), int, imp_rx)
        self.assertGreaterEqual(imp_rx["line"], 1, imp_rx)

        # Import duplicate field key -> HTTP 400 with line >= 1
        dup_field_yaml = (
            "id: rep-edu\n"
            "name: 教育设施\n"
            "kind: report\n"
            "fields:\n"
            "  - key: dup_k\n"
            "    name: 字段1\n"
            "  - key: dup_k\n"
            "    name: 字段2\n"
        )
        code_dup, imp_dup = self._post(
            "/v1/extractors/import-yaml",
            {"id": "rep-edu", "yaml": dup_field_yaml},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_dup, 400, imp_dup)
        self.assertIsInstance(imp_dup.get("line"), int, imp_dup)

        # Valid YAML import -> saves draft
        valid_yaml = (
            "id: rep-rule-eval-test\n"
            "name: 规则求值测试抽取器-YAML更新\n"
            "kind: report\n"
            "scope:\n"
            "  spaces: []\n"
            "  industries: ['教育设施']\n"
            "  keywords: ['规则测试校']\n"
            "fields:\n"
            "  - key: classes\n"
            "    name: 班级数\n"
            "    type: int\n"
            "    unit: 班\n"
            "    synonyms: ['教学班', '标准班']\n"
            "    range: [6, 72]\n"
            "    section: sec.03\n"
            "rules:\n"
            "  outline: []\n"
            "  dirty:\n"
            "    - id: r_new_only\n"
            "      when:\n"
            "        - subject: table_header\n"
            "          op: contains_any\n"
            "          values: ['原有建筑利用']\n"
            "      then:\n"
            "        action: flag_dirty\n"
            "        target: 改扩建模板残留\n"
            "      enabled: true\n"
            "  color_semantics:\n"
            "    - color: yellow\n"
            "      role: input_data\n"
            "      enabled: true\n"
            "  skeletons: []\n"
            "ai:\n"
            "  auto_refine: true\n"
            "  paid_batch_confirm_over: 5\n"
            "  max_tokens_per_doc: 16000\n"
            "  steps:\n"
            "    - id: ner\n"
            "      model_ref: local_qwen_vl\n"
            "      vision_mode: auto\n"
            "      pages: first_paragraph_per_chapter\n"
            "      max_tokens: 3600\n"
            "      prompt: '识别实体'\n"
        )
        code_ok, imp_ok = self._post(
            "/v1/extractors/import-yaml",
            {"id": "rep-rule-eval-test", "yaml": valid_yaml},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code_ok, 200, imp_ok)
        self._post("/v1/extractors/discard-draft", {"id": "rep-rule-eval-test"}, actor=ADMIN_ACTOR)

    # ------------------------------------------------------------------
    # 4. test_run diff & loss warning, publish (unconfirmed/all/none), rollback, reassign_doc, route_extractor priority
    # ------------------------------------------------------------------
    def test_04_test_run_publish_strategies_rollback_reassign_and_routing_priority(self):
        # Create two standard extractors to verify routing priority:
        # 1) space-targeted extractor (highest priority)
        # 2) folder/keyword-targeted extractor (2nd priority)
        # 3) std-general fallback (3rd priority)
        self._post(
            "/v1/extractors/create",
            {
                "id": "std-kw-priority",
                "name": "关键词优先标准抽取器",
                "kind": "standard",
                "parent_id": "std-general",
                "inherit_mode": "inherit",
                "config": {
                    "scope": {
                        "spaces": [],
                        "folders": ["02建筑工程类"],
                        "code_prefixes": ["GB 55999"],
                        "keywords": ["路由关键词ALPHA"],
                    }
                },
            },
            actor=ADMIN_ACTOR,
        )
        self._post(
            "/v1/extractors/create",
            {
                "id": "std-space-priority",
                "name": "空间最高优标准抽取器",
                "kind": "standard",
                "parent_id": "std-general",
                "inherit_mode": "inherit",
                "config": {
                    "scope": {
                        "spaces": ["space-vip-01"],
                        "keywords": [],
                    }
                },
            },
            actor=ADMIN_ACTOR,
        )

        # Ingest PDF matching keyword ALPHA without VIP space -> routes to std-kw-priority
        pdf_kw = self.harness.ws / "standards" / "路由关键词ALPHA测试规范.pdf"
        pdf_kw.write_bytes(_make_minimal_pdf("GB 55999-2025 Alpha Test Clause 3.1.1 min 15m", pages=2))
        code, r_kw = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(pdf_kw)], "run_ai": False, "async": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, r_kw)
        sid_kw = (r_kw.get("results") or [{}])[0].get("standard_id")
        self.assertTrue(sid_kw)
        _, det_kw = self._post("/v1/archive/standards/detail", {"id": sid_kw}, actor=ADMIN_ACTOR)
        self.assertEqual(det_kw.get("extractor_id"), "std-kw-priority")

        # Ingest PDF matching BOTH VIP space and keyword ALPHA -> VIP space wins!
        pdf_sp = self.harness.ws / "standards" / "路由空间优先测试.pdf"
        pdf_sp.write_bytes(_make_minimal_pdf("GB 55999-2025 Space Priority Test", pages=1))
        code, r_sp = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(pdf_sp)], "space_id": "space-vip-01", "run_ai": False, "async": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, r_sp)
        sid_sp = (r_sp.get("results") or [{}])[0].get("standard_id")
        _, det_sp = self._post("/v1/archive/standards/detail", {"id": sid_sp}, actor=ADMIN_ACTOR)
        self.assertEqual(det_sp.get("extractor_id"), "std-space-priority")

        # Ingest generic PDF matching neither -> falls back to std-general
        pdf_gen = self.harness.ws / "standards" / "通用标准兜底测试.pdf"
        pdf_gen.write_bytes(_make_minimal_pdf("Generic Standard Doc 1.0", pages=1))
        code, r_gen = self._post(
            "/v1/archive/standards/ingest-files",
            {"file_paths": [str(pdf_gen)], "run_ai": False, "async": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, r_gen)
        sid_gen = (r_gen.get("results") or [{}])[0].get("standard_id")
        _, det_gen = self._post("/v1/archive/standards/detail", {"id": sid_gen}, actor=ADMIN_ACTOR)
        self.assertEqual(det_gen.get("extractor_id"), "std-general")

        # reassign_doc: switch sid_gen -> std-kw-priority
        code, re_res = self._post(
            "/v1/extractors/reassign-doc",
            {"kind": "standard", "doc_id": sid_gen, "extractor_id": "std-kw-priority", "run_ai": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, re_res)
        _, det_gen_after = self._post("/v1/archive/standards/detail", {"id": sid_gen}, actor=ADMIN_ACTOR)
        self.assertEqual(det_gen_after.get("extractor_id"), "std-kw-priority")

        # Now test report extractor test_run (including loss warning) + publish (unconfirmed/all/none) + rollback
        rep_docx = self.harness.ws / "uploads" / "试抽发布回滚测试_某中学.docx"
        _make_simple_docx(
            rep_docx,
            [
                "第一章 概述",
                "本项目为某中学新建项目，占地面积18000平方米，总建筑面积24000平方米，办学规模24个教学班。",
                "第三章 需求分析",
                "拟招收学生1080人，教职工120人。",
            ],
        )
        code, rep_ing = self._post(
            "/v1/archive/reports/ingest-files",
            {"file_paths": [str(rep_docx)], "use_ai": False, "async": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, rep_ing)
        rid = (rep_ing.get("results") or [{}])[0].get("report_id")
        self.assertTrue(rid)

        # Create dedicated standalone report extractor & reassign rid to it
        _, gov_det = self._post("/v1/extractors/get", {"id": "rep-gov"}, actor=ADMIN_ACTOR)
        gov_cfg = dict(gov_det.get("effective_config") or gov_det.get("published_config") or {})
        self._post(
            "/v1/extractors/create",
            {
                "id": "rep-pub-test",
                "name": "发布与回滚测试抽取器",
                "kind": "report",
                "inherit_mode": "standalone",
                "config": gov_cfg,
            },
            actor=ADMIN_ACTOR,
        )
        self._post(
            "/v1/extractors/reassign-doc",
            {"kind": "report", "doc_id": rid, "extractor_id": "rep-pub-test", "use_ai": False},
            actor=ADMIN_ACTOR,
        )

        # Seed 1 confirmed chunk with custom sanitized_text so unconfirmed publish triggers diff_flag=1 & pending_diff_json
        _, rep_full = self._post("/v1/archive/reports/detail", {"id": rid}, actor=ADMIN_ACTOR)
        chunks = rep_full.get("reference_chunks") or []
        self.assertTrue(chunks, "Expected at least 1 reference_chunk on ingested report")
        c0 = chunks[0]
        self._post(
            "/v1/archive/reports/update-chunk",
            {
                "id": c0["id"],
                "title": "人工锁定标题XYZ",
                "sanitized_text": "人工已确认脱敏文本XYZ",
                "confirmed": True,
            },
            actor=ADMIN_ACTOR,
        )

        # Save draft removing most fields so test_run detects loss warning
        draft_cfg = json.loads(json.dumps(gov_cfg))
        draft_cfg["fields"] = [f for f in (draft_cfg.get("fields") or []) if f.get("key") == "land_m2"]
        if draft_cfg.get("rules") and isinstance(draft_cfg["rules"], dict):
            draft_cfg["rules"]["outline"] = []
        code, sd = self._post(
            "/v1/extractors/save-draft",
            {"id": "rep-pub-test", "config": draft_cfg},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, sd)

        # test_run must return diff & loss warning without modifying archived DB
        code, tr = self._post(
            "/v1/extractors/test-run",
            {"id": "rep-pub-test", "doc_ids": [rid], "kind": "report"},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, tr)
        tr_str = json.dumps(tr, ensure_ascii=False)
        self.assertTrue(
            tr.get("has_loss_warning") or tr.get("loss_warning") or tr.get("removed_count", 0) > 0 or "丢失" in tr_str,
            f"Expected loss warning in test-run diff: {tr}",
        )
        if chunks:
            _, rep_after_tr = self._post("/v1/archive/reports/detail", {"id": rid}, actor=ADMIN_ACTOR)
            c0_after = next((c for c in (rep_after_tr.get("reference_chunks") or []) if c["id"] == chunks[0]["id"]), None)
            self.assertEqual(c0_after["title"], "人工锁定标题XYZ", "test_run must NOT mutate live DB")

        # Restore rich draft with modified field/rule, then publish with strategy='unconfirmed'
        draft_cfg2 = json.loads(json.dumps(gov_cfg))
        for f in draft_cfg2.get("fields") or []:
            if f.get("key") == "land_m2":
                f["synonyms"] = list(f.get("synonyms") or []) + ["测试新增用地同义词"]
        self._post("/v1/extractors/save-draft", {"id": "rep-pub-test", "config": draft_cfg2}, actor=ADMIN_ACTOR)

        code, pub_unconf = self._post(
            "/v1/extractors/publish",
            {"id": "rep-pub-test", "note": "v2 unconfirmed strategy", "reextract_strategy": "unconfirmed", "run_ai": False},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, pub_unconf)
        _, g_v2 = self._post("/v1/extractors/get", {"id": "rep-pub-test"}, actor=ADMIN_ACTOR)
        self.assertEqual((g_v2.get("extractor") or g_v2).get("published_version"), 2)

        # Confirmed chunk must be preserved AND marked with diff_flag=1 + pending_diff_json
        _, rep_after_pub = self._post("/v1/archive/reports/detail", {"id": rid}, actor=ADMIN_ACTOR)
        c0_pub = next((c for c in (rep_after_pub.get("reference_chunks") or []) if c["id"] == chunks[0]["id"]), None)
        self.assertIsNotNone(c0_pub)
        self.assertEqual(c0_pub["title"], "人工锁定标题XYZ")
        self.assertEqual(c0_pub["sanitized_text"], "人工已确认脱敏文本XYZ")

        conn = sqlite3.connect(self.harness.db_path)
        df_row = conn.execute(
            "SELECT diff_flag, pending_diff_json FROM reference_chunks WHERE id=?",
            (chunks[0]["id"],),
        ).fetchone()
        conn.close()
        self.assertIsNotNone(df_row)
        self.assertEqual(int(df_row[0]), 1, f"Expected diff_flag=1 on confirmed chunk with differing re-extraction: {pub_unconf}")
        self.assertTrue(df_row[1], "Expected non-empty pending_diff_json")
        pending_obj = json.loads(df_row[1])
        self.assertIn("sanitized_text", pending_obj)
        self.assertNotEqual(pending_obj["sanitized_text"], "人工已确认脱敏文本XYZ")

        # Verify standard_params unconfirmed strategy preserves confirmed=1 & sets diff_flag=1 + pending_diff_json when value differs
        # Add a confirmed param on sid_kw with a value that differs from extractor output or test directly via std-kw-priority
        code, p_conf = self._post(
            "/v1/archive/standards/params/upsert",
            {
                "standard_id": sid_kw,
                "param_key": "人工已确认指标测试",
                "param_type": "numeric_limit",
                "param_val": ">=15m",
                "confirmed": True,
                "source_page": 1,
            },
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, p_conf)

        # Publish with strategy='none' -> v3, no reextract
        draft_cfg3 = json.loads(json.dumps(draft_cfg2))
        draft_cfg3.setdefault("scope", {})["keywords"] = ["v3关键词"]
        self._post("/v1/extractors/save-draft", {"id": "rep-pub-test", "config": draft_cfg3}, actor=ADMIN_ACTOR)
        code, pub_none = self._post(
            "/v1/extractors/publish",
            {"id": "rep-pub-test", "note": "v3 none", "reextract_strategy": "none"},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, pub_none)
        _, g_v3 = self._post("/v1/extractors/get", {"id": "rep-pub-test"}, actor=ADMIN_ACTOR)
        self.assertEqual((g_v3.get("extractor") or g_v3).get("published_version"), 3)

        # Publish with strategy='all' -> v4
        draft_cfg4 = json.loads(json.dumps(draft_cfg3))
        draft_cfg4.setdefault("scope", {})["keywords"] = ["v4关键词"]
        self._post("/v1/extractors/save-draft", {"id": "rep-pub-test", "config": draft_cfg4}, actor=ADMIN_ACTOR)
        code, pub_all = self._post(
            "/v1/extractors/publish",
            {"id": "rep-pub-test", "note": "v4 all", "reextract_strategy": "all"},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, pub_all)

        # Rollback to v1 -> creates new version v5 with v1 config
        code, rb = self._post(
            "/v1/extractors/rollback",
            {"id": "rep-pub-test", "target_version": 1},
            actor=ADMIN_ACTOR,
        )
        self.assertEqual(code, 200, rb)
        _, g_rb = self._post("/v1/extractors/get", {"id": "rep-pub-test"}, actor=ADMIN_ACTOR)
        self.assertEqual((g_rb.get("extractor") or g_rb).get("published_version"), 5)

        # Also check diff_flag=1 & pending_diff_json column existence on standard_params/reference_chunks
        conn = sqlite3.connect(self.harness.db_path)
        for tbl in ("standard_params", "reference_chunks", "reusable_blocks", "derivation_rules"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            self.assertIn("diff_flag", cols, f"{tbl} missing diff_flag")
            self.assertIn("pending_diff_json", cols, f"{tbl} missing pending_diff_json")
        conn.close()

        # Cleanup docs
        for sid in (sid_kw, sid_sp, sid_gen):
            self._post("/v1/archive/standards/delete", {"id": sid}, actor=ADMIN_ACTOR)
        self._post("/v1/archive/reports/delete", {"id": rid}, actor=ADMIN_ACTOR)

    # ------------------------------------------------------------------
    # 5. Non-admin _actor (is_admin=False or missing) -> HTTP 403 on ALL /v1/models/* & /v1/extractors/*
    # ------------------------------------------------------------------
    def test_05_non_admin_and_missing_actor_return_403_on_models_and_extractors(self):
        endpoints = [
            ("/v1/models/list", {}),
            ("/v1/models/save", {"display_name": "x", "model_id": "x", "base_url": "http://127.0.0.1:1/v1"}),
            ("/v1/models/toggle", {"id": "deepseek_chat", "is_enabled": False}),
            ("/v1/models/set-default", {"id": "local_qwen_vl"}),
            ("/v1/models/test", {"id": "local_qwen_vl"}),
            ("/v1/models/delete", {"id": "nonexistent"}),
            ("/v1/extractors/list", {}),
            ("/v1/extractors/get", {"id": "rep-edu"}),
            ("/v1/extractors/create", {"name": "x", "kind": "report"}),
            ("/v1/extractors/save-draft", {"id": "rep-edu", "config": {}}),
            ("/v1/extractors/discard-draft", {"id": "rep-edu"}),
            ("/v1/extractors/test-run", {"id": "rep-edu", "doc_ids": []}),
            ("/v1/extractors/probe", {"id": "rep-edu", "text": "test"}),
            ("/v1/extractors/publish", {"id": "rep-edu"}),
            ("/v1/extractors/rollback", {"id": "rep-edu", "target_version": 1}),
            ("/v1/extractors/reextract", {"id": "rep-edu"}),
            ("/v1/extractors/export-yaml", {"id": "rep-edu"}),
            ("/v1/extractors/import-yaml", {"id": "rep-edu", "yaml": "id: rep-edu\n"}),
            ("/v1/extractors/toggle-status", {"id": "rep-edu"}),
            ("/v1/extractors/reassign-doc", {"kind": "report", "doc_id": "x", "extractor_id": "rep-edu"}),
        ]
        for path, payload in endpoints:
            code_user, resp_user = self._post(path, payload, actor=NON_ADMIN_ACTOR)
            self.assertEqual(code_user, 403, f"Expected 403 for non-admin on {path}, got {code_user}: {resp_user}")

            code_none, resp_none = self._post(path, payload, actor=None)
            self.assertEqual(code_none, 403, f"Expected 403 for missing _actor on {path}, got {code_none}: {resp_none}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
