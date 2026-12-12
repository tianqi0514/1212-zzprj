"""In-memory server compiler for sealed workbench snapshots, not a publication authority.

The caller must preflight access, the live database head and approvals immediately
before registering the bytes. This module independently checks input consistency.
"""
from __future__ import annotations

from collections import defaultdict
import json
import re
from xml.etree import ElementTree as ET

from v2_publish.gate import Draft, Head, preflight
from .documents import BLOCK_KINDS, _render, inline_nodes, paragraphs, check_references
from .ooxml_media import Figures, numbering, list_paragraph, table_cells
from .ooxml_comments import body_digest, read_comments, text_of, verify_package
from .ooxml_parts import (
    W,
    ACCENT,
    TEMPLATE,
    CLASSIC,
    COMPACT,
    WATERMARK,
    add,
    paragraph,
    run,
    package,
    table,
    table_row,
    section_properties,
    field,
    end_field,
)
from .packs import calculate
from .storage import Problem, digest, identifier, require

__all__ = ["compile_docx", "read_comments", "verify_package"]
_KINDS = {"review": "审阅稿", "final": "正式稿", "request": "客户提资单", "brief": "审校简报"}
_LEVELS = {"block": "阻断", "warn": "需复核", "info": "提示"}
_GAPS = {
    "MISSING_FACT": "补充原件并确认取值",
    "CONFLICT_FACT": "说明差异并提供定稿依据",
    "ASSUMED_FACT": "提供正式依据并核准假设",
}


def _check(draft, pack, ledger, project, issues, kind):
    require(kind in _KINDS, "未知文件用途")
    require(
        draft
        and ledger
        and draft.project_id == project["id"] == ledger["project_id"]
        and project["pack_id"] == pack["id"]
        and ledger["pack"] == pack,
        "稿件、行业包或项目不匹配",
        409,
    )
    require(
        digest({k: v for k, v in ledger.items() if k != "sha256"}) == ledger["sha256"]
        and digest(ledger["facts"]) == ledger["input_sha256"]
        and ledger["calculation"] == calculate(pack, ledger["facts"]),
        "底账或算式已变化，请重新核对",
        409,
    )
    sha = draft.digest()
    head = Head(
        project["id"],
        draft.document_id,
        draft.draft_version,
        sha,
        ledger["version"],
        ledger["sha256"],
        ledger["manifest_sha256"],
        None,
        tuple(s["id"] for s in pack["sections"]),
    )
    result = preflight(draft, head, None, mode="review")
    require(result.allowed, "稿件结构或版本不一致", 409, result.blockers)
    for issue in issues:
        require(
            issue.get("project_id", draft.project_id) == draft.project_id
            and issue.get("draft_sha256", sha) == sha
            and issue.get("ledger_version", draft.ledger_version)
            == draft.ledger_version
            and issue.get("severity") in _LEVELS,
            "审校结果已过期或格式不正确",
            409,
        )
    require(
        not any(
            "review" in i.get("stages", ()) and i["severity"] == "block" for i in issues
        ),
        "稿件完整性校验未通过，请修复后重新导出",
        409,
    )
    if kind == "final":
        gaps = [
            s
            for s in result.warnings
            if s not in ("MISSING_OR_STALE_CHECKS", "UNPUBLISHED_FACTS")
        ]
        require(
            not gaps
            and ledger["calculation"]["final_allowed"]
            and not any(
                i["severity"] == "block" or "final" in i.get("stages", ())
                for i in issues
            ),
            "仍有未完成章节、待确认取值或阻断项",
            409,
            gaps,
        )
    return sha


def _name(section, block="", cell=""):
    return ("C" if cell else "B" if block else "S") + digest([section, block, cell])[
        :28
    ]


def _level(title):
    number = re.match(r"^(\d+(?:\.\d+)*)\s", title)
    return min(6, 1 + number[1].count(".")) if number else 1


