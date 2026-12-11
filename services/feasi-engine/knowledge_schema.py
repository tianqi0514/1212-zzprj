"""
Unified Knowledge Unit schema, prompt schema generator, deterministic normalizers,
unit conversion table, and safe mathematical expression evaluator.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

UNIT_TYPES: Tuple[str, ...] = (
    "constraint",
    "quota_table",
    "formula",
    "process_rule",
    "definition",
    "supersession",
    "rationale",
    "project_fact",
    "section_pattern",
    "citation_usage",
)

STANDARD_UNIT_TYPES: Tuple[str, ...] = (
    "constraint",
    "quota_table",
    "formula",
    "process_rule",
    "definition",
    "supersession",
    "rationale",
)

REPORT_UNIT_TYPES: Tuple[str, ...] = (
    "project_fact",
    "formula",
    "section_pattern",
    "citation_usage",
)

UNIT_TYPE_LABELS_ZH: Dict[str, str] = {
    "constraint": "约束与限值",
    "quota_table": "定额与指标表",
    "formula": "计算与推导公式",
    "process_rule": "程序与时限规则",
    "definition": "术语定义",
    "supersession": "废止与替代关系",
    "rationale": "条文说明与论证理由",
    "project_fact": "项目核心事实",
    "section_pattern": "章节写作骨架",
    "citation_usage": "规范条款引用",
}

STRENGTH_CANONICAL: Set[str] = {"mandatory", "shall", "should", "may"}

STRENGTH_MAP: Dict[str, str] = {
    "mandatory": "mandatory",
    "强制": "mandatory",
    "强制性条文": "mandatory",
    "强条": "mandatory",
    "必须": "mandatory",
    "严禁": "mandatory",
    "shall": "shall",
    "应": "shall",
    "应当": "shall",
    "不应": "shall",
    "不得": "shall",
    "不小于": "shall",
    "不大于": "shall",
    "不低于": "shall",
    "不超过": "shall",
    "不得小于": "shall",
    "不得大于": "shall",
    "不得低于": "shall",
    "不得超过": "shall",
    "不应小于": "shall",
    "不应大于": "shall",
    "不应低于": "shall",
    "不应超过": "shall",
    "should": "should",
    "宜": "should",
    "不宜": "should",
    "不宜小于": "should",
    "不宜大于": "should",
    "不宜低于": "should",
    "不宜超过": "should",
    "may": "may",
    "可": "may",
    "可以": "may",
}

OP_CANONICAL: Set[str] = {">=", "<=", ">", "<", "=", "range", "prohibit", "require"}

OP_MAP: Dict[str, str] = {
    ">=": ">=",
    "≥": ">=",
    "⩾": ">=",
    "不小于": ">=",
    "不应小于": ">=",
    "不得小于": ">=",
    "不宜小于": ">=",
    "不低于": ">=",
    "不应低于": ">=",
    "不得低于": ">=",
    "不宜低于": ">=",
    "不少于": ">=",
    "不应少于": ">=",
    "不得少于": ">=",
    "不宜少于": ">=",
    "至少": ">=",
    "大于等于": ">=",
    "大于或等于": ">=",
    "及以上": ">=",
    "以上": ">=",
    "<=": "<=",
    "≤": "<=",
    "⩽": "<=",
    "不大于": "<=",
    "不应大于": "<=",
    "不得大于": "<=",
    "不宜大于": "<=",
    "不超过": "<=",
    "不应超过": "<=",
    "不得超过": "<=",
    "不宜超过": "<=",
    "不多于": "<=",
    "不应多于": "<=",
    "不得多于": "<=",
    "至多": "<=",
    "最多": "<=",
    "小于等于": "<=",
    "小于或等于": "<=",
    "及以下": "<=",
    "以下": "<=",
    ">": ">",
    "大于": ">",
    "高于": ">",
    "超过": ">",
    "<": "<",
    "小于": "<",
    "低于": "<",
    "=": "=",
    "==": "=",
    "等于": "=",
    "为": "=",
    "按": "=",
    "宜为": "=",
    "应为": "=",
    "range": "range",
    "区间": "range",
    "~": "range",
    "～": "range",
    "至": "range",
    "prohibit": "prohibit",
    "严禁": "prohibit",
    "禁止": "prohibit",
    "不得设": "prohibit",
    "require": "require",
    "必须": "require",
}

UNIT_ALIASES: Dict[str, str] = {
    "": "",
    "无": "",
    "-": "",
    "—": "",
    "㎡": "m²",
    "m2": "m²",
    "m 2": "m²",
    "m^2": "m²",
    "平方米": "m²",
    "平米": "m²",
    "平米/生": "m²/生",
    "㎡/生": "m²/生",
    "m2/生": "m²/生",
    "m 2/生": "m²/生",
    "m²/人": "m²/人",
    "㎡/人": "m²/人",
    "m2/人": "m²/人",
    "m²/座": "m²/座",
    "㎡/座": "m²/座",
    "m2/座": "m²/座",
    "m²/每座": "m²/座",
    "m2/每座": "m²/座",
    "㎡/每座": "m²/座",
    "m²/床": "m²/床",
    "㎡/床": "m²/床",
    "m2/床": "m²/床",
    "m 2/床": "m²/床",
    "m 2 /床": "m²/床",
    "m²/每间": "m²/间",
    "m2/每间": "m²/间",
    "㎡/间": "m²/间",
    "m²/辆": "m²/辆",
    "㎡/辆": "m²/辆",
    "m2/辆": "m²/辆",
    "公顷": "ha",
    "hm2": "ha",
    "hm²": "ha",
    "万㎡": "万m²",
    "万平方米": "万m²",
    "米": "m",
    "m": "m",
    "毫米": "mm",
    "mm": "mm",
    "厘米": "cm",
    "cm": "cm",
    "千米": "km",
    "公里": "km",
    "km": "km",
    "%": "%",
    "％": "%",
    "‰": "‰",
    "千分比": "‰",
    "个工作日": "工作日",
    "工作日": "工作日",
    "日": "日",
    "天": "日",
    "d": "日",
    "年": "年",
    "个月": "月",
    "月": "月",
    "小时": "h",
    "h": "h",
    "分钟": "min",
    "min": "min",
    "秒": "s",
    "s": "s",
    "度": "度",
    "°": "°",
    "℃": "℃",
    "万元": "万元",
    "元": "元",
    "元/㎡": "元/m²",
    "元/m2": "元/m²",
    "元/m²": "元/m²",
    "人/班": "人/班",
    "名/班": "人/班",
    "人/户": "人/户",
    "座/千人": "座/千人",
    "张/千人": "张/千人",
    "张床/千人": "张/千人",
    "床": "床",
    "张": "床",
    "张床": "床",
    "班": "班",
    "个班": "班",
    "教学班": "班",
    "人": "人",
    "名": "人",
    "生": "人",
    "户": "户",
    "辆": "辆",
    "个": "个",
    "台": "台",
    "套": "套",
    "部": "部",
    "次": "次",
    "处": "处",
    "座": "座",
    "栋": "栋",
    "幢": "栋",
    "册": "册",
    "间": "间",
    "层": "层",
    "级": "级",
    "条": "条",
    "股": "股",
    "辆/百人": "辆/百人",
    "车位/百人": "车位/百人",
    "车位/百教职工": "车位/百教职工",
    "m²/学员": "m²/学员",
    "㎡/学员": "m²/学员",
    "m2/学员": "m²/学员",
    "m²/台": "m²/台",
    "㎡/台": "m²/台",
    "m2/台": "m²/台",
    "m²/个": "m²/个",
    "㎡/个": "m²/个",
    "册/生": "册/生",
    "册/m²": "册/m²",
    "N": "N",
    "n": "N",
    "kn": "kN",
    "kN": "kN",
    "pa": "Pa",
    "Pa": "Pa",
    "kpa": "kPa",
    "kPa": "kPa",
    "n/mm2": "N/mm²",
    "n/mm²": "N/mm²",
    "N/mm²": "N/mm²",
    "l": "L",
    "L": "L",
    "升": "L",
    "m/s": "m/s",
    "m3/h": "m³/h",
    "m³/h": "m³/h",
    "kn/m": "kN/m",
    "kN/m": "kN/m",
    "kn/m2": "kN/m²",
    "kN/m²": "kN/m²",
    "kva": "kVA",
    "kVA": "kVA",
    "kw": "kW",
    "kW": "kW",
    "m3": "m³",
    "m³": "m³",
    "立方米": "m³",
    "m3/d": "m³/d",
    "m³/d": "m³/d",
    "立方米/日": "m³/d",
    "l/(人·d)": "L/(人·d)",
    "L/(人·d)": "L/(人·d)",
    "w/m2": "W/m²",
    "W/m²": "W/m²",
    "w/(m2·k)": "W/(m²·K)",
    "W/(m²·K)": "W/(m²·K)",
    "lx": "lx",
    "db": "dB",
    "dB": "dB",
    "次/h": "次/h",
    "m3/(h·人)": "m³/(h·人)",
    "m³/(h·人)": "m³/(h·人)",
    "mpa": "MPa",
    "MPa": "MPa",
    "l/s": "L/s",
    "L/s": "L/s",
}

CANONICAL_UNITS: Set[str] = set(UNIT_ALIASES.values())

# Scale factors to base units within dimensional families for numeric equivalence checks
UNIT_CONVERSION_GROUPS: Dict[str, Tuple[str, float]] = {
    "mm": ("length_m", 0.001),
    "cm": ("length_m", 0.01),
    "m": ("length_m", 1.0),
    "km": ("length_m", 1000.0),
    "m²": ("area_m2", 1.0),
    "万m²": ("area_m2", 10000.0),
    "ha": ("area_m2", 10000.0),
    "元": ("money_yuan", 1.0),
    "万元": ("money_yuan", 10000.0),
    "s": ("time_s", 1.0),
    "min": ("time_s", 60.0),
    "h": ("time_s", 3600.0),
    "%": ("ratio", 0.01),
    "‰": ("ratio", 0.001),
    "": ("ratio", 1.0),
    "kW": ("power_w", 1000.0),
    "W": ("power_w", 1.0),
}

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def normalize_fullwidth(text: str) -> str:
    """Convert full-width ASCII/digits/punctuation and common broken PDF glyphs."""
    if not text:
        return ""
    out: List[str] = []
    for ch in str(text):
        code = ord(ch)
        if code == 0x3000:
            out.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        elif ch == "\uE010" or ch == "":
            out.append(".")
        elif ch == "\uE011" or ch == "":
            out.append("-")
        elif ch in ("—", "–", "－"):
            out.append("-")
        elif ch in ("～", "∼"):
            out.append("~")
        else:
            out.append(ch)
    s = "".join(out)
    s = s.replace("㎡", "m²").replace("m 2", "m²").replace("m2", "m²")
    return s


def cn_num_to_arabic(raw: str) -> Optional[float]:
    """Parse simple Chinese numerals (e.g. 四 -> 4, 二十 -> 20, 一百二十 -> 120)."""
    s = normalize_fullwidth(raw).strip()
    if not s:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        pass
    if not all(c in _CN_DIGITS or c in _CN_UNITS for c in s):
        return None
    total = 0
    section = 0
    num = 0
    for ch in s:
        if ch in _CN_DIGITS:
            num = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            u = _CN_UNITS[ch]
            if u == 10000:
                section = (section + num) * u
                total += section
                section = 0
                num = 0
            else:
                if num == 0 and u == 10 and section == 0:
                    num = 1
                section += num * u
                num = 0
    return float(total + section + num)


def parse_numeric_value(raw: Any) -> Optional[float]:
    """Parse numeric value from int/float/str (supports comma, fullwidth, ratio 1:8 / 1/4, CN num)."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if math.isfinite(float(raw)) else None
    s = normalize_fullwidth(str(raw)).strip()
    if not s:
        return None
    s = s.replace(",", "").replace(" ", "")
    # Fraction / ratio like 1:8 or 1/4
    m_ratio = re.fullmatch(r"(-?\d+(?:\.\d+)?)[:/](-?\d+(?:\.\d+)?)", s)
    if m_ratio:
        denom = float(m_ratio.group(2))
        if denom != 0:
            return round(float(m_ratio.group(1)) / denom, 6)
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        pass
    cn = cn_num_to_arabic(s)
    if cn is not None:
        return cn
    m_lead = re.match(r"^(-?\d+(?:\.\d+)?)", s)
    if m_lead:
        try:
            return float(m_lead.group(1))
        except ValueError:
            return None
    return None


