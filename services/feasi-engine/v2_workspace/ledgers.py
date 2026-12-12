"""Read-only simulations and versioned fact decisions. All values are recomputed at commit."""
from __future__ import annotations
import hashlib
import hmac
import json
import time
import secrets

from . import assets, documents, quota, curation
from .packs import calculate, impact, load_pack
from .storage import (
    WRITE,
    Problem,
    access,
    digest,
    encode,
    identifier,
    require,
    string,
    uid,
)


def read_ledger(db, pid, version=None):
    query = "SELECT * FROM v2_ledgers WHERE project_id=?"
    row = (
        db.execute(query + " ORDER BY ledger_version DESC LIMIT 1", (pid,)).fetchone()
        if version is None
        else db.execute(query + " AND ledger_version=?", (pid, version)).fetchone()
    )
    if row is None:
        return None
    snap = json.loads(row["snapshot_json"])
    require(
        snap["version"] == row["ledger_version"]
        and snap["input_sha256"] == row["input_sha256"]
        and digest(snap) == row["ledger_sha256"]
        and snap["project_id"] == pid,
        "底账摘要失配，已阻止读取",
        409,
    )
    return {**snap, "sha256": row["ledger_sha256"]}


def current_facts(db, pid, pack):
    result = {
        k: {"state": "missing", "value": None, "unit": spec["unit"]}
        for k, spec in pack["fields"].items()
    }
    rows = db.execute(
        """SELECT d.*,c.source_id,c.locator,c.value_json,c.unit,c.quote_sha256
    FROM v2_fact_decisions d LEFT JOIN v2_candidates c USING(project_id,fact_key,candidate_id)
    WHERE d.project_id=? AND d.work_revision=(SELECT max(x.work_revision) FROM v2_fact_decisions x
    WHERE x.fact_key=d.fact_key AND x.project_id=d.project_id)""",
        (pid,),
    )
    for r in rows:
        k = r["fact_key"]
        if k not in result:
            continue
        result[k].update(state=r["state"], note=r["note"])
        if r["candidate_id"]:
            locator = json.loads(r["locator"])
            result[k].update(
                value=json.loads(r["value_json"]),
                unit=r["unit"],
                candidate_id=r["candidate_id"],
                source_id=r["source_id"],
                anchor_id=locator.get("anchor_id"),
                quote_sha256=r["quote_sha256"],
            )
    return result


def manifest(db, project, pack):
    evidence = [
        list(r)
        for r in db.execute(
            """SELECT source_id,source_sha256 FROM v2_sources
                 WHERE project_id=? AND origin_kind!='decision' ORDER BY source_id""",
            (project["id"],),
        )
    ]
    return digest(
        {
            "project": {
                k: project[k]
                for k in ("id", "region", "stage", "build_type", "baseline", "template")
            },
            **quota.binding(db, project["id"]),
            **curation.binding(db, project["id"]),
            "industry": pack,
            "sources": evidence,
            "compiler": "workbench/1",
        }
    )


def _contracts(ledger):
    """Each snapshot can be rehashed independently against a retained immutable ledger."""
    identity = {"project_id": ledger["project_id"], "version": ledger["version"]}
    facts = {**identity, "facts": ledger["facts"], "calculation": ledger["calculation"]}
    outline = {**identity, "sections": ledger["pack"]["sections"],
               "manifest": ledger["manifest_sha256"]}
    return {key: {"snapshot": snap, "sha256": digest(snap)}
            for key, snap in (("facts", facts), ("outline", outline))}


def contract(db, pid):
    row = db.execute(
        "SELECT * FROM v2_contracts WHERE project_id=? ORDER BY work_revision DESC LIMIT 1",
        (pid,),
    ).fetchone()
    if not row:
        return None
    body = json.loads(row["body"])
    ledger = read_ledger(db, pid, row["ledger_version"])
    require(
        ledger and digest(body) == row["sha256"]
        and body.get("ledger") == ledger["sha256"]
        and body.get("input") == ledger["input_sha256"]
        and body.get("sections") == ledger["pack"]["sections"]
        and (("contracts" not in body and "revision" not in body)
             or (body.get("revision") == row["work_revision"]
                 and body.get("state") == row["state"]
                 and body.get("contracts") == _contracts(ledger))),
        "项目数据或章节确认记录不完整，请核对原始备份", 409,
    )
    return {
        "revision": row["work_revision"],
        "ledger_version": row["ledger_version"],
        "state": row["state"],
        "sha256": row["sha256"],
        "body": body,
    }


