from __future__ import annotations

import copy
import hashlib
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

from db import DEFAULT_DB_PATH, utc_now


class SchemaValidationError(ValueError):
    def __init__(self, message: str, line: int = 1, field: str = ""):
        super().__init__(message)
        self.line = int(line or 1)
        self.field = str(field or "")


VALID_KINDS = {"standard", "report"}
CANONICAL_OPS = {
    "contains_any": "contains_any",
    "包含任一": "contains_any",
    "not_contains": "not_contains",
    "不包含": "not_contains",
    "equals": "equals",
    "等于": "equals",
    "matches_regex": "matches_regex",
    "匹配正则": "matches_regex",
}

RULE_GROUP_WHITELIST: Dict[str, Dict[str, Dict[str, Set[str]]]] = {
    "report": {
        "outline": {
            "subjects": {"heading_text", "标题文本", "section_path", "章节路径", "paragraph_text", "正文文本"},
            "ops": set(CANONICAL_OPS.keys()),
            "actions": {"map_section", "归入章节", "set_appendix", "标记附录"},
        },
        "dirty": {
            "subjects": {"paragraph_text", "段落文本", "table_header", "表格表头", "file_name", "文件名", "project_nature", "项目性质"},
            "ops": set(CANONICAL_OPS.keys()),
            "actions": {"flag_dirty", "标记残留", "flag_confirm", "标记待确认"},
        },
    },
    "standard": {
        "clause": {
            "subjects": {"clause_text", "条文文本", "page_number", "page_num", "所在页面", "table_ref", "表格编号"},
            "ops": set(CANONICAL_OPS.keys()),
            "actions": {"boost_priority", "提升优先级", "send_to_ai", "送 AI 精炼", "skip_ai", "跳过精炼"},
        },
        "chapter": {
            "subjects": {"param_name", "参数名称", "clause_text", "条文文本", "doc_title", "std_name", "标准名称"},
            "ops": set(CANONICAL_OPS.keys()),
            "actions": {"bind_chapter", "关联可研章节"},
        },
        "role": {
            "subjects": {"doc_code", "std_code", "标准编号", "doc_title", "std_name", "标准名称", "rel_path", "相对路径"},
            "ops": set(CANONICAL_OPS.keys()),
            "actions": {"assign_folder", "归入文件夹", "assign_role", "归类角色"},
        },
    },
}

VALID_COLORS = {"yellow", "green", "lightGray", "cyan"}


def _normalize_kind(raw: str) -> str:
    k = str(raw or "").strip()
    if k == "history_report":
        return "report"
    return k


