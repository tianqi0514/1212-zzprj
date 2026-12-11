"""
P2 Module 3 Writing Harness Core (`writing_harness.py` — Plan-C Evolved):
- 1 Python deterministic scheduler (Wave 1 -> Wave 2 -> Wave 3) + 2 LLM roles (deepseek_flash 90% / deepseek_v4_pro 10%)
- 3-stage progressive maturity (SKELETON -> CORE -> FULL with hard open_blanks==0 gate)
- Single-section self-heal state machine (R1-R2 Flash -> R3 deepseek_v4_pro -> escalation_md graceful stop)
- Targeted semantic layer: zero-history mandatory blind re-derivation, fast style screen, in-memory metamorphic tests, 20-case review regression
- Local edit -> global propagation `Diff-Audit LOOP` (0.1s recalc + xref_index + <block id> patch + human-lock PatchSuggestion)
- North-star metric: character-level `expert_edit_rate` per 1,000 chars vs `ai_v1_snapshot_text`
- 7-tier risk-sorted Review Brief + verify-ignore false-positive telemetry
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import sqlite3
import threading
import uuid
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from context_assembler import assemble_section_context, load_writing_pack, project_dirty_blocks_xml
from db import DEFAULT_DB_PATH, get_conn, utc_now
from deduction_calc import compute_sensitivity, evaluate_deduction_in_memory, generate_data_request, load_deduction_pack, render_project_tables
from model_router import call_routed_json
from project_engine import _load_facts_map, append_decision, get_ledger, get_project, run_project_deduction, upsert_project_facts
from std_search import normalize_std_code, std_query
from writing_verifier import parse_citations_in_text, parse_verdicts_in_text, render_block_template, verify_section_blocks
from xref_engine import build_xref_index, extract_block_slot_refs, get_impacted_targets


class OptimisticLockError(Exception):
    pass


def seed_review_cases(conn: sqlite3.Connection) -> int:
    wpack = load_writing_pack("教育设施")
    now = utc_now()
    inserted = 0
    for rc in wpack.get("review_cases") or []:
        cid = str(rc.get("id") or "")
        if not cid:
            continue
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO review_cases (
                id, industry, applies_to_json, source_label, original_comment,
                check_type, rule_spec_json, rubric, is_builtin, enabled, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)
            """,
            (
                cid,
                str(wpack.get("industry") or "教育设施"),
                json.dumps(rc.get("applies_to") or [], ensure_ascii=False),
                str(rc.get("source") or ""),
                str(rc.get("comment") or ""),
                str(rc.get("check_type") or "deterministic"),
                json.dumps(rc.get("rule_spec") or {}, ensure_ascii=False),
                str(rc.get("rubric") or ""),
                now,
            ),
        )
        if cur.rowcount:
            inserted += 1
    return inserted


