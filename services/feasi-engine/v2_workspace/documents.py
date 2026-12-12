"""Immutable report snapshots. All writes run inside an authorized Store.command."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
import json
import re

from v2_publish.gate import Block, Draft, Section
from .packs import impact
from .storage import Command, Problem, encode, identifier, require, uid

DOC = "main"
_INTEGRITY = "稿件内容或摘要不一致，已阻止使用"
_BAD_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


BLOCK_KINDS = {"paragraph": "paragraph", "heading": "heading", "image": "figure",
               "table": "table", "orderedList": "list", "bulletList": "list"}


def paragraphs(node):
    """Yield individual text containers and their stable locations, never across cells."""
    kind = node["type"]
    if kind == "table":
        for row in node["content"]:
            for cell in row["content"]:
                for index, para in enumerate(cell["content"]):
                    yield para, dict(row=row["attrs"]["rowId"], cell=cell["attrs"]["cellId"], paragraph=index)
    elif kind in ("orderedList", "bulletList"):
        for index, item in enumerate(node["content"]):
            for offset, para in enumerate(item["content"]):
                yield para, dict(item=index, paragraph=offset)
    elif kind in ("paragraph", "heading"):
        yield node, {}


def inline_nodes(node):
    for para, _ in paragraphs(node):
        yield from para.get("content", ())


def image_sources(draft: Draft) -> set[str]:
    return {json.loads(b.source)["attrs"]["sourceId"] for s in draft.sections
            for b in s.blocks if b.kind == "figure"}


def _fields(node):
    return [p["attrs"]["field"] for p in inline_nodes(node) if p["type"] == "metric"]


def _header(section):
    return dict(id=section.section_id, title=section.title, maturity=section.maturity, status=section.status)


def as_json(draft: Draft) -> dict:
    """Return editable nodes and a parallel read-only block projection for stale bindings."""
    sections = []
    for sec in draft.sections:
        content, blocks = [], []
        for block in sec.blocks:
            node = json.loads(block.source)
            content.append(node)
            owner = node["attrs"]["owner"]
            blocks.append(dict(id=block.block_id, version=block.version, sha256=block.digest(),
                               kind=block.kind, owner=owner, fields=_fields(node), stale=block.stale,
                               rendered=block.rendered))
        sections.append({**_header(sec), "content": {"type": "doc", "content": content}, "blocks": blocks})
    return dict(project_id=draft.project_id, document_id=draft.document_id, version=draft.draft_version,
                sha256=draft.digest(), ledger_version=draft.ledger_version, ledger_sha256=draft.ledger_sha256,
                manifest_sha256=draft.manifest_sha256, sections=sections)


def read_draft(db, pid, version=None) -> Draft | None:
    """Call after project access is established. Verify each block, its order and the whole document."""
    query = "SELECT * FROM v2_drafts WHERE project_id=? AND document_id=?"
    if version is None:
        head = db.execute(query + " ORDER BY draft_version DESC LIMIT 1", (pid, DOC)).fetchone()
    else:
        require(type(version) is int and version > 0, "稿件版本无效")
        head = db.execute(query + " AND draft_version=?", (pid, DOC, version)).fetchone()
    if not head:
        return None
    cache = getattr(db, "verified_heads", None)
    # A write (including a write rolled back to a savepoint) changes total_changes.
    # Only reuse the exact immutable instance from the same short transaction.
    key = (pid, tuple(head), db.total_changes)
    if cache is not None and key in cache:
        return cache[key]
    rows = db.execute(
        """SELECT * FROM v2_blocks WHERE project_id=? AND document_id=? AND draft_sha256=?
        ORDER BY section_id, position""", (pid, DOC, head["draft_sha256"]))
    groups = defaultdict(list)
    try:
        for row in rows:
            block = Block(row["block_id"], row["block_version"], row["kind"],
                          row["source"], row["rendered"], bool(row["stale"]))
            group = groups[row["section_id"]]
            require(row["position"] == len(group) and row["block_sha256"] == block.digest(), _INTEGRITY, 409)
            node = json.loads(block.source)
            require(node["attrs"]["blockId"] == block.block_id and BLOCK_KINDS.get(node["type"]) == block.kind
                    and node["attrs"]["owner"] in ("system", "human") and encode(node) == block.source,
                    _INTEGRITY, 409)
            group.append(block)
        sections = tuple(
            Section(sec["id"], sec["title"], head["ledger_version"], head["ledger_sha256"],
                    sec["maturity"], sec["status"], tuple(groups.pop(sec["id"], ())))
            for sec in json.loads(head["sections_json"])
        )
        require(not groups and len({s.section_id for s in sections}) == len(sections), _INTEGRITY, 409)
        draft = Draft(pid, DOC, head["draft_version"], head["ledger_version"], head["ledger_sha256"],
                      head["manifest_sha256"], sections)
        require(draft.digest() == head["draft_sha256"], _INTEGRITY, 409)
        if cache is not None:
            cache[key] = draft
        return draft
    except (KeyError, ValueError, TypeError) as exc:
        raise Problem(409, _INTEGRITY) from exc


def _save(ctx: Command, draft: Draft):
    # 001.sql seals member rows when their parent is inserted. The deferred FK
    # and surrounding command transaction make the two inserts indivisible.
    sha = draft.digest()
    require(ctx.db.in_transaction and draft.project_id == ctx.pid, "缺少项目写入事务", 409)
    ctx.db.executemany(
        """INSERT INTO v2_blocks
        (project_id,document_id,draft_sha256,block_id,section_id,position,block_version,block_sha256,
         kind,source,rendered,stale) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        ((ctx.pid, DOC, sha, b.block_id, s.section_id, i, b.version, b.digest(),
          b.kind, b.source, b.rendered, int(b.stale))
         for s in draft.sections for i, b in enumerate(s.blocks)))
    ctx.db.execute(
        """INSERT INTO v2_drafts
        (project_id,document_id,draft_version,work_revision,draft_sha256,ledger_version,
         ledger_sha256,manifest_sha256,sections_json) VALUES(?,?,?,?,?,?,?,?,?)""",
        (ctx.pid, DOC, draft.draft_version, ctx.revision, sha, draft.ledger_version,
         draft.ledger_sha256, draft.manifest_sha256, encode([_header(s) for s in draft.sections])))
    return draft


