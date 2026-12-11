"""
Knowledge Unit Linker, DB Persistence, and Backward-Compatible Projection (Section 4, Section 11.1).

Responsibilities:
- Persist DocIR metadata & knowledge_units (preserving human-confirmed/rejected review decisions)
- Sync derived records into legacy `standard_params` (`source_tier='ku'`) WITHOUT overwriting `confirmed=1`
  records (sets `diff_flag=1` + `pending_diff_json` on changed confirmed records)
- Sync derived formula records into legacy `derivation_rules` (`rule_code='F-<var>-<seq>'`)
- Provide single-entry `run_standard_ku_pipeline` and `run_report_ku_pipeline` helpers used by `ai_queue.py`
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ai_refiner import infer_accurate_param_chapters
from chunker import build_chunks
from db import utc_now
from doc_ir import build_docx_doc_ir, build_pdf_doc_ir
from ku_extractor import extract_and_verify_doc_ir


def save_doc_ir(
    conn: sqlite3.Connection,
    doc_kind: str,
    doc_id: str,
    file_sha256: str,
    doc_ir: Dict[str, Any],
) -> None:
    now = utc_now()
    no_body = 1 if doc_ir.get("no_body") else 0
    # Store compact IR (trim huge raw_markdown duplicates if very large)
    ir_str = json.dumps(doc_ir, ensure_ascii=False)
    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO doc_irs (
                doc_kind, doc_id, file_sha256, no_body, page_count, block_count, ir_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_kind,
                doc_id,
                file_sha256 or "",
                no_body,
                int(doc_ir.get("page_count") or 0),
                len(doc_ir.get("blocks") or []),
                ir_str,
                now,
            ),
        )
        if doc_kind == "standard":
            conn.execute(
                "UPDATE standards SET no_body=?, updated_at=? WHERE id=?",
                (no_body, now, doc_id),
            )


def _format_constraint_limit(pl: Dict[str, Any]) -> Tuple[str, str]:
    op = str(pl.get("op") or "").strip()
    val = pl.get("value")
    vmax = pl.get("value_max")
    unit = str(pl.get("unit") or "").strip()
    if op == "range" and val is not None and vmax is not None:
        return f"{val}~{vmax}", unit
    if op == "prohibit":
        return "严禁/不得", ""
    if op == "require":
        return "必须满足", ""
    if val is not None:
        return f"{op} {val}".strip(), unit
    return "", unit


def persist_knowledge_units(
    conn: sqlite3.Connection,
    doc_kind: str,
    doc_id: str,
    units: List[Dict[str, Any]],
    doc_meta: Optional[Dict[str, Any]] = None,
    chapter_rules: Optional[List[Dict[str, Any]]] = None,
    legacy_regex_rules: bool = False,
) -> Dict[str, int]:
    """
    Persist extracted Knowledge Units to `knowledge_units` and project backward-compatible rows
    to `standard_params` (for standards) and `derivation_rules` (for formulas).
    Preserves human-confirmed records in both `knowledge_units` and `standard_params`.
    """
    now = utc_now()
    existing_reviews: Dict[str, str] = {}
    for r in conn.execute(
        "SELECT id, review_status FROM knowledge_units WHERE doc_kind=? AND doc_id=?",
        (doc_kind, doc_id),
    ).fetchall():
        existing_reviews[r["id"]] = r["review_status"]

    saved_count = 0
    with conn:
        # Remove only pending/unreviewed old units for this doc (keep human confirmed/rejected)
        conn.execute(
            "DELETE FROM knowledge_units WHERE doc_kind=? AND doc_id=? AND review_status='pending'",
            (doc_kind, doc_id),
        )
        for u in units:
            uid = str(u["id"])
            if existing_reviews.get(uid) in ("confirmed", "rejected"):
                # Do not clobber manually reviewed unit
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO knowledge_units (
                    id, unit_type, doc_kind, doc_id, title,
                    variables_json, condition_json, payload_json, evidence_json,
                    confidence, verify_status, verify_notes_json, review_status,
                    conflict_ids_json, extractor_id, extractor_version,
                    model_id, prompt_hash, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uid,
                    str(u.get("unit_type") or ""),
                    doc_kind,
                    doc_id,
                    str(u.get("title") or "")[:120],
                    json.dumps(u.get("variables") or [], ensure_ascii=False),
                    json.dumps(u.get("condition") or {}, ensure_ascii=False),
                    json.dumps(u.get("payload") or {}, ensure_ascii=False),
                    json.dumps(u.get("evidence") or [], ensure_ascii=False),
                    float(u.get("confidence") or 0.0),
                    str(u.get("verify_status") or "partial"),
                    json.dumps(u.get("verify_notes") or [], ensure_ascii=False),
                    str(u.get("review_status") or "pending"),
                    json.dumps(u.get("conflict_ids") or [], ensure_ascii=False),
                    str(u.get("extractor_id") or ("std-general" if doc_kind == "standard" else "rep-gov")),
                    int(u.get("extractor_version") or 1),
                    str(u.get("model_id") or ""),
                    str(u.get("prompt_hash") or ""),
                    now,
                    now,
                ),
            )
            saved_count += 1

    # Backward-compatible projection (Section 11.1)
    compat_params = 0
    compat_rules = 0
    if doc_kind == "standard":
        compat_params = _sync_compat_standard_params(conn, doc_id, units, doc_meta or {}, chapter_rules)
    compat_rules = _sync_compat_derivation_rules(conn, doc_kind, doc_id, units, clear_legacy_regex=(doc_kind == "report" and not legacy_regex_rules))
    return {"saved_units": saved_count, "compat_params": compat_params, "compat_rules": compat_rules}


def _sync_compat_standard_params(
    conn: sqlite3.Connection,
    standard_id: str,
    units: List[Dict[str, Any]],
    std_meta: Dict[str, Any],
    chapter_rules: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """
    Project verified/partial constraint, process_rule, supersession units into `standard_params`
    (`source_tier='ku'`). NEVER overwrites confirmed=1 records; sets `diff_flag=1` instead!
    """
    now = utc_now()
    std_name = str(std_meta.get("name") or "")
    proj_items: List[Dict[str, Any]] = []

    for u in units:
        if u.get("verify_status") == "failed":
            continue
        ut = u.get("unit_type")
        if ut not in ("constraint", "process_rule", "supersession"):
            continue
        pl = u.get("payload") or {}
        ev = (u.get("evidence") or [{}])[0]
        quote = str(ev.get("quote") or "")[:220]
        spage = int(ev.get("page") or 1)
        cref = str(ev.get("clause_no") or "")
        cond_txt = str((u.get("condition") or {}).get("text") or "")

        if ut == "constraint":
            lim, unit = _format_constraint_limit(pl)
            strength = str(pl.get("strength") or "shall")
            ptype = "mandatory_clause" if strength == "mandatory" else "numeric_limit"
            pval = f"{u.get('title', '')}：{lim}{unit}".strip("：")
            if cond_txt:
                pval = f"{pval}（{cond_txt}）"
        elif ut == "process_rule":
            ptype = "process_rule"
            dv = pl.get("deadline_value")
            du = str(pl.get("deadline_unit") or "")
            ext = pl.get("extendable_to")
            lim = f"<= {dv}{du}" + (f"（可延长至{ext}{du}）" if ext else "") if dv is not None else ""
            unit = ""
            pval = f"{pl.get('step', u.get('title', ''))}：{lim}".strip("：")
        else:  # supersession
            ptype = "repeal_notice"
            lim = ""
            unit = ""
            fc = pl.get("from_code") or pl.get("from_name") or ""
            pval = f"本标准实施后，废止或替代旧版：{fc}"

        chaps = infer_accurate_param_chapters(
            str(u.get("title") or ""),
            pval,
            cref,
            std_name,
            [],
            extra_chapter_rules=chapter_rules,
        )
        proj_items.append(
            {
                "id": f"{standard_id}-ku-{u['id']}",
                "param_key": str(u.get("title") or "")[:80],
                "param_type": ptype,
                "param_val": pval[:320],
                "numeric_limit": lim[:80],
                "unit": unit[:32],
                "clause_ref": cref[:60],
                "applicable_chapters": chaps,
                "applicable_stage": "可研编制",
                "effective_status": "active",
                "excerpt": quote,
                "source_page": spage,
            }
        )

    written = 0
    with conn:
        # Remove old unconfirmed AI/KU params for this standard, keeping all confirmed=1 rows untouched!
        conn.execute(
            "DELETE FROM standard_params WHERE standard_id=? AND source_tier IN ('ku', 'tier3_ai') AND confirmed=0",
            (standard_id,),
        )
        for p in proj_items:
            pid = p["id"]
            ex = conn.execute(
                "SELECT id, confirmed, param_val, numeric_limit FROM standard_params WHERE id=?",
                (pid,),
            ).fetchone()
            # Also check if a manually confirmed row with same param_key & clause_ref exists
            if not ex and p["clause_ref"]:
                ex = conn.execute(
                    "SELECT id, confirmed, param_val, numeric_limit FROM standard_params WHERE standard_id=? AND confirmed=1 AND param_key=? AND clause_ref=? LIMIT 1",
                    (standard_id, p["param_key"], p["clause_ref"]),
                ).fetchone()
            if ex and ex["confirmed"] == 1:
                if ex["param_val"] != p["param_val"] or ex["numeric_limit"] != p["numeric_limit"]:
                    conn.execute(
                        "UPDATE standard_params SET diff_flag=1, pending_diff_json=?, updated_at=? WHERE id=?",
                        (json.dumps(p, ensure_ascii=False), now, ex["id"]),
                    )
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO standard_params (
                    id, standard_id, param_key, param_type, param_val,
                    numeric_limit, unit, clause_ref, applicable_chapters_json,
                    applicable_stage, effective_status, excerpt, source_page,
                    confirmed, source_tier, diff_flag, pending_diff_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'ku', 0, '', ?)
                """,
                (
                    pid,
                    standard_id,
                    p["param_key"],
                    p["param_type"],
                    p["param_val"],
                    p["numeric_limit"],
                    p["unit"],
                    p["clause_ref"],
                    json.dumps(p["applicable_chapters"], ensure_ascii=False),
                    p["applicable_stage"],
                    p["effective_status"],
                    p["excerpt"],
                    int(p["source_page"] or 1),
                    now,
                ),
            )
            written += 1
    return written


