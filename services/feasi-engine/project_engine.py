"""
P1 Module 2 Project Deduction & Ledger Freeze Engine (`project_engine.py`):
- Project CRUD (new & historical-report replay modes)
- Single Source of Truth `project_facts` + Tabular Review Matrix (files x fact slots) + cell locking + freeze-all
- Controlled non-numeric `tech.*` decisions tracked alongside numeric facts
- Basis recommendation & confirmation (scale_std, tech_std, cost_basis, main_template, benchmark with n<3 guard)
- Deterministic deduction run + node trace + three-way checks + sensitivity Top-5 + customer data request
- Append-only `project_decisions_log` + in-memory `replay_decisions(to_decision_code)` + JSONL export
- Immutable versioned Ledger publishing (`v1/v2...` + `ledger_sha256`) & Ledger Diff
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from typing import Any, Dict, List, Optional, Tuple

from db import utc_now
from deduction_calc import (
    compute_ledger_sha256,
    compute_sensitivity,
    evaluate_constraints_to_checks,
    evaluate_deduction_in_memory,
    generate_data_request,
    load_deduction_pack,
    render_project_tables,
)
from intake_extractor import extract_candidate_facts_from_file, extract_replay_seed_and_checks


def _next_decision_code(conn: sqlite3.Connection, project_id: str) -> str:
    cnt = conn.execute("SELECT COUNT(*) FROM project_decisions_log WHERE project_id=?", (project_id,)).fetchone()[0]
    return f"D-{int(cnt) + 1:03d}"


def append_decision(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    actor: str,
    channel: str,
    summary: str,
    changes: Dict[str, Any],
    evidence_ref: str = "",
    ledger_version: int = 0,
) -> Dict[str, Any]:
    did = f"dec-{uuid.uuid4().hex[:12]}"
    dcode = _next_decision_code(conn, project_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO project_decisions_log (
            id, project_id, decision_code, actor, channel, summary,
            changes_json, evidence_ref, ledger_version, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            did,
            project_id,
            dcode,
            actor or "system",
            channel or "ui",
            summary,
            json.dumps(changes or {}, ensure_ascii=False),
            evidence_ref or "",
            int(ledger_version or 0),
            now,
        ),
    )
    return {
        "id": did,
        "project_id": project_id,
        "decision_code": dcode,
        "actor": actor or "system",
        "channel": channel or "ui",
        "summary": summary,
        "changes": changes or {},
        "evidence_ref": evidence_ref or "",
        "ledger_version": int(ledger_version or 0),
        "created_at": now,
    }


def _load_facts_map(conn: sqlite3.Connection, project_id: str) -> Dict[str, Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM project_facts WHERE project_id=? ORDER BY category ASC, fact_key ASC",
        (project_id,),
    ).fetchall()
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        out[d["fact_key"]] = {
            "id": d["id"],
            "fact_key": d["fact_key"],
            "label": d["label"],
            "category": d["category"],
            "value_kind": d["value_kind"],
            "value": json.loads(d["value_json"]) if d.get("value_json") not in (None, "") else None,
            "unit": d["unit"],
            "allowed_values": json.loads(d.get("allowed_values_json") or "[]"),
            "status": d["status"],
            "source_type": d["source_type"],
            "source_ref": json.loads(d.get("source_ref_json") or "{}"),
            "owner": d["owner"],
            "chapter_scope": json.loads(d.get("chapter_scope_json") or "[]"),
            "updated_by": d["updated_by"],
            "updated_at": d["updated_at"],
        }
    return out


def _seed_facts_from_pack(conn: sqlite3.Connection, project_id: str, pack: Dict[str, Any], actor: str) -> None:
    now = utc_now()
    for fdef in pack.get("fact_schema") or []:
        if not isinstance(fdef, dict) or not fdef.get("key"):
            continue
        fkey = str(fdef["key"])
        fid = f"pf-{hashlib.sha1(f'{project_id}:{fkey}'.encode('utf-8')).hexdigest()[:12]}"
        has_def = "default" in fdef and fdef["default"] is not None
        val = fdef["default"] if has_def else None
        status = "CONFIRMED" if has_def else "MISSING"
        src_ref = {"file": f"行业包默认({pack.get('id') or 'pack'})", "tier": "TIER_1"} if has_def else {}
        conn.execute(
            """
            INSERT OR IGNORE INTO project_facts (
                id, project_id, fact_key, label, category, value_kind, value_json,
                unit, allowed_values_json, status, source_type, source_ref_json,
                owner, chapter_scope_json, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'system', ?, ?, ?)
            """,
            (
                fid,
                project_id,
                fkey,
                str(fdef.get("label") or fkey),
                str(fdef.get("category") or "optional_input"),
                str(fdef.get("value_kind") or "number"),
                json.dumps(val, ensure_ascii=False),
                str(fdef.get("unit") or ""),
                json.dumps(fdef.get("allowed_values") or [], ensure_ascii=False),
                status,
                str(fdef.get("source_type") or "client_input"),
                json.dumps(src_ref, ensure_ascii=False),
                json.dumps(fdef.get("chapters") or [], ensure_ascii=False),
                actor,
                now,
            ),
        )


def create_project(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "tianqi") -> Dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if not name:
        raise ValueError("项目名称不能为空")
    pid = str(body.get("id") or "").strip() or f"prj-{uuid.uuid4().hex[:10]}"
    region = str(body.get("region") or "北京").strip()
    industry = str(body.get("industry") or "教育设施").strip()
    sub_industry = str(body.get("sub_industry") or ("完全中学" if "教育" in industry else "")).strip()
    build_type = str(body.get("build_type") or "新建").strip()
    origin_reason = str(body.get("origin_reason") or "").strip()
    pack_id = str(body.get("pack_id") or ("pack-medical-demo" if "医疗" in industry else "pack-edu")).strip()
    mode = str(body.get("mode") or "new").strip()
    replay_report_id = str(body.get("replay_report_id") or "").strip()
    space_type = str(body.get("space_type") or "project").strip()
    space_id = str(body.get("space_id") or "").strip()
    now = utc_now()

    conn.execute(
        """
        INSERT INTO projects (
            id, name, region, industry, sub_industry, build_type, origin_reason,
            pack_id, mode, replay_report_id, status, space_type, space_id,
            owner_user, current_ledger_version, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, 0, ?, ?)
        """,
        (
            pid, name, region, industry, sub_industry, build_type, origin_reason,
            pack_id, mode, replay_report_id, space_type, space_id, actor, now, now,
        ),
    )

    pack = load_deduction_pack(pack_id)
    _seed_facts_from_pack(conn, pid, pack, actor)

    # Apply initial facts if passed in body
    init_facts = body.get("initial_facts") or {}
    if isinstance(init_facts, dict) and init_facts:
        for fk, fv in init_facts.items():
            if isinstance(fv, dict) and "value" in fv:
                val = fv.get("value")
                st = str(fv.get("status") or ("MISSING" if val is None else "CONFIRMED"))
                sref = fv.get("source_ref") or {"file": "立项初始录入", "tier": "TIER_1"}
                stype = str(fv.get("source_type") or "client_input")
            else:
                val = fv
                st = "MISSING" if val is None else "CONFIRMED"
                sref = {"file": "立项初始录入", "tier": "TIER_1"} if val is not None else {}
                stype = "client_input"
            fid = f"pf-{hashlib.sha1(f'{pid}:{fk}'.encode('utf-8')).hexdigest()[:12]}"
            ex = conn.execute("SELECT id FROM project_facts WHERE project_id=? AND fact_key=?", (pid, fk)).fetchone()
            if ex:
                conn.execute(
                    "UPDATE project_facts SET value_json=?, status=?, source_ref_json=?, updated_by=?, updated_at=? WHERE project_id=? AND fact_key=?",
                    (json.dumps(val, ensure_ascii=False), st, json.dumps(sref, ensure_ascii=False), actor, now, pid, fk),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO project_facts (
                        id, project_id, fact_key, label, category, value_kind, value_json,
                        unit, allowed_values_json, status, source_type, source_ref_json,
                        owner, chapter_scope_json, updated_by, updated_at
                    ) VALUES (?, ?, ?, ?, 'optional_input', ?, ?, '', '[]', ?, ?, ?, 'system', '[]', ?, ?)
                    """,
                    (
                        fid, pid, fk, fk, "number" if isinstance(val, (int, float)) else "text",
                        json.dumps(val, ensure_ascii=False), st, stype, json.dumps(sref, ensure_ascii=False), actor, now,
                    ),
                )

    # Replay mode: auto-seed from archived report + run deduction + seed replay checks
    replay_meta: Dict[str, Any] = {}
    if mode == "replay" and replay_report_id:
        replay_meta = extract_replay_seed_and_checks(conn, replay_report_id)
        for fk, (val, quote, stype) in (replay_meta.get("seed_facts") or {}).items():
            sref = {"file": replay_meta.get("report_name") or replay_report_id, "quote": quote, "tier": "TIER_1"}
            ex = conn.execute("SELECT id FROM project_facts WHERE project_id=? AND fact_key=?", (pid, fk)).fetchone()
            if ex:
                conn.execute(
                    "UPDATE project_facts SET value_json=?, status='CONFIRMED', source_type=?, source_ref_json=?, updated_by=?, updated_at=? WHERE project_id=? AND fact_key=?",
                    (json.dumps(val, ensure_ascii=False), stype, json.dumps(sref, ensure_ascii=False), actor, now, pid, fk),
                )
        append_decision(
            conn, pid, actor=actor, channel="replay",
            summary=f"初始化历史报告回放：{replay_meta.get('report_name') or replay_report_id}",
            changes={f"facts.{k}": [None, v[0]] for k, v in (replay_meta.get("seed_facts") or {}).items()},
            evidence_ref=replay_report_id,
        )
    else:
        append_decision(
            conn, pid, actor=actor, channel="ui",
            summary=f"新建项目：{name}（{region} · {industry} · {pack_id}）",
            changes={"project.mode": [None, mode]},
        )

    conn.commit()
    recommend_project_basis(conn, pid, replay_report_id=replay_report_id)
    run_project_deduction(conn, pid, replay_checks=replay_meta.get("replay_checks"), original_node_vals=replay_meta.get("original_node_vals"))
    return get_project(conn, pid)


