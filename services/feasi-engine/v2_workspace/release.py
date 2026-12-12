"""Release decisions derive exclusively from the authorized database snapshot."""
from __future__ import annotations

from dataclasses import dataclass, replace
import json

from v2_publish.gate import Head, preflight
from . import documents, validation
from .ledgers import current_facts, read_ledger, manifest
from .packs import load_pack, calculate
from .storage import (
    WRITE,
    REVIEW,
    APPROVE,
    access,
    digest,
    encode,
    identifier,
    require,
    string,
    uid,
)


def feedback(db, pid):
    return [
        {
            **json.loads(row["content"]),
            "export_id": row["export_id"],
            "fingerprint": row["fingerprint"],
            "decision": row["status"],
            "note": row["note"],
            "decision_actor": row["actor"],
            "decision_draft": row["draft_sha256"],
            "decision_block": row["block_id"],
        }
        for row in db.execute(
            """SELECT f.*,a.status,a.note,c.actor,a.draft_sha256,a.block_id
               FROM v2_feedback f LEFT JOIN v2_feedback_actions a
                 ON f.project_id=a.project_id AND f.fingerprint=a.fingerprint AND a.work_revision=(
                      SELECT max(b.work_revision) FROM v2_feedback_actions b
                      WHERE b.project_id=f.project_id AND b.fingerprint=f.fingerprint)
               LEFT JOIN v2_commands c ON c.project_id=a.project_id AND c.work_revision=a.work_revision
               WHERE f.project_id=? ORDER BY f.work_revision DESC, f.fingerprint""",
            (pid,),
        )
    ]


def _confirmation(db, pid, ledger):
    record = db.execute(
        "SELECT * FROM v2_contracts WHERE project_id=? ORDER BY work_revision DESC LIMIT 1",
        (pid,),
    ).fetchone()
    if (
        not record
        or record["state"] != "confirmed"
        or record["ledger_version"] != ledger["version"]
    ):
        return None
    body = json.loads(record["body"])
    require(
        record["sha256"] == digest(body)
        and body["ledger"] == ledger["sha256"]
        and body["input"] == ledger["input_sha256"]
        and body["sections"] == ledger["pack"]["sections"],
        "版本确认记录不完整",
        409,
    )
    return record["work_revision"]


def _epoch(db, pid):
    # Neither reinstating an approver nor closing a returned comment revives a prior sign-off.
    return db.execute(
        """SELECT coalesce(max(work_revision),0) FROM v2_results
                     WHERE project_id=? AND operation IN ('members','contracts','feedback','feedback-action','archive','library-tag','library')""",
        (pid,),
    ).fetchone()[0]


def _attestations(db, pid, stamp, epoch):
    # Reviews belong to one immutable draft. A later professional review also supersedes sign-off.
    review = approval = None
    for row in db.execute(
        """SELECT r.*,m.role FROM v2_reviews r
           JOIN v2_members m ON r.project_id=m.project_id AND r.reviewer_id=m.user
           WHERE r.project_id=? AND r.draft_sha256=? AND r.work_revision>? ORDER BY r.work_revision""",
        (pid, stamp, epoch),
    ):
        payload = json.loads(row["checks_json"])
        if payload.get("kind") == "review" and row["role"] == "reviewer":
            review = (
                {**payload, "id": row["review_id"], "reviewer": row["reviewer_id"]}
                if row["approved"]
                else None
            )
            approval = None
        elif payload.get("kind") == "approve" and row["role"] == "approver":
            approval = (
                {**payload, "id": row["review_id"], "approver": row["reviewer_id"]}
                if row["approved"]
                and review
                and payload.get("review_id") == review["id"]
                else None
            )
    return review, approval


