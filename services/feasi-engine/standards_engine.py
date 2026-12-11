from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ai_refiner import extract_standard_rules_with_ai, infer_standard_metadata_with_ai
from db import DEFAULT_DB_PATH, SYSTEM_STANDARD_FOLDERS, ensure_folder_chain, get_conn, init_db, normalize_folder_path, utc_now
from pdf_extractor import (
    _render_pages_to_dir,
    extract_pdf_front_and_tail,
    extract_targeted_sections,
)

CODE_RE = re.compile(
    r"DB(?:\d{2,4}(?:[/\\]?T\s*/?|\s*/\s*|\s+)|\d{2})\d+(?:[\-—\.]\d+)*(?:\s*[（(]\s*\d{4}年版\s*[）)])?"
    r"|(?:GB/T|GB|JGJ/T|JGJ|CJJ/T|CJJ|CECS|CECA/GC|T/[A-Z]+|SL|TY\d+|建标)\s*[0-9A-Za-z]+(?:(?:\.\d+|[\-—][0-9A-Za-z]{1,4}(?![0-9A-Za-z]))+|(?:\s*[—\-一]\s*(?:19|20)\d{2}(?!\s*年)))?(?:\s*[（(]\s*\d{4}年版\s*[）)])?"
    r"|(?:发改投资规|发改投资|发改价格|发改外资|发改办投资|计价格|财建|财税|建市规|建质函|人社部发|京标价协|京价协|京计投资字|京财税|国卫办基层函|京教建|京人防发)\s*[〔\[\(（]\s*\d{4}\s*[〕\]\)）]\s*\d+\s*号"
    r"|(?:国务院令|国家发展改革委令|财政部令)\s*第\s*\d+\s*号"
)

SUPERSEDE_RE = re.compile(
    r"(?:替代|代替|由|依据|执行|废止)[^；。\n]{0,40}?(" + CODE_RE.pattern + r")"
)

REPEALS_OLD_RE = re.compile(
    r"(?:原《[^》\n]{2,60}》\s*|代替\s*|替代\s*)(" + CODE_RE.pattern + r")\s*(?:同时废止|予以废止|废止)?"
)


def clean_extracted_code(raw: str) -> str:
    if not raw:
        return ""
    s = re.sub(r"[\r\n\t]+", " ", str(raw)).strip()
    if s in ("—", "-", "--", "无"):
        return "—"
    s = re.sub(r"\s+", " ", s)
    # Normalize Chinese '一' used by PDF fonts as hyphen between digits (e.g. "50189 一 2015")
    s = re.sub(r"(\d)\s*一\s*(\d{4})", r"\1-\2", s)
    s = re.sub(r"\s*([\-—–－])\s*", "-", s)
    # Fix decree/order spacing: "国务院令 第 673 号" -> "国务院令第673号"
    s = re.sub(r"(令)\s+(第)\s*(\d+)\s*(号)", r"\1\2\3\4", s)
    # Fix circular bracket spacing: "发改投资 〔 2017 〕 123 号" -> "发改投资〔2017〕123号"
    s = re.sub(r"\s*([〔\[（\(])\s*(\d{4})\s*([〕\]）\)])\s*(\d+)\s*号", r"\1\2\3\4号", s)
    # Fix standard prefix spacing: "GB  50189-2015" -> "GB 50189-2015", "GB / T" -> "GB/T"
    s = re.sub(r"\s*/\s*", "/", s)
    s = re.sub(r"\b(GB/T|GB|JGJ/T|JGJ|CJJ/T|CJJ|DB\d+/T|DB\d+|CECS|SL|建标)\s+(\d)", r"\1 \2", s)
    return s.strip()


_KNOWN_SYSTEM_FOLDER_PATHS = {fp for fp, _, _ in SYSTEM_STANDARD_FOLDERS}
_INDUSTRY_FOLDER_RULES = [
    ("06行业工艺专项建筑标准/04教育设施", ("教育", "中小学", "幼儿园", "高校", "高等学校", "学校", "小学", "中学")),
    ("06行业工艺专项建筑标准/03科研设施", ("科研", "实验室", "实验楼")),
    ("06行业工艺专项建筑标准/01公共文化设施", ("公共文化", "图书馆", "博物馆", "文化馆", "剧场", "档案馆")),
    ("06行业工艺专项建筑标准/02机关办公设施", ("机关办公", "党政机关", "办公用房")),
    ("06行业工艺专项建筑标准/05医疗卫生设施", ("医疗", "医院", "卫生院", "疾控", "诊所")),
    ("06行业工艺专项建筑标准/06养老服务设施", ("养老", "福利院", "老年")),
    ("06行业工艺专项建筑标准/07体育设施", ("体育", "运动场", "体育馆", "游泳馆")),
    ("06行业工艺专项建筑标准/08应急救援设施", ("应急", "救援", "消防站", "特勤")),
]


def infer_standard_folder_path(
    category: str = "",
    sub_category: str = "",
    rel_path: str = "",
    name: str = "",
    industry: str = "",
    explicit_folder_path: str = "",
    extractor_cfg: Optional[Dict[str, Any]] = None,
) -> str:
    exp = normalize_folder_path(explicit_folder_path)
    if exp:
        return exp

    if rel_path:
        rp = str(rel_path).replace("\\", "/").strip("/")
        parts = [p.strip() for p in rp.split("/") if p.strip()]
        if len(parts) >= 2:
            dir_parts = parts[:-1]
            # Strip optional outer wrapper folders like 可研标准规范依据 / standards
            while dir_parts and dir_parts[0] in ("可研标准规范依据", "standards", "标准规范"):
                dir_parts = dir_parts[1:]
            if dir_parts:
                cand = normalize_folder_path("/".join(dir_parts))
                if cand:
                    return cand

    cat_blob = f"{category} {sub_category}".strip()
    if "二类费" in cat_blob or "收费依据" in cat_blob:
        return "04可研二类费收费依据"
    if "咨询师" in cat_blob or "考试" in cat_blob:
        return "05咨询师考试"
    if "经济" in cat_blob or "投资通用" in cat_blob:
        return "03经济、投资通用基础"
    if "建筑工程" in cat_blob:
        return "02建筑工程类"
    if "编制通用" in cat_blob:
        return "01编制通用基础"
    if "行业工艺" in cat_blob or "专项建筑" in cat_blob:
        blob = f"{cat_blob} {industry} {name}"
        for target_fp, kws in _INDUSTRY_FOLDER_RULES:
            if any(k in blob for k in kws):
                return target_fp
        return "06行业工艺专项建筑标准"

    if extractor_cfg and (extractor_cfg.get("rules") or {}).get("role"):
        from extractor_engine import eval_rule
        ctx = {"doc_title": name, "doc_code": "", "rel_path": rel_path, "text": f"{industry} {name}"}
        for r in (extractor_cfg.get("rules") or {}).get("role") or []:
            if not isinstance(r, dict):
                continue
            then_obj = r.get("then") or {}
            if then_obj.get("action") in ("assign_folder", "归入文件夹") and eval_rule(r, ctx):
                tgt = normalize_folder_path(str(then_obj.get("target") or ""))
                if tgt:
                    return tgt

    blob = f"{industry} {name}"
    for target_fp, kws in _INDUSTRY_FOLDER_RULES:
        if any(k in blob for k in kws):
            return target_fp
    if any(k in blob for k in ("结构", "抗震", "给水", "排水", "暖通", "电气", "防火", "消防", "节能", "绿色建筑", "无障碍", "人防", "民用建筑")):
        return "02建筑工程类"
    if any(k in blob for k in ("投资估算", "造价", "财务", "增值税", "概算", "结算", "经济评价")):
        return "03经济、投资通用基础"
    if any(k in blob for k in ("监理", "招标代理", "勘察设计收费", "前期工作咨询收费", "建设成本管理")):
        return "04可研二类费收费依据"
    return "01编制通用基础"


def normalize_code(code: str) -> str:
    if not code:
        return ""
    s = clean_extracted_code(code)
    s = s.replace("（", "(").replace("）", ")").replace("〔", "[").replace("〕", "]")
    s = s.replace("—", "-").replace("–", "-").replace("－", "-").replace("／", "/")
    s = re.sub(r"\s+", "", s)
    return s.upper()


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_version_group(code_norm: str) -> str:
    cn = (code_norm or "").strip()
    if not cn or cn in ("-", "—"):
        return ""
    vg = re.sub(r"\([^)]*(?:修订|附件|年版|版|局部)[^)]*\)", "", cn)
    vg = re.sub(r"（[^）]*(?:修订|附件|年版|版|局部)[^）]*）", "", vg)
    vg = re.sub(r"\[[^\]]*(?:修订|附件|年版|版|局部)[^\]]*\]", "", vg)
    vg = re.sub(r"(?:20\d{2}年?(?:局部修订|修订版?)|附件\d+)$", "", vg)
    vg = re.sub(r"((?:19|20)\d{2})(?:-(?:19|20)\d{2})+$", r"\1", vg)
    return vg.strip()


def deterministic_standalone_id(code_norm: str, file_sha256: str, name: str = "") -> str:
    cn = (code_norm or "").strip()
    nm = clean_for_match(name) if name else ""
    if cn and cn not in ("-", "—"):
        seed = f"code:{cn}|name:{nm}|sha:{(file_sha256 or '')[:16]}"
        return "std-" + hashlib.md5(seed.encode("utf-8")).hexdigest()[:10]
    return "std-" + hashlib.md5(f"sha256:{file_sha256}".encode("utf-8")).hexdigest()[:10]


def excel_serial_to_date(val: str) -> str:
    if not val:
        return ""
    s = str(val).strip()
    if re.fullmatch(r"\d{5}", s):
        try:
            d = datetime(1899, 12, 30) + timedelta(days=int(s))
            return d.strftime("%Y-%m")
        except Exception:
            return s
    return s


def read_xlsx_rows(xlsx_path: str) -> List[List[str]]:
    ns = {
        "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }
    with zipfile.ZipFile(xlsx_path) as z:
        strings: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("s:si", ns):
                strings.append(
                    "".join(
                        t.text or ""
                        for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
                    )
                )
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels}
        first_sheet = wb.find(".//s:sheet", ns)
        if first_sheet is None:
            return []
        rid = first_sheet.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
        target = "xl/" + rel_map[rid].lstrip("/")
        if target.startswith("xl/xl/"):
            target = target[3:]
        ws = ET.fromstring(z.read(target))
        out: List[List[str]] = []
        for row in ws.findall(".//s:row", ns):
            cells: Dict[int, str] = {}
            max_col = 0
            for c in row.findall("s:c", ns):
                ref = c.attrib.get("r", "")
                col_letters = re.sub(r"\d+", "", ref)
                col_idx = 0
                for ch in col_letters:
                    col_idx = col_idx * 26 + (ord(ch.upper()) - ord("A") + 1)
                col_idx = max(0, col_idx - 1)
                max_col = max(max_col, col_idx)
                t = c.attrib.get("t")
                v = c.find("s:v", ns)
                is_el = c.find("s:is", ns)
                val = ""
                if t == "s" and v is not None and v.text is not None:
                    val = strings[int(v.text)]
                elif t == "inlineStr" and is_el is not None:
                    val = "".join(
                        x.text or ""
                        for x in is_el.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
                    )
                elif v is not None and v.text is not None:
                    val = v.text
                cells[col_idx] = val.strip()
            if any(cells.values()):
                out.append([cells.get(i, "") for i in range(max_col + 1)])
        return out


def detect_column_map(header: List[str]) -> Dict[str, int]:
    """Generic fuzzy header matcher so arbitrary client Excels work without hardcoded indices."""
    patterns = {
        "seq": ["序号", "编号", "no"],
        "category": ["标准大类", "大类", "类别"],
        "sub_category": ["标准子类", "子类", "专业"],
        "name": ["标准名称", "名称", "文件名称", "规范名称"],
        "code": ["标准号", "文号", "标准号/文号", "代号"],
        "issuer": ["发布单位", "发文单位", "部门", "发布机构"],
        "date": ["发布时间", "发布日期", "年份", "日期"],
        "effective_date": ["实施时间", "实施日期", "生效日期"],
        "status": ["现行状态", "状态", "效力"],
        "note": ["备注", "适用范围", "说明"],
    }
    col_map: Dict[str, int] = {}
    for idx, h in enumerate(header):
        hl = h.strip().lower()
        for field, keys in patterns.items():
            if field in col_map:
                continue
            if any(k in hl for k in keys):
                col_map[field] = idx
    return col_map


def parse_status(raw: str) -> str:
    s = (raw or "").strip()
    if "废止" in s or "失效" in s:
        return "repealed"
    if "部分" in s:
        return "partial"
    return "active"


def infer_region(name: str, note: str, issuer: str, code: str = "") -> str:
    # Local DBxx standards or explicit local names/issuers take precedence; avoid matching publisher city like "2015 北京"
    head = f"{name} {issuer} {code}"
    for prefix, norm_city in [
        ("DB11", "北京市"), ("DB31", "上海市"), ("DB12", "天津市"),
        ("DB44", "广东省"), ("DB33", "浙江省"), ("DB32", "江苏省"),
    ]:
        if prefix in (code or "").upper():
            return norm_city
    if any(k in head for k in ("GB", "JGJ", "CJJ", "SL", "国务院", "国家发展改革委", "住房和城乡建设部")):
        if not any(loc in f"{name} {issuer}" for loc in ("北京市", "上海市", "天津市", "重庆市", "广东省", "浙江省", "江苏省")):
            return "全国"
    text = f"{name} {note} {issuer}"
    for city, norm_city in [
        ("北京市", "北京市"), ("北京", "北京市"),
        ("上海市", "上海市"), ("上海", "上海市"),
        ("天津市", "天津市"), ("重庆市", "重庆市"),
        ("广东省", "广东省"), ("浙江省", "浙江省"), ("江苏省", "江苏省"),
    ]:
        if city in text:
            return norm_city
    return "全国"


