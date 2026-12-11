"""
Downstream Query APIs for Module 2 (立项推演) and Module 3 (报告写作) & KU Review Queue (Section 10).

Endpoints (mounted in `server.py` and exposed via plugin RPC/HTTP with RBAC):
- `/v1/knowledge/quota/lookup`
- `/v1/knowledge/constraints`
- `/v1/knowledge/formulas/graph`
- `/v1/knowledge/facts/benchmark`
- `/v1/knowledge/sections/pattern`
- `/v1/knowledge/citations/recommend`
- `/v1/knowledge/units/list`, `get`, `review`, `update`
"""
from __future__ import annotations

import json
import math
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from db import utc_now
from knowledge_schema import (
    normalize_fullwidth,
    normalize_unit,
    parse_numeric_value,
)
from variables import VariableResolver, format_variable_row


def format_ku_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    return {
        "id": d["id"],
        "unit_type": d["unit_type"],
        "doc_kind": d["doc_kind"],
        "doc_id": d["doc_id"],
        "title": d["title"],
        "variables": json.loads(d.get("variables_json") or "[]"),
        "condition": json.loads(d.get("condition_json") or "{}"),
        "payload": json.loads(d.get("payload_json") or "{}"),
        "evidence": json.loads(d.get("evidence_json") or "[]"),
        "confidence": float(d.get("confidence") or 0.0),
        "verify_status": d.get("verify_status") or "partial",
        "verify_notes": json.loads(d.get("verify_notes_json") or "[]"),
        "review_status": d.get("review_status") or "pending",
        "conflict_ids": json.loads(d.get("conflict_ids_json") or "[]"),
        "extractor_id": d.get("extractor_id") or "",
        "extractor_version": int(d.get("extractor_version") or 1),
        "model_id": d.get("model_id") or "",
        "prompt_hash": d.get("prompt_hash") or "",
        "created_at": d.get("created_at") or "",
        "updated_at": d.get("updated_at") or "",
    }


def _collect_formula_referenced_vars(conn: sqlite3.Connection) -> Set[str]:
    """Return set of variable IDs referenced in verified/partial formulas (used for downstream-impact sorting)."""
    rows = conn.execute(
        "SELECT payload_json, variables_json FROM knowledge_units WHERE unit_type='formula' AND verify_status != 'failed' AND review_status != 'rejected'"
    ).fetchall()
    out: Set[str] = set()
    for r in rows:
        for v in json.loads(r["variables_json"] or "[]"):
            if v:
                out.add(str(v))
        pl = json.loads(r["payload_json"] or "{}")
        if pl.get("output_var"):
            out.add(str(pl["output_var"]))
        for inp in pl.get("inputs") or []:
            if isinstance(inp, dict) and inp.get("var"):
                out.add(str(inp["var"]))
    return out


def _doc_meta_map(conn: sqlite3.Connection) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    stds = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, name, code, code_norm, status, superseded_by, industry, region, school_stage FROM standards"
        ).fetchall()
    }
    reps = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, name, industry, region, project_nature, archived, space_type, space_id, owner_user FROM history_reports"
        ).fetchall()
    }
    return stds, reps


