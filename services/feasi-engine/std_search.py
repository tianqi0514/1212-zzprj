"""
P0 Standard Knowledge Retrieval Engine (`std_search.py`):
- Unified text normalization (`textnorm`) shared with V1 citation grounding verifier
- Derived SQLite FTS5 (`std_clauses` + `std_clauses_fts`) over `doc_irs` + `knowledge_units`
- Deterministic standard precedence (`GB 55xxx` > local mandatory > national/industry > recommended > repealed)
- Admin-curated `mandatory_official` overlay (preventing noisy LLM mandatory tags & tracking GB 55xxx supersessions)
- Two-level specialty pruning (`active_standard_ids` -> `specialty`) + synonym expansion + O(1) clause bundle expansion
- Dynamic L1 hot-clause compiler (`compile_hot_clauses`) obeying token budget (<= 4000 tokens)
- Interop importer (`import_standard_jsonl_package`) for colleague's `STANDARD_JSONL_RUNTIME_V1` packages
- LLM token usage audit helpers (`log_llm_usage`, `get_llm_usage_summary`)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import yaml

from db import utc_now

PACKS_DIR = Path(__file__).resolve().parent / "packs"
_SYNONYMS_CACHE: Optional[List[List[str]]] = None

# Specialty inference keywords (used when tagging clauses for L2 specialty pruning)
SPECIALTY_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("建筑", ("教室", "教学用房", "层数", "平面", "净高", "楼梯", "走道", "门窗", "屋面", "装修", "卫生间", "实验室", "实验桌", "病房", "门诊", "办公用房", "床位", "建筑设计")),
    ("总图", ("总平面", "总图", "用地", "容积率", "建筑密度", "绿地率", "日照", "间距", "出入口", "人车分流", "运动场", "跑道", "退线", "停车")),
    ("结构", ("结构", "抗震", "荷载", "钢结构", "框架", "基础", "地基", "混凝土", "砌体", "加固", "可靠性")),
    ("给排水", ("给水", "排水", "用水量", "雨水", "污水", "中水", "化粪池", "调蓄", "海绵", "水泵", "水池")),
    ("暖通", ("采暖", "供暖", "空调", "通风", "排风", "换气", "冷负荷", "热负荷", "热泵", "多联机", "防排烟", "锅炉")),
    ("电气", ("供电", "变配电", "变压器", "负荷分级", "照明", "照度", "防雷", "接地", "弱电", "智能化", "布线", "电源")),
    ("消防", ("消防", "防火", "耐火", "疏散", "消火栓", "自动喷水", "灭火器", "火灾", "防烟", "防火分区")),
    ("节能绿建", ("节能", "绿色建筑", "传热系数", "窗墙比", "可再生能源", "光伏", "能耗", "碳排放", "节水")),
    ("人防", ("人防", "防空地下室", "战时", "平战结合")),
    ("无障碍", ("无障碍", "坡道", "轮椅", "盲道", "扶手", "低位")),
    ("经济造价", ("投资", "估算", "概算", "造价", "取费", "招标代理", "成本", "二类费", "预备费", "计价", "清单")),
    ("程序审批", ("核准", "备案", "审批", "项目建议书", "可行性研究", "政府投资", "工作日", "条例", "管理办法")),
]

# Section -> default specialties for dynamic L1 hot-clause compilation
SECTION_SPECIALTIES: Dict[str, List[str]] = {
    "sec.01": ["程序审批", "总图", "建筑"],
    "sec.02": ["程序审批"],
    "sec.03": ["建筑", "总图"],
    "sec.04": ["总图", "给排水", "电气", "节能绿建"],
    "sec.05": ["建筑", "总图", "消防", "无障碍"],
    "sec.05.2.1": ["建筑", "总图", "消防", "无障碍"],
    "sec.05.2.2": ["总图", "消防", "无障碍"],
    "sec.05.2.3": ["建筑", "消防", "无障碍", "节能绿建"],
    "sec.05.2.4": ["结构", "人防"],
    "sec.05.2.5": ["给排水", "消防", "节能绿建"],
    "sec.05.2.6": ["暖通", "消防", "节能绿建"],
    "sec.05.2.7": ["暖通", "节能绿建"],
    "sec.05.2.8": ["电气", "消防", "节能绿建"],
    "sec.05.2.9": ["总图", "给排水", "电气"],
    "sec.06": ["消防", "无障碍", "程序审批"],
    "sec.07": ["经济造价", "程序审批"],
    "sec.08": ["节能绿建", "暖通", "给排水"],
    "sec.09": ["程序审批", "消防", "结构", "建筑"],
    "sec.10": ["程序审批", "总图", "建筑", "经济造价"],
}

# Built-in curated official mandatory clauses & GB 55xxx supersession overlays
MANDATORY_OFFICIAL_SEEDS: List[Dict[str, Any]] = [
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "4.3.2",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "建筑",
        "industry": "教育设施",
        "note": "各类小学的主要教学用房不应设在四层以上，各类中学的主要教学用房不应设在五层以上（中小学校设计核心红线）",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "4.2.3",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "总图",
        "industry": "教育设施",
        "note": "学校可比容积率与土地利用效率评价依据",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "5.1.16",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "建筑",
        "industry": "教育设施",
        "note": "主要教学用房教学基本设备及设施配置标准（含表5.1.16）",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "5.3.2",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "建筑",
        "industry": "教育设施",
        "note": "科学教室与实验室实验桌平面尺寸与净距（含表5.3.2）",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "5.3.25",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "建筑",
        "industry": "教育设施",
        "note": "综合实验室布置与中部100m²开敞空间",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "8.1.3",
        "status": "superseded",
        "superseded_by": "GB 55037-2022#7.1",
        "specialty": "消防",
        "industry": "教育设施",
        "note": "2023年6月起原安全疏散强条由全文强制《建筑防火通用规范》GB 55037-2022 替代",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "8.2.2",
        "status": "superseded",
        "superseded_by": "GB 55037-2022#7.4",
        "specialty": "消防",
        "industry": "教育设施",
        "note": "原疏散楼梯与出口强条由全文强制《建筑防火通用规范》GB 55037-2022 替代",
    },
    {
        "standard_code": "GB 50099-2011",
        "clause_no": "4.1.2",
        "status": "superseded",
        "superseded_by": "GB 55031-2022#4.1",
        "specialty": "总图",
        "industry": "教育设施",
        "note": "选址通用强条按《民用建筑通用规范》GB 55031-2022 并行核验",
    },
    {
        "standard_code": "GB 50352-2019",
        "clause_no": "6.7.4",
        "status": "superseded",
        "superseded_by": "GB 55031-2022#6.7",
        "specialty": "建筑",
        "industry": "通用",
        "note": "栏杆防护高度强条由全文强制《民用建筑通用规范》GB 55031-2022 替代",
    },
    {
        "standard_code": "建标109-2008",
        "clause_no": "第十条",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "建筑",
        "industry": "教育设施",
        "note": "中小学建设规模与校舍建筑面积规划指标核定依据",
    },
    {
        "standard_code": "建标109-2008",
        "clause_no": "第十三条",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "总图",
        "industry": "教育设施",
        "note": "中小学建设用地指标核定依据",
    },
    {
        "standard_code": "GB 55019-2021",
        "clause_no": "2.1.1",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "无障碍",
        "industry": "通用",
        "note": "全文强制《建筑与市政工程无障碍通用规范》基本规定",
    },
    {
        "standard_code": "GB 55006-2021",
        "clause_no": "2.0.1",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "结构",
        "industry": "通用",
        "note": "全文强制《钢结构通用规范》基本规定",
    },
    {
        "standard_code": "建标110-2021",
        "clause_no": "第十五条",
        "status": "mandatory",
        "superseded_by": "",
        "specialty": "建筑",
        "industry": "医疗卫生",
        "note": "综合医院床均建筑面积与建设规模定额依据",
    },
]


def textnorm(text: str) -> str:
    """
    Unified normalization for both standard indexing and V1 quote verification:
    1. Fullwidth -> halfwidth via NFKC + punctuation unification
    2. Fix OCR superscript units (`m\\n2`, `m 2`, `m2`, `㎡` -> `m²`)
    3. Fix OCR letter `O`/`o` inside numbers (`O.90` -> `0.90`, `1O0` -> `100`)
    4. Strip all whitespace and linebreaks
    """
    if not text:
        return ""
    s = str(text)
    # Fix OCR superscript m2 BEFORE whitespace strip
    s = re.sub(r"[mM]\s*[\r\n]+\s*2\b", "m²", s)
    s = re.sub(r"[mM]\s+2\b", "m²", s)
    s = s.replace("㎡", "m²").replace("M²", "m²").replace("m2", "m²").replace("M2", "m²")
    # Fix OCR letter O in numeric context
    s = re.sub(r"(?<![A-Za-z])[Oo](?=\s*\.\s*\d)", "0", s)
    s = re.sub(r"(?<=\d)[Oo](?=\d|\.)", "0", s)
    s = re.sub(r"(?<=\d\.)[Oo](?=\d)", "0", s)
    # Fullwidth -> halfwidth (preserving m²)
    s = s.replace("m²", "__M2_TOK__")
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("__M2_TOK__", "m²")
    # Unify punctuation
    punct_map = str.maketrans({
        "，": ",", "。": ".", "；": ";", "：": ":", "（": "(", "）": ")",
        "“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "–": "-", "−": "-",
        "～": "~", "【": "[", "】": "]", "〔": "[", "〕": "]", "、": ",",
    })
    s = s.translate(punct_map)
    # Strip all whitespace
    s = re.sub(r"\s+", "", s)
    return s.lower()


def normalize_std_code(code: str) -> str:
    s = unicodedata.normalize("NFKC", str(code or "")).strip()
    s = s.replace("—", "-").replace("–", "-").replace("−", "-")
    s = s.replace("〔", "[").replace("〕", "]").replace("【", "[").replace("】", "]")
    s = re.sub(r"\s+", "", s)
    return s.upper()


def estimate_tokens(text: str) -> int:
    """Conservative token estimator for Chinese + English technical text (~1.25 CJK chars/tok, ~3.5 ASCII chars/tok)."""
    if not text:
        return 0
    s = str(text)
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    other = len(s) - cjk
    return max(1, int(cjk / 1.25 + other / 3.5))


def _load_synonyms() -> List[List[str]]:
    global _SYNONYMS_CACHE
    if _SYNONYMS_CACHE is not None:
        return _SYNONYMS_CACHE
    path = PACKS_DIR / "synonyms-arch.yaml"
    if path.exists():
        try:
            doc = yaml.safe_load(path.read_text("utf-8")) or {}
            groups = [
                [str(x).strip() for x in g if str(x).strip()]
                for g in (doc.get("groups") or [])
                if isinstance(g, list)
            ]
            _SYNONYMS_CACHE = groups
            return groups
        except Exception:
            pass
    _SYNONYMS_CACHE = []
    return _SYNONYMS_CACHE


def expand_query_terms(query: str, max_terms: int = 12) -> List[str]:
    q = str(query or "").strip()
    if not q:
        return []
    # Split base tokens
    raw_tokens = [t.strip() for t in re.split(r"[\s,，、;；/|]+", q) if t.strip()]
    expanded: List[str] = []
    seen: Set[str] = set()

    def _add(tok: str) -> None:
        tl = tok.lower()
        if tok and tl not in seen and len(expanded) < max_terms:
            seen.add(tl)
            expanded.append(tok)

    for t in raw_tokens:
        _add(t)
    # Expand via synonym groups
    q_low = q.lower()
    for grp in _load_synonyms():
        if any(term.lower() in q_low for term in grp):
            for term in grp:
                _add(term)
                if len(expanded) >= max_terms:
                    break
    return expanded


def compute_precedence_rank(
    standard_code: str,
    status: str = "active",
    region: str = "",
    target_region: str = "",
    official_status: str = "",
) -> int:
    """
    Deterministic legal precedence:
      100: Full-mandatory general code GB 55xxx
       80: Local mandatory/construction standard matching target_region (or DB11/京教建 etc.)
       60: Active national/industry mandatory/construction standard (GB, 建标, JGJ, CJJ, 国务院令, 财建)
       40: Active recommended standard (GB/T, JGJ/T, DB*/T)
       10: Partially active / partially repealed
        0: Repealed or officially superseded
    """
    st = str(status or "active").strip().lower()
    off = str(official_status or "").strip().lower()
    if off == "superseded" or st in ("repealed", "superseded", "obsolete"):
        return 0
    if st == "partial":
        return 10
    code_norm = normalize_std_code(standard_code)
    if re.match(r"^GB55\d{3}", code_norm):
        return 100
    is_recommended = "/T" in code_norm or "T/" in code_norm
    reg_s = str(region or "").strip()
    treg_s = str(target_region or "").strip()
    is_local_code = bool(re.match(r"^(DB\d{2}|京|沪|粤|浙|苏|川|渝|津)", code_norm))
    if is_local_code or (reg_s and reg_s not in ("全国", "通用")):
        if treg_s and (treg_s[:2] in reg_s or reg_s[:2] in treg_s or (treg_s.startswith("北京") and code_norm.startswith(("DB11", "京")))):
            return 45 if is_recommended else 80
        return 40 if is_recommended else 75
    if is_recommended:
        return 40
    if re.match(r"^(GB\d|建标|JGJ|CJJ|国务院令|发改|财建|计价格)", code_norm):
        return 60
    return 50


def infer_specialty_tags(
    heading_path: str = "",
    text: str = "",
    discipline: str = "",
    standard_name: str = "",
) -> List[str]:
    hay = f"{standard_name} {discipline} {heading_path} {text[:400]}"
    tags: List[str] = []
    for sp, kws in SPECIALTY_RULES:
        if any(kw in hay for kw in kws):
            tags.append(sp)
    if discipline and discipline not in ("通用", "综合", "") and discipline not in tags:
        tags.append(discipline)
    return tags or ["建筑"]


def seed_mandatory_official(conn: sqlite3.Connection) -> int:
    now = utc_now()
    inserted = 0
    for item in MANDATORY_OFFICIAL_SEEDS:
        cnorm = normalize_std_code(item["standard_code"])
        cno = str(item["clause_no"]).strip()
        row_id = f"mo-{hashlib.sha1(f'{cnorm}#{cno}'.encode('utf-8')).hexdigest()[:12]}"
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO mandatory_official (
                id, standard_code, standard_code_norm, clause_no, status,
                superseded_by, specialty, industry, note, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'system', ?)
            """,
            (
                row_id,
                item["standard_code"],
                cnorm,
                cno,
                item["status"],
                item.get("superseded_by") or "",
                item.get("specialty") or "",
                item.get("industry") or "",
                item.get("note") or "",
                now,
            ),
        )
        if cur.rowcount:
            inserted += 1
    return inserted


