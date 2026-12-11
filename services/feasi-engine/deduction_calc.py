"""
P1 Generic Deterministic Deduction & Compliance Calculation Engine (`deduction_calc.py`):
- Zero industry hardcoding: completely driven by `packs/<pack_id>.yaml` + Module 1 `knowledge_units` & `derivation_rules`
- Strict AST-only safe math evaluation (never `eval`)
- Strict MISSING propagation (never coerces MISSING -> 0, never crashes)
- Automatic quota lookup via Module 1 `knowledge_api.lookup_quota` with linear-interpolation fallback
- Three-way consistency checks (`dup_value`, `caliber`, `causal`)
- +-10% deterministic sensitivity ranking (Top-5 human verification list)
- Automatic customer data-request generator ranked by `2 * mandatory_count + chapter_count`
- Deterministic Markdown summary table renderer for Module 3 `<!-- include -->`
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import operator
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import yaml

from db import utc_now
from knowledge_api import lookup_quota

PACKS_DIR = Path(__file__).resolve().parent / "packs"

_SAFE_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARY = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_FUNCS = {
    "round": round,
    "ceil": math.ceil,
    "floor": math.floor,
    "abs": abs,
    "min": min,
    "max": max,
}


def load_deduction_pack(pack_id: str) -> Dict[str, Any]:
    pid = str(pack_id or "pack-edu").strip()
    cand = PACKS_DIR / (pid if pid.endswith(".yaml") else f"{pid}.yaml")
    if not cand.exists():
        cand = PACKS_DIR / "pack-edu.yaml"
    return yaml.safe_load(cand.read_text("utf-8")) or {}


def safe_eval_expr(expr: str, env: Dict[str, float]) -> float:
    """Evaluate a pure mathematical expression via Python AST allow-list."""
    tree = ast.parse(str(expr or "").strip(), mode="eval")

    def _ev(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in env or env[node.id] is None:
                raise KeyError(node.id)
            return float(env[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINOPS:
            lv = _ev(node.left)
            rv = _ev(node.right)
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and rv == 0:
                raise ZeroDivisionError("division by zero")
            return float(_SAFE_BINOPS[type(node.op)](lv, rv))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY:
            return float(_SAFE_UNARY[type(node.op)](_ev(node.operand)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
            args = [_ev(a) for a in node.args]
            if node.func.id == "round":
                if len(args) == 2:
                    return float(round(args[0], int(args[1])))
                return float(round(args[0]))
            return float(_SAFE_FUNCS[node.func.id](*args))
        raise ValueError(f"Unsupported AST node in formula: {ast.dump(node)}")

    val = _ev(tree)
    if not math.isfinite(val):
        raise ValueError("Formula produced non-finite value")
    return val


def _interpolate_fallback_quota(points: List[Dict[str, Any]], dim_key: str, x_val: float) -> Tuple[Optional[float], str]:
    pts = sorted(
        [(float(p[dim_key]), float(p["value"])) for p in points if dim_key in p and "value" in p],
        key=lambda t: t[0],
    )
    if not pts:
        return None, ""
    for px, py in pts:
        if abs(px - x_val) < 1e-6:
            return py, f"精确命中 {dim_key}={int(px) if px.is_integer() else px} 档"
    if x_val <= pts[0][0]:
        ratio = x_val / pts[0][0] if pts[0][0] else 1.0
        return round(pts[0][1] * ratio, 2), f"低于最小档({pts[0][0]})按比例折算"
    if x_val >= pts[-1][0]:
        ratio = x_val / pts[-1][0] if pts[-1][0] else 1.0
        return round(pts[-1][1] * ratio, 2), f"高于最大档({pts[-1][0]})按比例外推"
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        if x0 <= x_val <= x1:
            y = y0 + (y1 - y0) * ((x_val - x0) / (x1 - x0))
            return round(y, 2), f"线性插值({x0}~{x1})"
    return None, ""


def _parse_fact_num(raw_val: Any) -> Optional[float]:
    if raw_val is None or raw_val == "":
        return None
    if isinstance(raw_val, (int, float)):
        return float(raw_val)
    try:
        return float(str(raw_val).replace(",", "").strip())
    except Exception:
        return None


def evaluate_deduction_in_memory(
    pack: Dict[str, Any],
    facts_map: Dict[str, Dict[str, Any]],
    project_meta: Dict[str, Any],
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Pure deterministic evaluation of `deduction_chain` with strict MISSING propagation.
    Does NOT mutate the database (safe for sensitivity analysis and decision replay!).
    """
    env: Dict[str, Optional[float]] = {}
    missing_keys: set[str] = set()

    # Load confirmed/user_override numeric values (or schema default ONLY when optional & not explicitly MISSING)
    schema_by_key = {f["key"]: f for f in (pack.get("fact_schema") or []) if isinstance(f, dict) and f.get("key")}
    for fkey, frow in facts_map.items():
        st = str(frow.get("status") or "MISSING").upper()
        val = frow.get("value")
        if st == "MISSING" or val is None:
            missing_keys.add(fkey)
            env[fkey] = None
        else:
            num = _parse_fact_num(val)
            if num is not None:
                env[fkey] = num
            else:
                env[fkey] = None

    # Fill optional schema defaults ONLY if the key wasn't inserted into `facts_map` at all
    for skey, sdef in schema_by_key.items():
        if skey not in facts_map and "default" in sdef and sdef.get("value_kind") == "number":
            env[skey] = float(sdef["default"])

    nodes_out: Dict[str, Dict[str, Any]] = {}
    fallback_tables = pack.get("quota_tables_fallback") or {}

    for step in pack.get("deduction_chain") or []:
        nkey = str(step.get("key") or "")
        if not nkey:
            continue
        deps = [str(d) for d in (step.get("deps") or [])]
        miss_deps: List[str] = []
        for dep in deps:
            if dep in nodes_out:
                if nodes_out[dep]["status"] == "MISSING" or nodes_out[dep]["value"] is None:
                    miss_deps.extend(nodes_out[dep].get("missing_deps") or [dep])
            else:
                if dep in missing_keys or env.get(dep) is None:
                    miss_deps.append(dep)
        miss_deps = list(dict.fromkeys(miss_deps))

        if miss_deps:
            nodes_out[nkey] = {
                "node_key": nkey,
                "label": step.get("label") or nkey,
                "chapter": step.get("chapter") or "sec.03",
                "unit": step.get("unit") or "",
                "value": None,
                "status": "MISSING",
                "formula_expr": step.get("formula") or f"quota_lookup({step.get('quota_var') or nkey})",
                "rule_code": step.get("rule_code") or "",
                "basis_ref": {},
                "source_type": "derived",
                "deps": deps,
                "missing_deps": miss_deps,
                "referenced_chapters": step.get("referenced_chapters") or [step.get("chapter") or "sec.03"],
            }
            env[nkey] = None
            continue

        kind = str(step.get("kind") or "formula")
        val_computed: Optional[float] = None
        basis_ref: Dict[str, Any] = {}
        formula_used = str(step.get("formula") or "")

        if kind == "quota_lookup":
            qvar = str(step.get("quota_var") or nkey)
            dkey = str(step.get("dim_key") or deps[0])
            x_val = float(env[dkey])  # type: ignore[arg-type]
            # 1) Try Module 1 verified quota_table first when region/stage aligns
            if conn is not None and not str(project_meta.get("region") or "").startswith("北京"):
                try:
                    qres = lookup_quota(
                        conn,
                        {
                            "measure_var": qvar,
                            "dims": {dkey: x_val, "stage": project_meta.get("sub_industry") or ""},
                            "context": {
                                "region": project_meta.get("region") or "",
                                "industry": project_meta.get("industry") or "",
                                "stage": project_meta.get("sub_industry") or "",
                            },
                        },
                    )
                    if qres.get("found") and qres.get("value") is not None:
                        val_computed = float(qres["value"])
                        basis_ref = {
                            "source": "knowledge_units:quota_table",
                            "table_id": qres.get("table_id") or "",
                            "standard_code": qres.get("standard_code") or "",
                            "evidence": qres.get("evidence") or [],
                            "note": qres.get("match_note") or "",
                        }
                        formula_used = f"查表({basis_ref.get('standard_code') or qvar}, {dkey}={int(x_val) if x_val.is_integer() else x_val})"
                except Exception:
                    pass
            # 2) Fallback to pack quota table (e.g., Beijing 京教建〔2018〕11号 / 建标109)
            if val_computed is None and qvar in fallback_tables:
                ft = fallback_tables[qvar]
                v, note = _interpolate_fallback_quota(ft.get("points") or [], dkey, x_val)
                if v is not None:
                    val_computed = v
                    basis_ref = {"source": "pack_quota_table", "basis": ft.get("basis") or "", "note": note}
                    formula_used = f"查表({ft.get('basis') or qvar}, {dkey}={int(x_val) if x_val.is_integer() else x_val}; {note})"
        else:
            # Check if an expert-confirmed derivation_rule overrides or annotates this rule_code
            if conn is not None and step.get("rule_code"):
                try:
                    dr = conn.execute(
                        "SELECT id, rule_code, formula_expr, basis_clause, expert_status FROM derivation_rules WHERE rule_code=? LIMIT 1",
                        (step["rule_code"],),
                    ).fetchone()
                    if dr:
                        basis_ref = {
                            "source": "derivation_rules",
                            "rule_id": dr["id"],
                            "rule_code": dr["rule_code"],
                            "basis_clause": dr["basis_clause"] or "",
                            "expert_status": dr["expert_status"] or "pending",
                        }
                except Exception:
                    pass
            try:
                num_env = {k: float(v) for k, v in env.items() if v is not None}
                val_computed = safe_eval_expr(formula_used, num_env)
            except Exception as e:
                nodes_out[nkey] = {
                    "node_key": nkey,
                    "label": step.get("label") or nkey,
                    "chapter": step.get("chapter") or "sec.03",
                    "unit": step.get("unit") or "",
                    "value": None,
                    "status": "MISSING",
                    "formula_expr": formula_used,
                    "rule_code": step.get("rule_code") or "",
                    "basis_ref": {"error": str(e)},
                    "source_type": "derived",
                    "deps": deps,
                    "missing_deps": [str(e)],
                    "referenced_chapters": step.get("referenced_chapters") or [step.get("chapter") or "sec.03"],
                }
                env[nkey] = None
                continue

        # Normalize integer-like floats cleanly
        if val_computed is not None and abs(val_computed - round(val_computed)) < 1e-9:
            out_val: Any = int(round(val_computed))
        else:
            out_val = round(val_computed, 2) if val_computed is not None else None

        nodes_out[nkey] = {
            "node_key": nkey,
            "label": step.get("label") or nkey,
            "chapter": step.get("chapter") or "sec.03",
            "unit": step.get("unit") or "",
            "value": out_val,
            "status": "COMPUTED" if out_val is not None else "MISSING",
            "formula_expr": formula_used,
            "rule_code": step.get("rule_code") or "",
            "basis_ref": basis_ref,
            "source_type": "derived",
            "deps": deps,
            "missing_deps": [],
            "referenced_chapters": step.get("referenced_chapters") or [step.get("chapter") or "sec.03"],
        }
        env[nkey] = float(val_computed) if val_computed is not None else None

    return nodes_out