def _match_condition(cond: Dict[str, Any], ctx: Dict[str, Any]) -> Tuple[str, str]:
    """
    Evaluate whether a unit's condition matches query `ctx` (`region`, `industry`, `stage`, `build_type`, `scale`).
    Returns (applicability: 'applicable'|'uncertain'|'not_applicable', reason).
    """
    if not isinstance(cond, dict) or not ctx:
        return "applicable", "通用适用"

    reasons: List[str] = []
    uncertain = False

    for field, label in (("region", "地域"), ("industry", "行业"), ("stage", "学段/业态"), ("build_type", "建设性质")):
        c_vals = cond.get(field) or []
        if isinstance(c_vals, str):
            c_vals = [c_vals] if c_vals else []
        c_vals = [str(x).strip() for x in c_vals if str(x).strip() and str(x).strip() not in ("通用", "全国")]
        q_val = str(ctx.get(field) or "").strip()
        if not c_vals:
            continue
        if not q_val:
            uncertain = True
            reasons.append(f"条文限定{label}={','.join(c_vals)}，查询未提供")
            continue
        if any(q_val in cv or cv in q_val for cv in c_vals):
            reasons.append(f"{label}匹配({q_val})")
        else:
            return "not_applicable", f"{label}不匹配：条文限定 {','.join(c_vals)}，项目为 {q_val}"

    scale_cond = cond.get("scale")
    if isinstance(scale_cond, dict) and scale_cond.get("var"):
        svar = str(scale_cond["var"])
        q_scale = ctx.get("scale") if isinstance(ctx.get("scale"), dict) else {}
        qv = parse_numeric_value(q_scale.get(svar) if svar in q_scale else ctx.get(svar))
        if qv is None:
            uncertain = True
            reasons.append(f"条文限定规模变量 {svar}，查询未提供")
        else:
            smin = parse_numeric_value(scale_cond.get("min"))
            smax = parse_numeric_value(scale_cond.get("max"))
            svals = scale_cond.get("values")
            if isinstance(svals, list) and svals:
                pvals = [parse_numeric_value(x) for x in svals if parse_numeric_value(x) is not None]
                if pvals and not any(math.isclose(qv, pv, rel_tol=0.01) for pv in pvals):
                    return "not_applicable", f"规模 {svar}={qv} 不在 {pvals} 中"
            if smin is not None and qv < smin:
                return "not_applicable", f"规模 {svar}={qv} < {smin}"
            if smax is not None and qv > smax:
                return "not_applicable", f"规模 {svar}={qv} > {smax}"
            reasons.append(f"规模匹配({svar}={qv})")

    if uncertain:
        return "uncertain", "；".join(reasons)
    return "applicable", ("；".join(reasons) or "条件匹配")


def _norm_dim_token(v: Any) -> str:
    s = normalize_fullwidth(str(v or "")).strip().lower()
    s = s.replace(" ", "")
    return s


