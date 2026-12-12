"""Project-only XLSX lookup. A reviewer authorizes an exact table, a writer chooses one cell."""
from __future__ import annotations

from collections import defaultdict
from contextvars import ContextVar
from datetime import date
import json
import re
import unicodedata

from . import assets, library, packs
from .storage import (
    REVIEW,
    Problem,
    access,
    digest,
    encode,
    identifier,
    require,
    string,
    uid,
)

# Tests may mark their own temporary DB operations as synthetic. Never set from a request.
_isolated = ContextVar("isolated_quota_tests", default=False)
RULE = "xlsx-exact-v1"


def _scope(p):
    return dict(
        project_id=p["id"],
        industry=packs.load_pack(p["pack_id"])["title"],
        region=p["region"],
        stage=p["stage"],
        nature=p["build_type"],
        date=p["baseline"],
    )


def _state(db, pid):
    approvals, labels, members = {}, {}, {}
    for row in db.execute(
        """SELECT operation,result_json,work_revision FROM v2_results WHERE project_id=?
            AND operation IN ('quota','library','members') ORDER BY work_revision DESC""",
        (pid,),
    ):
        data = json.loads(row["result_json"])
        if row["operation"] == "members":
            members.setdefault(data["user"], row["work_revision"])
        elif row["operation"] == "library":
            labels.setdefault(data["source_id"], row["work_revision"])
        else:
            approvals.setdefault(data["source_id"], data)
    return approvals, labels, members


def binding(db, pid):
    """Changing a bound table's permission or introducing a conflicting table invalidates this ledger."""
    uses = db.execute(
        """SELECT 1 FROM v2_fact_decisions f JOIN v2_candidates c USING(project_id,fact_key,candidate_id)
        WHERE f.project_id=? AND c.extractor_version=? AND NOT EXISTS (SELECT 1 FROM v2_fact_decisions later
        WHERE later.project_id=f.project_id AND later.fact_key=f.fact_key AND later.work_revision>f.work_revision) LIMIT 1""",
        (pid, RULE),
    ).fetchone()
    if not uses:
        return {}
    approvals, labels, members = _state(db, pid)
    return {
        "quota": digest(
            {
                sid: [a, labels.get(sid), members.get(a.get("actor"))]
                for sid, a in approvals.items()
            }
        )
    }


def _labels(pack):
    key = pack["quota"]["input_key"]
    out = pack["quota"]["output_key"]
    x, y = pack["fields"][key], pack["fields"][out]
    left = {x["label"] + "(" + x["unit"] + ")", x["label"]}
    right = {y["label"] + "(" + y["unit"] + ")"}
    options = packs.guide(pack)
    left.update(options.get("quota_input", ()))
    right.update(options.get("quota_output", ()))

    def clean(raw):
        return (
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw))
            .lower()
            .replace("平方米", "m2")
        )

    aliases = {
        clean(key): col for col, options in enumerate((left, right)) for key in options
    }
    return lambda raw: aliases.get(clean(raw), -1)


def _extract(anchors, pack):
    """One unambiguous header and static numeric data per sheet. No interpolation or cached formulas."""
    rows = defaultdict(list)
    for anchor in anchors:
        if anchor.get("sheet"):
            rows[anchor["sheet"]].append(anchor)
    sheets = []
    header = _labels(pack)
    key, out = pack["quota"]["input_key"], pack["quota"]["output_key"]
    x, y = pack["fields"][key], pack["fields"][out]
    for sheet, lines in rows.items():
        columns = None
        values = []
        issue = ""
        for a in lines:
            cells = a["cells"]
            indexes = [[c for c in cells if header(c["value"]) == i] for i in (0, 1)]
            if all(indexes):
                if columns or any(
                    len(found) != 1 or found[0].get("manual") or "merge" in found[0]
                    for found in indexes
                ):
                    issue = "表头重复或合并，需人工核对"
                    break
                columns = tuple(found[0]["column"] for found in indexes)
                first = a
                continue
            if not columns:
                continue
            selected = {c["column"]: c for c in cells if c["column"] in columns}
            if not selected:
                continue
            if len(selected) != 2 or any(
                c.get("manual") or "merge" in c or "formula" in c
                for c in selected.values()
            ):
                issue = f'第 {a["row"]} 行数据不完整、合并或含公式'
                break
            left, right = [selected[col] for col in columns]
            try:
                n, m = [
                    packs._json_number(
                        packs._validate_value(spec, cell["value"].strip())
                    )
                    for spec, cell in ((x, left), (y, right))
                ]
            except ValueError:
                issue = f'第 {a["row"]} 行数值或精度不符'
                break
            values.append(
                dict(
                    sheet=sheet,
                    anchor=a["id"],
                    anchor_id=a["id"],
                    label=a["label"],
                    text_sha256=a["text_sha256"],
                    header_anchor=first["id"],
                    header_sha256=first["text_sha256"],
                    input_key=key,
                    input_value=n,
                    input_unit=x["unit"],
                    input_cell=left["ref"],
                    output_key=out,
                    value=m,
                    unit=y["unit"],
                    cell=right["ref"],
                    start=right["start"],
                    end=right["end"],
                    raw=right["value"],
                )
            )
        if not issue and not values:
            issue = "未找到带单位的表头及数值行"
        sheets.append(dict(sheet=sheet, issue=issue, rows=[] if issue else values))
    return sheets