def _head(ctx, pack, ledger):
    # Import locally: the ledger service calls rebase after sealing the new facts.
    from .ledgers import read_ledger
    require(ctx.project["pack_id"] == pack["id"] and ledger and ledger == read_ledger(ctx.db, ctx.pid)
            and ledger["pack"] == pack, "行业包或底账已变化，请刷新", 409)
    return read_draft(ctx.db, ctx.pid)


def _render(node, pack, ledger):
    kind = node.get("type")
    attrs = node.get("attrs", {})
    if kind == "image":
        return attrs["caption"]
    if kind == "table":
        rows = ["\t".join("\n".join(_render(p, pack, ledger) for p in cell["content"])
                          for cell in row["content"]) for row in node["content"]]
        return "\n".join(([attrs["caption"]] if attrs.get("caption") else []) + rows)
    if kind in ("orderedList", "bulletList"):
        return "\n".join((f"{i}. " if kind == "orderedList" else "• ") +
                         "\n".join(_render(p, pack, ledger) for p in item["content"])
                         for i, item in enumerate(node["content"], attrs.get("start", 1)))
    calc = ledger["calculation"]
    parts = []
    for inline in node.get("content", []):
        if inline["type"] == "text":
            parts.append(inline["text"])
        elif inline["type"] == "footnote":
            parts.append("〔注　" + inline["attrs"]["text"] + "〕")
        elif inline["type"] == "blank":
            parts.append("〔待补　" + inline["attrs"]["label"] + "〕")
        elif inline["type"] == "crossReference":
            target = inline["attrs"]["sectionId"]
            title = next((s["title"] for s in pack["sections"] if s["id"] == target), None)
            require(title, "交叉引用的章节不存在")
            parts.append("见" + title)
        elif inline["type"] == "source":
            parts.append("〔" + inline["attrs"]["anchorId"] + "〕")
        elif inline["type"] == "metric":
            key = inline["attrs"]["field"]
            state = calc["states"][key]
            value = calc["values"][key]
            spec = pack["fields"].get(key) or pack["metrics"][key]
            if value is None:
                parts.append("〔冲突待核〕" if state == "conflict" else "〔待补〕")
            else:
                shown = format(Decimal(str(value)), ",f")
                parts.append(shown + " " + spec["unit"] + ("（假设）" if state == "assumed" else ""))
        else:
            raise Problem(409, _INTEGRITY)
    return "".join(parts)


