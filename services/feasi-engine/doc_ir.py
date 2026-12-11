"""
Document Intermediate Representation (DocIR) builder for PDFs and DOCXs.

Responsibilities (programmatic structure parsing, zero hardcoded domain knowledge):
- PDF text-layer extraction via `pdftotext -layout` + watermark/fullwidth cleanup
- Cover-only / no-body detection (`no_body=True`) so cover scans never produce hallucinated units
- Mandatory clause list extraction from official announcement pages
- Commentary (`条文说明`) boundary detection (preserves commentary blocks for rationale/tables)
- Selective Vision transcription (concurrency <= 4) for scanned pages, garbled OCR, fragmented
  digit layouts (e.g. Founder typesetting), and image-embedded / ragged tables
- Markdown & text-layout table parsing + cross-page table continuation merging (`续表` / headless top table)
- DOCX → DocIR conversion reusing `docx_engine.parse_docx_structure`
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from knowledge_schema import normalize_fullwidth
from pdf_extractor import (
    _render_pages_to_dir,
    assess_page_quality,
    ocr_pages_with_tesseract,
    parse_toc_and_mandatory_clauses,
    strip_watermarks_and_noise,
    validate_pdf_file,
)

# Regex patterns for standard structure recognition
CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百零\d]+[章编节](?:\s+[\u4e00-\u9fff、，（）()\w]{1,28})?|附录\s*[A-Za-z一二三四五六七八九十\d]+(?:\s+[\u4e00-\u9fff、，（）()]{1,28})?|\d+(?:\.\d+)?\s+[\u4e00-\u9fff]{2,26})\s*$"
)
CLAUSE_START_RE = re.compile(
    r"^\s*(?:(\d+(?:\s*\.\s*\d+){2,3})\s+|(第[一二三四五六七八九十百零\d]+条)\s+)"
)
TABLE_CAPTION_RE = re.compile(
    r"^\s*((?:续\s*)?(?:附\s*)?表\s*\d+(?:\s*[\-.—－·．]\s*\d+)*)\s*(.*)$"
)
APPENDIX_TABLE_CAPTION_RE = re.compile(
    r"^\s*(附\s*[：:]|附\s*件\s*[\d一二三四五六七八九十]*\s*[:：]?)\s*(.*)$"
)
FEE_OR_QUOTA_TABLE_TITLE_RE = re.compile(
    r"^\s*[\u4e00-\u9fff0-9A-Za-z（）()《》\-—]{2,36}(?:收费标准|费率表|取费标准|控制数费率表|定额表|指标表|标准表|配置标准表)\s*(?:单位\s*[:：].*)?$"
)
TABLE_NOTE_RE = re.compile(r"^\s*注\s*[：:\s]")

COVER_MARKERS = (
    "中华人民共和国国家标准",
    "中华人民共和国行业标准",
    "工程项目建设标准",
    "住房和城乡建设部",
    "批准部门",
    "主编部门",
    "施行日期",
    "实施日期",
    "中国计划出版社",
    "中国建筑工业出版社",
    "标准书号",
    "ISBN",
    "版权所有",
    "定价",
    "翻印必究",
    "图书在版编目",
    "CIP",
)

BOILERPLATE_HEAD_MARKERS = (
    "前言",
    "目次",
    "目录",
    "Contents",
    "本标准用词说明",
    "本规范用词说明",
    "本建设标准用词和用语说明",
    "引用标准名录",
    "List of Quoted Standards",
    "修订说明",
    "本标准主要起草人",
    "主要起草单位",
    "主编单位",
    "参编单位",
)


def _pdftotext_layout_pages(pdf_path: str) -> List[str]:
    """Run `pdftotext -layout` once and split pages on form-feed."""
    try:
        res = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        raw = res.stdout or ""
        pages = raw.split("\x0c")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        return pages
    except Exception:
        return []


FOUNDER_PUA_MAP = {
    "\ue010": ".",
    "\ue011": "-",
    "\ue00c": ",",
    "\ue00d": "-",
    "\ue00e": ".",
    "\ue00f": "/",
    "\ue012": ":",
    "\ue013": ";",
    "\ue003": " ",
}


def _reconstruct_page_from_bbox(pdf_path: str, page_no: int) -> str:
    """
    Reconstruct a clean visual text/table page from `pdftotext -bbox` coordinates.
    Fixes Chinese Founder (方正书版) vertical digit fragmentation & PUA punctuation (U+E010/E011)
    deterministically in milliseconds without Vision calls.
    """
    try:
        res = subprocess.run(
            ["pdftotext", "-f", str(page_no), "-l", str(page_no), "-bbox", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        xml_txt = res.stdout or ""
        if not xml_txt.strip():
            return ""
        root = ET.fromstring(xml_txt)
    except Exception:
        return ""

    ns = {"x": "http://www.w3.org/1999/xhtml"}
    words: List[Tuple[float, float, float, float, str]] = []
    for w in root.findall(".//x:word", ns):
        txt = w.text or ""
        for k, v in FOUNDER_PUA_MAP.items():
            if k in txt:
                txt = txt.replace(k, v)
        txt = unicodedata.normalize("NFKC", txt)
        if not txt.strip():
            continue
        x0 = float(w.attrib["xMin"])
        y0 = float(w.attrib["yMin"])
        x1 = float(w.attrib["xMax"])
        y1 = float(w.attrib["yMax"])
        words.append((y0, x0, x1, y1, txt))

    if not words:
        return ""

    # Cluster words into visual lines by vertical center (3.6pt tolerance handles 0.5pt Founder offset)
    words.sort(key=lambda t: ((t[0] + t[3]) / 2.0, t[1]))
    lines: List[List[Any]] = []
    for w in words:
        yc = (w[0] + w[3]) / 2.0
        if lines and abs(yc - lines[-1][0]) <= 3.6:
            lines[-1][1].append(w)
            lines[-1][0] = sum((x[0] + x[3]) / 2.0 for x in lines[-1][1]) / len(lines[-1][1])
        else:
            lines.append([yc, [w]])

    out_lines: List[str] = []
    for _, lwords in lines:
        lwords.sort(key=lambda t: t[1])
        parts: List[str] = []
        prev_x0: Optional[float] = None
        prev_x1: Optional[float] = None
        prev_w: float = 0.0
        prev_txt = ""
        for y0, x0, x1, y1, txt in lwords:
            cur_w = x1 - x0
            if prev_x1 is not None and prev_x0 is not None:
                gap = x0 - prev_x1
                prev_single_num = len(prev_txt) == 1 and bool(re.match(r"[0-9.\-—]", prev_txt))
                cur_single_num = len(txt) == 1 and bool(re.match(r"[0-9.\-—]", txt))
                is_num_pair = bool(re.search(r"[0-9.\-—]$", prev_txt)) and bool(re.match(r"^[0-9.\-—]", txt))
                # Wide-box single Founder digits overlap intra-number (x0 - prev_x0 ~ 4.1pt vs col break >= 5.1pt)
                if prev_single_num and cur_single_num and prev_w >= 7.0:
                    if (x0 - prev_x0) > max(5.0, prev_w * 0.56):
                        parts.append("   ")
                elif gap > 8.0 or (is_num_pair and gap > 1.2):
                    parts.append("   ")
                elif gap > 2.5:
                    parts.append(" ")
            # Poppler occasionally fuses two adjacent wide-box Founder digits across a narrow column gap
            # into a single 2-digit <word> with abnormal width (>= 15.5pt vs normal ~12.9pt).
            if len(txt) == 2 and re.fullmatch(r"[0-9]{2}", txt) and cur_w >= 15.5:
                parts.append(txt[0])
                parts.append("   ")
                parts.append(txt[1])
            else:
                parts.append(txt)
            prev_x0 = x0
            prev_x1 = x1
            prev_w = cur_w
            prev_txt = txt
        line_str = "".join(parts).strip()
        if line_str:
            out_lines.append(line_str)

    # Strip isolated trailing page number (single integer at very bottom)
    if out_lines and re.fullmatch(r"[\-—·\s]*\d{1,3}[\-—·\s]*", out_lines[-1]):
        out_lines.pop()

    return strip_watermarks_and_noise(normalize_fullwidth("\n".join(out_lines)))


def detect_fragmented_digits(raw_page: str) -> bool:
    """Detect Founder/方正书版 vertical digit splitting or PUA punctuation glyphs."""
    if not raw_page:
        return False
    if any(ch in raw_page for ch in FOUNDER_PUA_MAP):
        return True
    lines = [l.strip() for l in raw_page.splitlines() if l.strip()]
    if len(lines) < 5:
        return False
    iso_digit_lines = sum(
        1 for l in lines if re.fullmatch(r"[０-９0-9\.\-—\s]{1,5}", l) and any(c.isdigit() or "０" <= c <= "９" for c in l)
    )
    broken_glyphs = raw_page.count("") + raw_page.count("")
    fullwidth_digits = len(re.findall(r"[０-９]", raw_page))
    if iso_digit_lines >= 2:
        return True
    if broken_glyphs >= 2 and fullwidth_digits >= 6:
        return True
    return False


def _match_any_table_caption(clean_ls: str, next_ls: str = "") -> Optional[Tuple[str, str]]:
    """Match standard numbered captions (`表1`, `附表3`) or government appendix fee/quota table captions (`附：xxx收费标准`, `附件2` + `xxx费率表`)."""
    if not clean_ls or len(clean_ls) > 75 or clean_ls.endswith(("。", "；", "，")):
        return None
    m = TABLE_CAPTION_RE.match(clean_ls)
    if m:
        return re.sub(r"\s+", "", m.group(1)), clean_ls
    if FEE_OR_QUOTA_TABLE_TITLE_RE.match(clean_ls) and not CLAUSE_START_RE.match(clean_ls):
        return "附表", clean_ls
    ma = APPENDIX_TABLE_CAPTION_RE.match(clean_ls)
    if ma:
        rest = (ma.group(2) or "").strip()
        combined = f"{rest} {next_ls}".strip()
        if any(k in combined for k in ("收费标准", "费率表", "取费", "指标表", "标准表", "定额表", "控制数")):
            tid = re.sub(r"[\s:：]+", "", ma.group(1)) or "附表"
            cap = f"{clean_ls} {next_ls}".strip() if (not rest and next_ls) else clean_ls
            return tid, cap
    return None


def detect_page_has_table(clean_text: str) -> Tuple[bool, bool]:
    """Return (has_table, missing_or_broken_table_body)."""
    norm = normalize_fullwidth(clean_text)
    lines = [l.rstrip() for l in norm.splitlines() if l.strip()]
    caption_indices: List[int] = []
    appendix_caption_indices: Set[int] = set()
    for idx, line in enumerate(lines):
        ls = line.strip()
        nxt = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
        # Exclude prose references like "应符合表3-1的规定"
        if TABLE_CAPTION_RE.match(ls) and len(ls) <= 60 and not ls.endswith(("。", "；", "，")):
            caption_indices.append(idx)
        elif _match_any_table_caption(ls, nxt):
            caption_indices.append(idx)
            appendix_caption_indices.add(idx)
    if not caption_indices:
        # Check for markdown pipe table
        pipe_lines = sum(1 for l in lines if l.strip().startswith("|") and l.count("|") >= 3)
        return (pipe_lines >= 3, False)

    # Check whether each table caption is followed by actual multi-column numeric data
    missing_body = False
    for ci in caption_indices:
        after = lines[ci + 1 : ci + 18]
        # Vertical/split single-char header lines (e.g. "服\n费 务\n类\n率") indicate broken layout table -> route to Vision!
        short_cjk_lines = sum(
            1 for al in after[:10]
            if len(re.sub(r"\s+", "", al)) in (1, 2) and re.fullmatch(r"[\u4e00-\u9fff\s]+", al)
        )
        if ci in appendix_caption_indices and short_cjk_lines >= 2:
            missing_body = True
            break
        num_rows = 0
        pipe_rows = 0
        for al in after:
            if CLAUSE_START_RE.match(al) or TABLE_NOTE_RE.match(al):
                break
            if al.strip().startswith("|") and al.count("|") >= 3:
                pipe_rows += 1
            nums = re.findall(r"\d+(?:\.\d+)?", al)
            if len(nums) >= 2:
                num_rows += 1
        if pipe_rows >= 3:
            continue
        # Appendix fee/rate tables with complex multi-column headers (e.g. 算例 + 费率) are much cleaner via Vision
        if ci in appendix_caption_indices and (num_rows < 2 or any("费率" in al or "差额" in al for al in after[:8])):
            missing_body = True
            break
        if num_rows < 2:
            missing_body = True
            break
    return True, missing_body


def _is_toc_or_boilerplate_page(clean_text: str, page_no: int, total_pages: int) -> str:
    """Classify non-substantive front/back pages: 'cover', 'toc', 'boilerplate', or '' (body)."""
    norm = normalize_fullwidth(clean_text).strip()
    if not norm:
        return "cover" if page_no <= 3 else "boilerplate"

    lines = [l.strip() for l in norm.splitlines() if l.strip()]
    head_blob = "\n".join(lines[:10])
    # Strong TOC check (dotted leaders or Contents)
    dot_leaders = sum(1 for l in lines if re.search(r"[\.·…]{4,}\s*[（(]?\d+[）)]?\s*$", l))
    if dot_leaders >= 3 or (re.search(r"^\s*(?:目\s*次|目\s*录|Contents)\s*$", head_blob, re.M) and len(lines) >= 3):
        return "toc"

    # Substantive clause check overrides cover/boilerplate
    clause_hits = sum(1 for l in lines if CLAUSE_START_RE.match(l))
    has_tbl, _ = detect_page_has_table(norm)
    if clause_hits >= 2 or (clause_hits >= 1 and len(norm) > 250) or has_tbl:
        return ""

    # Front notice / announcement (e.g., 批准发布通知 / 公告) is NOT boilerplate because it carries supersession & mandatory clause list!
    if page_no <= 5 and any(k in norm for k in ("公告", "同时废止", "强制性条文", "批准发布", "自20", "日起实施", "日起施行")):
        if not any(k in head_blob for k in ("前言", "目次", "目录")):
            return ""

    # Boilerplate headers
    if re.search(r"^\s*(?:前\s*言|本(?:建设)?标准用词|本规范用词|引用标准名录|修订说明|List of Quoted Standards)", head_blob, re.M):
        return "boilerplate"

    # Cover / copyright / publisher pages
    cover_hits = sum(1 for m in COVER_MARKERS if m in norm)
    if page_no <= 4 and (cover_hits >= 2 or len(norm) < 220):
        return "cover"
    if page_no >= max(total_pages - 1, 1) and cover_hits >= 2 and clause_hits == 0:
        return "boilerplate"
    return ""


def _call_vision_markdown(
    img_path: str,
    page_no: int,
    model_cfg: Dict[str, Any],
    token_counter: Optional[Dict[str, int]] = None,
    timeout: int = 120,
) -> str:
    """Transcribe a single PDF page image to clean Markdown text + Markdown tables via Vision LLM."""
    if not model_cfg or not model_cfg.get("supports_vision"):
        return ""
    if token_counter is not None:
        budget = int(token_counter.get("budget_limit") or 0)
        if budget > 0 and int(token_counter.get("total_tokens", 0)) >= budget:
            raise RuntimeError(f"已达模型 Token 预算上限 ({token_counter.get('total_tokens', 0)} >= {budget})")

    p = Path(img_path)
    if not p.exists():
        return ""
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    api_base = str(model_cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
    api_key = str(model_cfg.get("effective_api_key") or model_cfg.get("api_key") or "").strip()
    model_id = str(model_cfg.get("model_id") or "Qwen3-VL-32B-Instruct-AWQ")

    sys_prompt = (
        "你是高精度中国工程建设标准规范视觉转录引擎。\n"
        "严格要求：\n"
        "1. 忽略斜向/竖向背景水印（如'住房城乡建设部信息公开浏览专用'）和页脚页码；\n"
        "2. 忠实逐字转录页面上的标题、条号、条文正文（黑体强制性条文请在条号前加 [强条] 标记）以及全部表格和表注；\n"
        "3. 所有表格必须转为紧凑标准 Markdown 表格（|列1|列2|...），多行表头与合并单元格必须在表头行完整保留层级语义（例如 |学校类别|面积(m²)|4班|6班| 或 |用房名称|规划指标-4班|基本指标-4班|），绝不遗漏、不串列、不改写任何数字；\n"
        "4. 如果页面仅有封面、版权、前言、目次而无正文条文，照实转录文字即可，绝不编造；\n"
        "5. 直接输出转录后的 Markdown 原文，不要加任何开场白或解释。"
    )
    payload: Dict[str, Any] = {
        "model": model_id,
        "temperature": 0.0,
        "frequency_penalty": 0.05,
        "max_tokens": 2048,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"请精确转录第 {page_no} 页的全部正文与表格："},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            },
        ],
    }
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    url = f"{api_base}/chat/completions"
    for attempt in range(2):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if token_counter is not None:
                token_counter["calls"] = int(token_counter.get("calls", 0)) + 1
                if isinstance(data.get("usage"), dict):
                    u = data["usage"]
                    pt = int(u.get("prompt_tokens") or 0)
                    ct = int(u.get("completion_tokens") or 0)
                    tt = int(u.get("total_tokens") or (pt + ct))
                    token_counter["prompt_tokens"] = int(token_counter.get("prompt_tokens", 0)) + pt
                    token_counter["completion_tokens"] = int(token_counter.get("completion_tokens", 0)) + ct
                    token_counter["total_tokens"] = int(token_counter.get("total_tokens", 0)) + tt
            choices = data.get("choices") or []
            if choices:
                txt = str((choices[0].get("message") or {}).get("content") or "").strip()
                # Strip accidental outer markdown fences
                m_f = re.match(r"^```(?:markdown|md)?\s*([\s\S]*?)```$", txt, re.I)
                if m_f:
                    txt = m_f.group(1).strip()
                return strip_watermarks_and_noise(normalize_fullwidth(txt))
        except Exception:
            if attempt == 0:
                time.sleep(1.0)
                continue
    return ""


def _parse_markdown_table(lines: List[str]) -> Tuple[List[List[str]], List[List[str]]]:
    """Parse Markdown pipe table lines into (header_rows, data_rows)."""
    parsed: List[List[str]] = []
    sep_idx = -1
    for ln in lines:
        s = ln.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r"[:\-\s]*", c) for c in cells):
            if sep_idx == -1:
                sep_idx = len(parsed)
            continue
        parsed.append(cells)
    if not parsed:
        return [], []
    if sep_idx > 0:
        header_rows = parsed[:sep_idx]
        data_rows = parsed[sep_idx:]
    else:
        header_rows = parsed[:1]
        data_rows = parsed[1:]
    # Detect additional sub-header rows at top of data_rows (e.g. second header row in merged headers)
    while len(data_rows) >= 2:
        r0 = data_rows[0]
        # Sub-header if first cell empty or repeats header keywords and contains no pure numeric data values
        non_empty = [c for c in r0 if c]
        has_header_words = any(k in "".join(non_empty) for k in ("班", "床", "指标", "间数", "使用面积", "每间", "小计", "一级", "二级", "三级"))
        pure_nums = sum(1 for c in r0[1:] if re.fullmatch(r"\d+(?:\.\d+)?", c))
        if (not r0[0] or r0[0] in ("用房名称", "房间名称", "指标", "类别")) and has_header_words and pure_nums == 0:
            header_rows.append(data_rows.pop(0))
        else:
            break
    return header_rows, data_rows


def _is_numeric_cell(s: str) -> bool:
    return bool(re.fullmatch(r"\d+(?:\.\d+)?|—|-|不单设", s.strip()))


def _parse_layout_table(lines: List[str]) -> Tuple[List[List[str]], List[List[str]], str]:
    """Parse clean pdftotext -layout / -bbox table lines into (header_rows, data_rows, markdown),
    folding wrapped 2-line left-column labels onto their adjacent numeric data row."""
    grid: List[List[str]] = []
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        # Strip isolated footer page numbers
        if re.fullmatch(r"\d{1,2}", s):
            continue
        cols = [c.strip() for c in re.split(r"\s{2,}", s) if c.strip()]
        if cols:
            grid.append(cols)
    if not grid:
        return [], [], ""
    # Split header vs data: first row containing >= 2 numeric/dash cells (not a dimension scale header row)
    data_start = 1
    for i, row in enumerate(grid):
        first_c = row[0] if row else ""
        if any(k in first_c for k in ("班级规模", "学校规模", "建设规模", "床位规模", "规模(", "规模（")):
            continue
        num_cells = sum(1 for c in row if _is_numeric_cell(c))
        has_real_num = any(re.fullmatch(r"\d+(?:\.\d+)?", c) for c in row)
        if num_cells >= 2 and has_real_num:
            # If the line immediately above is a single wrapped text label (no numbers, not a header keyword), include it with data!
            if i >= 2 and len(grid[i - 1]) == 1 and not any(k in grid[i - 1][0] for k in ("指标", "规模", "名称", "班", "m2", "m²", "面积", "间数", "小计", "项目", "类别")):
                data_start = i - 1
            else:
                data_start = max(1, i)
            break
    header_rows = grid[:data_start]
    raw_data = grid[data_start:]

    # Fold wrapped 2-line left labels: e.g. ["普通教室"] + ["7","54","378",...] + ["(含机动教室)"]
    # into ["普通教室(含机动教室)", "7", "54", "378", ...]
    data_rows: List[List[str]] = []
    idx = 0
    while idx < len(raw_data):
        row = raw_data[idx]
        num_c = sum(1 for c in row if _is_numeric_cell(c))
        # Case A: orphan single text line right BEFORE a numbers-only row (first cell is numeric or dash)
        if (
            len(row) == 1
            and num_c == 0
            and idx + 1 < len(raw_data)
            and _is_numeric_cell(raw_data[idx + 1][0])
            and sum(1 for c in raw_data[idx + 1] if _is_numeric_cell(c)) >= 2
        ):
            label = row[0]
            num_row = list(raw_data[idx + 1])
            idx += 2
            # Also absorb immediately following single wrapped continuation line like "(含机动教室)" or "(m2)" or "使用面积(m2)"
            if idx < len(raw_data) and len(raw_data[idx]) == 1 and not _is_numeric_cell(raw_data[idx][0]):
                nxt_txt = raw_data[idx][0]
                # Only attach to previous row if next-next row is NOT a numbers-only row waiting for this label!
                next_needs_label = (
                    idx + 1 < len(raw_data)
                    and _is_numeric_cell(raw_data[idx + 1][0])
                    and sum(1 for c in raw_data[idx + 1] if _is_numeric_cell(c)) >= 2
                )
                if not next_needs_label or nxt_txt.startswith(("(", "（", "使用面积", "房使用面积")):
                    label = label + nxt_txt
                    idx += 1
            data_rows.append([label] + num_row)
            continue
        # Case B: parenthetical continuation right AFTER a normal labeled row
        if (
            len(row) == 1
            and num_c == 0
            and data_rows
            and row[0].startswith(("(", "（"))
        ):
            data_rows[-1][0] = data_rows[-1][0] + row[0]
            idx += 1
            continue
        data_rows.append(row)
        idx += 1

    # Fix split 2-char spaced Chinese labels like ["合", "计", ...] when row has mode_width + 1 columns
    if len(data_rows) >= 2:
        wfreq: Dict[int, int] = {}
        for r in data_rows:
            if len(r) >= 3:
                wfreq[len(r)] = wfreq.get(len(r), 0) + 1
        if wfreq:
            mode_w = max(wfreq.items(), key=lambda kv: kv[1])[0]
            for r in data_rows:
                if (
                    len(r) == mode_w + 1
                    and len(r[0]) == 1
                    and len(r[1]) == 1
                    and "\u4e00" <= r[0] <= "\u9fff"
                    and "\u4e00" <= r[1] <= "\u9fff"
                ):
                    r[0] = r[0] + r[1]
                    del r[1]

    max_cols = max((len(r) for r in header_rows + data_rows), default=1)
    md_lines: List[str] = []
    for r in header_rows:
        pad = r + [""] * (max_cols - len(r))
        md_lines.append("| " + " | ".join(pad) + " |")
    md_lines.append("| " + " | ".join(["---"] * max_cols) + " |")
    for r in data_rows:
        pad = r + [""] * (max_cols - len(r))
        md_lines.append("| " + " | ".join(pad) + " |")
    return header_rows, data_rows, "\n".join(md_lines)


def _split_page_into_blocks(
    page_no: int,
    page_text: str,
    source: str,
    heading_stack: List[str],
    in_commentary: bool,
    mandatory_set: Set[str],
    page_kind_override: str = "",
) -> List[Dict[str, Any]]:
    """Parse a single normalized page text (Markdown or plain text) into structured DocIR blocks."""
    norm = normalize_fullwidth(page_text).strip()
    # Collapse Chinese PDF typesetting spaces around decimal/clause dots (e.g. "1. 36" -> "1.36", "7. 1. 1" -> "7.1.1")
    norm = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", norm)
    if not norm:
        return []
    if page_kind_override in ("cover", "toc", "boilerplate"):
        return [
            {
                "block_id": f"p{page_no}-b01",
                "page": page_no,
                "pages": [page_no],
                "kind": page_kind_override,
                "heading_path": list(heading_stack),
                "clause_no": "",
                "is_mandatory": False,
                "in_commentary": in_commentary,
                "text": norm,
                "table": None,
                "source": source,
            }
        ]

    lines = norm.splitlines()
    n = len(lines)
    blocks: List[Dict[str, Any]] = []
    b_idx = 0

    def emit(
        kind: str,
        text: str,
        clause_no: str = "",
        table: Optional[Dict[str, Any]] = None,
        is_mandatory: bool = False,
    ) -> None:
        nonlocal b_idx
        t = text.strip()
        if not t and not table:
            return
        b_idx += 1
        blocks.append(
            {
                "block_id": f"p{page_no}-b{b_idx:02d}",
                "page": page_no,
                "pages": [page_no],
                "kind": kind,
                "heading_path": list(heading_stack),
                "clause_no": clause_no,
                "is_mandatory": bool(is_mandatory or (clause_no and clause_no in mandatory_set)),
                "in_commentary": in_commentary,
                "text": t,
                "table": table,
                "source": source,
            }
        )

    i = 0
    cur_clause_no = ""
    cur_clause_mand = False
    cur_para_lines: List[str] = []

    def flush_para() -> None:
        nonlocal cur_clause_no, cur_clause_mand, cur_para_lines
        if cur_para_lines:
            joined = "\n".join(cur_para_lines).strip()
            if joined:
                k = "commentary" if in_commentary else ("clause" if cur_clause_no else "para")
                emit(k, joined, clause_no=cur_clause_no, is_mandatory=cur_clause_mand)
        cur_para_lines = []
        cur_clause_no = ""
        cur_clause_mand = False

    while i < n:
        raw_line = lines[i]
        ls = raw_line.strip()
        if not ls:
            i += 1
            continue
        # Strip leading markdown heading hashes for matching
        clean_ls = re.sub(r"^#{1,6}\s*", "", ls).strip()
        # Strip [强条] tag injected by vision transcription
        is_mand_line = False
        if "[强条]" in clean_ls:
            is_mand_line = True
            clean_ls = clean_ls.replace("[强条]", "").strip()

        # 1. Markdown table starting directly (maybe headless continuation at top of page)
        if ls.startswith("|") and ls.count("|") >= 2:
            flush_para()
            t_lines = []
            while i < n and lines[i].strip().startswith("|"):
                t_lines.append(lines[i])
                i += 1
            notes: List[str] = []
            while i < n and TABLE_NOTE_RE.match(lines[i].strip()):
                notes.append(lines[i].strip())
                i += 1
                while i < n and lines[i].strip() and not (
                    CLAUSE_START_RE.match(lines[i].strip())
                    or TABLE_CAPTION_RE.match(lines[i].strip())
                    or lines[i].strip().startswith("|")
                    or CHAPTER_HEAD_RE.match(re.sub(r"^#{1,6}\s*", "", lines[i].strip()))
                ):
                    # Continue multi-line table note
                    nxt = lines[i].strip()
                    if re.match(r"^\d+[\.、\s]", nxt) or len(nxt) < 60:
                        notes.append(nxt)
                        i += 1
                    else:
                        break
            h_rows, d_rows = _parse_markdown_table(t_lines)
            raw_md = "\n".join(t_lines)
            if notes:
                raw_md += "\n" + "\n".join(notes)
            emit(
                "table",
                raw_md,
                table={
                    "table_id": "",
                    "caption": "",
                    "header_rows": h_rows,
                    "rows": d_rows,
                    "notes": notes,
                    "raw_markdown": raw_md,
                },
            )
            continue

        # 2. Table caption line (表X / 续表X / 附表X / 附：xxx收费标准 / 附件N xxx费率表) followed by markdown or layout table
        next_clean_ls = re.sub(r"^#{1,6}\s*", "", lines[i + 1].strip()).strip() if i + 1 < n else ""
        cap_hit = _match_any_table_caption(clean_ls, next_clean_ls)
        if cap_hit:
            tid, cap_full = cap_hit
            # Peek ahead for table lines (skip optional 1-line subtitle/unit line like "单位:元" or appendix title)
            j = i + 1
            while j < n and (
                not lines[j].strip()
                or (
                    j <= i + 2
                    and not lines[j].strip().startswith("|")
                    and (
                        lines[j].strip().startswith(("单位", "注："))
                        or FEE_OR_QUOTA_TABLE_TITLE_RE.match(re.sub(r"^#{1,6}\s*", "", lines[j].strip()).strip())
                    )
                )
            ):
                if FEE_OR_QUOTA_TABLE_TITLE_RE.match(re.sub(r"^#{1,6}\s*", "", lines[j].strip()).strip()):
                    sub_t = re.sub(r"^#{1,6}\s*", "", lines[j].strip()).strip()
                    if sub_t not in cap_full:
                        cap_full = f"{cap_full} {sub_t}".strip()
                j += 1
            if j < n and lines[j].strip().startswith("|"):
                flush_para()
                t_lines = []
                k = j
                while k < n and lines[k].strip().startswith("|"):
                    t_lines.append(lines[k])
                    k += 1
                notes = []
                while k < n and TABLE_NOTE_RE.match(lines[k].strip()):
                    notes.append(lines[k].strip())
                    k += 1
                    while k < n and lines[k].strip() and not (
                        CLAUSE_START_RE.match(lines[k].strip())
                        or TABLE_CAPTION_RE.match(re.sub(r"^#{1,6}\s*", "", lines[k].strip()))
                        or lines[k].strip().startswith("|")
                        or CHAPTER_HEAD_RE.match(re.sub(r"^#{1,6}\s*", "", lines[k].strip()))
                    ):
                        nxt = lines[k].strip()
                        if re.match(r"^\d+[\.、\s]", nxt) or len(notes[-1]) < 45:
                            notes.append(nxt)
                            k += 1
                        else:
                            break
                h_rows, d_rows = _parse_markdown_table(t_lines)
                raw_md = f"{cap_full}\n" + "\n".join(t_lines) + (("\n" + "\n".join(notes)) if notes else "")
                emit(
                    "table",
                    raw_md,
                    table={
                        "table_id": tid,
                        "caption": cap_full,
                        "header_rows": h_rows,
                        "rows": d_rows,
                        "notes": notes,
                        "raw_markdown": raw_md,
                    },
                )
                i = k
                continue
            elif j < n:
                # Layout-aligned plain text table (e.g. 建标144)
                k = j
                t_lines = []
                while k < n:
                    cl = lines[k].strip()
                    if not cl:
                        k += 1
                        continue
                    cl_clean = re.sub(r"^#{1,6}\s*", "", cl).strip()
                    if (
                        CLAUSE_START_RE.match(cl_clean)
                        or TABLE_NOTE_RE.match(cl_clean)
                        or (TABLE_CAPTION_RE.match(cl_clean) and len(cl_clean) <= 75 and not cl_clean.endswith(("。", "；")))
                        or CHAPTER_HEAD_RE.match(cl_clean)
                    ):
                        break
                    # Stop if prose paragraph or numbered list item (table cells never end with Chinese period or start with 一、二、)
                    if re.match(r"^[一二三四五六七八九十]+、", cl_clean):
                        break
                    if "  " not in cl_clean and len(cl_clean) >= 16 and cl_clean.endswith("。"):
                        break
                    t_lines.append(lines[k])
                    k += 1
                if len(t_lines) >= 2:
                    flush_para()
                    notes = []
                    while k < n and TABLE_NOTE_RE.match(lines[k].strip()):
                        notes.append(lines[k].strip())
                        k += 1
                        while k < n and lines[k].strip() and not (
                            CLAUSE_START_RE.match(lines[k].strip())
                            or TABLE_CAPTION_RE.match(lines[k].strip())
                            or CHAPTER_HEAD_RE.match(lines[k].strip())
                            or re.match(r"^[一二三四五六七八九十]+、", lines[k].strip())
                        ):
                            nxt = lines[k].strip()
                            if re.match(r"^\d+[\.、\s]", nxt) or len(nxt) < 55:
                                notes.append(nxt)
                                k += 1
                            else:
                                break
                    h_rows, d_rows, md_body = _parse_layout_table(t_lines)
                    raw_md = f"{cap_full}\n{md_body}" + (("\n" + "\n".join(notes)) if notes else "")
                    emit(
                        "table",
                        raw_md,
                        table={
                            "table_id": tid,
                            "caption": cap_full,
                            "header_rows": h_rows,
                            "rows": d_rows,
                            "notes": notes,
                            "raw_markdown": raw_md,
                        },
                    )
                    i = k
                    continue

        # 3. Chapter / section heading
        if (ls.startswith("#") or CHAPTER_HEAD_RE.match(clean_ls)) and not CLAUSE_START_RE.match(clean_ls) and len(clean_ls) <= 45:
            flush_para()
            # Update heading stack simply (chapter level vs section level)
            if re.match(r"^(?:第[一二三四五六七八九十\d]+章|\d+\s+[\u4e00-\u9fff]|附录)", clean_ls):
                heading_stack[:] = [clean_ls]
            elif re.match(r"^(?:第[一二三四五六七八九十\d]+节|\d+\.\d+\s+[\u4e00-\u9fff])", clean_ls):
                heading_stack[:] = heading_stack[:1] + [clean_ls]
            else:
                heading_stack[:] = heading_stack[:2] + [clean_ls]
            emit("heading", clean_ls)
            i += 1
            continue

        # 4. Clause start (X.Y.Z or 第X条)
        m_cl = CLAUSE_START_RE.match(clean_ls)
        if m_cl:
            flush_para()
            cur_clause_no = re.sub(r"\s+", "", (m_cl.group(1) or m_cl.group(2) or "").strip())
            cur_clause_mand = is_mand_line or (cur_clause_no in mandatory_set)
            cur_para_lines.append(clean_ls)
            i += 1
            continue

        # 5. Continuation line of current clause or paragraph
        # Detect headless layout table at very top of page (e.g. 建标144 p21 continuation of 附表3!)
        if not blocks and not cur_para_lines and source == "text_layer":
            cols = [c.strip() for c in re.split(r"\s{2,}", ls) if c.strip()]
            num_cols = sum(1 for c in cols[1:] if re.fullmatch(r"\d+(?:\.\d+)?|不单设|—|-", c))
            if len(cols) >= 3 and num_cols >= 2:
                k = i
                t_lines = []
                while k < n:
                    cl = lines[k].strip()
                    if not cl:
                        k += 1
                        continue
                    cl_cols = [c.strip() for c in re.split(r"\s{2,}", cl) if c.strip()]
                    cl_nums = sum(1 for c in cl_cols[1:] if re.fullmatch(r"\d+(?:\.\d+)?|不单设|—|-", c))
                    if len(cl_cols) >= 3 and cl_nums >= 2:
                        t_lines.append(lines[k])
                        k += 1
                    else:
                        break
                if t_lines:
                    h_rows, d_rows, md_body = _parse_layout_table(t_lines)
                    # All rows here are data rows (headless continuation)
                    all_rows = h_rows + d_rows
                    raw_md = "\n".join("| " + " | ".join(r) + " |" for r in all_rows)
                    emit(
                        "table",
                        raw_md,
                        table={
                            "table_id": "",
                            "caption": "",
                            "header_rows": [],
                            "rows": all_rows,
                            "notes": [],
                            "raw_markdown": raw_md,
                        },
                    )
                    i = k
                    continue

        cur_para_lines.append(clean_ls)
        i += 1

    flush_para()
    return blocks


def _merge_continuation_tables(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge cross-page continuation tables (`续表5-1` or headless table at top of next page) into parent table."""
    merged: List[Dict[str, Any]] = []
    for blk in blocks:
        if blk.get("kind") != "table" or not blk.get("table"):
            merged.append(blk)
            continue
        tbl = blk["table"]
        tid = str(tbl.get("table_id") or "")
        cap = str(tbl.get("caption") or "")
        is_explicit_cont = tid.startswith("续表") or cap.startswith("续表")
        is_headless_cont = not tid and not cap

        prev_tbl_blk = None
        if merged:
            # Look back at last non-heading/non-empty block on same or immediately preceding page
            for cand in reversed(merged[-3:]):
                if cand.get("kind") == "table" and cand.get("table"):
                    prev_page = (cand.get("pages") or [cand.get("page", 0)])[-1]
                    if blk["page"] <= prev_page + 1:
                        prev_tbl_blk = cand
                    break
                elif cand.get("kind") in ("clause", "para", "commentary"):
                    break

        if prev_tbl_blk is not None and (is_explicit_cont or is_headless_cont):
            pt = prev_tbl_blk["table"]
            if is_explicit_cont:
                base_id = tid.replace("续", "", 1)
                if pt.get("table_id") and base_id and base_id not in pt["table_id"] and pt["table_id"] not in base_id:
                    merged.append(blk)
                    continue
            # Merge rows (avoid duplicating header rows)
            add_rows = list(tbl.get("rows") or [])
            if is_headless_cont and tbl.get("header_rows") and not pt.get("rows"):
                add_rows = list(tbl.get("header_rows") or []) + add_rows
            pt["rows"] = list(pt.get("rows") or []) + add_rows
            pt["notes"] = list(dict.fromkeys([*(pt.get("notes") or []), *(tbl.get("notes") or [])]))
            pt["raw_markdown"] = (pt.get("raw_markdown") or "") + "\n\n" + (tbl.get("raw_markdown") or "")
            prev_tbl_blk["text"] = pt["raw_markdown"]
            for pno in blk.get("pages") or [blk["page"]]:
                if pno not in prev_tbl_blk["pages"]:
                    prev_tbl_blk["pages"].append(pno)
            continue

        merged.append(blk)
    return merged