def _ensure_project_sections(conn: sqlite3.Connection, project_id: str) -> List[Dict[str, Any]]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    wpack = load_writing_pack(proj["industry"])
    sections_cfg = wpack.get("sections") or {}
    now = utc_now()
    for csec, spec in sections_cfg.items():
        sid = f"psec-{hashlib.sha1(f'{project_id}:{csec}'.encode('utf-8')).hexdigest()[:12]}"
        conn.execute(
            """
            INSERT OR IGNORE INTO project_sections (
                id, project_id, canonical_section, title, wave, maturity, status, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'SKELETON', 'empty', ?)
            """,
            (sid, project_id, csec, str(spec.get("title") or csec), int(spec.get("wave") or 1), now),
        )
    conn.commit()
    rows = conn.execute(
        "SELECT * FROM project_sections WHERE project_id=? ORDER BY canonical_section ASC",
        (project_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _get_active_ledger_or_raise(conn: sqlite3.Connection, project_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)
    if int(p.get("current_ledger_version") or 0) < 1:
        raise ValueError("尚未发布模块二底账快照（current_ledger_version=0），请先在「立项推演」核对并发布底账后再启动写作。")
    ldg_res = get_ledger(conn, project_id)
    if not ldg_res.get("found"):
        raise ValueError("未找到已发布底账快照")
    return p, ldg_res["ledger"]


def _format_section_detail(conn: sqlite3.Connection, sec_row: Dict[str, Any]) -> Dict[str, Any]:
    sid = sec_row["id"]
    blocks = [
        {
            **dict(r),
            "locked": bool(r["locked"]),
            "stale": bool(r["stale"]),
            "slot_refs": json.loads(r["slot_refs_json"] or "[]"),
            "citations": json.loads(r["citations_json"] or "[]"),
        }
        for r in conn.execute("SELECT * FROM section_blocks WHERE section_id=? ORDER BY sort_order ASC, id ASC", (sid,)).fetchall()
    ]
    verdicts = [
        {**dict(r), "deps": json.loads(r["deps_json"] or "[]")}
        for r in conn.execute("SELECT * FROM section_verdicts WHERE section_id=?", (sid,)).fetchall()
    ]
    patches = [
        {**dict(r), "audit_notes": json.loads(r["audit_notes_json"] or "[]")}
        for r in conn.execute("SELECT * FROM section_patches WHERE section_id=? AND status='pending' ORDER BY created_at DESC", (sid,)).fetchall()
    ]
    open_blanks = sum(1 for b in blocks if b["block_type"] == "blank")
    blind_conflicts = sum(1 for v in verdicts if v.get("blind_match") == 0)
    return {
        **sec_row,
        "claim_outline": json.loads(sec_row.get("claim_outline_json") or "[]"),
        "last_verify": json.loads(sec_row.get("last_verify_json") or "{}"),
        "blocks": blocks,
        "verdicts": verdicts,
        "pending_patches": patches,
        "open_blanks": open_blanks,
        "blind_conflicts": blind_conflicts,
    }


def list_project_sections(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    rows = _ensure_project_sections(conn, project_id)
    items = [_format_section_detail(conn, r) for r in rows]
    return {"ok": True, "project_id": project_id, "total": len(items), "items": items}


def init_section_skeleton(
    conn: sqlite3.Connection,
    project_id: str,
    canonical_section: str,
    actor: str = "tianqi",
) -> Dict[str, Any]:
    """0-LLM deterministic SKELETON initializer: creates slot inventory + BlankBlocks for MISSING inputs."""
    p, ldg = _get_active_ledger_or_raise(conn, project_id)
    _ensure_project_sections(conn, project_id)
    sec = conn.execute(
        "SELECT * FROM project_sections WHERE project_id=? AND canonical_section=?",
        (project_id, canonical_section),
    ).fetchone()
    if not sec:
        raise ValueError(f"章节不存在: {canonical_section}")
    sec_d = dict(sec)
    wpack = load_writing_pack(p["industry"])
    spec = (wpack.get("sections") or {}).get(canonical_section) or {}
    facts_map = ldg["facts"]
    nodes_map = ldg["nodes"]
    tables = render_project_tables(facts_map, nodes_map)
    now = utc_now()

    # Keep any existing human-locked blocks untouched
    existing_locked = [
        dict(r)
        for r in conn.execute("SELECT * FROM section_blocks WHERE section_id=? AND (owner='human' OR locked=1)", (sec_d["id"],)).fetchall()
    ]
    conn.execute("DELETE FROM section_blocks WHERE section_id=? AND owner!='human' AND locked=0", (sec_d["id"],))

    sec_slug = canonical_section.replace(".", "_")
    order = len(existing_locked) + 1
    new_blocks: List[Tuple[str, str, str]] = []  # (block_type, slot_key, markdown_tpl)

    req_slots = spec.get("required_slots") or []
    ready_slots = []
    for sk in req_slots:
        f = facts_map.get(sk)
        if f and (f.get("status") == "MISSING" or f.get("value") is None):
            mc = (spec.get("mandatory_check_clauses") or [""])[0]
            vtag = f"\n<!-- verdict: std={mc}; result=资料不足; deps=facts.{sk} -->" if mc else ""
            new_blocks.append((
                "blank",
                sk,
                f"【资料留白】缺失关键参数：{f.get('label') or sk}（`facts.{sk}`）。请在补充客户资料后解锁本段扩写。{vtag}",
            ))
        elif f:
            ready_slots.append(sk)

    if ready_slots:
        slot_exprs = "、".join(
            f"{facts_map[sk].get('label')} {{{{ tech.{sk[5:]} }}}}" if sk.startswith("tech.") else f"{facts_map[sk].get('label')} {{{{ facts.{sk} }}}} {facts_map[sk].get('unit') or ''}".strip()
            for sk in ready_slots[:5]
        )
        new_blocks.insert(0, (
            "paragraph",
            "",
            f"【骨架就绪槽位】本节（{sec_d['title']}）已锁定核心底账条件：{slot_exprs}。可点击「生成核心版」由 DeepSeek Flash 结合规范原文展开论证。",
        ))
    else:
        new_blocks.insert(0, (
            "paragraph",
            "",
            f"【骨架就绪】本节（{sec_d['title']}）核心前提已齐备，待启动核心版写作。",
        ))

    for tk in (spec.get("required_tables") or []):
        if tk in tables:
            new_blocks.append(("table", tk, f"<!-- include: {tk} -->"))

    proj_tag = re.sub(r"[^A-Za-z0-9]", "", project_id)[-6:] or "prj"
    for idx, (btype, skey, tpl) in enumerate(new_blocks, order):
        bid = f"blk_{proj_tag}_{sec_slug}_{idx:02d}"
        exists_row = conn.execute("SELECT 1 FROM section_blocks WHERE id=?", (bid,)).fetchone()
        if exists_row or any(eb["id"] == bid for eb in existing_locked):
            bid = f"blk_{proj_tag}_{sec_slug}_{idx:02d}_{uuid.uuid4().hex[:4]}"
        rendered, annot = render_block_template(tpl, facts_map, nodes_map, tables)
        srefs = extract_block_slot_refs(tpl, skey)
        cites = parse_citations_in_text(tpl)
        conn.execute(
            """
            INSERT INTO section_blocks (
                id, project_id, section_id, sort_order, block_type, slot_key,
                markdown_tpl, rendered_text, annotated_text, owner, locked, version,
                slot_refs_json, citations_json, stale, stale_reason, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai', 0, 1, ?, ?, 0, '', ?, ?)
            """,
            (
                bid, project_id, sec_d["id"], idx, btype, skey, tpl, rendered, annot,
                json.dumps(srefs, ensure_ascii=False), json.dumps(cites, ensure_ascii=False), actor, now,
            ),
        )

    conn.execute(
        "UPDATE project_sections SET maturity='SKELETON', status='ready', ledger_version=?, updated_at=? WHERE id=?",
        (int(ldg["version"]), now, sec_d["id"]),
    )
    conn.commit()
    updated = dict(conn.execute("SELECT * FROM project_sections WHERE id=?", (sec_d["id"],)).fetchone())
    sec_detail = _format_section_detail(conn, updated)
    return {"ok": True, "section": sec_detail, "blocks": sec_detail["blocks"]}


def _compute_char_edit_rate(ai_v1_text: str, current_text: str) -> float:
    """North-star metric: character edits per 1,000 characters vs AI v1 baseline."""
    if not ai_v1_text:
        return 0.0
    sm = difflib.SequenceMatcher(None, ai_v1_text, current_text)
    changed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            changed += max(i2 - i1, j2 - j1)
    return round(changed / max(1, len(ai_v1_text)) * 1000.0, 2)


def _sync_section_verdicts(conn: sqlite3.Connection, project_id: str, section_id: str, verdicts: List[Dict[str, Any]]) -> None:
    now = utc_now()
    # Preserve prior blind-audit results if same (block_id, standard_code, clause_no, result)
    prev = {}
    for r in conn.execute("SELECT * FROM section_verdicts WHERE section_id=?", (section_id,)).fetchall():
        prev[(r["block_id"], normalize_std_code(r["standard_code"]), r["clause_no"], r["result"])] = dict(r)
    conn.execute("DELETE FROM section_verdicts WHERE section_id=?", (section_id,))
    for v in verdicts:
        if not v.get("standard_code") or not v.get("result"):
            continue
        vid = f"vd-{uuid.uuid4().hex[:12]}"
        k = (v["block_id"], normalize_std_code(v["standard_code"]), v["clause_no"], v["result"])
        old = prev.get(k)
        conn.execute(
            """
            INSERT INTO section_verdicts (
                id, project_id, section_id, block_id, standard_code, clause_no,
                result, deps_json, blind_result, blind_reason, blind_model_id, blind_match, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vid, project_id, section_id, v["block_id"], v["standard_code"], v["clause_no"],
                v["result"], json.dumps(v.get("deps") or [], ensure_ascii=False),
                old["blind_result"] if old else "",
                old["blind_reason"] if old else "",
                old["blind_model_id"] if old else "",
                old["blind_match"] if old else None,
                now,
            ),
        )


def _format_errors_for_llm(errors: List[Dict[str, Any]]) -> str:
    lines = ["以下是服务端硬门禁 V1–V7 拦截的三段式报错，请按「位置 + 原因 + 精确动作」逐条修复："]
    for e in errors:
        lines.append(f"[{e['level']}][{e['rule_code']}] {e['block_id']}:L{e['line_no']}\n  原因: {e['reason']}\n  动作: {e['exact_action']}")
    return "\n".join(lines)


def generate_section(
    conn: sqlite3.Connection,
    project_id: str,
    canonical_section: str,
    *,
    maturity: str = "CORE",
    actor: str = "tianqi",
    offline_free_only: bool = False,
    mock_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Generate or upgrade a section (`SKELETON` | `CORE` | `FULL`):
    - Enforces published ledger >= 1
    - Enforces `FULL` hard gate (`open_blanks == 0`)
    - Runs <= 28K context assembly + optional <=2 cold `std_query` lookups
    - Enforces V1-V7 hard gate with 3-round self-heal (R1-2 Flash -> R3 deepseek_v4_pro -> escalation_md)
    - Never overwrites `owner='human'` locked blocks
    """
    mat = str(maturity or "CORE").upper()
    if mat == "SKELETON":
        return init_section_skeleton(conn, project_id, canonical_section, actor=actor)

    p, ldg = _get_active_ledger_or_raise(conn, project_id)
    _ensure_project_sections(conn, project_id)
    sec = conn.execute(
        "SELECT * FROM project_sections WHERE project_id=? AND canonical_section=?",
        (project_id, canonical_section),
    ).fetchone()
    if not sec:
        raise ValueError(f"章节不存在: {canonical_section}")
    sec_d = dict(sec)
    sid = sec_d["id"]
    wpack = load_writing_pack(p["industry"])
    spec = (wpack.get("sections") or {}).get(canonical_section) or {}
    facts_map = ldg["facts"]
    nodes_map = ldg["nodes"]
    tables = render_project_tables(facts_map, nodes_map)

    # HARD GATE: FULL maturity forbidden when open_blanks > 0!
    req_slots = spec.get("required_slots") or []
    missing_req = [
        sk for sk in req_slots
        if sk in facts_map and (facts_map[sk].get("status") == "MISSING" or facts_map[sk].get("value") is None)
    ]
    existing_blanks = [
        r["slot_key"]
        for r in conn.execute("SELECT slot_key FROM section_blocks WHERE section_id=? AND block_type='blank'", (sid,)).fetchall()
        if r["slot_key"] and (r["slot_key"] not in facts_map or facts_map[r["slot_key"]].get("status") == "MISSING")
    ]
    all_open_blanks = list(dict.fromkeys(missing_req + existing_blanks))
    if mat == "FULL" and all_open_blanks:
        raise ValueError(f"无法进入完整终稿（FULL）：尚有 {len(all_open_blanks)} 处资料留白未清零（{', '.join(all_open_blanks)}），请先补齐资料后再扩写。")

    # Preserve existing locked human blocks
    existing_blocks = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT * FROM section_blocks WHERE section_id=? ORDER BY sort_order ASC", (sid,)).fetchall()
    }
    locked_blocks = [b for b in existing_blocks.values() if b["owner"] == "human" or b["locked"]]

    conn.execute("UPDATE project_sections SET status='generating', updated_at=? WHERE id=?", (utc_now(), sid))
    conn.commit()

    # Step 1: Assemble <= 28K context (+ up to 2 cold std_query rounds if requested)
    extra_cold: List[Dict[str, Any]] = []
    ctx = assemble_section_context(conn, p, ldg, canonical_section, maturity=mat)
    draft_raw, call_meta = call_routed_json(
        conn,
        stage="chapter_drafting",
        system_prompt=ctx["system_prompt"],
        user_prompt=ctx["user_prompt"],
        project_id=project_id,
        max_tokens=3600,
        offline_free_only=offline_free_only,
        mock_fn=mock_fn,
    )
    for _cold_i in range(2):
        need_q = str(draft_raw.get("need_std_query") or "").strip()
        if not need_q:
            break
        qres = std_query(conn, {"query": need_q, "specialty": spec.get("specialty") or "", "region": p.get("region") or "", "top_k": 3})
        if not qres.get("items"):
            break
        extra_cold.extend(qres["items"])
        ctx = assemble_section_context(conn, p, ldg, canonical_section, maturity=mat, extra_cold_clauses=extra_cold)
        draft_raw, call_meta = call_routed_json(
            conn,
            stage="chapter_drafting",
            system_prompt=ctx["system_prompt"],
            user_prompt=ctx["user_prompt"] + "\n\n（已补充上述冷检索条款，本次请将 need_std_query 置空并直接输出完整 blocks JSON。）",
            project_id=project_id,
            max_tokens=3600,
            offline_free_only=offline_free_only,
            mock_fn=mock_fn,
        )

    sec_slug = canonical_section.replace(".", "_")
    claim_outline = draft_raw.get("claim_outline") or []
    raw_blocks = draft_raw.get("blocks") or []
    candidate_blocks: List[Dict[str, Any]] = []
    for idx, rb in enumerate(raw_blocks, 1):
        if not isinstance(rb, dict):
            continue
        bid = str(rb.get("id") or rb.get("block_id") or f"blk_{sec_slug}_{idx:02d}")
        # Never collide with a human-locked block ID
        if bid in existing_blocks and (existing_blocks[bid]["owner"] == "human" or existing_blocks[bid]["locked"]):
            bid = f"blk_{sec_slug}_ai_{idx:02d}"
        candidate_blocks.append({
            "id": bid,
            "block_type": str(rb.get("block_type") or "paragraph"),
            "slot_key": str(rb.get("slot_key") or ""),
            "markdown_tpl": str(rb.get("markdown_tpl") or ""),
            "owner": "ai",
            "locked": 0,
        })

    # Combine locked human blocks + newly generated AI blocks for verification
    gate_mode = mat == "FULL"
    mand_clauses = spec.get("mandatory_check_clauses") or []

    def _run_verify(blks: List[Dict[str, Any]], rno: int, mref: str) -> Dict[str, Any]:
        combined = [*locked_blocks, *blks]
        vres = verify_section_blocks(
            conn,
            project=p,
            canonical_section=canonical_section,
            blocks=combined,
            facts_map=facts_map,
            nodes_map=nodes_map,
            gate_mode=gate_mode,
            mandatory_clauses_required=mand_clauses,
            existing_blocks_by_id=existing_blocks,
            actor_is_ai=True,
        )
        conn.execute(
            """
            INSERT INTO section_verify_runs (
                id, project_id, section_id, round_no, model_ref, gate_mode, passed,
                errors_json, warnings_json, ignores_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"vr-{uuid.uuid4().hex[:12]}", project_id, sid, rno, mref, 1 if gate_mode else 0,
                1 if vres["passed"] else 0,
                json.dumps(vres["errors"], ensure_ascii=False),
                json.dumps(vres["warnings"], ensure_ascii=False),
                json.dumps(vres["ignores"], ensure_ascii=False),
                utc_now(),
            ),
        )
        conn.commit()
        return vres

    # Step 2: Hard-gate verification + 3-round self-heal (R1-2 Flash -> R3 deepseek_v4_pro -> escalation)
    verify_res = _run_verify(candidate_blocks, 0, call_meta["model_ref"])
    heal_trace: List[Dict[str, Any]] = []

    for heal_round, stage_name in ((1, "verify_self_heal_r1"), (2, "verify_self_heal_r2"), (3, "verify_self_heal_r3")):
        if verify_res["passed"]:
            break
        err_block_ids = {e["block_id"] for e in verify_res["errors"]}
        has_cross_block_err = any(e["rule_code"] in ("V5", "V6") for e in verify_res["errors"])
        dirty = candidate_blocks if has_cross_block_err else ([b for b in candidate_blocks if b["id"] in err_block_ids] or candidate_blocks)
        xml_proj = project_dirty_blocks_xml(dirty)
        err_text = _format_errors_for_llm(verify_res["errors"])
        avail_clauses_md = "\n".join(
            f"- [{cl.get('standard_code')}#{cl.get('clause_no')}]: {str(cl.get('body_text') or '')[:220]}"
            for cl in (ctx.get("injected_clauses") or [])[:15]
        )
        heal_user = (
            f"## 局部硬门禁修复任务（第 {heal_round} 轮 · {canonical_section} {sec_d['title']}）\n"
            f"### 本节上下文可用权威条款（严禁编造此清单之外的条款号）\n{avail_clauses_md or '（仅限使用下方块内已核实条款）'}\n\n"
            f"### 待修复的标脏 Block（`<block id>` 轻量投影，必须原样保留 id）\n{xml_proj}\n\n"
            f"{err_text}\n\n"
            '请逐条消除上述所有 ERROR（特别注意：不存在的条款号请删除或改为上方清单内的真实条款+逐字摘录；V5 同章结论冲突请统一为同一结论或删除重复 verdict），'
            '严格只输出 JSON：`{"patches": [{"block_id": "原样复制<block id>", "markdown_tpl": "修复后的完整块模板文本"}]}`'
        )
        try:
            heal_out, hmeta = call_routed_json(
                conn,
                stage=stage_name,
                system_prompt=ctx["system_prompt"],
                user_prompt=heal_user,
                project_id=project_id,
                max_tokens=3600,
                temperature=0.05,
                offline_free_only=offline_free_only,
                mock_fn=mock_fn,
            )
            patch_map: Dict[str, str] = {}
            raw_patches = heal_out.get("patches")
            if isinstance(raw_patches, dict):
                for k, v in raw_patches.items():
                    if isinstance(v, str) and v.strip():
                        patch_map[str(k)] = v
                    elif isinstance(v, dict) and v.get("markdown_tpl"):
                        patch_map[str(k)] = str(v["markdown_tpl"])
            else:
                plist = raw_patches if isinstance(raw_patches, list) else (heal_out.get("blocks") if isinstance(heal_out.get("blocks"), list) else [])
                for idx_p, pt in enumerate(plist):
                    if not isinstance(pt, dict):
                        continue
                    bid_p = str(pt.get("block_id") or pt.get("id") or "").strip()
                    tpl_p = str(pt.get("markdown_tpl") or "").strip()
                    if bid_p and tpl_p:
                        patch_map[bid_p] = tpl_p
                    elif not bid_p and tpl_p and idx_p < len(dirty):
                        patch_map[dirty[idx_p]["id"]] = tpl_p
            for cb in candidate_blocks:
                if cb["id"] in patch_map and patch_map[cb["id"]]:
                    cb["markdown_tpl"] = patch_map[cb["id"]]
            verify_res = _run_verify(candidate_blocks, heal_round, hmeta["model_ref"])
            heal_trace.append({
                "round": heal_round,
                "stage": stage_name,
                "model_ref": hmeta["model_ref"],
                "model_id": hmeta["model_id"],
                "remaining_errors": verify_res["error_count"],
            })
        except Exception as exc:
            heal_trace.append({"round": heal_round, "stage": stage_name, "error": str(exc)})
            break

    escalation_md = ""
    final_status = "ready"
    if not verify_res["passed"]:
        final_status = "escalated"
        esc_lines = [
            f"# 硬门禁自愈升级单（{canonical_section} {sec_d['title']}）",
            f"- 经过 3 轮自愈（R1–R2 Flash，R3 deepseek-v4-pro）仍有 **{verify_res['error_count']}** 项硬门禁错误，已自动停止并转人工处置。",
            "## 剩余错误清单",
        ]
        for e in verify_res["errors"]:
            esc_lines.append(f"- **[{e['rule_code']}] {e['block_id']}:L{e['line_no']}**：{e['reason']} → {e['exact_action']}")
        esc_lines.append("## 自愈轨迹")
        for ht in heal_trace:
            esc_lines.append(f"- Round {ht.get('round')} ({ht.get('stage')} / {ht.get('model_id', '')}): 剩余错误 {ht.get('remaining_errors', ht.get('error'))}")
        escalation_md = "\n".join(esc_lines)

    # Step 3: Persist AI blocks (never touching human-locked blocks!)
    now = utc_now()
    conn.execute("DELETE FROM section_blocks WHERE section_id=? AND owner!='human' AND locked=0", (sid,))
    sort_idx = 1
    for lb in locked_blocks:
        conn.execute("UPDATE section_blocks SET sort_order=? WHERE id=?", (sort_idx, lb["id"]))
        sort_idx += 1

    all_rendered_parts: List[str] = [lb.get("rendered_text") or "" for lb in locked_blocks]
    used_bids: Set[str] = {lb["id"] for lb in locked_blocks}
    bid_remap: Dict[str, str] = {}
    proj_tag = re.sub(r"[^A-Za-z0-9]", "", project_id)[-6:] or "prj"
    sec_slug = re.sub(r"[^A-Za-z0-9]+", "_", canonical_section).strip("_")
    for cb in candidate_blocks:
        orig_bid = str(cb["id"] or f"blk_{proj_tag}_{sec_slug}_{sort_idx:02d}")
        final_bid = orig_bid
        if final_bid in used_bids or conn.execute("SELECT 1 FROM section_blocks WHERE id=?", (final_bid,)).fetchone():
            final_bid = f"blk_{proj_tag}_{sec_slug}_{sort_idx:02d}_{uuid.uuid4().hex[:4]}"
            bid_remap[orig_bid] = final_bid
        used_bids.add(final_bid)
        cb["id"] = final_bid
        rendered, annot = render_block_template(cb["markdown_tpl"], facts_map, nodes_map, tables)
        srefs = extract_block_slot_refs(cb["markdown_tpl"], cb["slot_key"])
        cites = parse_citations_in_text(cb["markdown_tpl"])
        conn.execute(
            """
            INSERT INTO section_blocks (
                id, project_id, section_id, sort_order, block_type, slot_key,
                markdown_tpl, rendered_text, annotated_text, owner, locked, version,
                slot_refs_json, citations_json, stale, stale_reason, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai', 0, 1, ?, ?, 0, '', ?, ?)
            """,
            (
                final_bid, project_id, sid, sort_idx, cb["block_type"], cb["slot_key"],
                cb["markdown_tpl"], rendered, annot,
                json.dumps(srefs, ensure_ascii=False), json.dumps(cites, ensure_ascii=False), actor, now,
            ),
        )
        all_rendered_parts.append(rendered)
        sort_idx += 1

    full_rendered = "\n\n".join(x for x in all_rendered_parts if x)
    ai_v1 = sec_d.get("ai_v1_snapshot_text") or (full_rendered if verify_res["passed"] else "")
    edit_rate = _compute_char_edit_rate(ai_v1, full_rendered) if ai_v1 else None

    remapped_verdicts = [
        {**v, "block_id": bid_remap.get(v.get("block_id") or "", v.get("block_id") or "")}
        for v in verify_res["verdicts_extracted"]
    ]
    _sync_section_verdicts(conn, project_id, sid, remapped_verdicts)

    conn.execute(
        """
        UPDATE project_sections
        SET maturity=?, status=?, claim_outline_json=?, ledger_version=?,
            ai_v1_snapshot_text=?, expert_edit_rate=?, last_context_tokens=?,
            last_prefix_sha256=?, last_verify_json=?, escalation_md=?, updated_at=?
        WHERE id=?
        """,
        (
            mat, final_status, json.dumps(claim_outline, ensure_ascii=False), int(ldg["version"]),
            ai_v1, edit_rate, int(ctx["token_estimate"]), ctx["prefix_sha256"],
            json.dumps({**verify_res, "heal_trace": heal_trace}, ensure_ascii=False), escalation_md, now, sid,
        ),
    )
    conn.execute("UPDATE projects SET status='writing', updated_at=? WHERE id=?", (now, project_id))
    conn.commit()

    updated = dict(conn.execute("SELECT * FROM project_sections WHERE id=?", (sid,)).fetchone())
    return {
        "ok": True,
        "section": _format_section_detail(conn, updated),
        "verify": verify_res,
        "heal_trace": heal_trace,
        "context_tokens": ctx["token_estimate"],
        "prefix_sha256": ctx["prefix_sha256"],
        "injected_clause_ids": ctx["injected_clause_ids"],
    }


def run_wave_pipeline_sync(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    waves: Optional[List[int]] = None,
    target_sections: Optional[List[str]] = None,
    maturity: str = "CORE",
    actor: str = "tianqi",
    offline_free_only: bool = False,
    mock_fn: Optional[Any] = None,
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Deterministic Python 3-Wave Scheduler (replaces permanent `lead` Agent):
    Strictly enforces Wave 1 gate -> Wave 2 gate -> Wave 3 gate (never lets Wave 2/3 start before prior Wave passes!).
    """
    p, ldg = _get_active_ledger_or_raise(conn, project_id)
    _ensure_project_sections(conn, project_id)
    wpack = load_writing_pack(p["industry"])
    wave_defs = sorted(wpack.get("waves") or [], key=lambda w: int(w.get("wave") or 1))
    req_waves = set(waves) if waves else {1, 2, 3}
    target_set = set(target_sections) if target_sections else None

    wave_logs: List[str] = [f"启动 3-Wave 确定性调度（项目={p['name']} · 底账=v{ldg['version']}）"]
    completed_waves: set[int] = set()
    # Check already-completed prior waves in DB if user invokes Wave 2 or Wave 3 directly
    for wd in wave_defs:
        wn = int(wd["wave"])
        all_w_secs = wd.get("sections") or []
        scoped = [s for s in all_w_secs if not target_set or s in target_set]
        check_secs = scoped if scoped else all_w_secs
        if check_secs:
            rows = conn.execute(
                f"SELECT status FROM project_sections WHERE project_id=? AND canonical_section IN ({','.join('?' for _ in check_secs)})",
                (project_id, *check_secs),
            ).fetchall()
            ready_cnt = sum(1 for r in rows if r["status"] in ("ready", "audited"))
            bad_cnt = sum(1 for r in rows if r["status"] in ("verify_failed", "escalated", "generating"))
            if scoped:
                if rows and ready_cnt == len(rows):
                    completed_waves.add(wn)
            elif wn not in req_waves and ready_cnt >= 1 and bad_cnt == 0:
                completed_waves.add(wn)

    results_by_sec: Dict[str, Any] = {}
    for wd in wave_defs:
        wn = int(wd["wave"])
        if wn not in req_waves:
            continue
        deps = [int(x) for x in (wd.get("depends_on") or [])]
        unmet = [d for d in deps if d not in completed_waves]
        if unmet:
            raise ValueError(f"波次依赖门禁拦截：Wave {wn} 依赖的前序波次 Wave {unmet} 尚未全部通过硬门禁")

        secs = [s for s in (wd.get("sections") or []) if not target_set or s in target_set]
        if not secs:
            completed_waves.add(wn)
            continue
        wave_logs.append(f"[Wave {wn} · {wd.get('name')}] 开始生成 {len(secs)} 个章节: {', '.join(secs)}")
        wave_ok = True
        for csec in secs:
            if progress_cb:
                progress_cb({"current_wave": wn, "current_section": csec, "logs": wave_logs})
            res = generate_section(
                conn, project_id, csec, maturity=maturity, actor=actor,
                offline_free_only=offline_free_only, mock_fn=mock_fn,
            )
            results_by_sec[csec] = {
                "status": res["section"]["status"],
                "passed": res["verify"]["passed"],
                "errors": res["verify"]["error_count"],
                "tokens": res["context_tokens"],
                "prefix_sha256": res["prefix_sha256"],
            }
            wave_logs.append(f"  - {csec}: status={res['section']['status']}, verify_errors={res['verify']['error_count']}, ctx={res['context_tokens']} tok")
            if res["section"]["status"] not in ("ready", "audited"):
                wave_ok = False
        if wave_ok:
            completed_waves.add(wn)
            wave_logs.append(f"[Wave {wn}] 全部章节硬门禁通过 ✓")
        else:
            wave_logs.append(f"[Wave {wn}] 存在升级拦截章节，暂停进入后续波次")
            break

    return {
        "ok": True,
        "project_id": project_id,
        "completed_waves": sorted(completed_waves),
        "sections": results_by_sec,
        "logs": wave_logs,
    }


def start_wave_job_async(
    db_path: str,
    project_id: str,
    *,
    waves: Optional[List[int]] = None,
    target_sections: Optional[List[str]] = None,
    maturity: str = "CORE",
    actor: str = "tianqi",
    offline_free_only: bool = False,
) -> Dict[str, Any]:
    conn = get_conn(db_path)
    try:
        # Validate ledger precondition synchronously before spawning thread
        _get_active_ledger_or_raise(conn, project_id)
        jid = f"wjob-{uuid.uuid4().hex[:12]}"
        now = utc_now()
        conn.execute(
            """
            INSERT INTO writing_jobs (id, project_id, job_type, status, progress_json, result_json, error_msg, created_at, updated_at)
            VALUES (?, ?, 'wave_run', 'queued', '{}', '{}', '', ?, ?)
            """,
            (jid, project_id, now, now),
        )
        conn.commit()
    finally:
        conn.close()

    def _worker():
        c = get_conn(db_path)
        try:
            c.execute("UPDATE writing_jobs SET status='running', updated_at=? WHERE id=?", (utc_now(), jid))
            c.commit()

            def _cb(prog: Dict[str, Any]):
                c.execute("UPDATE writing_jobs SET progress_json=?, updated_at=? WHERE id=?", (json.dumps(prog, ensure_ascii=False), utc_now(), jid))
                c.commit()

            res = run_wave_pipeline_sync(
                c, project_id, waves=waves, target_sections=target_sections,
                maturity=maturity, actor=actor, offline_free_only=offline_free_only, progress_cb=_cb,
            )
            c.execute(
                "UPDATE writing_jobs SET status='done', result_json=?, progress_json=?, updated_at=? WHERE id=?",
                (json.dumps(res, ensure_ascii=False), json.dumps({"logs": res["logs"]}, ensure_ascii=False), utc_now(), jid),
            )
            c.commit()
        except Exception as e:
            c.execute(
                "UPDATE writing_jobs SET status='failed', error_msg=?, updated_at=? WHERE id=?",
                (str(e), utc_now(), jid),
            )
            c.commit()
        finally:
            c.close()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return {"ok": True, "job_id": jid, "status": "queued"}


def get_writing_job(conn: sqlite3.Connection, job_id: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM writing_jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise ValueError(f"写作任务不存在: {job_id}")
    d = dict(row)
    return {
        "ok": True,
        "job": {
            **d,
            "progress": json.loads(d["progress_json"] or "{}"),
            "result": json.loads(d["result_json"] or "{}"),
        },
    }


def save_block_human(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "tianqi") -> Dict[str, Any]:
    bid = str(body.get("block_id") or body.get("id") or "").strip()
    row = conn.execute("SELECT * FROM section_blocks WHERE id=?", (bid,)).fetchone()
    if not row:
        raise ValueError(f"正文块不存在: {bid}")
    b = dict(row)
    if "expected_version" in body and body["expected_version"] is not None:
        if int(body["expected_version"]) != int(b["version"]):
            raise OptimisticLockError(f"块 {bid} 乐观锁冲突（当前版本 v{b['version']} != 提交版本 v{body['expected_version']}），请刷新后重试")

    new_tpl = str(body.get("markdown_tpl") if body.get("markdown_tpl") is not None else b["markdown_tpl"])
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (b["project_id"],)).fetchone())
    facts_map = _load_facts_map(conn, b["project_id"])
    pack = load_deduction_pack(proj["pack_id"])
    nodes_map = {
        r["node_key"]: {**dict(r), "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None}
        for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (b["project_id"],)).fetchall()
    }
    tables = render_project_tables(facts_map, nodes_map)
    rendered, annot = render_block_template(new_tpl, facts_map, nodes_map, tables)
    srefs = extract_block_slot_refs(new_tpl, b.get("slot_key") or "")
    cites = parse_citations_in_text(new_tpl)
    now = utc_now()
    new_ver = int(b["version"]) + 1
    new_locked = 1 if body.get("locked", True) else 0

    conn.execute(
        """
        UPDATE section_blocks
        SET markdown_tpl=?, rendered_text=?, annotated_text=?, owner='human', locked=?,
            version=?, slot_refs_json=?, citations_json=?, stale=0, stale_reason='', updated_by=?, updated_at=?
        WHERE id=?
        """,
        (new_tpl, rendered, annot, new_locked, new_ver, json.dumps(srefs, ensure_ascii=False), json.dumps(cites, ensure_ascii=False), actor, now, bid),
    )

    # Recompute north-star expert_edit_rate for this section
    sec = dict(conn.execute("SELECT * FROM project_sections WHERE id=?", (b["section_id"],)).fetchone())
    all_blks = [dict(r) for r in conn.execute("SELECT * FROM section_blocks WHERE section_id=? ORDER BY sort_order ASC", (b["section_id"],)).fetchall()]
    full_rendered = "\n\n".join(x["rendered_text"] for x in all_blks if x.get("rendered_text"))
    edit_rate = _compute_char_edit_rate(sec.get("ai_v1_snapshot_text") or "", full_rendered)
    conn.execute("UPDATE project_sections SET expert_edit_rate=?, updated_at=? WHERE id=?", (edit_rate, now, b["section_id"]))

    # Run V1-V7 non-blocking diagnostic + detect raw numeric edits hinting fact sync
    vres = verify_section_blocks(
        conn, project=proj, canonical_section=sec["canonical_section"],
        blocks=all_blks, facts_map=facts_map, nodes_map=nodes_map,
        gate_mode=(sec["maturity"] == "FULL"), actor_is_ai=False,
    )
    _sync_section_verdicts(conn, b["project_id"], b["section_id"], vres["verdicts_extracted"])
    conn.execute("UPDATE project_sections SET last_verify_json=? WHERE id=?", (json.dumps(vres, ensure_ascii=False), b["section_id"]))
    conn.commit()

    numeric_sync_hint = [e for e in vres["errors"] if e["rule_code"] == "V2"]
    updated_blk = dict(conn.execute("SELECT * FROM section_blocks WHERE id=?", (bid,)).fetchone())
    return {
        "ok": True,
        "block": {**updated_blk, "locked": bool(updated_blk["locked"]), "stale": bool(updated_blk["stale"])},
        "verify": vres,
        "expert_edit_rate": edit_rate,
        "numeric_sync_hint": numeric_sync_hint,
    }


def toggle_block_lock(conn: sqlite3.Connection, block_id: str, locked: Optional[bool], actor: str) -> Dict[str, Any]:
    row = conn.execute("SELECT id, owner, locked FROM section_blocks WHERE id=?", (block_id,)).fetchone()
    if not row:
        raise ValueError(f"块不存在: {block_id}")
    new_locked = (1 if locked else 0) if locked is not None else (0 if row["locked"] else 1)
    new_owner = "human" if new_locked else "ai"
    conn.execute("UPDATE section_blocks SET locked=?, owner=?, updated_by=?, updated_at=? WHERE id=?", (new_locked, new_owner, actor, utc_now(), block_id))
    conn.commit()
    return {"ok": True, "block_id": block_id, "locked": bool(new_locked), "owner": new_owner}


def run_blind_rederive(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    section_id: Optional[str] = None,
    verdict_ids: Optional[List[str]] = None,
    mock_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Independent Zero-History Mandatory Blind Re-derivation (routed to `deepseek_v4_pro`):
    Gives ONLY `deps` fact values + authoritative `std_clauses`原文 (NEVER the draft text!).
    Flags `blind_match=0` whenever independent verdict disagrees with draft verdict.
    """
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    facts_map = _load_facts_map(conn, project_id)
    nodes_map = {
        r["node_key"]: {**dict(r), "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None}
        for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (project_id,)).fetchall()
    }
    where = ["project_id=?"]
    params: List[Any] = [project_id]
    if section_id:
        where.append("section_id=?")
        params.append(section_id)
    if verdict_ids:
        where.append(f"id IN ({','.join('?' for _ in verdict_ids)})")
        params.extend(verdict_ids)

    vrows = [dict(r) for r in conn.execute(f"SELECT * FROM section_verdicts WHERE {' AND '.join(where)}", params).fetchall()]
    results = []
    conflicts = 0
    now = utc_now()

    for vr in vrows:
        cnorm = normalize_std_code(vr["standard_code"])
        cbase = re.sub(r"-\d{4}$", "", cnorm)
        cl = conn.execute(
            "SELECT * FROM std_clauses WHERE (standard_code_norm=? OR standard_code_norm LIKE ?) AND clause_no=? LIMIT 1",
            (cnorm, f"{cbase}%", vr["clause_no"]),
        ).fetchone()
        cl_text = cl["body_text"] if cl else f"{vr['standard_code']}#{vr['clause_no']}"
        cl_comm = (cl["commentary_text"] or "")[:300] if cl else ""

        deps = json.loads(vr["deps_json"] or "[]")
        dep_lines = []
        any_missing = False
        for dep in deps:
            raw_k = dep.split(".", 1)[1] if "." in dep else dep
            if raw_k in facts_map:
                f = facts_map[raw_k]
                if f["status"] == "MISSING" or f["value"] is None:
                    any_missing = True
                    dep_lines.append(f"- {dep} ({f['label']}): MISSING（资料不足）")
                else:
                    dep_lines.append(f"- {dep} ({f['label']}): {f['value']} {f.get('unit') or ''}")
            elif raw_k in nodes_map:
                n = nodes_map[raw_k]
                if n["status"] == "MISSING" or n["value"] is None:
                    any_missing = True
                    dep_lines.append(f"- {dep} ({n['label']}): MISSING（资料不足）")
                else:
                    dep_lines.append(f"- {dep} ({n['label']}): {n['value']} {n.get('unit') or ''}")

        sys_p = (
            "你是一名独立工程咨询强条盲审专家。你看不到任何草稿正文，只能严格依据下面给出的标准条款原文和项目事实值，"
            "独立判定合规六态（符合 / 不符合 / 资料不足 / 不适用 / 冲突 / 需人工复核）。"
            "硬规则：任一依赖事实为 MISSING 时必须判「资料不足」；数值明确突破规范强制上限/下限时必须判「不符合」。"
            '严格只输出 JSON：{"result": "六态之一", "reason": "不超过80字理由"}'
        )
        usr_p = (
            f"项目画像：{proj.get('name')}（行业={proj.get('industry')}，类别={proj.get('sub_industry') or proj.get('industry')}，性质={proj.get('build_type')}，地域={proj.get('region')}）\n"
            f"标准条款：{vr['standard_code']} 第 {vr['clause_no']} 条\n"
            f"权威原文：{cl_text}\n"
            + (f"条文说明：{cl_comm}\n" if cl_comm else "")
            + "项目依赖事实（说明：teaching_building_floors 表示主要教学用房所在最高楼层数）：\n"
            + ("\n".join(dep_lines) if dep_lines else "- 无显式数值依赖")
        )
        out, meta = call_routed_json(
            conn,
            stage="blind_rederive_mandatory",
            system_prompt=sys_p,
            user_prompt=usr_p,
            project_id=project_id,
            max_tokens=400,
            temperature=0.0,
            mock_fn=mock_fn,
        )
        b_res = str(out.get("result") or "需人工复核").strip()
        if any_missing:
            b_res = "资料不足"
        b_reason = str(out.get("reason") or "").strip()[:240]
        # Treat 不符合 and 冲突 as equivalent adverse verdicts if both adverse
        adverse = {"不符合", "冲突"}
        is_match = 1 if (b_res == vr["result"] or (b_res in adverse and vr["result"] in adverse)) else 0
        if is_match == 0:
            conflicts += 1
        conn.execute(
            "UPDATE section_verdicts SET blind_result=?, blind_reason=?, blind_model_id=?, blind_match=?, updated_at=? WHERE id=?",
            (b_res, b_reason, meta["model_id"], is_match, now, vr["id"]),
        )
        results.append({
            "verdict_id": vr["id"],
            "section_id": vr["section_id"],
            "block_id": vr["block_id"],
            "standard": f"{vr['standard_code']}#{vr['clause_no']}",
            "draft_result": vr["result"],
            "blind_result": b_res,
            "blind_reason": b_reason,
            "model_id": meta["model_id"],
            "match": bool(is_match),
        })

    conn.commit()
    return {
        "ok": True,
        "checked_count": len(results),
        "conflict_count": conflicts,
        "match_rate": round((len(results) - conflicts) / max(1, len(results)), 3),
        "items": results,
    }


def run_metamorphic_tests(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    cases: Optional[List[Dict[str, Any]]] = None,
    mock_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Isolated in-memory metamorphic testing ("改输入看结论"):
    Perturbs key inputs WITHOUT mutating the live DB, re-evaluates deduction + blind verdict,
    verifying `expect_change` clauses actually change while `expect_stable` clauses remain unchanged.
    """
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    pack = load_deduction_pack(proj["pack_id"])
    base_facts = _load_facts_map(conn, project_id)
    base_nodes = evaluate_deduction_in_memory(pack, base_facts, proj, conn=conn)

    test_cases = cases or [
        {
            "id": "MT-floors-4-to-6",
            "title": "层数 4→6 蜕变测试（验证 4.3.2 必变、5.3.25 必稳）",
            "base_override": {"teaching_building_floors": 4},
            "perturb": {"teaching_building_floors": 6},
            "clause_change": ("GB 50099-2011", "4.3.2"),
            "clause_stable": ("GB 50099-2011", "5.3.25"),
        },
        {
            "id": "MT-scale-36-to-48",
            "title": "规模 36→48 班确定性派生联动测试",
            "base_override": {"class_count": 36},
            "perturb": {"class_count": 48},
            "expect_node_change": ["total_students", "standard_gfa_m2"],
            "expect_node_stable": ["actual_land_ha"],
        },
    ]

    def _blind_judge_clause(std_code: str, cno: str, f_snapshot: Dict[str, Any]) -> str:
        cnorm = normalize_std_code(std_code)
        cbase = re.sub(r"-\d{4}$", "", cnorm)
        cl = conn.execute(
            "SELECT body_text FROM std_clauses WHERE (standard_code_norm=? OR standard_code_norm LIKE ?) AND clause_no=? LIMIT 1",
            (cnorm, f"{cbase}%", cno),
        ).fetchone()
        cl_txt = cl["body_text"] if cl else f"{std_code}#{cno}"
        floors_v = (f_snapshot.get("teaching_building_floors") or {}).get("value")
        sys_p = '独立强条核验专家：严格根据原文和给定项目参数判定六态（符合/不符合/资料不足/不适用/冲突/需人工复核）。若参数已给出主要教学用房最高所在层数且突破条文规定上限，必须判「不符合」；在上限以内则判「符合」。只输出 JSON {"result":"...","reason":"..."}'
        usr_p = (
            f"条款：{std_code}#{cno}\n原文：{cl_txt}\n"
            f"项目参数：学校类别={proj.get('sub_industry')}（中学类），主要教学用房最高拟建楼层(teaching_building_floors)={floors_v}层，"
            f"办学规模(class_count)={(f_snapshot.get('class_count') or {}).get('value')}班"
        )
        out, _ = call_routed_json(
            conn, stage="blind_rederive_mandatory", system_prompt=sys_p, user_prompt=usr_p,
            project_id=project_id, max_tokens=200, temperature=0.0, mock_fn=mock_fn,
        )
        return str(out.get("result") or "需人工复核").strip()

    report = []
    passed_cnt = 0
    for tc in test_cases:
        f_a = {k: dict(v) for k, v in base_facts.items()}
        for k, v in (tc.get("base_override") or {}).items():
            if k in f_a:
                f_a[k]["value"] = v
                f_a[k]["status"] = "CONFIRMED"
        f_b = {k: dict(v) for k, v in f_a.items()}
        for k, v in (tc.get("perturb") or {}).items():
            if k in f_b:
                f_b[k]["value"] = v
                f_b[k]["status"] = "CONFIRMED"

        detail: Dict[str, Any] = {"id": tc["id"], "title": tc["title"]}
        ok = True
        if tc.get("clause_change"):
            sc, cn = tc["clause_change"]
            r_a = _blind_judge_clause(sc, cn, f_a)
            r_b = _blind_judge_clause(sc, cn, f_b)
            changed = r_a != r_b and r_b in ("不符合", "冲突")
            detail["clause_change"] = {"clause": f"{sc}#{cn}", "before": r_a, "after": r_b, "changed": changed}
            if not changed:
                ok = False
        if tc.get("clause_stable"):
            sc, cn = tc["clause_stable"]
            s_a = _blind_judge_clause(sc, cn, f_a)
            s_b = _blind_judge_clause(sc, cn, f_b)
            stable = s_a == s_b
            detail["clause_stable"] = {"clause": f"{sc}#{cn}", "before": s_a, "after": s_b, "stable": stable}
            if not stable:
                ok = False
        if tc.get("expect_node_change") or tc.get("expect_node_stable"):
            n_a = evaluate_deduction_in_memory(pack, f_a, proj, conn=conn)
            n_b = evaluate_deduction_in_memory(pack, f_b, proj, conn=conn)
            nc = {k: (n_a.get(k, {}).get("value"), n_b.get(k, {}).get("value")) for k in (tc.get("expect_node_change") or [])}
            ns = {k: (n_a.get(k, {}).get("value"), n_b.get(k, {}).get("value")) for k in (tc.get("expect_node_stable") or [])}
            detail["node_changes"] = nc
            detail["node_stable"] = ns
            if any(v[0] == v[1] for v in nc.values()) or any(v[0] != v[1] for v in ns.values()):
                ok = False
        detail["passed"] = ok
        if ok:
            passed_cnt += 1
        report.append(detail)

    return {
        "ok": True,
        "total": len(report),
        "passed": passed_cnt,
        "pass_rate": round(passed_cnt / max(1, len(report)), 3),
        "cases": report,
    }


def run_review_cases(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    run_llm_judge: bool = False,
    mock_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    seed_review_cases(conn)
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    secs = {
        r["canonical_section"]: _format_section_detail(conn, dict(r))
        for r in conn.execute("SELECT * FROM project_sections WHERE project_id=?", (project_id,)).fetchall()
    }
    cases = [dict(r) for r in conn.execute("SELECT * FROM review_cases WHERE enabled=1 ORDER BY id ASC").fetchall()]
    conn.execute("DELETE FROM review_case_runs WHERE project_id=?", (project_id,))
    now = utc_now()
    out_items = []

    for rc in cases:
        applies = json.loads(rc["applies_to_json"] or "[]")
        target_secs = [s for s in applies if s in secs and secs[s]["blocks"]]
        if not target_secs:
            continue
        combined_text = "\n\n".join(
            f"[{s}]\n" + "\n".join(b["rendered_text"] + "\n" + b["markdown_tpl"] for b in secs[s]["blocks"])
            for s in target_secs
        )
        passed = True
        note = ""
        model_used = "deterministic"

        if rc["check_type"] == "deterministic":
            spec = json.loads(rc["rule_spec_json"] or "{}")
            must_any = spec.get("must_contain_any") or []
            must_not = spec.get("must_not_contain") or []
            if must_any and not any(kw in combined_text for kw in must_any):
                passed = False
                note = f"未命中任一必含要点: {', '.join(must_any)}"
            for bad in must_not:
                if bad in combined_text:
                    passed = False
                    note = f"命中禁止残留词: {bad}"
                    break
            if passed:
                note = "确定性回归检查通过"
        elif run_llm_judge:
            out, meta = call_routed_json(
                conn,
                stage="review_case_judge",
                system_prompt='你是资深可研评审专家，按给定判分准则审查章节文本，只输出 JSON：{"passed": true|false, "note": "不超过60字依据"}',
                user_prompt=f"评审历史意见：{rc['original_comment']}\n判分准则：{rc['rubric']}\n章节文本（截断）：\n{combined_text[:3000]}",
                project_id=project_id,
                max_tokens=200,
                temperature=0.0,
                mock_fn=mock_fn,
            )
            passed = bool(out.get("passed"))
            note = str(out.get("note") or "")
            model_used = meta["model_id"]
        else:
            continue

        conn.execute(
            """
            INSERT INTO review_case_runs (id, project_id, case_id, section_id, passed, evidence_note, model_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"rcr-{uuid.uuid4().hex[:10]}", project_id, rc["id"], ",".join(target_secs), 1 if passed else 0, note, model_used, now),
        )
        out_items.append({"case_id": rc["id"], "comment": rc["original_comment"], "sections": target_secs, "passed": passed, "note": note, "model": model_used})

    conn.commit()
    pass_cnt = sum(1 for x in out_items if x["passed"])
    return {"ok": True, "total": len(out_items), "passed": pass_cnt, "items": out_items}


def run_change_loop(
    conn: sqlite3.Connection,
    body: Dict[str, Any],
    *,
    actor: str = "tianqi",
    mock_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Local Edit -> Global Propagation `Diff-Audit LOOP`:
    1. Apply fact / tech.* mutation (records `decisions.log` + 0.1s `deduction_calc` recalc!)
    2. Compute exact impact via `xref_engine.get_impacted_targets`
    3. Re-render unlocked pure-variable/table blocks with 0 LLM calls
    4. For dirty reasoning/verdict/unlocked-blank/human-locked blocks:
       - Human-locked blocks NEVER overwritten -> generate `PatchSuggestion` (`section_patches`)!
       - Unlocked reasoning/blank blocks -> apply surgical update (or PatchSuggestion if `always_suggest=True`)
    5. Run V1-V7 + targeted `deepseek_v4_pro` blind re-derivation on impacted verdicts
    """
    project_id = str(body.get("project_id") or "").strip()
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)

    changed_keys: List[str] = []
    decision_id = ""
    if body.get("facts"):
        up = upsert_project_facts(
            conn,
            {
                "project_id": project_id,
                "facts": body["facts"],
                "channel": body.get("channel") or "ui",
                "reason": body.get("reason") or "写作工作台触发局部变更联动",
                "evidence_ref": body.get("evidence_ref") or "",
            },
            actor=actor,
        )
        if up.get("decision"):
            decision_id = up["decision"]["decision_code"]
        changed_keys.extend(list((up.get("changes") or {}).keys()))
        # Also include keys explicitly submitted even if value equal (e.g. re-triggering)
        for it in body["facts"]:
            fk = str(it.get("fact_key") or "")
            if fk and f"facts.{fk}" not in changed_keys:
                changed_keys.append(f"facts.{fk}")

    explicit_block_ids = [str(x) for x in (body.get("target_block_ids") or []) if x]
    comment_directives = body.get("comment_directives") or []
    use_llm = bool(body.get("use_llm", True))
    always_suggest = bool(body.get("always_suggest", False))

    if comment_directives and not decision_id:
        dec = append_decision(
            conn, project_id, actor=actor, channel="docx_comment",
            summary=f"回读 Word 批注 {len(comment_directives)} 条并触发联动",
            changes={"docx_comments": [c.get("comment_text", "")[:80] for c in comment_directives]},
        )
        decision_id = dec["decision_code"]
        conn.commit()
        for cd in comment_directives:
            if cd.get("block_id") and cd["block_id"] not in explicit_block_ids:
                explicit_block_ids.append(cd["block_id"])

    # Compute impact via xref_index
    impact = get_impacted_targets(conn, project_id, changed_keys)
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    facts_map = _load_facts_map(conn, project_id)
    nodes_map = {
        r["node_key"]: {**dict(r), "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None}
        for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (project_id,)).fetchall()
    }
    tables = render_project_tables(facts_map, nodes_map)

    impacted_block_ids: List[str] = [b["block_id"] for b in impact["affected_blocks"]]
    for tr in impact.get("affected_tables") or []:
        tbid = tr.get("block_id")
        if tbid and tbid not in impacted_block_ids:
            impacted_block_ids.append(tbid)
    for ebid in explicit_block_ids:
        if ebid not in impacted_block_ids:
            impacted_block_ids.append(ebid)

    zero_llm_refreshed: List[str] = []
    patches_created: List[Dict[str, Any]] = []
    updated_blocks: List[str] = []
    impacted_verdict_ids: List[str] = [v["verdict_id"] for v in impact["affected_verdicts"]]
    now = utc_now()

    for bid in impacted_block_ids:
        brow = conn.execute("SELECT * FROM section_blocks WHERE id=?", (bid,)).fetchone()
        if not brow:
            continue
        b = dict(brow)
        sec = dict(conn.execute("SELECT * FROM project_sections WHERE id=?", (b["section_id"],)).fetchone())
        is_locked = bool(b["locked"]) or b["owner"] == "human"
        old_tpl = b["markdown_tpl"]
        old_rendered = b["rendered_text"]

        # Case A: BlankBlock whose missing slot was just filled!
        if b["block_type"] == "blank" and b.get("slot_key"):
            f = facts_map.get(b["slot_key"])
            if f and f.get("status") != "MISSING" and f.get("value") is not None:
                val = f["value"]
                # Evaluate compliance for known floor limit or generic unlocked slot
                new_tpl = f"已补充 {f['label']} 为 {{{{ facts.{b['slot_key']} }}}} {f.get('unit') or ''}。"
                if b["slot_key"] == "teaching_building_floors":
                    is_bad = float(val) > 5
                    res_str = "不符合" if is_bad else "符合"
                    advice = "超出中学五层上限，建议调整主要教学用房至5层以内或第6层设为行政辅助用房。" if is_bad else "满足中小学校设计规范要求。"
                    new_tpl = (
                        f'本项目拟建教学楼层数为 {{{{ facts.teaching_building_floors }}}} 层，对照《中小学校设计规范》'
                        f'[^std:GB50099-2011#4.3.2 "各类中学的主要教学用房不应设在五层以上"]，{advice}\n'
                        f'<!-- verdict: std=GB50099-2011#4.3.2; result={res_str}; deps=facts.teaching_building_floors -->'
                    )
                new_rend, _ = render_block_template(new_tpl, facts_map, nodes_map, tables)
                pid_patch = f"pat-{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO section_patches (
                        id, project_id, section_id, block_id, trigger_decision_id, trigger_reason,
                        old_tpl, new_tpl, old_rendered, new_rendered, audit_status, audit_notes_json, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'passed', '["资料留白已解锁，待确认合入"]', 'pending', ?)
                    """,
                    (pid_patch, project_id, b["section_id"], bid, decision_id, f"解锁留白 {b['slot_key']}", old_tpl, new_tpl, old_rendered, new_rend, now),
                )
                patches_created.append({"id": pid_patch, "block_id": bid, "section_id": b["section_id"], "reason": f"解锁留白 {b['slot_key']}"})
                continue

        # Case B: Pure variable/table re-render on unlocked block (0 LLM!)
        new_rendered, new_annot = render_block_template(old_tpl, facts_map, nodes_map, tables)
        has_comment_for_blk = [c for c in comment_directives if c.get("block_id") == bid]
        has_tech_change = any("tech." in ck for ck in changed_keys)

        if not is_locked and not has_comment_for_blk and (b["block_type"] == "table" or (new_rendered != old_rendered and not has_tech_change)):
            conn.execute(
                "UPDATE section_blocks SET rendered_text=?, annotated_text=?, stale=0, stale_reason='', updated_at=? WHERE id=?",
                (new_rendered, new_annot, now, bid),
            )
            zero_llm_refreshed.append(bid)
            updated_blocks.append(bid)
            continue

        # Case C: Human-locked block OR comment directive OR tech.* reasoning impact -> generate PatchSuggestion (NEVER overwrite locked!)
        if is_locked or has_comment_for_blk or has_tech_change or always_suggest:
            proposed_tpl = old_tpl
            reason_txt = (
                f"Word 批注：{has_comment_for_blk[0].get('comment_text', '')[:60]}"
                if has_comment_for_blk
                else f"底账变更联动（{', '.join(changed_keys)}）"
            )
            if use_llm and (has_comment_for_blk or has_tech_change or is_locked):
                xml_blk = project_dirty_blocks_xml([b])
                chg_summary = json.dumps({k: (facts_map.get(k.replace("facts.", "")) or {}).get("value") for k in changed_keys}, ensure_ascii=False)
                prompt_u = (
                    f"以下 Block 受到底账变更或专家批注影响，请做最小化外科手术局部修补（保留原有文笔与模板变量 {{{{ facts.* }}}} / {{{{ computed.* }}}} / {{{{ tech.* }}}}，严禁手写硬编码数字）：\n"
                    f"变更摘要：{chg_summary}\n"
                    + (f"专家批注：{json.dumps(has_comment_for_blk, ensure_ascii=False)}\n" if has_comment_for_blk else "")
                    + f"原块投影：\n{xml_blk}\n"
                    + '只输出 JSON：{"markdown_tpl": "修补后的模板文本", "summary": "改动简述"}'
                )
                try:
                    pout, _ = call_routed_json(
                        conn,
                        stage="surgical_patch",
                        system_prompt="你是可研报告局部修补助手，只输出合法 JSON，严禁手写项目具体数字，保留模板变量与标准引文格式。",
                        user_prompt=prompt_u,
                        project_id=project_id,
                        max_tokens=1200,
                        temperature=0.1,
                        mock_fn=mock_fn,
                    )
                    if pout.get("markdown_tpl"):
                        proposed_tpl = str(pout["markdown_tpl"])
                except Exception:
                    proposed_tpl = old_tpl

            prop_rendered, prop_annot = render_block_template(proposed_tpl, facts_map, nodes_map, tables)
            # Mark block stale so UI highlights it, NEVER modify locked content!
            conn.execute("UPDATE section_blocks SET stale=1, stale_reason=?, updated_at=? WHERE id=?", (reason_txt, now, bid))
            pid_patch = f"pat-{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO section_patches (
                    id, project_id, section_id, block_id, trigger_decision_id, trigger_reason,
                    old_tpl, new_tpl, old_rendered, new_rendered, audit_status, audit_notes_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'passed', ?, 'pending', ?)
                """,
                (
                    pid_patch, project_id, b["section_id"], bid, decision_id, reason_txt,
                    old_tpl, proposed_tpl, old_rendered, prop_rendered,
                    json.dumps(["人工锁保护已生效，仅生成建议态，待人工接受" if is_locked else "局部联动建议已通过初步核验"], ensure_ascii=False),
                    now,
                ),
            )
            patches_created.append({"id": pid_patch, "block_id": bid, "section_id": b["section_id"], "locked": is_locked, "reason": reason_txt})
        else:
            conn.execute("UPDATE section_blocks SET rendered_text=?, annotated_text=?, stale=0, updated_at=? WHERE id=?", (new_rendered, new_annot, now, bid))
            zero_llm_refreshed.append(bid)

    conn.commit()

    # Optional targeted blind audit on impacted verdicts
    blind_res = None
    if impacted_verdict_ids and bool(body.get("run_blind_audit", False)):
        blind_res = run_blind_rederive(conn, project_id, verdict_ids=impacted_verdict_ids, mock_fn=mock_fn)

    return {
        "ok": True,
        "project_id": project_id,
        "decision_code": decision_id,
        "impact": impact,
        "zero_llm_refreshed_blocks": zero_llm_refreshed,
        "updated_blocks": updated_blocks,
        "patches_created": patches_created,
        "blind_audit": blind_res,
    }


def resolve_patch(conn: sqlite3.Connection, patch_id: str, action: str, actor: str = "tianqi") -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM section_patches WHERE id=?", (patch_id,)).fetchone()
    if not row:
        raise ValueError(f"建议卡不存在: {patch_id}")
    pt = dict(row)
    act = str(action or "").lower()
    if act not in ("accept", "reject"):
        raise ValueError("action 仅允许 accept|reject")
    now = utc_now()

    if act == "accept":
        blk = conn.execute("SELECT * FROM section_blocks WHERE id=?", (pt["block_id"],)).fetchone()
        if blk:
            b = dict(blk)
            facts_map = _load_facts_map(conn, pt["project_id"])
            nodes_map = {
                r["node_key"]: {**dict(r), "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None}
                for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (pt["project_id"],)).fetchall()
            }
            tables = render_project_tables(facts_map, nodes_map)
            rend, annot = render_block_template(pt["new_tpl"], facts_map, nodes_map, tables)
            new_btype = "paragraph" if b["block_type"] == "blank" else b["block_type"]
            srefs = extract_block_slot_refs(pt["new_tpl"], b.get("slot_key") or "")
            cites = parse_citations_in_text(pt["new_tpl"])
            conn.execute(
                """
                UPDATE section_blocks
                SET block_type=?, markdown_tpl=?, rendered_text=?, annotated_text=?,
                    version=version+1, slot_refs_json=?, citations_json=?, stale=0, stale_reason='', updated_by=?, updated_at=?
                WHERE id=?
                """,
                (new_btype, pt["new_tpl"], rend, annot, json.dumps(srefs, ensure_ascii=False), json.dumps(cites, ensure_ascii=False), actor, now, pt["block_id"]),
            )
            # Update verdicts for this section & recompute north-star expert_edit_rate
            all_blks = [dict(r) for r in conn.execute("SELECT * FROM section_blocks WHERE section_id=? ORDER BY sort_order ASC", (pt["section_id"],)).fetchall()]
            all_vd = []
            for ab in all_blks:
                for v in parse_verdicts_in_text(ab["markdown_tpl"]):
                    all_vd.append({**v, "block_id": ab["id"]})
            _sync_section_verdicts(conn, pt["project_id"], pt["section_id"], all_vd)
            sec_r = conn.execute("SELECT ai_v1_snapshot_text FROM project_sections WHERE id=?", (pt["section_id"],)).fetchone()
            if sec_r:
                full_rend = "\n\n".join(x["rendered_text"] for x in all_blks if x.get("rendered_text"))
                erate = _compute_char_edit_rate(sec_r["ai_v1_snapshot_text"] or "", full_rend)
                conn.execute("UPDATE project_sections SET expert_edit_rate=?, updated_at=? WHERE id=?", (erate, now, pt["section_id"]))
        conn.execute("UPDATE section_patches SET status='accepted', resolved_at=?, resolved_by=? WHERE id=?", (now, actor, patch_id))
    else:
        conn.execute("UPDATE section_patches SET status='rejected', resolved_at=?, resolved_by=? WHERE id=?", (now, actor, patch_id))
        conn.execute("UPDATE section_blocks SET stale=0, stale_reason='' WHERE id=?", (pt["block_id"],))

    conn.commit()
    return {"ok": True, "patch_id": patch_id, "status": "accepted" if act == "accept" else "rejected"}


def build_review_brief(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    """
    7-Tier Risk-Sorted Review Brief:
      1. Verdict conflicts & changes (blind_match=0 & adverse verdicts FIRST)
      2. Escalations & open high-severity checks
      3. Ledger numeric changes (latest diff)
      4. Citations & PDF verification checklist
      5. Sensitivity Top-5 facts
      6. `verify-ignore` exemptions & per-rule false-positive telemetry
      7. Per-section expert_edit_rate (North-Star metric) & text stats
    """
    proj_data = get_project(conn, project_id)
    sections = list_project_sections(conn, project_id)["items"]
    verdicts = [dict(r) for r in conn.execute("SELECT * FROM section_verdicts WHERE project_id=?", (project_id,)).fetchall()]
    blind_conflicts = [v for v in verdicts if v.get("blind_match") == 0]
    adverse_verdicts = [v for v in verdicts if v.get("result") in ("不符合", "冲突")]
    escalations = [{"section": s["canonical_section"], "title": s["title"], "escalation_md": s["escalation_md"]} for s in sections if s.get("escalation_md")]

    # Collect verify-ignore exemptions across verify runs
    ignore_rows = conn.execute("SELECT ignores_json FROM section_verify_runs WHERE project_id=?", (project_id,)).fetchall()
    all_ignores: List[Dict[str, Any]] = []
    ignore_by_rule: Dict[str, int] = {}
    for (ig_json,) in ignore_rows:
        for ig in json.loads(ig_json or "[]"):
            all_ignores.append(ig)
            rc = ig.get("rule_code") or "unknown"
            ignore_by_rule[rc] = ignore_by_rule.get(rc, 0) + 1

    # PDF verification checklist from all sections' citations
    pdf_checklist: List[Dict[str, Any]] = []
    seen_pdf_key: set[Tuple[str, str]] = set()
    for s in sections:
        lv = s.get("last_verify") or {}
        for item in lv.get("pdf_check_list") or []:
            k = (str(item.get("standard_code")), str(item.get("clause_no")))
            if k not in seen_pdf_key:
                seen_pdf_key.add(k)
                pdf_checklist.append({**item, "canonical_section": s["canonical_section"]})

    edit_rates = [
        {"canonical_section": s["canonical_section"], "title": s["title"], "maturity": s["maturity"], "expert_edit_rate": s.get("expert_edit_rate")}
        for s in sections
        if s.get("blocks")
    ]
    pending_patches = [
        dict(r) for r in conn.execute("SELECT * FROM section_patches WHERE project_id=? AND status='pending' ORDER BY created_at DESC", (project_id,)).fetchall()
    ]

    return {
        "ok": True,
        "project_id": project_id,
        "tier1_blind_conflicts": blind_conflicts,
        "tier1_adverse_verdicts": adverse_verdicts,
        "tier2_escalations": escalations,
        "tier2_open_checks": [c for c in proj_data["checks"] if c["status"] != "resolved"],
        "tier3_pending_patches": pending_patches,
        "tier4_pdf_check_list": pdf_checklist,
        "tier5_sensitivity_top5": proj_data["sensitivity"],
        "tier6_verify_ignores": all_ignores,
        "tier6_ignore_by_rule": ignore_by_rule,
        "tier7_expert_edit_rates": edit_rates,
        "data_request": proj_data["data_request"],
    }


def verify_section_now(conn: sqlite3.Connection, project_id: str, canonical_section: str, gate_mode: bool = False) -> Dict[str, Any]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)
    sec = conn.execute(
        "SELECT * FROM project_sections WHERE project_id=? AND canonical_section=?",
        (project_id, canonical_section),
    ).fetchone()
    if not sec:
        raise ValueError(f"章节未初始化: {canonical_section}")
    s = dict(sec)
    blks = [dict(r) for r in conn.execute("SELECT * FROM section_blocks WHERE section_id=? ORDER BY sort_order ASC", (s["id"],)).fetchall()]
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    facts_map = _load_facts_map(conn, project_id)
    nodes_map = {
        r["node_key"]: {**dict(r), "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None}
        for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (project_id,)).fetchall()
    }
    wpack = load_writing_pack(p.get("industry") or "教育设施")
    sec_spec = (wpack.get("sections") or {}).get(canonical_section) or {}
    vres = verify_section_blocks(
        conn,
        project=p,
        canonical_section=canonical_section,
        blocks=blks,
        facts_map=facts_map,
        nodes_map=nodes_map,
        gate_mode=gate_mode or (s["maturity"] == "FULL"),
        mandatory_clauses_required=sec_spec.get("mandatory_check_clauses") or [],
        actor_is_ai=False,
    )
    _sync_section_verdicts(conn, project_id, s["id"], vres["verdicts_extracted"])
    now = utc_now()
    conn.execute(
        "UPDATE project_sections SET last_verify_json=?, updated_at=? WHERE id=?",
        (json.dumps(vres, ensure_ascii=False), now, s["id"]),
    )
    conn.execute(
        """
        INSERT INTO section_verify_runs (id, project_id, section_id, round_no, model_ref, gate_mode, passed, errors_json, warnings_json, ignores_json, created_at)
        VALUES (?, ?, ?, 0, 'manual', ?, ?, ?, ?, ?, ?)
        """,
        (
            f"vr-{uuid.uuid4().hex[:10]}", project_id, s["id"],
            1 if (gate_mode or s["maturity"] == "FULL") else 0,
            1 if vres["passed"] else 0,
            json.dumps(vres["errors"], ensure_ascii=False),
            json.dumps(vres["warnings"], ensure_ascii=False),
            json.dumps(vres["ignores"], ensure_ascii=False),
            now,
        ),
    )
    conn.commit()
    return {"ok": True, "section_id": s["id"], "canonical_section": canonical_section, "verify": vres}


def list_section_patches(conn: sqlite3.Connection, project_id: str, status: str = "") -> Dict[str, Any]:
    if status:
        rows = conn.execute(
            "SELECT * FROM section_patches WHERE project_id=? AND status=? ORDER BY created_at DESC",
            (project_id, status),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM section_patches WHERE project_id=? ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["audit_notes"] = json.loads(d["audit_notes_json"] or "[]")
        items.append(d)
    return {"ok": True, "items": items}


def list_project_exports(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM project_exports WHERE project_id=? ORDER BY created_at DESC",
        (project_id,),
    ).fetchall()
    return {"ok": True, "items": [dict(r) for r in rows]}


def get_project_export(conn: sqlite3.Connection, export_id: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM project_exports WHERE id=?", (export_id,)).fetchone()
    if not row:
        raise ValueError(f"导出记录不存在: {export_id}")
    return {"ok": True, "export": dict(row)}