def held_bindings(draft: Draft, pack, ledger) -> list[str]:
    """Preserved values differing from the new ledger must be merged before any export."""
    require(draft.ledger_sha256 == ledger["sha256"] and draft.ledger_version == ledger["version"],
            "底账版本不匹配", 409)
    return [b.block_id for s in draft.sections for b in s.blocks
            if b.stale and _render(json.loads(b.source), pack, ledger) != b.rendered]


def _block(node, pack, ledger, prior=None):
    source = encode(node)
    rendered = _render(node, pack, ledger)
    if prior and not prior.stale and source == prior.source and rendered == prior.rendered:
        return prior
    return Block(node["attrs"]["blockId"], prior.version + 1 if prior else 1,
                 BLOCK_KINDS[node["type"]], source, rendered, False)


def _system_node(key, pack, ledger, block_id):
    content = []
    if key:
        spec = pack["fields"].get(key) or pack["metrics"][key]
        content = [{"type": "text", "text": spec["label"] + "为"},
                   {"type": "metric", "attrs": {"field": key}}, {"type": "text", "text": "。"}]
        # Keep direct evidence references scoped to this frozen field. A recorded
        # human decision is available through the field, not a fictitious file.
        proof = ledger["facts"].get(key, {})
        source, anchor = proof.get("source_id"), proof.get("anchor_id")
        if source and anchor and anchor != "decision" and proof.get("state") in ("confirmed", "assumed"):
            content.append({"type": "source", "attrs": {"sourceId": source, "anchorId": anchor}})
    return {"type": "paragraph", "attrs": {"blockId": block_id, "owner": "system"}, "content": content}


def _section(spec, ledger, blocks, review=False):
    meaningful = False
    for block in blocks:
        node = json.loads(block.source)
        if node["type"] in ("heading", "image"):
            continue
        bound = any(ledger["calculation"]["values"][k] is not None for k in _fields(node))
        prose = node["attrs"]["owner"] == "human" and any(
            item["type"] == "text" and any(c.isalnum() for c in item["text"]) for item in inline_nodes(node)
        )
        if bound or prose:
            meaningful = True
            break
    # Filling in the numbers alone never makes a whole section professionally complete.
    status = "stale" if any(b.stale for b in blocks) else "review" if review else "partial"
    return Section(spec["id"], spec["title"], ledger["version"], ledger["sha256"],
                   "CORE" if meaningful else "SKELETON", status, tuple(blocks))


def change_index(pack, keys, draft):
    """Join the industry graph with exact current bindings, including off-outline cells."""
    effects = impact(pack, keys)
    fields = set(effects["fields"])
    targets, direct = [], set()
    if fields and draft:
        for section in draft.sections:
            for number, block in enumerate(section.blocks, 1):
                node = json.loads(block.source)
                for para, location in paragraphs(node):
                    for offset, inline in enumerate(para.get("content", ())):
                        if inline["type"] not in ("metric", "blank"):
                            continue
                        field = inline["attrs"].get("field")
                        if field not in fields:
                            continue
                        direct.add(section.section_id)
                        targets.append(dict(section=section.section_id, block=block.block_id,
                                            position=number, offset=offset, field=field,
                                            protected=node["attrs"]["owner"] != "system",
                                            **location))
        if direct.difference(effects["direct"]):
            effects = impact(pack, keys, bound_sections=direct)
    return {**effects, "bindings": targets}


