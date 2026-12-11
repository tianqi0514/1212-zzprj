import hashlib
import json
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from db import DEFAULT_DB_PATH, get_conn, utc_now

CHAPTER_TITLES = {
    "sec.01": "概述",
    "sec.02": "背景与必要性",
    "sec.03": "需求与产出",
    "sec.04": "选址与要素",
    "sec.05": "建设方案",
    "sec.06": "运营方案",
    "sec.07": "投融资方案",
    "sec.08": "影响效果",
    "sec.09": "风险管控",
    "sec.10": "结论与建议",
}

GENERIC_ORG_STOPWORDS = {
    "专家委员会", "项目专家委员会", "项目建设领导小组", "领导小组", "办公室", "财务部", "物资部", "工程部", "技术部",
    "普通高等学校", "高等学校", "大学", "学院", "中学", "小学", "幼儿园", "学校", "完全中学", "普通中学", "中小学",
    "初级中学", "高级中学", "普通小学", "标准初中", "寄宿制学校", "走读学校", "集团校", "保障中心", "服务中心",
    "数据中心", "活动中心", "研究中心", "研究院", "实验室", "工程实验室", "中心城区", "委员会", "人民政府",
}

GENERIC_DISTRICT_STOPWORDS = {
    "中心城区", "主城区", "市区", "城区", "园区", "校区", "片区", "社区", "景区", "盲区", "地区", "山区", "郊区",
    "北区", "南区", "东区", "西区", "功能区", "教学区", "运动区", "办公区", "生活区", "实验区", "休息区", "核心区",
    "防火分区", "防烟分区", "分区", "建成区", "地下车库区", "交通区", "绿化区", "缓冲区", "乡镇", "城镇", "街道",
    "省市", "区县", "该地区", "本地区", "周边地区", "其他地区", "中心地区", "城市地区",
}

GENERIC_ROAD_STOPWORDS = {
    "市政道路", "城市道路", "街坊路", "内部道路", "消防车道", "校内道路", "机动车道", "人行道", "非机动车道",
    "双向车道", "出入口", "主干路", "次干路", "支路", "环形道路", "规划道路", "现状道路", "周边道路", "道路",
    "市政管网", "地下管网", "雨水管网", "污水管网", "给水管网", "走廊", "思路", "链路", "电路", "管路", "水路",
    "铁路", "公路", "高速路", "马路", "小河", "运河", "内河", "黄河", "银河", "长河", "山河",
}

_GENERIC_DIM_HEADER_STOPWORDS = {
    "序号", "NO", "项目", "名称", "内容", "单位", "数量", "数值", "备注",
    "年度", "学年", "小区名称", "建筑物编号", "采购细项", "后果分级", "部位",
    "用水部门名称", "主要场所名称", "指标", "指标名称", "合计", "小计", "总计",
}


def _is_generic_dim_header(col: str) -> bool:
    c = (col or "").strip()
    if not c:
        return True
    return c in _GENERIC_DIM_HEADER_STOPWORDS or c.upper() in _GENERIC_DIM_HEADER_STOPWORDS


def subkey_sort_tuple(sub_key: str) -> Tuple[int, ...]:
    parts = re.findall(r"\d+", sub_key or "")
    return tuple(int(x) for x in parts) if parts else (999,)


def strip_heading_prefix(text: str) -> str:
    """Strip chapter numbers (第一章) and multi-level numeric prefixes (1.1, 4.2.1, 15.2) cleanly."""
    s = (text or "").strip()
    s = re.sub(r"[〔\[]E\d+(?:[、,，\-–~到至]\s*E?\d+)*[〕\]]", "", s).strip()
    for _ in range(3):
        prev = s
        s = re.sub(r"^第\s*[0-9一二三四五六七八九十百]+\s*章[\s　]*", "", s).strip()
        s = re.sub(
            r"^(?:[（(]?\d+(?:\.\d+)*[）)\.、\s　]+|[①-⑩]|[一二三四五六七八九十]+、[\s　]*)",
            "",
            s,
        ).strip()
        if s == prev:
            break
    return s or (text or "").strip()


