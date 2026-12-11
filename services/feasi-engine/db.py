from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import yaml

DEFAULT_DB_PATH = os.environ.get(
    "FEASI_ARCHIVE_DB",
    "/data/tianqi-1209-写作/workspace/archive.db",
)

PACKS_DIR = Path(__file__).parent / "packs"

SYSTEM_STANDARD_FOLDERS: List[Tuple[str, str, int]] = [
    ("01编制通用基础", "", 10),
    ("02建筑工程类", "", 20),
    ("03经济、投资通用基础", "", 30),
    ("04可研二类费收费依据", "", 40),
    ("05咨询师考试", "", 50),
    ("06行业工艺专项建筑标准", "", 60),
    ("06行业工艺专项建筑标准/01公共文化设施", "06行业工艺专项建筑标准", 61),
    ("06行业工艺专项建筑标准/02机关办公设施", "06行业工艺专项建筑标准", 62),
    ("06行业工艺专项建筑标准/03科研设施", "06行业工艺专项建筑标准", 63),
    ("06行业工艺专项建筑标准/04教育设施", "06行业工艺专项建筑标准", 64),
    ("06行业工艺专项建筑标准/05医疗卫生设施", "06行业工艺专项建筑标准", 65),
    ("06行业工艺专项建筑标准/06养老服务设施", "06行业工艺专项建筑标准", 66),
    ("06行业工艺专项建筑标准/07体育设施", "06行业工艺专项建筑标准", 67),
    ("06行业工艺专项建筑标准/08应急救援设施", "06行业工艺专项建筑标准", 68),
]


def _load_pack_safe(filename: str) -> Dict[str, Any]:
    p = PACKS_DIR / filename
    if not p.exists():
        return {}
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _build_default_ku_types(kind: str) -> List[Dict[str, Any]]:
    try:
        from knowledge_schema import REPORT_UNIT_TYPES, STANDARD_UNIT_TYPES, UNIT_TYPE_LABELS_ZH, build_schema_prompt
        from ku_extractor import DEFAULT_KU_PROMPTS
    except Exception:
        return []
    tlist = STANDARD_UNIT_TYPES if kind == "standard" else REPORT_UNIT_TYPES
    out: List[Dict[str, Any]] = []
    for ut in tlist:
        out.append(
            {
                "type": ut,
                "label": UNIT_TYPE_LABELS_ZH.get(ut, ut),
                "enabled": True,
                "prompt": DEFAULT_KU_PROMPTS.get(ut, ""),
                "schema_preview": build_schema_prompt([ut]),
            }
        )
    return out


