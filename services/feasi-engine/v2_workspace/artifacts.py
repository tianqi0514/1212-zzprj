"""Compile outside SQLite. Only sealed, checked blobs become visible to clients."""
from __future__ import annotations

import json
from tempfile import TemporaryFile

from . import assets, documents, ooxml
from .release import inspect, feedback
from .storage import (
    WRITE,
    APPROVE,
    REVIEW,
    access,
    digest,
    encode,
    identifier,
    require,
    string,
    uid,
)

KINDS = {"review": "审阅稿", "brief": "审校简报", "request": "提资单", "final": "正式稿"}
PUBLISH = WRITE + APPROVE
READ_REVIEW = PUBLISH + REVIEW


def _permitted(audit, kind):
    blockers = audit.check("final" if kind == "final" else "review")
    require(not blockers, "请先处理审校中的阻断项", 409, blockers)


def _prior(db, user, pid, op, body):
    previous = db.execute(
        """SELECT c.request_sha256,r.result_json FROM v2_commands c JOIN v2_results r
                   USING(project_id,work_revision) WHERE c.project_id=? AND c.command_id=?""",
        (pid, identifier(body.get("command_id"))),
    ).fetchone()
    if previous:
        require(previous[0] == digest([user, op, body]), "重复命令内容不一致", 409)
        return json.loads(previous[1])


def list_files(db, pid):
    return [
        dict(r)
        for r in db.execute(
            """SELECT e.export_id,e.artifact_sha256 sha256,e.published_at,
           e.draft_sha256,a.kind,a.work_revision,d.draft_version,d.ledger_version
           FROM v2_exports e JOIN v2_artifacts a USING(project_id,document_id,export_id)
           JOIN v2_drafts d USING(project_id,document_id,draft_sha256)
           WHERE e.project_id=? ORDER BY a.work_revision DESC""",
            (pid,),
        )
    ]


def _evidence(db, pid):
    return {
        row["source_id"]
        + "/"
        + row[
            "anchor_id"
        ]: f"{row['name']} v{row['version']} · {row['label'] or row['anchor_id']}"
        for row in db.execute(
            """SELECT a.name,a.version,x.source_id,x.anchor_id,
            json_extract(x.content,'$.label') label FROM v2_anchors x
            JOIN v2_assets a USING(project_id,source_id) WHERE a.project_id=?""",
            (pid,),
        )
    }