def lookup_quota(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """`/v1/knowledge/quota/lookup`: Look up (or linearly interpolate) a value from verified `quota_table` KUs."""
    raw_var = str(body.get("measure_var") or body.get("var") or "").strip()
    dims_q = body.get("dims") if isinstance(body.get("dims"), dict) else {}
    ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
    include_partial = bool(body.get("include_partial", False))

    if not raw_var:
        raise ValueError("缺少 measure_var")

    resolver = VariableResolver(conn)
    measure_var = resolver.resolve_deterministic(raw_var) or raw_var

    statuses = ("verified", "partial") if include_partial else ("verified",)
    ph = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM knowledge_units WHERE unit_type='quota_table' AND verify_status IN ({ph}) AND review_status != 'rejected'",
        statuses,
    ).fetchall()
    stds, _ = _doc_meta_map(conn)

    hits: List[Dict[str, Any]] = []
    for r in rows:
        ku = format_ku_row(r)
        std = stds.get(ku["doc_id"], {})
        if std and std.get("status") == "repealed":
            continue
        pl = ku["payload"]
        measures = pl.get("measures") or []
        m_obj = None
        for m in measures:
            if isinstance(m, dict) and (m.get("key") == measure_var or m.get("key") == raw_var):
                m_obj = m
                break
        if m_obj is None:
            continue
        m_key = m_obj["key"]
        app_status, app_reason = _match_condition(ku.get("condition") or {}, ctx)
        if app_status == "not_applicable":
            continue

        cells = [c for c in (pl.get("cells") or []) if isinstance(c, dict) and c.get("measure") == m_key]
        if not cells:
            continue

        # Separate numeric scale dim (eligible for interpolation) from categorical dims
        cat_dims: Dict[str, str] = {}
        num_dims: Dict[str, float] = {}
        for dk, dv in dims_q.items():
            pn = parse_numeric_value(dv)
            if pn is not None and not isinstance(dv, bool):
                num_dims[dk] = pn
            else:
                cat_dims[dk] = _norm_dim_token(dv)

        # Filter cells by categorical dims
        filtered: List[Dict[str, Any]] = []
        for c in cells:
            cd = c.get("dims") or {}
            ok = True
            for ck, cv_norm in cat_dims.items():
                if not cv_norm:
                    continue
                if ck in cd:
                    c_norm = _norm_dim_token(cd[ck])
                    if cv_norm != c_norm and cv_norm not in c_norm and c_norm not in cv_norm:
                        ok = False
                        break
                else:
                    # Check across all cell dim values if caller used slightly different dim key name
                    all_c_vals = [_norm_dim_token(x) for x in cd.values()]
                    if not any(cv_norm == av or cv_norm in av or av in cv_norm for av in all_c_vals):
                        ok = False
                        break
            if ok:
                filtered.append(c)

        if not filtered:
            continue

        # Try exact numeric dim match first
        exact_matches: List[Dict[str, Any]] = []
        for c in filtered:
            cd = c.get("dims") or {}
            ok_num = True
            for nk, nv in num_dims.items():
                cv = parse_numeric_value(cd.get(nk))
                if cv is None:
                    # Check any numeric dim in cell
                    cnums = [parse_numeric_value(x) for x in cd.values() if parse_numeric_value(x) is not None]
                    if not any(math.isclose(nv, cn, rel_tol=1e-4) for cn in cnums):
                        ok_num = False
                        break
                elif not math.isclose(nv, cv, rel_tol=1e-4):
                    ok_num = False
                    break
            if ok_num:
                exact_matches.append(c)

        if exact_matches:
            c0 = exact_matches[0]
            hits.append(
                {
                    "unit_id": ku["id"],
                    "doc_id": ku["doc_id"],
                    "standard_name": std.get("name", ""),
                    "standard_code": std.get("code", ""),
                    "table_id": pl.get("table_id") or "",
                    "title": ku["title"],
                    "measure": m_key,
                    "unit": m_obj.get("unit") or "",
                    "value": c0["value"],
                    "matched_dims": c0.get("dims") or {},
                    "interpolated": False,
                    "interpolation_note": "",
                    "applicability": app_status,
                    "applicability_reason": app_reason,
                    "notes": pl.get("notes") or [],
                    "evidence": ku["evidence"],
                }
            )
            continue

        # Linear interpolation on single numeric scale dimension when exact match not found
        if len(num_dims) == 1:
            nk, qx = next(iter(num_dims.items()))
            pts: List[Tuple[float, float, Dict[str, Any]]] = []
            for c in filtered:
                cd = c.get("dims") or {}
                xv = parse_numeric_value(cd.get(nk))
                if xv is None:
                    for dv in cd.values():
                        pv = parse_numeric_value(dv)
                        if pv is not None:
                            xv = pv
                            break
                yv = parse_numeric_value(c.get("value"))
                if xv is not None and yv is not None:
                    pts.append((xv, yv, cd))
            pts.sort(key=lambda t: t[0])
            lower = [p for p in pts if p[0] <= qx]
            upper = [p for p in pts if p[0] >= qx]
            if lower and upper:
                x1, y1, d1 = lower[-1]
                x2, y2, d2 = upper[0]
                if x2 > x1:
                    val_interp = round(y1 + (y2 - y1) * (qx - x1) / (x2 - x1), 4)
                    hits.append(
                        {
                            "unit_id": ku["id"],
                            "doc_id": ku["doc_id"],
                            "standard_name": std.get("name", ""),
                            "standard_code": std.get("code", ""),
                            "table_id": pl.get("table_id") or "",
                            "title": ku["title"],
                            "measure": m_key,
                            "unit": m_obj.get("unit") or "",
                            "value": val_interp,
                            "matched_dims": {**d1, nk: qx},
                            "interpolated": True,
                            "interpolation_note": f"按 {nk}={x1}({y1}) 与 {nk}={x2}({y2}) 线性插值测算",
                            "applicability": app_status,
                            "applicability_reason": app_reason,
                            "notes": pl.get("notes") or [],
                            "evidence": ku["evidence"],
                        }
                    )

    return {
        "measure_var": measure_var,
        "dims": dims_q,
        "total": len(hits),
        "items": hits,
    }


STRENGTH_ORDER = {"mandatory": 0, "shall": 1, "should": 2, "may": 3}