def clean_trace_artifacts(text: str) -> str:
    """Remove internal provenance tags (〔E3〕, 〔E3、E4〕, [P-xxx]), LaTeX $$ wrappers, and restoration notes."""
    if not text:
        return ""
    out = text
    out = re.sub(r"[〔\[]E\d+(?:[、,，\-–~到至]\s*E?\d+)*[〕\]]", "", out)
    out = re.sub(r"[〔\[]P-[0-9a-zA-Z-]+(?:[、,，\-–~]\s*P?-[0-9a-zA-Z-]+)*[〕\]]", "", out)
    out = re.sub(r"(?:^|\n|\s)[🔍❌⚠️]?\ufe0f?\s*(?:依据复核|待审)(?:[（(][A-Z]?-?\d+[）)])?[：:][^\n]*", "", out)
    out = re.sub(r"【待补充[^】]*】", "", out)
    out = re.sub(r"（[^（）]*?(?:口径|匹配口径)[：:]\s*待补充[^（）]*）", "", out)
    out = re.sub(r"(?:^|\n)\s*\$\$\s*|\s*\$\$\s*(?=\n|$)", "\n", out)
    out = re.sub(r"\$\$", "", out)
    out = re.sub(r"[ \t]+([，。；：、）\)])", r"\1", out)
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in out.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def extract_report_entities(
    report_name: str,
    parsed: Dict[str, Any],
    benchmarks: Optional[Dict[str, Any]] = None,
    use_ai: bool = False,
) -> Dict[str, List[str]]:
    """Report-level NER + regex entity extraction across cover, Ch1, Ch2, Ch3, Ch4, 5.2.1/5.2.2, Ch10."""
    entity_map: Dict[str, List[str]] = {
        "project_titles": [],
        "org_names": [],
        "campus_and_centers": [],
        "buildings": [],
        "districts_and_plots": [],
        "nearby_schools": [],
        "roads": [],
    }
    sets: Dict[str, set] = {k: set() for k in entity_map}

    _BAD_PREFIX_RE = re.compile(
        r"^(?:本项目位于|项目位于|本项目将对|本项将对|本项目|本项|目将对|将对|位于|用于|根据|通过|推动|促进|提升|改善|随着|依托|委托|我司受|受|"
        r"拟建设|新建|拆除后新建|重新建设|组建|内容为|弥补|充分发挥|发挥|建立|连接|年已完成|已完成|"
        r"难以满足|切实回应|区内缺乏|区域仅有|紧盯|延续|将以|兼顾设置|现状为|状为|属|如|而|及|与|和|为|的|在|对|由|从|向|至|于|以|把|将(?!台)|被|给|"
        r"各类|多个|周边两所|周边|新增|未来|现有|原有|既有|现状|场地内|区域内|区内|公办|民办|现代化|标准化|高水平|一流|重点|著名|知名|所有|全部|不同|本|该|其)+"
    )
    _CLAUSE_NOISE_WORDS = (
        "位于", "将对", "用于", "根据", "通过", "推动", "促进", "提升", "改善", "随着", "弥补", "发挥",
        "建立", "连接", "内容为", "拆除后", "重新建设", "组建", "我司受", "已完成", "难以满足", "切实回应",
        "缺乏", "仅有", "紧盯", "延续", "兼顾设置", "不足等", "带动作用", "不利于", "扩大学", "高中学",
        "初中学", "问题", "所有教室", "融合发展", "紧张程度", "特聘教授", "访问学者", "等各个", "一体的",
        "统筹不同", "法满足", "分类建设", "拟建", "配置完全", "地块完全", "公办完全", "新增中学", "未来高中",
        "现代化中学", "名校办分校", "多个分校", "学校和学院", "带动学院", "月来学院", "联合统管",
    )
    _GENERIC_EXACT_STOP = {
        "促进", "推动", "带动", "提升", "改善", "不利于", "扩大学", "高中学", "初中学",
        "中学", "小学", "幼儿园", "大学", "学院", "完全中学", "普通中学", "附属中学", "中心小学", "分校",
        "校园", "校区", "片区", "地区", "小区", "实验室", "研究中心", "研究院", "教学楼", "实验楼",
        "科研楼", "办公楼", "综合楼", "街坊路", "南北向街坊", "南北向街坊路", "国家实验室",
        "一所学校", "新建学校", "本项目", "本工程", "本地区", "本区域", "朝阳分区", "海淀等区",
    }

    def add_ent(cat: str, val: str):
        v = (val or "").strip(" ，。、；：（）()\"'“”")
        if cat != "project_titles":
            for _ in range(4):
                nv = _BAD_PREFIX_RE.sub("", v).strip(" ，。、；：（）()\"'“”")
                if nv == v:
                    break
                v = nv
        if len(v) < 2:
            return
        if cat != "project_titles":
            if v in _GENERIC_EXACT_STOP:
                return
            if any(nw in v for nw in _CLAUSE_NOISE_WORDS):
                return
            if len(v) > 20 and cat != "org_names":
                return
        if cat == "org_names" and (v in GENERIC_ORG_STOPWORDS or len(v) > 26):
            return
        if cat == "districts_and_plots" and (v in GENERIC_DISTRICT_STOPWORDS or len(v) > 14):
            return
        if cat == "roads" and (v in GENERIC_ROAD_STOPWORDS or len(v) > 12):
            return
        if cat == "campus_and_centers" and (v in GENERIC_ORG_STOPWORDS or len(v) > 18):
            return
        if cat == "nearby_schools" and (v in GENERIC_ORG_STOPWORDS or len(v) > 20):
            return
        sets[cat].add(v)

    clean_proj = re.sub(r"(建设项目)?可行性研究报告.*$", "", report_name or "").strip()
    if len(clean_proj) >= 4:
        add_ent("project_titles", clean_proj)
        for m in re.findall(r"([\u4e00-\u9fa5]{2,8}(?:大学|学院|完全中学|实验小学|外国语学校|中心小学|中学|小学))", clean_proj):
            add_ent("org_names", m)
        for m in re.findall(r"(?:大学|学院|学校)?([\u4e00-\u9fa5A-Za-z0-9]{2,8}(?:校区|片区))", clean_proj):
            for sep in ("大学", "学院", "学校"):
                if sep in m:
                    m = m.split(sep)[-1]
            add_ent("campus_and_centers", m)
        for m in re.findall(r"([\u4e00-\u9fa5]{2,10}(?:研究中心|研究院|实验室))", clean_proj):
            for sep in ("大学", "学院", "学校", "校区", "片区"):
                if sep in m and not m.endswith(sep):
                    m = m.split(sep)[-1]
            add_ent("campus_and_centers", m)

    # Collect target sections: cover, Ch1, Ch2, Ch3, Ch4, 5.2.1, 5.2.2, 5.2.8/5.2.9/Ch8 (power/substation/site), Ch10
    excerpts: List[str] = [report_name or ""]
    site_extra_parts: List[str] = []
    for idx, sec in enumerate(parsed.get("sections", [])):
        if sec.get("is_appendix"):
            continue
        can = sec.get("canonical_section", "")
        heading = sec.get("heading", "")
        is_target = (
            idx == 0
            or can in ("sec.00", "sec.01", "sec.02", "sec.03", "sec.04", "sec.05.2.1", "sec.05.2.2", "sec.10")
            or any(k in heading for k in ("学校简介", "项目概况", "建设单位", "项目选址", "总平面", "结论", "建设模式", "招标", "代建"))
        )
        if not is_target:
            if can in ("sec.05.2.8", "sec.05.2.9", "sec.08"):
                for p in sec.get("paragraphs", [])[:15]:
                    if any(k in p["text"] for k in ("配电室", "路", "街", "小区", "西区", "东区", "南区", "北区", "学校", "校区")):
                        site_extra_parts.append(p["text"])
            elif can == "sec.05":
                for p in sec.get("paragraphs", [])[:35]:
                    if any(k in p["text"] for k in ("建设模式", "招标", "代建", "处", "亮马", "项目名称", "项目单位")):
                        site_extra_parts.append(p["text"])
                for tbl in sec.get("tables", [])[:3]:
                    for r in tbl[:12]:
                        rtxt = " ".join(r)
                        if any(k in rtxt for k in ("建设模式", "招标", "代建", "处", "亮马", "项目名称", "项目单位")):
                            site_extra_parts.append(rtxt)
            continue
        sec_txt_parts = [heading]
        for p in sec.get("paragraphs", [])[:35]:
            sec_txt_parts.append(p["text"])
        for tbl in sec.get("tables", [])[:3]:
            for r in tbl[:12]:
                sec_txt_parts.append(" ".join(r))
        joined = "\n".join(sec_txt_parts)
        if joined.strip():
            excerpts.append(joined[:3000])

    probe = "\n".join(excerpts + site_extra_parts)

    # 1. org_names: explicit labels + universities/colleges/consulting/admin bodies
    _VERB_PREFIX_RE = re.compile(
        r"^(?:本项目|该项目|拟由|目前|现有|原|该|本|各|为|是|由|以|对|在|到|从|向|把|被|与|和|及|了|的|有|无|可|能|要|应|须|均|非|中共|完善|提升|位于|地处|属于|依托|引入|形成|成为|作为|满足|按照|通过|围绕|显著|荒地及|紧邻|邻近|临近|围为|过在)+"
    )

    def _trim_ent(s: str) -> str:
        prev = None
        cur = s.strip()
        while cur != prev:
            prev = cur
            cur = _VERB_PREFIX_RE.sub("", cur).strip()
        return cur

    for pat in [
        r"(?:建设单位|项目单位|编制单位|委托单位|法人单位)[：:为是\s]+([\u4e00-\u9fa5A-Za-z0-9（）()]{2,26})(?=[，。；、\n\s（(]|$)",
        r"(?:受|委托)([\u4e00-\u9fa5]{2,18}(?:大学|学院|中心|委员会|教委|学校))的?委托",
        r"([\u4e00-\u9fa5]{2,10}(?:大学|学院))",
        r"([\u4e00-\u9fa5]{2,16}(?:工程咨询有限公司|咨询有限公司|设计研究院|建筑设计院|教育服务保障中心|教委|教育局|人民政府))",
        r"((?:北京市|上海市)?(?:[\u4e00-\u9fa5]{2,4}区)?[\u4e00-\u9fa5]{2,12}(?:完全中学|实验小学|外国语学校|中心小学|附属中学|附中))",
        r"(?:^|由|经|归)([\u4e00-\u9fa5]{2,8}(?:基建规划处|规划处|基建处))",
        r"由([\u4e00-\u9fa5]{2,8}处)负责",
    ]:
        for m in re.findall(pat, probe):
            m = _trim_ent(m)
            if any(c in m for c in ("为", "是", "的", "将", "在", "被", "最", "一所", "绝大部分", "研究型", "高水平", "世界一流", "推进", "建成", "发展", "工作", "生活")):
                continue
            add_ent("org_names", m)

    # 2. campus_and_centers (never bleed across 大学/学院/学校/校区/片区 boundaries)
    for pat in [
        r"(?:大学|学院|学校)?([\u4e00-\u9fa5A-Za-z0-9]{2,8}(?:校区|片区))",
        r"(?:大学|学院|学校|校区|片区|与)?([\u4e00-\u9fa5]{2,12}(?:研究中心|研究院|实验室))",
    ]:
        for m in re.findall(pat, probe):
            for sep in ("大学", "学院", "学校", "校区", "片区"):
                if sep in m and not m.endswith(sep):
                    m = m.split(sep)[-1]
            m = _trim_ent(m)
            if len(m) < 3:
                continue
            if m in ("主校区", "新校区", "老校区", "该校区", "本校区", "各校区", "分校区", "校区分划", "既有校园", "校内各校区", "三个校区"):
                continue
            if any(w in m for w in ("聘请", "经常", "成为", "弥补", "通过", "降低", "划定", "相关", "知名", "其他", "国内", "国际", "行政部门", "重点", "经大学", "经大")):
                continue
            add_ent("campus_and_centers", m)

    # 3. buildings
    for m in re.findall(
        r"((?:原有)?(?:第[一二三四五六七八九十\d]+|[1-9]\d*[#号])(?:教学楼|实验楼|科研楼|综合楼|办公楼|宿舍楼))",
        probe,
    ):
        add_ent("buildings", m)
        if m.startswith("原有"):
            add_ent("buildings", m[2:])

    # 4. districts_and_plots (never match standard code numbers like GB 50011-2010)
    for pat in [
        r"(北京市|上海市|天津市|重庆市)",
        r"(?:北京市|上海市|天津市|重庆市|[\u4e00-\u9fa5]{2,4}省|[\u4e00-\u9fa5]{2,4}市|(?<![\u4e00-\u9fa5]))([\u4e00-\u9fa5]{2,3}(?:区|县))(?=[的、，。\s]|教委|政府|基本|教育|财政|规划|委|人民|$)",
        r"(?:朝阳|海淀|东城|西城|丰台|石景山|通州|顺义|昌平|大兴|房山|门头沟|怀柔|平谷|密云|延庆|虹口|杨浦|浦东新|徐汇|静安|黄浦|长宁|普陀|闵行|宝山|嘉定|松江|青浦|奉贤|金山|崇明|南山|福田|罗湖|天河|越秀|滨海新|和平|河西)区",
        r"(?:(?<![\u4e00-\u9fa5])|区|县)([\u4e00-\u9fa5]{2,4}(?:乡|镇|街道))",
        r"(\d{3,4}-\d{3,4}(?:号)?地块|\d{3,4}-\d{3,4}(?=\s*号?\s*地块))",
        r"([\u4e00-\u9fa5]{2,4}[A-Z])(?=(?:地块|棚户区|新建|片区|项目))",
        r"(壹·[\u4e00-\u9fa5]{2,6})(?=(?:附近|小区|项目|片区|[，。、\s]|$))",
        r"(亮马)(?=住宅|地块|J|附近)",
        r"([\u4e00-\u9fa5]{2,6}(?:北里|南里|东里|西里)(?:东区|西区|南区|北区|一区|二区|三区)?)",
        r"([\u4e00-\u9fa5]{2,4}住宅小区)",
        r"([\u4e00-\u9fa5]{2,6}(?:小区|新村|嘉园|家园))(?=[，。、\s东西南北新现]|$)",
        r"([\u4e00-\u9fa5]{2,4}地区)(?=[的、，。\s]|$)",
        r"(将台地区|将台(?=区域)|安贞学区|慧忠里(?:\d+号)?|慧忠北里(?:\d+号)?)",
        r"([\u4e00-\u9fa5]{2,4}学区)",
    ]:
        for m in re.findall(pat, probe):
            m = _trim_ent(m)
            if m.endswith(("地区", "学区", "北里", "南里", "东里", "西里", "东区", "西区", "南区", "北区", "一区", "二区", "三区")):
                stripped = re.sub(r"^(?:北京市|上海市|.*?[市区县乡校]|缓解|丰富|优化|推动)", "", m).strip()
                if len(stripped) >= 4:
                    m = stripped
            if len(m) < 2:
                continue
            if any(m.endswith(suf) for suf in ("校区", "片区", "园区", "市区", "城区", "山区", "郊区", "社区", "景区", "盲区", "功能区", "教学区", "运动区", "办公区", "生活区", "实验区", "核心区", "缓冲区", "保护区", "建成区", "防火分区", "防烟分区")):
                continue
            if m in ("居住小区", "住宅小区", "现状小区", "老旧小区", "周边小区", "邻近小区", "多个小区", "现状地区", "现状住宅小区", "周边住宅小区", "居住住宅小区", "老旧住宅小区", "新建住宅小区", "本学区", "该学区", "所在学区", "服务学区", "重点学区", "同属学区", "不同学区"):
                continue
            if any(w in m for w in ("重点", "多个", "相邻", "附近", "其他", "区域", "周边", "城乡", "规划")):
                continue
            add_ent("districts_and_plots", m)
            if "地块" in m:
                code_only = re.sub(r"号?地块$", "", m).strip()
                if code_only:
                    add_ent("districts_and_plots", code_only)
    # Extract named neighborhood clusters like "带动望京、酒仙桥、太阳宫等重点片区"
    for grp in re.findall(r"(?:带动|服务于|覆盖|辐射)([\u4e00-\u9fa5、，]{2,20})(?:等?(?:重点)?片区|区域)", probe):
        for tok in re.split(r"[、，]", grp):
            tok = _trim_ent(tok)
            if 2 <= len(tok) <= 5 and tok not in GENERIC_DISTRICT_STOPWORDS:
                add_ent("districts_and_plots", tok)
    # Also match standalone known districts/townships cleanly
    for m in re.findall(r"(朝阳区|海淀区|虹口区|杨浦区|浦东新区|徐汇区|将台乡|大屯街道|酒仙桥|驼房营)", probe):
        add_ent("districts_and_plots", m)

    # 5. nearby_schools (including specific 中学/小学/幼儿园 like 慧忠里小学, 北苑中学, 三里屯小学)
    for m in re.findall(
        r"((?:北京市|上海市)?(?:[\u4e00-\u9fa5]{2,4}区)?[\u4e00-\u9fa5]{2,14}(?:分校|附中|附属中学|实验小学|外国语学校|中心小学|中学|小学|幼儿园)(?:[\u4e00-\u9fa5]{2,6}校区)?)",
        probe,
    ):
        m = _trim_ent(m)
        if any(w in m for w in ("安置到", "成为", "作为", "十一个", "目前", "普通", "初级", "高级", "完全", "标准", "义务教育", "寄宿", "走读", "示范", "重点", "中小学", "集团", "新建", "既有", "周边", "附近", "配套", "规划", "所", "一所", "该", "对", "满足", "提升", "建设", "改善")):
            continue
        add_ent("nearby_schools", m)
    for m_intl in re.findall(r"([\u4e00-\u9fa5]{2,8}国际学校)", probe):
        add_ent("nearby_schools", m_intl)

    # 6. roads & rivers (stop cleanly before 为|是|规划|红线|宽度|现状; capture clean road/river name + optional number)
    for m_full, m_base in re.findall(
        r"(([\u4e00-\u9fa5]{2,6}(?:北一路|南一路|北路|南路|东路|西路|路|南街|北街|东街|西街|大道|大街|巷|胡同|河))(?:\d+号)?)(?=[，。、\s的之与及和至0-9（(为是规红宽现]|$)",
        probe,
    ):
        for m in (m_full, m_base):
            m = re.sub(r"^(?:.*?[东南西北](?:至|临|近|侧)|位于|包括|沿着|沿|至|临|近|紧邻|邻近|围为)", "", m).strip()
            m = _trim_ent(m)
            if len(m) < 2:
                continue
            if any(bad in m for bad in ("出入口", "管网", "管线", "车道", "思路", "链路", "电路", "网", "工程", "可行", "之", "于", "在", "从", "周边", "外部", "现状", "规划", "小区", "院落", "城市", "支路", "干路", "主路", "道路")):
                continue
            add_ent("roads", m)
            # Also add 3+ char proper street stem (e.g. 驼房营路 -> 驼房营, 酒仙桥南街 -> 酒仙桥) if not generic
            stem = re.sub(r"(?:北一路|南一路|北路|南路|东路|西路|南街|北街|东街|西街|路|街|大道|大街|胡同|河)(?:\d+号)?$", "", m)
            if len(stem) >= 3 and stem not in GENERIC_DISTRICT_STOPWORDS and stem not in GENERIC_ROAD_STOPWORDS:
                add_ent("districts_and_plots", stem)

    # River entities (e.g. "北至坝河绿地带" / "坝河以南" -> "坝河", excluding generic 运河/小河/内河)
    for seg in re.split(r"[，。、；\n\s]+", probe):
        seg_clean = re.sub(r"^(?:.*?[东南西北](?:至|侧为?|临|近)|位于|沿着|沿|至|临|近|紧邻|邻近|围为)", "", seg.strip())
        for rm in re.findall(r"([\u4e00-\u9fa5]{1,5}河)(?=[以南北东西绿岸段，。、\s]|$)", seg_clean):
            rm = _trim_ent(rm)
            if len(rm) < 2 or rm in GENERIC_ROAD_STOPWORDS:
                continue
            if any(bad in rm for bad in ("出入口", "管网", "管线", "工程", "可行", "之", "于", "在", "从", "周边", "现状", "规划", "城市")):
                continue
            add_ent("roads", rm)

    # Optional Tier-3 AI NER enrichment (frozen signature in SPEC §5.5)
    if use_ai:
        try:
            import ai_refiner

            fn = getattr(ai_refiner, "extract_report_entities_with_ai", None)
            if callable(fn):
                ai_ents = fn(report_name, excerpts[:8])
                if isinstance(ai_ents, dict):
                    for cat in entity_map:
                        for item in ai_ents.get(cat, []) or []:
                            if isinstance(item, str):
                                add_ent(cat, item)
        except Exception:
            pass

    for cat in entity_map:
        # Keep up to 80 entities (shortest core names + longest compounds, sorted by len desc for replacement)
        items = sorted(sets[cat], key=lambda x: (len(x) > 14, -len(x), x))[:80]
        entity_map[cat] = sorted(items, key=len, reverse=True)
    return entity_map