def _load_mandatory_map(conn: sqlite3.Connection) -> Dict[Tuple[str, str], Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM mandatory_official").fetchall()
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        out[(d["standard_code_norm"], str(d["clause_no"]).strip())] = d
        # Also allow code without year suffix fallback (e.g. GB55006 vs GB55006-2021)
        base = re.sub(r"-\d{4}$", "", d["standard_code_norm"])
        if base and (base, str(d["clause_no"]).strip()) not in out:
            out[(base, str(d["clause_no"]).strip())] = d
    return out


def _extract_clause_no_from_text(text: str) -> str:
    s = str(text or "").strip()
    m = re.match(r"^\s*(\d+(?:\.\d+){1,3})\b", s)
    if m:
        return m.group(1)
    m2 = re.match(r"^\s*(第[一二三四五六七八九十百零\d]+条)\b", s)
    if m2:
        return m2.group(1)
    return ""


def _infer_modality_from_text(text: str, is_mandatory_flag: bool = False) -> str:
    if is_mandatory_flag:
        return "mandatory"
    s = str(text or "")
    if "必须" in s or "严禁" in s:
        return "mandatory"
    if "不应" in s or "不得" in s or "应" in s:
        return "shall"
    if "不宜" in s or "宜" in s:
        return "should"
    if "可" in s:
        return "may"
    return ""


def _merge_linebreaks_clean(text: str) -> str:
    """Join soft OCR/PDF linebreaks inside Chinese sentences while preserving paragraph/list breaks."""
    s = str(text or "").strip()
    if not s:
        return ""
    lines = [ln.rstrip() for ln in s.splitlines()]
    out: List[str] = []
    for ln in lines:
        if not ln.strip():
            continue
        if out and not re.match(r"^\s*(\d+[\.\、\)]|（\d+）|注[:：]|\|)", ln):
            prev = out[-1]
            if prev and prev[-1] not in "。；！？：:":
                # If both ends are CJK or unit continuation, join directly
                if ("\u4e00" <= prev[-1] <= "\u9fff") or ("\u4e00" <= ln.lstrip()[0] <= "\u9fff"):
                    out[-1] = prev + ln.lstrip()
                    continue
        out.append(ln.strip())
    return "\n".join(out)


def _index_single_standard_from_doc_ir(
    conn: sqlite3.Connection,
    std_row: Dict[str, Any],
    ir: Dict[str, Any],
    mandatory_map: Dict[Tuple[str, str], Dict[str, Any]],
) -> int:
    doc_id = std_row["id"]
    if int(std_row.get("no_body") or 0) or ir.get("no_body"):
        return 0
    blocks = ir.get("blocks") or []
    if not blocks:
        return 0

    std_code = str(std_row.get("code") or std_row.get("name") or doc_id).strip()
    code_norm = normalize_std_code(std_row.get("code_norm") or std_code)
    code_base = re.sub(r"-\d{4}$", "", code_norm)
    std_name = str(std_row.get("name") or "").strip()
    std_status = str(std_row.get("status") or "active").strip()
    std_region = str(std_row.get("region") or "").strip()
    std_disc = str(std_row.get("discipline") or "").strip()
    std_superseded_by = str(std_row.get("superseded_by") or "").strip()

    # Pass 1: collect commentary blocks by clause_no
    commentary_by_clause: Dict[str, List[str]] = {}
    for b in blocks:
        if b.get("kind") == "commentary" or b.get("in_commentary"):
            cno = str(b.get("clause_no") or "").strip() or _extract_clause_no_from_text(b.get("text") or "")
            txt = _merge_linebreaks_clean(b.get("text") or "")
            if cno and txt:
                commentary_by_clause.setdefault(cno, []).append(txt)

    # Pass 2: collect body clauses, attaching adjacent tables
    now = utc_now()
    clause_entries: List[Dict[str, Any]] = []
    last_entry: Optional[Dict[str, Any]] = None
    seen_ids: Set[str] = set()

    for b in blocks:
        kind = str(b.get("kind") or "")
        if kind in ("cover", "toc", "boilerplate", "commentary") or b.get("in_commentary"):
            continue
        if kind == "table":
            tbl_obj = b.get("table") or {"caption": "", "text": b.get("text") or ""}
            if isinstance(tbl_obj, dict):
                tbl_copy = dict(tbl_obj)
                tbl_copy["page"] = int(b.get("page") or 0)
            else:
                tbl_copy = {"raw": tbl_obj, "page": int(b.get("page") or 0)}
            if last_entry is not None:
                last_entry["tables"].append(tbl_copy)
                p = int(b.get("page") or 0)
                if p and p > last_entry["page_end"]:
                    last_entry["page_end"] = p
            else:
                # Standalone table without preceding clause -> index as its own clause unit
                bid = str(b.get("block_id") or f"tbl-{len(clause_entries)}")
                cid = f"{doc_id}#{bid}"
                if cid not in seen_ids:
                    seen_ids.add(cid)
                    hp = " → ".join(str(x) for x in (b.get("heading_path") or []) if x)
                    body_txt = _merge_linebreaks_clean(b.get("text") or "")
                    if body_txt:
                        entry = {
                            "id": cid,
                            "clause_no": str(b.get("clause_no") or tbl_copy.get("caption") or bid)[:40],
                            "heading_path": hp,
                            "body_text": body_txt,
                            "commentary_text": "",
                            "tables": [tbl_copy],
                            "page_start": int(b.get("page") or 0),
                            "page_end": int(b.get("page") or 0),
                            "is_mandatory": bool(b.get("is_mandatory")),
                            "source": str(b.get("source") or "text_layer"),
                        }
                        clause_entries.append(entry)
                        last_entry = entry
            continue

        if kind not in ("clause", "para"):
            continue
        raw_text = _merge_linebreaks_clean(b.get("text") or "")
        if len(raw_text) < 6:
            continue
        cno = str(b.get("clause_no") or "").strip() or _extract_clause_no_from_text(raw_text)
        # Skip short orphan para without clause_no unless it contains strong norm cues
        if kind == "para" and not cno and not any(k in raw_text for k in ("应", "不应", "不得", "必须", "宜", "指标", "标准", "限值", "%", "m²", "㎡")):
            continue

        bid = str(b.get("block_id") or f"b{len(clause_entries)}")
        if cno:
            cid = f"{code_norm}#{cno}"
            if cid in seen_ids:
                # Append continuation text to existing clause entry
                for prev in reversed(clause_entries):
                    if prev["id"] == cid:
                        prev["body_text"] = (prev["body_text"] + "\n" + raw_text).strip()
                        p = int(b.get("page") or 0)
                        if p and p > prev["page_end"]:
                            prev["page_end"] = p
                        last_entry = prev
                        break
                continue
        else:
            cid = f"{doc_id}#{bid}"
            if cid in seen_ids:
                cid = f"{doc_id}#{bid}-{len(clause_entries)}"
        seen_ids.add(cid)

        hp = " → ".join(str(x) for x in (b.get("heading_path") or []) if x)
        pages = b.get("pages") or ([b.get("page")] if b.get("page") else [0])
        p_start = int(min(pages)) if pages else 0
        p_end = int(max(pages)) if pages else p_start
        comm_txt = "\n".join(commentary_by_clause.get(cno, [])) if cno else ""
        entry = {
            "id": cid,
            "clause_no": cno or bid,
            "heading_path": hp,
            "body_text": raw_text,
            "commentary_text": comm_txt,
            "tables": [],
            "page_start": p_start,
            "page_end": p_end,
            "is_mandatory": bool(b.get("is_mandatory")),
            "source": str(b.get("source") or "text_layer"),
        }
        clause_entries.append(entry)
        last_entry = entry

    count = 0
    for ent in clause_entries:
        cno = ent["clause_no"]
        mo = mandatory_map.get((code_norm, cno)) or mandatory_map.get((code_base, cno))
        official_status = mo["status"] if mo else ""
        is_mand_off = 1 if (mo and mo["status"] == "mandatory") else 0
        mand_src = "official_table" if is_mand_off else ("bold_text" if ent["is_mandatory"] else "")
        clause_status = "superseded" if official_status == "superseded" else std_status
        sup_by = (mo.get("superseded_by") if mo and mo.get("superseded_by") else std_superseded_by) or ""
        modality = _infer_modality_from_text(ent["body_text"], is_mandatory_flag=bool(is_mand_off or ent["is_mandatory"]))
        sp_tags = infer_specialty_tags(ent["heading_path"], ent["body_text"], std_disc, std_name)
        if mo and mo.get("specialty") and mo["specialty"] not in sp_tags:
            sp_tags.insert(0, mo["specialty"])
        prec = compute_precedence_rank(std_code, clause_status, std_region, "", official_status)
        formal_status = (
            "VERIFIED_OFFICIAL"
            if is_mand_off and ent["source"] == "text_layer"
            else "CANDIDATE_REQUIRES_HUMAN_VERIFICATION"
        )
        src_hash = hashlib.sha256(
            f"{std_code}|{cno}|{ent['body_text']}".encode("utf-8")
        ).hexdigest()[:16]

        conn.execute(
            """
            INSERT OR REPLACE INTO std_clauses (
                id, doc_id, standard_code, standard_code_norm, standard_name,
                clause_no, heading_path, body_text, commentary_text, table_json,
                page_start, page_end, modality, is_mandatory_official, mandatory_source,
                formal_citation_status, specialty_tags_json, precedence_rank, status,
                superseded_by, source_hash, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ent["id"],
                doc_id,
                std_code,
                code_norm,
                std_name,
                cno,
                ent["heading_path"],
                ent["body_text"],
                ent["commentary_text"],
                json.dumps(ent["tables"], ensure_ascii=False),
                ent["page_start"],
                ent["page_end"],
                modality,
                is_mand_off,
                mand_src,
                formal_status,
                json.dumps(sp_tags, ensure_ascii=False),
                prec,
                clause_status,
                sup_by,
                src_hash,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO std_clauses_fts (clause_id, standard_code, clause_no, heading_path, body_text, commentary_text)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                ent["id"],
                std_code,
                cno,
                ent["heading_path"],
                ent["body_text"],
                ent["commentary_text"],
            ),
        )
        count += 1
    return count


def rebuild_standard_clauses(conn: sqlite3.Connection, doc_id: Optional[str] = None) -> Dict[str, Any]:
    """Rebuild derived `std_clauses` and `std_clauses_fts` from `doc_irs` + `standards` + `mandatory_official`."""
    t0 = time.time()
    mandatory_map = _load_mandatory_map(conn)

    if doc_id:
        old_ids = [r[0] for r in conn.execute("SELECT id FROM std_clauses WHERE doc_id=?", (doc_id,)).fetchall()]
        for oid in old_ids:
            conn.execute("DELETE FROM std_clauses_fts WHERE clause_id=?", (oid,))
        conn.execute("DELETE FROM std_clauses WHERE doc_id=?", (doc_id,))
        std_rows = [dict(r) for r in conn.execute("SELECT * FROM standards WHERE id=?", (doc_id,)).fetchall()]
    else:
        conn.execute("DELETE FROM std_clauses_fts")
        conn.execute("DELETE FROM std_clauses")
        std_rows = [dict(r) for r in conn.execute("SELECT * FROM standards").fetchall()]

    total_clauses = 0
    indexed_docs = 0
    skipped_no_body = 0
    for sr in std_rows:
        if int(sr.get("no_body") or 0):
            skipped_no_body += 1
            continue
        ir_row = conn.execute(
            "SELECT ir_json, no_body FROM doc_irs WHERE doc_kind='standard' AND doc_id=?",
            (sr["id"],),
        ).fetchone()
        if not ir_row:
            continue
        if int(ir_row["no_body"] or 0):
            skipped_no_body += 1
            continue
        try:
            ir = json.loads(ir_row["ir_json"] or "{}")
        except Exception:
            continue
        n = _index_single_standard_from_doc_ir(conn, sr, ir, mandatory_map)
        if n > 0:
            indexed_docs += 1
            total_clauses += n

    conn.commit()
    return {
        "ok": True,
        "indexed_docs": indexed_docs,
        "skipped_no_body": skipped_no_body,
        "total_clauses": total_clauses,
        "elapsed_ms": int((time.time() - t0) * 1000),
    }


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for ln in path.read_text("utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def import_standard_jsonl_package(conn: sqlite3.Connection, pkg_dir: str, actor: str = "system") -> Dict[str, Any]:
    """
    Import colleague's `STANDARD_JSONL_RUNTIME_V1` standard package directly into `standards` + `std_clauses` + `std_clauses_fts`.
    Strictly enforces both anti-pitfall rules:
      1. Authoritative body text comes ONLY from `sources.jsonl` (`source_kind == 'BODY_CLAUSE'`), NEVER `rules.jsonl.statement`.
      2. Tables come via `USES_TABLE` edges -> `tables.jsonl` -> `sources.jsonl` (`source_kind == 'TABLE'`), NEVER `attributes.jsonl`.
    """
    pdir = Path(pkg_dir)
    if not pdir.is_dir():
        raise ValueError(f"标准包目录不存在: {pkg_dir}")

    std_meta_path = pdir / "standard.json"
    std_meta = json.loads(std_meta_path.read_text("utf-8")) if std_meta_path.exists() else {}
    meta_block = std_meta.get("metadata") or std_meta
    std_code = str(meta_block.get("standard_code") or pdir.name).strip()
    std_name = str(meta_block.get("standard_name") or meta_block.get("title") or std_code).strip()
    code_norm = normalize_std_code(std_code)
    code_base = re.sub(r"-\d{4}$", "", code_norm)
    pkg_sha = str(meta_block.get("package_sha256") or "")

    sources = _read_jsonl(pdir / "sources.jsonl")
    mind_map = _read_jsonl(pdir / "mind_map.jsonl")
    rules = _read_jsonl(pdir / "rules.jsonl")
    tables = _read_jsonl(pdir / "tables.jsonl")
    relations = _read_jsonl(pdir / "relations.jsonl")

    # Index sources by source_text_id and node_id
    src_by_id: Dict[str, Dict[str, Any]] = {}
    src_by_node: Dict[str, Dict[str, Any]] = {}
    comm_by_clause: Dict[str, List[str]] = {}
    for s in sources:
        sid = str(s.get("source_text_id") or s.get("id") or "")
        nid = str(s.get("node_id") or "")
        if sid:
            src_by_id[sid] = s
        if nid:
            src_by_node[nid] = s
        if str(s.get("source_kind") or "").upper() == "COMMENTARY":
            cno = str(s.get("clause_no") or "").strip() or _extract_clause_no_from_text(s.get("normalized_text_candidate") or s.get("text") or "")
            txt = str(s.get("normalized_text_candidate") or s.get("text") or "").strip()
            if cno and txt:
                comm_by_clause.setdefault(cno, []).append(txt)

    # Mind map business_path lookup by node_id and clause_no
    bpath_by_node: Dict[str, str] = {}
    bpath_by_clause: Dict[str, str] = {}
    for mm in mind_map:
        bp = str(mm.get("business_path") or "").strip()
        if not bp:
            continue
        if mm.get("node_id"):
            bpath_by_node[str(mm["node_id"])] = bp
        if mm.get("clause_no"):
            bpath_by_clause[str(mm["clause_no"]).strip()] = bp

    # Tables lookup by table_id / node_id
    tbl_by_id: Dict[str, Dict[str, Any]] = {}
    for tb in tables:
        for k in (tb.get("table_id"), tb.get("node_id"), tb.get("id")):
            if k:
                tbl_by_id[str(k)] = tb

    # Rules modality ONLY (never rules.statement!)
    mod_by_clause: Dict[str, Set[str]] = {}
    mod_by_node: Dict[str, Set[str]] = {}
    for r in rules:
        m = str(r.get("modality") or "").upper()
        if not m:
            continue
        if r.get("clause_no"):
            mod_by_clause.setdefault(str(r["clause_no"]).strip(), set()).add(m)
        if r.get("clause_node_id"):
            mod_by_node.setdefault(str(r["clause_node_id"]), set()).add(m)

    # Graph relations: EXPLAINS & USES_TABLE
    explains_map: Dict[str, List[str]] = {}   # body_node_id -> [commentary_node_id]
    uses_table_map: Dict[str, List[str]] = {} # body_node_id -> [table_node_id]
    for rel in relations:
        rtype = str(rel.get("relation") or rel.get("type") or rel.get("edge_type") or "").upper()
        frm = str(rel.get("from") or rel.get("source") or rel.get("from_id") or "")
        to = str(rel.get("to") or rel.get("target") or rel.get("to_id") or "")
        if rtype == "EXPLAINS" and frm and to:
            explains_map.setdefault(to, []).append(frm)
        elif rtype == "USES_TABLE" and frm and to:
            uses_table_map.setdefault(frm, []).append(to)

    # Ensure standard exists in `standards`
    now = utc_now()
    ex = conn.execute("SELECT id, status, region, discipline FROM standards WHERE code_norm=?", (code_norm,)).fetchone()
    if ex:
        doc_id = ex["id"]
        std_status = ex["status"] or "active"
        std_region = ex["region"] or "全国"
        std_disc = ex["discipline"] or "通用"
    else:
        doc_id = f"std-{hashlib.sha1(code_norm.encode('utf-8')).hexdigest()[:10]}"
        std_status = "active"
        std_region = str(meta_block.get("region") or "全国")
        std_disc = str(meta_block.get("discipline") or "建筑")
        conn.execute(
            """
            INSERT INTO standards (
                id, name, code, code_norm, category, industry, region, status,
                standard_role, discipline, folder_path, owner_user, ai_status, no_body, updated_at
            ) VALUES (?, ?, ?, ?, '标准规范原件', ?, ?, ?, 'tech_spec', ?, '02建筑工程类', ?, 'done', 0, ?)
            """,
            (doc_id, std_name, std_code, code_norm, str(meta_block.get("industry") or "通用"), std_region, std_status, std_disc, actor, now),
        )

    # Clear existing clauses for this doc_id
    for (oid,) in conn.execute("SELECT id FROM std_clauses WHERE doc_id=?", (doc_id,)).fetchall():
        conn.execute("DELETE FROM std_clauses_fts WHERE clause_id=?", (oid,))
    conn.execute("DELETE FROM std_clauses WHERE doc_id=?", (doc_id,))

    mandatory_map = _load_mandatory_map(conn)
    imported = 0

    for s in sources:
        if str(s.get("source_kind") or "").upper() != "BODY_CLAUSE":
            continue
        # STRICT: use sources.jsonl normalized_text_candidate / text only!
        body_text = _merge_linebreaks_clean(s.get("normalized_text_candidate") or s.get("text") or "")
        if not body_text:
            continue
        nid = str(s.get("node_id") or "")
        cno = str(s.get("clause_no") or "").strip() or _extract_clause_no_from_text(body_text) or str(s.get("source_text_id") or f"c{imported}")
        cid = f"{code_norm}#{cno}"

        # Commentary via EXPLAINS edge, fallback to same clause_no COMMENTARY
        comm_parts: List[str] = []
        for comm_nid in explains_map.get(nid, []):
            cs = src_by_node.get(comm_nid)
            if cs:
                ct = _merge_linebreaks_clean(cs.get("normalized_text_candidate") or cs.get("text") or "")
                if ct:
                    comm_parts.append(ct)
        if not comm_parts and cno in comm_by_clause:
            comm_parts.extend(comm_by_clause[cno])
        commentary_text = "\n".join(comm_parts)

        # Tables via USES_TABLE -> tables.jsonl -> sources.jsonl[TABLE]
        tbl_list: List[Dict[str, Any]] = []
        for tnid in uses_table_map.get(nid, []):
            tb = tbl_by_id.get(tnid)
            if tb:
                st_ids = tb.get("source_text_ids") or []
                raw_tbl_texts = []
                for stid in st_ids:
                    tsrc = src_by_id.get(str(stid))
                    if tsrc:
                        raw_tbl_texts.append(str(tsrc.get("normalized_text_candidate") or tsrc.get("text") or ""))
                tbl_list.append({
                    "table_no": tb.get("table_no") or tb.get("table_id") or tnid,
                    "caption": tb.get("title") or tb.get("caption") or "",
                    "raw_text": "\n".join(raw_tbl_texts),
                    "pdf_pages": tb.get("pdf_pages") or [],
                })
            elif tnid in src_by_node:
                tsrc = src_by_node[tnid]
                tbl_list.append({
                    "table_no": tnid,
                    "raw_text": str(tsrc.get("normalized_text_candidate") or tsrc.get("text") or ""),
                    "pdf_pages": tsrc.get("pdf_pages") or [],
                })

        pages = [int(p) for p in (s.get("pdf_pages") or []) if str(p).isdigit()]
        p_start = min(pages) if pages else 0
        p_end = max(pages) if pages else p_start
        hp = bpath_by_node.get(nid) or bpath_by_clause.get(cno) or ""

        mods = mod_by_node.get(nid, set()) | mod_by_clause.get(cno, set())
        mo = mandatory_map.get((code_norm, cno)) or mandatory_map.get((code_base, cno))
        official_status = mo["status"] if mo else ""
        is_mand_off = 1 if (mo and mo["status"] == "mandatory") else 0
        mand_src = "official_table" if is_mand_off else ("inferred" if ("MANDATORY" in mods or "PROHIBITED" in mods) else "")
        clause_status = "superseded" if official_status == "superseded" else std_status
        sup_by = (mo.get("superseded_by") if mo else "") or ""

        if is_mand_off or "MANDATORY" in mods or "PROHIBITED" in mods:
            modality = "mandatory"
        elif "REQUIRED" in mods or "SHOULD_NOT" in mods:
            modality = "shall"
        elif "RECOMMENDED" in mods:
            modality = "should"
        else:
            modality = _infer_modality_from_text(body_text, bool(is_mand_off))

        sp_tags = infer_specialty_tags(hp, body_text, std_disc, std_name)
        if mo and mo.get("specialty") and mo["specialty"] not in sp_tags:
            sp_tags.insert(0, mo["specialty"])
        prec = compute_precedence_rank(std_code, clause_status, std_region, "", official_status)
        formal_status = str(s.get("formal_citation_status") or "CANDIDATE_REQUIRES_HUMAN_VERIFICATION")
        src_hash = pkg_sha[:16] if pkg_sha else hashlib.sha256(f"{std_code}|{cno}|{body_text}".encode("utf-8")).hexdigest()[:16]

        conn.execute(
            """
            INSERT OR REPLACE INTO std_clauses (
                id, doc_id, standard_code, standard_code_norm, standard_name,
                clause_no, heading_path, body_text, commentary_text, table_json,
                page_start, page_end, modality, is_mandatory_official, mandatory_source,
                formal_citation_status, specialty_tags_json, precedence_rank, status,
                superseded_by, source_hash, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid, doc_id, std_code, code_norm, std_name, cno, hp, body_text, commentary_text,
                json.dumps(tbl_list, ensure_ascii=False), p_start, p_end, modality, is_mand_off,
                mand_src, formal_status, json.dumps(sp_tags, ensure_ascii=False), prec, clause_status,
                sup_by, src_hash, now,
            ),
        )
        conn.execute(
            """
            INSERT INTO std_clauses_fts (clause_id, standard_code, clause_no, heading_path, body_text, commentary_text)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cid, std_code, cno, hp, body_text, commentary_text),
        )
        imported += 1

    conn.commit()
    return {
        "ok": True,
        "doc_id": doc_id,
        "standard_code": std_code,
        "standard_name": std_name,
        "imported_clauses": imported,
    }


def _attach_kus_to_clause(conn: sqlite3.Connection, clause: Dict[str, Any]) -> Dict[str, Any]:
    doc_id = clause["doc_id"]
    cno = str(clause.get("clause_no") or "").strip()
    rows = conn.execute(
        """
        SELECT id, unit_type, title, variables_json, condition_json, payload_json, evidence_json, verify_status
        FROM knowledge_units
        WHERE doc_kind='standard' AND doc_id=? AND verify_status != 'failed' AND review_status != 'rejected'
        """,
        (doc_id,),
    ).fetchall()
    matched_kus = []
    for r in rows:
        ev = json.loads(r["evidence_json"] or "[]")
        hit = False
        if cno:
            for e in ev:
                if str(e.get("clause_no") or "").strip() == cno:
                    hit = True
                    break
        if hit:
            matched_kus.append({
                "id": r["id"],
                "unit_type": r["unit_type"],
                "title": r["title"],
                "variables": json.loads(r["variables_json"] or "[]"),
                "payload": json.loads(r["payload_json"] or "{}"),
                "verify_status": r["verify_status"],
            })
    out = dict(clause)
    out["tables"] = json.loads(out.pop("table_json", "[]") or "[]")
    out["specialty_tags"] = json.loads(out.pop("specialty_tags_json", "[]") or "[]")
    out["is_mandatory_official"] = bool(out.get("is_mandatory_official"))
    out["pdf_pages"] = (
        list(range(int(out["page_start"]), int(out["page_end"]) + 1))
        if int(out.get("page_start") or 0) > 0 and int(out.get("page_end") or 0) >= int(out.get("page_start") or 0)
        else ([int(out["page_start"])] if int(out.get("page_start") or 0) > 0 else [])
    )
    out["knowledge_units"] = matched_kus
    return out


def _escape_fts_trigram(term: str) -> str:
    clean = term.replace('"', "").strip()
    if len(clean) < 3:
        return ""
    return f'"{clean}"'


def std_query(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """
    Two-level specialty-pruned hybrid standard search (<50ms P95):
      L1: optional `active_standard_ids` (project standard pool)
      L2: optional `specialty` (architectural specialty pruning)
      Ranking: exact clause match + FTS5 BM25 + precedence_rank + mandatory_official boost
      Supersession handling: auto-surfaces replacement clause when a superseded clause hits
    """
    t0 = time.time()
    query = str(body.get("query") or body.get("q") or "").strip()
    specialty = str(body.get("specialty") or "").strip()
    region = str(body.get("region") or "").strip()
    top_k = max(1, min(30, int(body.get("top_k") or 5)))
    include_repealed = bool(body.get("include_repealed", False))
    active_ids = [str(x).strip() for x in (body.get("active_standard_ids") or []) if str(x).strip()]

    # Build SQL filter clause for L1/L2 pruning
    where_parts: List[str] = []
    params: List[Any] = []
    if active_ids:
        ph = ",".join("?" for _ in active_ids)
        where_parts.append(f"c.doc_id IN ({ph})")
        params.extend(active_ids)
    if specialty:
        where_parts.append("c.specialty_tags_json LIKE ?")
        params.append(f'%"{specialty}"%')
    if not include_repealed:
        where_parts.append("c.status != 'repealed'")
    base_where = (" AND ".join(where_parts)) if where_parts else "1=1"

    # Candidate map: clause_id -> score
    scores: Dict[str, float] = {}
    rows_by_id: Dict[str, Dict[str, Any]] = {}

    if not query:
        rows = conn.execute(
            f"SELECT c.* FROM std_clauses c WHERE {base_where} ORDER BY c.precedence_rank DESC, c.is_mandatory_official DESC LIMIT ?",
            (*params, top_k),
        ).fetchall()
        items = [_attach_kus_to_clause(conn, dict(r)) for r in rows]
        return {"ok": True, "query": query, "total": len(items), "items": items, "latency_ms": int((time.time() - t0) * 1000)}

    # 1. Exact standard_code#clause_no or clause_no hit
    exact_m = re.search(r"([A-Za-z\u4e00-\u9fff0-9/\-\[\]]+)#(\d+(?:\.\d+){1,3}|第[一二三四五六七八九十百零\d]+条)", query)
    clause_no_m = re.search(r"(\d+(?:\.\d+){1,3}|第[一二三四五六七八九十百零\d]+条)", query)
    if exact_m:
        cnorm = normalize_std_code(exact_m.group(1))
        cno = exact_m.group(2)
        erows = conn.execute(
            f"SELECT c.* FROM std_clauses c WHERE ({base_where}) AND c.standard_code_norm LIKE ? AND c.clause_no=?",
            (*params, f"%{cnorm}%", cno),
        ).fetchall()
        for r in erows:
            d = dict(r)
            rows_by_id[d["id"]] = d
            scores[d["id"]] = scores.get(d["id"], 0.0) + 120.0
    elif clause_no_m:
        cno = clause_no_m.group(1)
        erows = conn.execute(
            f"SELECT c.* FROM std_clauses c WHERE ({base_where}) AND c.clause_no=?",
            (*params, cno),
        ).fetchall()
        for r in erows:
            d = dict(r)
            rows_by_id[d["id"]] = d
            scores[d["id"]] = scores.get(d["id"], 0.0) + 70.0

    # 2. Synonym expansion + FTS5 trigram recall
    terms = expand_query_terms(query, max_terms=14)
    # Also add CJK 2-4 char sub-phrases from original query for natural sentences like "中学主要教学用房层数"
    q_clean = re.sub(r"[\s,，。；;：:()（）]+", " ", query).strip()
    sub_terms: List[str] = list(terms)
    for kw in ("主要教学用房", "教学用房", "五层以上", "四层以上", "可比容积率", "开敞空间", "综合实验室", "实验桌", "生均建筑面积", "建设用地", "耐火等级", "安全疏散", "无障碍", "床均", "综合医院", "钢结构"):
        if kw in q_clean or any(kw in t for t in terms):
            if kw not in sub_terms:
                sub_terms.append(kw)
    # Split long CJK phrase into overlapping 2-3 char tokens if few terms
    if len(q_clean) >= 4 and len(sub_terms) <= 4:
        cjk_only = re.sub(r"[^\u4e00-\u9fff]", "", q_clean)
        for sz in (4, 3, 2):
            for i in range(0, max(0, len(cjk_only) - sz + 1), max(1, sz - 1)):
                seg = cjk_only[i : i + sz]
                if seg and seg not in sub_terms:
                    sub_terms.append(seg)
                    if len(sub_terms) >= 18:
                        break

    fts_tokens = [_escape_fts_trigram(t) for t in sub_terms[:16]]
    fts_tokens = [ft for ft in fts_tokens if ft]
    if fts_tokens:
        fts_expr = " OR ".join(fts_tokens)
        try:
            frows = conn.execute(
                f"""
                SELECT c.*, bm25(std_clauses_fts) AS rank_bm25
                FROM std_clauses_fts f
                JOIN std_clauses c ON c.id = f.clause_id
                WHERE std_clauses_fts MATCH ? AND ({base_where})
                ORDER BY rank_bm25 ASC
                LIMIT 40
                """,
                (fts_expr, *params),
            ).fetchall()
            for idx, r in enumerate(frows):
                d = dict(r)
                bm = float(d.pop("rank_bm25", 0.0) or 0.0)
                rows_by_id[d["id"]] = d
                # SQLite bm25 is negative (more negative = better match)
                scores[d["id"]] = scores.get(d["id"], 0.0) + max(5.0, 35.0 - idx * 0.8 + min(20.0, abs(bm)))
        except sqlite3.OperationalError:
            pass

    # 3. Short-term LIKE fallback for 2-char Chinese words (trigram requires >=3 chars)
    short_terms = [t for t in sub_terms if 2 <= len(t) <= 6][:8]
    if short_terms and len(rows_by_id) < top_k * 2:
        like_conds = " OR ".join(["(c.body_text LIKE ? OR c.heading_path LIKE ? OR c.commentary_text LIKE ?)" for _ in short_terms])
        like_params: List[Any] = []
        for t in short_terms:
            p = f"%{t}%"
            like_params.extend([p, p, p])
        lrows = conn.execute(
            f"SELECT c.* FROM std_clauses c WHERE ({base_where}) AND ({like_conds}) LIMIT 40",
            (*params, *like_params),
        ).fetchall()
        for r in lrows:
            d = dict(r)
            rows_by_id[d["id"]] = d
            scores[d["id"]] = scores.get(d["id"], 0.0) + 12.0

    # 4. Deterministic scoring: term coverage + precedence_rank + mandatory_official + region match
    q_terms_orig = [t for t in re.split(r"[\s,，、]+", query) if len(t) >= 2]
    all_check_terms = list(dict.fromkeys(q_terms_orig + sub_terms[:10]))
    scored_list: List[Tuple[float, Dict[str, Any]]] = []
    for cid, d in rows_by_id.items():
        hay = f"{d['standard_code']} {d['clause_no']} {d['heading_path']} {d['body_text']} {d['commentary_text']}"
        hits = sum(1 for t in all_check_terms if t in hay)
        body_hits = sum(1 for t in all_check_terms if t in d["body_text"])
        prec = compute_precedence_rank(
            d["standard_code"],
            d["status"],
            "",
            region,
            "superseded" if d["status"] == "superseded" else ("mandatory" if d["is_mandatory_official"] else ""),
        )
        d["effective_precedence_rank"] = prec
        sc = (
            scores.get(cid, 0.0)
            + hits * 8.0
            + body_hits * 12.0
            + prec * 0.25
            + (14.0 if d["is_mandatory_official"] else 0.0)
        )
        if d["status"] in ("superseded", "repealed"):
            sc -= 45.0
            d["superseded_warning"] = True
        else:
            d["superseded_warning"] = False
        d["score"] = round(sc, 2)
        scored_list.append((sc, d))

    scored_list.sort(key=lambda x: x[0], reverse=True)
    top_rows = [d for _, d in scored_list[:top_k]]

    # 5. If any hit is superseded and its replacement exists in `std_clauses`, add/boost replacement above the superseded clause
    by_id_final: Dict[str, Dict[str, Any]] = {d["id"]: d for d in top_rows}
    for d in list(top_rows):
        sup_by = str(d.get("superseded_by") or "").strip()
        if sup_by and d.get("superseded_warning"):
            m = re.match(r"([^#]+)#(.+)", sup_by)
            rep_row = None
            if m:
                rc = normalize_std_code(m.group(1))
                rno = m.group(2).strip()
                rep_row = conn.execute(
                    "SELECT * FROM std_clauses WHERE standard_code_norm LIKE ? AND (clause_no=? OR clause_no LIKE ?) LIMIT 1",
                    (f"%{rc}%", rno, f"{rno}%"),
                ).fetchone()
            else:
                rc = normalize_std_code(sup_by)
                rep_row = conn.execute(
                    "SELECT * FROM std_clauses WHERE standard_code_norm LIKE ? ORDER BY precedence_rank DESC LIMIT 1",
                    (f"%{rc}%",),
                ).fetchone()
            if rep_row:
                rid = rep_row["id"]
                target_score = round((d.get("score") or 0.0) + 55.0, 2)
                if rid in by_id_final:
                    by_id_final[rid]["score"] = max(float(by_id_final[rid].get("score") or 0.0), target_score)
                    by_id_final[rid]["promoted_replacement_for"] = d["id"]
                else:
                    rd = dict(rep_row)
                    rd["promoted_replacement_for"] = d["id"]
                    rd["superseded_warning"] = False
                    rd["score"] = target_score
                    by_id_final[rid] = rd

    final_rows = sorted(by_id_final.values(), key=lambda x: float(x.get("score") or 0.0), reverse=True)[:top_k]
    items = [_attach_kus_to_clause(conn, d) for d in final_rows]
    return {
        "ok": True,
        "query": query,
        "specialty": specialty,
        "expanded_terms": sub_terms[:10],
        "total": len(items),
        "items": items,
        "latency_ms": int((time.time() - t0) * 1000),
    }


def get_clause_bundle(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch full clause bundle by `clause_id` or (`standard_code`, `clause_no`)."""
    clause_id = str(body.get("clause_id") or "").strip()
    std_code = str(body.get("standard_code") or "").strip()
    clause_no = str(body.get("clause_no") or "").strip()
    row = None
    if clause_id:
        row = conn.execute("SELECT * FROM std_clauses WHERE id=?", (clause_id,)).fetchone()
    if row is None and std_code and clause_no:
        cnorm = normalize_std_code(std_code)
        cbase = re.sub(r"-\d{4}$", "", cnorm)
        row = conn.execute(
            "SELECT * FROM std_clauses WHERE (standard_code_norm=? OR standard_code_norm LIKE ?) AND clause_no=? LIMIT 1",
            (cnorm, f"{cbase}%", clause_no),
        ).fetchone()
    if row is None:
        return {"ok": False, "found": False, "error": "未找到对应条款"}
    return {"ok": True, "found": True, "clause": _attach_kus_to_clause(conn, dict(row))}


def compile_hot_clauses(
    conn: sqlite3.Connection,
    project_ctx: Dict[str, Any],
    canonical_section: str,
    active_standard_ids: Optional[Sequence[str]] = None,
    token_budget: int = 4000,
) -> Dict[str, Any]:
    """
    Dynamically compile L1 hot clauses for a section strictly obeying `token_budget` (default 4000 tokens).
    Adapts automatically to project `{region, industry, stage, build_type, scale}` + section specialty.
    """
    region = str(project_ctx.get("region") or "").strip()
    industry = str(project_ctx.get("industry") or "").strip()
    stage = str(project_ctx.get("stage") or project_ctx.get("sub_industry") or "").strip()
    specialties = SECTION_SPECIALTIES.get(canonical_section) or ["建筑", "总图"]
    active_ids = [str(x).strip() for x in (active_standard_ids or []) if str(x).strip()]

    # Fetch standards metadata for industry/region matching
    std_meta = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT id, industry, region, school_stage, status FROM standards").fetchall()
    }

    where = ["status NOT IN ('repealed', 'superseded')"]
    params: List[Any] = []
    if active_ids:
        ph = ",".join("?" for _ in active_ids)
        where.append(f"doc_id IN ({ph})")
        params.extend(active_ids)

    rows = conn.execute(
        f"SELECT * FROM std_clauses WHERE {' AND '.join(where)} ORDER BY is_mandatory_official DESC, precedence_rank DESC",
        params,
    ).fetchall()

    candidates: List[Tuple[float, Dict[str, Any]]] = []
    for r in rows:
        d = dict(r)
        sm = std_meta.get(d["doc_id"]) or {}
        s_ind = str(sm.get("industry") or "通用")
        s_reg = str(sm.get("region") or "全国")
        s_stage = str(sm.get("school_stage") or "通用")

        # Hard exclude mismatched industry when project industry is explicitly specified
        if industry and s_ind not in ("通用", "建筑工程", "", "综合") and industry[:2] not in s_ind and s_ind[:2] not in industry:
            continue
        # Hard exclude mismatched local standard region
        if region and s_reg not in ("全国", "通用", "") and region[:2] not in s_reg and s_reg[:2] not in region:
            continue

        sp_tags = json.loads(d.get("specialty_tags_json") or "[]")
        sp_match = any(sp in sp_tags for sp in specialties)
        if not sp_match and not d.get("is_mandatory_official"):
            continue

        prec = compute_precedence_rank(d["standard_code"], d["status"], s_reg, region, "mandatory" if d["is_mandatory_official"] else "")
        score = prec
        if d["is_mandatory_official"]:
            score += 60
        if sp_match:
            score += 30
        if industry and industry[:2] in s_ind:
            score += 25
        if region and region[:2] in s_reg:
            score += 25
        if stage and s_stage not in ("通用", "") and (stage[:2] in s_stage or s_stage[:2] in stage):
            score += 15
        if d["modality"] == "mandatory":
            score += 12
        elif d["modality"] == "shall":
            score += 6
        candidates.append((score, d))

    candidates.sort(key=lambda x: x[0], reverse=True)

    selected: List[Dict[str, Any]] = []
    md_lines: List[str] = [f"### L1 动态装配适用强条与规范原文（{canonical_section} · 地域:{region or '全国'} · 行业:{industry or '通用'}）"]
    used_tokens = estimate_tokens(md_lines[0])
    source_hashes: List[str] = []

    for _, d in candidates:
        comm_short = (d["commentary_text"] or "")[:150]
        p_txt = f"PDF p.{d['page_start']}" if int(d.get("page_start") or 0) > 0 else "页码待核"
        tag = "官方强条" if d["is_mandatory_official"] else (d["modality"] or "规范条文")
        block_md = (
            f"\n- **[{d['standard_code']}#{d['clause_no']}]** ({tag} · {p_txt} · 优先级{d['precedence_rank']})\n"
            f"  原文：{d['body_text'][:450]}"
        )
        if comm_short:
            block_md += f"\n  条文说明：{comm_short}"
        btok = estimate_tokens(block_md)
        if used_tokens + btok > token_budget:
            if selected:
                break
            # Truncate first item if single clause exceeds budget
            block_md = block_md[: max(200, int((token_budget - used_tokens) * 1.1))]
            btok = estimate_tokens(block_md)
        md_lines.append(block_md)
        used_tokens += btok
        source_hashes.append(d["source_hash"])
        selected.append(_attach_kus_to_clause(conn, d))
        if len(selected) >= 24:
            break

    return {
        "ok": True,
        "canonical_section": canonical_section,
        "project_ctx": project_ctx,
        "specialties": specialties,
        "clause_count": len(selected),
        "clause_ids": [c["id"] for c in selected],
        "source_hashes": source_hashes,
        "token_estimate": used_tokens,
        "token_budget": token_budget,
        "clauses": selected,
        "markdown_block": "\n".join(md_lines),
    }


def list_mandatory_official(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    q = str(body.get("q") or "").strip()
    status = str(body.get("status") or "").strip()
    industry = str(body.get("industry") or "").strip()
    where = ["1=1"]
    params: List[Any] = []
    if q:
        where.append("(standard_code LIKE ? OR clause_no LIKE ? OR note LIKE ? OR superseded_by LIKE ?)")
        p = f"%{q}%"
        params.extend([p, p, p, p])
    if status:
        where.append("status=?")
        params.append(status)
    if industry:
        where.append("industry LIKE ?")
        params.append(f"%{industry}%")
    rows = conn.execute(
        f"SELECT * FROM mandatory_official WHERE {' AND '.join(where)} ORDER BY standard_code_norm ASC, clause_no ASC",
        params,
    ).fetchall()
    return {"ok": True, "total": len(rows), "items": [dict(r) for r in rows]}


def save_mandatory_official(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "admin") -> Dict[str, Any]:
    std_code = str(body.get("standard_code") or "").strip()
    clause_no = str(body.get("clause_no") or "").strip()
    status = str(body.get("status") or "mandatory").strip()
    if not std_code or not clause_no:
        raise ValueError("standard_code 与 clause_no 不能为空")
    if status not in ("mandatory", "superseded", "amended", "not_mandatory"):
        raise ValueError("status 仅允许 mandatory|superseded|amended|not_mandatory")
    cnorm = normalize_std_code(std_code)
    now = utc_now()
    row_id = str(body.get("id") or "").strip() or f"mo-{hashlib.sha1(f'{cnorm}#{clause_no}'.encode('utf-8')).hexdigest()[:12]}"
    conn.execute(
        """
        INSERT INTO mandatory_official (
            id, standard_code, standard_code_norm, clause_no, status,
            superseded_by, specialty, industry, note, updated_by, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(standard_code_norm, clause_no) DO UPDATE SET
            standard_code=excluded.standard_code,
            status=excluded.status,
            superseded_by=excluded.superseded_by,
            specialty=excluded.specialty,
            industry=excluded.industry,
            note=excluded.note,
            updated_by=excluded.updated_by,
            updated_at=excluded.updated_at
        """,
        (
            row_id,
            std_code,
            cnorm,
            clause_no,
            status,
            str(body.get("superseded_by") or "").strip(),
            str(body.get("specialty") or "").strip(),
            str(body.get("industry") or "").strip(),
            str(body.get("note") or "").strip(),
            actor,
            now,
        ),
    )
    # Incrementally refresh any matching standard's indexed clauses
    cbase = re.sub(r"-\d{4}$", "", cnorm)
    matched_docs = conn.execute(
        "SELECT id FROM standards WHERE code_norm=? OR code_norm LIKE ?",
        (cnorm, f"{cbase}%"),
    ).fetchall()
    conn.commit()
    for (did,) in matched_docs:
        rebuild_standard_clauses(conn, doc_id=did)
    saved = conn.execute(
        "SELECT * FROM mandatory_official WHERE standard_code_norm=? AND clause_no=?",
        (cnorm, clause_no),
    ).fetchone()
    return {"ok": True, "item": dict(saved) if saved else {}}


def delete_mandatory_official(conn: sqlite3.Connection, item_id: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM mandatory_official WHERE id=?", (item_id,)).fetchone()
    if not row:
        raise ValueError("官方强条记录不存在")
    cnorm = row["standard_code_norm"]
    conn.execute("DELETE FROM mandatory_official WHERE id=?", (item_id,))
    conn.commit()
    cbase = re.sub(r"-\d{4}$", "", cnorm)
    for (did,) in conn.execute("SELECT id FROM standards WHERE code_norm=? OR code_norm LIKE ?", (cnorm, f"{cbase}%")).fetchall():
        rebuild_standard_clauses(conn, doc_id=did)
    return {"ok": True, "deleted_id": item_id}


def log_llm_usage(
    conn: sqlite3.Connection,
    *,
    project_id: str = "",
    module: str = "",
    stage: str = "",
    model_ref: str = "",
    model_id: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    latency_ms: int = 0,
    ok: bool = True,
    error_msg: str = "",
) -> str:
    lid = f"llm-{uuid.uuid4().hex[:12]}"
    tot = int(prompt_tokens or 0) + int(completion_tokens or 0)
    conn.execute(
        """
        INSERT INTO llm_usage_logs (
            id, project_id, module, stage, model_ref, model_id,
            prompt_tokens, completion_tokens, total_tokens, latency_ms, ok, error_msg, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lid,
            project_id,
            module,
            stage,
            model_ref,
            model_id,
            int(prompt_tokens or 0),
            int(completion_tokens or 0),
            tot,
            int(latency_ms or 0),
            1 if ok else 0,
            str(error_msg or "")[:500],
            utc_now(),
        ),
    )
    conn.commit()
    return lid


def get_llm_usage_summary(conn: sqlite3.Connection, project_id: str = "") -> Dict[str, Any]:
    where = "WHERE project_id=?" if project_id else ""
    params = (project_id,) if project_id else ()
    rows = conn.execute(
        f"""
        SELECT model_id, model_ref,
               COUNT(*) as calls,
               SUM(prompt_tokens) as prompt_tokens,
               SUM(completion_tokens) as completion_tokens,
               SUM(total_tokens) as total_tokens,
               SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) as ok_calls
        FROM llm_usage_logs {where}
        GROUP BY model_id, model_ref
        ORDER BY total_tokens DESC
        """,
        params,
    ).fetchall()
    by_model = [dict(r) for r in rows]
    grand_total = sum(int(r.get("total_tokens") or 0) for r in by_model)
    pro_total = sum(int(r.get("total_tokens") or 0) for r in by_model if "v4-pro" in str(r.get("model_id") or "").lower() or "pro" == str(r.get("model_ref") or "").lower())
    ext_total = sum(int(r.get("total_tokens") or 0) for r in by_model if "deepseek" in str(r.get("model_id") or "").lower())
    return {
        "ok": True,
        "project_id": project_id,
        "grand_total_tokens": grand_total,
        "external_deepseek_tokens": ext_total,
        "deepseek_v4_pro_tokens": pro_total,
        "by_model": by_model,
    }
