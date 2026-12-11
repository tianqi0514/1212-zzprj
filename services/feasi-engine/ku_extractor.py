"""
LLM Knowledge Unit Extractor (Section 4, Section 8).

Features:
- Prompt templates stored as configurable strings (editable via Extractor Config UI) with standard variables:
  {{文档元信息}}, {{标题路径}}, {{块原文}}, {{变量候选}}, {{知识类型定义}}, {{行业}}
- Strictly programmatic JSON schema injection from `knowledge_schema.py`
- Temperature = 0, JSON parse retry once with explicit JSON reminder
- Compact-grid JSON output for `quota_table` (col_specs + rows -> deterministic expansion to Section 6.2 cells)
- Dual-pass verification for `quota_table` and numeric `constraint`
- Concurrent chunk extraction (max_workers <= 4 for shared vLLM)
- Strict token tracking & optional token budget guard
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from ai_refiner import call_deepseek_json
from knowledge_schema import (
    REPORT_UNIT_TYPES,
    STANDARD_UNIT_TYPES,
    UNIT_CONVERSION_GROUPS,
    build_normalization_rules_prompt,
    build_schema_prompt,
    make_ku_id,
    normalize_fullwidth,
    normalize_op,
    normalize_strength,
    normalize_unit,
    parse_and_validate_formula,
    parse_numeric_value,
)
from ku_verifier import detect_within_doc_conflicts, extract_numbers_from_text, verify_knowledge_unit
from variables import VariableResolver, format_variables_for_prompt, select_relevant_variables

HARD_RULES_BLOCK = (
    "硬性纪律（违反即判定失败）：\n"
    "1. 只依据给定原文，绝不凭记忆补充；若给定文本中确实不含该类知识，则 units 留空数组；\n"
    "2. 每个单元必须给出逐字引句（<=160字），必须是原文中连续不断开的子串；拆分同一句中的多个限值时，每条引句都必须原样摘录包含该限值的连续原句或分句，严禁跳过中间文字拼接；\n"
    "3. 数值、单位、条号、表号必须与原文完全一致；\n"
    "4. 一句话含多个独立限值或条件分支时，必须拆分为多个独立单元（例如不同类别/规模/部位/开关门方向的不同限值、上下限同时存在时分别输出），并在 cond 中写明各自的适用条件；\n"
    "5. 若给定内容仅为封面、扉页、目次、前言、起草人、版权页而无实质条文或数据表，则 units 留空数组。"
)

DEFAULT_KU_PROMPTS: Dict[str, str] = {
    "classify": (
        "你是工程建设标准知识分类器。判断文本块含哪些知识类型，及是否为模板噪音（前言、起草人、目次、版权页、无量化指标的纯原则条款）。\n"
        "类型定义：\n"
        "- constraint：含具体数值限值/指标/尺寸/比例/距离/罚款，或标有[强条]/必须/严禁的强制性条文；\n"
        "- process_rule：凡涉及行政审批、核准、备案、评估、变更、延期审查及明确办理时限或有效期限（如X个工作日/X年内未开工/届满前X日/最长延期X年）的条文；建筑设计条文中顺带提及“经规划部门批准”且无时限的不属于process_rule；\n"
        "- formula：明确数学计算公式；\n"
        "- definition：仅限术语章节中的明确名词定义；\n"
        "- supersession：明确声明废止或代替旧标准编号；\n"
        "- rationale：条文说明依据。\n"
        "注意：绝大多数正文块只含 1 种类型（通常是 constraint 或 process_rule），无确凿证据切勿多选。\n"
        "只输出单行压缩JSON（不要写reason）：{\"types\":[],\"is_boilerplate\":false}"
    ),
    "constraint": (
        "你是中国工程建设标准规范知识抽取专家。请依据{{文档元信息}}与{{标题路径}}，从{{块原文}}中抽取全部【带具体数值的量化约束】与【强制性条文】。\n"
        "注意：\n"
        "- 只抽取两类条目：① 含有具体数值限值/指标/尺寸/宽度/深度/高度/间距/比例/数量/距离/罚款的目标约束条款（非强条的 v 必须为具体数字，绝不可填 null）；② 标有 [强条] 或明确含「严禁」「不得设在…」「必须男女分区/防攀爬」等具体禁止/强制要求的强制性条文（无数字时 op 填 prohibit 或 require，v 填 null，str 填 mandatory）；\n"
        "- 【严禁抽取前置条件】绝不要把“当…时”“在…地区”“除…外”“若…时”中的触发/适用/豁免条件数字当成约束抽取！（例如「当坡度小于5%时」「在抗震设防烈度6度以上地区」「宽度≥0.22m且高度≤0.45m的可踏部位」「居住人数大于5000人时」「吊杆长度大于1.5m时」「除建筑面积不大于200m²、人数不超过50人外」「任一处距门不超过15m时」中的数字只应写入 cond 条件，绝不可单独抽为 constraint！）；\n"
        "- 严禁抽取无具体数值的一般描述句、组成说明句、指向表格的过渡句（如“指标应符合表X规定”），以及仅枚举分类档次的说明句（如“完全小学为6班、12班、18班、24班”不要拆成多条 op=\"=\" 的约束）；\n"
        "- 严禁对同一条文同一限值重复输出；同句中并列多个同类部位共用同一限值时（如“双侧隔间/至对面墙/至小便器净距不应小于1.1m”）合并为一条即可；同一条后款仅重申前款相同处罚幅度时不重复抽取；\n"
        "- 【比较符精确映射】原文仅写「应设X个」「宜设X条」「应按X计算」而未写「不少于/至少/不小于」时，op 必须填 \"=\"，切勿自行改为 \">=\"；写「X~Y」「X以上Y以下」「X‰以上Y‰以下」必须合并为单条 op=\"range\", v=X, vm=Y，切勿拆成两条；\n"
        "- 一条条文若有不同类别/规模/开门方向的不同数值，务必逐一拆分，在 cond 写明区分条件；title 简明（<=16字），q 仅摘录包含该限值的最短连续原句；\n"
        "- cl 仅填原文中实际出现的条号（如 \"4.3.2\" 或 \"第八条\"），原块未出现条号时填 \"\"，切勿填尺寸数字或借用后文条号；\n"
        "- 只有当候选变量与该指标含义完全一致时才选用候选变量；否则按原意用简洁英文 snake_case 提议新变量，切勿张冠李戴。\n"
        "{{知识类型定义}}"
    ),
    "quota_table": (
        "你是工程建设标准定额表结构化抽取专家。依据{{文档元信息}}与{{标题路径}}，将{{块原文}}中的定额/指标表抽取为紧凑网格JSON。\n"
        "严格要求：\n"
        "- 保留全表全部数值格，严禁压缩为文字、遗漏行列或编造表头中不存在的数字；\n"
        "- 准确区分两种表格结构：\n"
        "  ① 横向规模列矩阵表（各列代表不同规模档次/类别）：每行 row_dims 放左侧分类维度，col_specs 为每个数值列写出该列的 dims（必须逐字取自表头）和 measure；\n"
        "  ② 纵向列表多指标表（左侧两列为分类与规模维度，右侧各列是不同指标如总面积、生均面积）：每行 row_dims 必须包含该行全部维度（如类别+规模），而 col_specs 中每列 dims 必须填 {}、只填对应的 measure！切勿把某一行的规模写进 col_specs.dims！\n"
        "- 中国标准表格左侧合并单元格标签常垂直居中（出现在多行中间而非首行），请按语义将上下相邻属于同一组的行都在 row_dims 中补全该标签；\n"
        "- 空值/—/不单设在 values 中填 null；\n"
        "- 严格输出单行压缩 JSON（无换行缩进，字段名固定，全部值必须来自原文）：\n"
        "{\"tables\":[{\"table_id\":\"表A-1\",\"title\":\"某指标表\",\"clause_no\":\"\",\"page\":1,\"quote\":\"表A-1 某指标表\",\"dims\":[{\"key\":\"category\",\"label\":\"类别\"},{\"key\":\"tier\",\"label\":\"档次\"}],\"measures\":[{\"key\":\"area_m2\",\"label\":\"面积\",\"unit\":\"m²\"}],\"col_specs\":[{\"dims\":{\"tier\":\"甲类\"},\"measure\":\"area_m2\"}],\"rows\":[{\"row_dims\":{\"category\":\"一类\"},\"values\":[100]}],\"notes\":[],\"interpolation\":\"step\"}]}"
    ),
    "process_rule": (
        "你是工程投资审批与核准备案政策抽取专家。请依据{{文档元信息}}与{{标题路径}}，从{{块原文}}中抽取全部含明确办理时限或有效期限的程序步骤与延期规定。\n"
        "注意：\n"
        "- 同一条含多个不同时限/有效期时，必须逐一拆分为独立条目！例如“自决定之日起2年内未开工建设、2年期限届满前30个工作日申请延期、受理后20个工作日内决定、最长延期1年”必须拆成 4 条独立的 process_rule（其中“2年开工有效期”必须单列一条 deadline_value=2, deadline_unit=\"年\"，切勿仅塞进下一条的 trigger 而漏抽！）；\n"
        "- 罚款比例/金额属于 constraint，不要放入 process_rule；无时限的一般性程序描述不要冗长拆条。\n"
        "{{知识类型定义}}"
    ),
    "formula": (
        "你是工程咨询推演公式抽取专家。请依据{{文档元信息}}与{{标题路径}}，从{{块原文}}中抽取明确的项目推演/测算公式。\n"
        "严格要求：\n"
        "- 只抽取含至少 1 个自变量输入（inputs 非空）的通用计算关系式（如 service_population = households * persons_per_household、above_gfa_m2 = land_area_m2 * far、civil_defense_area_m2 = above_gfa_m2 * civil_defense_ratio / 100、equipment_room_area_m2 = standard_gfa_m2 * equipment_room_ratio / 100、gfa_m2 = usable_area_m2 / usable_area_ratio 等）；\n"
        "- 严禁将单一分项子用房面积（如汽车库、自行车库、食堂、警卫用房、学生宿舍、教工宿舍）的 output_var 泛化映射为总建筑面积 gfa_m2 或 living_service_area_m2，必须使用对应的具体子用房变量（如 garage_gfa_m2、bike_parking_gfa_m2、canteen_gfa_m2、guard_room_gfa_m2、student_dorm_area_m2、staff_dorm_area_m2）；\n"
        "- 严禁抽取无自变量的常量赋值（如 seismic_intensity = 8、6 + 15 + 2、septic_tank_volume_m3 = 100），严禁自引用循环，严禁把明细表中单间面积×间数抽成公式；\n"
        "- expr 必须使用纯 ASCII 合法英文变量名与四则运算（+ - * / ** 及 ceil/floor/round/min/max），严禁在 expr 中混入中文单位或上标字符 ²/㎡，output_var 与 inputs[].var 必须优先选用{{变量候选}}中的标准变量 ID，且与 expr 中变量名严格一致；\n"
        "- 表格行引句 q 必须逐字复制原文（含竖线 |）。\n"
        "{{知识类型定义}}"
    ),
    "rationale": (
        "你是工程建设标准条文说明抽取专家。请依据{{文档元信息}}与{{标题路径}}，从{{块原文}}中抽取有工程论证价值的条文制定依据与理由（供报告写作引用）。\n"
        "{{知识类型定义}}"
    ),
    "supersession": (
        "你是标准效力与替代关系抽取专家。从{{块原文}}中抽取本标准明确声明废止或替代的旧标准文号/名称。若原文未提及废止或替代任何旧标准，必须返回 {\"units\":[]}。\n"
        "{{知识类型定义}}"
    ),
    "definition": (
        "你是工程标准术语抽取专家。从{{块原文}}中抽取正式术语定义。\n"
        "{{知识类型定义}}"
    ),
    "project_fact": (
        "你是政府投资项目可研报告指标与事实抽取专家。请针对{{行业}}可研报告{{文档元信息}}（章节：{{标题路径}}），从{{块原文}}中抽取项目级核心数值指标。\n"
        "严格要求：\n"
        "- 【严守字典与单位】只抽取【数值型】且严格属于{{变量候选}}字典中的核心变量，且原文单位必须与该变量单位一致（例如「间/教室数」绝不是 class_count 班数，「座/千人」绝不是 seat_demand 学位数，「m²/间」绝不是 m²/座）；严禁抽取文本字段或编造字典外变量；\n"
        "- 【只抽本项目】严禁把周边其他已有学校/竞品项目/相邻地块的规模（如周边某某学校6班、某某分校26班）抽成项目事实；仅抽取本项目自身指标、区域总量汇总（如“仅有初中学位9个班”）及本项目直接引用的规范标准值（如服务半径500m/1000m、学龄人口占比4.2%）；\n"
        "- 【明细清单只抽合计、单体不冒充全项目】对于逐个小区表、逐个教室表、分项用水定额表（如食堂/图书馆/办公分项定额）、单个单体楼明细表（如仅教学楼地上、仅活动空间），严禁逐行抽取分项，只抽取代表全项目汇总的「合计/总计」行；\n"
        "- 【新建 vs 改扩建 & 双列面积表】新建项目（无保留建筑）的总建面与地上建面统一用 gfa_m2 / above_gfa_m2，不要重复抽成 new_gfa_m2 / new_above_gfa_m2；同表同时含「使用面积」和「建筑面积」两列时，功能用房面积变量（如 office_room_area_m2、living_service_area_m2）优先取折算后的建筑面积列，不要将两列重复抽给同一变量；\n"
        "- 【表格行逐字引句】从表格抽取时，引句 q 必须逐字复制该整行原文（保留竖线 | 及原有列顺序，例如 \"基底占地面积 | m2 | 7200\"），切勿改写或省略单位列；\n"
        "- role 区分 input（输入/现状/规划条件）、standard（引用标准值）、derived（计算推演结果）；占位符 XXXX 或空值不抽取。\n"
        "{{知识类型定义}}"
    ),
    "section_pattern": (
        "你是可研报告写作骨架提纯专家。请针对{{行业}}报告章节{{标题路径}}，从{{块原文}}提炼该章节的通用写作骨架（section_pattern）：\n"
        "- moves：3~12 个有序论述步骤；\n"
        "- slots：该章节需要填入的关键变量槽位（绑定{{变量候选}}中的 var）；\n"
        "- tables：该章节包含的主要表格名称（去除表号如表5-4，只保留通用表名）；\n"
        "- citations：该章节引用的标准编号列表；\n"
        "- reusable_sentences：1~3 句完全去实体化（不含具体项目名/地名/数字）的通用可复用表达。\n"
        "{{知识类型定义}}"
    ),
    "citation_usage": (
        "你是可研报告规范引用分析专家。请从{{块原文}}中抽取该章节引用的全部国家/行业/地方标准规范编号、条号及引用主张（claim）。\n"
        "{{知识类型定义}}"
    ),
}


def render_ku_prompt(
    template: str,
    doc_meta: Dict[str, Any],
    heading_path: Sequence[str],
    chunk_text: str,
    vars_text: str,
    schema_text: str,
    industry: str = "",
) -> str:
    meta_str = f"名称：{doc_meta.get('name', '')} | 编号：{doc_meta.get('code', '')} | 行业：{industry or doc_meta.get('industry', '通用')} | 地域：{doc_meta.get('region', '全国')}"
    hp_str = " / ".join(str(x) for x in heading_path if x) or "正文"
    out = template
    out = out.replace("{{文档元信息}}", meta_str)
    out = out.replace("{{标题路径}}", hp_str)
    out = out.replace("{{块原文}}", chunk_text)
    out = out.replace("{{变量候选}}", vars_text)
    out = out.replace("{{知识类型定义}}", schema_text)
    out = out.replace("{{行业}}", industry or str(doc_meta.get("industry") or "通用"))
    return out


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, float):
        return int(val)
    m = re.search(r"\d+", str(val or ""))
    return int(m.group(0)) if m else int(default)


def _prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _call_json_with_retry(
    sys_prompt: str,
    usr_prompt: str,
    model_cfg: Optional[Dict[str, Any]],
    max_tokens: int,
    token_counter: Optional[Dict[str, int]],
    llm_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    caller = llm_fn or call_deepseek_json
    try:
        res = caller(
            sys_prompt,
            usr_prompt,
            max_tokens=max_tokens,
            timeout=timeout,
            retries=1,
            model_cfg=model_cfg,
            token_counter=token_counter,
            temperature=0.0,
        )
        if isinstance(res, dict):
            return res
    except Exception:
        # Retry once with explicit strict JSON reminder (Section 8)
        try:
            res2 = caller(
                sys_prompt + "\n重要提醒：请只输出紧凑合法的单行 JSON 对象，不要换行缩进，不要有多余说明文字。",
                usr_prompt,
                max_tokens=max_tokens,
                timeout=timeout,
                retries=1,
                model_cfg=model_cfg,
                token_counter=token_counter,
                temperature=0.0,
            )
            if isinstance(res2, dict):
                return res2
        except Exception:
            return {}
    return {}


def expand_compact_quota_table(
    raw_tbl: Dict[str, Any],
    doc_id: str,
    chunk: Dict[str, Any],
    extractor_id: str,
    extractor_version: int,
    model_id: str,
    p_hash: str,
) -> Optional[Dict[str, Any]]:
    """Expand compact grid JSON (`col_specs` + `rows`) into exact Section 6.2 `quota_table` KU."""
    if not isinstance(raw_tbl, dict):
        return None
    tid = str(raw_tbl.get("table_id") or (chunk.get("table") or {}).get("table_id") or "").strip()
    title = str(raw_tbl.get("title") or (chunk.get("table") or {}).get("caption") or tid or "指标表").strip()
    dims = raw_tbl.get("dims") or []
    measures = raw_tbl.get("measures") or []

    # Support BOTH already-expanded `cells` AND compact `col_specs` + `rows`
    cells: List[Dict[str, Any]] = []
    if isinstance(raw_tbl.get("rows"), list) and isinstance(raw_tbl.get("col_specs"), list) and raw_tbl["rows"] and raw_tbl["col_specs"]:
        col_specs = raw_tbl["col_specs"]
        # Detect keys that already vary across row_dims so a leaked constant in col_specs.dims cannot clobber them
        row_varying_keys: Set[str] = set()
        key_row_vals: Dict[str, Set[str]] = {}
        for r in raw_tbl["rows"]:
            if isinstance(r, dict) and isinstance(r.get("row_dims"), dict):
                for rk, rv in r["row_dims"].items():
                    if rv is not None and str(rv).strip():
                        key_row_vals.setdefault(rk, set()).add(str(rv).strip())
        for rk, rvs in key_row_vals.items():
            if len(rvs) >= 2:
                row_varying_keys.add(rk)
        for r in raw_tbl["rows"]:
            if not isinstance(r, dict):
                continue
            rdims = r.get("row_dims") if isinstance(r.get("row_dims"), dict) else {}
            vals = r.get("values") if isinstance(r.get("values"), list) else []
            for c_idx, val in enumerate(vals):
                if c_idx >= len(col_specs):
                    break
                if val is None or str(val).strip() in ("", "-", "—", "不单设", "无", "null", "None"):
                    continue
                pnum = parse_numeric_value(val)
                if pnum is None:
                    continue
                cspec = col_specs[c_idx] if isinstance(col_specs[c_idx], dict) else {}
                cdims = dict(rdims)
                if isinstance(cspec.get("dims"), dict):
                    for ck, cv in cspec["dims"].items():
                        if ck in row_varying_keys and ck in cdims and str(cdims[ck]).strip():
                            continue
                        cdims[ck] = cv
                mkey = str(cspec.get("measure") or (measures[0]["key"] if measures and isinstance(measures[0], dict) else "value"))
                cells.append({"dims": cdims, "measure": mkey, "value": pnum})
    elif isinstance(raw_tbl.get("cells"), list):
        for c in raw_tbl["cells"]:
            if not isinstance(c, dict):
                continue
            pnum = parse_numeric_value(c.get("value"))
            if pnum is None:
                continue
            cells.append({
                "dims": c.get("dims") if isinstance(c.get("dims"), dict) else {},
                "measure": str(c.get("measure") or "value"),
                "value": pnum,
            })

    if not cells:
        return None

    # Ensure dims & measures populated
    if not dims:
        dim_keys = list(dict.fromkeys(k for c in cells for k in (c.get("dims") or {}).keys()))
        dims = [{"key": dk, "label": dk} for dk in dim_keys]
    if not measures:
        m_keys = list(dict.fromkeys(str(c.get("measure") or "value") for c in cells))
        measures = [{"key": mk, "label": mk, "unit": ""} for mk in m_keys]
    for m in measures:
        if isinstance(m, dict):
            m["unit"] = normalize_unit(str(m.get("unit") or ""))

    page = _safe_int(raw_tbl.get("page"), _safe_int(chunk.get("page"), 0))
    clause_no = str(raw_tbl.get("clause_no") or (chunk.get("clause_nos") or [""])[0] or "").strip()
    quote = str(raw_tbl.get("quote") or (chunk.get("table") or {}).get("caption") or title).strip()[:190]
    anchor = (chunk.get("block_ids") or [""])[0]
    var_ids = [str(m.get("key") or "") for m in measures if isinstance(m, dict) and m.get("key")]

    return {
        "id": make_ku_id(chunk.get("doc_kind") or "standard", doc_id, "quota_table", f"{tid}|{title}|{page}"),
        "unit_type": "quota_table",
        "doc_kind": chunk.get("doc_kind") or "standard",
        "doc_id": doc_id,
        "title": title[:80],
        "variables": list(dict.fromkeys(var_ids)),
        "condition": raw_tbl.get("condition") if isinstance(raw_tbl.get("condition"), dict) else {},
        "payload": {
            "table_id": tid,
            "dims": dims,
            "measures": measures,
            "cells": cells,
            "interpolation": str(raw_tbl.get("interpolation") or "step"),
            "notes": [str(x).strip() for x in (raw_tbl.get("notes") or []) if str(x or "").strip()],
        },
        "evidence": [
            {
                "anchor": anchor,
                "page": page,
                "clause_no": clause_no,
                "table_id": tid,
                "quote": quote,
            }
        ],
        "confidence": float(raw_tbl.get("confidence") or 0.92),
        "extractor_id": extractor_id,
        "extractor_version": extractor_version,
        "model_id": model_id,
        "prompt_hash": p_hash,
    }


def _check_table_dual_pass(
    ku: Dict[str, Any],
    source_table_markdown: str,
) -> Optional[str]:
    """
    Programmatic Pass-1 vs Pass-2 cross-check for quota_table:
    Compare numeric multiset extracted into `cells` against numbers present in the parsed Markdown/layout table body.
    Returns warning string if significant mismatch detected, else None.
    """
    pl = ku.get("payload") or {}
    cells = pl.get("cells") or []
    if not cells or not source_table_markdown:
        return None
    src_nums = extract_numbers_from_text(source_table_markdown)
    miss = 0
    for c in cells:
        v = parse_numeric_value(c.get("value"))
        if v is not None and not any(abs(v - sn) <= max(1e-4, abs(sn) * 0.01) for sn in src_nums):
            miss += 1
    if miss > 0:
        return f"定额表双路数字比对发现 {miss} 格未在原表网格中匹配"
    return None


def _run_numeric_constraint_dual_pass(
    constraints: List[Dict[str, Any]],
    chunk_text: str,
    model_cfg: Optional[Dict[str, Any]],
    token_counter: Optional[Dict[str, int]],
    llm_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """
    Second-pass cross-check for numeric constraints with alternative phrasing (Section 8).
    Asks the model to return ONLY mismatches (6 tokens when all agree -> 10x faster!).
    """
    num_cs = [u for u in constraints if u.get("unit_type") == "constraint" and (u.get("payload") or {}).get("value") is not None]
    if not num_cs:
        return {}
    sys_p = (
        "你是工程规范数值审核员。逐条核对待审列表的【数值、比较符、单位、条号】是否与原文完全一致。\n"
        "注意归一化规则（以下均为正确映射，切勿判错）：\n"
        "- 原文“不应小于/不小于/不低于/不宜小于/不宜低于/不少于/至少”归一为 op=\">=\"（强弱已单独记录在 strength）；\n"
        "- 原文“不应大于/不大于/不超过/不宜大于/不宜超过/最多”归一为 op=\"<=\"；\n"
        "- 单位 ㎡/m2/平方米 归一为 m²，公顷 归一为 ha。\n"
        "仅输出真正存在数值、方向相反、单位或条号错误的条目（全部正确则输出 {\"mismatches\":[]}）。单行压缩JSON：{\"mismatches\":[{\"idx\":0,\"note\":\"错误原因\"}]}"
    )
    items_brief = [
        {
            "idx": i,
            "t": u.get("title"),
            "op": (u.get("payload") or {}).get("op"),
            "v": (u.get("payload") or {}).get("value"),
            "vm": (u.get("payload") or {}).get("value_max"),
            "u": (u.get("payload") or {}).get("unit"),
            "cl": ((u.get("evidence") or [{}])[0]).get("clause_no"),
        }
        for i, u in enumerate(num_cs)
    ]
    usr_p = f"原文：\n{chunk_text[:2800]}\n\n待核对：\n{json.dumps(items_brief, ensure_ascii=False, separators=(',', ':'))}"
    res = _call_json_with_retry(sys_p, usr_p, model_cfg, max_tokens=512, token_counter=token_counter, llm_fn=llm_fn, timeout=60)
    mismatches: Dict[str, str] = {}
    for chk in res.get("mismatches") or res.get("checks") or []:
        if not isinstance(chk, dict):
            continue
        idx = chk.get("idx")
        if isinstance(idx, int) and 0 <= idx < len(num_cs):
            if "ok" in chk and chk.get("ok") is not False:
                continue
            note = str(chk.get("note") or "二次比对发现数值或比较符差异").strip()
            mismatches[str(num_cs[idx]["id"])] = f"二次抽检提示：{note}"
    return mismatches


def _is_uniform_multi_row_table(tbl: Optional[Dict[str, Any]]) -> bool:
    """True when parsed table has uniform row width suitable for deterministic column-schema mapping."""
    if not isinstance(tbl, dict):
        return False
    rows = tbl.get("rows") or []
    if len(rows) < 1:
        return False
    widths = [len(r) for r in rows if isinstance(r, list) and len(r) >= 4]
    if not widths:
        return False
    freq: Dict[int, int] = {}
    for w in widths:
        freq[w] = freq.get(w, 0) + 1
    mode_w, mode_cnt = max(freq.items(), key=lambda kv: kv[1])
    if len(rows) >= 4:
        return mode_w >= 4 and (mode_cnt / len(rows)) >= 0.85
    # 1-3 row wide tables (e.g. 4-11 columns) benefit strongly from deterministic schema-mapping when 100% uniform
    return mode_w >= 4 and mode_cnt == len(rows)


def _col_specs_have_duplicates(col_specs: List[Any]) -> bool:
    seen: Set[str] = set()
    for cs in col_specs:
        if not isinstance(cs, dict):
            continue
        sig = json.dumps({"d": cs.get("dims") or {}, "m": str(cs.get("measure") or "")}, sort_keys=True, ensure_ascii=False)
        if sig in seen:
            return True
        seen.add(sig)
    return False


def _col_specs_header_mismatch(col_specs: List[Any], header_rows: List[List[str]]) -> List[str]:
    """Check whether numeric dim values in col_specs actually exist in header_rows (prevents few-shot hallucination)."""
    hdr_blob = " ".join(" ".join(str(c) for c in r) for r in (header_rows or []))
    hdr_nums = {float(m) for m in re.findall(r"\d+(?:\.\d+)?", normalize_fullwidth(hdr_blob))}
    if not hdr_nums:
        return []
    bad: List[str] = []
    for cs in col_specs:
        if not isinstance(cs, dict) or not isinstance(cs.get("dims"), dict):
            continue
        for dk, dv in cs["dims"].items():
            if isinstance(dv, (int, float)) and not isinstance(dv, bool):
                if float(dv) not in hdr_nums:
                    bad.append(f"{dk}={dv}")
            elif isinstance(dv, str) and re.fullmatch(r"\d+(?:\.\d+)?(?:班|床|人)?", dv.strip()):
                num_s = re.match(r"\d+(?:\.\d+)?", dv.strip()).group(0)
                if float(num_s) not in hdr_nums:
                    bad.append(f"{dk}={dv}")
    return bad


def _col_specs_summary_row_mismatch(col_specs: List[Any], d_rows: List[List[str]]) -> Tuple[List[int], List[int]]:
    """
    Generic structural check for tables with a '合计/总计' summary row:
    If the summary row has >=2 numeric cells (the real subtotal/target columns) and >=2 '-' cells
    (auxiliary columns like room count or per-room area), return (wrong_cols, expected_summary_cols).
    """
    sum_row: Optional[List[str]] = None
    for r in reversed(d_rows or []):
        if isinstance(r, list) and r and any(k in str(r[0]) for k in ("合计", "总计")):
            sum_row = r
            break
    if not sum_row or len(sum_row) < 4:
        return [], []
    num_cols = [i for i in range(1, len(sum_row)) if parse_numeric_value(sum_row[i]) is not None]
    dash_cols = [i for i in range(1, len(sum_row)) if str(sum_row[i]).strip() in ("-", "—", "")]
    if len(num_cols) < 2 or len(dash_cols) < 2:
        return [], []
    wrong = []
    for cs in col_specs:
        if not isinstance(cs, dict):
            continue
        ci = cs.get("col")
        if isinstance(ci, int) and ci in dash_cols:
            wrong.append(ci)
    return wrong, num_cols


def _expand_schema_mapped_table(
    mapping: Dict[str, Any],
    tbl: Dict[str, Any],
    doc_id: str,
    chunk: Dict[str, Any],
    extractor_id: str,
    extractor_version: int,
    model_id: str,
    p_hash: str,
) -> Optional[Dict[str, Any]]:
    """Deterministically read EVERY cell from parsed table rows using LLM-inferred column schema mapping."""
    if not isinstance(mapping, dict):
        return None
    col_specs = mapping.get("col_specs") or []
    row_dim_cols = mapping.get("row_dim_cols") or [{"col": 0, "dim_key": "room_name", "ffill": False}]
    if not isinstance(col_specs, list) or not col_specs:
        return None

    rows = tbl.get("rows") or []
    measures = mapping.get("measures") or []
    dims = mapping.get("dims") or []
    skip_pats = [str(x).strip() for x in (mapping.get("skip_row_contains") or []) if str(x or "").strip()]

    ffill_vals: Dict[int, str] = {}
    cells: List[Dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, list) or not r:
            continue
        r_joined = " ".join(str(x or "") for x in r)
        if any(sp in r_joined for sp in skip_pats):
            continue
        # Extract row dimension values
        rdims: Dict[str, Any] = {}
        for rdc in row_dim_cols:
            if not isinstance(rdc, dict):
                continue
            ci = int(rdc.get("col", 0))
            dkey = str(rdc.get("dim_key") or "item").strip()
            raw_v = str(r[ci]).strip() if 0 <= ci < len(r) else ""
            if raw_v and raw_v not in ("—", "-"):
                if rdc.get("ffill"):
                    ffill_vals[ci] = raw_v
                rdims[dkey] = raw_v
            elif rdc.get("ffill") and ci in ffill_vals:
                rdims[dkey] = ffill_vals[ci]
        if not rdims:
            continue
        # Read each target numeric column by exact index
        for cs in col_specs:
            if not isinstance(cs, dict):
                continue
            ci = cs.get("col")
            if not isinstance(ci, int) or ci < 0 or ci >= len(r):
                continue
            raw_val = r[ci]
            if raw_val is None or str(raw_val).strip() in ("", "-", "—", "不单设", "无", "null", "None"):
                continue
            pnum = parse_numeric_value(raw_val)
            if pnum is None:
                continue
            cdims = dict(rdims)
            if isinstance(cs.get("dims"), dict):
                cdims.update(cs["dims"])
            mkey = str(cs.get("measure") or (measures[0]["key"] if measures and isinstance(measures[0], dict) else "value"))
            cells.append({"dims": cdims, "measure": mkey, "value": pnum})

    if not cells:
        return None

    return expand_compact_quota_table(
        {
            "table_id": mapping.get("table_id") or tbl.get("table_id") or "",
            "title": mapping.get("title") or tbl.get("caption") or "",
            "clause_no": mapping.get("clause_no") or "",
            "page": mapping.get("page") or chunk.get("page") or 0,
            "quote": mapping.get("quote") or tbl.get("caption") or "",
            "condition": mapping.get("condition") or {},
            "dims": dims,
            "measures": measures,
            "cells": cells,
            "notes": tbl.get("notes") or mapping.get("notes") or [],
            "interpolation": mapping.get("interpolation") or "step",
        },
        doc_id=doc_id,
        chunk=chunk,
        extractor_id=extractor_id,
        extractor_version=extractor_version,
        model_id=model_id,
        p_hash=p_hash,
    )


def _extract_standard_chunk(
    chunk: Dict[str, Any],
    doc_id: str,
    doc_meta: Dict[str, Any],
    conn_vars: List[Dict[str, Any]],
    enabled_types: Set[str],
    prompt_overrides: Dict[str, str],
    model_cfg: Optional[Dict[str, Any]],
    extractor_id: str,
    extractor_version: int,
    token_counter: Optional[Dict[str, int]],
    dual_pass: bool = True,
    llm_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Classify and extract all knowledge units from one standard chunk. Returns (units, dual_pass_flags)."""
    ckind = chunk.get("chunk_kind") or "prose"
    hp = chunk.get("heading_path") or []
    txt = chunk.get("text") or ""
    industry = str(doc_meta.get("industry") or "通用")
    model_id = str((model_cfg or {}).get("model_id") or "mock")
    vars_str = format_variables_for_prompt(conn_vars[:30])

    units: List[Dict[str, Any]] = []
    dual_flags: Dict[str, str] = {}

    # Case 1: Table chunk -> Schema-Mapping + Deterministic Cell Reader for uniform multi-row tables,
    # OR compact-grid JSON for small / complex merged-rowspan tables
    if ckind == "table":
        if "quota_table" not in enabled_types:
            return [], {}
        vars_str_tbl = format_variables_for_prompt(conn_vars[:10])
        tbl_obj = chunk.get("table") if isinstance(chunk.get("table"), dict) else None
        if _is_uniform_multi_row_table(tbl_obj):
            h_rows = tbl_obj.get("header_rows") or []
            d_rows = tbl_obj.get("rows") or []
            mode_w = max((len(r) for r in d_rows if isinstance(r, list)), default=0)
            sample_rows = d_rows[:5] + (d_rows[-2:] if len(d_rows) > 7 else [])
            indexed_preview = []
            for r in h_rows:
                # Header rows often have merged multi-column spans, so omit [Ci] indices on HDR to avoid column-index confusion
                indexed_preview.append("HDR: " + " | ".join(str(c) for c in r))
            for idx_r, r in enumerate(sample_rows):
                indexed_preview.append(f"ROW{idx_r}: " + " | ".join(f"[C{i}]{c}" for i, c in enumerate(r)))
            notes_txt = "\n".join(tbl_obj.get("notes") or [])
            sys_sm = (
                "你是工程建设标准定额表列结构映射专家。程序已精确解析数据行并在 ROW 中标注真实列索引 [C0],[C1],...（HDR因合并表头列数可能少于数据行，请以 ROW 的 [Ci] 索引为准）。\n"
                "请你只输出【列映射 schema】，不要输出数据行，程序会按你的列索引精确读取全表每一格！\n"
                "严格要求：\n"
                "1. row_dim_cols 指定作为行维度的列索引（如 [{\"col\":0,\"dim_key\":\"item\",\"ffill\":false}]，若左列合并跨行则设 ffill:true）；\n"
                "2. col_specs 为每个需要抽取的【指标数值列】指定 col 索引（0-based，对照 ROW 中的 [Ci]）、该列完整的 dims 和 measure；\n"
                "3. 【严禁编造表头值】col_specs 中每个维度取值（如班数、床数、规模、档次）必须逐字取自上方 HDR 表头，绝不可抄袭或编造表头中不存在的数字！\n"
                "4. 【防重铁律】col_specs 中任意两列的 (dims, measure) 组合必须互不相同！当表头存在多个分组/档次（如规划指标/基本指标/全寄宿制或不同类别）时，必须在 dims 和每条 col_specs.dims 中补充区分维度（如 tier），确保全部数值列均被映射且零重复；\n"
                "5. 若每个规模分组下同时包含「间数 / 每间使用面积 / 使用面积小计」三列，col_specs 只需映射「使用面积小计」列（measure 填 usable_area_m2），不要把间数和每间面积混入小计；【列索引校验诀窍】若最后一行「合计/总计」在某列显示数字而在相邻列显示「-」，则有数字的那一列才是你应映射的小计列！\n"
                "6. 不要跳过「合计」行（它是重要汇总指标）；只在 skip_row_contains 填纯重复表头关键字；\n"
                "7. quote 必须逐字摘自表名。\n"
                "严格输出【单行压缩 JSON】（不要换行缩进，全部维度名与取值必须来自上方 HDR 表头，绝不可照抄示例值）：\n"
                "{\"table_id\":\"表A-1\",\"title\":\"某指标表\",\"clause_no\":\"\",\"page\":1,\"quote\":\"表A-1 某指标表\","
                "\"condition\":{\"stage\":[],\"text\":\"\"},"
                "\"dims\":[{\"key\":\"item\",\"label\":\"用房/项目名称\"},{\"key\":\"tier\",\"label\":\"档次\"}],"
                "\"measures\":[{\"key\":\"usable_area_m2\",\"label\":\"使用面积\",\"unit\":\"m²\"}],"
                "\"row_dim_cols\":[{\"col\":0,\"dim_key\":\"item\",\"ffill\":false}],"
                "\"col_specs\":[{\"col\":1,\"dims\":{\"tier\":\"甲类\"},\"measure\":\"usable_area_m2\"}],"
                "\"skip_row_contains\":[],\"interpolation\":\"step\"}"
            )
            usr_sm = (
                f"文档：{doc_meta.get('name', '')} ({doc_meta.get('code', '')})\n"
                f"章节：{' / '.join(hp) or '正文'} | 页码：{chunk.get('page', 0)}\n"
                f"表名：{tbl_obj.get('caption') or tbl_obj.get('table_id') or ''}\n"
                f"数据行规格：共 {len(d_rows)} 行，每行 {mode_w} 列（列索引 [C0]~[C{max(mode_w - 1, 0)}]）\n"
                f"前文导引：{chunk.get('intro_text') or chunk.get('prev_summary', '')}\n"
                f"候选变量：\n{vars_str_tbl}\n\n"
                f"表头与带真实列索引的示例数据行：\n"
                + "\n".join(indexed_preview)
                + (f"\n表注：\n{notes_txt}" if notes_txt else "")
            )
            p_hash_sm = _prompt_hash(sys_sm)
            res_sm = _call_json_with_retry(sys_sm, usr_sm, model_cfg, max_tokens=1024, token_counter=token_counter, llm_fn=llm_fn, timeout=90)
            if isinstance(res_sm.get("tables"), list) and res_sm["tables"] and isinstance(res_sm["tables"][0], dict):
                res_sm = res_sm["tables"][0]
            cs_list = res_sm.get("col_specs") if isinstance(res_sm.get("col_specs"), list) else []
            has_dup = _col_specs_have_duplicates(cs_list)
            hdr_bad = _col_specs_header_mismatch(cs_list, h_rows)
            sum_wrong, sum_expected = _col_specs_summary_row_mismatch(cs_list, d_rows)
            if cs_list and (has_dup or hdr_bad or sum_wrong):
                err_msgs = []
                if has_dup:
                    err_msgs.append("存在重复的 (dims, measure) 组合，请为各列组补全表头区分维度（如 tier/group）")
                if hdr_bad:
                    hdr_nums_str = sorted({m for r in h_rows for m in re.findall(r"\d+(?:\.\d+)?", normalize_fullwidth(" ".join(str(c) for c in r)))})
                    err_msgs.append(f"dims 中出现表头不存在的数字 {hdr_bad}（表头 HDR 中实际数字为 {hdr_nums_str}），请严格改用 HDR 表头中的真实数字")
                if sum_wrong:
                    err_msgs.append(f"你映射了合计行为 '-' 的辅助列 {sum_wrong}，而合计行有数值的目标汇总列索引是 {sum_expected}，请将 col 修正为 {sum_expected}")
                fix_usr = (
                    usr_sm
                    + "\n\n【校验错误】你上次输出的 col_specs 存在问题：" + "；".join(err_msgs) + "。\n"
                    + "上次输出：" + json.dumps(cs_list, ensure_ascii=False, separators=(",", ":"))
                    + "\n请修正后重新输出单行压缩JSON！"
                )
                res_sm2 = _call_json_with_retry(sys_sm, fix_usr, model_cfg, max_tokens=1024, token_counter=token_counter, llm_fn=llm_fn, timeout=90)
                if isinstance(res_sm2.get("tables"), list) and res_sm2["tables"] and isinstance(res_sm2["tables"][0], dict):
                    res_sm2 = res_sm2["tables"][0]
                cs2 = res_sm2.get("col_specs") if isinstance(res_sm2.get("col_specs"), list) else []
                w2, _ = _col_specs_summary_row_mismatch(cs2, d_rows)
                if cs2 and not _col_specs_have_duplicates(cs2) and not _col_specs_header_mismatch(cs2, h_rows) and not w2:
                    res_sm = res_sm2
                elif cs2 and (len(_col_specs_header_mismatch(cs2, h_rows)) + len(w2)) < (len(hdr_bad) + len(sum_wrong)):
                    res_sm = res_sm2
            ku_sm = _expand_schema_mapped_table(res_sm, tbl_obj, doc_id, chunk, extractor_id, extractor_version, model_id, p_hash_sm)
            if ku_sm and len((ku_sm.get("payload") or {}).get("cells") or []) >= max(len(d_rows) - 2, 1):
                if dual_pass:
                    flag = _check_table_dual_pass(ku_sm, txt)
                    if flag:
                        dual_flags[ku_sm["id"]] = flag
                return [ku_sm], dual_flags

        tpl = prompt_overrides.get("quota_table") or DEFAULT_KU_PROMPTS["quota_table"]
        sys_p = (
            render_ku_prompt(tpl, doc_meta, hp, "", vars_str_tbl, "", industry)
            + "\n\n"
            + build_normalization_rules_prompt()
            + "\n\n"
            + HARD_RULES_BLOCK
        )
        usr_p = (
            f"文档元信息：{doc_meta.get('name', '')} ({doc_meta.get('code', '')})\n"
            f"章节路径：{' / '.join(hp) or '正文'}\n"
            f"所在页码：第 {chunk.get('page', 0)} 页\n"
            f"前块摘要：{chunk.get('prev_summary', '')}\n"
            f"候选变量：\n{vars_str_tbl}\n\n"
            f"待结构化表格原文：\n{txt}"
        )
        p_hash = _prompt_hash(sys_p)
        res = _call_json_with_retry(sys_p, usr_p, model_cfg, max_tokens=2048, token_counter=token_counter, llm_fn=llm_fn, timeout=120)
        raw_tables = res.get("tables") or res.get("units") or []
        if isinstance(raw_tables, dict):
            raw_tables = [raw_tables]
        for rt in raw_tables:
            # Handle either compact table dict or full KU wrapper
            if isinstance(rt, dict) and rt.get("unit_type") == "quota_table" and isinstance(rt.get("payload"), dict):
                rt_inner = {**rt["payload"], "title": rt.get("title"), "condition": rt.get("condition")}
                if rt.get("evidence"):
                    rt_inner["quote"] = rt["evidence"][0].get("quote")
                    rt_inner["page"] = rt["evidence"][0].get("page")
                    rt_inner["clause_no"] = rt["evidence"][0].get("clause_no")
                ku = expand_compact_quota_table(rt_inner, doc_id, chunk, extractor_id, extractor_version, model_id, p_hash)
            else:
                ku = expand_compact_quota_table(rt, doc_id, chunk, extractor_id, extractor_version, model_id, p_hash)
            if ku:
                if dual_pass:
                    flag = _check_table_dual_pass(ku, txt)
                    if flag:
                        dual_flags[ku["id"]] = flag
                units.append(ku)
        return units, dual_flags

    # Case 2: Commentary chunk -> rationale (plus formula if present)
    if ckind == "commentary":
        target_types = [t for t in ("rationale", "formula") if t in enabled_types]
        if not target_types:
            return [], {}
        # Fast pre-filter: skip tiny pure heading commentary chunks
        if len(txt.strip()) < 45:
            return [], {}
    else:
        # Fast generic pre-filter: prose chunks with NO digits (outside anchor tags, clause numbers & table cross-refs)
        # and NO mandatory/supersession/deadline/definition keywords contain zero extractable KUs
        body_no_tags = re.sub(r"\[[^\]]+\]", "", txt)
        body_no_cl = re.sub(r"(?:^|\n)\s*(?:\d+(?:\.\d+){1,3}|第[一二三四五六七八九十百零\d]+[章节条])\s*", "\n", body_no_tags)
        body_no_cl = re.sub(r"(?:续|附)?表\s*\d+(?:[\-.—－·．]\s*\d+)*", "", body_no_cl)
        body_no_cl = re.sub(r"第\s*\d+(?:\.\d+)*\s*[条节章款]", "", body_no_cl)
        has_num = bool(re.search(r"\d", body_no_cl))
        has_kw = any(k in body_no_tags for k in ("必须", "严禁", "不得", "废止", "代替", "替代", "工作日", "术语", "定义", "公式", "强条", "年内", "日内", "月内", "层以下", "层及以下"))
        if not has_num and not has_kw and not chunk.get("mandatory_clauses"):
            return [], {}

        # Case 3: Prose chunk -> LLM classification step (Section 4 & 8)
        cls_tpl = prompt_overrides.get("classify") or DEFAULT_KU_PROMPTS["classify"]
        cls_usr = (
            f"文档：{doc_meta.get('name', '')} ({doc_meta.get('code', '')})\n"
            f"章节路径：{' / '.join(hp) or '正文'}\n"
            f"前块摘要：{chunk.get('prev_summary', '')}\n"
            f"块原文：\n{txt[:2600]}"
        )
        cls_res = _call_json_with_retry(cls_tpl, cls_usr, model_cfg, max_tokens=128, token_counter=token_counter, llm_fn=llm_fn, timeout=45)
        raw_types = cls_res.get("types") or []
        target_types = list(dict.fromkeys(str(t) for t in raw_types if str(t) in enabled_types and str(t) != "quota_table"))
        # Safety nets BEFORE boilerplate exit: mandatory clauses, quantified limits, deadlines & supersession declarations must NEVER be dropped
        if chunk.get("mandatory_clauses") and "constraint" in enabled_types and "constraint" not in target_types:
            target_types.append("constraint")
        if (
            has_num
            and "constraint" in enabled_types
            and "constraint" not in target_types
            and re.search(r"不应小于|不应大于|不得小于|不得大于|不宜小于|不宜大于|不应低于|不应高于|不宜低于|不宜高于|不小于|不大于|不超过|不少于|至少应|最多|最少|罚款", body_no_tags)
        ):
            target_types.append("constraint")
        if (
            has_num
            and "process_rule" in enabled_types
            and "process_rule" not in target_types
            and re.search(r"工作日|日内|年内未开工|期限届满|延期", body_no_tags)
        ):
            target_types.append("process_rule")
        if ("废止" in txt or "代替" in txt or "替代" in txt) and "supersession" in enabled_types and "supersession" not in target_types:
            target_types.append("supersession")
        if cls_res.get("is_boilerplate") is True and not target_types:
            return [], {}
        if not target_types:
            return [], {}

    # Execute PER-TYPE extraction (Section 4 Step 4「分类型抽取」):
    # Never concatenate multiple unit types into one system prompt (prevents LLMs collapsing to {"units":[]}).
    vars_str_prose = format_variables_for_prompt(conn_vars[:22])
    mandatory_set = set(chunk.get("mandatory_clauses") or [])
    default_anchor = (chunk.get("block_ids") or [""])[0]
    default_page = int(chunk.get("page") or 0)

    for single_type in target_types:
        schema_txt = build_schema_prompt([single_type])
        tpl = prompt_overrides.get(single_type) or DEFAULT_KU_PROMPTS.get(single_type, "")
        instr = render_ku_prompt(tpl, doc_meta, hp, "", vars_str_prose if "{{变量候选}}" in tpl else "", "", industry) if tpl else ""
        sys_p = (
            (instr + "\n\n" if instr else "")
            + HARD_RULES_BLOCK
            + "\n\n"
            + build_normalization_rules_prompt()
            + "\n\n"
            + schema_txt
        )
        need_vars_in_usr = single_type in ("constraint", "formula") and "{{变量候选}}" not in tpl
        usr_p = (
            f"文档元信息：{doc_meta.get('name', '')} ({doc_meta.get('code', '')})\n"
            f"章节路径：{' / '.join(hp) or '正文'}\n"
            + (f"本块强制性条文：{chunk.get('mandatory_clauses') or '无'}\n" if single_type == "constraint" else "")
            + f"前块摘要：{chunk.get('prev_summary', '')}\n"
            + f"后块摘要：{chunk.get('next_summary', '')}\n"
            + (f"候选变量：\n{vars_str_prose}\n\n" if need_vars_in_usr else "\n")
            + f"待抽取块原文（块ID标注在方括号中）：\n{txt}"
        )
        p_hash = _prompt_hash(sys_p)
        res = _call_json_with_retry(sys_p, usr_p, model_cfg, max_tokens=2200, token_counter=token_counter, llm_fn=llm_fn, timeout=120)

        for idx, raw_u in enumerate(res.get("units") or []):
            if not isinstance(raw_u, dict):
                continue
            ut = str(raw_u.get("unit_type") or raw_u.get("t") or single_type).strip()
            if ut != single_type:
                continue
            pl = raw_u.get("payload") if isinstance(raw_u.get("payload"), dict) else {}
            evs = raw_u.get("evidence") if isinstance(raw_u.get("evidence"), list) else []
            norm_evs: List[Dict[str, Any]] = []
            valid_anchors = set(chunk.get("block_ids") or [])
            valid_pages = set(chunk.get("pages") or [])
            if evs:
                for ev in evs:
                    if not isinstance(ev, dict):
                        continue
                    q = str(ev.get("quote") or ev.get("q") or "").strip()[:200]
                    if not q:
                        continue
                    anc = str(ev.get("anchor") or ev.get("anc") or default_anchor).strip()
                    if valid_anchors and anc not in valid_anchors:
                        anc = default_anchor
                    pg = _safe_int(ev.get("page") or ev.get("pg"), default_page)
                    if valid_pages and pg not in valid_pages:
                        pg = default_page
                    cl = str(ev.get("clause_no") or ev.get("cl") or "").strip()
                    norm_evs.append({"anchor": anc, "page": pg, "clause_no": cl, "table_id": str(ev.get("table_id") or ""), "quote": q})
            elif raw_u.get("q") or raw_u.get("quote"):
                q = str(raw_u.get("q") or raw_u.get("quote") or "").strip()[:200]
                anc = str(raw_u.get("anc") or raw_u.get("anchor") or default_anchor).strip()
                if valid_anchors and anc not in valid_anchors:
                    anc = default_anchor
                pg = _safe_int(raw_u.get("pg") or raw_u.get("page"), default_page)
                if valid_pages and pg not in valid_pages:
                    pg = default_page
                norm_evs.append({
                    "anchor": anc,
                    "page": pg,
                    "clause_no": str(raw_u.get("cl") or raw_u.get("clause_no") or "").strip(),
                    "table_id": str(raw_u.get("table_id") or ""),
                    "quote": q,
                })
            if not norm_evs:
                continue

            # Inflate compact condition fields into full Section 6.1 condition dict
            if isinstance(raw_u.get("condition"), dict):
                cond_obj = raw_u["condition"]
            else:
                cond_obj = {}
                if raw_u.get("cond"):
                    cond_obj["text"] = str(raw_u["cond"]).strip()
                if raw_u.get("stage"):
                    st_v = raw_u["stage"]
                    cond_obj["stage"] = st_v if isinstance(st_v, list) else [str(st_v).strip()]
                if raw_u.get("region"):
                    rg_v = raw_u["region"]
                    cond_obj["region"] = rg_v if isinstance(rg_v, list) else [str(rg_v).strip()]

            cl_no = norm_evs[0].get("clause_no") or ""
            is_mand = bool(cl_no and cl_no in mandatory_set)
            if ut == "constraint":
                pl["op"] = normalize_op(str(pl.get("op") or ""))
                pl["strength"] = normalize_strength(str(pl.get("strength") or ""), is_mandatory_clause=is_mand)
                pl["unit"] = normalize_unit(str(pl.get("unit") or ""))
                # Drop non-mandatory descriptive noise with no numeric value (Section 6.2 & 8)
                if pl.get("value") is None and pl.get("strength") != "mandatory":
                    continue

            title = str(raw_u.get("title") or "").strip()[:80] or f"{ut}-{cl_no or idx}"
            vlist = [str(v).strip() for v in (raw_u.get("variables") or []) if str(v or "").strip()]
            if ut == "constraint" and pl.get("var") and str(pl["var"]) not in vlist:
                vlist.insert(0, str(pl["var"]))
            if ut == "formula" and pl.get("output_var") and str(pl["output_var"]) not in vlist:
                vlist.insert(0, str(pl["output_var"]))

            key_sig = f"{ut}|{cl_no}|{title}|{pl.get('var', '')}|{pl.get('op', '')}|{pl.get('value', '')}|{pl.get('step', '')}|{pl.get('deadline_value', '')}"
            units.append(
                {
                    "id": make_ku_id("standard", doc_id, ut, key_sig),
                    "unit_type": ut,
                    "doc_kind": "standard",
                    "doc_id": doc_id,
                    "title": title,
                    "variables": vlist,
                    "condition": cond_obj,
                    "payload": pl,
                    "evidence": norm_evs,
                    "confidence": float(raw_u.get("confidence") or 0.90),
                    "extractor_id": extractor_id,
                    "extractor_version": extractor_version,
                    "model_id": model_id,
                    "prompt_hash": p_hash,
                }
            )

    # Optional dual-pass check on numeric constraints
    if dual_pass and any(u["unit_type"] == "constraint" and (u["payload"] or {}).get("value") is not None for u in units):
        mm = _run_numeric_constraint_dual_pass(units, txt, model_cfg, token_counter, llm_fn=llm_fn)
        dual_flags.update(mm)

    return units, dual_flags


