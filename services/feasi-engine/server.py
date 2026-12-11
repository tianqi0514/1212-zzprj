from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ai_queue import (
    check_paid_batch_gate,
    control_ai_queue,
    enqueue_documents,
    recover_stale_jobs,
)
from ai_refiner import refine_reference_chunk_with_ai, refine_standard_params_with_ai
from db import (
    DEFAULT_DB_PATH,
    ensure_folder_chain,
    get_conn,
    init_db,
    make_folder_id,
    normalize_folder_path,
    rows_to_dicts,
    utc_now,
)
from docx_engine import (
    clean_report_title,
    detect_report_industry,
    detect_report_region,
    extract_benchmarks,
    extract_benchmarks_with_candidates,
    extract_gray_reusable_blocks,
    extract_report_tables_and_facts,
    load_industry_pack,
    load_yaml,
    map_sections_to_canonical,
    parse_docx_structure,
    sha256_file,
)
from extractor_engine import (
    SchemaValidationError,
    create_extractor,
    discard_extractor_draft,
    eval_rule,
    export_extractor_yaml,
    extractor_to_report_packs,
    get_extractor_detail,
    import_extractor_yaml,
    list_extractors,
    probe_extractor_rules,
    publish_extractor,
    reassign_doc_extractor,
    reextract_extractor_docs,
    resolve_effective_extractor,
    rollback_extractor,
    route_extractor,
    save_extractor_draft,
    test_run_extractor,
    toggle_extractor_status,
)
from knowledge_api import (
    batch_review_knowledge_units,
    get_knowledge_unit,
    list_knowledge_units,
    lookup_quota,
    query_constraints,
    query_facts_benchmark,
    query_formula_graph,
    query_section_patterns,
    recommend_citations,
    review_knowledge_unit,
    update_knowledge_unit,
)
from std_search import (
    compile_hot_clauses,
    delete_mandatory_official,
    get_clause_bundle,
    get_llm_usage_summary,
    import_standard_jsonl_package,
    list_mandatory_official,
    rebuild_standard_clauses,
    save_mandatory_official,
    std_query,
)
from project_engine import (
    confirm_project_basis,
    create_project,
    delete_project,
    diff_ledgers,
    export_decisions_jsonl,
    freeze_all_facts,
    get_facts_matrix,
    get_ledger,
    get_project,
    intake_project_file,
    list_decisions,
    list_ledgers,
    list_projects,
    publish_ledger,
    recommend_project_basis,
    replay_decisions,
    resolve_project_check,
    run_project_deduction,
    toggle_fact_lock,
    trace_project_node,
    update_project,
    upsert_project_facts,
)
from model_router import BudgetExceededError
from xref_engine import build_xref_index, get_impacted_targets
from docx_publisher import export_project_docx, import_docx_comments
from writing_harness import (
    OptimisticLockError,
    build_review_brief,
    generate_section,
    get_project_export,
    get_writing_job,
    init_section_skeleton,
    list_project_exports,
    list_project_sections,
    list_section_patches,
    resolve_patch,
    run_blind_rederive,
    run_change_loop,
    run_metamorphic_tests,
    run_review_cases,
    run_wave_pipeline_sync,
    save_block_human,
    start_wave_job_async,
    toggle_block_lock,
    verify_section_now,
)
from linter_engine import detect_block_risks, lint_parsed_report, reconcile_report_citations
from model_registry import (
    delete_model,
    list_models,
    save_model,
    set_default_model,
    test_model_connectivity,
    toggle_model,
)
from reference_engine import (
    build_reference_chunks,
    extract_report_citations,
    extract_report_entities,
    subkey_sort_tuple,
    two_stage_search_reference,
)
from rules_engine import (
    extract_derivation_rules_from_report,
    get_rule_detail,
    list_rules,
    review_rule,
    update_rule,
)
from standards_engine import (
    PreviewConversionError,
    build_code_aliases,
    clean_extracted_code,
    convert_to_preview_pdf,
    extract_file_preview,
    import_standards_xlsx,
    infer_standard_folder_path,
    ingest_standard_files,
    normalize_code,
    reconcile_standards_directory,
    search_standard_params,
)
from variables import batch_delete_variables, delete_variable, list_variables, merge_proposed_variable, save_variable

HOST = "127.0.0.1"
PORT = int(os.environ.get("FEASI_ENGINE_PORT", "18760"))
WORKSPACE_ROOT = Path(os.environ.get("FEASI_WORKSPACE_ROOT", "/data/tianqi-1209-写作/workspace"))