def _reason(doc, scope):
    if not doc["enabled"]:
        return "已移出项目检索"
    if not all(scope.values()):
        return "项目缺地域、学段、项目性质或基准日"
    if not doc["edition"] or doc["applicability"] != "相关":
        return "请先填写版次并标记为相关"
    if doc["industry"] and doc["industry"] != scope["industry"]:
        return "行业与项目不符，请核对是否为" + scope["industry"]
    if (
        not doc["region"]
        or doc["region"] != scope["region"]
        or doc["stage"] != scope["stage"]
    ):
        return "地域或学段与项目不符"
    return ""


def _files(db, project):
    return [
        doc
        for doc in library._documents(db, project, "standard")
        if doc["enabled"] and doc["name"].lower().endswith(".xlsx")
    ]


def _rule(db, pid, sid, aid):
    record = db.execute(
        """SELECT * FROM v2_rule_approvals WHERE project_id=? AND source_id=?
                          AND approval_id=? AND rule_code=?""",
        (pid, sid, aid, RULE),
    ).fetchone()
    require(record, "未找到核定记录", 409)
    rule = json.loads(record["rule_json"])
    require(
        digest(rule) == record["rule_sha256"]
        and rule["approved_by"] == record["expert_id"]
        and rule["revision_id"] == sid
        and rule["approval_id"] == aid,
        "定额核定摘要有变化",
        409,
    )
    return rule


def _active(db, project, docs):
    scope = _scope(project)
    pid = project["id"]
    grants, labels, members = _state(db, pid)
    result = {}
    for doc in docs:
        sid = doc["source_id"]
        latest = grants.get(sid)
        if not latest or not latest["approval_id"] or _reason(doc, scope):
            continue
        actor = latest["actor"]
        if max(labels.get(sid, 0), members.get(actor, 0)) > latest["revision"]:
            continue
        if not db.execute(
            "SELECT 1 FROM v2_members WHERE project_id=? AND user=? AND role='reviewer'",
            (pid, actor),
        ).fetchone():
            continue
        rule = _rule(db, pid, sid, latest["approval_id"])
        if rule["source_sha256"] == doc["sha256"] and rule["edition"] == doc["edition"]:
            result[sid] = rule
    return result


def _lookup(pack, rules, scope, facts):
    rows = []
    for rule in rules.values():
        header = {k: v for k, v in rule.items() if k != "rows"}
        rows.extend({**header, **r} for r in rule["rows"])
    return packs.lookup_quota(
        pack, rows, scope, facts, allowed_revisions=set(rules), isolated=_isolated.get()
    )


def verify_original(store, actor, pid, pack, facts):
    """Verify the selected XLSX bytes again on preview and commit. Only reads authorized files."""
    if "quota" not in pack:
        return
    field = pack["quota"]["output_key"]
    fact = facts.get(field, {})
    if not fact.get("candidate_id") or fact.get("anchor_id") in (None, "decision"):
        return
    with store.tx() as db:
        access(db, actor, pid)
        source = db.execute(
            """SELECT source_id FROM v2_candidates WHERE project_id=? AND fact_key=? AND
               candidate_id=? AND extractor_version=?""",
            (pid, field, fact["candidate_id"], RULE),
        ).fetchone()
    if source:
        assets.download(store, actor, pid, source[0])


def _verify_anchor(db, pid, item):
    records = {r["id"]: r for r in assets.anchors(db, pid, item["revision_id"])}
    record = records.get(item["anchor_id"])
    header = records.get(item["header_anchor"])
    require(
        record
        and header
        and header["text_sha256"] == item["header_sha256"]
        and record["text_sha256"] == item["text_sha256"]
        and record["text"][item["start"] : item["end"]] == item["raw"]
        and record.get("sheet") == item["sheet"]
        and record.get("label") == item["label"]
        and any(
            c["ref"] == item["cell"] and c["value"] == item["raw"]
            for c in record["cells"]
        ),
        "表头、档位或单元格与核定记录不一致",
        409,
    )