def rebase(ctx: Command, pack: dict, ledger: dict) -> Draft:
    """Refresh only system-owned bindings; never replace an author's prose or old displayed values."""
    from .ledgers import read_ledger
    previous = _head(ctx, pack, ledger)
    prior_sections = {}
    changed, affected = set(), set()
    if previous:
        require(previous.ledger_version < ledger["version"], "本版底账已生成稿件", 409)
        before = read_ledger(ctx.db, ctx.pid, previous.ledger_version)
        require(before and before["sha256"] == previous.ledger_sha256, _INTEGRITY, 409)
        prior_sections = {s.section_id: s for s in previous.sections}
        require(set(prior_sections) == {s["id"] for s in pack["sections"]}, "大纲已变化，请先迁移稿件", 409)
        keys = {k for k in pack["fields"] if before["facts"].get(k) != ledger["facts"].get(k)}
        keys.update(k for k, v in ledger["calculation"]["formulas"].items()
                    if before["calculation"]["formulas"].get(k) != v)
        affected_index = change_index(pack, keys, previous)
        changed, affected = set(affected_index["fields"]), set(affected_index["sections"])
    sections = []
    for spec in pack["sections"]:
        prior = prior_sections.get(spec["id"])
        review = bool(prior and (prior.status == "review" or prior.section_id in affected))
        if prior is None:
            blocks = [_block(_system_node(k, pack, ledger, uid()), pack, ledger) for k in spec["fields"] or [None]]
        else:
            blocks = []
            for block in prior.blocks:
                node = json.loads(block.source)
                fields = _fields(node)
                if node["attrs"]["owner"] == "system":
                    if len(fields) == 1:
                        node = _system_node(fields[0], pack, ledger, block.block_id)
                    revised = _block(node, pack, ledger, block)
                elif not block.stale and (changed.intersection(fields) or
                                          (not fields and prior.section_id in affected)):
                    revised = replace(block, stale=True, version=block.version + 1)
                else:
                    revised = block
                blocks.append(revised)
        sections.append(_section(spec, ledger, blocks, review))
    draft = Draft(ctx.pid, DOC, previous.draft_version + 1 if previous else 1,
                  ledger["version"], ledger["sha256"], ledger["manifest_sha256"], tuple(sections))
    return _save(ctx, draft)


def _label(value, limit=240):
    require(isinstance(value, str) and value.strip() and len(value) <= limit
            and not _BAD_TEXT.search(value), "题注、脚注或留白文字无效")
    return value.strip()


def _inline(node, known, anchors):
    require(isinstance(node, dict), "无效行内节点")
    kind = node.get("type")
    if kind == "text":
        value, marks = node.get("text"), node.get("marks", [])
        require(set(node) <= {"type", "text", "marks"} and isinstance(value, str)
                and 0 < len(value) <= 100_000 and not _BAD_TEXT.search(value), "段落文字无效")
        require(isinstance(marks, list) and len(marks) <= 2 and all(
            isinstance(m, dict) and set(m) == {"type"} and m["type"] in ("bold", "italic") for m in marks
        ), "仅支持粗体和斜体")
        result = {"type": "text", "text": value}
        if marks:
            require(len({mark["type"] for mark in marks}) == len(marks), "文字格式重复")
            result["marks"] = marks
        return result
    attrs = node.get("attrs")
    require(isinstance(attrs, dict) and set(node) == {"type", "attrs"}, "无效行内属性")
    if kind == "metric":
        field = attrs.get("field")
        require(set(attrs) == {"field"} and isinstance(field, str) and field in known, "指标不属于该行业包")
    elif kind == "footnote":
        require(set(attrs) == {"text"}, "脚注属性无效")
        attrs = {"text": _label(attrs["text"], 4000)}
    elif kind == "blank":
        require(set(attrs) <= {"label", "field", "owner", "reason"}, "资料留白属性无效")
        clean = {"label": _label(attrs.get("label"))}
        for key in ("owner", "reason"):
            if attrs.get(key) not in (None, ""):
                clean[key] = _label(attrs[key], 500)
        if attrs.get("field") not in (None, ""):
            require(identifier(attrs["field"]) in known, "留白指标不属于该行业包")
            clean["field"] = attrs["field"]
        attrs = clean
    elif kind == "crossReference":
        require(set(attrs) <= {"sectionId", "blockId"}, "交叉引用属性无效")
        clean = {"sectionId": identifier(attrs.get("sectionId"))}
        if attrs.get("blockId") is not None:
            clean["blockId"] = identifier(attrs["blockId"])
        attrs = clean
    elif kind == "source":
        require(set(attrs) == {"sourceId", "anchorId"}, "请选择有效的原件和位置")
        anchors.add((identifier(attrs["sourceId"]), identifier(attrs["anchorId"])))
    else:
        raise Problem(422, "不支持的正文节点")
    return {"type": kind, "attrs": attrs}


