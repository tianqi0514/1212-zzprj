"""Recover comments as untrusted, review-only text using a server-owned export map."""
from __future__ import annotations

from collections import Counter, defaultdict
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile
import zlib

from .intake import MAX_BYTES
from .intake_office import _validate, _xml
from .ooxml_parts import W, CUSTOM, VT
from .storage import Problem, digest, require

_REVISION = {
    W + name
    for name in (
        "ins",
        "del",
        "moveFrom",
        "moveTo",
        "pPrChange",
        "rPrChange",
        "tblPrChange",
        "tcPrChange",
        "trPrChange",
        "sectPrChange",
        "cellDel",
        "cellIns",
        "cellMerge",
    )
}
_MAX_COMMENTS = 2000


def _open(data, mapping):
    require(
        isinstance(data, bytes)
        and len(data) <= MAX_BYTES
        and data.startswith(b"PK\x03\x04"),
        "请上传不超过 25 MiB 的 Word 文档",
    )
    try:
        with ZipFile(BytesIO(data)) as z:
            _validate(z, True)
            names = set(z.namelist())
            for name in names:
                if not name.endswith(".rels"):
                    continue
                for rel in _xml(z, name, "Relationships"):
                    target = rel.get("Target", "")
                    require(
                        rel.get("TargetMode", "Internal") == "Internal"
                        and not re.search(r"[:\\]|^//", target),
                        "批注文件不能包含外部链接",
                    )
            custom = _xml(z, "docProps/custom.xml", "Properties")
            for key in (
                "export_id",
                "project_id",
                "document_id",
                "draft_sha256",
                "ledger_sha256",
                "kind",
                *(("layout",) if mapping.get("layout_bound") else ()),
            ):
                values = [
                    p.findtext(VT + "lpwstr")
                    for p in custom.findall(CUSTOM + "property")
                    if p.get("name") == "feasi_" + key
                ]
                require(values == [mapping[key]], "文件与原导出记录不匹配", 409)
            root = _xml(z, "word/document.xml", "document")
            require(
                root.find(W + "body") is not None
                and root.find(".//" + W + "altChunk") is None,
                "无法识别 Word 正文结构",
            )
            comments = (
                _xml(z, "word/comments.xml", "comments")
                if "word/comments.xml" in names
                else ()
            )
            notes = (
                _xml(z, "word/footnotes.xml", "footnotes")
                if "word/footnotes.xml" in names
                else ()
            )
            media = {
                name: digest(z.read(name))
                for name in names
                if name.startswith("word/media/")
            }
            return root, comments, notes, media != mapping.get("media", {})
    except (
        KeyError,
        ValueError,
        TypeError,
        RuntimeError,
        BadZipFile,
        ET.ParseError,
        LookupError,
        zlib.error,
        EOFError,
        NotImplementedError,
        OSError,
        OverflowError,
    ):
        raise Problem(422, "无法核验批注文件，请选择从本项目导出的完整 DOCX") from None


def _visible(node):
    if node.tag == W + "t":
        return node.text or ""
    if node.tag == W + "tab":
        return "\t"
    if node.tag in (W + "br", W + "cr"):
        return "\n"
    return ""


def text_of(p):
    return "".join(_visible(n) for n in p.iter())


def _offsets(root, mapping):
    """Anchor only the paragraph containing a complete, single known bookmark."""
    paragraphs = []
    starts, ends = defaultdict(list), defaultdict(list)
    counts = Counter()
    for p in root.iter(W + "p"):
        num = len(paragraphs)
        pieces, marks = [], []
        size = 0
        closed = set()
        for node in p.iter():
            ident = node.get(W + "id", "")
            if node.tag == W + "bookmarkStart":
                name = node.get(W + "name")
                if name in mapping["bookmarks"]:
                    marks.append((name, ident))
                    counts[name] += 1
            elif node.tag == W + "bookmarkEnd":
                closed.add(ident)
            elif node.tag == W + "commentRangeStart":
                starts[ident].append((num, size))
            elif node.tag == W + "commentRangeEnd":
                ends[ident].append((num, size))
            piece = _visible(node)
            if piece:
                pieces.append(piece)
                size += len(piece)
        mark = marks[0][0] if len(marks) == 1 and marks[0][1] in closed else None
        paragraphs.append(
            (mark, "".join(pieces), any(n.tag in _REVISION for n in p.iter()))
        )
    return paragraphs, starts, ends, counts


def body_digest(root, notes):
    # Ignore recalculation of Word's generated TOC and run splitting by comment tools.
    lines = []
    for p in root.iter(W + "p"):
        style = p.find(W + "pPr/" + W + "pStyle")
        key = style.get(W + "val", "").lower() if style is not None else ""
        if key == "index" or key.startswith("toc") or key.startswith("目录"):
            continue
        lines.append(text_of(p))
    return digest([lines, [text_of(n) for n in notes if not n.get(W + "type")]])


def verify_package(data, mapping):
    root, comments, notes, media_changed = _open(data, mapping)
    paragraphs, starts, ends, counts = _offsets(root, mapping)
    require(not media_changed, "导出图片与快照不同", 409)
    require(counts == Counter(mapping["bookmarks"].keys()), "导出书签缺失或重复", 409)
    seen = set()
    for mark, text, _ in paragraphs:
        if mark:
            seen.add(mark)
            require(
                mapping["bookmarks"][mark]["text_sha256"] == digest(text.encode()),
                "导出文字或表格与快照不一致",
                409,
            )
    require(len(seen) == len(counts), "导出锚点未闭合", 409)
    ids = {node.get(W + "id") for node in comments}
    require(
        ids == set(starts) == set(ends) == set(mapping["system_comments"]),
        "导出批注锚点无效",
        409,
    )
    require(mapping["body_sha256"] == body_digest(root, notes), "导出内容与编译快照不同", 409)
    if mapping["kind"] == "final":
        require(
            not ids and not any(n.tag in _REVISION for n in root.iter()),
            "正式制品含批注或修订",
            409,
        )


