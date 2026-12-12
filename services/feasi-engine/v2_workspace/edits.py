"""Read-only suggestions anchored to a UTF-16 range. Applying one is always an explicit command."""
from __future__ import annotations
from dataclasses import replace
import json

from . import documents, release
from .ledgers import read_ledger
from .storage import Problem, access, digest, encode, identifier, require, string, uid


def _units(s):
    return len(s.encode("utf-16-le")) // 2


def _slice(s, start, end):
    try:
        return s.encode("utf-16-le")[2 * start : 2 * end].decode("utf-16-le")
    except UnicodeDecodeError:
        raise Problem(409, "范围已失效，请重新定位原句") from None


def _splice(inline, start, end, expected, replacement):
    current = 0
    out = []
    actual = ""
    for part in inline:
        txt = part.get("text", "\ufffc")
        n = _units(txt)
        lo, hi = max(0, start - current), min(n, end - current)
        if hi <= lo:
            out.append(part)
        else:
            require(part["type"] == "text", "选中范围包含受保护的引用", 409)
            if lo:
                out.append({**part, "text": _slice(txt, 0, lo)})
            if not actual:
                out.extend(replacement)
            actual += _slice(txt, lo, hi)
            if hi < n:
                out.append({**part, "text": _slice(txt, hi, n)})
        current += n
    require(actual and actual == expected, "原句已变化，请重新核对", 409)
    return out


def _propose(db, project, issue_id):
    audit = release.inspect(db, project)
    issue = next(
        (
            i
            for i in audit.issues
            if i["id"] == issue_id and i["code"] == "MANUAL_VALUE"
        ),
        None,
    )
    require(issue, "原文或依据已更新，请重新检查", 409)
    section = next(s for s in audit.draft.sections if s.section_id == issue["section"])
    old = next(b for b in section.blocks if b.block_id == issue["block"])
    node = json.loads(old.source)
    field = next(iter(issue["fields"]), None)
    ledger = audit.ledger
    details = ledger["facts"].get(field, {})
    allow = bool(
        field
        and issue.get("suggested_value") is not None
        and issue.get("role") == "current"
        and "footnote" not in issue
        and not issue.get("caption")
    )
    if allow:
        paragraph = next(
            (
                p
                for p, loc in documents.paragraphs(node)
                if all(issue.get(k) == v for k, v in loc.items())
            ),
            None,
        )
        require(paragraph, "原段落不存在", 409)
        parts = [{"type": "metric", "attrs": {"field": field}}]
        if details.get("source_id") and details.get("anchor_id") not in (
            None,
            "decision",
        ):
            citation = {
                "type": "source",
                "attrs": {
                    "sourceId": details["source_id"],
                    "anchorId": details["anchor_id"],
                },
            }
            if citation not in paragraph["content"]:
                parts.append(citation)
        paragraph["content"] = _splice(
            paragraph["content"], issue["start"], issue["end"], issue["text"], parts
        )
    proposed = documents._render(node, ledger["pack"], ledger) if allow else None
    card = dict(
        id=issue_id,
        section=issue["section"],
        block=old.block_id,
        draft_version=audit.draft.draft_version,
        draft_sha256=audit.draft.digest(),
        block_sha256=old.digest(),
        version=old.version,
        ledger_version=ledger["version"],
        ledger_sha256=ledger["sha256"],
        field=field,
        from_text=old.rendered,
        proposed=proposed,
        held=old.block_id
        in documents.held_bindings(audit.draft, ledger["pack"], ledger),
        reason=ledger["note"],
        evidence=details,
        text=issue["text"],
        role=issue["role"],
        start=issue["start"],
        end=issue["end"],
    )
    card["sha256"] = digest(card)
    return audit, old, node, card


def preview(store, user, pid, issue_id):
    with store.tx() as db:
        return _propose(db, access(db, user, pid), issue_id)[-1]


def decisions(db, pid, limit=100):
    return [
        dict(
            json.loads(row["result_json"]),
            actor=row["actor"],
            issued_at=row["issued_at"],
        )
        for row in db.execute(
            """SELECT result_json,actor,issued_at FROM v2_results JOIN v2_commands
          USING(project_id,work_revision) WHERE project_id=? AND operation LIKE 'patches/%'
          ORDER BY work_revision DESC LIMIT ?""",
            (pid, limit),
        )
    ]