def _children(node, kinds, keys, limit=1000, minimum=1):
    require(isinstance(node, dict) and node.get("type") in kinds and
            set(node) <= {"type", "attrs", "content"} and
            isinstance(node.get("attrs", {}), dict) and set(node.get("attrs", {})) <= keys,
            "正文节点或属性无效")
    parts = node.get("content", [])
    require(isinstance(parts, list) and minimum <= len(parts) <= limit, "子节点数量无效")
    return parts


def _nested(nodes, known, anchors):
    result = []
    for para in nodes:
        inline = _children(para, ("paragraph",), {"blockId", "owner"}, 10000, 0)
        require(not para.get("attrs", {}).get("blockId"), "表内或列表内段落不能另设块标识")
        result.append({"type": "paragraph", "content": [_inline(n, known, anchors) for n in inline]})
    return result


def table_layout(node):
    """Expand vertical merges into explicit continuation cells for Word."""
    width, active, layout = None, {}, []
    for row in node["content"]:
        cells = iter(row["content"])
        spans, col = [], 0
        while True:
            continued = col in active
            if continued:
                cell, remaining = active.pop(col)
            else:
                cell = next(cells, None)
                if cell is None:
                    break
                remaining = cell["attrs"]["rowspan"]
            end = col + cell["attrs"]["colspan"]
            require(end <= 32 and not any(i in active for i in range(col, end)), "表格过宽或合并范围重叠")
            if remaining > 1:
                active[col] = cell, remaining - 1
            spans.append((col, cell, continued))
            col = end
        width = col if width is None else width
        require(col == width and col > 0, "表格各行列数不一致")
        layout.append(spans)
    require(not active, "合并单元格超出表格范围")
    return width, layout


def _nested_id(attrs, key):
    return uid() if attrs.get(key) is None else identifier(attrs[key])


def _rows(rows, known, anchors):
    result = []
    for row in rows:
        cells = _children(row, ("tableRow",), {"rowId"}, 32, 0)
        clean = []
        for cell in cells:
            items = _children(cell, ("tableHeader", "tableCell"),
                              {"cellId", "colspan", "rowspan", "colwidth"}, 100)
            attrs = cell.get("attrs", {})
            props = {"cellId": _nested_id(attrs, "cellId")}
            for key, maximum in (("colspan", 32), ("rowspan", 500)):
                span = attrs.get(key, 1)
                require(type(span) is int and 1 <= span <= maximum, "合并单元格范围无效")
                props[key] = span
            widths = attrs.get("colwidth")
            if widths is not None:
                require(isinstance(widths, list) and len(widths) == props["colspan"] and
                        all(type(n) is int and 0 <= n <= 10000 for n in widths), "单元格宽度无效")
                props["colwidth"] = widths
            clean.append({"type": cell["type"], "attrs": props, "content": _nested(items, known, anchors)})
        result.append({"type": "tableRow", "attrs": {"rowId": _nested_id(row.get("attrs", {}), "rowId")},
                       "content": clean})
    return result


