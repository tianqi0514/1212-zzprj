"""Project-scoped, deterministic manuscript checks.

Call in an authorized read/write transaction. This module cannot sign a report or
grant permissions. The release service must recheck the live head and authority.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import json
import re

from v2_publish.gate import Checks, RULES
from . import documents
from .assets import is_current
from .ledgers import current_facts, manifest, read_ledger
from .storage import digest, require
from .validation_text import body_kind, can_promote, check_prose, compare_quote, manual_findings, normalized

__all__ = ["validate", "gate_checks", "compare_quote", "check_prose", "manual_findings",
           "protected_changes", "can_promote"]

_BOTH = ("review", "final", "generation")
_FINAL = ("final",)
_REPAIR = ("final","generation")
_GAPS = {
    "missing": ("MISSING_FACT", "缺少", "补充原件并确认取值"),
    "conflict": ("CONFLICT_FACT", "多份资料取值冲突，涉及", "提供定稿依据并裁定取值"),
    "assumed": ("ASSUMED_FACT", "暂按假设测算，涉及", "提供正式依据并核准假设"),
}
_QUOTES = re.compile(r"“([^”]+)”|「([^」]+)」")
_DECISION = re.compile(r"([^。！？；，\n]*?)(不符合|不满足|符合|满足)([^。！？；，\n]*)")
_PLACEHOLDER = re.compile(r"资料不足|待补(?:充)?(?:资料|原件|依据)?|待提供|\{\{[^}]*}}|\[待填\]")
_TOTAL = re.compile(r"(?:项目)?总投资(?:估算)?(?:为|是|共|约|计|[：:])")
_XREF = re.compile(r"\[\^std:|\{\{(?:facts|computed)\.|示例工程名称|(?:某某|XX)项目")


def protected_changes(before, after, authorized_ids=()):
    """Compare immutable human blocks, including relative order and their materialized values."""
    allowed = set(authorized_ids)
    require((before.project_id, before.document_id) == (after.project_id, after.document_id),
            "文稿范围不一致", 409)
    original = {b.block_id: (s.section_id, b.source, b.rendered) for s in before.sections for b in s.blocks
                if b.block_id not in allowed and json.loads(b.source).get("attrs", {}).get("owner") == "human"}
    current = {b.block_id: (s.section_id, b.source, b.rendered) for s in after.sections for b in s.blocks
               if b.block_id in original}
    changed = {bid for bid, state in original.items() if current.get(bid) != state}
    intact = [bid for bid in original if bid in current]
    changed.update(bid for bid, old_id in zip(current, intact) if bid != old_id)
    return [bid for bid in original if bid in changed]


class _Result(list):
    """Transient receipt. Deserialized or edited reports must be validated again."""
    def __init__(self, stamp, issues, *, complete=True):
        super().__init__(issues)
        self.stamp = stamp
        self.fingerprint = digest(self)
        self.checked = RULES if complete else ()


def gate_checks(draft, issues, *, blind_review_complete=False, approved=False, pending_patches=0) -> Checks:
    """Aggregate only trusted, same-snapshot checks. Integrity issues additionally block review."""
    stamp = draft.digest()
    require(isinstance(issues, _Result) and issues.stamp == stamp and
            issues.fingerprint == digest(issues) and all(
        item["draft_sha256"] == stamp and item["project_id"] == draft.project_id
        and item["ledger_version"] == draft.ledger_version and item["rule"] in RULES
        for item in issues
    ), "检查结果已过期，请重验", 409)
    unresolved = [i for i in issues if "final" in i["stages"]]
    failed = {i["rule"] for i in unresolved}
    blanks = sum(i["code"] in ("MISSING_FACT", "EMPTY_SECTION", "SOURCE_ONLY",
                               "STALE_PLACEHOLDER", "OPEN_PLACEHOLDER") for i in unresolved)
    return Checks(stamp, tuple(rule for rule in issues.checked if rule not in failed),
                  blind_review_complete is True, approved is True, blanks, len(unresolved), pending_patches)


def _project(db, pid):
    row = db.execute("""SELECT p.id,p.region,p.sub_industry stage,p.build_type,p.pack_id,
                        x.baseline,x.template FROM projects p JOIN v2_projects x ON p.id=x.project_id
                        WHERE p.id=?""",(pid,)).fetchone()
    require(row, "项目不存在",404)
    return dict(row)


def _resolve_sources(db, pid):
    from .library import citable_standards
    @lru_cache(maxsize=1)
    def allowed():
        return citable_standards(db, pid)

    @lru_cache(maxsize=1024)
    def source(sid, aid):
        row = db.execute(
            """SELECT s.origin_kind,s.source_sha256,a.version,n.content,
                EXISTS(SELECT 1 FROM v2_assets b WHERE b.project_id=s.project_id
                    AND b.name=a.name AND b.version>a.version) superseded
               FROM v2_sources s LEFT JOIN v2_assets a USING(project_id,source_id)
               LEFT JOIN v2_anchors n ON n.project_id=s.project_id AND n.source_id=s.source_id AND n.anchor_id=?
               WHERE s.project_id=? AND s.source_id=?""", (aid,pid,sid)).fetchone()
        if not row:
            return None
        content = json.loads(row["content"]) if row["content"] else {}
        text = content.get("text","")
        valid = bool(text and content.get("text_sha256") == digest(text.encode("utf-8")))
        if row["origin_kind"] == "standard" and not row["superseded"]:
            valid = valid and sid in allowed()
        return dict(source_id=sid, anchor_id=aid, kind=row["origin_kind"], version=row["version"],
                    source_sha256=row["source_sha256"], superseded=bool(row["superseded"]),
                    text=text, valid=valid, edition=content.get("edition",row["version"]),
                    clause=content.get("clause"), role=content.get("role"))
    return source


_EDITION=re.compile(r"(?:[0-9]{4}\s*年版|(?:GB|DB|JGJ)(?:/T)?\s*[0-9./-]+[-—][0-9]{4})",re.I)
_CLAUSE_ID=re.compile(r"第\s*[0-9]+(?:\.[0-9]+)*\s*条")


def _quoted(raw, match, ref):
    # A revision ID pins the file. A written year or clause is a separate assertion.
    prefix=re.split(r"[。！？；]",raw[:match.start()])[-1]
    edition=_EDITION.search(prefix)
    clause=_CLAUSE_ID.search(prefix)
    expected_edition=_EDITION.search(ref["text"])
    expected_clause=_CLAUSE_ID.search(ref["text"])
    source_edition=normalized(expected_edition[0]) if expected_edition else ref["edition"]
    source_clause=normalized(expected_clause[0]) if expected_clause else ref["clause"]
    return compare_quote(normalized(edition[0]) if edition else source_edition, match[1] or match[2],
                         source_edition,ref["text"],clause=normalized(clause[0]) if clause else source_clause,
                         source_clause=source_clause)


def _coverage(coverage, draft, pack, source, refs):
    """Only trusted expert records for the exact draft supply a denominator or an exemption."""
    if not (coverage and coverage.get("draft_sha256")==draft.digest() and coverage.get("approved") is True
            and str(coverage.get("reviewer") or "").strip() and str(coverage.get("reason") or "").strip()
            and isinstance(coverage.get("items"),list)):
        return False
    required = set(pack["standards"].get("mandatory", []))
    covered = set()
    for item in coverage["items"]:
        if not all(item.get(k) for k in ("source_id","anchor_id","section","object","outcome")):
            return False
        key = item["source_id"],item["anchor_id"]
        original = source(*key)
        if not (original and original["valid"] and not original["superseded"]
                and original["kind"] == "standard" and key in refs[item["section"]]
                and item["outcome"] in ("符合","不适用")):
            return False
        covered.add(item.get("id"))
    return required <= covered


def _fragments(node):
    """Each cell, list paragraph, caption and note has its own evidence scope."""
    if node["attrs"].get("caption"):
        yield [{"type": "text", "text": node["attrs"]["caption"]}], {"caption": True}
    for para, location in documents.paragraphs(node):
        content = para.get("content", [])
        yield content, location
        for index, part in enumerate(content):
            if part["type"] == "footnote":
                yield [{"type": "text", "text": part["attrs"]["text"]}], {**location, "footnote": index}


def validate(db, pid, pack, ledger, draft, *, coverage=None) -> list[dict]:
    """Read the sealed report, links and live facts. Never accept approval data from document text."""
    if not draft and not ledger:
        return []
    require(draft and ledger, "请刷新底账和稿件",409)
    require(draft.project_id == pid and ledger.get("project_id") == pid, "项目不存在",404)
    project = _project(db,pid)
    stamp = draft.digest()
    issues = {}
    location = {}

    def issue(rule, code, message, action, *, section=None, block=None, fields=(), evidence=(),
              stages=_REPAIR, severity="block", **details):
        record=dict(rule=rule,code=code,severity=severity, section=section, block=block,
                    project_id=pid, ledger_version=draft.ledger_version, draft_sha256=stamp,
                    fields=list(fields), evidence=list(evidence), stages=list(stages),
                    message=message, action=action, **location, **details)
        key=digest(record)
        issues[key]={"id":key,**record}

    actual = documents.read_draft(db,pid)
    current = read_ledger(db,pid)
    if (not current or current!=ledger or not actual or actual.digest()!=stamp or
            draft.ledger_version!=ledger["version"] or draft.ledger_sha256!=ledger["sha256"] or
            draft.manifest_sha256!=ledger["manifest_sha256"] or project["pack_id"]!=pack["id"]
            or pack!=ledger["pack"]):
        issue("V7","STALE_SNAPSHOT","检查对象与当前项目快照不一致。","重新载入并检查最新稿",stages=_BOTH)
        return _Result(stamp, issues.values(), complete=False)
    if manifest(db,project,pack)!=ledger["manifest_sha256"]:
        issue("V4","STALE_MANIFEST","原件、行业包或模板已经变化。","核对材料并发布新底账",stages=_BOTH)
    if digest(current_facts(db,pid,pack))!=ledger["input_sha256"]:
        issue("V3","UNPUBLISHED_FACTS","工作取值与底账不同。","预览并确认本次变更",stages=_FINAL,severity="warn")

    source=_resolve_sources(db,pid)
    specs={**pack["fields"],**pack["metrics"]}
    outline={s["id"]:s for s in pack["sections"]}
    calc=ledger["calculation"]
    refs=defaultdict(set)
    blocks_for=defaultdict(list)
    verdicts=defaultdict(dict)
    targets={s.section_id:{b.block_id for b in s.blocks} for s in draft.sections}
    section_ids=list(targets)
    if section_ids != [k for k in outline if k in section_ids]:
        issue("V6","INVALID_OUTLINE","稿件目录与项目大纲不符。","重新核对章节清单与顺序",stages=_BOTH)
    for sid in (name for name in outline if name not in section_ids):
        issue("V6","MISSING_SECTION","缺少适用章节。","补齐该节并重新检查",section=sid,stages=_FINAL)
    held=set(documents.held_bindings(draft,pack,ledger))
    if draft.draft_version>1 and db.execute(
            "SELECT 1 FROM v2_drafts WHERE project_id=? AND document_id=? AND draft_version=? AND ledger_version<>?",
            (pid,draft.document_id,draft.draft_version-1,draft.ledger_version)).fetchone():
        previous=documents.read_draft(db,pid,draft.draft_version-1)
        if previous and previous.ledger_version!=draft.ledger_version:
            for bid in protected_changes(previous,draft):
                issue("V7","HUMAN_OVERWRITE","换版改变了人工内容或相对顺序。","恢复人工稿并逐段核对",block=bid,stages=_BOTH)

    for sec in draft.sections:
        sid=sec.section_id
        if sid not in outline:
            continue
        kinds=set()
        if sec.maturity!="FULL" or sec.status not in ("ready","audited"):
            issue("V3","INCOMPLETE_SECTION","该节尚待完善或复核。","核对缺口与论证后再提交",section=sid,
                  stages=_FINAL,severity="warn")
        for block in sec.blocks:
            bid=block.block_id
            node=json.loads(block.source)
            kinds.add(body_kind(node))
            if block.stale:
                if bid in held:
                    issue("V7","HELD_BINDING","人工段保留了旧底账值。","核对原值与新值后确认合入",
                          section=sid,block=bid,stages=_BOTH)
                else:
                    issue("V7","STALE_MANUAL","关联依据已变更，人工文字原样保留。","核实该段并确认沿用或修改",section=sid,
                          block=bid,stages=_FINAL,severity="warn")
            if node["type"] == "image":
                image = node["attrs"]["sourceId"]
                record = documents.image_record(db, pid, image)
                if not record:
                    issue("V1", "INVALID_IMAGE", "未找到本项目归档原图。", "重新选择图片",
                          section=sid, block=bid, stages=_BOTH)
                elif not is_current(db, pid, image):
                    issue("V4", "OLD_EVIDENCE", "插图已有新版本。", "核对并更新插图",
                          section=sid, block=bid, evidence=[{"source_id":image}], stages=_FINAL)
                elif record["origin_kind"] == "report":
                    issue("V4", "REFERENCE_ONLY", "历史报告插图不能作为项目依据。", "改用项目原图",
                          section=sid, block=bid, evidence=[{"source_id":image}])
            for content, location in _fragments(node):
                metrics=[p["attrs"]["field"] for p in content if p["type"]=="metric"]
                for field in metrics:
                    blocks_for[field].append((sid,bid))
                bound=[]
                evidence=[]
                for part in content:
                    if part["type"] == "blank":
                        attrs = part["attrs"]
                        key = attrs.get("field")
                        stale = key and calc["states"][key] == "confirmed"
                        issue("V3", "STALE_PLACEHOLDER" if stale else "OPEN_PLACEHOLDER",
                              ("留白已有取值，请核对" if stale else "请补充") + attrs["label"] + "。",
                              "绑定已确认指标" if stale else "补充原件后更新留白",
                              section=sid, block=bid, fields=[key] if key else [], stages=_FINAL, severity="warn")
                    if part["type"] == "crossReference":
                        attrs = part["attrs"]
                        target, dest = attrs["sectionId"], attrs.get("blockId")
                        if target not in targets or dest and (dest not in targets[target] or dest == bid):
                            issue("V1", "INVALID_REFERENCE", "交叉引用的目标失效。", "重新选择章节或段落",
                                  section=sid, block=bid, stages=_BOTH)
                    if part["type"]!="source":
                        continue
                    attrs=part["attrs"]
                    key=(attrs["sourceId"],attrs["anchorId"])
                    ref=source(*key)
                    evidence.append({"source_id":key[0],"anchor_id":key[1]})
                    if not ref or not ref["valid"]:
                        issue("V1","INVALID_ANCHOR","原件位置无效或引文摘要不符。","重新定位已授权原件",section=sid,
                              block=bid,evidence=[evidence[-1]],stages=_BOTH)
                        continue
                    if ref["superseded"]:
                        issue("V4","OLD_EVIDENCE","所引资料已有更新版本。","查看新旧原件并重新选择依据",section=sid,
                              block=bid,evidence=[evidence[-1]],stages=_FINAL)
                        continue
                    refs[sid].add(key)
                    if ref["kind"] in ("pack","report"):
                        issue("V4","REFERENCE_ONLY","范本或参考包不能作为项目事实依据。","改用项目原件或经核准规则",
                              section=sid,block=bid,evidence=[evidence[-1]])
                        continue
                    bound.append(ref)

                # Each inline atom occupies a single unit in the editor, even when its visible number changes.
                raw="".join(p["text"] if p["type"]=="text" else "\ufffc" for p in content)
                quoted=[]
                for match in _QUOTES.finditer(raw):
                    results=[_quoted(raw,match,ref) for ref in bound]
                    if any(not item["alert"] for item in results):
                        quoted.append(match.span())
                    else:
                        issue("V1",results[0]["code"] if results else "QUOTE_UNVERIFIED",
                              "引文不符或缺少同版原句。","对照当前原件逐字核句并绑定位置",
                              section=sid,block=bid,evidence=evidence,start=match.start(),end=match.end())
                if _XREF.search(raw):
                    issue("V4","TEMPLATE_RESIDUE","正文含范本占位符或未解析标记。","核对项目原件后改写",section=sid,block=bid)
                fields=metrics or outline[sid]["fields"]
                missing=[k for k in fields if calc["states"][k] in ("missing","conflict")]
                if _PLACEHOLDER.search(raw):
                    issue("V3","OPEN_PLACEHOLDER" if missing else "STALE_PLACEHOLDER",
                          "资料尚未补齐。" if missing else "请确认留白是否仍需要。","补充依据或更新旧留白",
                          section=sid,block=bid,fields=missing,stages=_FINAL,severity="warn")
                if _TOTAL.search(raw) and any(specs[k].get("excluded_total") for k in metrics):
                    issue("V3","ESTIMATE_AS_TOTAL","局部试算不能代替项目总投资。","核对费用范围和正式估算表",
                          section=sid,block=bid,fields=metrics)
                for finding in manual_findings(raw,specs):
                    start,end=finding["start"],finding["end"]
                    if any(lo<=start and end<=hi for lo,hi in quoted):
                        continue
                    key=finding.pop("field")
                    expected=calc["values"].get(key)
                    # Compare whole quantities and the selected source, not arbitrary substrings
                    # (for example “136班” cannot substantiate “36班”).
                    proof=[ref for ref in bound if any(
                        item["value"]==finding["value"] and item["unit"]==finding["unit"]
                        and item["field"]==key for item in manual_findings(ref["text"],specs)
                    )]
                    if proof and finding["role"]!="current":
                        continue
                    fact=ledger["facts"].get(key,{})
                    if expected is not None and finding["value"]==expected and any(
                        ref["source_id"]==fact.get("source_id") and ref["anchor_id"]==fact.get("anchor_id")
                        for ref in proof
                    ):
                        continue
                    # ProseMirror offsets are UTF-16 units, not Python code points.
                    finding["start"]=len(raw[:start].encode("utf-16-le"))//2
                    finding["end"]=len(raw[:end].encode("utf-16-le"))//2
                    issue("V2","MANUAL_VALUE","手写数值“"+finding["text"]+"”需核对依据。","核对原句后绑定指标或注明历史依据",
                          section=sid,block=bid,fields=[key] if key else [],evidence=evidence,
                          suggested_value=expected,**finding)

                for match in _DECISION.finditer(raw):
                    obj,word,condition=match.groups()
                    if obj.endswith(("是否","尚未核实","无法判断","待核实","不能推定")):
                        continue
                    bad=[k for k in fields if calc["states"][k] in ("missing","assumed","conflict")]
                    standards=[r for r in bound if r["kind"]=="standard"]
                    if bad or not standards:
                        issue("V3","UNSUPPORTED_VERDICT","当前事实或适用依据不足以判断符合性。","补齐对象、数据和适用条款后复核",
                              section=sid,block=bid,fields=bad,evidence=evidence)
                    for ref in bound:
                        scope=(ref["source_id"],ref["anchor_id"],normalized(obj),normalized(condition))
                        positive=not word.startswith("不")
                        others=verdicts[scope]
                        if (not positive) in others:
                            issue("V5","VERDICT_CONFLICT","同一对象和依据存在相反判断。","对照两段原文复核适用条件",
                                  section=sid,block=bid,evidence=evidence,other=others[not positive])
                        others[positive]={"section":sid,"block":bid,**location}

            location = {}

        if "body" not in kinds:
            code="SOURCE_ONLY" if "citation" in kinds else "EMPTY_SECTION"
            issue("V3",code,"该节缺正文，标题或引文不能代替论证。","补写有依据的正文",
                  section=sid,block=sec.blocks[0].block_id if sec.blocks else None)

    for key,spec in pack["fields"].items():
        fact=ledger["facts"].get(key,{})
        state=calc["states"][key]
        locations=blocks_for.get(key,[])
        fallback=next((s["id"] for s in pack["sections"] if key in s["fields"]),None)
        sid,bid=locations[0] if locations else (fallback,None)
        src,anchor=fact.get("source_id"),fact.get("anchor_id")
        evidence=[{"source_id":src,"anchor_id":anchor}] if src else []
        if state in _GAPS:
            code,prefix,action=_GAPS[state]
            issue("V3",code,prefix+spec["label"]+"。",action,section=sid,block=bid,
                  fields=[key],evidence=evidence,stages=_FINAL,severity="warn")
        if state not in ("confirmed","assumed"):
            continue
        record=source(src,anchor) if src else None
        if record and record["kind"]=="decision":
            continue
        if record and record["superseded"]:
            issue("V4","OLD_EVIDENCE",spec["label"]+"依据已有新版本。","核对并重新裁定取值",section=sid,
                  block=bid,fields=[key],evidence=evidence,stages=_FINAL)
        elif not record or not record["valid"] or record["kind"] in ("pack","report"):
            issue("V4","FACT_EVIDENCE_REQUIRED",spec["label"]+"缺少可用原始依据。","关联原件位置与取值决定",
                  section=sid,block=bid,fields=[key],evidence=evidence,stages=_FINAL)

    if not _coverage(coverage,draft,pack,source,refs):
        issue("V6","COVERAGE_UNREVIEWED","适用强条清单和覆盖情况尚未核定。","由专业复核人逐条核对，或注明不适用理由",
              stages=_FINAL,severity="warn")
    return _Result(stamp, issues.values())