def extract_dynamic_forbidden_terms(report_name: str, parsed: Dict[str, Any], benchmarks: Dict[str, Any]) -> List[str]:
    """Backward-compatible flattened list of entities from extract_report_entities."""
    emap = extract_report_entities(report_name, parsed, benchmarks, use_ai=False)
    merged = set()
    for vals in emap.values():
        merged.update(vals)
    return sorted(merged, key=len, reverse=True)[:80]


def _placeholder_for_entity(cat: str, ent: str) -> str:
    if cat == "project_titles":
        return "<项目名称>"
    if cat == "org_names":
        if ent.endswith(("大学", "学院")):
            return "<高校名称>"
        if ent.endswith(("规划处", "基建处", "处")):
            return "<管理部门>"
        return "<建设单位>"
    if cat == "campus_and_centers":
        if any(k in ent for k in ("研究中心", "研究院", "实验室")):
            return "<研究中心>"
        return "<校区名称>"
    if cat == "buildings":
        return "<既有建筑>"
    if cat == "nearby_schools":
        return "<周边学校>"
    if cat == "roads":
        return "<周边道路>"
    if cat == "districts_and_plots":
        if "地块" in ent or re.fullmatch(r"\d{3,4}-\d{3,4}", ent) or re.fullmatch(r"[\u4e00-\u9fa5]{2,4}[A-Z]", ent):
            return "<项目地块>"
        if ent.endswith(("省", "市")):
            return "<所在省市>"
        return "<所在区县>"
    return "<项目名称>"


