from __future__ import annotations

import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

WATERMARK_TEXT = "住房城乡建设部信息公开浏览专用"
WATERMARK_CHARS = set(WATERMARK_TEXT)

GIBBERISH_TOKENS = (
    "三ζ",
    "主二",
    "忌。",
    "王三",
    "豆豆",
    "商墙",
    "围宁户",
    "权衡判",
    "且主",
    "ιz",
    "三二0",
    "王三1",
    "三三1",
    "三三2",
    "三ζ0",
    "运 0.",
    "体形系擞",
    "窗埔面积",
    "围妒结构",
    "固护结构",
    "冷惊",
)

BROKEN_CHAR_RE = re.compile(r"[ζιòóüÇ]")
TABLE_REF_RE = re.compile(r"表\s*\d+\.\d+(?:\.\d+)?(?:-\d+)?")
CLAUSE_HEAD_RE = re.compile(r"(?m)^\s*(?:\d+\.\d+\.\d+|第[一二三四五六七八九十百零\d]+条)\b")

PRIORITY_KEYWORDS = (
    "强制性条文",
    "必须",
    "严禁",
    "不得",
    "不应",
    "应符合表",
    "限值",
    "传热系数",
    "能效",
    "性能系数",
    "COP",
    "IPLV",
    "抗震设防",
    "超越概率",
    "设防烈度",
    "核准",
    "备案",
    "时限",
    "工作日",
    "有效期",
    "适用范围",
    "权衡判断",
    "同时废止",
)


