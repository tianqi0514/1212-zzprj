"""Reviewer-only authorization for one section of one forthcoming ledger.

The immutable approval contains private reasoning. The public ledger keeps only
IDs and an authorization fingerprint. Untrusted search results are never rules.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from types import SimpleNamespace

from . import assets, library, packs
from .storage import REVIEW, access, digest, encode, identifier, require, string, uid

RULE = "writing_context"
_OUTCOMES = ("符合", "不符合", "资料不足", "不适用", "冲突", "需人工复核")
_CONTACT = re.compile(
    r"(?<!\d)1[3-9]\d{9}(?!\d)|\b[\w.+-]+@[\w.-]+\.[a-zA-Z]+|(?<!\d)\d{17}[0-9Xx]"
)


def _records(db, pid):
    """Retain a revocation or subsequent role/tag change even after reinstatement."""
    events = {}
    for row in db.execute(
        """SELECT result_json FROM v2_results WHERE project_id=? AND operation='curation'
           ORDER BY work_revision""",
        (pid,),
    ):
        action = json.loads(row[0])
        events[action["approval_id"]] = action
    if not events:
        return {}
    records = {}
    for row in db.execute(
        """SELECT a.*,m.role,s.source_sha256,s.origin_kind,f.name,f.version,
             (SELECT MAX(work_revision) FROM v2_results r WHERE r.project_id=a.project_id
              AND r.operation='members' AND json_extract(r.result_json,'$.user')=a.expert_id) member_rev,
             (SELECT MAX(work_revision) FROM v2_results r WHERE r.project_id=a.project_id
              AND r.operation='library' AND json_extract(r.result_json,'$.source_id')=a.source_id) tag_rev
           FROM v2_rule_approvals a JOIN v2_sources s USING(project_id,source_id)
           JOIN v2_assets f USING(project_id,source_id)
           LEFT JOIN v2_members m ON a.project_id=m.project_id AND a.expert_id=m.user
           WHERE a.project_id=? AND a.rule_code=?""",
        (pid, RULE),
    ):
        key = row["approval_id"]
        if key not in events:
            continue
        event = events[key]
        item = json.loads(row["rule_json"])
        require(
            digest(item) == row["rule_sha256"]
            and item["source_sha256"] == row["source_sha256"],
            "核定记录摘要不符",
            409,
        )
        state = "active"
        if event["action"] == "revoke":
            state = "revoked"
        elif (
            row["role"] != "reviewer"
            or (row["member_rev"] or 0) > event["revision"]
            or (row["tag_rev"] or 0) > event["revision"]
            or not assets.is_current(db, pid, row["source_id"])
        ):
            state = "invalid"
        records[key] = dict(
            approval_id=key,
            source_id=row["source_id"],
            name=row["name"],
            version=row["version"],
            expert=row["expert_id"],
            rule=item,
            hash=row["rule_sha256"],
            state=state,
            revision=event["revision"],
        )
    require(records.keys() == events.keys(), "核定记录缺失", 409)
    return records


def binding(db, pid):
    rows = _records(db, pid)
    if not rows:
        return {}
    return {
        "curation": digest(
            {k: [r["hash"], r["state"], r["revision"]] for k, r in rows.items()}
        )
    }


def _key(item):
    return (item["section_id"], item["source_id"], item["anchor_id"])


def _current(rows):
    # Revoking a renewed approval must never bring an older approval back.
    newest = {}
    for record in sorted(rows.values(), key=lambda r: r["rule"]["created"]):
        newest[_key(record["rule"])] = record
    return {r["approval_id"]: r for r in newest.values() if r["state"] != "revoked"}


def _state(rows, version, inputs, pack):
    eligible, blocked = _current(rows), set()
    selected = []
    for row in eligible.values():
        item = row["rule"]
        if (
            row["state"] != "active"
            or item["version"] != version
            or item["pack"] != digest(pack)
            or item["input"] != inputs
        ):
            blocked.add(item["section_id"])
        else:
            selected.append(row["approval_id"])
    return sorted(selected), sorted(blocked)


def seal(ctx, ledger):
    """Called in the ledger writer's transaction, before inserting the immutable parent."""
    rows = _records(ctx.db, ctx.pid)
    if not rows:
        return
    active, blocked = _state(
        rows, ledger["version"], ledger["input_sha256"], ledger["pack"]
    )
    ledger["curation"] = {"ids": active, "pending_sections": blocked}
    ctx.db.executemany(
        "INSERT INTO v2_ledger_rules VALUES(?,?,?)",
        ((ctx.pid, ledger["version"], key) for key in active),
    )