def delexicalize_text(
    text: str,
    entity_map: Dict[str, List[str]],
    benchmarks: Optional[Dict[str, Any]] = None,
) -> str:
    """Comprehensive deterministic de-lexicalization + trace artifact cleanup + post-masking guard."""
    out = clean_trace_artifacts(text)
    if not out:
        return ""

    # 1. Flatten & sort entities by length descending so compound entities replace cleanly
    replacements: List[Tuple[str, str]] = []
    seen_ent = set()
    for cat, vals in (entity_map or {}).items():
        for ent in vals or []:
            if not ent or len(ent) < 2 or ent in seen_ent:
                continue
            seen_ent.add(ent)
            replacements.append((ent, _placeholder_for_entity(cat, ent)))
    replacements.sort(key=lambda kv: len(kv[0]), reverse=True)

    # 1a. Protect standard/policy book titles 《...》 so citations like 《北京市中小学校办学条件标准》 are never mangled
    # Do NOT protect project/org/district-specific titles like 《上海财经大学...》 or 《朝阳区...》
    _sensitive_in_book = set()
    for _cat in ("project_titles", "org_names", "campus_and_centers", "buildings", "nearby_schools", "districts_and_plots"):
        _sensitive_in_book.update(v for v in (entity_map or {}).get(_cat, []) or [] if v and len(v) >= 2)

    book_stash: List[str] = []
    def _stash_book(m):
        bt = m.group(0)
        if any(s in bt for s in _sensitive_in_book):
            return bt
        book_stash.append(bt)
        return f"__FEASI_BOOK_{len(book_stash) - 1}__"
    out = re.sub(r"《[^》\n]{2,80}》", _stash_book, out)

    for ent, ph in replacements:
        if ent in out:
            out = out.replace(ent, ph)

    # 1b. Mask specific person names (professors / directors / team lists) and site coordinates
    out = re.sub(
        r"现有[\u4e00-\u9fa5、，]{4,45}等多名(?:研究人员|学者|专家|教师|教授)",
        "现有<核心科研团队>等多名研究人员",
        out,
    )
    out = re.sub(
        r"(?<![\u4e00-\u9fa5])[\u4e00-\u9fa5]{2,3}(?=(?:教授|副教授|研究员|副研究员|院士|院长|副院长|名誉主任|主任|副主任))",
        "<负责人>",
        out,
    )
    out = re.sub(
        r"(?:由|院长|主任|副主任)[\u4e00-\u9fa5]{2,3}(?=(?:教授|副教授|担任))",
        lambda m: m.group(0)[:len(m.group(0)) - (3 if len(m.group(0)) >= 4 else 2)] + "<负责人>",
        out,
    )
    out = re.sub(
        r"(?:(?:北纬|南纬|东经|西经|纬度|经度)\s*\d+(?:\.\d+)?\s*[°度](?:\d+[′分])?(?:[，、\s]*)){1,2}",
        "<地理坐标>",
        out,
    )
    # Mask city short-name paired with project location/development phrases when city is in entity_map
    for city_full, city_short in (("北京市", "北京"), ("上海市", "上海"), ("天津市", "天津"), ("重庆市", "重庆")):
        if city_full in (entity_map or {}).get("districts_and_plots", []):
            out = re.sub(rf"(在|推进|提升|位于|服务){city_short}(?![地区市])", r"\1<所在省市>", out)

    # 2. Areas (colon format, prose, demolition, above, below, land, total)
    out = re.sub(
        r"(?:总用地面积|规划用地面积|建设用地面积|用地面积|占地面积)[：:为约为\s]*\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米|公顷)",
        "<用地面积>",
        out,
    )
    out = re.sub(
        r"(?:新建总建筑面积|改扩建后总建筑面积|总建筑面积)[：:为约为\s]*\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米)",
        "<总建筑面积>",
        out,
    )
    out = re.sub(
        r"(?:地上(?:地上)?(?:建筑)?面积|地上最大计容面积|其中地上|地上)(?:上限)?[：:为约为\s]*\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米)",
        "<地上面积>",
        out,
    )
    out = re.sub(
        r"(?:地下(?:地下)?(?:建筑)?面积|其中地下|地下)(?:上限)?[：:为约为\s]*\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米)",
        "<地下面积>",
        out,
    )
    out = re.sub(
        r"(?:拆除(?:校内房屋|原建筑|原有[^，。]{0,12})?面积|拆除面积|拆除[^\d。\n]{0,10})[：:为约为\s]*\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米)",
        "<拆除面积>",
        out,
    )
    out = re.sub(
        r"(?:地上|地下|总|新建|计容)[^\n。，,]{0,12}?(?:建筑面积|计容面积)[^\n。，,0-9]{0,8}\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米)(?!\s*/\s*人)",
        "<建筑面积>",
        out,
    )
    out = re.sub(
        r"(?<![人均每])建筑面积[：:为约为\s]*\d[\d,]*(?:\.\d+)?\s*(?:m2|㎡|平方米)(?!\s*/\s*人)",
        "<建筑面积>",
        out,
    )

    # 3. All RMB amounts (万元 / 亿元)
    out = re.sub(
        r"(?:人民币)?\s*(?:XXXX|\d[\d,]*(?:\.\d+)?)\s*(?:万元|亿元)",
        "<金额>",
        out,
    )

    # 4. Durations (工期 xx 个月)
    out = re.sub(
        r"(?:建设工期|总工期|工期)[^。\n，,]{0,12}?\d+\s*个?月",
        "<建设工期>",
        out,
    )

    # 5. Project schedule year/month dates (preserve standard edition years like 2016年版 / GB 50352-2019)
    out = re.sub(
        r"(?:自|于|至|预计于)?20\d{2}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?(?:初|底)?",
        "<时间节点>",
        out,
    )
    out = re.sub(
        r"(?:自|于|至|预计于)20\d{2}\s*年(?!\s*(?:版|度|末|底))",
        "<时间节点>",
        out,
    )

    # 6. Project-specific classes / students / staff (keep statutory 45人/班, 50年, 8度, 30%, 0.80)
    out = re.sub(
        r"\d+\s*(?:个)?(?:教学)?班(?:\s*[（(]\s*\d+\s*[人名个]\s*[）)])?(?!级)",
        "<办学规模>",
        out,
    )
    out = re.sub(
        r"(?:增加学位|新增学位|容纳|招生人数|在校生(?:数量)?|教职工(?:人数)?|专任教师)[^。\n，,]{0,8}?\d+\s*[人名个]",
        "<人员规模>",
        out,
    )

    # 7. Filter any leaked template pollution lines
    clean_lines = []
    for ln in out.splitlines():
        if any(bad in ln for bad in ("病房", "诊察室", "病人活动中心", "机申工程", "居住建筑设置了具备新风")):
            continue
        clean_lines.append(ln)
    out = "\n".join(clean_lines)

    # 7b. Exact benchmark measurements >= 500 in formulas (e.g. 19200×9%=1728m2)
    bm_map = [
        ("land_m2", "<用地面积>"),
        ("gfa_m2", "<总建筑面积>"),
        ("above_m2", "<地上面积>"),
        ("below_m2", "<地下面积>"),
        ("demolition_m2", "<拆除面积>"),
        ("investment_wan", "<金额>"),
    ]
    for bkey, bph in bm_map:
        val = (benchmarks or {}).get(bkey)
        if isinstance(val, (int, float)) and val >= 500:
            cands = {str(val), str(int(round(val))), str(int(val))}
            for sval in sorted(cands, key=len, reverse=True):
                if len(sval) >= 3:
                    out = re.sub(rf"(?<![\d.]){re.escape(sval)}(?![\d.])", bph, out)

    # 8. Post-masking verification pass guaranteeing zero entity_map leakage
    for ent, ph in replacements:
        if ent in out:
            out = out.replace(ent, ph)

    # 9. Collapse adjacent duplicate identical placeholders (e.g. <所在区县><所在区县>) & restore protected book titles
    out = re.sub(r"(<[^<>\n]{2,10}>)(?:\s*\1)+", r"\1", out)
    for b_idx, b_orig in enumerate(book_stash):
        out = out.replace(f"__FEASI_BOOK_{b_idx}__", b_orig)

    return out