def _normalize(node, block_id, owner, known, anchors):
    kind, attrs = node["type"], node.get("attrs", {})
    keys = {"blockId", "owner"}
    props = {"blockId": block_id, "owner": owner}
    out = {"type": kind, "attrs": props}
    if kind == "image":
        _children(node, ("image",), keys | {"sourceId", "caption", "alt"}, 0, 0)
        props.update(sourceId=identifier(attrs.get("sourceId")), caption=_label(attrs.get("caption"), 500))
        if attrs.get("alt") not in (None, ""):
            props["alt"] = _label(attrs["alt"], 500)
    elif kind == "table":
        rows = _children(node, ("table",), keys | {"caption"}, 500)
        if attrs.get("caption") not in (None, ""):
            props["caption"] = _label(attrs["caption"], 500)
        out["content"] = _rows(rows, known, anchors)
        table_layout(out)
    elif kind in ("orderedList", "bulletList"):
        items = _children(node, (kind,), keys | ({"start", "type"} if kind == "orderedList" else set()))
        if kind == "orderedList":
            start = attrs.get("start", 1)
            require(type(start) is int and 1 <= start <= 999999 and attrs.get("type") in (None, "1"),
                    "列表编号无效")
            props["start"] = start
        out["content"] = [{"type": "listItem", "content": _nested(
            _children(item, ("listItem",), set(), 100), known, anchors)} for item in items]
    else:
        inline = _children(node, ("paragraph", "heading"), keys | {"level"}, 10000, 0)
        if kind == "heading":
            level = attrs.get("level", 2)
            require(type(level) is int and 1 <= level <= 6, "标题级别无效")
            props["level"] = level
        out["content"] = [_inline(n, known, anchors) for n in inline]
    return out


def _table_ids(blocks):
    result = {}
    for block in blocks:
        if block.kind != "table":
            continue
        for row in json.loads(block.source)["content"]:
            for node, key in [(row, "rowId")] + [(cell, "cellId") for cell in row["content"]]:
                token = node["attrs"][key]
                require(token not in result, "行或单元格标识重复", 409)
                result[token] = (block.block_id, key)
    return result


def _check_table_ids(ctx, prior, blocks):
    old = _table_ids(prior)
    current = _table_ids(blocks)
    require(all(old[k] == current[k] for k in current.keys() & old.keys()), "行或单元格标识来自其他表格", 409)
    fresh = current.keys() - old.keys()
    if fresh:
        reused = ctx.db.execute(
            """SELECT 1 FROM v2_blocks b, json_tree(b.source) attr
               WHERE b.project_id=? AND b.document_id=? AND b.kind='table'
               AND attr.key IN ('rowId','cellId')
               AND attr.value IN (SELECT value FROM json_each(?)) LIMIT 1""",
            (ctx.pid, DOC, encode(sorted(fresh)))).fetchone()
        require(not reused, "行或单元格标识来自别处或旧稿", 409)


def image_record(db, pid, source_id):
    # OCR is optional. Only a single verified raster from this project is eligible.
    return db.execute(
        """SELECT a.name, s.source_sha256, s.origin_kind
           FROM v2_assets a JOIN v2_sources s USING(project_id,source_id)
           JOIN v2_anchors n USING(project_id,source_id)
           WHERE a.project_id=? AND a.source_id=?
           GROUP BY a.project_id,a.source_id
           HAVING COUNT(*)=1 AND MAX(json_extract(n.content,'$.kind'))='image'""",
        (pid, source_id)).fetchone()


def check_references(sections):
    targets = {s.section_id: {b.block_id for b in s.blocks} for s in sections}
    for sec in sections:
        for block in sec.blocks:
            for part in inline_nodes(json.loads(block.source)):
                if part["type"] != "crossReference":
                    continue
                ref = part["attrs"]
                bid, sid = ref.get("blockId"), ref["sectionId"]
                require(sid in targets and (bid is None or bid in targets[sid] and bid != block.block_id),
                        "交叉引用失效，请先修正引用或保留目标段落", 409)


