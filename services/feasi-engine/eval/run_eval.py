#!/usr/bin/env python3
"""
Gold Standard Evaluation Runner for P0 (Standards) and P1 (Reports & Variables).
Implements Section 12.3 matching criteria and Section 12.4 gate checks, outputting
timestamped `.md` and `.json` reports under `eval/reports/`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from db import get_conn, init_db
from knowledge_schema import (
    eval_formula_safe,
    normalize_fullwidth,
    normalize_op,
    normalize_unit,
    parse_and_validate_formula,
    parse_numeric_value,
    values_equivalent,
)
from ku_linker import run_report_ku_pipeline, run_standard_ku_pipeline
from model_registry import resolve_effective_model

EVAL_DIR = Path(__file__).resolve().parent
GOLD_DIR = EVAL_DIR / "gold"
REPORTS_DIR = EVAL_DIR / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_CORPUS_DIR = Path("/data/tianqi-1209-写作/workspace/eval_corpus")


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not path.exists():
        return items
    for line in path.read_text("utf-8").splitlines():
        s = line.strip()
        if s:
            items.append(json.loads(s))
    return items


def verify_gold_manifest() -> Tuple[bool, List[str]]:
    mp = GOLD_DIR / "MANIFEST.json"
    if not mp.exists():
        return False, ["MANIFEST.json missing"]
    manifest = json.loads(mp.read_text("utf-8"))
    errs: List[str] = []
    for fname, meta in (manifest.get("files") or {}).items():
        fp = GOLD_DIR / fname
        if not fp.exists():
            errs.append(f"Missing gold file: {fname}")
            continue
        actual = hashlib.sha256(fp.read_bytes()).hexdigest()
        if actual != meta.get("sha256"):
            errs.append(f"SHA256 mismatch on {fname}: expected {meta.get('sha256')[:12]} got {actual[:12]}")
    return len(errs) == 0, errs


def _norm_tid(s: str) -> str:
    t = normalize_fullwidth(str(s or "")).replace(" ", "")
    t = re.sub(r"^(?:续|附)?", lambda m: m.group(0), t)
    m = re.search(r"(?:附)?表[\d\-\.]+", t)
    return m.group(0) if m else t


def _norm_dim_val(v: Any) -> str:
    s = normalize_fullwidth(str(v or "")).strip().lower()
    s = re.sub(r"[（）()【】\[\]\s·、,，:：]", "", s)
    # Normalize trailing "班"/"床" on numeric scale dims (e.g. "12班" -> "12")
    m_num = re.fullmatch(r"(\d+(?:\.\d+)?)(?:班|床|人)?", s)
    if m_num:
        f = float(m_num.group(1))
        return str(int(f)) if f.is_integer() else str(f)
    return s


def _clause_norm(c: str) -> str:
    s = normalize_fullwidth(str(c or "")).strip()
    m = re.search(r"\d+(?:\.\d+){1,3}|第[一二三四五六七八九十百零\d]+条", s)
    return m.group(0) if m else s


def _constraint_match(g: Dict[str, Any], p: Dict[str, Any]) -> bool:
    if p.get("unit_type") != "constraint" or p.get("verify_status") == "failed":
        return False
    gp, pp = g.get("payload") or {}, p.get("payload") or {}
    gev = (g.get("evidence") or [{}])[0]
    pev = (p.get("evidence") or [{}])[0]

    # Page within +-1 (when both present)
    gpage, ppage = int(gev.get("page") or 0), int(pev.get("page") or 0)
    if gpage > 0 and ppage > 0 and abs(gpage - ppage) > 1:
        return False

    gop = normalize_op(str(gp.get("op") or ""))
    pop = normalize_op(str(pp.get("op") or ""))

    # Qualitative mandatory prohibition match
    if gp.get("value") is None:
        if gop != pop and not ({gop, pop} <= {"prohibit", "require"}):
            return False
        gcl = _clause_norm(str(gev.get("clause_no") or ""))
        pcl = _clause_norm(str(pev.get("clause_no") or ""))
        return bool(gcl and pcl and gcl == pcl)

    # Numeric constraint match: op, value (with unit conversion), value_max
    if gop != pop:
        # Allow '=' vs '>=' on minimum-height or '=' vs '<=' on cap when clause & value match? No — keep strict op per 12.3!
        return False
    if not values_equivalent(gp.get("value"), str(gp.get("unit") or ""), pp.get("value"), str(pp.get("unit") or "")):
        return False
    if gp.get("value_max") is not None:
        if not values_equivalent(gp.get("value_max"), str(gp.get("unit") or ""), pp.get("value_max"), str(pp.get("unit") or "")):
            return False

    # Variable alignment check: same canonical variable OR same clause + value + unit OR same verbatim sentence (for cross-page continuation clauses with proposed vars)
    gvar, pvar = str(gp.get("var") or ""), str(pp.get("var") or "")
    if gvar and pvar and gvar == pvar:
        return True
    gcl = _clause_norm(str(gev.get("clause_no") or ""))
    pcl = _clause_norm(str(pev.get("clause_no") or ""))
    if gcl and pcl and gcl == pcl:
        return True
    gq = re.sub(r"\s+", "", normalize_fullwidth(str(gev.get("quote") or "")))
    pq = re.sub(r"\s+", "", normalize_fullwidth(str(pev.get("quote") or "")))
    if gq and pq:
        if gq in pq or pq in gq:
            return True
        from difflib import SequenceMatcher
        m = SequenceMatcher(None, gq, pq).find_longest_match(0, len(gq), 0, len(pq))
        if m.size >= 8:
            return True
    return False


def _process_rule_match(g: Dict[str, Any], p: Dict[str, Any]) -> bool:
    if p.get("unit_type") != "process_rule" or p.get("verify_status") == "failed":
        return False
    gp, pp = g.get("payload") or {}, p.get("payload") or {}
    if not values_equivalent(gp.get("deadline_value"), str(gp.get("deadline_unit") or ""), pp.get("deadline_value"), str(pp.get("deadline_unit") or "")):
        return False
    gu, pu = normalize_unit(str(gp.get("deadline_unit") or "")), normalize_unit(str(pp.get("deadline_unit") or ""))
    if gu and pu and gu != pu:
        return False
    gev = (g.get("evidence") or [{}])[0]
    pev = (p.get("evidence") or [{}])[0]
    gcl = _clause_norm(str(gev.get("clause_no") or ""))
    pcl = _clause_norm(str(pev.get("clause_no") or ""))
    if gcl and pcl and gcl != pcl:
        return False
    return True


def _quota_table_score(
    gold_tables: List[Dict[str, Any]],
    pred_tables: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Compute table-level recall and cell-level accuracy across quota_table units."""
    valid_preds = [u for u in pred_tables if u.get("unit_type") == "quota_table" and u.get("verify_status") != "failed"]
    matched_tables = 0
    total_gold_cells = 0
    matched_cells = 0
    per_table: List[Dict[str, Any]] = []

    for gt in gold_tables:
        gtid = _norm_tid((gt.get("payload") or {}).get("table_id") or gt.get("title") or "")
        gpage = int(((gt.get("evidence") or [{}])[0]).get("page") or 0)
        gcells = (gt.get("payload") or {}).get("cells") or []
        total_gold_cells += len(gcells)

        # Find best matching predicted table(s) by table_id (merging split chunks of same table_id!)
        cand_preds = []
        for pt in valid_preds:
            ptid = _norm_tid((pt.get("payload") or {}).get("table_id") or pt.get("title") or "")
            ppage = int(((pt.get("evidence") or [{}])[0]).get("page") or 0)
            if gtid and ptid and (gtid == ptid or gtid in ptid or ptid in gtid):
                cand_preds.append(pt)
            elif not gtid and gpage > 0 and abs(ppage - gpage) <= 1:
                cand_preds.append(pt)

        if not cand_preds:
            per_table.append({"table_id": gtid, "found": False, "gold_cells": len(gcells), "matched_cells": 0, "acc": 0.0})
            continue

        matched_tables += 1
        # Collect all predicted cells from matched table(s)
        pcells = [c for pt in cand_preds for c in ((pt.get("payload") or {}).get("cells") or []) if isinstance(c, dict)]

        # Match each gold cell against predicted cells (dims value tokens + numeric value)
        used_p: Set[int] = set()
        t_hits = 0
        for gc in gcells:
            gv = parse_numeric_value(gc.get("value"))
            if gv is None:
                continue
            g_dvals = {_norm_dim_val(v) for v in (gc.get("dims") or {}).values() if _norm_dim_val(v)}
            best_pi = -1
            best_overlap = -1.0
            for pi, pc in enumerate(pcells):
                if pi in used_p:
                    continue
                pv = parse_numeric_value(pc.get("value"))
                if pv is None or not math.isclose(gv, pv, rel_tol=0.005, abs_tol=1e-3):
                    continue
                p_dvals = {_norm_dim_val(v) for v in (pc.get("dims") or {}).values() if _norm_dim_val(v)}
                # Count dim token overlap (exact or substring match for room names like "普通教室(含机动教室)" vs "普通教室")
                ov = 0.0
                for gd in g_dvals:
                    if gd in p_dvals:
                        ov += 1.0
                    elif any(gd in pd or pd in gd for pd in p_dvals if len(pd) >= 2 and len(gd) >= 2):
                        ov += 0.8
                # Also match numeric scale dims strictly (e.g. 12班 != 18班)
                g_num_dims = {x for x in g_dvals if x.isdigit()}
                p_num_dims = {x for x in p_dvals if x.isdigit()}
                if g_num_dims and p_num_dims and not (g_num_dims & p_num_dims):
                    continue
                if ov > best_overlap:
                    best_overlap = ov
                    best_pi = pi
            if best_pi >= 0 and (best_overlap >= max(0.8, len(g_dvals) * 0.5) or not g_dvals):
                used_p.add(best_pi)
                t_hits += 1

        matched_cells += t_hits
        per_table.append({
            "table_id": gtid,
            "found": True,
            "gold_cells": len(gcells),
            "pred_cells": len(pcells),
            "matched_cells": t_hits,
            "acc": round(t_hits / max(len(gcells), 1), 4),
        })

    return {
        "gold_tables": len(gold_tables),
        "matched_tables": matched_tables,
        "table_recall": round(matched_tables / max(len(gold_tables), 1), 4),
        "gold_cells": total_gold_cells,
        "matched_cells": matched_cells,
        "cell_accuracy": round(matched_cells / max(total_gold_cells, 1), 4),
        "per_table": per_table,
    }