def _build_builtin_extractor_seeds() -> List[Dict[str, Any]]:
    outline_pack = _load_pack_safe("outline-gov304.yaml")
    edu_pack = _load_pack_safe("pack-edu.yaml")
    res_pack = _load_pack_safe("pack-research.yaml")

    std_general_cfg: Dict[str, Any] = {
        "id": "std-general",
        "name": "通用工程标准",
        "kind": "standard",
        "inherit_mode": "inherit",
        "scope": {
            "spaces": [],
            "folders": [fp for fp, _, _ in SYSTEM_STANDARD_FOLDERS if "/" not in fp],
            "prefixes": ["GB", "GB/T", "JGJ", "JGJ/T", "CJJ", "DB11", "建标", "发改投资规", "计价格"],
            "types": ["tech_spec", "scale_quota", "cost_basis", "procedural", "reference_doc"],
        },
        "knowledge_types": _build_default_ku_types("standard"),
        "focus_variables": [
            {"var_id": "land_area_m2", "enabled": True},
            {"var_id": "gfa_m2", "enabled": True},
            {"var_id": "green_rate", "enabled": True},
            {"var_id": "building_height_m", "enabled": True},
            {"var_id": "far", "enabled": True},
            {"var_id": "corridor_width_m", "enabled": True},
            {"var_id": "door_width_m", "enabled": True},
            {"var_id": "net_height_m", "enabled": True},
            {"var_id": "railing_height_m", "enabled": True},
            {"var_id": "service_radius_m", "enabled": True},
            {"var_id": "seismic_intensity", "enabled": True},
            {"var_id": "heat_transfer_k_wall", "enabled": True},
        ],
        "fields": [
            {"key": "code", "name": "标准编号", "type": "text", "unit": "", "synonyms": ["标准号", "文号", "标准编号", "编号为"], "range": None, "section": "sec.01"},
            {"key": "issuer", "name": "发布机构", "type": "text", "unit": "", "synonyms": ["发布单位", "发文单位", "联合发布"], "range": None, "section": "sec.01"},
            {"key": "issue_date", "name": "发布日期", "type": "date", "unit": "", "synonyms": ["发布日期", "公布日期", "成文日期"], "range": None, "section": "sec.01"},
            {"key": "effective_date", "name": "实施日期", "type": "date", "unit": "", "synonyms": ["实施日期", "施行日期", "起施行"], "range": None, "section": "sec.01"},
            {"key": "supersedes", "name": "废止旧版", "type": "text", "unit": "", "synonyms": ["代替", "替代", "同时废止"], "range": None, "section": "sec.01"},
            {"key": "param", "name": "可执行参数与限值", "type": "text", "unit": "", "synonyms": ["强制性条文", "限值", "传热系数", "能效", "COP", "抗震设防"], "range": None, "section": "sec.05"},
        ],
        "rules": {
            "clause": [
                {
                    "id": "cl-mandatory",
                    "when": [{"subject": "clause_text", "op": "contains_any", "values": ["强制性条文", "必须", "严禁", "不得", "不应"]}],
                    "then": {"action": "boost_priority", "target": "high"},
                    "enabled": True,
                },
                {
                    "id": "cl-numeric",
                    "when": [{"subject": "clause_text", "op": "contains_any", "values": ["应符合表", "限值", "传热系数", "能效", "性能系数", "COP", "IPLV", "抗震设防", "超越概率", "设防烈度"]}],
                    "then": {"action": "send_to_ai", "target": "tier3_ai"},
                    "enabled": True,
                },
                {
                    "id": "cl-proc",
                    "when": [{"subject": "clause_text", "op": "contains_any", "values": ["核准", "备案", "时限", "工作日", "有效期", "适用范围", "权衡判断", "同时废止"]}],
                    "then": {"action": "boost_priority", "target": "medium"},
                    "enabled": True,
                },
                {
                    "id": "cl-table",
                    "when": [{"subject": "table_ref", "op": "matches_regex", "values": [r"表\s*\d+\.\d+(?:\.\d+)?(?:-\d+)?"]}],
                    "then": {"action": "send_to_ai", "target": "vision_table"},
                    "enabled": True,
                },
            ],
            "chapter": [
                {"id": "ch-proc", "when": [{"subject": "param_name", "op": "contains_any", "values": ["核准", "备案", "项目申请报告", "审批", "转送时限", "评估时限", "延期开工"]}], "then": {"action": "bind_chapter", "target": "sec.01,sec.02"}, "enabled": True},
                {"id": "ch-cost", "when": [{"subject": "param_name", "op": "contains_any", "values": ["投资估算", "工程建设其他费", "预备费", "取费", "收费标准", "咨询费", "设计费", "勘察费"]}], "then": {"action": "bind_chapter", "target": "sec.07"}, "enabled": True},
                {"id": "ch-hvac", "when": [{"subject": "param_name", "op": "contains_any", "values": ["冷水机组", "COP", "IPLV", "SCOP", "冷负荷", "热负荷", "空调", "供暖", "暖通"]}], "then": {"action": "bind_chapter", "target": "sec.05.2.6,sec.08"}, "enabled": True},
                {"id": "ch-struct", "when": [{"subject": "param_name", "op": "contains_any", "values": ["抗震", "地震", "剪力系数", "特征周期", "液化", "地基", "承载力", "设防烈度", "结构"]}], "then": {"action": "bind_chapter", "target": "sec.05.2.4,sec.04"}, "enabled": True},
                {"id": "ch-arch", "when": [{"subject": "param_name", "op": "contains_any", "values": ["体形系数", "传热系数", "窗墙比", "屋面", "外墙", "外窗", "遮阳", "气密性", "围护结构", "无障碍", "疏散"]}], "then": {"action": "bind_chapter", "target": "sec.05.2.3,sec.08"}, "enabled": True},
                {"id": "ch-water", "when": [{"subject": "param_name", "op": "contains_any", "values": ["给水", "排水", "生活热水", "用水定额", "雨水", "中水"]}], "then": {"action": "bind_chapter", "target": "sec.05.2.5"}, "enabled": True},
                {"id": "ch-elec", "when": [{"subject": "param_name", "op": "contains_any", "values": ["照明", "功率密度", "LPD", "变压器", "配电", "防雷", "接地", "电气"]}], "then": {"action": "bind_chapter", "target": "sec.05.2.8"}, "enabled": True},
                {"id": "ch-energy", "when": [{"subject": "param_name", "op": "contains_any", "values": ["可再生能源", "光伏", "地源热泵", "太阳能"]}], "then": {"action": "bind_chapter", "target": "sec.05.2.7"}, "enabled": True},
                {"id": "ch-env", "when": [{"subject": "param_name", "op": "contains_any", "values": ["能效水平", "节能审查", "碳排放", "社会影响", "征地拆迁"]}], "then": {"action": "bind_chapter", "target": "sec.08"}, "enabled": True},
                {"id": "ch-risk", "when": [{"subject": "param_name", "op": "contains_any", "values": ["社会稳定风险", "社稳", "风险防范", "风险评估"]}], "then": {"action": "bind_chapter", "target": "sec.09"}, "enabled": True},
            ],
            "role": [
                {"id": "rl-edu", "when": [{"subject": "doc_title", "op": "contains_any", "values": ["教育", "中小学", "幼儿园", "高校", "学校", "小学", "中学"]}], "then": {"action": "assign_folder", "target": "06行业工艺专项建筑标准/04教育设施"}, "enabled": True},
                {"id": "rl-research", "when": [{"subject": "doc_title", "op": "contains_any", "values": ["科研", "实验室", "实验楼"]}], "then": {"action": "assign_folder", "target": "06行业工艺专项建筑标准/03科研设施"}, "enabled": True},
                {"id": "rl-cost", "when": [{"subject": "doc_title", "op": "contains_any", "values": ["收费", "计价", "取费", "消耗量定额", "二类费", "监理", "招标代理", "勘察设计收费"]}], "then": {"action": "assign_folder", "target": "04可研二类费收费依据"}, "enabled": True},
                {"id": "rl-econ", "when": [{"subject": "doc_title", "op": "contains_any", "values": ["投资估算", "造价", "财务", "增值税", "概算", "结算", "经济评价"]}], "then": {"action": "assign_folder", "target": "03经济、投资通用基础"}, "enabled": True},
                {"id": "rl-arch", "when": [{"subject": "doc_title", "op": "contains_any", "values": ["结构", "抗震", "给水", "排水", "暖通", "电气", "防火", "消防", "节能", "绿色建筑", "无障碍", "人防", "民用建筑"]}], "then": {"action": "assign_folder", "target": "02建筑工程类"}, "enabled": True},
                {"id": "rl-exam", "when": [{"subject": "doc_title", "op": "contains_any", "values": ["咨询师考试", "注册咨询工程师", "官方教材", "考试大纲"]}], "then": {"action": "assign_folder", "target": "05咨询师考试"}, "enabled": True},
            ],
        },
        "ai": {
            "auto_refine": True,
            "paid_batch_confirm_over": 5,
            "max_tokens_per_doc": 16000,
            "steps": [
                {
                    "id": "meta",
                    "name": "元信息核定",
                    "enabled": True,
                    "model_ref": "local_qwen_vl",
                    "vision_mode": "auto",
                    "pages": "front_6_tail_2",
                    "max_tokens": 4096,
                    "prompt": "你是中国工程建设标准规范与投资政策文件档案审核专家。请根据{{文档元信息}}与{{命中页原文}}精确核定标准编号、发布机构、日期、废止关系与适用304章节。",
                },
                {
                    "id": "rules",
                    "name": "参数与条文精炼",
                    "enabled": True,
                    "model_ref": "local_qwen_vl",
                    "vision_mode": "auto",
                    "pages": "targeted_20",
                    "max_tokens": 4096,
                    "prompt": "你是工程咨询可研报告编写与合规校核专家。请基于{{文档元信息}}及{{命中页原文}}，按{{字段清单}}抽取可直接用于可研编制硬指标校核的结构化条文规则与精确页码。",
                },
            ],
        },
        "verify": {
            "auto_confirm_rules": [
                {"key": "code_format", "label": "标准编号格式可核验", "enabled": True},
                {"key": "rule_ai_consistent", "label": "规则抽取与 AI 结果一致", "enabled": True},
                {"key": "clause_with_page", "label": "参数带条文编号与所在页码", "enabled": True},
                {"key": "supersedes_linked", "label": "被替代标准已在库中", "enabled": False},
            ],
            "reextract_conflict_policy": "keep_confirmed",
            "scanned_pdf_policy": "vision_qwen_vl",
            "ai_retry_count": 2,
            "paid_batch_policy": "confirm_over_5",
            "quote_grounding_required": True,
            "numeric_grounding_required": True,
            "legacy_regex_rules": False,
        },
    }

    outline_rules: List[Dict[str, Any]] = []
    for csec in outline_pack.get("canonical_sections", []):
        sid = str(csec.get("id") or "")
        aliases = [str(a) for a in (csec.get("aliases") or []) if a]
        if sid and aliases:
            outline_rules.append(
                {
                    "id": f"out-{sid}",
                    "when": [{"subject": "heading_text", "op": "contains_any", "values": aliases}],
                    "then": {"action": "map_section", "target": sid},
                    "enabled": True,
                }
            )

    gov_skeletons: List[Dict[str, Any]] = []
    for sec_id, tpl in (outline_pack.get("chapter_templates") or {}).items():
        gov_skeletons.append(
            {
                "section": str(sec_id),
                "structure": list(tpl.get("structure") or []),
                "dimensions": list(tpl.get("dimensions") or []),
                "tables": list(tpl.get("tables") or []),
            }
        )

    rep_gov_cfg: Dict[str, Any] = {
        "id": "rep-gov",
        "name": "政府投资可研 · 通用",
        "kind": "report",
        "inherit_mode": "inherit",
        "scope": {
            "spaces": [],
            "industries": [],
            "keywords": ["可行性研究报告", "政府投资", "304号文"],
        },
        "knowledge_types": _build_default_ku_types("report"),
        "focus_variables": [
            {"var_id": "land_area_m2", "enabled": True},
            {"var_id": "gfa_m2", "enabled": True},
            {"var_id": "above_gfa_m2", "enabled": True},
            {"var_id": "below_gfa_m2", "enabled": True},
            {"var_id": "far", "enabled": True},
            {"var_id": "building_density", "enabled": True},
            {"var_id": "green_rate", "enabled": True},
            {"var_id": "investment_wan", "enabled": True},
        ],
        "fields": [
            {"key": "land_m2", "name": "总用地面积", "type": "float", "unit": "㎡", "synonyms": ["总用地面积", "用地面积", "建设用地面积", "规划用地面积", "建设用地"], "range": [500, 1000000], "section": "sec.01"},
            {"key": "gfa_m2", "name": "总建筑面积", "type": "float", "unit": "㎡", "synonyms": ["总建筑面积", "新建总建筑面积", "总的建筑面积", "建筑面积"], "range": [500, 800000], "section": "sec.01"},
            {"key": "above_m2", "name": "地上建筑面积", "type": "float", "unit": "㎡", "synonyms": ["地上建筑面积", "地上面积", "地上"], "range": [300, 600000], "section": "sec.01"},
            {"key": "below_m2", "name": "地下建筑面积", "type": "float", "unit": "㎡", "synonyms": ["地下建筑面积", "地下面积", "地下"], "range": [50, 300000], "section": "sec.01"},
            {"key": "far", "name": "容积率", "type": "float", "unit": "", "synonyms": ["容积率"], "range": [0.1, 10.0], "section": "sec.05.2.2"},
            {"key": "density", "name": "建筑密度", "type": "float", "unit": "%", "synonyms": ["建筑密度"], "range": [5, 80], "section": "sec.05.2.2"},
            {"key": "green_rate", "name": "绿地率", "type": "float", "unit": "%", "synonyms": ["绿地率"], "range": [10, 60], "section": "sec.05.2.2"},
            {"key": "investment_wan", "name": "总投资", "type": "float", "unit": "万元", "synonyms": ["总投资", "项目总投资", "估算总投资"], "range": [100, 5000000], "section": "sec.07"},
        ],
        "rules": {
            "outline": outline_rules,
            "color_semantics": [
                {"color": "yellow", "name": "黄色高亮", "role": "输入数据", "usage": "识别为待填入的项目提资数据与规模参数", "enabled": True},
                {"color": "green", "name": "绿色高亮", "role": "标准规定", "usage": "识别为强制或引用标准规范约束条文", "enabled": True},
                {"color": "lightGray", "name": "灰色高亮", "role": "可复用段落", "usage": "脱敏后沉淀为智库可复用通用模板段落", "enabled": True},
                {"color": "cyan", "name": "青色高亮", "role": "AI写作推理计算", "usage": "标记为需模型依据标准与输入推演计算的内容", "enabled": True},
            ],
            "dirty": [
                {
                    "id": "d-placeholder",
                    "when": [{"subject": "paragraph_text", "op": "contains_any", "values": ["XXXX", "XXX", "地勘报告后替换", "待替换", "待确定"]}],
                    "then": {"action": "flag_dirty", "target": "未填充占位符残留"},
                    "severity": "warn",
                    "enabled": True,
                }
            ],
            "skeletons": gov_skeletons,
        },
        "ai": {
            "auto_refine": True,
            "paid_batch_confirm_over": 5,
            "max_tokens_per_doc": 16000,
            "steps": [
                {
                    "id": "ner",
                    "name": "实体脱敏（NER）",
                    "enabled": True,
                    "model_ref": "local_qwen_vl",
                    "vision_mode": "off",
                    "pages": "first_paragraph_per_chapter",
                    "max_tokens": 3600,
                    "prompt": "你是可研报告敏感专名实体识别（NER）专家。请针对{{行业}}报告{{文档元信息}}从{{命中页原文}}中抽取6类专有实体并输出JSON。",
                },
                {
                    "id": "skeleton",
                    "name": "写作骨架提纯",
                    "enabled": True,
                    "model_ref": "local_qwen_vl",
                    "vision_mode": "off",
                    "pages": "section_chunks",
                    "max_tokens": 4096,
                    "prompt": "你是政府投资项目可研报告智库资产提纯专家。请结合{{行业}}特征对{{命中页原文}}执行深度去实体化脱敏并提纯写作结构、论述维度、必备表格与常用句式。",
                },
                {
                    "id": "derive",
                    "name": "推导规则精炼",
                    "enabled": True,
                    "model_ref": "local_qwen_vl",
                    "vision_mode": "off",
                    "pages": "rule_excerpts",
                    "max_tokens": 4096,
                    "prompt": "你是政府投资项目可研报告工程造价与设计指标规则提纯专家。请依据{{命中页原文}}补全{{字段清单}}相关推导规则的参数、条件与公式。",
                },
            ],
        },
        "verify": {
            "auto_confirm_rules": [
                {"key": "rule_ai_consistent", "label": "规则抽取与 AI 结果一致", "enabled": True},
                {"key": "within_range", "label": "数值落在字段合理区间内", "enabled": True},
                {"key": "benchmark_diff_30", "label": "与同行业历史报告偏差 ≤ 30%", "enabled": True},
                {"key": "gray_reusable", "label": "来源段落为灰色高亮（可复用）", "enabled": False},
            ],
            "reextract_conflict_policy": "keep_confirmed",
            "scanned_pdf_policy": "vision_qwen_vl",
            "ai_retry_count": 2,
            "paid_batch_policy": "confirm_over_5",
            "quote_grounding_required": True,
            "numeric_grounding_required": True,
            "legacy_regex_rules": False,
        },
    }

    edu_bm = edu_pack.get("benchmark_keys") or {}
    edu_dirty: List[Dict[str, Any]] = []
    for idx, dt in enumerate(edu_pack.get("cross_industry_dirty_terms") or [], 1):
        term = str(dt.get("term") or "").strip()
        reason = str(dt.get("reason") or "").strip()
        sev = str(dt.get("severity") or "blocker").strip()
        only_new = bool(dt.get("only_when_new_build"))
        when_clauses: List[Dict[str, Any]] = [{"subject": "paragraph_text", "op": "contains_any", "values": [term]}]
        if only_new:
            when_clauses.append({"subject": "project_nature", "op": "equals", "values": ["新建"]})
        edu_dirty.append(
            {
                "id": f"edu-d{idx}",
                "when": when_clauses,
                "then": {"action": "flag_confirm" if sev == "warn" else "flag_dirty", "target": reason or term},
                "severity": sev,
                "only_when_new_build": only_new,
                "enabled": True,
            }
        )
    edu_dirty.append(
        {
            "id": "e4",
            "when": [
                {"subject": "table_header", "op": "contains_any", "values": ["拆除建筑一览表", "原有建筑利用"]},
                {"subject": "file_name", "op": "not_contains", "values": ["改扩建"]},
            ],
            "then": {"action": "flag_dirty", "target": "改扩建模板残留（新建项目误用）"},
            "severity": "warn",
            "only_when_new_build": True,
            "enabled": True,
        }
    )

    edu_skeletons = [
        {
            "section": str(sec_id),
            "structure": list(meta.get("structure") or []),
            "dimensions": list(meta.get("dimensions") or []),
            "tables": list(meta.get("tables") or []),
        }
        for sec_id, meta in (edu_pack.get("subsection_dimensions") or {}).items()
    ]

    rep_edu_cfg: Dict[str, Any] = {
        "id": "rep-edu",
        "name": "教育设施",
        "kind": "report",
        "extends": "rep-gov",
        "inherit_mode": "inherit",
        "scope": {
            "spaces": [],
            "industries": [str(edu_pack.get("industry") or "教育设施")],
            "keywords": list(edu_pack.get("industry_keywords") or ["完全中学", "九年一贯制", "小学", "幼儿园", "教学班"]),
        },
        "focus_variables": [
            {"var_id": "class_count", "enabled": True},
            {"var_id": "students_per_class", "enabled": True},
            {"var_id": "student_count", "enabled": True},
            {"var_id": "staff_count", "enabled": True},
            {"var_id": "land_per_student_m2", "enabled": True},
            {"var_id": "gfa_per_student_m2", "enabled": True},
            {"var_id": "teaching_room_area_m2", "enabled": True},
            {"var_id": "sports_field_area_m2", "enabled": True},
            {"var_id": "households", "enabled": True},
            {"var_id": "persons_per_household", "enabled": True},
            {"var_id": "seats_per_1000", "enabled": True},
            {"var_id": "green_rate", "range_override": [30, 50], "enabled": True},
        ],
        "fields": [
            {"key": "classes", "name": "班级数", "type": "int", "unit": "班", "synonyms": list(edu_bm.get("classes") or ["班级", "办学规模", "教学班"]), "range": [3, 200], "section": "sec.03"},
            {"key": "students", "name": "学生人数", "type": "int", "unit": "人", "synonyms": list(edu_bm.get("students") or ["招生人数", "在校生", "学位", "学生人数", "学生总数"]), "range": [30, 20000], "section": "sec.03"},
            {"key": "staff", "name": "教职工人数", "type": "int", "unit": "人", "synonyms": list(edu_bm.get("staff") or ["教职工", "教师人数", "教职工总数"]), "range": [5, 5000], "section": "sec.06"},
        ],
        "rules": {
            "dirty": edu_dirty,
            "skeletons": edu_skeletons,
        },
        "overrides": [
            {"target_type": "field", "key": "green_rate", "range": [30, 50]},
        ],
    }

    res_bm = res_pack.get("benchmark_keys") or {}
    res_dirty: List[Dict[str, Any]] = []
    for idx, dt in enumerate(res_pack.get("cross_industry_dirty_terms") or [], 1):
        term = str(dt.get("term") or "").strip()
        reason = str(dt.get("reason") or "").strip()
        sev = str(dt.get("severity") or "blocker").strip()
        only_new = bool(dt.get("only_when_new_build"))
        when_clauses = [{"subject": "paragraph_text", "op": "contains_any", "values": [term]}]
        if only_new:
            when_clauses.append({"subject": "project_nature", "op": "equals", "values": ["新建"]})
        res_dirty.append(
            {
                "id": f"res-d{idx}",
                "when": when_clauses,
                "then": {"action": "flag_confirm" if sev == "warn" else "flag_dirty", "target": reason or term},
                "severity": sev,
                "only_when_new_build": only_new,
                "enabled": True,
            }
        )

    res_skeletons = [
        {
            "section": str(sec_id),
            "structure": list(meta.get("structure") or []),
            "dimensions": list(meta.get("dimensions") or []),
            "tables": list(meta.get("tables") or []),
        }
        for sec_id, meta in (res_pack.get("subsection_dimensions") or {}).items()
    ]

    rep_research_cfg: Dict[str, Any] = {
        "id": "rep-research",
        "name": "高校科研",
        "kind": "report",
        "extends": "rep-gov",
        "inherit_mode": "inherit",
        "scope": {
            "spaces": [],
            "industries": [str(res_pack.get("industry") or "高校科研")],
            "keywords": list(res_pack.get("industry_keywords") or ["高校", "大学", "学院", "校区", "研究中心", "研究院", "实验室", "科研楼"]),
        },
        "focus_variables": [
            {"var_id": "demolition_area_m2", "enabled": True},
            {"var_id": "research_area_m2", "enabled": True},
            {"var_id": "power_load_kw", "enabled": True},
            {"var_id": "transformer_kva", "enabled": True},
            {"var_id": "water_daily_max_m3", "enabled": True},
        ],
        "fields": [
            {"key": "demolition_m2", "name": "拆除面积", "type": "float", "unit": "㎡", "synonyms": list(res_bm.get("demolition_m2") or ["拆除面积", "原建筑拆除面积", "拆除建筑面积"]), "range": [0, 500000], "section": "sec.03"},
            {"key": "research_m2", "name": "科研用房面积", "type": "float", "unit": "㎡", "synonyms": list(res_bm.get("research_m2") or ["科研用房", "科研建筑面积", "专职科研机构用房"]), "range": [100, 500000], "section": "sec.03"},
            {"key": "power_kw", "name": "用电负荷", "type": "float", "unit": "kW", "synonyms": list(res_bm.get("power_kw") or ["总计算负荷", "计算负荷", "用电负荷"]), "range": [10, 500000], "section": "sec.05.2.8"},
            {"key": "transformer_kva", "name": "变压器容量", "type": "text", "unit": "kVA", "synonyms": list(res_bm.get("transformer_kva") or ["变压器容量", "增容", "变电站容量"]), "range": None, "section": "sec.05.2.8"},
            {"key": "unit_cost_yuan_m2", "name": "单方造价", "type": "float", "unit": "元/㎡", "synonyms": list(res_bm.get("unit_cost_yuan_m2") or ["单方造价", "单位造价"]), "range": [1000, 100000], "section": "sec.07"},
        ],
        "rules": {
            "dirty": res_dirty,
            "skeletons": res_skeletons,
        },
    }

    return [
        {"id": "std-general", "kind": "standard", "name": "通用工程标准", "parent_id": None, "config": std_general_cfg},
        {"id": "rep-gov", "kind": "report", "name": "政府投资可研 · 通用", "parent_id": None, "config": rep_gov_cfg},
        {"id": "rep-edu", "kind": "report", "name": "教育设施", "parent_id": "rep-gov", "config": rep_edu_cfg},
        {"id": "rep-research", "kind": "report", "name": "高校科研", "parent_id": "rep-gov", "config": rep_research_cfg},
    ]