def list_locks(db, pid):
    return dict(
        db.execute("SELECT field,actor FROM v2_locks WHERE project_id=?", (pid,))
    )


def freeze(ctx, pack, facts, note):
    db, pid = ctx.db, ctx.pid
    previous = read_ledger(db, pid)
    version = previous["version"] + 1 if previous else 1
    calculation = calculate(pack, facts)
    manifest_hash = manifest(db, ctx.project, pack)
    value_hash = digest(facts)
    require(
        previous is None
        or previous["input_sha256"] != value_hash
        or previous["manifest_sha256"] != manifest_hash,
        "本版已发布，无新变化",
        409,
    )
    ledger = {
        "project_id": pid,
        "version": version,
        "facts": facts,
        "calculation": calculation,
        "manifest_sha256": manifest_hash,
        "input_sha256": value_hash,
        "actor": ctx.actor,
        "note": note,
        "pack": pack,
        "work_revision": ctx.revision,
    }
    quota.seal(ctx, ledger)
    curation.seal(ctx, ledger)
    sha = digest(ledger)
    db.execute(
        "INSERT INTO v2_ledgers VALUES(?,?,?,?,?,?)",
        (pid, version, ctx.revision, sha, value_hash, encode(ledger)),
    )
    ledger["sha256"] = sha
    draft = documents.rebase(ctx, pack, ledger)
    return {"version": version, "sha256": sha, "draft_version": draft.draft_version}


def _proposal(db, project, pack, changes):
    pid = project["id"]
    facts = current_facts(db, pid, pack)
    require(
        isinstance(changes, list) and len(changes) <= len(pack["fields"]), "调整项格式不正确"
    )
    locks = list_locks(db, pid)
    selected = {}
    for change in changes:
        require(isinstance(change, dict), "调整项格式无效")
        field = identifier(change.get("field"))
        require(field in pack["fields"] and field not in selected, "请逐项调整原始输入")
        require(field not in locks, "该字段已锁定，需先解锁", 409)
        state = change.get("state", "confirmed")
        require(state in ("confirmed", "assumed", "missing"), "取值状态无效")
        entry = {"unit": pack["fields"][field]["unit"], "state": state, "value": None}
        candidate = change.get("candidate_id")
        if state == "missing":
            require(not candidate and change.get("value") is None, "待补项目不能带值")
        elif candidate:
            row = db.execute(
                """SELECT c.*,s.origin_kind FROM v2_candidates c JOIN v2_sources s
                USING(project_id,source_id) WHERE c.project_id=? AND c.fact_key=? AND c.candidate_id=?""",
                (pid, field, identifier(candidate)),
            ).fetchone()
            require(row, "找不到所选出处", 404)
            if row["origin_kind"] != "decision":
                require(
                    assets.is_current(db, pid, row["source_id"]), "原件已更新，请核对新版本", 409
                )
            require(
                row["origin_kind"] not in ("pack", "report") or state == "assumed",
                "参考资料仅用于试算",
            )
            entry.update(
                candidate_id=candidate,
                value=json.loads(row["value_json"]),
                unit=row["unit"],
                source_id=row["source_id"],
                anchor_id=json.loads(row["locator"]).get("anchor_id"),
            )
            require(change.get("value", entry["value"]) == entry["value"], "候选值与原件不一致")
        else:
            entry.update(value=change.get("value"))
            require(type(entry["value"]) in (float, int), "请输入数字")
        selected[field] = entry
        facts[field] = entry
    quota.validate(db, project, pack, facts)
    return facts, selected


def save_decisions(ctx, selected, note):
    db, pid = ctx.db, ctx.pid
    for field, entry in selected.items():
        candidate = entry.get("candidate_id")
        if not candidate and entry["state"] != "missing":
            source, candidate = uid(), uid()
            proof = {
                "actor": ctx.actor,
                "field": field,
                "value": entry["value"],
                "unit": entry["unit"],
                "note": note,
                "revision": ctx.revision,
            }
            db.execute(
                "INSERT INTO v2_sources VALUES(?,?,?,?,?)",
                (pid, source, "decision", encode(proof), digest(proof)),
            )
            db.execute(
                "INSERT INTO v2_candidates VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    pid,
                    field,
                    candidate,
                    source,
                    encode({"anchor_id": "decision", "raw": note}),
                    digest(note.encode()),
                    encode(entry["value"]),
                    entry["unit"],
                    "human/1",
                ),
            )
        db.execute(
            "INSERT INTO v2_fact_decisions VALUES(?,?,?,?,?,?)",
            (pid, field, ctx.revision, entry["state"], candidate, note),
        )


