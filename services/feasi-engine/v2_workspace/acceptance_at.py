"""Independent scheme-C probes. Fake response and counter are used only by isolated workers."""
from dataclasses import replace
from io import BytesIO
import json
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from v2_harness.context import LIMITS, TOTAL, SectionInput, Snippet, ContextError, plan_section
from . import assets, documents, library
from .acceptance_flow import Scenario, Fake, edit, ensure, queue, school_seed, snapshot
from .jobs_model import Bundle
from .packs import review_floor
from .test_packs import SCENARIO


def budget(_output):
    def plan(source):
        return plan_section(source, count_tokens=lambda pair: sum(8 + len(m.content) for m in pair) + 5)

    text = "仅用于合成回放，必须保留整条原文。" * 240
    source = SectionInput(
        "synthetic",
        1,
        "a" * 64,
        "sec.03",
        "补写",
        "隔离写作宪章",
        "36 班",
        "仅引用底账",
        ("c1",),
        (Snippet("c1", text),),
    )
    first = plan(source)
    second = plan(replace(source, evidence=(Snippet("e1", "另一组证据"),)))

    def prefix(request):
        return request.messages[0], request.messages[1].content.splitlines()[:2]

    refused = False
    try:
        plan(replace(source, clauses=(Snippet("c1", text * 2),)))
    except ContextError as exc:
        refused = exc.slot == "clauses" and exc.reason == "over_limit"
    return (
        dict(
            budget=TOTAL,
            allocated=sum(LIMITS.values()),
            reserved=first.reserved_tokens,
            within_limit=first.input_tokens + first.reserved_tokens <= TOTAL,
            prefix_stable=prefix(first) == prefix(second)
            and first.request_sha256 != second.request_sha256,
            clause_complete=json.loads(first.messages[1].content.splitlines()[2])["text"] == text,
            oversized_rejected=refused,
        ),
        dict(counter="合成计数器，角色框架 8/条，请求固定 5", tokens=first.input_tokens),
    )


def ordered(job):
    events = {(e["section_id"], e["status"]): e["seq"] for e in job["events"]}
    tasks = {t["section_id"]: t for t in job["tasks"]}
    return job["status"] == "completed" and all(
        t["recalculated"]
        and t["status"] in ("checked", "candidate")
        and events[(sid, "running")] < events[(sid, t["status"])]
        and all(
            events[(dep, tasks[dep]["status"])] < events[(sid, "queued")] < events[(sid, "running")]
            for dep in t["depends"]
        )
        for sid, t in tasks.items()
    )


def dependencies(_output):
    with TemporaryDirectory() as d:
        app = Scenario(d)
        app.seed(complete=True)
        j = queue(app, gateway=Fake(app.pid))
        edit(app, "sec.03", [])
        fake = Fake(app.pid)
        blocked = queue(app, sid="sec.07", gateway=fake)
        return (
            dict(
                ordered=ordered(j),
                sections=[t["section_id"] for t in j["tasks"]],
                failed_upstream_blocked=blocked["tasks"][-1]["status"] == "blocked" and not fake.calls,
            ),
            {**snapshot(app), "events": [[e["seq"], e["section_id"], e["status"]] for e in j["events"]]},
        )


def failures(_output):
    with TemporaryDirectory() as d:
        app = Scenario(d)
        school_seed(app)
        before = snapshot(app)
        fake = Fake(app.pid)
        fake.action = lambda: "{}"
        j = queue(app, sid="sec.03", gateway=fake)
        task = j["tasks"][0]
        return (
            dict(
                routes=[n for n, *_ in fake.calls],
                resolution=task["status"],
                candidate=task["candidate"],
                preserved=snapshot(app) == before,
            ),
            snapshot(app),
        )


def blind(_output):
    observed = {}
    evidence = {}
    for key, highest in (("complete", 4), ("partial", None)):
        with TemporaryDirectory() as d:
            app = Scenario(d)
            app.seed(complete=highest is not None)
            if highest is None:
                app.set_values({"total_floors": 6})
            rule = app.pack["floor_review"]["test_rule"]
            result = review_floor(
                app.pack, app.get().ledger["facts"], rule, rule["stage"], isolated=True
            )
            bundle = Bundle(
                clauses=(Snippet("c1", rule["text"]),),
                required=("c1",),
                subject=rule["stage"] + "，" + rule["object"],
                expected=result["outcome"],
            )
            fake = Fake(app.pid)

            def replay():
                # Read only the synthetic blind prompt. Do not echo the post-review comparison.
                lines = [json.loads(line) for line in fake.calls[-1][1][1].content.splitlines()]
                facts = json.loads(next(line["text"] for line in lines if line["slot"] == "facts"))
                ensure(facts["total_floors"]["value"] == 6, "盲审缺少建筑总层数")
                ensure(facts["highest_teaching_floor"]["value"] == highest, "盲审对象取值不符")
                ensure(
                    rule["text"] == next(line["text"] for line in lines if line["slot"] == "clauses"),
                    "示例条款不完整",
                )
                level = facts["highest_teaching_floor"]["value"]
                outcome = "资料不足" if level is None else ("不符合" if level > rule["limit"] else "符合")
                return json.dumps({"outcome": outcome, "reason": "依据隔离样例上限及送审对象回放", "evidence": ["c1"]})

            fake.action = replay
            job = queue(app, "blind", "sec.05.2.3", gateway=fake, context_loader=lambda *_: bundle)
            task = job["tasks"][-1]
            ensure(len(fake.calls) == 1 and fake.calls[0][0] == "strong", "盲审没有使用独立通道")
            prompt = str(fake.calls[0][1])
            ensure(
                "expected" not in prompt and "合成隔离项目" not in prompt and rule["text"] in prompt,
                "盲审依据隔离错误",
            )
            observed[key] = task["review"]["outcome"]
            observed[key + "_state"] = task["status"]
            if not highest:
                observed["can_assert"] = result["can_assert_compliance"]
            evidence[key] = {**snapshot(app), "rule": rule["id"], "decision": result}
    return observed, evidence


