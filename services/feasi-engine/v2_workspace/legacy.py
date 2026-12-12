"""Offline synthetic v0.5 rehearsal. This command never accepts database or application paths."""
from __future__ import annotations

from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile

from . import assets, documents, ledgers, legacy_backup as vault
from .legacy_fixture import PILOT, OTHER, FORMULA, SCHEMA, fixture
from .packs import calculate, load_pack
from .storage import OWNER, Command, Problem, Store, access, digest, encode, migrate, require, uid

FIELDS = {
    "class_count": "classes",
    "students_per_class": "size",
    "above_ground_area_m2": "area",
    "land_area_m2": "land",
}
VERSION = "edu-one-ledger-1"


def mapped(pid, table, row_id, version=1):
    return digest([pid, table, row_id, version])[:32]


def _read(root, manifest, pid):
    vault.verify(root, manifest)
    with vault.read_only(root / vault.OLD) as db:
        project = dict(db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())

        def rows(table):
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM " + table + " WHERE project_id=? ORDER BY id", (pid,)
                )
            ]

        frozen = rows("project_ledgers")
        require(
            project.pop("current_ledger_version") == 1
            and len(frozen) == 1
            and frozen[0]["version"] == 1
            and project["pack_id"] == "pack-edu",
            "本演练只支持单版学校项目，其他项目保留旧副本",
            409,
        )
        ledger = frozen[0]
        facts = {
            r["fact_key"]: dict(
                value=json.loads(r["value_json"]),
                unit=r["unit"],
                status=r["status"],
                source_ref=json.loads(r["source_ref_json"]),
            )
            for r in rows("project_facts")
        }
        nodes = {
            r["node_key"]: dict(
                value=json.loads(r["value_json"]),
                unit=r["unit"],
                status=r["status"],
                formula_expr=r["formula_expr"],
            )
            for r in rows("project_nodes")
        }
        core = dict(project=project, facts=facts, nodes=nodes, tech_contract={}, basis_ids=[])
        require(
            ledger["ledger_sha256"] == digest(core)
            and facts == json.loads(ledger["facts_snapshot_json"])
            and nodes == json.loads(ledger["nodes_snapshot_json"])
            and not json.loads(ledger["tech_contract_json"])
            and not json.loads(ledger["basis_snapshot_json"]),
            "旧底账内容或指纹不一致",
            409,
        )
        require(
            set(nodes) == {"total_students"}
            and nodes["total_students"]["formula_expr"] == FORMULA
            and nodes["total_students"]["unit"] == "人"
            and all(r["rule_code"] == "R06" for r in rows("project_nodes")),
            "旧算式或单位未建立可复算映射",
            409,
        )
        files = []
        for source in rows("project_sources"):
            name = source["file_path"]
            require(
                source["kind"] == "client_file"
                and source["usage_policy"] == "FACT_ALLOWED"
                and name in manifest["files"]
                and name.startswith("assets/"),
                "原件用途或位置未核对",
                409,
            )
            blob = (root / name).read_bytes()
            require(digest(blob) == manifest["files"][name]["sha256"], "原件已变化", 409)
            parsed = assets.parse_source(source["title"], blob)
            files.append((source, blob, parsed))
        exports = rows("project_exports")
        for item in exports:
            require(
                manifest["files"].get(item["file_path"], {}).get("sha256") == item["sha256"],
                "历史制品已变化",
                409,
            )
        history = {
            table: [{"id": r["id"], "sha256": digest(r)} for r in rows(table)]
            for table in (
                "section_verdicts",
                "section_patches",
                "project_exports",
                "project_nodes",
                "project_ledgers",
            )
        }
        return dict(
            files=files,
            facts=rows("project_facts"),
            sections=rows("project_sections"),
            blocks=rows("section_blocks"),
            history=history,
            expected=nodes["total_students"]["value"],
            ledger=ledger["ledger_sha256"],
        )