class _Compiler:
    def __init__(self, draft, pack, ledger, project, issues, kind, export_id, sha):
        self.draft, self.pack, self.ledger = draft, pack, ledger
        self.project, self.issues, self.kind = project, issues, kind
        self.meta = dict(
            export_id=export_id,
            project_id=draft.project_id,
            document_id=draft.document_id,
            draft_version=draft.draft_version,
            draft_sha256=sha,
            ledger_version=draft.ledger_version,
            ledger_sha256=draft.ledger_sha256,
            manifest_sha256=draft.manifest_sha256,
            compiler="workbench/1",
            template=pack["template"]["id"],
            layout=TEMPLATE,
            kind=kind,
            bookmarks={},
            system_comments={},
        )
        if project.get("template") in (CLASSIC, COMPACT):
            self.meta.update(layout=project["template"], layout_bound=True)
        self.root = ET.Element(W + "document")
        self.body = add(self.root, "body")
        self.comments = ET.Element(W + "comments")
        self.notes = ET.Element(W + "footnotes")
        for num, typ in [(-1, "separator"), (0, "continuationSeparator")]:
            note = add(self.notes, "footnote", type=typ, id=num)
            add(add(paragraph(note, "FootnoteText"), "r"), typ)
        self.titles = {s.section_id: s.title for s in draft.sections}
        self.fields = {}
        self.problems = defaultdict(list)
        self.blocks = {}
        self.lists = []
        self.figures = Figures()
        self.table_count = 0
        self.blanks = {}
        check_references(draft.sections)
        if kind == "review":
            for issue in issues:
                if issue.get("block"):
                    self.problems[issue["block"]].append(issue)
        # Verify all inline projections even if only a request or brief is being produced.
        for sec in draft.sections:
            for block in sec.blocks:
                node = json.loads(block.source)
                require(
                    BLOCK_KINDS.get(node["type"]) == block.kind
                    and node["attrs"]["blockId"] == block.block_id
                    and _render(node, pack, ledger) == block.rendered,
                    "正文与本版指标不一致，请先合并保留值",
                    409,
                )
                if kind == "final":
                    require(
                        not re.search(r"〔(?:待补|冲突待核)〕|【待补|\{\{|\$\{", block.rendered),
                        "正式稿仍有占位内容",
                        409,
                    )
                self.blocks[block.block_id] = node
                for token in inline_nodes(node):
                    if token["type"] == "blank":
                        require(kind != "final", "正式稿仍有资料留白", 409)
                        blank = token["attrs"]
                        if (
                            self.ledger["calculation"]["states"].get(blank.get("field"))
                            != "confirmed"
                        ):
                            self.blanks.setdefault(blank["label"], sec.title)
                    if token["type"] == "metric":
                        self.fields.setdefault(
                            token["attrs"]["field"], (sec.section_id, block)
                        )

    def _mark(
        self, p, sid, block=None, *, cell="", key="", location=None, primary=True
    ):
        """Bind one paragraph or one cell to its exact source block, not its display index."""
        book = self.meta["bookmarks"]
        bid = block.block_id if block else ""
        location = location or {}
        name = _name(sid, bid, cell if primary else location)
        require(name not in book, "书签重复", 409)
        num = len(book) + 1
        start = ET.Element(W + "bookmarkStart", {W + "name": name, W + "id": str(num)})
        p.insert(1, start)
        add(p, "bookmarkEnd", id=num)
        record = dict(
            section=sid,
            block=bid,
            base_hash=block.digest() if block else "",
            version=block.version if block else 0,
            order=num,
            text_sha256=digest(text_of(p).encode()),
        )
        if cell:
            record.update(cell=cell, row=key, field=key)
        record.update(location)
        book[name] = record
        if cell or not bid or not self.problems.get(bid):
            return

        def applies(issue):
            if "item" in issue or "cell" in issue:
                return all(
                    issue.get(k) == location.get(k)
                    for k in ("cell", "row", "item", "paragraph")
                )
            return primary

        problems = [i for i in self.problems[bid] if applies(i)]
        if not problems:
            return
        # One comment per affected paragraph, plus the complete list in the appendix.
        message = "\n".join(
            i["message"] + "　" + i.get("action", "") for i in problems
        ).strip()
        cid = str(len(self.comments))
        p.insert(2, ET.Element(W + "commentRangeStart", {W + "id": cid}))
        p.insert(len(p) - 1, ET.Element(W + "commentRangeEnd", {W + "id": cid}))
        add(add(p, "r"), "commentReference", id=cid)
        comment = add(self.comments, "comment", id=cid, author="工作台审校")
        run(paragraph(comment, "CommentText"), message)
        self.meta["system_comments"][cid] = dict(
            bookmark=name, text_sha256=digest(message.encode())
        )

    def _evidence(self, sid, anchor):
        return (
            self.project.get("evidence", {}).get(sid + "/" + anchor)
            or f"材料 {sid} · {anchor}"
        )

    def _inline(self, p, item):
        rendered = _render({"content": [item]}, self.pack, self.ledger)
        marks = {m["type"] for m in item.get("marks", ())}
        if item["type"] == "footnote":
            ident = len(self.notes) - 1
            add(run(p, "", superior=True), "footnoteReference", id=ident)
            note = paragraph(add(self.notes, "footnote", id=ident), "FootnoteText")
            add(run(note, "", superior=True), "footnoteRef")
            run(note, "　" + item["attrs"]["text"])
        elif item["type"] == "crossReference":
            attrs = item["attrs"]
            target = _name(attrs["sectionId"], attrs.get("blockId", ""))
            run(add(p, "hyperlink", anchor=target), rendered, color=ACCENT)
        elif item["type"] == "blank":
            run(p, rendered, color="986521")
        elif item["type"] == "source":
            attrs = item["attrs"]
            src, anchor = attrs["sourceId"], attrs["anchorId"]
            ident = len(self.notes) - 1
            marker = run(p, rendered, superior=True)
            marker.insert(
                1,
                ET.Element(
                    W + "footnoteReference",
                    {W + "id": str(ident), W + "customMarkFollows": "1"},
                ),
            )
            note = add(self.notes, "footnote", id=ident)
            run(
                paragraph(note, "FootnoteText"),
                rendered + "　" + self._evidence(src, anchor),
            )
        else:
            run(p, rendered, bold="bold" in marks, italic="italic" in marks)

    def _title(self):
        name = self.project["name"]
        report = self.kind in ("review", "final")
        run(paragraph(self.body, "Cover" if report else "Title"), name)
        run(
            paragraph(self.body, "Title" if report else "Subhead"),
            self.pack["template"]["title"] if report else _KINDS[self.kind],
        )
        if self.kind == "review":
            run(paragraph(self.body, "Notice"), "审阅稿　" + WATERMARK)
        if self.kind == "brief":
            run(paragraph(self.body, "Notice"), WATERMARK)
        subtitle = "　".join(
            self.project.get(k, "")
            for k in ("region", "stage", "build_type")
            if self.project.get(k)
        )
        if subtitle:
            run(paragraph(self.body, "Subhead"), subtitle)
        if self.project.get("baseline"):
            run(paragraph(self.body, "Small"), "基准日　" + self.project["baseline"])
        if self.kind != "final":
            run(
                paragraph(self.body, "Small"),
                f"底账 v{self.draft.ledger_version}　稿件 v{self.draft.draft_version}",
            )
        if report:
            section_properties(add(add(self.body, "p"), "pPr"), cover=True, layout=self.meta["layout"])

    def _contents(self):
        run(paragraph(self.body, "Title"), "目　录")
        sections = [s for s in self.draft.sections if _level(s.title) <= 3]
        for n, sec in enumerate(sections):
            p = paragraph(self.body, "Index")
            if not n:
                field(p, r'TOC \o "1-3" \h \z \u')
            link = add(p, "hyperlink", anchor=_name(sec.section_id))
            run(link, "　" * (_level(sec.title) - 1) + sec.title, color=ACCENT)
            if n == len(sections) - 1:
                end_field(p)

    def _rich_block(self, sid, block, node):
        attrs = node["attrs"]
        if block.kind == "figure":
            sha = self.figures.insert(self.body, attrs, self.project.get("images", {}))
            p = paragraph(self.body, "Caption")
            props = p.find(W + "pPr")
            add(props, "keepNext", val=0)
            add(props, "jc", val="center")
            run(p, attrs["caption"])
            self._mark(
                p, sid, block, location=dict(image=attrs["sourceId"], image_sha256=sha)
            )
        elif block.kind == "table":
            self.table_count += 1
            p = paragraph(self.body, "Caption")
            run(p, attrs.get("caption") or f"表 {self.table_count}")
            self._mark(p, sid, block)
            for p, para, location in table_cells(self.body, node):
                for token in para["content"]:
                    self._inline(p, token)
                self._mark(p, sid, block, location=location, primary=False)
        elif block.kind == "list":
            self.lists.append((node["type"], attrs.get("start", 1)))
            for n, (para, location) in enumerate(paragraphs(node)):
                p = list_paragraph(
                    self.body, len(self.lists), location["paragraph"] > 0
                )
                for token in para["content"]:
                    self._inline(p, token)
                self._mark(p, sid, block, location=location, primary=n == 0)

    def _report(self):
        self._contents()
        for index, section in enumerate(self.draft.sections):
            level = _level(section.title)
            title = paragraph(
                self.body, "Heading" + str(level), new_page=not index or level == 1
            )
            run(title, section.title)
            self._mark(title, section.section_id)
            for block in section.blocks:
                node = self.blocks[block.block_id]
                if block.kind in ("figure", "table", "list"):
                    self._rich_block(section.section_id, block, node)
                    continue
                style = (
                    "Heading" + str(node["attrs"].get("level", 2))
                    if block.kind == "heading"
                    else "Normal"
                )
                p = paragraph(self.body, style)
                for item in node.get("content", ()):
                    self._inline(p, item)
                if not block.rendered.strip() and self.kind == "review":
                    run(p, "〔待补〕", color="986521")
                self._mark(p, section.section_id, block)
        self._indicators()
        if self.kind == "review":
            self._issues(new_page=True)

    def _indicators(self):
        run(paragraph(self.body, "Heading1", new_page=True), "附表　主要技术经济指标")
        widths = (2350, 2260, 4460)
        tbl = table(self.body, widths)
        for p, v in zip(table_row(tbl, widths, 1), ("指标", "本版取值", "依据或计算口径")):
            run(p, v)
        calc = self.ledger["calculation"]
        all_specs = {**self.pack["fields"], **self.pack["metrics"]}
        for index, (key, spec) in enumerate(all_specs.items(), 2):
            value = _render(
                {"content": [{"type": "metric", "attrs": {"field": key}}]},
                self.pack,
                self.ledger,
            )
            fact = self.ledger["facts"].get(key, {})
            formula = calc["formulas"].get(key)
            if formula:
                op = " × " if formula["op"] == "multiply" else " ÷ "
                basis = op.join(all_specs[k]["label"] for k in formula["inputs"])
                if formula["factor"] != "1":
                    basis += " × " + formula["factor"]
                if formula["offset"]:
                    basis += f" + {formula['offset']}"
            elif fact.get("source_id") and fact.get("anchor_id") not in (
                "decision",
                None,
            ):
                basis = self._evidence(fact["source_id"], fact["anchor_id"])
            else:
                basis = {
                    "confirmed": "项目决策",
                    "assumed": "测算假设",
                    "conflict": "取值有分歧",
                    "missing": "资料未齐",
                }[calc["states"][key]]
            sid, block = self.fields.get(key, ("", None))
            for col, (p, v) in enumerate(
                zip(table_row(tbl, widths, index), (spec["label"], value, basis))
            ):
                run(p, v)
                self._mark(p, sid, block, cell=f"{chr(65+col)}{index}", key=key)
        for spec in self.pack["metrics"].values():
            if spec.get("excluded_total"):
                run(
                    paragraph(self.body, "Small"),
                    spec["label"] + "仅覆盖所列工程范围，不能据此确定项目总投资。",
                )

    def _issues(self, new_page=False):
        run(paragraph(self.body, "Heading1", new_page=new_page), "审校问题清单")
        if not self.issues:
            run(paragraph(self.body), "本次检查未列出问题。")
            return
        for severity, label in _LEVELS.items():
            items = [i for i in self.issues if i["severity"] == severity]
            if not items:
                continue
            run(paragraph(self.body, "Caption"), f"{label}　{len(items)} 项")
            widths = (2130, 3720, 3220)
            tbl = table(self.body, widths)
            for p, v in zip(table_row(tbl, widths, 1), ("位置", "核对事项", "建议处理")):
                run(p, v)
            for n, i in enumerate(items, 2):
                sid = i.get("section")
                where = self.titles.get(sid) or "全书"
                for index, (p, v) in enumerate(
                    zip(
                        table_row(tbl, widths, n),
                        (where, i["message"], i.get("action", "")),
                    )
                ):
                    if self.kind == "review" and index == 0 and sid in self.titles:
                        run(add(p, "hyperlink", anchor=_name(sid)), v, color=ACCENT)
                    else:
                        run(p, v)

    def _request(self):
        run(paragraph(self.body), "请提供下列资料，标明适用对象、日期与版本。暂时无法提供的项目，请注明预计补交时间。")
        rows = {}
        for i in self.issues:
            if i.get("code") not in _GAPS:
                continue
            for key in i.get("fields", []):
                if key in self.pack["fields"]:
                    rows.setdefault(key, i.get("action") or _GAPS[i["code"]])
        for key in self.pack["fields"]:
            state = self.ledger["calculation"]["states"][key]
            if state in ("missing", "conflict", "assumed"):
                rows.setdefault(key, _GAPS[state.upper() + "_FACT"])
        if not rows and not self.blanks:
            run(paragraph(self.body), "本版暂无待补的基础指标资料。")
            return
        widths = (2380, 1300, 3020, 2370)
        tbl = table(self.body, widths)
        for p, v in zip(table_row(tbl, widths, 1), ("资料项目", "单位", "请核对或提供", "回复及日期")):
            run(p, v)
        for n, (key, action) in enumerate(rows.items(), 2):
            spec = self.pack["fields"][key]
            for p, v in zip(
                table_row(tbl, widths, n), (spec["label"], spec["unit"], action, "")
            ):
                run(p, v)

        for n, (label, title) in enumerate(self.blanks.items(), len(rows) + 2):
            for p, v in zip(
                table_row(tbl, widths, n), (label, "", title + "　请补充原件", "")
            ):
                run(p, v)

    def build(self):
        self._title()
        if self.kind == "request":
            self._request()
        elif self.kind == "brief":
            self._issues()
        else:
            self._report()
        section_properties(self.body, layout=self.meta["layout"])
        self.meta.update(body_sha256=body_digest(self.root, self.notes))
        header = self.project["name"]
        if self.kind != "final":
            header += "　" + (_KINDS[self.kind] if self.kind == "request" else WATERMARK)
        self.meta["media"] = {
            "word/media/" + name + ".png": digest(raw)
            for name, raw in self.figures.files.items()
        }
        data = package(
            self.root,
            self.comments,
            self.notes,
            self.meta,
            header,
            media=self.figures.files,
            numbering=numbering(self.lists) if self.lists else None,
        )
        verify_package(data, self.meta)
        self.meta["file_sha256"] = digest(data)
        return data, self.meta


def compile_docx(
    draft: Draft,
    pack: dict,
    ledger: dict,
    *,
    project: dict,
    issues: list[dict],
    export_id: str,
    kind="review",
) -> tuple[bytes, dict]:
    """Pure byte compilation. A successful compile does not confer release approval."""
    identifier(export_id)
    try:
        sha = _check(draft, pack, ledger, project, issues, kind)
        return _Compiler(
            draft, pack, ledger, project, issues, kind, export_id, sha
        ).build()
    except (KeyError, TypeError, AttributeError, ValueError, UnicodeError, IndexError):
        raise Problem(422, "导出输入缺项、格式不正确或存在未知节点") from None