def verify(db, pid, ledger, section):
    """Revalidate on planning and on every dispatch reservation, including retries."""
    from .ledgers import read_ledger

    rows = _records(db, pid)
    if not rows and not ledger.get("curation"):
        return
    require(ledger == read_ledger(db, pid), "底账已换版", 409)
    ids, blocked = _state(
        rows, ledger["version"], ledger["input_sha256"], ledger["pack"]
    )
    require(
        ledger.get("curation") == dict(ids=ids, pending_sections=blocked)
        and section["id"] not in blocked,
        "章节核定已变化，请重新复核并发布底账",
        409,
    )
    sealed = [
        r[0]
        for r in db.execute(
            """SELECT approval_id FROM v2_ledger_rules
              JOIN v2_rule_approvals USING(project_id,approval_id)
              WHERE project_id=? AND ledger_version=? AND rule_code=? ORDER BY approval_id""",
            (pid, ledger["version"], RULE),
        )
    ]
    require(ids == sealed, "章节核定清单与底账不一致", 409)
    # Open the immutable raster/text/office file via the same confined handles
    # as download. The trusted connection determines the root, never a request.
    root = Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
    originals = {
        rows[k]["source_id"]
        for k in ids
        if rows[k]["rule"]["section_id"] == section["id"]
    }
    for sid in originals:
        source = db.execute(assets._ASSET + " AND a.source_id=?", (pid, sid)).fetchone()
        require(source, "核定原件不存在", 409)
        with assets._folder(SimpleNamespace(root=root), pid) as folder:
            assets._read(folder, source["sha256"], source["size"])


def _version(db, pid):
    return db.execute(
        "SELECT coalesce(MAX(ledger_version),0) FROM v2_ledgers WHERE project_id=?",
        (pid,),
    ).fetchone()[0]


def _inputs(db, pid, pack):
    from .ledgers import current_facts

    return digest(current_facts(db, pid, pack))


def _subjects(pack, section):
    fields = {**pack["fields"], **pack["metrics"]}
    return {
        "section": section["title"],
        **{key: fields[key]["label"] for key in section["fields"]},
    }


def _approve(ctx, body, store, rows):
    db, pid = ctx.db, ctx.pid
    sid, anchor = identifier(body.get("source_id")), identifier(body.get("anchor_id"))
    section_id = identifier(body.get("section_id"))
    pack = packs.load_pack(ctx.project["pack_id"])
    section = next((s for s in pack["sections"] if s["id"] == section_id), None)
    require(section, "章节不属于本项目行业包")
    require(body.get("outbound") is True, "需明确允许用于授权模型任务")
    slot = body.get("slot")
    require(slot in ("clause", "example"), "请选择强条或范例")
    kind = "standard" if slot == "clause" else "report"
    doc = next(
        (d for d in library._documents(db, ctx.project, kind) if d["source_id"] == sid),
        None,
    )
    require(
        doc
        and doc["enabled"]
        and doc["applicability"] != "不适用"
        and assets.is_current(db, pid, sid),
        "请选择本项目当前授权且适用的原件",
        409,
    )
    hit = next(
        (r for r in library._anchors(db, pid, doc) if r["anchor_id"] == anchor), None
    )
    require(
        hit
        and not hit["manual"]
        and hit["text"].strip()
        and hit["part"] != "条文说明"
        and hit["text_sha256"] == body.get("text_sha256"),
        "请选择已核对的正文位置并刷新摘要",
        409,
    )
    assets.download(store, ctx.actor, pid, sid)
    edition = string(body.get("edition"), "版次", 60)
    require(not doc["edition"] or edition == doc["edition"], "版次与当前归档标记不符", 409)
    item = dict(
        created=ctx.revision,
        section_id=section_id,
        source_id=sid,
        anchor_id=anchor,
        slot=slot,
        outbound=True,
        edition=edition,
        source_sha256=doc["sha256"],
        text_sha256=hit["text_sha256"],
        reason=string(body.get("reason"), "核定说明", 500),
        version=_version(db, pid) + 1,
        input=_inputs(db, pid, pack),
        pack=digest(pack),
    )
    if slot == "clause":
        labels = _subjects(pack, section)
        key = identifier(body.get("subject_key"))
        require(key in labels and body.get("expected") in _OUTCOMES, "请选择复核对象和独立判断")
        item.update(subject=labels[key], expected=body["expected"])
    else:
        excerpt = string(body.get("excerpt"), "脱敏摘录", 1800)
        require(
            body.get("redacted") is True
            and excerpt in hit["text"]
            and not _CONTACT.search(excerpt),
            "只可选取原文中已脱敏、不含联系方式的连续片段",
        )
        item.update(excerpt=excerpt, redacted=True)
    for row in _current(rows).values():
        other = row["rule"]
        if (
            row["state"] != "active"
            or other["section_id"] != section_id
            or other["version"] != item["version"]
            or other["input"] != item["input"]
        ):
            continue
        require(_key(item) != _key(other), "该位置已核定，请先撤销再调整", 409)
        if slot == other["slot"] == "clause":
            require(
                other["subject"] == item["subject"]
                and other["expected"] == item["expected"],
                "同一节请使用同一复核对象与判断，或先拆分任务",
                409,
            )
    key = uid()
    db.execute(
        """INSERT INTO v2_rule_approvals(project_id,approval_id,source_id,rule_code,
                 rule_json,rule_sha256,expert_id) VALUES(?,?,?,?,?,?,?)""",
        (pid, key, sid, RULE, encode(item), digest(item), ctx.actor),
    )
    return dict(action="approve", approval_id=key)