def _facts(store, ctx, pack, old, created, pending):
    db, pid = ctx.db, ctx.pid
    choices = []
    for source, blob, parsed in old["files"]:
        sid = mapped(pid, "project_sources", source["id"])
        sha = digest(blob)
        if assets._save(store, pid, sha, blob):
            created.add(sha)
        db.execute(
            "INSERT INTO v2_sources VALUES(?,?,'client',?,?)", (pid, sid, source["title"], sha)
        )
        db.execute(
            "INSERT INTO v2_assets VALUES(?,?,?,1,?,?,?)",
            (pid, sid, source["title"], ctx.revision, encode(parsed["warnings"]), len(blob)),
        )
        db.executemany(
            "INSERT INTO v2_anchors VALUES(?,?,?,?)",
            ((pid, sid, a["id"], encode(a)) for a in parsed["anchors"]),
        )
        for entry in parsed["candidates"]:
            field = entry["field"]
            cid = mapped(
                pid,
                "candidate",
                [source["id"], field, entry["anchor_id"], entry["start"], entry["end"]],
            )
            loc = {
                k: v
                for k, v in entry.items()
                if k not in ("field", "value", "unit", "status", "conflict")
            }
            quote = entry["raw"]
            db.execute(
                "INSERT INTO v2_candidates VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    pid,
                    field,
                    cid,
                    sid,
                    encode(loc),
                    digest(quote.encode()),
                    encode(entry["value"]),
                    entry["unit"],
                    assets.EXTRACTOR,
                ),
            )
            choices.append((source["id"], entry, cid))
    for fact in old["facts"]:
        field = FIELDS.get(fact["fact_key"])
        if not field:
            pending.append(["project_facts", fact["id"], "旧字段未映射"])
            continue
        value = json.loads(fact["value_json"])
        unit = fact["unit"].replace("m²", "㎡")
        ref = json.loads(fact["source_ref_json"])
        state, cid, note = "missing", None, "原件或旧值待复核"
        if value is not None and unit == pack["fields"][field]["unit"]:
            matching = [
                c
                for key, e, c in choices
                if key == ref.get("source_id")
                and e["raw"] == ref.get("quote")
                and e["field"] == field
                and e["unit"] == unit
                and e["value"] == value
            ]
            if fact["source_type"] == "pack_default":
                source = mapped(pid, "pack", fact["id"])
                cid = mapped(pid, "project_facts", fact["id"])
                raw = encode(value)
                db.execute(
                    "INSERT INTO v2_sources VALUES(?,?,'pack',?,?)",
                    (pid, source, fact["id"], digest(fact)),
                )
                db.execute(
                    "INSERT INTO v2_candidates VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        field,
                        cid,
                        source,
                        encode(dict(raw=raw, anchor_id="legacy-default")),
                        digest(raw.encode()),
                        raw,
                        unit,
                        VERSION,
                    ),
                )
                state, note = "assumed", "旧默认值，仅供试算"
            elif (
                fact["source_type"] == "client_input"
                and fact["status"] == "CONFIRMED"
                and len(matching) == 1
            ):
                state, cid, note = "confirmed", matching[0], "旧确认值与本项目原件逐字匹配"
        if state != "confirmed":
            pending.append(["project_facts", fact["id"], note])
        db.execute(
            "INSERT INTO v2_fact_decisions VALUES(?,?,?,?,?,?)",
            (pid, field, ctx.revision, state, cid, note),
        )
    return ledgers.current_facts(db, pid, pack)