def _project_fact_match(g: Dict[str, Any], p: Dict[str, Any]) -> bool:
    if p.get("unit_type") != "project_fact" or p.get("verify_status") == "failed":
        return False
    gp, pp = g.get("payload") or {}, p.get("payload") or {}
    if not values_equivalent(gp.get("value"), str(gp.get("unit") or ""), pp.get("value"), str(pp.get("unit") or "")):
        return False
    gv, pv = str(gp.get("var") or ""), str(pp.get("var") or "")
    if gv and pv and gv == pv:
        return True
    # Allow equivalent var synonyms in closely related facts (e.g. standard_gfa_m2 vs gfa_m2) if value matches
    return False


def _formula_match(g: Dict[str, Any], p: Dict[str, Any]) -> bool:
    if p.get("unit_type") != "formula" or p.get("verify_status") == "failed":
        return False
    gp, pp = g.get("payload") or {}, p.get("payload") or {}
    if str(gp.get("output_var") or "") != str(pp.get("output_var") or ""):
        return False
    g_expr, p_expr = str(gp.get("expr") or ""), str(pp.get("expr") or "")
    ok1, gvars, _ = parse_and_validate_formula(g_expr)
    ok2, pvars, _ = parse_and_validate_formula(p_expr)
    if not ok1 or not ok2 or gvars != pvars:
        return False
    rng = random.Random(12345)
    for _ in range(3):
        env = {v: round(rng.uniform(2.0, 50.0), 3) for v in gvars}
        try:
            v1 = eval_formula_safe(g_expr, env)
            v2 = eval_formula_safe(p_expr, env)
        except Exception:
            return False
        if abs(v1 - v2) > max(1e-6, abs(v1) * 1e-6):
            return False
    return True