def normalize_strength(raw: str, is_mandatory_clause: bool = False) -> str:
    if is_mandatory_clause:
        return "mandatory"
    s = normalize_fullwidth(str(raw or "")).strip().lower()
    if s in STRENGTH_MAP:
        return STRENGTH_MAP[s]
    for k, v in STRENGTH_MAP.items():
        if k and k in s:
            return v
    return "shall"


def normalize_op(raw: str) -> str:
    s = normalize_fullwidth(str(raw or "")).strip().lower()
    if s in OP_MAP:
        return OP_MAP[s]
    # Check longest matching Chinese phrasing
    for k in sorted(OP_MAP.keys(), key=len, reverse=True):
        if len(k) >= 2 and k in s:
            return OP_MAP[k]
    return s


def normalize_unit(raw: str) -> str:
    s = normalize_fullwidth(str(raw or "")).strip()
    s = re.sub(r"\s+", "", s)
    if s in UNIT_ALIASES:
        return UNIT_ALIASES[s]
    sl = s.lower()
    if sl in UNIT_ALIASES:
        return UNIT_ALIASES[sl]
    # Normalize m2 inside compound units
    s2 = s.replace("㎡", "m²").replace("m2", "m²").replace("平方米", "m²")
    if s2 in UNIT_ALIASES:
        return UNIT_ALIASES[s2]
    return s2