def _parse_json(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return copy.deepcopy(default)
    if isinstance(raw, (dict, list)):
        return copy.deepcopy(raw)
    try:
        return json.loads(raw)
    except Exception:
        return copy.deepcopy(default)


def _build_yaml_line_map(node: Any, prefix: str = "", out: Optional[Dict[str, int]] = None) -> Dict[str, int]:
    if out is None:
        out = {}
    if node is None:
        return out
    line = (node.start_mark.line + 1) if getattr(node, "start_mark", None) else 1
    if prefix:
        out[prefix] = line
    if isinstance(node, yaml.MappingNode):
        for k_node, v_node in node.value:
            key = str(getattr(k_node, "value", "") or "")
            child_path = f"{prefix}.{key}" if prefix else key
            k_line = (k_node.start_mark.line + 1) if getattr(k_node, "start_mark", None) else line
            out[child_path] = k_line
            _build_yaml_line_map(v_node, child_path, out)
    elif isinstance(node, yaml.SequenceNode):
        for idx, item_node in enumerate(node.value):
            child_path = f"{prefix}[{idx}]"
            _build_yaml_line_map(item_node, child_path, out)
    return out


def _find_line(line_map: Optional[Dict[str, int]], field_path: str) -> int:
    if not line_map or not field_path:
        return 1
    cur = field_path
    while cur:
        if cur in line_map:
            return line_map[cur]
        if "." in cur:
            cur = cur.rsplit(".", 1)[0]
        elif "[" in cur:
            cur = cur.rsplit("[", 1)[0]
        else:
            break
    return 1


def get_inheritance_chain(
    conn: sqlite3.Connection,
    extractor_id: str,
    override_parent_id: Optional[str] = None,
    use_override_parent: bool = False,
) -> List[Dict[str, Any]]:
    """Walk parent_id up to root with DFS cycle detection; return [root, ..., target]."""
    chain_rev: List[Dict[str, Any]] = []
    visited: Set[str] = set()
    cur_id: Optional[str] = extractor_id
    first = True
    while cur_id:
        if cur_id in visited:
            raise SchemaValidationError(f"检测到抽取器继承环路: {cur_id}", line=1, field="extends")
        visited.add(cur_id)
        row = conn.execute("SELECT * FROM extractors WHERE id=?", (cur_id,)).fetchone()
        if not row:
            if first:
                raise ValueError(f"抽取器不存在: {cur_id}")
            raise SchemaValidationError(f"上级继承抽取器不存在: {cur_id}", line=1, field="extends")
        d = dict(row)
        chain_rev.append(d)
        if first and use_override_parent:
            cur_id = override_parent_id
        else:
            cur_id = d.get("parent_id")
        first = False
    chain_rev.reverse()
    return chain_rev


def merge_extractor_configs(
    chain_rows: List[Dict[str, Any]],
    target_use_draft: bool = True,
) -> Dict[str, Any]:
    """Merge inheritance chain [root, ..., leaf] deterministically."""
    if not chain_rows:
        return {}

    merged: Dict[str, Any] = {
        "id": chain_rows[-1]["id"],
        "name": chain_rows[-1]["name"],
        "kind": chain_rows[-1]["kind"],
        "extends": chain_rows[-1].get("parent_id"),
        "inherit_mode": chain_rows[-1].get("inherit_mode") or "inherit",
        "scope": {"spaces": [], "industries": [], "keywords": [], "folders": [], "prefixes": [], "types": []},
        "knowledge_types": [],
        "focus_variables": [],
        "fields": [],
        "rules": {},
        "ai": {"auto_refine": True, "paid_batch_confirm_over": 5, "max_tokens_per_doc": 16000, "steps": []},
        "verify": {
            "quote_grounding_required": True,
            "numeric_grounding_required": True,
            "legacy_regex_rules": False,
        },
    }

    ku_types_map: Dict[str, Dict[str, Any]] = {}
    ku_types_order: List[str] = []
    focus_vars_map: Dict[str, Dict[str, Any]] = {}
    focus_vars_order: List[str] = []
    fields_map: Dict[str, Dict[str, Any]] = {}
    fields_order: List[str] = []
    rules_lists: Dict[str, Dict[str, Dict[str, Any]]] = {}
    rules_orders: Dict[str, List[str]] = {}
    colors_map: Dict[str, Dict[str, Any]] = {}
    colors_order: List[str] = []
    skels_map: Dict[str, Dict[str, Any]] = {}
    skels_order: List[str] = []
    steps_map: Dict[str, Dict[str, Any]] = {}
    steps_order: List[str] = []

    leaf_idx = len(chain_rows) - 1

    for idx, row in enumerate(chain_rows):
        is_leaf = idx == leaf_idx
        raw_cfg = (
            _parse_json(row["draft_config_json"], None)
            if (is_leaf and target_use_draft and row.get("draft_config_json"))
            else _parse_json(row.get("published_config_json"), {})
        )
        if not isinstance(raw_cfg, dict):
            raw_cfg = {}

        src_id = row["id"]
        src_name = row["name"]

        # Scope merge: spaces is per-extractor when leaf defines it; other non-empty lists override parent
        sc = raw_cfg.get("scope")
        if isinstance(sc, dict):
            if is_leaf and "spaces" in sc:
                merged["scope"]["spaces"] = list(sc.get("spaces") or [])
            elif not is_leaf and sc.get("spaces") and not merged["scope"]["spaces"]:
                merged["scope"]["spaces"] = list(sc.get("spaces") or [])
            for k in ("industries", "keywords", "folders", "prefixes", "types"):
                if sc.get(k):
                    merged["scope"][k] = list(sc.get(k) or [])

        # Knowledge types merge by type
        for kt in raw_cfg.get("knowledge_types") or []:
            if not isinstance(kt, dict) or not kt.get("type"):
                continue
            ktype = str(kt["type"])
            kcopy = copy.deepcopy(kt)
            if ktype in ku_types_map:
                base = copy.deepcopy(ku_types_map[ktype])
                base.update(kcopy)
                kcopy = base
                kcopy["source"] = "overridden" if is_leaf else "inherited"
            else:
                kcopy["source"] = "local" if is_leaf else "inherited"
                ku_types_order.append(ktype)
            if "enabled" not in kcopy:
                kcopy["enabled"] = True
            kcopy["source_extractor_id"] = src_id
            kcopy["source_extractor_name"] = src_name
            ku_types_map[ktype] = kcopy

        # Focus variables merge by var_id (accepts string ID or dict {var_id, aliases_override, range_override, enabled})
        for fv in raw_cfg.get("focus_variables") or []:
            if isinstance(fv, str) and fv.strip():
                fv_obj = {"var_id": fv.strip(), "enabled": True}
            elif isinstance(fv, dict) and fv.get("var_id"):
                fv_obj = copy.deepcopy(fv)
            else:
                continue
            vid = str(fv_obj["var_id"]).strip()
            if vid in focus_vars_map:
                base = copy.deepcopy(focus_vars_map[vid])
                base.update(fv_obj)
                fv_obj = base
                fv_obj["source"] = "overridden" if is_leaf else "inherited"
            else:
                fv_obj["source"] = "local" if is_leaf else "inherited"
                focus_vars_order.append(vid)
            if "enabled" not in fv_obj:
                fv_obj["enabled"] = True
            fv_obj["source_extractor_id"] = src_id
            fv_obj["source_extractor_name"] = src_name
            focus_vars_map[vid] = fv_obj

        # Fields merge by key
        for fld in raw_cfg.get("fields") or []:
            if not isinstance(fld, dict) or not fld.get("key"):
                continue
            fkey = str(fld["key"])
            fcopy = copy.deepcopy(fld)
            if fkey in fields_map:
                base = copy.deepcopy(fields_map[fkey])
                base.update(fcopy)
                fcopy = base
                fcopy["source"] = "overridden" if is_leaf else "inherited"
            else:
                fcopy["source"] = "local" if is_leaf else "inherited"
                fields_order.append(fkey)
            fcopy["source_extractor_id"] = src_id
            fcopy["source_extractor_name"] = src_name
            if fcopy.get("disabled") is True:
                fcopy["enabled"] = False
            elif "enabled" not in fcopy:
                fcopy["enabled"] = True
            fields_map[fkey] = fcopy

        # Rules merge
        rules_obj = raw_cfg.get("rules") or {}
        if isinstance(rules_obj, dict):
            for grp_name, grp_val in rules_obj.items():
                if grp_name == "color_semantics" and isinstance(grp_val, list):
                    for citem in grp_val:
                        if not isinstance(citem, dict) or not citem.get("color"):
                            continue
                        col = str(citem["color"])
                        ccopy = copy.deepcopy(citem)
                        if col in colors_map:
                            base = copy.deepcopy(colors_map[col])
                            base.update(ccopy)
                            ccopy = base
                            ccopy["source"] = "overridden" if is_leaf else "inherited"
                        else:
                            ccopy["source"] = "local" if is_leaf else "inherited"
                            colors_order.append(col)
                        if ccopy.get("disabled") is True:
                            ccopy["enabled"] = False
                        elif "enabled" not in ccopy:
                            ccopy["enabled"] = True
                        ccopy["source_extractor_id"] = src_id
                        ccopy["source_extractor_name"] = src_name
                        colors_map[col] = ccopy
                elif grp_name == "skeletons" and isinstance(grp_val, list):
                    for sk in grp_val:
                        if not isinstance(sk, dict) or not sk.get("section"):
                            continue
                        sec = str(sk["section"])
                        scopy = copy.deepcopy(sk)
                        if sec in skels_map:
                            base = copy.deepcopy(skels_map[sec])
                            base.update(scopy)
                            scopy = base
                            scopy["source"] = "overridden" if is_leaf else "inherited"
                        else:
                            scopy["source"] = "local" if is_leaf else "inherited"
                            skels_order.append(sec)
                        scopy["source_extractor_id"] = src_id
                        scopy["source_extractor_name"] = src_name
                        skels_map[sec] = scopy
                elif isinstance(grp_val, list):
                    gmap = rules_lists.setdefault(grp_name, {})
                    gord = rules_orders.setdefault(grp_name, [])
                    for ritem in grp_val:
                        if not isinstance(ritem, dict) or not ritem.get("id"):
                            continue
                        rid = str(ritem["id"])
                        rcopy = copy.deepcopy(ritem)
                        if rid in gmap:
                            base = copy.deepcopy(gmap[rid])
                            base.update(rcopy)
                            rcopy = base
                            rcopy["source"] = "overridden" if is_leaf else "inherited"
                        else:
                            rcopy["source"] = "local" if is_leaf else "inherited"
                            gord.append(rid)
                        if rcopy.get("disabled") is True:
                            rcopy["enabled"] = False
                        elif "enabled" not in rcopy:
                            rcopy["enabled"] = True
                        rcopy["source_extractor_id"] = src_id
                        rcopy["source_extractor_name"] = src_name
                        gmap[rid] = rcopy

        # Apply declarative overrides
        for ov in raw_cfg.get("overrides") or []:
            if not isinstance(ov, dict):
                continue
            ttype = ov.get("target_type")
            if ttype == "field" and ov.get("key") in fields_map:
                fkey = str(ov["key"])
                tgt = fields_map[fkey]
                for ok, oval in ov.items():
                    if ok in ("target_type", "key"):
                        continue
                    tgt[ok] = copy.deepcopy(oval)
                tgt["source"] = "overridden" if is_leaf else "inherited"
                tgt["source_extractor_id"] = src_id
                tgt["source_extractor_name"] = src_name
            elif ttype == "rule" and ov.get("id"):
                rid = str(ov["id"])
                for grp_name, gmap in rules_lists.items():
                    if rid in gmap:
                        tgt = gmap[rid]
                        if ov.get("values_add") and tgt.get("when"):
                            cur_vals = list(tgt["when"][0].get("values") or [])
                            for v in ov["values_add"]:
                                if v not in cur_vals:
                                    cur_vals.append(v)
                            tgt["when"][0]["values"] = cur_vals
                        for ok, oval in ov.items():
                            if ok in ("target_type", "id", "group", "values_add"):
                                continue
                            tgt[ok] = copy.deepcopy(oval)
                        if tgt.get("disabled") is True:
                            tgt["enabled"] = False
                        tgt["source"] = "overridden" if is_leaf else "inherited"
                        tgt["source_extractor_id"] = src_id
                        tgt["source_extractor_name"] = src_name

        # AI config merge
        ai_obj = raw_cfg.get("ai")
        if isinstance(ai_obj, dict):
            for ak in ("auto_refine", "paid_batch_confirm_over", "max_tokens_per_doc"):
                if ak in ai_obj:
                    merged["ai"][ak] = ai_obj[ak]
            for st in ai_obj.get("steps") or []:
                if not isinstance(st, dict) or not st.get("id"):
                    continue
                sid = str(st["id"])
                stcopy = copy.deepcopy(st)
                if sid in steps_map:
                    base = copy.deepcopy(steps_map[sid])
                    base.update(stcopy)
                    stcopy = base
                    stcopy["source"] = "overridden" if is_leaf else "inherited"
                else:
                    stcopy["source"] = "local" if is_leaf else "inherited"
                    steps_order.append(sid)
                if stcopy.get("disabled") is True:
                    stcopy["enabled"] = False
                elif "enabled" not in stcopy:
                    stcopy["enabled"] = True
                steps_map[sid] = stcopy

        # Verify config merge (quote & numeric grounding are always locked ON per Section 11.3)
        ver_obj = raw_cfg.get("verify")
        if isinstance(ver_obj, dict):
            for vk, vv in ver_obj.items():
                merged["verify"][vk] = copy.deepcopy(vv)
        merged["verify"]["quote_grounding_required"] = True
        merged["verify"]["numeric_grounding_required"] = True

    merged["knowledge_types"] = [ku_types_map[k] for k in ku_types_order]
    merged["focus_variables"] = [focus_vars_map[k] for k in focus_vars_order]
    merged["fields"] = [fields_map[k] for k in fields_order]
    for grp_name, gord in rules_orders.items():
        merged["rules"][grp_name] = [rules_lists[grp_name][rid] for rid in gord]
    if colors_order:
        merged["rules"]["color_semantics"] = [colors_map[c] for c in colors_order]
    if skels_order:
        merged["rules"]["skeletons"] = [skels_map[s] for s in skels_order]
    merged["ai"]["steps"] = [steps_map[sid] for sid in steps_order]
    return merged


def resolve_effective_extractor(
    conn: sqlite3.Connection,
    extractor_id: str,
    use_draft: bool = False,
) -> Dict[str, Any]:
    chain_rows = get_inheritance_chain(conn, extractor_id)
    return merge_extractor_configs(chain_rows, target_use_draft=use_draft)


def validate_extractor_config(
    cfg: Dict[str, Any],
    expected_kind: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
    extractor_id: Optional[str] = None,
    line_map: Optional[Dict[str, int]] = None,
    strict_regex: bool = True,
) -> Dict[str, Any]:
    if not isinstance(cfg, dict):
        raise SchemaValidationError("配置顶层必须为对象（YAML Mapping）", line=1, field="root")

    out = copy.deepcopy(cfg)
    raw_kind = _normalize_kind(str(out.get("kind") or expected_kind or ""))
    if raw_kind not in VALID_KINDS:
        raise SchemaValidationError(
            f"无效的文档类型 kind: {raw_kind!r}（仅允许 standard 或 report）",
            line=_find_line(line_map, "kind"),
            field="kind",
        )
    if expected_kind and raw_kind != _normalize_kind(expected_kind):
        raise SchemaValidationError(
            f"文档类型 kind 不匹配：期望 {expected_kind}，实际 {raw_kind}",
            line=_find_line(line_map, "kind"),
            field="kind",
        )
    out["kind"] = raw_kind

    parent_ref = out.get("extends") or out.get("parent_id")
    if parent_ref:
        parent_ref = str(parent_ref).strip()
        if extractor_id and parent_ref == extractor_id:
            raise SchemaValidationError("抽取器不能继承自身", line=_find_line(line_map, "extends"), field="extends")
        if conn is not None:
            # Check existence & cycle
            if extractor_id and conn.execute("SELECT 1 FROM extractors WHERE id=?", (extractor_id,)).fetchone():
                try:
                    get_inheritance_chain(conn, extractor_id, override_parent_id=parent_ref, use_override_parent=True)
                except ValueError as e:
                    raise SchemaValidationError(str(e), line=_find_line(line_map, "extends"), field="extends")
            else:
                try:
                    get_inheritance_chain(conn, parent_ref)
                except ValueError as e:
                    raise SchemaValidationError(str(e), line=_find_line(line_map, "extends"), field="extends")

    # Knowledge types validation (optional, KU schema v2)
    ku_types = out.get("knowledge_types")
    if ku_types is not None:
        if not isinstance(ku_types, list):
            raise SchemaValidationError("knowledge_types 必须为数组", line=_find_line(line_map, "knowledge_types"), field="knowledge_types")
        from knowledge_schema import REPORT_UNIT_TYPES, STANDARD_UNIT_TYPES
        allowed_kt = set(STANDARD_UNIT_TYPES if raw_kind == "standard" else REPORT_UNIT_TYPES)
        for idx, kt in enumerate(ku_types):
            kpath = f"knowledge_types[{idx}]"
            if not isinstance(kt, dict) or str(kt.get("type") or "") not in allowed_kt:
                raise SchemaValidationError(
                    f"无效的知识类型: {kt.get('type') if isinstance(kt, dict) else kt}",
                    line=_find_line(line_map, f"{kpath}.type"),
                    field=f"{kpath}.type",
                )

    # Focus variables validation (optional, KU schema v2)
    fvars = out.get("focus_variables")
    if fvars is not None:
        if not isinstance(fvars, list):
            raise SchemaValidationError("focus_variables 必须为数组", line=_find_line(line_map, "focus_variables"), field="focus_variables")
        for idx, fv in enumerate(fvars):
            fvpath = f"focus_variables[{idx}]"
            if isinstance(fv, str):
                if not fv.strip():
                    raise SchemaValidationError("focus_variables 变量 ID 不能为空", line=_find_line(line_map, fvpath), field=fvpath)
            elif isinstance(fv, dict):
                if not str(fv.get("var_id") or "").strip():
                    raise SchemaValidationError("focus_variables.var_id 不能为空", line=_find_line(line_map, f"{fvpath}.var_id"), field=f"{fvpath}.var_id")
                rng = fv.get("range_override")
                if rng is not None:
                    if not isinstance(rng, list) or len(rng) != 2:
                        raise SchemaValidationError("range_override 必须为 [min, max]", line=_find_line(line_map, f"{fvpath}.range_override"), field=f"{fvpath}.range_override")
            else:
                raise SchemaValidationError("focus_variables 条目必须为变量ID或对象", line=_find_line(line_map, fvpath), field=fvpath)

    # Enforce locked hard verification gates
    if isinstance(out.get("verify"), dict):
        out["verify"]["quote_grounding_required"] = True
        out["verify"]["numeric_grounding_required"] = True

    # Fields validation
    fields = out.get("fields")
    if fields is not None:
        if not isinstance(fields, list):
            raise SchemaValidationError("fields 必须为数组", line=_find_line(line_map, "fields"), field="fields")
        seen_keys: Set[str] = set()
        for idx, f in enumerate(fields):
            fpath = f"fields[{idx}]"
            if not isinstance(f, dict):
                raise SchemaValidationError("field 条目必须为对象", line=_find_line(line_map, fpath), field=fpath)
            fkey = str(f.get("key") or "").strip()
            if not fkey:
                raise SchemaValidationError("字段 key 不能为空", line=_find_line(line_map, f"{fpath}.key"), field=f"{fpath}.key")
            if fkey in seen_keys:
                raise SchemaValidationError(f"字段 key 重复: {fkey}", line=_find_line(line_map, f"{fpath}.key"), field=f"{fpath}.key")
            seen_keys.add(fkey)
            rng = f.get("range")
            if rng is not None:
                if not isinstance(rng, list) or len(rng) != 2:
                    raise SchemaValidationError(f"字段 {fkey} 的 range 必须为 [min, max] 或 null", line=_find_line(line_map, f"{fpath}.range"), field=f"{fpath}.range")
                try:
                    float(rng[0])
                    float(rng[1])
                except Exception:
                    raise SchemaValidationError(f"字段 {fkey} 的 range 数值无效", line=_find_line(line_map, f"{fpath}.range"), field=f"{fpath}.range")

    # Rules validation
    rules = out.get("rules")
    if rules is not None:
        if not isinstance(rules, dict):
            raise SchemaValidationError("rules 必须为对象", line=_find_line(line_map, "rules"), field="rules")
        allowed_groups = RULE_GROUP_WHITELIST[raw_kind]
        for grp_name, grp_val in rules.items():
            gpath = f"rules.{grp_name}"
            if grp_name == "color_semantics":
                if raw_kind != "report":
                    raise SchemaValidationError("仅历史报告抽取器支持 color_semantics", line=_find_line(line_map, gpath), field=gpath)
                if not isinstance(grp_val, list):
                    raise SchemaValidationError("color_semantics 必须为数组", line=_find_line(line_map, gpath), field=gpath)
                for cidx, citem in enumerate(grp_val):
                    cpath = f"{gpath}[{cidx}]"
                    if not isinstance(citem, dict) or citem.get("color") not in VALID_COLORS:
                        raise SchemaValidationError(f"无效高亮颜色: {citem.get('color') if isinstance(citem, dict) else citem}", line=_find_line(line_map, f"{cpath}.color"), field=f"{cpath}.color")
                continue
            if grp_name == "skeletons":
                if raw_kind != "report":
                    raise SchemaValidationError("仅历史报告抽取器支持 skeletons", line=_find_line(line_map, gpath), field=gpath)
                if not isinstance(grp_val, list):
                    raise SchemaValidationError("skeletons 必须为数组", line=_find_line(line_map, gpath), field=gpath)
                for sidx, sk in enumerate(grp_val):
                    spath = f"{gpath}[{sidx}]"
                    if not isinstance(sk, dict) or not str(sk.get("section") or "").strip():
                        raise SchemaValidationError("skeleton 必须包含 section", line=_find_line(line_map, f"{spath}.section"), field=f"{spath}.section")
                continue

            if grp_name not in allowed_groups:
                raise SchemaValidationError(
                    f"类型 {raw_kind} 不支持的规则组: {grp_name}",
                    line=_find_line(line_map, gpath),
                    field=gpath,
                )
            if not isinstance(grp_val, list):
                raise SchemaValidationError(f"{gpath} 必须为数组", line=_find_line(line_map, gpath), field=gpath)

            wl = allowed_groups[grp_name]
            for ridx, ritem in enumerate(grp_val):
                rpath = f"{gpath}[{ridx}]"
                if not isinstance(ritem, dict):
                    raise SchemaValidationError("规则条目必须为对象", line=_find_line(line_map, rpath), field=rpath)
                if not str(ritem.get("id") or "").strip():
                    raise SchemaValidationError("规则 id 不能为空", line=_find_line(line_map, f"{rpath}.id"), field=f"{rpath}.id")
                when_list = ritem.get("when")
                if not isinstance(when_list, list) or not when_list:
                    raise SchemaValidationError("规则缺少 when 条件列表", line=_find_line(line_map, f"{rpath}.when"), field=f"{rpath}.when")
                for widx, cond in enumerate(when_list):
                    wpath = f"{rpath}.when[{widx}]"
                    if not isinstance(cond, dict):
                        raise SchemaValidationError("when 条件必须为对象", line=_find_line(line_map, wpath), field=wpath)
                    subj = str(cond.get("subject") or "").strip()
                    op = str(cond.get("op") or "").strip()
                    if subj not in wl["subjects"]:
                        raise SchemaValidationError(
                            f"规则组 {grp_name} 不允许的 subject: {subj!r}",
                            line=_find_line(line_map, f"{wpath}.subject"),
                            field=f"{wpath}.subject",
                        )
                    if op not in wl["ops"]:
                        raise SchemaValidationError(
                            f"规则组 {grp_name} 不允许的运算符 op: {op!r}",
                            line=_find_line(line_map, f"{wpath}.op"),
                            field=f"{wpath}.op",
                        )
                    vals = cond.get("values")
                    if not isinstance(vals, list) or not vals:
                        raise SchemaValidationError("条件 values 必须为非空数组", line=_find_line(line_map, f"{wpath}.values"), field=f"{wpath}.values")
                    if strict_regex and CANONICAL_OPS.get(op) == "matches_regex":
                        for vidx, pat in enumerate(vals):
                            try:
                                re.compile(str(pat))
                            except re.error as re_err:
                                raise SchemaValidationError(
                                    f"正则表达式语法错误: {re_err}",
                                    line=_find_line(line_map, f"{wpath}.values[{vidx}]"),
                                    field=f"{wpath}.values[{vidx}]",
                                )
                then_obj = ritem.get("then")
                if not isinstance(then_obj, dict):
                    raise SchemaValidationError("规则缺少 then 动作", line=_find_line(line_map, f"{rpath}.then"), field=f"{rpath}.then")
                act = str(then_obj.get("action") or "").strip()
                if act not in wl["actions"]:
                    raise SchemaValidationError(
                        f"规则组 {grp_name} 不允许的动作 action: {act!r}",
                        line=_find_line(line_map, f"{rpath}.then.action"),
                        field=f"{rpath}.then.action",
                    )

    # AI steps validation
    ai_obj = out.get("ai")
    if ai_obj is not None:
        if not isinstance(ai_obj, dict):
            raise SchemaValidationError("ai 配置必须为对象", line=_find_line(line_map, "ai"), field="ai")
        steps = ai_obj.get("steps")
        if steps is not None:
            if not isinstance(steps, list):
                raise SchemaValidationError("ai.steps 必须为数组", line=_find_line(line_map, "ai.steps"), field="ai.steps")
            for sidx, st in enumerate(steps):
                spath = f"ai.steps[{sidx}]"
                if not isinstance(st, dict) or not str(st.get("id") or "").strip():
                    raise SchemaValidationError("AI 步骤必须包含 id", line=_find_line(line_map, f"{spath}.id"), field=f"{spath}.id")
                mref = str(st.get("model_ref") or "").strip()
                if mref and conn is not None:
                    mrow = conn.execute("SELECT id FROM model_configs WHERE id=? OR model_id=?", (mref, mref)).fetchone()
                    if not mrow:
                        raise SchemaValidationError(
                            f"引用的模型不存在: {mref}",
                            line=_find_line(line_map, f"{spath}.model_ref"),
                            field=f"{spath}.model_ref",
                        )

    return out


# ---------------- Rule Evaluation ----------------

_SUBJECT_TO_CTX_KEYS = {
    "heading_text": ("heading_text", "text"),
    "标题文本": ("heading_text", "text"),
    "section_path": ("section_path", "text"),
    "章节路径": ("section_path", "text"),
    "paragraph_text": ("paragraph_text", "text"),
    "段落文本": ("paragraph_text", "text"),
    "正文文本": ("paragraph_text", "text"),
    "table_header": ("table_header", "text"),
    "表格表头": ("table_header", "text"),
    "file_name": ("file_name",),
    "文件名": ("file_name",),
    "project_nature": ("project_nature",),
    "项目性质": ("project_nature",),
    "clause_text": ("clause_text", "text"),
    "条文文本": ("clause_text", "text"),
    "page_number": ("page_number", "page_num", "text"),
    "page_num": ("page_num", "page_number", "text"),
    "所在页面": ("page_number", "page_num", "text"),
    "table_ref": ("table_ref", "text"),
    "表格编号": ("table_ref", "text"),
    "param_name": ("param_name", "text"),
    "参数名称": ("param_name", "text"),
    "doc_code": ("doc_code", "std_code", "text"),
    "std_code": ("std_code", "doc_code", "text"),
    "标准编号": ("doc_code", "std_code", "text"),
    "doc_title": ("doc_title", "std_name", "text"),
    "std_name": ("std_name", "doc_title", "text"),
    "标准名称": ("doc_title", "std_name", "text"),
    "rel_path": ("rel_path", "text"),
    "相对路径": ("rel_path", "text"),
}


def eval_condition(cond: Dict[str, Any], ctx: Dict[str, Any]) -> bool:
    subj = str(cond.get("subject") or "").strip()
    op = CANONICAL_OPS.get(str(cond.get("op") or "").strip(), "")
    vals = [str(v) for v in (cond.get("values") or []) if v is not None and str(v) != ""]
    if not op or not vals:
        return False

    val_str = ""
    for k in _SUBJECT_TO_CTX_KEYS.get(subj, (subj, "text")):
        if k in ctx and ctx[k] is not None:
            val_str = str(ctx[k])
            break

    if op == "contains_any":
        return any(v in val_str for v in vals)
    if op == "not_contains":
        return all(v not in val_str for v in vals)
    if op == "equals":
        return any(val_str.strip() == v.strip() for v in vals)
    if op == "matches_regex":
        for pat in vals:
            try:
                if re.search(pat, val_str):
                    return True
            except re.error:
                return False
        return False
    return False


def eval_rule(rule: Dict[str, Any], ctx: Dict[str, Any]) -> bool:
    if rule.get("enabled") is False or rule.get("disabled") is True:
        return False
    if rule.get("only_when_new_build"):
        pn = str(ctx.get("project_nature") or "新建")
        if pn != "新建":
            return False
    when_list = rule.get("when") or []
    if not when_list:
        return False
    return all(eval_condition(c, ctx) for c in when_list)


def probe_extractor_rules(
    conn: sqlite3.Connection,
    extractor_id: str,
    group: str,
    text: str,
    use_draft: bool = True,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    eff = resolve_effective_extractor(conn, extractor_id, use_draft=use_draft)
    rules_list = (eff.get("rules") or {}).get(group) or []
    ctx: Dict[str, Any] = {
        "text": str(text or ""),
        "file_name": "",
        "project_nature": "新建",
    }
    if isinstance(context, dict):
        ctx.update(context)

    matched_ids: List[str] = []
    hits: List[Dict[str, Any]] = []
    has_input = bool(str(text or "").strip()) or any(
        str(ctx.get(k) or "").strip()
        for k in (
            "heading_text", "section_path", "paragraph_text", "table_header",
            "file_name", "clause_text", "table_ref", "param_name",
            "doc_code", "std_code", "doc_title", "std_name", "rel_path", "text",
        )
    )
    if has_input:
        for r in rules_list:
            if not isinstance(r, dict):
                continue
            ok = eval_rule(r, ctx)
            if ok:
                rid = str(r.get("id") or "")
                matched_ids.append(rid)
                then_obj = r.get("then") or {}
                hits.append(
                    {
                        "id": rid,
                        "action": then_obj.get("action") or "",
                        "target": then_obj.get("target") or "",
                        "matched": True,
                    }
                )
    return {
        "ok": True,
        "group": group,
        "matched_rule_ids": matched_ids,
        "hits": hits,
        "matched_rules": hits,
        "count": len(matched_ids),
    }


# ---------------- Routing & Runtime Helpers ----------------

def route_extractor(
    conn: sqlite3.Connection,
    kind: str,
    space_id: str = "",
    industry: str = "",
    folder_path: str = "",
    text: str = "",
    filename: str = "",
    code: str = "",
) -> Tuple[str, int, Dict[str, Any]]:
    """Route document via ① space_id -> ② industry/code_prefix/keywords -> folder -> ③ generic default.
    Disabled extractors automatically fall back along parent_id to active ancestor/default.
    """
    norm_kind = _normalize_kind(kind)
    default_id = "std-general" if norm_kind == "standard" else "rep-gov"
    rows = [dict(r) for r in conn.execute("SELECT * FROM extractors WHERE kind=? ORDER BY is_builtin ASC, created_at ASC", (norm_kind,)).fetchall()]
    by_id = {r["id"]: r for r in rows}

    def _active_or_fallback(eid: str) -> str:
        cur = by_id.get(eid)
        visited: Set[str] = set()
        while cur and cur["id"] not in visited:
            visited.add(cur["id"])
            if cur["status"] == "active":
                return cur["id"]
            pid = cur.get("parent_id")
            cur = by_id.get(pid) if pid else None
        if default_id in by_id and by_id[default_id]["status"] == "active":
            return default_id
        for r in rows:
            if r["status"] == "active":
                return r["id"]
        return default_id

    parsed_scopes: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        cfg = _parse_json(r.get("published_config_json"), {})
        parsed_scopes[r["id"]] = cfg.get("scope") or {}

    # Priority 1: explicit project/department space_id match in scope.spaces
    if space_id:
        for r in rows:
            if r["status"] != "active":
                continue
            spaces = parsed_scopes.get(r["id"], {}).get("spaces") or []
            if space_id in spaces:
                eff_id = _active_or_fallback(r["id"])
                return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)

    # Priority 2: specific match (keywords -> code_prefixes/industries -> folders)
    probe_blob = f"{filename} {code} {industry} {folder_path} {text[:2500]}"
    ordered_candidates = [r for r in rows if r["id"] != default_id] + ([by_id[default_id]] if default_id in by_id else [])
    if norm_kind == "report":
        for r in ordered_candidates:
            if r["status"] != "active":
                continue
            sc = parsed_scopes.get(r["id"], {})
            inds = sc.get("industries") or []
            kws = sc.get("keywords") or []
            if industry and any(ind == industry or ind in industry for ind in inds):
                eff_id = _active_or_fallback(r["id"])
                return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)
            if r["id"] != default_id and kws and any(k in probe_blob for k in kws):
                eff_id = _active_or_fallback(r["id"])
                return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)
    else:
        # 2a. Explicit keyword match across non-default standard extractors
        for r in ordered_candidates:
            if r["status"] != "active" or r["id"] == default_id:
                continue
            sc = parsed_scopes.get(r["id"], {})
            kws = sc.get("keywords") or []
            if kws and any(k in probe_blob for k in kws):
                eff_id = _active_or_fallback(r["id"])
                return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)

        # 2b. Longest code_prefix / prefix match across non-default standard extractors
        best_prefix_match: Optional[Tuple[int, str]] = None
        for r in ordered_candidates:
            if r["status"] != "active" or r["id"] == default_id:
                continue
            sc = parsed_scopes.get(r["id"], {})
            prefs = [str(p) for p in (list(sc.get("code_prefixes") or []) + list(sc.get("prefixes") or [])) if p]
            for pf in prefs:
                if pf in (code or "") or pf in probe_blob:
                    cand = (len(pf), r["id"])
                    if best_prefix_match is None or cand[0] > best_prefix_match[0]:
                        best_prefix_match = cand
        if best_prefix_match is not None:
            eff_id = _active_or_fallback(best_prefix_match[1])
            return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)

    # 2c. Folder path match across non-default extractors
    for r in ordered_candidates:
        if r["status"] != "active" or r["id"] == default_id:
            continue
        sc = parsed_scopes.get(r["id"], {})
        flds = sc.get("folders") or []
        if folder_path and any(folder_path == fp or folder_path.startswith(fp + "/") for fp in flds):
            eff_id = _active_or_fallback(r["id"])
            return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)

    eff_id = _active_or_fallback(default_id)
    if eff_id in by_id:
        return eff_id, int(by_id[eff_id]["published_version"]), resolve_effective_extractor(conn, eff_id)
    return default_id, 1, {}


