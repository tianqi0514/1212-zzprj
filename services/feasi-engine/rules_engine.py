import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from db import DEFAULT_DB_PATH, get_conn, init_db, utc_now


def _para_text(p: Any) -> str:
    if isinstance(p, dict):
        return str(p.get("text") or "").strip()
    return str(p or "").strip()


def _table_text_rows(tbl: Any) -> List[str]:
    if not isinstance(tbl, list):
        return []
    out: List[str] = []
    for row in tbl:
        if isinstance(row, list):
            out.append(" | ".join(str(c or "").strip() for c in row))
        else:
            out.append(str(row or "").strip())
    return out


def _sec_loc(sec: Dict[str, Any]) -> str:
    path = sec.get("path") or []
    clean_parts = [str(x).strip() for x in path if str(x or "").strip()]
    if clean_parts:
        return " / ".join(clean_parts)
    return str(sec.get("heading") or "").strip() or "正文"


def _v(val: Optional[str]) -> str:
    s = (val or "").strip()
    return s if s else "待提取"


def _first_match(pat: str, text: str, flags: int = 0) -> str:
    m = re.search(pat, text, flags)
    return m.group(1).strip() if m else ""


def _table_snippet(tbl: List[Any], limit: int = 240) -> str:
    lines = [ln for ln in _table_text_rows(tbl) if ln.strip()]
    return " ; ".join(lines[:5])[:limit]