def _decide(ctx, body, store):
    rows = _records(ctx.db, ctx.pid)
    if body["action"] == "approve":
        return _approve(ctx, body, store, rows)
    key = identifier(body.get("approval_id"))
    require(key in _current(rows), "核定不存在或已撤销", 409)
    return dict(
        action="revoke", approval_id=key, reason=string(body.get("reason"), "撤销说明", 500)
    )


def query(store, actor, pid, body):
    require(isinstance(body, dict), "核定请求无效")
    action = body.get("action", "list")
    if action in ("approve", "revoke"):
        keys = {"action", "command_id", "expected_revision", "reason"}
        if action == "approve":
            keys.update(
                (
                    "slot",
                    "source_id",
                    "anchor_id",
                    "text_sha256",
                    "section_id",
                    "edition",
                    "outbound",
                )
            )
            keys.update(
                ("subject_key", "expected")
                if body.get("slot") == "clause"
                else ("excerpt", "redacted")
            )
        else:
            keys.add("approval_id")
        require(body.keys() <= keys, "核定请求包含未知字段")
        return store.command(
            actor, pid, "curation", body, lambda ctx: _decide(ctx, body, store), REVIEW
        )
    if action in ("search", "open"):
        # Do not use a configured sidecar for this reviewer-only flow.
        with store.tx() as db:
            access(db, actor, pid, REVIEW)
        result = library.query(store, actor, pid, body, sidecar=None)
        with store.tx() as db:
            current = access(db, actor, pid, REVIEW)
            require(result["revision"] == current["revision"], "授权范围已变化，请刷新后重试", 409)
        return result
    require(action == "list", "不支持此操作")
    with store.tx() as db:
        project = access(db, actor, pid, REVIEW)
        version = _version(db, pid)
        pack = packs.load_pack(project["pack_id"])
        inputs = _inputs(db, pid, pack)
        rows = _records(db, pid)
        newest = _current(rows)
        entries = []
        for record in newest.values():
            item = record["rule"]
            state = record["state"]
            if state == "active":
                if item["input"] != inputs or item["pack"] != digest(pack):
                    state = "invalid"
                elif item["version"] == version:
                    state = "sealed"
                elif item["version"] == version + 1:
                    state = "pending"
                else:
                    state = "expired"
            entries.append(
                dict(
                    approval_id=record["approval_id"],
                    name=record["name"],
                    state=state,
                    source_id=item["source_id"],
                    section_id=item["section_id"],
                    anchor_id=item["anchor_id"],
                    version=item["version"],
                    edition=item["edition"],
                    slot=item["slot"],
                    expert=record["expert"],
                )
            )
        return dict(revision=project["revision"], version=version, items=entries)
