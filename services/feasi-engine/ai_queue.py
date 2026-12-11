from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ai_refiner import (
    distill_reference_chunk_with_ai,
    extract_derivation_rules_with_ai,
    extract_report_entities_with_ai,
    extract_standard_rules_with_ai,
    infer_standard_metadata_with_ai,
)
from db import DEFAULT_DB_PATH, get_conn, utc_now
from extractor_engine import resolve_effective_extractor
from model_registry import resolve_effective_model
from pdf_extractor import _render_pages_to_dir, extract_pdf_front_and_tail, extract_targeted_sections

_EXECUTOR_LOCK = threading.Lock()
_EXECUTOR: Optional[ThreadPoolExecutor] = None


def _get_executor() -> ThreadPoolExecutor:
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="feasi-ai-q")
        return _EXECUTOR


def shutdown_executor(wait: bool = False) -> None:
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is not None:
            _EXECUTOR.shutdown(wait=wait)
            _EXECUTOR = None


def _sha256_short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def compute_cache_key(
    file_sha256: str,
    extractor_id: str,
    extractor_version: int,
    step_id: str,
    model_id: str,
    vision_mode: str,
    pages: str,
    fields_schema: Any,
    prompt: str,
) -> str:
    fields_hash = _sha256_short(json.dumps(fields_schema or [], sort_keys=True, ensure_ascii=False))
    prompt_hash = _sha256_short(str(prompt or ""))
    raw = f"{file_sha256}|{extractor_id}|{int(extractor_version)}|{step_id}|{model_id}|{vision_mode}|{pages}|{fields_hash}|{prompt_hash}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _get_cached_result(conn: sqlite3.Connection, cache_key: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT result_json FROM ai_refine_cache WHERE cache_key=?", (cache_key,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["result_json"])
    except Exception:
        return None


def _put_cached_result(
    conn: sqlite3.Connection,
    cache_key: str,
    doc_kind: str,
    file_sha256: str,
    extractor_id: str,
    extractor_version: int,
    step_id: str,
    model_id: str,
    prompt: str,
    result: Dict[str, Any],
    tokens_used: int,
) -> None:
    prompt_hash = _sha256_short(str(prompt or ""))
    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO ai_refine_cache (
                cache_key, doc_kind, file_sha256, extractor_id, extractor_version,
                step_id, model_id, prompt_hash, result_json, tokens_used, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cache_key,
                doc_kind,
                file_sha256,
                extractor_id,
                int(extractor_version),
                step_id,
                model_id,
                prompt_hash,
                json.dumps(result, ensure_ascii=False),
                int(tokens_used or 0),
                utc_now(),
            ),
        )


def check_paid_batch_gate(
    conn: sqlite3.Connection,
    eff_cfg: Dict[str, Any],
    doc_count: int,
    confirm_paid_ai: bool = False,
) -> Dict[str, Any]:
    if confirm_paid_ai:
        return {"requires_confirm": False, "paid_models": []}
    ai_cfg = eff_cfg.get("ai") or {}
    verify_cfg = eff_cfg.get("verify") or {}
    if not ai_cfg.get("auto_refine", True):
        return {"requires_confirm": False, "paid_models": []}
    if verify_cfg.get("paid_batch_policy") == "auto_run":
        return {"requires_confirm": False, "paid_models": []}

    raw_thresh = ai_cfg.get("paid_batch_confirm_over")
    threshold = 5 if raw_thresh is None else int(raw_thresh)
    if int(doc_count) <= threshold:
        return {"requires_confirm": False, "paid_models": []}

    paid_models: List[Dict[str, str]] = []
    seen_ids = set()
    for st in ai_cfg.get("steps") or []:
        if not isinstance(st, dict) or st.get("enabled", True) is False:
            continue
        mref = str(st.get("model_ref") or "local_qwen_vl")
        mcfg, _, _ = resolve_effective_model(conn, mref)
        if mcfg and not mcfg.get("is_free_local"):
            mid = str(mcfg["id"])
            if mid not in seen_ids:
                seen_ids.add(mid)
                paid_models.append(
                    {
                        "id": mid,
                        "display_name": str(mcfg.get("display_name") or mid),
                        "model_id": str(mcfg.get("model_id") or mid),
                    }
                )
    return {"requires_confirm": bool(paid_models), "paid_models": paid_models}


def _render_prompt_vars(template: str, doc_meta: Dict[str, Any], fields: List[Dict[str, Any]], industry: str = "") -> str:
    if not template:
        return ""
    f_summary = ", ".join(f"{f.get('name')}({f.get('key')})" for f in (fields or [])[:15] if isinstance(f, dict))
    m_summary = f"{doc_meta.get('name', '')} {doc_meta.get('code', '')}".strip()
    out = template.replace("{{字段清单}}", f_summary)
    out = out.replace("{{文档元信息}}", m_summary)
    out = out.replace("{{行业}}", industry or str(doc_meta.get("industry") or "通用"))
    out = out.replace("{{命中页原文}}", "")
    return out.strip()