def query_constraints(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """`/v1/knowledge/constraints`: Applicable constraints sorted by strength, classified into applicable/uncertain/not_applicable."""
    raw_vars = body.get("variables") or []
    if isinstance(raw_vars, str):
        raw_vars = [raw_vars] if raw_vars else []
    ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
    include_partial = bool(body.get("include_partial", False))

    resolver = VariableResolver(conn)
    target_vars = {resolver.resolve_deterministic(v) or v for v in raw_vars if v}

    statuses = ("verified", "partial") if include_partial else ("verified",)
    ph = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM knowledge_units WHERE unit_type='constraint' AND verify_status IN ({ph}) AND review_status != 'rejected'",
        statuses,
    ).fetchall()
    stds, _ = _doc_meta_map(conn)

    applicable: List[Dict[str, Any]] = []
    uncertain: List[Dict[str, Any]] = []
    not_applicable: List[Dict[str, Any]] = []

    for r in rows:
        ku = format_ku_row(r)
        pl = ku["payload"]
        var_id = str(pl.get("var") or "")
        if target_vars and var_id not in target_vars and not (set(ku["variables"]) & target_vars):
            continue
        std = stds.get(ku["doc_id"], {})
        if std and std.get("status") == "repealed":
            continue
        status_app, reason = _match_condition(ku.get("condition") or {}, ctx)
        item = {
            **ku,
            "standard_name": std.get("name", ""),
            "standard_code": std.get("code", ""),
            "applicability": status_app,
            "applicability_reason": reason,
        }
        if status_app == "applicable":
            applicable.append(item)
        elif status_app == "uncertain":
            uncertain.append(item)
        else:
            not_applicable.append(item)

    def sort_key(x: Dict[str, Any]) -> Tuple[int, str]:
        st = str((x.get("payload") or {}).get("strength") or "shall")
        return (STRENGTH_ORDER.get(st, 9), str(x.get("title") or ""))

    applicable.sort(key=sort_key)
    uncertain.sort(key=sort_key)
    not_applicable.sort(key=sort_key)

    return {
        "total_applicable": len(applicable),
        "applicable": applicable,
        "uncertain": uncertain,
        "not_applicable": not_applicable,
    }


def query_formula_graph(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """`/v1/knowledge/formulas/graph`: Build directed variable dependency graph and identify required input leaf nodes."""
    raw_target = str(body.get("target_var") or "").strip()
    ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
    include_partial = bool(body.get("include_partial", True))

    resolver = VariableResolver(conn)
    target_var = resolver.resolve_deterministic(raw_target) or raw_target if raw_target else ""

    statuses = ("verified", "partial") if include_partial else ("verified",)
    ph = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM knowledge_units WHERE unit_type='formula' AND verify_status IN ({ph}) AND review_status != 'rejected'",
        statuses,
    ).fetchall()

    edges: List[Dict[str, Any]] = []
    by_output: Dict[str, List[Dict[str, Any]]] = {}
    all_vars: Set[str] = set()
    for r in rows:
        ku = format_ku_row(r)
        app_status, _ = _match_condition(ku.get("condition") or {}, ctx)
        if app_status == "not_applicable":
            continue
        pl = ku["payload"]
        ovar = str(pl.get("output_var") or "").strip()
        inps = [str(x.get("var") or "").strip() for x in (pl.get("inputs") or []) if isinstance(x, dict) and x.get("var")]
        if not ovar or not inps:
            continue
        edge = {
            "unit_id": ku["id"],
            "doc_kind": ku["doc_kind"],
            "doc_id": ku["doc_id"],
            "title": ku["title"],
            "output_var": ovar,
            "inputs": inps,
            "expr": pl.get("expr") or "",
            "output_unit": pl.get("output_unit") or "",
            "rounding": pl.get("rounding") or "none",
            "verify_status": ku["verify_status"],
            "evidence": ku["evidence"],
        }
        edges.append(edge)
        by_output.setdefault(ovar, []).append(edge)
        all_vars.add(ovar)
        all_vars.update(inps)

    # If target_var given, walk backward to find subgraph needed to compute target_var
    selected_edges: List[Dict[str, Any]] = []
    visited_vars: Set[str] = set()
    if target_var:
        stack = [target_var]
        seen_edge_ids: Set[str] = set()
        while stack:
            cur = stack.pop()
            if cur in visited_vars:
                continue
            visited_vars.add(cur)
            for ed in by_output.get(cur, []):
                if ed["unit_id"] not in seen_edge_ids:
                    seen_edge_ids.add(ed["unit_id"])
                    selected_edges.append(ed)
                for iv in ed["inputs"]:
                    if iv not in visited_vars:
                        stack.append(iv)
    else:
        selected_edges = edges
        visited_vars = all_vars

    computed_vars = {e["output_var"] for e in selected_edges}
    leaf_inputs = sorted(v for v in visited_vars if v not in computed_vars)
    nodes = []
    for vid in sorted(visited_vars):
        vmeta = resolver.by_id.get(vid, {})
        nodes.append(
            {
                "id": vid,
                "name_zh": vmeta.get("name_zh") or vid,
                "unit": vmeta.get("unit") or "",
                "is_required_input": vid in leaf_inputs,
                "is_target": vid == target_var,
            }
        )

    return {
        "target_var": target_var,
        "nodes": nodes,
        "edges": selected_edges,
        "required_inputs": leaf_inputs,
    }