def convert_to_base_unit(val: float, unit: str) -> Tuple[str, float]:
    """Convert (value, unit) into canonical dimensional family base value if known."""
    u = normalize_unit(unit)
    if u in UNIT_CONVERSION_GROUPS:
        fam, factor = UNIT_CONVERSION_GROUPS[u]
        return fam, val * factor
    return u, val


def values_equivalent(v1: Any, u1: str, v2: Any, u2: str, rel_tol: float = 0.015, abs_tol: float = 1e-4) -> bool:
    """Check whether two (value, unit) pairs are numerically equivalent, accounting for unit conversion."""
    n1 = parse_numeric_value(v1)
    n2 = parse_numeric_value(v2)
    if n1 is None and n2 is None:
        return True
    if n1 is None or n2 is None:
        return False
    nu1 = normalize_unit(u1)
    nu2 = normalize_unit(u2)
    if nu1 == nu2:
        return math.isclose(n1, n2, rel_tol=rel_tol, abs_tol=abs_tol)
    f1, b1 = convert_to_base_unit(n1, nu1)
    f2, b2 = convert_to_base_unit(n2, nu2)
    if f1 == f2:
        return math.isclose(b1, b2, rel_tol=rel_tol, abs_tol=abs_tol)
    # Tolerate equivalent area/person suffixes like m²/生 vs m²/人 vs m²
    if (nu1.startswith("m²") and nu2.startswith("m²")) or (not nu1 or not nu2):
        return math.isclose(n1, n2, rel_tol=rel_tol, abs_tol=abs_tol)
    return False


