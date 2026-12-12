"""Local, project-scoped standards and examples. A search hit never authorizes a citation.

Only explicitly classified project uploads enter the local corpus. An owner's exclusion
applies to search, not to archive access. WeKnora requires a trusted server-side policy,
reviewed topic, manifest and transport. Browser queries cannot configure any of them.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
import unicodedata

from v2_knowledge import Scope, recall
from v2_knowledge.recall import Resolve, Transport

from . import assets
from .storage import OWNER, Problem, access, digest, identifier, require, string

PAGE_SIZE = 20
_TEXT = ("industry", "region", "stage", "discipline", "edition")
_DEFAULTS = {
    **dict.fromkeys(_TEXT, ""),
    "common": False,
    "enabled": True,
    "applicability": "待核",
    "reason": "",
}
_ARTICLE = re.compile(
    r"^\s*(第[一二三四五六七八九十百千零〇0-9]+条|(?:[A-Za-z]|\d+)(?:\.\d+){1,6})(?![.\d])"
)
_EXPLANATION = re.compile(r"^\s*(?:附录\s*\w{1,3}\s+)?条文说明(?:\s|[：:]|$)")


@dataclass(frozen=True)
class Sidecar:
    """An optional internal dependency. asset_ref is 'source_id:anchor_id'."""

    tenant_id: str
    topic_id: str
    resolve: Resolve
    transport: Transport


def _normalized(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _documents(db, project, kind):
    # The append-only command result already ties edits to actor, project, and revision.
    tags = {}
    for row in db.execute(
        """SELECT result_json FROM v2_results
      WHERE project_id=? AND operation='library' ORDER BY work_revision DESC""",
        (project["id"],),
    ):
        record = json.loads(row[0])
        tags.setdefault(record["source_id"], record["tags"])
    active = {}
    previous = {}
    for file in assets.catalog(db, project["id"]):
        if file["kind"] != kind:
            continue
        sid = file["source_id"]
        previous.setdefault(file["name"], []).append(sid)
        active.setdefault(file["name"], file)
    documents = []
    for name, file in active.items():
        sid = file["source_id"]
        previous_tag = next((tags[key] for key in previous[name] if key in tags), {})
        # A replacement never inherits edition or applicability. Exclusions survive replacement.
        labels = {
            **_DEFAULTS,
            "enabled": previous_tag.get("enabled", True),
            **tags.get(sid, {}),
        }
        if not labels["enabled"] and project["role"] != "owner":
            continue
        manual, total = db.execute(
            """SELECT sum(coalesce(json_extract(content,'$.manual'),0)),count(*)
             FROM v2_anchors WHERE project_id=? AND source_id=?""",
            (project["id"], sid),
        ).fetchone()
        coverage = (
            "待人工读取" if not total or manual == total else "部分可检索" if manual else "可检索"
        )
        documents.append({**file, **labels, "coverage": coverage})
    return documents


def citable_standards(db, pid):
    # Only the newest authorized edition can issue *new* citations. Archive
    # access is intentionally separate for reviewing superseded editions.
    return {d["source_id"] for d in _documents(db, {"id": pid, "role": "owner"}, "standard")
            if d["enabled"] and d["applicability"] != "不适用"}


def _tag(ctx, body):
    sid = identifier(body.get("source_id"))
    row = ctx.db.execute(
        "SELECT origin_kind FROM v2_sources WHERE project_id=? AND source_id=?",
        (ctx.pid, sid),
    ).fetchone()
    require(
        row
        and row[0] in ("standard", "report")
        and assets.is_current(ctx.db, ctx.pid, sid),
        "只能标记本项目当前版本的标准和范例",
        409,
    )
    updates = body.get("tags")
    require(
        isinstance(updates, dict) and updates and updates.keys() <= _DEFAULTS.keys(),
        "索引标签无效",
    )
    tags = next(
        (
            item
            for item in _documents(ctx.db, ctx.project, row[0])
            if item["source_id"] == sid
        ),
        None,
    )
    require(tags, "原件已更新，请刷新", 409)
    tags = {**{k: tags[k] for k in _DEFAULTS}, **updates}
    for key in (*_TEXT, "reason"):
        tags[key] = string(
            tags[key], "标签", 400 if key == "reason" else 60, optional=True
        )
    require(type(tags["common"]) is bool and type(tags["enabled"]) is bool, "检索范围无效")
    require(tags["applicability"] in ("待核", "相关", "不适用"), "适用性无效")
    require(tags["applicability"] == "待核" or tags["reason"], "请填写判断理由")
    return {"source_id": sid, "tags": tags}


def _anchors(db, pid, document):
    part = "范例" if document["kind"] == "report" else "正文"
    for item in assets.anchors(db, pid, document["source_id"]):
        text = unicodedata.normalize("NFKC", item["text"])
        if part == "正文" and _EXPLANATION.match(text):
            part = "条文说明"
        number = _ARTICLE.match(text)
        yield dict(
            source_id=document["source_id"],
            anchor_id=item["id"],
            label=item["label"],
            text=item["text"],
            text_sha256=item["text_sha256"],
            manual=bool(item.get("manual")),
            article=number[1] if number else "",
            part=part,
            citable=False,
        )


def _open(store, actor, pid, body):
    sid = identifier(body.get("source_id"))
    aid = identifier(body.get("anchor_id"))
    with store.tx() as db:
        project = access(db, actor, pid)
        kind = db.execute(
            "SELECT origin_kind FROM v2_sources WHERE project_id=? AND source_id=?",
            (pid, sid),
        ).fetchone()
        require(kind and kind[0] in ("standard", "report"), "未找到授权的原件", 404)
        doc = next(
            (
                d
                for d in _documents(db, project, kind[0])
                if d["source_id"] == sid and d["enabled"]
            ),
            None,
        )
        require(doc, "未找到当前授权的原件，请刷新检索", 404)
        rows = list(_anchors(db, pid, doc))
        hit = next((item for item in rows if item["anchor_id"] == aid), None)
        require(hit, "原文位置无效", 404)
        require(
            body.get("text_sha256", hit["text_sha256"]) == hit["text_sha256"],
            "原文位置已更新，请重新检索",
            409,
        )
        # Read and verify the immutable file, in addition to verifying the indexed text.
        assets.download(store, actor, pid, sid)
        related = []
        if hit["article"] and doc["kind"] == "standard":
            related = [
                dict(r, text=r["text"][:800])
                for r in rows
                if r["part"] != hit["part"] and r["article"] == hit["article"]
            ][:4]
        return {
            **hit,
            "related": related,
            "document": doc,
            "revision": project["revision"],
        }


def _optional(store, actor, pid, kind, allowed, sidecar, revision):
    if sidecar is None:
        return "disabled", set()
    scope = Scope(sidecar.tenant_id, pid, actor, str(revision))

    def resolve(s, topic):
        grant = sidecar.resolve(s, topic)
        if not grant:
            return None
        with store.tx() as db:
            project = access(db, actor, pid)
            if project["revision"] != revision:
                return None
            local = {
                d["source_id"]: d["sha256"]
                for d in _documents(db, project, kind)
                if d["enabled"] and d["source_id"] in allowed
            }
            for binding in grant.bindings:
                sid, _, aid = binding.asset_ref.partition(":")
                if (
                    local.get(sid) != binding.source_sha256
                    or not db.execute(
                        "SELECT 1 FROM v2_anchors WHERE project_id=? AND source_id=? AND anchor_id=?",
                        (pid, sid, aid),
                    ).fetchone()
                ):
                    return None
        return grant

    result = recall(
        scope, sidecar.topic_id, resolve=resolve, transport=sidecar.transport
    )
    return result.status, {c.asset_ref for c in result.candidates}


def _search(db, pid, documents, terms, filters, common, offset, suggestions):
    # Only local text is returned. Exact results always precede optional suggestions.
    hits = []
    extra = []
    total = 0
    for doc in documents:
        if common and not doc["common"]:
            continue
        for hit in _anchors(db, pid, doc):
            if filters.get("article") and _normalized(
                filters["article"]
            ) != _normalized(hit["article"]):
                continue
            if filters.get("part") and filters["part"] != hit["part"]:
                continue
            content = hit.pop("text")
            words = _normalized(content)
            metadata = _normalized(
                " ".join([doc["name"], doc["edition"], hit["label"], hit["article"]])
            )
            is_local = all(t in words or t in metadata for t in terms)
            if (
                not is_local
                and hit["source_id"] + ":" + hit["anchor_id"] not in suggestions
            ):
                continue
            if is_local:
                total += 1
                if total <= offset or len(hits) >= PAGE_SIZE:
                    continue
            start = max(0, next((words.index(t) for t in terms if t in words), 0) - 60)
            if start >= len(content):
                start = 0
            excerpt = (
                ("…" if start else "")
                + content[start : start + 210]
                + ("…" if len(content) > start + 210 else "")
            )
            target = hits if is_local else extra
            target.append(
                {
                    **hit,
                    "excerpt": excerpt,
                    "channel": "local" if is_local else "candidate",
                }
            )
    skip = max(0, offset - total)
    return total + len(extra), hits + extra[skip : skip + PAGE_SIZE - len(hits)]


def query(store, actor, pid, body, *, sidecar: Sidecar | None = None):
    require(isinstance(body, dict), "检索请求无效")
    action = body.get("action", "search")
    if action == "tag":
        return store.command(
            actor, pid, "library", body, lambda ctx: _tag(ctx, body), OWNER
        )
    if action == "open":
        return _open(store, actor, pid, body)
    require(action == "search", "不支持此操作")
    kind = body.get("kind", "standard")
    scope = body.get("scope", "all")
    offset = body.get("offset", 0)
    require(
        kind in ("standard", "report") and scope in ("all", "common"), "请选择标准或范例及检索范围"
    )
    require(type(offset) is int and 0 <= offset <= 10_000_000, "检索位置无效")
    terms = _normalized(
        string(body.get("query", ""), "检索词", 160, optional=True)
    ).split()
    filters = body.get("filters", {})
    require(
        isinstance(filters, dict)
        and filters.keys()
        <= {*_TEXT, "article", "coverage", "applicability", "part", "source_id"},
        "筛选条件无效",
    )
    filters = {k: string(v, "筛选条件", 100, optional=True) for k, v in filters.items()}
    with store.tx() as db:
        project = access(db, actor, pid)
        docs = _documents(db, project, kind)
        allowed = [
            d
            for d in docs
            if d["enabled"]
            and all(
                not v or d[k] == v
                for k, v in filters.items()
                if k not in ("article", "part")
            )
        ]
    revision = project["revision"]
    status, suggestions = _optional(
        store, actor, pid, kind, {d["source_id"] for d in allowed}, sidecar, revision
    )
    with store.tx() as db:
        require(access(db, actor, pid)["revision"] == revision, "检索范围有变化，请刷新", 409)
        common = scope == "common"
        total, hits = _search(
            db, pid, allowed, terms, filters, common, offset, suggestions
        )
        expanded = common and not total and any(not d["common"] for d in allowed)
        if expanded:
            total, hits = _search(
                db, pid, allowed, terms, filters, False, offset, suggestions
            )
        return dict(
            documents=docs,
            results=hits,
            total=total,
            offset=offset,
            limit=PAGE_SIZE,
            expanded=expanded,
            revision=revision,
            sidecar=status,
        )