def coarse_delexicalize(text: str, forbidden_terms: List[str], benchmarks: Dict[str, Any]) -> str:
    """Backward-compatible wrapper routing through delexicalize_text."""
    emap: Dict[str, List[str]] = {
        "org_names": [],
        "campus_and_centers": [],
        "buildings": [],
        "districts_and_plots": [],
        "nearby_schools": [],
        "roads": [],
    }
    for term in forbidden_terms or []:
        if not term:
            continue
        if "地块" in term or term.endswith(("乡", "镇", "街道", "区", "县", "市", "省")):
            emap["districts_and_plots"].append(term)
        elif term.endswith(("路", "街", "河", "胡同", "大道")):
            emap["roads"].append(term)
        elif any(k in term for k in ("校区", "片区", "研究中心", "研究院", "实验室")):
            emap["campus_and_centers"].append(term)
        elif "教学楼" in term or "实验楼" in term:
            emap["buildings"].append(term)
        else:
            emap["org_names"].append(term)
    return delexicalize_text(text, emap, benchmarks)


def _extract_auto_dimensions(
    paras: List[str],
    child_headings: List[str],
    tables: Optional[List[str]] = None,
) -> List[str]:
    """Tier-1 dimension extractor stripping multi-level prefixes (4.2.1 -> 自然条件, never 2.1)."""
    dims: List[str] = []
    for h in child_headings:
        ch = strip_heading_prefix(h)
        if 2 <= len(ch) <= 24 and ch not in dims:
            dims.append(ch)
    for p in paras[:20]:
        m = re.match(
            r"^(?:[（(]?\d+(?:\.\d+)*[）)\.、\s　]+|[①-⑩]|[一二三四五六七八九十]+、)\s*([^：:。，,\n]{2,18})[：:]",
            p,
        )
        if m:
            topic = strip_heading_prefix(m.group(1))
            if 2 <= len(topic) <= 18 and topic not in dims:
                dims.append(topic)
    for tbl in (tables or [])[:3]:
        for col in tbl.split("｜"):
            c = col.strip()
            if (
                2 <= len(c) <= 14
                and not re.fullmatch(r"[\d.,%+\-/]+", c)
                and not _is_generic_dim_header(c)
                and c not in dims
            ):
                dims.append(c)
    return dims[:6]


def _is_standard_citation_line(line: str) -> bool:
    s = line.strip()
    if len(s) > 95 or len(s) < 6:
        return False
    core = re.sub(r"^\s*(?:[（(]?\d+[）)\.、]|[•·\-])\s*", "", s).strip()
    if re.search(
        r"耐火等级|抗震设防|外墙保温|幕墙|无障碍坡道|消防水池|总计算负荷|变压器|基本风压|基本雪压|钢筋混凝土|加气混凝土",
        core,
    ):
        return False
    has_book = "《" in core and "》" in core
    has_code = bool(re.search(r"(?:GB|JGJ|DB|CJJ|CECS|YB|SY|SL|DL|JTJ|建标)\s*[\d/]+", core, re.I))
    return has_book or has_code


def _fold_standard_citations(paras: List[str]) -> List[str]:
    """Fold >= 3 consecutive standard citation lines into a single summary line."""
    out: List[str] = []
    buf: List[str] = []

    def flush_buf():
        if not buf:
            return
        if len(buf) >= 3:
            # Remove preceding bare "设计依据" subheader if right before folded standards
            if out and re.fullmatch(r"(?:\d+\s*)?(?:设计依据|用能标准|评价标准|编制依据)[：:]?", out[-1].strip()):
                out.pop()
            first_m = re.search(r"《([^》]{2,24})》", buf[0])
            first_name = f"《{first_m.group(1)}》" if first_m else "相关国家与地方规范"
            out.append(f"（设计依据涵盖{first_name}等 {len(buf)} 项现行标准规范）")
        else:
            out.extend(buf)
        buf.clear()

    for p in paras:
        if _is_standard_citation_line(p):
            buf.append(p)
        else:
            flush_buf()
            out.append(p)
    flush_buf()
    return out


def _balanced_sample_paras(
    buckets: List[Tuple[str, List[str]]],
    max_chars: int = 4000,
) -> str:
    """Fold standard lists and balanced-sample substantive paragraphs across all subtopics up to max_chars."""
    folded_buckets: List[Tuple[str, List[str]]] = []
    for topic, plist in buckets:
        folded = _fold_standard_citations(plist)
        if folded:
            folded_buckets.append((topic, folded))
    if not folded_buckets:
        return ""

    selected_per_bucket: List[List[str]] = [[] for _ in folded_buckets]
    idx_per_bucket = [0] * len(folded_buckets)
    total_len = 0

    # Round-robin across subtopic buckets so later subtopics (e.g. 防火/无障碍/外立面/装修/绿建) are preserved
    while total_len < max_chars:
        progressed = False
        for b_idx, (topic, plist) in enumerate(folded_buckets):
            p_i = idx_per_bucket[b_idx]
            if p_i >= len(plist):
                continue
            cand = plist[p_i]
            idx_per_bucket[b_idx] += 1
            if p_i == 0 and topic and not cand.startswith(topic) and topic not in cand[:20]:
                # Keep subtopic anchor concise if helpful
                pass
            if total_len + len(cand) + 1 > max_chars:
                if total_len < max_chars * 0.85 and len(cand) > 120:
                    remain = max_chars - total_len - 2
                    if remain >= 60:
                        selected_per_bucket[b_idx].append(cand[:remain] + "…")
                        total_len = max_chars
                continue
            selected_per_bucket[b_idx].append(cand)
            total_len += len(cand) + 1
            progressed = True
            if total_len >= max_chars:
                break
        if not progressed:
            break

    merged: List[str] = []
    for b_idx, (topic, _) in enumerate(folded_buckets):
        items = selected_per_bucket[b_idx]
        if not items:
            continue
        if topic and len(folded_buckets) > 1 and not any(topic in it[:24] for it in items):
            merged.append(f"【{topic}】{items[0]}")
            merged.extend(items[1:])
        else:
            merged.extend(items)
    return "\n".join(merged)[:max_chars]


def _build_orthogonal_structure_and_dims(
    can_sec: str,
    clean_title: str,
    paras: List[str],
    child_headings: List[str],
    tables: List[str],
    industry_pack: Dict[str, Any],
    outline_pack: Dict[str, Any],
) -> Tuple[List[str], List[str], List[str]]:
    """Produce orthogonal micro_structure (3-5 reasoning steps) and coverage_dimensions (3-6 elements)."""
    dim_map = industry_pack.get("subsection_dimensions", {})
    ch_templates = outline_pack.get("chapter_templates", {})

    if can_sec in dim_map:
        meta = dim_map[can_sec]
        structure = list(meta.get("structure", []))[:5]
        dimensions = list(meta.get("dimensions", []))[:6]
    else:
        ch_id = ".".join(can_sec.split(".")[:2]) if can_sec.startswith("sec.") else "sec.05"
        tpl = ch_templates.get(ch_id, {})
        # Build structure grounded in actual subheadings or paragraph topic progression (avoid identical canned boilerplate)
        joined = "\n".join(paras[:12])
        structure = []
        clean_children = [re.sub(r"^[（(]?\d+[）).、\s]+", "", h).strip() for h in child_headings if h and len(h.strip()) >= 2]
        for ch_h in clean_children[:5]:
            if ch_h not in structure:
                structure.append(ch_h)
        if len(structure) < 2:
            # Extract real topic leads from numbered paragraphs like "(1) xxx：" or "1. xxx"
            for p in paras[:12]:
                m_lead = re.match(r"^(?:[（(]?\d+[）).、]|[一二三四五六七八九十]+、|【)([^：:。，,\n】]{2,18})(?:[：:】])", p)
                if m_lead:
                    lead = m_lead.group(1).strip()
                    if lead not in structure and len(lead) >= 2:
                        structure.append(lead)
                if len(structure) >= 5:
                    break
        if len(structure) < 2:
            for s_step in tpl.get("structure", []):
                if s_step not in structure:
                    structure.append(s_step)
                if len(structure) >= 4:
                    break
        if not structure:
            structure = [f"{clean_title}核心事实陈述", "边界约束与合规校核"]
        structure = structure[:5]

        # Build coverage_dimensions strictly orthogonal to structure (technical elements, cited standards, metric/table axes)
        dimensions = []
        for p in paras[:15]:
            for bm in re.findall(r"《([^》]{3,24})》", p):
                lbl = f"规范依据：{bm[:16]}"
                if lbl not in dimensions and len(dimensions) < 2:
                    dimensions.append(lbl)
        for tbl_hdr in tables[:2]:
            for raw_col in tbl_hdr.split("｜"):
                th = raw_col.strip()
                if th and 2 <= len(th) <= 14 and not _is_generic_dim_header(th) and not re.fullmatch(r"[\d.,%+\-/]+", th):
                    lbl = f"指标表：{th}"
                    if lbl not in dimensions:
                        dimensions.append(lbl)
                    break
        for d_auto in _extract_auto_dimensions(paras, [], tables):
            if d_auto not in structure and d_auto not in dimensions:
                dimensions.append(d_auto)
        for d_item in tpl.get("dimensions", []):
            if len(dimensions) >= 5:
                break
            if d_item not in dimensions and d_item not in structure:
                dimensions.append(d_item)
        if not dimensions:
            dimensions = [f"{clean_title}核心指标", "合规性约束条件", "工程/经济边界参数"]

    # Guarantee orthogonality: dimensions must never duplicate structure items
    struct_set = set(structure)
    dimensions = [d for d in dimensions if d not in struct_set]
    if not dimensions:
        dimensions = [f"{clean_title}核心参数", "规范约束要素", "实施保障口径"]
    if len(dimensions) < 2:
        for fallback_d in (f"{clean_title}量化指标", "合规边界要求", "配套衔接条件"):
            if fallback_d not in struct_set and fallback_d not in dimensions:
                dimensions.append(fallback_d)
            if len(dimensions) >= 3:
                break

    # Wording patterns
    wording_patterns: List[str] = []
    if tables:
        wording_patterns.append("结构化指标表格对照")
    if any(_is_standard_citation_line(p) for p in paras[:15]):
        wording_patterns.append("现行规范条款前置引用")
    if any(re.match(r"^(?:\d+[.．、]|（\d+）)", p) for p in paras[:15]):
        wording_patterns.append("分条编号列举阐述")
    if any(k in "\n".join(paras[:10]) for k in ("综上所述", "因此", "综上", "结论")):
        wording_patterns.append("总分总论证收敛")
    if not wording_patterns:
        wording_patterns = ["陈述事实与边界约束"]

    return structure[:5], dimensions[:6], wording_patterns[:4]