def _extract_r01(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for p in paras:
        if "服务半径" not in p:
            continue
        m_dist = re.search(
            r"(?:中学|小学|学校)?[^。；\n]{0,14}(?:不宜超过|不超过|≤|小于等于|为)\s*(\d[\d,]*(?:\.\d+)?\s*(?:m|米|公里|km))",
            p,
            re.I,
        )
        if not m_dist and "办学条件标准" not in p:
            continue
        # Prefer中学 radius if both小学 and中学 appear, else first distance
        m_mid = re.search(r"中学[^。；\n]{0,12}(?:不宜超过|不超过|≤)\s*(\d[\d,]*(?:\.\d+)?\s*(?:m|米|公里|km))", p, re.I)
        radius = (m_mid.group(1) if m_mid else (m_dist.group(1) if m_dist else "")).replace(" ", "")
        stage = ""
        if "无寄宿条件" in p:
            stage = "无寄宿条件"
        elif "寄宿" in p:
            stage = "寄宿制"
        for st in ("完全中学", "初级中学", "高级中学", "中学", "小学", "幼儿园"):
            if st in p:
                stage = f"{stage}{st}" if stage and st not in stage else (stage or st)
                break
        basis = _first_match(r"(京教建〔\d{4}〕\d+号|《[^》]{2,30}》)", p)
        ep = {
            "服务半径上限": _v(radius),
            "学校学段与寄宿": _v(stage),
            "依据条文": _v(basis),
        }
        formula = f"服务半径 ≤ {ep['服务半径上限']}"
        cond = f"学段/寄宿：{ep['学校学段与寄宿']}" + (f"（{basis}）" if basis else "")
        score = 3 if radius else 1
        if "3." in loc or "服务范围" in heading or "sec.03" in loc:
            score += 2
        return (score, loc, p[:240], ep, formula, cond)
    return None


def _extract_r02(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    hh_sizes: List[str] = []
    households = ""
    pop = ""
    excerpt = ""
    score = 0

    for tbl in tables:
        joined = "\n".join(_table_text_rows(tbl))
        if "户数" in joined and ("户均人口" in joined or "居民数量" in joined):
            excerpt = _table_snippet(tbl)
            score = max(score, 4)
            for row in tbl[1:]:
                if any(k in " ".join(row[:2]) for k in ("合计", "总计")):
                    nums = [str(c).strip() for c in row if re.fullmatch(r"\d[\d,]*(?:\.\d+)?", str(c).strip())]
                    if nums:
                        pop = nums[-1] + "人"
                else:
                    for idx, hdr in enumerate(tbl[0]):
                        if "户均人口" in str(hdr) and idx < len(row):
                            val = str(row[idx]).strip()
                            if re.fullmatch(r"\d+(?:\.\d+)?", val) and val not in hh_sizes:
                                hh_sizes.append(val)

    for p in paras:
        if ("户均人口" in p or "平均每户" in p) and any(k in p for k in ("居住", "社区", "小区", "人口", "配置指标", "普查")):
            for m in re.finditer(r"(?:户均人口|平均每户)[^\d\n]{0,6}(\d+(?:\.\d+)?)\s*人?", p):
                if m.group(1) not in hh_sizes:
                    hh_sizes.append(m.group(1))
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s*为《?北京市居住公共服务设施配置指标", p):
                if m.group(1) not in hh_sizes:
                    hh_sizes.append(m.group(1))
            if not households:
                households = _first_match(r"(?:约|共|合计)?\s*(\d[\d,]*(?:\.\d+)?\s*万?户)", p)
            if not pop:
                pop = _first_match(r"(?:服务人口|常住人口)[^\d\n]{0,8}(\d[\d,]*(?:\.\d+)?\s*万?人)", p)
            if not excerpt:
                excerpt = p[:240]
            score = max(score, 4)
        elif ("服务人口" in p and ("户数" in p or "小区" in p or "万人" in p)) and not excerpt:
            pop = pop or _first_match(r"服务人口[^\d\n]{0,8}(\d[\d,]*(?:\.\d+)?\s*万?人)", p)
            households = households or _first_match(r"(\d[\d,]*(?:\.\d+)?\s*万?户)", p)
            excerpt = p[:240]
            score = max(score, 2)

    if not excerpt:
        return None
    hh_str = " / ".join(hh_sizes) if hh_sizes else ""
    ep = {
        "户均人口": _v(hh_str),
        "居住区户数": _v(households),
        "服务人口": _v(pop),
    }
    formula = "服务人口 = Σ(居住区户数 × 户均人口)" + (f" ≈ {ep['服务人口']}" if pop else "")
    cond = f"户均人口：{ep['户均人口']}；户数：{ep['居住区户数']}"
    return (score, loc, excerpt, ep, formula, cond)


def _extract_r03(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for p in paras:
        if not ("学位" in p or "座/千人" in p or ("占居住" in p and "人口" in p)):
            continue
        pct = _first_match(r"(?:占居住(?:区)?(?:总)?人口|占比|[×x*])[^\d\n]{0,6}(\d+(?:\.\d+)?\s*[%％])", p)
        if not pct:
            pct = _first_match(r"(\d+(?:\.\d+)?\s*[%％])[^。\n]{0,16}(?:座/千人|学龄|学位)", p)
        per_k = _first_match(r"(\d+(?:\.\d+)?\s*座/千人)", p)
        if not pct and not per_k:
            continue
        demand = _first_match(r"(?:应配置[^。\n]{0,12}?学位|学位需求)[^。\n]{0,30}?=\s*(\d[\d,]*(?:\.\d+)?)\s*个", p)
        if not demand:
            demand = _first_match(r"(?:应配置[^。\n]{0,12}?学位|学位需求(?:为|是)?)\s*[^\d×x*=\n]{0,6}(\d[\d,]*(?:\.\d+)?)\s*[个座]", p)
        stage = ""
        for st in ("完全中学", "九年一贯制", "初级中学", "高级中学", "初中", "高中", "小学", "幼儿园"):
            if st in p:
                stage = st
                break
        ep = {
            "学段": _v(stage),
            "学段人口占比": _v(pct),
            "千人学位指标": _v(per_k),
            "测算学位需求": _v(f"{demand}个" if demand else ""),
        }
        formula = f"学位需求 = 服务人口 × {ep['学段人口占比']}"
        cond = f"学段：{ep['学段']}，千人指标：{ep['千人学位指标']}"
        score = 4 if (pct and demand) else (3 if pct else 2)
        if "本校规模" in heading or "办学规模" in heading:
            score += 2
        return (score, loc, p[:240], ep, formula, cond)
    return None


def _extract_r04(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for p in paras:
        if not any(k in p for k in ("教学班", "应配", "班额", "完全中学", "小学", "初中", "高中")):
            continue
        m_cap = re.search(r"(?:每班|班额)[^。；\n]{0,12}?(\d{2})\s*[人名]", p)
        if not m_cap:
            continue
        cap = m_cap.group(1)
        req_cls = _first_match(r"(?:应配置|应配)[^\d\n]{0,8}(\d+(?:\.\d+)?)\s*(?:个)?(?:教学)?班", p)
        stage = ""
        for st in ("完全中学", "九年一贯制", "初级中学", "高级中学", "初中", "高中", "小学"):
            if st in p:
                stage = st
                break
        ep = {
            "班额上限": f"{cap}人/班",
            "应配班数": _v(f"{req_cls}班" if req_cls else ""),
            "学段": _v(stage),
        }
        formula = f"应配班数 = ⌈学位需求 ÷ {cap}人/班⌉"
        cond = f"班额上限：{ep['班额上限']}（{ep['学段']}）"
        score = 4 if req_cls else 2
        if "本校" in heading or "办学规模" in heading:
            score += 2
        return (score, loc, p[:240], ep, formula, cond)
    return None


def _extract_r05(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for p in paras:
        is_gap_hit = "学位缺口" in p and any(k in p for k in ("教学班", "应配", "现有", "新增", "增加", "本次"))
        is_scale_hit = (
            any(k in p for k in ("应配置", "应配", "目前仅容纳", "现址拥有"))
            and any(k in p for k in ("现有", "仅有", "目前仅", "现状", "增加", "新增"))
            and any(k in p for k in ("教学班", "班额", "学位"))
        )
        if not (is_gap_hit or is_scale_hit):
            continue
        existing_cls = _first_match(r"(?:现有|仅有|目前仅容纳)[^\d\n]{0,8}(\d+)\s*(?:个)?(?:教学)?班", p)
        req_cls = _first_match(r"(?:应配置|应配)[^\d\n]{0,8}(\d+(?:\.\d+)?)\s*(?:个)?(?:教学)?班", p)
        gap_seats = _first_match(r"学位缺口[^\d\n]{0,6}(\d[\d,]*)\s*个?", p)
        target_cls = _first_match(r"(?:本次承担|提至|建设一所|办学规模)[^\d\n]{0,8}(\d+)\s*(?:个)?(?:教学)?班?", p)
        add_cls = _first_match(r"(?:应?增加|新增)[^\d\n]{0,12}?教学班\s*(\d+)\s*个|增加\s*(\d+)\s*个班额", p)
        ep = {
            "应配班数": _v(f"{req_cls}班" if req_cls else ""),
            "现有班数": _v(f"{existing_cls}班" if existing_cls else ""),
            "学位缺口": _v(f"{gap_seats}个" if gap_seats else ""),
            "本次承担/增量": _v(f"{target_cls}班" if target_cls else (f"+{add_cls}班" if add_cls else "")),
        }
        formula = "学位缺口 = 应配班数 − 半径内现有同学段班数"
        cond = f"现有：{ep['现有班数']}；应配：{ep['应配班数']}；本次：{ep['本次承担/增量']}"
        score = 3 + (1 if gap_seats else 0) + (1 if existing_cls else 0) + (1 if "规模需求" in heading else 0)
        return (score, loc, p[:240], ep, formula, cond)
    return None


def _extract_r06(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    sec_blob = "\n".join(paras)
    if "教职工" not in sec_blob:
        return None
    if not (
        "国办发〔2001〕74号" in sec_blob
        or ("教师" in sec_blob and "职工" in sec_blob and ("每班" in sec_blob or "编制" in sec_blob))
    ):
        return None

    t_per_cls = _first_match(r"教师\s*(\d+(?:\.\d+)?(?:\s*[-—~]\s*\d+(?:\.\d+)?)?)\s*人?", sec_blob)
    w_per_cls = _first_match(r"职工\s*(\d+(?:\.\d+)?(?:\s*[-—~]\s*\d+(?:\.\d+)?)?)\s*人?", sec_blob)
    addon = _first_match(r"增加\s*(\d+(?:\.\d+)?\s*[%％])[^。\n]{0,16}(?:附加|余量)?", sec_blob)
    total_staff = ""
    m_tot = re.findall(r"(?:共计(?:配置)?教职工[^=\n]{0,30}=\s*|共计(?:配置)?教职工[^\d=\n]{0,12})(\d{1,4})\s*人", sec_blob)
    if m_tot:
        total_staff = f"{m_tot[-1]}人"
    classes = _first_match(r"[×x*]\s*(\d+)\s*=\s*\d+\s*人", sec_blob)

    matched_paras = [p for p in paras if "教职工" in p]
    excerpt = "；".join(matched_paras[:2])[:240]
    ep = {
        "教师每班": _v(f"{t_per_cls}人/班" if t_per_cls else ""),
        "职工每班": _v(f"{w_per_cls}人/班" if w_per_cls else ""),
        "附加比例": _v(addon),
        "班数": _v(f"{classes}班" if classes else ""),
        "核定教职工总数": _v(total_staff),
    }
    formula = f"教职工编制 = ({ep['教师每班']} + {ep['职工每班']}) × {ep['班数']} × (1 + {ep['附加比例']})"
    cond = f"教师：{ep['教师每班']}，职工：{ep['职工每班']}，附加：{ep['附加比例']}，核定总数：{ep['核定教职工总数']}"
    score = 4 + (2 if "教职工" in heading else 0)
    return (score, loc, excerpt, ep, formula, cond)


def _find_bracket_col_idx(tbl: List[List[str]]) -> Tuple[int, str]:
    """Identify the class-count bracket column (e.g. 12班, 24班, 36班) in a standard quota table."""
    if not tbl:
        return -1, ""
    scan_rows = tbl[:2]
    for r in scan_rows:
        for idx, cell in enumerate(r):
            m = re.search(r"(\d+\s*班)", str(cell or ""))
            if m:
                return idx, re.sub(r"\s+", "", m.group(1))
    return -1, ""


def _extract_r07(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    best_tbl_hit: Optional[Tuple[int, str, str, Dict[str, str], str, str]] = None
    for tbl in tables:
        if len(tbl) < 3:
            continue
        joined = "\n".join(_table_text_rows(tbl))
        has_teach = ("主要教学用房" in joined or "应建教学用房" in joined)
        has_office = ("办公及管理用房" in joined or "办公管理用房" in joined)
        has_life = "生活服务用房" in joined
        if not (has_teach and has_office and has_life):
            continue

        col_idx, bracket = _find_bracket_col_idx(tbl)
        teach_val = ""
        office_val = ""
        life_val = ""
        total_val = ""
        for row in tbl[1:]:
            row_txt = " ".join(str(c or "") for c in row[:3])
            val = str(row[col_idx]).strip() if (col_idx >= 0 and col_idx < len(row)) else ""
            if not re.fullmatch(r"\d[\d,]*(?:\.\d+)?", val):
                # Fallback to last numeric cell in row
                num_cells = [str(c).strip() for c in row[1:] if re.fullmatch(r"\d[\d,]*(?:\.\d+)?", str(c).strip())]
                val = num_cells[-1] if num_cells else ""
            if any(k in row_txt for k in ("主要教学用房", "应建教学用房")):
                teach_val = val
            elif "办公" in row_txt and "用房" in row_txt:
                office_val = val
            elif "生活服务用房" in row_txt:
                life_val = val
            elif "合计" in row_txt or "总建筑面积" in row_txt:
                total_val = val

        ep = {
            "班数档位": _v(bracket),
            "主要教学用房": _v(f"{teach_val}㎡" if teach_val else ""),
            "办公管理用房": _v(f"{office_val}㎡" if office_val else ""),
            "生活服务用房": _v(f"{life_val}㎡" if life_val else ""),
            "标准总建筑面积": _v(f"{total_val}㎡" if total_val else ""),
        }
        formula = f"标准建筑面积 = {ep['主要教学用房']} + {ep['办公管理用房']} + {ep['生活服务用房']}"
        cond = f"{ep['班数档位']}档标准：合计 {ep['标准总建筑面积']}"
        hdr_txt = " ".join(str(c or "") for c in tbl[0])
        score = 5 + (2 if any(k in heading for k in ("建设标准", "用房")) else 0)
        if "建筑面积" in hdr_txt or "应建教学用房" in joined or "k=" in joined.lower():
            score += 3
        if "单轨周课时" in hdr_txt or "课程" in hdr_txt:
            score -= 2
        cand = (score, loc, _table_snippet(tbl), ep, formula, cond)
        if best_tbl_hit is None or cand[0] > best_tbl_hit[0]:
            best_tbl_hit = cand

    if best_tbl_hit is not None:
        return best_tbl_hit

    for p in paras:
        if "主要教学用房" in p and "生活服务用房" in p and "标准建筑面积" in p:
            bracket = _first_match(r"(\d+\s*班)", p)
            total_val = _first_match(r"标准建筑面积[^\d\n]{0,8}(\d[\d,]*(?:\.\d+)?)\s*(?:㎡|m2|平方米)", p)
            ep = {
                "班数档位": _v(bracket.replace(" ", "") if bracket else ""),
                "主要教学用房": "待提取",
                "办公管理用房": "待提取",
                "生活服务用房": "待提取",
                "标准总建筑面积": _v(f"{total_val}㎡" if total_val else ""),
            }
            formula = "标准建筑面积 = 主要教学用房 + 办公管理用房 + 生活服务用房"
            cond = f"{ep['班数档位']}档标准：合计 {ep['标准总建筑面积']}"
            return (2, loc, p[:240], ep, formula, cond)
    return None


def _extract_r08(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for tbl in tables:
        if len(tbl) < 3:
            continue
        joined = "\n".join(_table_text_rows(tbl))
        if not ("体育用地" in joined and "绿化用地" in joined):
            continue
        # Avoid picking comparison tables in Ch4 when a dedicated standard table in Ch3 exists
        col_idx, bracket = _find_bracket_col_idx(tbl)
        hdr_txt = " ".join(str(c or "") for c in tbl[0])
        is_compare_tbl = "本项目" in hdr_txt or "偏差" in hdr_txt
        # If comparison table has "建设标准" column, pick that column
        if is_compare_tbl:
            for ci, hcell in enumerate(tbl[0]):
                if "建设标准" in str(hcell or ""):
                    col_idx = ci
                    break
        base_val = sport_val = green_val = road_val = total_val = ""
        for row in tbl[1:]:
            row_txt = " ".join(str(c or "") for c in row[:3])
            val = str(row[col_idx]).strip() if (0 <= col_idx < len(row)) else ""
            if not re.fullmatch(r"\d[\d,]*(?:\.\d+)?", val):
                num_cells = [str(c).strip() for c in row[1:] if re.fullmatch(r"\d[\d,]*(?:\.\d+)?", str(c).strip())]
                val = num_cells[0] if num_cells else ""
            if "建筑用地" in row_txt or "基底" in row_txt:
                base_val = val
            elif "体育用地" in row_txt:
                sport_val = val
            elif "绿化用地" in row_txt:
                green_val = val
            elif "道路" in row_txt or "广场" in row_txt:
                road_val = val
            elif "合计" in row_txt:
                if val:
                    unit = "ha" if ("公顷" in row_txt or "公顷" in " ".join(str(x) for x in row) or float(val.replace(",", "")) < 100) else "㎡"
                    total_val = f"{val} {unit}"

        # In Ch4 comparison tables, header sometimes contains stale bracket text; check prose in section for true class bracket
        if is_compare_tbl:
            prose_br = _first_match(r"(\d+\s*班)(?:小学|初中|高中|完全中学)?的?用地标准", "\n".join(paras))
            if prose_br:
                bracket = prose_br.replace(" ", "")

        ep = {
            "班数档位": _v(bracket),
            "建筑用地(基底)": _v(f"{base_val}㎡" if base_val else ""),
            "体育用地": _v(f"{sport_val}㎡" if sport_val else ""),
            "绿化用地": _v(f"{green_val}㎡" if green_val else ""),
            "道路广场停车场": _v(f"{road_val}㎡" if road_val else ""),
            "标准建设用地合计": _v(total_val),
        }
        formula = f"标准建设用地 = {ep['建筑用地(基底)']} + {ep['体育用地']} + {ep['绿化用地']} + {ep['道路广场停车场']}"
        cond = f"{ep['班数档位']}档标准：合计 {ep['标准建设用地合计']}"
        score = 3 if is_compare_tbl else 6
        if any(k in heading for k in ("建设标准", "用房")):
            score += 2
        return (score, loc, _table_snippet(tbl), ep, formula, cond)

    for p in paras:
        if "体育用地" in p and "绿化用地" in p and ("建筑用地" in p or "建筑基底" in p):
            bracket = _first_match(r"(\d+\s*班)", p)
            total_ha = _first_match(r"(\d+(?:\.\d+)?\s*(?:公顷|ha))", p, re.I)
            ep = {
                "班数档位": _v(bracket.replace(" ", "") if bracket else ""),
                "建筑用地(基底)": "待提取",
                "体育用地": "待提取",
                "绿化用地": "待提取",
                "道路广场停车场": "待提取",
                "标准建设用地合计": _v(total_ha),
            }
            formula = "标准建设用地 = 建筑用地(基底) + 体育用地 + 绿化用地 + 道路广场停车场"
            cond = f"{ep['班数档位']}档标准：合计 {ep['标准建设用地合计']}"
            return (2, loc, p[:240], ep, formula, cond)
    return None


def _extract_r09(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for p in paras:
        if "容积率" not in p:
            continue
        if not any(k in p for k in ("上限", "规划条件", "初审意见", "使用权面积", "占地面积", "用地面积")):
            continue
        far = _first_match(r"容积率(?:上限)?[：:为约为\s]*(\d+(?:\.\d+)?)", p)
        land = _first_match(r"(?:规划用地面积|用地面积|使用权面积|占地面积)[：:为约为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:公顷|ha|㎡|m2|平方米))", p, re.I)
        above_cap = _first_match(r"地上(?:建筑)?面积(?:上限)?(?:为)?[：:为约为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:㎡|m2|平方米))", p, re.I)
        if not far:
            continue
        ep = {
            "容积率上限": far,
            "规划用地面积": _v(land),
            "地上建面上限": _v(above_cap),
        }
        formula = f"地上建面上限 = {ep['规划用地面积']} × {far}"
        cond = f"容积率：{far}；地上建面上限：{ep['地上建面上限']}"
        score = 3 + (1 if above_cap else 0) + (1 if land else 0) + (1 if "用地规模" in heading or "人防" in heading else 0)
        return (score, loc, p[:240], ep, formula, cond)
    return None


def _extract_r10(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    sec_blob = "\n".join(paras)
    if "人防" not in sec_blob:
        return None
    for p in paras:
        if "人防" not in p:
            continue
        has_ratio = bool(re.search(r"人防[^。\n]{0,24}(\d+(?:\.\d+)?\s*[%％])", p) or ("人防" in p and re.search(r"(\d+(?:\.\d+)?\s*[%％])", p) and "地上" in p))
        has_rule = any(k in p for k in ("京人防发", "应建人防", "应建防空地下室", "人防工程面积", "易地建设"))
        if not (has_ratio or has_rule):
            continue
        ratio = _first_match(r"(?:地上建筑面积的?|不小于地上建筑面积|指标不小于地上建筑面积)\s*(\d+(?:\.\d+)?\s*[%％])", p)
        if not ratio and has_ratio:
            ratio = _first_match(r"(\d+(?:\.\d+)?\s*[%％])", p)
        far_cond = _first_match(r"(容积率\s*[r≤<>＝=]+\s*\d+(?:\.\d+)?)", p)
        rf_area = _first_match(r"(?:应建)?人防(?:工程)?面积(?:为)?[：:为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:㎡|m2|平方米))", p, re.I)
        if not rf_area:
            rf_area = _first_match(r"人防面积(?:为)?[：:\s]*(?:\d+\s*[×x*]\s*\d+[%％]\s*=\s*)?(\d[\d,]*(?:\.\d+)?\s*(?:㎡|m2|平方米))", p, re.I)
        mode = ""
        if "易地建设" in sec_blob:
            mode = "易地建设（免收）" if "免" in sec_blob else "易地建设"
        elif "单独配建" in sec_blob or "人防面积" in sec_blob:
            mode = "项目内配建"
        ep = {
            "人防配建比例": _v(ratio),
            "容积率条件": _v(far_cond),
            "应建人防面积": _v(rf_area),
            "建设方式": _v(mode),
        }
        formula = f"人防面积 ≥ 地上建筑面积 × {ep['人防配建比例']}"
        cond = f"容积率条件：{ep['容积率条件']}；应建：{ep['应建人防面积']}；方式：{ep['建设方式']}"
        score = 3 + (2 if "人防" in heading else 0) + (1 if ratio else 0)
        return (score, loc, sec_blob[:240], ep, formula, cond)
    return None


def _extract_r11(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    sec_blob = "\n".join(paras)
    if not any(k in sec_blob for k in ("停车位", "停车配建", "机动车停车")):
        return None
    if not any(k in sec_blob for k in ("教职工", "DB11/T", "车位", "汽车库")):
        return None
    if not any(k in sec_blob for k in ("百教职工", "DB11/T", "40m2/辆", "40㎡/辆", "车位/")):
        return None
    indicator = _first_match(r"每百教职工[^。\n]{0,8}?(\d+(?:[-—~]\d+)?\s*个?车位)", sec_blob)
    if not indicator:
        indicator = _first_match(r"(\d+(?:[-—~]\d+)?\s*车位/百教职工)", sec_blob)
    per_stall = _first_match(r"(?:汽车库|单车位)[^。\n]{0,16}?(\d+(?:\.\d+)?\s*(?:㎡|m2|平方米)/辆)", sec_blob, re.I)
    stalls = _first_match(r"(?:设置停车位|停车位)[^。\n]{0,20}?(\d+\s*辆)", sec_blob)
    garage = _first_match(r"(?:停车库面积|车库面积)[^。\n]{0,20}?(\d[\d,]*(?:\.\d+)?\s*(?:㎡|m2|平方米))", sec_blob, re.I)
    ep = {
        "百教职工配建指标": _v(f"{indicator}/百教职工" if indicator and "百教职工" not in indicator else indicator),
        "单车位面积": _v(per_stall),
        "配建停车位": _v(stalls),
        "车库面积": _v(garage),
    }
    formula = f"停车位 = ⌈教职工基数 ÷ 100 × {ep['百教职工配建指标']}⌉；车库面积 = 停车位 × {ep['单车位面积']}"
    cond = f"配建指标：{ep['百教职工配建指标']}；单车位：{ep['单车位面积']}；车位：{ep['配建停车位']}"
    score = 4 + (2 if "停车" in heading else 0)
    return (score, loc, sec_blob[:240], ep, formula, cond)


def _extract_r12(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    sec_blob = "\n".join(paras)
    if "设备用房" not in sec_blob and "设备机房" not in sec_blob:
        return None
    for p in paras:
        if "设备用房" not in p and "设备机房" not in p:
            continue
        if not (re.search(r"\d+(?:\.\d+)?\s*[%％]", p) or "京教建〔2022〕2号" in p):
            continue
        ratio = _first_match(r"总建筑面积的?\s*(\d+(?:\.\d+)?\s*[%％])", sec_blob)
        if not ratio:
            ratio = _first_match(r"(\d+(?:\.\d+)?\s*[%％])", p)
        area = _first_match(r"设备(?:用房|机房)(?:的?(?:使用|建筑)?面积)?(?:为)?[：:\s]*(?:\d[\d,]*(?:\.\d+)?\s*[×x*]\s*\d+(?:\.\d+)?[%％]\s*=\s*)?(\d[\d,]*(?:\.\d+)?\s*(?:㎡|m2|平方米))", sec_blob, re.I)
        ep = {
            "占比上限": _v(ratio),
            "设备用房面积": _v(area),
        }
        formula = f"设备用房面积 ≤ 总建筑面积 × {ep['占比上限']}"
        cond = f"占比上限：{ep['占比上限']}；测算面积：{ep['设备用房面积']}"
        score = 4 + (2 if "设备用房" in heading else 0)
        return (score, loc, sec_blob[:240], ep, formula, cond)
    return None


def _extract_r13(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    sec_blob = "\n".join(paras)
    has_press = bool(re.search(r"MPa", sec_blob, re.I) or "分区供水" in sec_blob or "水压" in sec_blob)
    has_pump = ("变频" in sec_blob or "加压" in sec_blob)
    has_direct = any(k in sec_blob for k in ("直供", "直接供水", "直接供给"))
    if not (has_press and has_pump and has_direct):
        return None
    if not any(k in sec_blob for k in ("给水", "生活用水", "MPa", "Mpa")):
        return None

    mpa = _first_match(r"(\d+(?:\.\d+)?\s*MPa)", sec_blob, re.I)
    direct_zone = _first_match(r"(?:直供区|低区)[：:\s（(]*([^）)。；\n]{2,26})", sec_blob)
    if not direct_zone:
        direct_zone = _first_match(r"利用市政水压直接供给([^，。；\n]{2,26})", sec_blob)
    if not direct_zone:
        direct_zone = _first_match(r"([^，。；\n、]{2,20})均?利用市政水压直接供", sec_blob)
    if not direct_zone:
        direct_zone = _first_match(r"([^，。；\n]{2,20}?)(?:采用|由)(?:市政|城市自来水)?(?:水压)?直[接]?供", sec_blob)
    direct_zone = re.sub(r"^[，。、；：\s（()）]+|[，。、；：\s]+$", "", direct_zone or "")
    boost_zone = _first_match(r"(?:加压区|高区)[：:\s（(]*([^）)。；\n]{2,26})", sec_blob)
    if not boost_zone:
        boost_zone = _first_match(r"供给([^，。；\n]{2,16})的生活给水", sec_blob)
    if not boost_zone:
        boost_zone = _first_match(r"([^，。；\n]{2,20}?)(?:采用|由)[^，。；\n]{0,12}?变频", sec_blob)
    boost_zone = re.sub(r"^[，。、；：\s（()）]+|[，。、；：\s]+$", "", boost_zone or "")
    matched = [p for p in paras if any(k in p for k in ("直供", "直接供", "变频", "MPa", "Mpa", "分区"))]
    ep = {
        "市政供水压力": _v(mpa),
        "直供范围": _v(direct_zone),
        "变频加压范围": _v(boost_zone),
    }
    formula = "直供层数 = ⌊(市政水头 - 10) ÷ 4⌋ + 1（0.1MPa ≈ 10m 水头），其余变频加压"
    cond = f"市政水压：{ep['市政供水压力']}；直供：{ep['直供范围']}；加压：{ep['变频加压范围']}"
    score = 4 + (2 if "给水" in heading else 0) + (1 if mpa else 0)
    return (score, loc, "；".join(matched[:2])[:240], ep, formula, cond)


def _extract_r14(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    sec_blob = "\n".join(paras)
    daily_val = ""
    hourly_val = ""
    unforeseen = ""
    kh_vals: List[str] = []
    excerpt = ""
    score = 0

    for tbl in tables:
        joined = "\n".join(_table_text_rows(tbl))
        has_quota = any(k in joined for k in ("日用水定额", "用水量标准", "用水定额"))
        has_daily = any(k in joined for k in ("最高日用水量", "最大日用水量", "日用水量"))
        has_hourly = any(k in joined for k in ("最大时用水量", "小时最大"))
        if not (has_quota and has_daily and has_hourly):
            continue
        excerpt = _table_snippet(tbl)
        score = max(score, 5)
        hdr = [str(c or "") for c in tbl[0]]
        d_col = next((i for i, h in enumerate(hdr) if "最高日" in h or "最大日" in h or "日用水量" in h), -1)
        h_col = next((i for i, h in enumerate(hdr) if "最大时" in h or "小时最大" in h), -1)
        kh_col = next((i for i, h in enumerate(hdr) if "变化系数" in h or "时变系数" in h), -1)
        sub_row_offset = 0
        if len(tbl) > 1 and any(k in " ".join(str(c or "") for c in tbl[1]) for k in ("数量", "单位")):
            if len(tbl[1]) > len(hdr):
                sub_row_offset = len(tbl[1]) - len(hdr)
        for row in tbl[1:]:
            rtxt = " ".join(str(c or "") for c in row)
            if any(k in rtxt for k in ("数量", "单位")) and not any(re.fullmatch(r"\d+(?:\.\d+)?", str(c).strip()) for c in row):
                continue
            shift = (len(row) - len(hdr)) if len(row) > len(hdr) else sub_row_offset
            eff_kh_col = kh_col + shift if (kh_col >= 2 and shift > 0) else kh_col
            eff_d_col = d_col + shift if (d_col >= 2 and shift > 0) else d_col
            eff_h_col = h_col + shift if (h_col >= 2 and shift > 0) else h_col
            if "未预见" in rtxt or "不可预见" in rtxt:
                m_pct = re.search(r"(\d+(?:\.\d+)?\s*[%％])", rtxt)
                if m_pct:
                    unforeseen = m_pct.group(1)
            if 0 <= eff_kh_col < len(row):
                kv = str(row[eff_kh_col]).strip()
                if re.fullmatch(r"\d+(?:\.\d+)?", kv) and kv not in kh_vals:
                    kh_vals.append(kv)
            if any(k in row[0:3] for k in ("合计", "总计", "总  计")) or any(k in " ".join(str(c) for c in row[:3]) for k in ("合计", "总计", "总  计")):
                nums = [str(c).strip() for c in row if re.fullmatch(r"\d+(?:\.\d+)?", str(c).strip())]
                if 0 <= eff_d_col < len(row) and re.fullmatch(r"\d+(?:\.\d+)?", str(row[eff_d_col]).strip()):
                    daily_val = f"{row[eff_d_col].strip()}m³/d"
                elif len(nums) >= 2:
                    daily_val = f"{nums[-2]}m³/d"
                if 0 <= eff_h_col < len(row) and re.fullmatch(r"\d+(?:\.\d+)?", str(row[eff_h_col]).strip()):
                    hourly_val = f"{row[eff_h_col].strip()}m³/h"
                elif len(nums) >= 1:
                    hourly_val = f"{nums[-1]}m³/h"

    if not daily_val:
        daily_val = _first_match(r"(?:最高日|最大日)(?:生活)?用水量[：:为约为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:m3/d|m³/d|m3|m³|立方米))", sec_blob, re.I)
    if not hourly_val:
        hourly_val = _first_match(r"最大时(?:生活)?用水量[：:为约为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:m3/h|m³/h|m3|m³|立方米))", sec_blob, re.I)
    if not unforeseen:
        unforeseen = _first_match(r"(?:未预见|不可预见)[^\d\n]{0,10}(\d+(?:\.\d+)?\s*[%％])", sec_blob)

    if not excerpt:
        for p in paras:
            if ("最高日用水量" in p or "最大日用水量" in p or "最高日生活用水量" in p) and ("最大时用水量" in p or "最大时生活用水量" in p):
                excerpt = p[:240]
                score = max(score, 3)
                break

    if not excerpt:
        return None
    if "生活" in heading or "给水" in heading:
        score += 2
    ep = {
        "最高日用水量": _v(daily_val),
        "最大时用水量": _v(hourly_val),
        "小时变化系数Kh": _v(" / ".join(kh_vals) if kh_vals else ""),
        "不可预见比例": _v(unforeseen),
    }
    formula = f"最高日用水量 = Σ(用水单位数量 × 日定额) × (1 + {ep['不可预见比例']})；最大时用水量 = Σ(日用水量 ÷ 用水时间 × Kh) × (1 + {ep['不可预见比例']})"
    cond = f"最高日：{ep['最高日用水量']}；最大时：{ep['最大时用水量']}；Kh：{ep['小时变化系数Kh']}；不可预见：{ep['不可预见比例']}"
    return (score, loc, excerpt, ep, formula, cond)


def _extract_r14b(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    for p in paras:
        if not any(k in p for k in ("最高日排水量", "最大日排水量", "排水量标准同给水", "排水系数")):
            continue
        coef = _first_match(r"排水系数取?\s*(\d+(?:\.\d+)?)", p)
        if not coef:
            coef = _first_match(r"(\d+(?:\.\d+)?\s*[%％])", p)
        if not coef:
            continue
        daily_dr = _first_match(r"(?:最高日|最大日)排水量[：:为约为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:m3/d|m³/d|m3|m³|立方米))", p, re.I)
        hourly_dr = _first_match(r"最大时排水量[：:为约为\s]*(\d[\d,]*(?:\.\d+)?\s*(?:m3/h|m³/h|m3|m³|立方米))", p, re.I)
        ep = {
            "排水折减系数": coef,
            "最高日排水量": _v(daily_dr),
            "最大时排水量": _v(hourly_dr),
        }
        formula = f"最高日排水量 = 最高日生活用水量 × {coef}"
        cond = f"折减系数：{coef}；最高日排水量：{ep['最高日排水量']}" + (f"；最大时：{hourly_dr}" if hourly_dr else "")
        score = 4 + (2 if "排水" in heading else 0)
        return (score, loc, p[:240], ep, formula, cond)
    return None


def _extract_r15_section(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Dict[str, Any]]:
    """Extract HVAC heating/cooling load indicators & totals from a single section if grounded."""
    sec_blob = "\n".join(paras)
    school_ctx = any(k in blob for k in ("教学楼", "教学", "中学", "小学", "学校", "地下体育", "学生", "报告厅", "行政楼"))
    has_load_kw = any(k in blob for k in ("冷负荷", "热负荷", "采暖热指标", "供暖面积", "制冷面积"))
    if not has_load_kw:
        return None

    cool_idx = ""
    cool_kw = ""
    heat_idx = ""
    heat_kw = ""
    excerpts: List[str] = []

    # 1. Check tables with kW load columns
    for tbl in tables:
        joined = "\n".join(_table_text_rows(tbl))
        if not re.search(r"kW", joined, re.I):
            continue
        if not any(k in joined for k in ("冷负荷", "热负荷")):
            continue
        excerpts.append(_table_snippet(tbl))
        # Parse dual or single table sections (e.g. 表611 has two header rows inside one table)
        cur_mode = ""
        hdr_idx_col = -1
        hdr_kw_col = -1
        for row in tbl:
            rtxt = " ".join(str(c or "") for c in row)
            if "冷负荷" in rtxt or "制冷" in rtxt or "热负荷" in rtxt or "供暖" in rtxt or "采暖" in rtxt:
                if "冷负荷" in rtxt or "制冷" in rtxt:
                    cur_mode = "cool"
                elif "热负荷" in rtxt or "供暖" in rtxt or "采暖" in rtxt:
                    cur_mode = "heat"
                hdr_idx_col = next((i for i, c in enumerate(row) if "指标" in str(c or "") or "W/m" in str(c or "").lower()), -1)
                hdr_kw_col = next((i for i, c in enumerate(row) if "kW" in str(c or "") or "kw" in str(c or "").lower()), -1)
                continue
            if any(k in rtxt for k in ("合计", "新建合计", "总计")):
                val = str(row[hdr_kw_col]).strip() if (0 <= hdr_kw_col < len(row)) else ""
                if not re.fullmatch(r"\d+(?:\.\d+)?", val):
                    nums = [str(c).strip() for c in row if re.fullmatch(r"\d+(?:\.\d+)?", str(c).strip())]
                    val = nums[-1] if nums else ""
                if val:
                    if cur_mode == "cool" or "冷负荷" in joined and "热负荷" not in joined:
                        cool_kw = f"{val} kW"
                    elif cur_mode == "heat" or "热负荷" in joined and "冷负荷" not in joined:
                        heat_kw = f"{val} kW"
            elif 0 <= hdr_idx_col < len(row):
                iv = str(row[hdr_idx_col]).strip()
                if re.fullmatch(r"\d+(?:\.\d+)?", iv):
                    if cur_mode == "cool" and not cool_idx:
                        cool_idx = f"{iv} W/m2"
                    elif cur_mode == "heat" and not heat_idx:
                        heat_idx = f"{iv} W/m2"
            if 0 <= hdr_kw_col < len(row) and not any(k in rtxt for k in ("合计", "总计")):
                kv = str(row[hdr_kw_col]).strip()
                if re.fullmatch(r"\d+(?:\.\d+)?", kv):
                    if cur_mode == "cool" and not cool_kw:
                        cool_kw = f"{kv} kW"
                    elif cur_mode == "heat" and not heat_kw:
                        heat_kw = f"{kv} kW"

    # 2. Check prose for kW + optional W/㎡
    for p in paras:
        if not re.search(r"\d+(?:\.\d+)?\s*kW", p, re.I):
            continue
        if not any(k in p for k in ("冷负荷", "热负荷", "采暖", "空调")):
            continue
        excerpts.append(p[:200])
        mc = re.search(r"冷负荷[^。\n]{0,16}?(\d[\d,]*(?:\.\d+)?\s*kW)(?:\s*[（(]\s*(\d+(?:\.\d+)?\s*(?:W/㎡|W/m2))\s*[）)])?", p, re.I)
        if mc:
            cool_kw = cool_kw or re.sub(r"\s+", " ", mc.group(1))
            if mc.group(2):
                cool_idx = cool_idx or mc.group(2)
        mh = re.search(r"(?:总)?热负荷[^。\n]{0,16}?(\d[\d,]*(?:\.\d+)?\s*kW)(?:\s*[（(]\s*(\d+(?:\.\d+)?\s*(?:W/㎡|W/m2))\s*[）)])?", p, re.I)
        if mh:
            heat_kw = heat_kw or re.sub(r"\s+", " ", mh.group(1))
            if mh.group(2):
                heat_idx = heat_idx or mh.group(2)
        mhi = re.search(r"(?:采暖|供暖)热?指标[：:\s]*(\d+(?:\.\d+)?\s*(?:W/㎡|W/m2))", p, re.I)
        if mhi:
            heat_idx = heat_idx or mhi.group(1)
        mci = re.search(r"(?:空调|供冷)冷?指标[：:\s]*(\d+(?:\.\d+)?\s*(?:W/㎡|W/m2))", p, re.I)
        if mci:
            cool_idx = cool_idx or mci.group(1)

    if not (cool_kw or heat_kw or (school_ctx and (cool_idx or heat_idx))):
        return None

    return {
        "loc": loc,
        "heading": heading,
        "excerpt": "；".join(excerpts)[:240],
        "cool_idx": cool_idx,
        "cool_kw": cool_kw,
        "heat_idx": heat_idx,
        "heat_kw": heat_kw,
    }


def _extract_r15(
    heading: str, loc: str, paras: List[str], tables: List[Any], blob: str
) -> Optional[Tuple[int, str, str, Dict[str, str], str, str]]:
    res = _extract_r15_section(heading, loc, paras, tables, blob)
    if not res:
        return None
    ep = {
        "冷负荷指标": _v(res["cool_idx"]),
        "总冷负荷": _v(res["cool_kw"]),
        "热负荷指标": _v(res["heat_idx"]),
        "总热负荷": _v(res["heat_kw"]),
    }
    formula = f"冷负荷 = 供冷建面 × {ep['冷负荷指标']}；热负荷 = 供暖建面 × {ep['热负荷指标']}"
    cond = f"总冷负荷：{ep['总冷负荷']}（指标 {ep['冷负荷指标']}）；总热负荷：{ep['总热负荷']}（指标 {ep['热负荷指标']}）"
    score = sum(1 for k in ("cool_idx", "cool_kw", "heat_idx", "heat_kw") if res[k])
    if any(k in heading for k in ("暖通", "冷热源", "采暖", "空调")):
        score += 2
    return (score, loc, res["excerpt"], ep, formula, cond)


RULE_SPECS: List[Dict[str, Any]] = [
    {
        "rule_code": "R01",
        "name": "学校服务半径",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "hard_cap",
        "formula_expr": "服务半径 ≤ 服务半径上限",
        "inputs": ["学校学段", "是否寄宿"],
        "condition_expr": "依据学校学段与寄宿条件确定服务半径上限",
        "basis_clause": "京教建〔2018〕11号, 3.1",
        "basis_hints": ["京教建〔2018〕11号", "办学条件标准"],
        "extractor": _extract_r01,
    },
    {
        "rule_code": "R02",
        "name": "服务人口",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "formula",
        "formula_expr": "服务人口 = Σ(居住区户数 × 户均人口)",
        "inputs": ["居住区户数清单", "户均人口系数"],
        "condition_expr": "按各居住区户数与户均人口指标测算",
        "basis_clause": "表3-1",
        "basis_hints": ["居住公共服务设施配置指标"],
        "extractor": _extract_r02,
    },
    {
        "rule_code": "R03",
        "name": "学位需求",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "formula",
        "formula_expr": "学位需求 = 服务人口 × 学段人口占比",
        "inputs": ["服务人口", "学段人口占比"],
        "condition_expr": "按对应学段人口占比/千人指标测算",
        "basis_clause": "3.2",
        "basis_hints": ["居住公共服务设施配置指标"],
        "extractor": _extract_r03,
    },
    {
        "rule_code": "R04",
        "name": "应配教学班数",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "formula",
        "formula_expr": "应配班数 = ⌈学位需求 ÷ 班额上限⌉",
        "inputs": ["学位需求", "班额上限"],
        "condition_expr": "按学段法定班额上限换算",
        "basis_clause": "京教建〔2018〕11号, 3.2",
        "basis_hints": ["京教建〔2018〕11号", "办学条件标准"],
        "extractor": _extract_r04,
    },
    {
        "rule_code": "R05",
        "name": "学位缺口与本次承担",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "formula",
        "formula_expr": "学位缺口 = 应配班数 − 半径内现有同学段班数",
        "inputs": ["应配班数", "半径内现有同学段班数", "本次承担班数"],
        "condition_expr": "结合规划限定指标确定本次承担规模",
        "basis_clause": "3.2",
        "basis_hints": [],
        "extractor": _extract_r05,
    },
    {
        "rule_code": "R06",
        "name": "教职工编制定额",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "formula",
        "formula_expr": "教职工编制 = (教师/班 + 职工/班) × 班数 × (1 + 附加比例)",
        "inputs": ["班数", "教师/班", "职工/班", "附加比例"],
        "condition_expr": "按城乡/学段教职工编制标准及附加比例测算",
        "basis_clause": "国办发〔2001〕74号, 3.2",
        "basis_hints": ["国办发〔2001〕74号", "教职工编制"],
        "extractor": _extract_r06,
    },
    {
        "rule_code": "R07",
        "name": "标准建筑面积",
        "chapter": "第3章",
        "discipline": "建筑",
        "rule_type": "interpolation",
        "formula_expr": "标准建筑面积 = 主要教学用房 + 办公管理用房 + 生活服务用房",
        "inputs": ["学校学段", "教学班数"],
        "condition_expr": "按学校学段及对应班数档位查表确定",
        "basis_clause": "京教建〔2018〕11号, 表3-2",
        "basis_hints": ["京教建〔2018〕11号", "办学条件标准", "建标109"],
        "extractor": _extract_r07,
    },
    {
        "rule_code": "R08",
        "name": "标准建设用地",
        "chapter": "第3章",
        "discipline": "建筑",
        "rule_type": "interpolation",
        "formula_expr": "标准建设用地 = 建筑用地(基底) + 体育用地 + 绿化用地 + 道路广场停车场",
        "inputs": ["学校学段", "教学班数"],
        "condition_expr": "按学校学段及对应班数档位查表确定",
        "basis_clause": "表3-2/表4-3",
        "basis_hints": ["京教建〔2018〕11号", "办学条件标准", "建标109"],
        "extractor": _extract_r08,
    },
    {
        "rule_code": "R09",
        "name": "地上建面上限",
        "chapter": "第3章",
        "discipline": "建筑",
        "rule_type": "hard_cap",
        "formula_expr": "地上建面上限 = 规划用地面积 × 容积率上限",
        "inputs": ["规划用地面积", "容积率上限"],
        "condition_expr": "受规划条件容积率控制",
        "basis_clause": "规划条件, 3.2/3.3",
        "basis_hints": [],
        "extractor": _extract_r09,
    },
    {
        "rule_code": "R10",
        "name": "人防工程面积",
        "chapter": "第3章",
        "discipline": "结构",
        "rule_type": "formula",
        "formula_expr": "人防面积 ≥ 地上建筑面积 × 配建比例",
        "inputs": ["地上建筑面积", "容积率", "配建比例"],
        "condition_expr": "按规划容积率及人防减免/易地政策执行",
        "basis_clause": "京人防发〔2020〕106号, 3.2",
        "basis_hints": ["京人防发〔2020〕106号", "人防工程"],
        "extractor": _extract_r10,
    },
    {
        "rule_code": "R11",
        "name": "机动车停车配建",
        "chapter": "第3章",
        "discipline": "建筑",
        "rule_type": "formula",
        "formula_expr": "停车位 = ⌈教职工基数 ÷ 100 × 百教职工配建指标⌉；车库面积 = 停车位 × 单车位面积",
        "inputs": ["教职工基数", "百教职工配建指标", "单车位面积指标"],
        "condition_expr": "按所在区域类别及百教职工停车指标配建",
        "basis_clause": "DB11/T 1813-2020, 3.2",
        "basis_hints": ["DB11/T 1813-2020", "DB11/T1813-2020", "机动车停车配建"],
        "extractor": _extract_r11,
    },
    {
        "rule_code": "R12",
        "name": "设备用房上限",
        "chapter": "第3章",
        "discipline": "综合",
        "rule_type": "hard_cap",
        "formula_expr": "设备用房面积 ≤ 总建筑面积 × 占比上限",
        "inputs": ["总建筑面积", "占比上限"],
        "condition_expr": "按学校功能建设标准上限比例控制",
        "basis_clause": "京教建〔2022〕2号, 3.2",
        "basis_hints": ["京教建〔2022〕2号", "功能建设标准"],
        "extractor": _extract_r12,
    },
    {
        "rule_code": "R13",
        "name": "生活给水分区",
        "chapter": "第5章",
        "discipline": "给排水",
        "rule_type": "threshold_branch",
        "formula_expr": "直供层数 = ⌊(市政水头 - 10) ÷ 4⌋ + 1（0.1MPa ≈ 10m 水头），其余变频加压",
        "inputs": ["市政供水压力(MPa)", "建筑层数"],
        "condition_expr": "低区市政直供，高区变频调速泵组加压供水",
        "basis_clause": "GB 50015, 5.2.5",
        "basis_hints": ["GB 50015", "GB50015", "建筑给水排水设计"],
        "extractor": _extract_r13,
    },
    {
        "rule_code": "R14",
        "name": "最高日与最大时用水量",
        "chapter": "第5章",
        "discipline": "给排水",
        "rule_type": "formula",
        "formula_expr": "最高日用水量 = Σ(用水单位数量 × 日定额) × (1 + 不可预见比例)；最大时用水量 = Σ(日用水量 ÷ 用水时间 × Kh) × (1 + 不可预见比例)",
        "inputs": ["分项用水单位数量", "日用水定额", "用水时间", "小时变化系数", "不可预见比例"],
        "condition_expr": "分项计量并计入不可预见水量",
        "basis_clause": "GB 50015, 表5-4",
        "basis_hints": ["GB 50015", "GB50015", "建筑给水排水设计"],
        "extractor": _extract_r14,
    },
    {
        "rule_code": "R14B",
        "name": "最高日排水量",
        "chapter": "第5章",
        "discipline": "给排水",
        "rule_type": "formula",
        "formula_expr": "最高日排水量 = 最高日生活用水量 × 排水折减系数",
        "inputs": ["最高日生活用水量", "排水折减系数"],
        "condition_expr": "按生活给水排水折减系数折算",
        "basis_clause": "GB 50015, 5.2.5",
        "basis_hints": ["GB 50015", "GB50015", "建筑给水排水设计"],
        "extractor": _extract_r14b,
    },
    {
        "rule_code": "R15",
        "name": "暖通冷热负荷",
        "chapter": "第5章",
        "discipline": "暖通",
        "rule_type": "exp_factor",
        "formula_expr": "冷负荷 = 供冷建面 × 冷负荷指标；热负荷 = 供暖建面 × 热负荷指标",
        "inputs": ["供冷建筑面积", "供暖建筑面积", "冷负荷指标", "热负荷指标"],
        "condition_expr": "按供冷/供暖建筑面积与单位负荷指标估算",
        "basis_clause": "5.2.6",
        "basis_hints": ["GB 50736", "GB50736", "供暖通风与空气调节"],
        "extractor": _extract_r15,
    },
]


def _lookup_basis_standard_id(conn, hints: List[str]) -> str:
    if not hints:
        return ""
    rows = conn.execute("SELECT id, name, code, code_norm FROM standards").fetchall()
    for hint in hints:
        hl = hint.upper().replace(" ", "")
        for r in rows:
            cn = (r["code_norm"] or "").upper()
            cd = (r["code"] or "").upper().replace(" ", "")
            nm = (r["name"] or "").upper()
            if (cn and hl in cn) or (cd and hl in cd) or (nm and hint in (r["name"] or "")):
                return r["id"]
    return ""


def format_rule_row(row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["inputs"] = json.loads(d.get("inputs_json") or "[]")
    except Exception:
        d["inputs"] = []
    try:
        d["extracted_params"] = json.loads(d.get("extracted_params_json") or "{}")
    except Exception:
        d["extracted_params"] = {}
    return d


def extract_derivation_rules_from_report(
    report_id: str,
    parsed: Dict[str, Any],
    db_path: str = DEFAULT_DB_PATH,
    use_ai: bool = False,
) -> List[Dict[str, Any]]:
    """Extract report-scoped derivation rules dynamically from parsed sections, optionally refined with AI."""
    init_db(db_path)
    sections = parsed.get("sections") or []
    now = utc_now()

    best_hits: Dict[str, Tuple[int, str, str, Dict[str, str], str, str]] = {}
    r15_parts: List[Dict[str, Any]] = []

    for sec in sections:
        heading = str(sec.get("heading") or "").strip()
        if sec.get("is_appendix") or heading == "封面与目录" or sec.get("canonical_section") == "sec.00":
            continue
        loc = _sec_loc(sec)
        paras = [_para_text(p) for p in (sec.get("paragraphs") or [])]
        paras = [p for p in paras if p]
        tables = sec.get("tables") or []
        if not paras and not tables:
            continue
        blob_parts = [heading, *paras]
        for tbl in tables:
            blob_parts.extend(_table_text_rows(tbl))
        blob = "\n".join(blob_parts)

        for spec in RULE_SPECS:
            rc = spec["rule_code"]
            if rc == "R15":
                r15_res = _extract_r15_section(heading, loc, paras, tables, blob)
                if r15_res:
                    r15_parts.append(r15_res)
                continue
            hit = spec["extractor"](heading, loc, paras, tables, blob)
            if hit:
                prev = best_hits.get(rc)
                if prev is None or hit[0] > prev[0]:
                    best_hits[rc] = hit

    # Merge R15 across HVAC sections (e.g. 冷热源 + 采暖系统 + 空调系统)
    if r15_parts:
        # Prefer 5.2.6 / 冷热源 / 暖通 / 采暖 / 空调 over 5.2.7 / 5.2.9 / sec.04
        def _r15_prio(item: Dict[str, Any]) -> Tuple[int, int]:
            l_str = f"{item['loc']} {item['heading']}"
            p_sec = 2 if ("5.2.6" in l_str or "暖通" in l_str or "冷热源" in l_str or "采暖" in l_str or "空调" in l_str) else 1
            has_idx = 1 if (item["cool_idx"] or item["heat_idx"]) else 0
            return (p_sec, has_idx)

        r15_parts.sort(key=_r15_prio, reverse=True)
        cool_idx = next((p["cool_idx"] for p in r15_parts if p["cool_idx"]), "")
        cool_kw = next((p["cool_kw"] for p in r15_parts if p["cool_kw"]), "")
        heat_idx = next((p["heat_idx"] for p in r15_parts if p["heat_idx"]), "")
        heat_kw = next((p["heat_kw"] for p in r15_parts if p["heat_kw"]), "")
        ep15 = {
            "冷负荷指标": _v(cool_idx),
            "总冷负荷": _v(cool_kw),
            "热负荷指标": _v(heat_idx),
            "总热负荷": _v(heat_kw),
        }
        formula15 = f"冷负荷 = 供冷建面 × {ep15['冷负荷指标']}；热负荷 = 供暖建面 × {ep15['热负荷指标']}"
        cond15 = f"总冷负荷：{ep15['总冷负荷']}（指标 {ep15['冷负荷指标']}）；总热负荷：{ep15['总热负荷']}（指标 {ep15['热负荷指标']}）"
        merged_loc = r15_parts[0]["loc"]
        merged_excerpt = "；".join(p["excerpt"] for p in r15_parts[:3] if p["excerpt"])[:240]
        best_hits["R15"] = (5, merged_loc, merged_excerpt, ep15, formula15, cond15)

    matched_entries: List[Tuple[Dict[str, Any], str, str, Dict[str, str], str, str]] = []
    for spec in RULE_SPECS:
        rc = spec["rule_code"]
        if rc in best_hits:
            _, src_loc, src_excerpt, ep, f_expr, c_expr = best_hits[rc]
            matched_entries.append((spec, src_loc, src_excerpt, ep, f_expr, c_expr))

    if not matched_entries:
        return []

    conn = get_conn(db_path)
    out_codes: List[str] = []
    try:
        # Identify existing rows for this report_id to protect expert_status != 'pending' from AI/deterministic overwrite
        existing_map: Dict[str, Any] = {}
        for row in conn.execute("SELECT * FROM derivation_rules WHERE source_report_id=?", (report_id,)).fetchall():
            existing_map[row["rule_code"]] = row

        # Optional AI refinement for pending rules having "待提取" parameters
        ai_refined_map: Dict[str, Dict[str, Any]] = {}
        if use_ai:
            pending_for_ai: List[Dict[str, Any]] = []
            excerpt_pool: List[str] = []
            for spec, src_loc, src_excerpt, ep, f_expr, c_expr in matched_entries:
                rc = spec["rule_code"]
                ex_row = existing_map.get(rc)
                if ex_row and (ex_row["expert_status"] or "pending") != "pending":
                    continue
                if any(val == "待提取" for val in ep.values()):
                    pending_for_ai.append(
                        {
                            "rule_code": rc,
                            "name": spec["name"],
                            "formula_expr": f_expr,
                            "condition_expr": c_expr,
                            "extracted_params": ep,
                            "source_excerpt": src_excerpt,
                        }
                    )
                if src_excerpt and src_excerpt not in excerpt_pool:
                    excerpt_pool.append(f"[{src_loc}] {src_excerpt}")

            if pending_for_ai and excerpt_pool:
                try:
                    import ai_refiner

                    fn = getattr(ai_refiner, "extract_derivation_rules_with_ai", None)
                    if callable(fn):
                        rep_name = str(parsed.get("file_name") or report_id)
                        res_ai = fn(rep_name, excerpt_pool[:16], pending_for_ai)
                        if isinstance(res_ai, dict):
                            ai_refined_map = res_ai
                except Exception:
                    ai_refined_map = {}

        with conn:
            for spec, src_loc, src_excerpt, ep, f_expr, c_expr in matched_entries:
                rc = spec["rule_code"]
                existing = existing_map.get(rc)
                rid = existing["id"] if existing else f"rule-{report_id}-{rc.lower()}"
                basis_sid = _lookup_basis_standard_id(conn, spec.get("basis_hints") or [])

                if existing and (existing["expert_status"] or "pending") != "pending":
                    eff_basis_sid = existing["basis_standard_id"] or basis_sid
                    conn.execute(
                        """
                        UPDATE derivation_rules
                        SET source_location=?, source_excerpt=?,
                            basis_standard_id=?, updated_at=?
                        WHERE id=?
                        """,
                        (src_loc, src_excerpt, eff_basis_sid, now, existing["id"]),
                    )
                else:
                    # Merge AI refinements only for pending rules
                    ai_ov = ai_refined_map.get(rc) or {}
                    if isinstance(ai_ov.get("extracted_params"), dict):
                        for ak, av in ai_ov["extracted_params"].items():
                            avs = str(av or "").strip()
                            if ak in ep and ep[ak] == "待提取" and avs and avs != "待提取":
                                ep[ak] = avs
                            elif ak not in ep and avs:
                                ep[ak] = avs
                    if ai_ov.get("condition_expr") and "待提取" in c_expr:
                        c_expr = str(ai_ov["condition_expr"]).strip()
                    if ai_ov.get("formula_expr") and "待提取" in f_expr:
                        f_expr = str(ai_ov["formula_expr"]).strip()

                    ep_json = json.dumps(ep, ensure_ascii=False)
                    conn.execute(
                        """
                        INSERT INTO derivation_rules (
                            id, rule_code, name, chapter, discipline, rule_type,
                            formula_expr, inputs_json, condition_expr, extracted_params_json,
                            basis_standard_id, basis_clause,
                            source_report_id, source_location, source_excerpt,
                            expert_status, reviewer, review_comment, reviewed_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', '', '', ?)
                        ON CONFLICT(source_report_id, rule_code) DO UPDATE SET
                            name=excluded.name,
                            chapter=excluded.chapter,
                            discipline=excluded.discipline,
                            rule_type=excluded.rule_type,
                            formula_expr=excluded.formula_expr,
                            inputs_json=excluded.inputs_json,
                            condition_expr=excluded.condition_expr,
                            extracted_params_json=excluded.extracted_params_json,
                            basis_standard_id=CASE WHEN excluded.basis_standard_id != '' THEN excluded.basis_standard_id ELSE derivation_rules.basis_standard_id END,
                            basis_clause=excluded.basis_clause,
                            source_location=excluded.source_location,
                            source_excerpt=excluded.source_excerpt,
                            updated_at=excluded.updated_at
                        """,
                        (
                            rid,
                            rc,
                            spec["name"],
                            spec["chapter"],
                            spec["discipline"],
                            spec["rule_type"],
                            f_expr,
                            json.dumps(spec["inputs"], ensure_ascii=False),
                            c_expr,
                            ep_json,
                            basis_sid,
                            spec["basis_clause"],
                            report_id,
                            src_loc,
                            src_excerpt,
                            now,
                        ),
                    )
                out_codes.append(rc)

        placeholders = ",".join("?" for _ in out_codes)
        rows = conn.execute(
            f"SELECT * FROM derivation_rules WHERE source_report_id=? AND rule_code IN ({placeholders}) ORDER BY rule_code ASC",
            (report_id, *out_codes),
        ).fetchall()
        return [format_rule_row(r) for r in rows]
    finally:
        conn.close()


def _resolve_rule_row(conn, id_or_code: str, report_id: str = ""):
    key = (id_or_code or "").strip()
    rep = (report_id or "").strip()
    if not key:
        return None
    row = conn.execute("SELECT * FROM derivation_rules WHERE id=?", (key,)).fetchone()
    if row:
        return row
    if rep and rep != "all":
        row = conn.execute(
            "SELECT * FROM derivation_rules WHERE source_report_id=? AND rule_code=?",
            (rep, key),
        ).fetchone()
        if row:
            return row
    return conn.execute(
        "SELECT * FROM derivation_rules WHERE rule_code=? ORDER BY updated_at DESC LIMIT 1",
        (key,),
    ).fetchone()


def list_rules(
    db_path: str = DEFAULT_DB_PATH,
    chapter: str = "",
    discipline: str = "",
    expert_status: str = "",
    q: str = "",
    only_approved: bool = False,
    report_id: str = "",
    source_kind: str = "",
) -> List[Dict[str, Any]]:
    init_db(db_path)
    conn = get_conn(db_path)
    try:
        rows = conn.execute("SELECT * FROM derivation_rules ORDER BY source_report_id ASC, rule_code ASC").fetchall()
        std_names = {r["id"]: (r["name"] or r["id"]) for r in conn.execute("SELECT id, name FROM standards").fetchall()}
        rep_names = {r["id"]: (r["name"] or r["id"]) for r in conn.execute("SELECT id, name FROM history_reports").fetchall()}
    finally:
        conn.close()

    ql = (q or "").strip().lower()
    ch = (chapter or "").strip()
    disc = (discipline or "").strip()
    st = (expert_status or "").strip()
    rep = (report_id or "").strip()
    sk = (source_kind or "").strip().lower()

    out: List[Dict[str, Any]] = []
    for r in rows:
        d = format_rule_row(r)
        srid = str(d.get("source_report_id") or "")
        if srid.startswith("std:"):
            raw_sid = srid[4:]
            d["source_kind"] = "standard"
            d["source_doc_id"] = raw_sid
            d["source_doc_name"] = std_names.get(raw_sid) or raw_sid
        else:
            d["source_kind"] = "report"
            d["source_doc_id"] = srid
            d["source_doc_name"] = rep_names.get(srid) or srid
        if sk and sk != "all" and d["source_kind"] != sk:
            continue
        if rep and rep != "all" and srid != rep and d["source_doc_id"] != rep:
            continue
        if only_approved and d["expert_status"] != "approved":
            continue
        if st and st != "all" and d["expert_status"] != st:
            continue
        if ch and ch != "all" and d["chapter"] != ch:
            continue
        if disc and disc != "all" and d["discipline"] != disc:
            continue
        if ql:
            hay = " ".join(
                [
                    d.get("rule_code") or "",
                    d.get("name") or "",
                    d.get("formula_expr") or "",
                    d.get("condition_expr") or "",
                    d.get("basis_clause") or "",
                    d.get("source_excerpt") or "",
                    d.get("source_doc_name") or "",
                    d.get("extracted_params_json") or "",
                ]
            ).lower()
            if ql not in hay:
                continue
        out.append(d)
    return out


def get_rule_detail(
    id_or_code: str,
    db_path: str = DEFAULT_DB_PATH,
    report_id: str = "",
) -> Optional[Dict[str, Any]]:
    init_db(db_path)
    key = (id_or_code or "").strip()
    if not key:
        return None
    conn = get_conn(db_path)
    try:
        row = _resolve_rule_row(conn, key, report_id=report_id)
        return format_rule_row(row) if row else None
    finally:
        conn.close()


def review_rule(
    id_or_code: str,
    action: str,
    reviewer: str = "",
    review_comment: str = "",
    db_path: str = DEFAULT_DB_PATH,
    report_id: str = "",
) -> Dict[str, Any]:
    init_db(db_path)
    key = (id_or_code or "").strip()
    act = (action or "").strip().lower()
    if act not in ("approve", "reject", "withdraw"):
        raise ValueError(f"无效核对动作: {action}")
    if not key:
        raise ValueError("缺少规则 id 或 rule_code")

    conn = get_conn(db_path)
    try:
        row = _resolve_rule_row(conn, key, report_id=report_id)
        if not row:
            raise ValueError(f"规则未找到: {key}")

        now = utc_now()
        if act == "approve":
            new_status = "approved"
            rev_at = now
            new_reviewer = (reviewer or "").strip() or row["reviewer"]
            new_comment = (review_comment if review_comment is not None else row["review_comment"]) or ""
        elif act == "reject":
            new_status = "rejected"
            rev_at = now
            new_reviewer = (reviewer or "").strip() or row["reviewer"]
            new_comment = (review_comment if review_comment is not None else row["review_comment"]) or ""
        else:
            new_status = "pending"
            rev_at = ""
            new_reviewer = (reviewer or "").strip()
            new_comment = (review_comment or "").strip()

        with conn:
            conn.execute(
                """
                UPDATE derivation_rules
                SET expert_status=?, reviewer=?, review_comment=?, reviewed_at=?, updated_at=?
                WHERE id=?
                """,
                (new_status, new_reviewer, new_comment, rev_at, now, row["id"]),
            )
        updated = conn.execute("SELECT * FROM derivation_rules WHERE id=?", (row["id"],)).fetchone()
        return format_rule_row(updated)
    finally:
        conn.close()


def update_rule(
    id_or_code: str,
    formula_expr: Optional[str] = None,
    condition_expr: Optional[str] = None,
    inputs: Optional[List[str]] = None,
    basis_clause: Optional[str] = None,
    name: Optional[str] = None,
    basis_standard_id: Optional[str] = None,
    db_path: str = DEFAULT_DB_PATH,
    report_id: str = "",
) -> Dict[str, Any]:
    init_db(db_path)
    key = (id_or_code or "").strip()
    if not key:
        raise ValueError("缺少规则 id 或 rule_code")

    conn = get_conn(db_path)
    try:
        row = _resolve_rule_row(conn, key, report_id=report_id)
        if not row:
            raise ValueError(f"规则未找到: {key}")

        updates: Dict[str, Any] = {"updated_at": utc_now()}
        if formula_expr is not None:
            fe = str(formula_expr).strip()
            if not fe:
                raise ValueError("formula_expr 不能为空")
            updates["formula_expr"] = fe
        if condition_expr is not None:
            updates["condition_expr"] = str(condition_expr).strip()
        if inputs is not None:
            if isinstance(inputs, str):
                inputs_list = [x.strip() for x in re.split(r"[,，、\s]+", inputs) if x.strip()]
            else:
                inputs_list = [str(x).strip() for x in inputs if str(x).strip()]
            updates["inputs_json"] = json.dumps(inputs_list, ensure_ascii=False)
        if basis_clause is not None:
            updates["basis_clause"] = str(basis_clause).strip()
        if name is not None and str(name).strip():
            updates["name"] = str(name).strip()
        if basis_standard_id is not None:
            updates["basis_standard_id"] = str(basis_standard_id).strip()

        set_sql = ", ".join(f"{k}=?" for k in updates.keys())
        with conn:
            conn.execute(f"UPDATE derivation_rules SET {set_sql} WHERE id=?", (*updates.values(), row["id"]))
        updated = conn.execute("SELECT * FROM derivation_rules WHERE id=?", (row["id"],)).fetchone()
        return format_rule_row(updated)
    finally:
        conn.close()