def edit_section(ctx: Command, pack: dict, ledger: dict, sid: str, body: dict) -> Draft:
    previous = _head(ctx, pack, ledger)
    require(previous and previous.ledger_sha256 == ledger["sha256"], "请先刷新至当前稿件", 409)
    require(isinstance(body, dict), "缺少编辑内容")
    require(type(body.get("draft_version")) is int and body["draft_version"] == previous.draft_version
            and ("draft_sha256" not in body or body["draft_sha256"] == previous.digest()),
            "稿件已变更，请核对后再保存", 409, {"draft_version": previous.draft_version})
    section = next((s for s in previous.sections if s.section_id == sid), None)
    require(section is not None, "未找到章节", 404)
    spec = next((s for s in pack["sections"] if s["id"] == sid), None)
    require(spec is not None, "章节不属于本版行业包", 409)
    doc = body.get("content")
    require(isinstance(doc, dict) and doc.get("type") == "doc" and set(doc) == {"type", "content"}
            and isinstance(doc["content"], list) and len(doc["content"]) <= 2000, "章节格式无效或过长")
    prior = {b.block_id: b for b in section.blocks}
    resolves = body.get("resolve_block_ids", [])
    require(isinstance(resolves, list) and all(isinstance(i, str) for i in resolves), "待核段落列表无效")
    resolving = set(resolves)
    require(len(resolving) == len(resolves) and resolving <= {k for k, b in prior.items() if b.stale},
            "待核段落已变化，请重新核对", 409)
    ids = []
    for node in doc["content"]:
        require(isinstance(node, dict) and node.get("type") in tuple(BLOCK_KINDS)
                and isinstance(node.get("attrs", {}), dict), "不支持的正文块")
        requested = node.get("attrs", {}).get("blockId")
        ids.append(identifier(requested) if requested is not None else uid())
    require(len(ids) == len(set(ids)), "段落标识重复，请重新载入正文", 409)
    require(all(not b.stale or b.block_id in ids for b in section.blocks), "请先核对保留的段落", 409)
    # An ID that disappeared after deletion is not available for another block.
    fresh = set(ids) - prior.keys()
    if fresh:
        reused = ctx.db.execute(
            """SELECT 1 FROM v2_blocks WHERE project_id=? AND document_id=?
               AND block_id IN (SELECT value FROM json_each(?)) LIMIT 1""",
            (ctx.pid, DOC, encode(sorted(fresh)))).fetchone()
        require(not reused, "段落标识来自别处或旧稿，请刷新后再编辑", 409)
    blocks, anchors = [], set()
    known = pack["fields"].keys() | pack["metrics"].keys()
    for bid, node in zip(ids, doc["content"]):
        old = prior.get(bid)
        owner = json.loads(old.source)["attrs"]["owner"] if old else "human"
        clean = _normalize(node, bid, owner, known, anchors)
        same = old and encode(clean) == old.source
        if old and old.stale:
            require(same, "请先单独核对旧值，再修改段落", 409)
        if same and bid not in resolving:
            blocks.append(old)
        else:
            # The posted owner is never trusted. Editing a generated block protects it.
            clean["attrs"]["owner"] = "human"
            blocks.append(_block(clean, pack, ledger, old))
    allowed = None
    unchanged = {b.block_id for b in blocks if prior.get(b.block_id) == b}
    added = {(item["attrs"]["sourceId"], item["attrs"]["anchorId"])
             for b in blocks if b.block_id not in unchanged
             for item in inline_nodes(json.loads(b.source)) if item["type"] == "source"}
    for source_id, anchor_id in anchors:
        found = ctx.db.execute(
            """SELECT s.origin_kind FROM v2_anchors a JOIN v2_sources s USING(project_id,source_id)
               WHERE a.project_id=? AND a.source_id=? AND a.anchor_id=?""",
            (ctx.pid, source_id, anchor_id)).fetchone()
        require(found, "本项目中没有对应的资料位置", 422)
        if found[0] == "standard" and (source_id, anchor_id) in added:
            if allowed is None:
                from .library import citable_standards
                allowed = citable_standards(ctx.db, ctx.pid)
            require(source_id in allowed, "标准已换版、撤权或不适用，请重新选择原文", 409)
    if tuple(blocks) == section.blocks:
        return previous
    _check_table_ids(ctx, section.blocks, blocks)
    for source_id in {json.loads(b.source)["attrs"]["sourceId"] for b in blocks if b.kind == "figure"}:
        require(image_record(ctx.db, ctx.pid, source_id), "请选择本项目已归档的单页图片原件")
    updated = _section(spec, ledger, blocks, section.status == "review")
    sections = tuple(updated if s.section_id == sid else s for s in previous.sections)
    check_references(sections)
    return _save(ctx, replace(previous, draft_version=previous.draft_version + 1, sections=sections))
