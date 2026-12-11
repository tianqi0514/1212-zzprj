"""
DocIR Chunker: splits DocIR blocks into full-coverage extraction chunks with heading path
and adjacent-block context, keeping tables intact and never dropping body pages.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

SKIP_KINDS = {"cover", "toc", "boilerplate"}


def _summarize_block(blk: Optional[Dict[str, Any]], max_chars: int = 160) -> str:
    if not blk:
        return ""
    if blk.get("kind") == "table" and isinstance(blk.get("table"), dict):
        cap = blk["table"].get("caption") or blk["table"].get("table_id") or "表格"
        return f"[表格] {cap}"[:max_chars]
    txt = str(blk.get("text") or "").replace("\n", " ").strip()
    return txt[:max_chars]


def build_chunks(
    doc_ir: Dict[str, Any],
    max_prose_chars: int = 800,
    include_commentary: bool = True,
    max_table_rows_per_chunk: int = 45,
) -> List[Dict[str, Any]]:
    """
    Convert DocIR into ordered extraction chunks covering 100% of non-boilerplate blocks:
    - Each table block becomes a dedicated `chunk_kind="table"` chunk (split by row batches only if huge).
    - Consecutive prose/clause blocks under the same heading_path are grouped up to `max_prose_chars`.
    - Adjacent summaries (`prev_summary`, `next_summary`) are attached to every chunk.
    """
    if doc_ir.get("no_body"):
        return []

    raw_blocks = doc_ir.get("blocks") or []
    active_blocks: List[Dict[str, Any]] = []
    for b in raw_blocks:
        k = b.get("kind") or ""
        if k in SKIP_KINDS:
            continue
        if not include_commentary and b.get("in_commentary"):
            continue
        if b.get("is_appendix") and doc_ir.get("doc_kind") == "report":
            continue
        active_blocks.append(b)

    chunks: List[Dict[str, Any]] = []
    c_seq = 0

    def next_cid() -> str:
        nonlocal c_seq
        c_seq += 1
        return f"chk-{c_seq:03d}"

    cur_group: List[Dict[str, Any]] = []
    cur_chars = 0
    cur_hpath: List[str] = []
    cur_comm = False
    cur_canon = ""

    def flush_prose() -> None:
        nonlocal cur_group, cur_chars, cur_hpath, cur_comm, cur_canon
        if not cur_group:
            return
        # Only emit if group contains non-heading substance
        substantive = [b for b in cur_group if b.get("kind") != "heading"]
        if substantive:
            text_parts: List[str] = []
            pages: List[int] = []
            block_ids: List[str] = []
            clause_nos: List[str] = []
            mandatory_clauses: List[str] = []
            highlights: List[Dict[str, str]] = []
            comments: List[Dict[str, str]] = []
            for b in cur_group:
                bid = b.get("block_id") or ""
                if bid:
                    block_ids.append(bid)
                for p in b.get("pages") or [b.get("page", 0)]:
                    if p not in pages:
                        pages.append(p)
                cl = b.get("clause_no") or ""
                if cl and cl not in clause_nos:
                    clause_nos.append(cl)
                if b.get("is_mandatory") and cl and cl not in mandatory_clauses:
                    mandatory_clauses.append(cl)
                if b.get("highlights"):
                    highlights.extend(b["highlights"])
                if b.get("comments"):
                    comments.extend(b["comments"])
                tag = f"[{bid} | 第{b.get('page', 0)}页" + (" | 强条" if b.get("is_mandatory") else "") + "]"
                text_parts.append(f"{tag}\n{b.get('text') or ''}")

            chunks.append(
                {
                    "chunk_id": next_cid(),
                    "chunk_kind": "commentary" if cur_comm else "prose",
                    "doc_kind": doc_ir.get("doc_kind") or "standard",
                    "canonical_section": cur_canon,
                    "heading_path": list(cur_hpath),
                    "pages": pages,
                    "page": pages[0] if pages else 0,
                    "block_ids": block_ids,
                    "clause_nos": clause_nos,
                    "mandatory_clauses": mandatory_clauses,
                    "highlights": highlights,
                    "comments": comments,
                    "text": "\n\n".join(text_parts),
                    "blocks": list(cur_group),
                    "table": None,
                    "prev_summary": "",
                    "next_summary": "",
                }
            )
        cur_group = []
        cur_chars = 0

    for idx, blk in enumerate(active_blocks):
        k = blk.get("kind") or ""
        hpath = list(blk.get("heading_path") or [])
        in_comm = bool(blk.get("in_commentary"))
        canon = str(blk.get("canonical_section") or "")

        if k == "table" and isinstance(blk.get("table"), dict):
            # Capture introducing clause right before table (if same page/section)
            intro_text = ""
            intro_clause = ""
            if cur_group:
                last_b = cur_group[-1]
                if last_b.get("kind") in ("clause", "para", "commentary"):
                    intro_text = str(last_b.get("text") or "")[-260:]
                    intro_clause = str(last_b.get("clause_no") or "")
            flush_prose()

            tbl = blk["table"]
            rows = list(tbl.get("rows") or [])
            h_rows = list(tbl.get("header_rows") or [])
            notes = list(tbl.get("notes") or [])
            cap = str(tbl.get("caption") or "")
            tid = str(tbl.get("table_id") or "")

            if len(rows) > max_table_rows_per_chunk:
                # Split oversized tables into row batches while keeping headers & notes
                for start in range(0, len(rows), max_table_rows_per_chunk):
                    sub_rows = rows[start : start + max_table_rows_per_chunk]
                    md_lines = [cap] if cap else []
                    for r in h_rows:
                        md_lines.append("| " + " | ".join(str(c) for c in r) + " |")
                    if h_rows:
                        md_lines.append("| " + " | ".join(["---"] * len(h_rows[0])) + " |")
                    for r in sub_rows:
                        md_lines.append("| " + " | ".join(str(c) for c in r) + " |")
                    if notes:
                        md_lines.extend(notes)
                    sub_md = "\n".join(md_lines)
                    tbl_tag = f"[{blk.get('block_id') or ''} | 第{blk.get('page', 0)}页]\n"
                    chunks.append(
                        {
                            "chunk_id": next_cid(),
                            "chunk_kind": "table",
                            "doc_kind": doc_ir.get("doc_kind") or "standard",
                            "canonical_section": canon,
                            "heading_path": hpath,
                            "pages": list(blk.get("pages") or [blk.get("page", 0)]),
                            "page": blk.get("page", 0),
                            "block_ids": [blk.get("block_id") or ""],
                            "clause_nos": [intro_clause] if intro_clause else [],
                            "mandatory_clauses": [],
                            "in_commentary": in_comm,
                            "intro_text": intro_text,
                            "text": tbl_tag + (f"前文导引：{intro_text}\n\n" if intro_text else "") + sub_md,
                            "blocks": [blk],
                            "table": {
                                **tbl,
                                "rows": sub_rows,
                                "raw_markdown": sub_md,
                                "table_id": tid,
                                "caption": cap,
                            },
                            "prev_summary": "",
                            "next_summary": "",
                        }
                    )
            else:
                raw_md = str(tbl.get("raw_markdown") or blk.get("text") or "")
                tbl_tag = f"[{blk.get('block_id') or ''} | 第{blk.get('page', 0)}页]\n"
                chunks.append(
                    {
                        "chunk_id": next_cid(),
                        "chunk_kind": "table",
                        "doc_kind": doc_ir.get("doc_kind") or "standard",
                        "canonical_section": canon,
                        "heading_path": hpath,
                        "pages": list(blk.get("pages") or [blk.get("page", 0)]),
                        "page": blk.get("page", 0),
                        "block_ids": [blk.get("block_id") or ""],
                        "clause_nos": [intro_clause] if intro_clause else [],
                        "mandatory_clauses": [],
                        "in_commentary": in_comm,
                        "intro_text": intro_text,
                        "text": tbl_tag + (f"前文导引：{intro_text}\n\n" if intro_text else "") + raw_md,
                        "blocks": [blk],
                        "table": tbl,
                        "prev_summary": "",
                        "next_summary": "",
                    }
                )
            continue

        b_len = len(str(blk.get("text") or ""))
        blk_page = int(blk.get("page") or 0)
        cur_last_page = int(cur_group[-1].get("page") or 0) if cur_group else blk_page
        need_flush = bool(cur_group) and (
            in_comm != cur_comm
            or (canon and cur_canon and canon != cur_canon)
            or (hpath[:1] != cur_hpath[:1] and cur_chars >= 320)
            or (blk_page != cur_last_page and cur_chars >= 500)
            or (cur_chars + b_len > max_prose_chars and cur_chars > 0)
        )
        if need_flush:
            flush_prose()

        if not cur_group:
            cur_hpath = hpath
            cur_comm = in_comm
            cur_canon = canon
        cur_group.append(blk)
        cur_chars += b_len

    flush_prose()

    # Populate adjacent chunk summaries
    for idx, ch in enumerate(chunks):
        if idx > 0:
            prev_blks = chunks[idx - 1].get("blocks") or []
            ch["prev_summary"] = _summarize_block(prev_blks[-1] if prev_blks else None)
        if idx + 1 < len(chunks):
            next_blks = chunks[idx + 1].get("blocks") or []
            ch["next_summary"] = _summarize_block(next_blks[0] if next_blks else None)

    return chunks