def extractor_to_report_packs(
    eff_cfg: Dict[str, Any],
    base_outline_pack: Dict[str, Any],
    base_industry_pack: Dict[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str], Dict[str, List[float]]]:
    """Convert effective report extractor config into runtime outline_pack, industry_pack, color_map, field_ranges."""
    outline_pack = copy.deepcopy(base_outline_pack or {})
    industry_pack = copy.deepcopy(base_industry_pack or {})
    color_map = {"yellow": "输入数据", "green": "标准规定", "lightGray": "可复用段落", "cyan": "AI写作推理计算"}
    field_ranges: Dict[str, List[float]] = {}

    if not eff_cfg:
        return outline_pack, industry_pack, color_map, field_ranges

    sc = eff_cfg.get("scope") or {}
    if sc.get("industries"):
        industry_pack["industry"] = str(sc["industries"][0])
    if sc.get("keywords"):
        industry_pack["industry_keywords"] = list(sc["keywords"])

    # Fields -> benchmark_keys + ranges
    bm_keys = dict(industry_pack.get("benchmark_keys") or {})
    for fld in eff_cfg.get("fields") or []:
        if not isinstance(fld, dict) or fld.get("enabled") is False:
            continue
        fkey = str(fld.get("key") or "").strip()
        if not fkey:
            continue
        syns = [str(s) for s in (fld.get("synonyms") or []) if s]
        if syns:
            bm_keys[fkey] = syns
        if isinstance(fld.get("range"), list) and len(fld["range"]) == 2:
            try:
                field_ranges[fkey] = [float(fld["range"][0]), float(fld["range"][1])]
            except Exception:
                pass
    industry_pack["benchmark_keys"] = bm_keys

    rules = eff_cfg.get("rules") or {}

    # Outline rules -> merge aliases into canonical_sections
    can_secs = {str(c.get("id")): c for c in outline_pack.get("canonical_sections", []) if c.get("id")}
    for orule in rules.get("outline") or []:
        if not isinstance(orule, dict) or orule.get("enabled") is False:
            continue
        tgt = str((orule.get("then") or {}).get("target") or "").strip()
        if tgt in can_secs:
            existing_al = list(can_secs[tgt].get("aliases") or [])
            for w in orule.get("when") or []:
                for v in w.get("values") or []:
                    if v not in existing_al:
                        existing_al.append(v)
            can_secs[tgt]["aliases"] = existing_al

    # Dirty rules -> cross_industry_dirty_terms
    dirty_list: List[Dict[str, Any]] = []
    for dr in rules.get("dirty") or []:
        if not isinstance(dr, dict) or dr.get("enabled") is False:
            continue
        reason = str((dr.get("then") or {}).get("target") or "").strip()
        sev = str(dr.get("severity") or ("warn" if (dr.get("then") or {}).get("action") in ("flag_confirm", "标记待确认") else "blocker"))
        when_list = dr.get("when") or []
        only_new = bool(dr.get("only_when_new_build")) or any(
            w.get("subject") in ("project_nature", "项目性质") and "新建" in (w.get("values") or [])
            for w in when_list
        )
        # Skip generic placeholder rule already handled by PLACEHOLDER_RE unless user added custom terms
        if dr.get("id") == "d-placeholder":
            continue
        for w in when_list:
            if w.get("subject") in ("paragraph_text", "段落文本", "table_header", "表格表头"):
                for term in w.get("values") or []:
                    if not term:
                        continue
                    dirty_list.append(
                        {
                            "term": str(term),
                            "reason": reason or f"命中规则 {dr.get('id')}",
                            "severity": sev,
                            "only_when_new_build": only_new,
                        }
                    )
    if "dirty" in rules and isinstance(rules.get("dirty"), list):
        industry_pack["cross_industry_dirty_terms"] = dirty_list
    elif dirty_list:
        industry_pack["cross_industry_dirty_terms"] = dirty_list

    # Color semantics
    for cs in rules.get("color_semantics") or []:
        if not isinstance(cs, dict):
            continue
        col = str(cs.get("color") or "")
        if col in color_map:
            if cs.get("enabled") is False:
                color_map[col] = ""
            elif cs.get("role"):
                color_map[col] = str(cs["role"])

    # Skeletons -> subsection_dimensions & chapter_templates
    sub_dims = dict(industry_pack.get("subsection_dimensions") or {})
    chap_tpls = dict(outline_pack.get("chapter_templates") or {})
    for sk in rules.get("skeletons") or []:
        if not isinstance(sk, dict) or not sk.get("section"):
            continue
        sec = str(sk["section"])
        entry = {
            "structure": list(sk.get("structure") or []),
            "dimensions": list(sk.get("dimensions") or []),
            "tables": list(sk.get("tables") or []),
        }
        if sec.startswith("sec.05.2."):
            sub_dims[sec] = entry
        else:
            chap_tpls[sec] = entry
    industry_pack["subsection_dimensions"] = sub_dims
    outline_pack["chapter_templates"] = chap_tpls

    return outline_pack, industry_pack, color_map, field_ranges