class LedgerService:
    def __init__(self, store):
        self.store = store
        self.key = secrets.token_bytes(32)

    def _preview(self, db, actor, project, changes, expires):
        pack = load_pack(project["pack_id"])
        pid = project["id"]
        prior = read_ledger(db, pid)
        facts, selected = _proposal(db, project, pack, changes)
        quota.verify_original(self.store, actor, pid, pack, facts)
        after = calculate(pack, facts)
        before = prior["calculation"] if prior else calculate(pack, {})
        changed = [
            k
            for k, v in after["values"].items()
            if v != before["values"].get(k)
            or before["states"].get(k) != after["states"].get(k)
        ]
        affected = sorted({*changed, *selected})
        effects = documents.change_index(pack, affected, documents.read_draft(db, pid))
        value = {
            "revision": project["revision"],
            "base_ledger": prior["version"] if prior else 0,
            "before": before,
            "after": after,
            "effects": effects,
            "changed": changed,
            "expires": expires,
            "proposed": selected,
            "manifest": manifest(db, project, pack),
        }
        signature = hmac.new(
            self.key, encode([pid, actor, value]).encode(), hashlib.sha256
        ).hexdigest()
        return {**value, "preview": signature}

    def simulate(self, user, pid, body):
        with self.store.tx() as db:
            p = access(db, user, pid)
            require(p["revision"] == body.get("expected_revision"), "项目已更新，请刷新试算", 409)
            return self._preview(
                db, user, p, body.get("changes", []), int(time.time()) + 900
            )

    def commit(self, user, pid, body, *, publish=True):
        def execute(ctx):
            expires = body.get("expires")
            require(type(expires) is int and expires > time.time(), "预览已过期，请重新试算", 410)
            preview = self._preview(
                ctx.db, user, ctx.project, body.get("changes", []), expires
            )
            require(
                isinstance(body.get("preview"), str)
                and hmac.compare_digest(
                    body["preview"].encode(), preview["preview"].encode()
                ),
                "预览内容已变，请重新试算",
                409,
            )
            note = string(body.get("note"), "决策依据", 800)
            pack = load_pack(ctx.project["pack_id"])
            save_decisions(ctx, preview["proposed"], note)
            if not publish:
                return {"changes": list(preview["proposed"])}
            return freeze(ctx, pack, current_facts(ctx.db, pid, pack), note)

        return self.store.command(
            user, pid, "ledgers" if publish else "decisions", body, execute
        )

    def lock(self, user, pid, field, body):
        def execute(ctx):
            require(
                field in load_pack(ctx.project["pack_id"])["fields"]
                and type(body.get("locked")) is bool,
                "请选择需要保护的数据",
            )
            existing = list_locks(ctx.db, pid).get(field)
            require(
                not existing or existing == user or ctx.project["role"] == "owner",
                "请联系锁定人或负责人",
                403,
            )
            if not body["locked"]:
                ctx.db.execute(
                    "DELETE FROM v2_locks WHERE project_id=? AND field=?", (pid, field)
                )
            elif not existing:
                ctx.db.execute("INSERT INTO v2_locks VALUES(?,?,?)", (pid, field, user))
            return {"field": field, "locked": body["locked"]}

        return self.store.command(user, pid, "locks/" + field, body, execute)

    def confirm(self, user, pid, body):
        def execute(ctx):
            ledger = read_ledger(ctx.db, pid)
            pack = load_pack(ctx.project["pack_id"])
            require(
                ledger and ledger["sha256"] == body.get("ledger_sha256"),
                "底账已变化，请重新核对",
                409,
            )
            revoke = body.get("revoke", False)
            require(type(revoke) is bool, "确认操作无效")
            if not revoke:
                require(
                    digest(current_facts(ctx.db, pid, pack)) == ledger["input_sha256"]
                    and manifest(ctx.db, ctx.project, pack)
                    == ledger["manifest_sha256"],
                    "材料或取值已变化，请先发布底账",
                    409,
                )
            binding = {
                "revision": ctx.revision,
                "state": "revoked" if revoke else "confirmed",
                "contracts": _contracts(ledger),
                "ledger": ledger["sha256"],
                "input": ledger["input_sha256"],
                "sections": pack["sections"],
                "actor": user,
            }
            sha = digest(binding)
            state = "revoked" if revoke else "confirmed"
            ctx.db.execute(
                "INSERT INTO v2_contracts VALUES(?,?,?,?,?,?)",
                (pid, ctx.revision, ledger["version"], encode(binding), sha, state),
            )
            return {"sha256": sha, "state": state}

        return self.store.command(user, pid, "contracts", body, execute)