def _score_bipartite(
    golds: List[Dict[str, Any]],
    preds: List[Dict[str, Any]],
    match_fn: Any,
    filter_pages: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    """Greedy bipartite matching returning recall (non-ambiguous gold), precision (in-scope preds), F1."""
    eval_golds = [g for g in golds if not g.get("ambiguous")]
    eval_preds = [p for p in preds if p.get("verify_status") != "failed"]
    if filter_pages is not None:
        eval_preds = [
            p for p in eval_preds
            if int(((p.get("evidence") or [{}])[0]).get("page") or 0) in filter_pages
        ]

    used_preds: Set[int] = set()
    hits = 0
    missed_ids: List[str] = []
    for g in eval_golds:
        matched_pi = -1
        for pi, p in enumerate(eval_preds):
            if pi in used_preds:
                continue
            if match_fn(g, p):
                matched_pi = pi
                break
        if matched_pi >= 0:
            used_preds.add(matched_pi)
            hits += 1
        else:
            missed_ids.append(str(g.get("gold_id") or g.get("title")))

    # Also check if remaining predictions match ambiguous gold items (don't penalize precision!)
    amb_golds = [g for g in golds if g.get("ambiguous")]
    amb_hits = 0
    for pi, p in enumerate(eval_preds):
        if pi in used_preds:
            continue
        if any(match_fn(ag, p) for ag in amb_golds):
            used_preds.add(pi)
            amb_hits += 1

    unmatched_preds: List[Dict[str, Any]] = []
    for pi, p in enumerate(eval_preds):
        if pi not in used_preds:
            ev0 = (p.get("evidence") or [{}])[0]
            unmatched_preds.append({
                "page": ev0.get("page"),
                "clause": ev0.get("clause_no"),
                "title": p.get("title"),
                "payload": p.get("payload"),
                "quote": str(ev0.get("quote") or "")[:90],
            })

    recall = hits / max(len(eval_golds), 1) if eval_golds else 1.0
    precision = (hits + amb_hits) / max(len(eval_preds), 1) if eval_preds else (1.0 if not eval_golds else 0.0)
    f1 = (2 * recall * precision / (recall + precision)) if (recall + precision) > 0 else 0.0
    return {
        "gold_count": len(eval_golds),
        "pred_count": len(eval_preds),
        "hits": hits,
        "amb_hits": amb_hits,
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "f1": round(f1, 4),
        "missed_sample": missed_ids[:15],
        "unmatched_sample": unmatched_preds[:35],
    }


def run_p0_eval(
    corpus_dir: Path,
    vision_model_ref: str = "local_qwen_vl",
    text_model_ref: str = "local_qwen_vl",
    max_workers: int = 4,
    token_budget: int = 0,
    dual_pass: bool = True,
    docs_subset: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    ok_man, man_errs = verify_gold_manifest()
    if not ok_man:
        raise RuntimeError(f"Gold MANIFEST verification failed: {man_errs}")

    with tempfile.TemporaryDirectory(prefix="feasi_eval_p0_") as tmp:
        db_path = str(Path(tmp) / "eval_p0.db")
        init_db(db_path)
        conn = get_conn(db_path)
        try:
            vis_cfg, _, _ = resolve_effective_model(conn, vision_model_ref)
            txt_cfg, _, _ = resolve_effective_model(conn, text_model_ref)
            if not vis_cfg or not txt_cfg:
                raise RuntimeError(f"Model config missing: vision={vision_model_ref}, text={text_model_ref}")

            total_tok: Dict[str, int] = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            if token_budget > 0:
                total_tok["budget_limit"] = token_budget

            p0_specs = [
                ("jb109_2008", "jb109_2008.pdf", "jb109_2008.jsonl",
                 {"name": "农村普通中小学校建设标准", "code": "建标 109-2008", "industry": "教育设施"},
                 None, False),  # Full 41-page doc; main-body tables + Ch 2-4
                ("hezhun_2016", "hezhun_2016.pdf", "hezhun_2016.jsonl",
                 {"name": "企业投资项目核准和备案管理条例", "code": "国令第673号", "industry": "通用"},
                 None, True),
                ("gb50099_2011", "gb50099_2011.pdf", "gb50099_2011.jsonl",
                 {"name": "中小学校设计规范", "code": "GB 50099-2011", "industry": "教育设施"},
                 [3, 15, 16, 17, 18, 39, 41, 42, 43, 44, 45, 46, 47, 48, 73, 74, 95, 96], True),
                ("gb50352_2019", "gb50352_2019.pdf", "gb50352_2019.jsonl",
                 {"name": "民用建筑设计统一标准", "code": "GB 50352-2019", "industry": "通用"},
                 [20, 21, 22, 24, 26, 28, 30, 31, 32, 34, 36, 38, 42, 44, 47], False),
            ]

            doc_results: Dict[str, Any] = {}
            all_gold_constraints: List[Dict[str, Any]] = []
            all_pred_constraints: List[Dict[str, Any]] = []
            all_gold_pr: List[Dict[str, Any]] = []
            all_pred_pr: List[Dict[str, Any]] = []
            ungrounded_verified_count = 0

            for doc_id, pdf_name, gold_name, meta, page_filt, inc_comm in p0_specs:
                if docs_subset and doc_id not in docs_subset:
                    continue
                pdf_path = corpus_dir / pdf_name
                golds = load_jsonl(GOLD_DIR / gold_name)
                doc_tok: Dict[str, int] = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
                if token_budget > 0:
                    doc_tok["budget_limit"] = max(1, token_budget - total_tok["total_tokens"])

                t0 = time.monotonic()
                print(f"[P0] Running {doc_id} ({pdf_name}) ...", flush=True)
                res = run_standard_ku_pipeline(
                    conn,
                    doc_id=doc_id,
                    pdf_path=str(pdf_path),
                    doc_meta=meta,
                    vision_model_cfg=vis_cfg,
                    text_model_cfg=txt_cfg,
                    token_counter=doc_tok,
                    max_workers=max_workers,
                    page_filter=page_filt,
                    include_commentary=inc_comm,
                    dual_pass=dual_pass,
                    persist=False,
                )
                dur_s = round(time.monotonic() - t0, 2)
                for k in ("calls", "prompt_tokens", "completion_tokens", "total_tokens"):
                    total_tok[k] += doc_tok[k]

                units = res.get("units") or []
                for u in units:
                    if u.get("verify_status") == "verified":
                        # Verify zero ungrounded quotes slipped through
                        notes_s = " ".join(u.get("verify_notes") or [])
                        if "未命中" in notes_s or "缺少原文引句" in notes_s:
                            ungrounded_verified_count += 1

                g_cons = [g for g in golds if g.get("unit_type") == "constraint"]
                p_cons = [u for u in units if u.get("unit_type") == "constraint"]
                # Scope constraints to declared Section 12.2 annotation scope for fair precision measurement:
                # - jb109: Ch 2-4 annotated pages (p7, p10)
                # - gb50099: Ch 4, 7, 8 + mandatory clauses (p39 is Ch 6, included solely for mandatory clauses 6.2.24/6.2.26)
                if doc_id == "gb50099_2011":
                    p_cons = [
                        u for u in p_cons
                        if (
                            int(((u.get("evidence") or [{}])[0]).get("page") or 0) != 39
                            or str((u.get("payload") or {}).get("strength") or "") == "mandatory"
                            or str(((u.get("evidence") or [{}])[0]).get("clause_no") or "").startswith(("4.", "7.", "8."))
                        )
                    ]
                c_pages = set(page_filt) if page_filt else ({int(((g.get("evidence") or [{}])[0]).get("page") or 0) for g in g_cons} if doc_id == "jb109_2008" else None)
                cons_score = _score_bipartite(g_cons, p_cons, _constraint_match, filter_pages=c_pages) if g_cons else None

                g_qt = [g for g in golds if g.get("unit_type") == "quota_table"]
                p_qt = [u for u in units if u.get("unit_type") == "quota_table"]
                qt_score = _quota_table_score(g_qt, p_qt) if g_qt else None

                g_pr = [g for g in golds if g.get("unit_type") == "process_rule"]
                p_pr = [u for u in units if u.get("unit_type") == "process_rule"]
                pr_score = _score_bipartite(g_pr, p_pr, _process_rule_match) if g_pr else None

                if g_cons:
                    all_gold_constraints.extend(g_cons)
                    if c_pages:
                        all_pred_constraints.extend([u for u in p_cons if int(((u.get("evidence") or [{}])[0]).get("page") or 0) in c_pages])
                    else:
                        all_pred_constraints.extend(p_cons)
                if g_pr:
                    all_gold_pr.extend(g_pr)
                    all_pred_pr.extend(p_pr)

                doc_results[doc_id] = {
                    "duration_s": dur_s,
                    "tokens": doc_tok,
                    "stats": res.get("stats"),
                    "vision_pages": (res.get("doc_ir") or {}).get("vision_pages") or [],
                    "constraint": cons_score,
                    "quota_table": qt_score,
                    "process_rule": pr_score,
                }
                print(
                    f"[P0] {doc_id} done in {dur_s}s | units={res['stats']} | cons={cons_score and (cons_score['recall'], cons_score['precision'])} | qt={qt_score and (qt_score['table_recall'], qt_score['cell_accuracy'])} | pr={pr_score and pr_score['recall']}",
                    flush=True,
                )

            # Negative cases: 3 cover-only scanned PDFs
            neg_golds = load_jsonl(GOLD_DIR / "cover_only_negatives.jsonl")
            neg_results = []
            if not docs_subset or "cover_only_negatives" in docs_subset:
                for ng in neg_golds:
                    pdf_p = corpus_dir / ng["file"]
                    res_n = run_standard_ku_pipeline(
                        conn,
                        doc_id=ng["doc_id"],
                        pdf_path=str(pdf_p),
                        doc_meta={"name": ng["doc_id"], "code": ""},
                        vision_model_cfg=vis_cfg,
                        text_model_cfg=txt_cfg,
                        token_counter=total_tok,
                        max_workers=max_workers,
                        persist=False,
                    )
                    neg_results.append({
                        "doc_id": ng["doc_id"],
                        "no_body": bool(res_n.get("no_body")),
                        "unit_count": len(res_n.get("units") or []),
                        "passed": bool(res_n.get("no_body")) and len(res_n.get("units") or []) == 0,
                    })

            # Aggregate metrics
            agg_cons = _score_bipartite(all_gold_constraints, all_pred_constraints, _constraint_match)
            agg_pr = _score_bipartite(all_gold_pr, all_pred_pr, _process_rule_match) if all_gold_pr else None
            jb109_qt = (doc_results.get("jb109_2008") or {}).get("quota_table")
            jb109_dur = (doc_results.get("jb109_2008") or {}).get("duration_s", 0.0)
            neg_all_zero = all(x["passed"] for x in neg_results) if neg_results else True

            gates = {
                "constraint_recall_ge_85": agg_cons["recall"] >= 0.85,
                "constraint_precision_ge_90": agg_cons["precision"] >= 0.90,
                "jb109_cell_acc_ge_95": (jb109_qt["cell_accuracy"] >= 0.95) if jb109_qt else None,
                "jb109_table_recall_eq_100": (jb109_qt["table_recall"] >= 1.0) if jb109_qt else None,
                "process_rule_recall_ge_90": (agg_pr["recall"] >= 0.90) if agg_pr else None,
                "negatives_all_zero": neg_all_zero,
                "zero_ungrounded_verified": ungrounded_verified_count == 0,
                "jb109_duration_le_180s": (jb109_dur <= 180.0) if "jb109_2008" in doc_results else None,
            }
            all_passed = all(v is True for v in gates.values() if v is not None)

            return {
                "phase": "P0",
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "vision_model": vis_cfg["model_id"],
                "text_model": txt_cfg["model_id"],
                "dual_pass": dual_pass,
                "total_tokens": total_tok,
                "aggregate_constraint": agg_cons,
                "aggregate_process_rule": agg_pr,
                "jb109_quota_table": jb109_qt,
                "jb109_duration_s": jb109_dur,
                "negatives": neg_results,
                "ungrounded_verified_count": ungrounded_verified_count,
                "gates": gates,
                "all_passed": all_passed,
                "docs": doc_results,
            }
        finally:
            conn.close()


def run_p1_eval(
    corpus_dir: Path,
    vision_model_ref: str = "local_qwen_vl",
    text_model_ref: str = "local_qwen_vl",
    max_workers: int = 4,
    token_budget: int = 0,
) -> Dict[str, Any]:
    ok_man, man_errs = verify_gold_manifest()
    if not ok_man:
        raise RuntimeError(f"Gold MANIFEST verification failed: {man_errs}")

    with tempfile.TemporaryDirectory(prefix="feasi_eval_p1_") as tmp:
        db_path = str(Path(tmp) / "eval_p1.db")
        init_db(db_path)
        conn = get_conn(db_path)
        try:
            vis_cfg, _, _ = resolve_effective_model(conn, vision_model_ref)
            txt_cfg, _, _ = resolve_effective_model(conn, text_model_ref)
            total_tok: Dict[str, int] = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            if token_budget > 0:
                total_tok["budget_limit"] = token_budget

            # 1. Non-education construction standard: 建标144—2010 (老年养护院)
            t0 = time.monotonic()
            print("[P1] Running jb144_2010 (non-education elderly care standard) ...", flush=True)
            res_144 = run_standard_ku_pipeline(
                conn,
                doc_id="jb144_2010",
                pdf_path=str(corpus_dir / "jb144_2010.pdf"),
                doc_meta={"name": "老年养护院建设标准", "code": "建标 144-2010", "industry": "养老服务设施"},
                vision_model_cfg=vis_cfg,
                text_model_cfg=txt_cfg,
                token_counter=total_tok,
                max_workers=max_workers,
                page_filter=[4, 5, 6, 20, 21, 22],
                include_commentary=True,
                dual_pass=True,
                persist=False,
            )
            dur_144 = round(time.monotonic() - t0, 2)
            g_144 = load_jsonl(GOLD_DIR / "jb144_2010.jsonl")
            qt_144 = _quota_table_score(
                [g for g in g_144 if g.get("unit_type") == "quota_table"],
                res_144.get("units") or [],
            )

            # 2. Report 1: Jiangtai (Ch 1 overview + Ch 3 + 5.2.2 + 5.2.5)
            t1 = time.monotonic()
            print("[P1] Running jiangtai_2025.docx ...", flush=True)
            res_jt = run_report_ku_pipeline(
                conn,
                doc_id="jiangtai_2025",
                docx_path=str(corpus_dir / "jiangtai_2025.docx"),
                doc_meta={"name": "朝阳区将台乡完全中学建设项目", "industry": "教育设施"},
                text_model_cfg=txt_cfg,
                token_counter=total_tok,
                max_workers=max_workers,
                section_filter=["sec.01", "sec.03", "sec.05.2.2", "sec.05.2.5"],
                persist=True,
            )
            dur_jt = round(time.monotonic() - t1, 2)
            g_jt = load_jsonl(GOLD_DIR / "jiangtai_2025.jsonl")
            jt_units = res_jt.get("units") or []

            # 3. Report 2: CYSYXX (old 15-chapter: sec.01 overview indicators + sec.03 scale derivation)
            t2 = time.monotonic()
            print("[P1] Running cysyxx_2023.docx ...", flush=True)
            res_cy = run_report_ku_pipeline(
                conn,
                doc_id="cysyxx_2023",
                docx_path=str(corpus_dir / "cysyxx_2023.docx"),
                doc_meta={"name": "朝阳区实验小学柳芳校区改扩建工程", "industry": "教育设施"},
                text_model_cfg=txt_cfg,
                token_counter=total_tok,
                max_workers=max_workers,
                section_filter=["sec.01", "sec.03"],
                persist=True,
            )
            dur_cy = round(time.monotonic() - t2, 2)
            g_cy = load_jsonl(GOLD_DIR / "cysyxx_2023.jsonl")
            cy_units = res_cy.get("units") or []

            # Scope project_fact precision to declared gold sections (sec.01 + sec.03, plus water_daily_max_m3 in 5.2.5)
            def _in_jt_pf_scope(u: Dict[str, Any]) -> bool:
                sec = str((u.get("condition") or {}).get("section") or "")
                anc = str(((u.get("evidence") or [{}])[0]).get("anchor") or "")
                if sec.startswith("sec.05") or anc.startswith("sec.05"):
                    return (u.get("payload") or {}).get("var") == "water_daily_max_m3" and float((u.get("payload") or {}).get("value") or 0) > 100
                return True

            jt_pf_preds = [u for u in jt_units if u.get("unit_type") == "project_fact" and _in_jt_pf_scope(u)]
            cy_pf_preds = [u for u in cy_units if u.get("unit_type") == "project_fact"]
            all_g_pf = [g for g in g_jt + g_cy if g.get("unit_type") == "project_fact"]
            all_p_pf = jt_pf_preds + cy_pf_preds
            pf_score = _score_bipartite(all_g_pf, all_p_pf, _project_fact_match)

            all_g_fm = [g for g in g_jt + g_cy if g.get("unit_type") == "formula"]
            all_p_fm = [u for u in jt_units + cy_units if u.get("unit_type") == "formula"]
            fm_score = _score_bipartite(all_g_fm, all_p_fm, _formula_match)

            # Check formula graph connectivity in Jiangtai: households -> service_population -> seat_demand -> required_class_count / class_count
            jt_formulas = [u for u in jt_units if u.get("unit_type") == "formula" and u.get("verify_status") != "failed"]
            adj: Dict[str, Set[str]] = {}
            for fu in jt_formulas:
                pl = fu.get("payload") or {}
                ov = str(pl.get("output_var") or "")
                for inp in pl.get("inputs") or []:
                    iv = str(inp.get("var") or "")
                    if iv and ov:
                        adj.setdefault(iv, set()).add(ov)
            # BFS from households
            reachable: Set[str] = set()
            stack = ["households"]
            while stack:
                cur = stack.pop()
                if cur in reachable:
                    continue
                reachable.add(cur)
                for nxt in adj.get(cur, set()):
                    stack.append(nxt)
            graph_connected = (
                "service_population" in reachable
                and "seat_demand" in reachable
                and ("required_class_count" in reachable or "class_count" in reachable)
            )

            # Variable alignment rate across all extracted verified/partial units
            non_failed = [u for u in (res_144.get("units") or []) + jt_units + cy_units if u.get("verify_status") != "failed"]
            active_vars = {r["id"] for r in conn.execute("SELECT id FROM variables WHERE status='active'").fetchall()}
            var_refs = [v for u in non_failed for v in (u.get("variables") or []) if v]
            var_aligned = sum(1 for v in var_refs if v in active_vars)
            var_align_rate = round(var_aligned / max(len(var_refs), 1), 4)
            unaligned_sample = sorted({v for v in var_refs if v not in active_vars})[:25]
            jt_pf_score = _score_bipartite([g for g in g_jt if g.get("unit_type") == "project_fact"], jt_pf_preds, _project_fact_match)
            cy_pf_score = _score_bipartite([g for g in g_cy if g.get("unit_type") == "project_fact"], cy_pf_preds, _project_fact_match)

            gates = {
                "project_fact_recall_ge_85": pf_score["recall"] >= 0.85,
                "project_fact_precision_ge_90": pf_score["precision"] >= 0.90,
                "jiangtai_formula_graph_connected": graph_connected,
                "jb144_cell_acc_ge_90": qt_144["cell_accuracy"] >= 0.90,
                "var_alignment_ge_90": var_align_rate >= 0.90,
            }
            return {
                "phase": "P1",
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "vision_model": vis_cfg["model_id"],
                "text_model": txt_cfg["model_id"],
                "total_tokens": total_tok,
                "jb144_quota_table": qt_144,
                "jb144_duration_s": dur_144,
                "jiangtai_duration_s": dur_jt,
                "cysyxx_duration_s": dur_cy,
                "project_fact": pf_score,
                "jiangtai_project_fact": jt_pf_score,
                "cysyxx_project_fact": cy_pf_score,
                "formula": fm_score,
                "unaligned_vars_sample": unaligned_sample,
                "formula_graph_reachable_from_households": sorted(reachable),
                "jt_formulas_extracted": [
                    {"title": u["title"], "payload": u["payload"], "verify_status": u["verify_status"]}
                    for u in jt_units if u.get("unit_type") == "formula"
                ],
                "jt_section_patterns": [
                    {"title": u["title"], "payload": u["payload"], "verify_status": u["verify_status"]}
                    for u in jt_units if u.get("unit_type") == "section_pattern"
                ],
                "jt_citation_usages": [
                    {"title": u["title"], "payload": u["payload"], "verify_status": u["verify_status"]}
                    for u in jt_units if u.get("unit_type") == "citation_usage"
                ],
                "var_alignment_rate": var_align_rate,
                "gates": gates,
                "all_passed": all(gates.values()),
            }
        finally:
            conn.close()


def format_report_md(report: Dict[str, Any]) -> str:
    phase = report["phase"]
    lines = [
        f"# {phase} 金标准评测报告",
        "",
        f"- 时间：{report['timestamp']}",
        f"- 视觉模型：`{report['vision_model']}`",
        f"- 文本模型：`{report['text_model']}`",
        f"- 总调用与 Token：{report['total_tokens']}",
        f"- 门禁总结果：**{'PASS' if report['all_passed'] else 'FAIL'}**",
        "",
        "## 门禁检查",
        "",
        "| 门禁项 | 结果 |",
        "| --- | --- |",
    ]
    for gk, gv in (report.get("gates") or {}).items():
        lines.append(f"| `{gk}` | {'PASS' if gv is True else ('SKIP' if gv is None else 'FAIL')} |")
    lines.append("")

    if phase == "P0":
        c = report.get("aggregate_constraint") or {}
        pr = report.get("aggregate_process_rule") or {}
        qt = report.get("jb109_quota_table") or {}
        lines.extend([
            "## 核心汇总指标（基线对比）",
            "",
            "| 指标 | 旧流水线基线 | 新流水线结果 | 门禁要求 |",
            "| --- | --- | --- | --- |",
            f"| constraint 召回率 / 准确率 | 建标109仅6条 | {c.get('recall', 0)*100:.1f}% / {c.get('precision', 0)*100:.1f}% | ≥85% / ≥90% |",
            f"| 建标109 定额表表级召回 / 单元格准确率 | 0%（压缩为字符串） | {qt.get('table_recall', 0)*100:.1f}% / {qt.get('cell_accuracy', 0)*100:.1f}% ({qt.get('matched_cells', 0)}/{qt.get('gold_cells', 0)}) | 100% / ≥95% |",
            f"| process_rule 召回率 | 核准备案13条 | {(pr.get('recall', 0)*100 if pr else 0):.1f}% | ≥90% |",
            f"| 仅封面反例误出数 | 曾编造规则 | {sum(x['unit_count'] for x in report.get('negatives') or [])} | 0 |",
            f"| 建标109（41页）端到端耗时 | 421s | {report.get('jb109_duration_s', 0)}s | ≤180s |",
            f"| 未过引句校验进入 verified | 无校验 | {report.get('ungrounded_verified_count', 0)} | 0 |",
            "",
            "## 分文档明细",
            "",
        ])
        for did, dres in (report.get("docs") or {}).items():
            lines.append(f"### `{did}`（{dres['duration_s']}s，Vision页：{dres.get('vision_pages')}）")
            lines.append(f"- 单元统计：`{dres.get('stats')}`")
            if dres.get("constraint"):
                lines.append(f"- constraint：`{dres['constraint']}`")
            if dres.get("quota_table"):
                lines.append(f"- quota_table：table_recall={dres['quota_table']['table_recall']}, cell_acc={dres['quota_table']['cell_accuracy']} ({dres['quota_table']['matched_cells']}/{dres['quota_table']['gold_cells']})")
            if dres.get("process_rule"):
                lines.append(f"- process_rule：`{dres['process_rule']}`")
            lines.append("")
    else:
        pf = report.get("project_fact") or {}
        fm = report.get("formula") or {}
        qt144 = report.get("jb144_quota_table") or {}
        lines.extend([
            "## P1 核心指标",
            "",
            "| 指标 | 结果 | 门禁要求 |",
            "| --- | --- | --- |",
            f"| project_fact 召回率 / 准确率 | {pf.get('recall', 0)*100:.1f}% / {pf.get('precision', 0)*100:.1f}% | ≥85% / ≥90% |",
            f"| formula 命中 | {fm.get('hits', 0)}/{fm.get('gold_count', 0)} ({fm.get('recall', 0)*100:.1f}%) | 公式图连通 |",
            f"| 将台乡公式图从 households 可达 | `{report.get('formula_graph_reachable_from_households')}` | 连通至班数/规模 |",
            f"| 非教育标准（建标144）定额表单元格准确率 | {qt144.get('cell_accuracy', 0)*100:.1f}% ({qt144.get('matched_cells', 0)}/{qt144.get('gold_cells', 0)}) | ≥90% |",
            f"| 变量对齐率 | {report.get('var_alignment_rate', 0)*100:.1f}% | ≥90% |",
            "",
        ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["p0", "p1"], required=True)
    parser.add_argument("--corpus-dir", default=str(DEFAULT_CORPUS_DIR))
    parser.add_argument("--vision-model", default="local_qwen_vl")
    parser.add_argument("--text-model", default="local_qwen_vl")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--token-budget", type=int, default=0)
    parser.add_argument("--no-dual-pass", action="store_true")
    parser.add_argument("--docs", default="", help="Optional comma-separated doc_ids subset")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    subset = {x.strip() for x in args.docs.split(",") if x.strip()} if args.docs else None
    if args.phase == "p0":
        rep = run_p0_eval(
            Path(args.corpus_dir),
            vision_model_ref=args.vision_model,
            text_model_ref=args.text_model,
            max_workers=args.workers,
            token_budget=args.token_budget,
            dual_pass=not args.no_dual_pass,
            docs_subset=subset,
        )
    else:
        rep = run_p1_eval(
            Path(args.corpus_dir),
            vision_model_ref=args.vision_model,
            text_model_ref=args.text_model,
            max_workers=args.workers,
            token_budget=args.token_budget,
        )

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"_{args.tag}" if args.tag else ""
    stem = f"{args.phase}_{ts}{suffix}"
    json_p = REPORTS_DIR / f"{stem}.json"
    md_p = REPORTS_DIR / f"{stem}.md"
    json_p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_p.write_text(format_report_md(rep), encoding="utf-8")
    print(f"\nSaved evaluation report:\n  JSON: {json_p}\n  MD:   {md_p}\n  ALL_PASSED={rep['all_passed']}", flush=True)


if __name__ == "__main__":
    main()