def query_facts_benchmark(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """`/v1/knowledge/facts/benchmark`: Query historical project_fact benchmarks; refuse mean if < 3 samples."""
    raw_var = str(body.get("var") or "").strip()
    profile = body.get("profile") if isinstance(body.get("profile"), dict) else {}
    only_archived = bool(body.get("only_archived", False))
    include_partial = bool(body.get("include_partial", True))

    resolver = VariableResolver(conn)
    var_id = resolver.resolve_deterministic(raw_var) or raw_var if raw_var else ""

    statuses = ("verified", "partial") if include_partial else ("verified",)
    ph = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM knowledge_units WHERE unit_type='project_fact' AND doc_kind='report' AND verify_status IN ({ph}) AND review_status != 'rejected'",
        statuses,
    ).fetchall()
    _, reps = _doc_meta_map(conn)

    samples: List[Dict[str, Any]] = []
    numeric_vals: List[float] = []
    ind_filter = str(profile.get("industry") or "").strip()
    btype_filter = str(profile.get("build_type") or "").strip()

    for r in rows:
        ku = format_ku_row(r)
        pl = ku["payload"]
        if var_id and pl.get("var") != var_id:
            continue
        rep = reps.get(ku["doc_id"], {})
        if only_archived and not rep.get("archived"):
            continue
        if ind_filter and rep.get("industry") and ind_filter not in str(rep.get("industry")):
            continue
        if btype_filter and rep.get("project_nature") and btype_filter not in str(rep.get("project_nature")):
            continue
        vnum = parse_numeric_value(pl.get("value"))
        if vnum is not None:
            numeric_vals.append(vnum)
        samples.append(
            {
                "unit_id": ku["id"],
                "report_id": ku["doc_id"],
                "report_name": rep.get("name", ""),
                "industry": rep.get("industry", ""),
                "region": rep.get("region", ""),
                "project_nature": rep.get("project_nature", ""),
                "var": pl.get("var") or "",
                "value": pl.get("value"),
                "unit": pl.get("unit") or "",
                "basis": pl.get("basis") or ku["title"],
                "role": pl.get("role") or "input",
                "evidence": ku["evidence"],
            }
        )

    distinct_reports = len({s["report_id"] for s in samples})
    summary: Dict[str, Any] = {
        "sample_count": len(samples),
        "distinct_report_count": distinct_reports,
        "has_statistical_summary": distinct_reports >= 3 and len(numeric_vals) >= 3,
        "min": round(min(numeric_vals), 4) if numeric_vals else None,
        "max": round(max(numeric_vals), 4) if numeric_vals else None,
        "mean": round(sum(numeric_vals) / len(numeric_vals), 4) if (distinct_reports >= 3 and len(numeric_vals) >= 3) else None,
        "note": "" if distinct_reports >= 3 else "同类历史报告样本少于 3 份，不提供均值结论，仅列明细供参考",
    }
    return {"var": var_id, "summary": summary, "items": samples}


