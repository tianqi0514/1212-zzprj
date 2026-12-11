"""
Deterministic Hard Verifier for Knowledge Units (Section 9).

Enforces:
1. Quote grounding: normalized substring OR SequenceMatcher best sliding window >= 0.90 -> else `failed`
2. Numeric grounding: every numeric payload value appears in quote or anchor block/table (with unit/CN/ratio conversion) -> else `failed`
3. Unit & operator canonical check -> else `partial`
4. Variable valid_range sanity -> else `partial`
5. Formula AST safety + 3 positive test evaluations -> invalid -> `failed`, unknown var -> `partial`
6. Quota table integrity (dims x measures, no duplicate cells, cell values grounded, dual-pass check)
7. Within-doc conflict detection (same var + same condition + different value -> both `partial` + conflict_ids)
"""
from __future__ import annotations

import difflib
import json
import math
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from knowledge_schema import (
    CANONICAL_UNITS,
    OP_CANONICAL,
    STRENGTH_CANONICAL,
    UNIT_CONVERSION_GROUPS,
    cn_num_to_arabic,
    eval_formula_safe,
    is_valid_canonical_unit,
    normalize_fullwidth,
    normalize_op,
    normalize_strength,
    normalize_unit,
    parse_and_validate_formula,
    parse_numeric_value,
    sanitize_formula_expr,
)


def _norm_for_match(text: str) -> str:
    """Normalize text for deterministic quote grounding (full/half-width, whitespace, punctuation)."""
    s = normalize_fullwidth(str(text or "")).lower()
    # Unify common punctuation & symbol variants
    s = s.replace("㎡", "m2").replace("m²", "m2").replace("平方米", "m2")
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    s = s.replace("（", "(").replace("）", ")").replace("：", ":").replace("；", ";").replace("，", ",").replace("。", ".")
    s = re.sub(r"[\s\r\n\t|]+", "", s)
    return s


