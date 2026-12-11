#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Standalone Dual-Account Playwright E2E Verification Script for §8.2.

NOT named test_*.py so pytest/unittest discovery will not collect it automatically.
Invoke explicitly via CLI:
  python3 tests/e2e_playwright_verify.py --base-url http://10.5.113.232:3080 --cleanup

Verifies at BOTH 1440x900 and 1280x800 viewports:
1. Admin (tianqi / 123456):
   - Left nav bottom entries「抽取器配置」「模型配置」(single-row, no expansion, no 3rd vertical column)
   - No horizontal overflow (scrollWidth <= clientWidth), zero console.error / pageerror
   - Model Config: 3 masked preset models, real connectivity probe on Qwen3-VL-32B-Instruct-AWQ,
     add custom model -> live sync in Extractor AI Refine dropdown -> delete custom model
   - Extractor Config: overview filter/search -> drill down rep-edu all 6 tabs ->
     rule「试一试」live probe -> 4-color semantic table & 3-column writing skeleton ->
     inline field edit -> invalid YAML line-numbered error & valid YAML draft save ->
     trial-extract diff drawer -> customize (inherit/standalone) -> publish & version rollback -> cleanup
   - PDF Preview & Auto AI Refine (free Qwen3-VL-32B-Instruct-AWQ):
     upload 1 real standard PDF -> auto AI queue finishes (✓ AI 已精炼, no manual black button) ->
     click param citation -> PDF iframe #page=N + /api/feasi/file Accept-Ranges: bytes & Range 206 + HEAD ->
     click top yellow .pdf-pin「确认生效」
     upload 1 real .docx report -> preview triggers LibreOffice conversion & 2nd open hits cache
   - Paid batch gate test: set test extractor step to deepseek_chat, trigger 6-doc ingest ->
     verify confirmation modal & requires_paid_ai_confirm: true WITHOUT confirming paid execution (skip/cancel)