def _location(span, paragraphs, counts, mapping, current, blocks):
    (lo, start), (hi, end) = span
    if hi < lo or hi - lo > 100 or (lo == hi and end <= start):
        return "", [], "批注选区无效或过长"
    selected = paragraphs[lo : hi + 1]
    if sum(len(text) for _, text, _ in selected) > 200_000:
        return "", [], "批注范围过大，请人工核对"
    quotes, targets = [], []
    reasons = []
    for n, (name, text, tracked) in enumerate(selected, lo):
        left, right = start if n == lo else 0, end if n == hi else len(text)
        quotes.append(text[left:right])
        ref = mapping["bookmarks"].get(name)
        if not ref or counts[name] != 1:
            reasons.append("原书签缺失或重复")
            continue
        if tracked:
            reasons.append("选区含 Word 修订")
        if digest(text.encode()) != ref["text_sha256"]:
            reasons.append("返回文件中的引文已变更")
        block = blocks.get((ref["section"], ref["block"]))
        if not block or block.digest() != ref["base_hash"]:
            reasons.append("对应段落已删除或已换版")
        elif ref.get("field") and current.ledger_sha256 != mapping["ledger_sha256"]:
            reasons.append("指标表所用底账已更新")
        targets.append({**ref, "bookmark": name, "start": left, "end": right})
    if len({(t["block"], t.get("cell")) for t in targets}) > 1 and any(
        t.get("cell") for t in targets
    ):
        reasons.append("批注跨越多个单元格")
    if any(b["order"] != a["order"] + 1 for a, b in zip(targets, targets[1:])):
        reasons.append("段落顺序与导出文件不一致")
    quote = "\n".join(quotes)
    if not quote.strip():
        reasons.append("批注没有可核对的引文")
    return quote, targets, reasons[0] if reasons else ""


def read_comments(data: bytes, mapping: dict, current_draft) -> dict:
    """No document writes. The service uses fingerprint for import idempotency."""
    require(
        current_draft
        and mapping["project_id"] == current_draft.project_id
        and mapping["document_id"] == current_draft.document_id,
        "只能回收当前项目同一报告的批注",
        409,
    )
    root, comments, notes, media_changed = _open(data, mapping)
    require(len(comments) <= _MAX_COMMENTS, "批注数量过多，请分批回传")
    paragraphs, starts, ends, counts = _offsets(root, mapping)
    blocks = {
        (s.section_id, b.block_id): b for s in current_draft.sections for b in s.blocks
    }
    entries = []
    seen = set()
    total = 0
    for node in comments:
        cid = node.get(W + "id", "")
        require(
            node.tag == W + "comment"
            and re.fullmatch(r"-?\d{1,12}", cid)
            and cid not in seen,
            "批注编号无效或重复",
        )
        seen.add(cid)
        text = "\n".join(text_of(p) for p in node.iter(W + "p")).strip()
        author = node.get(W + "author") or "未知审阅人"
        require(len(text) <= 50000 and len(author) <= 256, "批注文字或作者过长")
        if len(starts[cid]) == len(ends[cid]) == 1:
            quote, targets, reason = _location(
                (starts[cid][0], ends[cid][0]),
                paragraphs,
                counts,
                mapping,
                current_draft,
                blocks,
            )
        else:
            quote, targets, reason = "", [], "批注选区缺失或重复"
        source = mapping["system_comments"].get(cid)
        if source and source["text_sha256"] == digest(text.encode()):
            # A reviewer can remove a bookmark without changing its original
            # check comment. Compare the recorded passage, never the author.
            original = mapping["bookmarks"][source["bookmark"]]
            if (targets and targets[0]["bookmark"] == source["bookmark"]) or (
                not targets and digest(quote.encode()) == original["text_sha256"]
            ):
                continue
        total += len(text) + len(quote)
        require(total <= 2_000_000, "批注与引文总量过大，请拆分")
        if not text:
            reason = "批注不含可读取文字"
        if media_changed and any(t.get("image") for t in targets):
            reason = "返回文件中的插图已变更"
        first = targets[0] if targets and not reason else {}
        fingerprint = digest(
            [mapping["export_id"], cid, author, text, quote, starts[cid], ends[cid]]
        )
        entries.append(
            dict(
                id=cid,
                author=author,
                text=text,
                quote=quote,
                section=first.get("section"),
                block=first.get("block"),
                cell=first.get("cell"),
                row=first.get("row"),
                item=first.get("item"),
                paragraph=first.get("paragraph"),
                offset=first.get("start"),
                end=targets[-1]["end"] if not reason else None,
                targets=targets,
                status="manual" if reason else "located",
                reason=reason,
                fingerprint=fingerprint,
            )
        )
    return {
        "export_id": mapping["export_id"],
        "body_changed": media_changed
        or body_digest(root, notes) != mapping["body_sha256"],
        "tracked_changes": any(n.tag in _REVISION for n in root.iter()),
        "comments": entries,
    }