def _sync_compat_derivation_rules(
    conn: sqlite3.Connection,
    doc_kind: str,
    doc_id: str,
    units: List[Dict[str, Any]],
    clear_legacy_regex: bool = False,
) -> int:
    """Project verified/partial `formula` units into `derivation_rules` (`rule_code='F-<var>-<seq>'`)."""
    now = utc_now()
    src_key = doc_id if doc_kind == "report" else f"std:{doc_id}"
    formulas = [u for u in units if u.get("unit_type") == "formula" and u.get("verify_status") != "failed"]
    written = 0
    seq_by_var: Dict[str, int] = {}
    with conn:
        # Remove stale pending F-* rules for this document before re-projecting
        conn.execute(
            "DELETE FROM derivation_rules WHERE source_report_id=? AND rule_code LIKE 'F-%' AND expert_status='pending'",
            (src_key,),
        )
        # Clean unapproved legacy R01..R15 hardcoded regex rules when legacy_regex_rules=false
        if clear_legacy_regex and doc_kind == "report":
            conn.execute(
                "DELETE FROM derivation_rules WHERE source_report_id=? AND rule_code GLOB 'R[0-9]*' AND expert_status='pending'",
                (src_key,),
            )
        if not formulas:
            return 0
        for u in formulas:
            pl = u.get("payload") or {}
            ovar = str(pl.get("output_var") or "var").strip()
            seq_by_var[ovar] = seq_by_var.get(ovar, 0) + 1
            rcode = f"F-{ovar}-{seq_by_var[ovar]:02d}"
            rid = f"dr-{doc_id}-{rcode}"
            ev = (u.get("evidence") or [{}])[0]
            expr = f"{ovar} = {pl.get('expr', '')}".strip()
            inputs = [str(x.get("var") or "") for x in (pl.get("inputs") or []) if isinstance(x, dict) and x.get("var")]
            cond = str((u.get("condition") or {}).get("text") or "")
            ex = conn.execute(
                "SELECT id, expert_status, formula_expr FROM derivation_rules WHERE source_report_id=? AND rule_code=?",
                (src_key, rcode),
            ).fetchone()
            if ex and ex["expert_status"] == "approved":
                if ex["formula_expr"] != expr:
                    conn.execute(
                        "UPDATE derivation_rules SET diff_flag=1, pending_diff_json=?, updated_at=? WHERE id=?",
                        (json.dumps({"formula_expr": expr, "inputs": inputs}, ensure_ascii=False), now, ex["id"]),
                    )
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO derivation_rules (
                    id, rule_code, name, chapter, discipline, rule_type,
                    formula_expr, inputs_json, condition_expr, extracted_params_json,
                    basis_standard_id, basis_clause, source_report_id,
                    source_location, source_excerpt, expert_status, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'formula', ?, ?, ?, '{}', ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    rid,
                    rcode,
                    str(u.get("title") or ovar)[:80],
                    "第3章",
                    "综合",
                    expr,
                    json.dumps(inputs, ensure_ascii=False),
                    cond,
                    doc_id if doc_kind == "standard" else "",
                    str(ev.get("clause_no") or ""),
                    doc_id if doc_kind == "report" else f"std:{doc_id}",
                    str(ev.get("anchor") or ""),
                    str(ev.get("quote") or "")[:240],
                    now,
                ),
            )
            written += 1
    return written