JOBS: Dict[str, Dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()


def _is_relative_to(path: Path, base: Path) -> bool:
    try:
        return path.is_relative_to(base)
    except AttributeError:
        try:
            path.relative_to(base)
            return True
        except ValueError:
            return False


def _parse_json_field(val: Any, default: Any) -> Any:
    if val is None or val == "":
        return default
    if isinstance(val, (list, dict)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return default


VALID_STANDARD_ROLES = {"scale_quota", "tech_spec", "cost_basis", "procedural", "reference_doc"}
VALID_REGION_LEVELS = {"national", "provincial", "municipal_district"}
VALID_FACT_SOURCE_CATEGORIES = {
    "标准规定",
    "输入数据",
    "可复用段落",
    "AI写作推理计算",
    "写作批注/编排指引",
    "委托方提供",
    "现场调查",
    "规范规定",
    "经验取值",
    "计算推导",
    "引用前章",
}


def _require_admin(actor: Optional[Dict[str, Any]]) -> str:
    if not isinstance(actor, dict) or not actor.get("is_admin"):
        raise PermissionError("仅管理员可执行此操作")
    return str(actor.get("username") or "admin")


def _require_perm(actor: Optional[Dict[str, Any]], perm_key: str) -> str:
    if actor is None:
        return "system"
    if not isinstance(actor, dict):
        raise PermissionError("无效用户上下文")
    if actor.get("is_admin"):
        return str(actor.get("username") or "admin")
    perms = actor.get("permissions") or {}
    if isinstance(perms, dict) and perms.get(perm_key):
        return str(actor.get("username") or "user")
    raise PermissionError(f"当前账号缺少权限: {perm_key}")


def _extractor_name_map(conn) -> Dict[str, str]:
    try:
        return {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM extractors").fetchall()}
    except Exception:
        return {}


def _format_standard_row(
    row: Any,
    param_counts: Optional[Dict[str, int]] = None,
    ext_names: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    d = dict(row)
    d["code_aliases"] = _parse_json_field(d.pop("code_aliases_json", "[]"), [])
    d["applicable_chapters"] = _parse_json_field(d.pop("applicable_chapters_json", "[]"), [])
    d["file_linked"] = bool(d.get("file_linked"))
    d["ocr_used"] = bool(d.get("ocr_used"))
    d["manual_locked"] = bool(d.get("manual_locked"))
    d["refined"] = bool(d.get("refined"))
    d["no_body"] = bool(d.get("no_body"))
    d["standard_role"] = d.get("standard_role") or "tech_spec"
    d["school_stage"] = d.get("school_stage") or "通用"
    d["discipline"] = d.get("discipline") or "通用"
    d["region_level"] = d.get("region_level") or "national"
    d["version_group"] = d.get("version_group") or ""
    fp = normalize_folder_path(d.get("folder_path") or "")
    if not fp:
        fp = infer_standard_folder_path(
            category=d.get("category") or "",
            sub_category=d.get("sub_category") or "",
            rel_path="",
            name=d.get("name") or "",
            industry=d.get("industry") or "",
        )
    d["folder_path"] = fp
    d["owner_user"] = d.get("owner_user") or ""
    ext_id = d.get("extractor_id") or "std-general"
    d["extractor_id"] = ext_id
    d["extractor_name"] = (ext_names or {}).get(ext_id, "通用工程标准")
    d["extractor_version"] = int(d.get("extractor_version") or 1)
    d["ai_status"] = d.get("ai_status") or "pending"
    d["ai_error"] = d.get("ai_error") or ""
    d["ai_model_used"] = d.get("ai_model_used") or ""
    d["ai_tokens_used"] = int(d.get("ai_tokens_used") or 0)
    d["ai_duration_ms"] = int(d.get("ai_duration_ms") or 0)
    if param_counts is not None:
        d["confirmed_param_count"] = int(param_counts.get("confirmed", 0))
        d["pending_param_count"] = int(param_counts.get("pending", 0))
    return d


def _report_visible_to_actor(row: Any, actor: Optional[Dict[str, Any]]) -> bool:
    if not actor or actor.get("is_admin"):
        return True
    st = (row["space_type"] if "space_type" in row.keys() else None) or "personal"
    sid = (row["space_id"] if "space_id" in row.keys() else None) or ""
    owner = (row["owner_user"] if "owner_user" in row.keys() else None) or ""
    uname = str(actor.get("username") or "")
    if st == "personal":
        return owner == uname
    if st == "department":
        return sid in set(actor.get("department_ids") or [])
    if st == "project":
        return sid in set(actor.get("project_ids") or [])
    return False


def _assert_report_access(conn, rid: str, actor: Optional[Dict[str, Any]]) -> Any:
    row = conn.execute("SELECT * FROM history_reports WHERE id=?", (rid,)).fetchone()
    if not row:
        raise ValueError("报告未找到")
    if not _report_visible_to_actor(row, actor):
        raise PermissionError("无权限访问该空间的历史报告")
    return row


def _get_visible_report_ids(conn, actor: Optional[Dict[str, Any]]) -> Optional[Set[str]]:
    if not actor or actor.get("is_admin"):
        return None
    rows = conn.execute("SELECT id, space_type, space_id, owner_user FROM history_reports").fetchall()
    return {r["id"] for r in rows if _report_visible_to_actor(r, actor)}


def _format_param_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["applicable_chapters"] = _parse_json_field(d.pop("applicable_chapters_json", "[]"), [])
    d["confirmed"] = bool(d.get("confirmed"))
    d["source_page"] = int(d.get("source_page") or 0)
    d["diff_flag"] = bool(d.get("diff_flag"))
    d["pending_diff_json"] = d.get("pending_diff_json") or ""
    d["pending_diff"] = _parse_json_field(d["pending_diff_json"], None)
    d["bbox_json"] = d.get("bbox_json") or ""
    return d


def _format_chunk_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["structure"] = _parse_json_field(d.pop("structure_json", "[]"), [])
    d["dimensions"] = _parse_json_field(d.pop("dimensions_json", "[]"), [])
    d["tables"] = _parse_json_field(d.pop("tables_json", "[]"), [])
    d["forbidden_terms"] = _parse_json_field(d.pop("forbidden_terms_json", "[]"), [])
    d["quarantined_notes"] = _parse_json_field(d.pop("quarantined_notes_json", "[]"), [])
    d["wording_patterns"] = _parse_json_field(d.pop("wording_patterns_json", "[]"), [])
    d["refined"] = bool(d.get("refined"))
    d["confirmed"] = bool(d.get("confirmed"))
    d["diff_flag"] = bool(d.get("diff_flag"))
    d["pending_diff_json"] = d.get("pending_diff_json") or ""
    d["pending_diff"] = _parse_json_field(d["pending_diff_json"], None)
    return d


def _format_block_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["slots"] = _parse_json_field(d.pop("slots_json", "[]"), [])
    d["confirmed"] = bool(d.get("confirmed"))
    d["diff_flag"] = bool(d.get("diff_flag"))
    d["pending_diff_json"] = d.get("pending_diff_json") or ""
    d["pending_diff"] = _parse_json_field(d["pending_diff_json"], None)
    return d


def _format_lint_issue_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["flagged_refs"] = _parse_json_field(d.pop("flagged_refs_json", "[]"), [])
    d["hit_locations"] = _parse_json_field(d.pop("hit_locations_json", "[]"), [])
    d["hit_count"] = int(d.get("hit_count") or 1)
    d["quarantined"] = int(d.get("quarantined") or 0)
    d["check_category"] = d.get("check_category") or "口径与归属"
    d["disposition_status"] = d.get("disposition_status") or "open"
    d["disposition_note"] = d.get("disposition_note") or ""
    d["master_value"] = d.get("master_value") or ""
    d["left_label"] = d.get("left_label") or ""
    d["left_value"] = d.get("left_value") or ""
    d["right_label"] = d.get("right_label") or ""
    d["right_value"] = d.get("right_value") or ""
    return d


def _format_table_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["headers"] = _parse_json_field(d.pop("headers_json", "[]"), [])
    d["rows"] = _parse_json_field(d.pop("rows_json", "[]"), [])
    d["table_index"] = int(d.get("table_index") or 0)
    d["row_count"] = int(d.get("row_count") or 0)
    return d


def _format_fact_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["confirmed"] = bool(d.get("confirmed"))
    d["fact_role"] = d.get("fact_role") or "data_source"
    return d


def _summarize_citations(citations: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_status: Dict[str, int] = {}
    by_discipline: Dict[str, int] = {}
    for c in citations:
        st = c.get("match_status") or "missing_in_registry"
        by_status[st] = by_status.get(st, 0) + 1
        disc = c.get("discipline") or "综合"
        by_discipline[disc] = by_discipline.get(disc, 0) + 1
    return {
        "total": len(citations),
        "by_status": by_status,
        "by_discipline": by_discipline,
    }


def _summarize_facts(facts: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_source: Dict[str, int] = {}
    by_color: Dict[str, int] = {}
    comments_cnt = 0
    for f in facts:
        if f.get("fact_kind") == "comment":
            comments_cnt += 1
        sc = f.get("source_category") or "可复用段落"
        by_source[sc] = by_source.get(sc, 0) + 1
        col = f.get("highlight_color") or ""
        if col:
            by_color[col] = by_color.get(col, 0) + 1
    return {
        "total": len(facts),
        "comments": comments_cnt,
        "annotations": len(facts) - comments_cnt,
        "by_source_category": by_source,
        "by_highlight_color": by_color,
    }


def _create_ingest_job(
    job_type: str,
    file_paths: List[str],
    kind: str,
    db_path: str = DEFAULT_DB_PATH,
) -> str:
    jid = f"job-{uuid.uuid4().hex[:12]}"
    now = utc_now()
    files_state = [
        {
            "file_name": Path(fp).name,
            "file_path": fp,
            "kind": kind,
            "status": "queued",
            "stage_label": "等待处理",
            "progress": 0,
            "standard_id": "",
            "report_id": "",
            "ocr_used": False,
            "error": "",
        }
        for fp in file_paths
    ]
    job_obj = {
        "job_id": jid,
        "job_type": job_type,
        "status": "running",
        "total_files": len(files_state),
        "done_files": 0,
        "files": files_state,
        "requires_paid_ai_confirm": False,
        "paid_models": [],
        "awaiting_doc_ids": [],
        "doc_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    with JOBS_LOCK:
        JOBS[jid] = job_obj
    conn = get_conn(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO ingest_jobs (
                    job_id, job_type, status, total_files, done_files, files_json,
                    requires_paid_ai_confirm, paid_models_json, awaiting_doc_ids_json, doc_count,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, '[]', '[]', 0, ?, ?)
                """,
                (
                    jid,
                    job_type,
                    "running",
                    len(files_state),
                    0,
                    json.dumps(files_state, ensure_ascii=False),
                    now,
                    now,
                ),
            )
    finally:
        conn.close()
    return jid


def _persist_job_state(jid: str, db_path: str = DEFAULT_DB_PATH) -> None:
    with JOBS_LOCK:
        job = JOBS.get(jid)
        if not job:
            return
        snapshot = {
            "job_id": job["job_id"],
            "job_type": job["job_type"],
            "status": job["status"],
            "total_files": job["total_files"],
            "done_files": job["done_files"],
            "files": [dict(f) for f in job["files"]],
            "requires_paid_ai_confirm": bool(job.get("requires_paid_ai_confirm")),
            "paid_models": list(job.get("paid_models") or []),
            "awaiting_doc_ids": list(job.get("awaiting_doc_ids") or []),
            "doc_count": int(job.get("doc_count") or 0),
            "updated_at": job["updated_at"],
        }
    conn = get_conn(db_path)
    try:
        with conn:
            conn.execute(
                """
                UPDATE ingest_jobs
                SET status=?, total_files=?, done_files=?, files_json=?,
                    requires_paid_ai_confirm=?, paid_models_json=?, awaiting_doc_ids_json=?, doc_count=?,
                    updated_at=?
                WHERE job_id=?
                """,
                (
                    snapshot["status"],
                    snapshot["total_files"],
                    snapshot["done_files"],
                    json.dumps(snapshot["files"], ensure_ascii=False),
                    1 if snapshot["requires_paid_ai_confirm"] else 0,
                    json.dumps(snapshot["paid_models"], ensure_ascii=False),
                    json.dumps(snapshot["awaiting_doc_ids"], ensure_ascii=False),
                    snapshot["doc_count"],
                    snapshot["updated_at"],
                    jid,
                ),
            )
    finally:
        conn.close()


def _update_job_file(
    jid: str,
    file_path: str,
    status: str,
    stage_label: str,
    progress: int,
    extra: Optional[Dict[str, Any]] = None,
    db_path: str = DEFAULT_DB_PATH,
) -> None:
    extra = extra or {}
    now = utc_now()
    with JOBS_LOCK:
        job = JOBS.get(jid)
        if not job:
            return
        for item in job["files"]:
            if item["file_path"] == file_path:
                item["status"] = status
                item["stage_label"] = stage_label
                item["progress"] = progress
                if "standard_id" in extra and extra["standard_id"]:
                    item["standard_id"] = extra["standard_id"]
                if "report_id" in extra and extra["report_id"]:
                    item["report_id"] = extra["report_id"]
                if "ocr_used" in extra:
                    item["ocr_used"] = bool(extra["ocr_used"])
                if "error" in extra:
                    item["error"] = str(extra["error"] or "")
                break
        done_cnt = sum(1 for item in job["files"] if item["status"] in ("done", "error"))
        job["done_files"] = done_cnt
        job["updated_at"] = now
    _persist_job_state(jid, db_path)


def _finalize_job(jid: str, status_override: Optional[str] = None, db_path: str = DEFAULT_DB_PATH) -> None:
    now = utc_now()
    with JOBS_LOCK:
        job = JOBS.get(jid)
        if not job:
            return
        done_cnt = sum(1 for item in job["files"] if item["status"] in ("done", "error"))
        err_cnt = sum(1 for item in job["files"] if item["status"] == "error")
        job["done_files"] = done_cnt
        job["updated_at"] = now
        if status_override:
            job["status"] = status_override
        elif job["total_files"] > 0 and err_cnt == job["total_files"]:
            job["status"] = "failed"
        elif err_cnt > 0:
            job["status"] = "partial_error"
        else:
            job["status"] = "completed"
    _persist_job_state(jid, db_path)
    with JOBS_LOCK:
        JOBS.pop(jid, None)


def _get_job_status(jid: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    with JOBS_LOCK:
        job = JOBS.get(jid)
        if job:
            return {
                "job_id": job["job_id"],
                "job_type": job["job_type"],
                "status": job["status"],
                "total_files": job["total_files"],
                "done_files": job["done_files"],
                "files": [dict(f) for f in job["files"]],
                "requires_paid_ai_confirm": bool(job.get("requires_paid_ai_confirm")),
                "paid_models": list(job.get("paid_models") or []),
                "awaiting_doc_ids": list(job.get("awaiting_doc_ids") or []),
                "doc_count": int(job.get("doc_count") or 0),
                "created_at": job.get("created_at", ""),
                "updated_at": job.get("updated_at", ""),
            }
    conn = get_conn(db_path)
    try:
        row = conn.execute("SELECT * FROM ingest_jobs WHERE job_id=?", (jid,)).fetchone()
        if not row:
            return {"status": "not_found", "job_id": jid}
        return {
            "job_id": row["job_id"],
            "job_type": row["job_type"],
            "status": row["status"],
            "total_files": row["total_files"],
            "done_files": row["done_files"],
            "files": _parse_json_field(row["files_json"], []),
            "requires_paid_ai_confirm": bool(row["requires_paid_ai_confirm"]) if "requires_paid_ai_confirm" in row.keys() else False,
            "paid_models": _parse_json_field(row["paid_models_json"], []) if "paid_models_json" in row.keys() else [],
            "awaiting_doc_ids": _parse_json_field(row["awaiting_doc_ids_json"], []) if "awaiting_doc_ids_json" in row.keys() else [],
            "doc_count": int(row["doc_count"] or 0) if "doc_count" in row.keys() else 0,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def ingest_single_report(
    docx_path: str,
    db_path: str = DEFAULT_DB_PATH,
    force_reingest: bool = False,
    use_ai: bool = True,
    space_type: Optional[str] = None,
    space_id: Optional[str] = None,
    owner_user: Optional[str] = None,
    folder_path: Optional[str] = None,
    report_id_override: Optional[str] = None,
    will_run_ai: bool = False,
) -> Dict[str, Any]:
    init_db(db_path)
    p = Path(docx_path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {docx_path}")

    outline_pack = load_yaml("outline-gov304.yaml")
    parsed = parse_docx_structure(str(p))

    clean_name = clean_report_title(p.name)
    region = detect_report_region(parsed, p.name)
    industry = detect_report_industry(parsed, p.name)
    industry_pack = load_industry_pack(industry)

    req_space_type = str(space_type).strip() if space_type else None
    if req_space_type and req_space_type not in ("personal", "department", "project"):
        req_space_type = "personal"
    req_space_id = str(space_id).strip() if space_id is not None else None
    req_owner = str(owner_user).strip() if owner_user else None
    req_folder = normalize_folder_path(folder_path) if folder_path is not None else None

    route_conn = get_conn(db_path)
    try:
        ext_id, ext_ver, eff_cfg = route_extractor(
            route_conn,
            "report",
            space_id=req_space_id or "",
            industry=industry,
            folder_path=req_folder or "",
        text=clean_name + "\n" + "\n".join(
                str(s.get("heading") or "") + " " + str(s.get("text") or "")[:300]
                for s in (parsed.get("sections") or [])[:5]
            ),
            filename=p.name,
        )
    finally:
        route_conn.close()

    outline_pack, industry_pack, color_map, field_ranges = extractor_to_report_packs(
        eff_cfg, outline_pack, industry_pack
    )
    outline_map = map_sections_to_canonical(parsed["sections"], outline_pack)
    benchmarks, bm_candidates, bm_conflicts = extract_benchmarks_with_candidates(
        parsed, industry_pack, field_ranges=field_ranges
    )

    fhash = sha256_file(str(p))
    base_rid = report_id_override or ("rep-" + fhash[:10])

    # Disambiguate rid only if the same file is uploaded into a DIFFERENT space/owner
    rid = base_rid
    pre_conn = get_conn(db_path)
    try:
        pre_row = pre_conn.execute(
            "SELECT id, space_type, space_id, owner_user FROM history_reports WHERE id=?",
            (base_rid,),
        ).fetchone()
        if pre_row and not report_id_override and req_space_type is not None:
            ex_st = pre_row["space_type"] or "personal"
            ex_sid = pre_row["space_id"] or ""
            ex_own = pre_row["owner_user"] or "tianqi"
            tgt_sid = req_space_id or ""
            tgt_own = req_owner or ex_own
            same_bucket = (
                ex_st == req_space_type
                and ex_sid == tgt_sid
                and (req_space_type != "personal" or ex_own == tgt_own)
            )
            if not same_bucket:
                salt = f"{fhash}|{req_space_type}|{tgt_sid}|{tgt_own if req_space_type == 'personal' else ''}"
                rid = "rep-" + hashlib.md5(salt.encode("utf-8")).hexdigest()[:10]
    finally:
        pre_conn.close()

    lint_issues = lint_parsed_report(rid, parsed, industry_pack, db_path=db_path, benchmarks=benchmarks)
    quarantined_count = sum(1 for iss in lint_issues if iss.get("quarantined"))
    raw_citations = extract_report_citations(rid, parsed)
    citations = reconcile_report_citations(raw_citations, db_path=db_path)
    report_tables, report_facts = extract_report_tables_and_facts(rid, parsed, color_map=color_map)
    entity_map = extract_report_entities(clean_name, parsed, benchmarks, use_ai=use_ai)
    ref_chunks, forbidden_terms = build_reference_chunks(
        rid,
        clean_name,
        parsed,
        benchmarks,
        industry_pack,
        lint_issues=lint_issues,
        entity_map=entity_map,
        use_ai=False,
        outline_pack=outline_pack,
    )
    gray_blocks = extract_gray_reusable_blocks(
        parsed,
        outline_pack,
        clean_name,
        entity_map=entity_map,
        benchmarks=benchmarks,
    )
    now = utc_now()

    conn = get_conn(db_path)
    try:
        existing = conn.execute(
            "SELECT manual_locked, name, industry, region, project_nature, outline_type, benchmarks_json, space_type, space_id, owner_user, folder_path FROM history_reports WHERE id=?",
            (rid,),
        ).fetchone()
        is_locked = bool(existing and existing["manual_locked"] and not force_reingest)

        eff_space_type = req_space_type or ((existing["space_type"] if existing else None) or "personal")
        eff_space_id = req_space_id if req_space_id is not None else ((existing["space_id"] if existing else None) or "")
        eff_owner = req_owner or ((existing["owner_user"] if existing else None) or "tianqi")
        eff_folder = req_folder if req_folder is not None else ((existing["folder_path"] if existing else None) or "")
        if eff_space_type == "personal":
            eff_space_id = ""

        if is_locked:
            eff_name = existing["name"] or clean_name
            eff_industry = existing["industry"] or industry
            eff_region = existing["region"] or region
            eff_nature = existing["project_nature"] or parsed["project_nature"]
            eff_outline = existing["outline_type"] or parsed["outline_type"]
            eff_bm_json = existing["benchmarks_json"] or json.dumps(benchmarks, ensure_ascii=False)
            eff_locked = 1
        else:
            eff_name = clean_name
            eff_industry = industry
            eff_region = region
            eff_nature = parsed["project_nature"]
            eff_outline = parsed["outline_type"]
            eff_bm_json = json.dumps(benchmarks, ensure_ascii=False)
            eff_locked = 0

        with conn:
            if eff_folder:
                ensure_folder_chain(
                    conn,
                    "report",
                    eff_space_type,
                    eff_space_id,
                    eff_owner if eff_space_type == "personal" else "",
                    eff_folder,
                )
            conn.execute(
                """
                INSERT INTO history_reports (
                    id, name, file_path, file_sha256, report_date, industry, region,
                    project_nature, outline_type, total_chars, table_count, comment_count,
                    issue_count, archived, benchmarks_json, benchmarks_candidates_json,
                    benchmark_conflicts_json, outline_map_json, forbidden_terms_json,
                    entity_map_json, quarantined_count, manual_locked,
                    space_type, space_id, owner_user, folder_path,
                    extractor_id, extractor_version, ai_status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    file_path=excluded.file_path,
                    report_date=excluded.report_date,
                    industry=excluded.industry,
                    region=excluded.region,
                    project_nature=excluded.project_nature,
                    outline_type=excluded.outline_type,
                    total_chars=excluded.total_chars,
                    table_count=excluded.table_count,
                    comment_count=excluded.comment_count,
                    issue_count=excluded.issue_count,
                    benchmarks_json=excluded.benchmarks_json,
                    benchmarks_candidates_json=excluded.benchmarks_candidates_json,
                    benchmark_conflicts_json=excluded.benchmark_conflicts_json,
                    outline_map_json=excluded.outline_map_json,
                    forbidden_terms_json=excluded.forbidden_terms_json,
                    entity_map_json=excluded.entity_map_json,
                    quarantined_count=excluded.quarantined_count,
                    manual_locked=excluded.manual_locked,
                    space_type=excluded.space_type,
                    space_id=excluded.space_id,
                    owner_user=excluded.owner_user,
                    folder_path=excluded.folder_path,
                    extractor_id=excluded.extractor_id,
                    extractor_version=excluded.extractor_version,
                    ai_status=excluded.ai_status,
                    updated_at=excluded.updated_at
                """,
                (
                    rid,
                    eff_name,
                    str(p),
                    fhash,
                    parsed["report_date"],
                    eff_industry,
                    eff_region,
                    eff_nature,
                    eff_outline,
                    parsed["total_chars"],
                    parsed["table_count"],
                    parsed["comment_count"],
                    len(lint_issues),
                    eff_bm_json,
                    json.dumps(bm_candidates, ensure_ascii=False),
                    json.dumps(bm_conflicts, ensure_ascii=False),
                    json.dumps(outline_map, ensure_ascii=False),
                    json.dumps(forbidden_terms, ensure_ascii=False),
                    json.dumps(entity_map, ensure_ascii=False),
                    quarantined_count,
                    eff_locked,
                    eff_space_type,
                    eff_space_id,
                    eff_owner,
                    eff_folder,
                    ext_id,
                    ext_ver,
                    "pending" if use_ai else "skipped",
                    now,
                ),
            )
            conn.execute("DELETE FROM report_lint_issues WHERE report_id=?", (rid,))
            for iss in lint_issues:
                conn.execute(
                    """
                    INSERT INTO report_lint_issues
                    (id, report_id, issue_type, severity, location, snippet, fix_advice, quarantined,
                     check_category, left_label, left_value, right_label, right_value,
                     disposition_status, disposition_note, master_value, flagged_refs_json,
                     hit_count, hit_locations_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        iss["id"],
                        rid,
                        iss["issue_type"],
                        iss["severity"],
                        iss["location"],
                        iss["snippet"],
                        iss["fix_advice"],
                        iss["quarantined"],
                        iss.get("check_category") or "口径与归属",
                        iss.get("left_label") or "",
                        iss.get("left_value") or "",
                        iss.get("right_label") or "",
                        iss.get("right_value") or "",
                        iss.get("disposition_status") or "open",
                        iss.get("disposition_note") or "",
                        iss.get("master_value") or "",
                        json.dumps(iss.get("flagged_refs") or [], ensure_ascii=False),
                        int(iss.get("hit_count") or 1),
                        json.dumps(iss.get("hit_locations") or [], ensure_ascii=False),
                    ),
                )
            conn.execute("DELETE FROM report_citations WHERE report_id=?", (rid,))
            for cit in citations:
                conn.execute(
                    """
                    INSERT INTO report_citations
                    (id, report_id, canonical_section, sub_key, section_heading, discipline,
                     raw_title, raw_code, code_norm, raw_text, matched_standard_id,
                     match_status, superseded_by, note, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cit["id"],
                        rid,
                        cit.get("canonical_section") or "",
                        cit.get("sub_key") or "",
                        cit.get("section_heading") or "",
                        cit.get("discipline") or "综合",
                        cit.get("raw_title") or "",
                        cit.get("raw_code") or "",
                        cit.get("code_norm") or "",
                        cit.get("raw_text") or "",
                        cit.get("matched_standard_id") or "",
                        cit.get("match_status") or "missing_in_registry",
                        cit.get("superseded_by") or "",
                        cit.get("note") or "",
                        cit.get("updated_at") or now,
                    ),
                )
            conn.execute("DELETE FROM report_tables WHERE report_id=?", (rid,))
            for tbl in report_tables:
                conn.execute(
                    """
                    INSERT INTO report_tables
                    (id, report_id, table_index, canonical_section, section_heading, caption,
                     headers_json, rows_json, row_count, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tbl["id"],
                        rid,
                        int(tbl.get("table_index") or 0),
                        tbl.get("canonical_section") or "",
                        tbl.get("section_heading") or "",
                        tbl.get("caption") or "",
                        tbl.get("headers_json") or json.dumps(tbl.get("headers") or [], ensure_ascii=False),
                        tbl.get("rows_json") or json.dumps(tbl.get("rows") or [], ensure_ascii=False),
                        int(tbl.get("row_count") or 0),
                        tbl.get("updated_at") or now,
                    ),
                )
            conn.execute("DELETE FROM report_facts WHERE report_id=?", (rid,))
            for fct in report_facts:
                conn.execute(
                    """
                    INSERT INTO report_facts
                    (id, report_id, fact_kind, canonical_section, section_heading, location,
                     source_category, fact_role, highlight_color, fact_key, fact_value, unit, span_text,
                     comment_id, comment_author, comment_text, confirmed, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fct["id"],
                        rid,
                        fct.get("fact_kind") or "annotation",
                        fct.get("canonical_section") or "",
                        fct.get("section_heading") or "",
                        fct.get("location") or "",
                        fct.get("source_category") or "可复用段落",
                        fct.get("fact_role") or "data_source",
                        fct.get("highlight_color") or "",
                        fct.get("fact_key") or "",
                        fct.get("fact_value") or "",
                        fct.get("unit") or "",
                        fct.get("span_text") or "",
                        fct.get("comment_id") or "",
                        fct.get("comment_author") or "",
                        fct.get("comment_text") or "",
                        int(fct.get("confirmed") or 0),
                        fct.get("updated_at") or now,
                    ),
                )
            conn.execute("DELETE FROM reference_chunks WHERE report_id=?", (rid,))
            for ch in ref_chunks:
                conn.execute(
                    """
                    INSERT INTO reference_chunks
                    (id, report_id, canonical_section, sub_key, title, raw_excerpt, sanitized_text,
                     structure_json, dimensions_json, tables_json, forbidden_terms_json,
                     quarantined_notes_json, wording_patterns_json, refined, confirmed, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
                    """,
                    (
                        ch["id"],
                        rid,
                        ch["canonical_section"],
                        ch["sub_key"],
                        ch["title"],
                        ch["raw_excerpt"],
                        ch["sanitized_text"],
                        json.dumps(ch["structure"], ensure_ascii=False),
                        json.dumps(ch["dimensions"], ensure_ascii=False),
                        json.dumps(ch["tables"], ensure_ascii=False),
                        json.dumps(ch["forbidden_terms"], ensure_ascii=False),
                        json.dumps(ch.get("quarantined_notes", []), ensure_ascii=False),
                        json.dumps(ch.get("wording_patterns", []), ensure_ascii=False),
                        now,
                    ),
                )
            conn.execute("DELETE FROM reusable_blocks WHERE report_id=?", (rid,))
            for bi, blk in enumerate(gray_blocks):
                bid = f"{rid}-gray-{bi}"
                conn.execute(
                    """
                    INSERT INTO reusable_blocks
                    (id, report_id, canonical_section, title, template_text, slots_json, confirmed, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        bid,
                        rid,
                        blk["canonical_section"],
                        blk["title"],
                        blk["template_text"],
                        json.dumps(blk["slots"], ensure_ascii=False),
                        now,
                    ),
                )
    finally:
        conn.close()

    # Section 11.1: R01-R15 regex rules are disabled by default when KU/AI pipeline runs (`legacy_regex_rules=false`),
    # remaining available ONLY as explicit opt-in (`legacy_regex_rules=true`) or pure offline L1 benchmark/unittest mode.
    legacy_regex_enabled = bool((eff_cfg.get("verify") or {}).get("legacy_regex_rules", False)) if isinstance(eff_cfg, dict) else False
    if legacy_regex_enabled or (not use_ai and not will_run_ai):
        extracted_rules = extract_derivation_rules_from_report(rid, parsed, db_path=db_path, use_ai=use_ai)
    else:
        extracted_rules = []

    return {
        "report_id": rid,
        "name": eff_name,
        "region": eff_region,
        "industry": eff_industry,
        "outline_type": eff_outline,
        "total_chars": parsed["total_chars"],
        "issue_count": len(lint_issues),
        "quarantined_count": quarantined_count,
        "ref_chunk_count": len(ref_chunks),
        "gray_block_count": len(gray_blocks),
        "citation_count": len(citations),
        "table_count_extracted": len(report_tables),
        "fact_count": len(report_facts),
        "rule_count": len(extracted_rules),
        "extractor_id": ext_id,
        "extractor_version": ext_ver,
        "ai_status": "pending" if use_ai else "skipped",
        "benchmarks": json.loads(eff_bm_json) if is_locked else benchmarks,
    }


BENCHMARK_COLUMNS_BY_INDUSTRY: Dict[str, List[Dict[str, str]]] = {
    "教育设施": [
        {"key": "name", "label": "历史项目", "type": "text"},
        {"key": "region", "label": "地域", "type": "text"},
        {"key": "classes", "label": "班级", "type": "number"},
        {"key": "students", "label": "学生数", "type": "number"},
        {"key": "land_m2", "label": "用地(m²)", "type": "number"},
        {"key": "gfa_m2", "label": "总建面(m²)", "type": "number"},
        {"key": "above_m2", "label": "地上(m²)", "type": "number"},
        {"key": "below_m2", "label": "地下(m²)", "type": "number"},
        {"key": "far", "label": "容积率", "type": "number"},
        {"key": "investment_wan", "label": "总投资(万)", "type": "number"},
        {"key": "unit_cost_yuan_m2", "label": "单方(元/m²)", "type": "number"},
    ],
    "高校科研": [
        {"key": "name", "label": "历史项目", "type": "text"},
        {"key": "region", "label": "地域", "type": "text"},
        {"key": "land_m2", "label": "用地(m²)", "type": "number"},
        {"key": "gfa_m2", "label": "总建面(m²)", "type": "number"},
        {"key": "demolition_m2", "label": "拆除(m²)", "type": "number"},
        {"key": "research_m2", "label": "科研用房(m²)", "type": "number"},
        {"key": "power_kw", "label": "用电负荷(kW)", "type": "number"},
        {"key": "transformer_kva", "label": "变压器", "type": "text"},
        {"key": "far", "label": "容积率", "type": "number"},
        {"key": "investment_wan", "label": "总投资(万)", "type": "number"},
        {"key": "unit_cost_yuan_m2", "label": "单方(元/m²)", "type": "number"},
    ],
}

DEFAULT_BENCHMARK_COLUMNS: List[Dict[str, str]] = [
    {"key": "name", "label": "历史项目", "type": "text"},
    {"key": "region", "label": "地域", "type": "text"},
    {"key": "land_m2", "label": "用地(m²)", "type": "number"},
    {"key": "gfa_m2", "label": "总建面(m²)", "type": "number"},
    {"key": "above_m2", "label": "地上(m²)", "type": "number"},
    {"key": "below_m2", "label": "地下(m²)", "type": "number"},
    {"key": "far", "label": "容积率", "type": "number"},
    {"key": "investment_wan", "label": "总投资(万)", "type": "number"},
    {"key": "unit_cost_yuan_m2", "label": "单方(元/m²)", "type": "number"},
]


def _get_standard_detail(conn, sid: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM standards WHERE id = ?", (sid,)).fetchone()
    if not row:
        raise ValueError("标准未找到")
    params = [
        _format_param_row(p)
        for p in conn.execute("SELECT * FROM standard_params WHERE standard_id=? ORDER BY id ASC", (sid,)).fetchall()
    ]
    confirmed_cnt = sum(1 for p in params if p.get("confirmed"))
    pending_cnt = len(params) - confirmed_cnt
    ext_names = _extractor_name_map(conn)
    d = _format_standard_row(row, {"confirmed": confirmed_cnt, "pending": pending_cnt}, ext_names=ext_names)
    d["params"] = params
    ku_res = list_knowledge_units(conn, {"doc_kind": "standard", "doc_id": sid, "include_failed": True, "limit": 500})
    d["knowledge_units"] = ku_res["items"]
    d["ku_counts"] = {"total": ku_res["total"], "by_type": ku_res["by_type"], "by_verify": ku_res["by_verify"]}
    return d


def _get_report_detail(conn, rid: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM history_reports WHERE id=?", (rid,)).fetchone()
    if not row:
        raise ValueError("报告未找到")
    ext_names = _extractor_name_map(conn)
    d = dict(row)
    d["archived"] = bool(d.get("archived"))
    d["manual_locked"] = bool(d.get("manual_locked"))
    d["quarantined_count"] = int(d.get("quarantined_count") or 0)
    ext_id = d.get("extractor_id") or "rep-gov"
    d["extractor_id"] = ext_id
    d["extractor_name"] = ext_names.get(ext_id, "政府投资可研 · 通用")
    d["extractor_version"] = int(d.get("extractor_version") or 1)
    d["ai_status"] = d.get("ai_status") or "pending"
    d["ai_error"] = d.get("ai_error") or ""
    d["ai_model_used"] = d.get("ai_model_used") or ""
    d["ai_tokens_used"] = int(d.get("ai_tokens_used") or 0)
    d["ai_duration_ms"] = int(d.get("ai_duration_ms") or 0)
    d["benchmarks"] = _parse_json_field(d.pop("benchmarks_json", "{}"), {})
    d["candidates"] = _parse_json_field(d.pop("benchmarks_candidates_json", "{}"), {})
    conflicts = _parse_json_field(d.pop("benchmark_conflicts_json", "{}"), {})
    d["conflicts"] = conflicts
    d["has_conflicts"] = bool(conflicts)
    d["outline_map"] = _parse_json_field(d.pop("outline_map_json", "[]"), [])
    d["forbidden_terms"] = _parse_json_field(d.pop("forbidden_terms_json", "[]"), [])
    d["entity_map"] = _parse_json_field(d.pop("entity_map_json", "{}"), {})
    d["lint_issues"] = [
        _format_lint_issue_row(r)
        for r in conn.execute("SELECT * FROM report_lint_issues WHERE report_id=?", (rid,)).fetchall()
    ]
    chunks = [_format_chunk_row(c) for c in conn.execute("SELECT * FROM reference_chunks WHERE report_id=?", (rid,)).fetchall()]
    chunks.sort(key=lambda c: subkey_sort_tuple(c.get("sub_key", "")))
    d["reference_chunks"] = chunks
    blocks = []
    for b in conn.execute("SELECT * FROM reusable_blocks WHERE report_id=? ORDER BY id ASC", (rid,)).fetchall():
        fb = _format_block_row(b)
        risks = detect_block_risks(fb.get("template_text", ""), DEFAULT_DB_PATH)
        fb.update(risks)
        blocks.append(fb)
    d["reusable_blocks"] = blocks
    d["report_tables"] = [
        _format_table_row(t)
        for t in conn.execute("SELECT * FROM report_tables WHERE report_id=? ORDER BY table_index ASC, id ASC", (rid,)).fetchall()
    ]
    facts = [
        _format_fact_row(f)
        for f in conn.execute("SELECT * FROM report_facts WHERE report_id=? ORDER BY rowid ASC", (rid,)).fetchall()
    ]
    d["facts"] = facts
    d["comments"] = [f for f in facts if f.get("fact_kind") == "comment"]
    d["fact_counts"] = _summarize_facts(facts)
    citations = rows_to_dicts(conn.execute("SELECT * FROM report_citations WHERE report_id=? ORDER BY rowid ASC", (rid,)).fetchall())
    d["citations"] = citations
    d["citation_summary"] = _summarize_citations(citations)
    ku_res = list_knowledge_units(conn, {"doc_kind": "report", "doc_id": rid, "include_failed": True, "limit": 500})
    d["knowledge_units"] = ku_res["items"]
    d["ku_counts"] = {"total": ku_res["total"], "by_type": ku_res["by_type"], "by_verify": ku_res["by_verify"]}
    return d


def _sweep_incomplete_job_items(jid: str, reason: str = "处理未完成或文件无效") -> None:
    with JOBS_LOCK:
        job = JOBS.get(jid)
        if not job:
            return
        for item in job["files"]:
            if item["status"] not in ("done", "error"):
                item["status"] = "error"
                item["error"] = reason
                item["stage_label"] = reason
                item["progress"] = 100


def _post_ingest_ai_dispatch(
    kind: str,
    doc_ids: List[str],
    confirm_paid_ai: bool = False,
    db_path: str = DEFAULT_DB_PATH,
    jid: Optional[str] = None,
) -> Dict[str, Any]:
    clean_ids = [str(x).strip() for x in doc_ids if str(x or "").strip()]
    if not clean_ids:
        return {}
    table = "standards" if kind == "standard" else "history_reports"
    default_ext = "std-general" if kind == "standard" else "rep-gov"
    conn = get_conn(db_path)
    try:
        ph = ",".join("?" for _ in clean_ids)
        rows = conn.execute(f"SELECT id, extractor_id FROM {table} WHERE id IN ({ph})", clean_ids).fetchall()
        ext_ids = list(dict.fromkeys((r["extractor_id"] or default_ext) for r in rows)) or [default_ext]
        # Check paid gate across all target extractors
        any_auto = False
        requires_confirm = False
        paid_models: List[Dict[str, str]] = []
        seen_pm = set()
        for eid in ext_ids:
            try:
                eff_cfg = resolve_effective_extractor(conn, eid, use_draft=False)
            except Exception:
                eff_cfg = {}
            if (eff_cfg.get("ai") or {}).get("auto_refine", True):
                any_auto = True
            gate = check_paid_batch_gate(conn, eff_cfg, len(clean_ids), confirm_paid_ai=confirm_paid_ai)
            if gate.get("requires_confirm"):
                requires_confirm = True
                for pm in gate.get("paid_models") or []:
                    if pm["id"] not in seen_pm:
                        seen_pm.add(pm["id"])
                        paid_models.append(pm)

        now = utc_now()
        if not any_auto:
            with conn:
                conn.execute(f"UPDATE {table} SET ai_status='skipped', updated_at=? WHERE id IN ({ph})", [now, *clean_ids])
            return {"ai_status": "skipped"}

        if requires_confirm:
            with conn:
                conn.execute(f"UPDATE {table} SET ai_status='awaiting_confirm', updated_at=? WHERE id IN ({ph})", [now, *clean_ids])
            if jid:
                with JOBS_LOCK:
                    job = JOBS.get(jid)
                    if job:
                        job["requires_paid_ai_confirm"] = True
                        job["paid_models"] = paid_models
                        job["awaiting_doc_ids"] = clean_ids
                        job["doc_count"] = len(clean_ids)
                _persist_job_state(jid, db_path)
            return {
                "requires_paid_ai_confirm": True,
                "paid_models": paid_models,
                "doc_count": len(clean_ids),
                "awaiting_doc_ids": clean_ids,
                "ai_status": "awaiting_confirm",
            }
    finally:
        conn.close()

    enqueue_documents(kind, clean_ids, db_path=db_path)
    return {"ai_queued": len(clean_ids), "ai_status": "queued"}


def _assign_standard_extractors(
    doc_ids: List[str],
    db_path: str = DEFAULT_DB_PATH,
    space_id: str = "",
    explicit_extractor_id: str = "",
    explicit_folder_path: str = "",
) -> None:
    if not doc_ids:
        return
    conn = get_conn(db_path)
    try:
        ph = ",".join("?" for _ in doc_ids)
        rows = conn.execute(
            f"SELECT id, name, code, summary, folder_path, file_path FROM standards WHERE id IN ({ph})",
            doc_ids,
        ).fetchall()
        explicit_row = None
        if explicit_extractor_id:
            er = conn.execute(
                "SELECT id, published_version, status FROM extractors WHERE id=? AND kind='standard'",
                (explicit_extractor_id,),
            ).fetchone()
            if er and er["status"] == "active":
                explicit_row = er
        now = utc_now()
        with conn:
            for r in rows:
                cl_rows = conn.execute(
                    "SELECT param_val, excerpt FROM standard_params WHERE standard_id=? LIMIT 5",
                    (r["id"],),
                ).fetchall()
                cl_blob = " ".join(f"{cr['param_val'] or ''} {str(cr['excerpt'] or '')[:150]}" for cr in cl_rows)
                fname = Path(r["file_path"] or "").name
                txt_blob = f"{r['name'] or ''} {r['code'] or ''} {r['summary'] or ''} {fname} {cl_blob}"
                if explicit_row:
                    eid, ever = explicit_row["id"], int(explicit_row["published_version"])
                    eff_cfg = resolve_effective_extractor(conn, eid, use_draft=False)
                else:
                    eid, ever, eff_cfg = route_extractor(
                        conn,
                        "standard",
                        space_id=space_id,
                        folder_path=r["folder_path"] or "",
                        text=txt_blob,
                        filename=fname,
                        code=r["code"] or "",
                    )
                new_fp = ""
                if not explicit_folder_path:
                    role_rules = (eff_cfg.get("rules") or {}).get("role") or []
                    role_ctx = {
                        "doc_code": r["code"] or "",
                        "std_code": r["code"] or "",
                        "doc_title": r["name"] or "",
                        "std_name": r["name"] or "",
                        "rel_path": fname,
                        "text": txt_blob,
                    }
                    for rr in role_rules:
                        if not isinstance(rr, dict) or rr.get("enabled") is False:
                            continue
                        act = str((rr.get("then") or {}).get("action") or "")
                        tgt = normalize_folder_path((rr.get("then") or {}).get("target") or "")
                        if act in ("assign_folder", "归入文件夹") and tgt and eval_rule(rr, role_ctx):
                            new_fp = tgt
                            break
                if new_fp:
                    ensure_folder_chain(conn, "standard", "standard", "", "", new_fp)
                    conn.execute(
                        "UPDATE standards SET extractor_id=?, extractor_version=?, folder_path=?, updated_at=? WHERE id=?",
                        (eid, ever, new_fp, now, r["id"]),
                    )
                else:
                    conn.execute(
                        "UPDATE standards SET extractor_id=?, extractor_version=?, updated_at=? WHERE id=?",
                        (eid, ever, now, r["id"]),
                    )
    finally:
        conn.close()


def _run_standards_job(
    jid: str,
    raw_paths: List[str],
    xlsx_path: Optional[str],
    run_ai: bool,
    folder_path: str = "",
    owner_user: str = "",
    confirm_paid_ai: bool = False,
    space_id: str = "",
    explicit_extractor_id: str = "",
) -> None:
    try:
        def _cb(fp: str, status: str, stage_label: str, progress: int, extra: Dict[str, Any]):
            _update_job_file(jid, fp, status, stage_label, progress, extra, DEFAULT_DB_PATH)

        valid_doc_paths: List[str] = []
        xlsx_paths: List[str] = []
        for fp in raw_paths:
            p = Path(fp)
            suf = p.suffix.lower()
            if not p.exists() or not p.is_file():
                _update_job_file(jid, fp, "error", "文件不存在", 100, {"error": "文件不存在"}, DEFAULT_DB_PATH)
            elif suf == ".xlsx":
                xlsx_paths.append(fp)
            elif suf not in (".pdf", ".ofd", ".doc", ".docx"):
                msg = f"不支持的文件格式: {p.suffix or '未知'}"
                _update_job_file(jid, fp, "error", msg, 100, {"error": msg}, DEFAULT_DB_PATH)
            else:
                valid_doc_paths.append(fp)

        ingested_ids: List[str] = []
        if valid_doc_paths:
            res = ingest_standard_files(
                db_path=DEFAULT_DB_PATH,
                file_paths=valid_doc_paths,
                xlsx_path=xlsx_path,
                progress_cb=_cb,
                run_ai=False,
                folder_path=folder_path,
                owner_user=owner_user,
            )
            ingested_ids = [r["standard_id"] for r in (res.get("results") or []) if r.get("ok") and r.get("standard_id")]
            _assign_standard_extractors(
                ingested_ids,
                DEFAULT_DB_PATH,
                space_id=space_id,
                explicit_extractor_id=explicit_extractor_id,
                explicit_folder_path=folder_path,
            )
        elif xlsx_path and Path(xlsx_path).exists():
            import_standards_xlsx(xlsx_path, db_path=DEFAULT_DB_PATH)

        if ingested_ids:
            if run_ai:
                _post_ingest_ai_dispatch("standard", ingested_ids, confirm_paid_ai=confirm_paid_ai, db_path=DEFAULT_DB_PATH, jid=jid)
            else:
                conn_sk = get_conn(DEFAULT_DB_PATH)
                try:
                    with conn_sk:
                        ph = ",".join("?" for _ in ingested_ids)
                        conn_sk.execute(f"UPDATE standards SET ai_status='skipped' WHERE id IN ({ph})", ingested_ids)
                finally:
                    conn_sk.close()

        for xfp in xlsx_paths:
            if xlsx_path and xfp == xlsx_path:
                _update_job_file(jid, xfp, "done", "已完成 Excel 台账导入与目录归类", 100, {}, DEFAULT_DB_PATH)
            else:
                _update_job_file(jid, xfp, "error", "仅支持单次对账一个 Excel 台账", 100, {"error": "多余的 Excel 台账未处理"}, DEFAULT_DB_PATH)

        _sweep_incomplete_job_items(jid, "文件未能完成解析")
        _finalize_job(jid, db_path=DEFAULT_DB_PATH)
    except Exception as e:
        traceback.print_exc()
        _sweep_incomplete_job_items(jid, f"任务异常: {e}")
        _finalize_job(jid, status_override="failed", db_path=DEFAULT_DB_PATH)


def _run_reports_job(
    jid: str,
    file_paths: List[str],
    use_ai: bool,
    space_type: Optional[str] = None,
    space_id: Optional[str] = None,
    owner_user: Optional[str] = None,
    folder_path: Optional[str] = None,
    confirm_paid_ai: bool = False,
) -> None:
    try:
        ingested_ids: List[str] = []
        for fp in file_paths:
            p = Path(fp)
            if not p.exists() or not p.is_file():
                _update_job_file(jid, fp, "error", "文件不存在", 100, {"error": "文件不存在"}, DEFAULT_DB_PATH)
                continue
            if p.suffix.lower() != ".docx":
                msg = f"不支持的报告格式: {p.suffix or '未知'}"
                _update_job_file(jid, fp, "error", msg, 100, {"error": msg}, DEFAULT_DB_PATH)
                continue
            _update_job_file(jid, fp, "parsing", "正在解析文档与映射 304 章节", 25, {}, DEFAULT_DB_PATH)
            try:
                _update_job_file(jid, fp, "ai_extracting", "正在执行脱敏、排雷与指标提纯", 65, {}, DEFAULT_DB_PATH)
                res = ingest_single_report(
                    fp,
                    DEFAULT_DB_PATH,
                    force_reingest=True,
                    use_ai=False,
                    space_type=space_type,
                    space_id=space_id,
                    owner_user=owner_user,
                    folder_path=folder_path,
                    will_run_ai=bool(use_ai),
                )
                rid = res.get("report_id", "")
                if rid:
                    ingested_ids.append(rid)
                _update_job_file(
                    jid,
                    fp,
                    "done",
                    f"完成：{res.get('ref_chunk_count', 0)} 个切片，隔离 {res.get('quarantined_count', 0)} 项",
                    100,
                    {"report_id": rid},
                    DEFAULT_DB_PATH,
                )
            except Exception as e:
                traceback.print_exc()
                _update_job_file(jid, fp, "error", f"入库失败: {e}", 100, {"error": str(e)}, DEFAULT_DB_PATH)
        if use_ai and ingested_ids:
            _post_ingest_ai_dispatch("report", ingested_ids, confirm_paid_ai=confirm_paid_ai, db_path=DEFAULT_DB_PATH, jid=jid)
        _sweep_incomplete_job_items(jid, "报告未能完成解析")
        _finalize_job(jid, db_path=DEFAULT_DB_PATH)
    except Exception as e:
        traceback.print_exc()
        _sweep_incomplete_job_items(jid, f"任务异常: {e}")
        _finalize_job(jid, status_override="failed", db_path=DEFAULT_DB_PATH)


def handle_api(path: str, body: Dict[str, Any]) -> Dict[str, Any]:
    init_db(DEFAULT_DB_PATH)
    conn = get_conn(DEFAULT_DB_PATH)
    actor = body.get("_actor") if isinstance(body.get("_actor"), dict) else None
    try:
        if path == "/health":
            std_cnt = conn.execute("SELECT COUNT(*) FROM standards").fetchone()[0]
            rep_cnt = conn.execute("SELECT COUNT(*) FROM history_reports").fetchone()[0]
            return {"ok": True, "standards": std_cnt, "reports": rep_cnt}

        if path == "/v1/archive/folders/list":
            kind = str(body.get("kind") or "standard").strip()
            space_type = str(body.get("space_type") or ("standard" if kind == "standard" else "personal")).strip()
            space_id = str(body.get("space_id") or "").strip()
            owner_filter = str(body.get("owner_user") or "").strip()
            if kind == "standard":
                f_rows = conn.execute(
                    "SELECT * FROM asset_folders WHERE kind='standard' ORDER BY sort_order ASC, folder_path ASC"
                ).fetchall()
                std_rows = conn.execute("SELECT id, folder_path, category, sub_category, name, industry FROM standards").fetchall()
                doc_paths = []
                for sr in std_rows:
                    fp = normalize_folder_path(sr["folder_path"] or "")
                    if not fp:
                        fp = infer_standard_folder_path(
                            category=sr["category"] or "",
                            sub_category=sr["sub_category"] or "",
                            name=sr["name"] or "",
                            industry=sr["industry"] or "",
                        )
                    doc_paths.append(fp)
                items = []
                for fr in f_rows:
                    fd = dict(fr)
                    fp = fd["folder_path"]
                    fd["is_system"] = bool(fd.get("is_system"))
                    fd["direct_count"] = sum(1 for dp in doc_paths if dp == fp)
                    fd["recursive_count"] = sum(1 for dp in doc_paths if dp == fp or dp.startswith(fp + "/"))
                    items.append(fd)
                return {"items": items, "total_docs": len(doc_paths)}

            # Report folders (personal / department / project)
            sql = "SELECT * FROM asset_folders WHERE kind='report' AND space_type=?"
            params: List[Any] = [space_type]
            if space_type == "personal":
                if actor and not actor.get("is_admin"):
                    sql += " AND owner_user=?"
                    params.append(str(actor.get("username") or ""))
                elif owner_filter:
                    sql += " AND owner_user=?"
                    params.append(owner_filter)
            else:
                if space_id:
                    sql += " AND space_id=?"
                    params.append(space_id)
                elif actor and not actor.get("is_admin"):
                    allowed = actor.get("department_ids" if space_type == "department" else "project_ids") or []
                    if not allowed:
                        return {"items": [], "total_docs": 0}
                    ph = ",".join("?" for _ in allowed)
                    sql += f" AND space_id IN ({ph})"
                    params.extend(allowed)
            sql += " ORDER BY sort_order ASC, folder_path ASC"
            f_rows = conn.execute(sql, params).fetchall()

            rep_rows = conn.execute("SELECT id, space_type, space_id, owner_user, folder_path FROM history_reports WHERE space_type=?", (space_type,)).fetchall()
            vis_reps = [r for r in rep_rows if _report_visible_to_actor(r, actor)]
            if space_type == "personal" and owner_filter:
                vis_reps = [r for r in vis_reps if (r["owner_user"] or "") == owner_filter]
            elif space_type != "personal" and space_id:
                vis_reps = [r for r in vis_reps if (r["space_id"] or "") == space_id]

            items = []
            for fr in f_rows:
                fd = dict(fr)
                fp = fd["folder_path"]
                f_sid = fd["space_id"]
                f_own = fd["owner_user"]
                matched = [
                    r for r in vis_reps
                    if (space_type == "personal" and (r["owner_user"] or "") == f_own)
                    or (space_type != "personal" and (r["space_id"] or "") == f_sid)
                ]
                fd["is_system"] = bool(fd.get("is_system"))
                fd["direct_count"] = sum(1 for r in matched if normalize_folder_path(r["folder_path"] or "") == fp)
                fd["recursive_count"] = sum(
                    1 for r in matched
                    if normalize_folder_path(r["folder_path"] or "") == fp
                    or normalize_folder_path(r["folder_path"] or "").startswith(fp + "/")
                )
                items.append(fd)
            return {"items": items, "total_docs": len(vis_reps)}

        if path == "/v1/archive/folders/create":
            kind = str(body.get("kind") or "standard").strip()
            space_type = str(body.get("space_type") or ("standard" if kind == "standard" else "personal")).strip()
            space_id = str(body.get("space_id") or "").strip()
            parent_path = normalize_folder_path(body.get("parent_path") or "")
            name = str(body.get("name") or "").strip().replace("/", "_").replace("\\", "_")
            if not name or name in (".", ".."):
                raise ValueError("文件夹名称不能为空")
            owner_user = str(body.get("owner_user") or (actor.get("username") if actor else "tianqi") or "tianqi").strip()
            if space_type != "personal":
                owner_user = ""
            elif actor and not actor.get("is_admin"):
                owner_user = str(actor.get("username") or "")
            full_path = f"{parent_path}/{name}" if parent_path else name
            with conn:
                norm = ensure_folder_chain(conn, kind, space_type, space_id, owner_user, full_path, is_system=0)
            fid = make_folder_id(kind, space_type, space_id, owner_user, norm)
            row = conn.execute("SELECT * FROM asset_folders WHERE id=?", (fid,)).fetchone()
            return {"ok": True, "folder": dict(row) if row else {"id": fid, "folder_path": norm, "name": name}}

        if path == "/v1/archive/folders/delete":
            fid = str(body.get("id") or "").strip()
            row = conn.execute("SELECT * FROM asset_folders WHERE id=?", (fid,)).fetchone()
            if not row:
                raise ValueError("文件夹不存在")
            if int(row["is_system"] or 0) == 1:
                raise ValueError("系统预置标准目录不支持删除")
            kind = row["kind"]
            st = row["space_type"]
            sid = row["space_id"]
            own = row["owner_user"]
            fp = row["folder_path"]
            parent = row["parent_path"] or ""
            if kind == "report" and actor and not actor.get("is_admin"):
                if st == "personal" and own != actor.get("username"):
                    raise PermissionError("无权删除他人文件夹")
                if st == "department" and sid not in set(actor.get("department_ids") or []):
                    raise PermissionError("无权删除该部门文件夹")
                if st == "project" and sid not in set(actor.get("project_ids") or []):
                    raise PermissionError("无权删除该项目文件夹")
            with conn:
                if kind == "standard":
                    conn.execute(
                        "UPDATE standards SET folder_path=? WHERE folder_path=? OR folder_path LIKE ?",
                        (parent or "01编制通用基础", fp, fp + "/%"),
                    )
                else:
                    if st == "personal":
                        conn.execute(
                            "UPDATE history_reports SET folder_path=? WHERE space_type='personal' AND owner_user=? AND (folder_path=? OR folder_path LIKE ?)",
                            (parent, own, fp, fp + "/%"),
                        )
                    else:
                        conn.execute(
                            "UPDATE history_reports SET folder_path=? WHERE space_type=? AND space_id=? AND (folder_path=? OR folder_path LIKE ?)",
                            (parent, st, sid, fp, fp + "/%"),
                        )
                conn.execute(
                    "DELETE FROM asset_folders WHERE kind=? AND space_type=? AND space_id=? AND owner_user=? AND (folder_path=? OR folder_path LIKE ?)",
                    (kind, st, sid, own, fp, fp + "/%"),
                )
            return {"ok": True, "deleted_id": fid}

        if path == "/v1/archive/standards/move":
            sid = str(body.get("id") or "").strip()
            target_fp = normalize_folder_path(body.get("folder_path") or "")
            if not sid or not target_fp:
                raise ValueError("缺少标准 ID 或目标目录")
            row = conn.execute("SELECT id FROM standards WHERE id=?", (sid,)).fetchone()
            if not row:
                raise ValueError("标准未找到")
            with conn:
                ensure_folder_chain(conn, "standard", "standard", "", "", target_fp)
                conn.execute("UPDATE standards SET folder_path=?, updated_at=? WHERE id=?", (target_fp, utc_now(), sid))
            return {"ok": True, "id": sid, "folder_path": target_fp}

        if path == "/v1/archive/reports/move":
            rid = str(body.get("id") or "").strip()
            row = _assert_report_access(conn, rid, actor)
            target_st = str(body.get("space_type") or row["space_type"] or "personal").strip()
            if target_st not in ("personal", "department", "project"):
                raise ValueError("无效的目标空间类型")
            target_sid = "" if target_st == "personal" else str(body.get("space_id") or "").strip()
            target_fp = normalize_folder_path(body.get("folder_path") or "")
            target_own = str(body.get("owner_user") or row["owner_user"] or (actor.get("username") if actor else "tianqi") or "tianqi").strip()
            if target_st == "personal" and actor and not actor.get("is_admin"):
                target_own = str(actor.get("username") or "")
            with conn:
                if target_fp:
                    ensure_folder_chain(
                        conn, "report", target_st, target_sid, target_own if target_st == "personal" else "", target_fp
                    )
                conn.execute(
                    "UPDATE history_reports SET space_type=?, space_id=?, owner_user=?, folder_path=?, updated_at=? WHERE id=?",
                    (target_st, target_sid, target_own, target_fp, utc_now(), rid),
                )
            return {"ok": True, "id": rid, "space_type": target_st, "space_id": target_sid, "folder_path": target_fp}

        if path == "/v1/archive/standards/import-xlsx":
            xlsx_path = str(body.get("xlsx_path") or body.get("path") or "").strip()
            if not xlsx_path:
                raise ValueError("缺少 xlsx_path")
            return import_standards_xlsx(xlsx_path, DEFAULT_DB_PATH)

        if path == "/v1/archive/standards/reconcile":
            sdir = body.get("dir") or str(WORKSPACE_ROOT / "standards")
            xlsx = body.get("xlsx")
            run_ai = bool(body.get("run_ai", True))
            res = reconcile_standards_directory(sdir, xlsx, DEFAULT_DB_PATH, run_ai=run_ai)
            existing_reps = conn.execute("SELECT file_path, manual_locked FROM history_reports").fetchall()
            if existing_reps and (res.get("repealed_count", 0) > 0 or res.get("partial_count", 0) > 0):
                for er in existing_reps:
                    if er["file_path"] and Path(er["file_path"]).exists():
                        try:
                            ingest_single_report(er["file_path"], DEFAULT_DB_PATH, force_reingest=False, use_ai=False)
                        except Exception:
                            pass
            return res

        if path == "/v1/archive/standards/ingest-files":
            raw_paths = [str(fp) for fp in (body.get("file_paths") or []) if fp]
            if not raw_paths:
                raise ValueError("file_paths 不能为空")
            xlsx_path = body.get("xlsx_path")
            if not xlsx_path:
                xlsxs = [p for p in raw_paths if p.lower().endswith(".xlsx")]
                if xlsxs:
                    xlsx_path = xlsxs[0]
            doc_paths = [p for p in raw_paths if not p.lower().endswith(".xlsx")]
            run_ai = bool(body.get("run_ai", True))
            confirm_paid_ai = bool(body.get("confirm_paid_ai", False))
            is_async = bool(body.get("async", False))
            folder_path = normalize_folder_path(body.get("folder_path") or "")
            space_id = str(body.get("space_id") or "").strip()
            explicit_extractor_id = str(body.get("extractor_id") or "").strip()
            owner_user = str((actor.get("username") if actor else "") or body.get("owner_user") or "").strip()

            if is_async:
                jid = _create_ingest_job("standards_batch", raw_paths, "standard", DEFAULT_DB_PATH)
                t = threading.Thread(
                    target=_run_standards_job,
                    args=(jid, raw_paths, xlsx_path, run_ai, folder_path, owner_user, confirm_paid_ai, space_id, explicit_extractor_id),
                    daemon=True,
                )
                t.start()
                return {"ok": True, "job_id": jid, "status": "running", "total_files": len(raw_paths)}

            res = ingest_standard_files(
                db_path=DEFAULT_DB_PATH,
                file_paths=doc_paths,
                xlsx_path=xlsx_path,
                run_ai=False,
                folder_path=folder_path,
                owner_user=owner_user,
            )
            results_list = res.get("results") or []
            if doc_paths and results_list and all(r.get("rejected_report") for r in results_list):
                raise ValueError(results_list[0].get("error") or "检测到可行性研究报告文档（非标准规范）")
            ingested_ids = [r["standard_id"] for r in results_list if r.get("ok") and r.get("standard_id")]
            _assign_standard_extractors(
                ingested_ids,
                DEFAULT_DB_PATH,
                space_id=space_id,
                explicit_extractor_id=explicit_extractor_id,
                explicit_folder_path=folder_path,
            )
            if ingested_ids:
                if run_ai:
                    dispatch = _post_ingest_ai_dispatch(
                        "standard", ingested_ids, confirm_paid_ai=confirm_paid_ai, db_path=DEFAULT_DB_PATH
                    )
                    res.update(dispatch)
                    if dispatch.get("ai_status"):
                        for r in results_list:
                            if r.get("ok") and r.get("standard_id"):
                                r["ai_status"] = dispatch["ai_status"]
                else:
                    with conn:
                        ph = ",".join("?" for _ in ingested_ids)
                        conn.execute(f"UPDATE standards SET ai_status='skipped' WHERE id IN ({ph})", ingested_ids)
                    res["ai_status"] = "skipped"
            return res

        if path == "/v1/archive/standards/list":
            q = (body.get("q") or "").strip().lower()
            status = body.get("status") or "all"
            role_filter = (body.get("standard_role") or "").strip()
            stage_filter = (body.get("school_stage") or "").strip()
            disc_filter = (body.get("discipline") or "").strip()
            reg_lvl_filter = (body.get("region_level") or "").strip()
            confirm_status = (body.get("confirm_status") or "all").strip().lower()
            folder_filter = normalize_folder_path(body.get("folder_path") or "")
            direct_only = bool(body.get("direct_only", False))

            param_cnt_rows = conn.execute(
                """
                SELECT standard_id,
                       SUM(CASE WHEN confirmed = 1 THEN 1 ELSE 0 END) AS confirmed_cnt,
                       SUM(CASE WHEN confirmed = 0 THEN 1 ELSE 0 END) AS pending_cnt
                FROM standard_params
                GROUP BY standard_id
                """
            ).fetchall()
            param_counts_map = {
                r["standard_id"]: {
                    "confirmed": int(r["confirmed_cnt"] or 0),
                    "pending": int(r["pending_cnt"] or 0),
                }
                for r in param_cnt_rows
            }

            ext_names = _extractor_name_map(conn)
            rows = conn.execute("SELECT * FROM standards ORDER BY seq ASC, name ASC").fetchall()
            out = []
            counts = {"all": 0, "active": 0, "partial": 0, "repealed": 0, "unlinked": 0}
            for r in rows:
                d = _format_standard_row(r, param_counts_map.get(r["id"], {"confirmed": 0, "pending": 0}), ext_names=ext_names)
                counts["all"] += 1
                if not d["file_linked"]:
                    counts["unlinked"] += 1
                if d["status"] in counts:
                    counts[d["status"]] += 1
                if folder_filter:
                    dfp = d.get("folder_path") or ""
                    if direct_only:
                        if dfp != folder_filter:
                            continue
                    else:
                        if dfp != folder_filter and not dfp.startswith(folder_filter + "/"):
                            continue
                if status == "unlinked" and d["file_linked"]:
                    continue
                elif status not in ("all", "unlinked") and d["status"] != status:
                    continue
                if role_filter and role_filter != "all" and d.get("standard_role") != role_filter:
                    continue
                if stage_filter and stage_filter != "all" and d.get("school_stage") != stage_filter:
                    continue
                if disc_filter and disc_filter != "all" and d.get("discipline") != disc_filter:
                    continue
                if reg_lvl_filter and reg_lvl_filter != "all" and d.get("region_level") != reg_lvl_filter:
                    continue
                if confirm_status == "confirmed" and d["confirmed_param_count"] <= 0:
                    continue
                if confirm_status == "pending" and d["pending_param_count"] <= 0:
                    continue
                if q:
                    haystack = " ".join(
                        [
                            d.get("name") or "",
                            d.get("code") or "",
                            d.get("code_norm") or "",
                            d.get("category") or "",
                            d.get("industry") or "",
                            d.get("issuer") or "",
                            d.get("summary") or "",
                            d.get("supersedes") or "",
                            d.get("superseded_by") or "",
                            d.get("standard_role") or "",
                            d.get("school_stage") or "",
                            d.get("discipline") or "",
                            d.get("version_group") or "",
                            d.get("folder_path") or "",
                        ]
                    ).lower()
                    if q not in haystack:
                        continue
                out.append(d)
            orphans = rows_to_dicts(conn.execute("SELECT * FROM orphan_files ORDER BY rel_path ASC").fetchall())
            return {"counts": counts, "items": out, "orphans": orphans}

        if path == "/v1/archive/standards/detail":
            return _get_standard_detail(conn, body.get("id", ""))

        if path == "/v1/archive/standards/update":
            sid = body.get("id")
            if not sid:
                raise ValueError("缺少标准 id")
            row = conn.execute("SELECT * FROM standards WHERE id=?", (sid,)).fetchone()
            if not row:
                raise ValueError("标准未找到")

            updates: Dict[str, Any] = {}
            simple_fields = (
                "name",
                "issuer",
                "publish_date",
                "effective_date",
                "status",
                "superseded_by",
                "supersedes",
                "recommended_wording",
                "region",
                "industry",
                "investment_type",
                "category",
                "sub_category",
                "summary",
                "raw_note",
                "standard_role",
                "school_stage",
                "discipline",
                "region_level",
                "version_group",
            )
            for f in simple_fields:
                if f in body and body[f] is not None:
                    val = str(body[f]).strip()
                    if f == "status" and val not in ("active", "partial", "repealed"):
                        raise ValueError("无效状态")
                    if f == "standard_role" and val and val not in VALID_STANDARD_ROLES:
                        raise ValueError(f"无效 standard_role: {val}")
                    if f == "region_level" and val and val not in VALID_REGION_LEVELS:
                        raise ValueError(f"无效 region_level: {val}")
                    updates[f] = val

            if "code" in body and body["code"] is not None:
                c_clean = clean_extracted_code(str(body["code"])) or str(body["code"]).strip() or "—"
                updates["code"] = c_clean
                updates["code_norm"] = normalize_code(c_clean)
                updates["code_aliases_json"] = json.dumps(build_code_aliases(c_clean), ensure_ascii=False)

            if "applicable_chapters" in body and body["applicable_chapters"] is not None:
                chaps = body["applicable_chapters"]
                if isinstance(chaps, str):
                    chaps = [x.strip() for x in re.split(r"[,，、\s]+", chaps) if x.strip()]
                updates["applicable_chapters_json"] = json.dumps(list(chaps), ensure_ascii=False)

            updates["manual_locked"] = 1
            updates["updated_at"] = utc_now()

            set_sql = ", ".join(f"{k}=?" for k in updates.keys())
            with conn:
                conn.execute(f"UPDATE standards SET {set_sql} WHERE id=?", (*updates.values(), sid))
            return {"ok": True, "standard": _get_standard_detail(conn, sid)}

        if path == "/v1/archive/standards/params/upsert":
            sid = body.get("standard_id")
            if not sid:
                raise ValueError("缺少 standard_id")
            std_row = conn.execute("SELECT id FROM standards WHERE id=?", (sid,)).fetchone()
            if not std_row:
                raise ValueError("标准未找到")

            pid = body.get("id") or body.get("param_id")
            now = utc_now()
            existing = conn.execute("SELECT * FROM standard_params WHERE id=?", (pid,)).fetchone() if pid else None
            if not pid:
                pid = f"{sid}-m-{uuid.uuid4().hex[:8]}"

            param_key = str(body.get("param_key") if body.get("param_key") is not None else (existing["param_key"] if existing else "")).strip()
            param_val = str(body.get("param_val") if body.get("param_val") is not None else (existing["param_val"] if existing else "")).strip()
            if not param_key or not param_val:
                raise ValueError("param_key 和 param_val 不能为空")

            param_type = str(body.get("param_type") or (existing["param_type"] if existing else "numeric_limit")).strip()
            if param_type not in ("mandatory_clause", "numeric_limit", "process_rule", "repeal_notice", "scope_boundary"):
                param_type = "numeric_limit"

            numeric_limit = str(body.get("numeric_limit") if body.get("numeric_limit") is not None else (existing["numeric_limit"] if existing else "")).strip()
            unit = str(body.get("unit") if body.get("unit") is not None else (existing["unit"] if existing else "")).strip()
            clause_ref = str(body.get("clause_ref") if body.get("clause_ref") is not None else (existing["clause_ref"] if existing else "")).strip()
            applicable_stage = str(body.get("applicable_stage") if body.get("applicable_stage") is not None else (existing["applicable_stage"] if existing else "")).strip()
            effective_status = str(body.get("effective_status") or (existing["effective_status"] if existing else "active")).strip()
            if effective_status not in ("active", "partial", "repealed"):
                effective_status = "active"
            excerpt = str(body.get("excerpt") if body.get("excerpt") is not None else (existing["excerpt"] if existing else "")).strip()
            source_page = int(body.get("source_page") if body.get("source_page") is not None else (existing["source_page"] if existing else 0))

            if "applicable_chapters" in body and body["applicable_chapters"] is not None:
                chaps = body["applicable_chapters"]
                if isinstance(chaps, str):
                    chaps = [x.strip() for x in re.split(r"[,，、\s]+", chaps) if x.strip()]
                chaps_json = json.dumps(list(chaps), ensure_ascii=False)
            elif existing:
                chaps_json = existing["applicable_chapters_json"] or "[]"
            else:
                chaps_json = "[]"

            if "confirmed" in body and body["confirmed"] is not None:
                confirmed = 1 if body["confirmed"] else 0
            elif existing:
                confirmed = int(existing["confirmed"])
            else:
                confirmed = 1

            source_tier = existing["source_tier"] if existing else "manual"

            with conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO standard_params (
                        id, standard_id, param_key, param_type, param_val,
                        numeric_limit, unit, clause_ref, applicable_chapters_json,
                        applicable_stage, effective_status, excerpt, source_page,
                        confirmed, source_tier, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        sid,
                        param_key,
                        param_type,
                        param_val,
                        numeric_limit,
                        unit,
                        clause_ref,
                        chaps_json,
                        applicable_stage,
                        effective_status,
                        excerpt,
                        source_page,
                        confirmed,
                        source_tier,
                        now,
                    ),
                )
            p_row = conn.execute("SELECT * FROM standard_params WHERE id=?", (pid,)).fetchone()
            return {"ok": True, "param": _format_param_row(p_row)}

        if path == "/v1/archive/standards/params/delete":
            pid = body.get("param_id") or body.get("id")
            if not pid:
                raise ValueError("缺少 param_id")
            with conn:
                conn.execute("DELETE FROM standard_params WHERE id=?", (pid,))
            return {"ok": True, "param_id": pid}

        if path == "/v1/archive/standards/params/search":
            return search_standard_params(
                db_path=DEFAULT_DB_PATH,
                q=str(body.get("q") or ""),
                status=str(body.get("status") or "all"),
                chapter=str(body.get("chapter") or body.get("canonical_section") or ""),
                industry=str(body.get("industry") or ""),
                region=str(body.get("region") or ""),
                param_type=str(body.get("param_type") or ""),
                standard_role=str(body.get("standard_role") or ""),
                school_stage=str(body.get("school_stage") or ""),
                discipline=str(body.get("discipline") or ""),
                region_level=str(body.get("region_level") or ""),
                only_confirmed=bool(body.get("only_confirmed", True)),
            )

        if path == "/v1/archive/standards/confirm-param":
            pid = body.get("param_id") or body.get("id")
            if not pid:
                raise ValueError("缺少 param_id")
            val = 1 if body.get("confirmed", True) else 0
            with conn:
                conn.execute("UPDATE standard_params SET confirmed=?, updated_at=? WHERE id=?", (val, utc_now(), pid))
            return {"ok": True, "param_id": pid, "confirmed": bool(val)}

        if path == "/v1/archive/standards/confirm-params-batch":
            sid = body.get("standard_id")
            if not sid:
                raise ValueError("缺少 standard_id")
            std_row = conn.execute("SELECT id FROM standards WHERE id=?", (sid,)).fetchone()
            if not std_row:
                raise ValueError("标准未找到")
            val = 1 if body.get("confirmed", True) else 0
            now = utc_now()
            param_ids = body.get("param_ids")
            with conn:
                if param_ids is None:
                    cur = conn.execute(
                        "UPDATE standard_params SET confirmed=?, updated_at=? WHERE standard_id=?",
                        (val, now, sid),
                    )
                    updated = cur.rowcount
                elif isinstance(param_ids, list) and param_ids:
                    placeholders = ", ".join("?" for _ in param_ids)
                    cur = conn.execute(
                        f"UPDATE standard_params SET confirmed=?, updated_at=? WHERE standard_id=? AND id IN ({placeholders})",
                        (val, now, sid, *[str(x) for x in param_ids]),
                    )
                    updated = cur.rowcount
                else:
                    updated = 0
            return {"ok": True, "standard_id": sid, "confirmed": bool(val), "updated": int(updated)}

        if path == "/v1/archive/standards/delete":
            sid = body.get("id", "")
            row = conn.execute("SELECT file_path FROM standards WHERE id=?", (sid,)).fetchone()
            if not row:
                raise ValueError("标准未找到")
            fpath = row["file_path"] or ""
            with conn:
                conn.execute("DELETE FROM standard_params WHERE standard_id=?", (sid,))
                conn.execute("DELETE FROM knowledge_units WHERE doc_kind='standard' AND doc_id=?", (sid,))
                conn.execute("DELETE FROM doc_irs WHERE doc_kind='standard' AND doc_id=?", (sid,))
                conn.execute("DELETE FROM derivation_rules WHERE source_report_id=?", (f"std:{sid}",))
                conn.execute("DELETE FROM ai_refine_jobs WHERE doc_kind='standard' AND doc_id=?", (sid,))
                conn.execute("DELETE FROM standards WHERE id=?", (sid,))
            if fpath:
                other = conn.execute("SELECT COUNT(*) FROM standards WHERE file_path=?", (fpath,)).fetchone()[0]
                rp = Path(fpath).resolve()
                std_root = (WORKSPACE_ROOT / "standards").resolve()
                if other == 0 and _is_relative_to(rp, std_root) and rp.exists():
                    try:
                        rp.unlink()
                    except Exception:
                        pass
            return {"ok": True, "id": sid}

        if path == "/v1/archive/standards/update-status":
            sid = body.get("id")
            st = body.get("status")
            if st not in ("active", "partial", "repealed"):
                raise ValueError("无效状态")
            with conn:
                conn.execute("UPDATE standards SET status=?, manual_locked=1, updated_at=? WHERE id=?", (st, utc_now(), sid))
            return {"ok": True}

        if path == "/v1/archive/standards/refine":
            return refine_standard_params_with_ai(body.get("id", ""), DEFAULT_DB_PATH)

        if path == "/v1/archive/reports/ingest":
            fpath = body.get("file_path")
            use_ai = bool(body.get("use_ai", True))
            confirm_paid_ai = bool(body.get("confirm_paid_ai", False))
            sp_type = body.get("space_type")
            sp_id = body.get("space_id")
            own_u = (actor.get("username") if actor else None) or body.get("owner_user")
            fld_p = body.get("folder_path")
            if fpath:
                res = ingest_single_report(
                    fpath, DEFAULT_DB_PATH, force_reingest=True, use_ai=False,
                    space_type=sp_type, space_id=sp_id, owner_user=own_u, folder_path=fld_p,
                    will_run_ai=use_ai,
                )
                if use_ai and res.get("report_id"):
                    disp = _post_ingest_ai_dispatch("report", [res["report_id"]], confirm_paid_ai=confirm_paid_ai, db_path=DEFAULT_DB_PATH)
                    res.update(disp)
                elif res.get("report_id"):
                    res["ai_status"] = "skipped"
                return res
            rdir = Path(body.get("dir") or str(WORKSPACE_ROOT / "uploads"))
            results = []
            for fp in sorted(rdir.glob("*.docx")):
                if fp.name.startswith("~$"):
                    continue
                results.append(
                    ingest_single_report(
                        str(fp), DEFAULT_DB_PATH, force_reingest=True, use_ai=False,
                        space_type=sp_type, space_id=sp_id, owner_user=own_u, folder_path=fld_p,
                        will_run_ai=use_ai,
                    )
                )
            rep_ids = [r["report_id"] for r in results if r.get("report_id")]
            disp = _post_ingest_ai_dispatch("report", rep_ids, confirm_paid_ai=confirm_paid_ai, db_path=DEFAULT_DB_PATH) if (use_ai and rep_ids) else ({"ai_status": "skipped"} if rep_ids else {})
            if disp.get("ai_status"):
                for r in results:
                    if r.get("report_id"):
                        r["ai_status"] = disp["ai_status"]
            return {"ingested": len(results), "reports": results, **disp}

        if path == "/v1/archive/reports/ingest-files":
            file_paths = [str(fp) for fp in (body.get("file_paths") or []) if fp]
            if not file_paths:
                raise ValueError("file_paths 不能为空")
            use_ai = bool(body.get("use_ai", True))
            confirm_paid_ai = bool(body.get("confirm_paid_ai", False))
            is_async = bool(body.get("async", False))
            sp_type = body.get("space_type") or "personal"
            sp_id = body.get("space_id") or ""
            own_u = (actor.get("username") if actor else None) or body.get("owner_user") or "tianqi"
            fld_p = body.get("folder_path") if body.get("folder_path") is not None else ""
            if is_async:
                jid = _create_ingest_job("reports_batch", file_paths, "report", DEFAULT_DB_PATH)
                t = threading.Thread(
                    target=_run_reports_job,
                    args=(jid, file_paths, use_ai, sp_type, sp_id, own_u, fld_p, confirm_paid_ai),
                    daemon=True,
                )
                t.start()
                return {"ok": True, "job_id": jid, "status": "running", "total_files": len(file_paths)}

            results = []
            for fp in file_paths:
                results.append(
                    ingest_single_report(
                        fp, DEFAULT_DB_PATH, force_reingest=True, use_ai=False,
                        space_type=sp_type, space_id=sp_id, owner_user=own_u, folder_path=fld_p,
                        will_run_ai=use_ai,
                    )
                )
            rep_ids = [r["report_id"] for r in results if r.get("report_id")]
            disp = _post_ingest_ai_dispatch("report", rep_ids, confirm_paid_ai=confirm_paid_ai, db_path=DEFAULT_DB_PATH) if (use_ai and rep_ids) else ({"ai_status": "skipped"} if rep_ids else {})
            if disp.get("ai_status"):
                for r in results:
                    if r.get("report_id"):
                        r["ai_status"] = disp["ai_status"]
            return {"ok": True, "total": len(results), "results": results, **disp}

        if path == "/v1/archive/reports/reingest":
            rid = body.get("id")
            if not rid:
                raise ValueError("缺少报告 id")
            row = _assert_report_access(conn, rid, actor)
            fpath = row["file_path"]
            if not fpath or not Path(fpath).exists():
                raise FileNotFoundError(f"原始报告文件不存在: {fpath}")
            use_ai = bool(body.get("use_ai", True))
            res = ingest_single_report(
                fpath,
                DEFAULT_DB_PATH,
                force_reingest=True,
                use_ai=False,
                space_type=row["space_type"],
                space_id=row["space_id"],
                owner_user=row["owner_user"],
                folder_path=row["folder_path"],
                report_id_override=rid,
                will_run_ai=use_ai,
            )
            if use_ai:
                disp = _post_ingest_ai_dispatch("report", [rid], confirm_paid_ai=True, db_path=DEFAULT_DB_PATH)
                res.update(disp)
            else:
                res["ai_status"] = "skipped"
            return {"ok": True, **res}

        if path == "/v1/archive/reports/list":
            q = (body.get("q") or "").strip().lower()
            sp_filter = str(body.get("space_type") or "").strip()
            sid_filter = str(body.get("space_id") or "").strip()
            own_filter = str(body.get("owner_user") or "").strip()
            fld_filter = normalize_folder_path(body.get("folder_path") or "") if body.get("folder_path") is not None else None
            direct_only = bool(body.get("direct_only", False))

            ext_names = _extractor_name_map(conn)
            rows = conn.execute("SELECT * FROM history_reports ORDER BY report_date DESC, name ASC").fetchall()
            items = []
            space_counts = {"all": 0, "personal": 0, "department": 0, "project": 0}
            for r in rows:
                if not _report_visible_to_actor(r, actor):
                    continue
                d = dict(r)
                st = d.get("space_type") or "personal"
                space_counts["all"] += 1
                if st in space_counts:
                    space_counts[st] += 1
                if sp_filter and sp_filter != "all" and st != sp_filter:
                    continue
                if sid_filter and (d.get("space_id") or "") != sid_filter:
                    continue
                if own_filter and (d.get("owner_user") or "") != own_filter:
                    continue
                if fld_filter is not None and (direct_only or fld_filter):
                    rfp = normalize_folder_path(d.get("folder_path") or "")
                    if direct_only:
                        if rfp != fld_filter:
                            continue
                    elif fld_filter:
                        if rfp != fld_filter and not rfp.startswith(fld_filter + "/"):
                            continue
                if q and not (
                    q in (d["name"] or "").lower()
                    or q in (d["outline_type"] or "").lower()
                    or q in (d["region"] or "").lower()
                    or q in (d["industry"] or "").lower()
                    or q in (d.get("owner_user") or "").lower()
                    or q in (d.get("folder_path") or "").lower()
                ):
                    continue
                d["space_type"] = st
                d["space_id"] = d.get("space_id") or ""
                d["owner_user"] = d.get("owner_user") or "tianqi"
                d["folder_path"] = normalize_folder_path(d.get("folder_path") or "")
                d["archived"] = bool(d.get("archived"))
                d["manual_locked"] = bool(d.get("manual_locked"))
                d["quarantined_count"] = int(d.get("quarantined_count") or 0)
                d["benchmarks"] = _parse_json_field(d.pop("benchmarks_json", "{}"), {})
                d["has_conflicts"] = bool(_parse_json_field(d.pop("benchmark_conflicts_json", "{}"), {}))
                d.pop("benchmarks_candidates_json", None)
                d["entity_map"] = _parse_json_field(d.pop("entity_map_json", "{}"), {})
                d.pop("outline_map_json", None)
                d.pop("forbidden_terms_json", None)
                ext_id = d.get("extractor_id") or "rep-gov"
                d["extractor_id"] = ext_id
                d["extractor_name"] = ext_names.get(ext_id, "政府投资可研 · 通用")
                d["extractor_version"] = int(d.get("extractor_version") or 1)
                d["ai_status"] = d.get("ai_status") or "pending"
                d["ai_error"] = d.get("ai_error") or ""
                d["ai_model_used"] = d.get("ai_model_used") or ""
                d["ai_tokens_used"] = int(d.get("ai_tokens_used") or 0)
                d["ai_duration_ms"] = int(d.get("ai_duration_ms") or 0)
                items.append(d)
            return {"items": items, "space_counts": space_counts}

        if path == "/v1/archive/reports/detail":
            rid = body.get("id", "")
            _assert_report_access(conn, rid, actor)
            return _get_report_detail(conn, rid)

        if path == "/v1/archive/reports/update":
            rid = body.get("id")
            if not rid:
                raise ValueError("缺少报告 id")
            row = _assert_report_access(conn, rid, actor)

            updates: Dict[str, Any] = {}
            for f in ("name", "region", "industry", "project_nature", "outline_type"):
                if f in body and body[f] is not None:
                    updates[f] = str(body[f]).strip()
            if "benchmarks" in body and body["benchmarks"] is not None:
                if not isinstance(body["benchmarks"], dict):
                    raise ValueError("benchmarks 必须为对象")
                updates["benchmarks_json"] = json.dumps(body["benchmarks"], ensure_ascii=False)
            updates["manual_locked"] = 1
            updates["updated_at"] = utc_now()

            set_sql = ", ".join(f"{k}=?" for k in updates.keys())
            with conn:
                conn.execute(f"UPDATE history_reports SET {set_sql} WHERE id=?", (*updates.values(), rid))
            return {"ok": True, "report": _get_report_detail(conn, rid)}

        if path == "/v1/archive/reports/update-chunk":
            cid = body.get("id") or body.get("chunk_id")
            if not cid:
                raise ValueError("缺少切片 id")
            row = conn.execute("SELECT * FROM reference_chunks WHERE id=?", (cid,)).fetchone()
            if not row:
                raise ValueError("参考切片未找到")

            updates: Dict[str, Any] = {}
            if "title" in body and body["title"] is not None:
                updates["title"] = str(body["title"]).strip()
            if "sanitized_text" in body and body["sanitized_text"] is not None:
                updates["sanitized_text"] = str(body["sanitized_text"])
            for jf, col in (
                ("structure", "structure_json"),
                ("dimensions", "dimensions_json"),
                ("tables", "tables_json"),
                ("wording_patterns", "wording_patterns_json"),
            ):
                if jf in body and body[jf] is not None:
                    val = body[jf]
                    if isinstance(val, str):
                        val = [x.strip() for x in val.splitlines() if x.strip()]
                    updates[col] = json.dumps(list(val), ensure_ascii=False)
            if "confirmed" in body and body["confirmed"] is not None:
                updates["confirmed"] = 1 if body["confirmed"] else 0
            updates["updated_at"] = utc_now()

            set_sql = ", ".join(f"{k}=?" for k in updates.keys())
            with conn:
                conn.execute(f"UPDATE reference_chunks SET {set_sql} WHERE id=?", (*updates.values(), cid))
            c_row = conn.execute("SELECT * FROM reference_chunks WHERE id=?", (cid,)).fetchone()
            return {"ok": True, "chunk": _format_chunk_row(c_row)}

        if path == "/v1/archive/reports/confirm-chunk":
            cid = body.get("chunk_id") or body.get("id")
            if not cid:
                raise ValueError("缺少切片 id")
            row = conn.execute("SELECT * FROM reference_chunks WHERE id=?", (cid,)).fetchone()
            if not row:
                raise ValueError("参考切片未找到")
            val = 1 if body.get("confirmed", True) else 0
            with conn:
                conn.execute("UPDATE reference_chunks SET confirmed=?, updated_at=? WHERE id=?", (val, utc_now(), cid))
            c_row = conn.execute("SELECT * FROM reference_chunks WHERE id=?", (cid,)).fetchone()
            return {"ok": True, "chunk_id": cid, "confirmed": bool(val), "chunk": _format_chunk_row(c_row)}

        if path == "/v1/archive/reports/confirm-chunks-batch":
            rid = body.get("report_id")
            if not rid:
                raise ValueError("缺少 report_id")
            rep_row = conn.execute("SELECT id FROM history_reports WHERE id=?", (rid,)).fetchone()
            if not rep_row:
                raise ValueError("历史报告未找到")
            val = 1 if body.get("confirmed", True) else 0
            now = utc_now()
            chunk_ids = body.get("chunk_ids")
            with conn:
                if chunk_ids is None:
                    cur = conn.execute(
                        "UPDATE reference_chunks SET confirmed=?, updated_at=? WHERE report_id=?",
                        (val, now, rid),
                    )
                    updated = cur.rowcount
                elif isinstance(chunk_ids, list) and chunk_ids:
                    placeholders = ", ".join("?" for _ in chunk_ids)
                    cur = conn.execute(
                        f"UPDATE reference_chunks SET confirmed=?, updated_at=? WHERE report_id=? AND id IN ({placeholders})",
                        (val, now, rid, *[str(x) for x in chunk_ids]),
                    )
                    updated = cur.rowcount
                else:
                    updated = 0
            return {"ok": True, "report_id": rid, "confirmed": bool(val), "updated": int(updated)}

        if path == "/v1/archive/reports/update-block":
            bid = body.get("id") or body.get("block_id")
            if not bid:
                raise ValueError("缺少可复用段落 id")
            row = conn.execute("SELECT * FROM reusable_blocks WHERE id=?", (bid,)).fetchone()
            if not row:
                raise ValueError("可复用段落未找到")

            updates: Dict[str, Any] = {}
            if "title" in body and body["title"] is not None:
                updates["title"] = str(body["title"]).strip()
            if "template_text" in body and body["template_text"] is not None:
                updates["template_text"] = str(body["template_text"])
            if "slots" in body and body["slots"] is not None:
                val = body["slots"]
                if isinstance(val, str):
                    val = [x.strip() for x in re.split(r"[,，、\s]+", val) if x.strip()]
                updates["slots_json"] = json.dumps(list(val), ensure_ascii=False)
            if "confirmed" in body and body["confirmed"] is not None:
                updates["confirmed"] = 1 if body["confirmed"] else 0
            updates["updated_at"] = utc_now()

            set_sql = ", ".join(f"{k}=?" for k in updates.keys())
            with conn:
                conn.execute(f"UPDATE reusable_blocks SET {set_sql} WHERE id=?", (*updates.values(), bid))
            b_row = conn.execute("SELECT * FROM reusable_blocks WHERE id=?", (bid,)).fetchone()
            return {"ok": True, "block": _format_block_row(b_row)}

        if path == "/v1/archive/reports/confirm-block":
            bid = body.get("block_id") or body.get("id")
            if not bid:
                raise ValueError("缺少可复用段落 id")
            row = conn.execute("SELECT * FROM reusable_blocks WHERE id=?", (bid,)).fetchone()
            if not row:
                raise ValueError("可复用段落未找到")
            val = 1 if body.get("confirmed", True) else 0
            with conn:
                conn.execute("UPDATE reusable_blocks SET confirmed=?, updated_at=? WHERE id=?", (val, utc_now(), bid))
            b_row = conn.execute("SELECT * FROM reusable_blocks WHERE id=?", (bid,)).fetchone()
            return {"ok": True, "block_id": bid, "confirmed": bool(val), "block": _format_block_row(b_row)}

        if path == "/v1/archive/reports/delete":
            rid = body.get("id", "")
            row = _assert_report_access(conn, rid, actor)
            fpath = row["file_path"] or ""
            with conn:
                conn.execute("DELETE FROM report_lint_issues WHERE report_id=?", (rid,))
                conn.execute("DELETE FROM report_citations WHERE report_id=?", (rid,))
                conn.execute("DELETE FROM report_tables WHERE report_id=?", (rid,))
                conn.execute("DELETE FROM report_facts WHERE report_id=?", (rid,))
                conn.execute("DELETE FROM reference_chunks WHERE report_id=?", (rid,))
                conn.execute("DELETE FROM reusable_blocks WHERE report_id=?", (rid,))
                conn.execute("DELETE FROM derivation_rules WHERE source_report_id=?", (rid,))
                conn.execute("DELETE FROM knowledge_units WHERE doc_kind='report' AND doc_id=?", (rid,))
                conn.execute("DELETE FROM doc_irs WHERE doc_kind='report' AND doc_id=?", (rid,))
                conn.execute("DELETE FROM ai_refine_jobs WHERE doc_kind='report' AND doc_id=?", (rid,))
                conn.execute("DELETE FROM history_reports WHERE id=?", (rid,))
            if fpath:
                rp = Path(fpath).resolve()
                up_root = (WORKSPACE_ROOT / "uploads").resolve()
                if _is_relative_to(rp, up_root) and rp.exists():
                    try:
                        rp.unlink()
                    except Exception:
                        pass
            return {"ok": True, "id": rid}

        if path == "/v1/archive/reports/confirm":
            rid = body.get("id")
            if not rid:
                raise ValueError("缺少报告 id")
            _assert_report_access(conn, rid, actor)
            archived = 1 if body.get("archived", True) else 0
            confirm_chunks = body.get("confirm_chunks") is True
            now = utc_now()
            with conn:
                conn.execute("UPDATE history_reports SET archived=?, updated_at=? WHERE id=?", (archived, now, rid))
                if confirm_chunks:
                    conn.execute("UPDATE reference_chunks SET confirmed=?, updated_at=? WHERE report_id=?", (archived, now, rid))
            return {"ok": True, "id": rid, "archived": bool(archived), "confirm_chunks": confirm_chunks}

        if path == "/v1/archive/reports/lint-action":
            iss_id = body.get("issue_id") or body.get("id")
            if not iss_id:
                raise ValueError("缺少 issue_id")
            rid = body.get("report_id") or ""
            if rid:
                iss_row = conn.execute(
                    "SELECT * FROM report_lint_issues WHERE id=? AND report_id=?",
                    (iss_id, rid),
                ).fetchone()
            else:
                iss_row = conn.execute("SELECT * FROM report_lint_issues WHERE id=?", (iss_id,)).fetchone()
            if not iss_row:
                raise ValueError("排雷问题未找到")
            rid = iss_row["report_id"]

            action = str(body.get("action") or "").strip()
            note_provided = "note" in body and body["note"] is not None
            note_val = str(body.get("note") or "").strip() if note_provided else (iss_row["disposition_note"] or "")
            master_provided = "master_value" in body and body["master_value"] is not None
            master_val = str(body.get("master_value") or "").strip() if master_provided else (iss_row["master_value"] or "")

            if action == "confirm_master":
                disp_status = "confirmed_master"
                quarantined_val = 0
            elif action == "resolve":
                disp_status = "resolved"
                quarantined_val = 0
            elif action == "mark_false_positive":
                disp_status = "false_positive"
                quarantined_val = 0
            elif action == "restore":
                disp_status = "open"
                quarantined_val = 1
                if not master_provided:
                    master_val = ""
            else:
                raise ValueError(f"无效处置动作: {action}")

            now = utc_now()
            with conn:
                conn.execute(
                    """
                    UPDATE report_lint_issues
                    SET disposition_status=?, master_value=?, disposition_note=?, quarantined=?
                    WHERE id=? AND report_id=?
                    """,
                    (disp_status, master_val, note_val, quarantined_val, iss_id, rid),
                )
                q_cnt = conn.execute(
                    "SELECT COUNT(*) FROM report_lint_issues WHERE report_id=? AND quarantined=1",
                    (rid,),
                ).fetchone()[0]
                conn.execute(
                    "UPDATE history_reports SET quarantined_count=?, updated_at=? WHERE id=?",
                    (int(q_cnt), now, rid),
                )
            updated_iss = conn.execute("SELECT * FROM report_lint_issues WHERE id=?", (iss_id,)).fetchone()
            return {
                "ok": True,
                "report_id": rid,
                "issue": _format_lint_issue_row(updated_iss),
                "quarantined_count": int(q_cnt),
            }

        if path == "/v1/archive/reports/citations":
            rid = body.get("report_id") or body.get("id")
            if not rid:
                raise ValueError("缺少 report_id")
            disc = str(body.get("discipline") or "").strip()
            mst = str(body.get("match_status") or "").strip()
            all_cits = rows_to_dicts(
                conn.execute("SELECT * FROM report_citations WHERE report_id=? ORDER BY rowid ASC", (rid,)).fetchall()
            )
            filtered = []
            for c in all_cits:
                if disc and disc != "all" and c.get("discipline") != disc:
                    continue
                if mst and mst != "all" and c.get("match_status") != mst:
                    continue
                filtered.append(c)
            return {
                "report_id": rid,
                "items": filtered,
                "summary": _summarize_citations(all_cits),
            }

        if path == "/v1/archive/reports/reconcile-citations":
            rid = body.get("report_id") or body.get("id")
            if not rid:
                raise ValueError("缺少 report_id")
            rep_row = conn.execute("SELECT id FROM history_reports WHERE id=?", (rid,)).fetchone()
            if not rep_row:
                raise ValueError("历史报告未找到")
            existing_cits = rows_to_dicts(
                conn.execute("SELECT * FROM report_citations WHERE report_id=? ORDER BY rowid ASC", (rid,)).fetchall()
            )
            reconciled = reconcile_report_citations(existing_cits, db_path=DEFAULT_DB_PATH)
            now = utc_now()
            with conn:
                for c in reconciled:
                    conn.execute(
                        """
                        UPDATE report_citations
                        SET matched_standard_id=?, match_status=?, superseded_by=?, note=?, code_norm=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            c.get("matched_standard_id") or "",
                            c.get("match_status") or "missing_in_registry",
                            c.get("superseded_by") or "",
                            c.get("note") or "",
                            c.get("code_norm") or "",
                            now,
                            c["id"],
                        ),
                    )
            return {
                "ok": True,
                "report_id": rid,
                "items": reconciled,
                "summary": _summarize_citations(reconciled),
            }

        if path == "/v1/archive/reports/facts":
            rid = body.get("report_id") or body.get("id")
            if not rid:
                raise ValueError("缺少 report_id")
            src_cat = str(body.get("source_category") or "").strip()
            hl_col = str(body.get("highlight_color") or "").strip()
            fkind = str(body.get("fact_kind") or "").strip()
            all_facts = [
                _format_fact_row(f)
                for f in conn.execute("SELECT * FROM report_facts WHERE report_id=? ORDER BY rowid ASC", (rid,)).fetchall()
            ]
            filtered = []
            for f in all_facts:
                if src_cat and src_cat != "all" and f.get("source_category") != src_cat:
                    continue
                if hl_col and hl_col != "all" and f.get("highlight_color") != hl_col:
                    continue
                if fkind and fkind != "all" and f.get("fact_kind") != fkind:
                    continue
                filtered.append(f)
            return {
                "report_id": rid,
                "items": filtered,
                "counts": _summarize_facts(all_facts),
            }

        if path == "/v1/archive/reports/update-fact":
            fid = body.get("id") or body.get("fact_id")
            if not fid:
                raise ValueError("缺少事实标注 id")
            row = conn.execute("SELECT * FROM report_facts WHERE id=?", (fid,)).fetchone()
            if not row:
                raise ValueError("事实标注未找到")
            updates: Dict[str, Any] = {}
            if "source_category" in body and body["source_category"] is not None:
                sc = str(body["source_category"]).strip()
                if sc not in VALID_FACT_SOURCE_CATEGORIES:
                    raise ValueError(f"无效来源分类: {sc}")
                updates["source_category"] = sc
            if "confirmed" in body and body["confirmed"] is not None:
                updates["confirmed"] = 1 if body["confirmed"] else 0
            updates["updated_at"] = utc_now()
            set_sql = ", ".join(f"{k}=?" for k in updates.keys())
            with conn:
                conn.execute(f"UPDATE report_facts SET {set_sql} WHERE id=?", (*updates.values(), fid))
            f_row = conn.execute("SELECT * FROM report_facts WHERE id=?", (fid,)).fetchone()
            return {"ok": True, "fact": _format_fact_row(f_row)}

        if path == "/v1/archive/reports/refine-chunk":
            return refine_reference_chunk_with_ai(body.get("chunk_id", ""), DEFAULT_DB_PATH)

        if path == "/v1/archive/rules/list":
            rep_id = str(body.get("report_id") or "")
            src_kind = str(body.get("source_kind") or "")
            all_rules = list_rules(db_path=DEFAULT_DB_PATH, report_id=rep_id, source_kind=src_kind)
            vis_ids = _get_visible_report_ids(conn, actor)
            if vis_ids is not None:
                all_rules = [
                    x for x in all_rules
                    if not x.get("source_report_id")
                    or str(x.get("source_report_id") or "").startswith("std:")
                    or x.get("source_report_id") in vis_ids
                ]
            counts = {"all": len(all_rules), "pending": 0, "approved": 0, "rejected": 0}
            for r in all_rules:
                st = r.get("expert_status") or "pending"
                if st in counts:
                    counts[st] += 1
            items = list_rules(
                chapter=str(body.get("chapter") or ""),
                discipline=str(body.get("discipline") or ""),
                expert_status=str(body.get("expert_status") or ""),
                q=str(body.get("q") or ""),
                only_approved=bool(body.get("only_approved", False)),
                report_id=rep_id,
                source_kind=src_kind,
                db_path=DEFAULT_DB_PATH,
            )
            if vis_ids is not None:
                items = [
                    x for x in items
                    if not x.get("source_report_id")
                    or str(x.get("source_report_id") or "").startswith("std:")
                    or x.get("source_report_id") in vis_ids
                ]
            return {"items": items, "total": len(items), "counts": counts}

        if path == "/v1/archive/rules/detail":
            key = str(body.get("id") or body.get("rule_code") or "").strip()
            rep_id = str(body.get("report_id") or "")
            rule = get_rule_detail(key, db_path=DEFAULT_DB_PATH, report_id=rep_id)
            if not rule:
                raise ValueError("规则未找到")
            return {"ok": True, "rule": rule, **rule}

        if path == "/v1/archive/rules/review":
            key = str(body.get("id") or body.get("rule_code") or "").strip()
            rep_id = str(body.get("report_id") or "")
            updated = review_rule(
                key,
                action=str(body.get("action") or ""),
                reviewer=str(body.get("reviewer") or ""),
                review_comment=str(body.get("review_comment") or "") if body.get("review_comment") is not None else "",
                db_path=DEFAULT_DB_PATH,
                report_id=rep_id,
            )
            return {"ok": True, "rule": updated}

        if path == "/v1/archive/rules/update":
            key = str(body.get("id") or body.get("rule_code") or "").strip()
            rep_id = str(body.get("report_id") or "")
            updated = update_rule(
                key,
                formula_expr=body.get("formula_expr"),
                condition_expr=body.get("condition_expr"),
                inputs=body.get("inputs"),
                basis_clause=body.get("basis_clause"),
                name=body.get("name"),
                basis_standard_id=body.get("basis_standard_id"),
                db_path=DEFAULT_DB_PATH,
                report_id=rep_id,
            )
            return {"ok": True, "rule": updated}

        if path == "/v1/archive/rules/extract":
            rid = str(body.get("report_id") or body.get("id") or "").strip()
            if not rid:
                raise ValueError("缺少 report_id")
            row = _assert_report_access(conn, rid, actor)
            fpath = row["file_path"] or ""
            if not fpath or not Path(fpath).exists():
                raise FileNotFoundError(f"原始报告文件不存在: {fpath}")
            use_ai = bool(body.get("use_ai", True))
            outline_pack = load_yaml("outline-gov304.yaml")
            parsed = parse_docx_structure(fpath)
            map_sections_to_canonical(parsed["sections"], outline_pack)
            rules = extract_derivation_rules_from_report(rid, parsed, db_path=DEFAULT_DB_PATH, use_ai=use_ai)
            return {"ok": True, "report_id": rid, "count": len(rules), "items": rules}

        if path == "/v1/archive/reference/search":
            res = two_stage_search_reference(
                query=body.get("query", ""),
                canonical_section=body.get("canonical_section", ""),
                top_k=int(body.get("top_k", 3)),
                only_archived=bool(body.get("only_archived", False)),
                only_confirmed=bool(body.get("only_confirmed", True)),
                db_path=DEFAULT_DB_PATH,
            )
            vis_ids = _get_visible_report_ids(conn, actor)
            items = res.get("results", [])
            if vis_ids is not None:
                items = [x for x in items if x.get("report_id") in vis_ids]
            return {**res, "results": items, "items": items}

        if path == "/v1/archive/benchmarks/list":
            only_archived = bool(body.get("only_archived", True))
            sql = (
                "SELECT id, name, report_date, project_nature, industry, region, archived, "
                "space_type, space_id, owner_user, folder_path, "
                "benchmarks_json, benchmarks_candidates_json, benchmark_conflicts_json "
                "FROM history_reports "
            )
            if only_archived:
                sql += "WHERE archived = 1 "
            sql += "ORDER BY report_date DESC, name ASC"
            rows = conn.execute(sql).fetchall()
            items = []
            by_industry: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                if not _report_visible_to_actor(r, actor):
                    continue
                b = _parse_json_field(r["benchmarks_json"], {})
                cands = _parse_json_field(r["benchmarks_candidates_json"], {})
                confs = _parse_json_field(r["benchmark_conflicts_json"], {})
                ind = r["industry"] or "通用房建"
                item = {
                    "id": r["id"],
                    "name": r["name"],
                    "report_date": r["report_date"],
                    "project_nature": r["project_nature"],
                    "industry": ind,
                    "region": r["region"],
                    "archived": bool(r["archived"]),
                    "candidates": cands,
                    "conflicts": confs,
                    "has_conflicts": bool(confs),
                    **b,
                }
                items.append(item)
                by_industry.setdefault(ind, []).append(item)

            groups = []
            for ind, grp_items in by_industry.items():
                cols = BENCHMARK_COLUMNS_BY_INDUSTRY.get(ind, DEFAULT_BENCHMARK_COLUMNS)
                groups.append(
                    {
                        "industry": ind,
                        "columns": cols,
                        "items": grp_items,
                    }
                )
            return {"items": items, "groups": groups, "only_archived": only_archived}

        if path == "/v1/archive/preview":
            fpath = body.get("file_path", "")
            rp = Path(fpath).resolve()
            if not _is_relative_to(rp, WORKSPACE_ROOT.resolve()):
                raise ValueError("仅允许预览归档工作区内文件")
            return extract_file_preview(str(rp))

        if path == "/v1/archive/preview-pdf":
            kind = str(body.get("kind") or "").strip()
            doc_id = str(body.get("id") or body.get("report_id") or "").strip()
            fpath = str(body.get("file_path") or "").strip()
            fsha = ""
            if doc_id:
                if kind == "standard":
                    row = conn.execute("SELECT file_path, file_sha256 FROM standards WHERE id=?", (doc_id,)).fetchone()
                    if not row:
                        raise ValueError("标准未找到")
                    fpath = row["file_path"] or ""
                    fsha = row["file_sha256"] or ""
                else:
                    row = _assert_report_access(conn, doc_id, actor)
                    fpath = row["file_path"] or ""
                    fsha = row["file_sha256"] or ""
            if not fpath:
                raise ValueError("缺少有效的原件文件路径")
            rp = Path(fpath).resolve()
            if not _is_relative_to(rp, WORKSPACE_ROOT.resolve()):
                raise PermissionError("仅允许预览归档工作区内文件")
            return convert_to_preview_pdf(
                str(rp),
                workspace_root=WORKSPACE_ROOT.resolve(),
                file_sha256=fsha,
                timeout=int(body.get("timeout") or 180),
            )

        if path == "/v1/archive/ai-queue/confirm":
            kind = str(body.get("kind") or body.get("doc_kind") or "report").strip()
            doc_ids = body.get("doc_ids") or ([body["doc_id"]] if body.get("doc_id") else [])
            return control_ai_queue(
                conn, "confirm", kind, doc_ids, job_id=str(body.get("job_id") or ""),
                db_path=DEFAULT_DB_PATH, actor=actor, access_checker=_assert_report_access,
            )

        if path == "/v1/archive/ai-queue/retry":
            kind = str(body.get("kind") or body.get("doc_kind") or "report").strip()
            doc_ids = body.get("doc_ids") or ([body["doc_id"]] if body.get("doc_id") else [])
            return control_ai_queue(
                conn, "retry", kind, doc_ids, job_id=str(body.get("job_id") or ""),
                db_path=DEFAULT_DB_PATH, actor=actor, access_checker=_assert_report_access,
            )

        if path == "/v1/archive/ai-queue/skip":
            kind = str(body.get("kind") or body.get("doc_kind") or "report").strip()
            doc_ids = body.get("doc_ids") or ([body["doc_id"]] if body.get("doc_id") else [])
            return control_ai_queue(
                conn, "skip", kind, doc_ids, job_id=str(body.get("job_id") or ""),
                db_path=DEFAULT_DB_PATH, actor=actor, access_checker=_assert_report_access,
            )

        # ---- Admin-only Model Registry endpoints (/v1/models/*) ----
        if path == "/v1/models/list":
            _require_admin(actor)
            return list_models(conn, enabled_only=bool(body.get("enabled_only", False)))

        if path == "/v1/models/save":
            _require_admin(actor)
            return save_model(conn, body)

        if path == "/v1/models/toggle":
            _require_admin(actor)
            is_en = body["is_enabled"] if "is_enabled" in body and body["is_enabled"] is not None else None
            return toggle_model(conn, str(body.get("id") or ""), is_enabled=is_en)

        if path == "/v1/models/set-default":
            _require_admin(actor)
            return set_default_model(conn, str(body.get("id") or ""))

        if path == "/v1/models/test":
            _require_admin(actor)
            return test_model_connectivity(conn, str(body.get("id") or ""))

        if path == "/v1/models/delete":
            _require_admin(actor)
            return delete_model(conn, str(body.get("id") or ""))

        # ---- Admin-only Extractor Config endpoints (/v1/extractors/*) ----
        if path == "/v1/extractors/list":
            _require_admin(actor)
            return list_extractors(
                conn,
                kind=str(body.get("kind") or "all"),
                q=str(body.get("q") or ""),
                include_disabled=bool(body.get("include_disabled", True)),
            )

        if path == "/v1/extractors/get":
            _require_admin(actor)
            return get_extractor_detail(
                conn,
                str(body.get("id") or ""),
                use_draft=bool(body.get("use_draft", True)),
            )

        if path == "/v1/extractors/create":
            admin_name = _require_admin(actor)
            return create_extractor(conn, body, actor_name=admin_name)

        if path == "/v1/extractors/save-draft":
            admin_name = _require_admin(actor)
            cfg = body.get("config") if body.get("config") is not None else body.get("draft_config")
            return save_extractor_draft(conn, str(body.get("id") or ""), cfg, actor_name=admin_name)

        if path == "/v1/extractors/discard-draft":
            admin_name = _require_admin(actor)
            return discard_extractor_draft(conn, str(body.get("id") or ""), actor_name=admin_name)

        if path == "/v1/extractors/probe":
            _require_admin(actor)
            probe_ctx: Dict[str, Any] = {}
            for ck in (
                "table_header", "heading_text", "paragraph_text", "section_path",
                "project_nature", "file_name", "clause_text", "page_number", "page_num",
                "table_ref", "param_name", "doc_code", "std_code", "doc_title", "std_name",
                "rel_path", "text",
            ):
                if ck in body and body[ck] is not None:
                    probe_ctx[ck] = body[ck]
            if isinstance(body.get("context"), dict):
                probe_ctx.update(body["context"])
            return probe_extractor_rules(
                conn,
                extractor_id=str(body.get("id") or ""),
                group=str(body.get("group") or ""),
                text=str(body.get("text") or ""),
                use_draft=bool(body.get("use_draft", True)),
                context=probe_ctx,
            )

        if path == "/v1/extractors/test-run":
            _require_admin(actor)
            return test_run_extractor(
                conn,
                extractor_id=str(body.get("id") or ""),
                doc_ids=body.get("doc_ids"),
                run_ai=bool(body.get("run_ai", False)),
                db_path=DEFAULT_DB_PATH,
            )

        if path == "/v1/extractors/publish":
            admin_name = _require_admin(actor)
            return publish_extractor(
                conn,
                extractor_id=str(body.get("id") or ""),
                note=str(body.get("note") or ""),
                reextract_strategy=str(body.get("reextract_strategy") or "unconfirmed"),
                doc_ids=body.get("doc_ids"),
                actor_name=admin_name,
                run_ai=bool(body.get("run_ai", True)),
                db_path=DEFAULT_DB_PATH,
            )

        if path == "/v1/extractors/rollback":
            admin_name = _require_admin(actor)
            return rollback_extractor(
                conn,
                extractor_id=str(body.get("id") or ""),
                target_version=int(body.get("target_version") or 1),
                note=str(body.get("note") or ""),
                actor_name=admin_name,
            )

        if path == "/v1/extractors/reextract":
            _require_admin(actor)
            re_doc_ids = body.get("doc_ids")
            if not re_doc_ids and body.get("doc_id"):
                re_doc_ids = [str(body.get("doc_id"))]
            return reextract_extractor_docs(
                conn,
                extractor_id=str(body.get("id") or ""),
                strategy=str(body.get("strategy") or "unconfirmed"),
                doc_ids=re_doc_ids,
                run_ai=bool(body.get("run_ai", True)),
                confirm_paid_ai=bool(body.get("confirm_paid_ai", False)),
                db_path=DEFAULT_DB_PATH,
            )

        if path == "/v1/extractors/export-yaml":
            _require_admin(actor)
            return export_extractor_yaml(
                conn,
                extractor_id=str(body.get("id") or ""),
                use_draft=bool(body.get("use_draft", True)),
                full=bool(body.get("full", False)),
            )

        if path == "/v1/extractors/import-yaml":
            admin_name = _require_admin(actor)
            return import_extractor_yaml(
                conn,
                yaml_text=str(body.get("yaml") or ""),
                extractor_id=str(body.get("id") or "").strip() or None,
                save_to_draft=bool(body.get("save_to_draft", True)),
                actor_name=admin_name,
            )

        if path == "/v1/extractors/toggle-status":
            admin_name = _require_admin(actor)
            return toggle_extractor_status(
                conn,
                extractor_id=str(body.get("id") or ""),
                status=body.get("status"),
                actor_name=admin_name,
            )

        if path == "/v1/extractors/reassign-doc":
            _require_admin(actor)
            return reassign_doc_extractor(
                conn,
                kind=str(body.get("kind") or "report"),
                doc_id=str(body.get("doc_id") or ""),
                extractor_id=str(body.get("extractor_id") or ""),
                run_ai=bool(body.get("run_ai", body.get("use_ai", True))),
                db_path=DEFAULT_DB_PATH,
            )

        # ---- Global Variable Dictionary endpoints (/v1/variables/*) ----
        if path == "/v1/variables/list":
            return list_variables(
                conn,
                q=str(body.get("q") or ""),
                status=str(body.get("status") or ""),
                domain=str(body.get("domain") or ""),
            )

        if path == "/v1/variables/save":
            admin_name = _require_admin(actor)
            return save_variable(conn, body, actor=admin_name)

        if path == "/v1/variables/delete":
            _require_admin(actor)
            return delete_variable(conn, str(body.get("id") or ""))

        if path == "/v1/variables/batch-delete":
            _require_admin(actor)
            return batch_delete_variables(conn, body.get("ids") or [])

        if path == "/v1/variables/merge":
            _require_admin(actor)
            return merge_proposed_variable(
                conn,
                proposed_id=str(body.get("proposed_id") or ""),
                target_id=str(body.get("target_id") or ""),
            )

        # ---- Downstream Knowledge Unit Query & Review endpoints (/v1/knowledge/*, Section 10) ----
        if path == "/v1/knowledge/quota/lookup":
            return lookup_quota(conn, body)

        if path == "/v1/knowledge/constraints":
            return query_constraints(conn, body)

        if path == "/v1/knowledge/formulas/graph":
            return query_formula_graph(conn, body)

        if path == "/v1/knowledge/facts/benchmark":
            return query_facts_benchmark(conn, body)

        if path == "/v1/knowledge/sections/pattern":
            return query_section_patterns(conn, body)

        if path == "/v1/knowledge/citations/recommend":
            return recommend_citations(conn, body)

        if path == "/v1/knowledge/units/list":
            return list_knowledge_units(conn, body)

        if path == "/v1/knowledge/units/get":
            return get_knowledge_unit(conn, str(body.get("id") or ""))

        if path == "/v1/knowledge/units/review":
            return review_knowledge_unit(conn, body)

        if path == "/v1/knowledge/units/batch-review":
            return batch_review_knowledge_units(conn, body)

        if path == "/v1/knowledge/units/update":
            return update_knowledge_unit(conn, body)

        # ---- P0: Standard FTS5 Dual-Layer Retrieval, Official Mandatory Overlay & Usage ----
        if path == "/v1/knowledge/std-query":
            return std_query(conn, body)

        if path == "/v1/knowledge/clause-bundle":
            return get_clause_bundle(conn, body)

        if path == "/v1/knowledge/hot-clauses":
            return compile_hot_clauses(
                conn,
                project_ctx=body.get("project_ctx") or body.get("context") or {},
                canonical_section=str(body.get("canonical_section") or "sec.05"),
                active_standard_ids=body.get("active_standard_ids"),
                token_budget=int(body.get("token_budget") or 4000),
            )

        if path == "/v1/knowledge/mandatory-official/list":
            return list_mandatory_official(conn, body)

        if path == "/v1/knowledge/mandatory-official/save":
            admin_name = _require_admin(actor)
            return save_mandatory_official(conn, body, actor=admin_name)

        if path == "/v1/knowledge/mandatory-official/delete":
            _require_admin(actor)
            return delete_mandatory_official(conn, str(body.get("id") or ""))

        if path == "/v1/knowledge/fts/rebuild":
            _require_admin(actor)
            return rebuild_standard_clauses(conn, doc_id=str(body.get("doc_id") or "") or None)

        if path == "/v1/knowledge/import-jsonl-pack":
            admin_name = _require_admin(actor)
            return import_standard_jsonl_package(conn, str(body.get("pkg_dir") or ""), actor=admin_name)

        if path == "/v1/models/usage":
            _require_admin(actor)
            return get_llm_usage_summary(conn, project_id=str(body.get("project_id") or ""))

        # ---- P1: Module 2 Project Deduction & Ledger Freeze (/v1/projects/*) ----
        if path == "/v1/projects/list":
            _require_perm(actor, "module.deduct")
            return list_projects(conn, body)

        if path == "/v1/projects/create":
            uname = _require_perm(actor, "module.deduct")
            return create_project(conn, body, actor=uname)

        if path == "/v1/projects/get":
            _require_perm(actor, "module.deduct")
            return get_project(conn, str(body.get("id") or body.get("project_id") or ""))

        if path == "/v1/projects/update":
            uname = _require_perm(actor, "module.deduct")
            return update_project(conn, body, actor=uname)

        if path == "/v1/projects/delete":
            _require_perm(actor, "module.deduct")
            return delete_project(conn, str(body.get("id") or body.get("project_id") or ""))

        if path == "/v1/projects/facts/list":
            _require_perm(actor, "module.deduct")
            p = get_project(conn, str(body.get("project_id") or ""))
            return {"ok": True, "items": p["facts"]}

        if path == "/v1/projects/facts/matrix":
            _require_perm(actor, "module.deduct")
            return get_facts_matrix(conn, str(body.get("project_id") or ""))

        if path == "/v1/projects/facts/upsert":
            uname = _require_perm(actor, "module.deduct")
            return upsert_project_facts(conn, body, actor=uname)

        if path == "/v1/projects/facts/batch-confirm":
            uname = _require_perm(actor, "module.deduct")
            return upsert_project_facts(conn, {**body, "reason": body.get("reason") or "批量确认候选事实"}, actor=uname)

        if path == "/v1/projects/facts/toggle-lock":
            uname = _require_perm(actor, "module.deduct")
            return toggle_fact_lock(conn, str(body.get("project_id") or ""), str(body.get("fact_key") or ""), body.get("locked"), actor=uname)

        if path == "/v1/projects/facts/freeze-all":
            uname = _require_perm(actor, "module.deduct")
            return freeze_all_facts(conn, str(body.get("project_id") or ""), actor=uname)

        if path == "/v1/projects/facts/intake-file":
            uname = _require_perm(actor, "module.deduct")
            return intake_project_file(conn, str(body.get("project_id") or ""), str(body.get("file_path") or ""), actor=uname)

        if path == "/v1/projects/basis/recommend":
            _require_perm(actor, "module.deduct")
            return recommend_project_basis(conn, str(body.get("project_id") or ""), replay_report_id=str(body.get("replay_report_id") or ""))

        if path == "/v1/projects/basis/confirm":
            uname = _require_perm(actor, "module.deduct")
            return confirm_project_basis(conn, body, actor=uname)

        if path == "/v1/projects/deduce/run":
            _require_perm(actor, "module.deduct")
            return run_project_deduction(conn, str(body.get("project_id") or ""))

        if path == "/v1/projects/deduce/sensitivity":
            _require_perm(actor, "module.deduct")
            p = get_project(conn, str(body.get("project_id") or ""))
            return {"ok": True, "items": p["sensitivity"]}

        if path == "/v1/projects/deduce/trace":
            _require_perm(actor, "module.deduct")
            return trace_project_node(conn, str(body.get("project_id") or ""), str(body.get("node_key") or ""))

        if path == "/v1/projects/checks/list":
            _require_perm(actor, "module.deduct")
            p = get_project(conn, str(body.get("project_id") or ""))
            return {"ok": True, "items": p["checks"]}

        if path == "/v1/projects/checks/resolve":
            uname = _require_perm(actor, "module.deduct")
            return resolve_project_check(conn, body, actor=uname)

        if path == "/v1/projects/decisions/list":
            _require_perm(actor, "module.deduct")
            return list_decisions(conn, str(body.get("project_id") or ""))

        if path == "/v1/projects/decisions/replay":
            _require_perm(actor, "module.deduct")
            return replay_decisions(conn, str(body.get("project_id") or ""), str(body.get("to_decision_code") or ""))

        if path == "/v1/projects/decisions/export-jsonl":
            _require_perm(actor, "module.deduct")
            return export_decisions_jsonl(conn, str(body.get("project_id") or ""))

        if path == "/v1/projects/data-request/get":
            _require_perm(actor, "module.deduct")
            p = get_project(conn, str(body.get("project_id") or ""))
            return {"ok": True, "items": p["data_request"]}

        if path == "/v1/projects/ledgers/publish":
            uname = _require_perm(actor, "module.deduct")
            return publish_ledger(conn, str(body.get("project_id") or ""), note=str(body.get("note") or ""), actor=uname)

        if path == "/v1/projects/ledgers/list":
            _require_perm(actor, "module.deduct")
            return list_ledgers(conn, str(body.get("project_id") or ""))

        if path == "/v1/projects/ledgers/get":
            _require_perm(actor, "module.deduct")
            v = body.get("version")
            return get_ledger(conn, str(body.get("project_id") or ""), version=int(v) if v else None)

        if path == "/v1/projects/ledgers/diff":
            _require_perm(actor, "module.deduct")
            return diff_ledgers(conn, str(body.get("project_id") or ""), int(body.get("from_version") or 1), int(body.get("to_version") or 2))

        # ---- P2: Module 3 Writing Harness & OOXML Delivery (/v1/writing/*) ----
        if path == "/v1/writing/sections/list":
            _require_perm(actor, "module.write")
            return list_project_sections(conn, str(body.get("project_id") or ""))

        if path == "/v1/writing/sections/init-skeleton":
            uname = _require_perm(actor, "module.write")
            return init_section_skeleton(
                conn,
                str(body.get("project_id") or ""),
                str(body.get("canonical_section") or ""),
                actor=uname,
            )

        if path == "/v1/writing/sections/generate":
            uname = _require_perm(actor, "module.write")
            return generate_section(
                conn,
                str(body.get("project_id") or ""),
                str(body.get("canonical_section") or ""),
                maturity=str(body.get("maturity") or "CORE"),
                actor=uname,
                offline_free_only=bool(body.get("offline_free_only", False)),
            )

        if path == "/v1/writing/sections/save-block":
            uname = _require_perm(actor, "module.write")
            return save_block_human(conn, body, actor=uname)

        if path == "/v1/writing/sections/toggle-lock":
            uname = _require_perm(actor, "module.write")
            return toggle_block_lock(
                conn,
                str(body.get("block_id") or body.get("id") or ""),
                body.get("locked"),
                actor=uname,
            )

        if path == "/v1/writing/waves/run":
            uname = _require_perm(actor, "module.write")
            if bool(body.get("async", False)):
                return start_wave_job_async(
                    DEFAULT_DB_PATH,
                    str(body.get("project_id") or ""),
                    waves=body.get("waves"),
                    target_sections=body.get("target_sections"),
                    maturity=str(body.get("maturity") or "CORE"),
                    actor=uname,
                    offline_free_only=bool(body.get("offline_free_only", False)),
                )
            return run_wave_pipeline_sync(
                conn,
                str(body.get("project_id") or ""),
                waves=body.get("waves"),
                target_sections=body.get("target_sections"),
                maturity=str(body.get("maturity") or "CORE"),
                actor=uname,
                offline_free_only=bool(body.get("offline_free_only", False)),
            )

        if path == "/v1/writing/jobs/status":
            _require_perm(actor, "module.write")
            return get_writing_job(conn, str(body.get("job_id") or ""))

        if path == "/v1/writing/verify/run":
            _require_perm(actor, "module.write")
            return verify_section_now(
                conn,
                str(body.get("project_id") or ""),
                str(body.get("canonical_section") or ""),
                gate_mode=bool(body.get("gate_mode", False)),
            )

        if path == "/v1/writing/audit/blind-rederive":
            _require_perm(actor, "module.write")
            return run_blind_rederive(
                conn,
                str(body.get("project_id") or ""),
                section_id=str(body.get("section_id") or "") or None,
                verdict_ids=body.get("verdict_ids"),
            )

        if path == "/v1/writing/audit/metamorphic":
            _require_perm(actor, "module.write")
            return run_metamorphic_tests(
                conn,
                str(body.get("project_id") or ""),
                cases=body.get("cases"),
            )

        if path == "/v1/writing/audit/review-cases":
            _require_perm(actor, "module.write")
            return run_review_cases(
                conn,
                str(body.get("project_id") or ""),
                run_llm_judge=bool(body.get("run_llm_judge", False)),
            )

        if path == "/v1/writing/change-loop/run":
            uname = _require_perm(actor, "module.write")
            return run_change_loop(conn, body, actor=uname)

        if path == "/v1/writing/patches/list":
            _require_perm(actor, "module.write")
            return list_section_patches(
                conn,
                str(body.get("project_id") or ""),
                status=str(body.get("status") or ""),
            )

        if path == "/v1/writing/patches/resolve":
            uname = _require_perm(actor, "module.write")
            return resolve_patch(
                conn,
                str(body.get("patch_id") or body.get("id") or ""),
                str(body.get("action") or ""),
                actor=uname,
            )

        if path == "/v1/writing/xref/get":
            _require_perm(actor, "module.write")
            pid = str(body.get("project_id") or "")
            ck = body.get("changed_keys")
            if ck:
                return {"ok": True, "impact": get_impacted_targets(conn, pid, ck)}
            return {"ok": True, "index": build_xref_index(conn, pid)}

        if path == "/v1/writing/brief/get":
            _require_perm(actor, "module.write")
            return build_review_brief(conn, str(body.get("project_id") or ""))

        if path == "/v1/writing/export/docx":
            uname = _require_perm(actor, "module.write")
            exports_dir = str(Path(DEFAULT_DB_PATH).parent / "exports")
            return export_project_docx(
                conn,
                str(body.get("project_id") or ""),
                exports_dir,
                actor=uname,
                convert_pdf=bool(body.get("convert_pdf", True)),
            )

        if path == "/v1/writing/exports/list":
            _require_perm(actor, "module.write")
            return list_project_exports(conn, str(body.get("project_id") or ""))

        if path == "/v1/writing/exports/get":
            _require_perm(actor, "module.write")
            return get_project_export(conn, str(body.get("export_id") or body.get("id") or ""))

        if path == "/v1/writing/import/docx-comments":
            uname = _require_perm(actor, "module.write")
            pid = str(body.get("project_id") or "")
            imp = import_docx_comments(
                conn,
                pid,
                str(body.get("file_path") or body.get("docx_path") or ""),
                actor=uname,
            )
            if bool(body.get("trigger_change_loop", True)) and imp.get("imported_comments"):
                cl = run_change_loop(
                    conn,
                    {
                        "project_id": pid,
                        "comment_directives": imp["imported_comments"],
                        "use_llm": bool(body.get("use_llm", True)),
                        "always_suggest": True,
                    },
                    actor=uname,
                )
                imp["change_loop"] = cl
            return imp

        if path == "/v1/archive/jobs/status":
            jid = body.get("job_id", "")
            return _get_job_status(jid, DEFAULT_DB_PATH)

        raise ValueError(f"未知接口: {path}")
    finally:
        conn.close()


class ConflictError(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, obj: Any):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        try:
            self._send(200, handle_api(self.path, {}))
        except PermissionError as e:
            self._send(403, {"ok": False, "error": str(e), "detail": str(e)})
        except (ConflictError, OptimisticLockError) as e:
            self._send(409, {"ok": False, "error": str(e), "detail": str(e)})
        except BudgetExceededError as e:
            self._send(429, {"ok": False, "error": str(e), "detail": str(e)})
        except Exception as e:
            self._send(400, {"ok": False, "error": str(e)})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode("utf-8") or "{}")
            res = handle_api(self.path, body)
            self._send(200, res)
        except PermissionError as e:
            self._send(403, {"ok": False, "error": str(e), "detail": str(e)})
        except (ConflictError, OptimisticLockError) as e:
            self._send(409, {"ok": False, "error": str(e), "detail": str(e)})
        except BudgetExceededError as e:
            self._send(429, {"ok": False, "error": str(e), "detail": str(e)})
        except SchemaValidationError as e:
            self._send(400, {"ok": False, "error": str(e), "detail": str(e), "line": e.line, "field": e.field})
        except PreviewConversionError as e:
            self._send(422, {"ok": False, "fallback": e.fallback, "error": str(e), "detail": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._send(400, {"ok": False, "error": str(e), "detail": str(e)})


if __name__ == "__main__":
    init_db(DEFAULT_DB_PATH)
    recover_stale_jobs(DEFAULT_DB_PATH)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"feasi-engine listening on http://{HOST}:{PORT} (db={DEFAULT_DB_PATH})", flush=True)
    srv.serve_forever()