def _execute_standard_job(conn: sqlite3.Connection, doc_id: str, extractor_id: str, extractor_version: int) -> Tuple[str, int]:
    row = conn.execute("SELECT * FROM standards WHERE id=?", (doc_id,)).fetchone()
    if not row:
        raise ValueError(f"标准不存在: {doc_id}")
    std_d = dict(row)
    fpath = std_d.get("file_path") or ""
    fsha = std_d.get("file_sha256") or ""

    eff_cfg = resolve_effective_extractor(conn, extractor_id, use_draft=False)
    fields_schema = eff_cfg.get("fields") or []
    steps = {str(s.get("id")): s for s in ((eff_cfg.get("ai") or {}).get("steps") or []) if isinstance(s, dict)}
    chapter_rules = (eff_cfg.get("rules") or {}).get("chapter") or []

    total_tokens = 0
    models_used: List[str] = []

    # Step 1: meta
    meta_step = steps.get("meta")
    if meta_step and meta_step.get("enabled", True):
        mcfg, _, _ = resolve_effective_model(conn, str(meta_step.get("model_ref") or "local_qwen_vl"))
        if mcfg is None:
            raise RuntimeError("全库无可用已启用模型，无法执行元信息精炼")
        mname = str(mcfg.get("display_name") or mcfg.get("model_id"))
        if mname not in models_used:
            models_used.append(mname)
        vmode = str(meta_step.get("vision_mode") or "auto")
        pages_policy = str(meta_step.get("pages") or "front_6_tail_2")
        prompt_text = _render_prompt_vars(str(meta_step.get("prompt") or ""), std_d, fields_schema)
        ck = compute_cache_key(
            fsha, extractor_id, extractor_version, "meta", str(mcfg["model_id"]), vmode, pages_policy, fields_schema, prompt_text
        )
        cached = _get_cached_result(conn, ck)
        if cached is not None:
            ai_meta = cached
        else:
            front_text = ""
            tail_text = ""
            img_paths: List[str] = []
            tok_counter: Dict[str, int] = {"total_tokens": 0}
            if fpath and Path(fpath).exists():
                if fpath.lower().endswith(".pdf"):
                    ext = extract_pdf_front_and_tail(fpath, front_pages=6, tail_pages=2, use_vision=False)
                    front_text = ext.get("front_text") or ""
                    tail_text = ext.get("tail_text") or ""
                    need_img = bool(mcfg.get("supports_vision")) and (
                        vmode == "always" or (vmode == "auto" and (not std_d.get("code") or std_d.get("code") == "—" or ext.get("ocr_used")))
                    )
                    if need_img:
                        with tempfile.TemporaryDirectory(prefix="feasi_q_meta_") as tmp_dir:
                            rendered = _render_pages_to_dir(fpath, [1, 2, 3], tmp_dir, dpi=120)
                            img_paths = [str(rendered[k]) for k in sorted(rendered)]
                            ai_meta = infer_standard_metadata_with_ai(
                                Path(fpath).name, f"{front_text}\n{tail_text}",
                                image_paths=img_paths, model_cfg=mcfg, token_counter=tok_counter,
                                prompt_override=prompt_text,
                            )
                    else:
                        ai_meta = infer_standard_metadata_with_ai(
                            Path(fpath).name, f"{front_text}\n{tail_text}",
                            image_paths=None, model_cfg=mcfg, token_counter=tok_counter,
                            prompt_override=prompt_text,
                        )
                else:
                    from standards_engine import extract_file_preview
                    prev = extract_file_preview(fpath, max_chars=5500)
                    front_text = prev.get("text") or ""
                    ai_meta = infer_standard_metadata_with_ai(
                        Path(fpath).name, front_text,
                        image_paths=None, model_cfg=mcfg, token_counter=tok_counter,
                        prompt_override=prompt_text,
                    )
            else:
                ai_meta = {}
            total_tokens += int(tok_counter.get("total_tokens") or 0)
            if ai_meta:
                _put_cached_result(
                    conn, ck, "standard", fsha, extractor_id, extractor_version,
                    "meta", str(mcfg["model_id"]), prompt_text, ai_meta, tok_counter.get("total_tokens", 0),
                )

        if ai_meta and not std_d.get("manual_locked"):
            from standards_engine import clean_extracted_code, normalize_code
            updates: Dict[str, Any] = {}
            ai_code = clean_extracted_code(ai_meta.get("code") or "")
            if (not std_d.get("code") or std_d.get("code") == "—") and ai_code and ai_code not in ("—", "-"):
                updates["code"] = ai_code
                updates["code_norm"] = normalize_code(ai_code)
            if not std_d.get("issuer") and ai_meta.get("issuer"):
                updates["issuer"] = str(ai_meta["issuer"]).strip()
            if not std_d.get("publish_date") and ai_meta.get("publish_date"):
                updates["publish_date"] = str(ai_meta["publish_date"]).strip()
            if not std_d.get("effective_date") and ai_meta.get("effective_date"):
                updates["effective_date"] = str(ai_meta["effective_date"]).strip()
            if not std_d.get("summary") and ai_meta.get("summary"):
                updates["summary"] = str(ai_meta["summary"]).strip()[:300]
            ai_name = str(ai_meta.get("name") or "").strip()
            if ai_name and std_d.get("name") and (" " in std_d["name"]) and ai_name.replace(" ", "") == std_d["name"].replace(" ", ""):
                updates["name"] = ai_name
            if ai_meta.get("applicable_chapters"):
                cur_chaps = json.loads(std_d.get("applicable_chapters_json") or "[]")
                merged_chaps = list(dict.fromkeys([*cur_chaps, *ai_meta["applicable_chapters"]]))
                updates["applicable_chapters_json"] = json.dumps(merged_chaps, ensure_ascii=False)
            if updates:
                updates["updated_at"] = utc_now()
                set_sql = ", ".join(f"{k}=?" for k in updates.keys())
                with conn:
                    conn.execute(f"UPDATE standards SET {set_sql} WHERE id=?", (*updates.values(), doc_id))
                std_d.update(updates)

    # Step 2: rules -> Knowledge Unit (KU) pipeline (with localhost mock fallback for legacy test harness)
    rules_step = steps.get("rules")
    if rules_step and rules_step.get("enabled", True):
        mcfg, _, _ = resolve_effective_model(conn, str(rules_step.get("model_ref") or "local_qwen_vl"))
        if mcfg is None:
            raise RuntimeError("全库无可用已启用模型，无法执行参数与条文精炼")
        mname = str(mcfg.get("display_name") or mcfg.get("model_id"))
        if mname not in models_used:
            models_used.append(mname)
        vmode = str(rules_step.get("vision_mode") or "auto")
        pages_policy = str(rules_step.get("pages") or "full_docir")
        prompt_text = _render_prompt_vars(str(rules_step.get("prompt") or ""), std_d, fields_schema)
        ku_types_cfg = eff_cfg.get("knowledge_types") or []
        is_mock_http = str(mcfg.get("base_url") or "").startswith("http://127.0.0.1:")

        if fpath and Path(fpath).exists() and fpath.lower().endswith(".pdf") and not is_mock_http:
            from ku_linker import persist_knowledge_units, run_standard_ku_pipeline

            vis_mcfg, _, _ = resolve_effective_model(conn, "local_qwen_vl")
            if not vis_mcfg or not vis_mcfg.get("supports_vision"):
                vis_mcfg = mcfg
            ku_schema_sig = ku_types_cfg if ku_types_cfg else fields_schema
            ck = compute_cache_key(
                fsha, extractor_id, extractor_version, "ku_std", str(mcfg["model_id"]), vmode, pages_policy, ku_schema_sig, prompt_text
            )
            cached_ku = _get_cached_result(conn, ck)
            if cached_ku is not None and isinstance(cached_ku, dict) and "units" in cached_ku:
                no_body = bool(cached_ku.get("no_body"))
                with conn:
                    conn.execute(
                        "UPDATE standards SET no_body=?, refined=1, updated_at=? WHERE id=?",
                        (1 if no_body else 0, utc_now(), doc_id),
                    )
                persist_knowledge_units(conn, "standard", doc_id, cached_ku.get("units") or [], doc_meta=std_d, chapter_rules=chapter_rules)
            else:
                tok_counter: Dict[str, int] = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
                ku_res = run_standard_ku_pipeline(
                    conn,
                    doc_id=doc_id,
                    pdf_path=fpath,
                    doc_meta=std_d,
                    vision_model_cfg=vis_mcfg,
                    text_model_cfg=mcfg,
                    extractor_cfg=eff_cfg,
                    extractor_id=extractor_id,
                    extractor_version=extractor_version,
                    token_counter=tok_counter,
                    max_workers=2,
                    include_commentary=True,
                    dual_pass=True,
                    persist=True,
                )
                total_tokens += int(tok_counter.get("total_tokens") or 0)
                with conn:
                    conn.execute(
                        "UPDATE standards SET refined=1, no_body=?, updated_at=? WHERE id=?",
                        (1 if ku_res.get("no_body") else 0, utc_now(), doc_id),
                    )
                _put_cached_result(
                    conn, ck, "standard", fsha, extractor_id, extractor_version,
                    "ku_std", str(mcfg["model_id"]), prompt_text,
                    {"no_body": bool(ku_res.get("no_body")), "units": ku_res.get("units") or [], "stats": ku_res.get("stats") or {}},
                    tok_counter.get("total_tokens", 0),
                )
            try:
                from std_search import rebuild_standard_clauses
                rebuild_standard_clauses(conn, doc_id=doc_id)
            except Exception:
                pass
            return ", ".join(models_used) or "rule_only", total_tokens

        ck = compute_cache_key(
            fsha, extractor_id, extractor_version, "rules", str(mcfg["model_id"]), vmode, pages_policy, fields_schema, prompt_text
        )
        cached = _get_cached_result(conn, ck)
        if cached is not None:
            rules_res = cached
        else:
            clause_rules = (eff_cfg.get("rules") or {}).get("clause") or []
            priority_kws: List[str] = []
            for cr in clause_rules:
                if not isinstance(cr, dict) or cr.get("enabled") is False:
                    continue
                act = str((cr.get("then") or {}).get("action") or "")
                if act in ("boost_priority", "提升优先级", "send_to_ai", "送 AI 精炼"):
                    for w in cr.get("when") or []:
                        for v in w.get("values") or []:
                            sv = str(v or "").strip()
                            if sv and sv not in priority_kws:
                                priority_kws.append(sv)

            targeted_pages: List[Dict[str, Any]] = []
            pdf_page_count = int(std_d.get("page_count") or 0)
            if fpath and Path(fpath).exists():
                if fpath.lower().endswith(".pdf"):
                    ext = extract_targeted_sections(
                        fpath,
                        max_pages=20,
                        include_vision_ocr=False,
                        priority_keywords=tuple(priority_kws) if priority_kws else None,
                    )
                    targeted_pages = ext.get("targeted_pages") or []
                    pdf_page_count = int(ext.get("page_count") or pdf_page_count)
                else:
                    from standards_engine import extract_file_preview
                    prev = extract_file_preview(fpath, max_chars=6000)
                    txt = (prev.get("text") or "").strip()
                    if txt:
                        targeted_pages = [{"page": 1, "text": txt, "reasons": ["DOCX正文"]}]

            tok_counter = {"total_tokens": 0}
            supports_vision = bool(mcfg.get("supports_vision"))
            # Scanned PDF fallback: if OCR returned < 25 chars per page so targeted_pages is empty,
            # still feed up to first 4 pages as vision images so VL models can inspect directly.
            if (
                not targeted_pages
                and supports_vision
                and vmode in ("auto", "always")
                and fpath
                and Path(fpath).exists()
                and fpath.lower().endswith(".pdf")
                and pdf_page_count > 0
            ):
                targeted_pages = [
                    {
                        "page": pno,
                        "text": "",
                        "reasons": ["扫描件识图"],
                        "needs_vision": True,
                        "has_table": False,
                        "valid_chars": 0,
                    }
                    for pno in range(1, min(4, pdf_page_count) + 1)
                ]

            if supports_vision and vmode in ("auto", "always") and fpath.lower().endswith(".pdf") and targeted_pages:
                vis_pages: List[int] = []
                for pg in targeted_pages:
                    if vmode == "always" or pg.get("needs_vision") or pg.get("has_table") or pg.get("valid_chars", 0) < 220:
                        vis_pages.append(int(pg["page"]))
                vis_pages = sorted(vis_pages)[:4]
                if vis_pages:
                    with tempfile.TemporaryDirectory(prefix="feasi_q_rules_") as tmp_dir:
                        rendered = _render_pages_to_dir(fpath, vis_pages, tmp_dir, dpi=115)
                        for pg in targeted_pages:
                            pno = int(pg["page"])
                            if pno in rendered:
                                pg["image_path"] = str(rendered[pno])
                        rules_res = extract_standard_rules_with_ai(
                            std_d,
                            targeted_pages,
                            use_vision_for_tables=True,
                            model_cfg=mcfg,
                            token_counter=tok_counter,
                            prompt_override=prompt_text,
                            chapter_rules=chapter_rules,
                        )
                else:
                    rules_res = extract_standard_rules_with_ai(
                        std_d, targeted_pages, use_vision_for_tables=False,
                        model_cfg=mcfg, token_counter=tok_counter,
                        prompt_override=prompt_text, chapter_rules=chapter_rules,
                    )
            else:
                rules_res = extract_standard_rules_with_ai(
                    std_d, targeted_pages, use_vision_for_tables=False,
                    model_cfg=mcfg, token_counter=tok_counter,
                    prompt_override=prompt_text, chapter_rules=chapter_rules,
                )
            total_tokens += int(tok_counter.get("total_tokens") or 0)
            if not rules_res.get("params") and rules_res.get("warnings"):
                raise RuntimeError("; ".join(str(w) for w in rules_res["warnings"])[:240])
            if rules_res.get("params") or not rules_res.get("warnings"):
                _put_cached_result(
                    conn, ck, "standard", fsha, extractor_id, extractor_version,
                    "rules", str(mcfg["model_id"]), prompt_text, rules_res, tok_counter.get("total_tokens", 0),
                )

        params = rules_res.get("params") or []
        now = utc_now()
        with conn:
            conn.execute("DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier3_ai' AND confirmed=0", (doc_id,))
            for idx, p in enumerate(params):
                pid = f"{doc_id}-ai-{idx}"
                existing_cf = conn.execute("SELECT confirmed, param_val, numeric_limit FROM standard_params WHERE id=?", (pid,)).fetchone()
                if existing_cf and existing_cf["confirmed"] == 1:
                    if existing_cf["param_val"] != p["param_val"] or existing_cf["numeric_limit"] != p["numeric_limit"]:
                        conn.execute(
                            "UPDATE standard_params SET diff_flag=1, pending_diff_json=? WHERE id=?",
                            (json.dumps(p, ensure_ascii=False), pid),
                        )
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO standard_params (
                        id, standard_id, param_key, param_type, param_val,
                        numeric_limit, unit, clause_ref, applicable_chapters_json,
                        applicable_stage, effective_status, excerpt, source_page,
                        confirmed, source_tier, diff_flag, pending_diff_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'tier3_ai', 0, '', ?)
                    """,
                    (
                        pid, doc_id, p["param_key"], p["param_type"], p["param_val"],
                        p["numeric_limit"], p["unit"], p["clause_ref"],
                        json.dumps(p["applicable_chapters"], ensure_ascii=False),
                        p["applicable_stage"], p["effective_status"], p["excerpt"],
                        int(p["source_page"] or 1), now,
                    ),
                )
            chaps = rules_res.get("applicable_chapters") or []
            summary = rules_res.get("summary") or ""
            if not std_d.get("manual_locked"):
                cur_chaps = json.loads(std_d.get("applicable_chapters_json") or "[]")
                merged_chaps = list(dict.fromkeys([*cur_chaps, *chaps]))
                new_sum = std_d.get("summary") or summary
                conn.execute(
                    "UPDATE standards SET refined=1, applicable_chapters_json=?, summary=?, updated_at=? WHERE id=?",
                    (json.dumps(merged_chaps, ensure_ascii=False), new_sum, now, doc_id),
                )
            else:
                conn.execute("UPDATE standards SET refined=1, updated_at=? WHERE id=?", (now, doc_id))

    return ", ".join(models_used) or "rule_only", total_tokens


def _execute_report_job(conn: sqlite3.Connection, doc_id: str, extractor_id: str, extractor_version: int) -> Tuple[str, int]:
    row = conn.execute("SELECT * FROM history_reports WHERE id=?", (doc_id,)).fetchone()
    if not row:
        raise ValueError(f"历史报告不存在: {doc_id}")
    rep_d = dict(row)
    fpath = rep_d.get("file_path") or ""
    fsha = rep_d.get("file_sha256") or ""

    eff_cfg = resolve_effective_extractor(conn, extractor_id, use_draft=False)
    fields_schema = eff_cfg.get("fields") or []
    steps = {str(s.get("id")): s for s in ((eff_cfg.get("ai") or {}).get("steps") or []) if isinstance(s, dict)}

    total_tokens = 0
    models_used: List[str] = []

    from docx_engine import parse_docx_structure
    from reference_engine import delexicalize_text, extract_report_entities

    parsed = parse_docx_structure(fpath) if (fpath and Path(fpath).exists()) else {"sections": []}
    benchmarks = json.loads(rep_d.get("benchmarks_json") or "{}")
    cur_entity_map = json.loads(rep_d.get("entity_map_json") or "{}")

    # Step 1: NER (MUST run before skeleton & derive, and re-sanitize unlocked chunks & blocks)
    ner_step = steps.get("ner")
    if ner_step and ner_step.get("enabled", True):
        mcfg, _, _ = resolve_effective_model(conn, str(ner_step.get("model_ref") or "local_qwen_vl"))
        if mcfg is None:
            raise RuntimeError("全库无可用已启用模型，无法执行实体脱敏")
        mname = str(mcfg.get("display_name") or mcfg.get("model_id"))
        if mname not in models_used:
            models_used.append(mname)
        prompt_text = _render_prompt_vars(str(ner_step.get("prompt") or ""), rep_d, fields_schema, rep_d.get("industry", ""))
        ck = compute_cache_key(
            fsha, extractor_id, extractor_version, "ner", str(mcfg["model_id"]),
            str(ner_step.get("vision_mode") or "off"), str(ner_step.get("pages") or "first_paragraph_per_chapter"),
            fields_schema, prompt_text,
        )
        cached = _get_cached_result(conn, ck)
        if cached is not None:
            ai_entities = cached
        else:
            excerpts: List[str] = []
            for sec in parsed.get("sections", [])[:15]:
                ptxt = " ".join(p.get("text", "") for p in (sec.get("paragraphs") or [])[:2]).strip()
                if ptxt:
                    excerpts.append(f"{sec.get('heading', '')}: {ptxt[:500]}")
            tok_counter: Dict[str, int] = {"total_tokens": 0}
            ai_entities = extract_report_entities_with_ai(
                rep_d["name"], excerpts, model_cfg=mcfg, token_counter=tok_counter, prompt_override=prompt_text
            )
            total_tokens += int(tok_counter.get("total_tokens") or 0)
            if ai_entities:
                _put_cached_result(
                    conn, ck, "report", fsha, extractor_id, extractor_version,
                    "ner", str(mcfg["model_id"]), prompt_text, ai_entities, tok_counter.get("total_tokens", 0),
                )

        if ai_entities:
            merged_ent = dict(cur_entity_map)
            for k, vals in ai_entities.items():
                if not isinstance(vals, list):
                    continue
                existing_list = list(merged_ent.get(k) or [])
                for v in vals:
                    if v and v not in existing_list:
                        existing_list.append(v)
                merged_ent[k] = existing_list
            cur_entity_map = merged_ent
            now = utc_now()
            with conn:
                conn.execute(
                    "UPDATE history_reports SET entity_map_json=?, updated_at=? WHERE id=?",
                    (json.dumps(cur_entity_map, ensure_ascii=False), now, doc_id),
                )
                # Re-sanitize unlocked reference_chunks & reusable_blocks before skeleton/derive
                for ch_row in conn.execute("SELECT id, raw_excerpt, sanitized_text, confirmed FROM reference_chunks WHERE report_id=?", (doc_id,)).fetchall():
                    if not ch_row["confirmed"]:
                        src_txt = ch_row["sanitized_text"] or ch_row["raw_excerpt"]
                        new_san = delexicalize_text(src_txt, cur_entity_map, benchmarks)
                        if new_san != ch_row["sanitized_text"]:
                            conn.execute("UPDATE reference_chunks SET sanitized_text=?, updated_at=? WHERE id=?", (new_san, now, ch_row["id"]))
                for blk_row in conn.execute("SELECT id, template_text, confirmed FROM reusable_blocks WHERE report_id=?", (doc_id,)).fetchall():
                    if not blk_row["confirmed"]:
                        new_tpl = delexicalize_text(blk_row["template_text"], cur_entity_map, benchmarks)
                        if new_tpl != blk_row["template_text"]:
                            conn.execute("UPDATE reusable_blocks SET template_text=?, updated_at=? WHERE id=?", (new_tpl, now, blk_row["id"]))

    # Step 2: skeleton
    skel_step = steps.get("skeleton")
    if skel_step and skel_step.get("enabled", True):
        mcfg, _, _ = resolve_effective_model(conn, str(skel_step.get("model_ref") or "local_qwen_vl"))
        if mcfg is None:
            raise RuntimeError("全库无可用已启用模型，无法执行写作骨架提纯")
        mname = str(mcfg.get("display_name") or mcfg.get("model_id"))
        if mname not in models_used:
            models_used.append(mname)
        prompt_text = _render_prompt_vars(str(skel_step.get("prompt") or ""), rep_d, fields_schema, rep_d.get("industry", ""))

        chunk_rows = conn.execute(
            "SELECT * FROM reference_chunks WHERE report_id=? AND confirmed=0 ORDER BY sub_key ASC LIMIT 12",
            (doc_id,),
        ).fetchall()
        for ch_row in chunk_rows:
            cid = ch_row["id"]
            ck = compute_cache_key(
                fsha, extractor_id, extractor_version, f"skeleton:{cid}", str(mcfg["model_id"]),
                str(skel_step.get("vision_mode") or "off"), str(skel_step.get("pages") or "section_chunks"),
                fields_schema, prompt_text,
            )
            cached = _get_cached_result(conn, ck)
            if cached is not None:
                res = cached
            else:
                old_tables = json.loads(ch_row["tables_json"] or "[]")
                tok_counter = {"total_tokens": 0}
                res = distill_reference_chunk_with_ai(
                    title=ch_row["title"],
                    canonical_section=ch_row["canonical_section"],
                    sanitized_text=ch_row["sanitized_text"],
                    tables=old_tables,
                    model_cfg=mcfg,
                    token_counter=tok_counter,
                    prompt_override=prompt_text,
                )
                total_tokens += int(tok_counter.get("total_tokens") or 0)
                if res:
                    _put_cached_result(
                        conn, ck, "report", fsha, extractor_id, extractor_version,
                        f"skeleton:{cid}", str(mcfg["model_id"]), prompt_text, res, tok_counter.get("total_tokens", 0),
                    )
            if res:
                san = delexicalize_text(res.get("sanitized_text") or ch_row["sanitized_text"], cur_entity_map, benchmarks)
                with conn:
                    conn.execute(
                        """
                        UPDATE reference_chunks
                        SET sanitized_text=?, structure_json=?, dimensions_json=?, tables_json=?,
                            wording_patterns_json=?, refined=1, updated_at=?
                        WHERE id=?
                        """,
                        (
                            san,
                            json.dumps(res.get("structure") or json.loads(ch_row["structure_json"]), ensure_ascii=False),
                            json.dumps(res.get("dimensions") or json.loads(ch_row["dimensions_json"]), ensure_ascii=False),
                            json.dumps(res.get("tables") or json.loads(ch_row["tables_json"]), ensure_ascii=False),
                            json.dumps(res.get("wording_patterns") or [], ensure_ascii=False),
                            utc_now(),
                            cid,
                        ),
                    )

    # Step 3: Report KU extraction (project_fact, formula, section_pattern, citation_usage -> knowledge_units + derivation_rules)
    derive_step = steps.get("derive")
    if derive_step and derive_step.get("enabled", True):
        mcfg, _, _ = resolve_effective_model(conn, str(derive_step.get("model_ref") or "local_qwen_vl"))
        if mcfg is None:
            raise RuntimeError("全库无可用已启用模型，无法执行推导规则精炼")
        mname = str(mcfg.get("display_name") or mcfg.get("model_id"))
        if mname not in models_used:
            models_used.append(mname)
        is_mock_http = str(mcfg.get("base_url") or "").startswith("http://127.0.0.1:")
        if fpath and Path(fpath).exists() and fpath.lower().endswith(".docx") and not is_mock_http:
            from ku_linker import persist_knowledge_units, run_report_ku_pipeline

            ku_types_cfg = eff_cfg.get("knowledge_types") or []
            ck_ku = compute_cache_key(
                fsha, extractor_id, extractor_version, "ku_rep", str(mcfg["model_id"]),
                "off", "full_docx", ku_types_cfg if ku_types_cfg else fields_schema, "",
            )
            cached_rep_ku = _get_cached_result(conn, ck_ku)
            if cached_rep_ku is not None and isinstance(cached_rep_ku, dict) and "units" in cached_rep_ku:
                persist_knowledge_units(conn, "report", doc_id, cached_rep_ku.get("units") or [], doc_meta=rep_d)
            else:
                tok_counter_ku: Dict[str, int] = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
                ku_res = run_report_ku_pipeline(
                    conn,
                    doc_id=doc_id,
                    docx_path=fpath,
                    doc_meta=rep_d,
                    text_model_cfg=mcfg,
                    extractor_cfg=eff_cfg,
                    extractor_id=extractor_id,
                    extractor_version=extractor_version,
                    token_counter=tok_counter_ku,
                    max_workers=2,
                    persist=True,
                )
                total_tokens += int(tok_counter_ku.get("total_tokens") or 0)
                _put_cached_result(
                    conn, ck_ku, "report", fsha, extractor_id, extractor_version,
                    "ku_rep", str(mcfg["model_id"]), "",
                    {"units": ku_res.get("units") or [], "stats": ku_res.get("stats") or {}},
                    tok_counter_ku.get("total_tokens", 0),
                )

        prompt_text = _render_prompt_vars(str(derive_step.get("prompt") or ""), rep_d, fields_schema, rep_d.get("industry", ""))

        rule_rows = conn.execute(
            "SELECT * FROM derivation_rules WHERE source_report_id=? AND expert_status='pending'",
            (doc_id,),
        ).fetchall()
        pending_rules: List[Dict[str, Any]] = []
        for rr in rule_rows:
            ep = json.loads(rr["extracted_params_json"] or "{}")
            pending_rules.append(
                {
                    "id": rr["id"],
                    "rule_code": rr["rule_code"],
                    "name": rr["name"],
                    "formula_expr": rr["formula_expr"],
                    "condition_expr": rr["condition_expr"],
                    "extracted_params": ep,
                    "source_excerpt": rr["source_excerpt"],
                }
            )
        if pending_rules:
            ck = compute_cache_key(
                fsha, extractor_id, extractor_version, "derive", str(mcfg["model_id"]),
                str(derive_step.get("vision_mode") or "off"), str(derive_step.get("pages") or "rule_excerpts"),
                fields_schema, prompt_text,
            )
            cached = _get_cached_result(conn, ck)
            if cached is not None:
                ai_rules_map = cached
            else:
                excerpts = [r["source_excerpt"] for r in pending_rules if r.get("source_excerpt")]
                tok_counter = {"total_tokens": 0}
                ai_rules_map = extract_derivation_rules_with_ai(
                    rep_d["name"], excerpts, pending_rules,
                    model_cfg=mcfg, token_counter=tok_counter, prompt_override=prompt_text,
                )
                total_tokens += int(tok_counter.get("total_tokens") or 0)
                if ai_rules_map:
                    _put_cached_result(
                        conn, ck, "report", fsha, extractor_id, extractor_version,
                        "derive", str(mcfg["model_id"]), prompt_text, ai_rules_map, tok_counter.get("total_tokens", 0),
                    )
            now = utc_now()
            with conn:
                for pr in pending_rules:
                    upd = ai_rules_map.get(pr["rule_code"])
                    if not upd:
                        continue
                    conn.execute(
                        """
                        UPDATE derivation_rules
                        SET extracted_params_json=?, condition_expr=CASE WHEN ?!='' THEN ? ELSE condition_expr END,
                            formula_expr=CASE WHEN ?!='' THEN ? ELSE formula_expr END,
                            updated_at=?
                        WHERE id=? AND expert_status='pending'
                        """,
                        (
                            json.dumps(upd.get("extracted_params") or pr["extracted_params"], ensure_ascii=False),
                            upd.get("condition_expr") or "",
                            upd.get("condition_expr") or "",
                            upd.get("formula_expr") or "",
                            upd.get("formula_expr") or "",
                            now,
                            pr["id"],
                        ),
                    )

    return ", ".join(models_used) or "rule_only", total_tokens


def _run_job_worker(job_id: str, db_path: str) -> None:
    if not Path(db_path).exists():
        return
    conn = get_conn(db_path)
    t0 = time.monotonic()
    try:
        jrow = conn.execute("SELECT * FROM ai_refine_jobs WHERE id=?", (job_id,)).fetchone()
        if not jrow or jrow["status"] in ("done", "skipped"):
            return
        doc_kind = jrow["doc_kind"]
        doc_id = jrow["doc_id"]
        ext_id = jrow["extractor_id"]
        ext_ver = int(jrow["extractor_version"] or 1)
        attempts = int(jrow["attempts"] or 0) + 1
        table = "standards" if doc_kind == "standard" else "history_reports"
        now = utc_now()

        with conn:
            conn.execute(
                "UPDATE ai_refine_jobs SET status='running', attempts=?, updated_at=? WHERE id=?",
                (attempts, now, job_id),
            )
            conn.execute(
                f"UPDATE {table} SET ai_status='running', ai_error='', updated_at=? WHERE id=?",
                (now, doc_id),
            )

        if doc_kind == "standard":
            model_used, tokens_used = _execute_standard_job(conn, doc_id, ext_id, ext_ver)
        else:
            model_used, tokens_used = _execute_report_job(conn, doc_id, ext_id, ext_ver)

        dur_ms = max(1, int((time.monotonic() - t0) * 1000))
        done_now = utc_now()
        with conn:
            conn.execute(
                """
                UPDATE ai_refine_jobs
                SET status='done', error='', model_used=?, tokens_used=?, duration_ms=?, updated_at=?
                WHERE id=?
                """,
                (model_used, tokens_used, dur_ms, done_now, job_id),
            )
            conn.execute(
                f"""
                UPDATE {table}
                SET ai_status='done', ai_error='', ai_model_used=?, ai_tokens_used=?, ai_duration_ms=?, updated_at=?
                WHERE id=?
                """,
                (model_used, tokens_used, dur_ms, done_now, doc_id),
            )
    except Exception as exc:
        traceback.print_exc()
        dur_ms = max(1, int((time.monotonic() - t0) * 1000))
        err_msg = str(exc)[:300]
        fail_now = utc_now()
        try:
            jrow = conn.execute("SELECT doc_kind, doc_id, attempts FROM ai_refine_jobs WHERE id=?", (job_id,)).fetchone()
            if jrow:
                table = "standards" if jrow["doc_kind"] == "standard" else "history_reports"
                if int(jrow["attempts"] or 0) < 2:
                    # Auto retry once
                    with conn:
                        conn.execute(
                            "UPDATE ai_refine_jobs SET status='queued', error=?, duration_ms=?, updated_at=? WHERE id=?",
                            (err_msg, dur_ms, fail_now, job_id),
                        )
                        conn.execute(
                            f"UPDATE {table} SET ai_status='queued', ai_error=?, updated_at=? WHERE id=?",
                            (err_msg, fail_now, jrow["doc_id"]),
                        )
                    _get_executor().submit(_run_job_worker, job_id, db_path)
                else:
                    with conn:
                        conn.execute(
                            "UPDATE ai_refine_jobs SET status='failed', error=?, duration_ms=?, updated_at=? WHERE id=?",
                            (err_msg, dur_ms, fail_now, job_id),
                        )
                        conn.execute(
                            f"UPDATE {table} SET ai_status='failed', ai_error=?, ai_duration_ms=?, updated_at=? WHERE id=?",
                            (err_msg, dur_ms, fail_now, jrow["doc_id"]),
                        )
        except Exception:
            pass
    finally:
        conn.close()


def enqueue_documents(
    doc_kind: str,
    doc_ids: List[str],
    db_path: str = DEFAULT_DB_PATH,
    strategy: str = "unconfirmed",
) -> List[str]:
    if not doc_ids:
        return []
    table = "standards" if doc_kind == "standard" else "history_reports"
    default_ext = "std-general" if doc_kind == "standard" else "rep-gov"
    conn = get_conn(db_path)
    created_jobs: List[str] = []
    now = utc_now()
    try:
        with conn:
            for did in doc_ids:
                drow = conn.execute(
                    f"SELECT id, file_sha256, extractor_id, extractor_version FROM {table} WHERE id=?",
                    (did,),
                ).fetchone()
                if not drow:
                    continue
                jid = f"aij-{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO ai_refine_jobs (
                        id, doc_kind, doc_id, file_sha256, extractor_id, extractor_version,
                        status, attempts, error, model_used, tokens_used, duration_ms, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, '', '', 0, 0, ?, ?)
                    """,
                    (
                        jid,
                        doc_kind,
                        did,
                        drow["file_sha256"] or "",
                        drow["extractor_id"] or default_ext,
                        int(drow["extractor_version"] or 1),
                        now,
                        now,
                    ),
                )
                conn.execute(
                    f"UPDATE {table} SET ai_status='queued', ai_error='', updated_at=? WHERE id=?",
                    (now, did),
                )
                created_jobs.append(jid)
    finally:
        conn.close()

    if created_jobs:
        pool = _get_executor()
        for jid in created_jobs:
            pool.submit(_run_job_worker, jid, db_path)
    return created_jobs