def _prose(ctx, pack, old, pending):
    original = documents.read_draft(ctx.db, ctx.pid)
    sections = {s["id"]: s for s in old["sections"]}
    by_section = {}
    require(
        all(
            s["canonical_section"] in {n["id"] for n in pack["sections"]}
            and s["ledger_version"] == 1
            for s in sections.values()
        ),
        "旧章节或底账版本无法映射",
        409,
    )
    for block in sorted(old["blocks"], key=lambda b: (b["sort_order"], b["id"])):
        require(block["section_id"] in sections, "发现跨项目或孤立段落", 409)
        name = sections[block["section_id"]]["canonical_section"]
        if block["block_type"] != "paragraph" or not block["rendered_text"].strip():
            pending.append(["section_blocks", block["id"], "保留在只读历史副本", digest(block)])
            continue
        bid = mapped(ctx.pid, "section_blocks", block["id"], block["version"])
        # Preserve all old prose as human-owned and stale. No silent rewrite or new approval.
        source = {
            "type": "paragraph",
            "attrs": {"blockId": bid, "owner": "human"},
            "content": [{"type": "text", "text": block["rendered_text"]}],
        }
        by_section.setdefault(name, []).append(
            documents.Block(
                bid, block["version"], "paragraph", encode(source), block["rendered_text"], True
            )
        )
    upgraded = tuple(
        replace(section, blocks=tuple(by_section[section.section_id]), status="stale")
        if section.section_id in by_section
        else section
        for section in original.sections
    )
    if upgraded != original.sections:
        documents._save(
            ctx, replace(original, draft_version=original.draft_version + 1, sections=upgraded)
        )
    verified = documents.read_draft(ctx.db, ctx.pid)
    for section in verified.sections:
        if section.section_id in by_section:
            require(section.blocks == tuple(by_section[section.section_id]), "段落、版本或顺序不一致", 409)
    return verified


def _transition(db, project, target, actor):
    pid, before = project["id"], project["writer"]
    require(
        (before, target)
        in {("legacy", "paused"), ("paused", "v2"), ("v2", "paused"), ("paused", "legacy")},
        "写入状态不允许直接切换",
        409,
    )
    require(
        db.execute(
            "UPDATE v2_work SET writer=? WHERE project_id=? AND writer=?", (target, pid, before)
        ).rowcount
        == 1,
        "写入状态已改变",
        409,
    )
    db.execute(
        "INSERT INTO v2_transitions(project_id,from_writer,to_writer,revision,actor) VALUES(?,?,?,?,?)",
        (pid, before, target, project["revision"], actor),
    )