def list_projects(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    q = str(body.get("q") or "").strip()
    where = ["1=1"]
    params: List[Any] = []
    if q:
        where.append("(name LIKE ? OR region LIKE ? OR industry LIKE ?)")
        p = f"%{q}%"
        params.extend([p, p, p])
    rows = conn.execute(
        f"SELECT * FROM projects WHERE {' AND '.join(where)} ORDER BY updated_at DESC",
        params,
    ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["open_checks_count"] = conn.execute("SELECT COUNT(*) FROM project_checks WHERE project_id=? AND status='open'", (d["id"],)).fetchone()[0]
        d["missing_facts_count"] = conn.execute("SELECT COUNT(*) FROM project_facts WHERE project_id=? AND status='MISSING'", (d["id"],)).fetchone()[0]
        try:
            d["sections_ready_count"] = conn.execute("SELECT COUNT(*) FROM project_sections WHERE project_id=? AND status IN ('ready','audited')", (d["id"],)).fetchone()[0]
        except sqlite3.OperationalError:
            d["sections_ready_count"] = 0
        items.append(d)
    return {"ok": True, "total": len(items), "items": items}


def get_project(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise ValueError(f"项目不存在: {project_id}")
    proj = dict(row)
    facts_map = _load_facts_map(conn, project_id)
    pack = load_deduction_pack(proj["pack_id"])
    nodes = [
        {
            **dict(r),
            "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None,
            "basis_ref": json.loads(r["basis_ref_json"] or "{}"),
            "deps": json.loads(r["deps_json"] or "[]"),
            "missing_deps": json.loads(r["missing_deps_json"] or "[]"),
            "referenced_chapters": json.loads(r["referenced_chapters_json"] or "[]"),
            "original_report_value": json.loads(r["original_report_value_json"]) if r["original_report_value_json"] not in (None, "") else None,
        }
        for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=? ORDER BY chapter ASC, node_key ASC", (project_id,)).fetchall()
    ]
    nodes_map = {n["node_key"]: n for n in nodes}
    checks = [
        {
            **dict(r),
            "left_ref": json.loads(r["left_ref_json"] or "{}"),
            "right_ref": json.loads(r["right_ref_json"] or "{}"),
        }
        for r in conn.execute("SELECT * FROM project_checks WHERE project_id=? ORDER BY status ASC, severity ASC, updated_at DESC", (project_id,)).fetchall()
    ]
    basis = [dict(r) for r in conn.execute("SELECT * FROM project_basis WHERE project_id=? ORDER BY kind ASC, selected DESC", (project_id,)).fetchall()]
    ledgers = [
        {
            "id": r["id"],
            "version": r["version"],
            "ledger_sha256": r["ledger_sha256"],
            "note": r["note"],
            "published_by": r["published_by"],
            "published_at": r["published_at"],
        }
        for r in conn.execute("SELECT id, version, ledger_sha256, note, published_by, published_at FROM project_ledgers WHERE project_id=? ORDER BY version DESC", (project_id,)).fetchall()
    ]
    sensitivity = compute_sensitivity(pack, facts_map, proj, conn=conn, top_n=5)
    data_request = generate_data_request(pack, facts_map, nodes_map)
    return {
        "ok": True,
        "project": proj,
        "facts": list(facts_map.values()),
        "nodes": nodes,
        "checks": checks,
        "basis": basis,
        "ledgers": ledgers,
        "sensitivity": sensitivity,
        "data_request": data_request,
        "tables": render_project_tables(facts_map, nodes_map),
    }


def update_project(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "tianqi") -> Dict[str, Any]:
    pid = str(body.get("id") or body.get("project_id") or "").strip()
    row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        raise ValueError(f"项目不存在: {pid}")
    fields = ("name", "region", "industry", "sub_industry", "build_type", "origin_reason", "status")
    updates = {k: str(body[k]).strip() for k in fields if k in body and body[k] is not None}
    if updates:
        updates["updated_at"] = utc_now()
        set_sql = ", ".join(f"{k}=?" for k in updates)
        conn.execute(f"UPDATE projects SET {set_sql} WHERE id=?", (*updates.values(), pid))
        conn.commit()
    return get_project(conn, pid)


def delete_project(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    ex = conn.execute("SELECT id FROM projects WHERE id=?", (project_id,)).fetchone()
    if not ex:
        raise ValueError(f"项目不存在: {project_id}")
    for tbl in (
        "project_facts", "project_sources", "project_basis", "project_nodes",
        "project_checks", "project_decisions_log", "project_ledgers",
        "project_sections", "section_blocks", "section_verdicts",
        "section_patches", "section_verify_runs", "review_case_runs",
        "writing_jobs", "project_exports",
    ):
        try:
            conn.execute(f"DELETE FROM {tbl} WHERE project_id=?", (project_id,))
        except sqlite3.OperationalError:
            pass
    conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
    conn.commit()
    return {"ok": True, "deleted_id": project_id}


def get_facts_matrix(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    """Tabular Review Matrix: rows = source documents, columns = core project fact slots."""
    facts_map = _load_facts_map(conn, project_id)
    facts_list = [f for f in facts_map.values() if f["category"] != "tech_decision"]
    columns = [{"fact_key": f["fact_key"], "label": f["label"], "unit": f["unit"], "category": f["category"]} for f in facts_list]

    by_file: Dict[str, Dict[str, Any]] = {}
    for f in facts_list:
        fname = str((f.get("source_ref") or {}).get("file") or ("待补资料（MISSING）" if f["status"] == "MISSING" else "手工录入"))
        row = by_file.setdefault(fname, {"source_file": fname, "tier": (f.get("source_ref") or {}).get("tier") or "TIER_1", "cells": {}})
        row["cells"][f["fact_key"]] = {
            "fact_key": f["fact_key"],
            "value": f["value"],
            "unit": f["unit"],
            "status": f["status"],
            "owner": f["owner"],
            "locked": f["owner"] == "human",
            "page": (f.get("source_ref") or {}).get("page"),
            "quote": (f.get("source_ref") or {}).get("quote") or "",
            "source_type": f["source_type"],
        }
    return {
        "ok": True,
        "project_id": project_id,
        "columns": columns,
        "rows": list(by_file.values()),
    }


def upsert_project_facts(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "tianqi") -> Dict[str, Any]:
    pid = str(body.get("project_id") or "").strip()
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {pid}")
    items = body.get("facts") or ([body] if body.get("fact_key") else [])
    if not items:
        raise ValueError("缺少待更新的 facts")
    channel = str(body.get("channel") or "ui")
    reason = str(body.get("reason") or "更新项目事实条件").strip()
    evidence_ref = str(body.get("evidence_ref") or "").strip()
    now = utc_now()
    changes: Dict[str, Any] = {}

    for it in items:
        fk = str(it.get("fact_key") or "").strip()
        if not fk:
            continue
        val = it.get("value")
        clear_to_missing = val is None or val == "" or str(it.get("status") or "").upper() == "MISSING"
        new_status = "MISSING" if clear_to_missing else str(it.get("status") or "USER_OVERRIDE")
        if new_status not in ("CONFIRMED", "MISSING", "USER_OVERRIDE", "CONFLICT"):
            new_status = "USER_OVERRIDE"
        ex = conn.execute("SELECT * FROM project_facts WHERE project_id=? AND fact_key=?", (pid, fk)).fetchone()
        if ex:
            old_val = json.loads(ex["value_json"]) if ex["value_json"] not in (None, "") else None
            # Reject Tier-3 only source on CONFIRMED facts (V4 integrity)
            sref = it.get("source_ref") if isinstance(it.get("source_ref"), dict) else json.loads(ex["source_ref_json"] or "{}")
            if str(sref.get("tier") or "").upper() == "TIER_3" and new_status in ("CONFIRMED", "USER_OVERRIDE") and not it.get("human_confirmed_override"):
                raise ValueError(f"事实 {fk} 出处仅为 Tier 3 历史参考库，须客户文件确认或人工覆写后才可入库")
            if new_status == "USER_OVERRIDE" and not sref.get("file"):
                sref = {**sref, "file": f"人工确认({actor})", "tier": "TIER_1"}
            owner = str(it.get("owner") or ("human" if new_status == "USER_OVERRIDE" else ex["owner"]))
            stype = str(it.get("source_type") or ex["source_type"])
            conn.execute(
                """
                UPDATE project_facts
                SET value_json=?, status=?, source_type=?, source_ref_json=?, owner=?, updated_by=?, updated_at=?
                WHERE project_id=? AND fact_key=?
                """,
                (
                    json.dumps(None if clear_to_missing else val, ensure_ascii=False),
                    new_status,
                    stype,
                    json.dumps(sref, ensure_ascii=False),
                    owner,
                    actor,
                    now,
                    pid,
                    fk,
                ),
            )
            if old_val != (None if clear_to_missing else val):
                changes[f"facts.{fk}"] = [old_val, None if clear_to_missing else val]
        else:
            fid = f"pf-{hashlib.sha1(f'{pid}:{fk}'.encode('utf-8')).hexdigest()[:12]}"
            vkind = str(it.get("value_kind") or ("number" if isinstance(val, (int, float)) else "text"))
            sref = it.get("source_ref") if isinstance(it.get("source_ref"), dict) else {"file": f"人工录入({actor})", "tier": "TIER_1"}
            conn.execute(
                """
                INSERT INTO project_facts (
                    id, project_id, fact_key, label, category, value_kind, value_json,
                    unit, allowed_values_json, status, source_type, source_ref_json,
                    owner, chapter_scope_json, updated_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fid, pid, fk, str(it.get("label") or fk), str(it.get("category") or "optional_input"),
                    vkind, json.dumps(None if clear_to_missing else val, ensure_ascii=False),
                    str(it.get("unit") or ""), json.dumps(it.get("allowed_values") or [], ensure_ascii=False),
                    new_status, str(it.get("source_type") or "client_input"), json.dumps(sref, ensure_ascii=False),
                    str(it.get("owner") or "human"), json.dumps(it.get("chapter_scope") or [], ensure_ascii=False), actor, now,
                ),
            )
            changes[f"facts.{fk}"] = [None, None if clear_to_missing else val]

    decision = None
    if changes:
        decision = append_decision(
            conn, pid, actor=actor, channel=channel, summary=reason,
            changes=changes, evidence_ref=evidence_ref, ledger_version=int(proj["current_ledger_version"] or 0),
        )
    conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, pid))
    conn.commit()
    ded_res = run_project_deduction(conn, pid)
    return {"ok": True, "decision": decision, "changes": changes, "deduction": ded_res}


def toggle_fact_lock(conn: sqlite3.Connection, project_id: str, fact_key: str, locked: Optional[bool], actor: str) -> Dict[str, Any]:
    row = conn.execute("SELECT owner FROM project_facts WHERE project_id=? AND fact_key=?", (project_id, fact_key)).fetchone()
    if not row:
        raise ValueError(f"事实项不存在: {fact_key}")
    new_owner = ("human" if locked else "system") if locked is not None else ("system" if row["owner"] == "human" else "human")
    conn.execute("UPDATE project_facts SET owner=?, updated_by=?, updated_at=? WHERE project_id=? AND fact_key=?", (new_owner, actor, utc_now(), project_id, fact_key))
    conn.commit()
    return {"ok": True, "fact_key": fact_key, "owner": new_owner, "locked": new_owner == "human"}


def freeze_all_facts(conn: sqlite3.Connection, project_id: str, actor: str) -> Dict[str, Any]:
    now = utc_now()
    cur = conn.execute(
        "UPDATE project_facts SET owner='human', updated_by=?, updated_at=? WHERE project_id=? AND status IN ('CONFIRMED','USER_OVERRIDE')",
        (actor, now, project_id),
    )
    conn.commit()
    return {"ok": True, "frozen_count": cur.rowcount}


def intake_project_file(conn: sqlite3.Connection, project_id: str, file_path: str, actor: str = "tianqi") -> Dict[str, Any]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    pack = load_deduction_pack(proj["pack_id"])
    res = extract_candidate_facts_from_file(file_path, pack)
    facts_map = _load_facts_map(conn, project_id)
    now = utc_now()

    # Register source file in project_sources (TIER_1)
    sid = f"psrc-{uuid.uuid4().hex[:10]}"
    conn.execute(
        """
        INSERT INTO project_sources (
            id, project_id, source_code, source_tier, kind, title, file_path, excerpt, usage_policy, created_at
        ) VALUES (?, ?, ?, 'TIER_1', 'client_file', ?, ?, ?, 'FACT_ALLOWED', ?)
        """,
        (sid, project_id, f"file:{res['file_name']}", res["file_name"], file_path, res["summary"][:400], now),
    )

    # Compare each candidate against existing CONFIRMED facts -> flag conflict rather than silently overwriting!
    enriched: List[Dict[str, Any]] = []
    for c in res["candidates"]:
        fk = c["fact_key"]
        ex = facts_map.get(fk)
        c_out = dict(c)
        if ex and ex["status"] in ("CONFIRMED", "USER_OVERRIDE") and ex["value"] is not None:
            try:
                differs = abs(float(ex["value"]) - float(c["value"])) > 1e-4
            except Exception:
                differs = str(ex["value"]) != str(c["value"])
            if differs:
                c_out["conflict"] = True
                c_out["existing_value"] = ex["value"]
                chk_id = f"chk-{hashlib.sha1(f'{project_id}:intake:{fk}'.encode('utf-8')).hexdigest()[:12]}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO project_checks (
                        id, project_id, check_type, severity, title, chapter,
                        left_ref_json, right_ref_json, basis_clause, suggestion,
                        resolution, status, resolved_by, updated_at
                    ) VALUES (?, ?, 'dup_value', 'high', ?, 'sec.03', ?, ?, '多源提资冲突', '请核对新旧文件效力后人工拍板', '', 'open', '', ?)
                    """,
                    (
                        chk_id, project_id, f"提资文件冲突：{ex['label']}（已有 {ex['value']} vs 新文件 {c['value']}）",
                        json.dumps({"label": "当前底账", "value": ex["value"], "source": ex["source_ref"]}, ensure_ascii=False),
                        json.dumps({"label": res["file_name"], "value": c["value"], "source": c["source_ref"]}, ensure_ascii=False),
                        now,
                    ),
                )
            else:
                c_out["conflict"] = False
                c_out["matches_existing"] = True
        else:
            c_out["conflict"] = False
        enriched.append(c_out)

    conn.commit()
    return {**res, "source_id": sid, "candidates": enriched}


def recommend_project_basis(conn: sqlite3.Connection, project_id: str, replay_report_id: str = "") -> Dict[str, Any]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)
    now = utc_now()
    conn.execute("DELETE FROM project_basis WHERE project_id=?", (project_id,))

    # 1. Standards: split into scale_std, tech_std, cost_basis
    stds = [dict(r) for r in conn.execute("SELECT * FROM standards ORDER BY standard_role ASC, name ASC").fetchall()]
    for s in stds:
        s_ind = str(s.get("industry") or "通用")
        if p["industry"] and s_ind not in ("通用", "建筑工程", "") and p["industry"][:2] not in s_ind and s_ind[:2] not in p["industry"]:
            continue
        role = str(s.get("standard_role") or "tech_spec")
        kind = "scale_std" if role == "scale_quota" else ("cost_basis" if role == "cost_basis" else "tech_std")
        st = "missing_file" if int(s.get("no_body") or 0) else str(s.get("status") or "active")
        sid_val = s["id"]
        bid = f"pb-{hashlib.sha1(f'{project_id}:{kind}:{sid_val}'.encode('utf-8')).hexdigest()[:12]}"
        conn.execute(
            """
            INSERT INTO project_basis (
                id, project_id, kind, ref_id, ref_code, ref_name, specialty,
                selected, status, superseded_by, note, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bid, project_id, kind, s["id"], s.get("code") or "", s.get("name") or "",
                s.get("discipline") or "通用", 1 if st in ("active", "partial") else 0,
                st, s.get("superseded_by") or "",
                "原件仅封面，建议补传完整版" if st == "missing_file" else "", now,
            ),
        )

    # 2. History reports: 1 main_template (single-select) + benchmark samples
    reps = [dict(r) for r in conn.execute("SELECT * FROM history_reports ORDER BY archived DESC, updated_at DESC").fetchall()]
    matched_reps = [r for r in reps if not p["industry"] or p["industry"][:2] in str(r.get("industry") or "")]
    if not matched_reps:
        matched_reps = reps
    chosen_main = replay_report_id or (matched_reps[0]["id"] if matched_reps else "")
    for idx, r in enumerate(matched_reps):
        rid_val = r["id"]
        if rid_val == chosen_main:
            bid = f"pb-{hashlib.sha1(f'{project_id}:main:{rid_val}'.encode('utf-8')).hexdigest()[:12]}"
            conn.execute(
                """
                INSERT INTO project_basis (
                    id, project_id, kind, ref_id, ref_code, ref_name, specialty,
                    selected, status, superseded_by, note, updated_at
                ) VALUES (?, ?, 'main_template', ?, '', ?, '主范本', 1, 'active', '', '单选主范本', ?)
                """,
                (bid, project_id, rid_val, r["name"], now),
            )
        bid_bm = f"pb-{hashlib.sha1(f'{project_id}:bm:{rid_val}'.encode('utf-8')).hexdigest()[:12]}"
        note_bm = "样本数 n<3，仅并列对标不出偏离均值结论" if len(matched_reps) < 3 else f"同类对标样本(n={len(matched_reps)})"
        conn.execute(
            """
            INSERT INTO project_basis (
                id, project_id, kind, ref_id, ref_code, ref_name, specialty,
                selected, status, superseded_by, note, updated_at
            ) VALUES (?, ?, 'benchmark', ?, '', ?, '对标样本', 1, 'active', '', ?, ?)
            """,
            (bid_bm, project_id, r["id"], r["name"], note_bm, now),
        )

    conn.commit()
    rows = [dict(r) for r in conn.execute("SELECT * FROM project_basis WHERE project_id=?", (project_id,)).fetchall()]
    return {"ok": True, "total": len(rows), "items": rows}


def confirm_project_basis(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "tianqi") -> Dict[str, Any]:
    pid = str(body.get("project_id") or "").strip()
    updates = body.get("items") or []
    now = utc_now()
    for it in updates:
        bid = str(it.get("id") or "").strip()
        if not bid:
            continue
        conn.execute(
            "UPDATE project_basis SET selected=?, note=?, updated_at=? WHERE id=? AND project_id=?",
            (1 if it.get("selected") else 0, str(it.get("note") or ""), now, bid, pid),
        )
    append_decision(conn, pid, actor=actor, channel="ui", summary=f"确认项目编制依据（更新 {len(updates)} 条）", changes={"basis_updated": len(updates)})
    conn.commit()
    return run_project_deduction(conn, pid)


def run_project_deduction(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    replay_checks: Optional[List[Dict[str, Any]]] = None,
    original_node_vals: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)
    pack = load_deduction_pack(p["pack_id"])
    facts_map = _load_facts_map(conn, project_id)
    basis_rows = [dict(r) for r in conn.execute("SELECT * FROM project_basis WHERE project_id=?", (project_id,)).fetchall()]
    nodes_map = evaluate_deduction_in_memory(pack, facts_map, p, conn=conn)
    now = utc_now()

    # Preserve any previously saved original_report_value_json
    prev_orig = {
        r["node_key"]: r["original_report_value_json"]
        for r in conn.execute("SELECT node_key, original_report_value_json FROM project_nodes WHERE project_id=?", (project_id,)).fetchall()
    }
    conn.execute("DELETE FROM project_nodes WHERE project_id=?", (project_id,))
    for nkey, n in nodes_map.items():
        nid = f"pn-{hashlib.sha1(f'{project_id}:{nkey}'.encode('utf-8')).hexdigest()[:12]}"
        orig_json = (
            json.dumps(original_node_vals[nkey], ensure_ascii=False)
            if original_node_vals and nkey in original_node_vals
            else prev_orig.get(nkey, "null")
        )
        conn.execute(
            """
            INSERT INTO project_nodes (
                id, project_id, node_key, chapter, label, value_json, unit, status,
                formula_expr, rule_code, basis_ref_json, source_type, deps_json,
                missing_deps_json, referenced_chapters_json, original_report_value_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nid, project_id, nkey, n["chapter"], n["label"],
                json.dumps(n["value"], ensure_ascii=False), n["unit"], n["status"],
                n["formula_expr"], n["rule_code"], json.dumps(n["basis_ref"], ensure_ascii=False),
                n["source_type"], json.dumps(n["deps"], ensure_ascii=False),
                json.dumps(n["missing_deps"], ensure_ascii=False),
                json.dumps(n["referenced_chapters"], ensure_ascii=False), orig_json, now,
            ),
        )

    # Refresh automatic causal checks while keeping manually resolved checks & replay checks intact
    auto_checks = evaluate_constraints_to_checks(pack, facts_map, nodes_map, p, basis_rows=basis_rows)
    all_new_checks = list(auto_checks) + list(replay_checks or [])
    for ch in all_new_checks:
        chk_key = ch["check_key"]
        cid = f"chk-{hashlib.sha1(f'{project_id}:{chk_key}'.encode('utf-8')).hexdigest()[:12]}"
        ex = conn.execute("SELECT status, resolution, resolved_by FROM project_checks WHERE id=?", (cid,)).fetchone()
        if ex and ex["status"] == "resolved":
            continue
        conn.execute(
            """
            INSERT OR REPLACE INTO project_checks (
                id, project_id, check_type, severity, title, chapter,
                left_ref_json, right_ref_json, basis_clause, suggestion,
                resolution, status, resolved_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid, project_id, ch["check_type"], ch["severity"], ch["title"], ch["chapter"],
                json.dumps(ch["left_ref"], ensure_ascii=False),
                json.dumps(ch["right_ref"], ensure_ascii=False),
                ch["basis_clause"], ch["suggestion"],
                ex["resolution"] if ex else "", ex["status"] if ex else "open", ex["resolved_by"] if ex else "", now,
            ),
        )

    if p["status"] == "draft":
        conn.execute("UPDATE projects SET status='deduced', updated_at=? WHERE id=?", (now, project_id))
    conn.commit()

    sensitivity = compute_sensitivity(pack, facts_map, p, conn=conn, top_n=5)
    data_request = generate_data_request(pack, facts_map, nodes_map)
    checks_out = [
        {**dict(r), "left_ref": json.loads(r["left_ref_json"] or "{}"), "right_ref": json.loads(r["right_ref_json"] or "{}")}
        for r in conn.execute("SELECT * FROM project_checks WHERE project_id=? ORDER BY status ASC, severity ASC", (project_id,)).fetchall()
    ]
    return {
        "ok": True,
        "project_id": project_id,
        "nodes": list(nodes_map.values()),
        "checks": checks_out,
        "sensitivity": sensitivity,
        "data_request": data_request,
        "tables": render_project_tables(facts_map, nodes_map),
    }


def trace_project_node(conn: sqlite3.Connection, project_id: str, node_key: str) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM project_nodes WHERE project_id=? AND node_key=?", (project_id, node_key)).fetchone()
    if not row:
        raise ValueError(f"推演节点不存在: {node_key}")
    nd = dict(row)
    deps = json.loads(nd["deps_json"] or "[]")
    facts_map = _load_facts_map(conn, project_id)
    all_nodes = {
        r["node_key"]: {**dict(r), "value": json.loads(r["value_json"]) if r["value_json"] not in (None, "") else None}
        for r in conn.execute("SELECT * FROM project_nodes WHERE project_id=?", (project_id,)).fetchall()
    }
    dep_details = []
    for dk in deps:
        if dk in facts_map:
            dep_details.append({"kind": "fact", "key": dk, "label": facts_map[dk]["label"], "value": facts_map[dk]["value"], "unit": facts_map[dk]["unit"], "status": facts_map[dk]["status"], "source_ref": facts_map[dk]["source_ref"]})
        elif dk in all_nodes:
            dep_details.append({"kind": "node", "key": dk, "label": all_nodes[dk]["label"], "value": all_nodes[dk]["value"], "unit": all_nodes[dk]["unit"], "status": all_nodes[dk]["status"], "formula_expr": all_nodes[dk]["formula_expr"]})
    return {
        "ok": True,
        "node": {
            **nd,
            "value": json.loads(nd["value_json"]) if nd["value_json"] not in (None, "") else None,
            "basis_ref": json.loads(nd["basis_ref_json"] or "{}"),
            "deps": deps,
            "missing_deps": json.loads(nd["missing_deps_json"] or "[]"),
            "referenced_chapters": json.loads(nd["referenced_chapters_json"] or "[]"),
            "original_report_value": json.loads(nd["original_report_value_json"]) if nd["original_report_value_json"] not in (None, "") else None,
        },
        "inputs_trace": dep_details,
    }


def resolve_project_check(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "tianqi") -> Dict[str, Any]:
    cid = str(body.get("id") or body.get("check_id") or "").strip()
    row = conn.execute("SELECT * FROM project_checks WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError(f"核对项不存在: {cid}")
    status = str(body.get("status") or "resolved").strip()
    resolution = str(body.get("resolution") or "").strip()
    action = str(body.get("action") or "").strip()
    # Guard Module 2 rule: caliber discrepancies MUST NOT be blindly one-click synced without caliber note
    if row["check_type"] == "caliber" and action == "sync_value" and not resolution:
        raise ValueError("口径与归属差异严禁直接同步改数！请先填写口径说明后再处置。")
    if status not in ("open", "resolved", "deferred_to_writing"):
        raise ValueError("status 仅允许 open|resolved|deferred_to_writing")
    now = utc_now()
    conn.execute(
        "UPDATE project_checks SET status=?, resolution=?, resolved_by=?, updated_at=? WHERE id=?",
        (status, resolution, actor, now, cid),
    )
    append_decision(
        conn, row["project_id"], actor=actor, channel="ui",
        summary=f"处置核对项[{row['check_type']}]：{row['title']} → {status}",
        changes={f"check.{cid}": [row["status"], status]},
        evidence_ref=resolution,
    )
    conn.commit()
    updated = dict(conn.execute("SELECT * FROM project_checks WHERE id=?", (cid,)).fetchone())
    updated["left_ref"] = json.loads(updated["left_ref_json"] or "{}")
    updated["right_ref"] = json.loads(updated["right_ref_json"] or "{}")
    return {"ok": True, "check": updated}


def list_decisions(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM project_decisions_log WHERE project_id=? ORDER BY decision_code ASC, created_at ASC",
        (project_id,),
    ).fetchall()
    items = [{**dict(r), "changes": json.loads(r["changes_json"] or "{}")} for r in rows]
    return {"ok": True, "total": len(items), "items": items}


def export_decisions_jsonl(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    res = list_decisions(conn, project_id)
    lines = [json.dumps(it, ensure_ascii=False) for it in res["items"]]
    return {"ok": True, "count": len(lines), "jsonl": "\n".join(lines)}


def replay_decisions(conn: sqlite3.Connection, project_id: str, to_decision_code: str) -> Dict[str, Any]:
    """Replay append-only decision log up to `to_decision_code` in pure memory without mutating DB."""
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)
    pack = load_deduction_pack(p["pack_id"])

    # Start from pack defaults
    facts_mem: Dict[str, Dict[str, Any]] = {}
    for fdef in pack.get("fact_schema") or []:
        fk = fdef["key"]
        has_def = "default" in fdef and fdef["default"] is not None
        facts_mem[fk] = {
            "fact_key": fk,
            "label": fdef.get("label") or fk,
            "category": fdef.get("category") or "optional_input",
            "value_kind": fdef.get("value_kind") or "number",
            "value": fdef["default"] if has_def else None,
            "unit": fdef.get("unit") or "",
            "status": "CONFIRMED" if has_def else "MISSING",
        }

    # Also copy initial facts that existed before D-002 (from ledger v1 or current facts if not touched)
    decs = list_decisions(conn, project_id)["items"]
    applied: List[str] = []
    # Seed baseline from first ledger if available when initial_facts weren't logged in D-001
    v1 = conn.execute("SELECT facts_snapshot_json FROM project_ledgers WHERE project_id=? AND version=1", (project_id,)).fetchone()
    if v1:
        for fk, fdata in (json.loads(v1["facts_snapshot_json"] or "{}")).items():
            facts_mem[fk] = dict(fdata)
        # Rewind any changes that happened AFTER v1? Wait: better to apply changes cleanly in reverse from current facts!
    else:
        facts_mem = _load_facts_map(conn, project_id)

    # Exact reverse-rewind from current state back to `to_decision_code`
    cur_facts = _load_facts_map(conn, project_id)
    target_idx = -1
    for idx, d in enumerate(decs):
        if d["decision_code"] == to_decision_code:
            target_idx = idx
            break
    if target_idx == -1:
        raise ValueError(f"决策编号不存在: {to_decision_code}")

    rewound = {k: dict(v) for k, v in cur_facts.items()}
    for d in reversed(decs[target_idx + 1 :]):
        for ch_key, pair in (d.get("changes") or {}).items():
            if ch_key.startswith("facts.") and isinstance(pair, list) and len(pair) == 2:
                fk = ch_key[len("facts.") :]
                old_v = pair[0]
                if fk in rewound:
                    rewound[fk]["value"] = old_v
                    rewound[fk]["status"] = "MISSING" if old_v is None else "CONFIRMED"
        applied.append(d["decision_code"])

    nodes_mem = evaluate_deduction_in_memory(pack, rewound, p, conn=conn)
    return {
        "ok": True,
        "project_id": project_id,
        "replayed_to": to_decision_code,
        "rewound_decisions": applied,
        "facts": rewound,
        "nodes": nodes_mem,
    }


def publish_ledger(conn: sqlite3.Connection, project_id: str, note: str = "", actor: str = "tianqi") -> Dict[str, Any]:
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)
    # Run fresh deduction right before freezing
    ded = run_project_deduction(conn, project_id)
    facts_map = _load_facts_map(conn, project_id)
    nodes_map = {n["node_key"]: n for n in ded["nodes"]}
    tech_contract = {k: v for k, v in facts_map.items() if v["category"] == "tech_decision"}
    basis = [dict(r) for r in conn.execute("SELECT * FROM project_basis WHERE project_id=? AND selected=1", (project_id,)).fetchall()]
    open_checks = [c for c in ded["checks"] if c["status"] != "resolved"]

    next_ver = int(p.get("current_ledger_version") or 0) + 1
    snapshot_core = {
        "project": {k: p[k] for k in ("id", "name", "region", "industry", "sub_industry", "build_type", "pack_id")},
        "facts": {k: {"value": v["value"], "unit": v["unit"], "status": v["status"], "source_ref": v["source_ref"]} for k, v in facts_map.items()},
        "nodes": {k: {"value": v["value"], "unit": v["unit"], "status": v["status"], "formula_expr": v["formula_expr"]} for k, v in nodes_map.items()},
        "tech_contract": {k: v["value"] for k, v in tech_contract.items()},
        "basis_ids": sorted(b["ref_id"] for b in basis if b.get("ref_id")),
    }
    sha = compute_ledger_sha256(snapshot_core)
    lid = f"ldg-{project_id}-v{next_ver}"
    now = utc_now()

    conn.execute(
        """
        INSERT INTO project_ledgers (
            id, project_id, version, ledger_sha256, facts_snapshot_json,
            nodes_snapshot_json, tech_contract_json, basis_snapshot_json,
            open_checks_json, sensitivity_json, data_request_json, note,
            published_by, published_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lid, project_id, next_ver, sha,
            json.dumps(facts_map, ensure_ascii=False),
            json.dumps(nodes_map, ensure_ascii=False),
            json.dumps(tech_contract, ensure_ascii=False),
            json.dumps(basis, ensure_ascii=False),
            json.dumps(open_checks, ensure_ascii=False),
            json.dumps(ded["sensitivity"], ensure_ascii=False),
            json.dumps(ded["data_request"], ensure_ascii=False),
            note or f"发布底账 v{next_ver}",
            actor, now,
        ),
    )
    conn.execute("UPDATE projects SET current_ledger_version=?, status='deduced', updated_at=? WHERE id=?", (next_ver, now, project_id))
    append_decision(
        conn, project_id, actor=actor, channel="ui",
        summary=f"发布底账快照 v{next_ver} (sha256:{sha[:12]})",
        changes={"ledger_version": [next_ver - 1, next_ver]},
        evidence_ref=note, ledger_version=next_ver,
    )
    conn.commit()
    return get_ledger(conn, project_id, version=next_ver)


def get_ledger(conn: sqlite3.Connection, project_id: str, version: Optional[int] = None) -> Dict[str, Any]:
    if version:
        row = conn.execute("SELECT * FROM project_ledgers WHERE project_id=? AND version=?", (project_id, int(version))).fetchone()
    else:
        row = conn.execute("SELECT * FROM project_ledgers WHERE project_id=? ORDER BY version DESC LIMIT 1", (project_id,)).fetchone()
    if not row:
        return {"ok": False, "found": False, "error": "该项目尚未发布底账快照"}
    d = dict(row)
    return {
        "ok": True,
        "found": True,
        "ledger": {
            "id": d["id"],
            "project_id": d["project_id"],
            "version": d["version"],
            "ledger_sha256": d["ledger_sha256"],
            "facts": json.loads(d["facts_snapshot_json"] or "{}"),
            "nodes": json.loads(d["nodes_snapshot_json"] or "{}"),
            "tech_contract": json.loads(d["tech_contract_json"] or "{}"),
            "basis": json.loads(d["basis_snapshot_json"] or "[]"),
            "open_checks": json.loads(d["open_checks_json"] or "[]"),
            "sensitivity": json.loads(d["sensitivity_json"] or "[]"),
            "data_request": json.loads(d["data_request_json"] or "[]"),
            "note": d["note"],
            "published_by": d["published_by"],
            "published_at": d["published_at"],
        },
    }


def list_ledgers(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    rows = conn.execute(
        "SELECT id, project_id, version, ledger_sha256, note, published_by, published_at FROM project_ledgers WHERE project_id=? ORDER BY version DESC",
        (project_id,),
    ).fetchall()
    return {"ok": True, "total": len(rows), "items": [dict(r) for r in rows]}


def diff_ledgers(conn: sqlite3.Connection, project_id: str, from_version: int, to_version: int) -> Dict[str, Any]:
    l1 = get_ledger(conn, project_id, from_version)
    l2 = get_ledger(conn, project_id, to_version)
    if not l1.get("found") or not l2.get("found"):
        raise ValueError("对比底账版本不存在")
    a, b = l1["ledger"], l2["ledger"]
    fact_diffs = []
    for k in sorted(set(a["facts"]) | set(b["facts"])):
        va = (a["facts"].get(k) or {}).get("value")
        vb = (b["facts"].get(k) or {}).get("value")
        if va != vb:
            fact_diffs.append({"key": k, "label": (b["facts"].get(k) or a["facts"].get(k) or {}).get("label") or k, "old": va, "new": vb})
    node_diffs = []
    for k in sorted(set(a["nodes"]) | set(b["nodes"])):
        va = (a["nodes"].get(k) or {}).get("value")
        vb = (b["nodes"].get(k) or {}).get("value")
        if va != vb:
            node_diffs.append({"key": k, "label": (b["nodes"].get(k) or a["nodes"].get(k) or {}).get("label") or k, "unit": (b["nodes"].get(k) or {}).get("unit") or "", "old": va, "new": vb})
    return {
        "ok": True,
        "from_version": from_version,
        "to_version": to_version,
        "from_sha256": a["ledger_sha256"],
        "to_sha256": b["ledger_sha256"],
        "fact_diffs": fact_diffs,
        "node_diffs": node_diffs,
    }