# ---------------- Summary, CRUD, Draft, YAML, Test-Run, Publish, Rollback ----------------

def _count_draft_changes(pub_cfg: Dict[str, Any], draft_cfg: Optional[Dict[str, Any]]) -> int:
    if not draft_cfg:
        return 0
    changes = 0
    if json.dumps(pub_cfg.get("scope"), sort_keys=True) != json.dumps(draft_cfg.get("scope"), sort_keys=True):
        changes += 1
    pub_f = {f.get("key"): f for f in (pub_cfg.get("fields") or []) if isinstance(f, dict)}
    dr_f = {f.get("key"): f for f in (draft_cfg.get("fields") or []) if isinstance(f, dict)}
    for k in set(pub_f.keys()) | set(dr_f.keys()):
        if pub_f.get(k) != dr_f.get(k):
            changes += 1
    pub_r = pub_cfg.get("rules") or {}
    dr_r = draft_cfg.get("rules") or {}
    for g in set(pub_r.keys()) | set(dr_r.keys()):
        if pub_r.get(g) != dr_r.get(g):
            changes += 1
    if json.dumps(pub_cfg.get("ai"), sort_keys=True) != json.dumps(draft_cfg.get("ai"), sort_keys=True):
        changes += 1
    if json.dumps(pub_cfg.get("verify"), sort_keys=True) != json.dumps(draft_cfg.get("verify"), sort_keys=True):
        changes += 1
    return max(changes, 1 if json.dumps(pub_cfg, sort_keys=True) != json.dumps(draft_cfg, sort_keys=True) else 0)