def validate(db, project, pack, facts):
    """Re-evaluate after ALL staged changes, including changes to the lookup input."""
    if "quota" not in pack:
        return None
    output = pack["quota"]["output_key"]
    fact = facts.get(output, {})
    cid = fact.get("candidate_id")
    if not cid:
        return None
    row = db.execute(
        """SELECT c.*,s.origin_kind FROM v2_candidates c JOIN v2_sources s USING(project_id,source_id)
                WHERE c.project_id=? AND c.fact_key=? AND c.candidate_id=?""",
        (project["id"], output, cid),
    ).fetchone()
    require(row, "未找到定额候选", 409)
    if row["origin_kind"] != "standard":
        return None
    rules = _active(db, project, _files(db, project))
    scope = _scope(project)
    match = _lookup(pack, rules, scope, facts)
    chosen = next((r for r in match["items"] if r["candidate_id"] == cid), None)
    require(
        match["found"]
        and chosen
        and row["extractor_version"] == RULE
        and chosen["value"] == fact.get("value")
        and chosen["revision_id"] == fact.get("source_id") == row["source_id"]
        and chosen["anchor"] == fact.get("anchor_id")
        and chosen["unit"] == fact.get("unit")
        and digest(chosen["raw"].encode()) == row["quote_sha256"]
        and fact["state"] == "confirmed",
        "定额冲突、授权或档位已变化，请在技术标准中重新核定，或把本项改为待补",
        409,
    )
    _verify_anchor(db, project["id"], chosen)
    return {**chosen, "source_id": row["source_id"], "scope": scope, "method": "exact"}


def seal(ctx, ledger):
    item = validate(ctx.db, ctx.project, ledger["pack"], ledger["facts"])
    if not item:
        return
    ledger["quota"] = item
    ctx.db.execute(
        "INSERT INTO v2_ledger_rules VALUES(?,?,?)",
        (ctx.pid, ledger["version"], item["approval_id"]),
    )


def _decide(ctx, body, parsed):
    db, pid = ctx.db, ctx.pid
    sid = identifier(body.get("source_id"))
    files = _files(db, ctx.project)
    doc = next((f for f in files if f["source_id"] == sid), None)
    require(doc, "请使用本项目获准检索的当前版标准表", 409)
    reason = string(body.get("reason"), "核定说明", 800)
    active = _active(db, ctx.project, files)
    result = dict(source_id=sid, approval_id=None, actor=ctx.actor, reason=reason)
    if body["action"] == "revoke":
        require(sid in active, "核定记录已失效", 409)
        return result
    require(sid not in active, "请先撤销原核定", 409)
    scope = _scope(ctx.project)
    why = _reason(doc, scope)
    require(not why, why)
    require(body.get("nature") == scope["nature"], "项目性质不符")
    start = string(body.get("effective_from"), "生效日期", 10)
    end = string(body.get("effective_to", ""), "截止日期", 10, optional=True)
    try:
        require(
            date.fromisoformat(start)
            <= date.fromisoformat(scope["date"])
            <= (date.fromisoformat(end) if end else date.max),
            "项目基准日不在有效期",
        )
    except ValueError:
        raise Problem(422, "请填写有效日期") from None
    sheet = string(body.get("sheet"), "工作表", 128)
    pack = packs.load_pack(ctx.project["pack_id"])
    entries = assets.anchors(db, pid, sid)
    require(entries == parsed, "原件与表格摘录不匹配", 409)
    selected = next((s for s in _extract(entries, pack) if s["sheet"] == sheet), None)
    require(selected and not selected["issue"], "工作表无法完整取值，请核对表头、单位和数值行")
    aid = uid()
    rule = dict(
        **scope,
        approved=True,
        approved_by=ctx.actor,
        source_sha256=doc["sha256"],
        name=doc["name"],
        version=doc["version"],
        edition=doc["edition"],
        revision_id=sid,
        effective_from=start,
        effective_to=end,
        reason=reason,
        synthetic=_isolated.get(),
        approval_id=aid,
        rows=selected["rows"],
    )
    for row in rule["rows"]:
        cid = uid()
        row["candidate_id"] = cid
        locator = {
            k: row[k]
            for k in (
                "anchor_id",
                "cell",
                "sheet",
                "start",
                "end",
                "raw",
                "header_anchor",
            )
        }
        locator.update(approval_id=aid, edition=doc["edition"])
        db.execute(
            "INSERT INTO v2_candidates VALUES(?,?,?,?,?,?,?,?,?)",
            (
                pid,
                row["output_key"],
                cid,
                sid,
                encode(locator),
                digest(row["raw"].encode()),
                encode(row["value"]),
                row["unit"],
                RULE,
            ),
        )
    db.execute(
        """INSERT INTO v2_rule_approvals(project_id,approval_id,source_id,rule_code,rule_json,rule_sha256,expert_id)
                  VALUES(?,?,?,?,?,?,?)""",
        (pid, aid, sid, RULE, encode(rule), digest(rule), ctx.actor),
    )
    return {**result, "approval_id": aid}