def recover_stale_jobs(db_path: str = DEFAULT_DB_PATH) -> Dict[str, int]:
    conn = get_conn(db_path)
    now = utc_now()
    requeued = 0
    failed = 0
    pending_ids: List[str] = []
    try:
        with conn:
            stale = conn.execute("SELECT id, doc_kind, doc_id, attempts FROM ai_refine_jobs WHERE status='running'").fetchall()
            for row in stale:
                table = "standards" if row["doc_kind"] == "standard" else "history_reports"
                if int(row["attempts"] or 0) < 2:
                    conn.execute("UPDATE ai_refine_jobs SET status='queued', updated_at=? WHERE id=?", (now, row["id"]))
                    conn.execute(f"UPDATE {table} SET ai_status='queued', updated_at=? WHERE id=?", (now, row["doc_id"]))
                    requeued += 1
                else:
                    msg = "引擎重启前 AI 精炼中断且已达重试上限"
                    conn.execute("UPDATE ai_refine_jobs SET status='failed', error=?, updated_at=? WHERE id=?", (msg, now, row["id"]))
                    conn.execute(f"UPDATE {table} SET ai_status='failed', ai_error=?, updated_at=? WHERE id=?", (msg, now, row["doc_id"]))
                    failed += 1
            q_rows = conn.execute("SELECT id FROM ai_refine_jobs WHERE status='queued' ORDER BY created_at ASC").fetchall()
            pending_ids = [r["id"] for r in q_rows]
    finally:
        conn.close()

    if pending_ids:
        pool = _get_executor()
        for jid in pending_ids:
            pool.submit(_run_job_worker, jid, db_path)
    return {"requeued": requeued, "failed": failed, "resumed": len(pending_ids)}