def query_section_patterns(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """`/v1/knowledge/sections/pattern`: Return section writing patterns (moves, variable-bound slots, tables, citations)."""
    canon = str(body.get("canonical_section") or "").strip()
    industry = str(body.get("industry") or "").strip()
    include_partial = bool(body.get("include_partial", True))

    statuses = ("verified", "partial") if include_partial else ("verified",)
    ph = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM knowledge_units WHERE unit_type='section_pattern' AND verify_status IN ({ph}) AND review_status != 'rejected'",
        statuses,
    ).fetchall()
    _, reps = _doc_meta_map(conn)

    items: List[Dict[str, Any]] = []
    for r in rows:
        ku = format_ku_row(r)
        pl = ku["payload"]
        sec = str(pl.get("canonical_section") or "")
        if canon and not sec.startswith(canon):
            continue
        rep = reps.get(ku["doc_id"], {})
        if industry and rep.get("industry") and industry not in str(rep.get("industry")):
            continue
        items.append({**ku, "report_name": rep.get("name", ""), "industry": rep.get("industry", "")})

    return {"canonical_section": canon, "total": len(items), "items": items}


def recommend_citations(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """`/v1/knowledge/citations/recommend`: Recommend active standard citations for a section, replacing repealed codes."""
    canon = str(body.get("canonical_section") or "").strip()
    claim_q = str(body.get("claim") or "").strip().lower()

    rows = conn.execute(
        "SELECT * FROM knowledge_units WHERE unit_type='citation_usage' AND verify_status != 'failed' AND review_status != 'rejected'"
    ).fetchall()
    stds, _ = _doc_meta_map(conn)
    std_by_norm: Dict[str, Dict[str, Any]] = {}
    for s in stds.values():
        cn = str(s.get("code_norm") or "").upper()
        if cn:
            std_by_norm[cn] = s

    # Also inspect supersession units in knowledge_units
    sup_map: Dict[str, str] = {}
    for sr in conn.execute("SELECT payload_json FROM knowledge_units WHERE unit_type='supersession' AND verify_status != 'failed'").fetchall():
        pl = json.loads(sr["payload_json"] or "{}")
        fc = str(pl.get("from_code") or "").strip()
        tc = str(pl.get("to_code") or "").strip()
        if fc and tc:
            sup_map[fc.upper().replace(" ", "")] = tc

    recs: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        ku = format_ku_row(r)
        pl = ku["payload"]
        sec = str(pl.get("section") or "")
        if canon and not sec.startswith(canon):
            continue
        claim = str(pl.get("claim") or "")
        if claim_q and claim_q not in claim.lower() and claim_q not in ku["title"].lower():
            continue
        code = str(pl.get("standard_code") or "").strip()
        clause = str(pl.get("clause_no") or "").strip()
        code_key = code.upper().replace(" ", "").replace("-", "").replace("—", "")
        matched_std = std_by_norm.get(code_key)

        status = "active"
        replacement = ""
        if matched_std:
            status = str(matched_std.get("status") or "active")
            replacement = str(matched_std.get("superseded_by") or "")
        if not replacement and code.upper().replace(" ", "") in sup_map:
            status = "repealed"
            replacement = sup_map[code.upper().replace(" ", "")]

        # If repealed and replacement exists, recommend replacement and note original as repealed
        rec_code = replacement if (status == "repealed" and replacement) else code
        if status == "repealed" and not replacement:
            # Do not recommend a repealed standard with no replacement
            continue

        key = f"{rec_code}|{clause}"
        if key not in recs:
            recs[key] = {
                "standard_code": rec_code,
                "clause_no": clause,
                "standard_name": (matched_std or {}).get("name", "") if rec_code == code else "",
                "status": "active",
                "replaced_repealed_code": code if rec_code != code else "",
                "section": sec,
                "claims": [claim] if claim else [],
                "usage_count": 1,
            }
        else:
            recs[key]["usage_count"] += 1
            if claim and claim not in recs[key]["claims"]:
                recs[key]["claims"].append(claim)

    ordered = sorted(recs.values(), key=lambda x: (-x["usage_count"], x["standard_code"]))
    return {"canonical_section": canon, "total": len(ordered), "items": ordered}


def list_knowledge_units(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """
    `/v1/knowledge/units/list`: Filter by doc_kind, doc_id, unit_type, verify_status, review_status, q.
    Sorts review queue by downstream impact: variables referenced by formula graph come first (P2 gate!).
    """
    doc_kind = str(body.get("doc_kind") or "").strip()
    doc_id = str(body.get("doc_id") or "").strip()
    unit_type = str(body.get("unit_type") or "").strip()
    verify_status = str(body.get("verify_status") or "").strip()
    review_status = str(body.get("review_status") or "").strip()
    q = str(body.get("q") or "").strip().lower()
    sort_mode = str(body.get("sort") or "impact").strip()
    limit = min(int(body.get("limit") or 500), 2000)

    clauses: List[str] = []
    params: List[Any] = []
    if doc_kind:
        clauses.append("doc_kind=?")
        params.append(doc_kind)
    if doc_id:
        clauses.append("doc_id=?")
        params.append(doc_id)
    if unit_type and unit_type != "all":
        clauses.append("unit_type=?")
        params.append(unit_type)
    if verify_status and verify_status != "all":
        clauses.append("verify_status=?")
        params.append(verify_status)
    if review_status and review_status != "all":
        clauses.append("review_status=?")
        params.append(review_status)

    sql = "SELECT * FROM knowledge_units"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    rows = conn.execute(sql, params).fetchall()
    items = [format_ku_row(r) for r in rows]

    if q:
        items = [
            x for x in items
            if q in x["title"].lower()
            or q in json.dumps(x["payload"], ensure_ascii=False).lower()
            or q in json.dumps(x["evidence"], ensure_ascii=False).lower()
            or any(q in v.lower() for v in x["variables"])
        ]

    # Enrich each unit with parent doc name/code & downstream impact score
    stds_map, reps_map = _doc_meta_map(conn)
    formula_vars = _collect_formula_referenced_vars(conn)
    for it in items:
        if it["doc_kind"] == "standard":
            dm = stds_map.get(it["doc_id"], {})
            it["doc_name"] = dm.get("name") or ""
            it["doc_code"] = dm.get("code") or ""
        else:
            dm = reps_map.get(it["doc_id"], {})
            it["doc_name"] = dm.get("name") or ""
            it["doc_code"] = ""
        hit_vars = [v for v in it["variables"] if v in formula_vars]
        impact = 0
        if hit_vars:
            impact += 100 + len(hit_vars) * 10
        if it["unit_type"] == "formula":
            impact += 80
        elif it["unit_type"] == "quota_table":
            impact += 60
        elif it["unit_type"] == "constraint" and (it["payload"] or {}).get("strength") == "mandatory":
            impact += 50
        if it["conflict_ids"]:
            impact += 40
        if it["verify_status"] == "partial":
            impact += 20
        it["downstream_impact_score"] = impact
        it["formula_referenced_vars"] = hit_vars

    if sort_mode == "page":
        items.sort(key=lambda x: (int(((x.get("evidence") or [{}])[0]).get("page") or 0), x["unit_type"], x["title"]))
    else:
        items.sort(key=lambda x: (-x["downstream_impact_score"], x["verify_status"] != "partial", x["unit_type"], x["title"]))

    # Summary counts by type & verify_status
    by_type: Dict[str, int] = {}
    by_verify: Dict[str, int] = {"verified": 0, "partial": 0, "failed": 0}
    for it in items:
        by_type[it["unit_type"]] = by_type.get(it["unit_type"], 0) + 1
        vs = it["verify_status"]
        by_verify[vs] = by_verify.get(vs, 0) + 1

    return {
        "total": len(items),
        "by_type": by_type,
        "by_verify": by_verify,
        "items": items[:limit],
    }


def get_knowledge_unit(conn: sqlite3.Connection, unit_id: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM knowledge_units WHERE id=?", (unit_id,)).fetchone()
    if not row:
        raise ValueError(f"知识单元不存在: {unit_id}")
    return {"ok": True, "unit": format_ku_row(row)}


def review_knowledge_unit(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(body.get("id") or body.get("unit_id") or "").strip()
    action = str(body.get("action") or body.get("review_status") or "").strip()
    if action in ("approve", "confirm", "confirmed"):
        new_status = "confirmed"
    elif action in ("reject", "rejected"):
        new_status = "rejected"
    elif action in ("pending", "reset"):
        new_status = "pending"
    else:
        raise ValueError(f"不支持的复核状态: {action}")

    row = conn.execute("SELECT * FROM knowledge_units WHERE id=?", (uid,)).fetchone()
    if not row:
        raise ValueError(f"知识单元不存在: {uid}")
    now = utc_now()
    # Note: human confirmation promotes partial -> verified ONLY if quote grounding didn't fail,
    # or if reviewer explicitly fixed/verified it via update_knowledge_unit
    with conn:
        conn.execute(
            "UPDATE knowledge_units SET review_status=?, updated_at=? WHERE id=?",
            (new_status, now, uid),
        )
    updated = conn.execute("SELECT * FROM knowledge_units WHERE id=?", (uid,)).fetchone()
    return {"ok": True, "unit": format_ku_row(updated)}


def batch_review_knowledge_units(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """Batch confirm/reject Knowledge Units by explicit `unit_ids` or by `(doc_kind, doc_id)` (defaults to verified & pending)."""
    action = str(body.get("action") or "confirm").strip()
    if action in ("approve", "confirm", "confirmed"):
        new_status = "confirmed"
    elif action in ("reject", "rejected"):
        new_status = "rejected"
    elif action in ("pending", "reset"):
        new_status = "pending"
    else:
        raise ValueError(f"不支持的复核状态: {action}")

    unit_ids = [str(x).strip() for x in (body.get("unit_ids") or []) if str(x).strip()]
    doc_kind = str(body.get("doc_kind") or "").strip()
    doc_id = str(body.get("doc_id") or "").strip()
    only_verified = bool(body.get("only_verified", True))
    now = utc_now()

    with conn:
        if unit_ids:
            ph = ",".join("?" for _ in unit_ids)
            cur = conn.execute(
                f"UPDATE knowledge_units SET review_status=?, updated_at=? WHERE id IN ({ph})",
                (new_status, now, *unit_ids),
            )
            updated_cnt = cur.rowcount
        elif doc_kind and doc_id:
            if only_verified:
                cur = conn.execute(
                    "UPDATE knowledge_units SET review_status=?, updated_at=? WHERE doc_kind=? AND doc_id=? AND verify_status='verified' AND review_status='pending'",
                    (new_status, now, doc_kind, doc_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE knowledge_units SET review_status=?, updated_at=? WHERE doc_kind=? AND doc_id=? AND verify_status != 'failed' AND review_status='pending'",
                    (new_status, now, doc_kind, doc_id),
                )
            updated_cnt = cur.rowcount
        else:
            raise ValueError("缺少 unit_ids 或 doc_kind + doc_id")
    return {"ok": True, "updated": int(updated_cnt or 0), "review_status": new_status}


def update_knowledge_unit(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(body.get("id") or body.get("unit_id") or "").strip()
    row = conn.execute("SELECT * FROM knowledge_units WHERE id=?", (uid,)).fetchone()
    if not row:
        raise ValueError(f"知识单元不存在: {uid}")
    cur = format_ku_row(row)
    title = str(body.get("title") or cur["title"]).strip()[:120]
    variables = body.get("variables") if isinstance(body.get("variables"), list) else cur["variables"]
    condition = body.get("condition") if isinstance(body.get("condition"), dict) else cur["condition"]
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else cur["payload"]
    evidence = body.get("evidence") if isinstance(body.get("evidence"), list) else cur["evidence"]
    review_status = str(body.get("review_status") or cur["review_status"])
    if review_status not in ("pending", "confirmed", "rejected"):
        review_status = cur["review_status"]
    now = utc_now()
    with conn:
        conn.execute(
            """
            UPDATE knowledge_units
            SET title=?, variables_json=?, condition_json=?, payload_json=?, evidence_json=?,
                review_status=?, updated_at=?
            WHERE id=?
            """,
            (
                title,
                json.dumps(variables, ensure_ascii=False),
                json.dumps(condition, ensure_ascii=False),
                json.dumps(payload, ensure_ascii=False),
                json.dumps(evidence, ensure_ascii=False),
                review_status,
                now,
                uid,
            ),
        )
    updated = conn.execute("SELECT * FROM knowledge_units WHERE id=?", (uid,)).fetchone()
    return {"ok": True, "unit": format_ku_row(updated)}