def normalize_folder_path(raw: str) -> str:
    if not raw:
        return ""
    s = str(raw).replace("\\", "/").strip().strip("/")
    if not s:
        return ""
    parts = []
    for p in s.split("/"):
        p = p.strip()
        if not p or p in (".", ".."):
            continue
        parts.append(p)
    return "/".join(parts)


def make_folder_id(kind: str, space_type: str, space_id: str, owner_user: str, folder_path: str) -> str:
    key = f"{kind}|{space_type}|{space_id}|{owner_user}|{folder_path}"
    return "fld-" + hashlib.md5(key.encode("utf-8")).hexdigest()[:12]


def ensure_folder_chain(
    conn: sqlite3.Connection,
    kind: str,
    space_type: str,
    space_id: str,
    owner_user: str,
    folder_path: str,
    is_system: int = 0,
    sort_order: int = 100,
) -> str:
    norm = normalize_folder_path(folder_path)
    if not norm:
        return ""
    eff_owner = owner_user if space_type == "personal" else ""
    now = utc_now()
    parts = norm.split("/")
    cur_parts: List[str] = []
    for idx, part in enumerate(parts):
        parent = "/".join(cur_parts)
        cur_parts.append(part)
        cur_path = "/".join(cur_parts)
        fid = make_folder_id(kind, space_type, space_id, eff_owner, cur_path)
        conn.execute(
            """
            INSERT OR IGNORE INTO asset_folders
            (id, kind, space_type, space_id, owner_user, folder_path, name, parent_path, sort_order, is_system, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fid,
                kind,
                space_type,
                space_id,
                eff_owner,
                cur_path,
                part,
                parent,
                sort_order if idx == len(parts) - 1 else 100,
                is_system if idx == len(parts) - 1 else 0,
                now,
            ),
        )
    return norm


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_conn(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _ensure_columns(
    conn: sqlite3.Connection,
    table: str,
    columns: Iterable[Tuple[str, str]],
) -> None:
    existing = {
        row["name"] if isinstance(row, sqlite3.Row) else row[1]
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    for col_name, col_def in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    conn = get_conn(db_path)
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS standards (
                id TEXT PRIMARY KEY,
                seq INTEGER,
                name TEXT NOT NULL,
                code TEXT NOT NULL,
                code_norm TEXT NOT NULL,
                code_aliases_json TEXT NOT NULL DEFAULT "[]",
                category TEXT DEFAULT "",
                sub_category TEXT DEFAULT "",
                industry TEXT DEFAULT "通用",
                region TEXT DEFAULT "全国",
                investment_type TEXT DEFAULT "通用",
                issuer TEXT DEFAULT "",
                publish_date TEXT DEFAULT "",
                effective_date TEXT DEFAULT "",
                status TEXT NOT NULL DEFAULT "active",
                superseded_by TEXT DEFAULT "",
                supersedes TEXT DEFAULT "",
                recommended_wording TEXT DEFAULT "",
                applicable_chapters_json TEXT NOT NULL DEFAULT "[]",
                summary TEXT DEFAULT "",
                raw_note TEXT DEFAULT "",
                file_path TEXT DEFAULT "",
                file_linked INTEGER NOT NULL DEFAULT 0,
                source_mode TEXT NOT NULL DEFAULT "standalone",
                file_sha256 TEXT DEFAULT "",
                page_count INTEGER NOT NULL DEFAULT 0,
                ocr_used INTEGER NOT NULL DEFAULT 0,
                manual_locked INTEGER NOT NULL DEFAULT 0,
                refined INTEGER NOT NULL DEFAULT 0,
                standard_role TEXT NOT NULL DEFAULT 'tech_spec',
                school_stage TEXT NOT NULL DEFAULT '通用',
                discipline TEXT NOT NULL DEFAULT '通用',
                region_level TEXT NOT NULL DEFAULT 'national',
                version_group TEXT NOT NULL DEFAULT '',
                folder_path TEXT NOT NULL DEFAULT '',
                owner_user TEXT NOT NULL DEFAULT '',
                extractor_id TEXT NOT NULL DEFAULT 'std-general',
                extractor_version INTEGER NOT NULL DEFAULT 1,
                ai_status TEXT NOT NULL DEFAULT 'pending',
                ai_error TEXT NOT NULL DEFAULT '',
                ai_model_used TEXT NOT NULL DEFAULT '',
                ai_tokens_used INTEGER NOT NULL DEFAULT 0,
                ai_duration_ms INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS standard_params (
                id TEXT PRIMARY KEY,
                standard_id TEXT NOT NULL,
                param_key TEXT NOT NULL,
                param_type TEXT NOT NULL DEFAULT "numeric_limit",
                param_val TEXT NOT NULL,
                numeric_limit TEXT DEFAULT "",
                unit TEXT DEFAULT "",
                clause_ref TEXT DEFAULT "",
                applicable_chapters_json TEXT NOT NULL DEFAULT "[]",
                applicable_stage TEXT DEFAULT "",
                effective_status TEXT NOT NULL DEFAULT "active",
                excerpt TEXT DEFAULT "",
                source_page INTEGER NOT NULL DEFAULT 0,
                bbox_json TEXT NOT NULL DEFAULT '',
                diff_flag INTEGER NOT NULL DEFAULT 0,
                pending_diff_json TEXT NOT NULL DEFAULT '',
                confirmed INTEGER NOT NULL DEFAULT 0,
                source_tier TEXT NOT NULL DEFAULT "tier1",
                updated_at TEXT NOT NULL,
                FOREIGN KEY(standard_id) REFERENCES standards(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS orphan_files (
                file_path TEXT PRIMARY KEY,
                rel_path TEXT NOT NULL,
                file_name TEXT NOT NULL,
                category_hint TEXT DEFAULT "",
                industry_hint TEXT DEFAULT "",
                detected_code TEXT DEFAULT "",
                file_size INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS history_reports (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_sha256 TEXT NOT NULL,
                report_date TEXT DEFAULT "",
                industry TEXT DEFAULT "教育设施",
                region TEXT DEFAULT "北京市",
                project_nature TEXT DEFAULT "新建",
                outline_type TEXT DEFAULT "304十章",
                total_chars INTEGER NOT NULL DEFAULT 0,
                table_count INTEGER NOT NULL DEFAULT 0,
                comment_count INTEGER NOT NULL DEFAULT 0,
                issue_count INTEGER NOT NULL DEFAULT 0,
                archived INTEGER NOT NULL DEFAULT 0,
                benchmarks_json TEXT NOT NULL DEFAULT "{}",
                benchmarks_candidates_json TEXT NOT NULL DEFAULT "{}",
                benchmark_conflicts_json TEXT NOT NULL DEFAULT "{}",
                outline_map_json TEXT NOT NULL DEFAULT "[]",
                forbidden_terms_json TEXT NOT NULL DEFAULT "[]",
                entity_map_json TEXT NOT NULL DEFAULT "{}",
                quarantined_count INTEGER NOT NULL DEFAULT 0,
                manual_locked INTEGER NOT NULL DEFAULT 0,
                space_type TEXT NOT NULL DEFAULT 'personal',
                space_id TEXT NOT NULL DEFAULT '',
                owner_user TEXT NOT NULL DEFAULT 'tianqi',
                folder_path TEXT NOT NULL DEFAULT '',
                extractor_id TEXT NOT NULL DEFAULT 'rep-gov',
                extractor_version INTEGER NOT NULL DEFAULT 1,
                ai_status TEXT NOT NULL DEFAULT 'pending',
                ai_error TEXT NOT NULL DEFAULT '',
                ai_model_used TEXT NOT NULL DEFAULT '',
                ai_tokens_used INTEGER NOT NULL DEFAULT 0,
                ai_duration_ms INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS report_lint_issues (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                issue_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT "blocker",
                location TEXT NOT NULL,
                snippet TEXT NOT NULL,
                fix_advice TEXT NOT NULL,
                quarantined INTEGER NOT NULL DEFAULT 1,
                check_category TEXT NOT NULL DEFAULT '口径与归属',
                left_label TEXT NOT NULL DEFAULT '',
                left_value TEXT NOT NULL DEFAULT '',
                right_label TEXT NOT NULL DEFAULT '',
                right_value TEXT NOT NULL DEFAULT '',
                disposition_status TEXT NOT NULL DEFAULT 'open',
                disposition_note TEXT NOT NULL DEFAULT '',
                master_value TEXT NOT NULL DEFAULT '',
                flagged_refs_json TEXT NOT NULL DEFAULT '[]',
                hit_count INTEGER NOT NULL DEFAULT 1,
                hit_locations_json TEXT NOT NULL DEFAULT '[]',
                FOREIGN KEY(report_id) REFERENCES history_reports(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reference_chunks (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                canonical_section TEXT NOT NULL,
                sub_key TEXT NOT NULL,
                title TEXT NOT NULL,
                raw_excerpt TEXT NOT NULL,
                sanitized_text TEXT NOT NULL,
                structure_json TEXT NOT NULL DEFAULT "[]",
                dimensions_json TEXT NOT NULL DEFAULT "[]",
                tables_json TEXT NOT NULL DEFAULT "[]",
                forbidden_terms_json TEXT NOT NULL DEFAULT "[]",
                quarantined_notes_json TEXT NOT NULL DEFAULT "[]",
                wording_patterns_json TEXT NOT NULL DEFAULT "[]",
                refined INTEGER NOT NULL DEFAULT 0,
                confirmed INTEGER NOT NULL DEFAULT 0,
                diff_flag INTEGER NOT NULL DEFAULT 0,
                pending_diff_json TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                FOREIGN KEY(report_id) REFERENCES history_reports(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reusable_blocks (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                canonical_section TEXT NOT NULL,
                title TEXT NOT NULL,
                template_text TEXT NOT NULL,
                slots_json TEXT NOT NULL DEFAULT "[]",
                confirmed INTEGER NOT NULL DEFAULT 0,
                diff_flag INTEGER NOT NULL DEFAULT 0,
                pending_diff_json TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                FOREIGN KEY(report_id) REFERENCES history_reports(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS report_citations (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                canonical_section TEXT NOT NULL DEFAULT '',
                sub_key TEXT NOT NULL DEFAULT '',
                section_heading TEXT NOT NULL DEFAULT '',
                discipline TEXT NOT NULL DEFAULT '综合',
                raw_title TEXT NOT NULL DEFAULT '',
                raw_code TEXT NOT NULL DEFAULT '',
                code_norm TEXT NOT NULL DEFAULT '',
                raw_text TEXT NOT NULL,
                matched_standard_id TEXT NOT NULL DEFAULT '',
                match_status TEXT NOT NULL DEFAULT 'missing_in_registry',
                superseded_by TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                FOREIGN KEY(report_id) REFERENCES history_reports(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS report_tables (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                table_index INTEGER NOT NULL,
                canonical_section TEXT NOT NULL DEFAULT '',
                section_heading TEXT NOT NULL DEFAULT '',
                caption TEXT NOT NULL DEFAULT '',
                headers_json TEXT NOT NULL DEFAULT '[]',
                rows_json TEXT NOT NULL DEFAULT '[]',
                row_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(report_id) REFERENCES history_reports(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS report_facts (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                fact_kind TEXT NOT NULL DEFAULT 'annotation',
                canonical_section TEXT NOT NULL DEFAULT '',
                section_heading TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                source_category TEXT NOT NULL DEFAULT '可复用段落',
                fact_role TEXT NOT NULL DEFAULT 'data_source',
                highlight_color TEXT NOT NULL DEFAULT '',
                fact_key TEXT NOT NULL DEFAULT '',
                fact_value TEXT NOT NULL DEFAULT '',
                unit TEXT NOT NULL DEFAULT '',
                span_text TEXT NOT NULL DEFAULT '',
                comment_id TEXT NOT NULL DEFAULT '',
                comment_author TEXT NOT NULL DEFAULT '',
                comment_text TEXT NOT NULL DEFAULT '',
                confirmed INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(report_id) REFERENCES history_reports(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS derivation_rules (
                id TEXT PRIMARY KEY,
                rule_code TEXT NOT NULL,
                name TEXT NOT NULL,
                chapter TEXT NOT NULL DEFAULT '第3章',
                discipline TEXT NOT NULL DEFAULT '综合',
                rule_type TEXT NOT NULL DEFAULT 'formula',
                formula_expr TEXT NOT NULL,
                inputs_json TEXT NOT NULL DEFAULT '[]',
                condition_expr TEXT NOT NULL DEFAULT '',
                extracted_params_json TEXT NOT NULL DEFAULT '{}',
                basis_standard_id TEXT NOT NULL DEFAULT '',
                basis_clause TEXT NOT NULL DEFAULT '',
                source_report_id TEXT NOT NULL DEFAULT '',
                source_location TEXT NOT NULL DEFAULT '',
                source_excerpt TEXT NOT NULL DEFAULT '',
                expert_status TEXT NOT NULL DEFAULT 'pending',
                reviewer TEXT NOT NULL DEFAULT '',
                review_comment TEXT NOT NULL DEFAULT '',
                reviewed_at TEXT NOT NULL DEFAULT '',
                diff_flag INTEGER NOT NULL DEFAULT 0,
                pending_diff_json TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(source_report_id, rule_code)
            );

            CREATE TABLE IF NOT EXISTS ingest_jobs (
                job_id TEXT PRIMARY KEY,
                job_type TEXT NOT NULL,
                status TEXT NOT NULL,
                total_files INTEGER NOT NULL DEFAULT 0,
                done_files INTEGER NOT NULL DEFAULT 0,
                files_json TEXT NOT NULL DEFAULT "[]",
                requires_paid_ai_confirm INTEGER NOT NULL DEFAULT 0,
                paid_models_json TEXT NOT NULL DEFAULT "[]",
                awaiting_doc_ids_json TEXT NOT NULL DEFAULT "[]",
                doc_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS asset_folders (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                space_type TEXT NOT NULL,
                space_id TEXT NOT NULL DEFAULT '',
                owner_user TEXT NOT NULL DEFAULT '',
                folder_path TEXT NOT NULL,
                name TEXT NOT NULL,
                parent_path TEXT NOT NULL DEFAULT '',
                sort_order INTEGER NOT NULL DEFAULT 100,
                is_system INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(kind, space_type, space_id, owner_user, folder_path)
            );

            CREATE TABLE IF NOT EXISTS model_configs (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                model_id TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'openai_compat',
                base_url TEXT NOT NULL,
                api_key TEXT NOT NULL DEFAULT '',
                api_key_ref TEXT NOT NULL DEFAULT '',
                supports_vision INTEGER NOT NULL DEFAULT 0,
                is_free_local INTEGER NOT NULL DEFAULT 0,
                max_context INTEGER NOT NULL DEFAULT 65536,
                is_enabled INTEGER NOT NULL DEFAULT 1,
                is_default INTEGER NOT NULL DEFAULT 0,
                is_builtin INTEGER NOT NULL DEFAULT 0,
                last_test_status TEXT NOT NULL DEFAULT '',
                last_test_message TEXT NOT NULL DEFAULT '',
                last_tested_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS extractors (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                parent_id TEXT DEFAULT NULL,
                inherit_mode TEXT NOT NULL DEFAULT 'inherit',
                status TEXT NOT NULL DEFAULT 'active',
                is_builtin INTEGER NOT NULL DEFAULT 0,
                published_version INTEGER NOT NULL DEFAULT 1,
                published_config_json TEXT NOT NULL,
                draft_config_json TEXT DEFAULT NULL,
                draft_changes_count INTEGER NOT NULL DEFAULT 0,
                updated_by TEXT NOT NULL DEFAULT 'system',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS extractor_versions (
                id TEXT PRIMARY KEY,
                extractor_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                config_json TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                changes_json TEXT NOT NULL DEFAULT '[]',
                created_by TEXT NOT NULL DEFAULT 'system',
                created_at TEXT NOT NULL,
                UNIQUE(extractor_id, version),
                FOREIGN KEY(extractor_id) REFERENCES extractors(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ai_refine_cache (
                cache_key TEXT PRIMARY KEY,
                doc_kind TEXT NOT NULL,
                file_sha256 TEXT NOT NULL,
                extractor_id TEXT NOT NULL,
                extractor_version INTEGER NOT NULL,
                step_id TEXT NOT NULL,
                model_id TEXT NOT NULL,
                prompt_hash TEXT NOT NULL,
                result_json TEXT NOT NULL,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ai_refine_jobs (
                id TEXT PRIMARY KEY,
                doc_kind TEXT NOT NULL,
                doc_id TEXT NOT NULL,
                file_sha256 TEXT NOT NULL DEFAULT '',
                extractor_id TEXT NOT NULL,
                extractor_version INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'queued',
                attempts INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',
                model_used TEXT NOT NULL DEFAULT '',
                tokens_used INTEGER NOT NULL DEFAULT 0,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS variables (
                id TEXT PRIMARY KEY,
                name_zh TEXT NOT NULL,
                aliases_json TEXT NOT NULL DEFAULT '[]',
                unit TEXT NOT NULL DEFAULT '',
                value_type TEXT NOT NULL DEFAULT 'number',
                domain_tags_json TEXT NOT NULL DEFAULT '[]',
                valid_range_json TEXT NOT NULL DEFAULT 'null',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_by TEXT NOT NULL DEFAULT 'system',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_units (
                id TEXT PRIMARY KEY,
                unit_type TEXT NOT NULL,
                doc_kind TEXT NOT NULL,
                doc_id TEXT NOT NULL,
                title TEXT NOT NULL,
                variables_json TEXT NOT NULL DEFAULT '[]',
                condition_json TEXT NOT NULL DEFAULT '{}',
                payload_json TEXT NOT NULL DEFAULT '{}',
                evidence_json TEXT NOT NULL DEFAULT '[]',
                confidence REAL NOT NULL DEFAULT 0.0,
                verify_status TEXT NOT NULL DEFAULT 'partial',
                verify_notes_json TEXT NOT NULL DEFAULT '[]',
                review_status TEXT NOT NULL DEFAULT 'pending',
                conflict_ids_json TEXT NOT NULL DEFAULT '[]',
                extractor_id TEXT NOT NULL DEFAULT 'std-general',
                extractor_version INTEGER NOT NULL DEFAULT 1,
                model_id TEXT NOT NULL DEFAULT '',
                prompt_hash TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS doc_irs (
                doc_kind TEXT NOT NULL,
                doc_id TEXT NOT NULL,
                file_sha256 TEXT NOT NULL DEFAULT '',
                no_body INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER NOT NULL DEFAULT 0,
                block_count INTEGER NOT NULL DEFAULT 0,
                ir_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (doc_kind, doc_id)
            );

            CREATE TABLE IF NOT EXISTS std_clauses (
                id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                standard_code TEXT NOT NULL,
                standard_code_norm TEXT NOT NULL,
                standard_name TEXT NOT NULL DEFAULT '',
                clause_no TEXT NOT NULL DEFAULT '',
                heading_path TEXT NOT NULL DEFAULT '',
                body_text TEXT NOT NULL,
                commentary_text TEXT NOT NULL DEFAULT '',
                table_json TEXT NOT NULL DEFAULT '[]',
                page_start INTEGER DEFAULT 0,
                page_end INTEGER DEFAULT 0,
                modality TEXT NOT NULL DEFAULT '',
                is_mandatory_official INTEGER NOT NULL DEFAULT 0,
                mandatory_source TEXT NOT NULL DEFAULT '',
                formal_citation_status TEXT NOT NULL DEFAULT 'CANDIDATE_REQUIRES_HUMAN_VERIFICATION',
                specialty_tags_json TEXT NOT NULL DEFAULT '[]',
                precedence_rank INTEGER NOT NULL DEFAULT 50,
                status TEXT NOT NULL DEFAULT 'active',
                superseded_by TEXT NOT NULL DEFAULT '',
                source_hash TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_std_clauses_doc ON std_clauses(doc_id);
            CREATE INDEX IF NOT EXISTS idx_std_clauses_code ON std_clauses(standard_code_norm, clause_no);

            CREATE VIRTUAL TABLE IF NOT EXISTS std_clauses_fts USING fts5(
                clause_id UNINDEXED,
                standard_code,
                clause_no,
                heading_path,
                body_text,
                commentary_text,
                tokenize = 'trigram'
            );

            CREATE TABLE IF NOT EXISTS mandatory_official (
                id TEXT PRIMARY KEY,
                standard_code TEXT NOT NULL,
                standard_code_norm TEXT NOT NULL,
                clause_no TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'mandatory',
                superseded_by TEXT NOT NULL DEFAULT '',
                specialty TEXT NOT NULL DEFAULT '',
                industry TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                updated_by TEXT NOT NULL DEFAULT 'system',
                updated_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_mandatory_official_key ON mandatory_official(standard_code_norm, clause_no);

            CREATE TABLE IF NOT EXISTS llm_usage_logs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT '',
                module TEXT NOT NULL DEFAULT '',
                stage TEXT NOT NULL DEFAULT '',
                model_ref TEXT NOT NULL DEFAULT '',
                model_id TEXT NOT NULL DEFAULT '',
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                ok INTEGER NOT NULL DEFAULT 1,
                error_msg TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_llm_usage_proj ON llm_usage_logs(project_id, created_at);

            -- P1: Module 2 Deduction Workbench (Single Source of Truth)
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT '北京',
                industry TEXT NOT NULL DEFAULT '教育设施',
                sub_industry TEXT NOT NULL DEFAULT '',
                build_type TEXT NOT NULL DEFAULT '新建',
                origin_reason TEXT NOT NULL DEFAULT '',
                pack_id TEXT NOT NULL DEFAULT 'pack-edu',
                mode TEXT NOT NULL DEFAULT 'new',
                replay_report_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                space_type TEXT NOT NULL DEFAULT 'project',
                space_id TEXT NOT NULL DEFAULT '',
                owner_user TEXT NOT NULL DEFAULT '',
                current_ledger_version INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS project_facts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                fact_key TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'must_input',
                value_kind TEXT NOT NULL DEFAULT 'number',
                value_json TEXT NOT NULL DEFAULT 'null',
                unit TEXT NOT NULL DEFAULT '',
                allowed_values_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'MISSING',
                source_type TEXT NOT NULL DEFAULT 'client_input',
                source_ref_json TEXT NOT NULL DEFAULT '{}',
                owner TEXT NOT NULL DEFAULT 'system',
                chapter_scope_json TEXT NOT NULL DEFAULT '[]',
                updated_by TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, fact_key)
            );
            CREATE INDEX IF NOT EXISTS idx_proj_facts_pid ON project_facts(project_id);

            CREATE TABLE IF NOT EXISTS project_sources (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                source_code TEXT NOT NULL,
                source_tier TEXT NOT NULL DEFAULT 'TIER_1',
                kind TEXT NOT NULL DEFAULT 'client_file',
                title TEXT NOT NULL,
                publisher TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                publish_date TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                excerpt TEXT NOT NULL DEFAULT '',
                usage_policy TEXT NOT NULL DEFAULT 'FACT_ALLOWED',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_proj_sources_pid ON project_sources(project_id);

            CREATE TABLE IF NOT EXISTS project_basis (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                ref_id TEXT NOT NULL DEFAULT '',
                ref_code TEXT NOT NULL DEFAULT '',
                ref_name TEXT NOT NULL DEFAULT '',
                specialty TEXT NOT NULL DEFAULT '',
                selected INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active',
                superseded_by TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_proj_basis_pid ON project_basis(project_id, kind);

            CREATE TABLE IF NOT EXISTS project_nodes (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                node_key TEXT NOT NULL,
                chapter TEXT NOT NULL DEFAULT 'sec.03',
                label TEXT NOT NULL DEFAULT '',
                value_json TEXT NOT NULL DEFAULT 'null',
                unit TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'MISSING',
                formula_expr TEXT NOT NULL DEFAULT '',
                rule_code TEXT NOT NULL DEFAULT '',
                basis_ref_json TEXT NOT NULL DEFAULT '{}',
                source_type TEXT NOT NULL DEFAULT 'derived',
                deps_json TEXT NOT NULL DEFAULT '[]',
                missing_deps_json TEXT NOT NULL DEFAULT '[]',
                referenced_chapters_json TEXT NOT NULL DEFAULT '[]',
                original_report_value_json TEXT NOT NULL DEFAULT 'null',
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, node_key)
            );
            CREATE INDEX IF NOT EXISTS idx_proj_nodes_pid ON project_nodes(project_id, chapter);

            CREATE TABLE IF NOT EXISTS project_checks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                check_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'high',
                title TEXT NOT NULL,
                chapter TEXT NOT NULL DEFAULT '',
                left_ref_json TEXT NOT NULL DEFAULT '{}',
                right_ref_json TEXT NOT NULL DEFAULT '{}',
                basis_clause TEXT NOT NULL DEFAULT '',
                suggestion TEXT NOT NULL DEFAULT '',
                resolution TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                resolved_by TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_proj_checks_pid ON project_checks(project_id, status);

            CREATE TABLE IF NOT EXISTS project_decisions_log (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                decision_code TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                channel TEXT NOT NULL DEFAULT 'ui',
                summary TEXT NOT NULL,
                changes_json TEXT NOT NULL DEFAULT '{}',
                evidence_ref TEXT NOT NULL DEFAULT '',
                ledger_version INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_proj_decisions_pid ON project_decisions_log(project_id, created_at);

            CREATE TABLE IF NOT EXISTS project_ledgers (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                ledger_sha256 TEXT NOT NULL,
                facts_snapshot_json TEXT NOT NULL,
                nodes_snapshot_json TEXT NOT NULL,
                tech_contract_json TEXT NOT NULL,
                basis_snapshot_json TEXT NOT NULL,
                open_checks_json TEXT NOT NULL,
                sensitivity_json TEXT NOT NULL,
                data_request_json TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                published_by TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL,
                UNIQUE(project_id, version)
            );

            -- P2: Module 3 Writing Harness (Plan-C Evolved)
            CREATE TABLE IF NOT EXISTS project_sections (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                canonical_section TEXT NOT NULL,
                title TEXT NOT NULL,
                wave INTEGER NOT NULL DEFAULT 1,
                maturity TEXT NOT NULL DEFAULT 'SKELETON',
                status TEXT NOT NULL DEFAULT 'empty',
                claim_outline_json TEXT NOT NULL DEFAULT '[]',
                ledger_version INTEGER NOT NULL DEFAULT 0,
                ai_v1_snapshot_text TEXT NOT NULL DEFAULT '',
                expert_edit_rate REAL DEFAULT NULL,
                last_context_tokens INTEGER NOT NULL DEFAULT 0,
                last_prefix_sha256 TEXT NOT NULL DEFAULT '',
                last_verify_json TEXT NOT NULL DEFAULT '{}',
                escalation_md TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, canonical_section)
            );
            CREATE INDEX IF NOT EXISTS idx_proj_sections_pid ON project_sections(project_id, wave);

            CREATE TABLE IF NOT EXISTS section_blocks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                section_id TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                block_type TEXT NOT NULL DEFAULT 'paragraph',
                slot_key TEXT NOT NULL DEFAULT '',
                markdown_tpl TEXT NOT NULL DEFAULT '',
                rendered_text TEXT NOT NULL DEFAULT '',
                annotated_text TEXT NOT NULL DEFAULT '',
                owner TEXT NOT NULL DEFAULT 'ai',
                locked INTEGER NOT NULL DEFAULT 0,
                version INTEGER NOT NULL DEFAULT 1,
                slot_refs_json TEXT NOT NULL DEFAULT '[]',
                citations_json TEXT NOT NULL DEFAULT '[]',
                stale INTEGER NOT NULL DEFAULT 0,
                stale_reason TEXT NOT NULL DEFAULT '',
                updated_by TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sec_blocks_sec ON section_blocks(section_id, sort_order);

            CREATE TABLE IF NOT EXISTS section_verdicts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                section_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                standard_code TEXT NOT NULL,
                clause_no TEXT NOT NULL,
                result TEXT NOT NULL,
                deps_json TEXT NOT NULL DEFAULT '[]',
                blind_result TEXT NOT NULL DEFAULT '',
                blind_reason TEXT NOT NULL DEFAULT '',
                blind_model_id TEXT NOT NULL DEFAULT '',
                blind_match INTEGER DEFAULT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sec_verdicts_pid ON section_verdicts(project_id, section_id);

            CREATE TABLE IF NOT EXISTS section_patches (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                section_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                trigger_decision_id TEXT NOT NULL DEFAULT '',
                trigger_reason TEXT NOT NULL DEFAULT '',
                old_tpl TEXT NOT NULL DEFAULT '',
                new_tpl TEXT NOT NULL DEFAULT '',
                old_rendered TEXT NOT NULL DEFAULT '',
                new_rendered TEXT NOT NULL DEFAULT '',
                audit_status TEXT NOT NULL DEFAULT 'pending',
                audit_notes_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                resolved_at TEXT NOT NULL DEFAULT '',
                resolved_by TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_sec_patches_pid ON section_patches(project_id, status);

            CREATE TABLE IF NOT EXISTS section_verify_runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                section_id TEXT NOT NULL,
                round_no INTEGER NOT NULL DEFAULT 1,
                model_ref TEXT NOT NULL DEFAULT '',
                gate_mode INTEGER NOT NULL DEFAULT 0,
                passed INTEGER NOT NULL DEFAULT 0,
                errors_json TEXT NOT NULL DEFAULT '[]',
                warnings_json TEXT NOT NULL DEFAULT '[]',
                ignores_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS review_cases (
                id TEXT PRIMARY KEY,
                industry TEXT NOT NULL DEFAULT '教育设施',
                applies_to_json TEXT NOT NULL DEFAULT '[]',
                source_label TEXT NOT NULL DEFAULT '',
                original_comment TEXT NOT NULL,
                check_type TEXT NOT NULL DEFAULT 'deterministic',
                rule_spec_json TEXT NOT NULL DEFAULT '{}',
                rubric TEXT NOT NULL DEFAULT '',
                is_builtin INTEGER NOT NULL DEFAULT 1,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS review_case_runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                case_id TEXT NOT NULL,
                section_id TEXT NOT NULL DEFAULT '',
                passed INTEGER NOT NULL DEFAULT 0,
                evidence_note TEXT NOT NULL DEFAULT '',
                model_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS writing_jobs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                job_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                progress_json TEXT NOT NULL DEFAULT '{}',
                result_json TEXT NOT NULL DEFAULT '{}',
                error_msg TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS project_exports (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                ledger_version INTEGER NOT NULL DEFAULT 0,
                export_type TEXT NOT NULL,
                file_path TEXT NOT NULL,
                pdf_preview_path TEXT NOT NULL DEFAULT '',
                sha256 TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )

        _ensure_columns(
            conn,
            "standards",
            [
                ("code_norm", "TEXT NOT NULL DEFAULT ''"),
                ("effective_date", "TEXT DEFAULT ''"),
                ("supersedes", "TEXT DEFAULT ''"),
                ("applicable_chapters_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("summary", "TEXT DEFAULT ''"),
                ("source_mode", "TEXT NOT NULL DEFAULT 'standalone'"),
                ("file_sha256", "TEXT DEFAULT ''"),
                ("page_count", "INTEGER NOT NULL DEFAULT 0"),
                ("ocr_used", "INTEGER NOT NULL DEFAULT 0"),
                ("manual_locked", "INTEGER NOT NULL DEFAULT 0"),
                ("standard_role", "TEXT NOT NULL DEFAULT 'tech_spec'"),
                ("school_stage", "TEXT NOT NULL DEFAULT '通用'"),
                ("discipline", "TEXT NOT NULL DEFAULT '通用'"),
                ("region_level", "TEXT NOT NULL DEFAULT 'national'"),
                ("version_group", "TEXT NOT NULL DEFAULT ''"),
                ("folder_path", "TEXT NOT NULL DEFAULT ''"),
                ("owner_user", "TEXT NOT NULL DEFAULT ''"),
                ("extractor_id", "TEXT NOT NULL DEFAULT 'std-general'"),
                ("extractor_version", "INTEGER NOT NULL DEFAULT 1"),
                ("ai_status", "TEXT NOT NULL DEFAULT 'pending'"),
                ("ai_error", "TEXT NOT NULL DEFAULT ''"),
                ("ai_model_used", "TEXT NOT NULL DEFAULT ''"),
                ("ai_tokens_used", "INTEGER NOT NULL DEFAULT 0"),
                ("ai_duration_ms", "INTEGER NOT NULL DEFAULT 0"),
                ("no_body", "INTEGER NOT NULL DEFAULT 0"),
            ],
        )

        _ensure_columns(
            conn,
            "standard_params",
            [
                ("param_type", "TEXT NOT NULL DEFAULT 'numeric_limit'"),
                ("numeric_limit", "TEXT DEFAULT ''"),
                ("unit", "TEXT DEFAULT ''"),
                ("applicable_chapters_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("applicable_stage", "TEXT DEFAULT ''"),
                ("effective_status", "TEXT NOT NULL DEFAULT 'active'"),
                ("source_page", "INTEGER NOT NULL DEFAULT 0"),
                ("bbox_json", "TEXT NOT NULL DEFAULT ''"),
                ("diff_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("pending_diff_json", "TEXT NOT NULL DEFAULT ''"),
            ],
        )

        _ensure_columns(
            conn,
            "history_reports",
            [
                ("entity_map_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("quarantined_count", "INTEGER NOT NULL DEFAULT 0"),
                ("manual_locked", "INTEGER NOT NULL DEFAULT 0"),
                ("benchmarks_candidates_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("benchmark_conflicts_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("space_type", "TEXT NOT NULL DEFAULT 'personal'"),
                ("space_id", "TEXT NOT NULL DEFAULT ''"),
                ("owner_user", "TEXT NOT NULL DEFAULT 'tianqi'"),
                ("folder_path", "TEXT NOT NULL DEFAULT ''"),
                ("extractor_id", "TEXT NOT NULL DEFAULT 'rep-gov'"),
                ("extractor_version", "INTEGER NOT NULL DEFAULT 1"),
                ("ai_status", "TEXT NOT NULL DEFAULT 'pending'"),
                ("ai_error", "TEXT NOT NULL DEFAULT ''"),
                ("ai_model_used", "TEXT NOT NULL DEFAULT ''"),
                ("ai_tokens_used", "INTEGER NOT NULL DEFAULT 0"),
                ("ai_duration_ms", "INTEGER NOT NULL DEFAULT 0"),
                ("no_body", "INTEGER NOT NULL DEFAULT 0"),
            ],
        )

        _ensure_columns(
            conn,
            "report_lint_issues",
            [
                ("check_category", "TEXT NOT NULL DEFAULT '口径与归属'"),
                ("left_label", "TEXT NOT NULL DEFAULT ''"),
                ("left_value", "TEXT NOT NULL DEFAULT ''"),
                ("right_label", "TEXT NOT NULL DEFAULT ''"),
                ("right_value", "TEXT NOT NULL DEFAULT ''"),
                ("disposition_status", "TEXT NOT NULL DEFAULT 'open'"),
                ("disposition_note", "TEXT NOT NULL DEFAULT ''"),
                ("master_value", "TEXT NOT NULL DEFAULT ''"),
                ("flagged_refs_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("hit_count", "INTEGER NOT NULL DEFAULT 1"),
                ("hit_locations_json", "TEXT NOT NULL DEFAULT '[]'"),
            ],
        )

        _ensure_columns(
            conn,
            "report_facts",
            [
                ("fact_role", "TEXT NOT NULL DEFAULT 'data_source'"),
            ],
        )

        # Migrate derivation_rules from global UNIQUE(rule_code) to UNIQUE(source_report_id, rule_code)
        has_single_rule_code_unique = False
        for idx_row in conn.execute("PRAGMA index_list(derivation_rules)").fetchall():
            idx_name = idx_row["name"] if isinstance(idx_row, sqlite3.Row) else idx_row[1]
            is_unique = idx_row["unique"] if isinstance(idx_row, sqlite3.Row) else idx_row[2]
            if not is_unique:
                continue
            cols_info = conn.execute(f'PRAGMA index_info("{idx_name}")').fetchall()
            idx_cols = [c["name"] if isinstance(c, sqlite3.Row) else c[2] for c in cols_info]
            if idx_cols == ["rule_code"]:
                has_single_rule_code_unique = True
                break

        if has_single_rule_code_unique:
            target_cols = [
                "id", "rule_code", "name", "chapter", "discipline", "rule_type",
                "formula_expr", "inputs_json", "condition_expr", "extracted_params_json",
                "basis_standard_id", "basis_clause", "source_report_id",
                "source_location", "source_excerpt", "expert_status",
                "reviewer", "review_comment", "reviewed_at", "updated_at",
            ]
            existing_cols = {
                r["name"] if isinstance(r, sqlite3.Row) else r[1]
                for r in conn.execute("PRAGMA table_info(derivation_rules)").fetchall()
            }
            copy_cols = [c for c in target_cols if c in existing_cols]
            cols_sql = ", ".join(copy_cols)
            conn.execute(
                """
                CREATE TABLE derivation_rules_new (
                    id TEXT PRIMARY KEY,
                    rule_code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    chapter TEXT NOT NULL DEFAULT '第3章',
                    discipline TEXT NOT NULL DEFAULT '综合',
                    rule_type TEXT NOT NULL DEFAULT 'formula',
                    formula_expr TEXT NOT NULL,
                    inputs_json TEXT NOT NULL DEFAULT '[]',
                    condition_expr TEXT NOT NULL DEFAULT '',
                    extracted_params_json TEXT NOT NULL DEFAULT '{}',
                    basis_standard_id TEXT NOT NULL DEFAULT '',
                    basis_clause TEXT NOT NULL DEFAULT '',
                    source_report_id TEXT NOT NULL DEFAULT '',
                    source_location TEXT NOT NULL DEFAULT '',
                    source_excerpt TEXT NOT NULL DEFAULT '',
                    expert_status TEXT NOT NULL DEFAULT 'pending',
                    reviewer TEXT NOT NULL DEFAULT '',
                    review_comment TEXT NOT NULL DEFAULT '',
                    reviewed_at TEXT NOT NULL DEFAULT '',
                    diff_flag INTEGER NOT NULL DEFAULT 0,
                    pending_diff_json TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    UNIQUE(source_report_id, rule_code)
                )
                """
            )
            conn.execute(
                f"INSERT INTO derivation_rules_new ({cols_sql}) SELECT {cols_sql} FROM derivation_rules"
            )
            conn.execute("DROP TABLE derivation_rules")
            conn.execute("ALTER TABLE derivation_rules_new RENAME TO derivation_rules")

        _ensure_columns(
            conn,
            "derivation_rules",
            [
                ("extracted_params_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("diff_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("pending_diff_json", "TEXT NOT NULL DEFAULT ''"),
            ],
        )

        _ensure_columns(
            conn,
            "reference_chunks",
            [
                ("quarantined_notes_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("wording_patterns_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("diff_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("pending_diff_json", "TEXT NOT NULL DEFAULT ''"),
            ],
        )

        _ensure_columns(
            conn,
            "reusable_blocks",
            [
                ("diff_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("pending_diff_json", "TEXT NOT NULL DEFAULT ''"),
            ],
        )

        _ensure_columns(
            conn,
            "ingest_jobs",
            [
                ("requires_paid_ai_confirm", "INTEGER NOT NULL DEFAULT 0"),
                ("paid_models_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("awaiting_doc_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("doc_count", "INTEGER NOT NULL DEFAULT 0"),
            ],
        )

        conn.execute("CREATE INDEX IF NOT EXISTS idx_standards_code_norm ON standards(code_norm)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_standards_folder ON standards(folder_path)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_standard_params_std ON standard_params(standard_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_history_reports_space ON history_reports(space_type, space_id, owner_user)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_report_citations_rep ON report_citations(report_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_report_tables_rep ON report_tables(report_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_report_facts_rep ON report_facts(report_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_derivation_rules_chapter ON derivation_rules(chapter)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_derivation_rules_status ON derivation_rules(expert_status)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_derivation_rules_rep_code ON derivation_rules(source_report_id, rule_code)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_extractors_kind_status ON extractors(kind, status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_refine_jobs_status ON ai_refine_jobs(status, doc_kind, doc_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_variables_status ON variables(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ku_doc ON knowledge_units(doc_kind, doc_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ku_type_verify ON knowledge_units(unit_type, verify_status, review_status)")

        _ensure_columns(
            conn,
            "variables",
            [("valid_range_json", "TEXT NOT NULL DEFAULT 'null'")],
        )
        _ensure_columns(
            conn,
            "knowledge_units",
            [("conflict_ids_json", "TEXT NOT NULL DEFAULT '[]'")],
        )

        # Seed system standard folder hierarchy (6 top-level folders + 8 industry subfolders)
        seed_now = utc_now()
        for fpath, parent, sorder in SYSTEM_STANDARD_FOLDERS:
            fname = fpath.split("/")[-1]
            fid = make_folder_id("standard", "standard", "", "", fpath)
            conn.execute(
                """
                INSERT OR IGNORE INTO asset_folders
                (id, kind, space_type, space_id, owner_user, folder_path, name, parent_path, sort_order, is_system, created_at)
                VALUES (?, 'standard', 'standard', '', '', ?, ?, ?, ?, 1, ?)
                """,
                (fid, fpath, fname, parent, sorder, seed_now),
            )

        # Idempotent seeding of 3 preset models (never overwrite admin modifications)
        preset_models = [
            (
                "local_qwen_vl",
                "内网 Qwen3-VL-32B",
                "Qwen3-VL-32B-Instruct-AWQ",
                "vllm",
                "http://10.5.114.16:16666/v1",
                "",
                "LOCAL_QWEN_VL_API_KEY",
                1,
                1,
                65536,
                1,
                1,
                1,
            ),
            (
                "deepseek_chat",
                "deepseek-chat",
                "deepseek-chat",
                "deepseek",
                "https://api.deepseek.com/v1",
                "",
                "DEEPSEEK_API_KEY",
                0,
                0,
                65536,
                1,
                0,
                1,
            ),
            (
                "deepseek_reasoner",
                "deepseek-reasoner",
                "deepseek-reasoner",
                "deepseek",
                "https://api.deepseek.com/v1",
                "",
                "DEEPSEEK_API_KEY",
                0,
                0,
                65536,
                1,
                0,
                1,
            ),
            (
                "deepseek_flash",
                "DeepSeek-V4.1-Flash",
                "deepseek-flash",
                "deepseek",
                "https://api.deepseek.com/v1",
                "",
                "DEEPSEEK_API_KEY",
                1,
                0,
                1048576,
                1,
                0,
                1,
            ),
            (
                "deepseek_v4_pro",
                "DeepSeek-V4-Pro",
                "deepseek-v4-pro",
                "deepseek",
                "https://api.deepseek.com/v1",
                "",
                "DEEPSEEK_API_KEY",
                0,
                0,
                131072,
                1,
                0,
                1,
            ),
            (
                "local_qwen38",
                "内网 Qwen3.8-27B（预留）",
                "Qwen3.8-27B-FP8",
                "vllm",
                "http://10.5.114.16:18081/v1",
                "",
                "LOCAL_QWEN38_API_KEY",
                0,
                1,
                65536,
                0,
                0,
                1,
            ),
        ]
        for pm in preset_models:
            conn.execute(
                """
                INSERT OR IGNORE INTO model_configs (
                    id, display_name, model_id, provider, base_url, api_key, api_key_ref,
                    supports_vision, is_free_local, max_context, is_enabled, is_default,
                    is_builtin, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*pm, seed_now, seed_now),
            )

        # Idempotent seeding of 4 built-in extractors; upgrade pre-KU legacy builtin extractors (lacking knowledge_types/focus_variables) to v+1!
        for seed_ext in _build_builtin_extractor_seeds():
            cfg_json = json.dumps(seed_ext["config"], ensure_ascii=False)
            eid = seed_ext["id"]
            ex_row = conn.execute(
                "SELECT published_version, published_config_json, is_builtin FROM extractors WHERE id=?",
                (eid,),
            ).fetchone()
            if ex_row is None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO extractors (
                        id, kind, name, parent_id, inherit_mode, status, is_builtin,
                        published_version, published_config_json, draft_config_json,
                        draft_changes_count, updated_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'inherit', 'active', 1, 1, ?, NULL, 0, 'system', ?, ?)
                    """,
                    (eid, seed_ext["kind"], seed_ext["name"], seed_ext["parent_id"], cfg_json, seed_now, seed_now),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO extractor_versions (
                        id, extractor_id, version, config_json, note, changes_json, created_by, created_at
                    ) VALUES (?, ?, 1, ?, '内置初始规则导入', '["初始导入"]', 'system', ?)
                    """,
                    (f"{eid}-v1", eid, cfg_json, seed_now),
                )
            elif ex_row["is_builtin"]:
                try:
                    cur_cfg = json.loads(ex_row["published_config_json"] or "{}")
                except Exception:
                    cur_cfg = {}
                need_upgrade = ("focus_variables" not in cur_cfg) or (
                    seed_ext["parent_id"] is None and "knowledge_types" not in cur_cfg
                )
                if need_upgrade:
                    scfg = seed_ext["config"]
                    if "knowledge_types" in scfg and "knowledge_types" not in cur_cfg:
                        cur_cfg["knowledge_types"] = scfg["knowledge_types"]
                    if "focus_variables" in scfg and "focus_variables" not in cur_cfg:
                        cur_cfg["focus_variables"] = scfg["focus_variables"]
                    ver_d = cur_cfg.setdefault("verify", {})
                    ver_d["quote_grounding_required"] = True
                    ver_d["numeric_grounding_required"] = True
                    ver_d.setdefault("legacy_regex_rules", False)
                    new_ver = int(ex_row["published_version"] or 1) + 1
                    new_json = json.dumps(cur_cfg, ensure_ascii=False)
                    conn.execute(
                        "UPDATE extractors SET published_version=?, published_config_json=?, updated_by='system', updated_at=? WHERE id=?",
                        (new_ver, new_json, seed_now, eid),
                    )
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO extractor_versions (
                            id, extractor_id, version, config_json, note, changes_json, created_by, created_at
                        ) VALUES (?, ?, ?, ?, '升级为知识单元(KU)通用抽取架构：新增知识类型配置、全局变量关注清单与引句/数值硬校验', '["升级至知识单元(KU)架构"]', 'system', ?)
                        """,
                        (f"{eid}-v{new_ver}", eid, new_ver, new_json, seed_now),
                    )
        # Idempotent seeding of global variable dictionary & official mandatory clauses
        try:
            from variables import seed_variables
            seed_variables(conn)
        except Exception:
            pass
        try:
            from std_search import seed_mandatory_official
            seed_mandatory_official(conn)
        except Exception:
            pass
        try:
            from writing_harness import seed_review_cases
            seed_review_cases(conn)
        except Exception:
            pass
    conn.close()


def rows_to_dicts(rows):
    return [dict(r) for r in rows]