def control_ai_queue(
    conn: sqlite3.Connection,
    action: str,
    kind: str,
    doc_ids: List[str],
    job_id: str = "",
    db_path: str = DEFAULT_DB_PATH,
    actor: Optional[Dict[str, Any]] = None,
    access_checker: Optional[Callable[[sqlite3.Connection, str, Optional[Dict[str, Any]]], Any]] = None,
) -> Dict[str, Any]:
    norm_kind = "standard" if kind == "standard" else "report"
    table = "standards" if norm_kind == "standard" else "history_reports"
    if actor and not actor.get("is_admin") and isinstance(actor.get("permissions"), dict):
        perm_key = "standards.upload" if norm_kind == "standard" else "reports.upload"
        if actor["permissions"].get(perm_key) is False:
            raise PermissionError("无权操作该知识库 AI 队列")
    clean_ids = [str(x).strip() for x in doc_ids if str(x or "").strip()]
    if not clean_ids and job_id:
        jrow = conn.execute("SELECT awaiting_doc_ids_json FROM ingest_jobs WHERE job_id=?", (job_id,)).fetchone()
        if jrow:
            clean_ids = [str(x) for x in json.loads(jrow["awaiting_doc_ids_json"] or "[]")]
    if not clean_ids:
        raise ValueError("缺少 doc_ids")

    if norm_kind == "report":
        for did in clean_ids:
            if access_checker is not None:
                access_checker(conn, did, actor)
            elif actor is not None and not actor.get("is_admin"):
                rrow = conn.execute(
                    "SELECT id, space_type, space_id, owner_user FROM history_reports WHERE id=?",
                    (did,),
                ).fetchone()
                if not rrow:
                    raise ValueError("报告未找到")
                st = (rrow["space_type"] or "personal").strip()
                sid = (rrow["space_id"] or "").strip()
                own = (rrow["owner_user"] or "").strip()
                uname = str(actor.get("username") or "")
                allowed = (
                    (st == "personal" and own == uname)
                    or (st == "department" and sid in set(actor.get("department_ids") or []))
                    or (st == "project" and sid in set(actor.get("project_ids") or []))
                )
                if not allowed:
                    raise PermissionError("无权限访问该空间的历史报告")

    now = utc_now()
    if action in ("confirm", "retry"):
        if job_id:
            with conn:
                conn.execute("UPDATE ingest_jobs SET requires_paid_ai_confirm=0, updated_at=? WHERE job_id=?", (now, job_id))
        enqueue_documents(norm_kind, clean_ids, db_path=db_path)
        return {"ok": True, "kind": norm_kind, "doc_ids": clean_ids, "count": len(clean_ids), "status": "queued"}

    if action == "skip":
        with conn:
            ph = ",".join("?" for _ in clean_ids)
            conn.execute(f"UPDATE {table} SET ai_status='skipped', updated_at=? WHERE id IN ({ph})", [now, *clean_ids])
            conn.execute(
                f"UPDATE ai_refine_jobs SET status='skipped', updated_at=? WHERE doc_kind=? AND doc_id IN ({ph}) AND status IN ('queued','awaiting_confirm')",
                [now, norm_kind, *clean_ids],
            )
            if job_id:
                conn.execute("UPDATE ingest_jobs SET requires_paid_ai_confirm=0, updated_at=? WHERE job_id=?", (now, job_id))
        return {"ok": True, "kind": norm_kind, "doc_ids": clean_ids, "count": len(clean_ids), "status": "skipped"}

    raise ValueError(f"不支持的队列操作: {action}")
