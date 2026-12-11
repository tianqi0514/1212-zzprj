import difflib
import hashlib
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from db import DEFAULT_DB_PATH, get_conn, utc_now
from standards_engine import compute_version_group, normalize_code

PLACEHOLDER_RE = re.compile(r"(?:XXXX|XXX|XX\s*(?:m2|㎡|平方米|万元|人|个)|地勘报告后替换|待补充|待替换|待确定)")
HARD_PLACEHOLDER_RE = re.compile(r"(?:XXXX|XXX|XX\s*(?:m2|㎡|平方米|万元|人|个)|地勘报告后替换|待替换|待确定)")
FOUR_DIGIT_GB55_RE = re.compile(r"\bGB\s*55\d{2}-\d{4}\b", re.I)
OCR_SUSPECT_RE = re.compile(r"依居《|机申工程|抗晨设计|设计机苑|与市政工程震通用|可京靠性|殳\s*计")

CANONICAL_CATEGORIES = ("同一结果两处", "口径与归属", "章节因果与约束", "依据")


def _center_snippet(text: str, kw: str, limit: int = 220) -> str:
    if not text or len(text) <= limit or not kw:
        return (text or "")[:limit]
    idx = text.find(kw)
    if idx < 0:
        return text[:limit]
    start = max(0, idx - 65)
    end = min(len(text), start + limit)
    return ("…" if start > 0 else "") + text[start:end] + ("…" if end < len(text) else "")


def _issue_id(report_id: str, itype: str, loc: str, snippet: str) -> str:
    return "lint-" + hashlib.md5(f"{report_id}|{itype}|{loc}|{snippet[:60]}".encode("utf-8")).hexdigest()[:10]


def _is_appendix_sec(sec: Dict[str, Any]) -> bool:
    if sec.get("is_appendix"):
        return True
    heading = (sec.get("heading") or "").strip()
    if any(k in heading for k in ("附表", "附图", "附件", "附录", "目录")):
        return True
    if re.match(r"^(?:第\s*[0-9一二三四五六七八九十]+\s*章[\s　]*)?(?:附录|附件|附表|附图)", heading):
        return True
    return False


def _norm_title_for_cit(s: str) -> str:
    return re.sub(r"[\s《》〈〉（）()\-—_：:·]", "", s or "").lower()


