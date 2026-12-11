"""
P2 Deterministic Hard-Gate Verifier V1-V7 (`writing_verifier.py`):
- Zero LLM calls, < 1s per section, enforced on server-side `submit_draft` / `save_block`
- Jinja2 rendering producing both clean `rendered_text` and taint-tagged `annotated_text`
- Machine-readable 3-part errors: `{block_id, line_no, rule_code, level, reason, exact_action}`
- Rules:
    V1: Citation quote verbatim grounding via `textnorm()` + repealed/superseded guard + `pdf_check_list`
    V2: Numeric taint tracking (Arabic, Chinese numerals, mixed `2.8万`) on `annotated_text`
    V3: Bidirectional gap honesty (MISSING -> must be 资料不足; CONFIRMED -> must NOT be 资料不足)
    V4: Evidence authority tiers (Tier 1-4) + zero source-project entity leak + cross-industry dirty terms
    V5: Cross-chapter verdict & controlled `tech.*` consistency
    V6: Official mandatory coverage (WARN in CORE, 100% ERROR gate in FULL / --gate)
    V7: Human lock (`owner='human'` / `locked=1`) protection + optimistic lock version check
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from jinja2 import Environment

from deduction_calc import load_deduction_pack, render_project_tables
from std_search import normalize_std_code, textnorm

SIX_STATES = ("符合", "不符合", "资料不足", "不适用", "冲突", "需人工复核")

_STD_CITE_RE = re.compile(
    r'\[\^std:([A-Za-z0-9\u4e00-\u9fff/\-\[\]〔〕 ]+?)#([A-Za-z0-9.\u4e00-\u9fff]+)(?:\s+"([^"]*)")?\]'
)
_WEB_CITE_RE = re.compile(r"\[\^web:([A-Za-z0-9_.\-]+)\]")
_KB_CITE_RE = re.compile(r"\[\^kb:([A-Za-z0-9_.\-]+)\]")
_VERDICT_RE = re.compile(r"<!--\s*verdict:\s*([^>]+?)\s*-->")
_IGNORE_RE = re.compile(r"<!--\s*verify-ignore\s+(V[1-7])\s*:\s*([^>]+?)\s*-->")
_INCLUDE_RE = re.compile(r"<!--\s*include:\s*([a-zA-Z0-9_.\-]+)\s*-->")
_SRC_TAG_RE = re.compile(r"«SRC:[^»]+»[\s\S]*?«/SRC»")

# Numeric extraction: Arabic, mixed (2.8万 / 1,800), and Chinese numerals (两万八千 / 五层 / 三十六)
_ARABIC_NUM_RE = re.compile(r"(?<![A-Za-z0-9_\.\-#])(\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[万亿千百])?)(?![A-Za-z0-9_\.\-])")
_CN_NUM_RE = re.compile(r"([一二两三四五六七八九十百千万亿]{2,}|[一二两三四五六七八九十](?=[层班人米亩万亿栋座辆套台]))")

# Whitelist patterns (section numbers, clause refs, standard codes, years/dates, numbered lists, legal ordinals)
_WHITELIST_CONTEXT_RE = re.compile(
    r"(?:"
    r"GB\s*[\d/\-]+|JGJ\s*[\d/\-]+|DB\d+[\d/\-]*|建标\s*[\d\-]+|发改[\u4e00-\u9fff]*〔\d{4}〕\d+号|财建〔\d{4}〕\d+号|计价格〔\d{4}〕\d+号|京教建〔\d{4}〕\d+号|"
    r"304\s*号文|第\s*[0-9一二三四五六七八九十]+(?:\.\d+)*\s*[章节条条款项步轮版级类期栋套种]|"
    r"\d+\.\d+\.\d+|"
    r"(?:19|20)\d{2}\s*年(?:\d{1,2}\s*月(?:\d{1,2}\s*日)?)?|"
    r"^\s*\d+[\.\、\)]|（\d+）|\(\d+\)|[①②③④⑤⑥⑦⑧⑨⑩]|"
    r"表\s*\d+(?:[\.\-]\d+)*|图\s*\d+(?:[\.\-]\d+)*|"
    r"V[1-7]|Wave\s*[1-3]|Tier\s*[1-4]|10kV|0\.4kV|220V|380V|10/0\.4kV|"
    r"一星级|二星级|三星级|一级|二级|三级|四级|甲类|乙类|丙类|丁类|一类|二类|三类|同一套|同一|统一|一套|"
    r"200m|300m|400m|环形跑道|八度|七度|六度|7度|8度|6度|双路|两路|一路|单路"
    r")"
)

# Historical corpus project names that must NEVER leak into a different project's prose
KNOWN_EXEMPLAR_ENTITIES = (
    "将台乡",
    "1016-031",
    "朝阳外国语",
    "朝阳实验小学",
    "上海财经大学",
)


class _TaintProxy:
    """Wraps a dict so Jinja2 attribute accesses emit `«SRC:ns.key»value«/SRC»` markers for V2 taint tracking."""
    def __init__(self, ns: str, data: Dict[str, Any], tagged: bool):
        self._ns = ns
        self._data = data
        self._tagged = tagged

    def __getattr__(self, key: str) -> str:
        val = self._data.get(key)
        if val is None:
            s = "资料不足（待补）"
        else:
            s = str(val)
        if self._tagged:
            return f"«SRC:{self._ns}.{key}»{s}«/SRC»"
        return s

    def __getitem__(self, key: str) -> str:
        return self.__getattr__(key)


def render_block_template(
    markdown_tpl: str,
    facts_map: Dict[str, Dict[str, Any]],
    nodes_map: Dict[str, Dict[str, Any]],
    tables: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    """
    Render block `markdown_tpl` into `(rendered_text, annotated_text)`.
    `annotated_text` wraps every variable and included table output in `«SRC:...»...«/SRC»` tags for V2 verification.
    """
    tpl = str(markdown_tpl or "")
    facts_vals: Dict[str, Any] = {}
    tech_vals: Dict[str, Any] = {}
    for fk, frow in facts_map.items():
        v = None if frow.get("status") == "MISSING" else frow.get("value")
        facts_vals[fk] = v
        if fk.startswith("tech."):
            tech_vals[fk[5:]] = v
    nodes_vals = {nk: (None if n.get("status") == "MISSING" else n.get("value")) for nk, n in nodes_map.items()}
    tbls = tables if tables is not None else render_project_tables(facts_map, nodes_map)

    env = Environment(autoescape=False)
    try:
        jtpl = env.from_string(tpl)
        clean = jtpl.render(
            facts=_TaintProxy("facts", facts_vals, tagged=False),
            computed=_TaintProxy("computed", nodes_vals, tagged=False),
            tech=_TaintProxy("tech", tech_vals, tagged=False),
        )
        annot = jtpl.render(
            facts=_TaintProxy("facts", facts_vals, tagged=True),
            computed=_TaintProxy("computed", nodes_vals, tagged=True),
            tech=_TaintProxy("tech", tech_vals, tagged=True),
        )
    except Exception:
        clean = tpl
        annot = tpl

    def _sub_inc_clean(m: re.Match) -> str:
        return tbls.get(m.group(1), f"[附表 {m.group(1)} 待生成]")

    def _sub_inc_annot(m: re.Match) -> str:
        t = tbls.get(m.group(1), "")
        return f"«SRC:table.{m.group(1)}»{t}«/SRC»"

    clean = _INCLUDE_RE.sub(_sub_inc_clean, clean)
    annot = _INCLUDE_RE.sub(_sub_inc_annot, annot)
    return clean, annot


def parse_verdicts_in_text(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for raw in _VERDICT_RE.findall(text or ""):
        kv: Dict[str, str] = {}
        for part in re.split(r"[;；]", raw):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k.strip().lower()] = v.strip()
        std_raw = kv.get("std") or ""
        std_code, clause_no = "", ""
        if "#" in std_raw:
            std_code, clause_no = std_raw.split("#", 1)
        else:
            std_code = std_raw
        deps = [d.strip() for d in re.split(r"[,，\s]+", kv.get("deps") or "") if d.strip()]
        out.append({
            "std_raw": std_raw,
            "standard_code": std_code.strip(),
            "clause_no": clause_no.strip(),
            "result": kv.get("result") or "",
            "deps": deps,
            "raw": raw,
        })
    return out


def parse_citations_in_text(text: str) -> List[Dict[str, Any]]:
    return [
        {"standard_code": m.group(1).strip(), "clause_no": m.group(2).strip(), "quote": (m.group(3) or "").strip()}
        for m in _STD_CITE_RE.finditer(text or "")
    ]


def _err(block_id: str, line_no: int, rule_code: str, reason: str, exact_action: str, level: str = "ERROR") -> Dict[str, Any]:
    return {
        "block_id": block_id,
        "line_no": line_no,
        "rule_code": rule_code,
        "level": level,
        "reason": reason,
        "exact_action": exact_action,
    }


def _find_clause_row(conn: sqlite3.Connection, std_code: str, clause_no: str) -> Optional[Dict[str, Any]]:
    cnorm = normalize_std_code(std_code)
    cbase = re.sub(r"-\d{4}$", "", cnorm)
    row = conn.execute(
        "SELECT * FROM std_clauses WHERE (standard_code_norm=? OR standard_code_norm LIKE ?) AND clause_no=? LIMIT 1",
        (cnorm, f"{cbase}%", clause_no),
    ).fetchone()
    return dict(row) if row else None


def _quote_matches_clause(quote: str, clause: Dict[str, Any]) -> Tuple[bool, float]:
    qn = textnorm(quote)
    if len(qn) < 8:
        return False, 0.0
    hay_parts = [clause.get("body_text") or "", clause.get("commentary_text") or ""]
    try:
        for tb in json.loads(clause.get("table_json") or "[]"):
            if isinstance(tb, dict):
                hay_parts.append(json.dumps(tb, ensure_ascii=False))
    except Exception:
        pass
    hay_n = textnorm(" ".join(hay_parts))
    if qn in hay_n:
        return True, 1.0
    # Sliding window SequenceMatcher >= 0.92 for minor OCR punctuation tolerance
    best = 0.0
    wlen = len(qn)
    if len(hay_n) >= wlen:
        step = max(1, wlen // 6)
        for i in range(0, len(hay_n) - wlen + 1, step):
            r = difflib.SequenceMatcher(None, qn, hay_n[i : i + wlen]).ratio()
            if r > best:
                best = r
                if best >= 0.92:
                    return True, best
    return False, round(best, 3)


def _line_of_offset(text: str, pos: int) -> int:
    return text[:pos].count("\n") + 1


def verify_section_blocks(
    conn: sqlite3.Connection,
    *,
    project: Dict[str, Any],
    canonical_section: str,
    blocks: Sequence[Dict[str, Any]],
    facts_map: Dict[str, Dict[str, Any]],
    nodes_map: Dict[str, Dict[str, Any]],
    gate_mode: bool = False,
    mandatory_clauses_required: Optional[Sequence[str]] = None,
    existing_blocks_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    actor_is_ai: bool = True,
) -> Dict[str, Any]:
    """
    Execute full deterministic V1-V7 hard verification across a section's blocks.
    Returns `{passed, errors, warnings, ignores, pdf_check_list, verdicts_extracted, gate_summary}`.
    """
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    ignores: List[Dict[str, Any]] = []
    pdf_check_list: List[Dict[str, Any]] = []
    verdicts_extracted: List[Dict[str, Any]] = []

    project_id = project["id"]
    proj_name = str(project.get("name") or "")
    pack = load_deduction_pack(str(project.get("pack_id") or "pack-edu"))
    dirty_terms = pack.get("cross_industry_dirty_terms") or []
    tables = render_project_tables(facts_map, nodes_map)

    # Load project_sources for V4 web/kb validation
    src_by_code = {
        r["source_code"]: dict(r)
        for r in conn.execute("SELECT * FROM project_sources WHERE project_id=?", (project_id,)).fetchall()
    }
    # Load other sections' verdicts for V5 cross-chapter consistency
    other_verdicts: Dict[str, Tuple[str, str]] = {}
    for r in conn.execute(
        """
        SELECT s.canonical_section, v.standard_code, v.clause_no, v.result
        FROM section_verdicts v
        JOIN project_sections s ON s.id = v.section_id
        WHERE v.project_id=? AND s.canonical_section != ?
        """,
        (project_id, canonical_section),
    ).fetchall():
        key = f"{normalize_std_code(r['standard_code'])}#{r['clause_no']}"
        other_verdicts[key] = (r["canonical_section"], r["result"])

    # Determine forbidden exemplar project names (only forbid if NOT part of current project's own name!)
    forbidden_entities = [e for e in KNOWN_EXEMPLAR_ENTITIES if e not in proj_name]
    section_verdicts_local: Dict[str, Tuple[str, str]] = {}
    covered_mandatory_keys: Set[str] = set()

    for b in blocks:
        bid = str(b.get("id") or b.get("block_id") or "blk-unknown")
        btype = str(b.get("block_type") or "paragraph")
        tpl = str(b.get("markdown_tpl") or "")
        rendered, annotated = render_block_template(tpl, facts_map, nodes_map, tables)

        # Collect explicit verify-ignore directives (transparently recorded, never silent)
        block_ignores: Set[str] = set()
        for im in _IGNORE_RE.finditer(tpl):
            rc = im.group(1).strip()
            rsn = im.group(2).strip()
            block_ignores.add(rc)
            ignores.append({"block_id": bid, "rule_code": rc, "reason": rsn})

        # ---- V7: Human Lock & Optimistic Lock Protection ----
        if existing_blocks_by_id and bid in existing_blocks_by_id:
            ex_b = existing_blocks_by_id[bid]
            if actor_is_ai and (ex_b.get("owner") == "human" or ex_b.get("locked")):
                if tpl.strip() != str(ex_b.get("markdown_tpl") or "").strip():
                    errors.append(_err(
                        bid, 1, "V7",
                        f"AI 试图直接修改已锁定的人工编辑块 {bid}（owner={ex_b.get('owner')}）",
                        "严禁直接覆写人工锁定块，请改用 PatchSuggestion 建议卡交人工审批",
                    ))

        # ---- V1: Standard Citation Verbatim Grounding ----
        for cm in _STD_CITE_RE.finditer(tpl):
            std_code = cm.group(1).strip()
            clause_no = cm.group(2).strip()
            quote = (cm.group(3) or "").strip()
            lno = _line_of_offset(tpl, cm.start())
            if "V1" in block_ignores:
                continue
            if not quote:
                errors.append(_err(
                    bid, lno, "V1",
                    f"引文 [^std:{std_code}#{clause_no}] 缺少逐字摘录（禁止裸引条号）",
                    f"请改为 [^std:{std_code}#{clause_no} \"逐字原文摘录(≥8字)\"]",
                ))
                continue
            cl = _find_clause_row(conn, std_code, clause_no)
            if not cl:
                errors.append(_err(
                    bid, lno, "V1",
                    f"标准条款 {std_code}#{clause_no} 在已归档标准库中不存在",
                    f"请先调用 std_query 检索核实标准号与条号，严禁裸引或凭记忆编造条款",
                ))
                continue
            if cl.get("status") in ("repealed", "superseded"):
                sup = cl.get("superseded_by") or "现行替代标准"
                errors.append(_err(
                    bid, lno, "V1",
                    f"引用了已废止/被替代条款 {std_code}#{clause_no}（替代依据：{sup}）",
                    f"请改为引用现行有效条款 {sup} 并更新逐字摘录",
                ))
                continue
            if len(textnorm(quote)) < 8:
                errors.append(_err(
                    bid, lno, "V1",
                    f"引文摘录 \"{quote}\" 少于 8 个有效字符，无法验证原文落地",
                    f"请从 {std_code}#{clause_no} 原文逐字复制连续 ≥8 字作为引号内摘录",
                ))
                continue
            matched, ratio = _quote_matches_clause(quote, cl)
            if not matched:
                errors.append(_err(
                    bid, lno, "V1",
                    f"引文摘录与 {std_code}#{clause_no} 原文不匹配（最佳相似度 {ratio}）",
                    f"请核对 {std_code}#{clause_no} 原文，逐字复制连续 ≥8 字替换引号内摘录",
                ))
                continue
            pdf_check_list.append({
                "block_id": bid,
                "standard_code": cl["standard_code"],
                "clause_no": cl["clause_no"],
                "doc_id": cl["doc_id"],
                "page_start": cl["page_start"],
                "page_end": cl["page_end"],
                "formal_citation_status": cl["formal_citation_status"],
                "quote": quote,
            })

        # ---- V2: Numeric Taint Tracking (Arabic + Chinese + Mixed) ----
        if btype not in ("table", "heading") and "V2" not in block_ignores:
            # Strip HTML comments, citation tags (quoted text is authoritative standard text!), and «SRC:...» tagged values
            lines_annot = annotated.splitlines()
            for lidx, raw_line in enumerate(lines_annot, 1):
                # Remove HTML comments & SRC-tagged legitimate values & standard quote blocks
                stripped = re.sub(r"<!--[\s\S]*?-->", " ", raw_line)
                stripped = _SRC_TAG_RE.sub(" ", stripped)
                # Extract numbers present inside standard quotes on the SAME sentence so prose repeating that exact standard limit is allowed
                quote_nums: Set[str] = set()
                for qm in _STD_CITE_RE.finditer(stripped):
                    qtxt = qm.group(3) or ""
                    for nm in _ARABIC_NUM_RE.findall(qtxt):
                        quote_nums.add(nm.replace(",", "").strip())
                    for cnm in _CN_NUM_RE.findall(qtxt):
                        quote_nums.add(cnm.strip())
                stripped_no_cite = _STD_CITE_RE.sub(" ", stripped)
                stripped_no_cite = _WEB_CITE_RE.sub(" ", stripped_no_cite)
                stripped_no_cite = _KB_CITE_RE.sub(" ", stripped_no_cite)
                # Remove whitelisted patterns (clause refs, standard codes, years, section labels)
                cleaned = _WHITELIST_CONTEXT_RE.sub(" ", stripped_no_cite)
                # If a sentence has [^kb:...] and expresses a range (e.g. 5200~5800), allow range numbers
                has_kb_range = bool(_KB_CITE_RE.search(raw_line)) and bool(re.search(r"\d+\s*[~～\-—至]\s*\d+", stripped_no_cite))
                if has_kb_range:
                    cleaned = re.sub(r"\d+(?:\.\d+)?\s*[~～\-—至]\s*\d+(?:\.\d+)?", " ", cleaned)

                for m_num in _ARABIC_NUM_RE.finditer(cleaned):
                    tok = m_num.group(1).strip()
                    tok_norm = tok.replace(",", "")
                    if tok_norm in quote_nums:
                        continue
                    # Allow standalone single-digit small counts (1..3) unless paired with unit m²/班/人/层/万/kW
                    after = cleaned[m_num.end() : m_num.end() + 4]
                    if tok_norm in ("1", "2", "3") and not re.match(r"^\s*(?:层|班|人|m²|㎡|万|ha|公顷|kW|元)", after):
                        continue
                    errors.append(_err(
                        bid, lidx, "V2",
                        f"检测到无来源硬编码数字 \"{tok}\"",
                        f"请将 \"{tok}\" 替换为模板变量（如 {{{{ facts.xxx }}}} / {{{{ computed.xxx }}}}）、附表 include，或在同一句给出含该数字的标准逐字摘录",
                    ))
                for m_cn in _CN_NUM_RE.finditer(cleaned):
                    tok = m_cn.group(1).strip()
                    if tok in quote_nums or tok in ("一般", "一致", "一定", "十分", "统一", "第一", "第二", "第三", "第四", "第五", "若干", "双重", "二次", "一次"):
                        continue
                    errors.append(_err(
                        bid, lidx, "V2",
                        f"检测到无来源中文数字 \"{tok}\"（疑似绕过数值追踪）",
                        f"严禁用中文大写手写项目数字，请改用模板变量 {{{{ facts.xxx }}}} / {{{{ computed.xxx }}}} 或附标准原文摘录",
                    ))

        # ---- V3: Bidirectional Gap Honesty ----
        block_verdicts = parse_verdicts_in_text(tpl)
        has_missing_verdict = False
        for v in block_verdicts:
            res_state = v["result"]
            verdicts_extracted.append({**v, "block_id": bid})
            vkey = f"{normalize_std_code(v['standard_code'])}#{v['clause_no']}" if v["standard_code"] else ""
            if vkey:
                covered_mandatory_keys.add(vkey)
            if res_state not in SIX_STATES:
                errors.append(_err(
                    bid, 1, "V3",
                    f"verdict 结论 \"{res_state}\" 不在法定六态（{'/'.join(SIX_STATES)}）内",
                    f"请将 result 修改为合法六态之一",
                ))
                continue
            if res_state == "资料不足":
                has_missing_verdict = True

            # Check each declared dep's status in facts_map / nodes_map
            dep_statuses: List[Tuple[str, str]] = []
            for dep in v["deps"]:
                raw_k = dep.split(".", 1)[1] if "." in dep else dep
                if raw_k in facts_map:
                    dep_statuses.append((dep, str(facts_map[raw_k].get("status") or "MISSING")))
                elif raw_k in nodes_map:
                    dep_statuses.append((dep, str(nodes_map[raw_k].get("status") or "MISSING")))
                elif dep in facts_map:
                    dep_statuses.append((dep, str(facts_map[dep].get("status") or "MISSING")))

            any_missing = any(st == "MISSING" for _, st in dep_statuses)
            all_confirmed = bool(dep_statuses) and all(st in ("CONFIRMED", "USER_OVERRIDE", "COMPUTED") for _, st in dep_statuses)

            if any_missing and res_state != "资料不足":
                miss_names = [d for d, st in dep_statuses if st == "MISSING"]
                errors.append(_err(
                    bid, 1, "V3",
                    f"deps={','.join(miss_names)} 当前为 MISSING，但 verdict 写为 \"{res_state}\"",
                    "缺乏项目事实时必须将 result 改为 \"资料不足\"，严禁判为符合或不符合",
                ))
            elif all_confirmed and res_state == "资料不足":
                errors.append(_err(
                    bid, 1, "V3",
                    f"deps={','.join(v['deps'])} 已全部确认，但 verdict 仍写为 \"资料不足\"（疑似过期结论或偷懒）",
                    "请依据已确认事实重新判定合规结论（符合/不符合/冲突等），不得滥用资料不足",
                ))

            # V5: Cross-section & intra-section verdict consistency
            if vkey:
                if vkey in section_verdicts_local and section_verdicts_local[vkey][1] != res_state:
                    errors.append(_err(
                        bid, 1, "V5",
                        f"同章内对 {v['std_raw']} 出现矛盾结论：{section_verdicts_local[vkey][1]} vs {res_state}",
                        f"请统一 {v['std_raw']} 的合规结论",
                    ))
                section_verdicts_local[vkey] = (bid, res_state)
                if vkey in other_verdicts and other_verdicts[vkey][1] != res_state:
                    o_sec, o_res = other_verdicts[vkey]
                    errors.append(_err(
                        bid, 1, "V5",
                        f"跨章结论冲突：{v['std_raw']} 在 {o_sec} 为 \"{o_res}\"，本节为 \"{res_state}\"",
                        f"请核对最新底账并统一 {o_sec} 与 {canonical_section} 对 {v['std_raw']} 的结论",
                    ))

        # Prose saying "资料不足" without BlankBlock or result=资料不足 verdict (ignore system-rendered «SRC:...» missing placeholders!)
        prose_without_src = _SRC_TAG_RE.sub(" ", annotated)
        if btype not in ("blank", "table", "heading") and ("资料不足" in prose_without_src or "待补充资料" in prose_without_src) and not has_missing_verdict and "V3" not in block_ignores:
            errors.append(_err(
                bid, 1, "V3",
                "正文出现“资料不足/待补充资料”，但未绑定对应的 result=资料不足 verdict 标签或 blank 留白块",
                "请补充 <!-- verdict: std=...; result=资料不足; deps=... --> 或改用 block_type='blank' 留白卡",
            ))

        # ---- V4: Source-Entity Leak, Cross-Industry Dirty Terms & Evidence Tiers ----
        if "V4" not in block_ignores:
            for fe in forbidden_entities:
                if fe in rendered:
                    errors.append(_err(
                        bid, 1, "V4",
                        f"检测到范本源项目残留实体 \"{fe}\"（防泄漏红线）",
                        f"请删除 \"{fe}\" 并替换为本项目实际名称/区位或模板变量",
                    ))
            for dt in dirty_terms:
                term = str(dt.get("term") or "")
                sev = str(dt.get("severity") or "error")
                if term and term in rendered:
                    item = _err(
                        bid, 1, "V4",
                        f"检测到跨行业/模板脏词 \"{term}\"（{dt.get('reason') or ''}）",
                        f"请删除无关模板残留词 \"{term}\"",
                        level="WARN" if sev == "warn" else "ERROR",
                    )
                    if sev == "warn":
                        warnings.append(item)
                    else:
                        errors.append(item)
            for wm in _WEB_CITE_RE.finditer(tpl):
                wcode = f"web:{wm.group(1)}"
                srow = src_by_code.get(wcode) or src_by_code.get(wm.group(1))
                if not srow or not srow.get("url") or not srow.get("publish_date"):
                    errors.append(_err(
                        bid, _line_of_offset(tpl, wm.start()), "V4",
                        f"外部公网引文 [^{wcode}] 缺少 url 或 publish_date 登记",
                        "请先在项目证据库登记带权威 url 与发布日期的 Tier 2 条目再引用",
                    ))
            # Check TIER_3-only fact usage (prohibited for project facts)
            for fm_ref in re.findall(r"\{\{\s*facts\.([a-zA-Z0-9_.\-]+)\s*\}\}", tpl):
                frow = facts_map.get(fm_ref)
                if frow:
                    sref = frow.get("source_ref") or {}
                    if str(sref.get("tier") or "").upper() == "TIER_3" or str(frow.get("source_type") or "").upper() == "TIER_3":
                        errors.append(_err(
                            bid, 1, "V4",
                            f"项目事实 facts.{fm_ref} 仅来自 TIER_3（经验/历史库），禁止直接作为本项目既定事实",
                            f"请将 facts.{fm_ref} 的依据升级为 TIER_1（客户文件/踏勘/标准）或改以区间参考表述",
                        ))
            # Check [^kb:id] usage: must be range / benchmark reference, not bare project fact
            for km in _KB_CITE_RE.finditer(tpl):
                kline = _KB_CITE_RE.sub(" ", tpl.splitlines()[_line_of_offset(tpl, km.start()) - 1])
                has_range_or_ref = bool(re.search(r"(\d\s*[~～\-—至]\s*\d|区间|参考|对标|同类|历史)", kline))
                if not has_range_or_ref:
                    errors.append(_err(
                        bid, _line_of_offset(tpl, km.start()), "V4",
                        f"历史经验引用 [^kb:{km.group(1)}] 仅限区间/参考对标用途，不得冒充本项目既定事实",
                        "请改写为区间或同类项目参考表述（含「参考/对标/区间/～」），或替换为 Tier 1 事实",
                    ))

        # ---- V5 (continued): Controlled tech.* selection consistency across chapters ----
        if btype not in ("blank", "heading") and "V5" not in block_ignores:
            for fk, frow in facts_map.items():
                if not fk.startswith("tech.") or frow.get("status") == "MISSING":
                    continue
                chosen = str(frow.get("value") or "").strip()
                allowed = frow.get("allowed_values") or []
                if not chosen or not isinstance(allowed, list):
                    continue
                for alt in allowed:
                    alt_s = str(alt or "").strip()
                    if not alt_s or alt_s == chosen or alt_s in chosen:
                        continue
                    if alt_s in rendered:
                        # Allow explicit comparison / rejected-alternative phrasing on the same line
                        contradicted = False
                        for line_r in rendered.splitlines():
                            if alt_s in line_r and not re.search(r"(比选|对比|备选|放弃|不采用|相较|相比|替代|优于|取代)", line_r):
                                contradicted = True
                                break
                        if contradicted:
                            errors.append(_err(
                                bid, 1, "V5",
                                f"受控技术选型冲突：底账冻结 {fk}=\"{chosen}\"，但本节正文采用了互斥方案 \"{alt_s}\"",
                                f"请改用模板变量 {{{{ {fk} }}}} 并统一为底账方案 \"{chosen}\"（若为方案比选请明确标明「比选/不采用」）",
                            ))

    # ---- V6: Mandatory Official Coverage ----
    req_mand = [
        f"{normalize_std_code(x.split('#', 1)[0])}#{x.split('#', 1)[1].strip()}"
        for x in (mandatory_clauses_required or [])
        if "#" in str(x)
    ]
    missing_mand = [mk for mk in req_mand if mk not in covered_mandatory_keys]
    if missing_mand:
        msg = _err(
            f"sec-{canonical_section}", 1, "V6",
            f"官方强条覆盖率 {len(req_mand) - len(missing_mand)}/{len(req_mand)}，未覆盖：{', '.join(missing_mand)}",
            f"请为缺失强条补充合规论证与 <!-- verdict: std=...; result=...; deps=... --> 标签（不适用时标 result=不适用并说明理由）",
            level="ERROR" if gate_mode else "WARN",
        )
        if gate_mode:
            errors.append(msg)
        else:
            warnings.append(msg)

    # Per-rule gate status summary for UI 7/7 dashboard
    err_by_rule = {f"V{i}": 0 for i in range(1, 8)}
    warn_by_rule = {f"V{i}": 0 for i in range(1, 8)}
    for e in errors:
        if e["rule_code"] in err_by_rule:
            err_by_rule[e["rule_code"]] += 1
    for w in warnings:
        if w["rule_code"] in warn_by_rule:
            warn_by_rule[w["rule_code"]] += 1

    gate_summary = [
        {
            "rule": f"V{i}",
            "status": "fail" if err_by_rule[f"V{i}"] > 0 else ("warn" if warn_by_rule[f"V{i}"] > 0 else "pass"),
            "errors": err_by_rule[f"V{i}"],
            "warnings": warn_by_rule[f"V{i}"],
        }
        for i in range(1, 8)
    ]

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "ignores": ignores,
        "pdf_check_list": pdf_check_list,
        "verdicts_extracted": verdicts_extracted,
        "mandatory_coverage": {
            "total": len(req_mand),
            "covered": len(req_mand) - len(missing_mand),
            "missing": missing_mand,
        },
        "gate_summary": gate_summary,
    }
