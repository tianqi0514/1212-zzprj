"""Isolated business scenarios. Each invocation builds a distinct project and SQLite database."""
from __future__ import annotations
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from tempfile import TemporaryDirectory
from threading import Thread

from . import assets, documents, release, validation
from .httpd import COOKIE, Server
from .jobs import JobService
from .ledgers import read_ledger
from .storage import Problem, encode, uid
from .test_jobs import Fake
from .test_release import Scenario
from .test_packs import SCENARIO


def ensure(value, label):
    if not value:
        raise AssertionError(label)


def snapshot(app):
    current = app.get()
    return dict(ledger_sha256=current.ledger["sha256"], draft_sha256=current.draft.digest())


def document(app, sid):
    return next(s for s in app.get().draft.sections if s.section_id == sid)


def edit(app, sid, nodes):
    body = app.command(
        draft_version=app.get().draft.draft_version, content={"type": "doc", "content": nodes}
    )

    def action(ctx):
        draft = documents.edit_section(ctx, app.pack, read_ledger(ctx.db, ctx.pid), sid, body)
        return {"draft_version": draft.draft_version}

    return app.store.command(app.author, app.pid, "edit", body, action)


def queue(app, kind="write", sid=None, *, scope="pilot", gateway=None, context_loader=None):
    worker = JobService(app.store, gateway=gateway, isolated=True, context_loader=context_loader)
    result = worker.submit(app.author, app.pid, app.command(kind=kind, scope=scope, section_id=sid))
    for _ in range(100):
        if not worker.run_once():
            break
    else:
        raise AssertionError("任务没有结束")
    return worker.get(app.author, app.pid, result["job_id"])


def mutations(app):
    with app.store.tx() as db:
        return db.execute("SELECT count(*) FROM v2_commands WHERE project_id=?", (app.pid,)).fetchone()[
            0
        ]


@contextmanager
def http_client(app):
    server = Server(app.store)
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()

    def request(token, path, body=None):
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=8)
        try:
            client.request(
                "GET" if body is None else "POST",
                "/v2/projects/" + app.pid + "/" + path,
                None if body is None else encode(body).encode(),
                {
                    "Cookie": COOKIE + "=" + token,
                    "X-Workbench": "v2",
                    "Content-Type": "application/json",
                },
            )
            response = client.getresponse()
            data = response.read()
            if response.headers.get_content_type() == "application/json":
                data = json.loads(data)
            return response.status, data
        finally:
            client.close()

    try:
        yield request
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def account(app, user, role=None):
    password = uid()
    app.store.create_user(user, password)
    if role:
        app.store.membership(app.author, app.pid, app.command(user=user, role=role))
    return app.store.login(user, password)


def isolation(app, args):
    ensure(args["target"] == "project-B", "不支持的隔离项目")
    outsider = account(app, args["actor"])
    elsewhere = app.store.create_project("synthetic-review", dict(command_id=uid(), name="A"), app.pack)
    app.store.membership(
        "synthetic-review",
        elsewhere["id"],
        dict(command_id=uid(), expected_revision=0, user=args["actor"], role="reader"),
    )
    token = account(app, "authorized", "reader")
    upload = assets.ingest(
        app.store, app.author, app.pid, app.command(kind="client"), "test.txt", "合成资料".encode()
    )
    app.seed()
    job = queue(app, "write", "sec.03", gateway=Fake(app.pid))
    ensure(job["tasks"][0]["candidate"], "需要真实待处理建议")
    export = app.publish("review")
    paths = {
        "block": "drafts/1",
        "file": "sources/" + upload["source_id"] + "/file",
        "patch": "jobs/" + job["id"],
        "job": "jobs/" + job["id"] + "/events",
        "export": "exports/" + export["export_id"] + "/file",
    }
    statuses = []
    leaked = 0
    with http_client(app) as get:
        for resource in args["resources"]:
            path = paths[resource]
            status, positive = get(token, path)
            ensure(status == 200 and positive, "授权资源必须可读")
            if resource == "patch":
                ensure(positive["tasks"][0]["candidate"], "授权建议必须存在")
            status, data = get(outsider, path)
            statuses.append(status)
            if (
                status != 404
                or not isinstance(data, dict)
                or set(data) - {"request_id", "message", "details"}
                or data.get("details")
            ):
                leaked += 1
    return dict(denied=bool(statuses) and all(s == 404 for s in statuses), records_returned=leaked)


def school_seed(app):
    changes = [
        dict(field=k, value=v, state=SCENARIO["states"][k]) for k, v in SCENARIO["inputs"].items()
    ]
    proposal = app.command(changes=changes)
    preview = app.service.simulate(app.author, app.pid, proposal)
    state = app.service.commit(
        app.author,
        app.pid,
        {
            **proposal,
            "preview": preview["preview"],
            "expires": preview["expires"],
            "note": "合成任务书，建安单价为假设",
        },
    )
    app.service.confirm(app.author, app.pid, app.command(ledger_sha256=state["sha256"]))
    ensure(state["version"] == SCENARIO["ledger_version"], "底账初始版本不符")