def make_ku_id(doc_kind: str, doc_id: str, unit_type: str, canonical_key: str) -> str:
    raw = f"{doc_kind}|{doc_id}|{unit_type}|{canonical_key}".encode("utf-8")
    return "ku-" + hashlib.sha1(raw).hexdigest()[:12]


# Safe mathematical AST evaluator for formulas (Section 9)
_SAFE_FUNCS = {
    "ceil": math.ceil,
    "floor": math.floor,
    "round": round,
    "min": min,
    "max": max,
    "abs": abs,
    "sqrt": math.sqrt,
    "pow": pow,
}

_SAFE_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}

_SAFE_UNARYOPS = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
}


def is_valid_canonical_unit(unit: str) -> bool:
    """Accept canonical units plus well-formed engineering compound units like `m²/床`, `m²/学员`, `车位/百人`, `N/mm²`."""
    u = normalize_unit(unit)
    if not u or u in CANONICAL_UNITS:
        return True
    # Allow clean ratio/compound engineering units: <base>/<denom> where base is a known unit
    if "/" in u and u.count("/") == 1:
        num_u, den_u = u.split("/", 1)
        num_u = num_u.strip()
        den_u = den_u.strip("()（） ")
        if num_u in CANONICAL_UNITS and 1 <= len(den_u) <= 10 and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·²³]+", den_u):
            return True
    return False


