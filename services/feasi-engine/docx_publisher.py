"""
P2 Pure Python Stdlib OOXML Submission `.docx` Compiler & Comments-Only Importer (`docx_publisher.py`):
- Zero external libraries (`zipfile` + `xml.etree.ElementTree` + optional `soffice` PDF preview)
- Emits submission-grade 304-outline `.docx` with:
    * Cover protocol banner ("请使用 Word 批注提出意见，勿直接修改正文")
    * Native Word bookmarks (`w:bookmarkStart w:name="sec_05_2_2"`) per section + block tags
    * Styled native Word tables (`w:tbl` with borders & header shading)
    * Native Word side-bar comments (`word/comments.xml`) for open checks, blind-audit conflicts, BlankBlocks & PDF page anchors
    * Clean main prose (no internal `<!-- ... -->` tags leaked into body!)
- Imports reviewer Word comments (`import_docx_comments`):
    * Reads `word/comments.xml` + maps `w:commentRangeStart` back to enclosing section bookmark / block_id
    * Detects tracked revisions (`w:ins` / `w:del`) and surfaces them as manual diff warnings without blind auto-merge
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from db import utc_now

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_STD_CITE_CLEAN_RE = re.compile(r'\[\^std:([A-Za-z0-9\u4e00-\u9fff/\-\[\]〔〕]+)#([A-Za-z0-9.\u4e00-\u9fff]+)\s+"([^"]+)"\]')


def _clean_prose_for_docx(rendered_text: str) -> str:
    """Convert inline citation anchors to formal GB bracket citation format and strip internal HTML tags."""
    s = _HTML_COMMENT_RE.sub("", str(rendered_text or ""))
    s = _STD_CITE_CLEAN_RE.sub(lambda m: f"（依据 {m.group(1)} 第{m.group(2)}条）", s)
    s = re.sub(r"\[\^(?:web|kb):([A-Za-z0-9_.\-]+)\]", r"[\1]", s)
    return s.strip()


def _xml_p(
    text: str,
    *,
    style: str = "",
    bold: bool = False,
    font_size_half_pt: int = 24,
    bookmark: Optional[Tuple[int, str]] = None,
    comment_ids: Optional[List[int]] = None,
) -> str:
    ppr_parts: List[str] = []
    if style:
        ppr_parts.append(f'<w:pStyle w:val="{escape(style)}"/>')
    ppr = f"<w:pPr>{''.join(ppr_parts)}</w:pPr>" if ppr_parts else ""

    rpr_parts = [
        '<w:rFonts w:ascii="Times New Roman" w:eastAsia="仿宋_GB2312" w:hAnsi="Times New Roman"/>',
        f'<w:sz w:val="{font_size_half_pt}"/><w:szCs w:val="{font_size_half_pt}"/>',
    ]
    if bold:
        rpr_parts.append("<w:b/>")
    rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>"

    bm_start = f'<w:bookmarkStart w:id="{bookmark[0]}" w:name="{escape(bookmark[1])}"/>' if bookmark else ""
    bm_end = f'<w:bookmarkEnd w:id="{bookmark[0]}"/>' if bookmark else ""
    c_starts = "".join(f'<w:commentRangeStart w:id="{cid}"/>' for cid in (comment_ids or []))
    c_ends = "".join(
        f'<w:commentRangeEnd w:id="{cid}"/><w:r><w:commentReference w:id="{cid}"/></w:r>'
        for cid in (comment_ids or [])
    )
    run = f'<w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'
    return f"<w:p>{ppr}{bm_start}{c_starts}{run}{c_ends}{bm_end}</w:p>"


def _xml_markdown_table(md_table: str) -> str:
    lines = [ln.strip() for ln in (md_table or "").splitlines() if ln.strip().startswith("|")]
    rows: List[List[str]] = []
    for ln in lines:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
            continue
        rows.append(cells)
    if not rows:
        return _xml_p(md_table)

    tbl_pr = (
        "<w:tblPr>"
        '<w:tblW w:w="9000" w:type="dxa"/>'
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="444444"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="888888"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="444444"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="888888"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        "</w:tblBorders>"
        "</w:tblPr>"
    )
    tr_xmls: List[str] = []
    for ridx, rcells in enumerate(rows):
        tcs: List[str] = []
        for cell in rcells:
            shd = '<w:shd w:val="clear" w:color="auto" w:fill="EFECE6"/>' if ridx == 0 else ""
            tc_pr = f"<w:tcPr>{shd}</w:tcPr>"
            tcs.append(f"<w:tc>{tc_pr}{_xml_p(cell, bold=(ridx == 0), font_size_half_pt=20)}</w:tc>")
        tr_xmls.append(f"<w:tr>{''.join(tcs)}</w:tr>")
    return f"<w:tbl>{tbl_pr}{''.join(tr_xmls)}</w:tbl>"


def _build_ooxml_zip(
    out_path: Path,
    body_xml: str,
    comments: List[Dict[str, Any]],
) -> None:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
        "</Relationships>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W_NS}">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>'
        "</w:styles>"
    )
    c_nodes = []
    for cm in comments:
        c_nodes.append(
            f'<w:comment w:id="{cm["id"]}" w:author="{escape(cm.get("author") or "可研审校系统")}" '
            f'w:date="{escape(cm.get("date") or utc_now())}" w:initials="FY">'
            f'{_xml_p(cm["text"], font_size_half_pt=20)}'
            "</w:comment>"
        )
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W_NS}">{"".join(c_nodes)}</w:comments>'
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}">'
        f"<w:body>{body_xml}<w:sectPr/></w:body></w:document>"
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(out_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels.encode("utf-8"))
        zf.writestr("word/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("word/comments.xml", comments_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))


def export_project_docx(
    conn: sqlite3.Connection,
    project_id: str,
    exports_dir: str,
    *,
    actor: str = "tianqi",
    convert_pdf: bool = True,
) -> Dict[str, Any]:
    """Compile project sections + blocks + native Word comments into a submission `.docx` (and optional PDF preview)."""
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    p = dict(proj)

    sections = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM project_sections WHERE project_id=? ORDER BY canonical_section ASC",
            (project_id,),
        ).fetchall()
    ]
    open_checks = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM project_checks WHERE project_id=? AND status != 'resolved'",
            (project_id,),
        ).fetchall()
    ]
    blind_conflicts = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM section_verdicts WHERE project_id=? AND blind_match=0",
            (project_id,),
        ).fetchall()
    ]

    body_parts: List[str] = []
    comments: List[Dict[str, Any]] = []
    bm_seq = 1
    cm_seq = 1
    now = utc_now()

    # Cover block
    body_parts.append(_xml_p(f"{p['name']}", style="Heading1", bold=True, font_size_half_pt=40))
    body_parts.append(_xml_p("可行性研究报告（报批编制稿）", bold=True, font_size_half_pt=32))
    body_parts.append(_xml_p(f"地域：{p['region']}  |  行业：{p['industry']}（{p['sub_industry']}）  |  底账版本：v{p['current_ledger_version']}", font_size_half_pt=22))
    body_parts.append(_xml_p("【审校协同约定】请各位专家与委托方使用 Word「审阅 → 新建批注」功能提出修改意见，勿直接开启修订改写正文；系统支持批注一键回读并触发全篇数据联动。", bold=True, font_size_half_pt=20))

    # Attach open checks summary as cover comment if any
    if open_checks:
        cm_text = "【未闭环底账核对项】\n" + "\n".join(f"- [{c['check_type']}] {c['title']} ({c['suggestion']})" for c in open_checks[:12])
        comments.append({"id": cm_seq, "author": "底账核对引擎", "date": now, "text": cm_text})
        body_parts.append(_xml_p(f"注：本版本尚有 {len(open_checks)} 项底账核对项随右侧批注附列供评审确认。", comment_ids=[cm_seq], font_size_half_pt=20))
        cm_seq += 1

    # Sections & blocks
    for sec in sections:
        csec = sec["canonical_section"]
        bm_name = re.sub(r"[^A-Za-z0-9_]", "_", csec)
        body_parts.append(_xml_p(f"{csec} {sec['title']}", style="Heading1" if len(csec) <= 6 else "Heading2", bold=True, font_size_half_pt=30, bookmark=(bm_seq, bm_name)))
        bm_seq += 1

        blks = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM section_blocks WHERE section_id=? ORDER BY sort_order ASC, id ASC",
                (sec["id"],),
            ).fetchall()
        ]
        if not blks:
            body_parts.append(_xml_p("（本节尚处骨架阶段，待补充正文）", font_size_half_pt=22))
            continue

        for blk in blks:
            b_bm = (bm_seq, re.sub(r"[^A-Za-z0-9_]", "_", blk["id"]))
            bm_seq += 1
            btype = blk["block_type"]
            blk_cids: List[int] = []

            # Attach blind-audit conflict comment on this block
            for bc in blind_conflicts:
                if bc["block_id"] == blk["id"]:
                    comments.append({
                        "id": cm_seq,
                        "author": "独立盲审(DeepSeek-V4-Pro)",
                        "date": now,
                        "text": f"【强条盲重推告警】{bc['standard_code']}#{bc['clause_no']}：草稿结论为「{bc['result']}」，独立盲重推判定为「{bc['blind_result']}」。理由：{bc['blind_reason']}",
                    })
                    blk_cids.append(cm_seq)
                    cm_seq += 1

            # Attach citation PDF verification anchor comments
            cites = json.loads(blk.get("citations_json") or "[]")
            if cites:
                cite_txt = "【标准引文溯源（待核原PDF）】\n" + "\n".join(
                    f"- {c.get('standard_code')}#{c.get('clause_no')}：「{str(c.get('quote') or '')[:60]}」"
                    for c in cites[:6]
                )
                comments.append({"id": cm_seq, "author": "引文溯源锚点", "date": now, "text": cite_txt})
                blk_cids.append(cm_seq)
                cm_seq += 1

            if btype == "blank":
                comments.append({
                    "id": cm_seq,
                    "author": "客户提资留白",
                    "date": now,
                    "text": f"【资料留白】缺失槽位：{blk.get('slot_key')}。请补充资料后回传批注，系统将自动解锁扩写。",
                })
                blk_cids.append(cm_seq)
                cm_seq += 1
                body_parts.append(_xml_p(f"〔待补充：{blk.get('slot_key')}，资料不足暂留白〕", bookmark=b_bm, comment_ids=blk_cids))
            elif btype == "table":
                body_parts.append(_xml_markdown_table(blk.get("rendered_text") or blk.get("markdown_tpl") or ""))
            else:
                prose = _clean_prose_for_docx(blk.get("rendered_text") or blk.get("markdown_tpl") or "")
                if prose:
                    body_parts.append(_xml_p(prose, bookmark=b_bm, comment_ids=blk_cids))

    # Write .docx
    safe_proj = re.sub(r'[\\/:*?"<>|\s]+', "_", p["name"])[:40]
    exp_id = f"exp-{uuid.uuid4().hex[:10]}"
    out_dir = Path(exports_dir) / project_id
    out_dir.mkdir(parents=True, exist_ok=True)
    docx_path = out_dir / f"{safe_proj}_v{p['current_ledger_version']}_{exp_id}.docx"
    _build_ooxml_zip(docx_path, "".join(body_parts), comments)

    sha = hashlib.sha256(docx_path.read_bytes()).hexdigest()
    pdf_path_str = ""
    if convert_pdf and shutil.which("soffice"):
        try:
            res = subprocess.run(
                ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)],
                capture_output=True, text=True, timeout=60,
            )
            cand_pdf = docx_path.with_suffix(".pdf")
            if res.returncode == 0 and cand_pdf.exists():
                pdf_path_str = str(cand_pdf)
        except Exception:
            pass

    conn.execute(
        """
        INSERT INTO project_exports (
            id, project_id, ledger_version, export_type, file_path, pdf_preview_path, sha256, created_by, created_at
        ) VALUES (?, ?, ?, 'docx', ?, ?, ?, ?, ?)
        """,
        (exp_id, project_id, int(p["current_ledger_version"] or 0), str(docx_path), pdf_path_str, sha, actor, now),
    )
    conn.commit()
    return {
        "ok": True,
        "export_id": exp_id,
        "file_path": str(docx_path),
        "file_name": docx_path.name,
        "pdf_preview_path": pdf_path_str,
        "sha256": sha,
        "comments_count": len(comments),
        "sections_count": len(sections),
    }


def import_docx_comments(
    conn: sqlite3.Connection,
    project_id: str,
    docx_path: str,
    *,
    actor: str = "tianqi",
) -> Dict[str, Any]:
    """
    Word comments-only reader:
    - Extracts all reviewer comments from `word/comments.xml` (ignoring system-generated comments by author tag)
    - Maps each `w:commentRangeStart` to its enclosing block/section bookmark (`blk_...` or `sec_...`)
    - Detects any `w:ins`/`w:del` tracked revisions and returns them as explicit manual warnings (never auto-merges!)
    """
    p = Path(docx_path)
    if not p.exists():
        raise FileNotFoundError(f"Word 文件不存在: {docx_path}")

    system_authors = {"可研审校系统", "底账核对引擎", "独立盲审(DeepSeek-V4-Pro)", "引文溯源锚点", "客户提资留白"}
    comments_by_id: Dict[str, Dict[str, str]] = {}
    mapped: List[Dict[str, Any]] = []
    revisions_detected: List[Dict[str, str]] = []

    with zipfile.ZipFile(str(p), "r") as zf:
        if "word/comments.xml" in zf.namelist():
            croot = ET.fromstring(zf.read("word/comments.xml"))
            for cm in croot.findall(f".//{{{W_NS}}}comment"):
                cid = cm.attrib.get(f"{{{W_NS}}}id") or ""
                author = cm.attrib.get(f"{{{W_NS}}}author") or "审阅人"
                cdate = cm.attrib.get(f"{{{W_NS}}}date") or ""
                txt = "".join(t.text or "" for t in cm.findall(f".//{{{W_NS}}}t")).strip()
                if cid and txt and author not in system_authors:
                    comments_by_id[cid] = {"id": cid, "author": author, "date": cdate, "text": txt}

        if "word/document.xml" in zf.namelist():
            droot = ET.fromstring(zf.read("word/document.xml"))
            # Detect tracked revisions (w:ins / w:del) -> do NOT auto-merge
            for tag, kind in ((f"{{{W_NS}}}ins", "insertion"), (f"{{{W_NS}}}del", "deletion")):
                for rev in droot.findall(f".//{tag}"):
                    rtxt = "".join(t.text or "" for t in rev.findall(f".//{{{W_NS}}}t") + rev.findall(f".//{{{W_NS}}}delText")).strip()
                    if rtxt:
                        revisions_detected.append({
                            "kind": kind,
                            "author": rev.attrib.get(f"{{{W_NS}}}author") or "未知",
                            "text": rtxt[:160],
                        })

            # Walk paragraphs tracking latest section bookmark (`sec_...`) and block bookmark (`blk_...`)
            cur_sec_bm = ""
            for para in droot.findall(f".//{{{W_NS}}}p"):
                cur_blk_bm = ""
                for bm in para.findall(f".//{{{W_NS}}}bookmarkStart"):
                    bname = bm.attrib.get(f"{{{W_NS}}}name") or ""
                    if bname.startswith("sec_"):
                        cur_sec_bm = bname
                    elif bname.startswith("blk_"):
                        cur_blk_bm = bname
                para_text = "".join(t.text or "" for t in para.findall(f".//{{{W_NS}}}t")).strip()
                for cr in para.findall(f".//{{{W_NS}}}commentRangeStart") + para.findall(f".//{{{W_NS}}}commentReference"):
                    cid = cr.attrib.get(f"{{{W_NS}}}id") or ""
                    if cid in comments_by_id and not any(m["comment_id"] == cid for m in mapped):
                        cm = comments_by_id[cid]
                        # Match bookmark back to real DB block_id / canonical_section
                        csec_guess = cur_sec_bm.replace("_", ".") if cur_sec_bm else ""
                        block_id = ""
                        if cur_blk_bm:
                            row_b = conn.execute(
                                "SELECT id, section_id FROM section_blocks WHERE project_id=? AND REPLACE(REPLACE(id, '-', '_'), '.', '_')=?",
                                (project_id, cur_blk_bm),
                            ).fetchone()
                            if row_b:
                                block_id = row_b["id"]
                        mapped.append({
                            "comment_id": cid,
                            "author": cm["author"],
                            "date": cm["date"],
                            "comment_text": cm["text"],
                            "section_bookmark": cur_sec_bm,
                            "canonical_section": csec_guess,
                            "block_bookmark": cur_blk_bm,
                            "block_id": block_id,
                            "anchor_excerpt": para_text[:120],
                            "agent_directive": f"<!-- @agent({cm['author']}): {cm['text']} -->",
                        })

    # Include any reviewer comments that weren't inside a paragraph range
    for cid, cm in comments_by_id.items():
        if not any(m["comment_id"] == cid for m in mapped):
            mapped.append({
                "comment_id": cid,
                "author": cm["author"],
                "date": cm["date"],
                "comment_text": cm["text"],
                "section_bookmark": "",
                "canonical_section": "",
                "block_bookmark": "",
                "block_id": "",
                "anchor_excerpt": "",
                "agent_directive": f"<!-- @agent({cm['author']}): {cm['text']} -->",
            })

    return {
        "ok": True,
        "project_id": project_id,
        "file_name": p.name,
        "imported_comments": mapped,
        "comments_count": len(mapped),
        "revisions_warning": revisions_detected,
        "has_tracked_revisions": len(revisions_detected) > 0,
    }