def _format_extractor_summary(conn: sqlite3.Connection, row: Any, eff_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    d = dict(row)
    eid = d["id"]
    kind = d["kind"]
    if eff_cfg is None:
        try:
            eff_cfg = resolve_effective_extractor(conn, eid, use_draft=False)
        except Exception:
            eff_cfg = _parse_json(d.get("published_config_json"), {})
    steps = (eff_cfg.get("ai") or {}).get("steps") or []
    # Prefer the primary semantic extraction step (`rules` for standards, `derive` for reports) over `meta`
    preferred_step_ids = ("rules", "derive", "skeleton", "ner", "meta")
    step_by_id = {str(st.get("id") or ""): st for st in steps if isinstance(st, dict) and st.get("enabled", True)}
    default_model_ref = ""
    for sid in preferred_step_ids:
        st = step_by_id.get(sid)
        if st and st.get("model_ref"):
            default_model_ref = str(st["model_ref"])
            break
    if not default_model_ref:
        for st in steps:
            if isinstance(st, dict) and st.get("enabled", True) and st.get("model_ref"):
                default_model_ref = str(st["model_ref"])
                break
    vision_model_ref = "local_qwen_vl" if kind == "standard" else ""

    if kind == "standard":
        doc_count = conn.execute("SELECT COUNT(*) FROM standards WHERE extractor_id=?", (eid,)).fetchone()[0]
        total_p = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN p.confirmed=1 THEN 1 ELSE 0 END) FROM standard_params p JOIN standards s ON p.standard_id=s.id WHERE s.extractor_id=?",
            (eid,),
        ).fetchone()
        tot, conf = int(total_p[0] or 0), int(total_p[1] or 0)
    else:
        doc_count = conn.execute("SELECT COUNT(*) FROM history_reports WHERE extractor_id=?", (eid,)).fetchone()[0]
        total_c = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN c.confirmed=1 THEN 1 ELSE 0 END) FROM reference_chunks c JOIN history_reports r ON c.report_id=r.id WHERE r.extractor_id=?",
            (eid,),
        ).fetchone()
        tot, conf = int(total_c[0] or 0), int(total_c[1] or 0)

    confirm_rate = f"{int(round(conf * 100 / tot))}%" if tot > 0 else "—"
    raw_pub = _parse_json(d.get("published_config_json"), {})
    raw_draft = _parse_json(d.get("draft_config_json"), None)
    return {
        "id": eid,
        "kind": kind,
        "name": d["name"],
        "parent_id": d["parent_id"],
        "inherit_mode": d.get("inherit_mode") or "inherit",
        "status": d.get("status") or "active",
        "is_builtin": bool(d.get("is_builtin")),
        "published_version": int(d.get("published_version") or 1),
        "draft_changes_count": int(d.get("draft_changes_count") or 0),
        "has_draft": d.get("draft_config_json") is not None,
        "default_model_ref": default_model_ref or "local_qwen_vl",
        "vision_model_ref": vision_model_ref,
        "doc_count": int(doc_count),
        "confirm_rate": confirm_rate,
        "scope": eff_cfg.get("scope") or raw_pub.get("scope") or {},
        "updated_by": d.get("updated_by") or "system",
        "created_at": d.get("created_at") or "",
        "updated_at": d.get("updated_at") or "",
        "has_raw_draft": raw_draft is not None,
    }


def list_extractors(
    conn: sqlite3.Connection,
    kind: str = "all",
    q: str = "",
    include_disabled: bool = True,
) -> Dict[str, Any]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM extractors ORDER BY is_builtin DESC, created_at ASC, id ASC").fetchall()]
    all_summaries = [_format_extractor_summary(conn, r) for r in rows]
    counts = {
        "all": len(all_summaries),
        "standard": sum(1 for x in all_summaries if x["kind"] == "standard"),
        "report": sum(1 for x in all_summaries if x["kind"] == "report"),
    }
    kf = _normalize_kind(kind)
    ql = str(q or "").strip().lower()
    items = []
    for item in all_summaries:
        if kf not in ("", "all") and item["kind"] != kf:
            continue
        if not include_disabled and item["status"] != "active":
            continue
        if ql:
            hay = " ".join(
                [
                    item["id"],
                    item["name"],
                    " ".join(str(s) for s in (item.get("scope") or {}).get("spaces") or []),
                    " ".join(str(s) for s in (item.get("scope") or {}).get("industries") or []),
                ]
            ).lower()
            if ql not in hay:
                continue
        items.append(item)
    return {"items": items, "counts": counts}


def get_extractor_detail(
    conn: sqlite3.Connection,
    extractor_id: str,
    use_draft: bool = True,
) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    chain_rows = get_inheritance_chain(conn, extractor_id)
    eff_cfg = merge_extractor_configs(chain_rows, target_use_draft=use_draft)
    pub_cfg = _parse_json(row["published_config_json"], {})
    draft_cfg = _parse_json(row["draft_config_json"], None)

    chain_summary = [
        {
            "id": cr["id"],
            "name": cr["name"],
            "kind": cr["kind"],
            "published_version": int(cr["published_version"] or 1),
            "status": cr["status"],
        }
        for cr in chain_rows
    ]
    versions = []
    for vr in conn.execute(
        "SELECT * FROM extractor_versions WHERE extractor_id=? ORDER BY version DESC", (extractor_id,)
    ).fetchall():
        vd = dict(vr)
        vd["changes"] = _parse_json(vd.pop("changes_json", "[]"), [])
        vd["config"] = _parse_json(vd.pop("config_json", "{}"), {})
        versions.append(vd)

    if row["kind"] == "standard":
        sample_docs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, code, status, ai_status, updated_at FROM standards WHERE extractor_id=? ORDER BY updated_at DESC LIMIT 20",
                (extractor_id,),
            ).fetchall()
        ]
    else:
        sample_docs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, industry, region, ai_status, updated_at FROM history_reports WHERE extractor_id=? ORDER BY updated_at DESC LIMIT 20",
                (extractor_id,),
            ).fetchall()
        ]

    summary = _format_extractor_summary(conn, row, eff_cfg=eff_cfg)
    return {
        "extractor": summary,
        "published_config": pub_cfg,
        "draft_config": draft_cfg,
        "effective_config": eff_cfg,
        "chain": chain_summary,
        "versions": versions,
        "doc_count": summary["doc_count"],
        "sample_docs": sample_docs,
    }


def create_extractor(conn: sqlite3.Connection, body: Dict[str, Any], actor_name: str = "admin") -> Dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if not name:
        raise ValueError("抽取器名称不能为空")
    inherit_mode = str(body.get("inherit_mode") or "inherit").strip()
    if inherit_mode not in ("inherit", "standalone"):
        raise ValueError("inherit_mode 仅支持 inherit 或 standalone")

    parent_id = str(body.get("parent_id") or "").strip() or None
    raw_kind = _normalize_kind(str(body.get("kind") or ""))

    if parent_id:
        p_row = conn.execute("SELECT * FROM extractors WHERE id=?", (parent_id,)).fetchone()
        if not p_row:
            raise ValueError(f"父抽取器不存在: {parent_id}")
        if not raw_kind:
            raw_kind = p_row["kind"]
        elif raw_kind != p_row["kind"]:
            raise ValueError("子抽取器文档类型必须与父抽取器一致")
    if raw_kind not in VALID_KINDS:
        raise ValueError("kind 仅支持 standard 或 report")

    raw_id = str(body.get("id") or "").strip()
    prefix = "std" if raw_kind == "standard" else "rep"
    if raw_id:
        eid = re.sub(r"[^a-zA-Z0-9_\-]", "-", raw_id).strip("-")
        if not eid:
            eid = f"{prefix}-{uuid.uuid4().hex[:8]}"
    else:
        eid = f"{prefix}-{uuid.uuid4().hex[:8]}"

    if conn.execute("SELECT id FROM extractors WHERE id=?", (eid,)).fetchone():
        raise ValueError(f"抽取器 ID 已存在: {eid}")

    cfg_in = body.get("config") if isinstance(body.get("config"), dict) else {}
    ov_in = cfg_in.get("overrides") if isinstance(cfg_in.get("overrides"), dict) else {}
    scope_in: Dict[str, Any] = {}
    if isinstance(cfg_in.get("scope"), dict):
        scope_in.update(cfg_in["scope"])
    if isinstance(body.get("scope"), dict):
        scope_in.update(body["scope"])

    if inherit_mode == "standalone":
        if parent_id:
            base_cfg = resolve_effective_extractor(conn, parent_id, use_draft=False)
        else:
            default_pid = "std-general" if raw_kind == "standard" else "rep-gov"
            base_cfg = resolve_effective_extractor(conn, default_pid, use_draft=False)
        new_cfg = copy.deepcopy(base_cfg)
        new_cfg["id"] = eid
        new_cfg["name"] = name
        new_cfg["kind"] = raw_kind
        new_cfg.pop("extends", None)
        new_cfg["inherit_mode"] = "standalone"
        if scope_in:
            new_cfg["scope"] = {**(new_cfg.get("scope") or {}), **scope_in}
        for k in ("fields", "rules", "ai", "verify", "color_semantics", "skeletons", "overrides"):
            if k in cfg_in and cfg_in[k] is not None:
                new_cfg[k] = copy.deepcopy(cfg_in[k])
        final_parent_id = None
    else:
        final_parent_id = parent_id or ("std-general" if raw_kind == "standard" else "rep-gov")
        fields_in = cfg_in.get("fields") if isinstance(cfg_in.get("fields"), list) else ov_in.get("fields")
        rules_in = cfg_in.get("rules") if isinstance(cfg_in.get("rules"), dict) else ov_in.get("rules")
        new_cfg = {
            "id": eid,
            "name": name,
            "kind": raw_kind,
            "extends": final_parent_id,
            "inherit_mode": "inherit",
            "scope": {
                "spaces": list(scope_in.get("spaces") or []),
                "industries": list(scope_in.get("industries") or []),
                "keywords": list(scope_in.get("keywords") or []),
                "folders": list(scope_in.get("folders") or []),
                "prefixes": list(scope_in.get("prefixes") or scope_in.get("code_prefixes") or []),
                "code_prefixes": list(scope_in.get("code_prefixes") or scope_in.get("prefixes") or []),
                "types": list(scope_in.get("types") or []),
            },
            "fields": copy.deepcopy(fields_in) if isinstance(fields_in, list) else [],
            "rules": copy.deepcopy(rules_in) if isinstance(rules_in, dict) else {},
        }
        for k in ("ai", "verify", "color_semantics", "skeletons", "overrides"):
            if k in cfg_in and cfg_in[k] is not None:
                new_cfg[k] = copy.deepcopy(cfg_in[k])

    new_cfg = validate_extractor_config(
        new_cfg, expected_kind=raw_kind, conn=conn, extractor_id=eid, strict_regex=True
    )

    cfg_json = json.dumps(new_cfg, ensure_ascii=False)
    now = utc_now()
    with conn:
        conn.execute(
            """
            INSERT INTO extractors (
                id, kind, name, parent_id, inherit_mode, status, is_builtin,
                published_version, published_config_json, draft_config_json,
                draft_changes_count, updated_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'active', 0, 1, ?, NULL, 0, ?, ?, ?)
            """,
            (eid, raw_kind, name, final_parent_id, inherit_mode, cfg_json, actor_name, now, now),
        )
        conn.execute(
            """
            INSERT INTO extractor_versions (
                id, extractor_id, version, config_json, note, changes_json, created_by, created_at
            ) VALUES (?, ?, 1, ?, '创建抽取器', '["初始化"]', ?, ?)
            """,
            (f"{eid}-v1", eid, cfg_json, actor_name, now),
        )

    detail = get_extractor_detail(conn, eid)
    return {"ok": True, "extractor": detail["extractor"], "detail": detail}