def build_reference_chunks(
    report_id: str,
    report_name: str,
    parsed: Dict[str, Any],
    benchmarks: Dict[str, Any],
    industry_pack: Dict[str, Any],
    lint_issues: Optional[List[Dict[str, Any]]] = None,
    entity_map: Optional[Dict[str, List[str]]] = None,
    use_ai: bool = False,
    outline_pack: Optional[Dict[str, Any]] = None,
) -> tuple:
    """Build de-lexicalized, quarantined reference skeletons across all 10 chapters (sec.01 ~ sec.10)."""
    if outline_pack is None:
        from docx_engine import load_yaml

        outline_pack = load_yaml("outline-gov304.yaml")

    if lint_issues is None:
        from linter_engine import lint_parsed_report

        lint_issues = lint_parsed_report(report_id, parsed, industry_pack, benchmarks=benchmarks)

    from linter_engine import extract_quarantined_para_keys

    qmap = extract_quarantined_para_keys(lint_issues)

    if entity_map is None:
        entity_map = extract_report_entities(report_name, parsed, benchmarks, use_ai=use_ai)

    forbidden_terms = sorted({e for vals in entity_map.values() for e in vals}, key=len, reverse=True)[:80]
    chunks: List[Dict[str, Any]] = []
    now = utc_now()

    grouped: Dict[str, Dict[str, Any]] = {}
    chapter_l2_seq: Dict[str, Dict[str, str]] = {}

    for sec_idx, sec in enumerate(parsed["sections"]):
        if sec.get("is_appendix"):
            continue
        can = sec.get("canonical_section", "")
        if not can.startswith("sec.") or can in ("sec.00", "sec.unmapped"):
            continue
        level = sec["level"]
        path = sec.get("path", [])
        heading = sec["heading"]
        clean_heading = strip_heading_prefix(heading)

        if can.startswith("sec.05.2."):
            sub_key = can.replace("sec.0", "")  # e.g. "5.2.3"
            gkey = f"52|{sub_key}"
            if gkey not in grouped:
                grouped[gkey] = {
                    "canonical_section": can,
                    "sub_key": sub_key,
                    "title": f"{sub_key} {clean_heading}",
                    "paras": [],
                    "buckets": [],
                    "tables": [],
                    "child_headings": [],
                    "quarantined_notes": [],
                }
            target = grouped[gkey]
            if level >= 3 and clean_heading and clean_heading != strip_heading_prefix(target["title"].split(" ", 1)[-1]):
                if clean_heading not in target["child_headings"]:
                    target["child_headings"].append(clean_heading)
            bucket_topic = clean_heading if level >= 3 else ""
        else:
            ch_num = int(can.split(".")[1])
            ch_id = f"sec.{ch_num:02d}"
            if level == 1:
                direct_paras = [p["text"].strip() for p in sec["paragraphs"] if len(p["text"].strip()) >= 18]
                if not direct_paras and not sec.get("tables"):
                    continue
                l2_title = heading
            else:
                l2_title = path[1] if len(path) >= 2 else heading
            clean_l2 = strip_heading_prefix(l2_title)

            # Avoid duplicating the 5.2 parent container when 5.2.x subsections exist
            if ch_num == 5 and clean_l2 in ("项目建设方案", "工程方案", "建筑工程方案", "项目规划设计方案", "规划设计方案") and level == 2 and not sec["paragraphs"]:
                continue

            ch_map = chapter_l2_seq.setdefault(ch_id, {})
            if clean_l2 not in ch_map:
                idx = len(ch_map) + 1
                if ch_num == 5 and idx >= 2:
                    idx += 1
                ch_map[clean_l2] = f"{ch_num}.{idx}"
            sub_key = ch_map[clean_l2]
            gkey = f"ch|{ch_id}|{sub_key}"
            if gkey not in grouped:
                grouped[gkey] = {
                    "canonical_section": ch_id,
                    "sub_key": sub_key,
                    "title": f"{sub_key} {clean_l2}",
                    "paras": [],
                    "buckets": [],
                    "tables": [],
                    "child_headings": [],
                    "quarantined_notes": [],
                }
            target = grouped[gkey]
            if level >= 3 and clean_heading and clean_heading != clean_l2 and clean_heading not in target["child_headings"]:
                target["child_headings"].append(clean_heading)
            bucket_topic = clean_heading if level >= 3 else ""

        sec_bucket_paras: List[str] = []
        for p_idx, p in enumerate(sec["paragraphs"]):
            t = p["text"].strip()
            if len(t) < 8:
                continue
            if (sec_idx, p_idx) in qmap:
                for reason in qmap[(sec_idx, p_idx)]:
                    note = f"已隔离({reason})"
                    if note not in target["quarantined_notes"]:
                        target["quarantined_notes"].append(note)
                continue
            # Also skip single-sentence lines containing hard placeholders or dirty cross-industry markers
            if re.search(r"XXXX|地勘报告后替换", t):
                note = "已隔离(占位符)"
                if note not in target["quarantined_notes"]:
                    target["quarantined_notes"].append(note)
                continue
            if len(t) >= 12 or _is_standard_citation_line(t):
                target["paras"].append(t)
                sec_bucket_paras.append(t)

        if sec_bucket_paras:
            # Sub-split long flat sections (like 将台乡 5.2.3) on short sub-header lines
            cur_topic = bucket_topic
            cur_list: List[str] = []
            for pt in sec_bucket_paras:
                if (
                    len(pt) <= 22
                    and not _is_standard_citation_line(pt)
                    and not re.search(r"[。；，]", pt)
                    and re.search(r"设计|防火|无障碍|装修|绿色|外立面|结构|给水|排水|节能", pt)
                ):
                    if cur_list:
                        target["buckets"].append((cur_topic, cur_list))
                        cur_list = []
                    cur_topic = strip_heading_prefix(pt)
                    if cur_topic not in target["child_headings"]:
                        target["child_headings"].append(cur_topic)
                else:
                    cur_list.append(pt)
            if cur_list:
                target["buckets"].append((cur_topic, cur_list))

        for tbl in sec["tables"]:
            if tbl and tbl[0]:
                hdr = "｜".join(c for c in tbl[0] if c)[:80]
                if hdr and hdr not in target["tables"]:
                    target["tables"].append(hdr)

    for g in sorted(grouped.values(), key=lambda x: subkey_sort_tuple(x["sub_key"])):
        raw_excerpt = _balanced_sample_paras(g["buckets"], max_chars=4000)
        if not raw_excerpt and not g["tables"]:
            continue
        if not raw_excerpt:
            raw_excerpt = "（本节核心内容为结构化表格：" + "；".join(g["tables"][:3]) + "）"
        raw_excerpt = clean_trace_artifacts(raw_excerpt)
        sanitized = delexicalize_text(raw_excerpt, entity_map, benchmarks)

        clean_title_body = g["title"].split(" ", 1)[-1]
        structure, dimensions, wording_patterns = _build_orthogonal_structure_and_dims(
            g["canonical_section"],
            clean_title_body,
            g["paras"],
            g["child_headings"],
            g["tables"],
            industry_pack,
            outline_pack,
        )
        dim_map = industry_pack.get("subsection_dimensions", {})
        meta = dim_map.get(g["canonical_section"], {})
        tables = g["tables"][:4] if g["tables"] else meta.get("tables", [])

        # Optional Tier-3 AI chunk distillation (graceful fallback)
        if use_ai:
            try:
                import ai_refiner

                fn = getattr(ai_refiner, "distill_reference_chunk_with_ai", None)
                if callable(fn):
                    res = fn(g["title"], g["canonical_section"], sanitized, tables)
                    if isinstance(res, dict) and res:
                        if res.get("sanitized_text"):
                            sanitized = delexicalize_text(res["sanitized_text"], entity_map, benchmarks)
                        if res.get("structure") and len(res["structure"]) >= 2:
                            structure = res["structure"][:5]
                        if res.get("dimensions") and len(res["dimensions"]) >= 2:
                            dims_ai = [d for d in res["dimensions"] if d not in set(structure)]
                            if dims_ai:
                                dimensions = dims_ai[:6]
                        if res.get("wording_patterns"):
                            wording_patterns = res["wording_patterns"][:4]
            except Exception:
                pass

        cid = "ref-" + hashlib.md5(f"{report_id}|{g['sub_key']}|{g['title']}".encode("utf-8")).hexdigest()[:10]
        chunks.append(
            {
                "id": cid,
                "report_id": report_id,
                "canonical_section": g["canonical_section"],
                "sub_key": g["sub_key"],
                "title": g["title"],
                "raw_excerpt": raw_excerpt,
                "sanitized_text": sanitized,
                "structure": structure,
                "dimensions": dimensions,
                "tables": tables,
                "wording_patterns": wording_patterns,
                "quarantined_notes": g["quarantined_notes"],
                "forbidden_terms": forbidden_terms,
                "updated_at": now,
            }
        )

    return chunks, forbidden_terms