def run_standard_ku_pipeline(
    conn: sqlite3.Connection,
    doc_id: str,
    pdf_path: str,
    doc_meta: Dict[str, Any],
    vision_model_cfg: Optional[Dict[str, Any]],
    text_model_cfg: Optional[Dict[str, Any]] = None,
    extractor_cfg: Optional[Dict[str, Any]] = None,
    extractor_id: str = "std-general",
    extractor_version: int = 1,
    token_counter: Optional[Dict[str, int]] = None,
    max_workers: int = 4,
    page_filter: Optional[Sequence[int]] = None,
    include_commentary: bool = True,
    dual_pass: bool = True,
    persist: bool = True,
    llm_fn: Any = None,
) -> Dict[str, Any]:
    """Full P0 pipeline for a standard PDF: PDF → DocIR → Chunks → Extract → Verify → Link/Persist."""
    t_cfg = text_model_cfg or vision_model_cfg
    doc_ir = build_pdf_doc_ir(
        pdf_path,
        doc_id=doc_id,
        model_cfg=vision_model_cfg,
        token_counter=token_counter,
        max_workers=max_workers,
        page_filter=page_filter,
        include_commentary=include_commentary,
    )
    if persist:
        save_doc_ir(conn, "standard", doc_id, str(doc_meta.get("file_sha256") or ""), doc_ir)

    if doc_ir.get("no_body"):
        if persist:
            persist_knowledge_units(conn, "standard", doc_id, [], doc_meta=doc_meta)
        return {
            "doc_id": doc_id,
            "doc_kind": "standard",
            "no_body": True,
            "doc_ir": doc_ir,
            "chunks": [],
            "units": [],
            "stats": {"chunk_count": 0, "total_units": 0, "verified": 0, "partial": 0, "failed": 0, "duration_ms": 1},
        }

    chunks = build_chunks(doc_ir, max_prose_chars=650, include_commentary=include_commentary)
    res = extract_and_verify_doc_ir(
        conn,
        doc_ir=doc_ir,
        chunks=chunks,
        doc_meta=doc_meta,
        model_cfg=t_cfg,
        extractor_cfg=extractor_cfg,
        extractor_id=extractor_id,
        extractor_version=extractor_version,
        token_counter=token_counter,
        max_workers=max_workers,
        dual_pass=dual_pass,
        llm_fn=llm_fn,
    )
    if persist:
        ch_rules = ((extractor_cfg or {}).get("rules") or {}).get("chapter") if isinstance(extractor_cfg, dict) else None
        persist_knowledge_units(conn, "standard", doc_id, res["units"], doc_meta=doc_meta, chapter_rules=ch_rules)
    res["doc_ir"] = doc_ir
    res["chunks"] = chunks
    return res