def save_extractor_draft(
    conn: sqlite3.Connection,
    extractor_id: str,
    config: Dict[str, Any],
    actor_name: str = "admin",
    line_map: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")

    validated = validate_extractor_config(
        config,
        expected_kind=row["kind"],
        conn=conn,
        extractor_id=extractor_id,
        line_map=line_map,
    )
    validated["id"] = extractor_id
    new_name = str(validated.get("name") or row["name"]).strip() or row["name"]
    validated["name"] = new_name

    pub_cfg = _parse_json(row["published_config_json"], {})
    chg_cnt = _count_draft_changes(pub_cfg, validated)
    now = utc_now()

    with conn:
        conn.execute(
            """
            UPDATE extractors
            SET name=?, draft_config_json=?, draft_changes_count=?, updated_by=?, updated_at=?
            WHERE id=?
            """,
            (new_name, json.dumps(validated, ensure_ascii=False), chg_cnt, actor_name, now, extractor_id),
        )
    detail = get_extractor_detail(conn, extractor_id, use_draft=True)
    return {"ok": True, "extractor": detail["extractor"], "detail": detail}


def discard_extractor_draft(conn: sqlite3.Connection, extractor_id: str, actor_name: str = "admin") -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    pub_cfg = _parse_json(row["published_config_json"], {})
    orig_name = str(pub_cfg.get("name") or row["name"])
    with conn:
        conn.execute(
            "UPDATE extractors SET name=?, draft_config_json=NULL, draft_changes_count=0, updated_by=?, updated_at=? WHERE id=?",
            (orig_name, actor_name, utc_now(), extractor_id),
        )
    detail = get_extractor_detail(conn, extractor_id, use_draft=False)
    return {"ok": True, "detail": detail}


def export_extractor_yaml(conn: sqlite3.Connection, extractor_id: str, use_draft: bool = True, full: bool = False) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    if full or not row["parent_id"]:
        cfg = resolve_effective_extractor(conn, extractor_id, use_draft=use_draft)
    else:
        cfg = (
            _parse_json(row["draft_config_json"], None)
            if (use_draft and row["draft_config_json"])
            else _parse_json(row["published_config_json"], {})
        )
    # Strip runtime provenance metadata before exporting clean YAML
    clean_cfg = copy.deepcopy(cfg)
    for fld in clean_cfg.get("fields") or []:
        if isinstance(fld, dict):
            for k in ("source", "source_extractor_id", "source_extractor_name"):
                fld.pop(k, None)
    for grp_val in (clean_cfg.get("rules") or {}).values():
        if isinstance(grp_val, list):
            for item in grp_val:
                if isinstance(item, dict):
                    for k in ("source", "source_extractor_id", "source_extractor_name"):
                        item.pop(k, None)
    for st in (clean_cfg.get("ai") or {}).get("steps") or []:
        if isinstance(st, dict):
            for k in ("source", "source_extractor_id", "source_extractor_name"):
                st.pop(k, None)

    yaml_str = yaml.safe_dump(clean_cfg, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return {"ok": True, "yaml": yaml_str, "filename": f"{row['id']}-v{row['published_version']}.yaml"}


def import_extractor_yaml(
    conn: sqlite3.Connection,
    yaml_text: str,
    extractor_id: Optional[str] = None,
    save_to_draft: bool = True,
    actor_name: str = "admin",
) -> Dict[str, Any]:
    raw_txt = str(yaml_text or "")
    if not raw_txt.strip():
        raise SchemaValidationError("YAML 内容不能为空", line=1, field="yaml")

    try:
        ast = yaml.compose(raw_txt)
        line_map = _build_yaml_line_map(ast)
        parsed = yaml.safe_load(raw_txt)
    except yaml.YAMLError as ye:
        mark = getattr(ye, "problem_mark", None)
        err_line = (mark.line + 1) if mark else 1
        raise SchemaValidationError(f"YAML 语法错误: {ye}", line=err_line, field="yaml")

    if not isinstance(parsed, dict):
        raise SchemaValidationError("YAML 顶层必须为字典结构", line=1, field="root")

    target_id = extractor_id or parsed.get("id")
    expected_kind = None
    if target_id:
        row = conn.execute("SELECT * FROM extractors WHERE id=?", (target_id,)).fetchone()
        if row:
            expected_kind = row["kind"]

    validated = validate_extractor_config(
        parsed,
        expected_kind=expected_kind,
        conn=conn,
        extractor_id=target_id,
        line_map=line_map,
    )

    if save_to_draft and target_id:
        saved = save_extractor_draft(conn, target_id, validated, actor_name=actor_name, line_map=line_map)
        return {"ok": True, "config": validated, "detail": saved["detail"]}
    return {"ok": True, "config": validated}


def toggle_extractor_status(
    conn: sqlite3.Connection,
    extractor_id: str,
    status: Optional[str] = None,
    actor_name: str = "admin",
) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    new_status = str(status or ("disabled" if row["status"] == "active" else "active")).strip()
    if new_status not in ("active", "disabled"):
        raise ValueError("status 仅支持 active 或 disabled")
    if new_status == "disabled" and row["is_builtin"]:
        raise ValueError("内置默认抽取器不允许停用")
    with conn:
        conn.execute(
            "UPDATE extractors SET status=?, updated_by=?, updated_at=? WHERE id=?",
            (new_status, actor_name, utc_now(), extractor_id),
        )
    updated = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    return {"ok": True, "extractor": _format_extractor_summary(conn, updated)}


# ---------------- Non-mutating Test Run (1-3 docs) ----------------

def _run_l1_snapshot_for_report(file_path: str, eff_cfg: Dict[str, Any], db_path: str) -> Dict[str, Any]:
    from docx_engine import (
        clean_report_title,
        detect_report_industry,
        extract_benchmarks_with_candidates,
        extract_report_tables_and_facts,
        load_industry_pack,
        load_yaml,
        map_sections_to_canonical,
        parse_docx_structure,
    )
    from linter_engine import lint_parsed_report

    parsed = parse_docx_structure(file_path)
    base_outline = load_yaml("outline-gov304.yaml")
    ind = detect_report_industry(parsed, Path(file_path).name)
    base_ind = load_industry_pack(ind)
    outline_pack, industry_pack, color_map, field_ranges = extractor_to_report_packs(eff_cfg, base_outline, base_ind)
    omap = map_sections_to_canonical(parsed["sections"], outline_pack)
    bm, _, _ = extract_benchmarks_with_candidates(parsed, industry_pack, field_ranges=field_ranges)
    lints = lint_parsed_report("trial", parsed, industry_pack, db_path=db_path, benchmarks=bm)
    _, facts = extract_report_tables_and_facts("trial", parsed, color_map=color_map)

    items: Dict[str, Tuple[str, str, str]] = {}
    for k, v in bm.items():
        items[f"field:{k}"] = ("抽取字段", f"指标 {k}", str(v))
    for iss in lints:
        if iss.get("issue_type") == "模板污染":
            items[f"dirty:{iss.get('right_value') or iss.get('location')}"] = (
                "残留检测",
                f"残留 {iss.get('right_value') or ''}",
                f"{iss.get('severity')} @ {iss.get('location')}",
            )
    mapped_cnt = sum(1 for m in omap if m.get("canonical_section") != "sec.unmapped")
    items["outline:mapped_count"] = ("章节识别", "已映射章节数", str(mapped_cnt))
    items["facts:count"] = ("高亮语义", "提取事实批注数", str(len(facts)))
    return items


def _run_l1_snapshot_for_standard(file_path: str, eff_cfg: Dict[str, Any]) -> Dict[str, Tuple[str, str, str]]:
    from standards_engine import extract_standard_bundle, infer_standard_folder_path

    bundle = extract_standard_bundle(file_path, rel_path="", use_ai=False, extract_rules=False, extractor_cfg=eff_cfg)
    folder = infer_standard_folder_path(
        category=bundle.get("category") or "",
        sub_category=bundle.get("sub_category") or "",
        name=bundle.get("name") or "",
        industry=bundle.get("industry") or "",
        extractor_cfg=eff_cfg,
    )
    items: Dict[str, Tuple[str, str, str]] = {
        "field:code": ("标准字段", "标准编号", str(bundle.get("code") or "—")),
        "field:issuer": ("标准字段", "发布机构", str(bundle.get("issuer") or "—")),
        "field:publish_date": ("标准字段", "发布日期", str(bundle.get("publish_date") or "—")),
        "field:effective_date": ("标准字段", "实施日期", str(bundle.get("effective_date") or "—")),
        "role:folder": ("分类归档", "目标文件夹", str(folder)),
        "role:standard_role": ("分类归档", "标准角色", str(bundle.get("standard_role") or "")),
    }
    return items


def test_run_extractor(
    conn: sqlite3.Connection,
    extractor_id: str,
    doc_ids: Optional[List[str]] = None,
    run_ai: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    kind = row["kind"]

    pub_eff = resolve_effective_extractor(conn, extractor_id, use_draft=False)
    draft_eff = resolve_effective_extractor(conn, extractor_id, use_draft=True)

    # Pick 1-3 target docs
    selected_docs: List[Dict[str, Any]] = []
    req_ids = [str(x).strip() for x in (doc_ids or []) if x][:3]
    table = "standards" if kind == "standard" else "history_reports"

    if req_ids:
        ph = ",".join("?" for _ in req_ids)
        selected_docs = [dict(r) for r in conn.execute(f"SELECT id, name, file_path FROM {table} WHERE id IN ({ph})", req_ids).fetchall()]
    else:
        selected_docs = [
            dict(r)
            for r in conn.execute(
                f"SELECT id, name, file_path FROM {table} WHERE extractor_id=? AND file_path != '' ORDER BY updated_at DESC LIMIT 3",
                (extractor_id,),
            ).fetchall()
        ]
        if not selected_docs:
            selected_docs = [
                dict(r)
                for r in conn.execute(
                    f"SELECT id, name, file_path FROM {table} WHERE file_path != '' ORDER BY updated_at DESC LIMIT 3"
                ).fetchall()
            ]

    valid_docs = [d for d in selected_docs if d.get("file_path") and Path(d["file_path"]).exists()]
    if not valid_docs:
        return {
            "ok": True,
            "no_docs": True,
            "message": "当前库中暂无可用于试抽的已归档同类型文档，请先上传至少 1 份文档",
            "docs": [],
            "summary": {"added": 0, "changed": 0, "removed": 0, "has_loss_warning": False},
            "items": [],
        }

    diff_items: List[Dict[str, Any]] = []
    added = 0
    changed = 0
    removed = 0

    for doc in valid_docs:
        fp = doc["file_path"]
        if kind == "report":
            before_map = _run_l1_snapshot_for_report(fp, pub_eff, db_path)
            after_map = _run_l1_snapshot_for_report(fp, draft_eff, db_path)
        else:
            before_map = _run_l1_snapshot_for_standard(fp, pub_eff)
            after_map = _run_l1_snapshot_for_standard(fp, draft_eff)

        for k in sorted(set(before_map.keys()) | set(after_map.keys())):
            in_b = k in before_map
            in_a = k in after_map
            if not in_b and in_a:
                cat, lbl, val = after_map[k]
                added += 1
                diff_items.append(
                    {
                        "doc_id": doc["id"],
                        "doc_name": doc["name"],
                        "category": cat,
                        "key": k,
                        "label": lbl,
                        "change_type": "added",
                        "before": "",
                        "after": val,
                    }
                )
            elif in_b and not in_a:
                cat, lbl, val = before_map[k]
                removed += 1
                diff_items.append(
                    {
                        "doc_id": doc["id"],
                        "doc_name": doc["name"],
                        "category": cat,
                        "key": k,
                        "label": lbl,
                        "change_type": "removed",
                        "before": val,
                        "after": "",
                    }
                )
            else:
                cat, lbl, bv = before_map[k]
                _, _, av = after_map[k]
                if bv != av:
                    changed += 1
                    diff_items.append(
                        {
                            "doc_id": doc["id"],
                            "doc_name": doc["name"],
                            "category": cat,
                            "key": k,
                            "label": lbl,
                            "change_type": "changed",
                            "before": bv,
                            "after": av,
                        }
                    )

    # Also compare config-level active fields & rules between published and draft
    pub_fields = {
        str(f["key"]): f
        for f in (pub_eff.get("fields") or [])
        if isinstance(f, dict) and f.get("key") and f.get("enabled", True) is not False
    }
    draft_fields = {
        str(f["key"]): f
        for f in (draft_eff.get("fields") or [])
        if isinstance(f, dict) and f.get("key") and f.get("enabled", True) is not False
    }
    ref_doc = valid_docs[0]
    for fk in sorted(set(pub_fields.keys()) - set(draft_fields.keys())):
        removed += 1
        diff_items.append(
            {
                "doc_id": ref_doc["id"],
                "doc_name": ref_doc["name"],
                "category": "字段定义",
                "key": f"config:field:{fk}",
                "label": str(pub_fields[fk].get("name") or fk),
                "change_type": "removed",
                "before": "已启用",
                "after": "已移除/停用",
            }
        )
    pub_rules = pub_eff.get("rules") or {}
    draft_rules = draft_eff.get("rules") or {}
    for grp_name in sorted(set(pub_rules.keys()) | set(draft_rules.keys())):
        if grp_name in ("color_semantics", "skeletons"):
            continue
        p_map = {
            str(r.get("id")): r
            for r in (pub_rules.get(grp_name) or [])
            if isinstance(r, dict) and r.get("id") and r.get("enabled", True) is not False
        }
        d_map = {
            str(r.get("id")): r
            for r in (draft_rules.get(grp_name) or [])
            if isinstance(r, dict) and r.get("id") and r.get("enabled", True) is not False
        }
        for rk in sorted(set(p_map.keys()) - set(d_map.keys())):
            removed += 1
            diff_items.append(
                {
                    "doc_id": ref_doc["id"],
                    "doc_name": ref_doc["name"],
                    "category": f"规则.{grp_name}",
                    "key": f"config:rule:{grp_name}:{rk}",
                    "label": rk,
                    "change_type": "removed",
                    "before": "已启用",
                    "after": "已移除/停用",
                }
            )

    # Section 11.3: Aggregate Knowledge Unit counts by type (and gold recall/precision when gold matches)
    ku_by_type: Dict[str, int] = {}
    ku_by_verify: Dict[str, int] = {"verified": 0, "partial": 0, "failed": 0}
    doc_ids_eval = [d["id"] for d in valid_docs]
    if doc_ids_eval:
        ph = ",".join("?" for _ in doc_ids_eval)
        for kr in conn.execute(
            f"SELECT unit_type, verify_status, COUNT(*) AS cnt FROM knowledge_units WHERE doc_kind=? AND doc_id IN ({ph}) GROUP BY unit_type, verify_status",
            (kind, *doc_ids_eval),
        ).fetchall():
            ut = str(kr["unit_type"] or "")
            vs = str(kr["verify_status"] or "partial")
            c = int(kr["cnt"] or 0)
            ku_by_type[ut] = ku_by_type.get(ut, 0) + c
            ku_by_verify[vs] = ku_by_verify.get(vs, 0) + c

    # Attach latest gold evaluation metrics if an eval report exists for this phase
    gold_metrics: Optional[Dict[str, Any]] = None
    try:
        rep_dir = Path(__file__).resolve().parent / "eval" / "reports"
        prefix = "p0_" if kind == "standard" else "p1_"
        if rep_dir.exists():
            cands = sorted(rep_dir.glob(f"{prefix}*.json"), reverse=True)
            if cands:
                rdata = json.loads(cands[0].read_text("utf-8"))
                if kind == "standard" and rdata.get("aggregate_constraint"):
                    ac = rdata["aggregate_constraint"]
                    qt = rdata.get("jb109_quota_table") or {}
                    gold_metrics = {
                        "report_file": cands[0].name,
                        "constraint_recall": ac.get("recall"),
                        "constraint_precision": ac.get("precision"),
                        "quota_cell_accuracy": qt.get("cell_accuracy"),
                        "all_passed": bool(rdata.get("all_passed")),
                    }
                elif kind == "report" and rdata.get("project_fact"):
                    pf = rdata["project_fact"]
                    gold_metrics = {
                        "report_file": cands[0].name,
                        "project_fact_recall": pf.get("recall"),
                        "project_fact_precision": pf.get("precision"),
                        "all_passed": bool(rdata.get("all_passed")),
                    }
    except Exception:
        gold_metrics = None

    return {
        "ok": True,
        "no_docs": False,
        "docs": [{"id": d["id"], "name": d["name"]} for d in valid_docs],
        "has_loss_warning": removed > 0,
        "removed_count": removed,
        "ku_counts": {
            "total": sum(ku_by_type.values()),
            "by_type": ku_by_type,
            "by_verify": ku_by_verify,
        },
        "gold_metrics": gold_metrics,
        "summary": {
            "added": added,
            "changed": changed,
            "removed": removed,
            "has_loss_warning": removed > 0,
        },
        "items": diff_items,
    }


# ---------------- Publish, Reextract, Rollback, Reassign ----------------

def reextract_extractor_docs(
    conn: sqlite3.Connection,
    extractor_id: str,
    strategy: str = "unconfirmed",
    doc_ids: Optional[List[str]] = None,
    run_ai: bool = True,
    confirm_paid_ai: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    if strategy not in ("unconfirmed", "all", "none"):
        raise ValueError("strategy 仅支持 unconfirmed / all / none")
    if strategy == "none":
        return {"ok": True, "updated_docs": 0, "queued_ai": 0, "diff_flagged": 0}

    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    kind = row["kind"]
    ver = int(row["published_version"] or 1)
    eff_cfg = resolve_effective_extractor(conn, extractor_id, use_draft=False)
    now = utc_now()

    table = "standards" if kind == "standard" else "history_reports"
    if doc_ids:
        ph = ",".join("?" for _ in doc_ids)
        docs = [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE id IN ({ph})", list(doc_ids)).fetchall()]
    else:
        docs = [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE extractor_id=?", (extractor_id,)).fetchall()]

    updated_docs = 0
    diff_flagged = 0
    ai_eligible_ids: List[str] = []

    if kind == "standard":
        from standards_engine import extract_standard_bundle, _upsert_standalone_bundle, infer_standard_folder_path
        for doc in docs:
            fp = doc.get("file_path") or ""
            if not fp or not Path(fp).exists():
                continue
            sid = doc["id"]
            bundle = extract_standard_bundle(fp, rel_path="", use_ai=False, extract_rules=False, extractor_cfg=eff_cfg)
            bundle["id"] = sid
            bundle["folder_path"] = doc.get("folder_path") or infer_standard_folder_path(
                category=bundle.get("category") or "",
                sub_category=bundle.get("sub_category") or "",
                name=bundle.get("name") or "",
                industry=bundle.get("industry") or "",
                extractor_cfg=eff_cfg,
            )
            with conn:
                if strategy == "all":
                    conn.execute("UPDATE standards SET manual_locked=0, extractor_id=?, extractor_version=?, updated_at=? WHERE id=?", (extractor_id, ver, now, sid))
                    conn.execute("UPDATE standard_params SET confirmed=0, diff_flag=0, pending_diff_json='' WHERE standard_id=?", (sid,))
                else:
                    conn.execute("UPDATE standards SET extractor_id=?, extractor_version=?, updated_at=? WHERE id=?", (extractor_id, ver, now, sid))
                    # Compare existing confirmed params against new tier1 extraction candidates
                    if bundle.get("supersedes"):
                        conf_rows = conn.execute(
                            "SELECT id, param_key, param_val FROM standard_params WHERE standard_id=? AND confirmed=1",
                            (sid,),
                        ).fetchall()
                        for cr in conf_rows:
                            if cr["param_key"] == "废止旧版关系":
                                new_val = f"本标准实施后，废止或替代旧版：{bundle['supersedes']}"
                                if new_val != cr["param_val"]:
                                    conn.execute(
                                        "UPDATE standard_params SET diff_flag=1, pending_diff_json=? WHERE id=?",
                                        (json.dumps({"param_val": new_val}, ensure_ascii=False), cr["id"]),
                                    )
                                    diff_flagged += 1
                _upsert_standalone_bundle(conn, bundle, int(doc.get("seq") or 100), now)
            updated_docs += 1
            ai_eligible_ids.append(sid)
    else:
        from docx_engine import (
            detect_report_industry,
            extract_benchmarks_with_candidates,
            load_industry_pack,
            load_yaml,
            map_sections_to_canonical,
            parse_docx_structure,
        )
        from linter_engine import lint_parsed_report
        from reference_engine import build_reference_chunks, extract_report_entities

        base_outline = load_yaml("outline-gov304.yaml")
        for doc in docs:
            fp = doc.get("file_path") or ""
            if not fp or not Path(fp).exists():
                continue
            rid = doc["id"]
            parsed = parse_docx_structure(fp)
            ind = detect_report_industry(parsed, Path(fp).name)
            base_ind = load_industry_pack(ind)
            outline_pack, industry_pack, _, field_ranges = extractor_to_report_packs(eff_cfg, base_outline, base_ind)
            map_sections_to_canonical(parsed["sections"], outline_pack)
            new_bm, bm_cands, bm_confs = extract_benchmarks_with_candidates(parsed, industry_pack, field_ranges=field_ranges)
            lints = lint_parsed_report(rid, parsed, industry_pack, db_path=db_path, benchmarks=new_bm)
            entity_map = extract_report_entities(doc["name"], parsed, new_bm, use_ai=False)
            ref_chunks, _ = build_reference_chunks(
                rid, doc["name"], parsed, new_bm, industry_pack,
                lint_issues=lints, entity_map=entity_map, use_ai=False, outline_pack=outline_pack,
            )

            with conn:
                if strategy == "all":
                    conn.execute(
                        "UPDATE history_reports SET manual_locked=0, benchmarks_json=?, benchmarks_candidates_json=?, benchmark_conflicts_json=?, extractor_id=?, extractor_version=?, updated_at=? WHERE id=?",
                        (json.dumps(new_bm, ensure_ascii=False), json.dumps(bm_cands, ensure_ascii=False), json.dumps(bm_confs, ensure_ascii=False), extractor_id, ver, now, rid),
                    )
                    conn.execute("UPDATE reference_chunks SET confirmed=0, diff_flag=0, pending_diff_json='' WHERE report_id=?", (rid,))
                    conn.execute("UPDATE reusable_blocks SET confirmed=0, diff_flag=0, pending_diff_json='' WHERE report_id=?", (rid,))
                else:
                    # unconfirmed: protect manual_locked benchmarks & confirmed chunks/blocks, flag diffs!
                    if not doc.get("manual_locked"):
                        conn.execute(
                            "UPDATE history_reports SET benchmarks_json=?, benchmarks_candidates_json=?, benchmark_conflicts_json=?, extractor_id=?, extractor_version=?, updated_at=? WHERE id=?",
                            (json.dumps(new_bm, ensure_ascii=False), json.dumps(bm_cands, ensure_ascii=False), json.dumps(bm_confs, ensure_ascii=False), extractor_id, ver, now, rid),
                        )
                    else:
                        conn.execute(
                            "UPDATE history_reports SET extractor_id=?, extractor_version=?, updated_at=? WHERE id=?",
                            (extractor_id, ver, now, rid),
                        )
                    existing_chunks = {
                        r["id"]: dict(r)
                        for r in conn.execute("SELECT * FROM reference_chunks WHERE report_id=?", (rid,)).fetchall()
                    }
                    for ch in ref_chunks:
                        ex_c = existing_chunks.get(ch["id"])
                        if ex_c and ex_c["confirmed"]:
                            if ex_c["sanitized_text"] != ch["sanitized_text"] or json.loads(ex_c["structure_json"] or "[]") != ch["structure"]:
                                conn.execute(
                                    "UPDATE reference_chunks SET diff_flag=1, pending_diff_json=? WHERE id=?",
                                    (json.dumps({"sanitized_text": ch["sanitized_text"], "structure": ch["structure"], "dimensions": ch["dimensions"]}, ensure_ascii=False), ex_c["id"]),
                                )
                                diff_flagged += 1
                        else:
                            conn.execute(
                                """
                                INSERT OR REPLACE INTO reference_chunks
                                (id, report_id, canonical_section, sub_key, title, raw_excerpt, sanitized_text,
                                 structure_json, dimensions_json, tables_json, forbidden_terms_json,
                                 quarantined_notes_json, wording_patterns_json, refined, confirmed, diff_flag, pending_diff_json, updated_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, '', ?)
                                """,
                                (
                                    ch["id"], rid, ch["canonical_section"], ch["sub_key"], ch["title"],
                                    ch["raw_excerpt"], ch["sanitized_text"],
                                    json.dumps(ch["structure"], ensure_ascii=False),
                                    json.dumps(ch["dimensions"], ensure_ascii=False),
                                    json.dumps(ch["tables"], ensure_ascii=False),
                                    json.dumps(ch["forbidden_terms"], ensure_ascii=False),
                                    json.dumps(ch.get("quarantined_notes", []), ensure_ascii=False),
                                    json.dumps(ch.get("wording_patterns", []), ensure_ascii=False),
                                    now,
                                ),
                            )
            updated_docs += 1
            ai_eligible_ids.append(rid)

    queued_ai = 0
    gate_info: Dict[str, Any] = {}
    if run_ai and ai_eligible_ids and (eff_cfg.get("ai") or {}).get("auto_refine", True):
        from ai_queue import check_paid_batch_gate, enqueue_documents
        gate = check_paid_batch_gate(conn, eff_cfg, len(ai_eligible_ids), confirm_paid_ai=confirm_paid_ai)
        if gate["requires_confirm"]:
            with conn:
                ph = ",".join("?" for _ in ai_eligible_ids)
                conn.execute(f"UPDATE {table} SET ai_status='awaiting_confirm', updated_at=? WHERE id IN ({ph})", [now, *ai_eligible_ids])
            gate_info = {
                "requires_paid_ai_confirm": True,
                "paid_models": gate["paid_models"],
                "doc_count": len(ai_eligible_ids),
                "awaiting_doc_ids": ai_eligible_ids,
            }
        else:
            enqueue_documents(kind, ai_eligible_ids, db_path=db_path, strategy=strategy)
            queued_ai = len(ai_eligible_ids)

    return {
        "ok": True,
        "updated_docs": updated_docs,
        "queued_ai": queued_ai,
        "diff_flagged": diff_flagged,
        **gate_info,
    }


def publish_extractor(
    conn: sqlite3.Connection,
    extractor_id: str,
    note: str = "",
    reextract_strategy: str = "unconfirmed",
    doc_ids: Optional[List[str]] = None,
    actor_name: str = "admin",
    run_ai: bool = True,
    db_path: str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    if not row["draft_config_json"]:
        raise ValueError("当前没有未发布的草稿改动")

    draft_cfg = _parse_json(row["draft_config_json"], {})
    validate_extractor_config(draft_cfg, expected_kind=row["kind"], conn=conn, extractor_id=extractor_id)

    new_ver = int(row["published_version"] or 1) + 1
    new_parent_id = str(draft_cfg.get("extends") or draft_cfg.get("parent_id") or "").strip() or None
    new_inherit_mode = str(draft_cfg.get("inherit_mode") or ("inherit" if new_parent_id else (row["inherit_mode"] or "standalone"))).strip()
    if new_inherit_mode == "standalone" and not new_parent_id:
        new_parent_id = None
    cfg_json = json.dumps(draft_cfg, ensure_ascii=False)
    now = utc_now()
    note_str = str(note or f"发布 v{new_ver}").strip()

    with conn:
        conn.execute(
            """
            UPDATE extractors
            SET name=?, parent_id=?, inherit_mode=?, published_version=?, published_config_json=?, draft_config_json=NULL,
                draft_changes_count=0, updated_by=?, updated_at=?
            WHERE id=?
            """,
            (str(draft_cfg.get("name") or row["name"]), new_parent_id, new_inherit_mode, new_ver, cfg_json, actor_name, now, extractor_id),
        )
        conn.execute(
            """
            INSERT INTO extractor_versions (
                id, extractor_id, version, config_json, note, changes_json, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{extractor_id}-v{new_ver}", extractor_id, new_ver, cfg_json, note_str, json.dumps([note_str], ensure_ascii=False), actor_name, now),
        )

    reextract_res = reextract_extractor_docs(
        conn, extractor_id, strategy=reextract_strategy, doc_ids=doc_ids, run_ai=run_ai, db_path=db_path
    )
    detail = get_extractor_detail(conn, extractor_id, use_draft=False)
    return {
        "ok": True,
        "version": new_ver,
        "reextract": reextract_res,
        "detail": detail,
    }


def rollback_extractor(
    conn: sqlite3.Connection,
    extractor_id: str,
    target_version: int,
    note: str = "",
    actor_name: str = "admin",
) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    v_row = conn.execute(
        "SELECT * FROM extractor_versions WHERE extractor_id=? AND version=?",
        (extractor_id, int(target_version)),
    ).fetchone()
    if not v_row:
        raise ValueError(f"未找到目标版本 v{target_version}")

    new_ver = int(row["published_version"] or 1) + 1
    cfg_json = v_row["config_json"]
    cfg_obj = _parse_json(cfg_json, {})
    now = utc_now()
    note_str = str(note or f"回滚至 v{target_version}").strip()

    with conn:
        conn.execute(
            """
            UPDATE extractors
            SET name=?, published_version=?, published_config_json=?, draft_config_json=NULL,
                draft_changes_count=0, updated_by=?, updated_at=?
            WHERE id=?
            """,
            (str(cfg_obj.get("name") or row["name"]), new_ver, cfg_json, actor_name, now, extractor_id),
        )
        conn.execute(
            """
            INSERT INTO extractor_versions (
                id, extractor_id, version, config_json, note, changes_json, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{extractor_id}-v{new_ver}", extractor_id, new_ver, cfg_json, note_str, json.dumps([note_str], ensure_ascii=False), actor_name, now),
        )

    detail = get_extractor_detail(conn, extractor_id, use_draft=False)
    return {"ok": True, "version": new_ver, "detail": detail}


def reassign_doc_extractor(
    conn: sqlite3.Connection,
    kind: str,
    doc_id: str,
    extractor_id: str,
    run_ai: bool = True,
    db_path: str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    norm_kind = _normalize_kind(kind)
    if norm_kind not in VALID_KINDS:
        raise ValueError("kind 仅支持 standard 或 report")
    ext_row = conn.execute("SELECT * FROM extractors WHERE id=?", (extractor_id,)).fetchone()
    if not ext_row:
        raise ValueError(f"抽取器不存在: {extractor_id}")
    if ext_row["kind"] != norm_kind:
        raise ValueError("目标抽取器文档类型与当前文档不匹配")
    if ext_row["status"] != "active":
        raise ValueError("目标抽取器已停用，请先启用后再指定")

    table = "standards" if norm_kind == "standard" else "history_reports"
    doc_row = conn.execute(f"SELECT id FROM {table} WHERE id=?", (doc_id,)).fetchone()
    if not doc_row:
        raise ValueError("目标文档不存在")

    ver = int(ext_row["published_version"] or 1)
    with conn:
        conn.execute(
            f"UPDATE {table} SET extractor_id=?, extractor_version=?, updated_at=? WHERE id=?",
            (extractor_id, ver, utc_now(), doc_id),
        )

    reextract_res = reextract_extractor_docs(
        conn, extractor_id, strategy="unconfirmed", doc_ids=[doc_id], run_ai=run_ai, confirm_paid_ai=True, db_path=db_path
    )
    updated_doc = conn.execute(f"SELECT ai_status FROM {table} WHERE id=?", (doc_id,)).fetchone()
    return {
        "ok": True,
        "doc_id": doc_id,
        "extractor_id": extractor_id,
        "extractor_version": ver,
        "ai_status": updated_doc["ai_status"] if updated_doc else "pending",
        "reextract": reextract_res,
    }