def best_quote_match_ratio(quote: str, source_text: str) -> float:
    """Return 1.0 if normalized quote is a substring of source_text, else best sliding-window SequenceMatcher ratio."""
    nq = _norm_for_match(quote)
    ns = _norm_for_match(source_text)
    if not nq or not ns:
        return 0.0
    if nq in ns:
        return 1.0
    # Split quote on ellipsis if LLM elided middle with "..." / "……"
    parts = [p for p in re.split(r"\.{3,}|…+", nq) if len(p) >= 4]
    if len(parts) >= 2 and all(p in ns for p in parts):
        return 0.96

    qlen = len(nq)
    if len(ns) <= qlen + 20:
        return difflib.SequenceMatcher(None, nq, ns).ratio()

    # Fast anchor-guided sliding window search
    best = 0.0
    step = max(1, min(8, qlen // 6))
    win_min = max(1, int(qlen * 0.85))
    win_max = int(qlen * 1.15) + 4
    # Candidate start positions using SequenceMatcher matching blocks
    sm = difflib.SequenceMatcher(None, nq, ns, autojunk=False)
    cand_starts: Set[int] = set()
    for blk in sm.get_matching_blocks():
        if blk.size >= max(3, min(8, qlen // 5)):
            est_start = max(0, blk.b - blk.a - 4)
            cand_starts.add(est_start)
    if not cand_starts:
        for pos in range(0, max(1, len(ns) - qlen + 1), step):
            cand_starts.add(pos)

    for st in cand_starts:
        sub = ns[st : st + win_max]
        r = difflib.SequenceMatcher(None, nq, sub, autojunk=False).ratio()
        if r > best:
            best = r
            if best >= 0.95:
                return best
        if len(sub) > qlen:
            r2 = difflib.SequenceMatcher(None, nq, ns[st : st + qlen], autojunk=False).ratio()
            if r2 > best:
                best = r2
    return round(best, 4)


def extract_numbers_from_text(text: str) -> Set[float]:
    """Extract all numeric values (arabic, comma-formatted, ratios 1:8 / 1/4, Chinese numerals) from text."""
    s = normalize_fullwidth(str(text or ""))
    # Collapse OCR/typesetting spaces around decimal points (e.g. "1. 36" -> "1.36")
    s = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", s)
    nums: Set[float] = set()
    # Arabic numbers (with optional commas)
    for m in re.finditer(r"(?<![A-Za-z0-9_])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)", s):
        try:
            nums.add(float(m.group(1).replace(",", "")))
        except ValueError:
            pass
    # Ratios like 1:8, 1/4, 1:12
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)", s):
        try:
            a, b = float(m.group(1)), float(m.group(2))
            if b != 0:
                nums.add(round(a / b, 6))
                nums.add(round(a / b * 100.0, 4))
        except ValueError:
            pass
    # Simple Chinese numerals near measure words (四层, 五层, 二十个工作日, 一年, 两天, 十二班)
    for m in re.finditer(r"([零〇一二两三四五六七八九十百千]{1,6})(?=[层个日天年月班座人床条级股米])", s):
        cn = cn_num_to_arabic(m.group(1))
        if cn is not None:
            nums.add(cn)
    return nums


def _number_grounded(val: float, unit: str, source_nums: Set[float]) -> bool:
    """Check if numeric `val` (with optional `unit`) matches any number in `source_nums` (incl. unit conversions)."""
    if not math.isfinite(val):
        return False
    # Direct match (tolerant of rounding like 1/12 = 0.0833)
    for sn in source_nums:
        if math.isclose(val, sn, rel_tol=0.015, abs_tol=1e-4):
            return True
    # Unit conversion checks: e.g. source says 150mm, payload says 0.15m; source says 2.4公顷, payload says 24000m²
    u_norm = normalize_unit(unit)
    factors = [10.0, 100.0, 1000.0, 10000.0, 0.1, 0.01, 0.001, 0.0001]
    if u_norm in UNIT_CONVERSION_GROUPS:
        fam, base_f = UNIT_CONVERSION_GROUPS[u_norm]
        for other_u, (ofam, obase_f) in UNIT_CONVERSION_GROUPS.items():
            if ofam == fam and obase_f != 0:
                conv = val * base_f / obase_f
                for sn in source_nums:
                    if math.isclose(conv, sn, rel_tol=0.015, abs_tol=1e-4):
                        return True
    # Also allow percentage/ratio 100x or 1000x (e.g. 4.2% vs 0.042, 1/4 vs 25%)
    for f in (100.0, 0.01, 1000.0, 0.001, 10000.0, 0.0001):
        cand = val * f
        for sn in source_nums:
            if math.isclose(cand, sn, rel_tol=0.015, abs_tol=1e-4):
                return True
    return False


def _collect_anchor_text(ku: Dict[str, Any], blocks_by_id: Dict[str, Dict[str, Any]], doc_text_by_page: Dict[int, str]) -> str:
    """Collect the source text corresponding to the KU's evidence anchors / pages."""
    parts: List[str] = []
    seen_ids: Set[str] = set()
    seen_pages: Set[int] = set()
    for ev in ku.get("evidence") or []:
        if not isinstance(ev, dict):
            continue
        anc = str(ev.get("anchor") or "").strip()
        if anc and anc in blocks_by_id and anc not in seen_ids:
            seen_ids.add(anc)
            b = blocks_by_id[anc]
            parts.append(str(b.get("text") or ""))
            if isinstance(b.get("table"), dict) and b["table"].get("raw_markdown"):
                parts.append(str(b["table"]["raw_markdown"]))
        pg = ev.get("page")
        if isinstance(pg, int) and pg > 0 and pg not in seen_pages:
            seen_pages.add(pg)
            if pg in doc_text_by_page:
                parts.append(doc_text_by_page[pg])
            # Also include immediately adjacent page in case a clause/table spans a page break
            if (pg + 1) in doc_text_by_page:
                parts.append(doc_text_by_page[pg + 1])
    if not parts and blocks_by_id:
        # Fallback: match against section prefix if anchor is canonical section (e.g. sec.03)
        for ev in ku.get("evidence") or []:
            anc = str(ev.get("anchor") or "").strip()
            if anc:
                for bid, b in blocks_by_id.items():
                    if bid.startswith(anc) or str(b.get("canonical_section") or "") == anc:
                        parts.append(str(b.get("text") or ""))
    return "\n".join(parts)


def verify_knowledge_unit(
    ku: Dict[str, Any],
    blocks_by_id: Dict[str, Dict[str, Any]],
    doc_text_by_page: Dict[int, str],
    variables_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    dual_pass_flag: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run all deterministic verification rules on a single Knowledge Unit (mutating a shallow copy).
    Sets `verify_status` in {'verified', 'partial', 'failed'} and `verify_notes`.
    """
    out = dict(ku)
    notes: List[str] = list(out.get("verify_notes") or [])
    hard_fail = False
    needs_review = False

    utype = str(out.get("unit_type") or "")
    payload = out.get("payload") if isinstance(out.get("payload"), dict) else {}
    evidence = out.get("evidence") if isinstance(out.get("evidence"), list) else []

    anchor_text = _collect_anchor_text(out, blocks_by_id, doc_text_by_page)

    # 1. Quote grounding check (MANDATORY for all units!)
    quotes = [str(ev.get("quote") or "").strip() for ev in evidence if isinstance(ev, dict) and str(ev.get("quote") or "").strip()]
    if not quotes:
        hard_fail = True
        notes.append("缺少原文引句 evidence.quote")
    elif not anchor_text.strip():
        hard_fail = True
        notes.append("找不到对应锚点原文块")
    else:
        best_r = max(best_quote_match_ratio(q, anchor_text) for q in quotes)
        if best_r < 0.90:
            hard_fail = True
            notes.append(f"引句未命中原文（最佳匹配度 {best_r:.2f} < 0.90）")

    # 2. Numeric grounding & type-specific checks
    quote_and_anchor = "\n".join(quotes) + "\n" + anchor_text
    quote_nums = extract_numbers_from_text("\n".join(quotes))
    anchor_nums = extract_numbers_from_text(quote_and_anchor)

    if utype == "constraint":
        op = normalize_op(str(payload.get("op") or ""))
        strength = normalize_strength(str(payload.get("strength") or ""))
        unit = normalize_unit(str(payload.get("unit") or ""))
        payload["op"] = op
        payload["strength"] = strength
        payload["unit"] = unit

        if op not in OP_CANONICAL:
            needs_review = True
            notes.append(f"比较符不在规范表内: {op!r}")
        if strength not in STRENGTH_CANONICAL:
            needs_review = True
            notes.append(f"强度标签不在规范表内: {strength!r}")
        if unit and not is_valid_canonical_unit(unit):
            needs_review = True
            notes.append(f"单位不在规范表内: {unit!r}")

        val = parse_numeric_value(payload.get("value"))
        vmax = parse_numeric_value(payload.get("value_max"))
        if payload.get("value") is not None:
            if val is None:
                hard_fail = True
                notes.append(f"约束值非合法数字: {payload.get('value')!r}")
            else:
                payload["value"] = val
                if not _number_grounded(val, unit, anchor_nums):
                    hard_fail = True
                    notes.append(f"约束数值 {val} 未在引句或锚点原文中落地")
        if payload.get("value_max") is not None:
            if vmax is None:
                hard_fail = True
                notes.append(f"约束上限非合法数字: {payload.get('value_max')!r}")
            else:
                payload["value_max"] = vmax
                if not _number_grounded(vmax, unit, anchor_nums):
                    hard_fail = True
                    notes.append(f"约束上限数值 {vmax} 未在引句或锚点原文中落地")
        # Variable valid_range sanity
        var_id = str(payload.get("var") or "")
        if variables_by_id and var_id in variables_by_id and val is not None:
            vmeta = variables_by_id[var_id]
            vr = vmeta.get("valid_range")
            if isinstance(vr, list) and len(vr) == 2 and normalize_unit(vmeta.get("unit") or "") == unit:
                if val < float(vr[0]) or val > float(vr[1]):
                    needs_review = True
                    notes.append(f"数值 {val}{unit} 超出变量 {var_id} 合理区间 {vr}")

    elif utype == "process_rule":
        dval = parse_numeric_value(payload.get("deadline_value"))
        dunit = normalize_unit(str(payload.get("deadline_unit") or ""))
        payload["deadline_unit"] = dunit
        if dval is not None:
            payload["deadline_value"] = dval
            if not _number_grounded(dval, dunit, anchor_nums):
                hard_fail = True
                notes.append(f"时限数值 {dval} 未在原文中落地")
        ext = parse_numeric_value(payload.get("extendable_to"))
        if payload.get("extendable_to") is not None and ext is not None:
            payload["extendable_to"] = ext
            if not _number_grounded(ext, dunit, anchor_nums):
                hard_fail = True
                notes.append(f"延长时限 {ext} 未在原文中落地")
        if dunit and dunit not in CANONICAL_UNITS:
            needs_review = True
            notes.append(f"时限单位未归一: {dunit!r}")

    elif utype == "quota_table":
        dims = payload.get("dims") or []
        measures = payload.get("measures") or []
        cells = payload.get("cells") or []
        if not dims or not measures or not cells:
            hard_fail = True
            notes.append("定额表缺少 dims / measures / cells")
        else:
            seen_keys: Set[str] = set()
            dup_count = 0
            ungrounded_cells: List[Any] = []
            for m in measures:
                if isinstance(m, dict) and "unit" in m:
                    m["unit"] = normalize_unit(str(m.get("unit") or ""))
            for cell in cells:
                if not isinstance(cell, dict):
                    continue
                ckey = json.dumps({"d": cell.get("dims") or {}, "m": cell.get("measure") or ""}, sort_keys=True, ensure_ascii=False)
                if ckey in seen_keys:
                    dup_count += 1
                seen_keys.add(ckey)
                cval = parse_numeric_value(cell.get("value"))
                if cval is not None:
                    cell["value"] = cval
                    if not _number_grounded(cval, "", anchor_nums):
                        ungrounded_cells.append(cval)
            if dup_count > 0:
                needs_review = True
                notes.append(f"定额表存在 {dup_count} 个重复单元格键")
            if ungrounded_cells:
                ratio = len(ungrounded_cells) / max(len(cells), 1)
                if ratio > 0.10 or len(ungrounded_cells) >= 5:
                    hard_fail = True
                    notes.append(f"定额表 {len(ungrounded_cells)} 个单元格数值未在锚点表格中落地（如 {ungrounded_cells[:5]}）")
                else:
                    needs_review = True
                    notes.append(f"定额表有 {len(ungrounded_cells)} 个单元格数值需人工核对（如 {ungrounded_cells[:5]}）")

    elif utype == "formula":
        raw_expr = str(payload.get("expr") or "")
        expr = sanitize_formula_expr(raw_expr)
        if expr:
            payload["expr"] = expr
        ovar = str(payload.get("output_var") or "").strip()
        ok_ast, ref_vars, err_ast = parse_and_validate_formula(expr)
        if not ok_ast:
            hard_fail = True
            notes.append(f"公式校验失败: {err_ast}")
        elif not ref_vars:
            hard_fail = True
            notes.append("公式缺少自变量输入（仅为常量赋值）")
        elif ovar and ovar in ref_vars:
            hard_fail = True
            notes.append(f"公式存在自引用循环（output_var={ovar} 出现在表达式右侧）")
        else:
            # Test evaluate with 3 deterministic positive vectors
            rng = random.Random(42)
            for t_i in range(3):
                env = {v: round(rng.uniform(1.5, 100.0), 2) for v in ref_vars}
                try:
                    _ = eval_formula_safe(expr, env)
                except Exception as e:
                    hard_fail = True
                    notes.append(f"公式试算失败: {e}")
                    break
            if variables_by_id:
                missing_v = [v for v in ref_vars if v not in variables_by_id]
                if missing_v:
                    needs_review = True
                    notes.append(f"公式引用了未入字典变量: {', '.join(sorted(missing_v))}")

    elif utype == "project_fact":
        unit = normalize_unit(str(payload.get("unit") or ""))
        payload["unit"] = unit
        val = parse_numeric_value(payload.get("value"))
        if payload.get("value") is not None and val is not None:
            payload["value"] = val
            if not _number_grounded(val, unit, anchor_nums):
                hard_fail = True
                notes.append(f"项目事实数值 {val} 未在原文中落地")
        var_id = str(payload.get("var") or "")
        if variables_by_id and var_id in variables_by_id and val is not None:
            vmeta = variables_by_id[var_id]
            v_unit = normalize_unit(vmeta.get("unit") or "")
            # Unit compatibility check against dictionary canonical unit
            if unit and v_unit and unit != v_unit:
                same_fam = (
                    unit in UNIT_CONVERSION_GROUPS
                    and v_unit in UNIT_CONVERSION_GROUPS
                    and UNIT_CONVERSION_GROUPS[unit][0] == UNIT_CONVERSION_GROUPS[v_unit][0]
                )
                count_compat = {"个", "辆", "座", "人", "名", "位", "处", "台", "套"}
                if not same_fam and not (unit in count_compat and v_unit in count_compat):
                    hard_fail = True
                    notes.append(f"事实单位 {unit!r} 与变量 {var_id} 规范单位 {v_unit!r} 不兼容")
            vr = vmeta.get("valid_range")
            if isinstance(vr, list) and len(vr) == 2 and (not v_unit or not unit or v_unit == unit):
                lo, hi = float(vr[0]), float(vr[1])
                if (hi > 0 and val > hi * 3.0) or (lo > 0 and val < lo * 0.2):
                    hard_fail = True
                    notes.append(f"事实数值 {val}{unit} 严重偏离变量 {var_id} 合理区间 {vr}，疑似错配变量")
                elif val < lo or val > hi:
                    needs_review = True
                    notes.append(f"事实数值 {val}{unit} 超出变量 {var_id} 合理区间 {vr}")

    elif utype == "supersession":
        if not (payload.get("from_code") or payload.get("from_name")):
            hard_fail = True
            notes.append("废止关系缺少被替代标准编号或名称")

    if dual_pass_flag:
        needs_review = True
        notes.append(dual_pass_flag)

    out["payload"] = payload
    out["verify_notes"] = list(dict.fromkeys(notes))
    if hard_fail:
        out["verify_status"] = "failed"
    elif needs_review:
        out["verify_status"] = "partial"
    else:
        out["verify_status"] = "verified"
    return out


def _condition_signature(cond: Any) -> str:
    if not isinstance(cond, dict):
        return ""
    scale = cond.get("scale")
    norm_scale = scale if isinstance(scale, dict) else {}
    norm = {
        "region": sorted(str(x) for x in (cond.get("region") or []) if x),
        "industry": sorted(str(x) for x in (cond.get("industry") or []) if x),
        "stage": sorted(str(x) for x in (cond.get("stage") or []) if x),
        "build_type": sorted(str(x) for x in (cond.get("build_type") or []) if x),
        "scale": norm_scale,
        "text": _norm_for_match(str(cond.get("text") or "")),
    }
    return json.dumps(norm, sort_keys=True, ensure_ascii=False)


_CONFLICT_SCOPE_TOKENS: Tuple[str, ...] = (
    "儿童", "成人", "轮椅", "上层", "下层", "单层", "双层",
    "小学", "初中", "高中", "幼儿园", "完中", "九年一贯", "全寄宿", "非寄宿", "寄宿",
    "单台", "总装机", "总容量", "合计", "总计", "单栋", "单体", "教学楼", "宿舍楼",
    "现状", "规划", "近期", "远期", "新建", "改建", "扩建", "既有", "原有",
    "室内", "室外", "地上", "地下", "最小", "最大", "下限", "上限", "一级", "二级", "三级",
    "省部级", "市级", "县级", "乡级", "甲级", "乙级", "丙级",
)


def _extract_scope_qualifiers(text: str) -> str:
    s = str(text or "")
    hits = [t for t in _CONFLICT_SCOPE_TOKENS if t in s]
    return "|".join(hits)


def detect_within_doc_conflicts(units: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Detect conflicts within a single document: same `unit_type` (constraint / project_fact),
    same `var`, same normalized condition & subject scope, but conflicting numeric values / operators.
    Marks both conflicting units `partial` and populates `conflict_ids`.
    """
    buckets: Dict[Tuple[str, str, str], List[int]] = {}
    for idx, u in enumerate(units):
        if u.get("verify_status") == "failed":
            continue
        ut = u.get("unit_type")
        if ut not in ("constraint", "project_fact"):
            continue
        pl = u.get("payload") or {}
        var = str(pl.get("var") or "").strip()
        if not var:
            continue
        cond_d = u.get("condition") if isinstance(u.get("condition"), dict) else {}
        csig = _condition_signature(cond_d)
        # Disambiguate distinct subject/scope qualifiers (e.g. 成人 vs 儿童扶手, 初中 vs 高中, 单台 vs 总容量)
        title_s = str(u.get("title") or "")
        basis_s = str(pl.get("basis") or "")
        quote_s = str(((u.get("evidence") or [{}])[0]).get("quote") or "")
        scope_q = _extract_scope_qualifiers(f"{title_s} {basis_s} {cond_d.get('text') or ''}")
        if scope_q:
            csig = csig + "|sc:" + scope_q
        if ut == "constraint":
            if not cond_d.get("text") and not cond_d.get("scale"):
                csig = csig + "|t:" + _norm_for_match(title_s)
            elif not scope_q:
                # Different specific sub-components (e.g. 淋浴座椅宽度 vs 坐便器宽度) with distinct titles shouldn't collide
                csig = csig + "|t:" + _norm_for_match(title_s)[:18]
        elif ut == "project_fact":
            # Different bases / roles (e.g. standard value vs derived vs single-building subtotal) are distinct facts
            role_s = str(pl.get("role") or "")
            csig = csig + f"|r:{role_s}|b:{_norm_for_match(basis_s)[:18]}"
            if not scope_q and any(k in quote_s for k in ("单台", "每台", "现状", "原有")):
                csig = csig + "|q:" + _extract_scope_qualifiers(quote_s)
        buckets.setdefault((ut, var, csig), []).append(idx)

    for (ut, var, _), idxs in buckets.items():
        if len(idxs) < 2:
            continue
        # Compare pairwise values
        for a_i in range(len(idxs)):
            for b_i in range(a_i + 1, len(idxs)):
                ua = units[idxs[a_i]]
                ub = units[idxs[b_i]]
                pa, pb = ua.get("payload") or {}, ub.get("payload") or {}
                va, vb = parse_numeric_value(pa.get("value")), parse_numeric_value(pb.get("value"))
                opa, opb = str(pa.get("op") or "="), str(pb.get("op") or "=")
                if va is None or vb is None:
                    continue
                if opa == opb and not math.isclose(va, vb, rel_tol=0.015, abs_tol=1e-4):
                    for x, other in ((ua, ub), (ub, ua)):
                        cids = list(x.get("conflict_ids") or [])
                        oid = str(other.get("id") or "")
                        if oid and oid not in cids:
                            cids.append(oid)
                        x["conflict_ids"] = cids
                        if x.get("verify_status") == "verified":
                            x["verify_status"] = "partial"
                        notes = list(x.get("verify_notes") or [])
                        msg = f"同文档同变量({var})同条件下取值冲突: {va} vs {vb}"
                        if msg not in notes:
                            notes.append(msg)
                        x["verify_notes"] = notes
    return units