def validate_pdf_file(pdf_path: str) -> Dict[str, Any]:
    p = Path(pdf_path)
    if not p.exists() or not p.is_file():
        raise ValueError(f"PDF 文件不存在: {pdf_path}")
    if p.stat().st_size <= 0:
        raise ValueError(f"PDF 文件为空 (0 字节): {p.name}")
    try:
        res = subprocess.run(
            ["pdfinfo", str(p)],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception as e:
        raise ValueError(f"PDF 元信息解析失败 ({p.name}): {e}") from e
    if res.returncode != 0:
        err_msg = (res.stderr or res.stdout or "").strip()
        raise ValueError(f"无效或损坏的 PDF 文件 ({p.name}): {err_msg or 'pdfinfo failed'}")
    info: Dict[str, Any] = {
        "page_count": 0,
        "title": "",
        "author": "",
        "creation_date": "",
    }
    for line in (res.stdout or "").splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        kl = k.strip().lower()
        val = v.strip()
        if kl == "pages":
            try:
                info["page_count"] = int(val)
            except Exception:
                pass
        elif kl == "title":
            info["title"] = val
        elif kl == "author":
            info["author"] = val
        elif kl == "creationdate":
            info["creation_date"] = val
    if info["page_count"] <= 0:
        raise ValueError(f"PDF 页数为 0 或文件损坏 ({p.name})")
    return info


def get_pdf_info(pdf_path: str) -> Dict[str, Any]:
    try:
        return validate_pdf_file(pdf_path)
    except Exception:
        return {
            "page_count": 0,
            "title": "",
            "author": "",
            "creation_date": "",
        }


def strip_watermarks_and_noise(text: str) -> str:
    if not text:
        return ""
    s = text.replace(WATERMARK_TEXT, "")
    lines = s.splitlines()
    cleaned_lines: List[str] = []
    i = 0
    n = len(lines)
    while i < n:
        stripped = lines[i].strip()
        # Detect vertical single-character watermark runs (e.g. 用/专/览/浏/建/城/乡/房/住...)
        if len(stripped) == 1 and stripped in WATERMARK_CHARS:
            j = i
            run_chars = []
            while j < n:
                st_j = lines[j].strip()
                if not st_j:
                    j += 1
                    continue
                if len(st_j) <= 2 and all(ch in WATERMARK_CHARS for ch in st_j):
                    run_chars.append(st_j)
                    j += 1
                    continue
                break
            if len(run_chars) >= 4:
                i = j
                continue
        cleaned_lines.append(lines[i].rstrip())
        i += 1
    out = "\n".join(cleaned_lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def assess_page_quality(raw_text: str) -> Dict[str, Any]:
    clean = strip_watermarks_and_noise(raw_text)
    valid_chars = len(re.findall(r"[\u4e00-\u9fff0-9A-Za-z]", clean))
    non_ws = len(re.sub(r"\s+", "", clean))
    broken_hits = len(BROKEN_CHAR_RE.findall(clean))
    token_hits = sum(clean.count(tok) for tok in GIBBERISH_TOKENS)
    # Count malformed comparison operators typical of garbled standard tables
    malformed_cmp = len(re.findall(r"(?:三三|王三|三二|主三|豆豆|。)\s*\.?\s*\d", clean))
    gib_units = broken_hits + token_hits * 3 + malformed_cmp * 3
    gib_ratio = (gib_units / max(non_ws, 1)) if non_ws > 0 else 0.0

    has_table = bool(TABLE_REF_RE.search(clean))
    has_gibberish = (token_hits >= 1) or (malformed_cmp >= 2) or (gib_ratio > 0.03)
    needs_ocr = valid_chars < 35 or (gib_ratio > 0.03 and valid_chars < 180)
    needs_vision = has_gibberish or (has_table and (token_hits >= 1 or malformed_cmp >= 1))
    return {
        "clean_text": clean,
        "valid_chars": valid_chars,
        "gibberish_ratio": round(gib_ratio, 4),
        "has_gibberish": has_gibberish,
        "has_table": has_table,
        "needs_ocr": needs_ocr,
        "needs_vision": needs_vision,
    }


def _pdftotext_pages(pdf_path: str) -> List[str]:
    try:
        res = subprocess.run(
            ["pdftotext", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        raw = res.stdout or ""
        pages = raw.split("\x0c")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        return pages
    except Exception:
        return []


def _group_contiguous_pages(page_nums: List[int]) -> List[Tuple[int, int]]:
    ordered = sorted({p for p in page_nums if p >= 1})
    if not ordered:
        return []
    ranges: List[Tuple[int, int]] = []
    start = prev = ordered[0]
    for p in ordered[1:]:
        if p == prev + 1:
            prev = p
        else:
            ranges.append((start, prev))
            start = prev = p
    ranges.append((start, prev))
    return ranges


def _render_pages_to_dir(pdf_path: str, page_nums: List[int], out_dir: str, dpi: int = 180) -> Dict[int, Path]:
    rendered: Dict[int, Path] = {}
    for start, end in _group_contiguous_pages(page_nums):
        prefix = str(Path(out_dir) / f"pg_{start}_{end}")
        try:
            subprocess.run(
                [
                    "pdftoppm",
                    "-png",
                    "-r",
                    str(dpi),
                    "-f",
                    str(start),
                    "-l",
                    str(end),
                    str(pdf_path),
                    prefix,
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=True,
            )
        except Exception:
            continue
        files = sorted(Path(out_dir).glob(f"pg_{start}_{end}-*.png"))
        for idx, fpath in enumerate(files):
            pno = start + idx
            if pno <= end:
                rendered[pno] = fpath
    return rendered


def _run_tesseract_single(img_path: Path) -> str:
    try:
        res = subprocess.run(
            ["tesseract", str(img_path), "stdout", "-l", "chi_sim+eng", "--psm", "6"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        return strip_watermarks_and_noise(res.stdout or "")
    except Exception:
        return ""


def ocr_pages_with_tesseract(
    pdf_path: str,
    page_nums: List[int],
    dpi: int = 180,
    max_workers: int = 4,
) -> Dict[int, str]:
    if not page_nums:
        return {}
    out: Dict[int, str] = {}
    with tempfile.TemporaryDirectory(prefix="feasi_ocr_") as tmp_dir:
        rendered = _render_pages_to_dir(pdf_path, page_nums, tmp_dir, dpi=dpi)
        if not rendered:
            return out
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pno: pool.submit(_run_tesseract_single, img) for pno, img in rendered.items()}
            for pno, fut in futures.items():
                try:
                    out[pno] = fut.result(timeout=60)
                except Exception:
                    out[pno] = ""
    return out


def ocr_pages_with_vision(
    pdf_path: str,
    page_nums: List[int],
    dpi: int = 160,
    batch_size: int = 3,
    model_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[int, str]:
    if not page_nums:
        return {}
    if model_cfg is not None and not bool(model_cfg.get("supports_vision")):
        return {}
    from ai_refiner import call_deepseek_vision_json

    ordered = sorted({p for p in page_nums if p >= 1})
    out: Dict[int, str] = {}
    sys_prompt = (
        "你是高精度的工程建设标准规范OCR视觉识读引擎。"
        "请忽略页面上的斜向或竖向水印（如'住房城乡建设部信息公开浏览专用'），"
        "忠实逐字还原每页中的标题、条文编号、正文及完整表格（表格请转为清晰完整的 Markdown 表格，确保 <=、>=、传热系数、限值小数点与行列严格对齐）。"
        "输出严格 JSON：{\"pages\":[{\"page\":1,\"text\":\"...\"}]}"
    )

    with tempfile.TemporaryDirectory(prefix="feasi_vis_") as tmp_dir:
        rendered = _render_pages_to_dir(pdf_path, ordered, tmp_dir, dpi=dpi)
        batches = [ordered[i : i + batch_size] for i in range(0, len(ordered), batch_size)]

        def _proc_batch(p_batch: List[int]) -> Dict[int, str]:
            imgs = [str(rendered[p]) for p in p_batch if p in rendered]
            if not imgs:
                return {}
            usr = f"请依次转录以下页码的图片内容：{p_batch}，严格保持对应 page 页码。"
            res = call_deepseek_vision_json(
                sys_prompt, usr, imgs, max_tokens=4096, timeout=150, retries=3, model_cfg=model_cfg
            )
            b_out: Dict[int, str] = {}
            for item in res.get("pages") or []:
                if not isinstance(item, dict):
                    continue
                try:
                    pno = int(item.get("page") or 0)
                except Exception:
                    pno = 0
                txt = strip_watermarks_and_noise(str(item.get("text") or ""))
                if pno in p_batch and txt:
                    b_out[pno] = txt
            return b_out

        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [pool.submit(_proc_batch, b) for b in batches]
            for fut in futs:
                try:
                    out.update(fut.result(timeout=180))
                except Exception:
                    pass
    return out


def parse_toc_and_mandatory_clauses(pages_text: Dict[int, str]) -> Dict[str, Any]:
    mandatory_clauses: List[str] = []
    toc_entries: List[Dict[str, Any]] = []
    front_blob = "\n".join(pages_text.get(p, "") for p in sorted(pages_text)[:12])
    # Normalize spaces inside dotted numbers like "3.3. 1" or "4. 5. 6"
    norm_blob = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", front_blob)
    norm_blob = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", norm_blob)

    for m in re.finditer(
        r"第\s*([0-9]+(?:\.[0-9]+){1,3}(?:[、，,\s]+(?:第\s*)?[0-9]+(?:\.[0-9]+){1,3})*)\s*条\s*(?:为|属于)?\s*强制性条文",
        norm_blob,
    ):
        for cl in re.findall(r"\d+(?:\.\d+){1,3}", m.group(1)):
            if cl not in mandatory_clauses:
                mandatory_clauses.append(cl)

    for pno in sorted(pages_text)[:15]:
        txt = pages_text.get(pno, "")
        if "目次" in txt or "目录" in txt:
            for line in txt.splitlines():
                m_toc = re.match(
                    r"^\s*(\d+(?:\.\d+){0,2})\s+([^\d\.]{2,36}?)\s*[\.·…\-—\s]{2,}(\d{1,3})\s*$",
                    line.strip(),
                )
                if m_toc:
                    toc_entries.append(
                        {
                            "section": m_toc.group(1),
                            "title": m_toc.group(2).strip(),
                            "printed_page": int(m_toc.group(3)),
                        }
                    )
    return {
        "mandatory_clauses": mandatory_clauses,
        "toc_entries": toc_entries,
    }


def extract_pdf_front_and_tail(
    pdf_path: str,
    front_pages: int = 6,
    tail_pages: int = 2,
    use_vision: bool = True,
    model_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    info = validate_pdf_file(pdf_path)
    raw_pages = _pdftotext_pages(pdf_path)
    total_pages = info.get("page_count") or len(raw_pages)
    if total_pages == 0 and raw_pages:
        total_pages = len(raw_pages)

    pages_text: Dict[int, str] = {}
    pages_quality: Dict[int, Dict[str, Any]] = {}
    for idx, raw in enumerate(raw_pages, 1):
        q = assess_page_quality(raw)
        pages_text[idx] = q["clean_text"]
        pages_quality[idx] = q

    target_indices = sorted(
        {
            p
            for p in list(range(1, min(front_pages, total_pages) + 1))
            + list(range(max(1, total_pages - tail_pages + 1), total_pages + 1))
            if 1 <= p <= total_pages
        }
    )

    ocr_targets = [
        p
        for p in target_indices
        if pages_quality.get(p, {}).get("needs_ocr", True)
    ]
    ocr_used = False
    vision_used = False

    if ocr_targets:
        ocr_res = ocr_pages_with_tesseract(pdf_path, ocr_targets, dpi=180, max_workers=4)
        for p, txt in ocr_res.items():
            if txt and len(txt) > len(pages_text.get(p, "")):
                pages_text[p] = txt
                pages_quality[p] = assess_page_quality(txt)
                ocr_used = True

    if use_vision and target_indices:
        front_subset = [p for p in target_indices if p <= min(4, total_pages)]
        vision_targets = []
        for p in front_subset:
            q = pages_quality.get(p, {})
            # If scanned page (ocr_used on front) has low quality or watermark artifacts
            if p in ocr_targets and (q.get("valid_chars", 0) < 220 or q.get("has_gibberish") or q.get("has_table")):
                vision_targets.append(p)
            elif q.get("has_gibberish"):
                vision_targets.append(p)
        if vision_targets:
            vis_res = ocr_pages_with_vision(pdf_path, vision_targets, dpi=150, batch_size=4, model_cfg=model_cfg)
            for p, txt in vis_res.items():
                if txt:
                    pages_text[p] = txt
                    pages_quality[p] = assess_page_quality(txt)
                    vision_used = True

    front_text = "\n\n".join(
        f"[第{p}页]\n{pages_text.get(p, '')}"
        for p in target_indices
        if p <= front_pages and pages_text.get(p, "").strip()
    )
    tail_text = "\n\n".join(
        f"[第{p}页]\n{pages_text.get(p, '')}"
        for p in target_indices
        if p > front_pages and pages_text.get(p, "").strip()
    )

    return {
        "page_count": total_pages,
        "pdf_info": info,
        "ocr_used": ocr_used,
        "vision_used": vision_used,
        "pages_text": pages_text,
        "front_text": front_text,
        "tail_text": tail_text,
    }


def _find_commentary_start(pages_text: Dict[int, str], total_pages: int) -> int:
    """Detect where '条文说明' commentary starts in long GB standards so main clauses take priority."""
    for p in range(max(10, total_pages // 4), total_pages + 1):
        txt = (pages_text.get(p) or "").strip()
        if not txt:
            continue
        first_lines = "\n".join(txt.splitlines()[:6])
        if "条文说明" in first_lines and len(txt) < 350:
            return p
    return total_pages + 1


def extract_targeted_sections(
    pdf_path: str,
    max_pages: int = 20,
    include_vision_ocr: bool = True,
    model_cfg: Optional[Dict[str, Any]] = None,
    priority_keywords: Optional[Tuple[str, ...]] = None,
) -> Dict[str, Any]:
    info = validate_pdf_file(pdf_path)
    raw_pages = _pdftotext_pages(pdf_path)
    total_pages = info.get("page_count") or len(raw_pages)
    if total_pages == 0 and raw_pages:
        total_pages = len(raw_pages)

    pages_text: Dict[int, str] = {}
    pages_quality: Dict[int, Dict[str, Any]] = {}
    for p in range(1, total_pages + 1):
        raw = raw_pages[p - 1] if p - 1 < len(raw_pages) else ""
        q = assess_page_quality(raw)
        pages_text[p] = q["clean_text"]
        pages_quality[p] = q

    # Check how many pages are missing text layer
    missing_text_pages = [p for p in range(1, total_pages + 1) if pages_quality[p]["needs_ocr"]]
    ocr_used = False
    vision_used = False

    # For pure/mostly scanned PDFs <= 55 pages (like 7.pdf 46p), OCR all pages in parallel (~5s)
    # For longer scanned PDFs (> 55 pages), OCR front 10, tail 2, plus evenly sampled pages
    if len(missing_text_pages) > total_pages * 0.5:
        if total_pages <= 55:
            to_ocr = missing_text_pages
        else:
            step = max(2, total_pages // 28)
            sample_pages = set(range(1, min(11, total_pages + 1)))
            sample_pages.update(range(max(1, total_pages - 1), total_pages + 1))
            sample_pages.update(range(11, total_pages, step))
            to_ocr = sorted(p for p in sample_pages if p in missing_text_pages)
        ocr_res = ocr_pages_with_tesseract(pdf_path, to_ocr, dpi=160, max_workers=4)
        for p, txt in ocr_res.items():
            if txt:
                pages_text[p] = txt
                pages_quality[p] = assess_page_quality(txt)
                ocr_used = True
    elif missing_text_pages:
        # Mixed PDF (<= 50% scanned pages): OCR front/tail AND scanned middle pages so Smart Locator sees scanned tables/clauses
        if len(missing_text_pages) <= 30:
            to_ocr = missing_text_pages
        else:
            front_tail = [p for p in missing_text_pages if p <= 6 or p >= total_pages - 1]
            middle = [p for p in missing_text_pages if 6 < p < total_pages - 1]
            step = max(1, len(middle) // max(1, 30 - len(front_tail)))
            to_ocr = sorted(set(front_tail + middle[::step][: max(0, 30 - len(front_tail))]))
        if to_ocr:
            ocr_res = ocr_pages_with_tesseract(pdf_path, to_ocr, dpi=180, max_workers=4)
            for p, txt in ocr_res.items():
                if txt:
                    pages_text[p] = txt
                    pages_quality[p] = assess_page_quality(txt)
                    ocr_used = True

    meta_struct = parse_toc_and_mandatory_clauses(pages_text)
    mandatory_clauses = meta_struct["mandatory_clauses"]
    commentary_start = _find_commentary_start(pages_text, total_pages)

    scored: List[Tuple[float, int, List[str]]] = []
    for p in range(1, total_pages + 1):
        txt = pages_text.get(p, "")
        q = pages_quality.get(p, {})
        if q.get("valid_chars", 0) < 25 and not q.get("has_table"):
            continue

        score = 0.0
        reasons: List[str] = []

        # Normalized dotted text for clause matching
        norm_txt = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", txt)
        norm_txt = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", norm_txt)

        # 1. Announced mandatory clauses
        mc_hits = 0
        for cl in mandatory_clauses:
            if re.search(rf"(?:^|\n|\s){re.escape(cl)}(?:\s|[^\d\.])", norm_txt):
                mc_hits += 1
        if mc_hits > 0:
            score += min(mc_hits * 8.0, 20.0)
            reasons.append(f"强条命中({mc_hits})")

        # 2. Normative imperative & numeric table signals
        eff_kws = priority_keywords if priority_keywords else PRIORITY_KEYWORDS
        kw_hits = [kw for kw in eff_kws if kw in txt]
        if kw_hits:
            score += min(len(kw_hits) * 2.4, 14.0)
            reasons.append("关键词:" + ",".join(kw_hits[:3]))

        tbl_hits = TABLE_REF_RE.findall(norm_txt)
        if tbl_hits:
            score += 7.0
            reasons.append(f"指标表({tbl_hits[0]})")

        if CLAUSE_HEAD_RE.search(norm_txt):
            score += 2.5
            reasons.append("条文段落")

        if p <= 4 and ("公告" in txt or "国务院令" in txt or "通用文本" in txt or "同时废止" in txt):
            score += 6.0
            reasons.append("公告/总纲")

        # Penalties for boilerplate / TOC / drafting roster / commentary
        if any(bad in txt for bad in ("本标准主要起草人员", "本标准主要审查人员", "参编单位", "中国建筑工业出版社")):
            score -= 10.0
        if ("目次" in txt or "目录" in txt) and len(re.findall(r"…{2,}|\.{4,}", txt)) >= 3:
            score -= 9.0
        if p >= commentary_start:
            score -= 6.0

        if score > 0 or total_pages <= max_pages:
            scored.append((score, p, reasons or ["常规正文"]))

    # Sort descending by score, keeping spread across document if many high-scoring pages
    scored.sort(key=lambda item: (-item[0], item[1]))
    selected_map: Dict[int, Tuple[float, List[str]]] = {}
    for sc, p, rs in scored:
        if len(selected_map) >= max_pages:
            break
        selected_map[p] = (sc, rs)

    selected_pages = sorted(selected_map.keys())

    # Tier B Vision OCR for dense garbled tables or scanned pages with tables/low quality
    if include_vision_ocr and selected_pages:
        vision_candidates: List[int] = []
        for p in selected_pages:
            q = pages_quality.get(p, {})
            txt = pages_text.get(p, "")
            is_dense_table = q.get("has_table") and (q.get("has_gibberish") or ocr_used)
            low_ocr_conf = ocr_used and (q.get("valid_chars", 0) < 220 or "表" in txt)
            if q.get("needs_vision") or is_dense_table or low_ocr_conf:
                vision_candidates.append(p)
        if vision_candidates:
            # Prioritize pages with highest score (cap at 9 Vision pages per PDF for speed + precision)
            vision_candidates.sort(key=lambda p: -selected_map[p][0])
            vision_targets = sorted(vision_candidates[:9])
            vis_res = ocr_pages_with_vision(pdf_path, vision_targets, dpi=160, batch_size=3, model_cfg=model_cfg)
            for p, vtxt in vis_res.items():
                if vtxt:
                    pages_text[p] = vtxt
                    pages_quality[p] = assess_page_quality(vtxt)
                    vision_used = True

    targeted_pages: List[Dict[str, Any]] = []
    for p in selected_pages:
        sc, rs = selected_map[p]
        q = pages_quality.get(p, {})
        targeted_pages.append(
            {
                "page": p,
                "score": round(sc, 2),
                "reasons": rs,
                "has_table": bool(q.get("has_table")),
                "has_gibberish": bool(q.get("has_gibberish")),
                "needs_vision": bool(q.get("needs_vision")),
                "valid_chars": int(q.get("valid_chars") or 0),
                "text": pages_text.get(p, ""),
            }
        )

    front_text = "\n\n".join(
        f"[第{p}页]\n{pages_text.get(p, '')}"
        for p in range(1, min(6, total_pages) + 1)
        if pages_text.get(p, "").strip()
    )
    tail_text = "\n\n".join(
        f"[第{p}页]\n{pages_text.get(p, '')}"
        for p in range(max(1, total_pages - 1), total_pages + 1)
        if pages_text.get(p, "").strip()
    )

    return {
        "page_count": total_pages,
        "pdf_info": info,
        "ocr_used": ocr_used,
        "vision_used": vision_used,
        "mandatory_clauses": mandatory_clauses,
        "toc_entries": meta_struct["toc_entries"],
        "front_text": front_text,
        "tail_text": tail_text,
        "targeted_pages": targeted_pages,
        "pages_text": pages_text,
    }