def sanitize_formula_expr(expr: str) -> str:
    s = normalize_fullwidth(str(expr or "")).strip()
    # CRITICAL: `normalize_fullwidth` turns `m2` -> `m²` globally; restore identifier suffixes like `gfa_m²` -> `gfa_m2`!
    s = re.sub(r"([A-Za-z0-9_]+_)m²(?![A-Za-z0-9_])", r"\1m2", s)
    s = re.sub(r"([A-Za-z0-9_]+_)m³(?![A-Za-z0-9_])", r"\1m3", s)
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-").replace("–", "-")
    s = s.replace("（", "(").replace("）", ")").replace("，", ",")
    # Strip trailing/leading assignment e.g. "y = a * b" -> "a * b"
    if "=" in s and not any(op in s for op in ("==", "!=", "<=", ">=")):
        parts = s.split("=", 1)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", parts[0].strip()):
            s = parts[1].strip()
    # Strip accidental unit tokens glued after numbers (e.g. "40m²", "3.7㎡") before turning standalone superscripts into powers
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:m²|㎡|m2|m³|m3|mm|cm|km|kW|kVA|万元|元|人|班|床|辆|m)\b", r"\1", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", s)
    # Convert mathematical superscripts after identifiers/numbers/parens (e.g. x² -> x**2, (a+b)³ -> (a+b)**3)
    s = re.sub(r"([A-Za-z0-9_\)])\s*²", r"\1**2", s)
    s = re.sub(r"([A-Za-z0-9_\)])\s*³", r"\1**3", s)
    return s


def parse_and_validate_formula(expr: str) -> Tuple[bool, Set[str], str]:
    """Validate AST safety and extract variable names referenced in a formula."""
    clean = sanitize_formula_expr(expr)
    if not clean:
        return False, set(), "公式表达式为空"
    try:
        tree = ast.parse(clean, mode="eval")
    except SyntaxError as e:
        return False, set(), f"公式语法错误: {e.msg}"

    referenced: Set[str] = set()

    def walk(node: ast.AST) -> None:
        if isinstance(node, ast.Expression):
            walk(node.body)
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float)) or isinstance(node.value, bool):
                raise ValueError(f"不支持的常量类型: {type(node.value).__name__}")
        elif isinstance(node, ast.Name):
            if node.id not in _SAFE_FUNCS:
                referenced.add(node.id)
        elif isinstance(node, ast.BinOp):
            if type(node.op) not in _SAFE_BINOPS:
                raise ValueError(f"不支持的二元运算符: {type(node.op).__name__}")
            walk(node.left)
            walk(node.right)
        elif isinstance(node, ast.UnaryOp):
            if type(node.op) not in _SAFE_UNARYOPS:
                raise ValueError(f"不支持的一元运算符: {type(node.op).__name__}")
            walk(node.operand)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                raise ValueError(f"不允许调用函数: {ast.dump(node.func)}")
            if node.keywords:
                raise ValueError("公式函数调用不支持关键字参数")
            for arg in node.args:
                walk(arg)
        else:
            raise ValueError(f"不允许的语法节点: {type(node).__name__}")

    try:
        walk(tree)
    except ValueError as e:
        return False, set(), str(e)
    return True, referenced, ""