def _replay(db, project, version):
    from .ledgers import read_ledger

    require(type(version) is int and version > 0, "请选择旧底账版本")
    pid = project["id"]
    ledger = read_ledger(db, pid, version)
    require(ledger and ledger.get("quota"), "本版没有冻结定额", 404)
    proof = ledger["quota"]
    sid = proof["source_id"]
    require(
        db.execute(
            "SELECT 1 FROM v2_ledger_rules WHERE project_id=? AND ledger_version=? AND approval_id=?",
            (pid, version, proof["approval_id"]),
        ).fetchone(),
        "缺少冻结规则",
        409,
    )
    _verify_anchor(db, pid, proof)
    rule = _rule(db, pid, sid, proof["approval_id"])
    match = _lookup(ledger["pack"], {sid: rule}, proof["scope"], ledger["facts"])
    require(
        match["found"]
        and any(
            i["candidate_id"] == proof["candidate_id"]
            and i["anchor_id"] == proof["anchor_id"]
            for i in match["items"]
        )
        and match["value"] == proof["value"] == ledger["facts"][match["field"]]["value"]
        and packs.calculate(ledger["pack"], ledger["facts"]) == ledger["calculation"],
        "原版定额或复算结果不一致",
        409,
    )
    return {**proof, "ledger_version": version, "calculation": ledger["calculation"]}


def query(store, actor, pid, body):
    from .ledgers import current_facts

    require(isinstance(body, dict), "定额请求错误")
    action = body.get("action", "lookup")
    if action in ("approve", "revoke"):
        parsed = None
        if action == "approve":
            with store.tx() as db:
                p = access(db, actor, pid, REVIEW)
                sid = identifier(body.get("source_id"))
                require(
                    any(f["source_id"] == sid for f in _files(db, p)),
                    "请选择当前授权的标准表",
                    409,
                )
            name, blob = assets.download(store, actor, pid, sid)
            parsed = assets.parse_source(name, blob, pack_id=p["pack_id"], extract=False)["anchors"]
        return store.command(
            actor, pid, "quota", body, lambda ctx: _decide(ctx, body, parsed), REVIEW
        )
    with store.tx() as db:
        project = access(db, actor, pid)
        if action == "replay":
            replayed = _replay(db, project, body.get("version"))
            assets.download(store, actor, pid, replayed["source_id"])
            return replayed
        require(action == "lookup", "不支持此操作")
        pack = packs.load_pack(project["pack_id"])
        scope = _scope(project)
        docs = _files(db, project)
        active = _active(db, project, docs)
        facts = current_facts(db, pid, pack)
        result = _lookup(pack, active, scope, facts)
        files = []
        for doc in docs:
            sid = doc["source_id"]
            approval = active.get(sid)
            sheets = _extract(assets.anchors(db, pid, sid), pack)
            files.append(
                dict(
                    source_id=sid,
                    name=doc["name"],
                    version=doc["version"],
                    edition=doc["edition"],
                    reason=_reason(doc, scope),
                    sheets=[
                        dict(sheet=s["sheet"], issue=s["issue"], count=len(s["rows"]))
                        for s in sheets
                    ],
                    approved_by=approval["approved_by"] if approval else None,
                )
            )
        versions = [
            r[0]
            for r in db.execute(
                """SELECT DISTINCT ledger_version FROM v2_ledger_rules JOIN v2_rule_approvals USING(project_id,approval_id) WHERE project_id=? AND rule_code=? ORDER BY ledger_version DESC""",
                (pid, RULE),
            )
        ]
        return dict(
            revision=project["revision"],
            files=files,
            result=result,
            scope=scope,
            versions=versions,
            input_key=pack["quota"]["input_key"],
            output_key=pack["quota"]["output_key"],
        )