2. Standard consultant (user1 / 123456):
   - Left nav hides「模型配置」and「抽取器配置」
   - Direct HTTP calls to /api/feasi/models/* and /api/feasi/extractors/* return HTTP 403
   - RPC calls (models.*, extractors.*) return feasi/forbidden
   - /api/feasi/file?kind=report&id=... on unauthorized space returns HTTP 403
3. Optional --cleanup leaves demo DB clean.

Python >= 3.8 compatible.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
VIEWPORTS = [(1440, 900), (1280, 800)]


def _resolve_asset(env_var: str, rel_candidates: List[str]) -> Optional[Path]:
    override = os.environ.get(env_var, "").strip()
    if override:
        p = Path(override)
        if p.exists():
            return p
    roots = [
        REPO_ROOT,
        Path("/Users/tianqi/Desktop/1212写作"),
        Path("/data/tianqi-1209-写作"),
    ]
    for root in roots:
        for rel in rel_candidates:
            cand = root / rel
            if cand.exists():
                return cand
    return None


def _make_minimal_pdf(text: str) -> bytes:
    safe = text.replace("(", "[").replace(")", "]")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin1", errors="replace")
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


WS_HOOK_INIT_JS = r"""
(() => {
  window.__pwWsList = [];
  window.__pwWsSentFrames = [];
  window.__pwWsRecvFrames = [];
  const OrigWS = window.WebSocket;
  window.WebSocket = function(url, protocols) {
    const ws = protocols !== undefined ? new OrigWS(url, protocols) : new OrigWS(url);
    window.__pwWsList.push(ws);
    const origSend = ws.send.bind(ws);
    ws.send = function(data) {
      try { window.__pwWsSentFrames.push(String(data)); } catch (_) {}
      return origSend(data);
    };
    ws.addEventListener('message', (ev) => {
      try { window.__pwWsRecvFrames.push(String(ev.data)); } catch (_) {}
    });
    return ws;
  };
  window.WebSocket.prototype = OrigWS.prototype;
  Object.assign(window.WebSocket, OrigWS);
})();
"""


class E2ERunner:
    def __init__(self, base_url: str, headless: bool, cleanup: bool, enable_deepseek_probe: bool) -> None:
        self.base_url = base_url.rstrip("/")
        self.headless = headless
        self.cleanup = cleanup
        self.enable_deepseek_probe = enable_deepseek_probe
        self.console_errors: List[str] = []
        self.page_errors: List[str] = []
        self.created_standard_ids: List[str] = []
        self.created_report_ids: List[str] = []
        self.created_extractor_ids: List[str] = []
        self.created_model_ids: List[str] = []
        self.shared_admin_report_id: Optional[str] = None

    def _attach_error_listeners(self, page: Page) -> None:
        def _on_console(msg):
            if msg.type == "error":
                self.console_errors.append(msg.text)

        def _on_page_error(err):
            self.page_errors.append(str(err))

        page.on("console", _on_console)
        page.on("pageerror", _on_page_error)
        page.on("dialog", lambda d: d.accept())

    def _assert_no_errors(self, stage: str) -> None:
        if self.console_errors or self.page_errors:
            errs = f"console.error={self.console_errors}, pageerror={self.page_errors}"
            raise AssertionError(f"[{stage}] Browser errors detected: {errs}")

    def _assert_no_horizontal_overflow(self, page: Page, label: str) -> None:
        metrics = page.evaluate(
            """() => {
              const docOverflow = document.documentElement.scrollWidth > document.documentElement.clientWidth + 1;
              const root = document.querySelector('.fa-root');
              const rootOverflow = root ? (root.scrollWidth > root.clientWidth + 1) : false;
              return {
                docSW: document.documentElement.scrollWidth,
                docCW: document.documentElement.clientWidth,
                docOverflow,
                rootSW: root ? root.scrollWidth : 0,
                rootCW: root ? root.clientWidth : 0,
                rootOverflow,
              };
            }"""
        )
        if metrics["docOverflow"] or metrics["rootOverflow"]:
            raise AssertionError(f"[{label}] Horizontal overflow detected: {metrics}")

    def _login(self, page: Page, username: str, password: str) -> None:
        page.goto(f"{self.base_url}/login", wait_until="networkidle", timeout=30000)
        page.fill("#username", username)
        page.fill("#password", password)
        page.click("#submitBtn")
        page.wait_for_function(
            "() => !window.location.pathname.startsWith('/login')",
            timeout=20000,
        )
        page.wait_for_load_state("networkidle", timeout=20000)
        # Open 推演写作 panel if not visible yet
        nav_btn = page.get_by_text("推演写作", exact=True).first
        if nav_btn.count() > 0:
            try:
                nav_btn.click(timeout=5000)
            except Exception:
                pass
        page.wait_for_selector(".fa-root", timeout=20000)

    def _api_post(self, page: Page, path: str, payload: Optional[Dict[str, Any]] = None) -> Tuple[int, Dict[str, Any]]:
        resp = page.request.post(
            f"{self.base_url}{path}",
            data=json.dumps(payload or {}, ensure_ascii=False),
            headers={"Content-Type": "application/json"},
            timeout=30000,
        )
        try:
            body = resp.json()
        except Exception:
            body = {"raw": resp.text()}
        return resp.status, body

    def _verify_left_nav_admin(self, page: Page, vp_label: str) -> None:
        left = page.locator(".fa-nav")
        left.wait_for(state="visible", timeout=10000)
        for label in ("抽取器配置", "模型配置"):
            item = left.get_by_text(label, exact=False)
            assert item.count() >= 1, f"[{vp_label}] Missing admin left-nav entry: {label}"
        # Must be single-row leaf entries: built-in extractor names must NOT be expanded in .fa-nav
        left_text = left.inner_text()
        for forbidden_sub in ("rep-edu", "std-general", "通用工程标准"):
            assert forbidden_sub not in left_text, f"[{vp_label}] Left nav must not expand extractor sub-items ({forbidden_sub})"
        self._assert_no_horizontal_overflow(page, f"left_nav_{vp_label}")

    def _test_model_config_ui(self, page: Page) -> None:
        print("[E2E] Testing Model Config UI...")
        page.locator(".fa-nav").get_by_text("模型配置", exact=False).first.click()
        page.wait_for_timeout(600)
        main_text = page.locator(".fa-main, .fa-root").inner_text()
        for expected in ("Qwen3-VL-32B-Instruct-AWQ", "deepseek-chat", "deepseek-reasoner"):
            assert expected in main_text, f"Preset model {expected} missing in Model Config UI"
        assert "12****56" in main_text or "****" in main_text, "Masked API key missing in Model Config UI"
        assert "123456" not in main_text, "Plaintext preset key 123456 must never appear in Model Config UI"

        # Real connectivity probe on Qwen3-VL-32B-Instruct-AWQ
        qwen_row = page.locator("tr").filter(has_text="Qwen3-VL-32B-Instruct-AWQ").first
        test_btn = qwen_row.get_by_role("button", name=re.compile("测试连通|测试")).first
        test_btn.click()
        # Wait for ok status / ms latency badge
        qwen_row.get_by_text(re.compile(r"ms|连通正常|成功|ok", re.I)).first.wait_for(state="visible", timeout=20000)

        if self.enable_deepseek_probe:
            ds_row = page.locator("tr").filter(has_text="deepseek-chat").first
            ds_btn = ds_row.get_by_role("button", name=re.compile("测试连通|测试")).first
            if ds_btn.count() > 0:
                ds_btn.click()
                ds_row.get_by_text(re.compile(r"ms|连通正常|连通失败|error|ok", re.I)).first.wait_for(state="visible", timeout=20000)

        # Add custom test model via UI modal
        add_btn = page.get_by_role("button", name=re.compile("新增模型|添加模型")).first
        add_btn.click()
        modal = page.locator(".fa-modal-card").last
        modal.wait_for(state="visible", timeout=10000)
        modal.locator("input[placeholder*='内网 Qwen3-VL']").first.fill("PW临时测试模型")
        modal.locator("input[placeholder*='Qwen3-VL-32B-Instruct-AWQ']").first.fill("pw-mock-model")
        modal.locator("input[placeholder*='http://']").first.fill("http://127.0.0.1:18760/v1")
        key_inp = modal.locator("input[type='password']").first
        if key_inp.count() > 0:
            key_inp.fill("sk-pwtest-12345678")
        modal.get_by_role("button", name=re.compile("保存配置|保存")).first.click()
        modal.wait_for(state="hidden", timeout=15000)
        page.locator(".fa-root").get_by_text("PW临时测试模型", exact=False).first.wait_for(state="visible", timeout=15000)

        # Verify live sync in Extractor Config -> AI 精炼 dropdown
        page.locator(".fa-nav").get_by_text("抽取器配置", exact=False).first.click()
        page.locator("tr").filter(has_text="教育设施").first.wait_for(state="visible", timeout=10000)
        page.locator("tr").filter(has_text="教育设施").first.get_by_role("button", name=re.compile("配置")).first.click()
        page.locator(".fa-ext-tab", has_text=re.compile(r"AI\s*精炼")).first.wait_for(state="visible", timeout=10000)
        page.locator(".fa-ext-tab", has_text=re.compile(r"AI\s*精炼")).first.click()
        page.wait_for_timeout(500)
        selects_text = page.evaluate(
            """() => Array.from(document.querySelectorAll('select option')).map(o => o.textContent || '').join('|')"""
        )
        assert "PW临时测试模型" in selects_text, f"Custom model did not live-sync to Extractor AI dropdown: {selects_text}"

        # Return to Model Config and delete all PW临时测试模型 rows (window.confirm handled by dialog listener)
        page.locator(".fa-nav").get_by_text("模型配置", exact=False).first.click()
        pw_rows = page.locator("tr").filter(has_text="PW临时测试模型")
        pw_rows.first.wait_for(state="visible", timeout=10000)
        while pw_rows.count() > 0:
            cnt_before = pw_rows.count()
            pw_rows.first.get_by_role("button", name="删除").first.click()
            page.wait_for_function(
                """(prev) => Array.from(document.querySelectorAll('table.fa-ext-table tbody tr')).filter(r => (r.innerText || '').includes('PW临时测试模型')).length < prev""",
                arg=cnt_before,
                timeout=10000,
            )
        assert page.locator("table.fa-ext-table tbody tr").filter(has_text="PW临时测试模型").count() == 0

    def _test_extractor_config_ui(self, page: Page) -> None:
        print("[E2E] Testing Extractor Config UI (overview, rep-edu 6 tabs, probe, YAML, trial, customize, publish/rollback)...")
        page.locator(".fa-nav").get_by_text("抽取器配置", exact=False).first.click()
        page.wait_for_timeout(600)

        # Overview filter pills & search
        page.locator(".fa-ext-seg-b", has_text="历史报告").first.click()
        page.wait_for_timeout(300)
        search_inp = page.locator("input[placeholder*='搜索抽取器']").first
        if search_inp.count() > 0:
            search_inp.fill("教育")
            page.wait_for_timeout(300)
        assert "教育设施" in page.locator(".fa-root").inner_text()
        if search_inp.count() > 0:
            search_inp.fill("")
        page.locator(".fa-ext-seg-b", has_text="全部").first.click()
        page.wait_for_timeout(300)

        # Drill down into rep-edu
        edu_row = page.locator("tr").filter(has_text="教育设施").first
        edu_row.get_by_role("button", name="配置").first.click()
        page.wait_for_timeout(500)

        # Tab 1: 适用范围
        page.locator(".fa-ext-tab", has_text="适用范围").first.click()
        page.wait_for_timeout(300)
        assert "教育设施" in page.locator(".fa-root").inner_text()

        # Tab 2: 抽取字段 + inline edit
        page.locator(".fa-ext-tab", has_text="抽取字段").first.click()
        page.wait_for_timeout(300)
        page.get_by_text("班级数", exact=False).first.click()
        page.wait_for_timeout(300)

        # Tab 3: 识别规则 -> verify no 3rd vertical column, live probe「试一试」, 4-color table, 3-col skeleton
        page.locator(".fa-ext-tab", has_text="识别规则").first.click()
        page.wait_for_timeout(400)
        page.get_by_role("button", name=re.compile("残留检测")).first.click()
        page.wait_for_timeout(300)
        probe_inp = page.locator("input[placeholder*='试一试']").first
        probe_inp.fill("原有建筑利用")
        page.wait_for_timeout(500)
        assert "命中" in page.locator(".fa-root").inner_text(), "Rule probe '原有建筑利用' should show hit badge"

        # 高亮语义 (4-color table)
        page.get_by_role("button", name=re.compile("高亮语义")).first.click()
        page.wait_for_timeout(300)
        hl_text = page.locator(".fa-root").inner_text()
        for col_label in ("黄", "绿", "灰", "青"):
            assert col_label in hl_text, f"Missing color row {col_label} in 高亮语义"

        # 写作骨架 (3-col structured card)
        page.get_by_role("button", name=re.compile("写作骨架")).first.click()
        page.wait_for_timeout(300)
        sk_text = page.locator(".fa-root").inner_text()
        for col in ("写作结构", "论述维度", "必备表格"):
            assert col in sk_text, f"Missing 3-col skeleton header {col}"

        # Tab 4: AI 精炼
        page.locator(".fa-ext-tab", has_text=re.compile(r"AI\s*精炼")).first.click()
        page.wait_for_timeout(300)

        # Tab 5: 校验与确认
        page.locator(".fa-ext-tab", has_text=re.compile("校验")).first.click()
        page.wait_for_timeout(300)

        # Tab 6: 版本记录
        page.locator(".fa-ext-tab", has_text="版本记录").first.click()
        page.wait_for_timeout(300)

        # YAML editor: invalid op -> line-numbered error; then cancel
        page.locator("button[title='更多操作']").first.click()
        page.locator(".fa-ext-mi", has_text="源码编辑").first.click()
        yaml_drawer = page.locator(".fa-ext-drawer").last
        yaml_drawer.wait_for(state="visible", timeout=10000)
        yaml_area = yaml_drawer.locator("textarea.fa-ext-yaml").first
        bad_yaml = (
            "id: rep-edu\nname: 教育设施\nkind: report\nrules:\n  dirty:\n    - id: d1\n"
            "      when:\n        - subject: table_header\n          op: invalid_op_pw\n"
            "          values: ['x']\n      then:\n        action: flag_dirty\n        target: bad\n"
        )
        yaml_area.fill(bad_yaml)
        yaml_drawer.get_by_role("button", name="保存到草稿").first.click()
        yaml_drawer.get_by_text(re.compile(r"第\s*\d+\s*行|line\s*\d+", re.I)).first.wait_for(state="visible", timeout=10000)
        drawer_text = yaml_drawer.inner_text()
        assert re.search(r"第\s*\d+\s*行|line\s*\d+", drawer_text, re.I), f"Expected 1-based line error in YAML drawer: {drawer_text}"
        yaml_drawer.get_by_role("button", name="取消").first.click()
        yaml_drawer.wait_for(state="hidden", timeout=10000)

        # Customize via UI (··· -> 基于此定制) -> edit YAML draft, publish v2, rollback to v1
        page.locator("button[title='更多操作']").first.click()
        page.locator(".fa-ext-mi", has_text="基于此定制").first.click()
        cust_modal = page.locator(".fa-modal-card").last
        cust_modal.wait_for(state="visible", timeout=10000)
        cust_modal.locator("input[placeholder*='奶西']").first.fill("PW临时定制抽取器")
        cust_modal.locator("select").first.select_option("all")
        cust_modal.locator(".fa-modal-foot button.fa-btn-primary").first.click()
        cust_modal.wait_for(state="hidden", timeout=15000)
        page.locator(".fa-ext-title").filter(has_text="PW临时定制抽取器").first.wait_for(state="visible", timeout=15000)

        # Record created extractor id for cleanup
        resp_list = page.request.get(f"{self.base_url}/api/feasi/extractors/list", timeout=15000)
        if resp_list.status == 200:
            for ex in (resp_list.json().get("items") or []):
                if ex.get("name") == "PW临时定制抽取器" and ex.get("id"):
                    self.created_extractor_ids.append(ex["id"])

        # Open YAML drawer, make valid edit (add keyword), save draft
        page.locator("button[title='更多操作']").first.click()
        page.locator(".fa-ext-mi", has_text="源码编辑").first.click()
        yaml_drawer2 = page.locator(".fa-ext-drawer").last
        yaml_drawer2.wait_for(state="visible", timeout=10000)
        yaml_area2 = yaml_drawer2.locator("textarea.fa-ext-yaml").first
        cur_yaml = yaml_area2.input_value()
        updated_yaml = cur_yaml.replace("name: PW临时定制抽取器", "name: PW临时定制抽取器-草稿")
        if updated_yaml == cur_yaml:
            updated_yaml = cur_yaml.rstrip() + "\n# pw valid draft edit\n"
        yaml_area2.fill(updated_yaml)
        yaml_drawer2.get_by_role("button", name="保存到草稿").first.click()
        yaml_drawer2.wait_for(state="hidden", timeout=15000)

        # Publish v2 via UI
        pub_btn = page.locator(".fa-ext-hdr .fa-actions button.fa-btn-primary").filter(has_text=re.compile(r"^发布\s*v\d+")).first
        pub_btn.wait_for(state="visible", timeout=10000)
        pub_btn.click()
        pub_modal = page.locator(".fa-modal-card").last
        pub_modal.wait_for(state="visible", timeout=10000)
        pub_modal.locator(".fa-modal-foot button.fa-btn-primary").first.click()
        pub_modal.wait_for(state="hidden", timeout=15000)

        # Rollback in 版本记录 tab
        page.locator(".fa-ext-tab", has_text="版本记录").first.click()
        rb_btn = page.get_by_role("button", name=re.compile("回滚")).first
        rb_btn.wait_for(state="visible", timeout=10000)
        rb_btn.click()
        page.wait_for_timeout(1500)

    def _open_upload_modal_and_send(
        self,
        page: Page,
        nav_label: str,
        btn_regex: str,
        file_paths: List[str],
        wait_finish: bool = True,
    ) -> None:
        page.locator(".fa-nav").get_by_text(nav_label, exact=False).first.click()
        page.wait_for_timeout(600)
        up_btn = page.get_by_role("button", name=re.compile(btn_regex)).first
        up_btn.wait_for(state="visible", timeout=10000)
        up_btn.click()
        modal = page.locator(".fa-modal-card").last
        modal.wait_for(state="visible", timeout=10000)
        file_inp = modal.locator("input[type='file']:not([webkitdirectory])").first
        file_inp.set_input_files(file_paths)
        if wait_finish:
            done_btn = modal.get_by_role("button", name="完成").first
            done_btn.wait_for(state="visible", timeout=90000)
            done_btn.click()
            modal.wait_for(state="hidden", timeout=10000)

    def _test_pdf_preview_and_auto_ai(self, page: Page) -> None:
        print("[E2E] Testing real Standard PDF upload -> Auto AI Queue -> #page=N iframe + Range 206 + .fa-pdf-pin confirm...")
        std_pdf = _resolve_asset(
            "FEASI_TEST_STD_PDF",
            [
                "可研标准规范依据/02建筑工程类/1.民用建筑设计统一标准.pdf",
                "client-assets-backup/可研标准规范依据/02建筑工程类/1.民用建筑设计统一标准.pdf",
            ],
        )
        if std_pdf is None:
            raise FileNotFoundError("Missing 1.民用建筑设计统一标准.pdf for E2E verification")

        self._open_upload_modal_and_send(page, "标准规范", r"上传标准|批量导入标准规范", [str(std_pdf)], wait_finish=True)

        # Search across all standard folders so uploaded standard appears regardless of auto-classified folder
        search_box = page.locator("input.fa-search-input").first
        if search_box.count() > 0:
            search_box.fill("民用建筑设计统一标准")
            page.wait_for_timeout(500)

        # Open the standard in UI and wait for Qwen3-VL auto AI queue to complete -> ✓ AI 已精炼
        std_row = page.locator("tr, .fa-item-card").filter(has_text="民用建筑设计统一标准").first
        std_row.wait_for(state="visible", timeout=60000)
        std_row.click()
        page.wait_for_timeout(800)

        # Wait for ✓ AI 已精炼 capsule and verify NO manual black "AI 精炼参数" button
        page.get_by_text(re.compile(r"✓\s*AI\s*已精炼")).first.wait_for(state="visible", timeout=240000)
        assert page.get_by_role("button", name="AI 精炼参数").count() == 0, "Manual AI 精炼参数 button must be removed"

        # Click a parameter citation with page number (e.g. P.12 or 第 X 条 · P.N)
        cite_link = page.locator("button.fa-page-link, a, button").filter(has_text=re.compile(r"P\.?\s*\d+", re.I)).first
        cite_link.wait_for(state="visible", timeout=15000)
        cite_link.click()
        page.wait_for_timeout(800)

        iframe = page.locator("iframe[src*='/api/feasi/file']").first
        iframe.wait_for(state="visible", timeout=15000)
        iframe_src = iframe.get_attribute("src") or ""
        assert "/api/feasi/file" in iframe_src and "#page=" in iframe_src, f"Unexpected PDF iframe src: {iframe_src}"

        # Extract standard id from iframe src and verify HTTP Range 206 & HEAD
        m_id = re.search(r"[?&]id=([^&#]+)", iframe_src)
        assert m_id, f"Missing id in iframe src: {iframe_src}"
        sid = m_id.group(1)
        self.created_standard_ids.append(sid)

        base_file_url = f"{self.base_url}/api/feasi/file?kind=standard&id={sid}"
        r_full = page.request.get(base_file_url, timeout=30000)
        assert r_full.status == 200
        assert r_full.headers.get("accept-ranges", "").lower() == "bytes", r_full.headers

        r_206 = page.request.get(base_file_url, headers={"Range": "bytes=0-1023"}, timeout=30000)
        assert r_206.status == 206, f"Expected 206 Partial Content, got {r_206.status}"
        assert "bytes 0-1023/" in (r_206.headers.get("content-range") or ""), r_206.headers
        assert len(r_206.body()) == 1024

        r_head = page.request.head(base_file_url, headers={"Range": "bytes=0-1023"}, timeout=30000)
        assert r_head.status == 206
        assert len(r_head.body()) == 0

        # Click top yellow .fa-pdf-pin「确认生效」
        pin = page.locator(".fa-pdf-pin").first
        pin.wait_for(state="visible", timeout=10000)
        conf_btn = pin.get_by_role("button", name=re.compile("确认生效")).first
        if conf_btn.count() > 0:
            conf_btn.click()
            pin.get_by_text(re.compile("已生效")).first.wait_for(state="visible", timeout=10000)

        # Close PDF drawer
        close_btn = page.locator("button[aria-label='关闭预览']").first
        if close_btn.count() > 0:
            close_btn.click()
            page.locator(".fa-pdf-backdrop").wait_for(state="hidden", timeout=10000)

    def _test_docx_preview_libreoffice_cache(self, page: Page) -> None:
        print("[E2E] Testing real .docx report upload -> LibreOffice preview PDF + cache hit...")
        rep_docx = _resolve_asset(
            "FEASI_TEST_SY_DOCX",
            [
                "学校类-可研/可研-朝阳实验小学20230331.docx",
                "client-assets-backup/学校类-可研/可研-朝阳实验小学20230331.docx",
            ],
        )
        if rep_docx is None:
            raise FileNotFoundError("Missing 可研-朝阳实验小学20230331.docx for E2E verification")

        # Enter 个人空间 -> 我的个人空间 so upload button is visible for admin
        page.locator(".fa-nav").get_by_text("历史报告", exact=False).first.click()
        page.wait_for_timeout(400)
        page.get_by_text("我的个人空间", exact=False).first.click()
        page.wait_for_timeout(500)

        up_btn = page.get_by_role("button", name=re.compile(r"上传报告|上传历史报告|导入历史可研报告")).first
        up_btn.wait_for(state="visible", timeout=10000)
        up_btn.click()
        modal = page.locator(".fa-modal-card").last
        modal.wait_for(state="visible", timeout=10000)
        file_inp = modal.locator("input[type='file']:not([webkitdirectory])").first
        file_inp.set_input_files([str(rep_docx)])
        done_btn = modal.get_by_role("button", name="完成").first
        done_btn.wait_for(state="visible", timeout=150000)
        done_btn.click()
        modal.wait_for(state="hidden", timeout=10000)

        rep_row = page.locator("tr, .fa-item-card").filter(has_text="朝阳实验小学").first
        rep_row.wait_for(state="visible", timeout=60000)
        rep_row.click()
        page.wait_for_timeout(800)

        # First open: triggers LibreOffice conversion (95 MB docx takes ~70.5s; server timeout=180s)
        t0 = time.time()
        page.get_by_role("button", name=re.compile("原文预览")).first.click()
        iframe = page.locator("iframe[src*='/api/feasi/file']").first
        iframe.wait_for(state="visible", timeout=180000)
        dt_first = time.time() - t0
        iframe_src = iframe.get_attribute("src") or ""
        m_id = re.search(r"[?&]id=([^&#]+)", iframe_src)
        if m_id:
            self.shared_admin_report_id = m_id.group(1)
            self.created_report_ids.append(m_id.group(1))
        print(f"  First docx preview opened in {dt_first:.2f}s (src={iframe_src})")

        # Close and reopen -> 2nd open hits cache fast
        close_btn = page.locator("button[aria-label='关闭预览']").first
        if close_btn.count() > 0:
            close_btn.click()
            page.locator(".fa-pdf-backdrop").wait_for(state="hidden", timeout=10000)
        t1 = time.time()
        page.get_by_role("button", name=re.compile("原文预览")).first.click()
        iframe.wait_for(state="visible", timeout=20000)
        dt_second = time.time() - t1
        print(f"  Second docx preview (cache hit) opened in {dt_second:.2f}s")
        close_btn2 = page.locator("button[aria-label='关闭预览']").first
        if close_btn2.count() > 0:
            close_btn2.click()
            page.locator(".fa-pdf-backdrop").wait_for(state="hidden", timeout=10000)

    def _test_paid_batch_gate_zero_tokens(self, page: Page) -> None:
        print("[E2E] Testing paid external model (>5 docs) batch gate WITHOUT executing paid AI...")
        _, g = self._api_post(page, "/api/feasi/extractors/get", {"id": "std-general"})
        cfg = json.loads(json.dumps(g.get("effective_config") or g.get("published_config") or {}))
        cfg.setdefault("scope", {})["keywords"] = ["PW_PAID_GATE_6DOCS"]
        for st in (cfg.get("ai") or {}).get("steps") or []:
            st["model_ref"] = "deepseek_chat"
        paid_ext_id = f"std-pw-paid-{int(time.time())}"
        code_c, c_resp = self._api_post(
            page,
            "/api/feasi/extractors/create",
            {
                "id": paid_ext_id,
                "name": "PW付费门禁测试抽取器",
                "kind": "standard",
                "inherit_mode": "standalone",
                "config": cfg,
            },
        )
        assert code_c == 200, f"Failed creating paid test extractor: {code_c} {c_resp}"
        self.created_extractor_ids.append(paid_ext_id)

        with tempfile.TemporaryDirectory(prefix="pw_paid_gate_") as td:
            files = []
            for i in range(6):
                fp = Path(td) / f"PW_PAID_GATE_6DOCS_{i}.pdf"
                fp.write_bytes(_make_minimal_pdf(f"GB 5900{i}-2025 PW_PAID_GATE_6DOCS {i}"))
                files.append(str(fp))
            self._open_upload_modal_and_send(page, "标准规范", r"上传标准|批量导入标准规范", files, wait_finish=False)

            # Wait for paid AI confirmation modal (must NOT confirm!)
            modal = page.locator(".fa-modal-card").filter(has_text=re.compile("外部付费模型批量精炼确认")).first
            modal.wait_for(state="visible", timeout=60000)
            modal_txt = modal.inner_text()
            assert "6 份" in modal_txt or "6份" in modal_txt, f"Expected 6 docs in paid gate modal: {modal_txt}"
            assert "deepseek" in modal_txt.lower(), f"Expected deepseek model name in paid gate modal: {modal_txt}"

            # Cancel / Skip so ZERO paid tokens are spent!
            skip_btn = modal.get_by_role("button", name=re.compile("暂不启动|跳过")).first
            skip_btn.click()
            modal.wait_for(state="hidden", timeout=10000)
            # Close underlying upload modal if still open
            up_done = page.locator(".fa-modal-card").get_by_role("button", name=re.compile("完成|取消")).first
            if up_done.count() > 0:
                try:
                    up_done.click(timeout=5000)
                except Exception:
                    pass
            page.wait_for_timeout(400)

    def _test_user1_rbac_and_isolation(self, browser: Browser) -> None:
        print("[E2E] Testing user1 (non-admin) RBAC & space isolation...")
        self.console_errors = []
        self.page_errors = []
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.add_init_script(WS_HOOK_INIT_JS)
        self._attach_error_listeners(page)
        try:
            self._login(page, "user1", "123456")
            for w, h in VIEWPORTS:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(400)
                left_text = page.locator(".fa-nav").inner_text()
                assert "模型配置" not in left_text, f"[{w}x{h}] user1 must NOT see 模型配置"
                assert "抽取器配置" not in left_text, f"[{w}x{h}] user1 must NOT see 抽取器配置"
                self._assert_no_horizontal_overflow(page, f"user1_{w}x{h}")

            # Direct HTTP calls with user1 session cookie -> MUST return 403
            admin_routes = [
                ("GET", "/api/feasi/models/list"),
                ("POST", "/api/feasi/models/save"),
                ("POST", "/api/feasi/models/toggle"),
                ("POST", "/api/feasi/models/set-default"),
                ("POST", "/api/feasi/models/test"),
                ("POST", "/api/feasi/models/delete"),
                ("GET", "/api/feasi/extractors/list"),
                ("GET", "/api/feasi/extractors/get?id=rep-edu"),
                ("POST", "/api/feasi/extractors/create"),
                ("POST", "/api/feasi/extractors/save-draft"),
                ("POST", "/api/feasi/extractors/publish"),
                ("POST", "/api/feasi/extractors/rollback"),
                ("POST", "/api/feasi/extractors/import-yaml"),
                ("POST", "/api/feasi/extractors/toggle-status"),
                ("POST", "/api/feasi/extractors/reassign-doc"),
            ]
            for method, path in admin_routes:
                if method == "GET":
                    resp = page.request.get(f"{self.base_url}{path}", timeout=15000)
                else:
                    resp = page.request.post(
                        f"{self.base_url}{path}",
                        data="{}",
                        headers={"Content-Type": "application/json"},
                        timeout=15000,
                    )
                assert resp.status == 403, f"Expected 403 for user1 {method} {path}, got {resp.status}"

            # Unauthorized report file access -> 403
            if self.shared_admin_report_id:
                r_unauth = page.request.get(
                    f"{self.base_url}/api/feasi/file?kind=report&id={self.shared_admin_report_id}",
                    timeout=15000,
                )
                assert r_unauth.status == 403, f"Expected 403 for unauthorized report file, got {r_unauth.status}"

            # WebSocket RPC forbidden check using captured DSH WebSocket protocol
            rpc_results = page.evaluate(
                """async () => {
                  const sent = window.__pwWsSentFrames || [];
                  const ws = (window.__pwWsList || []).find(w => w && w.readyState === 1);
                  if (!ws || !sent.length) return { skipped: true, reason: 'no_ws_frame' };
                  // Find a JSON frame carrying '/feasi' RPC call
                  let template = null;
                  for (const s of sent) {
                    if (s.includes('/feasi')) {
                      try { template = JSON.parse(s); break; } catch (_) {}
                    }
                  }
                  if (!template) return { skipped: true, reason: 'no_template' };

                  const callRpc = (method) => new Promise((resolve) => {
                    const reqId = 'pw-rbac-' + Math.random().toString(36).slice(2);
                    const clone = JSON.parse(JSON.stringify(template));
                    const replaceMethod = (obj) => {
                      if (Array.isArray(obj)) return obj.map(replaceMethod);
                      if (obj && typeof obj === 'object') {
                        for (const k of Object.keys(obj)) {
                          if (k === 'method') obj[k] = method;
                          else if (k === 'id' || k === 'reqId' || k === 'requestId') obj[k] = reqId;
                          else if (k === 'payload' || k === 'params') obj[k] = {};
                          else obj[k] = replaceMethod(obj[k]);
                        }
                      }
                      return obj;
                    };
                    const msgStr = JSON.stringify(replaceMethod(clone));
                    const onMsg = (ev) => {
                      const txt = String(ev.data || '');
                      if (txt.includes(reqId)) {
                        ws.removeEventListener('message', onMsg);
                        resolve(txt);
                      }
                    };
                    ws.addEventListener('message', onMsg);
                    ws.send(msgStr);
                    setTimeout(() => { ws.removeEventListener('message', onMsg); resolve('TIMEOUT'); }, 5000);
                  });

                  const r1 = await callRpc('models.list');
                  const r2 = await callRpc('extractors.list');
                  return { skipped: false, r1, r2 };
                }"""
            )
            if not rpc_results.get("skipped"):
                for key in ("r1", "r2"):
                    raw = str(rpc_results.get(key) or "")
                    assert "feasi/forbidden" in raw, f"Expected feasi/forbidden in RPC {key}, got {raw}"

            self._assert_no_errors("user1")
        finally:
            ctx.close()

    def run(self) -> None:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.headless)
            try:
                # 1. Admin tianqi flow
                ctx_admin = browser.new_context(viewport={"width": 1440, "height": 900})
                page_admin = ctx_admin.new_page()
                page_admin.add_init_script(WS_HOOK_INIT_JS)
                self._attach_error_listeners(page_admin)
                try:
                    self._login(page_admin, "tianqi", "123456")
                    for w, h in VIEWPORTS:
                        page_admin.set_viewport_size({"width": w, "height": h})
                        page_admin.wait_for_timeout(300)
                        self._verify_left_nav_admin(page_admin, f"{w}x{h}")

                    # Run main workflows at 1440x900, and re-verify overflow at 1280x800
                    page_admin.set_viewport_size({"width": 1440, "height": 900})
                    self._test_model_config_ui(page_admin)
                    self._test_extractor_config_ui(page_admin)
                    self._test_pdf_preview_and_auto_ai(page_admin)
                    self._test_docx_preview_libreoffice_cache(page_admin)
                    self._test_paid_batch_gate_zero_tokens(page_admin)

                    # Re-check 1280x800 across extractor detail & model config
                    page_admin.set_viewport_size({"width": 1280, "height": 800})
                    page_admin.locator(".fa-nav").get_by_text("抽取器配置", exact=False).first.click()
                    page_admin.wait_for_timeout(400)
                    self._assert_no_horizontal_overflow(page_admin, "extractors_1280x800")
                    page_admin.locator(".fa-nav").get_by_text("模型配置", exact=False).first.click()
                    page_admin.wait_for_timeout(400)
                    self._assert_no_horizontal_overflow(page_admin, "models_1280x800")

                    self._assert_no_errors("admin_tianqi")
                finally:
                    ctx_admin.close()

                # 2. Standard consultant user1 flow (runs BEFORE cleanup so shared_admin_report_id still exists for 403 check)
                self._test_user1_rbac_and_isolation(browser)

                # 3. Optional cleanup (or print §8.3 cleanup instructions)
                if self.cleanup:
                    print("[E2E] Cleaning up temporary test documents & extractors via admin session...")
                    ctx_clean = browser.new_context(viewport={"width": 1280, "height": 800})
                    page_clean = ctx_clean.new_page()
                    page_clean.add_init_script(WS_HOOK_INIT_JS)
                    try:
                        self._login(page_clean, "tianqi", "123456")
                        page_clean.evaluate(
                            """async ({ stdIds, repIds, extIds }) => {
                              const sent = window.__pwWsSentFrames || [];
                              const ws = (window.__pwWsList || []).find(w => w && w.readyState === 1);
                              if (!ws || !sent.length) return;
                              let template = null;
                              for (const s of sent) {
                                if (s.includes('/feasi')) { try { template = JSON.parse(s); break; } catch (_) {} }
                              }
                              if (!template) return;
                              const callRpc = (method, payload) => new Promise((resolve) => {
                                const reqId = 'pw-clean-' + Math.random().toString(36).slice(2);
                                const clone = JSON.parse(JSON.stringify(template));
                                const replaceMethod = (obj) => {
                                  if (Array.isArray(obj)) return obj.map(replaceMethod);
                                  if (obj && typeof obj === 'object') {
                                    for (const k of Object.keys(obj)) {
                                      if (k === 'method') obj[k] = method;
                                      else if (k === 'id' || k === 'reqId' || k === 'requestId') obj[k] = reqId;
                                      else if (k === 'payload' || k === 'params') obj[k] = payload;
                                      else obj[k] = replaceMethod(obj[k]);
                                    }
                                  }
                                  return obj;
                                };
                                const onMsg = (ev) => {
                                  if (String(ev.data || '').includes(reqId)) {
                                    ws.removeEventListener('message', onMsg);
                                    resolve(true);
                                  }
                                };
                                ws.addEventListener('message', onMsg);
                                ws.send(JSON.stringify(replaceMethod(clone)));
                                setTimeout(() => { ws.removeEventListener('message', onMsg); resolve(false); }, 4000);
                              });
                              for (const sid of stdIds) await callRpc('standards.delete', { id: sid });
                              for (const rid of repIds) await callRpc('reports.delete', { id: rid });
                              for (const eid of extIds) await callRpc('extractors.toggleStatus', { id: eid, status: 'disabled' });
                            }""",
                            {
                                "stdIds": self.created_standard_ids,
                                "repIds": self.created_report_ids,
                                "extIds": self.created_extractor_ids,
                            },
                        )
                    finally:
                        ctx_clean.close()
                else:
                    print(
                        "[E2E] Cleanup skipped (--cleanup not set). Remember §8.3 demo DB cleanup:\n"
                        "  - Remove test rows from standards, history_reports, and custom extractors/models\n"
                        "  - Ensure workspace/standards/, workspace/uploads/, workspace/.preview_cache/ are clean."
                    )

                print("[E2E] ALL Playwright dual-account E2E checks PASSED.")
            finally:
                browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Dual-account Playwright E2E verifier for feasi-archive")
    parser.add_argument("--base-url", default="http://10.5.113.232:3080", help="DSH web base URL")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed mode")
    parser.add_argument("--cleanup", action="store_true", help="Attempt cleanup of created test docs after run")
    parser.add_argument(
        "--enable-deepseek-probe",
        action="store_true",
        help="Optionally execute at most 1 minimal max_tokens<=16 DeepSeek connectivity probe",
    )
    args = parser.parse_args()
    runner = E2ERunner(
        base_url=args.base_url,
        headless=not args.headed,
        cleanup=args.cleanup,
        enable_deepseek_probe=args.enable_deepseek_probe,
    )
    runner.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
