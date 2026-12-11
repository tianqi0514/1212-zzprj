from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

PACKS_DIR = Path(__file__).parent / "packs"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
TARGET_HIGHLIGHT_COLORS = {"yellow", "green", "cyan", "lightGray"}
SOURCE_CATEGORIES = [
    "标准规定",
    "输入数据",
    "可复用段落",
    "AI写作推理计算",
    "写作批注/编排指引",
]
TABLE_CAPTION_RE = re.compile(r"^(?:附)?表\s*[\d一二三四五六七八九十]+(?:[\-—－.\s]+\d+)?(?:\s*[：:.\s　].*)?$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_yaml(name: str) -> Dict[str, Any]:
    with open(PACKS_DIR / name, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_industry_pack(industry: str) -> Dict[str, Any]:
    if industry in ("高校科研", "科研设施"):
        p = PACKS_DIR / "pack-research.yaml"
        if p.exists():
            return load_yaml("pack-research.yaml")
    return load_yaml("pack-edu.yaml")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def clean_report_title(filename: str) -> str:
    """Strip upload timestamps, leading item indices, doc-type prefixes, and trailing revision tags."""
    raw = str(filename or "").strip()
    if raw.lower().endswith((".docx", ".doc", ".pdf")):
        raw = Path(raw).stem
    s = re.sub(r"^\d{13}-", "", raw).strip()
    s = re.sub(r"^可研[-—_\s]*", "", s).strip()
    if not re.match(r"^20\d{2}\s*年", s):
        s = re.sub(r"^\d{1,3}[\.．、_\-\s]*(?=[\u4e00-\u9fa5A-Za-z])", "", s).strip()
    s = re.sub(r"^可研[-—_\s]*", "", s).strip()
    s = re.sub(r"（还原稿）|\(还原稿\)", "", s)
    s = re.sub(r"[-—]?会上标注版", "", s)
    s = re.sub(r"可行性研究报告.*$", "", s)
    s = re.sub(r"20\d{6}.*$", "", s)
    s = s.strip(" -—_　")
    return s or raw


def _collect_text_recursive(
    node: ET.Element,
    outer_parts: List[str],
    txbx_items: List[str],
) -> None:
    """Recursively collect regular w:t text and deduplicated w:txbxContent paragraphs, skipping mc:Fallback."""
    tag = node.tag
    if tag == f"{MC}Fallback":
        return
    if tag == f"{W}txbxContent":
        for p in node.findall(f".//{W}p"):
            p_parts: List[str] = []
            _collect_plain_runs(p, p_parts)
            ptxt = "".join(p_parts).strip()
            if ptxt:
                txbx_items.append(ptxt)
        return
    if tag == f"{W}t":
        if node.text:
            outer_parts.append(node.text)
        return
    for child in node:
        _collect_text_recursive(child, outer_parts, txbx_items)


def _collect_plain_runs(node: ET.Element, parts: List[str]) -> None:
    if node.tag == f"{MC}Fallback":
        return
    if node.tag == f"{W}t":
        if node.text:
            parts.append(node.text)
        return
    for child in node:
        _collect_plain_runs(child, parts)


def _extract_paragraph_text(elem: ET.Element) -> str:
    """Unified OpenXML text extractor for both body <w:p> and table <w:tc>."""
    outer_parts: List[str] = []
    txbx_items: List[str] = []
    _collect_text_recursive(elem, outer_parts, txbx_items)
    outer_txt = "".join(outer_parts).strip()
    if txbx_items:
        seen = set()
        deduped = []
        for item in txbx_items:
            norm = re.sub(r"\s+", " ", item).strip()
            if norm and norm not in seen:
                seen.add(norm)
                deduped.append(norm)
        txbx_txt = "；".join(deduped)
        if outer_txt and txbx_txt and txbx_txt not in outer_txt:
            return f"{outer_txt}；{txbx_txt}"
        return outer_txt or txbx_txt
    return outer_txt


def _extract_run_highlights(elem: ET.Element) -> Tuple[Set[str], List[Dict[str, str]]]:
    """Extract paragraph highlight colors and contiguous merged run_highlights (skipping mc:Fallback/txbxContent)."""
    all_colors: Set[str] = set()
    spans: List[Dict[str, str]] = []
    cur_color = ""
    cur_parts: List[str] = []

    def flush():
        nonlocal cur_color, cur_parts
        if cur_color and cur_color in TARGET_HIGHLIGHT_COLORS:
            txt = "".join(cur_parts).strip()
            if txt:
                spans.append({"color": cur_color, "text": txt})
        cur_color = ""
        cur_parts = []

    def walk(node: ET.Element):
        nonlocal cur_color, cur_parts
        tag = node.tag
        if tag in (f"{MC}Fallback", f"{W}txbxContent"):
            return
        if tag == f"{W}r":
            rPr = node.find(f"{W}rPr")
            col = ""
            if rPr is not None:
                hl = rPr.find(f"{W}highlight")
                if hl is not None:
                    v = hl.attrib.get(f"{W}val", "")
                    if v and v != "none":
                        col = v
                        all_colors.add(v)
            rt_parts: List[str] = []
            for t in node.findall(f"{W}t"):
                if t.text:
                    rt_parts.append(t.text)
            rt = "".join(rt_parts)
            if not rt:
                return
            if col == cur_color:
                if col:
                    cur_parts.append(rt)
            else:
                flush()
                cur_color = col
                cur_parts = [rt] if col else []
            return
        for child in node:
            walk(child)

    walk(elem)
    flush()
    return all_colors, spans


def _extract_comment_events_and_anchors(
    elem: ET.Element,
) -> Tuple[List[str], List[str], List[str], Dict[str, str]]:
    """Walk a <w:p> (or <w:tc>) in order to collect commentRangeStart/End/Reference IDs and inline anchor substrings."""
    starts: List[str] = []
    ends: List[str] = []
    refs: List[str] = []
    open_buffers: Dict[str, List[str]] = {}
    anchors: Dict[str, str] = {}

    def walk(node: ET.Element):
        tag = node.tag
        if tag in (f"{MC}Fallback", f"{W}txbxContent"):
            return
        if tag == f"{W}commentRangeStart":
            cid = node.attrib.get(f"{W}id", "")
            if cid:
                starts.append(cid)
                open_buffers.setdefault(cid, [])
            return
        if tag == f"{W}commentRangeEnd":
            cid = node.attrib.get(f"{W}id", "")
            if cid:
                ends.append(cid)
                if cid in open_buffers:
                    anc = "".join(open_buffers.pop(cid)).strip()
                    if anc:
                        anchors[cid] = anc
            return
        if tag == f"{W}commentReference":
            cid = node.attrib.get(f"{W}id", "")
            if cid:
                refs.append(cid)
            return
        if tag == f"{W}t":
            if node.text and open_buffers:
                for buf in open_buffers.values():
                    buf.append(node.text)
            return
        for child in node:
            walk(child)

    walk(elem)
    for cid, buf in open_buffers.items():
        anc = "".join(buf).strip()
        if anc and cid not in anchors:
            anchors[cid] = anc
    return starts, ends, refs, anchors


def _extract_cell_text(tc: ET.Element) -> str:
    p_texts = []
    for p in tc.findall(f"{W}p"):
        t = _extract_paragraph_text(p)
        if t:
            p_texts.append(t)
    if p_texts:
        return " ".join(p_texts).replace("\n", " ").strip()
    return _extract_paragraph_text(tc).replace("\n", " ").strip()


def _extract_cell_highlights(tc: ET.Element) -> Tuple[Set[str], List[Dict[str, str]]]:
    colors: Set[str] = set()
    spans: List[Dict[str, str]] = []
    ps = tc.findall(f"{W}p")
    if not ps:
        return _extract_run_highlights(tc)
    for p in ps:
        cset, pspans = _extract_run_highlights(p)
        colors.update(cset)
        spans.extend(pspans)
    return colors, spans


def _is_appendix_heading(heading: str) -> bool:
    h = (heading or "").strip()
    if not h:
        return False
    if any(k in h for k in ("附表", "附图", "附件", "附录", "目录")):
        return True
    if re.match(r"^(?:第\s*[0-9一二三四五六七八九十]+\s*章[\s　]*)?(?:附录|附件|附表|附图)", h):
        return True
    return False


def parse_docx_structure(docx_path: str) -> Dict[str, Any]:
    """Fast OpenXML parser: skips embedded media binaries & mc:Fallback, deduplicates w:txbxContent, captures run highlights, comment anchors & table captions."""
    p = Path(docx_path)
    with zipfile.ZipFile(p) as z:
        style_names: Dict[str, str] = {}
        if "word/styles.xml" in z.namelist():
            sroot = ET.fromstring(z.read("word/styles.xml"))
            for st in sroot.findall(f"{W}style"):
                sid = st.attrib.get(f"{W}styleId", "")
                nm = st.find(f"{W}name")
                style_names[sid] = nm.attrib.get(f"{W}val", sid) if nm is not None else sid

        comments: List[Dict[str, Any]] = []
        comments_by_id: Dict[str, Dict[str, Any]] = {}
        if "word/comments.xml" in z.namelist():
            croot = ET.fromstring(z.read("word/comments.xml"))
            for c in croot.findall(f"{W}comment"):
                cid = str(c.attrib.get(f"{W}id", ""))
                cobj: Dict[str, Any] = {
                    "id": cid,
                    "author": c.attrib.get(f"{W}author", ""),
                    "date": c.attrib.get(f"{W}date", ""),
                    "text": _extract_paragraph_text(c),
                    "canonical_section": "",
                    "section_heading": "",
                    "anchor_text": "",
                    "section_idx": None,
                    "para_idx": None,
                }
                comments.append(cobj)
                if cid:
                    comments_by_id[cid] = cobj

        doc = ET.fromstring(z.read("word/document.xml"))
        body = doc.find(f"{W}body")

        sections: List[Dict[str, Any]] = []
        cur_sec: Dict[str, Any] = {
            "heading": "封面与目录",
            "level": 0,
            "path": ["封面与目录"],
            "paragraphs": [],
            "tables": [],
            "table_metas": [],
            "highlights": [],
            "heading_run_highlights": [],
            "comment_refs": [],
            "is_appendix": False,
        }
        sections.append(cur_sec)
        h_stack: List[Tuple[int, str]] = []
        toc_entries: List[str] = []
        total_chars = 0
        table_count = 0
        in_md_table = False
        md_table_rows: List[List[str]] = []
        active_ranges: List[str] = []
        last_para_text = ""

        def bind_comments_to_section(
            cids: List[str],
            sec_idx: int,
            sec_obj: Dict[str, Any],
            para_idx: Optional[int],
            fallback_anchor: str,
            inline_anchors: Optional[Dict[str, str]] = None,
        ) -> None:
            for cid in cids:
                cobj = comments_by_id.get(str(cid))
                if not cobj:
                    continue
                if cobj.get("section_idx") is None:
                    cobj["section_idx"] = sec_idx
                    cobj["para_idx"] = para_idx
                    cobj["section_heading"] = sec_obj["heading"]
                anc = (inline_anchors or {}).get(str(cid)) or fallback_anchor
                if anc and not cobj.get("anchor_text"):
                    cobj["anchor_text"] = anc[:240]
                if cobj not in sec_obj["comment_refs"]:
                    sec_obj["comment_refs"].append(cobj)

        def infer_caption_from_prev() -> str:
            cand = re.sub(r"\s{2,}", " ", (last_para_text or "").strip())
            if cand and TABLE_CAPTION_RE.match(cand):
                return cand[:120]
            return ""

        def flush_md_table():
            nonlocal in_md_table, md_table_rows, table_count, last_para_text
            if md_table_rows:
                cap = infer_caption_from_prev()
                cur_sec["tables"].append(md_table_rows)
                cur_sec["table_metas"].append(
                    {
                        "table_index": table_count,
                        "caption": cap,
                        "cell_highlights": [],
                    }
                )
                table_count += 1
                last_para_text = ""
            in_md_table = False
            md_table_rows = []

        for elem in body:
            tag = elem.tag.replace(W, "")
            if tag == "commentRangeStart":
                cid = elem.attrib.get(f"{W}id", "")
                if cid and cid not in active_ranges:
                    active_ranges.append(cid)
                continue
            if tag == "commentRangeEnd":
                cid = elem.attrib.get(f"{W}id", "")
                if cid in active_ranges:
                    active_ranges.remove(cid)
                continue

            if tag == "p":
                txt = _extract_paragraph_text(elem)
                starts, ends, refs, inline_anchors = _extract_comment_events_and_anchors(elem)
                for cid in starts:
                    if cid not in active_ranges:
                        active_ranges.append(cid)
                para_comment_ids: List[str] = []
                for cid in active_ranges + starts + ends + refs:
                    if cid and cid not in para_comment_ids:
                        para_comment_ids.append(cid)
                for cid in ends:
                    if cid in active_ranges:
                        active_ranges.remove(cid)

                if not txt:
                    if para_comment_ids:
                        bind_comments_to_section(
                            para_comment_ids,
                            len(sections) - 1,
                            cur_sec,
                            None,
                            cur_sec["heading"],
                            inline_anchors,
                        )
                    continue

                # Handle markdown ```table blocks in reconstructed drafts (还原稿)
                stripped = txt.strip()
                if stripped.startswith("```table"):
                    flush_md_table()
                    in_md_table = True
                    continue
                if in_md_table:
                    if stripped.startswith("```"):
                        flush_md_table()
                        continue
                    if stripped.startswith("|") and "|" in stripped[1:]:
                        cells = [c.strip() for c in stripped.strip("|").split("|")]
                        if not all(re.fullmatch(r"[-:\s]*", c) for c in cells):
                            md_table_rows.append(cells)
                        continue
                    else:
                        flush_md_table()

                total_chars += len(txt)
                pPr = elem.find(f"{W}pPr")
                sname = ""
                outline_lvl = None
                if pPr is not None:
                    ps = pPr.find(f"{W}pStyle")
                    if ps is not None:
                        sname = style_names.get(ps.attrib.get(f"{W}val", ""), ps.attrib.get(f"{W}val", ""))
                    ol = pPr.find(f"{W}outlineLvl")
                    if ol is not None and ol.attrib.get(f"{W}val", "").isdigit():
                        outline_lvl = int(ol.attrib.get(f"{W}val")) + 1

                if "toc" in sname.lower():
                    toc_entries.append(txt)
                    if para_comment_ids:
                        bind_comments_to_section(
                            para_comment_ids,
                            len(sections) - 1,
                            cur_sec,
                            None,
                            txt,
                            inline_anchors,
                        )
                    continue

                # Determine heading level (including plain-text appendix headers)
                hlvl = None
                m_h = re.match(r"heading\s*(\d)", sname.lower())
                if m_h:
                    hlvl = int(m_h.group(1))
                elif outline_lvl is not None and outline_lvl <= 4 and len(txt) < 80:
                    hlvl = outline_lvl
                elif (
                    re.match(
                        r"^(?:第\s*[0-9一二三四五六七八九十]+\s*章[\s　]*)?(?:附录|附件|附表|附图)[一二三四五六七八九十\d]*(?:[\s　]|$|：|:)",
                        txt,
                    )
                    and len(txt) < 40
                ):
                    hlvl = 1
                elif (
                    re.match(r"^(?:附录|附件|附表|附图)\s*\d+(?:\.\d+)+", txt)
                    and len(txt) < 50
                ):
                    hlvl = 2
                elif re.match(r"^第\s*[0-9一二三四五六七八九十]+\s*章", txt) and len(txt) < 40 and not txt[-1].isdigit():
                    hlvl = 1

                # Collect highlights & merged run_highlights on this paragraph (skipping mc:Fallback)
                hls, run_hls = _extract_run_highlights(elem)

                if hlvl is not None and hlvl <= 4 and len(txt) < 90:
                    flush_md_table()
                    while h_stack and h_stack[-1][0] >= hlvl:
                        h_stack.pop()
                    h_stack.append((hlvl, txt))
                    cur_sec = {
                        "heading": txt,
                        "level": hlvl,
                        "path": [x[1] for x in h_stack],
                        "paragraphs": [],
                        "tables": [],
                        "table_metas": [],
                        "highlights": sorted(hls),
                        "heading_run_highlights": run_hls,
                        "comment_refs": [],
                        "is_appendix": False,
                    }
                    sections.append(cur_sec)
                    if para_comment_ids:
                        bind_comments_to_section(
                            para_comment_ids,
                            len(sections) - 1,
                            cur_sec,
                            -1,
                            txt,
                            inline_anchors,
                        )
                else:
                    p_idx = len(cur_sec["paragraphs"])
                    cur_sec["paragraphs"].append(
                        {
                            "text": txt,
                            "highlights": sorted(hls),
                            "run_highlights": run_hls,
                        }
                    )
                    if hls:
                        for c in hls:
                            if c not in cur_sec["highlights"]:
                                cur_sec["highlights"].append(c)
                    if para_comment_ids:
                        bind_comments_to_section(
                            para_comment_ids,
                            len(sections) - 1,
                            cur_sec,
                            p_idx,
                            txt,
                            inline_anchors,
                        )
                last_para_text = txt

            elif tag == "tbl":
                flush_md_table()
                caption = infer_caption_from_prev()
                rows_data: List[List[str]] = []
                cell_hls: List[Dict[str, Any]] = []
                tbl_comment_ids: List[str] = list(active_ranges)
                tbl_inline_anchors: Dict[str, str] = {}

                for tr in elem.findall(f".//{W}tr"):
                    tcs = tr.findall(f"{W}tc")
                    cells: List[str] = []
                    row_spans: List[Dict[str, Any]] = []
                    r_idx_candidate = len(rows_data)
                    for c_idx, tc in enumerate(tcs):
                        ctext = _extract_cell_text(tc)
                        cells.append(ctext)
                        c_colors, c_spans = _extract_cell_highlights(tc)
                        for col in c_colors:
                            if col not in cur_sec["highlights"]:
                                cur_sec["highlights"].append(col)
                        for sp in c_spans:
                            row_spans.append(
                                {
                                    "row": r_idx_candidate,
                                    "col": c_idx,
                                    "color": sp["color"],
                                    "text": sp["text"],
                                }
                            )
                        c_starts, c_ends, c_refs, c_ancs = _extract_comment_events_and_anchors(tc)
                        for cid in c_starts + c_ends + c_refs:
                            if cid and cid not in tbl_comment_ids:
                                tbl_comment_ids.append(cid)
                        for cid, anc in c_ancs.items():
                            tbl_inline_anchors.setdefault(cid, anc)
                        for cid in c_refs:
                            if ctext and cid not in tbl_inline_anchors:
                                tbl_inline_anchors[cid] = ctext
                        for cid in c_starts:
                            if cid not in active_ranges:
                                active_ranges.append(cid)
                        for cid in c_ends:
                            if cid in active_ranges:
                                active_ranges.remove(cid)
                    if any(cells):
                        rows_data.append(cells)
                        cell_hls.extend(row_spans)

                if rows_data:
                    cur_sec["tables"].append(rows_data)
                    cur_sec["table_metas"].append(
                        {
                            "table_index": table_count,
                            "caption": caption,
                            "cell_highlights": cell_hls,
                        }
                    )
                    table_count += 1
                    if tbl_comment_ids:
                        bind_comments_to_section(
                            tbl_comment_ids,
                            len(sections) - 1,
                            cur_sec,
                            None,
                            caption or " ".join(rows_data[0]),
                            tbl_inline_anchors,
                        )
                last_para_text = ""

        flush_md_table()

    # Detect old 15-chapter vs new 304 10-chapter
    h1_titles = [s["heading"] for s in sections if s["level"] == 1 and not _is_appendix_heading(s["heading"])]
    toc_h1 = [t for t in toc_entries if re.match(r"^第\s*\d+\s*章", t)]
    chapter_count = max(len(h1_titles), len(toc_h1))
    outline_type = (
        "旧15章 → 304已映射"
        if (chapter_count >= 13 or any("总论" in t for t in (h1_titles + toc_entries[:10])))
        else "304十章"
    )

    # Infer report date & project nature
    m_date = re.search(r"(20\d{2})(\d{2})(\d{2})", p.name)
    report_date = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}" if m_date else ""
    front_text = " ".join(x["text"] for x in sections[0]["paragraphs"][:25]) + " " + p.name
    project_nature = "改扩建" if ("改扩建" in front_text or "扩建" in p.name or "改造" in p.name) else "新建"

    return {
        "file_path": str(p),
        "file_name": p.name,
        "report_date": report_date,
        "outline_type": outline_type,
        "project_nature": project_nature,
        "total_chars": total_chars,
        "table_count": table_count,
        "comment_count": len(comments),
        "comments": comments,
        "sections": sections,
    }


REGION_RULES: List[Tuple[str, List[str]]] = [
    ("上海市", ["上海市", "上海", "虹口区", "杨浦区", "浦东新区", "浦东", "徐汇区", "静安区", "黄浦区", "长宁区", "普陀区", "闵行区", "宝山区", "嘉定区", "松江区", "青浦区", "奉贤区", "金山区", "崇明区", "沪委", "中山北一路", "国定路"]),
    ("北京市", ["北京市", "北京", "朝阳区", "海淀区", "东城区", "西城区", "丰台区", "石景山区", "通州区", "顺义区", "昌平区", "大兴区", "房山区", "门头沟区", "怀柔区", "平谷区", "密云区", "延庆区", "将台乡"]),
    ("天津市", ["天津市", "天津", "和平区", "河东区", "河西区", "南开区", "河北区", "红桥区", "滨海新区"]),
    ("重庆市", ["重庆市", "重庆", "渝中区", "江北区", "南岸区", "九龙坡区", "沙坪坝区", "渝北区", "巴南区"]),
    ("广东省", ["广东省", "广州", "深圳", "珠海", "佛山", "东莞", "中山市", "惠州", "江门", "湛江", "汕头", "南山区", "福田区", "天河区", "越秀区"]),
    ("浙江省", ["浙江省", "杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "台州"]),
    ("江苏省", ["江苏省", "南京", "无锡", "徐州", "常州", "苏州", "南通", "连云港", "淮安", "盐城", "扬州", "镇江", "泰州"]),
    ("四川省", ["四川省", "成都", "绵阳", "德阳", "宜宾", "泸州"]),
    ("湖北省", ["湖北省", "武汉", "宜昌", "襄阳", "荆州", "黄石"]),
    ("湖南省", ["湖南省", "长沙", "株洲", "湘潭", "衡阳", "岳阳"]),
    ("福建省", ["福建省", "福州", "厦门", "泉州", "漳州"]),
    ("山东省", ["山东省", "济南", "青岛", "烟台", "潍坊", "临沂"]),
    ("河南省", ["河南省", "郑州", "洛阳", "开封", "南阳"]),
    ("河北省", ["河北省", "石家庄", "唐山", "保定", "雄安", "廊坊", "秦皇岛"]),
    ("陕西省", ["陕西省", "西安", "咸阳", "宝鸡", "延安"]),
    ("安徽省", ["安徽省", "合肥", "芜湖", "蚌埠", "马鞍山"]),
    ("辽宁省", ["辽宁省", "沈阳", "大连", "鞍山"]),
    ("吉林省", ["吉林省", "长春", "吉林市"]),
]


def _collect_front_and_site_texts(parsed: Dict[str, Any]) -> Tuple[str, str]:
    """Return (cover_text, body_ch1_ch4_text) for region & industry detection."""
    cover_parts: List[str] = []
    body_parts: List[str] = []
    for idx, sec in enumerate(parsed.get("sections", [])):
        heading = sec.get("heading", "")
        can = sec.get("canonical_section", "")
        if sec.get("is_appendix"):
            continue
        paras_txt = " ".join(p["text"] for p in sec.get("paragraphs", [])[:15])
        tbl_txt = " ".join(" ".join(r) for tbl in sec.get("tables", [])[:2] for r in tbl[:10])
        if idx == 0 or can == "sec.00" or (idx <= 2 and sec.get("level", 0) <= 2 and "第一章" not in heading and "概述" not in heading):
            cover_parts.append(f"{heading} {paras_txt} {tbl_txt}")
        elif (
            can.startswith(("sec.01", "sec.02", "sec.03", "sec.04"))
            or any(k in heading for k in ("总论", "概述", "项目概况", "学校简介", "项目选址", "选址", "建设条件", "需求"))
        ):
            body_parts.append(f"{heading} {paras_txt}")
    return " ".join(cover_parts), " ".join(body_parts)


def detect_report_region(parsed: Dict[str, Any], filename: str = "") -> str:
    """Dynamically detect province/municipality from title, cover, Ch1 & Ch4 (zero hardcoded defaults)."""
    title = clean_report_title(filename or parsed.get("file_name", ""))
    cover_txt, body_txt = _collect_front_and_site_texts(parsed)
    scores: Dict[str, int] = {}
    for region, kws in REGION_RULES:
        sc = 0
        for kw in kws:
            if kw in title:
                sc += 12 if len(kw) >= 3 else 8
            if kw in cover_txt:
                sc += 6 * min(cover_txt.count(kw), 3)
            if kw in body_txt:
                sc += 2 * min(body_txt.count(kw), 8)
        if sc > 0:
            scores[region] = sc
    if not scores:
        return "全国"
    return max(scores.items(), key=lambda kv: kv[1])[0]


def detect_report_industry(parsed: Dict[str, Any], filename: str = "") -> str:
    """High-specificity industry classifier separating 高校科研 from K12 教育设施."""
    title = clean_report_title(filename or parsed.get("file_name", ""))
    cover_txt, body_txt = _collect_front_and_site_texts(parsed)
    combined_title = f"{title} {cover_txt}"
    full_probe = f"{combined_title} {body_txt[:4000]}"

    has_uni = any(k in full_probe for k in ("高校", "大学", "学院", "校区", "双一流"))
    has_research = any(k in full_probe for k in ("研究中心", "研究院", "实验室", "科研楼", "科研用房", "专职科研", "大数据研究"))
    if has_uni and has_research:
        return "高校科研"

    k12_hits = sum(
        full_probe.count(k)
        for k in ("完全中学", "初级中学", "高级中学", "九年一贯制", "小学", "幼儿园", "教学班", "中学", "中小学", "学位")
    )
    if k12_hits >= 1 and not (has_uni and "中学" not in combined_title and "小学" not in combined_title):
        return "教育设施"

    if has_research:
        return "高校科研"
    if any(k in full_probe for k in ("医院", "门诊楼", "病房", "卫生院", "医疗中心")):
        return "医疗卫生"
    if any(k in full_probe for k in ("养老院", "敬老院", "康养中心", "养老服务")):
        return "养老服务"
    if any(k in full_probe for k in ("博物馆", "图书馆", "文化馆", "美术馆", "剧场")):
        return "公共文化"
    if any(k in full_probe for k in ("体育馆", "体育场", "运动中心", "全民健身")):
        return "体育设施"
    if "学校" in full_probe or "教育" in full_probe:
        return "教育设施"
    return "通用房建"


def map_sections_to_canonical(sections: List[Dict[str, Any]], outline_pack: Dict[str, Any]) -> List[Dict[str, Any]]:
    canonical_defs = outline_pack.get("canonical_sections", [])
    mapped_list = []
    current_l1_can = "sec.unmapped"
    current_l1_appendix = False
    current_l2_sub52 = ""
    current_sub52_level = 0
    current_l2_override = ""
    seen_real_chapter = False

    def _sync_sec_comments(sec_obj: Dict[str, Any]) -> None:
        for cobj in sec_obj.get("comment_refs") or []:
            cobj["canonical_section"] = sec_obj["canonical_section"]
            cobj["section_heading"] = sec_obj["heading"]

    for sec in sections:
        if sec["level"] == 0:
            sec["canonical_section"] = "sec.00"
            sec["is_appendix"] = False
            _sync_sec_comments(sec)
            continue
        heading = sec["heading"]
        full_title = " / ".join(sec["path"])

        if sec["level"] == 1:
            current_l2_sub52 = ""
            current_sub52_level = 0
            current_l2_override = ""
            if _is_appendix_heading(heading):
                current_l1_can = "sec.unmapped"
                current_l1_appendix = True
                sec["canonical_section"] = "sec.unmapped"
                sec["is_appendix"] = True
                _sync_sec_comments(sec)
                mapped_list.append(
                    {
                        "heading": heading,
                        "level": sec["level"],
                        "path": " > ".join(sec["path"]),
                        "canonical_section": "sec.unmapped",
                        "is_appendix": True,
                    }
                )
                continue

            current_l1_appendix = False
            sec["is_appendix"] = False
            best_id = "sec.unmapped"
            best_score = 0
            for cdef in canonical_defs:
                if cdef["id"].count(".") >= 2:
                    continue
                score = 0
                for alias in cdef.get("aliases", []):
                    if alias == heading:
                        score = max(score, 100)
                    elif alias in heading:
                        score = max(score, 80 + len(alias))
                if score > best_score:
                    best_score = score
                    best_id = cdef["id"]

            # Cover/title L1 node before Chapter 1 -> sec.00
            has_ch_prefix = bool(re.match(r"^第\s*[0-9一二三四五六七八九十]+\s*章", heading))
            if (
                not seen_real_chapter
                and not has_ch_prefix
                and best_score == 0
                and len(sec.get("paragraphs", [])) <= 1
            ):
                best_id = "sec.00"
            elif has_ch_prefix or best_id != "sec.unmapped":
                seen_real_chapter = True

            current_l1_can = best_id
            sec["canonical_section"] = best_id
        else:
            if current_l1_appendix or _is_appendix_heading(heading):
                sec["canonical_section"] = "sec.unmapped"
                sec["is_appendix"] = True
                _sync_sec_comments(sec)
                if sec["level"] <= 3:
                    mapped_list.append(
                        {
                            "heading": heading,
                            "level": sec["level"],
                            "path": " > ".join(sec["path"]),
                            "canonical_section": "sec.unmapped",
                            "is_appendix": True,
                        }
                    )
                continue

            sec["is_appendix"] = False
            if current_l1_can == "sec.00":
                sec["canonical_section"] = "sec.00"
                _sync_sec_comments(sec)
                continue

            if sec["level"] == 2:
                current_l2_override = ""

            # Mixed-chapter explicit L2 routing (respecting parent L1 lock)
            if sec["level"] == 2 and current_l1_can == "sec.05":
                if any(k in heading for k in ("运营期管理", "项目运营期", "运营管理")):
                    current_l2_override = "sec.06"
            elif sec["level"] == 2 and current_l1_can == "sec.09":
                if "社会效益" in heading and "风险" not in heading:
                    current_l2_override = "sec.08"

            has_explicit_52x = bool(re.match(r"^5\.2\.\d+", heading.strip()))
            if (
                current_l2_sub52
                and sec["level"] > current_sub52_level
                and not has_explicit_52x
                and current_l1_can in ("sec.05", "sec.unmapped")
            ):
                best_id = current_l2_sub52
            else:
                if sec["level"] <= current_sub52_level:
                    current_l2_sub52 = ""
                    current_sub52_level = 0

                sub52_id = ""
                sub52_score = 0
                for cdef in canonical_defs:
                    if not cdef["id"].startswith("sec.05.2."):
                        continue
                    sc = 0
                    for alias in cdef.get("aliases", []):
                        if alias == heading:
                            sc = max(sc, 100)
                        elif alias in heading:
                            sc = max(sc, 80 + len(alias))
                    if sc > sub52_score:
                        sub52_score = sc
                        sub52_id = cdef["id"]

                parent_l2_title = sec["path"][1] if len(sec.get("path", [])) >= 2 else ""
                eligible_52x = (
                    sec["level"] == 2
                    or has_explicit_52x
                    or (
                        sec["level"] == 3
                        and any(k in parent_l2_title for k in ("项目建设方案", "工程方案", "建设方案", "规划设计方案"))
                    )
                )

                if sub52_score >= 82 and eligible_52x and current_l1_can in ("sec.05", "sec.unmapped"):
                    current_l2_sub52 = sub52_id
                    current_sub52_level = sec["level"]
                    best_id = sub52_id
                elif current_l2_override:
                    best_id = current_l2_override
                elif current_l1_can != "sec.unmapped":
                    best_id = current_l1_can
                else:
                    best_id = "sec.unmapped"
                    best_score = 0
                    for cdef in canonical_defs:
                        if cdef["id"] == "sec.01":
                            continue
                        score = 0
                        for alias in cdef.get("aliases", []):
                            if alias in ("编制依据", "主要技术经济指标", "研究过程"):
                                continue
                            if alias == heading:
                                score = max(score, 100)
                            elif alias in heading:
                                score = max(score, 80 + len(alias))
                            elif alias in full_title:
                                score = max(score, 40 + len(alias))
                        if score >= 80 and cdef["id"].count(".") >= 2:
                            score += 25
                        if score > best_score:
                            best_score = score
                            best_id = cdef["id"]
            sec["canonical_section"] = best_id

        _sync_sec_comments(sec)
        if sec["level"] <= 3:
            mapped_list.append(
                {
                    "heading": heading,
                    "level": sec["level"],
                    "path": " > ".join(sec["path"]),
                    "canonical_section": sec["canonical_section"],
                    "is_appendix": bool(sec.get("is_appendix", False)),
                }
            )
    return mapped_list


def _classify_highlight_source(color: str, context: str = "", color_map: Optional[Dict[str, str]] = None) -> str:
    if color_map is not None and color in color_map:
        return color_map[color]
    if color == "green":
        return "标准规定"
    if color == "yellow":
        return "输入数据"
    if color == "lightGray":
        return "可复用段落"
    if color == "cyan":
        return "AI写作推理计算"
    return "可复用段落"


_EDITORIAL_COMMENT_PATTERNS = (
    "绿色为标准",
    "黄色为输入",
    "灰色为可复用",
    "蓝色为AI",
    "AI可调研",
    "最后总结写",
    "与第十章基本一致",
    "第十章相同",
    "基本可复用",
    "其余为可复用",
    "根据提示词",
    "需要纳入报告",
    "其余设计方案与本节相同",
    "本节相同",
    "根据项目大小类型",
    "AI判断",
    "细微调整",
    "微调",
    "服用",
)


def _classify_comment_source_and_role(comment_text: str, anchor_text: str = "") -> Tuple[str, str]:
    ct = (comment_text or "").strip()
    at = (anchor_text or "").strip()
    if any(k in ct for k in _EDITORIAL_COMMENT_PATTERNS):
        return "写作批注/编排指引", "writing_guide"
    if any(k in ct for k in ("地勘报告", "文勘报告", "地勘", "文勘", "输入＋标准", "输入+标准", "补充")):
        return "输入数据", "data_source"
    if any(k in ct for k in ("需要计算", "参考公式", "计算", "公式", "推演", "推理")):
        return "AI写作推理计算", "data_source"
    if "标准" in ct:
        return "标准规定", "data_source"
    if "可复用" in ct or "复用" in ct:
        return "可复用段落", "data_source"
    if any(k in at for k in ("地质", "文物", "市政")):
        return "输入数据", "data_source"
    return "写作批注/编排指引", "writing_guide"


def _classify_comment_source(comment_text: str, anchor_text: str = "") -> str:
    cat, _ = _classify_comment_source_and_role(comment_text, anchor_text)
    return cat


_AGE_CONTEXT_KEYWORDS = (
    "树龄",
    "古树",
    "梧桐",
    "银杏",
    "清代",
    "明代",
    "迄今",
    "历史",
    "建于",
    "年前",
)

_FACT_NUM_RE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(m2|m3|㎡|m³|平方米|立方米|公顷|万元|亿元|人|名|个|辆|kW|kWh|kVA|MPa|%|年|个月)",
    re.I,
)


def _extract_fact_kv(span_text: str, context: str = "") -> Tuple[str, str, str]:
    txt = (span_text or "").strip()
    ctx_all = f"{txt} {context or ''}"
    has_age_ctx = any(k in ctx_all for k in _AGE_CONTEXT_KEYWORDS)

    fval = ""
    unit = ""
    for m_num in _FACT_NUM_RE.finditer(txt):
        cand_val = m_num.group(1).replace(",", "")
        cand_unit = m_num.group(2)
        if cand_unit == "年":
            if re.fullmatch(r"(?:19|20)\d{2}", cand_val):
                continue
            if has_age_ctx:
                continue
        fval = cand_val
        unit = cand_unit
        break

    if unit in ("m2", "㎡", "平方米"):
        unit = "m2"
    elif unit in ("m3", "m³", "立方米"):
        unit = "m3"

    fkey = ""
    m_lbl = re.match(r"^(?:[（(]\d+[）)]\s*)?([\u4e00-\u9fa5A-Za-z0-9/]{2,14})[：:]", txt)
    if m_lbl:
        fkey = m_lbl.group(1).strip()
    elif any(k in txt for k in ("日用水定额", "用水时间", "变化系数", "日用水量", "最大时用水量", "数量")):
        fkey = txt[:20]
    elif fval and context:
        for cand_k in ("总建筑面积", "地上建筑面积", "地下建筑面积", "用地面积", "总投资", "供水压", "学生人数", "教职工"):
            if cand_k in txt or cand_k in context:
                fkey = cand_k
                break
    return fkey, fval, unit


_PUNCT_START_RE = re.compile(r"^[。，、；：,.;:]")
_DUP_PREFIX_RE = re.compile(r"^((?:[（(]\d+[）)]\s*)?)([\u4e00-\u9fa5A-Za-z0-9]{2,12}[：:])\s*\2")
_BARE_TABLE_HEADERS = {
    "序号", "NO", "项目", "名称", "内容", "单位", "数量", "数值", "备注",
    "日用水定额", "用水时间", "变化系数", "日用水量", "最大时用水量",
    "标准值", "指标", "指标名称", "—", "-", "--", "无",
}


def _clean_fact_span(stxt: str) -> str:
    s = (stxt or "").strip()
    if not s:
        return ""
    s = _DUP_PREFIX_RE.sub(r"\1\2", s)
    return s.strip()


def _is_pure_title_span(stxt: str, heading: str, fval: str, is_heading_hl: bool = False) -> bool:
    if fval:
        return False
    s = (stxt or "").strip()
    if not s:
        return True
    h = (heading or "").strip()
    h_clean = re.sub(r"^(?:第\s*[0-9一二三四五六七八九十百]+\s*章[\s　]*|(?:[（(]?\d+(?:\.\d+)*[）)\.、\s　]+))", "", h).strip()
    has_sent_or_data = bool(re.search(r"[。；，,;：:=≤≥%％]", s))
    if is_heading_hl:
        return not has_sent_or_data and "《" not in s
    if not has_sent_or_data and "《" not in s and not re.search(r"\d", s):
        if s == h or s == h_clean:
            return True
        if len(s) <= 22 and re.search(r"(?:原则|方案|确定|性质|范围|说明|依据|必要性|概况|分析|选址|建设条件)$", s):
            return True
    return False


def extract_report_tables_and_facts(
    report_id: str,
    parsed: Dict[str, Any],
    color_map: Optional[Dict[str, str]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Extract structured report_tables and color-coded + commented report_facts (5 canonical categories)."""
    now = _utc_now()
    report_tables: List[Dict[str, Any]] = []
    report_facts: List[Dict[str, Any]] = []
    seen_fact_ids: Set[str] = set()
    global_tbl_idx = 0

    def _add_fact(fobj: Dict[str, Any]) -> None:
        fid = fobj["id"]
        if fid in seen_fact_ids:
            suffix = 1
            while f"{fid}-{suffix}" in seen_fact_ids:
                suffix += 1
            fid = f"{fid}-{suffix}"
            fobj["id"] = fid
        seen_fact_ids.add(fid)
        report_facts.append(fobj)

    for sec_idx, sec in enumerate(parsed.get("sections", [])):
        can_sec = sec.get("canonical_section") or ("sec.00" if sec.get("level") == 0 else "sec.unmapped")
        heading = sec.get("heading", "")
        loc_base = " > ".join(sec.get("path", [heading])[:3])

        # Tables
        metas = sec.get("table_metas") or []
        for t_i, tbl in enumerate(sec.get("tables", [])):
            if not tbl:
                continue
            meta = metas[t_i] if t_i < len(metas) else {}
            caption = meta.get("caption", "")
            headers = tbl[0] if tbl else []
            rows = tbl[1:] if len(tbl) > 1 else []
            tbl_idx = meta.get("table_index", global_tbl_idx)
            global_tbl_idx += 1
            report_tables.append(
                {
                    "id": "rtbl-" + hashlib.md5(f"{report_id}|{tbl_idx}|{can_sec}|{caption}".encode("utf-8")).hexdigest()[:10],
                    "report_id": report_id,
                    "table_index": tbl_idx,
                    "canonical_section": can_sec,
                    "section_heading": heading,
                    "caption": caption,
                    "headers": headers,
                    "rows": rows,
                    "headers_json": json.dumps(headers, ensure_ascii=False),
                    "rows_json": json.dumps(rows, ensure_ascii=False),
                    "row_count": len(rows),
                    "updated_at": now,
                }
            )
            # Table cell highlights (skip header row 0, punctuation-start, and empty header cells)
            for ch in meta.get("cell_highlights", []):
                col = ch.get("color", "")
                raw_stxt = ch.get("text", "")
                if col not in TARGET_HIGHLIGHT_COLORS or not raw_stxt.strip():
                    continue
                if int(ch.get("row", 0)) == 0:
                    continue
                if _PUNCT_START_RE.match(raw_stxt.lstrip()):
                    continue
                stxt = _clean_fact_span(raw_stxt)
                if not stxt:
                    continue
                ctx = f"{caption} {heading} {stxt}"
                src_cat = _classify_highlight_source(col, ctx, color_map=color_map)
                if not src_cat:
                    continue
                fkey, fval, unit = _extract_fact_kv(stxt, ctx)
                if not fval and (stxt in _BARE_TABLE_HEADERS or stxt.upper() in _BARE_TABLE_HEADERS):
                    continue
                loc = f"{loc_base} | {caption or '表格'}(R{ch.get('row', 0)+1}C{ch.get('col', 0)+1})"
                fid = "fact-" + hashlib.md5(f"{report_id}|tbl|{tbl_idx}|{ch.get('row')}|{ch.get('col')}|{col}|{stxt[:40]}".encode("utf-8")).hexdigest()[:10]
                _add_fact(
                    {
                        "id": fid,
                        "report_id": report_id,
                        "fact_kind": "annotation",
                        "fact_role": "data_source",
                        "canonical_section": can_sec,
                        "section_heading": heading,
                        "location": loc,
                        "source_category": src_cat,
                        "highlight_color": col,
                        "fact_key": fkey or stxt[:20],
                        "fact_value": fval,
                        "unit": unit,
                        "span_text": stxt[:300],
                        "comment_id": "",
                        "comment_author": "",
                        "comment_text": "",
                        "confirmed": 0,
                        "updated_at": now,
                    }
                )

        if sec.get("level", 0) == 0:
            continue

        # Heading highlights (skip pure title sentences & punctuation-start fragments)
        for h_idx, hsp in enumerate(sec.get("heading_run_highlights") or []):
            col = hsp.get("color", "")
            raw_stxt = hsp.get("text", "")
            if col not in TARGET_HIGHLIGHT_COLORS or not raw_stxt.strip():
                continue
            if _PUNCT_START_RE.match(raw_stxt.lstrip()):
                continue
            stxt = _clean_fact_span(raw_stxt)
            if not stxt:
                continue
            src_cat = _classify_highlight_source(col, f"{heading} {stxt}", color_map=color_map)
            if not src_cat:
                continue
            fkey, fval, unit = _extract_fact_kv(stxt, heading)
            if _is_pure_title_span(stxt, heading, fval, is_heading_hl=True):
                continue
            fid = "fact-" + hashlib.md5(f"{report_id}|h|{sec_idx}|{h_idx}|{col}|{stxt[:40]}".encode("utf-8")).hexdigest()[:10]
            _add_fact(
                {
                    "id": fid,
                    "report_id": report_id,
                    "fact_kind": "annotation",
                    "fact_role": "data_source",
                    "canonical_section": can_sec,
                    "section_heading": heading,
                    "location": f"{loc_base} (标题)",
                    "source_category": src_cat,
                    "highlight_color": col,
                    "fact_key": fkey,
                    "fact_value": fval,
                    "unit": unit,
                    "span_text": stxt[:300],
                    "comment_id": "",
                    "comment_author": "",
                    "comment_text": "",
                    "confirmed": 0,
                    "updated_at": now,
                }
            )

        # Paragraph highlights
        for p_idx, para in enumerate(sec.get("paragraphs", [])):
            ptxt = para.get("text", "")
            for sp_idx, sp in enumerate(para.get("run_highlights") or []):
                col = sp.get("color", "")
                raw_stxt = sp.get("text", "")
                if col not in TARGET_HIGHLIGHT_COLORS or not raw_stxt.strip():
                    continue
                if _PUNCT_START_RE.match(raw_stxt.lstrip()):
                    continue
                stxt = _clean_fact_span(raw_stxt)
                if not stxt:
                    continue
                ctx = f"{heading} {ptxt}"
                src_cat = _classify_highlight_source(col, ctx, color_map=color_map)
                if not src_cat:
                    continue
                fkey, fval, unit = _extract_fact_kv(stxt, ctx)
                if _is_pure_title_span(stxt, heading, fval, is_heading_hl=False):
                    continue
                fid = "fact-" + hashlib.md5(f"{report_id}|p|{sec_idx}|{p_idx}|{sp_idx}|{col}|{stxt[:40]}".encode("utf-8")).hexdigest()[:10]
                _add_fact(
                    {
                        "id": fid,
                        "report_id": report_id,
                        "fact_kind": "annotation",
                        "fact_role": "data_source",
                        "canonical_section": can_sec,
                        "section_heading": heading,
                        "location": f"{loc_base} (第{p_idx+1}段)",
                        "source_category": src_cat,
                        "highlight_color": col,
                        "fact_key": fkey,
                        "fact_value": fval,
                        "unit": unit,
                        "span_text": stxt[:300],
                        "comment_id": "",
                        "comment_author": "",
                        "comment_text": "",
                        "confirmed": 0,
                        "updated_at": now,
                    }
                )

    # All Word comments (including sec.00 e.g. comment 0 on 目录)
    sections = parsed.get("sections", [])
    for c in parsed.get("comments", []):
        cid = str(c.get("id", ""))
        s_idx = c.get("section_idx")
        can_sec = c.get("canonical_section") or ""
        sec_heading = c.get("section_heading") or ""
        loc = sec_heading or "文档批注"
        if isinstance(s_idx, int) and 0 <= s_idx < len(sections):
            sec_obj = sections[s_idx]
            if not can_sec:
                can_sec = sec_obj.get("canonical_section") or ("sec.00" if sec_obj.get("level") == 0 else "sec.unmapped")
            if not sec_heading:
                sec_heading = sec_obj.get("heading", "")
            loc = " > ".join(sec_obj.get("path", [sec_heading])[:3])
        if not can_sec:
            can_sec = "sec.00"
        anchor = (c.get("anchor_text") or sec_heading or "").strip()
        ctext = (c.get("text") or "").strip()
        src_cat, fact_role = _classify_comment_source_and_role(ctext, anchor)
        fkey, fval, unit = _extract_fact_kv(anchor, ctext)
        fid = "fact-" + hashlib.md5(f"{report_id}|comment|{cid}|{ctext[:40]}".encode("utf-8")).hexdigest()[:10]
        _add_fact(
            {
                "id": fid,
                "report_id": report_id,
                "fact_kind": "comment",
                "fact_role": fact_role,
                "canonical_section": can_sec,
                "section_heading": sec_heading,
                "location": loc,
                "source_category": src_cat,
                "highlight_color": "",
                "fact_key": fkey,
                "fact_value": fval,
                "unit": unit,
                "span_text": anchor[:300],
                "comment_id": cid,
                "comment_author": c.get("author", ""),
                "comment_text": ctext[:500],
                "confirmed": 0,
                "updated_at": now,
            }
        )

    return report_tables, report_facts


def extract_number(s: str, pure_cell: bool = False) -> Any:
    if not s:
        return None
    st = s.strip().replace(",", "").replace("，", "")
    if pure_cell:
        if re.fullmatch(r"(?:m2|m3|㎡|m|%|个|人|栋|层|万元|元|座|辆|kW|kVA)", st, flags=re.I):
            return None
        m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:%|m2|㎡|平方米|万元|人|个|班|kW|kVA)?", st, flags=re.I)
        if not m:
            return None
        val = float(m.group(1))
        return int(val) if val.is_integer() else round(val, 2)
    m = re.search(r"-?\d+(?:\.\d+)?", st)
    if not m:
        return None
    try:
        val = float(m.group(0))
        return int(val) if val.is_integer() else round(val, 2)
    except Exception:
        return None


def _cluster_candidate_values(
    cand_list: List[Dict[str, Any]],
    rel_tol: float = 0.005,
    abs_tol: float = 1.0,
) -> List[Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []
    for item in cand_list:
        val = item.get("value")
        if not isinstance(val, (int, float)):
            continue
        matched = None
        for cl in clusters:
            tol = max(abs_tol, abs(cl["rep"]) * rel_tol)
            if abs(cl["rep"] - val) <= tol:
                matched = cl
                break
        if matched is None:
            clusters.append({"rep": val, "items": [item], "total_count": item.get("count", 1)})
        else:
            matched["items"].append(item)
            matched["total_count"] += item.get("count", 1)
    return clusters


def extract_benchmarks_with_candidates(
    parsed: Dict[str, Any],
    industry_pack: Dict[str, Any],
    field_ranges: Optional[Dict[str, List[float]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]], Dict[str, Dict[str, Any]]]:
    """Extract selected benchmarks PLUS full candidate occurrences & multi-cluster conflict records."""
    key_map = industry_pack.get("benchmark_keys", {})
    franges = field_ranges or {}
    selected: Dict[str, Any] = {}
    candidates: Dict[str, List[Dict[str, Any]]] = {}
    cand_index: Dict[Tuple[str, Any, str, str], Dict[str, Any]] = {}

    def record_cand(
        bkey: str,
        val: Any,
        loc: str,
        source_type: str,
        snippet: str,
        prefer_select: bool = False,
    ) -> None:
        if val is None:
            return
        norm_v = round(float(val), 2) if isinstance(val, float) and not float(val).is_integer() else (int(val) if isinstance(val, (int, float)) and float(val).is_integer() else val)
        ck = (bkey, norm_v, loc, source_type)
        if ck in cand_index:
            cand_index[ck]["count"] += 1
        else:
            entry = {
                "value": norm_v,
                "location": loc,
                "source_type": source_type,
                "snippet": (snippet or "")[:140],
                "count": 1,
            }
            cand_index[ck] = entry
            candidates.setdefault(bkey, []).append(entry)
        if prefer_select and bkey not in selected:
            selected[bkey] = norm_v

    # 1. Scan early tables (Ch1 / Ch3 / Ch7 主要技术经济指标) for primary selection + ALL non-appendix tables for candidates
    early_tables: List[Tuple[str, List[List[str]]]] = []
    other_tables: List[Tuple[str, List[List[str]]]] = []
    for sec in parsed.get("sections", []):
        if sec.get("is_appendix") or sec.get("canonical_section") == "sec.00":
            continue
        can = sec.get("canonical_section", "")
        loc = " > ".join(sec.get("path", [sec["heading"]])[:2])
        is_early = can in ("sec.01", "sec.03", "sec.07") or "指标" in sec["heading"] or "规模" in sec["heading"]
        is_quota_sec = "建设标准" in sec["heading"] or "办学条件" in sec["heading"]
        for tbl in sec.get("tables", []):
            if not (2 <= len(tbl) <= 80):
                continue
            hdr_txt = " ".join(tbl[0]) + " " + (" ".join(tbl[1]) if len(tbl) > 1 else "")
            if is_quota_sec and ("应设" in hdr_txt or "班" in hdr_txt or "合计" in " ".join(r[1] if len(r)>1 else "" for r in tbl)):
                continue
            if is_early:
                early_tables.append((loc, tbl))
            else:
                other_tables.append((loc, tbl))

    def scan_kpi_table(loc: str, tbl: List[List[str]], allow_select: bool) -> None:
        for row in tbl:
            if len(row) < 2:
                continue
            label_cell = (row[0] + " " + (row[1] if len(row) > 1 else "")).strip()
            if any(skip in label_cell for skip in ("保留建筑", "新建建筑", "其中")):
                continue
            for bkey, aliases in key_map.items():
                if any(a in label_cell for a in aliases):
                    for cell in row[1:]:
                        if any(a in cell for a in aliases):
                            continue
                        num = extract_number(cell, pure_cell=True)
                        if num is not None and num > 0:
                            if bkey in franges and len(franges[bkey]) == 2:
                                lo, hi = franges[bkey]
                                if num < lo or num > hi:
                                    continue
                            if bkey in ("land_m2", "gfa_m2", "above_m2") and num < 300:
                                continue
                            if bkey == "below_m2" and num < 50:
                                continue
                            if bkey == "classes" and (num > 200 or num < 3):
                                continue
                            if bkey == "students" and (num < 100 or num > 20000):
                                continue
                            if bkey == "far" and (num <= 0 or num > 20):
                                continue
                            if bkey in ("density", "green_rate") and (num <= 0 or num > 100):
                                continue
                            record_cand(bkey, num, loc, "table", " | ".join(row[:5]), prefer_select=allow_select)
                            break

    for loc, tbl in early_tables:
        scan_kpi_table(loc, tbl, allow_select=True)
    for loc, tbl in other_tables:
        scan_kpi_table(loc, tbl, allow_select=False)

    # Also capture water/demand table student rows (e.g. 表5-4 教学、实验楼 1020) and monomer table sum (表5-x 单体建筑面积)
    for sec in parsed.get("sections", []):
        if sec.get("is_appendix") or sec.get("canonical_section") == "sec.00":
            continue
        loc = " > ".join(sec.get("path", [sec["heading"]])[:2])
        for tbl in sec.get("tables", []):
            if not tbl or len(tbl) < 2:
                continue
            hdr = " ".join(tbl[0])
            # Water table student count
            if "日用水" in hdr and "数量" in hdr:
                qty_idx = next((i for i, h in enumerate(tbl[0]) if "数量" in h), None)
                if qty_idx is not None:
                    for row in tbl[1:]:
                        rlbl = " ".join(row[:2])
                        if re.search(r"教学|学生|教室", rlbl) and not re.search(r"食堂|餐厅", rlbl) and qty_idx < len(row):
                            num = extract_number(row[qty_idx], pure_cell=True)
                            if num is not None and 100 <= num <= 20000:
                                record_cand("students", num, loc, "table", " | ".join(row[:5]), prefer_select=False)
            # Monomer table area sum
            if "单体" in hdr and "建筑面积" in hdr:
                area_idx = next((i for i, h in enumerate(tbl[0]) if "建筑面积" in h), None)
                if area_idx is not None:
                    parts = []
                    for row in tbl[1:]:
                        rlbl = " ".join(row[:2])
                        if any(k in rlbl for k in ("合计", "总计", "小计")):
                            continue
                        if area_idx < len(row):
                            v = extract_number(row[area_idx], pure_cell=True)
                            if v is not None and v > 0:
                                parts.append(v)
                    if len(parts) >= 2 and sum(parts) >= 500:
                        msum = round(sum(parts), 2)
                        record_cand(
                            "gfa_m2",
                            msum,
                            loc,
                            "table_sum",
                            f"单体建筑面积合计({'+'.join(str(x) for x in parts)})={msum}",
                            prefer_select=False,
                        )

    # 2. Prose extraction across ALL non-appendix sections (prefer Ch1/Ch3/5.2.8/Ch7/Ch10 for `selected`)
    prose_regexes = {
        "land_m2": [
            (r"(?:总用地面积|规划用地面积|建设用地面积|用地面积|占地面积)[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", 1.0),
            (r"(?:总用地面积|规划用地面积|建设用地面积|用地面积|占地面积)[：:为约为\s]*(\d+(?:\.\d+)?)\s*公顷", 10000.0),
        ],
        "gfa_m2": [
            (r"(?<![需求应设])(?:总建筑面积|新建总建筑面积|总的建筑面积)[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", 1.0),
        ],
        "above_m2": [
            (r"(?:地上(?:建筑)?面积|其中地上(?:其中地上)?)(?:[：:为约为\s]+|(?<=\S)\s*)(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", 1.0),
        ],
        "below_m2": [
            (r"(?:地下(?:建筑)?面积|其中地下|(?<![地\u4e00-\u9fa5])地下)(?:[：:为约为\s]+|(?<=\S)\s*)(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", 1.0),
        ],
        "demolition_m2": [
            (r"(?:拆除(?:校内房屋|原建筑|原有[^，。]{0,8})?面积|拆除面积)[：:为约为\s]*(\d[\d,]*(?:\.\d+)?)\s*(?:m2|㎡|平方米)", 1.0),
        ],
        "research_m2": [
            (r"(?:科研用房|科研建筑面积|专职科研机构用房)[^\d]{0,12}(\d{3,}(?:,\d{3})*(?:\.\d+)?)\s*(?:m2|㎡|平方米)(?!\s*/\s*人)", 1.0),
        ],
        "power_kw": [
            (r"(?:总计算负荷|计算负荷|用电负荷)[^\d]{0,8}(\d[\d,]*(?:\.\d+)?)\s*(?:kW|千瓦)", 1.0),
        ],
        "investment_wan": [
            (r"(?:估算总投资|项目总投资|总投资)[：:为约为人民币\s]*(\d[\d,]*(?:\.\d+)?)\s*万元", 1.0),
        ],
        "far": [
            (r"容积率(?:上限)?[：:为约为\s]*(\d+(?:\.\d+)?)(?!\s*[×x*%])", 1.0),
        ],
        "density": [
            (r"建筑密度[：:为约为\s]*(\d+(?:\.\d+)?)\s*%", 1.0),
        ],
        "green_rate": [
            (r"绿地率[：:为约为\s]*(\d+(?:\.\d+)?)\s*%", 1.0),
        ],
        "staff": [
            (r"(?:教职工总数|共计配置教职工[^=\n]{0,30}=|增加\d+%[^。\n]{0,16}?教职工)\s*(\d{2,4})\s*人", 1.0),
        ],
    }

    preferred_order_secs = [
        s for s in parsed.get("sections", [])
        if not s.get("is_appendix") and s.get("canonical_section", "") in ("sec.01", "sec.03", "sec.05.2.8", "sec.07", "sec.10")
    ]
    remaining_secs = [
        s for s in parsed.get("sections", [])
        if not s.get("is_appendix")
        and s.get("canonical_section", "") not in ("sec.00", "sec.01", "sec.03", "sec.05.2.8", "sec.07", "sec.10")
    ]

    for is_pref, sec_group in ((True, preferred_order_secs), (False, remaining_secs)):
        for sec in sec_group:
            can = sec.get("canonical_section", "")
            if can == "sec.00":
                continue
            loc = " > ".join(sec.get("path", [sec["heading"]])[:2])
            for para in sec.get("paragraphs", []):
                txt = para.get("text", "")
                if not txt:
                    continue
                for bkey, pat_list in prose_regexes.items():
                    if bkey not in key_map and bkey not in ("demolition_m2", "research_m2", "power_kw"):
                        continue
                    allow_sel = is_pref and (
                        can in ("sec.01", "sec.03", "sec.10")
                        if bkey in ("land_m2", "gfa_m2", "above_m2", "below_m2", "demolition_m2")
                        else True
                    )
                    for pat, scale in pat_list:
                        for m in re.finditer(pat, txt):
                            prefix = txt[max(0, m.start() - 8) : m.start()]
                            ctx_win = txt[max(0, m.start() - 24) : m.end() + 12]
                            if bkey in ("gfa_m2", "above_m2", "below_m2") and (
                                any(w in prefix for w in ("需求", "应设", "测算", "标准"))
                                or any(w in ctx_win for w in ("大于", "小于", "超过", "不低于", "不少于", "装配式"))
                            ):
                                continue
                            val = extract_number(m.group(1))
                            if val is None or val <= 0:
                                continue
                            val_scaled = round(val * scale, 2) if scale != 1.0 else val
                            if bkey in ("land_m2", "gfa_m2", "above_m2") and val_scaled < 300:
                                continue
                            if bkey == "below_m2" and val_scaled < 50:
                                continue
                            if bkey == "far" and (val_scaled <= 0 or val_scaled > 20):
                                continue
                            if bkey == "investment_wan" and val_scaled < 100:
                                continue
                            record_cand(bkey, val_scaled, loc, "prose", txt[:140], prefer_select=allow_sel)

                if "transformer_kva" in key_map and "transformer_kva" not in selected and is_pref:
                    m_kva = re.search(r"(\d+\s*[×xX*]\s*\d+\s*kVA|\d[\d,]*(?:\.\d+)?\s*kVA)", txt, re.I)
                    if m_kva:
                        selected["transformer_kva"] = re.sub(r"\s+", "", m_kva.group(1))

    # Pattern-priority scan for classes & students (matching original priority: 办学规模/招生人数 -> 在校生 -> 新增学位)
    cls_pats = [
        r"(?:办学规模(?:为)?|建设一所|提至|规划规模(?:为)?|按照)[^\d\n]{0,8}(\d{1,3})\s*(?:个)?(?:教学)?班(?!和)",
        r"(\d{1,3})\s*(?:个)?(?:教学)?班(?:\s*[（(]\s*\d+\s*人|\s*完全中学|\s*小学|\s*初中|\s*高中)",
        r"(?:学位需求为\d+个[、，]?\s*教学班|可容纳)(\d{1,3})\s*(?:个)?(?:教学)?班",
    ]
    stu_pats = [
        r"\d{1,3}\s*个?(?:教学)?班\s*[（(]\s*(\d{3,4})\s*[人名]\s*[）)]",
        r"容纳\s*\d{1,3}\s*个?(?:教学)?班[^。\n]{0,12}?(\d{3,4})\s*(?:个|名|人)[^。\n]{0,6}?学位",
        r"(?:办学规模[^。\n]{0,20}?|计划招收[^。\n]{0,16}?|拟招收[^。\n]{0,12}?|招生人数[^\d]{0,8})(\d{3,4})\s*(?:名|人|适龄)",
        r"(?:在校生(?:数量)?[：:为约\s]*)(\d{3,4})\s*(?:名|人)",
        r"(?:增加学位|新增学位|学位需求(?:为|是))[^\d\n]{0,6}(\d{2,4})\s*(?:个|名|人)",
    ]
    for is_pref, sec_group in ((True, preferred_order_secs), (False, remaining_secs)):
        if "classes" in key_map:
            for cpat in cls_pats:
                for sec in sec_group:
                    can = sec.get("canonical_section", "")
                    if can == "sec.00":
                        continue
                    loc = " > ".join(sec.get("path", [sec["heading"]])[:2])
                    for para in sec.get("paragraphs", []):
                        txt = para.get("text", "")
                        for m_cls in re.finditer(cpat, txt):
                            prefix = txt[max(0, m_cls.start() - 6) : m_cls.start()]
                            if any(w in prefix for w in ("应配置", "应设", "仅有")):
                                continue
                            val = extract_number(m_cls.group(1))
                            if val is not None and 3 <= val <= 200:
                                record_cand("classes", val, loc, "prose", txt[:140], prefer_select=(is_pref and can in ("sec.01", "sec.03", "sec.10")))
        if "students" in key_map:
            for spat in stu_pats:
                for sec in sec_group:
                    can = sec.get("canonical_section", "")
                    if can == "sec.00":
                        continue
                    loc = " > ".join(sec.get("path", [sec["heading"]])[:2])
                    for para in sec.get("paragraphs", []):
                        txt = para.get("text", "")
                        for m_st in re.finditer(spat, txt):
                            val = extract_number(m_st.group(1))
                            if val is not None and 30 <= val <= 20000:
                                record_cand("students", val, loc, "prose", txt[:140], prefer_select=(is_pref and can in ("sec.01", "sec.03", "sec.10")))

    # Derived KPIs
    if "students" in key_map and selected.get("gfa_m2") and selected.get("students"):
        selected["per_student_m2"] = round(float(selected["gfa_m2"]) / float(selected["students"]), 2)
    if selected.get("investment_wan") and selected.get("gfa_m2"):
        selected["unit_cost_yuan_m2"] = round(float(selected["investment_wan"]) * 10000.0 / float(selected["gfa_m2"]), 0)

    # 3. Compute conflicts per key whenever >= 2 distinct candidate clusters diverge beyond tolerance
    conflicts: Dict[str, Dict[str, Any]] = {}
    tol_map = {
        "classes": (0.01, 0.5),
        "students": (0.01, 2.0),
        "staff": (0.02, 2.0),
        "land_m2": (0.005, 5.0),
        "gfa_m2": (0.003, 5.0),
        "above_m2": (0.005, 5.0),
        "below_m2": (0.005, 5.0),
        "far": (0.02, 0.02),
        "density": (0.02, 0.5),
        "green_rate": (0.02, 0.5),
        "investment_wan": (0.005, 5.0),
    }
    for bkey, clist in candidates.items():
        if len(clist) < 2 or bkey not in tol_map:
            continue
        rel_tol, abs_tol = tol_map[bkey]
        clusters = _cluster_candidate_values(clist, rel_tol=rel_tol, abs_tol=abs_tol)
        if len(clusters) >= 2:
            distinct_vals = [cl["rep"] for cl in clusters]
            conflicts[bkey] = {
                "key": bkey,
                "cluster_count": len(clusters),
                "distinct_values": distinct_vals,
                "candidates": clist,
                "reason": f"检测到 {len(clusters)} 组不一致候选值：{', '.join(str(v) for v in distinct_vals)}",
            }

    return selected, candidates, conflicts


def extract_benchmarks(parsed: Dict[str, Any], industry_pack: Dict[str, Any]) -> Dict[str, Any]:
    """Backward-compatible KPI extractor returning selected benchmarks dict."""
    selected, _, _ = extract_benchmarks_with_candidates(parsed, industry_pack)
    return selected


def extract_gray_reusable_blocks(
    parsed: Dict[str, Any],
    outline_pack: Dict[str, Any],
    project_name: str,
    entity_map: Optional[Dict[str, List[str]]] = None,
    benchmarks: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    from reference_engine import clean_trace_artifacts, delexicalize_text, extract_report_entities

    if entity_map is None:
        entity_map = extract_report_entities(project_name, parsed, benchmarks or {}, use_ai=False)

    gray_titles = outline_pack.get("gray_reusable_titles", [])
    blocks: List[Dict[str, Any]] = []
    seen = set()

    for sec in parsed["sections"]:
        if sec["level"] == 0 or sec.get("is_appendix") or sec.get("canonical_section") == "sec.00":
            continue
        heading = sec["heading"]
        is_gray_hl = "lightGray" in sec.get("highlights", []) or any(
            "lightGray" in p.get("highlights", []) for p in sec["paragraphs"]
        )
        is_gray_title = any(gt in heading for gt in gray_titles)
        if not (is_gray_hl or is_gray_title):
            continue
        paras = [
            p["text"].strip()
            for p in sec["paragraphs"]
            if len(p["text"].strip()) >= 20
            or (re.match(r"^\d+[.．、]", p["text"].strip()) and len(p["text"].strip()) >= 8)
        ]
        if not paras:
            continue
        key = f"{sec.get('canonical_section')}|{heading}"
        if key in seen:
            continue
        seen.add(key)

        _org_frag_re = re.compile(r"^([^；。\n]{2,14}；){3,}[^；。\n]{2,14}$")
        filtered_paras = [
            p for p in paras
            if not re.match(r"^(?:图|表)\s*\d", p)
            and not _org_frag_re.match(p)
        ]
        # Drop bare "项目建设组织机构示意图：" if followed solely by org-chart fragments / figure captions
        clean_paras = []
        for idx_p, p_txt in enumerate(filtered_paras):
            if re.fullmatch(r"项目建设组织机构示意图[：:]?", p_txt):
                rem = filtered_paras[idx_p + 1 :]
                if not rem:
                    continue
            clean_paras.append(p_txt)
        clean_paras = clean_paras[:6]
        if not clean_paras:
            continue
        raw_txt = "\n".join(clean_paras)
        tpl = clean_trace_artifacts(raw_txt)
        tpl = delexicalize_text(tpl, entity_map, benchmarks or {})
        tpl = re.sub(r"本项目", "<项目名称>", tpl)
        if len(tpl) > 900:
            cut = tpl[:900]
            last_end = max(cut.rfind("。"), cut.rfind("；"), cut.rfind("\n"))
            tpl = cut[: last_end + 1] if last_end >= 200 else cut
        tpl = re.sub(r"[：:]\s*$", "。", tpl)

        slots = []
        for slot_label, marker in [
            ("项目名称", "<项目名称>"),
            ("建设单位", "<建设单位>"),
            ("高校名称", "<高校名称>"),
            ("所在区县", "<所在区县>"),
            ("金额", "<金额>"),
            ("总建筑面积", "<总建筑面积>"),
            ("建设工期", "<建设工期>"),
            ("时间节点", "<时间节点>"),
        ]:
            if marker in tpl and slot_label not in slots:
                slots.append(slot_label)

        blocks.append(
            {
                "canonical_section": sec.get("canonical_section", "sec.unmapped"),
                "title": heading,
                "template_text": tpl,
                "slots": slots,
            }
        )
        if len(blocks) >= 15:
            break
    return blocks