def run_report_ku_pipeline(
    conn: sqlite3.Connection,
    doc_id: str,
    docx_path: str,
    doc_meta: Dict[str, Any],
    text_model_cfg: Optional[Dict[str, Any]],
    extractor_cfg: Optional[Dict[str, Any]] = None,
    extractor_id: str = "rep-gov",
    extractor_version: int = 1,
    token_counter: Optional[Dict[str, int]] = None,
    max_workers: int = 4,
    section_filter: Optional[Sequence[str]] = None,
    persist: bool = True,
    llm_fn: Any = None,
) -> Dict[str, Any]:
    """Full P1 pipeline for a historical report DOCX: DOCX → DocIR → Chunks → Extract → Verify → Link/Persist."""
    doc_ir = build_docx_doc_ir(docx_path, doc_id=doc_id, industry=str(doc_meta.get("industry") or ""))
    if section_filter:
        filt = set(section_filter)
        doc_ir = {
            **doc_ir,
            "blocks": [
                b for b in (doc_ir.get("blocks") or [])
                if any(str(b.get("canonical_section") or "").startswith(f) for f in filt)
            ],
        }
    if persist:
        save_doc_ir(conn, "report", doc_id, str(doc_meta.get("file_sha256") or ""), doc_ir)

    chunks = build_chunks(doc_ir, max_prose_chars=2400, include_commentary=True)
    res = extract_and_verify_doc_ir(
        conn,
        doc_ir=doc_ir,
        chunks=chunks,
        doc_meta=doc_meta,
        model_cfg=text_model_cfg,
        extractor_cfg=extractor_cfg,
        extractor_id=extractor_id,
        extractor_version=extractor_version,
        token_counter=token_counter,
        max_workers=max_workers,
        dual_pass=False,
        llm_fn=llm_fn,
    )
    if persist:
        leg_rx = bool(((extractor_cfg or {}).get("verify") or {}).get("legacy_regex_rules", False)) if isinstance(extractor_cfg, dict) else False
        persist_knowledge_units(conn, "report", doc_id, res["units"], doc_meta=doc_meta, legacy_regex_rules=leg_rx)
    res["doc_ir"] = doc_ir
    res["chunks"] = chunks
    return res
