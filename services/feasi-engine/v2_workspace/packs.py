"""Versioned, offline pack calculations.

The service resolves a project's installed pack, frozen rule and permissions.
Never deserialize a client's pack, approval flags or isolation mode as trusted.
A result describes input readiness, not an authorization to issue a report.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

_DIR = Path(__file__).parent / "industry"

# Whitelist unit-aware operations. The factor converts the output to its display
# unit, e.g. yuan to ten thousand yuan. No expression or function name is run.
_OPERATIONS = {
    ("multiply", "班", "人/班", "个"): Decimal(1),
    ("divide", "㎡", "个", "㎡/生"): Decimal(1),
    ("multiply", "㎡", "元/㎡", "万元"): Decimal("0.0001"),
    ("multiply", "栋", "㎡/栋", "㎡"): Decimal(1),
    ("multiply", "㎡", "%", "㎡"): Decimal("0.01"),
}
_UNIT_ALIASES = {"平方米": "㎡", "m²": "㎡", "m2": "㎡", "元/平方米": "元/㎡", "人／班": "人/班"}


def _digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _ordered(graph):
    if any(dep not in graph for deps in graph.values() for dep in deps):
        raise ValueError("行业包存在未知依赖")
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("行业包存在循环依赖") from exc


def _decimal(x):
    if type(x) not in (float, int, str, Decimal):
        raise ValueError("请输入有效数字")
    if isinstance(x, str) and not re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,8})?", x):
        raise ValueError("请输入规范十进制数值")
    try:
        result = Decimal(str(x))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("请输入有效数字") from exc
    if not result.is_finite():
        raise ValueError("数值必须有限")
    return result


def _validate_value(spec, value):
    number = _decimal(value)
    places = 0 if spec["integer"] else spec["places"]
    if not _decimal(spec["min"]) <= number <= _decimal(spec["max"]):
        raise ValueError(f"{spec['label']}超出有效范围")
    if number != number.quantize(Decimal(1).scaleb(-places)):
        raise ValueError(f"{spec['label']}应为整数" if not places else f"{spec['label']}最多保留 {places} 位小数")
    return number


def _json_number(value):
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def _factor(spec, nodes):
    key = (spec["op"], *(nodes[name]["unit"] for name in spec["inputs"]), spec["unit"])
    if key not in _OPERATIONS:
        raise ValueError("行业包算式或单位不匹配")
    return _OPERATIONS[key]


def validate_pack(pack: dict) -> None:
    """Check the complete declaration including dormant versions before use."""
    try:
        fields, metrics, sections = pack["fields"], pack["metrics"], pack["sections"]
        if not pack["id"] or not pack["version"] or not pack["title"] or not pack["template"]["id"]:
            raise ValueError("缺少行业包版本或模板")
        if not fields or not metrics or not sections or fields.keys() & metrics.keys():
            raise ValueError("行业包大纲、字段或指标无效")
        nodes = {**fields, **metrics}
        for name, spec in nodes.items():
            if not re.fullmatch("[a-z][a-z_0-9]*", name) or not spec["label"] or not spec["unit"]:
                raise ValueError("缺少字段名、标签或单位")
            if type(spec.get("places", 0)) is not int or not 0 <= spec.get("places", 0) <= 8:
                raise ValueError("精度无效")
        for spec in fields.values():
            if type(spec["integer"]) is not bool:
                raise ValueError("字段类型无效")
            _validate_value(spec, spec["min"])
            _validate_value(spec, spec["max"])
        _ordered({k: spec.get("inputs", []) for k, spec in nodes.items()})
        for spec in metrics.values():
            if set(spec) - {"label", "unit", "op", "inputs", "places", "excluded_total"}:
                raise ValueError("存在不受支持的表达式")
            if not isinstance(spec["inputs"], list) or len(spec["inputs"]) != 2:
                raise ValueError("算式应有两个输入")
            _factor(spec, nodes)
        by_id = {row["id"]: row for row in sections}
        if len(by_id) != len(sections) or not all(by_id):
            raise ValueError("章节标识无效或重复")
        _ordered({name: row["depends"] for name, row in by_id.items()})
        for row in sections:
            if not row["title"] or type(row["wave"]) is not int or row["wave"] not in (1, 2, 3):
                raise ValueError("章节名称或波次无效")
            if set(row["fields"]) - nodes.keys() or any(by_id[d]["wave"] > row["wave"] for d in row["depends"]):
                raise ValueError("章节依赖未知字段或后续波次")
        if "demo-v1" not in pack["rules"]:
            raise ValueError("未声明基础规则")
        for rule in pack["rules"].values():
            for name, spec in rule["overrides"].items():
                if (name not in metrics or set(spec) != {"offset"} or type(spec["offset"]) is not int
                        or rule.get("isolated") is not True):
                    raise ValueError("仅隔离试验允许配置扣减")
        quota = pack["quota"]
        if quota["method"] != "exact" or {quota["input_key"], quota["output_key"]} - fields.keys():
            raise ValueError("定额维度无效")
        floor = pack.get("floor_review")
        if floor and ({floor["total"], floor["target"]} - fields.keys() or floor["risk_section"] not in by_id):
            raise ValueError("核对对象或风险章节未定义")
    except (KeyError, TypeError, AttributeError, InvalidOperation) as exc:
        raise ValueError("行业包结构无效") from exc


def load_pack(pack_id: str) -> dict:
    if not isinstance(pack_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", pack_id):
        raise ValueError("行业包标识无效")
    source = _DIR / (pack_id + ".json")
    if not source.is_file() or source.is_symlink():
        raise ValueError("行业包未安装")
    pack = json.loads(source.read_text(encoding="utf-8"))
    validate_pack(pack)
    if pack["id"] != pack_id:
        raise ValueError("行业包标识与文件不符")
    return pack


def guide(pack):
    # Optional UI labels and pilot subsets do not change the legal project outline.
    guides = json.loads((_DIR / "options" / "guides.json").read_text("utf-8"))
    g = guides.get(f'{pack["id"]}@{pack["version"]}', {})
    pilot = g.get("pilot", [])
    if len(pilot) != len(set(pilot)) or set(pilot) - {s["id"] for s in pack["sections"]}:
        raise ValueError("试点范围不属于本版大纲")
    return g


def installed():
    rows = []
    for path in sorted(_DIR.glob("*.json")):
        pack = load_pack(path.stem)
        options = guide(pack)
        rows.append(dict(
            id=pack["id"], title=pack["title"], version=pack["version"],
            outline=[s["title"] for s in pack["sections"]],
            stage_label=options.get("stage_label"), stage_example=options.get("stage_example"),
            rank=options.get("rank", 100),
        ))
    return sorted(rows, key=lambda p: (p["rank"], p["id"]))


def _fact(spec, record):
    if not isinstance(record, dict):
        raise ValueError("字段必须显式提供状态")
    state = record.get("state")
    if state in ("missing", "conflict"):
        return state, None
    if state not in ("confirmed", "assumed"):
        raise ValueError("字段状态无效")
    unit = record.get("unit", spec["unit"])
    if not isinstance(unit, str) or _UNIT_ALIASES.get(unit, unit) != spec["unit"]:
        raise ValueError(f"{spec['label']}单位应为{spec['unit']}")
    return state, _validate_value(spec, record.get("value"))


def _rule(pack, name, isolated):
    item = pack["rules"].get(name)
    if item is None or (item.get("isolated") and isolated is not True):
        raise ValueError("规则版本无效或仅供隔离试验")
    return item


def calculate(pack: dict, facts: dict, rule="demo-v1", *, isolated=False) -> dict:
    """Pure calculation against an already selected version, without persistence."""
    validate_pack(pack)
    applied = _rule(pack, rule, isolated)
    fields, metrics = pack["fields"], pack["metrics"]
    if not isinstance(facts, dict) or facts.keys() - fields.keys():
        raise ValueError("不能提交未知字段或直接填入派生值")
    nodes = {**fields, **metrics}
    states, values, blocked, formulas, extra = {}, {}, {}, {}, {}
    for key, spec in fields.items():
        state, number = _fact(spec, facts.get(key, {"state": "missing"}))
        states[key], values[key] = state, number
        if number is None:
            blocked[key] = [key]

    with localcontext() as context:
        context.prec = 48
        for key in _ordered({name: spec.get("inputs", []) for name, spec in nodes.items()}):
            if key in fields:
                continue
            spec = metrics[key]
            left, right = spec["inputs"]
            offset = applied["overrides"].get(key, {}).get("offset", 0)
            factor = _factor(spec, nodes)
            formulas[key] = {
                "rule": rule, "op": spec["op"], "inputs": [left, right], "unit": spec["unit"],
                "factor": str(factor), "offset": offset, "places": spec["places"], "rounding": "HALF_UP",
            }
            if "excluded_total" in spec:
                extra[key + "_label"] = spec["label"]
                extra[spec["excluded_total"]] = None
            failures = [*blocked.get(left, ()), *blocked.get(right, ())]
            if failures:
                blocked[key] = list(dict.fromkeys(failures))
                states[key] = "conflict" if any(states[k] == "conflict" for k in failures) else "missing"
                values[key] = None
                continue
            x, y = values[left], values[right]
            if spec["op"] == "divide" and not y:
                raise ValueError("除数不能为零，请复核输入或规则")
            raw = x * y if spec["op"] == "multiply" else x / y
            values[key] = (raw * factor + offset).quantize(Decimal(1).scaleb(-spec["places"]), rounding=ROUND_HALF_UP)
            states[key] = "assumed" if "assumed" in (states[left], states[right]) else "derived"

    assumptions = [k for k in fields if states[k] == "assumed"]
    gaps = {s["id"]: [k for k in s["fields"] if k in blocked] for s in pack["sections"]}
    return {
        "values": {k: _json_number(v) for k, v in values.items()}, "states": states,
        "blocked_by": blocked, "assumptions": assumptions, "show_assumption": bool(assumptions),
        "section_gaps": {k: v for k, v in gaps.items() if v},
        "formulas": formulas, "applied": rule, "pack_sha256": _digest(pack),
        "final_allowed": not (blocked or assumptions or applied.get("isolated")), **extra,
    }


def switch_rule(pack, facts, active, draft, candidate_approved, activate=False, refreeze=False, *, isolated=False):
    """Compare frozen ledgers. The caller owns approval, persistence and authorization."""
    old = calculate(pack, facts, active, isolated=isolated)
    if draft not in pack["rules"]:
        raise ValueError("候选规则不存在")
    ready = all(flag is True for flag in (candidate_approved, activate, refreeze))
    result = calculate(pack, facts, draft, isolated=isolated) if ready else old
    previous = {"old_ledger_" + key: old["values"][key] for key in pack["metrics"]}
    return {**result, **result["values"], **previous, "old_checks_valid": result["applied"] == active}


def reverse_index(pack: dict) -> dict:
    """Reverse edges of the pack. Runtime body/table anchors supplement this static index."""
    validate_pack(pack)
    nodes = [*pack["fields"], *pack["metrics"]]
    metrics = {k: [] for k in nodes}
    direct = {k: [] for k in nodes}
    dependants = {s["id"]: [] for s in pack["sections"]}
    for key, spec in pack["metrics"].items():
        for source in spec["inputs"]:
            metrics[source].append(key)
    for section in pack["sections"]:
        for key in section["fields"]:
            direct[key].append(section["id"])
        for name in section["depends"]:
            dependants[name].append(section["id"])
    return {"metrics": metrics, "direct": direct, "dependants": dependants}


def _reach(graph, roots):
    result, queue = set(), list(roots)
    while queue:
        key = queue.pop()
        if key not in result:
            result.add(key)
            queue.extend(graph[key])
    return [k for k in graph if k in result]


def impact(pack: dict, changed_fields, *, bound_sections=()) -> dict:
    links = reverse_index(pack)
    changed = {changed_fields} if isinstance(changed_fields, str) else set(changed_fields)
    if changed - links["metrics"].keys():
        raise ValueError("无法反查未知字段")
    fields = _reach(links["metrics"], changed)
    direct = {name for field in fields for name in links["direct"][field]}
    direct.update(bound_sections)
    sections = _reach(links["dependants"], direct)
    return {"fields": fields, "sections": sections,
            "direct": [name for name in sections if name in direct],
            "review": [name for name in sections if name not in direct]}


def review_floor(pack, facts, applicable_rule=None, stage=None, *, isolated=False):
    """Check a scoped floor test fixture. Installed packs contain no legal approvals."""
    declaration = pack.get("floor_review")
    if not declaration:
        return {"outcome": "不适用", "can_assert_compliance": False}
    total, highest = declaration["total"], declaration["target"]
    result = calculate(pack, facts)
    values, states = result["values"], result["states"]
    base = {"risk_section": declaration["risk_section"], "can_assert_compliance": False}
    if "conflict" in (states[total], states[highest]):
        return {**base, "outcome": "冲突"}
    for key in (highest, total):
        if states[key] != "confirmed":
            return {**base, "outcome": "资料不足", "request": key}
    if values[highest] > values[total]:
        return {**base, "outcome": "冲突"}
    approved_test = declaration.get("test_rule")
    if (isolated is not True or not approved_test or approved_test != applicable_rule
            or stage != approved_test["stage"] or approved_test["synthetic"] is not True):
        return {**base, "outcome": "需人工复核", "require_rule": True}
    return {**base, "synthetic": True, "rule": approved_test["id"],
            "outcome": "符合" if values[highest] <= approved_test["limit"] else "不符合"}


def _eligible(row, scope, allowed, on, isolated):
    # Scope and approval fields come exclusively from the application's authorized local records.
    if not isinstance(row, dict) or row.get("approved") is not True:
        return False
    if row.get("synthetic") is not False and not (isolated is True and row.get("synthetic") is True):
        return False
    if not all(isinstance(row.get(k), str) and row[k].strip()
               for k in ("approved_by", "revision_id", "anchor", "source_sha256")):
        return False
    if row["revision_id"] not in allowed or not re.fullmatch("[0-9a-f]{64}", row["source_sha256"]):
        return False
    for key in ("project_id", "region", "stage", "nature"):
        if not scope.get(key) or row.get(key) != scope[key]:
            return False
    start = date.fromisoformat(row["effective_from"])
    end = date.fromisoformat(row["effective_to"]) if row.get("effective_to") else date.max
    return start <= on <= end


def lookup_quota(pack, rows, scope, facts, *, allowed_revisions, isolated=False):
    """Exact authorized match only. Return all conflicting anchors; never pick the first."""
    data = calculate(pack, facts)
    key, output = pack["quota"]["input_key"], pack["quota"]["output_key"]
    field = pack["fields"][output]
    empty = {"found": False, "state": "missing", "field": output, "unit": field["unit"],
             "value": None, "items": [], "total": 0}
    if data["states"][key] != "confirmed":
        return {**empty, "state": "conflict" if data["states"][key] == "conflict" else "missing"}
    if isinstance(allowed_revisions, str) or not allowed_revisions:
        return empty
    allowed = set(allowed_revisions)
    try:
        on = date.fromisoformat(scope["date"])
    except (ValueError, KeyError, TypeError):
        return empty
    items = []
    for row in rows:
        try:
            if not _eligible(row, scope, allowed, on, isolated):
                continue
            if row.get("input_key") != key or row.get("output_key") != output:
                continue
            if _UNIT_ALIASES.get(row["input_unit"], row["input_unit"]) != pack["fields"][key]["unit"]:
                continue
            if _decimal(row["input_value"]) != _decimal(data["values"][key]):
                continue
            if _UNIT_ALIASES.get(row["unit"], row["unit"]) != field["unit"]:
                continue
            value = _json_number(_validate_value(field, row["value"]))
            items.append({**row, "value": value})
        except (ValueError, KeyError, TypeError, InvalidOperation):
            continue
    if not items:
        return empty
    items.sort(key=lambda r: (r["revision_id"], r["anchor"], r["value"]))
    values = {item["value"] for item in items}
    result = {**empty, "items": items, "total": len(items)}
    if len(values) != 1:
        return {**result, "state": "conflict"}
    return {**result, "state": "confirmed", "found": True, "value": items[0]["value"]}