def _ngrams(text: str) -> Counter:
    clean = re.sub(r"\s+", "", text.lower())
    c = Counter()
    for i in range(len(clean)):
        c[clean[i]] += 1
        if i + 1 < len(clean):
            c[clean[i : i + 2]] += 2
    return c


CITATION_CODE_RE = re.compile(
    r"DB(?:\d{2,4}(?:[/\\]?T\s*/?|\s*/\s*|\s+)|\d{2})\d+(?:[\-—\.]\d+)*(?:\s*[（(]\s*\d{4}年版\s*[）)])?"
    r"|(?:GB/T|GBJ|GB|JGJ/T|JGJ|CJJ/T|CJJ|CJ/T|CECS|CECA/GC|T/[A-Z]+|SL|TY\d+|建标)\s*[0-9A-Za-z]+(?:[\-—][0-9A-Za-z]+|\.\d+|\s*[—\-一]\s*\d{4})*(?:\s*[（(]\s*\d{4}年版\s*[）)])?"
    r"|(?:发改投资规|发改投资|发改价格|发改外资|发改办投资|计办投资|计发改价格|计价格|咨经|财建|财税|建市规|建质函|人社部发|京标价协|京价协|京计投资字|京财税|京教建|京人防发|京建发|京发改|京政办发|京政办|京装配联办发|国办发|国卫办基层函)\s*[〔\[\(（]\s*\d{4}\s*[〕\]\)）]\s*\d+\s*号"
    r"|(?:国务院令|国家发展改革委令|国家发展和改革委员会令|财政部令|住建部令|北京市人民政府令)\s*第?\s*\d+\s*号",
    re.I,
)

BASIS_SECTION_KW = (
    "设计依据", "编制依据", "用能标准", "评价标准", "评估依据",
    "取费依据", "建设依据", "环保标准", "标准规范", "主要依据",
    "工程建设其他费", "规划政策符合性",
)


def _infer_citation_discipline(canonical_section: str, section_heading: str, raw_text: str = "") -> str:
    can = (canonical_section or "").strip()
    h = (section_heading or "").strip()
    if can == "sec.05.2.3" or "建筑设计" in h:
        return "建筑"
    if can == "sec.05.2.4" or "结构设计" in h:
        return "结构"
    if can == "sec.05.2.5" or "给排水" in h:
        return "给排水"
    if can in ("sec.05.2.6", "sec.05.2.7") or any(k in h for k in ("暖通", "能源系统", "地热", "冷热")):
        return "暖通"
    if can == "sec.05.2.8" or any(k in h for k in ("电气", "强电", "弱电", "配电")):
        return "电气"
    if can == "sec.05.2.9" or "室外工程" in h:
        return "室外工程"
    if can in ("sec.05.2.1", "sec.05.2.2") or any(k in h for k in ("设计总说明", "总平面", "总图")):
        return "建筑"
    if can == "sec.07" or any(k in h for k in ("投资", "造价", "工程建设其他费", "预备费")):
        return "投资造价"
    if can == "sec.08" or any(k in h for k in ("节能", "环保", "环境", "节水", "能源")):
        return "节能环保"
    if can == "sec.06" and "消防" in (h + raw_text):
        return "建筑"
    return "综合"