def decide(store, user, pid, issue_id, body):
    def apply(ctx):
        audit, old, node, card = _propose(ctx.db, ctx.project, issue_id)
        require(card["sha256"] == body.get("proposal_sha256"), "建议已过期，请重新生成", 409)
        action = body.get("decision")
        require(action in ("bind", "keep", "reject", "defer"), "请选择处理方式")
        note = string(
            body.get("note", ""), "保留理由", 800, optional=action not in ("keep", "reject")
        )
        pid_patch = uid()
        before = audit.draft
        require(
            action != "bind" or card["proposed"] is not None, "历史、备选或未核定的数字需手工核对", 409
        )
        payload = {"basis": card, "node": node, "action": action, "reason": note}
        ctx.db.execute(
            "INSERT INTO v2_patches VALUES(?,?,?,?,?,?,?,?)",
            (
                ctx.pid,
                "main",
                pid_patch,
                before.digest(),
                old.block_id,
                old.version,
                old.digest(),
                encode(payload),
            ),
        )
        # Every recorded decision closes its own immutable suggestion. The underlying
        # validation finding remains open until the prose and supporting facts agree.
        status = (
            "accepted"
            if action == "bind"
            else "superseded"
            if action == "defer"
            else "rejected"
        )
        ctx.db.execute(
            "INSERT INTO v2_patch_decisions VALUES(?,?,?,?,?)",
            (ctx.pid, "main", pid_patch, ctx.revision, status),
        )
        after = before
        if action == "bind":
            require(
                not card["held"] or body.get("confirm_bindings") is True,
                "请核对本段已有的动态取值",
                409,
            )
            ledger = audit.ledger
            require(
                audit.head.live_matches_ledger
                and ledger["manifest_sha256"] == audit.head.manifest_sha256,
                "请先核对未发布的资料变化",
                409,
            )
            pack = ledger["pack"]
            revised = []
            for sec in before.sections:
                if sec.section_id != card["section"]:
                    revised.append(sec)
                    continue
                spec = next(s for s in pack["sections"] if s["id"] == card["section"])
                node["attrs"]["owner"] = "human"
                clean = documents._normalize(
                    node,
                    old.block_id,
                    "human",
                    pack["fields"].keys() | pack["metrics"].keys(),
                    set(),
                )
                blocks = [
                    documents._block(clean, pack, ledger, b)
                    if b.block_id == old.block_id
                    else b
                    for b in sec.blocks
                ]
                revised.append(documents._section(spec, ledger, blocks))
            after = documents._save(
                ctx,
                replace(
                    before,
                    draft_version=before.draft_version + 1,
                    sections=tuple(revised),
                ),
            )
        return dict(
            id=pid_patch,
            issue_id=issue_id,
            block=old.block_id,
            section=card["section"],
            note=note,
            action=action,
            before=before.draft_version,
            after=after.draft_version,
            draft_sha256=after.digest(),
            ledger_version=after.ledger_version,
        )

    return store.command(user, pid, "patches/" + issue_id, body, apply)


def restore(store, user, pid, version, body):
    def apply(ctx):
        ledger = read_ledger(ctx.db, pid)
        current = documents.read_draft(ctx.db, pid)
        original = documents.read_draft(ctx.db, pid, version)
        require(original and current and ledger, "未找到该版本", 404)
        require(
            body.get("draft_sha256") == current.digest()
            and body.get("restore_sha256") == original.digest(),
            "稿件已变更，请重新比较",
            409,
        )
        require(version < current.draft_version, "请选择较早的版本")
        require(body.get("confirmed") is True, "恢复前需要确认覆盖范围")
        reason = string(body.get("reason"), "恢复说明", 800)
        pack = ledger["pack"]
        require(
            [s.section_id for s in original.sections]
            == [s["id"] for s in pack["sections"]],
            "原大纲已变化，请采用逐段恢复",
            409,
        )
        latest = dict(
            ctx.db.execute(
                """SELECT block_id,max(block_version) FROM v2_blocks
                  WHERE project_id=? AND document_id='main' GROUP BY block_id""",
                (pid,),
            )
        )
        sections = []
        for sec, spec in zip(original.sections, pack["sections"]):
            blocks = []
            for b in sec.blocks:
                node = json.loads(b.source)
                if original.ledger_sha256 != ledger["sha256"]:
                    if (
                        node["attrs"]["owner"] == "system"
                        and len(documents._fields(node)) == 1
                    ):
                        node = documents._system_node(
                            documents._fields(node)[0], pack, ledger, b.block_id
                        )
                        b = documents._block(node, pack, ledger)
                    elif node["attrs"]["owner"] == "human":
                        b = replace(b, stale=True)
                blocks.append(replace(b, version=latest[b.block_id] + 1))
            sections.append(documents._section(spec, ledger, blocks, True))
        documents.check_references(sections)
        restored = documents._save(
            ctx,
            replace(
                current,
                draft_version=current.draft_version + 1,
                sections=tuple(sections),
            ),
        )
        return dict(
            version=restored.draft_version,
            origin=version,
            ledger_version=ledger["version"],
            reason=reason,
            sha256=restored.digest(),
        )

    return store.command(user, pid, "restore/" + str(version), body, apply)