def _extract_report_chunk(
    chunk: Dict[str, Any],
    doc_id: str,
    doc_meta: Dict[str, Any],
    conn_vars: List[Dict[str, Any]],
    enabled_types: Set[str],
    prompt_overrides: Dict[str, str],
    model_cfg: Optional[Dict[str, Any]],
    extractor_id: str,
    extractor_version: int,
    token_counter: Optional[Dict[str, int]],
    llm_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Extract project_fact, formula, section_pattern, citation_usage from a historical report chunk."""
    hp = chunk.get("heading_path") or []
    txt = chunk.get("text") or ""
    canon = str(chunk.get("canonical_section") or "")
    industry = str(doc_meta.get("industry") or "通用")
    model_id = str((model_cfg or {}).get("model_id") or "mock")
    vars_str = "\n".join(
        f"- {v['id']}: {v['name_zh']}" + (f" [{v['unit']}]" if v.get("unit") else "")
        for v in conn_vars[:95]
    )

    # Decide which report unit types apply to this chunk
    tbl_rows_n = len((chunk.get("table") or {}).get("rows") or []) if chunk.get("chunk_kind") == "table" else 0
    hp_joined = " / ".join(str(x) for x in hp)
    is_methodology_sec = any(k in hp_joined for k in ("研究过程", "编制过程", "工作过程"))
    is_detail_section = canon.startswith("sec.05.2") and not any(k in txt for k in ("用水量", "变压器", "计算负荷", "抗震设防烈度", "设计年限", "雨水调蓄"))
    target_types: List[str] = []
    if "project_fact" in enabled_types and not is_detail_section and not is_methodology_sec and (chunk.get("chunk_kind") == "table" or any(ch.isdigit() for ch in txt)):
        # Skip huge granular room-list tables that lack summary/total rows
        if not (tbl_rows_n > 35 and not any(k in txt for k in ("合计", "总计", "经济技术指标"))):
            target_types.append("project_fact")
    if "formula" in enabled_types and tbl_rows_n <= 30 and not canon.startswith("sec.05.2") and not is_methodology_sec:
        if any(k in txt for k in ("=", "×", "÷", "折算", "测算", "计算", "公式", "系数", "每班", "每百", "每户", "户均", "千人", "占比", "除以", "乘以", "按每", "容积率", "人防面积", "建筑面积合计", "设备用房")):
            target_types.append("formula")
    if "citation_usage" in enabled_types and any(k in txt for k in ("GB", "JGJ", "CJJ", "DB11", "CJ/T", "建标", "京教建", "京人防", "国办发", "《")):
        target_types.append("citation_usage")
    if "section_pattern" in enabled_types and chunk.get("chunk_kind") == "prose" and canon.startswith("sec.05.2"):
        target_types.append("section_pattern")
    if not target_types:
        return []

    default_anchor = (chunk.get("block_ids") or [canon])[0]
    default_page = _safe_int(chunk.get("page"), 0)
    valid_anchors = set(chunk.get("block_ids") or [])
    valid_pages = set(chunk.get("pages") or [])
    units: List[Dict[str, Any]] = []
    for single_type in target_types:
        schema_txt = build_schema_prompt([single_type])
        tpl = prompt_overrides.get(single_type) or DEFAULT_KU_PROMPTS[single_type]
        instr = render_ku_prompt(tpl, doc_meta, hp, "", vars_str if "{{变量候选}}" in tpl else "", "", industry)
        sys_p = instr + "\n\n" + HARD_RULES_BLOCK + "\n\n" + build_normalization_rules_prompt() + "\n\n" + schema_txt
        need_vars = single_type in ("project_fact", "formula", "section_pattern") and "{{变量候选}}" not in tpl
        usr_p = (
            f"报告名称：{doc_meta.get('name', '')} | 行业：{industry} | 标准章节：{canon}\n"
            f"标题路径：{' / '.join(hp)}\n"
            + (f"候选变量：\n{vars_str}\n\n" if need_vars else "\n")
            + f"块原文：\n{txt[:4600]}"
        )
        p_hash = _prompt_hash(sys_p)
        res = _call_json_with_retry(sys_p, usr_p, model_cfg, max_tokens=2800, token_counter=token_counter, llm_fn=llm_fn, timeout=120)

        for idx, raw_u in enumerate(res.get("units") or []):
            if not isinstance(raw_u, dict):
                continue
            ut = str(raw_u.get("unit_type") or raw_u.get("t") or single_type).strip()
            if ut != single_type:
                continue
            pl = raw_u.get("payload") if isinstance(raw_u.get("payload"), dict) else {}
            evs = raw_u.get("evidence") if isinstance(raw_u.get("evidence"), list) else []
            norm_evs = []
            if evs:
                for ev in evs:
                    if not isinstance(ev, dict):
                        continue
                    q = str(ev.get("quote") or ev.get("q") or "").strip()[:200]
                    if q:
                        anc = str(ev.get("anchor") or ev.get("anc") or default_anchor).strip()
                        if valid_anchors and anc not in valid_anchors:
                            anc = default_anchor
                        pg = _safe_int(ev.get("page") or ev.get("pg"), default_page)
                        if valid_pages and pg not in valid_pages:
                            pg = default_page
                        norm_evs.append({
                            "anchor": anc,
                            "page": pg,
                            "clause_no": str(ev.get("clause_no") or ev.get("cl") or ""),
                            "table_id": str(ev.get("table_id") or ""),
                            "quote": q,
                        })
            elif raw_u.get("q") or raw_u.get("quote"):
                anc = str(raw_u.get("anc") or raw_u.get("anchor") or default_anchor).strip()
                if valid_anchors and anc not in valid_anchors:
                    anc = default_anchor
                pg = _safe_int(raw_u.get("pg") or raw_u.get("page"), default_page)
                if valid_pages and pg not in valid_pages:
                    pg = default_page
                norm_evs.append({
                    "anchor": anc,
                    "page": pg,
                    "clause_no": str(raw_u.get("cl") or raw_u.get("clause_no") or ""),
                    "table_id": str(raw_u.get("table_id") or ""),
                    "quote": str(raw_u.get("q") or raw_u.get("quote") or "").strip()[:200],
                })
            if not norm_evs:
                continue
            if isinstance(raw_u.get("condition"), dict):
                cond_obj = raw_u["condition"]
            else:
                cond_obj = {"section": canon}
                if raw_u.get("cond"):
                    cond_obj["text"] = str(raw_u["cond"]).strip()
                if raw_u.get("stage"):
                    st_v = raw_u["stage"]
                    cond_obj["stage"] = st_v if isinstance(st_v, list) else [str(st_v).strip()]
            if ut == "project_fact":
                pl["unit"] = normalize_unit(str(pl.get("unit") or ""))
                pnum = parse_numeric_value(pl.get("value"))
                if pnum is None:
                    continue
                pl["value"] = pnum
            if ut == "formula":
                ok_f, ref_vs, _ = parse_and_validate_formula(str(pl.get("expr") or ""))
                if not ok_f or not ref_vs or (pl.get("output_var") and str(pl.get("output_var")) in ref_vs):
                    continue
            if ut == "section_pattern" and not pl.get("canonical_section"):
                pl["canonical_section"] = canon
            if ut == "citation_usage" and not pl.get("section"):
                pl["section"] = canon
            title = str(raw_u.get("title") or "").strip()[:80] or f"{ut}-{idx}"
            vlist = [str(v).strip() for v in (raw_u.get("variables") or []) if str(v or "").strip()]
            if ut == "project_fact" and pl.get("var") and str(pl["var"]) not in vlist:
                vlist.insert(0, str(pl["var"]))
            if ut == "formula" and pl.get("output_var") and str(pl["output_var"]) not in vlist:
                vlist.insert(0, str(pl["output_var"]))
            if ut == "formula":
                for inp in pl.get("inputs") or []:
                    if isinstance(inp, dict) and inp.get("var") and str(inp["var"]) not in vlist:
                        vlist.append(str(inp["var"]))
            key_sig = f"{ut}|{canon}|{title}|{pl.get('var', '')}|{pl.get('value', '')}|{pl.get('output_var', '')}|{pl.get('standard_code', '')}"
            units.append(
                {
                    "id": make_ku_id("report", doc_id, ut, key_sig),
                    "unit_type": ut,
                    "doc_kind": "report",
                    "doc_id": doc_id,
                    "title": title,
                    "variables": vlist,
                    "condition": cond_obj,
                    "payload": pl,
                    "evidence": norm_evs,
                    "confidence": float(raw_u.get("confidence") or 0.90),
                    "extractor_id": extractor_id,
                    "extractor_version": extractor_version,
                    "model_id": model_id,
                    "prompt_hash": p_hash,
                }
            )
    return units


def extract_and_verify_doc_ir(
    conn: sqlite3.Connection,
    doc_ir: Dict[str, Any],
    chunks: List[Dict[str, Any]],
    doc_meta: Dict[str, Any],
    model_cfg: Optional[Dict[str, Any]] = None,
    extractor_cfg: Optional[Dict[str, Any]] = None,
    extractor_id: str = "std-general",
    extractor_version: int = 1,
    token_counter: Optional[Dict[str, int]] = None,
    max_workers: int = 4,
    dual_pass: bool = True,
    enabled_unit_types: Optional[Sequence[str]] = None,
    llm_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    End-to-end extraction + variable alignment + deterministic verification + conflict detection over DocIR chunks.
    """
    t0 = time.monotonic()
    doc_kind = str(doc_ir.get("doc_kind") or "standard")
    doc_id = str(doc_ir.get("doc_id") or "")

    if doc_ir.get("no_body") or not chunks:
        return {
            "doc_id": doc_id,
            "doc_kind": doc_kind,
            "no_body": bool(doc_ir.get("no_body")),
            "units": [],
            "stats": {
                "chunk_count": len(chunks),
                "total_units": 0,
                "verified": 0,
                "partial": 0,
                "failed": 0,
                "duration_ms": max(1, int((time.monotonic() - t0) * 1000)),
            },
        }

    # Resolve enabled unit types and prompt overrides from extractor_cfg (if present)
    default_types = STANDARD_UNIT_TYPES if doc_kind == "standard" else REPORT_UNIT_TYPES
    enabled_set: Set[str] = set(enabled_unit_types or default_types)
    prompt_overrides: Dict[str, str] = {}
    if isinstance(extractor_cfg, dict):
        ku_types_cfg = extractor_cfg.get("knowledge_types")
        if isinstance(ku_types_cfg, list) and ku_types_cfg:
            if enabled_unit_types is None:
                enabled_set = {str(x["type"]) for x in ku_types_cfg if isinstance(x, dict) and x.get("enabled", True) and x.get("type")}
            for x in ku_types_cfg:
                if isinstance(x, dict) and x.get("type") and x.get("prompt"):
                    prompt_overrides[str(x["type"])] = str(x["prompt"])

    # Prepare per-chunk relevant variables (read SQLite on main thread before spawning workers!)
    industry = str(doc_meta.get("industry") or "")
    v_top_k = 65 if doc_kind == "report" else 30
    chunk_vars: List[List[Dict[str, Any]]] = [
        select_relevant_variables(conn, ch.get("text") or "", domain_hint=industry, top_k=v_top_k)
        for ch in chunks
    ]

    workers = max(1, min(int(max_workers), 4))
    all_raw_units: List[Dict[str, Any]] = []
    all_dual_flags: Dict[str, str] = {}

    debug_on = os.environ.get("FEASI_KU_DEBUG") == "1"

    def _run_one(pair: Tuple[int, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        idx, ch = pair
        ts = time.monotonic()
        c_tok: Dict[str, int] = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        if token_counter is not None and token_counter.get("budget_limit"):
            rem = int(token_counter["budget_limit"]) - int(token_counter.get("total_tokens", 0))
            c_tok["budget_limit"] = max(1, rem)
        if doc_kind == "standard":
            ul, df = _extract_standard_chunk(
                ch, doc_id, doc_meta, chunk_vars[idx], enabled_set, prompt_overrides,
                model_cfg, extractor_id, extractor_version, c_tok, dual_pass=dual_pass, llm_fn=llm_fn,
            )
        else:
            ul = _extract_report_chunk(
                ch, doc_id, doc_meta, chunk_vars[idx], enabled_set, prompt_overrides,
                model_cfg, extractor_id, extractor_version, c_tok, llm_fn=llm_fn,
            )
            df = {}
        if token_counter is not None:
            for k in ("calls", "prompt_tokens", "completion_tokens", "total_tokens"):
                token_counter[k] = int(token_counter.get(k, 0)) + int(c_tok.get(k, 0))
        if debug_on:
            tid = (ch.get("table") or {}).get("table_id") or ""
            print(
                f"  [KU] {doc_id} chk[{idx:02d}] {ch.get('chunk_kind',''):5s} p={ch.get('pages')} tid={tid:6s} | "
                f"{time.monotonic()-ts:5.1f}s | calls={c_tok['calls']} comp={c_tok['completion_tokens']:4d} | units={len(ul)}",
                flush=True,
            )
        return ul, df

    if workers == 1 or len(chunks) <= 1:
        for pair in enumerate(chunks):
            ul, df = _run_one(pair)
            all_raw_units.extend(ul)
            all_dual_flags.update(df)
    else:
        # LPT scheduling (longest/heaviest chunks first) eliminates tail stragglers across 4 workers
        indexed_pairs = list(enumerate(chunks))
        indexed_pairs.sort(
            key=lambda p: (1 if p[1].get("chunk_kind") == "prose" else 0, len(p[1].get("text") or "")),
            reverse=True,
        )
        results_by_idx: Dict[int, Tuple[List[Dict[str, Any]], Dict[str, str]]] = {}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [(idx, ex.submit(_run_one, (idx, ch))) for idx, ch in indexed_pairs]
            for idx, fut in futs:
                results_by_idx[idx] = fut.result()
        for idx in range(len(chunks)):
            ul, df = results_by_idx[idx]
            all_raw_units.extend(ul)
            all_dual_flags.update(df)

    # Deduplicate identical/near-identical extractions within the same document before verification
    deduped_units: List[Dict[str, Any]] = []
    seen_sem: Set[str] = set()
    for u in all_raw_units:
        ut = u.get("unit_type") or ""
        pl = u.get("payload") or {}
        ev0 = (u.get("evidence") or [{}])[0]
        if ut == "constraint":
            cl_s = re.sub(r"\s+", "", str(ev0.get("clause_no") or ""))
            q_s = re.sub(r"\s+", "", normalize_fullwidth(str(ev0.get("quote") or "")))[:60]
            cond_s = re.sub(r"\s+", "", normalize_fullwidth(str((u.get("condition") or {}).get("text") or "")))
            sem1 = f"c|{cl_s}|{pl.get('op')}|{pl.get('value')}|{pl.get('value_max')}|{pl.get('unit')}|{q_s}"
            sem2 = f"cv|{cl_s}|{pl.get('var')}|{pl.get('op')}|{pl.get('value')}|{pl.get('value_max')}|{pl.get('unit')}|{cond_s}"
            if sem1 in seen_sem or (cl_s and sem2 in seen_sem):
                continue
            seen_sem.add(sem1)
            if cl_s:
                seen_sem.add(sem2)
        elif ut == "project_fact":
            c_txt = re.sub(r"\s+", "", str((u.get("condition") or {}).get("text") or ""))
            pf_sig = f"pf|{pl.get('var')}|{pl.get('value')}|{pl.get('unit')}|{c_txt}"
            if pf_sig in seen_sem:
                continue
            seen_sem.add(pf_sig)
        elif ut == "formula":
            expr_s = re.sub(r"\s+", "", str(pl.get("expr") or ""))
            fm_sig = f"fm|{pl.get('output_var')}|{expr_s}"
            if fm_sig in seen_sem:
                continue
            seen_sem.add(fm_sig)
        deduped_units.append(u)
    all_raw_units = deduped_units

    # Align variables against global dictionary (single-threaded on main SQLite connection)
    resolver = VariableResolver(conn)
    aligned_units: List[Dict[str, Any]] = []
    for u in all_raw_units:
        ut = u["unit_type"]
        pl = u.get("payload") or {}
        if ut == "project_fact":
            raw_v = str(pl.get("var") or "").strip()
            vid = resolver.resolve_active_only(raw_v, name_zh=u.get("title") or "", unit=str(pl.get("unit") or ""))
            if not vid:
                # Skip granular non-dictionary numbers in historical reports so benchmarks stay aligned
                continue
            pl["var"] = vid
            u["variables"] = [vid]
        elif ut == "constraint" and pl.get("var"):
            has_num = pl.get("value") is not None or pl.get("value_max") is not None
            vid, mode = resolver.resolve_or_propose(
                str(pl["var"]),
                name_zh=u.get("title") or "",
                unit=str(pl.get("unit") or ""),
                has_numeric=has_num,
            )
            pl["var"] = vid
            u["variables"] = [vid] if mode != "anonymous" else []
        elif ut == "quota_table":
            new_vars: List[str] = []
            m_map: Dict[str, str] = {}
            for m in pl.get("measures") or []:
                if isinstance(m, dict) and m.get("key"):
                    old_k = str(m["key"])
                    vid, _ = resolver.resolve_or_propose(old_k, name_zh=str(m.get("label") or ""), unit=str(m.get("unit") or ""), has_numeric=True)
                    m["key"] = vid
                    m_map[old_k] = vid
                    if vid not in new_vars:
                        new_vars.append(vid)
            for c in pl.get("cells") or []:
                if isinstance(c, dict) and c.get("measure") in m_map:
                    c["measure"] = m_map[c["measure"]]
            u["variables"] = new_vars
        elif ut == "formula":
            if pl.get("output_var"):
                old_ov = str(pl["output_var"])
                ovid = resolver.resolve_active_only(old_ov, name_zh=u.get("title") or "", unit=str(pl.get("output_unit") or ""))
                if not ovid:
                    ovid, _ = resolver.resolve_or_propose(old_ov, name_zh=u.get("title") or "", unit=str(pl.get("output_unit") or ""), has_numeric=True)
                pl["output_var"] = ovid
            v_all = [pl.get("output_var")] if pl.get("output_var") else []
            for inp in pl.get("inputs") or []:
                if isinstance(inp, dict) and inp.get("var"):
                    old_iv = str(inp["var"])
                    iv_zh = str(inp.get("label") or inp.get("name_zh") or "").strip()
                    ivid = resolver.resolve_active_only(old_iv, name_zh=iv_zh, unit=str(inp.get("unit") or ""))
                    if not ivid:
                        ivid, _ = resolver.resolve_or_propose(old_iv, name_zh=iv_zh, unit=str(inp.get("unit") or ""), has_numeric=True)
                    inp["var"] = ivid
                    if ivid != old_iv and isinstance(pl.get("expr"), str):
                        pl["expr"] = re.sub(rf"\b{re.escape(old_iv)}\b", ivid, pl["expr"])
                    if ivid not in v_all:
                        v_all.append(ivid)
            u["variables"] = v_all
        elif ut == "section_pattern":
            sp_vars: List[str] = []
            for sl in pl.get("slots") or []:
                if isinstance(sl, dict) and (sl.get("var") or sl.get("name")):
                    sv = resolver.resolve_active_only(str(sl.get("var") or ""), name_zh=str(sl.get("name") or ""))
                    if sv:
                        sl["var"] = sv
                        if sv not in sp_vars:
                            sp_vars.append(sv)
            u["variables"] = sp_vars
        aligned_units.append(u)

    # Deduplicate aligned project_fact units across sections (merging evidence anchors when var+value match within 0.2% rounding)
    has_retained_building = any(
        u.get("unit_type") == "project_fact" and (u.get("payload") or {}).get("var") == "retained_gfa_m2"
        for u in aligned_units
    )
    post_dedup: List[Dict[str, Any]] = []
    pf_buckets: Dict[Tuple[str, str], List[Tuple[float, Dict[str, Any]]]] = {}
    for u in aligned_units:
        if u.get("unit_type") == "project_fact":
            pl = u.get("payload") or {}
            # In pure new-build projects (no retained building), map new_gfa_m2 / new_above_gfa_m2 into gfa_m2 / above_gfa_m2
            if not has_retained_building:
                if pl.get("var") == "new_gfa_m2":
                    pl["var"] = "gfa_m2"
                    u["variables"] = ["gfa_m2"]
                elif pl.get("var") == "new_above_gfa_m2":
                    pl["var"] = "above_gfa_m2"
                    u["variables"] = ["above_gfa_m2"]
            pv = parse_numeric_value(pl.get("value"))
            un = normalize_unit(str(pl.get("unit") or ""))
            if pv is not None:
                if un in UNIT_CONVERSION_GROUPS:
                    fam, fac = UNIT_CONVERSION_GROUPS[un]
                    bkey = (str(pl.get("var") or ""), fam)
                    bval = pv * fac
                else:
                    bkey = (str(pl.get("var") or ""), un)
                    bval = pv
                existing_list = pf_buckets.setdefault(bkey, [])
                merged = False
                for idx_e, (ev_val, ex_u) in enumerate(existing_list):
                    if abs(bval - ev_val) <= max(1e-4, max(abs(bval), abs(ev_val)) * 0.002):
                        # Keep the more precise decimal representation (e.g. 27428.57 over 27428, 88871 over 89000)
                        ex_raw = str((ex_u.get("payload") or {}).get("value") or "")
                        cur_raw = str(pl.get("value") or "")
                        if ("." in cur_raw and "." not in ex_raw) or (bval % 100 != 0 and ev_val % 100 == 0):
                            ex_u["payload"] = pl
                            existing_list[idx_e] = (bval, ex_u)
                        ex_evs = ex_u.get("evidence") or []
                        for ev in u.get("evidence") or []:
                            if ev not in ex_evs:
                                ex_evs.append(ev)
                        ex_u["evidence"] = ex_evs
                        merged = True
                        break
                if merged:
                    continue
                existing_list.append((bval, u))
        post_dedup.append(u)
    # Post-alignment dedup for formulas & cross-chunk merge for section_pattern (drop empty shells!)
    from knowledge_schema import sanitize_formula_expr
    seen_fm_post: Set[str] = set()
    sp_by_canon: Dict[str, Dict[str, Any]] = {}
    final_pre_verify: List[Dict[str, Any]] = []
    for u in post_dedup:
        ut = u.get("unit_type")
        pl = u.get("payload") or {}
        if ut == "formula":
            norm_e = re.sub(r"\s+", "", sanitize_formula_expr(str(pl.get("expr") or "")))
            f_key = f"{pl.get('output_var')}|{norm_e}"
            if f_key in seen_fm_post:
                continue
            seen_fm_post.add(f_key)
            final_pre_verify.append(u)
        elif ut == "section_pattern":
            moves = [str(m).strip() for m in (pl.get("moves") or []) if str(m).strip()]
            slots = [s for s in (pl.get("slots") or []) if isinstance(s, dict)]
            tables = [str(t).strip() for t in (pl.get("tables") or []) if str(t).strip()]
            cits = [str(c).strip() for c in (pl.get("citations") or []) if str(c).strip()]
            reus = [str(r).strip() for r in (pl.get("reusable_sentences") or []) if str(r).strip()]
            # Drop low-information empty-shell patterns
            if not slots and not tables and not cits and not reus and len(moves) <= 4:
                continue
            canon = str(pl.get("canonical_section") or "").strip()
            if canon and canon in sp_by_canon:
                ex = sp_by_canon[canon]
                epl = ex.get("payload") or {}
                epl["moves"] = list(dict.fromkeys([*(epl.get("moves") or []), *moves]))[:16]
                seen_sl = {(s.get("var") or s.get("name") or "") for s in (epl.get("slots") or []) if isinstance(s, dict)}
                for sl in slots:
                    sk = sl.get("var") or sl.get("name") or ""
                    if sk and sk not in seen_sl:
                        seen_sl.add(sk)
                        epl.setdefault("slots", []).append(sl)
                epl["tables"] = list(dict.fromkeys([*(epl.get("tables") or []), *tables]))[:12]
                epl["citations"] = list(dict.fromkeys([*(epl.get("citations") or []), *cits]))[:20]
                epl["reusable_sentences"] = list(dict.fromkeys([*(epl.get("reusable_sentences") or []), *reus]))[:6]
                ex["variables"] = list(dict.fromkeys([*(ex.get("variables") or []), *(u.get("variables") or [])]))
                ex_evs = ex.get("evidence") or []
                for ev in u.get("evidence") or []:
                    if ev not in ex_evs:
                        ex_evs.append(ev)
                ex["evidence"] = ex_evs
                continue
            if canon:
                sp_by_canon[canon] = u
            final_pre_verify.append(u)
        else:
            final_pre_verify.append(u)
    all_raw_units = final_pre_verify

    # Build lookup indices for deterministic verification
    blocks_by_id: Dict[str, Dict[str, Any]] = {}
    doc_text_by_page: Dict[int, str] = {}
    for b in doc_ir.get("blocks") or []:
        bid = str(b.get("block_id") or "")
        if bid:
            blocks_by_id[bid] = b
        for pno in b.get("pages") or [b.get("page", 0)]:
            if isinstance(pno, int) and pno > 0:
                doc_text_by_page[pno] = (doc_text_by_page.get(pno, "") + "\n" + str(b.get("text") or "")).strip()

    # Deduplicate by KU id (merging evidence)
    dedup: Dict[str, Dict[str, Any]] = {}
    for u in all_raw_units:
        uid = u["id"]
        if uid in dedup:
            # Keep richer unit / merge evidence
            ex_evs = dedup[uid].get("evidence") or []
            for ev in u.get("evidence") or []:
                if ev not in ex_evs:
                    ex_evs.append(ev)
            dedup[uid]["evidence"] = ex_evs
        else:
            dedup[uid] = u

    verified_units: List[Dict[str, Any]] = []
    for u in dedup.values():
        vu = verify_knowledge_unit(
            u,
            blocks_by_id=blocks_by_id,
            doc_text_by_page=doc_text_by_page,
            variables_by_id=resolver.by_id,
            dual_pass_flag=all_dual_flags.get(u["id"]),
        )
        vu["review_status"] = "pending"
        verified_units.append(vu)

    detect_within_doc_conflicts(verified_units)

    counts = {"verified": 0, "partial": 0, "failed": 0}
    for vu in verified_units:
        st = vu.get("verify_status") or "partial"
        counts[st] = counts.get(st, 0) + 1

    return {
        "doc_id": doc_id,
        "doc_kind": doc_kind,
        "no_body": False,
        "units": verified_units,
        "stats": {
            "chunk_count": len(chunks),
            "total_units": len(verified_units),
            **counts,
            "duration_ms": max(1, int((time.monotonic() - t0) * 1000)),
        },
    }