def publish(store, user, pid, body):
    kind = body.get("kind")
    require(isinstance(kind, str) and kind in KINDS, "请选择出件用途")
    roles = PUBLISH if kind == "final" else READ_REVIEW
    with store.tx() as db:
        project = access(db, user, pid, roles)
        require(project["writer"] == "v2" and not project["archived"], "当前项目只读", 409)
        prior = _prior(db, user, pid, "exports", body)
        if prior:
            return prior
        audit = inspect(db, project)
        require(
            project["revision"] == body.get("expected_revision")
            and audit.stamp == body.get("audit_sha256")
            and body.get("draft_sha256") == audit.draft.digest(),
            "稿件或审校结果已更新，请重新确认出件",
            409,
        )
        _permitted(audit, kind)
        project["evidence"] = _evidence(db, pid)
        if quota := audit.ledger.get("quota"):
            key = quota["source_id"] + "/" + quota["anchor_id"]
            require(key in project["evidence"], "定额表位置无效", 409)
            project["evidence"][key] += " · " + quota["cell"] + " · " + quota["edition"]
    export_id = uid()
    if hasattr(documents, "image_sources"):
        project["images"] = {
            sid: assets.download(store, user, pid, sid)[1]
            for sid in documents.image_sources(audit.draft)
        }
    data, mapping = ooxml.compile_docx(
        audit.draft,
        audit.ledger["pack"],
        audit.ledger,
        project=project,
        issues=audit.issues,
        export_id=export_id,
        kind=kind,
    )
    with TemporaryFile(dir=store.root) as target:
        target.write(data)
        target.seek(0)
        data = target.read()
        sha = digest(data)
        require(
            sha == mapping["file_sha256"]
            and mapping["export_id"] == export_id
            and mapping["draft_sha256"] == audit.draft.digest(),
            "文件摘要或稿件映射无效",
            409,
        )
        ooxml.verify_package(data, mapping)

    def register(ctx):
        now = inspect(ctx.db, ctx.project)
        require(now.stamp == audit.stamp, "编译期间内容或审批发生变化，已丢弃文件", 409)
        _permitted(now, kind)
        final = kind == "final"
        ctx.db.execute(
            """INSERT INTO v2_exports (project_id,document_id,export_id,draft_sha256,mode,
                 review_id,approved,artifact_sha256,artifact_ref) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                pid,
                "main",
                export_id,
                now.draft.digest(),
                "final" if final else "review",
                now.approval["id"] if final else None,
                1 if final else None,
                sha,
                "sqlite:" + export_id,
            ),
        )
        ctx.db.execute(
            "INSERT INTO v2_artifacts VALUES(?,?,?,?,?,?,?,?,?)",
            (
                pid,
                "main",
                export_id,
                ctx.revision,
                kind,
                encode(mapping),
                digest(mapping),
                digest(now.issues),
                data,
            ),
        )
        return {"export_id": export_id, "sha256": sha, "kind": kind, "bytes": len(data)}

    return store.command(user, pid, "exports", body, register, roles)


def _record(db, pid, eid, *, binary=False):
    columns = "a.mapping,a.mapping_sha256,a.issue_sha256,a.kind,e.draft_sha256,e.review_id,e.artifact_sha256"
    if binary:
        columns += ",a.bytes"
    row = db.execute(
        "SELECT "
        + columns
        + """ FROM v2_artifacts a JOIN v2_exports e
                 USING(project_id,document_id,export_id) WHERE project_id=? AND export_id=?""",
        (pid, eid),
    ).fetchone()
    require(row, "找不到该制品", 404)
    mapping = json.loads(row["mapping"])
    require(
        digest(mapping) == row["mapping_sha256"]
        and mapping["project_id"] == pid
        and mapping["export_id"] == eid
        and mapping["file_sha256"] == row["artifact_sha256"],
        "制品锚点损坏",
        409,
    )
    return row, mapping


def download(store, user, pid, eid):
    with store.tx() as db:
        project = access(db, user, pid)
        require(not project["archived"] and project["writer"] == "v2", "项目已归档或暂停", 409)
        row, mapping = _record(db, pid, eid, binary=True)
        audit = inspect(db, project)
        require(
            audit.draft.digest() == row["draft_sha256"]
            and digest(audit.issues) == row["issue_sha256"],
            "稿件或问题清单已更新，请重新出件",
            409,
        )
        kind = row["kind"]
        if kind == "final":
            require(
                audit.approval and audit.approval["id"] == row["review_id"],
                "批准已失效，请重新出件",
                409,
            )
        _permitted(audit, kind)
        require(digest(row["bytes"]) == row["artifact_sha256"], "制品摘要校验失败", 409)
        return (
            KINDS[kind] + "-v" + str(mapping["draft_version"]) + ".docx",
            row["bytes"],
        )


def receive(store, user, pid, eid, body, raw):
    request = {**body, "export_id": eid, "file_sha256": digest(raw)}
    with store.tx() as db:
        project = access(db, user, pid, WRITE)
        prior = _prior(db, user, pid, "feedback", request)
        if prior:
            return prior
        require(
            project["revision"] == body.get("expected_revision"), "项目已更新，请核对后重新导入", 409
        )
        row, mapping = _record(db, pid, eid)
        require(row["kind"] in ("review", "final"), "请选择客户收到的报告版本")
        draft = documents.read_draft(db, pid)
    result = ooxml.read_comments(raw, mapping, draft)

    def register(ctx):
        added = 0
        require(
            documents.read_draft(ctx.db, pid).digest() == draft.digest(),
            "导入过程中稿件已更新",
            409,
        )
        for comment in result["comments"]:
            count = ctx.db.execute(
                """INSERT INTO v2_feedback VALUES(?,?,?,?,?,?)
                     ON CONFLICT(project_id,fingerprint) DO NOTHING""",
                (
                    pid,
                    "main",
                    eid,
                    comment["fingerprint"],
                    ctx.revision,
                    encode(comment),
                ),
            ).rowcount
            added += count
        return {
            "export_id": eid,
            "file_sha256": request["file_sha256"],
            "added": added,
            "duplicates": len(result["comments"]) - added,
            "manual": sum(c["status"] == "manual" for c in result["comments"]),
            "body_changed": result["body_changed"],
            "tracked_changes": result["tracked_changes"],
            "auto_applied": 0,
        }

    return store.command(user, pid, "feedback", request, register)


def decide_feedback(store, user, pid, body):
    def action(ctx):
        key = identifier(body.get("fingerprint"))
        item = next((f for f in feedback(ctx.db, pid) if f["fingerprint"] == key), None)
        require(item, "找不到本条批注", 404)
        status = body.get("decision")
        require(status in ("resolved", "dismissed", "reopened"), "请选择处理方式")
        draft = documents.read_draft(ctx.db, pid)
        require(draft.digest() == body.get("draft_sha256"), "稿件已更新", 409)
        block = body.get("block_id")
        if status == "resolved" or block:
            require(
                any(b.block_id == block for s in draft.sections for b in s.blocks),
                "请定位新稿对应的段落",
            )
        ctx.db.execute(
            "INSERT INTO v2_feedback_actions VALUES(?,?,?,?,?,?,?)",
            (
                pid,
                key,
                ctx.revision,
                status,
                string(body.get("note"), "处理说明", 1200),
                draft.digest(),
                block,
            ),
        )
        return {"fingerprint": key, "decision": status, "draft_sha256": draft.digest()}

    return store.command(user, pid, "feedback-action", body, action)
