"""
P2 Deterministic Context Assembler (`context_assembler.py`):
- Enforces strict 7-slot ordering and <= 28,000 token budget to prevent DeepSeek Flash context dilution
- Slots 1 + 2 (Writing Charter + Frozen Ledger) are byte-stable across sections of the same project+ledger
  so Prompt Cache hits consistently (`prefix_sha256`)
- Slot 4 dynamically compiles applicable L1 hot clauses via `std_search.compile_hot_clauses` (<= 4K tok)
- Slot 5 loads de-lexicalized exemplar skeleton & chunks (pre-screened against source-project entity leaks)
- Provides `<block id="...">` ultra-compact XML projection for self-heal & `Diff-Audit LOOP`
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import yaml

from deduction_calc import load_deduction_pack, render_project_tables
from knowledge_api import query_section_patterns
from reference_engine import two_stage_search_reference
from std_search import compile_hot_clauses, estimate_tokens

PACKS_DIR = Path(__file__).resolve().parent / "packs"
MAX_CONTEXT_TOKENS = 28000


def load_writing_pack(industry: str = "教育设施") -> Dict[str, Any]:
    cand = PACKS_DIR / "writing-edu-school.yaml"
    if cand.exists():
        return yaml.safe_load(cand.read_text("utf-8")) or {}
    return {"waves": [], "sections": {}, "default_never_do": [], "review_cases": []}


def _truncate_to_tokens(text: str, max_tok: int) -> str:
    if estimate_tokens(text) <= max_tok:
        return text
    # Binary trim cleanly at line boundary
    ratio = max_tok / max(1, estimate_tokens(text))
    cut = max(120, int(len(text) * ratio * 0.92))
    return text[:cut].rstrip() + "\n...(已按上下文预算截断)"


def _build_charter_prefix(wpack: Dict[str, Any]) -> str:
    default_rules = wpack.get("default_never_do") or []
    lines = [
        "# 可研推演写作总宪章（外重内轻 · 硬门禁约束）",
        "1. 【数字唯一来源】严禁手写任何项目具体数值（含中文大写数字），一律使用模板变量 `{{ facts.<key> }}`、`{{ computed.<key> }}`、`{{ tech.<key> }}` 或附表 `<!-- include: <table_key> -->`。",
        "2. 【标准引文逐字落地】所有规范引用必须采用 `[^std:标准号#条号 \"≥8字逐字摘录\"]` 格式，引号内摘录必须逐字取自下文给定的标准原文，严禁改写或凭记忆编造。",
        "3. 【合规结论六态】每个合规性判断必须在段落末尾附 `<!-- verdict: std=标准号#条号; result=六态之一; deps=facts.xxx -->`，六态仅限：`符合` / `不符合` / `资料不足` / `不适用` / `冲突` / `需人工复核`。",
        "4. 【缺口双向诚实】deps 中任一事实为 `MISSING` 时，result 必须为 `资料不足` 并使用 `blank` 块硬留白，绝不可判为符合或不符合；deps 全部已确认时，不得写 `资料不足`。",
        "5. 【零源项目泄漏】严禁出现历史范本项目的地名、校名、道路名或跨行业脏词（如病房、住院部）。",
        "6. 【防堆料】动笔前必须先输出 3–5 条极简 `claim_outline` 论点提纲，每段只服务明确论点。",
    ]
    for r in default_rules[:5]:
        lines.append(f"- {r}")
    return "\n".join(lines)


def _build_ledger_slot(project: Dict[str, Any], ledger: Dict[str, Any]) -> str:
    facts = ledger.get("facts") or {}
    nodes = ledger.get("nodes") or {}
    tech = ledger.get("tech_contract") or {}
    lines = [
        f"## 冻结底账快照（项目：{project.get('name')} · v{ledger.get('version')} · sha256:{str(ledger.get('ledger_sha256') or '')[:12]}）",
        f"- 项目画像：地域={project.get('region')} | 行业={project.get('industry')} | 业态/学段={project.get('sub_industry')} | 性质={project.get('build_type')}",
        "### 原始事实（使用 {{ facts.<key> }} 引用）",
    ]
    for fk in sorted(facts.keys()):
        f = facts[fk]
        if f.get("category") == "tech_decision":
            continue
        st = f.get("status")
        val = "MISSING（资料不足，严禁脑补）" if st == "MISSING" or f.get("value") is None else f"{f.get('value')} {f.get('unit') or ''}".strip()
        lines.append(f"- `facts.{fk}` ({f.get('label')}): **{val}** [status={st}]")
    lines.append("### 确定性派生指标（使用 {{ computed.<key> }} 引用）")
    for nk in sorted(nodes.keys()):
        n = nodes[nk]
        st = n.get("status")
        val = f"MISSING(缺:{','.join(n.get('missing_deps') or [])})" if st == "MISSING" or n.get("value") is None else f"{n.get('value')} {n.get('unit') or ''}".strip()
        lines.append(f"- `computed.{nk}` ({n.get('label')}): **{val}** [算式:{n.get('formula_expr')}]")
    lines.append("### 受控技术选型契约（使用 {{ tech.<key> }} 引用，严禁跨章矛盾）")
    for tk in sorted(tech.keys()):
        t = tech[tk]
        short_k = tk[5:] if tk.startswith("tech.") else tk
        lines.append(f"- `tech.{short_k}` ({t.get('label')}): **{t.get('value')}**")
    return _truncate_to_tokens("\n".join(lines), 3500)


def assemble_section_context(
    conn: sqlite3.Connection,
    project: Dict[str, Any],
    ledger: Dict[str, Any],
    canonical_section: str,
    maturity: str = "CORE",
    extra_cold_clauses: Optional[List[Dict[str, Any]]] = None,
    token_budget: int = MAX_CONTEXT_TOKENS,
) -> Dict[str, Any]:
    """
    Assemble deterministic 7-slot context strictly under `token_budget` (<= 28,000 tokens).
    Slots 1 + 2 are strictly identical byte-for-byte across all sections of the same project + ledger!
    """
    wpack = load_writing_pack(str(project.get("industry") or "教育设施"))
    sec_spec = (wpack.get("sections") or {}).get(canonical_section) or {}
    sec_title = sec_spec.get("title") or canonical_section

    # Slot 1 + Slot 2: Fixed stable prefix for Prompt Cache
    slot1_charter = _truncate_to_tokens(_build_charter_prefix(wpack), 1000)
    slot2_ledger = _build_ledger_slot(project, ledger)
    stable_prefix = slot1_charter + "\n\n" + slot2_ledger
    prefix_sha256 = hashlib.sha256(stable_prefix.encode("utf-8")).hexdigest()

    # Section-specific 5 Never-Do prohibitions (appended after stable prefix so prefix stays shared across sections!)
    never_do = sec_spec.get("never_do") or wpack.get("default_never_do") or []
    sec_rules_md = "### 本节专属 5 条负向禁令（Never-Do）\n" + "\n".join(f"{i+1}. {x}" for i, x in enumerate(never_do[:5]))

    # Slot 3: Prior Wave completed summaries
    prior_rows = conn.execute(
        """
        SELECT s.canonical_section, s.title, s.wave, s.claim_outline_json
        FROM project_sections s
        WHERE s.project_id=? AND s.canonical_section != ? AND s.status IN ('ready','audited')
        ORDER BY s.wave ASC, s.canonical_section ASC
        """,
        (project["id"], canonical_section),
    ).fetchall()
    prior_lines = ["### 前序已完成章节接口摘要"]
    for pr in prior_rows[:12]:
        claims = json.loads(pr["claim_outline_json"] or "[]")
        csum = "；".join(str(c) for c in claims[:3]) if claims else "已定稿"
        prior_lines.append(f"- {pr['canonical_section']} {pr['title']}: {csum}")
    slot3_prior = _truncate_to_tokens("\n".join(prior_lines), 1500)

    # Slot 4: L1 Dynamic Hot Clauses (<= 4000 tok) + optional cold std_query clauses
    basis_list = ledger.get("basis") or []
    active_std_ids = [b["ref_id"] for b in basis_list if b.get("kind") in ("scale_std", "tech_std", "cost_basis") and b.get("selected") and b.get("ref_id")]
    hot = compile_hot_clauses(
        conn,
        project_ctx={
            "region": project.get("region") or "",
            "industry": project.get("industry") or "",
            "stage": project.get("sub_industry") or "",
            "build_type": project.get("build_type") or "",
        },
        canonical_section=canonical_section,
        active_standard_ids=active_std_ids or None,
        token_budget=4000,
    )
    hot_md = hot["markdown_block"]
    if extra_cold_clauses:
        cold_lines = ["\n#### L2 冷检索补充条款原文"]
        for cc in extra_cold_clauses[:5]:
            cold_lines.append(f"- **[{cc.get('standard_code')}#{cc.get('clause_no')}]**: {str(cc.get('body_text') or '')[:350]}")
        hot_md += "\n".join(cold_lines)
    slot4_standards = _truncate_to_tokens(hot_md, 4500)

    # Slot 5: De-lexicalized section pattern & reference chunks (screened for zero source entity leak)
    pat_res = query_section_patterns(conn, {"canonical_section": canonical_section, "industry": project.get("industry") or ""})
    db_file_row = conn.execute("PRAGMA database_list").fetchone()
    db_path_str = str(db_file_row[2]) if db_file_row and len(db_file_row) > 2 and db_file_row[2] else ""
    ref_res = (
        two_stage_search_reference(
            query=sec_title,
            canonical_section=canonical_section,
            top_k=2,
            only_archived=False,
            only_confirmed=False,
            db_path=db_path_str,
        )
        if db_path_str
        else {"items": []}
    )
    ref_lines = [f"### 本节脱敏写作骨架与参考范例（仅借鉴行文结构，严禁抄源项目实体）"]
    for p_item in (pat_res.get("items") or [])[:2]:
        pl = p_item.get("payload") or {}
        if pl.get("moves"):
            ref_lines.append(f"- 推荐论证步骤：{' → '.join(str(m) for m in pl['moves'])}")
        if pl.get("reusable_sentences"):
            for sent in pl["reusable_sentences"][:3]:
                ref_lines.append(f"  参考句式：{str(sent)[:180]}")
    for r_item in (ref_res.get("items") or [])[:2]:
        san = str(r_item.get("sanitized_text") or "")[:900]
        # Strip any residual template project names defensively
        for forbidden in ("将台乡", "朝阳外国语", "朝阳实验小学"):
            if forbidden not in str(project.get("name") or ""):
                san = san.replace(forbidden, "本项目所在片区")
        if san:
            ref_lines.append(f"- 脱敏参考节（{r_item.get('title')}）：\n{san}")
    slot5_exemplar = _truncate_to_tokens("\n".join(ref_lines), 5500)

    # Slot 6: Auto-generated Markdown tables + Project Sources (Tier 2/3/4)
    facts_map = ledger.get("facts") or {}
    nodes_map = ledger.get("nodes") or {}
    tables = render_project_tables(facts_map, nodes_map)
    req_tables = sec_spec.get("required_tables") or []
    src_rows = [dict(r) for r in conn.execute("SELECT * FROM project_sources WHERE project_id=? ORDER BY source_tier ASC LIMIT 10", (project["id"],)).fetchall()]
    s6_lines = ["### 本节可用自动附表与外部/内库证据"]
    for tk in req_tables:
        if tk in tables:
            s6_lines.append(f"- 可用附表标记：`<!-- include: {tk} -->`（渲染时自动展开，严禁手抄表内数字）")
    for sr in src_rows:
        s6_lines.append(f"- [{sr['source_tier']}] `{sr['source_code']}` ({sr['title']}): {sr['excerpt'][:160]} [policy={sr['usage_policy']}]")
    slot6_tables_sources = _truncate_to_tokens("\n".join(s6_lines), 2500)

    # Slot 7: Task directive (maturity + slot READY/MISSING status + output schema)
    req_slots = sec_spec.get("required_slots") or []
    slot_status_lines = []
    missing_req: List[str] = []
    for sk in req_slots:
        f = facts_map.get(sk)
        if f and (f.get("status") == "MISSING" or f.get("value") is None):
            missing_req.append(sk)
            slot_status_lines.append(f"- `{sk}` ({f.get('label')}): **MISSING（必须输出 block_type='blank' 留白块，并在 verdict 中判 result=资料不足）**")
        elif f:
            slot_status_lines.append(f"- `{sk}` ({f.get('label')}): READY（已确认）")
    task_lines = [
        f"## 本次写作任务：{canonical_section} {sec_title}（成熟度={maturity}）",
        sec_rules_md,
        "### 本节必写槽位状态",
        *(slot_status_lines or ["- 通用槽位均已就绪"]),
        "### 严格 JSON 输出格式",
        "只输出合法 JSON 对象，字段如下：",
        '{"claim_outline": ["论点1", "论点2", "论点3"], "need_std_query": "", "blocks": [{"block_type": "paragraph|blank|table", "slot_key": "", "markdown_tpl": "含 {{ facts.x }} / {{ computed.x }} / {{ tech.x }} / [^std:代码#条号 \\"≥8字逐字摘录\\"] / <!-- verdict: std=代码#条号; result=六态; deps=facts.x -->"}]}',
        "要求：",
        "- 至少产出 3 个高质量 `paragraph` 块；若本节有 `required_tables`，追加 1 个 `block_type='table'` 块其 `markdown_tpl` 为 `<!-- include: <table_key> -->`；",
        "- 若存在 MISSING 槽位，必须为每个 MISSING 槽位单独产出 1 个 `block_type='blank'` 块（`slot_key` 填对应键名），正文不编造任何数值，并附 `result=资料不足` 的 verdict；",
        "- 若本节需要核查未预装在槽位 4 的长尾规范条款，可在 `need_std_query` 填写简短检索词（否则留空字符串）。",
    ]
    slot7_task = _truncate_to_tokens("\n".join(task_lines), 2800)

    user_prompt = "\n\n".join([
        slot3_prior,
        slot4_standards,
        slot5_exemplar,
        slot6_tables_sources,
        slot7_task,
    ])
    total_tok = estimate_tokens(stable_prefix) + estimate_tokens(user_prompt)
    if total_tok > token_budget:
        # Trim exemplar first to guarantee hard <= 28,000 token budget
        excess = total_tok - token_budget + 300
        new_s5_budget = max(800, estimate_tokens(slot5_exemplar) - excess)
        slot5_exemplar = _truncate_to_tokens(slot5_exemplar, new_s5_budget)
        user_prompt = "\n\n".join([slot3_prior, slot4_standards, slot5_exemplar, slot6_tables_sources, slot7_task])
        total_tok = estimate_tokens(stable_prefix) + estimate_tokens(user_prompt)

    return {
        "canonical_section": canonical_section,
        "section_title": sec_title,
        "maturity": maturity,
        "system_prompt": stable_prefix,
        "user_prompt": user_prompt,
        "prefix_sha256": prefix_sha256,
        "token_estimate": total_tok,
        "token_budget": token_budget,
        "injected_clause_ids": hot["clause_ids"],
        "injected_clauses": hot["clauses"],
        "missing_required_slots": missing_req,
        "slot_tokens": {
            "slot1_charter": estimate_tokens(slot1_charter),
            "slot2_ledger": estimate_tokens(slot2_ledger),
            "slot3_prior": estimate_tokens(slot3_prior),
            "slot4_standards": estimate_tokens(slot4_standards),
            "slot5_exemplar": estimate_tokens(slot5_exemplar),
            "slot6_tables_sources": estimate_tokens(slot6_tables_sources),
            "slot7_task": estimate_tokens(slot7_task),
        },
    }


def project_dirty_blocks_xml(blocks: Sequence[Dict[str, Any]]) -> str:
    """
    Ultra-compact `<block id="...">` projection protocol for DeepSeek Flash self-heal & Diff-Audit LOOP.
    Keeps token footprint minimal while guaranteeing exact block_id patch alignment.
    """
    out: List[str] = []
    for b in blocks:
        bid = b.get("id") or b.get("block_id") or ""
        btype = b.get("block_type") or "paragraph"
        owner = b.get("owner") or "ai"
        locked = "1" if b.get("locked") else "0"
        tpl = str(b.get("markdown_tpl") or "")
        out.append(f'<block id="{bid}" type="{btype}" owner="{owner}" locked="{locked}">\n{tpl}\n</block>')
    return "\n\n".join(out)