def _clean_paired_citation_title(raw_title: str) -> str:
    s = re.sub(CITATION_CODE_RE, "", raw_title or "").strip()
    s = re.sub(r"[（(]\s*[）)]", "", s).strip()
    while s.endswith("（") and s.count("（") > s.count("）"):
        s = s[:-1].strip()
    while s.endswith("(") and s.count("(") > s.count(")"):
        s = s[:-1].strip()
    while len(s) >= 2:
        pair = None
        if s[0] == "（" and s[-1] == "）":
            pair = ("（", "）")
        elif s[0] == "(" and s[-1] == ")":
            pair = ("(", ")")
        if not pair:
            break
        open_c, close_c = pair
        depth = 0
        closes_at_end = True
        for idx, ch in enumerate(s):
            if ch == open_c:
                depth += 1
            elif ch == close_c:
                depth -= 1
                if depth == 0 and idx < len(s) - 1:
                    closes_at_end = False
                    break
        if closes_at_end and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def extract_report_citations(report_id: str, parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    """0-Token design-basis & inline citation extractor running BEFORE _fold_standard_citations."""
    from standards_engine import clean_extracted_code, normalize_code

    now = utc_now()
    citations: List[Dict[str, Any]] = []
    seen_keys = set()

    def _add_cit(
        can_sec: str,
        sub_key: str,
        heading: str,
        raw_title: str,
        raw_code: str,
        raw_text: str,
    ) -> None:
        raw_title = (raw_title or "").strip()
        if raw_code:
            raw_code = re.sub(r"^(DB\d+)\\T\s*", r"\1/T ", raw_code.strip(), flags=re.I)
            raw_code = clean_extracted_code(raw_code)
        else:
            raw_code = ""
        code_norm = normalize_code(raw_code) if raw_code and raw_code != "—" else ""
        if not raw_title and not code_norm:
            return
        dedup_k = (can_sec, code_norm or re.sub(r"[\s《》]", "", raw_title))
        if dedup_k in seen_keys:
            return
        seen_keys.add(dedup_k)
        disc = _infer_citation_discipline(can_sec, heading, raw_text)
        cid = "cit-" + hashlib.md5(f"{report_id}|{can_sec}|{code_norm or raw_title}|{raw_text[:40]}".encode("utf-8")).hexdigest()[:10]
        citations.append(
            {
                "id": cid,
                "report_id": report_id,
                "canonical_section": can_sec,
                "sub_key": sub_key,
                "section_heading": heading,
                "discipline": disc,
                "raw_title": raw_title[:120],
                "raw_code": raw_code[:80],
                "code_norm": code_norm[:80],
                "raw_text": raw_text[:300],
                "matched_standard_id": "",
                "match_status": "missing_in_registry",
                "superseded_by": "",
                "note": "",
                "updated_at": now,
            }
        )

    for sec in parsed.get("sections", []):
        if sec.get("is_appendix") or sec.get("level", 0) == 0:
            continue
        can = sec.get("canonical_section", "")
        if not can or can in ("sec.00", "sec.unmapped"):
            continue
        heading = sec.get("heading", "")
        if can.startswith("sec.05.2."):
            sub_key = can.replace("sec.0", "")
        elif can.startswith("sec.") and can[4:6].isdigit():
            sub_key = f"{int(can[4:6])}.0"
        else:
            sub_key = can
        is_basis_sec = any(k in heading for k in BASIS_SECTION_KW)

        # Collect candidate text lines from paragraphs and tables
        lines: List[str] = [p.get("text", "") for p in sec.get("paragraphs", [])]
        for tbl in sec.get("tables", []):
            for row in tbl[:60]:
                lines.append(" | ".join(c for c in row if c))

        in_basis_block = is_basis_sec
        for raw_ln in lines:
            ln = (raw_ln or "").strip()
            if not ln:
                continue
            if re.match(r"^(?:\d+[.．、\s]*)?(?:设计依据|编制依据|用能标准|评价标准|评估依据|取费依据|建设依据|环保标准)", ln) and len(ln) <= 30:
                in_basis_block = True
                continue
            if in_basis_block and len(ln) <= 22 and re.match(r"^(?:\d+[.．、\s]*)?(?:工程概况|设计范围|主要技术|负荷计算|给水系统|排水系统|消防系统)", ln):
                in_basis_block = False

            has_book = "《" in ln and "》" in ln
            code_matches = list(CITATION_CODE_RE.finditer(ln))
            if not has_book and not code_matches:
                continue

            # Split multi-clause sentences cleanly if multiple 《...》 or codes appear
            book_matches = [
                bm for bm in re.finditer(r"《([^》《\n]{2,80})》", ln)
                if bm.group(1).strip() not in ("标准", "规范", "通知", "方案", "意见", "规划", "办法", "规定", "指南", "公告", "批复")
            ]
            if code_matches:
                used_books = set()
                for cm in code_matches:
                    c_str = cm.group(0).strip()
                    # Pair with enclosing or nearest preceding/adjacent 《...》 within 60 chars
                    paired_title = ""
                    best_dist = 999
                    best_bi = -1
                    for bi, bm in enumerate(book_matches):
                        if bi in used_books:
                            continue
                        if bm.start() <= cm.start() and cm.end() <= bm.end():
                            paired_title = _clean_paired_citation_title(bm.group(1))
                            best_bi = bi
                            best_dist = 0
                            break
                        if bm.end() <= cm.start() and cm.start() - bm.end() <= 60:
                            dist = cm.start() - bm.end()
                            if dist < best_dist:
                                best_dist = dist
                                paired_title = _clean_paired_citation_title(bm.group(1))
                                best_bi = bi
                        elif bm.start() >= cm.end() and bm.start() - cm.end() <= 15:
                            dist = bm.start() - cm.end()
                            if dist < best_dist:
                                best_dist = dist
                                paired_title = _clean_paired_citation_title(bm.group(1))
                                best_bi = bi
                    if best_bi >= 0:
                        used_books.add(best_bi)
                    _add_cit(can, sub_key, heading, paired_title, c_str, ln)
                # Remaining standalone 《...》 in basis sections or explicit standard titles without codes
                for bi, bm in enumerate(book_matches):
                    if bi not in used_books:
                        bt = bm.group(1).strip()
                        if in_basis_block or any(k in bt for k in ("规范", "标准", "规程", "导则", "规定", "办法", "条例", "通知", "规划", "纲要")):
                            _add_cit(can, sub_key, heading, bt, "", ln)
            elif book_matches:
                for bm in book_matches:
                    bt = bm.group(1).strip()
                    if in_basis_block or any(k in bt for k in ("规范", "标准", "规程", "导则", "规定", "办法", "条例", "通知", "指南")):
                        _add_cit(can, sub_key, heading, bt, "", ln)

    return citations


def two_stage_search_reference(
    query: str,
    canonical_section: str = "",
    top_k: int = 3,
    only_archived: bool = False,
    only_confirmed: bool = True,
    db_path: str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    conn = get_conn(db_path)
    sql = """
        SELECT rc.*, hr.name AS report_name, hr.archived AS report_archived,
               hr.industry AS report_industry, hr.region AS report_region
        FROM reference_chunks rc
        JOIN history_reports hr ON hr.id = rc.report_id
    """
    params: List[Any] = []
    conds = []
    if only_archived:
        conds.append("hr.archived = 1")
    if only_confirmed:
        conds.append("rc.confirmed = 1")
    if canonical_section:
        conds.append("(rc.canonical_section = ? OR rc.canonical_section LIKE ?)")
        params.extend([canonical_section, f"{canonical_section}%"])
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    rows = conn.execute(sql, params).fetchall()
    conn.close()

    if not rows:
        return {"stage1_matched_section": canonical_section or "all", "results": []}

    # Stage-1 auto section hint when caller only passes natural-language query (e.g. "7.1 投资估算 编制依据")
    inferred_sec = canonical_section
    q_str = (query or "").strip()
    if not inferred_sec and q_str:
        m_num = re.match(r"^(5\.2\.[1-9]|10|[1-9])(?:\.\d+)?\b", q_str)
        if m_num:
            raw_num = m_num.group(1)
            inferred_sec = f"sec.0{raw_num}" if raw_num.startswith("5.2.") else f"sec.{int(raw_num):02d}"
        else:
            kw_map = [
                ("sec.05.2.1", ("设计总说明",)),
                ("sec.05.2.2", ("总平面", "总图")),
                ("sec.05.2.3", ("建筑设计", "无障碍", "防火疏散")),
                ("sec.05.2.4", ("结构设计", "抗震")),
                ("sec.05.2.5", ("给排水", "给水", "雨水")),
                ("sec.05.2.6", ("暖通", "空调", "供暖", "冷水机组")),
                ("sec.05.2.7", ("能源系统", "地源热泵")),
                ("sec.05.2.8", ("电气", "强电", "弱电", "配电")),
                ("sec.05.2.9", ("室外工程",)),
                ("sec.07", ("投资估算", "资金筹措", "二类费", "工程费", "预备费")),
                ("sec.09", ("风险管控", "社会稳定风险", "风险评价")),
                ("sec.08", ("生态环境", "节能", "节水", "社会影响")),
                ("sec.06", ("运营方案", "消防安全", "劳动安全")),
                ("sec.04", ("项目选址", "场址条件", "要素保障")),
                ("sec.03", ("需求分析", "办学规模", "产出方案")),
                ("sec.02", ("建设必要性", "项目背景", "规划政策")),
                ("sec.10", ("研究结论", "结论与建议")),
            ]
            for sec_id, kws in kw_map:
                if any(k in q_str for k in kws):
                    inferred_sec = sec_id
                    break

    q_vec = _ngrams(q_str or canonical_section)
    q_tokens = [tok for tok in re.split(r"[\s,，、/]+", q_str) if len(tok) >= 2]
    scored = []
    for r in rows:
        doc_text = f"{r['sub_key']} {r['title']} {r['dimensions_json']} {r['structure_json']} {r['sanitized_text'][:600]}"
        d_vec = _ngrams(doc_text)
        overlap = sum(min(q_vec[k], d_vec[k]) for k in q_vec if k in d_vec)
        denom = math.sqrt(max(sum(v * v for v in q_vec.values()), 1)) * math.sqrt(max(sum(v * v for v in d_vec.values()), 1))
        score = overlap / denom if denom else 0.0
        if inferred_sec and (r["canonical_section"] == inferred_sec or r["canonical_section"].startswith(inferred_sec)):
            score += 0.45
        if q_str and (q_str in r["title"] or q_str in r["sub_key"]):
            score += 0.5
        elif q_tokens:
            tok_hits = sum(1 for tk in q_tokens if tk in r["title"] or tk in r["sub_key"])
            score += 0.18 * tok_hits
        scored.append((score, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = []
    for sc, r in scored[:top_k]:
        keys = r.keys() if hasattr(r, "keys") else []
        results.append(
            {
                "id": r["id"],
                "report_id": r["report_id"],
                "report_name": r["report_name"],
                "report_industry": r["report_industry"] if "report_industry" in keys else "",
                "report_region": r["report_region"] if "report_region" in keys else "",
                "canonical_section": r["canonical_section"],
                "sub_key": r["sub_key"],
                "title": r["title"],
                "score": round(sc, 4),
                "sanitized_text": r["sanitized_text"],
                "structure": json.loads(r["structure_json"] or "[]"),
                "dimensions": json.loads(r["dimensions_json"] or "[]"),
                "tables": json.loads(r["tables_json"] or "[]"),
                "wording_patterns": json.loads(r["wording_patterns_json"] or "[]") if "wording_patterns_json" in keys else [],
                "quarantined_notes": json.loads(r["quarantined_notes_json"] or "[]") if "quarantined_notes_json" in keys else [],
                "refined": bool(r["refined"]),
                "confirmed": bool(r["confirmed"]),
            }
        )
    return {
        "stage1_matched_section": results[0]["canonical_section"] if results else (canonical_section or "sec.05"),
        "results": results,
    }