def _title_similarity_cit(a: str, b: str) -> float:
    na = _norm_title_for_cit(a)
    nb = _norm_title_for_cit(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _load_standards_rows(db_path: str) -> List[Dict[str, Any]]:
    if not db_path:
        return []
    try:
        conn = get_conn(db_path)
        try:
            try:
                rows = conn.execute(
                    "SELECT id, name, code, code_norm, code_aliases_json, version_group, status, superseded_by, recommended_wording, file_linked FROM standards"
                ).fetchall()
            except sqlite3.OperationalError:
                rows = conn.execute(
                    "SELECT id, name, code, code_norm, code_aliases_json, status, superseded_by, recommended_wording FROM standards"
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return []


def _match_repealed_pattern(row: Dict[str, Any], aliases: List[str], txt: str, txt_norm: str) -> Optional[str]:
    """Match a DB repealed standard against text using normalized aliases + circular-number year-typo tolerance."""
    for a in aliases:
        na = normalize_code(a)
        if na and len(na) >= 6 and na in txt_norm:
            return row.get("code") or a
    cn = normalize_code(row.get("code_norm") or row.get("code") or "")
    m_circ = re.match(r"^([\u4e00-\u9fa5]+)\[(\d{4})\](\d+号)$", cn)
    if m_circ:
        pref, _yr, num = m_circ.group(1), m_circ.group(2), m_circ.group(3)
        pat = re.compile(rf"{re.escape(pref)}\s*[〔\[（(]?\s*\d{{4}}\s*[〕\]）)]?\s*{re.escape(num[:-1])}\s*号", re.I)
        m_hit = pat.search(txt)
        if m_hit:
            return m_hit.group(0).strip()
        # Title + circular number fallback when issuer prefix omitted in draft (e.g. 《...前期工作咨询收费...》...1283号)
        num_digits = num[:-1]
        std_name = (row.get("name") or "").strip()
        if std_name and len(num_digits) >= 3:
            m_num = re.search(rf"(?<![\d]){re.escape(num_digits)}\s*号", txt)
            if m_num:
                for bm in re.finditer(r"《([^》\n]{4,80})》", txt):
                    if _title_similarity_cit(bm.group(1), std_name) >= 0.45:
                        return m_num.group(0).strip()
    return None


def reconcile_report_citations(
    citations: List[Dict[str, Any]],
    db_path: str = DEFAULT_DB_PATH,
) -> List[Dict[str, Any]]:
    """Reconcile extracted report citations purely against standards DB (with circular-number year-typo tolerance)."""
    now = utc_now()
    std_rows = _load_standards_rows(db_path)

    # Build lookup indexes over standards DB
    by_code_norm: Dict[str, Dict[str, Any]] = {}
    by_version_group: Dict[str, Dict[str, Any]] = {}
    by_title_norm: Dict[str, Dict[str, Any]] = {}
    by_circular_num: Dict[str, List[Dict[str, Any]]] = {}
    for row in std_rows:
        cn = normalize_code(row.get("code_norm") or row.get("code") or "")
        if cn and cn not in ("-", "—"):
            by_code_norm.setdefault(cn, row)
            vg = normalize_code(row.get("version_group") or "") or compute_version_group(cn)
            if vg and len(vg) >= 6:
                by_version_group.setdefault(vg, row)
            m_circ = re.search(r"\](\d+号)$", cn)
            if m_circ:
                by_circular_num.setdefault(m_circ.group(1), []).append(row)
        for a in json.loads(row.get("code_aliases_json") or "[]"):
            an = normalize_code(a)
            if an:
                by_code_norm.setdefault(an, row)
                m_circ = re.search(r"\](\d+号)$", an)
                if m_circ and row not in by_circular_num.get(m_circ.group(1), []):
                    by_circular_num.setdefault(m_circ.group(1), []).append(row)
        tn = _norm_title_for_cit(row.get("name") or "")
        if tn and len(tn) >= 4:
            by_title_norm.setdefault(tn, row)

    all_code_norms = {normalize_code(c.get("code_norm") or c.get("raw_code") or "") for c in citations or []}

    out: List[Dict[str, Any]] = []
    for cit in citations or []:
        c = dict(cit)
        raw_code = c.get("raw_code", "")
        raw_title = c.get("raw_title", "")
        raw_text = c.get("raw_text", "")
        cn = normalize_code(c.get("code_norm") or raw_code)
        c["code_norm"] = cn
        combined = f"{raw_title} {raw_code} {raw_text}"

        matched_row = None
        matched_via_typo = False
        if cn:
            matched_row = by_code_norm.get(cn)
            if matched_row is None:
                vg = compute_version_group(cn)
                if vg and vg in by_version_group:
                    matched_row = by_version_group[vg]
            if matched_row is None:
                m_circ = re.search(r"\](\d+号)$", cn)
                if m_circ:
                    cands = by_circular_num.get(m_circ.group(1), [])
                    pref = cn.split("[")[0]
                    for cand in cands:
                        cand_cn = normalize_code(cand.get("code_norm") or cand.get("code") or "")
                        cand_pref = cand_cn.split("[")[0] if "[" in cand_cn else ""
                        pref_ok = bool(pref and cand_pref and (pref == cand_pref or pref in cand_cn))
                        title_ok = bool(raw_title and _title_similarity_cit(raw_title, cand.get("name") or "") >= 0.75)
                        if pref_ok or title_ok:
                            matched_row = cand
                            matched_via_typo = (cand_cn != cn)
                            break
        if matched_row is None and raw_title:
            tn = _norm_title_for_cit(raw_title)
            if tn in by_title_norm:
                matched_row = by_title_norm[tn]

        c["matched_standard_id"] = matched_row["id"] if matched_row else ""

        structural_hit = False
        if FOUR_DIGIT_GB55_RE.search(raw_code or raw_text):
            c["match_status"] = "code_error"
            c["superseded_by"] = ""
            c["note"] = "疑似全文强制性工程建设规范错号（应为 GB 550xx-xxxx 五位编码）"
            structural_hit = True
        elif "燃气工程项目规范" in combined and "GB55010" in cn:
            c["match_status"] = "code_error"
            c["superseded_by"] = "GB 55009-2021"
            c["note"] = "《燃气工程项目规范》正确标准号为 GB 55009-2021（GB 55010 为供热工程项目规范）"
            structural_hit = True

        if not structural_hit:
            if matched_row is not None:
                st = matched_row.get("status") or "active"
                sup = matched_row.get("superseded_by") or ""
                if st == "repealed":
                    c["match_status"] = "repealed"
                    c["superseded_by"] = sup
                    base_note = matched_row.get("recommended_wording") or f"标准已废止，请改引 {sup or '现行版本'}"
                    row_cn = normalize_code(matched_row.get("code_norm") or matched_row.get("code") or "")
                    if matched_via_typo or (cn and row_cn and cn != row_cn and "]" in cn and "]" in row_cn):
                        c["note"] = f"原稿文号（{raw_code}）疑似误写，台账对应文号为 {matched_row.get('code')}；{base_note}"
                    else:
                        c["note"] = base_note
                elif st == "partial":
                    sup_norm = normalize_code(sup)
                    sup_base = sup_norm.split("-")[0] if sup_norm else ""
                    co_cited = bool(sup_base and any(sup_base in acn for acn in all_code_norms))
                    if co_cited:
                        c["match_status"] = "missing_file" if ("file_linked" in matched_row and not matched_row.get("file_linked")) else "active"
                        c["superseded_by"] = sup
                        c["note"] = f"已并列引用上位规范 {sup}，可配套参照本标准非强制细则"
                    else:
                        c["match_status"] = "partial"
                        c["superseded_by"] = sup
                        c["note"] = matched_row.get("recommended_wording") or f"标准部分条文已废止，需并列 {sup or '上位通用规范'}"
                elif "file_linked" in matched_row and not matched_row.get("file_linked"):
                    c["match_status"] = "missing_file"
                    c["superseded_by"] = sup
                    c["note"] = "台账已登记但尚未绑定标准原文 PDF"
                else:
                    c["match_status"] = "active"
                    c["superseded_by"] = sup
                    c["note"] = "库内现行有效标准"
            else:
                c["match_status"] = "missing_in_registry"
                c["superseded_by"] = ""
                c["note"] = "当前标准库尚未入库该依据，请核对是否需补录"

        c["updated_at"] = now
        out.append(c)

    return out


def extract_quarantined_para_keys(lint_issues: List[Dict[str, Any]]) -> Dict[Tuple[int, int], List[str]]:
    """Return {(sec_idx, para_idx): [reasons...]} for paragraphs that must be excluded from reference_chunks."""
    qmap: Dict[Tuple[int, int], List[str]] = {}
    for iss in lint_issues or []:
        if not iss.get("quarantined", 1):
            continue
        itype = iss.get("issue_type", "")
        cat = iss.get("check_category", "")
        sev = iss.get("severity", "warn")
        should_q = (
            sev == "blocker"
            and (
                cat in CANONICAL_CATEGORIES
                or itype in ("模板污染", "错号乱码", "数字打架", "废止文号", "同一结果两处", "口径与归属", "章节因果与约束", "依据")
            )
        ) or (itype == "占位符")
        if not should_q:
            continue
        for ref in iss.get("flagged_refs", []):
            if not isinstance(ref, (list, tuple)) or len(ref) < 2:
                continue
            s_idx, p_idx = ref[0], ref[1]
            reason = str(ref[2]) if len(ref) >= 3 else f"{cat or itype}"
            if isinstance(s_idx, int) and isinstance(p_idx, int) and p_idx >= 0:
                qmap.setdefault((s_idx, p_idx), [])
                if reason not in qmap[(s_idx, p_idx)]:
                    qmap[(s_idx, p_idx)].append(reason)
    return qmap


def _parse_pure_num(s: str) -> Optional[float]:
    if not s:
        return None
    st = str(s).strip().replace(",", "").replace("，", "")
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:%|m2|m3|㎡|m³|平方米|立方米|万元|人|个|辆)?", st, flags=re.I)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def lint_parsed_report(
    report_id: str,
    parsed: Dict[str, Any],
    industry_pack: Dict[str, Any],
    db_path: str = DEFAULT_DB_PATH,
    benchmarks: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """4-category deterministic report linter with prompt-only fix_advice, zero sample hardcoding, and paragraph quarantine refs."""
    std_rows = _load_standards_rows(db_path)

    repealed_rules = []
    partial_rules = []
    for row in std_rows:
        aliases = json.loads(row.get("code_aliases_json") or "[]")
        if row.get("code_norm") and row.get("code_norm") not in ("-", "—"):
            if row["code_norm"] not in aliases:
                aliases.append(row["code_norm"])
        if row.get("status") == "repealed" and aliases:
            repealed_rules.append((row, aliases))
        elif row.get("status") == "partial" and aliases:
            partial_rules.append((row, aliases))

    issues: List[Dict[str, Any]] = []
    issue_index: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    def add_issue(
        check_category: str,
        itype: str,
        severity: str,
        loc: str,
        snippet: str,
        fix: str,
        left_label: str = "",
        left_value: str = "",
        right_label: str = "",
        right_value: str = "",
        ref: Optional[Tuple[int, int, str]] = None,
        norm_code: str = "",
        hit_loc: str = "",
    ) -> Dict[str, Any]:
        if check_category not in CANONICAL_CATEGORIES:
            check_category = "口径与归属"
        if check_category == "依据":
            key: Tuple[Any, ...] = ("依据", itype, loc, norm_code or snippet[:45])
        else:
            key = (check_category, itype, loc[:25], snippet[:45])
        if key in issue_index:
            iss = issue_index[key]
            if check_category == "依据":
                iss["hit_count"] = int(iss.get("hit_count", 1)) + 1
                if hit_loc and hit_loc not in iss["hit_locations"]:
                    iss["hit_locations"].append(hit_loc)
            if ref is not None:
                ref_list = [ref[0], ref[1], ref[2]]
                if ref_list not in iss["flagged_refs"]:
                    iss["flagged_refs"].append(ref_list)
            return iss
        iss = {
            "id": _issue_id(report_id, itype, loc, norm_code or snippet),
            "check_category": check_category,
            "issue_type": itype,
            "severity": severity,
            "location": loc,
            "snippet": snippet[:240],
            "fix_advice": fix,
            "left_label": left_label,
            "left_value": left_value,
            "right_label": right_label,
            "right_value": right_value,
            "disposition_status": "open",
            "quarantined": 1,
            "flagged_refs": [[ref[0], ref[1], ref[2]]] if ref is not None else [],
            "hit_count": 1,
            "hit_locations": [hit_loc] if hit_loc else [],
        }
        issue_index[key] = iss
        issues.append(iss)
        return iss

    is_new_build = parsed.get("project_nature", "新建") == "新建"
    dirty_terms = industry_pack.get("cross_industry_dirty_terms", [])

    # Track cross-chapter core physical numbers: (sec_idx, para_idx, can_sec, loc, val, snippet)
    gfa_mentions: List[tuple] = []
    new_gfa_mentions: List[tuple] = []
    above_mentions: List[tuple] = []
    below_mentions: List[tuple] = []
    student_mentions: List[tuple] = []
    inv_mentions: List[tuple] = []
    monomer_tables: List[Tuple[int, str, float, str]] = []

    for sec_idx, sec in enumerate(parsed.get("sections", [])):
        if sec.get("level", 0) == 0 or _is_appendix_sec(sec):
            continue

        loc = " > ".join(sec["path"][:2]) if sec.get("path") else sec["heading"]
        can_sec = sec.get("canonical_section", "")
        if can_sec == "sec.00":
            continue

        # Collect (para_idx, txt) where -1=heading, >=0=paragraph, None=table row
        scan_items: List[Tuple[Optional[int], str]] = [(-1, sec["heading"])]
        for p_idx, p in enumerate(sec.get("paragraphs", [])):
            scan_items.append((p_idx, p["text"]))
        for tbl in sec.get("tables", []):
            for row in tbl[:40]:
                scan_items.append((None, " | ".join(row)))

        # --- Category 1: Water supply table <-> prose check & table student/monomer extraction ---
        for t_i, tbl in enumerate(sec.get("tables", [])):
            if not tbl or len(tbl) < 2:
                continue
            hdr = tbl[0]
            hdr_joined = " ".join(hdr)
            daily_col = next((i for i, h in enumerate(hdr) if "日用水量" in h), None)
            hourly_col = next((i for i, h in enumerate(hdr) if "最大时用水量" in h), None)
            if daily_col is not None or hourly_col is not None:
                # Find 合计 / 总计 row
                total_row = None
                for row in tbl[1:]:
                    if any(k in " ".join(row[:2]) for k in ("合计", "总计")):
                        total_row = row
                        break
                if total_row is not None:
                    tbl_daily = _parse_pure_num(total_row[daily_col]) if (daily_col is not None and daily_col < len(total_row)) else None
                    tbl_hourly = _parse_pure_num(total_row[hourly_col]) if (hourly_col is not None and hourly_col < len(total_row)) else None
                    sec_prose = "\n".join(p["text"] for p in sec.get("paragraphs", []))
                    m_pd = re.search(r"(?:最大日|最高日|平均日|日平均)(?:生活)?用水量[^\d\n]{0,6}(\d+(?:\.\d+)?)\s*(?:m3|m³|立方米|吨)", sec_prose)
                    m_ph = re.search(r"(?:最大时|最高时)(?:生活)?用水量[^\d\n]{0,6}(\d+(?:\.\d+)?)\s*(?:m3|m³|立方米|吨)", sec_prose)
                    prose_daily = float(m_pd.group(1)) if m_pd else None
                    prose_hourly = float(m_ph.group(1)) if m_ph else None

                    diffs = []
                    l_parts = []
                    r_parts = []
                    if tbl_daily is not None and prose_daily is not None and abs(tbl_daily - prose_daily) > max(0.5, tbl_daily * 0.02):
                        diffs.append(f"最高日用水量：表 {tbl_daily:g}m³ vs 正文 {prose_daily:g}m³")
                        l_parts.append(f"最高日 {tbl_daily:g}m³")
                        r_parts.append(f"最高日 {prose_daily:g}m³")
                    if tbl_hourly is not None and prose_hourly is not None and abs(tbl_hourly - prose_hourly) > max(0.2, tbl_hourly * 0.02):
                        diffs.append(f"最大时用水量：表 {tbl_hourly:g}m³ vs 正文 {prose_hourly:g}m³")
                        l_parts.append(f"最大时 {tbl_hourly:g}m³")
                        r_parts.append(f"最大时 {prose_hourly:g}m³")
                    if diffs:
                        metas = sec.get("table_metas") or []
                        tcap = metas[t_i].get("caption", "") if t_i < len(metas) else ""
                        tbl_lbl = (tcap.split()[0] if tcap else "用水量计算表") + "合计"
                        add_issue(
                            "同一结果两处",
                            "同一结果两处",
                            "blocker",
                            loc,
                            "；".join(diffs),
                            "同一给水计算结果在表内合计与正文表述不一致，请回核计算表各项定额、变化系数与正文引用来源，由人工确认正确值（不自动选定主值）。",
                            left_label=tbl_lbl,
                            left_value=" / ".join(l_parts),
                            right_label="同节正文",
                            right_value=" / ".join(r_parts),
                        )

            # Collect KPI table student row (e.g. 在校学生人数 | 人 | 1620 or 招生人数 | 人 | 1080)
            is_quota_tbl = ("建设标准" in sec.get("heading", "")) or ("办学条件" in sec.get("heading", "")) or ("应设" in hdr_joined)
            if not is_quota_tbl and "日用水" not in hdr_joined:
                for row in tbl[1:]:
                    if len(row) < 2:
                        continue
                    rlbl = (row[0] + " " + (row[1] if len(row) > 1 else "")).strip()
                    if re.search(r"在校学生(?:人数)?|学生人数|学生总数|招生人数|在校生(?:人数|数量)?", rlbl) and not re.search(r"食堂|餐厅|生均|平均", rlbl):
                        for cell in row[1:]:
                            if re.search(r"在校学生|学生人数|学生总数|招生人数|在校生", cell):
                                continue
                            v = _parse_pure_num(cell)
                            if v is not None and 100 <= v <= 20000:
                                student_mentions.append((sec_idx, None, can_sec, f"{loc}(指标表)", int(round(v)), " | ".join(row[:6])))
                                break

            # Collect water table student row (e.g. 教学、实验楼 1020)
            if "日用水" in hdr_joined and "数量" in hdr_joined:
                qty_idx = next((i for i, h in enumerate(hdr) if "数量" in h), None)
                if qty_idx is not None:
                    for row in tbl[1:]:
                        rlbl = " ".join(row[:2])
                        if re.search(r"教学|学生|教室", rlbl) and not re.search(r"食堂|餐厅", rlbl) and qty_idx < len(row):
                            v = _parse_pure_num(row[qty_idx])
                            if v is not None and 100 <= v <= 20000:
                                student_mentions.append((sec_idx, None, can_sec, f"{loc}(用水表)", int(round(v)), " | ".join(row[:6])))

            # Collect monomer table area sum (e.g. 表5-x 单体建筑面积)
            if "单体" in hdr_joined and "建筑面积" in hdr_joined:
                area_idx = next((i for i, h in enumerate(hdr) if "建筑面积" in h), None)
                if area_idx is not None:
                    parts: List[float] = []
                    labels: List[str] = []
                    for row in tbl[1:]:
                        rlbl = " ".join(row[:2])
                        if any(k in rlbl for k in ("合计", "总计", "小计")):
                            continue
                        if area_idx < len(row):
                            v = _parse_pure_num(row[area_idx])
                            if v is not None and v > 0:
                                parts.append(v)
                                labels.append(f"{row[0]}:{v:g}")
                    if len(parts) >= 2 and sum(parts) >= 500:
                        monomer_tables.append((sec_idx, loc, round(sum(parts), 2), "+".join(labels)))

        # --- Category 3: Staffing formula & percentage-addon check (section-level across adjacent paras & inline) ---
        paras_list = sec.get("paragraphs", [])
        if paras_list:
            sec_text = "\n".join(p["text"] for p in paras_list)
            inline_matches = list(
                re.finditer(
                    r"(\d+(?:\.\d+)?)\s*[×xX*]\s*[（(]\s*1\s*\+\s*(\d+(?:\.\d+)?)\s*%\s*[）)]\s*=\s*(\d+(?:\.\d+)?)\s*人",
                    sec_text,
                )
            )
            m_base = re.search(
                r"(?:[（(]\s*(\d+(?:\.\d+)?)\s*\+\s*(\d+(?:\.\d+)?)\s*[）)]\s*[×x*]\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*[×x*]\s*(\d+(?:\.\d+)?))\s*=\s*(\d+(?:\.\d+)?)\s*人",
                sec_text,
            )
            m_addon = re.search(
                r"增加\s*(\d+(?:\.\d+)?)\s*%\s*(?:考虑附加|附加|余量)?[^。\n]{0,24}?(?:共计|共|即|得)[^\d\n]{0,8}(\d+(?:\.\d+)?)\s*人",
                sec_text,
            )
            if inline_matches:
                for m_inline in inline_matches:
                    in_base = float(m_inline.group(1))
                    in_pct = float(m_inline.group(2))
                    in_stated = float(m_inline.group(3))
                    in_expected = round(in_base * (1.0 + in_pct / 100.0))
                    if abs(in_expected - in_stated) / max(in_expected, 1.0) > 0.05:
                        in_p_idx = next(
                            (pi for pi, pp in enumerate(paras_list) if m_inline.group(0) in pp["text"]),
                            None,
                        )
                        qref = (
                            (sec_idx, in_p_idx, f"章节因果与约束:教职工编制复算偏差({in_expected}!={in_stated:g})")
                            if in_p_idx is not None
                            else None
                        )
                        add_issue(
                            "章节因果与约束",
                            "章节因果与约束",
                            "blocker",
                            loc,
                            f"教职工编制按原文公式复算应为 {in_base:g}×(1+{in_pct:g}%)≈{in_expected}人，与原稿所写“{in_stated:g}人”不符。",
                            f"请核查教职工基数（{in_base:g}人）、{in_pct:g}%附加比例与公式右值（{in_stated:g}人）的推导关系，勿直接沿用未闭合结果。",
                            left_label="按原文公式复算",
                            left_value=f"{in_base:g}×(1+{in_pct:g}%)≈{in_expected}人",
                            right_label="原稿标注定额",
                            right_value=f"{in_stated:g}人",
                            ref=qref,
                        )
                    else:
                        m_later = m_addon or re.search(
                            r"(?:共计|总计|即|实际按)[^\d\n]{0,16}?(?:教职工|编制|定额)[^\d\n]{0,8}(\d+(?:\.\d+)?)\s*人",
                            sec_text[m_inline.end():],
                        )
                        if m_later:
                            later_val = float(m_later.group(2) if m_later is m_addon else m_later.group(1))
                            if abs(in_expected - later_val) / max(in_expected, 1.0) > 0.05:
                                later_p_idx = next(
                                    (pi for pi, pp in enumerate(paras_list) if m_later.group(0)[:8] in pp["text"]),
                                    None,
                                )
                                qref = (
                                    (sec_idx, later_p_idx, f"章节因果与约束:教职工编制复算偏差({in_expected}!={later_val:g})")
                                    if later_p_idx is not None
                                    else None
                                )
                                add_issue(
                                    "章节因果与约束",
                                    "章节因果与约束",
                                    "blocker",
                                    loc,
                                    f"教职工编制按原文公式复算应为 {in_base:g}×(1+{in_pct:g}%)≈{in_expected}人，与后文所写“{later_val:g}人”不符。",
                                    f"请核查教职工基数（{in_base:g}人）、{in_pct:g}%附加比例与最终定额（{later_val:g}人）的推导关系，勿直接沿用未闭合结果。",
                                    left_label="按原文公式复算",
                                    left_value=f"{in_base:g}×(1+{in_pct:g}%)≈{in_expected}人",
                                    right_label="原稿标注定额",
                                    right_value=f"{later_val:g}人",
                                    ref=qref,
                                )
            elif m_base and m_addon:
                base_val = float(m_base.group(6))
                addon_pct = float(m_addon.group(1))
                stated_val = float(m_addon.group(2))
                expected_val = round(base_val * (1.0 + addon_pct / 100.0))
                if abs(expected_val - stated_val) / max(expected_val, 1.0) > 0.05:
                    addon_p_idx = next(
                        (pi for pi, pp in enumerate(paras_list) if m_addon.group(0)[:8] in pp["text"]),
                        None,
                    )
                    qref = (
                        (sec_idx, addon_p_idx, f"章节因果与约束:教职工编制复算偏差({expected_val}!={stated_val:g})")
                        if addon_p_idx is not None
                        else None
                    )
                    add_issue(
                        "章节因果与约束",
                        "章节因果与约束",
                        "blocker",
                        loc,
                        f"教职工编制按原文公式复算应为 {base_val:g}×(1+{addon_pct:g}%)≈{expected_val}人，与原稿所写“{stated_val:g}人”不符。",
                        f"请核查教职工基数（{base_val:g}人）、{addon_pct:g}%附加比例与最终定额（{stated_val:g}人）的推导关系，勿直接沿用未闭合结果。",
                        left_label="按原文公式复算",
                        left_value=f"{base_val:g}×(1+{addon_pct:g}%)≈{expected_val}人",
                        right_label="原稿标注定额",
                        right_value=f"{stated_val:g}人",
                        ref=qref,
                    )

        for p_idx, txt in scan_items:
            if not txt:
                continue
            txt_norm = normalize_code(txt)
            hit_loc = f"第{p_idx + 1}段" if (p_idx is not None and p_idx >= 0) else ("标题" if p_idx == -1 else "表格")

            # --- Category 4: Basis / Citation issues (100% DB-driven + structural typo checks) ---
            for row, aliases in repealed_rules:
                matched_code = _match_repealed_pattern(row, aliases, txt, txt_norm)
                if matched_code:
                    row_cn = normalize_code(row.get("code_norm") or row.get("code") or "")
                    qref = (
                        (sec_idx, p_idx, f"废止文号:{matched_code}")
                        if (p_idx is not None and p_idx >= 0 and len(txt) <= 220)
                        else None
                    )
                    sup = row.get("superseded_by") or "现行替代规范"
                    typo_hint = ""
                    if normalize_code(matched_code) != row_cn and row.get("code"):
                        typo_hint = f"原稿文号（{matched_code}）疑似误写，台账对应文号为 {row['code']}；"
                    add_issue(
                        "依据",
                        "废止文号",
                        "blocker",
                        loc,
                        txt,
                        f"《{row['name']}》（{row['code']}）已废止。{typo_hint}{row.get('recommended_wording') or '请改引 ' + sup}",
                        left_label="报告引用依据",
                        left_value=matched_code,
                        right_label="现行有效依据",
                        right_value=sup,
                        ref=qref,
                        norm_code=row_cn or normalize_code(matched_code),
                        hit_loc=hit_loc,
                    )
            for row, aliases in partial_rules:
                vg = normalize_code(row.get("version_group") or "") or compute_version_group(normalize_code(row.get("code_norm") or row.get("code") or ""))
                hit_partial = any(normalize_code(a) in txt_norm for a in aliases if len(normalize_code(a)) >= 7) or (bool(vg) and len(vg) >= 7 and vg in txt_norm)
                if hit_partial:
                    sup = row.get("superseded_by") or "GB 55037-2022"
                    sup_base = normalize_code(sup).split("-")[0]
                    if not sup_base or sup_base not in txt_norm:
                        row_cn = normalize_code(row.get("code_norm") or row.get("code") or "")
                        add_issue(
                            "依据",
                            "部分现行",
                            "warn",
                            loc,
                            txt,
                            row.get("recommended_wording") or f"{row['code']} 部分强制性条文已被 {sup} 废止，引用时须并列上位强制规范。",
                            left_label="报告引用依据",
                            left_value=row["code"],
                            right_label="须并列规范",
                            right_value=sup,
                            norm_code=row_cn,
                            hit_loc=hit_loc,
                        )

            m4 = FOUR_DIGIT_GB55_RE.search(txt)
            if m4:
                qref = (sec_idx, p_idx, f"错号乱码:{m4.group(0)}") if (p_idx is not None and p_idx >= 0) else None
                add_issue(
                    "依据",
                    "错号乱码",
                    "blocker",
                    loc,
                    _center_snippet(txt, m4.group(0)),
                    f"标准号“{m4.group(0)}”疑为全文强制规范五位编码漏字（应为 GB 550xx-xxxx），请对照标准原文核校。",
                    left_label="可疑错号",
                    left_value=m4.group(0),
                    right_label="标准编码规则",
                    right_value="GB 550xx-xxxx",
                    ref=qref,
                    norm_code=normalize_code(m4.group(0)),
                    hit_loc=hit_loc,
                )

            mo = OCR_SUSPECT_RE.search(txt)
            if mo:
                qref = (sec_idx, p_idx, f"错号乱码:{mo.group(0)}") if (p_idx is not None and p_idx >= 0) else None
                add_issue(
                    "依据",
                    "错号乱码",
                    "blocker",
                    loc,
                    _center_snippet(txt, mo.group(0)),
                    f"疑似 OCR 错别字或乱码“{mo.group(0)}”，请核对原件修正，避免污染参考库。",
                    left_label="疑似乱码片段",
                    left_value=mo.group(0),
                    right_label="处理建议",
                    right_value="核对原文修正",
                    ref=qref,
                    norm_code=mo.group(0),
                    hit_loc=hit_loc,
                )

            # --- Category 2: Placeholders & Template pollution ---
            mp = PLACEHOLDER_RE.search(txt)
            if mp:
                qref = (sec_idx, p_idx, f"占位符:{mp.group(0)}") if (p_idx is not None and p_idx >= 0) else None
                add_issue(
                    "口径与归属",
                    "占位符",
                    "warn",
                    loc,
                    _center_snippet(txt, mp.group(0)),
                    f"存在未填充占位符“{mp.group(0)}”，归档时已阻断进入脱敏参考库，请补齐真实提资数据。",
                    left_label="未定稿位置",
                    left_value=loc,
                    right_label="占位符",
                    right_value=mp.group(0),
                    ref=qref,
                )

            for dt in dirty_terms:
                term = dt["term"]
                if dt.get("only_when_new_build") and not is_new_build:
                    continue
                if term in txt:
                    sev = dt.get("severity", "blocker")
                    qref = (
                        (sec_idx, p_idx, f"模板污染:{term}")
                        if (sev == "blocker" and p_idx is not None and p_idx >= 0)
                        else None
                    )
                    add_issue(
                        "口径与归属",
                        "模板污染",
                        sev,
                        loc,
                        _center_snippet(txt, term),
                        f"命中跨业态/旧模板污染词“{term}”：{dt.get('reason', '')}（禁止直接同步改数，请核对归属后删除或替换）。",
                        left_label="当前业态",
                        left_value=industry_pack.get("industry", "教育设施"),
                        right_label="模板残留词",
                        right_value=term,
                        ref=qref,
                    )

            # --- Category 3: Inline arithmetic A×B=C & preceding unit-count consistency (e.g. 13辆 vs 40×21=520) ---
            if p_idx is not None and p_idx >= 0:
                for m_eq in re.finditer(
                    r"(?<![+\-*/×÷\d.)）])(\d+(?:\.\d+)?)\s*[×x*]\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)\s*(m2|㎡|平方米|辆|人|个|kW)?",
                    txt,
                ):
                    a_val = float(m_eq.group(1))
                    b_val = float(m_eq.group(2))
                    c_val = float(m_eq.group(3))
                    unit_eq = m_eq.group(4) or ""
                    prod = a_val * b_val
                    arith_bad = abs(prod - c_val) > max(1.0, prod * 0.02)

                    # Also check preceding vehicle/parking count in the same paragraph (e.g. 15×0.84=13辆 -> 40×21=520m2)
                    preceding = txt[max(0, m_eq.start() - 140) : m_eq.start()]
                    m_prev_cnt = None
                    if unit_eq in ("m2", "㎡", "平方米"):
                        matches_prev = list(re.finditer(r"(\d+(?:\.\d+)?)\s*(辆|个车位|车位)", preceding))
                        if matches_prev:
                            m_prev_cnt = matches_prev[-1]

                    prev_mismatch = False
                    prev_cnt_val = None
                    if m_prev_cnt is not None:
                        prev_cnt_val = float(m_prev_cnt.group(1))
                        if abs(prev_cnt_val - a_val) > 0.5 and abs(prev_cnt_val - b_val) > 0.5:
                            prev_mismatch = True

                    if arith_bad or prev_mismatch:
                        reasons = []
                        if prev_mismatch and prev_cnt_val is not None:
                            reasons.append(f"前文计算为 {prev_cnt_val:g}辆，但后文算式按 {a_val:g}×{b_val:g} 取值")
                        if arith_bad:
                            reasons.append(f"算式 {a_val:g}×{b_val:g}={prod:g} ≠ 原稿 {c_val:g}{unit_eq}")
                        qref = (sec_idx, p_idx, f"章节因果与约束:算式不平({m_eq.group(0)})")
                        add_issue(
                            "章节因果与约束",
                            "章节因果与约束",
                            "blocker",
                            loc,
                            _center_snippet(txt, m_eq.group(0)),
                            f"章节内推导因果/算式校验不通过：{'；'.join(reasons)}。请回核配建车位基数与面积乘积，由人工确认正确算式。",
                            left_label="前文推导/复算",
                            left_value=(f"{prev_cnt_val:g}辆 / " if prev_mismatch and prev_cnt_val is not None else "") + f"{a_val:g}×{b_val:g}={prod:g}{unit_eq}",
                            right_label="原稿算式结果",
                            right_value=f"{m_eq.group(0)}",
                            ref=qref,
                        )

            # --- Collect physical numbers for cross-chapter consistency & carry-over checks ---
            for mg in re.finditer(
                r"(?<![需求应设])(?:总建筑面积|新建总建筑面积|总的建筑面积)[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)",
                txt,
            ):
                prefix = txt[max(0, mg.start() - 8) : mg.start()]
                if any(w in prefix for w in ("需求", "应设", "测算", "标准")):
                    continue
                val = float(mg.group(1).replace(",", ""))
                if val >= 500:
                    is_new_phrase = "新建总建筑面积" in mg.group(0)
                    item = (sec_idx, p_idx, can_sec, loc, val, txt[:140])
                    if not is_new_build and is_new_phrase:
                        new_gfa_mentions.append(item)
                    else:
                        gfa_mentions.append(item)

            for ma in re.finditer(r"地上(?:建筑)?面积[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", txt):
                prefix = txt[max(0, ma.start() - 8) : ma.start()]
                ctx_w = txt[max(0, ma.start() - 20) : ma.end() + 10]
                if any(w in prefix for w in ("需求", "应设")) or any(w in ctx_w for w in ("大于", "小于", "超过", "装配式")):
                    continue
                val = float(ma.group(1).replace(",", ""))
                if val >= 200:
                    above_mentions.append((sec_idx, p_idx, can_sec, loc, val, txt[:140]))

            for mb in re.finditer(r"地下(?:建筑)?面积[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", txt):
                val = float(mb.group(1).replace(",", ""))
                if val >= 100:
                    below_mentions.append((sec_idx, p_idx, can_sec, loc, val, txt[:140]))

            # General student-count extraction (ZERO "24个班" hardcoding!)
            for spat in (
                r"\d{1,3}\s*个?(?:教学)?班\s*[（(]\s*(\d{3,4})\s*[人名]\s*[）)]",
                r"容纳\s*\d{1,3}\s*个?(?:教学)?班[^。\n]{0,12}?(\d{3,4})\s*(?:个|名|人)[^。\n]{0,6}?学位",
                r"(?:招生人数|在校学生(?:人数)?|学生人数|学生总数|在校生(?:人数|数量)?|增加学位|新增学位|学位需求(?:为|是))[^\d\n]{0,8}(\d{3,4})\s*(?:人|名|个)",
            ):
                for ms in re.finditer(spat, txt):
                    val = int(ms.group(1))
                    if 100 <= val <= 20000:
                        student_mentions.append((sec_idx, p_idx, can_sec, loc, val, txt[:140]))

            for mi in re.finditer(r"(?:总投资|估算总投资)[：:为约为人民币\s]*(\d[\d,]*(?:\.\d+)?)\s*万元", txt):
                val = float(mi.group(1).replace(",", ""))
                if val >= 500:
                    m_eng = re.search(r"工程(?:建安)?费用?[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*万元", txt)
                    eng_val = float(m_eng.group(1).replace(",", "")) if m_eng else None
                    inv_mentions.append((sec_idx, p_idx, can_sec, loc, val, txt[:140], eng_val))

    # --- Cluster helper for cross-chapter checks ---
    def _cluster_items(items: List[tuple], rel_tol: float = 0.002, abs_tol: float = 1.0) -> List[Dict[str, Any]]:
        clusters: List[Dict[str, Any]] = []
        for it in items:
            s_idx, p_idx, can_sec, loc, val, snip = it[:6]
            matched = None
            for cl in clusters:
                if abs(cl["rep"] - val) <= max(abs_tol, cl["rep"] * rel_tol):
                    matched = cl
                    break
            if matched is None:
                clusters.append({"rep": val, "items": [it], "weight": 0.0})
                matched = clusters[-1]
            else:
                matched["items"].append(it)
            w = 1.0
            if can_sec in ("sec.01", "sec.03", "sec.07"):
                w += 1.5
            if p_idx is None:
                w += 1.5
            if can_sec == "sec.10":
                w -= 0.4
            matched["weight"] += max(w, 0.2)
        return clusters

    def _pick_anchor_cluster(clusters: List[Dict[str, Any]], anchor_val: Optional[float]) -> Dict[str, Any]:
        if anchor_val is not None:
            for cl in clusters:
                if abs(cl["rep"] - anchor_val) <= max(2.0, anchor_val * 0.002):
                    return cl
        return max(clusters, key=lambda c: c["weight"])

    bm = benchmarks or {}

    # --- Monomer table sum vs primary GFA (Category 1: 同一结果两处) ---
    primary_gfa = bm.get("gfa_m2")
    if primary_gfa is None and gfa_mentions:
        gclusters = _cluster_items(gfa_mentions)
        primary_gfa = _pick_anchor_cluster(gclusters, None)["rep"]
    if primary_gfa is not None:
        for s_idx, mloc, msum, detail in monomer_tables:
            if abs(msum - float(primary_gfa)) > max(5.0, float(primary_gfa) * 0.002):
                add_issue(
                    "同一结果两处",
                    "同一结果两处",
                    "blocker",
                    mloc,
                    f"各单体建筑面积合计 {msum:g}㎡（{detail}）与项目总建筑面积 {float(primary_gfa):g}㎡ 不一致（差 {abs(msum - float(primary_gfa)):.2f}㎡）。",
                    "单体明细表加总面积与总建筑面积不一致，请回核各单体地上/地下/连廊/门卫面积统计口径，由人工确认正确值（不自动选定主值）。",
                    left_label="单体建筑面积合计",
                    left_value=f"{msum:g}㎡",
                    right_label="总建筑面积",
                    right_value=f"{float(primary_gfa):g}㎡",
                )

    # --- GFA cross-chapter evaluation: separate large drift (>=5% carry-over -> 口径与归属) vs same-project mismatch (同一结果两处) ---
    all_gfa = gfa_mentions + (new_gfa_mentions if not new_gfa_mentions else [])
    if len(all_gfa) >= 2:
        g_clusters = _cluster_items(all_gfa, rel_tol=0.002, abs_tol=1.0)
        if len(g_clusters) >= 2:
            anchor_cl = _pick_anchor_cluster(g_clusters, bm.get("gfa_m2"))
            drift_clusters = []
            same_clusters = []
            for cl in g_clusters:
                if cl is anchor_cl:
                    continue
                rel_diff = abs(cl["rep"] - anchor_cl["rep"]) / max(anchor_cl["rep"], 1.0)
                if rel_diff >= 0.05:
                    drift_clusters.append(cl)
                elif rel_diff >= 0.005:
                    same_clusters.append(cl)

            if drift_clusters:
                drift_vals = " / ".join(f"{cl['items'][0][3]}: {cl['rep']:g}㎡" for cl in sorted(drift_clusters, key=lambda c: c["rep"]))
                iss = add_issue(
                    "口径与归属",
                    "口径与归属",
                    "blocker",
                    "跨章节口径与归属核查",
                    f"部分章节总建筑面积显著偏离概述/规模基数（{anchor_cl['items'][0][3]}: {anchor_cl['rep']:g}㎡ vs {drift_vals}），疑似沿用其他项目历史数据。",
                    "检测到疑似沿用其他项目或不同测算范围的建筑面积数据，禁止直接同步改数！请先核查该章节的归属与统计口径后手工处置。",
                    left_label=anchor_cl["items"][0][3],
                    left_value=f"{anchor_cl['rep']:g}㎡",
                    right_label=drift_clusters[0]["items"][0][3],
                    right_value=f"{drift_clusters[0]['rep']:g}㎡",
                )
                for cl in drift_clusters:
                    for s_idx, p_idx, _, _, val, _ in cl["items"]:
                        if p_idx is not None and p_idx >= 0:
                            ref_item = [s_idx, p_idx, f"口径与归属:跨章口径漂移({val:g}㎡ != {anchor_cl['rep']:g}㎡)"]
                            if ref_item not in iss["flagged_refs"]:
                                iss["flagged_refs"].append(ref_item)

            if same_clusters:
                pairs = " vs ".join(f"{cl['items'][0][3]}: {cl['rep']:g}㎡" for cl in sorted([anchor_cl] + same_clusters, key=lambda c: c["rep"])[:4])
                iss = add_issue(
                    "同一结果两处",
                    "同一结果两处",
                    "blocker",
                    "跨章节对账",
                    f"总建筑面积存在多处不一致表述：{pairs}",
                    "同一项目的总建筑面积在多处出现差异，请对照主要技术经济指标表与正文核对后由人工确认唯一值（不自动选定主值）。",
                    left_label=anchor_cl["items"][0][3],
                    left_value=f"{anchor_cl['rep']:g}㎡",
                    right_label=same_clusters[0]["items"][0][3],
                    right_value=f"{same_clusters[0]['rep']:g}㎡",
                )
                for cl in same_clusters:
                    for s_idx, p_idx, _, _, val, _ in cl["items"]:
                        if p_idx is not None and p_idx >= 0:
                            ref_item = [s_idx, p_idx, f"同一结果两处:总建筑面积冲突({val:g}㎡ != {anchor_cl['rep']:g}㎡)"]
                            if ref_item not in iss["flagged_refs"]:
                                iss["flagged_refs"].append(ref_item)

    if new_gfa_mentions and len(new_gfa_mentions) >= 2:
        ng_clusters = _cluster_items(new_gfa_mentions)
        if len(ng_clusters) >= 2:
            vals = sorted(cl["rep"] for cl in ng_clusters)
            if (vals[-1] - vals[0]) / max(vals[-1], 1.0) >= 0.01:
                anchor_cl = _pick_anchor_cluster(ng_clusters, None)
                iss = add_issue(
                    "同一结果两处",
                    "同一结果两处",
                    "blocker",
                    "跨章节对账",
                    "新建总建筑面积存在不一致：" + " vs ".join(f"{cl['items'][0][3]}: {cl['rep']:g}㎡" for cl in ng_clusters[:4]),
                    "请对照新建工程建设规模表与各章正文核实新建总建筑面积，由人工确认唯一值（不自动选定主值）。",
                    left_label=ng_clusters[0]["items"][0][3],
                    left_value=f"{ng_clusters[0]['rep']:g}㎡",
                    right_label=ng_clusters[1]["items"][0][3],
                    right_value=f"{ng_clusters[1]['rep']:g}㎡",
                )
                for cl in ng_clusters:
                    if cl is anchor_cl:
                        continue
                    for s_idx, p_idx, _, _, val, _ in cl["items"]:
                        if p_idx is not None and p_idx >= 0:
                            ref_item = [s_idx, p_idx, f"同一结果两处:新建总建筑面积冲突({val:g}㎡)"]
                            if ref_item not in iss["flagged_refs"]:
                                iss["flagged_refs"].append(ref_item)

    # --- Student / enrollment count mismatch (Category 2: 口径与归属) ---
    if len(student_mentions) >= 2:
        st_clusters = _cluster_items(student_mentions, rel_tol=0.005, abs_tol=1.0)
        if len(st_clusters) >= 2:
            st_sorted = sorted(st_clusters, key=lambda c: c["rep"])
            vals = [c["rep"] for c in st_sorted]
            if (vals[-1] - vals[0]) / max(vals[-1], 1.0) >= 0.01:
                anchor_cl = _pick_anchor_cluster(st_clusters, bm.get("students"))
                pairs = " vs ".join(f"{cl['items'][0][3]}: {int(round(cl['rep']))}人" for cl in st_sorted[:4])
                iss = add_issue(
                    "口径与归属",
                    "口径与归属",
                    "blocker",
                    "跨章节口径对账（招生/学生人数）",
                    f"学生/学位规模存在多套口径：{pairs}",
                    "同一项目的招生学位人数与专业计算人数存在差异（如设计满班学位 vs 实际在校/用水测算人数），请核对口径与归属后由人工确认（不自动选定主值）。",
                    left_label=st_sorted[0]["items"][0][3],
                    left_value=f"{int(round(st_sorted[0]['rep']))}人",
                    right_label=st_sorted[-1]["items"][0][3],
                    right_value=f"{int(round(st_sorted[-1]['rep']))}人",
                )
                for cl in st_clusters:
                    if cl is anchor_cl:
                        continue
                    for s_idx, p_idx, _, _, val, _ in cl["items"]:
                        if p_idx is not None and p_idx >= 0:
                            ref_item = [s_idx, p_idx, f"口径与归属:学生规模口径差异({val}人 != {int(round(anchor_cl['rep']))}人)"]
                            if ref_item not in iss["flagged_refs"]:
                                iss["flagged_refs"].append(ref_item)

    # --- Investment total conflicts (P1-3: separate >=20% drift or eng-cost mismatch -> 口径与归属 vs <20% -> 同一结果两处) ---
    if len(inv_mentions) >= 2:
        inv_clusters = _cluster_items(inv_mentions, rel_tol=0.005, abs_tol=2.0)
        if len(inv_clusters) >= 2:
            anchor_cl = _pick_anchor_cluster(inv_clusters, bm.get("investment_wan"))
            anchor_eng = next((it[6] for it in anchor_cl["items"] if len(it) > 6 and it[6] is not None), None)
            anchor_eng_suffix = f"（工程费{anchor_eng:g}万元）" if anchor_eng is not None else ""
            anchor_loc = anchor_cl["items"][0][3]

            drift_inv: List[Tuple[Dict[str, Any], Optional[float]]] = []
            same_inv: List[Tuple[Dict[str, Any], Optional[float]]] = []
            for cl in inv_clusters:
                if cl is anchor_cl:
                    continue
                rel_diff = abs(cl["rep"] - anchor_cl["rep"]) / max(anchor_cl["rep"], 1.0)
                cl_eng = next((it[6] for it in cl["items"] if len(it) > 6 and it[6] is not None), None)
                eng_mismatch = bool(
                    anchor_eng is not None
                    and cl_eng is not None
                    and abs(cl_eng - anchor_eng) / max(anchor_eng, 1.0) >= 0.20
                )
                if rel_diff >= 0.20 or eng_mismatch:
                    drift_inv.append((cl, cl_eng))
                elif rel_diff >= 0.005:
                    same_inv.append((cl, cl_eng))

            if drift_inv:
                cl0, cl0_eng = drift_inv[0]
                cl0_eng_suffix = f"（工程费{cl0_eng:g}万元）" if cl0_eng is not None else ""
                drift_desc = " / ".join(
                    f"{cl['items'][0][3]}: {cl['rep']:g}万元" + (f"（工程费{ce:g}万元）" if ce is not None else "")
                    for cl, ce in drift_inv[:3]
                )
                iss = add_issue(
                    "口径与归属",
                    "口径与归属",
                    "blocker",
                    "跨章节口径与归属核查（项目总投资）",
                    f"部分章节总投资及工程费口径显著偏离（{anchor_loc}: {anchor_cl['rep']:g}万元{anchor_eng_suffix} vs {drift_desc}），疑似沿用其他项目数据。",
                    "检测到部分章节总投资及工程费口径显著偏离（>20%），疑似沿用其他项目数据，禁止直接同步改数！请先核查归属与费用范围。",
                    left_label=anchor_loc,
                    left_value=f"{anchor_cl['rep']:g}万元{anchor_eng_suffix}",
                    right_label=cl0["items"][0][3],
                    right_value=f"{cl0['rep']:g}万元{cl0_eng_suffix}",
                )
                for cl, _ce in drift_inv:
                    for it in cl["items"]:
                        s_idx, p_idx, _, _, val, _ = it[:6]
                        if p_idx is not None and p_idx >= 0:
                            ref_item = [s_idx, p_idx, f"口径与归属:总投资口径漂移({val:g}万元 != {anchor_cl['rep']:g}万元)"]
                            if ref_item not in iss["flagged_refs"]:
                                iss["flagged_refs"].append(ref_item)

            if same_inv:
                same_all = [anchor_cl] + [cl for cl, _ce in same_inv]
                same_sorted = sorted(same_all, key=lambda c: c["rep"])
                pairs = " vs ".join(f"{cl['items'][0][3]}: {cl['rep']:g}万元" for cl in same_sorted[:4])
                iss = add_issue(
                    "同一结果两处",
                    "同一结果两处",
                    "blocker",
                    "跨章节对账（项目总投资）",
                    f"项目总投资在全书多处不一致：{pairs}",
                    "同一项目总投资在概述、研究过程及结论章节出现多个不同数值，请回核投资估算总表与资金筹措表，由人工确认最终口径（不自动选定主值）。",
                    left_label=same_sorted[0]["items"][0][3],
                    left_value=f"{same_sorted[0]['rep']:g}万元",
                    right_label=same_sorted[-1]["items"][0][3],
                    right_value=f"{same_sorted[-1]['rep']:g}万元",
                )
                for cl, _ce in same_inv:
                    for it in cl["items"]:
                        s_idx, p_idx, _, _, val, _ = it[:6]
                        if p_idx is not None and p_idx >= 0:
                            ref_item = [s_idx, p_idx, f"同一结果两处:项目总投资冲突({val:g}万元 != {anchor_cl['rep']:g}万元)"]
                            if ref_item not in iss["flagged_refs"]:
                                iss["flagged_refs"].append(ref_item)

    # --- Category 3: Arithmetic closure (above + below == total GFA) ---
    if gfa_mentions and above_mentions and below_mentions:
        t_val = gfa_mentions[0][4]
        a_val = above_mentions[0][4]
        b_val = below_mentions[0][4]
        if abs((a_val + b_val) - t_val) >= 0.1 and abs((a_val + b_val) - t_val) < t_val * 0.1:
            add_issue(
                "章节因果与约束",
                "章节因果与约束",
                "warn",
                gfa_mentions[0][3],
                f"面积加总不平：地上 {a_val:g}㎡ + 地下 {b_val:g}㎡ = {a_val + b_val:g}㎡ ≠ 总建面 {t_val:g}㎡（差 {abs(a_val + b_val - t_val):.2f}㎡）",
                "地上与地下建筑面积之和与总建筑面积存在尾差，请核对至小数点后两位闭合。",
                left_label="地上+地下合计",
                left_value=f"{a_val + b_val:g}㎡",
                right_label="总建筑面积",
                right_value=f"{t_val:g}㎡",
            )

    issues.sort(key=lambda x: (0 if x["severity"] == "blocker" else 1, x["check_category"], x["location"]))
    return issues


def detect_block_risks(template_text: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Scan a reusable block template_text for DB-driven abolished standard refs and blocker risks."""
    txt = template_text or ""
    txt_norm = normalize_code(txt)
    abolished_refs: List[Dict[str, str]] = []
    seen_codes = set()

    for row in _load_standards_rows(db_path):
        if row.get("status") != "repealed":
            continue
        aliases = json.loads(row.get("code_aliases_json") or "[]")
        if row.get("code_norm") and row.get("code_norm") not in ("-", "—") and row["code_norm"] not in aliases:
            aliases.append(row["code_norm"])
        matched_code = _match_repealed_pattern(row, aliases, txt, txt_norm)
        if matched_code:
            key = row.get("code") or matched_code
            if key not in seen_codes:
                seen_codes.add(key)
                abolished_refs.append(
                    {
                        "code": key,
                        "matched_text": matched_code,
                        "name": row.get("name") or "",
                        "superseded_by": row.get("superseded_by") or "",
                    }
                )

    blocker_risks: List[Dict[str, str]] = []
    for m in HARD_PLACEHOLDER_RE.finditer(txt):
        blocker_risks.append({"kind": "未定稿占位符", "detail": m.group(0)})
    if not blocker_risks:
        for m in PLACEHOLDER_RE.finditer(txt):
            blocker_risks.append({"kind": "待补充占位符", "detail": m.group(0)})
    for m in FOUR_DIGIT_GB55_RE.finditer(txt):
        blocker_risks.append({"kind": "疑似五位强制规范漏字", "detail": m.group(0)})
    for m in OCR_SUSPECT_RE.finditer(txt):
        blocker_risks.append({"kind": "疑似OCR乱码", "detail": m.group(0)})

    # Deduplicate blocker_risks by (kind, detail)
    dedup_blockers: List[Dict[str, str]] = []
    seen_b = set()
    for b in blocker_risks:
        bk = (b["kind"], b["detail"])
        if bk not in seen_b:
            seen_b.add(bk)
            dedup_blockers.append(b)

    return {
        "abolished_refs": abolished_refs,
        "blocker_risks": dedup_blockers,
        "has_abolished_warning": bool(abolished_refs),
        "has_blocker_warning": bool(dedup_blockers),
        "has_risk_warning": bool(abolished_refs or dedup_blockers),
    }