def infer_industry(category: str, sub: str, name: str, rel_path: str = "", fallback_text: str = "") -> str:
    """Infer industry strictly by precedence: folder/rel_path > title(name) > category/sub > sanitized body fallback."""
    mapping = [
        ("医疗卫生", ["医疗卫生", "综合医院", "医院", "医疗", "卫生"]),
        ("养老服务", ["养老服务", "养老", "老年养护", "老年人照料", "老年"]),
        ("教育设施", ["教育设施", "中小学", "幼儿园", "教育", "学校"]),
        ("高校科研", ["科研设施", "高校", "科研建筑", "实验室", "大学", "科研"]),
        ("公共文化", ["公共文化", "博物馆", "图书馆", "档案馆", "文化馆"]),
        ("机关办公", ["机关办公", "党政机关", "办公用房"]),
        ("体育设施", ["体育设施", "全民健身", "体育"]),
        ("应急救援", ["应急救援", "消防站"]),
        ("水利", ["水利"]),
    ]
    # Strip editorial/preface organization lines from fallback_text so e.g. "参编单位：XX大学" never overrides hospital/school!
    clean_fb = ""
    if fallback_text:
        fb_lines = [
            ln for ln in str(fallback_text).splitlines()
            if not any(k in ln for k in ("主编单位", "参编单位", "起草单位", "编制单位", "起草人", "会同"))
        ]
        clean_fb = " ".join(fb_lines)

    tiers = [str(rel_path or ""), str(name or ""), f"{category} {sub}", clean_fb]
    for tier_txt in tiers:
        if not tier_txt.strip():
            continue
        for label, kws in mapping:
            if any(k in tier_txt for k in kws):
                return label
    all_primary = f"{rel_path} {name} {category} {sub}"
    if any(k in all_primary for k in ["建筑工程", "公共建筑", "抗震", "节能", "市政", "无障碍", "钢结构"]):
        return "建筑工程"
    return "通用"


def infer_investment(name: str, note: str) -> str:
    text = f"{name} {note}"
    if "政府投资" in text and "企业投资" not in text:
        return "政府投资"
    if "企业投资" in text or "核准" in text or "备案" in text or "项目申请报告" in text:
        return "企业投资"
    return "通用"


def infer_standard_role(
    category: str = "",
    sub_category: str = "",
    name: str = "",
    code: str = "",
    note: str = "",
    rel_path: str = "",
) -> str:
    primary = f"{category} {sub_category} {name} {code} {rel_path}"
    full = f"{primary} {note}"
    ref_kws = (
        "咨询师考试", "05咨询师", "注册咨询工程师", "考试大纲", "官方教材",
        "电子版教材", "历年真题", "模拟试卷", "继续教育", "职业资格",
        "考试实施办法", "人事考试网", "参考资料", "宏观经济政策与发展规划", "工程项目组织与管理", "决策与评价", "现代咨询方法与实务",
    )
    if any(k in full for k in ref_kws):
        return "reference_doc"
    if re.search(r"建标\s*\d+|建设标准|建设参考标准|办学条件标准|配置标准|配置指标", primary):
        return "scale_quota"
    cost_kws = (
        "收费", "计价", "取费", "市场调节价", "工程量清单", "工程量计算",
        "消耗量定额", "投资估算", "设计概算", "工程结算", "造价咨询",
        "造价鉴定", "建设成本", "基建财务", "基本建设财务", "竣工财务决算",
        "政府会计准则", "增值税", "城市基础设施建设费", "财务基准收益率",
        "经济评价方法与参数", "二类费", "计价格", "发改价格", "财建",
        "财税", "京标价协", "京计投资字", "CECA/GC", "TY01",
    )
    if any(k in primary for k in cost_kws):
        return "cost_basis"
    proc_kws = (
        "编写通用大纲", "编写参考大纲", "编写大纲", "通用文本", "格式文本",
        "政府投资条例", "核准和备案管理条例", "管理办法", "后评价",
        "社会稳定风险评估", "编制深度", "项目管理规范", "工程总承包管理规范",
        "条例",
    )
    if any(k in primary for k in proc_kws) or "1 编制通用基础" in category or "01编制通用基础" in rel_path:
        return "procedural"
    if any(k in full for k in cost_kws):
        return "cost_basis"
    return "tech_spec"


def infer_school_stage(name: str = "", note: str = "", rel_path: str = "") -> str:
    primary = f"{name} {rel_path}"
    for blob in (primary, note or ""):
        if any(k in blob for k in ("幼儿园", "托儿所")):
            return "幼儿园"
        if "完全中学" in blob:
            return "完全中学"
        if "九年一贯" in blob:
            return "九年一贯制"
        if "中小学" in blob:
            return "中小学"
        if "小学" in blob:
            return "小学"
        if "初中" in blob:
            return "初中"
        if "高中" in blob:
            return "高中"
        if any(k in blob for k in ("高校", "高等院校", "大学", "科研建筑")):
            return "高校"
    return "通用"


def infer_discipline(
    category: str = "",
    sub_category: str = "",
    name: str = "",
    note: str = "",
    rel_path: str = "",
) -> str:
    def _match(text: str) -> str:
        if any(k in text for k in ("造价", "工程量", "清单计价", "消耗量定额", "投资估算", "概算", "结算", "收费", "计价", "取费", "财务", "建设成本", "增值税", "基准收益率", "经济评价", "基础设施建设费", "二类费", "计价格", "发改价格", "财建", "财税", "京标价协")):
            return "投资造价"
        if any(k in text for k in ("防火", "消防", "消火栓", "喷淋", "灭火")):
            return "消防"
        if any(k in text for k in ("结构", "抗震", "地基基础", "荷载", "混凝土", "砌体", "钢结构", "加固", "人防")):
            return "结构"
        if any(k in text for k in ("给水", "排水", "节水", "雨水", "中水", "污水")):
            return "给排水"
        if any(k in text for k in ("暖通", "供暖", "通风", "空调", "空气调节", "供热", "燃气")):
            return "暖通"
        if any(k in text for k in ("电气", "供配电", "照明", "智能化", "弱电", "防雷")):
            return "电气"
        if any(k in text for k in ("节能", "绿色建筑", "绿建", "近零能耗", "可再生能源", "建筑环境")):
            return "节能绿建"
        if any(k in text for k in ("室外工程", "总图", "海绵城市")):
            return "室外工程"
        if any(k in text for k in ("民用建筑设计统一标准", "民用建筑通用规范", "建筑设计规范", "建筑设计标准", "建筑模数", "建筑制图", "无障碍", "建设标准", "办学条件", "施工质量控制", "工程总承包", "项目管理")):
            return "建筑"
        if any(k in text for k in ("可行性研究", "大纲", "项目申请报告", "政府投资条例", "核准和备案", "咨询", "后评价", "稳评", "编制深度", "05咨询师")):
            return "综合"
        return ""

    res = _match(f"{sub_category} {name} {rel_path}")
    if res:
        return res
    res2 = _match(f"{category} {note}")
    return res2 or "通用"


def infer_region_level(region: str = "", name: str = "", issuer: str = "", code: str = "") -> str:
    head = f"{region} {name} {issuer} {code}"
    head_u = head.upper()
    if any(k in head for k in ("朝阳区", "海淀区", "东城区", "西城区", "丰台区", "石景山区", "通州区", "顺义区", "昌平区", "大兴区", "房山区", "浦东新区", "虹口区", "将台乡", "区发改委", "区教委", "区规自", "深圳市", "广州市", "苏州市", "杭州市", "南京市")):
        return "municipal_district"
    if any(p in head_u for p in ("DB11", "DB31", "DB12", "DB50", "DB44", "DB33", "DB32")) or any(
        k in head for k in ("京教建", "京人防发", "京标价协", "京计投资字", "京财税", "京价协", "北京市", "上海市", "天津市", "重庆市", "省")
    ) or (region and region not in ("全国", "")):
        return "provincial"
    return "national"


REPORT_REJECT_MSG = "检测到可行性研究报告文档（非标准规范），标准库仅支持规范/法规/定额/取费依据，请从「历史报告」入口导入"
_REPORT_TITLE_ALLOW_KWS = (
    "大纲", "编写", "通用文本", "指南", "收费", "管理条例", "办法",
    "说明", "台账", "依据", "规范", "标准", "规程", "规定", "通则", "定额", "教材",
)
_REPORT_CONTENT_MARKERS = (
    "可行性研究报告",
    "项目背景和建设必要性",
    "项目需求分析与产出方案",
    "项目选址与要素保障",
    "项目建设方案",
    "项目运营方案",
    "项目投融资与财务方案",
    "研究结论及建议",
    "编制单位",
    "申报单位",
)
_STANDARD_HEADER_MARKERS = (
    "中华人民共和国国家标准",
    "中华人民共和国行业标准",
    "北京市地方标准",
    "国家发展和改革委员会",
    "国家发展改革委令",
    "国务院令",
    "发布公告",
    "住房和城乡建设部公告",
    "住房城乡建设部公告",
    "工程建设标准",
    "中国工程建设标准化协会标准",
)


def _read_front_text_for_report_check(file_path: str, max_chars: int = 8000) -> str:
    p = Path(file_path)
    ext = p.suffix.lower()
    try:
        if not p.exists() or not p.is_file() or p.stat().st_size == 0:
            return ""
        if ext == ".docx":
            W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            with zipfile.ZipFile(p) as z:
                if "word/document.xml" not in z.namelist():
                    return ""
                doc = ET.fromstring(z.read("word/document.xml"))
                parts = []
                total = 0
                for para in doc.findall(f".//{W}p"):
                    t = "".join(x.text or "" for x in para.findall(f".//{W}t")).strip()
                    if t:
                        parts.append(t)
                        total += len(t)
                        if total >= max_chars:
                            break
                return "\n".join(parts)[:max_chars]
        if ext == ".pdf":
            proc = subprocess.run(["pdftotext", "-f", "1", "-l", "4", str(p), "-"], capture_output=True, text=True, timeout=10, check=False)
            return (proc.stdout or "")[:max_chars]
        if ext == ".ofd":
            return _extract_ofd_text(p, max_chars=max_chars)
    except Exception:
        return ""
    return ""


_GUIDELINE_CONTENT_MARKERS = (
    "编写通用大纲",
    "编写参考大纲",
    "通用大纲",
    "参考大纲",
    "编写大纲",
    "编制大纲",
    "编写说明",
    "通用文本",
    "收费标准",
    "管理办法",
    "管理条例",
    "暂行规定",
    "发改投资规",
    "行政规范性文件",
)


def detect_feasibility_report_file(file_path: str) -> Tuple[bool, str]:
    p = Path(file_path)
    stem = p.stem
    stem_is_guideline = any(k in stem for k in _REPORT_TITLE_ALLOW_KWS)
    fname_report = ("可行性研究报告" in stem or "可研" in stem) and not stem_is_guideline

    front_text = _read_front_text_for_report_check(file_path, max_chars=8000)
    front_head = front_text[:800]
    marker_hits = sum(1 for m in _REPORT_CONTENT_MARKERS if m in front_text)
    has_std_header = any(m in front_text for m in _STANDARD_HEADER_MARKERS)
    has_guideline_head = any(m in front_head for m in _GUIDELINE_CONTENT_MARKERS) or (
        "印发" in front_head and "通知" in front_head
    )
    has_project_cover = any(
        m in front_text[:1500] for m in ("申报单位：", "申报单位:", "编制单位：", "编制单位:")
    )
    cover_code = _extract_own_code_from_front(p.name, front_text[:600]) if front_text else ""

    if fname_report:
        if (has_std_header and cover_code) or (has_guideline_head and not has_project_cover):
            return False, ""
        return True, REPORT_REJECT_MSG

    if stem_is_guideline and not has_project_cover:
        return False, ""

    if has_std_header or (has_guideline_head and not has_project_cover):
        return False, ""

    if marker_hits >= 3:
        return True, REPORT_REJECT_MSG
    return False, ""