def build_pdf_doc_ir(
    pdf_path: str,
    doc_id: str,
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    max_workers: int = 4,
    page_filter: Optional[Sequence[int]] = None,
    vision_max_pages: int = 24,
    force_vision_pages: Optional[Sequence[int]] = None,
    include_commentary: bool = True,
) -> Dict[str, Any]:
    """Parse a PDF standard/document into DocIR with stable anchors, no_body detection, bbox reconstruction, and selective Vision OCR."""
    info = validate_pdf_file(pdf_path)
    raw_pages = _pdftotext_layout_pages(pdf_path)
    total_pages = max(int(info.get("page_count") or 0), len(raw_pages))

    page_texts: Dict[int, str] = {}
    page_sources: Dict[int, str] = {}
    page_quals: Dict[int, Dict[str, Any]] = {}
    page_frag: Dict[int, bool] = {}

    for pno in range(1, total_pages + 1):
        raw = raw_pages[pno - 1] if pno - 1 < len(raw_pages) else ""
        is_frag = detect_fragmented_digits(raw)
        if is_frag:
            # Reconstruct Founder / fragmented page cleanly via `pdftotext -bbox` coordinates (0 GPU, ~0.02s/page)
            rebuilt = _reconstruct_page_from_bbox(pdf_path, pno)
            if rebuilt and len(rebuilt) >= 30:
                q = assess_page_quality(rebuilt)
                page_texts[pno] = rebuilt
                page_quals[pno] = q
                page_frag[pno] = False
                page_sources[pno] = "text_layer"
                continue
        q = assess_page_quality(raw)
        page_texts[pno] = normalize_fullwidth(q["clean_text"])
        page_quals[pno] = q
        page_frag[pno] = is_frag
        page_sources[pno] = "text_layer"

    # Cover-only / no_body detection for short PDFs (<= 5 pages) or front scans
    front_scan_pages = [p for p in range(1, min(total_pages, 5) + 1) if page_quals[p]["needs_ocr"]]
    if front_scan_pages and (total_pages <= 5 or page_filter is None):
        ocr_front = ocr_pages_with_tesseract(pdf_path, front_scan_pages, dpi=150, max_workers=min(max_workers, 4))
        for pno, otxt in ocr_front.items():
            if otxt and len(otxt) > len(page_texts.get(pno, "")):
                page_texts[pno] = normalize_fullwidth(otxt)
                page_quals[pno] = assess_page_quality(otxt)
                page_sources[pno] = "ocr"

    # Determine if entire PDF is cover-only / no_body
    no_body = False
    if total_pages <= 5:
        body_pages_found = 0
        for pno in range(1, total_pages + 1):
            pk = _is_toc_or_boilerplate_page(page_texts[pno], pno, total_pages)
            # For cover-only detection, announcement pages without any clauses/tables also do NOT count as body
            has_cl = bool(CLAUSE_START_RE.search(page_texts[pno]))
            has_tb, _ = detect_page_has_table(page_texts[pno])
            if pk == "" and (has_cl or has_tb):
                body_pages_found += 1
        if body_pages_found == 0:
            # Verify cover-only: check last page with vision ONLY if tesseract got almost nothing (<15 chars)
            if all(len(page_texts[p].strip()) < 15 for p in range(1, total_pages + 1)) and model_cfg and model_cfg.get("supports_vision"):
                with tempfile.TemporaryDirectory(prefix="feasi_ir_cov_") as td:
                    rend = _render_pages_to_dir(pdf_path, [total_pages], td, dpi=120)
                    if total_pages in rend:
                        vtxt = _call_vision_markdown(str(rend[total_pages]), total_pages, model_cfg, token_counter=token_counter)
                        if vtxt:
                            page_texts[total_pages] = vtxt
                            page_sources[total_pages] = "vision"
                            if CLAUSE_START_RE.search(vtxt) or detect_page_has_table(vtxt)[0]:
                                body_pages_found = 1
            if body_pages_found == 0:
                no_body = True

    if no_body:
        blocks = []
        for pno in range(1, total_pages + 1):
            blocks.append(
                {
                    "block_id": f"p{pno}-b01",
                    "page": pno,
                    "pages": [pno],
                    "kind": "cover",
                    "heading_path": [],
                    "clause_no": "",
                    "is_mandatory": False,
                    "in_commentary": False,
                    "text": page_texts.get(pno, ""),
                    "table": None,
                    "source": page_sources.get(pno, "ocr"),
                }
            )
        return {
            "doc_id": doc_id,
            "doc_kind": "standard",
            "page_count": total_pages,
            "no_body": True,
            "mandatory_clauses": [],
            "blocks": blocks,
            "vision_pages": [],
        }

    # Parse mandatory clauses from front announcement pages
    toc_meta = parse_toc_and_mandatory_clauses(page_texts)
    mandatory_set: Set[str] = set(toc_meta.get("mandatory_clauses") or [])

    # Detect commentary (`条文说明`) start page (strip spaces so `条 文 说 明` matches!)
    commentary_start_page = total_pages + 1
    for pno in range(max(4, total_pages // 4), total_pages + 1):
        txt = page_texts.get(pno, "")
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        head = "\n".join(lines[:6])
        head_compact = re.sub(r"\s+", "", head)
        if ("条文说明" in head_compact or "修订说明" in head_compact) and len(txt) < 500:
            # Exclude TOC lines with dotted leaders
            if not re.search(r"条\s*文\s*说\s*明\s*[\.·…]{3,}", head):
                commentary_start_page = pno
                break

    # Decide target pages to process
    if page_filter is not None:
        target_pages = sorted({int(p) for p in page_filter if 1 <= int(p) <= total_pages})
    else:
        target_pages = list(range(1, total_pages + 1))

    # Identify pages requiring Vision transcription (prioritize main body over commentary!)
    vision_needed_main: List[int] = []
    vision_needed_comm: List[int] = []
    force_set = set(int(p) for p in (force_vision_pages or []))
    supports_vision = bool(model_cfg and model_cfg.get("supports_vision"))

    if supports_vision:
        for pno in target_pages:
            if not include_commentary and pno >= commentary_start_page and pno not in force_set:
                continue
            q = page_quals[pno]
            # Pure scanned pages (needs_ocr=True with empty text layer) must not be skipped as boilerplate before Vision!
            if not (q["needs_ocr"] and not page_texts[pno].strip()):
                pk = _is_toc_or_boilerplate_page(page_texts[pno], pno, total_pages)
                if pk in ("cover", "toc", "boilerplate") and pno not in force_set:
                    continue
            # Skip divider pages like "附件 / 条文说明"
            if pno == commentary_start_page and len(page_texts[pno].strip()) < 120 and pno not in force_set:
                continue
            has_tbl, broken_tbl = detect_page_has_table(page_texts[pno])
            is_frag = page_frag[pno]
            # Only trigger Vision when text layer is genuinely missing (scanned), heavily garbled,
            # or an image-only table is missing its body!
            need_vis = (
                pno in force_set
                or q["needs_ocr"]
                or (q["has_gibberish"] and q.get("gibberish_ratio", 0.0) >= 0.025)
                or broken_tbl
                or (has_tbl and is_frag)
                or (is_frag and pno < commentary_start_page)
            )
            if need_vis:
                if pno < commentary_start_page:
                    vision_needed_main.append(pno)
                else:
                    vision_needed_comm.append(pno)

        vision_targets = (vision_needed_main + vision_needed_comm)[: max(int(vision_max_pages), 0)]
        if vision_targets:
            with tempfile.TemporaryDirectory(prefix="feasi_ir_vis_") as td:
                rendered = _render_pages_to_dir(pdf_path, vision_targets, td, dpi=125)
                workers = max(1, min(int(max_workers), 4))

                def _vis_one(pno: int) -> Tuple[int, str]:
                    if pno not in rendered:
                        return pno, ""
                    return pno, _call_vision_markdown(str(rendered[pno]), pno, model_cfg, token_counter=token_counter, timeout=90)

                with ThreadPoolExecutor(max_workers=workers) as ex:
                    for pno, vtxt in ex.map(_vis_one, vision_targets):
                        if vtxt:
                            page_texts[pno] = vtxt
                            page_sources[pno] = "vision"
    else:
        vision_targets = []

    # Fallback: Tesseract on any still-unOCRed scanned target pages (vision disabled, failed, or beyond vision_max_pages)
    rem_ocr = [p for p in target_pages if page_quals[p]["needs_ocr"] and page_sources[p] == "text_layer"]
    if rem_ocr:
        ocr_res = ocr_pages_with_tesseract(pdf_path, rem_ocr, dpi=160, max_workers=min(max_workers, 4))
        for pno, otxt in ocr_res.items():
            if otxt:
                page_texts[pno] = normalize_fullwidth(otxt)
                page_sources[pno] = "ocr"

    # Build blocks across target pages
    all_blocks: List[Dict[str, Any]] = []
    heading_stack: List[str] = []
    for pno in target_pages:
        in_comm = pno >= commentary_start_page
        pk = _is_toc_or_boilerplate_page(page_texts[pno], pno, total_pages)
        # Re-check after Vision (a page with image-only table is no longer cover/boilerplate!)
        if page_sources[pno] == "vision" and pk in ("cover", "boilerplate"):
            if CLAUSE_START_RE.search(page_texts[pno]) or "|" in page_texts[pno]:
                pk = ""
        pblocks = _split_page_into_blocks(
            pno,
            page_texts[pno],
            page_sources[pno],
            heading_stack,
            in_comm,
            mandatory_set,
            page_kind_override=pk,
        )
        all_blocks.extend(pblocks)

    merged_blocks = _merge_continuation_tables(all_blocks)

    return {
        "doc_id": doc_id,
        "doc_kind": "standard",
        "page_count": total_pages,
        "no_body": False,
        "mandatory_clauses": sorted(mandatory_set),
        "commentary_start_page": commentary_start_page if commentary_start_page <= total_pages else None,
        "vision_pages": vision_targets,
        "blocks": merged_blocks,
    }


def build_docx_doc_ir(docx_path: str, doc_id: str, industry: str = "") -> Dict[str, Any]:
    """Build DocIR from a historical feasibility report DOCX, reusing `docx_engine.parse_docx_structure`."""
    from docx_engine import load_yaml, map_sections_to_canonical, parse_docx_structure

    parsed = parse_docx_structure(docx_path)
    outline = load_yaml("outline-gov304.yaml")
    sections = parsed.get("sections") or []
    mapped = map_sections_to_canonical(sections, outline)
    canon_by_idx: Dict[int, str] = {}
    for m in mapped:
        sidx = m.get("section_index")
        if sidx is not None:
            canon_by_idx[int(sidx)] = str(m.get("canonical_section") or "")

    blocks: List[Dict[str, Any]] = []
    for s_idx, sec in enumerate(sections):
        h_path = [str(x).strip() for x in (sec.get("path") or []) if str(x or "").strip()]
        heading = str(sec.get("heading") or "").strip()
        canon_sec = canon_by_idx.get(s_idx) or str(sec.get("canonical_section") or f"s{s_idx}")
        is_app = bool(sec.get("is_appendix"))
        sec_tag = f"{canon_sec}/s{s_idx}"

        if heading:
            blocks.append(
                {
                    "block_id": f"{sec_tag}/head",
                    "page": s_idx,
                    "pages": [s_idx],
                    "kind": "boilerplate" if (s_idx == 0 and "封面" in heading) else "heading",
                    "canonical_section": canon_sec,
                    "heading_path": h_path or [heading],
                    "clause_no": "",
                    "is_appendix": is_app,
                    "text": heading,
                    "highlights": list(sec.get("heading_run_highlights") or []),
                    "comments": [],
                    "table": None,
                    "source": "docx",
                }
            )

        # Map comments by para_idx
        comments_by_para: Dict[int, List[Dict[str, Any]]] = {}
        for cm in sec.get("comment_refs") or []:
            pi = cm.get("para_idx")
            key = int(pi) if isinstance(pi, int) and pi >= 0 else -1
            comments_by_para.setdefault(key, []).append(
                {
                    "author": cm.get("author") or "",
                    "text": cm.get("text") or "",
                    "anchor": cm.get("anchor_text") or "",
                }
            )

        for p_idx, p in enumerate(sec.get("paragraphs") or []):
            ptxt = str(p.get("text") or "").strip()
            if not ptxt:
                continue
            blocks.append(
                {
                    "block_id": f"{sec_tag}/para:{p_idx}",
                    "page": s_idx,
                    "pages": [s_idx],
                    "kind": "boilerplate" if (s_idx == 0 and len(ptxt) < 120) else "para",
                    "canonical_section": canon_sec,
                    "heading_path": h_path,
                    "clause_no": "",
                    "is_appendix": is_app,
                    "text": ptxt,
                    "highlights": list(p.get("run_highlights") or []),
                    "comments": comments_by_para.get(p_idx, []),
                    "table": None,
                    "source": "docx",
                }
            )

        tbls = sec.get("tables") or []
        tmetas = sec.get("table_metas") or []
        for t_idx, rows in enumerate(tbls):
            if not rows:
                continue
            meta = tmetas[t_idx] if t_idx < len(tmetas) else {}
            cap = str(meta.get("caption") or "").strip()
            header_rows = rows[:1]
            data_rows = rows[1:]
            md_lines = ([cap] if cap else [])
            for r_i, r in enumerate(rows[:80]):
                md_lines.append("| " + " | ".join(str(c or "").replace("\n", " ").strip() for c in r) + " |")
                if r_i == 0:
                    md_lines.append("| " + " | ".join(["---"] * len(r)) + " |")
            raw_md = "\n".join(md_lines)
            blocks.append(
                {
                    "block_id": f"{sec_tag}/tbl:{t_idx}",
                    "page": s_idx,
                    "pages": [s_idx],
                    "kind": "table",
                    "canonical_section": canon_sec,
                    "heading_path": h_path,
                    "clause_no": "",
                    "is_appendix": is_app,
                    "text": raw_md,
                    "highlights": list(meta.get("cell_highlights") or []),
                    "comments": [],
                    "table": {
                        "table_id": cap.split()[0] if cap else f"tbl-{s_idx}-{t_idx}",
                        "caption": cap,
                        "header_rows": header_rows,
                        "rows": data_rows,
                        "notes": [],
                        "raw_markdown": raw_md,
                    },
                    "source": "docx",
                }
            )

    return {
        "doc_id": doc_id,
        "doc_kind": "report",
        "page_count": len(sections),
        "no_body": len(blocks) == 0,
        "outline_type": parsed.get("outline_type") or "",
        "total_chars": int(parsed.get("total_chars") or 0),
        "table_count": int(parsed.get("table_count") or 0),
        "comment_count": int(parsed.get("comment_count") or 0),
        "blocks": blocks,
    }