def run_case(case):
    data, action = case["input"], case["action"]
    with TemporaryDirectory() as directory:
        app = Scenario(directory)
        if action == "read_other_project":
            result = isolation(app, data)
            return result, snapshot(app)
        if action in ("repeat_approval", "sign_without_role"):
            app.seed(complete=True)
            app.write_book()
            app.attest("complete")
            app.attest("review")
        else:
            school_seed(app)
        if action == "preview_cancel":
            original = mutations(app)
            prior = snapshot(app)
            preview = app.service.simulate(
                app.author,
                app.pid,
                app.command(changes=[{"field": k, "value": v} for k, v in data.items()]),
            )
            now = app.get().ledger
            ensure(snapshot(app) == prior, "试算污染账本或稿件")
            result = dict(
                preview_seats=preview["after"]["values"]["seats"],
                ledger_version=now["version"],
                stored_seats=now["calculation"]["values"]["seats"],
                mutations=mutations(app) - original,
            )
        elif action == "confirm_regenerate":
            sid = data["regenerate"]
            key = data["locked_block"]
            edit(
                app,
                sid,
                [
                    *[json.loads(b.source) for b in document(app, sid).blocks],
                    {
                        "type": "paragraph",
                        "attrs": {"blockId": key},
                        "content": [{"type": "text", "text": "总工保留意见，需核对场地条件。"}],
                    },
                ],
            )

            def original():
                return next(b for b in document(app, sid).blocks if b.block_id == key)

            before = original()
            app.set_values({"classes": data["classes"]})
            job = queue(app, sid=sid, gateway=Fake(app.pid))
            suggestion = next(t for t in job["tasks"] if t["section_id"] == sid)
            after = original()
            output = suggestion["candidate"]
            ensure(output and suggestion["recalculated"], "没有生成可核对的建议")
            ensure(json.loads(before.source) in output["content"], "新建议覆盖了人工节点")
            now = app.get().ledger
            classes = next(b for b in document(app, sid).blocks if '"field":"classes"' in b.source)
            ensure(str(data["classes"]) + " 班" in classes.rendered, "重生成后数字回退")
            result = dict(
                ledger_version=now["version"],
                **now["calculation"]["values"],
                locked_unchanged=before.source == after.source and before.rendered == after.rendered,
                pending_patch=suggestion["status"] == "candidate" and app.get().pending > 0,
                recheck_risk=document(app, "sec.09").status in ("review", "stale")
            )
        elif action == "accept_after_human_edit":
            token = account(app, "coauthor", "editor")
            sid = "sec.03"
            job = queue(app, sid=sid, gateway=Fake(app.pid))
            ensure(job["tasks"][0]["status"] == "candidate", "缺少基线建议")
            current = document(app, sid)
            ensure(current.blocks[0].version == data["patch_base"], "补丁基准版本错误")
            nodes = [json.loads(b.source) for b in current.blocks]
            nodes[0]["content"].append({"type": "text", "text": "这是人工保留的另一版意见。"})
            edit(app, sid, nodes)
            saved = document(app, sid)
            ensure(saved.blocks[0].version == data["current_block"], "人工修订未推进块版本")
            with http_client(app) as post:
                status, _ = post(
                    token,
                    "jobs/" + job["id"] + "/accept",
                    app.command(section_id=sid, draft_version=app.get().draft.draft_version),
                )
            result = dict(http=status, preserve_human=saved == document(app, sid))
        elif action in ("generate_empty", "generate_failed"):
            before = app.get().draft.digest()
            fake = Fake(app.pid)
            blocks = data.get(
                "blocks", [{"type": "paragraph", "content": [{"type": "text", "text": "采用99班。"}]}]
            )
            fake.action = lambda: encode({"type": "doc", "content": blocks})
            job = queue(app, sid="sec.03", gateway=fake)
            task = job["tasks"][0]
            if data.get("repairs_exhausted"):
                ensure(len(fake.calls) == 4 and fake.calls[-1][0] == "strong", "没有完成修复与升级")
            eligible = validation.can_promote(blocks, data.get("errors", []), data["requested"])
            ensure(not eligible and task["status"] == "manual" and not task["candidate"], "问题稿未转人工")
            now = app.get()
            result = dict(
                promote=eligible or now.draft.digest() != before,
                retain_last_good=now.draft.digest() == before,
                final_allowed=not now.check("final"),
            )
        elif action == "repeat_approval":
            body = app.stamp(action="approve", reason="合成回放，审批幂等")
            ensure(data["same_key"] and data["identical_payload"], "本适配器只接受同键同请求")
            initial = mutations(app)
            results = [
                release.decide(app.store, "synthetic-approve", app.pid, body)
                for _ in range(data["attempts"])
            ]
            ensure(all(value == results[0] for value in results), "重复审批响应不一致")
            result = dict(commits=mutations(app) - initial)
        elif action == "sign_without_role":
            ensure(data["actor"] == "dsh-owner" and data["business_approver"] is False, "本场景需无批准权")
            ensure(app.store.projects(app.author)[0]["role"] == "owner", "需要项目所有者角色")
            initial = mutations(app)
            try:
                release.decide(
                    app.store, app.author, app.pid, app.stamp(action="approve", reason="越权检查")
                )
                denied = False
            except Problem as exc:
                denied = exc.status == 403
            result = dict(denied=denied, mutations=mutations(app) - initial)
        else:
            raise ValueError("未知业务操作")
        return result, snapshot(app)