def infer_superseded(
    note: str,
    status: str,
    own_code_norm: str = "",
    name: str = "",
    code: str = "",
    active_ledger_codes: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    superseded = ""
    note_s = note or ""
    if status in ("repealed", "partial"):
        for m in SUPERSEDE_RE.finditer(note_s):
            cand = clean_extracted_code(m.group(1))
            if own_code_norm and normalize_code(cand) == own_code_norm:
                continue
            superseded = cand
            break
        if not superseded:
            m_head = re.match(r"^\s*(?:原)?(" + CODE_RE.pattern + r")", note_s)
            if m_head:
                cand = clean_extracted_code(m_head.group(1))
                if not own_code_norm or normalize_code(cand) != own_code_norm:
                    superseded = cand
        if not superseded and any(k in note_s for k in ("放开", "市场调节价", "废止本规范", "执行", "替代", "代替")):
            for m_any in CODE_RE.finditer(note_s):
                cand = clean_extracted_code(m_any.group(0))
                cn = normalize_code(cand)
                if own_code_norm and cn == own_code_norm:
                    continue
                if len(cn) >= 6:
                    superseded = cand
                    break
        if (
            status == "repealed"
            and not superseded
            and ("市场调节价" in note_s or "放开" in note_s)
            and ("收费" in (name or "") or "计价格" in (code or "") or "发改价格" in (code or ""))
        ):
            ledger_299 = (active_ledger_codes or {}).get("发改价格[2015]299号")
            superseded = ledger_299 or "发改价格〔2015〕299号"

    wording = ""
    if status == "repealed":
        wording = (
            f"严禁将本废止文件作为新建项目实施与计费依据；涉及对应事项应改引现行替代规范"
            f"（{superseded or '最新现行标准'}）。"
        )
    elif status == "partial":
        wording = (
            f"强制性条文执行上位现行通用规范（{superseded or '对应通用规范'}），"
            f"未被覆盖的非强制技术细则可配套参照本标准。"
        )
    return superseded, wording


def build_code_aliases(code: str) -> List[str]:
    if not code or code in ("—", "-"):
        return []
    aliases = {code.strip()}
    c = clean_extracted_code(code)
    if c:
        aliases.add(c)
    aliases.add(c.replace("〔", "[").replace("〕", "]"))
    aliases.add(c.replace("〔", "（").replace("〕", "）"))
    aliases.add(c.replace("—", "-").replace("–", "-"))
    aliases.add(re.sub(r"\s+", "", c))
    base = re.sub(r"[（(][^）)]*[）)]", "", c).strip()
    if base and len(base) >= 5:
        aliases.add(base)
        aliases.add(re.sub(r"\s+", "", base))
    return sorted(a for a in aliases if len(a) >= 4)


def clean_for_match(s: str) -> str:
    s = re.sub(r"^\d+[\.．、\s]+", "", s)
    s = re.sub(r"（.*?）|\(.*?\)|《|》|【|】", "", s)
    s = re.sub(r"\.(pdf|ofd|doc|docx|xlsx)$", "", s, flags=re.I)
    s = re.sub(r"[\s_\-—·,，。:：]+", "", s)
    return s.lower()


def _format_ymd(y: str, m: str, d: str) -> str:
    try:
        yi = int(y)
        mi = int(m)
        di = int(d)
        if 1950 <= yi <= 2099 and 1 <= mi <= 12 and 1 <= di <= 31:
            return f"{yi:04d}-{mi:02d}-{di:02d}"
    except Exception:
        pass
    return ""


def _clean_doc_title(file_name: str) -> str:
    stem = Path(file_name).stem
    t = re.sub(r"^\d+[\.．、\s]+", "", stem)
    t = re.sub(r"^(?:已废止|废止|现行)[-_—\s]*", "", t).strip()
    # Collapse spurious single spaces between CJK characters (e.g. "总 图 制 图 标 准" -> "总图制图标准")
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", t)
    return t or stem


def _extract_dates_and_issuer(front_text: str, tail_text: str) -> Dict[str, str]:
    blob = f"{front_text}\n{tail_text}"
    publish_date = ""
    effective_date = ""
    issuer = ""

    # 1. Explicit labeled publish / effective dates
    for pat in (
        r"(?:发布日期|成文日期|公布日期)[：:\s]*(\d{4})\s*[-年/\.]\s*(\d{1,2})\s*[-月/\.]\s*(\d{1,2})\s*日?",
        r"(\d{4})\s*[-年/\.]\s*(\d{1,2})\s*[-月/\.]\s*(\d{1,2})\s*日?\s*(?:发布|公布|印发)",
    ):
        m = re.search(pat, blob)
        if m:
            publish_date = _format_ymd(m.group(1), m.group(2), m.group(3))
            if publish_date:
                break

    # Announcement / decree footer date (e.g. "总理 李克强 2016年11月30日" or "中华人民共和国住房和城乡建设部\n2015 年 2 月 2 日")
    if not publish_date:
        m_pub2 = re.search(
            r"(?:住房和城乡建设部|国务院|总理|国家发展改革委|财政部|发展改革委)[\s\S]{0,60}?(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日",
            front_text,
        )
        if m_pub2:
            publish_date = _format_ymd(m_pub2.group(1), m_pub2.group(2), m_pub2.group(3))

    for pat in (
        r"自\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*起\s*(?:施行|实施)",
        r"(?:施行日期|实施日期)[：:\s]*(\d{4})\s*[-年/\.]\s*(\d{1,2})\s*[-月/\.]\s*(\d{1,2})\s*日?",
        r"(\d{4})\s*[-年/\.]\s*(\d{1,2})\s*[-月/\.]\s*(\d{1,2})\s*日?\s*(?:实施|施行)",
    ):
        m = re.search(pat, blob)
        if m:
            effective_date = _format_ymd(m.group(1), m.group(2), m.group(3))
            if effective_date:
                break

    # 2. Issuer extraction from front pages
    front_head = front_text[:3500]
    issuers: List[str] = []
    if "中华人民共和国国务院令" in front_head or "国务院第" in front_head:
        issuers.append("国务院")
    if "住房和城乡建设部" in front_head or "住房城乡建设部" in front_head:
        issuers.append("中华人民共和国住房和城乡建设部")
    if "国家质量监督检验检疫总局" in front_head and "联合发布" in front_head:
        issuers.append("国家质量监督检验检疫总局")
    if "国家市场监督管理总局" in front_head and "联合发布" in front_head:
        issuers.append("国家市场监督管理总局")
    if "国家发展改革委" in blob or "国家发展和改革委员会" in blob or "项目申请报告通用文本" in blob:
        if "国家发展改革委" not in issuers:
            issuers.append("国家发展改革委")
    if issuers:
        issuer = "、".join(dict.fromkeys(issuers))

    return {
        "publish_date": publish_date,
        "effective_date": effective_date,
        "issuer": issuer,
    }


def _extract_own_code_from_front(file_name: str, front_text: str) -> str:
    m_fn = CODE_RE.search(file_name)
    if m_fn:
        return clean_extracted_code(m_fn.group(0))

    # Inspect only cover/title/announcement before "前言" / "目次" / "一、编写" to avoid stealing referenced codes
    header_slice = front_text[:2800]
    for stop_kw in ("前\n", "前 言", "目次", "一、编写", "参照《"):
        idx = header_slice.find(stop_kw)
        if idx > 80:
            header_slice = header_slice[:idx]
            break

    # Prioritize explicit "编号为 GB xxx" or Decree line
    m_explicit = re.search(
        r"(?:编号为|标准编号[：:]?)\s*(" + CODE_RE.pattern + r")",
        header_slice,
    )
    if m_explicit:
        return clean_extracted_code(m_explicit.group(1))

    m_front = CODE_RE.search(header_slice)
    if m_front:
        return clean_extracted_code(m_front.group(0))
    return ""


def _extract_supersedes_from_front(front_text: str, own_code_norm: str) -> str:
    found: List[str] = []
    # Match phrases like: 原《公共建筑节能设计标准》GB 50189-2005 同时废止
    for m in re.finditer(
        r"(?:原《[^》\n]{2,60}》\s*|替代\s*|代替\s*)(" + CODE_RE.pattern + r")\s*(?:同时废止|予以废止|废止)",
        front_text,
    ):
        c = clean_extracted_code(m.group(1))
        cn = normalize_code(c)
        if c and cn != own_code_norm and c not in found:
            found.append(c)
    # Also match "代替 GB 50189-2005" in foreword/cover
    if not found:
        for m in re.finditer(r"代替\s*(" + CODE_RE.pattern + r")", front_text):
            c = clean_extracted_code(m.group(1))
            cn = normalize_code(c)
            if c and cn != own_code_norm and c not in found:
                found.append(c)
    return "、".join(found)


def extract_standard_bundle(
    file_path: str,
    rel_path: str = "",
    use_ai: bool = True,
    extract_rules: bool = True,
    extractor_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    p = Path(file_path)
    file_name = p.name
    sha256 = compute_sha256(file_path)
    clean_title = _clean_doc_title(file_name)
    category = "行业工艺专项建筑标准" if "06行业工艺专项建筑标准" in rel_path else "标准规范原件"
    sub_category = p.parent.name
    pre_role = infer_standard_role(category, sub_category, clean_title, "", "", rel_path)
    pre_extract_rules = bool(extract_rules) and (pre_role not in ("procedural", "reference_doc"))

    priority_kws: Optional[Tuple[str, ...]] = None
    if extractor_cfg and (extractor_cfg.get("rules") or {}).get("clause"):
        kws_list: List[str] = []
        for cr in (extractor_cfg.get("rules") or {}).get("clause") or []:
            if not isinstance(cr, dict) or cr.get("enabled") is False:
                continue
            for w in cr.get("when") or []:
                if w.get("subject") in ("clause_text", "条文文本") and w.get("op") in ("contains_any", "包含任一"):
                    for v in w.get("values") or []:
                        if v and str(v) not in kws_list:
                            kws_list.append(str(v))
        if kws_list:
            priority_kws = tuple(kws_list)

    page_count = 0
    ocr_used = False
    front_text = ""
    tail_text = ""
    targeted_pages: List[Dict[str, Any]] = []
    pages_text: Dict[int, str] = {}

    if file_name.lower().endswith(".pdf"):
        if pre_extract_rules:
            ext = extract_targeted_sections(file_path, max_pages=20, include_vision_ocr=use_ai, priority_keywords=priority_kws)
        else:
            ext = extract_pdf_front_and_tail(file_path, front_pages=6, tail_pages=2, use_vision=use_ai)
        page_count = int(ext.get("page_count") or 0)
        ocr_used = bool(ext.get("ocr_used") or ext.get("vision_used"))
        front_text = ext.get("front_text") or ""
        tail_text = ext.get("tail_text") or ""
        targeted_pages = ext.get("targeted_pages") or []
        pages_text = ext.get("pages_text") or {}
    elif file_name.lower().endswith(".docx"):
        prev = extract_file_preview(file_path, max_chars=5000)
        front_text = prev.get("text") or ""
        if front_text:
            targeted_pages = [{"page": 1, "text": front_text, "reasons": ["DOCX正文"]}]
            pages_text = {1: front_text}

    code_raw = _extract_own_code_from_front(file_name, front_text)
    meta_re = _extract_dates_and_issuer(front_text, tail_text)
    publish_date = meta_re["publish_date"]
    effective_date = meta_re["effective_date"]
    issuer = meta_re["issuer"]

    code_norm_tmp = normalize_code(code_raw)
    supersedes = _extract_supersedes_from_front(front_text, code_norm_tmp)

    f_status = (
        "repealed"
        if ("废止" in file_name or "失效" in file_name)
        else ("partial" if "部分现行" in file_name else "active")
    )
    superseded_by, recommended_wording = infer_superseded(file_name, f_status, code_norm_tmp)
    industry = infer_industry(category, sub_category, clean_title, f"{sub_category} {rel_path}".strip(), fallback_text=front_text[:600])
    region = infer_region(clean_title, "", issuer, code_raw)
    investment = infer_investment(f"{clean_title} {front_text[:800]}", "")
    applicable_chapters: List[str] = []
    summary = ""

    # AI metadata fallback when code / issuer / dates / summary are incomplete
    need_ai_meta = use_ai and (
        not code_raw
        or not issuer
        or not publish_date
        or not effective_date
        or not summary
    )
    if need_ai_meta:
        img_paths: List[str] = []
        if file_name.lower().endswith(".pdf") and (not code_raw or ocr_used):
            with tempfile.TemporaryDirectory(prefix="feasi_meta_img_") as tmp_dir:
                rendered = _render_pages_to_dir(file_path, [1, 2, 3], tmp_dir, dpi=150)
                img_paths = [str(rendered[k]) for k in sorted(rendered)]
                ai_meta = infer_standard_metadata_with_ai(
                    file_name, f"{front_text}\n{tail_text}", image_paths=img_paths
                )
        else:
            ai_meta = infer_standard_metadata_with_ai(
                file_name, f"{front_text}\n{tail_text}", image_paths=None
            )

        if ai_meta:
            ai_code = clean_extracted_code(ai_meta.get("code") or "")
            if not code_raw and ai_code and ai_code not in ("—", "-"):
                code_raw = ai_code
            if not issuer and ai_meta.get("issuer"):
                issuer = str(ai_meta["issuer"]).strip()
            if not publish_date and ai_meta.get("publish_date"):
                publish_date = str(ai_meta["publish_date"]).strip()
            if not effective_date and ai_meta.get("effective_date"):
                effective_date = str(ai_meta["effective_date"]).strip()
            if not supersedes and ai_meta.get("supersedes"):
                cand_sup = clean_extracted_code(str(ai_meta["supersedes"]))
                if cand_sup and cand_sup != "—" and normalize_code(cand_sup) != normalize_code(code_raw):
                    supersedes = cand_sup
            if ai_meta.get("applicable_chapters"):
                applicable_chapters = list(ai_meta["applicable_chapters"])
            if ai_meta.get("summary"):
                summary = str(ai_meta["summary"]).strip()[:300]
            if ai_meta.get("investment_type") and investment == "通用":
                investment = str(ai_meta["investment_type"]).strip()
            if ai_meta.get("industry") and industry == "通用":
                industry = str(ai_meta["industry"]).strip()
            if ai_meta.get("region") and region == "全国":
                region = str(ai_meta["region"]).strip()

    code_raw = clean_extracted_code(code_raw) or "—"
    code_norm = normalize_code(code_raw)
    if f_status in ("repealed", "partial") and normalize_code(superseded_by) == code_norm:
        superseded_by, recommended_wording = infer_superseded(file_name, f_status, code_norm)

    standard_role = infer_standard_role(category, sub_category, clean_title, code_raw, "", rel_path)
    school_stage = infer_school_stage(clean_title, "", rel_path)
    discipline = infer_discipline(category, sub_category, clean_title, "", rel_path)
    region_level = infer_region_level(region, clean_title, issuer, code_raw)
    version_group = compute_version_group(code_norm)
    sid = deterministic_standalone_id(code_norm, sha256, clean_title)

    # Rule extraction (R2): skip AI rule extraction for procedural/reference_doc
    ai_rules: List[Dict[str, Any]] = []
    ai_warnings: List[str] = []
    effective_extract_rules = bool(extract_rules) and (standard_role not in ("procedural", "reference_doc"))
    if use_ai and effective_extract_rules and targeted_pages:
        rules_res = extract_standard_rules_with_ai(
            {
                "name": clean_title,
                "code": code_raw,
                "issuer": issuer,
                "status": f_status,
                "supersedes": supersedes,
            },
            targeted_pages,
            use_vision_for_tables=False,  # pdf_extractor already applied Vision OCR to dense tables
        )
        ai_rules = rules_res.get("params") or []
        ai_warnings = rules_res.get("warnings") or []
        if not summary and rules_res.get("summary"):
            summary = str(rules_res["summary"]).strip()[:300]
        for ch in rules_res.get("applicable_chapters") or []:
            if ch not in applicable_chapters:
                applicable_chapters.append(ch)

    return {
        "id": sid,
        "name": clean_title,
        "code": code_raw,
        "code_norm": code_norm,
        "code_aliases": build_code_aliases(code_raw),
        "category": category,
        "sub_category": sub_category,
        "industry": industry,
        "region": region,
        "investment_type": investment,
        "issuer": issuer,
        "publish_date": publish_date,
        "effective_date": effective_date,
        "status": f_status,
        "superseded_by": superseded_by,
        "supersedes": supersedes,
        "recommended_wording": recommended_wording,
        "applicable_chapters": applicable_chapters,
        "summary": summary,
        "raw_note": f"本标准废止旧版 {supersedes}" if supersedes else "",
        "standard_role": standard_role,
        "school_stage": school_stage,
        "discipline": discipline,
        "region_level": region_level,
        "version_group": version_group,
        "file_path": str(p),
        "file_sha256": sha256,
        "page_count": page_count,
        "ocr_used": 1 if ocr_used else 0,
        "ai_rules": ai_rules,
        "ai_warnings": ai_warnings,
        "pages_text": pages_text,
    }


def apply_repeal_backfill(
    conn,
    new_std_id: str,
    new_code: str,
    new_code_norm: str,
    supersedes_raw: str,
    now: str,
) -> int:
    """Bidirectional repeal backfill:
    1) If new_std declares supersedes (e.g. GB 50189-2005), mark any matching unlocked old row as repealed.
    2) If an existing unlocked active row in DB already declares it supersedes new_std, mark new_std as repealed.
    """
    updated = 0
    # Forward direction: new_std supersedes old_codes
    if supersedes_raw and new_code and new_code != "—":
        old_codes = [clean_extracted_code(m.group(0)) for m in CODE_RE.finditer(supersedes_raw)]
        old_norms = {normalize_code(c) for c in old_codes if normalize_code(c) and normalize_code(c) != new_code_norm}
        if old_norms:
            rows = conn.execute(
                "SELECT id, code_norm, code_aliases_json, manual_locked FROM standards WHERE id != ?",
                (new_std_id,),
            ).fetchall()
            for r in rows:
                if r["manual_locked"]:
                    continue
                aliases = {normalize_code(a) for a in json.loads(r["code_aliases_json"] or "[]")}
                if r["code_norm"] in old_norms or (aliases & old_norms):
                    wording = f"严禁将本废止文件作为新建项目实施与计费依据；应改引现行替代规范 {new_code}。"
                    conn.execute(
                        """
                        UPDATE standards
                        SET status='repealed', superseded_by=?, recommended_wording=?, updated_at=?
                        WHERE id=?
                        """,
                        (new_code, wording, now, r["id"]),
                    )
                    conn.execute(
                        "UPDATE standard_params SET effective_status='repealed', updated_at=? WHERE standard_id=?",
                        (now, r["id"]),
                    )
                    updated += 1

    # Reverse direction: check if any existing standard in DB supersedes new_std
    if new_code_norm and new_code_norm not in ("-", "—"):
        cur = conn.execute("SELECT manual_locked, status FROM standards WHERE id=?", (new_std_id,)).fetchone()
        if cur and not cur["manual_locked"]:
            others = conn.execute(
                "SELECT id, code, supersedes FROM standards WHERE id != ? AND supersedes != ''",
                (new_std_id,),
            ).fetchall()
            for o in others:
                o_sups = {normalize_code(m.group(0)) for m in CODE_RE.finditer(o["supersedes"] or "")}
                if new_code_norm in o_sups and o["code"] and o["code"] != "—":
                    wording = f"严禁将本废止文件作为新建项目实施与计费依据；应改引现行替代规范 {o['code']}。"
                    conn.execute(
                        """
                        UPDATE standards
                        SET status='repealed', superseded_by=?, recommended_wording=?, updated_at=?
                        WHERE id=?
                        """,
                        (o["code"], wording, now, new_std_id),
                    )
                    conn.execute(
                        "UPDATE standard_params SET effective_status='repealed', updated_at=? WHERE standard_id=?",
                        (now, new_std_id),
                    )
                    updated += 1
                    break
    return updated


def _upsert_standalone_bundle(conn, bundle: Dict[str, Any], seq: int, now: str) -> None:
    sid = bundle["id"]
    fpath = bundle["file_path"]
    fsha = bundle["file_sha256"]

    # Clean up any legacy duplicate rows pointing to the same physical file or sha256 under an old ID
    legacy_rows = conn.execute(
        "SELECT id, manual_locked FROM standards WHERE id != ? AND (file_path = ? OR (file_sha256 != '' AND file_sha256 = ?))",
        (sid, fpath, fsha),
    ).fetchall()
    for lr in legacy_rows:
        if not lr["manual_locked"]:
            conn.execute("DELETE FROM standard_params WHERE standard_id=?", (lr["id"],))
            conn.execute("DELETE FROM standards WHERE id=?", (lr["id"],))

    existing = conn.execute("SELECT manual_locked FROM standards WHERE id=?", (sid,)).fetchone()
    is_locked = bool(existing and existing["manual_locked"])

    if is_locked:
        conn.execute(
            """
            UPDATE standards
            SET file_path=?, file_linked=1, file_sha256=?, page_count=?, ocr_used=?, updated_at=?
            WHERE id=?
            """,
            (fpath, fsha, bundle["page_count"], bundle["ocr_used"], now, sid),
        )
    else:
        conn.execute(
            """
            INSERT INTO standards (
                id, seq, name, code, code_norm, code_aliases_json,
                category, sub_category, industry, region, investment_type,
                issuer, publish_date, effective_date, status, superseded_by, supersedes,
                recommended_wording, applicable_chapters_json, summary, raw_note,
                standard_role, school_stage, discipline, region_level, version_group,
                folder_path, owner_user,
                file_path, file_linked, source_mode, file_sha256, page_count, ocr_used,
                manual_locked, refined, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'standalone', ?, ?, ?, 0, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                code=excluded.code,
                code_norm=excluded.code_norm,
                code_aliases_json=excluded.code_aliases_json,
                category=excluded.category,
                sub_category=excluded.sub_category,
                industry=excluded.industry,
                region=excluded.region,
                investment_type=excluded.investment_type,
                issuer=excluded.issuer,
                publish_date=excluded.publish_date,
                effective_date=excluded.effective_date,
                status=excluded.status,
                superseded_by=excluded.superseded_by,
                supersedes=excluded.supersedes,
                recommended_wording=excluded.recommended_wording,
                applicable_chapters_json=excluded.applicable_chapters_json,
                summary=excluded.summary,
                raw_note=excluded.raw_note,
                standard_role=excluded.standard_role,
                school_stage=excluded.school_stage,
                discipline=excluded.discipline,
                region_level=excluded.region_level,
                version_group=excluded.version_group,
                folder_path=CASE WHEN excluded.folder_path != '' THEN excluded.folder_path ELSE standards.folder_path END,
                owner_user=CASE WHEN excluded.owner_user != '' THEN excluded.owner_user ELSE standards.owner_user END,
                file_path=excluded.file_path,
                file_linked=1,
                source_mode='standalone',
                file_sha256=excluded.file_sha256,
                page_count=excluded.page_count,
                ocr_used=excluded.ocr_used,
                refined=CASE WHEN excluded.refined=1 THEN 1 ELSE standards.refined END,
                updated_at=excluded.updated_at
            """,
            (
                sid,
                seq,
                bundle["name"],
                bundle["code"],
                bundle["code_norm"],
                json.dumps(bundle["code_aliases"], ensure_ascii=False),
                bundle["category"],
                bundle["sub_category"],
                bundle["industry"],
                bundle["region"],
                bundle["investment_type"],
                bundle["issuer"],
                bundle["publish_date"],
                bundle["effective_date"],
                bundle["status"],
                bundle["superseded_by"],
                bundle["supersedes"],
                bundle["recommended_wording"],
                json.dumps(bundle["applicable_chapters"], ensure_ascii=False),
                bundle["summary"],
                bundle["raw_note"],
                bundle.get("standard_role", "tech_spec"),
                bundle.get("school_stage", "通用"),
                bundle.get("discipline", "通用"),
                bundle.get("region_level", "national"),
                bundle.get("version_group", ""),
                bundle.get("folder_path", ""),
                bundle.get("owner_user", ""),
                fpath,
                fsha,
                bundle["page_count"],
                bundle["ocr_used"],
                1 if bundle["ai_rules"] else 0,
                now,
            ),
        )
        if bundle.get("folder_path"):
            ensure_folder_chain(conn, "standard", "standard", "", "", bundle["folder_path"])

    # Always purge legacy placeholder rows & unconfirmed tier1 rows before writing clean params
    conn.execute("DELETE FROM standard_params WHERE standard_id=? AND param_key='原件来源'", (sid,))
    conn.execute("DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier1' AND confirmed=0", (sid,))

    pages_text = bundle.get("pages_text") or {}
    has_file = bool(fpath and Path(fpath).exists())

    def _find_t1_page_and_excerpt(needles: List[str], fallback_excerpt: str) -> Tuple[int, str]:
        if pages_text and isinstance(pages_text, dict):
            for pno in sorted(pages_text.keys(), key=lambda x: int(x)):
                ptxt = str(pages_text.get(pno) or "")
                for nd in needles:
                    if nd and nd in ptxt:
                        idx = ptxt.find(nd)
                        snip = ptxt[max(0, idx - 40) : min(len(ptxt), idx + 180)].strip()
                        return max(1, int(pno)), snip or fallback_excerpt
            return 1, fallback_excerpt
        return (1 if has_file else 0), fallback_excerpt

    t1_rows = []
    if bundle["status"] == "repealed":
        sp, ex = _find_t1_page_and_excerpt(["废止", "失效", bundle.get("superseded_by", "")], Path(fpath).name)
        t1_rows.append(
            (
                "正文引用门禁",
                "repeal_notice",
                "禁止作为新建项目计费/执行依据（自动拦截）",
                "",
                "",
                "效力状态机",
                bundle["applicable_chapters"],
                "可研编制",
                "repealed",
                ex,
                1,
                sp,
            )
        )
    if bundle["supersedes"]:
        first_sup = re.split(r"[、，,\s]+", bundle["supersedes"])[0]
        sp, ex = _find_t1_page_and_excerpt([first_sup, "同时废止", "代替"], Path(fpath).name)
        t1_rows.append(
            (
                "废止旧版关系",
                "repeal_notice",
                f"本标准实施后，废止或替代旧版：{bundle['supersedes']}",
                "",
                "",
                "发布公告",
                bundle["applicable_chapters"],
                "可研编制",
                bundle["status"],
                ex,
                1,
                sp,
            )
        )
    if bundle["region"] != "全国":
        sp, ex = _find_t1_page_and_excerpt([bundle["region"], "适用范围"], Path(fpath).name)
        t1_rows.append(
            (
                "地域适用边界",
                "scope_boundary",
                f"仅限{bundle['region']}项目引用，外省市项目禁引",
                "",
                "",
                "地域规则",
                bundle["applicable_chapters"],
                "可研编制",
                bundle["status"],
                ex,
                1,
                sp,
            )
        )

    for pi, (pk, ptype, pv, nlim, unit, cl, chaps, stage, eff, ex, cf, spage) in enumerate(t1_rows):
        pid = f"{sid}-t1-{pi}"
        existing_cf = conn.execute("SELECT confirmed, source_page FROM standard_params WHERE id=?", (pid,)).fetchone()
        if existing_cf and existing_cf["confirmed"] == 1:
            if int(existing_cf["source_page"] or 0) <= 0 and spage > 0:
                conn.execute("UPDATE standard_params SET source_page=? WHERE id=?", (spage, pid))
            continue
        conn.execute(
            """
            INSERT OR REPLACE INTO standard_params (
                id, standard_id, param_key, param_type, param_val,
                numeric_limit, unit, clause_ref, applicable_chapters_json,
                applicable_stage, effective_status, excerpt, source_page,
                confirmed, source_tier, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'tier1', ?)
            """,
            (
                pid, sid, pk, ptype, pv, nlim, unit, cl,
                json.dumps(chaps, ensure_ascii=False), stage, eff, ex, int(spage or 0), cf, now,
            ),
        )

    if bundle["ai_rules"]:
        conn.execute(
            "DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier3_ai' AND confirmed=0",
            (sid,),
        )
        for idx, p in enumerate(bundle["ai_rules"]):
            pid = f"{sid}-ai-{idx}"
            existing_cf = conn.execute("SELECT confirmed FROM standard_params WHERE id=?", (pid,)).fetchone()
            if existing_cf and existing_cf["confirmed"] == 1:
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO standard_params (
                    id, standard_id, param_key, param_type, param_val,
                    numeric_limit, unit, clause_ref, applicable_chapters_json,
                    applicable_stage, effective_status, excerpt, source_page,
                    confirmed, source_tier, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'tier3_ai', ?)
                """,
                (
                    pid,
                    sid,
                    p["param_key"],
                    p["param_type"],
                    p["param_val"],
                    p["numeric_limit"],
                    p["unit"],
                    p["clause_ref"],
                    json.dumps(p["applicable_chapters"], ensure_ascii=False),
                    p["applicable_stage"],
                    p["effective_status"],
                    p["excerpt"],
                    int(p["source_page"] or 0),
                    now,
                ),
            )


def scan_standard_files(root_dir: str) -> List[Dict[str, Any]]:
    files: List[Dict[str, Any]] = []
    root = Path(root_dir)
    if not root.exists():
        return files
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if p.name.startswith(".") or p.suffix.lower() not in (".pdf", ".ofd", ".doc", ".docx"):
            continue
        rel = str(p.relative_to(root))
        m = CODE_RE.search(p.name)
        files.append(
            {
                "file_path": str(p),
                "rel_path": rel,
                "file_name": p.name,
                "clean_name": clean_for_match(p.name),
                "detected_code": normalize_code(m.group(0)) if m else "",
                "file_size": p.stat().st_size,
                "parent": p.parent.name,
            }
        )
    return files


def _title_similarity(a: str, b: str) -> float:
    ca = clean_for_match(a)
    cb = clean_for_match(b)
    if not ca or not cb:
        return 0.0
    if ca == cb:
        return 1.0
    if ca in cb or cb in ca:
        return min(len(ca), len(cb)) / max(len(ca), len(cb))
    bigrams_a = {ca[i : i + 2] for i in range(len(ca) - 1)} if len(ca) >= 2 else {ca}
    bigrams_b = {cb[i : i + 2] for i in range(len(cb) - 1)} if len(cb) >= 2 else {cb}
    if not bigrams_a or not bigrams_b:
        return 0.0
    return len(bigrams_a & bigrams_b) / len(bigrams_a | bigrams_b)


_REV_COMPAT_MARKERS = ("修订", "局部修订", "修编", "增补")


def _edition_compat_score(
    std_name: str, std_code: str, file_name: str, file_code: str = ""
) -> Tuple[int, int]:
    std_blob = f"{std_name or ''} {std_code or ''}"
    file_blob = f"{file_name or ''} {file_code or ''}"
    std_is_rev = any(k in std_blob for k in _REV_COMPAT_MARKERS)
    file_is_rev = any(k in file_blob for k in _REV_COMPAT_MARKERS)
    rev_match = 1 if (std_is_rev == file_is_rev) else 0

    std_ed_years = set(re.findall(r"(?:19|20)\d{2}(?=\s*(?:年版|版|年|局部|修订))", std_blob))
    file_ed_years = set(re.findall(r"(?:19|20)\d{2}(?=\s*(?:年版|版|年|局部|修订))", file_blob))
    if std_ed_years and file_ed_years:
        year_compat = 1 if (std_ed_years & file_ed_years) else -1
    else:
        year_compat = 0
    return rev_match, year_compat


def match_file_to_standard(
    std_name: str, std_code_norm: str, files: List[Dict[str, Any]], used: set
) -> Optional[Dict[str, Any]]:
    clean_std = clean_for_match(std_name)
    if std_code_norm and len(std_code_norm) >= 6:
        vg = compute_version_group(std_code_norm)
        code_candidates = []
        for f in files:
            if f["file_path"] in used:
                continue
            fn_norm = normalize_code(f["file_name"])
            det = f.get("detected_code") or ""
            exact = (det == std_code_norm) or (std_code_norm in fn_norm)
            vg_hit = bool(vg and len(vg) >= 6 and det and compute_version_group(det) == vg)
            if exact or vg_hit:
                rev_match, year_compat = _edition_compat_score(
                    std_name, std_code_norm, f["file_name"], det
                )
                sim = _title_similarity(std_name, f["file_name"])
                code_candidates.append((rev_match, year_compat, 1 if exact else 0, sim, f))
        if code_candidates:
            code_candidates.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
            return code_candidates[0][4]

    title_candidates = []
    for f in files:
        if f["file_path"] in used:
            continue
        fn = f["clean_name"]
        if not fn or not clean_std:
            continue
        score = 0.0
        if clean_std == fn:
            score = 1.0
        elif clean_std in fn or fn in clean_std:
            s_val = min(len(clean_std), len(fn)) / max(len(clean_std), len(fn))
            if len(min(clean_std, fn, key=len)) >= 4:
                score = s_val
        else:
            a = {clean_std[i : i + 2] for i in range(len(clean_std) - 1)}
            b = {fn[i : i + 2] for i in range(len(fn) - 1)}
            if a and b:
                jac = len(a & b) / len(a | b)
                if jac >= 0.48:
                    score = jac
        if score > 0.0:
            rev_match, year_compat = _edition_compat_score(std_name, std_code_norm, f["file_name"], f.get("detected_code") or "")
            title_candidates.append((rev_match, year_compat, score, f))
    if title_candidates:
        title_candidates.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return title_candidates[0][3]
    return None


def _compute_rel_path(p: Path, anchor_dir: Optional[Path]) -> str:
    if anchor_dir is not None:
        try:
            rel = p.resolve().relative_to(anchor_dir.resolve()).as_posix()
            if "/" in rel:
                return rel
        except Exception:
            pass
    parts = p.parts
    for marker in ("standards", "06行业工艺专项建筑标准"):
        if marker in parts:
            idx = parts.index(marker)
            start = idx + 1 if marker == "standards" else idx
            if start < len(parts):
                return "/".join(parts[start:])
    return p.name


def _find_matching_excel_row(conn, fpath: str, fsha: str, code_norm: str, std_name: str = ""):
    resolved = str(Path(fpath).resolve())
    row = conn.execute(
        "SELECT * FROM standards WHERE source_mode IN ('excel_linked', 'excel_only') AND (file_path = ? OR file_path = ?)",
        (fpath, resolved),
    ).fetchone()
    if row:
        return row
    if fsha:
        row = conn.execute(
            "SELECT * FROM standards WHERE source_mode IN ('excel_linked', 'excel_only') AND file_sha256 = ?",
            (fsha,),
        ).fetchone()
        if row:
            return row
    if code_norm and code_norm not in ("-", "—"):
        vg = compute_version_group(code_norm)
        rows = conn.execute(
            """
            SELECT * FROM standards
            WHERE source_mode IN ('excel_linked', 'excel_only')
              AND (code_norm = ? OR (version_group != '' AND version_group = ?))
            """,
            (code_norm, vg),
        ).fetchall()
        eligible = []
        for r in rows:
            r_sha = (r["file_sha256"] or "").strip()
            r_fp = (r["file_path"] or "").strip()
            r_linked = int(r["file_linked"] or 0)
            if r_linked:
                same_sha = bool(fsha and r_sha and r_sha == fsha)
                same_fp = bool(r_fp and (r_fp == fpath or r_fp == resolved))
                if not (same_sha or same_fp):
                    continue
            if r_sha and fsha and r_sha != fsha:
                continue
            rev_match, year_compat = _edition_compat_score(
                r["name"] or "", r["code"] or r["code_norm"] or "", Path(fpath).name, code_norm
            )
            sim = _title_similarity(std_name, r["name"] or "") if std_name else 0.0
            exact_code = 1 if (r["code_norm"] or "") == code_norm else 0
            eligible.append((1 if r_linked == 0 else 0, rev_match, year_compat, exact_code, sim, r))
        if eligible:
            eligible.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]), reverse=True)
            return eligible[0][5]
    return None


def _enrich_excel_row_with_bundle(conn, excel_row, bundle: Dict[str, Any], now: str) -> str:
    row_d = dict(excel_row)
    sid = row_d["id"]
    is_locked = bool(row_d["manual_locked"])
    fpath = bundle["file_path"]
    fsha = bundle["file_sha256"]

    if is_locked:
        conn.execute(
            """
            UPDATE standards
            SET file_path=?, file_linked=1, file_sha256=?, page_count=?, ocr_used=?, updated_at=?
            WHERE id=?
            """,
            (fpath, fsha, bundle["page_count"], bundle["ocr_used"], now, sid),
        )
    else:
        issuer = (row_d.get("issuer") or "").strip() or bundle["issuer"]
        pub_date = (row_d.get("publish_date") or "").strip() or bundle["publish_date"]
        eff_date = (row_d.get("effective_date") or "").strip() or bundle["effective_date"]
        supersedes = (row_d.get("supersedes") or "").strip() or bundle["supersedes"]
        summary = (row_d.get("summary") or "").strip() or bundle["summary"]
        ex_chaps = json.loads(row_d.get("applicable_chapters_json") or "[]")
        merged_chaps = list(dict.fromkeys([*ex_chaps, *(bundle["applicable_chapters"] or [])]))
        industry = row_d.get("industry") if row_d.get("industry") not in ("", "通用", None) else bundle["industry"]
        region = row_d.get("region") if row_d.get("region") not in ("", "全国", None) else bundle["region"]
        investment = row_d.get("investment_type") if row_d.get("investment_type") not in ("", "通用", None) else bundle["investment_type"]
        standard_role = row_d.get("standard_role") if row_d.get("standard_role") not in ("", "tech_spec", None) else bundle.get("standard_role", "tech_spec")
        school_stage = row_d.get("school_stage") if row_d.get("school_stage") not in ("", "通用", None) else bundle.get("school_stage", "通用")
        discipline = row_d.get("discipline") if row_d.get("discipline") not in ("", "通用", None) else bundle.get("discipline", "通用")
        region_level = row_d.get("region_level") if row_d.get("region_level") not in ("", "national", None) else bundle.get("region_level", "national")
        version_group = (row_d.get("version_group") or "").strip() or bundle.get("version_group", "")
        eff_folder = bundle.get("explicit_folder_path") or (row_d.get("folder_path") or "").strip() or bundle.get("folder_path", "")

        conn.execute(
            """
            UPDATE standards
            SET issuer=?, publish_date=?, effective_date=?, supersedes=?,
                applicable_chapters_json=?, summary=?, industry=?, region=?, investment_type=?,
                standard_role=?, school_stage=?, discipline=?, region_level=?, version_group=?,
                folder_path=?,
                file_path=?, file_linked=1, source_mode='excel_linked',
                file_sha256=?, page_count=?, ocr_used=?,
                refined=CASE WHEN ?=1 THEN 1 ELSE refined END,
                updated_at=?
            WHERE id=?
            """,
            (
                issuer,
                pub_date,
                eff_date,
                supersedes,
                json.dumps(merged_chaps, ensure_ascii=False),
                summary,
                industry,
                region,
                investment,
                standard_role,
                school_stage,
                discipline,
                region_level,
                version_group,
                eff_folder,
                fpath,
                fsha,
                bundle["page_count"],
                bundle["ocr_used"],
                1 if bundle["ai_rules"] else 0,
                now,
                sid,
            ),
        )
        if eff_folder:
            ensure_folder_chain(conn, "standard", "standard", "", "", eff_folder)

    conn.execute("DELETE FROM standard_params WHERE standard_id=? AND param_key='原件来源'", (sid,))
    if bundle["ai_rules"]:
        conn.execute(
            "DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier3_ai' AND confirmed=0",
            (sid,),
        )
        for idx, p in enumerate(bundle["ai_rules"]):
            pid = f"{sid}-ai-{idx}"
            existing_cf = conn.execute("SELECT confirmed FROM standard_params WHERE id=?", (pid,)).fetchone()
            if existing_cf and existing_cf["confirmed"] == 1:
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO standard_params (
                    id, standard_id, param_key, param_type, param_val,
                    numeric_limit, unit, clause_ref, applicable_chapters_json,
                    applicable_stage, effective_status, excerpt, source_page,
                    confirmed, source_tier, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'tier3_ai', ?)
                """,
                (
                    pid,
                    sid,
                    p["param_key"],
                    p["param_type"],
                    p["param_val"],
                    p["numeric_limit"],
                    p["unit"],
                    p["clause_ref"],
                    json.dumps(p["applicable_chapters"], ensure_ascii=False),
                    p["applicable_stage"],
                    p["effective_status"],
                    p["excerpt"],
                    int(p["source_page"] or 0),
                    now,
                ),
            )
    return sid


def ingest_standard_files(
    db_path: str = DEFAULT_DB_PATH,
    file_paths: Optional[List[str]] = None,
    xlsx_path: Optional[str] = None,
    progress_cb: Optional[Callable[[str, str, str, int, Dict[str, Any]], None]] = None,
    run_ai: bool = True,
    folder_path: str = "",
    owner_user: str = "",
) -> Dict[str, Any]:
    init_db(db_path)
    raw_paths = [str(fp) for fp in (file_paths or []) if fp]
    now = utc_now()
    results: List[Dict[str, Any]] = []
    repealed_backfilled = 0
    reconcile_summary: Optional[Dict[str, Any]] = None

    valid_existing = [Path(fp) for fp in raw_paths if Path(fp).exists() and Path(fp).is_file()]
    anchor_dir: Optional[Path] = None
    if xlsx_path and Path(xlsx_path).exists():
        anchor_dir = Path(xlsx_path).resolve().parent
    elif valid_existing:
        try:
            anchor_dir = Path(os.path.commonpath([str(p.resolve().parent) for p in valid_existing]))
        except Exception:
            anchor_dir = valid_existing[0].resolve().parent

    # Run Excel reconciliation when xlsx_path is provided (even if file_paths is empty!)
    if xlsx_path and Path(xlsx_path).exists() and anchor_dir is not None:
        # Avoid double OCR/AI when file_paths are about to be enriched individually
        reconcile_ai = run_ai if not raw_paths else False
        reconcile_summary = reconcile_standards_directory(
            str(anchor_dir), xlsx_path=xlsx_path, db_path=db_path, run_ai=reconcile_ai
        )

    conn = get_conn(db_path)
    try:
        base_seq_row = conn.execute("SELECT COALESCE(MAX(seq), 100) FROM standards").fetchone()
        next_seq = int(base_seq_row[0] or 100) + 1

        for idx, fp in enumerate(raw_paths):
            p = Path(fp)
            if not p.exists() or not p.is_file():
                err = f"文件不存在: {fp}"
                if progress_cb:
                    progress_cb(fp, "error", err, 100, {"error": err})
                results.append({"ok": False, "file_path": fp, "file_name": p.name, "error": err})
                continue

            ext = p.suffix.lower()
            if ext not in (".pdf", ".ofd", ".doc", ".docx"):
                err = f"不支持的标准文件格式: {ext or '未知'}"
                if progress_cb:
                    progress_cb(fp, "error", err, 100, {"error": err})
                results.append({"ok": False, "file_path": fp, "file_name": p.name, "error": err})
                continue

            is_rep, rep_msg = detect_feasibility_report_file(fp)
            if is_rep:
                if progress_cb:
                    progress_cb(fp, "error", rep_msg, 100, {"error": rep_msg, "rejected_report": True})
                results.append({"ok": False, "file_path": fp, "file_name": p.name, "error": rep_msg, "rejected_report": True})
                continue

            if progress_cb:
                progress_cb(fp, "parsing", "正在解析文档与检测文本层", 25, {})
            try:
                rel_path = _compute_rel_path(p, anchor_dir)
                bundle = extract_standard_bundle(fp, rel_path=rel_path, use_ai=run_ai, extract_rules=run_ai)
                exp_fp = normalize_folder_path(folder_path)
                bundle["explicit_folder_path"] = exp_fp
                bundle["folder_path"] = infer_standard_folder_path(
                    category=bundle.get("category") or "",
                    sub_category=bundle.get("sub_category") or "",
                    rel_path=rel_path,
                    name=bundle.get("name") or "",
                    industry=bundle.get("industry") or "",
                    explicit_folder_path=exp_fp,
                )
                bundle["owner_user"] = owner_user or ""
                if progress_cb and bundle.get("ocr_used"):
                    progress_cb(fp, "ocr", "已完成扫描件OCR与表格识别", 60, {"ocr_used": True})
                if progress_cb and run_ai:
                    progress_cb(fp, "ai_extracting", "正在写入元信息与结构化条款", 85, {})

                with conn:
                    excel_row = _find_matching_excel_row(
                        conn, fp, bundle["file_sha256"], bundle["code_norm"], std_name=bundle["name"]
                    )
                    if excel_row is not None:
                        sid = _enrich_excel_row_with_bundle(conn, excel_row, bundle, now)
                        eff_code = (excel_row["code"] or "").strip() or bundle["code"]
                        eff_code_norm = normalize_code(eff_code) or bundle["code_norm"]
                        eff_supersedes = (excel_row["supersedes"] or "").strip() or bundle["supersedes"]
                    else:
                        _upsert_standalone_bundle(conn, bundle, next_seq + idx, now)
                        sid = bundle["id"]
                        eff_code = bundle["code"]
                        eff_code_norm = bundle["code_norm"]
                        eff_supersedes = bundle["supersedes"]

                    repealed_backfilled += apply_repeal_backfill(
                        conn, sid, eff_code, eff_code_norm, eff_supersedes, now
                    )

                n_rules = len(bundle["ai_rules"])
                stage_msg = f"已完成元信息与{n_rules}条规范规则抽取" if n_rules else "已完成元信息与归档"
                if progress_cb:
                    progress_cb(
                        fp,
                        "done",
                        stage_msg,
                        100,
                        {"standard_id": sid, "ocr_used": bool(bundle["ocr_used"])},
                    )
                results.append(
                    {
                        "ok": True,
                        "file_path": fp,
                        "file_name": p.name,
                        "standard_id": sid,
                        "code": eff_code,
                        "ocr_used": bool(bundle["ocr_used"]),
                        "rules_count": n_rules,
                        "warnings": bundle["ai_warnings"],
                    }
                )
            except Exception as e:
                if progress_cb:
                    progress_cb(fp, "error", f"入库失败: {e}", 100, {"error": str(e)})
                results.append(
                    {
                        "ok": False,
                        "file_path": fp,
                        "file_name": p.name,
                        "error": str(e),
                    }
                )
    finally:
        conn.close()

    if progress_cb is None and results and all(r.get("rejected_report") for r in results):
        raise ValueError(results[0]["error"])

    out: Dict[str, Any] = {
        "ok": True,
        "total": len(results),
        "repealed_backfilled": repealed_backfilled,
        "results": results,
    }
    if reconcile_summary is not None:
        out["reconcile"] = reconcile_summary
    return out


def reconcile_standards_directory(
    standards_dir: str,
    xlsx_path: Optional[str] = None,
    db_path: str = DEFAULT_DB_PATH,
    run_ai: bool = True,
) -> Dict[str, Any]:
    init_db(db_path)
    root = Path(standards_dir)
    if not xlsx_path:
        xlsxs = sorted(root.glob("*.xlsx"))
        xlsx_path = str(xlsxs[0]) if xlsxs else None

    raw_files = scan_standard_files(standards_dir)
    files: List[Dict[str, Any]] = []
    rejected_reports: List[Dict[str, str]] = []
    for f in raw_files:
        is_rep, rep_msg = detect_feasibility_report_file(f["file_path"])
        if is_rep:
            rejected_reports.append({"file_path": f["file_path"], "file_name": f["file_name"], "reason": rep_msg})
        else:
            files.append(f)
    used_files = set()
    now = utc_now()

    conn = get_conn(db_path)
    inserted = 0
    linked_count = 0
    repealed_count = 0
    partial_count = 0
    extra_industry_added = 0
    orphan_count = 0

    with conn:
        if xlsx_path and Path(xlsx_path).exists():
            rows = read_xlsx_rows(xlsx_path)
            if rows:
                col_map = detect_column_map(rows[0])
                for r_idx, row in enumerate(rows[1:], 1):
                    def getv(k: str) -> str:
                        ci = col_map.get(k)
                        return row[ci].strip() if ci is not None and ci < len(row) else ""

                    name = getv("name")
                    if not name:
                        continue
                    code = clean_extracted_code(getv("code")) or "—"
                    code_norm = normalize_code(code)
                    seq_raw = getv("seq")
                    seq = int(seq_raw) if seq_raw.isdigit() else r_idx
                    category = getv("category")
                    sub_cat = getv("sub_category")
                    issuer = getv("issuer")
                    pub_date = excel_serial_to_date(getv("date"))
                    eff_date = excel_serial_to_date(getv("effective_date"))
                    status = parse_status(getv("status"))
                    note = getv("note")

                    matched = match_file_to_standard(name, code_norm, files, used_files)
                    file_path = matched["file_path"] if matched else ""
                    fsha = compute_sha256(file_path) if file_path and Path(file_path).exists() else ""
                    if matched:
                        used_files.add(file_path)
                        linked_count += 1

                    if status == "repealed":
                        repealed_count += 1
                    elif status == "partial":
                        partial_count += 1

                    rel_for_cls = matched["rel_path"] if matched else ""
                    region = infer_region(name, note, issuer, code)
                    industry = infer_industry(category, sub_cat, name, rel_for_cls)
                    investment = infer_investment(name, note)
                    standard_role = infer_standard_role(category, sub_cat, name, code, note, rel_for_cls)
                    school_stage = infer_school_stage(name, note, rel_for_cls)
                    discipline = infer_discipline(category, sub_cat, name, note, rel_for_cls)
                    region_level = infer_region_level(region, name, issuer, code)
                    version_group = compute_version_group(code_norm)
                    folder_path_rec = infer_standard_folder_path(
                        category=category, sub_category=sub_cat, rel_path=rel_for_cls, name=name, industry=industry
                    )
                    ensure_folder_chain(conn, "standard", "standard", "", "", folder_path_rec)
                    superseded_by, wording = infer_superseded(note, status, code_norm, name=name, code=code)
                    aliases = build_code_aliases(code)

                    sid = "std-" + hashlib.md5(f"{name}|{code}".encode("utf-8")).hexdigest()[:10]
                    existing = conn.execute("SELECT manual_locked FROM standards WHERE id=?", (sid,)).fetchone()
                    if existing and existing["manual_locked"]:
                        conn.execute(
                            "UPDATE standards SET file_path=?, file_linked=?, file_sha256=?, updated_at=? WHERE id=?",
                            (file_path, 1 if file_path else 0, fsha, now, sid),
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO standards (
                                id, seq, name, code, code_norm, code_aliases_json,
                                category, sub_category, industry, region, investment_type,
                                issuer, publish_date, effective_date, status, superseded_by,
                                recommended_wording, raw_note,
                                standard_role, school_stage, discipline, region_level, version_group, folder_path,
                                file_path, file_linked,
                                source_mode, file_sha256, refined, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                            ON CONFLICT(id) DO UPDATE SET
                                seq=excluded.seq, category=excluded.category, sub_category=excluded.sub_category,
                                industry=excluded.industry, region=excluded.region, investment_type=excluded.investment_type,
                                issuer=excluded.issuer, publish_date=excluded.publish_date,
                                effective_date=excluded.effective_date, status=excluded.status,
                                superseded_by=excluded.superseded_by, recommended_wording=excluded.recommended_wording,
                                raw_note=excluded.raw_note,
                                standard_role=excluded.standard_role, school_stage=excluded.school_stage,
                                discipline=excluded.discipline, region_level=excluded.region_level,
                                version_group=excluded.version_group,
                                folder_path=CASE WHEN standards.folder_path != '' THEN standards.folder_path ELSE excluded.folder_path END,
                                file_path=excluded.file_path, file_linked=excluded.file_linked,
                                source_mode=excluded.source_mode, file_sha256=excluded.file_sha256,
                                updated_at=excluded.updated_at
                            """,
                            (
                                sid, seq, name, code, code_norm, json.dumps(aliases, ensure_ascii=False),
                                category, sub_cat, industry, region, investment,
                                issuer, pub_date, eff_date, status, superseded_by, wording,
                                note,
                                standard_role, school_stage, discipline, region_level, version_group, folder_path_rec,
                                file_path, 1 if file_path else 0,
                                "excel_linked" if file_path else "excel_only", fsha, now,
                            ),
                        )
                    inserted += 1

                    conn.execute("DELETE FROM standard_params WHERE standard_id=? AND param_key='原件来源'", (sid,))
                    conn.execute("DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier1' AND confirmed=0", (sid,))
                    t1_params = []
                    if status == "repealed":
                        t1_params.append(("正文引用门禁", "repeal_notice", "禁止作为新建项目计费/执行依据（自动拦截）", "效力状态机", note[:220], 1))
                    elif status == "partial":
                        t1_params.append(("部分现行范围", "scope_boundary", wording, "效力状态机", note[:220], 1))
                    if region != "全国":
                        t1_params.append(("地域适用边界", "scope_boundary", f"仅限{region}项目引用，外省市项目禁引", "地域规则", note[:220], 1))
                    if note:
                        t1_params.append(("适用范围说明", "scope_boundary", note[:220], "台账备注", note[:220], 1))

                    for pi, (pk, ptype, pv, cl, ex, cf) in enumerate(t1_params):
                        pid = f"{sid}-t1-{pi}"
                        existing_cf = conn.execute("SELECT confirmed FROM standard_params WHERE id=?", (pid,)).fetchone()
                        if existing_cf and existing_cf["confirmed"] == 1:
                            continue
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO standard_params
                            (id, standard_id, param_key, param_type, param_val, clause_ref, excerpt, confirmed, source_tier, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'tier1', ?)
                            """,
                            (pid, sid, pk, ptype, pv, cl, ex, cf, now),
                        )

        conn.execute("DELETE FROM orphan_files")

        # Prune missing standalone files or standalone rows that are now claimed by Excel
        for row in conn.execute("SELECT id, file_path, raw_note, source_mode, manual_locked FROM standards").fetchall():
            is_standalone = (row["source_mode"] == "standalone") or (
                (row["raw_note"] or "").startswith(("自动归档自", "直接上传入库"))
            )
            if row["file_path"] and not Path(row["file_path"]).exists():
                if is_standalone and not row["manual_locked"]:
                    conn.execute("DELETE FROM standard_params WHERE standard_id=?", (row["id"],))
                    conn.execute("DELETE FROM standards WHERE id=?", (row["id"],))
                else:
                    conn.execute("UPDATE standards SET file_path='', file_linked=0 WHERE id=?", (row["id"],))
            elif row["file_path"] in used_files and is_standalone and not row["manual_locked"]:
                conn.execute("DELETE FROM standard_params WHERE standard_id=?", (row["id"],))
                conn.execute("DELETE FROM standards WHERE id=?", (row["id"],))

        # Standalone ingest for all remaining physical files
        for f in files:
            if f["file_path"] in used_files:
                continue
            try:
                bundle = extract_standard_bundle(
                    f["file_path"],
                    rel_path=f["rel_path"],
                    use_ai=run_ai,
                    extract_rules=run_ai,
                )
            except Exception:
                continue
            if bundle["status"] == "repealed":
                repealed_count += 1
            elif bundle["status"] == "partial":
                partial_count += 1
            _upsert_standalone_bundle(conn, bundle, 100 + extra_industry_added, now)
            apply_repeal_backfill(
                conn,
                bundle["id"],
                bundle["code"],
                bundle["code_norm"],
                bundle["supersedes"],
                now,
            )
            extra_industry_added += 1

    conn.close()
    return {
        "xlsx_records": inserted,
        "linked_files": linked_count,
        "unlinked_records": inserted - linked_count,
        "industry_pack_files_added": extra_industry_added,
        "orphan_files": orphan_count,
        "repealed_count": repealed_count,
        "partial_count": partial_count,
        "total_scanned_files": len(files),
        "rejected_reports": rejected_reports,
    }


def _extract_ofd_text(p: Path, max_chars: int = 8000) -> str:
    """Extract clean UTF-8 text from Chinese OFD (ZIP+XML) without external tools."""
    chunks = []
    total = 0
    with zipfile.ZipFile(p) as z:
        content_xmls = sorted(
            n for n in z.namelist()
            if n.lower().endswith("content.xml") and "page" in n.lower()
        )
        if not content_xmls:
            content_xmls = sorted(n for n in z.namelist() if n.lower().endswith(".xml") and "doc_" in n.lower())
        for name in content_xmls:
            try:
                root = ET.fromstring(z.read(name))
            except Exception:
                continue
            line_buf = []
            for elem in root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "TextCode" and elem.text:
                    t = elem.text.strip()
                    if t:
                        line_buf.append(t)
            if line_buf:
                page_txt = "".join(line_buf)
                chunks.append(page_txt)
                total += len(page_txt)
                if total >= max_chars:
                    break
    return "\n".join(chunks)[:max_chars]


def _extract_doc_text(p: Path, max_chars: int = 8000) -> str:
    """Extract text from legacy binary .doc via LibreOffice headless conversion."""
    import tempfile, shutil
    tmp = Path(tempfile.mkdtemp(prefix="feasi-doc-"))
    try:
        subprocess.run(
            ["soffice", "--headless", "--convert-to", "txt:Text (encoded):UTF8", "--outdir", str(tmp), str(p)],
            capture_output=True, text=True, timeout=25, check=False,
        )
        txts = list(tmp.glob("*.txt"))
        if not txts:
            subprocess.run(
                ["soffice", "--headless", "--convert-to", "txt", "--outdir", str(tmp), str(p)],
                capture_output=True, text=True, timeout=25, check=False,
            )
            txts = list(tmp.glob("*.txt"))
        if txts:
            return txts[0].read_text(encoding="utf-8", errors="ignore").strip()[:max_chars]
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extract_file_preview(file_path: str, max_chars: int = 3500) -> Dict[str, Any]:
    p = Path(file_path)
    clean_title = re.sub(r"^\d{13}-", "", p.name)
    if not p.exists():
        return {"ok": False, "title": clean_title, "text": "文件不存在或尚未关联实体文件。"}
    ext = p.suffix.lower()

    cache_dir = Path(os.environ.get("FEASI_WORKSPACE_ROOT", "/data/tianqi-1209-写作/workspace")) / ".preview_cache"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        cache_dir = Path(tempfile.gettempdir()) / "feasi_preview_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
    st_sig = f"{p.resolve()}|{p.stat().st_size}|{int(p.stat().st_mtime)}|{max_chars}"
    cache_file = cache_dir / (hashlib.sha256(st_sig.encode("utf-8")).hexdigest()[:24] + ".json")
    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            cached["title"] = clean_title
            return cached
        except Exception:
            pass

    result = None
    if ext == ".pdf":
        try:
            ext_res = extract_pdf_front_and_tail(str(p), front_pages=4, tail_pages=0, use_vision=False)
            txt = (ext_res.get("front_text") or "").strip()
            if not txt:
                txt = "（扫描版 PDF，未能识别出有效文本内容）"
            result = {
                "ok": True,
                "title": clean_title,
                "format": "pdf",
                "ocr_used": bool(ext_res.get("ocr_used")),
                "page_count": ext_res.get("page_count", 0),
                "text": txt[:max_chars],
            }
        except Exception as e:
            return {"ok": False, "title": clean_title, "text": f"PDF 预览提取失败：{e}"}
    elif ext == ".docx":
        try:
            W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            with zipfile.ZipFile(p) as z:
                doc = ET.fromstring(z.read("word/document.xml"))
                paras = []
                total = 0
                for para in doc.findall(f".//{W}p"):
                    t = "".join(x.text or "" for x in para.findall(f".//{W}t")).strip()
                    if t:
                        paras.append(t)
                        total += len(t)
                        if total >= max_chars:
                            break
                result = {"ok": True, "title": clean_title, "format": "docx", "text": "\n".join(paras)[:max_chars]}
        except Exception as e:
            return {"ok": False, "title": clean_title, "text": f"DOCX 预览失败：{e}"}
    elif ext == ".ofd":
        try:
            txt = _extract_ofd_text(p, max_chars=max_chars)
            result = {
                "ok": True,
                "title": clean_title,
                "format": "ofd",
                "text": txt or f"已归档 OFD 文件：{clean_title}（未检测到可选中文本层）",
            }
        except Exception as e:
            return {"ok": False, "title": clean_title, "text": f"OFD 预览失败：{e}"}
    elif ext == ".doc":
        try:
            txt = _extract_doc_text(p, max_chars=max_chars)
            result = {
                "ok": True,
                "title": clean_title,
                "format": "doc",
                "text": txt or f"已归档 DOC 文件：{clean_title}（未能解析文本）",
            }
        except Exception as e:
            return {"ok": False, "title": clean_title, "text": f"DOC 预览失败：{e}"}
    else:
        result = {
            "ok": True,
            "title": clean_title,
            "format": ext.lstrip("."),
            "text": f"已归档原始文件：{clean_title}（大小 {p.stat().st_size / 1024:.1f} KB，格式 {ext}）",
        }

    if result and result.get("ok"):
        try:
            cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return result


def search_standard_params(
    db_path: str = DEFAULT_DB_PATH,
    q: str = "",
    status: str = "all",
    chapter: str = "",
    industry: str = "",
    region: str = "",
    param_type: str = "",
    standard_role: str = "",
    school_stage: str = "",
    discipline: str = "",
    region_level: str = "",
    only_confirmed: bool = True,
) -> Dict[str, Any]:
    init_db(db_path)
    ql = (q or "").strip().lower()
    st_l = (status or "all").strip().lower()
    ch_l = (chapter or "").strip().lower()
    ind_l = (industry or "").strip().lower()
    reg_l = (region or "").strip().lower()
    pt_l = (param_type or "").strip().lower()
    role_l = (standard_role or "").strip().lower()
    stage_l = (school_stage or "").strip().lower()
    disc_l = (discipline or "").strip().lower()
    rlvl_l = (region_level or "").strip().lower()

    join_cond = "p.standard_id = s.id AND p.confirmed = 1" if only_confirmed else "p.standard_id = s.id"
    conn = get_conn(db_path)
    try:
        rows = conn.execute(
            f"""
            SELECT
                s.id AS s_id, s.seq AS s_seq, s.name AS s_name, s.code AS s_code,
                s.code_norm AS s_code_norm, s.code_aliases_json AS s_code_aliases_json,
                s.category AS s_category, s.sub_category AS s_sub_category,
                s.industry AS s_industry, s.region AS s_region,
                s.investment_type AS s_investment_type, s.issuer AS s_issuer,
                s.publish_date AS s_publish_date, s.effective_date AS s_effective_date,
                s.status AS s_status, s.superseded_by AS s_superseded_by,
                s.supersedes AS s_supersedes, s.recommended_wording AS s_recommended_wording,
                s.applicable_chapters_json AS s_applicable_chapters_json,
                s.summary AS s_summary, s.raw_note AS s_raw_note,
                s.standard_role AS s_standard_role, s.school_stage AS s_school_stage,
                s.discipline AS s_discipline, s.region_level AS s_region_level,
                s.version_group AS s_version_group,
                s.file_path AS s_file_path, s.file_linked AS s_file_linked,
                s.source_mode AS s_source_mode, s.ocr_used AS s_ocr_used,
                s.refined AS s_refined,
                p.id AS p_id, p.param_key AS p_param_key, p.param_type AS p_param_type,
                p.param_val AS p_param_val, p.numeric_limit AS p_numeric_limit,
                p.unit AS p_unit, p.clause_ref AS p_clause_ref,
                p.applicable_chapters_json AS p_applicable_chapters_json,
                p.applicable_stage AS p_applicable_stage,
                p.effective_status AS p_effective_status,
                p.excerpt AS p_excerpt, p.source_page AS p_source_page,
                p.confirmed AS p_confirmed, p.source_tier AS p_source_tier
            FROM standards s
            LEFT JOIN standard_params p ON {join_cond}
            ORDER BY s.seq ASC, s.name ASC, p.id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    def _jload(raw, default):
        try:
            return json.loads(raw) if raw else default
        except Exception:
            return default

    grouped: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        sid = r["s_id"]
        if sid not in grouped:
            grouped[sid] = {
                "id": sid,
                "seq": r["s_seq"],
                "name": r["s_name"],
                "code": r["s_code"],
                "code_norm": r["s_code_norm"],
                "code_aliases": _jload(r["s_code_aliases_json"], []),
                "category": r["s_category"],
                "sub_category": r["s_sub_category"],
                "industry": r["s_industry"],
                "region": r["s_region"],
                "investment_type": r["s_investment_type"],
                "issuer": r["s_issuer"],
                "publish_date": r["s_publish_date"],
                "effective_date": r["s_effective_date"],
                "status": r["s_status"],
                "superseded_by": r["s_superseded_by"],
                "supersedes": r["s_supersedes"],
                "recommended_wording": r["s_recommended_wording"],
                "applicable_chapters": _jload(r["s_applicable_chapters_json"], []),
                "summary": r["s_summary"],
                "raw_note": r["s_raw_note"],
                "standard_role": r["s_standard_role"] or "tech_spec",
                "school_stage": r["s_school_stage"] or "通用",
                "discipline": r["s_discipline"] or "通用",
                "region_level": r["s_region_level"] or "national",
                "version_group": r["s_version_group"] or "",
                "file_path": r["s_file_path"],
                "file_linked": bool(r["s_file_linked"]),
                "source_mode": r["s_source_mode"],
                "ocr_used": bool(r["s_ocr_used"]),
                "refined": bool(r["s_refined"]),
                "_all_params": [],
            }
        if r["p_id"]:
            grouped[sid]["_all_params"].append(
                {
                    "id": r["p_id"],
                    "standard_id": sid,
                    "param_key": r["p_param_key"],
                    "param_type": r["p_param_type"] or "numeric_limit",
                    "param_val": r["p_param_val"],
                    "numeric_limit": r["p_numeric_limit"] or "",
                    "unit": r["p_unit"] or "",
                    "clause_ref": r["p_clause_ref"] or "",
                    "applicable_chapters": _jload(r["p_applicable_chapters_json"], []),
                    "applicable_stage": r["p_applicable_stage"] or "",
                    "effective_status": r["p_effective_status"] or "active",
                    "excerpt": r["p_excerpt"] or "",
                    "source_page": int(r["p_source_page"] or 0),
                    "confirmed": bool(r["p_confirmed"]),
                    "source_tier": r["p_source_tier"] or "tier1",
                }
            )

    def _chap_match(chap_list: List[str], target_ch: str) -> bool:
        if not target_ch:
            return True
        for c in chap_list:
            cl = str(c).lower()
            if cl == target_ch or cl.startswith(target_ch) or target_ch.startswith(cl):
                return True
        return False

    items = []
    q_compact = ql.replace(" ", "")
    for s in grouped.values():
        if st_l not in ("", "all") and (s["status"] or "").lower() != st_l:
            continue
        if ind_l and ind_l not in ("all", "通用"):
            s_ind = (s["industry"] or "").lower()
            if s_ind != "通用" and ind_l not in s_ind and s_ind not in ind_l:
                continue
        if reg_l and reg_l not in ("all", "全国"):
            s_reg = (s["region"] or "").lower()
            if s_reg != "全国" and reg_l not in s_reg and s_reg not in reg_l:
                continue
        if role_l and role_l != "all" and (s["standard_role"] or "").lower() != role_l:
            continue
        if stage_l and stage_l != "all" and (s["school_stage"] or "").lower() != stage_l:
            continue
        if disc_l and disc_l != "all" and (s["discipline"] or "").lower() != disc_l:
            continue
        if rlvl_l and rlvl_l != "all" and (s["region_level"] or "").lower() != rlvl_l:
            continue

        std_hay = " ".join(
            [
                s["name"] or "", s["code"] or "", s["code_norm"] or "",
                s["category"] or "", s["industry"] or "", s["summary"] or "",
                s["issuer"] or "", " ".join(s["code_aliases"]),
            ]
        ).lower()
        std_q_hit = (not ql) or (ql in std_hay) or (q_compact in std_hay.replace(" ", ""))
        std_chap_hit = _chap_match(s["applicable_chapters"], ch_l)

        all_params = s.pop("_all_params")
        matched_params = []
        for pm in all_params:
            if pt_l and (pm["param_type"] or "").lower() != pt_l:
                continue
            p_chap_hit = _chap_match(pm["applicable_chapters"], ch_l)
            if ch_l and not (p_chap_hit or (not pm["applicable_chapters"] and std_chap_hit)):
                continue
            p_hay = " ".join(
                [pm["param_key"] or "", pm["param_val"] or "", pm["clause_ref"] or "", pm["excerpt"] or ""]
            ).lower()
            p_q_hit = (not ql) or std_q_hit or (ql in p_hay) or (q_compact in p_hay.replace(" ", ""))
            if not p_q_hit:
                continue
            matched_params.append(pm)

        if ql and not std_q_hit and not matched_params:
            continue
        if ch_l and not std_chap_hit and not matched_params:
            continue
        if pt_l and not matched_params:
            continue

        s["params"] = matched_params
        items.append(s)

    return {"items": items, "total": len(items), "only_confirmed": only_confirmed}


def import_standards_xlsx(xlsx_path: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Import 1104 Excel ledger directly into standards DB with zero PDF/OCR/AI calls, preserving existing PDFs & confirmed params."""
    p = Path(xlsx_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Excel 台账不存在: {xlsx_path}")

    init_db(db_path)
    rows = read_xlsx_rows(str(p))
    if not rows:
        return {"ok": True, "xlsx_rows": 0, "unique_records": 0, "inserted": 0, "updated": 0, "preserved_pdfs": 0}

    col_map = detect_column_map(rows[0])
    raw_records: List[Dict[str, Any]] = []
    for r_idx, row in enumerate(rows[1:], 1):
        def getv(k: str) -> str:
            ci = col_map.get(k)
            return row[ci].strip() if ci is not None and ci < len(row) else ""

        name = getv("name")
        if not name:
            continue
        code = clean_extracted_code(getv("code")) or "—"
        code_norm = normalize_code(code)
        seq_raw = getv("seq")
        seq = int(seq_raw) if seq_raw.isdigit() else r_idx
        raw_records.append(
            {
                "seq": seq,
                "category": getv("category"),
                "sub_category": getv("sub_category"),
                "name": name,
                "code": code,
                "code_norm": code_norm,
                "issuer": getv("issuer"),
                "publish_date": excel_serial_to_date(getv("date")),
                "effective_date": excel_serial_to_date(getv("effective_date")),
                "status": parse_status(getv("status")),
                "raw_note": getv("note"),
            }
        )

    # Deduplicate rows with identical (name, code_norm), e.g., Row 32 & Row 84 计价格〔2002〕10号
    dedup_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    dedup_order: List[Tuple[str, str]] = []
    for rec in raw_records:
        key = (rec["name"], rec["code_norm"])
        if key not in dedup_map:
            dedup_map[key] = dict(rec)
            dedup_order.append(key)
        else:
            prev = dedup_map[key]
            if len(rec["raw_note"]) > len(prev["raw_note"]):
                prev["raw_note"] = rec["raw_note"]
            for fld in ("category", "sub_category", "issuer", "publish_date", "effective_date"):
                if not prev[fld] and rec[fld]:
                    prev[fld] = rec[fld]
            if prev["status"] == "active" and rec["status"] != "active":
                prev["status"] = rec["status"]

    unique_records = [dedup_map[k] for k in dedup_order]

    # Build active ledger code map (e.g. 发改价格〔2015〕299号)
    active_ledger_codes: Dict[str, str] = {}
    for rec in unique_records:
        if rec["status"] == "active" and rec["code_norm"] and rec["code_norm"] not in ("-", "—"):
            active_ledger_codes.setdefault(rec["code_norm"], rec["code"])

    now = utc_now()
    conn = get_conn(db_path)
    inserted_cnt = 0
    updated_cnt = 0
    preserved_pdfs = 0
    repealed_cnt = 0
    partial_cnt = 0

    try:
        existing_rows = [dict(r) for r in conn.execute("SELECT * FROM standards").fetchall()]

        def _match_existing(rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            nm = rec["name"]
            cn = rec["code_norm"]
            # 1) Exact (name, code_norm) match
            for er in existing_rows:
                if (er.get("name") or "").strip() == nm and (er.get("code_norm") or "").strip() == cn:
                    return er
            # 2) Existing file_linked=1 standalone PDF row whose code_norm matches and title matches/similar >= 0.8
            if cn and cn not in ("-", "—"):
                for er in existing_rows:
                    if int(er.get("file_linked") or 0) == 1 and (er.get("code_norm") or "").strip() == cn:
                        sim = _title_similarity(nm, er.get("name") or "")
                        if sim >= 0.8 or clean_for_match(nm) == clean_for_match(er.get("name") or ""):
                            return er
            return None

        with conn:
            for rec in unique_records:
                name = rec["name"]
                code = rec["code"]
                code_norm = rec["code_norm"]
                status = rec["status"]
                note = rec["raw_note"]
                category = rec["category"]
                sub_cat = rec["sub_category"]
                issuer = rec["issuer"]
                pub_date = rec["publish_date"]
                eff_date = rec["effective_date"]
                seq = rec["seq"]

                if status == "repealed":
                    repealed_cnt += 1
                elif status == "partial":
                    partial_cnt += 1

                region = infer_region(name, note, issuer, code)
                industry = infer_industry(category, sub_cat, name, "")
                investment = infer_investment(name, note)
                standard_role = infer_standard_role(category, sub_cat, name, code, note, "")
                school_stage = infer_school_stage(name, note, "")
                discipline = infer_discipline(category, sub_cat, name, note, "")
                region_level = infer_region_level(region, name, issuer, code)
                version_group = compute_version_group(code_norm)
                folder_path = infer_standard_folder_path(
                    category=category, sub_category=sub_cat, rel_path="", name=name, industry=industry
                )
                ensure_folder_chain(conn, "standard", "standard", "", "", folder_path)
                superseded_by, wording = infer_superseded(
                    note, status, code_norm, name=name, code=code, active_ledger_codes=active_ledger_codes
                )
                aliases = build_code_aliases(code)

                matched = _match_existing(rec)
                if matched is not None:
                    sid = matched["id"]
                    is_file_linked = bool(int(matched.get("file_linked") or 0))
                    if is_file_linked:
                        preserved_pdfs += 1
                    if not int(matched.get("manual_locked") or 0):
                        eff_issuer = issuer or (matched.get("issuer") or "")
                        eff_pub = pub_date or (matched.get("publish_date") or "")
                        eff_date_v = eff_date or (matched.get("effective_date") or "")
                        eff_ind = industry if industry != "通用" else (matched.get("industry") or "通用")
                        eff_reg = region if region != "全国" else (matched.get("region") or "全国")
                        eff_inv = investment if investment != "通用" else (matched.get("investment_type") or "通用")
                        eff_src_mode = "excel_linked" if is_file_linked else "excel_only"
                        eff_fp = (matched.get("folder_path") or "").strip() or folder_path
                        conn.execute(
                            """
                            UPDATE standards
                            SET seq=?, category=?, sub_category=?, standard_role=?, school_stage=?,
                                discipline=?, region_level=?, version_group=?, folder_path=?, raw_note=?,
                                status=?, superseded_by=?, recommended_wording=?,
                                issuer=?, publish_date=?, effective_date=?,
                                industry=?, region=?, investment_type=?,
                                code=?, code_norm=?, code_aliases_json=?,
                                source_mode=?, updated_at=?
                            WHERE id=?
                            """,
                            (
                                seq, category, sub_cat, standard_role, school_stage,
                                discipline, region_level, version_group, eff_fp, note,
                                status, superseded_by, wording,
                                eff_issuer, eff_pub, eff_date_v,
                                eff_ind, eff_reg, eff_inv,
                                code, code_norm, json.dumps(aliases, ensure_ascii=False),
                                eff_src_mode, now, sid,
                            ),
                        )
                    updated_cnt += 1
                    if is_file_linked:
                        # Keep ALL existing standard_params on file_linked PDFs untouched (confirmed=1 & tier3_ai)
                        continue
                else:
                    sid = "std-" + hashlib.md5(f"{name}|{code}".encode("utf-8")).hexdigest()[:10]
                    conn.execute(
                        """
                        INSERT INTO standards (
                            id, seq, name, code, code_norm, code_aliases_json,
                            category, sub_category, industry, region, investment_type,
                            issuer, publish_date, effective_date, status, superseded_by,
                            recommended_wording, raw_note,
                            standard_role, school_stage, discipline, region_level, version_group, folder_path,
                            file_path, file_linked, source_mode, file_sha256, refined, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 0, 'excel_only', '', 0, ?)
                        """,
                        (
                            sid, seq, name, code, code_norm, json.dumps(aliases, ensure_ascii=False),
                            category, sub_cat, industry, region, investment,
                            issuer, pub_date, eff_date, status, superseded_by, wording,
                            note,
                            standard_role, school_stage, discipline, region_level, version_group, folder_path,
                            now,
                        ),
                    )
                    inserted_cnt += 1

                # Write tier-1 gate params for excel-only rows (never touching confirmed=1 or tier3_ai)
                conn.execute("DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier1' AND confirmed=0", (sid,))
                t1_params = []
                if status == "repealed":
                    t1_params.append(("正文引用门禁", "repeal_notice", "禁止作为新建项目计费/执行依据（自动拦截）", "效力状态机", note[:220], 1))
                elif status == "partial":
                    t1_params.append(("部分现行范围", "scope_boundary", wording, "效力状态机", note[:220], 1))
                if region != "全国":
                    t1_params.append(("地域适用边界", "scope_boundary", f"仅限{region}项目引用，外省市项目禁引", "地域规则", note[:220], 1))
                if note:
                    t1_params.append(("适用范围说明", "scope_boundary", note[:220], "台账备注", note[:220], 1))

                for pi, (pk, ptype, pv, cl, ex, cf) in enumerate(t1_params):
                    pid = f"{sid}-t1-{pi}"
                    existing_cf = conn.execute("SELECT confirmed FROM standard_params WHERE id=?", (pid,)).fetchone()
                    if existing_cf and existing_cf["confirmed"] == 1:
                        continue
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO standard_params
                        (id, standard_id, param_key, param_type, param_val, clause_ref, excerpt, confirmed, source_tier, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'tier1', ?)
                        """,
                        (pid, sid, pk, ptype, pv, cl, ex, cf, now),
                    )
    finally:
        conn.close()

    return {
        "ok": True,
        "xlsx_rows": len(raw_records),
        "unique_records": len(unique_records),
        "inserted": inserted_cnt,
        "updated": updated_cnt,
        "preserved_pdfs": preserved_pdfs,
        "repealed_count": repealed_cnt,
        "partial_count": partial_cnt,
    }


class PreviewConversionError(Exception):
    def __init__(self, message: str, fallback: str = "text"):
        super().__init__(message)
        self.fallback = fallback


_PREVIEW_PDF_LOCKS: Dict[str, threading.Lock] = {}
_PREVIEW_PDF_LOCKS_MUTEX = threading.Lock()


def _get_pdf_lock(fsha: str) -> threading.Lock:
    with _PREVIEW_PDF_LOCKS_MUTEX:
        lk = _PREVIEW_PDF_LOCKS.get(fsha)
        if lk is None:
            lk = threading.Lock()
            _PREVIEW_PDF_LOCKS[fsha] = lk
        return lk


def convert_to_preview_pdf(
    file_path: str,
    workspace_root: Optional[Path] = None,
    file_sha256: str = "",
    timeout: int = 180,
) -> Dict[str, Any]:
    p = Path(file_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"原件文件不存在: {file_path}")
    ext = p.suffix.lower()
    if ext == ".pdf":
        fsha = file_sha256 or compute_sha256(str(p))
        return {"ok": True, "pdf_path": str(p.resolve()), "sha256": fsha, "cached": True, "format": "pdf"}
    if ext == ".ofd":
        raise PreviewConversionError("OFD 格式暂不支持原生 PDF 预览，已降级为文本预览", fallback="text")
    if ext not in (".doc", ".docx"):
        raise PreviewConversionError(f"格式 {ext or '未知'} 暂不支持 PDF 预览，已降级为文本预览", fallback="text")

    ws_root = workspace_root or Path(os.environ.get("FEASI_WORKSPACE_ROOT", "/data/tianqi-1209-写作/workspace"))
    cache_dir = ws_root / ".preview_cache" / "pdf"
    cache_dir.mkdir(parents=True, exist_ok=True)
    fsha = file_sha256 or compute_sha256(str(p))
    cache_pdf = cache_dir / f"{fsha}.pdf"

    if cache_pdf.exists() and cache_pdf.stat().st_size > 0:
        return {"ok": True, "pdf_path": str(cache_pdf.resolve()), "sha256": fsha, "cached": True, "format": "pdf"}

    lk = _get_pdf_lock(fsha)
    with lk:
        if cache_pdf.exists() and cache_pdf.stat().st_size > 0:
            return {"ok": True, "pdf_path": str(cache_pdf.resolve()), "sha256": fsha, "cached": True, "format": "pdf"}

        tmp_profile = tempfile.mkdtemp(prefix="feasi_lo_prof_")
        tmp_out = tempfile.mkdtemp(prefix="feasi_lo_out_")
        try:
            proc = subprocess.run(
                [
                    "soffice",
                    "--headless",
                    "--norestore",
                    "--nofirststartwizard",
                    f"-env:UserInstallation=file://{tmp_profile}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp_out,
                    str(p),
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            pdfs = list(Path(tmp_out).glob("*.pdf"))
            if proc.returncode != 0 or not pdfs or pdfs[0].stat().st_size <= 0:
                err_detail = (proc.stderr or proc.stdout or "").strip()[:200]
                raise PreviewConversionError(
                    f"LibreOffice 转换 PDF 失败，已降级为文本预览 ({err_detail or f'code={proc.returncode}'})",
                    fallback="text",
                )
            tmp_stage = cache_dir / f"{fsha}.pdf.tmp.{os.getpid()}.{threading.get_ident()}"
            shutil.copyfile(str(pdfs[0]), str(tmp_stage))
            os.replace(str(tmp_stage), str(cache_pdf))
            return {"ok": True, "pdf_path": str(cache_pdf.resolve()), "sha256": fsha, "cached": False, "format": "pdf"}
        except subprocess.TimeoutExpired:
            raise PreviewConversionError("LibreOffice 转换 PDF 超时，已降级为文本预览", fallback="text")
        except PreviewConversionError:
            raise
        except Exception as e:
            raise PreviewConversionError(f"PDF 预览转换异常：{e}", fallback="text")
        finally:
            shutil.rmtree(tmp_profile, ignore_errors=True)
            shutil.rmtree(tmp_out, ignore_errors=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Standards Engine CLI")
    parser.add_argument("--import-xlsx", dest="xlsx_path", help="Import standards Excel ledger into archive.db")
    parser.add_argument("--db", dest="db_path", default=DEFAULT_DB_PATH, help="Target SQLite DB path")
    args = parser.parse_args()
    if args.xlsx_path:
        res = import_standards_xlsx(args.xlsx_path, db_path=args.db_path)
        print(json.dumps(res, ensure_ascii=False, indent=2))