@dataclass
class Audit:
    project: dict
    draft: object
    ledger: dict
    head: Head
    issues: list
    review: dict | None
    approval: dict | None
    pending: int
    confirmation: int | None

    def check(self, mode):
        checks = validation.gate_checks(
            self.draft,
            self.issues,
            blind_review_complete=bool(self.review),
            approved=bool(self.approval),
            pending_patches=self.pending,
        )
        decision = preflight(self.draft, self.head, checks, mode=mode)
        blockers = list(decision.blockers)
        if not self.confirmation and mode == "final":
            blockers.append("LEDGER_UNCONFIRMED")
        if mode == "final" and not self.ledger["calculation"]["final_allowed"]:
            blockers.append("UNCONFIRMED_VALUES")
        blockers.extend(i["code"] for i in self.issues if mode in i["stages"])
        return list(dict.fromkeys(blockers))

    @property
    def stamp(self):
        return digest(
            [
                self.draft.digest(),
                self.issues,
                self.review,
                self.approval,
                self.pending,
                self.confirmation,
            ]
        )

    def summary(self):
        return dict(
            issues=self.issues,
            sha256=self.stamp,
            review=self.review,
            approval=self.approval,
            pending=self.pending,
            review_blockers=self.check("review"),
            final_blockers=self.check("final"),
        )


def inspect(db, project, *, ledger=None, draft=None):
    pid = project["id"]
    draft = draft or documents.read_draft(db, pid)
    ledger = ledger or read_ledger(db, pid)
    require(ledger and draft, "请先发布底账", 409)
    pack = load_pack(project["pack_id"])
    require(
        ledger["pack"] == pack
        and calculate(pack, ledger["facts"]) == ledger["calculation"],
        "行业包或计算版本已更新，请重新试算",
        409,
    )
    sha = draft.digest()
    confirmation = _confirmation(db, pid, ledger)
    review, approval = _attestations(db, pid, sha, _epoch(db, pid))
    matches = digest(current_facts(db, pid, pack)) == ledger["input_sha256"]
    head = Head(
        pid,
        "main",
        draft.draft_version,
        sha,
        ledger["version"],
        ledger["sha256"],
        manifest(db, project, pack),
        matches,
        tuple(s["id"] for s in pack["sections"]),
    )
    if not matches or head.manifest_sha256 != draft.manifest_sha256 or not confirmation:
        review = approval = None
    issues = validation.validate(db, pid, pack, ledger, draft, coverage=review)
    if approval and approval["issues"] != digest(issues):
        approval = None
    pending = db.execute(
        """SELECT count(*) FROM v2_patches p LEFT JOIN v2_patch_decisions a
              USING(project_id,document_id,patch_id) WHERE p.project_id=? AND a.patch_id IS NULL""",
        (pid,),
    ).fetchone()[0]
    pending += sum(
        row["decision"] not in ("resolved", "dismissed") for row in feedback(db, pid)
    )
    pending += db.execute(
        """SELECT count(*) FROM v2_job_tasks t JOIN v2_jobs j USING(project_id,job_id)
           WHERE t.project_id=? AND j.draft_sha256=? AND j.status NOT IN ('cancelled','stale')
           AND t.status IN ('candidate','queued','running','waiting')""",
        (pid, sha),
    ).fetchone()[0]
    return Audit(
        project, draft, ledger, head, issues, review, approval, pending, confirmation
    )


def save_review(ctx, audit, kind, approved, extra):
    rid = uid()
    payload = {
        "kind": kind,
        "draft_sha256": audit.draft.digest(),
        "approved": approved,
        **extra,
    }
    ctx.db.execute(
        "INSERT INTO v2_reviews VALUES(?,?,?,?,?,?,?,?)",
        (
            ctx.pid,
            "main",
            rid,
            audit.draft.digest(),
            ctx.revision,
            ctx.actor,
            int(approved),
            encode(payload),
        ),
    )
    return {"id": rid, "kind": kind, "approved": approved}