class Migration:
    def __init__(self, store, actor, root, manifest):
        require(
            manifest["application"] == "v0.5-synthetic" and manifest["database"] == vault.OLD,
            "仅接受合成恢复演练副本",
        )
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(SCHEMA)
            ddl = [
                tuple(r)
                for r in db.execute(
                    "SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            require(digest(ddl) == manifest["ddl"], "旧结构与演练版不一致", 409)
        self.store, self.actor, self.root, self.manifest = store, actor, root, manifest
        self.script = digest(Path(__file__).read_bytes())

    def stage(self, pid):
        vault.verify(self.root, self.manifest)
        require(pid in (PILOT, OTHER) and pid in self.manifest["rows"], "不在合成项目清单")
        with vault.read_only(self.root / vault.OLD) as old:
            row = old.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        with self.store.tx(True) as db:
            require(
                db.execute("SELECT 1 FROM v2_accounts WHERE user=?", (self.actor,)).fetchone(),
                "演练负责人未配置",
                403,
            )
            prior = db.execute(
                "SELECT create_hash FROM v2_projects WHERE project_id=?", (pid,)
            ).fetchone()
            if prior:
                access(db, self.actor, pid, OWNER)
                require(prior[0] == digest(self.manifest), "不是同一批影子项目", 409)
                return
            db.execute(
                """INSERT INTO projects(id,name,region,industry,sub_industry,build_type,pack_id,space_id,owner_user)
                       VALUES(?,?,?,?,?,?,'edu-school',?,?)""",
                (
                    pid,
                    row["name"],
                    row["region"],
                    row["industry"],
                    row["sub_industry"],
                    row["build_type"],
                    pid,
                    self.actor,
                ),
            )
            db.execute("INSERT INTO v2_work VALUES(?,'legacy',0)", (pid,))
            db.execute(
                "INSERT INTO v2_projects VALUES(?,'','default',0,?,?,?)",
                (pid, self.actor, mapped(pid, "projects", pid), digest(self.manifest)),
            )
            db.execute("INSERT INTO v2_members VALUES(?,?,'owner')", (pid, self.actor))

    def _access(self, db, pid):
        project = access(db, self.actor, pid, OWNER)
        require(
            db.execute("SELECT create_hash FROM v2_projects WHERE project_id=?", (pid,)).fetchone()[
                0
            ]
            == digest(self.manifest),
            "演练批次不一致",
            409,
        )
        return project

    @staticmethod
    def _epoch(db, pid):
        return db.execute(
            "SELECT coalesce(max(id),0) FROM v2_transitions WHERE project_id=?", (pid,)
        ).fetchone()[0]

    def epoch(self, pid):
        with self.store.tx() as db:
            self._access(db, pid)
            return self._epoch(db, pid)

    def check_legacy_job(self, pid, issued):
        with self.store.tx(True) as db:
            project = self._access(db, pid)
            require(project["writer"] == "legacy" and self._epoch(db, pid) == issued, "旧任务已失效", 409)
            return True

    def pause(self, pid):
        with self.store.tx(True) as db:
            project = self._access(db, pid)
            if project["writer"] == "paused":
                return
            require(
                not db.execute(
                    "SELECT 1 FROM v2_jobs WHERE project_id=? AND status IN ('queued','running')",
                    (pid,),
                ).fetchone(),
                "请先取消或排空后台任务",
                409,
            )
            _transition(db, project, "paused", self.actor)

    def convert(self, pid):
        with self.store.tx() as db:
            self._access(db, pid)
        old = _read(self.root, self.manifest, pid)
        pack = load_pack("edu-school")
        created = set()
        try:
            with self.store.tx(True) as db:
                p = self._access(db, pid)
                migrate(db)
                prior = db.execute(
                    "SELECT result_json FROM v2_results WHERE project_id=? AND operation='legacy-import'",
                    (pid,),
                ).fetchone()
                if prior:
                    payload = json.loads(prior[0])
                    require(
                        p["writer"] == "v2"
                        and payload["script"] == self.script
                        and payload["version"] == VERSION,
                        "脚本或写入模式已变化，不可重复导入",
                        409,
                    )
                    ledger = ledgers.read_ledger(db, pid, 1)
                    draft = documents.read_draft(db, pid, payload["draft"])
                    require(
                        ledger
                        and draft
                        and ledger["sha256"] == payload["ledger_sha256"]
                        and draft.digest() == payload["draft_sha256"]
                        and old["ledger"] == payload["old_sha256"]
                        and ledger["pack"] == pack,
                        "迁移记录、规则或快照内容已改变",
                        409,
                    )
                    return payload
                require(p["writer"] == "paused" and p["revision"] == 0, "需要暂停写入且影子项目为空", 409)
                # The v2 writer is visible only after *all* comparisons and inserts commit.
                _transition(db, p, "v2", self.actor)
                db.execute(
                    "INSERT INTO v2_commands(project_id,work_revision,command_id,request_sha256,actor) VALUES(?,1,?,?,?)",
                    (
                        pid,
                        mapped(pid, "import", VERSION),
                        digest([self.manifest, self.script]),
                        self.actor,
                    ),
                )
                ctx = Command(db, {**p, "writer": "v2"}, self.actor, 1)
                pending = []
                facts = _facts(self.store, ctx, pack, old, created, pending)
                ledgers.freeze(ctx, pack, facts, "合成迁移试算，原审批不继承")
                ledger = ledgers.read_ledger(db, pid)
                recalculated = calculate(ledger["pack"], ledger["facts"])
                seats = recalculated["values"]["seats"]
                require(
                    recalculated == ledger["calculation"]
                    and seats == old["expected"]
                    and seats is not None,
                    "旧版与新版学位数复算不一致",
                    409,
                )
                draft = _prose(ctx, pack, old, pending)
                result = dict(
                    revision=1,
                    version=VERSION,
                    script=self.script,
                    batch=self.manifest["batch"],
                    state="verified",
                    history=old["history"],
                    old_sha256=old["ledger"],
                    ledger_sha256=ledger["sha256"],
                    draft=draft.draft_version,
                    draft_sha256=draft.digest(),
                    pending=pending,
                    seats=seats,
                    blocks=[
                        dict(
                            old=b["id"],
                            version=b["version"],
                            locked=b["locked"],
                            owner=b["owner"],
                            new=mapped(pid, "section_blocks", b["id"], b["version"])
                            if b["block_type"] == "paragraph" and b["rendered_text"].strip()
                            else None,
                        )
                        for b in old["blocks"]
                    ],
                )
                db.execute(
                    "INSERT INTO v2_results VALUES(?,1,'legacy-import',?)", (pid, encode(result))
                )
                require(not db.execute("PRAGMA foreign_key_check").fetchone(), "影子项目存在无效引用", 409)
                return result
        except BaseException:
            for sha in created:
                assets._cleanup(self.store, pid, sha)
            raise

    def rollback(self, pid):
        with self.store.tx(True) as db:
            project = self._access(db, pid)
            require(project["writer"] == "paused", "回退前请先停写", 409)
            require(
                not db.execute(
                    """SELECT 1 FROM v2_commands c LEFT JOIN v2_results r USING(project_id, work_revision)
                    WHERE c.project_id=? AND (c.work_revision>1 OR r.operation IS NULL OR r.operation!='legacy-import')""",
                    (pid,),
                ).fetchone(),
                "已存在新版写入，请先备份并验证反向转换。项目保持只读",
                409,
            )
            _transition(db, project, "legacy", self.actor)

    def rescue(self, pid, bundle, target, secret):
        with self.store.tx() as db:
            project = self._access(db, pid)
            require(project["writer"] == "paused", "恢复演练必须先停写", 409)
        vault.backup(self.store.root, bundle, secret, database=vault.NEW)
        info = vault.restore(bundle, target, secret)
        restored = Store(target)
        with restored.tx() as db:
            require(self._access(db, pid) == project, "恢复后写入状态不一致", 409)
            ledger = ledgers.read_ledger(db, pid)
            require(
                ledger and calculate(ledger["pack"], ledger["facts"]) == ledger["calculation"],
                "新版复算未通过",
                409,
            )
            require(
                documents.read_draft(db, pid).ledger_sha256 == ledger["sha256"], "恢复后稿件底账不一致", 409
            )
        return info


def _probe(drill, pid):
    """Probe the actual revision trigger in a savepoint. Never leave a test command."""
    epoch = drill.epoch(pid)
    try:
        old = drill.check_legacy_job(pid, epoch)
    except Problem as exc:
        if exc.status != 409:
            raise
        old = False
    with drill.store.tx(True) as db:
        p = drill._access(db, pid)
        db.execute("SAVEPOINT probe")
        try:
            db.execute(
                "INSERT INTO v2_commands(project_id,work_revision,command_id,request_sha256,actor) VALUES(?,?,?,?,?)",
                (pid, p["revision"] + 1, uid(), digest("probe"), drill.actor),
            )
            new = True
        except sqlite3.IntegrityError as exc:
            if "writer inactive" not in str(exc):
                raise
            new = False
        finally:
            db.execute("ROLLBACK TO probe")
            db.execute("RELEASE probe")
    return dict(stage=p["writer"], legacy=old, v2=new)


def exercise(stages=("v2", "paused", "legacy"), pending_v2_job=True, committed_v2_writes=0):
    """Run a delayed command through the real store, without loading a remote worker."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    require(
        tuple(stages) == ("v2", "paused", "legacy")
        and type(pending_v2_job) is bool
        and type(committed_v2_writes) is int
        and committed_v2_writes in (0, 1),
        "不支持的演练步骤",
    )
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        secret = vault.key()
        with closing(fixture(root / "old")):
            vault.backup(root / "old", root / "backup", secret)
        manifest = vault.restore(root / "backup", root / "restored", secret)
        store = Store(root / "shadow")
        store.create_user("owner", uid(), first=True)
        drill = Migration(store, "owner", root / "restored", manifest)
        drill.stage(PILOT)
        drill.pause(PILOT)
        imported = drill.convert(PILOT)
        service = ledgers.LedgerService(store)
        revision = imported["revision"]
        if committed_v2_writes:
            service.lock(
                "owner",
                PILOT,
                "classes",
                dict(command_id=uid(), locked=True, expected_revision=revision),
            )
            revision += 1
        ready, resume = Event(), Event()

        def delayed():
            job = dict(command_id=uid(), locked=True, expected_revision=revision)
            ready.set()
            require(resume.wait(15), "演练超时")
            try:
                service.lock("owner", PILOT, "size", job)
            except Problem as exc:
                if exc.status != 409:
                    raise
                return False
            return True

        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(delayed) if pending_v2_job else None
            try:
                if job:
                    require(ready.wait(5), "演练任务未就绪")
                probes = [_probe(drill, PILOT)]
                drill.pause(PILOT)
                probes.append(_probe(drill, PILOT))
                if committed_v2_writes:
                    drill.rescue(PILOT, root / "v2-backup", root / "v2-restore", vault.key())
                    try:
                        drill.rollback(PILOT)
                    except Problem as exc:
                        if exc.status != 409:
                            raise
                    else:
                        raise RuntimeError("已有新版写入却恢复了旧写入口")
                else:
                    drill.rollback(PILOT)
                probes.append(_probe(drill, PILOT))
            finally:
                resume.set()
            late = job.result() if job else False
        with store.tx() as db:
            phases = [
                r[0]
                for r in db.execute(
                    "SELECT to_writer FROM v2_transitions WHERE project_id=? ORDER BY id", (PILOT,)
                )
            ]
            reports = json.loads(
                db.execute(
                    "SELECT result_json FROM v2_results WHERE project_id=? AND work_revision=1",
                    (PILOT,),
                ).fetchone()[0]
            )
            retained = (
                reports == imported
                and ledgers.read_ledger(db, PILOT, 1)["sha256"] == imported["ledger_sha256"]
                and documents.read_draft(db, PILOT, imported["draft"]).digest()
                == imported["draft_sha256"]
                and drill._access(db, PILOT)["revision"] == revision
                and phases
                == (["paused", "v2", "paused"] + ([] if committed_v2_writes else ["legacy"]))
            )
            late = late or "size" in ledgers.list_locks(db, PILOT)
        old = _read(drill.root, manifest, PILOT)
        readable = (
            old["ledger"] == imported["old_sha256"]
            and old["history"] == imported["history"]
            and any(b["rendered_text"].strip() for b in old["blocks"])
        )
        return dict(
            dual_write=any(p["legacy"] and p["v2"] for p in probes),
            late_job_committed=late,
            old_snapshot_readable=readable,
            history_preserved=retained,
            transitions=phases,
            permissions=probes,
            seats=imported["seats"],
            files=len(manifest["files"]),
            sqlite=manifest["sqlite"],
            ddl=manifest["ddl"],
            script=imported["script"],
            pending=len(imported["pending"]),
        )


def main():
    import argparse

    argparse.ArgumentParser(description=__doc__).parse_args()
    no_change = exercise()
    changed = exercise(committed_v2_writes=1)
    for result in (no_change, changed):
        require(
            result["history_preserved"]
            and result["old_snapshot_readable"]
            and not result["dual_write"]
            and not result["late_job_committed"],
            "演练校验失败",
        )
    print(
        json.dumps(
            {"no_new_writes": no_change, "with_new_writes": changed}, ensure_ascii=False, indent=2
        )
    )


if __name__ == "__main__":
    main()