def eval_formula_safe(expr: str, env: Dict[str, float]) -> float:
    """Safely evaluate a validated mathematical formula against numeric variable bindings."""
    clean = sanitize_formula_expr(expr)
    ok, _, err = parse_and_validate_formula(clean)
    if not ok:
        raise ValueError(err)
    tree = ast.parse(clean, mode="eval")

    def _ev(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise KeyError(f"缺少变量值: {node.id}")
            return float(env[node.id])
        if isinstance(node, ast.BinOp):
            return float(_SAFE_BINOPS[type(node.op)](_ev(node.left), _ev(node.right)))
        if isinstance(node, ast.UnaryOp):
            return float(_SAFE_UNARYOPS[type(node.op)](_ev(node.operand)))
        if isinstance(node, ast.Call):
            fn = _SAFE_FUNCS[node.func.id]  # type: ignore[attr-defined]
            return float(fn(*(_ev(a) for a in node.args)))
        raise ValueError(f"非法节点: {type(node).__name__}")

    val = _ev(tree)
    if not math.isfinite(val):
        raise ValueError("公式计算结果非有限实数")
    return val


# Auto-generated JSON schema specs for LLM prompts (Section 8: never hand-write divergent schemas)
UNIT_PAYLOAD_SPECS: Dict[str, Dict[str, Any]] = {
    "constraint": {
        "desc": "量化限值或强制性条文约束（单条限值；若一句话含多个限值必须拆分为多个单元）",
        "payload_example": {
            "var": "变量ID（从变量候选列表选或用英文snake_case提议新变量）",
            "op": ">=|<=|>|<|=|range|prohibit",
            "value": 30,
            "value_max": None,
            "unit": "%",
            "strength": "mandatory|shall|should|may",
        },
    },
    "quota_table": {
        "desc": "定额表/指标表（将整张表完整结构化为维度 dims、指标 measures 和逐格 cells，禁止压缩成字符串）",
        "payload_example": {
            "table_id": "表3-1",
            "dims": [{"key": "school_type", "label": "学校类型"}, {"key": "class_count", "label": "班数", "values": [12, 18, 24]}],
            "measures": [{"key": "teaching_room_area_m2", "label": "教学及教学辅助用房使用面积", "unit": "m²"}],
            "cells": [{"dims": {"school_type": "初级中学", "class_count": 12}, "measure": "teaching_room_area_m2", "value": 2557}],
            "interpolation": "step",
            "notes": ["注：原文表注"],
        },
    },
    "formula": {
        "desc": "可执行的计算或推导公式（输出变量、合法四则运算表达式、输入变量列表）",
        "payload_example": {
            "output_var": "seat_demand",
            "expr": "service_population * school_age_pop_ratio / 100",
            "inputs": [{"var": "service_population", "unit": "人"}, {"var": "school_age_pop_ratio", "unit": "%"}],
            "output_unit": "个",
            "rounding": "ceil|round|floor|none",
        },
    },
    "process_rule": {
        "desc": "审批/核准/备案/延期等程序与时限规则",
        "payload_example": {
            "step": "核准机关审查决定",
            "deadline_value": 20,
            "deadline_unit": "工作日",
            "extendable_to": 40,
            "authority": "核准机关",
            "trigger": "受理申请之日起",
        },
    },
    "definition": {
        "desc": "标准或文件中的正式术语定义",
        "payload_example": {"term": "术语名", "meaning": "原文定义说明"},
    },
    "supersession": {
        "desc": "标准或文件的废止/替代旧版关系",
        "payload_example": {"from_code": "GBJ 99-86", "to_code": "GB 50099-2011", "scope": "full", "clauses": []},
    },
    "rationale": {
        "desc": "来自条文说明的制定依据与论证理由（供报告写作引用论证）",
        "payload_example": {"for_clause_no": "8.1.5", "explanation": "依据学生身高调研报告将临空窗台高度确定为0.90m"},
    },
    "project_fact": {
        "desc": "历史可研报告中的项目核心事实指标（用地、建面、班数、人口、投资等）",
        "payload_example": {
            "var": "class_count",
            "value": 24,
            "unit": "班",
            "basis": "规划办学规模",
            "role": "input|standard|derived",
        },
    },
    "section_pattern": {
        "desc": "历史可研报告的章节写作骨架（论述步骤、绑定变量的槽位、常用表格、引用与去实体化句式）",
        "payload_example": {
            "canonical_section": "sec.05.2.2",
            "moves": ["总平面布置原则", "交通组织与人车分流", "消防车道", "绿化景观", "管线综合"],
            "slots": [{"name": "总用地面积", "var": "land_area_m2"}],
            "tables": ["总平面主要指标表"],
            "citations": ["GB 50099-2011"],
            "reusable_sentences": ["已去除具体地名/项目名/具体数值的通用句式"],
        },
    },
    "citation_usage": {
        "desc": "历史可研报告中引用标准规范条款的用途记录",
        "payload_example": {
            "section": "sec.05.2.5",
            "claim": "给排水及消防设计依据",
            "standard_code": "GB 50016-2014",
            "clause_no": "",
        },
    },
}


def build_schema_prompt(unit_types: Sequence[str]) -> str:
    """Programmatically generate a compact JSON schema specification with concrete single-line example."""
    first_ut = unit_types[0] if unit_types else "constraint"
    first_pl = (UNIT_PAYLOAD_SPECS.get(first_ut) or UNIT_PAYLOAD_SPECS["constraint"])["payload_example"]
    example_obj = {
        "units": [
            {
                "unit_type": first_ut,
                "title": "简短中文标题",
                "cond": "适用条件（无则省）",
                "stage": ["学段/业态（无则省）"],
                "anc": "p7-b04",
                "pg": 7,
                "cl": "条号",
                "q": "逐字原文引句（含数字，<=80字）",
                "payload": first_pl,
            }
        ]
    }
    lines: List[str] = [
        f"输出紧凑 JSON 对象（严禁多余缩进空格，顶层键为 \"units\"；allowed unit_type: {', '.join(unit_types)}）。",
        "输出格式示例（必须按此结构输出每条知识单元，不要返回空数组除非原文真的没有任何对应知识）：",
        json.dumps(example_obj, ensure_ascii=False, separators=(",", ":")),
        "各 unit_type 的 payload 结构：",
    ]
    for ut in unit_types:
        spec = UNIT_PAYLOAD_SPECS.get(ut)
        if not spec:
            continue
        lines.append(f"- {ut}（{spec['desc']}）：payload={json.dumps(spec['payload_example'], ensure_ascii=False, separators=(',', ':'))}")
    return "\n".join(lines)


def build_normalization_rules_prompt() -> str:
    return (
        "归一化规则：\n"
        "- strength：必须/严禁/强制性条文(黑体) -> mandatory；应/不应/不得 -> shall；宜/不宜 -> should；可 -> may。\n"
        "- op：不应小于/不小于/不低于/不少于/至少/≥ -> >=；不应大于/不大于/不超过/不多于/≤ -> <=；大于/高于 -> >；小于/低于 -> <；为/等于/按 -> =；X~Y/X～Y/X以上Y以下 -> range（value填下限，value_max填上限）；严禁/禁止/不得设 -> prohibit（value填null）。\n"
        "- unit：统一用标准符号（m²、m、mm、ha、%、‰、m²/生、m²/床、m²/座、人/班、工作日、日、年、月、万元、元/m²、h、s、°、kN/m、kVA、kW、层、级、个、台、辆、床、班、人、户）。无量纲（如容积率、坡度比值）填 \"\"。\n"
        "- 数字：一律转为半角阿拉伯数字（如 四层->4，二十个工作日->20，1:8->0.125 或保留比例并写明）。"
    )