def decide(store, user, pid, body):
    op = body.get("action")
    require(
        op in ("complete", "review", "approve", "withdraw-review", "revoke"), "请选择审校操作"
    )
    roles = (
        WRITE
        if op == "complete"
        else REVIEW
        if op in ("review", "withdraw-review")
        else APPROVE
    )

    def apply(ctx):
        audit = inspect(ctx.db, ctx.project)
        draft = audit.draft
        require(
            body.get("draft_sha256") == draft.digest()
            and body.get("audit_sha256") == audit.stamp,
            "稿件或审校结果已更新，请重新核对",
            409,
        )
        note = string(body.get("reason"), "核对意见", 1200)
        if op in ("withdraw-review", "revoke"):
            require(audit.approval if op == "revoke" else audit.review, "当前已无有效签署", 409)
            return save_review(
                ctx,
                audit,
                "review" if op == "withdraw-review" else "approve",
                False,
                {"reason": note},
            )
        require(
            audit.confirmation
            and audit.head.live_matches_ledger
            and not audit.check("review"),
            "请先确认本版并处理稿件版本问题",
            409,
        )
        require(not audit.pending, "还有待处理事项", 409)
        if op == "complete":
            require(
                not all(
                    s.maturity == "FULL" and s.status == "ready" for s in draft.sections
                ),
                "本稿已经提交复核",
                409,
            )
            other = [
                i
                for i in audit.issues
                if i["code"] not in ("INCOMPLETE_SECTION", "COVERAGE_UNREVIEWED")
            ]
            require(
                not other and audit.ledger["calculation"]["final_allowed"],
                "请先解决待补、假设及正文问题",
                409,
                other,
            )
            for section in draft.sections:
                nodes = [json.loads(b.source) for b in section.blocks]
                require(
                    any(
                        n["attrs"]["owner"] != "system"
                        and validation.body_kind(n) == "body"
                        for n in nodes
                    ),
                    section.title + " 缺少人工或经采纳的论证",
                    409,
                )
                require(
                    all(b.rendered.strip() and not b.stale for b in section.blocks),
                    section.title + " 有空白或待核原文",
                    409,
                )
            promoted = replace(
                draft,
                draft_version=draft.draft_version + 1,
                sections=tuple(
                    replace(s, maturity="FULL", status="ready") for s in draft.sections
                ),
            )
            documents._save(ctx, promoted)
            return {"draft_version": promoted.draft_version, "reason": note}
        authors = {
            r[0]
            for r in ctx.db.execute(
                """SELECT DISTINCT c.actor FROM v2_commands c
              JOIN v2_drafts d USING(project_id,work_revision) WHERE c.project_id=?""",
                (pid,),
            )
        }
        require(ctx.actor not in authors, "正文作者不能复核或批准本稿", 403)
        require(
            all(s.maturity == "FULL" and s.status == "ready" for s in draft.sections),
            "编写人尚未提交全书",
            409,
        )
        if op == "review":
            items = body.get("items")
            require(isinstance(items, list) and len(items) < 1000, "请核定适用条款")
            if not items:
                require(body.get("no_applicable") is True, "没有适用项时需单独确认并注明原因")
            clean = []
            for item in items:
                require(isinstance(item, dict), "条款核对项无效")
                clean.append(
                    {
                        k: string(item.get(k), k, 200)
                        for k in (
                            "id",
                            "source_id",
                            "anchor_id",
                            "section",
                            "object",
                            "outcome",
                        )
                    }
                )
            entry = {
                "approved": True,
                "reviewer": ctx.actor,
                "reason": note,
                "items": clean,
                "draft_sha256": draft.digest(),
            }
            checks = validation.validate(
                ctx.db, pid, audit.ledger["pack"], audit.ledger, draft, coverage=entry
            )
            require(not checks, "仍有未核定的条款或内容，请处理后再复核", 409, checks)
            return save_review(ctx, audit, "review", True, entry)
        require(
            audit.review
            and not audit.approval
            and audit.review["reviewer"] != ctx.actor,
            "需由独立复核人核定后提交批准",
            409,
        )
        blockers = [c for c in audit.check("final") if c != "SIGNOFF_REQUIRED"]
        require(not blockers, "尚未满足发布条件", 409, blockers)
        return save_review(
            ctx,
            audit,
            "approve",
            True,
            {
                "review_id": audit.review["id"],
                "issues": digest(audit.issues),
                "reason": note,
            },
        )

    return store.command(user, pid, "audit/" + op, body, apply, roles)