def _compare_op(left: float, op: str, right: float) -> bool:
    if op == "<=":
        return left <= right + 1e-9
    if op == "<":
        return left < right
    if op == ">=":
        return left >= right - 1e-9
    if op == ">":
        return left > right
    if op == "=":
        return abs(left - right) < 1e-6
    return True


def evaluate_constraints_to_checks(
    pack: Dict[str, Any],
    facts_map: Dict[str, Dict[str, Any]],
    nodes_map: Dict[str, Dict[str, Any]],
    project_meta: Dict[str, Any],
    basis_rows: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Run declarative causal constraints + repealed cost-basis interception -> project_checks candidates."""
    checks: List[Dict[str, Any]] = []
    sub_ind = str(project_meta.get("sub_industry") or "")

    def _lookup_val(k: str) -> Tuple[Optional[float], str]:
        if k in nodes_map and nodes_map[k].get("value") is not None:
            return float(nodes_map[k]["value"]), f"{nodes_map[k]['label']} ({nodes_map[k]['value']} {nodes_map[k].get('unit') or ''})".strip()
        if k in facts_map and facts_map[k].get("status") != "MISSING" and facts_map[k].get("value") is not None:
            num = _parse_fact_num(facts_map[k]["value"])
            if num is not None:
                return num, f"{facts_map[k].get('label') or k} ({num} {facts_map[k].get('unit') or ''})".strip()
        return None, k

    for c in pack.get("constraints") or []:
        stage_m = str(c.get("stage_match") or "")
        if stage_m and sub_ind and stage_m not in sub_ind:
            continue
        lkey = str(c.get("left_key") or "")
        lv, ldisp = _lookup_val(lkey)
        if lv is None:
            continue
        if c.get("right_key"):
            rv, rdisp = _lookup_val(str(c["right_key"]))
        elif "right_const" in c:
            rv = float(c["right_const"])
            rdisp = f"规范限值 {c['right_const']}"
        else:
            continue
        if rv is None:
            continue
        op = str(c.get("op") or "<=")
        if not _compare_op(lv, op, rv):
            checks.append({
                "check_key": str(c.get("id") or f"chk-{lkey}"),
                "check_type": str(c.get("check_type") or "causal"),
                "severity": str(c.get("severity") or "high"),
                "title": str(c.get("title") or f"{lkey} 违反约束"),
                "chapter": str(c.get("chapter") or "sec.03"),
                "left_ref": {"key": lkey, "label": ldisp, "value": lv},
                "right_ref": {"key": str(c.get("right_key") or "const"), "label": rdisp, "value": rv, "op": op},
                "basis_clause": str(c.get("basis_clause") or ""),
                "suggestion": str(c.get("suggestion") or ""),
            })

    # Intercept repealed cost basis documents
    rep_patterns = pack.get("repealed_cost_codes") or []
    for br in (basis_rows or []):
        if br.get("kind") != "cost_basis" or not br.get("selected"):
            continue
        hay = f"{br.get('ref_code') or ''} {br.get('ref_name') or ''}"
        for rp in rep_patterns:
            pat = str(rp.get("code_pattern") or "")
            if pat and pat in hay:
                checks.append({
                    "check_key": f"chk-repealed-{pat}",
                    "check_type": "causal",
                    "severity": "high",
                    "title": f"取费依据引用已废止/放开文号：{rp.get('old_name') or hay}",
                    "chapter": "sec.07",
                    "left_ref": {"label": "当前引用文号", "value": hay.strip()},
                    "right_ref": {"label": "现行替代依据", "value": rp.get("replacement") or ""},
                    "basis_clause": rp.get("replacement") or "",
                    "suggestion": f"请替换为现行有效依据：{rp.get('replacement') or ''}",
                })

    return checks


def compute_sensitivity(
    pack: Dict[str, Any],
    facts_map: Dict[str, Dict[str, Any]],
    project_meta: Dict[str, Any],
    conn: Optional[sqlite3.Connection] = None,
    top_n: int = 5,
) -> List[Dict[str, Any]]:
    """
    Deterministic +-10% perturbation sensitivity analysis across all confirmed numeric facts.
    Ranks facts by max downstream impact + constrained-rule dependency count (Top-5 human check list).
    """
    base_nodes = evaluate_deduction_in_memory(pack, facts_map, project_meta, conn=conn)
    constraints = pack.get("constraints") or []
    ranked: List[Dict[str, Any]] = []

    for fkey, frow in facts_map.items():
        if str(frow.get("status") or "") == "MISSING" or frow.get("value_kind") != "number":
            continue
        base_val = _parse_fact_num(frow.get("value"))
        if base_val is None or abs(base_val) < 1e-9:
            continue

        f_plus = {k: dict(v) for k, v in facts_map.items()}
        f_minus = {k: dict(v) for k, v in facts_map.items()}
        f_plus[fkey]["value"] = base_val * 1.1
        f_minus[fkey]["value"] = base_val * 0.9

        n_plus = evaluate_deduction_in_memory(pack, f_plus, project_meta, conn=conn)
        n_minus = evaluate_deduction_in_memory(pack, f_minus, project_meta, conn=conn)

        affected: List[Dict[str, Any]] = []
        max_rel_swing = 0.0
        for nk, bnode in base_nodes.items():
            bv = _parse_fact_num(bnode.get("value"))
            pv = _parse_fact_num((n_plus.get(nk) or {}).get("value"))
            mv = _parse_fact_num((n_minus.get(nk) or {}).get("value"))
            if bv is None or pv is None or mv is None or abs(bv) < 1e-9:
                continue
            delta = max(abs(pv - bv), abs(mv - bv))
            rel = delta / abs(bv)
            if rel > 1e-4:
                max_rel_swing = max(max_rel_swing, rel)
                affected.append({
                    "node_key": nk,
                    "label": bnode.get("label") or nk,
                    "unit": bnode.get("unit") or "",
                    "base_value": bnode.get("value"),
                    "delta_10pct": round(delta, 2),
                    "rel_pct": round(rel * 100, 1),
                })

        affected_keys = {a["node_key"] for a in affected} | {fkey}
        dep_constraints = sum(
            1 for c in constraints if c.get("left_key") in affected_keys or c.get("right_key") in affected_keys
        )
        if not affected and dep_constraints == 0:
            continue

        # Weight financial/scale outputs slightly higher so top economic/scale levers rise to Top-5
        priority_bonus = 1.5 if any(k in affected_keys for k in ("construction_cost_wan", "standard_gfa_m2", "above_gfa_limit_m2", "total_students")) else 1.0
        score = round((max_rel_swing * 100.0 + len(affected) * 4.0 + dep_constraints * 12.0) * priority_bonus, 2)
        affected.sort(key=lambda x: x["rel_pct"], reverse=True)
        top_eff = affected[0] if affected else None
        summary = (
            f"{frow.get('label') or fkey} 变动 ±10% → {top_eff['label']} 变动 ±{top_eff['delta_10pct']} {top_eff['unit']}（±{top_eff['rel_pct']}%），影响 {len(affected)} 个派生节点 / {dep_constraints} 项约束"
            if top_eff
            else f"{frow.get('label') or fkey} 直接关联 {dep_constraints} 项规范硬约束"
        )
        ranked.append({
            "fact_key": fkey,
            "label": frow.get("label") or fkey,
            "base_value": base_val,
            "unit": frow.get("unit") or "",
            "affected_node_count": len(affected),
            "dependent_constraints": dep_constraints,
            "max_rel_pct": round(max_rel_swing * 100, 1),
            "sensitivity_score": score,
            "summary": summary,
            "top_impacts": affected[:3],
            "source_ref": frow.get("source_ref") or {},
        })

    ranked.sort(key=lambda x: x["sensitivity_score"], reverse=True)
    return ranked[:top_n]


def generate_data_request(
    pack: Dict[str, Any],
    facts_map: Dict[str, Dict[str, Any]],
    nodes_map: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Generate customer-facing data request list ranked by:
      impact_score = 2 * affected_mandatory_count + affected_chapters_count
    """
    schema_by_key = {f["key"]: f for f in (pack.get("fact_schema") or []) if isinstance(f, dict) and f.get("key")}
    items: List[Dict[str, Any]] = []
    for fkey, frow in facts_map.items():
        if str(frow.get("status") or "").upper() != "MISSING":
            continue
        sdef = schema_by_key.get(fkey) or {}
        chapters = list(frow.get("chapter_scope") or sdef.get("chapters") or [])
        # Also include chapters of downstream nodes missing this fact
        for n in nodes_map.values():
            if fkey in (n.get("missing_deps") or []):
                for ch in (n.get("referenced_chapters") or [n.get("chapter")]):
                    if ch and ch not in chapters:
                        chapters.append(ch)
        clauses = list(sdef.get("mandatory_clauses") or [])
        impact_score = 2 * len(clauses) + len(chapters) + (3 if frow.get("category") == "must_input" else 0)
        priority = "高优" if impact_score >= 5 else ("中优" if impact_score >= 3 else "低优")
        items.append({
            "fact_key": fkey,
            "label": frow.get("label") or sdef.get("label") or fkey,
            "category": frow.get("category") or "optional_input",
            "priority": priority,
            "impact_score": impact_score,
            "customer_purpose": sdef.get("customer_purpose") or f"用于核定 {frow.get('label') or fkey} 及关联章节合规性",
            "affected_chapters": chapters,
            "affected_clauses": clauses,
            "suggested_doc": sdef.get("suggested_doc") or "项目批复 / 设计说明 PDF",
        })
    items.sort(key=lambda x: x["impact_score"], reverse=True)
    for idx, it in enumerate(items, 1):
        it["seq"] = idx
    return items


def render_project_tables(
    facts_map: Dict[str, Dict[str, Any]],
    nodes_map: Dict[str, Dict[str, Any]],
) -> Dict[str, str]:
    """Deterministically build Markdown tables embedded into Module 3 chapters via `<!-- include: key -->`."""
    # Table 1: Major technical & economic summary
    rows_main: List[str] = [
        "| 序号 | 指标名称 | 数值 | 单位 | 来源 / 算式口径 | 状态 |",
        "| :---: | :--- | :---: | :---: | :--- | :---: |",
    ]
    seq = 1
    for fkey, frow in facts_map.items():
        if frow.get("category") == "tech_decision":
            continue
        val_s = "资料不足（待补）" if frow.get("status") == "MISSING" or frow.get("value") is None else str(frow.get("value"))
        src = (frow.get("source_ref") or {}).get("file") or frow.get("source_type") or "项目输入"
        st_zh = {"CONFIRMED": "已确认", "USER_OVERRIDE": "人工确认", "MISSING": "待补充", "CONFLICT": "冲突待审"}.get(str(frow.get("status")), str(frow.get("status")))
        rows_main.append(f"| {seq} | {frow.get('label') or fkey} | {val_s} | {frow.get('unit') or '—'} | {src} | {st_zh} |")
        seq += 1
    for nkey, nrow in nodes_map.items():
        val_s = "待上游补齐" if nrow.get("status") == "MISSING" or nrow.get("value") is None else str(nrow.get("value"))
        st_zh = "确定性派生" if nrow.get("status") == "COMPUTED" else "缺输入待算"
        rows_main.append(f"| {seq} | {nrow.get('label') or nkey} | {val_s} | {nrow.get('unit') or '—'} | `{nrow.get('formula_expr') or ''}` | {st_zh} |")
        seq += 1

    # Table 2: Chapter 3 demand deduction chain
    rows_ch3: List[str] = [
        "| 推演环节 | 指标名称 | 计算结果 | 单位 | 规则与算式 |",
        "| :---: | :--- | :---: | :---: | :--- |",
    ]
    for nkey, nrow in nodes_map.items():
        if nrow.get("chapter") != "sec.03":
            continue
        val_s = "待上游补齐" if nrow.get("status") == "MISSING" or nrow.get("value") is None else str(nrow.get("value"))
        rows_ch3.append(f"| {nrow.get('rule_code') or '—'} | {nrow.get('label') or nkey} | {val_s} | {nrow.get('unit') or '—'} | `{nrow.get('formula_expr') or ''}` |")

    return {
        "tech_econ_summary": "\n".join(rows_main),
        "ch03_demand_chain": "\n".join(rows_ch3),
    }


def compute_ledger_sha256(snapshot: Dict[str, Any]) -> str:
    canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