def word_text(data):
    with ZipFile(BytesIO(data)) as doc:
        return "".join(ElementTree.fromstring(doc.read("word/document.xml")).itertext())


def locations(draft):
    found = {}
    for s in draft.sections:
        for b in s.blocks:
            for node in documents.inline_nodes(json.loads(b.source)):
                if node["type"] == "metric":
                    field = node["attrs"]["field"]
                    if field in ("classes", "seats", "per", "cost"):
                        found[(s.section_id, b.block_id, field)] = b.rendered
    return found


def references(output):
    with TemporaryDirectory() as d:
        app = Scenario(d)
        school_seed(app)
        app.write_book()
        first = locations(app.get().draft)
        app.set_values({"classes": 48})
        after = locations(app.get().draft)
        old = {"classes": "36 班", "seats": "1,800 个", "per": "15.56 ㎡/生", "cost": "15,400 万元"}
        new = {"classes": "48 班", "seats": "2,400 个", "per": "11.67 ㎡/生", "cost": "15,400 万元"}
        expected = {(s["id"], k) for s in app.pack["sections"] for k in s["fields"] if k in old}
        details = [
            dict(section=sid, block=bid, field=k, before=text, after=after.get((sid, bid, k)))
            for (sid, bid, k), text in first.items()
        ]
        data = app.download(app.publish("review")["export_id"])
        text = word_text(data)
        if output:
            (output / "diff.json").write_text(json.dumps(details, ensure_ascii=False, indent=2), "utf-8")
            (output / "review-48.docx").write_bytes(data)
        return (
            dict(
                full_coverage=first.keys() == after.keys() and {(s, k) for s, b, k in first} == expected,
                stale=sum(
                    old[k] not in v or new[k] not in after.get((s, b, k), "")
                    for (s, b, k), v in first.items()
                ),
                cost=app.get().ledger["calculation"]["values"]["cost"],
                word_complete=all(
                    text.count(value) >= sum(k == field for s, b, k in first)
                    for field, value in new.items()
                ),
                word_stale=sum(text.count(v) for k, v in old.items() if k != "cost"),
            ),
            {**snapshot(app), "located": len(first), "locations": details},
        )


def park(output):
    with TemporaryDirectory() as d:
        app = Scenario(d, "demo-park")
        record = assets.ingest(
            app.store,
            app.author,
            app.pid,
            app.command(kind="standard"),
            "园区合成标准.txt",
            "1.2.1 园区通道隔离验收。".encode(),
        )
        hits = library.query(app.store, app.author, app.pid, {"kind": "standard", "query": "通道"})
        app.seed()
        app.write_book()
        j = queue(app, "check", scope="full")
        data = app.download(app.publish("review")["export_id"])
        if output:
            (output / "review-park.docx").write_bytes(data)
        text = word_text(data)
        return (
            dict(
                imported=any(r["source_id"] == record["source_id"] for r in hits["results"]),
                waves=sorted({t["wave"] for t in j["tasks"]}),
                validated=ordered(j) and len(j["tasks"]) == len(app.pack["sections"]),
                compiled="厂房建筑面积" in text and "19,600" in text and "学位数" not in text,
            ),
            snapshot(app),
        )


PROBES = [
    (
        budget,
        "预算与前缀",
        dict(
            budget=28000,
            allocated=28000,
            reserved=6300,
            within_limit=True,
            prefix_stable=True,
            clause_complete=True,
            oversized_rejected=True,
        ),
    ),
    (
        dependencies,
        "前序校验与重算",
        dict(ordered=True, sections=SCENARIO["sections"], failed_upstream_blocked=True),
    ),
    (
        failures,
        "修复升级与转人工",
        dict(
            routes=["fast", "fast", "fast", "strong"],
            resolution="manual",
            candidate=None,
            preserved=True,
        ),
    ),
    (
        blind,
        "隔离规则与资料不足",
        dict(
            complete="不符合",
            complete_state="reviewed",
            partial="资料不足",
            partial_state="manual",
            can_assert=False,
        ),
    ),
    (
        references,
        "全篇定位与重编译",
        dict(full_coverage=True, stale=0, cost=15400, word_complete=True, word_stale=0),
    ),
    (park, "第二行业包三波次", dict(imported=True, waves=[1, 2, 3], validated=True, compiled=True)),
]
