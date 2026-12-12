"""Measure the local workbench using only isolated synthetic fixtures.

Run from services/feasi-engine after building the production plugin. Never takes
a database, HTTP address, account or output path from the command line.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
import json
from math import ceil
from multiprocessing import get_context
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from time import perf_counter_ns

from . import assets, documents, ooxml, validation
from .httpd import COOKIE, DIST, Server
from .ledgers import LedgerService, read_ledger
from .packs import load_pack, calculate, impact
from .storage import Store, access, digest, encode, uid

ROOT = Path(__file__).resolve().parents[3]
DRIVER = ROOT / "scripts" / "benchmark-v2.mjs"
VALUES = dict(
    classes=36,
    size=50,
    area=28000,
    price=5500,
    land=32000,
    total_floors=6,
    highest_teaching_floor=4,
)
ROLES = ("owner", "reviewer", "approver", "reader")


def check(ok, what):
    if not ok:
        raise AssertionError(what)


def elapsed(start):
    return (perf_counter_ns() - start) / 1e6


def summary(values):
    ordered = sorted(values)

    def nearest(q):
        return round(ordered[ceil(q * len(ordered)) - 1], 4)

    return dict(n=len(ordered), p50=nearest(0.5), p95=nearest(0.95), maximum=nearest(1))


def seed(directory):
    store = Store(directory)
    tokens = []
    for role in ROLES:
        secret = uid()
        store.create_user(role, secret, first=role == "owner")
        tokens.append(store.login(role, secret))
    pack = load_pack("edu-school")
    pid = store.create_project(
        "owner", dict(name="隔离性能样本（合成）", command_id=uid()), pack
    )["id"]

    def command(**kwargs):
        revision = store.projects("owner")[0]["revision"]
        return dict(expected_revision=revision, command_id=uid(), **kwargs)

    for role in ROLES[1:]:
        store.membership("owner", pid, command(user=role, role=role))
    for i in range(50):
        content = "\n".join(
            f"合成规范 {i+1} 第 {j+1} 条 属于隔离测试样本，仅用于检查项目资料定位和专业复核流程，无实际法规效力。"
            for j in range(20)
        )
        assets.ingest(
            store,
            "owner",
            pid,
            command(kind="standard"),
            f"合成规范-{i+1}.txt",
            content.encode(),
        )
    service = LedgerService(store)
    body = command(changes=[dict(field=k, value=v) for k, v in VALUES.items()])
    preview = service.simulate("owner", pid, body)
    result = service.commit(
        "owner",
        pid,
        {
            **body,
            "expires": preview["expires"],
            "preview": preview["preview"],
            "note": "隔离性能样本",
        },
    )
    service.confirm("owner", pid, command(ledger_sha256=result["sha256"]))
    with store.tx() as db:
        draft = documents.read_draft(db, pid)
        ledger = read_ledger(db, pid)
    count = 0
    for index, sec in enumerate(draft.sections):
        sid = sec.section_id
        # Each chapter has 100 blocks. Chapter 5 is split across nine sections.
        size = 100 if not sid.startswith("sec.05.") else 11 + int(sid.endswith(".1"))
        nodes = [json.loads(b.source) for b in sec.blocks if b.rendered]
        count += len(nodes)
        while len(nodes) < size:
            count += 1
            prose = f"合成段落 {count}。本段记录方案边界、资料来源与待核范围。编制时对照输入条件及其变更记录，逐项检查各专业间的一致性，并将复核意见随版留存。"
            nodes.append(
                dict(
                    type="paragraph",
                    attrs=dict(blockId=f"sample-{count}"),
                    content=[dict(type="text", text=prose)],
                )
            )
        body = command(draft_version=index + 1, content=dict(type="doc", content=nodes))

        def change(ctx):
            saved = documents.edit_section(ctx, pack, ledger, sid, body)
            return {"draft_version": saved.draft_version}

        store.command("owner", pid, "edit", body, change)
    with store.tx() as db:
        draft = documents.read_draft(db, pid)
        blocks = [b for sec in draft.sections for b in sec.blocks]
        check(
            len({s.section_id.split(".")[1] for s in draft.sections}) == 10,
            "chapter count",
        )
        check(
            len(blocks) == len({b.block_id for b in blocks}) == 1000,
            "unique block count",
        )
        check(len(assets.catalog(db, pid)) == 50, "source count")
        check(
            db.execute(
                "SELECT COUNT(*) FROM v2_anchors WHERE project_id=?", (pid,)
            ).fetchone()[0]
            == 1000,
            "anchor count",
        )
        check(len(draft.sections[2].blocks) == 100, "loaded section size")
        initial = draft.draft_version
    return dict(pid=pid, tokens=tokens, cookie=COOKIE, initial=initial)


def kernel(roles, repeats, index):
    """Time owner functions under simultaneous calls, excluding barrier / thread startup."""
    pack = load_pack("edu-school")
    facts = {k: dict(value=v, state="confirmed") for k, v in VALUES.items()}
    facts["classes"]["value"] = 48
    gate = Barrier(roles, timeout=30)

    def worker(_):
        rows = []
        for _ in range(repeats):
            gate.wait()
            start = perf_counter_ns()
            computed = calculate(pack, facts)
            calc = elapsed(start)
            gate.wait()
            start = perf_counter_ns()
            touched = impact(pack, ["classes"])
            locate = elapsed(start)
            # Additional diagnostic, not an implemented result from /simulations.
            gate.wait()
            start = perf_counter_ns()
            changed = set(touched["fields"])
            hits = [
                (sid, b["id"]) for sid, b in index if changed.intersection(b["fields"])
            ]
            scan = elapsed(start)
            check(len(hits) == 15 and len(set(hits)) == 15, "projected references")
            check(
                computed["values"]["seats"] == 2400
                and computed["values"]["cost"] == 15400,
                "calculation",
            )
            check(
                set(touched["fields"]) == {"classes", "seats", "per"}
                and {"sec.03", "sec.05.2.3", "sec.07", "sec.09"}
                <= set(touched["sections"]),
                "dependency closure",
            )
            rows.append(dict(calculate=calc, impact=locate, scan=scan))
        return rows

    with ThreadPoolExecutor(max_workers=roles) as pool:
        return list(pool.map(worker, range(roles)))[0]


def measure(directory, meta, roles, repeats, sink):
    """Each worker has a new interpreter, store, HTTP server and fresh Chrome process."""
    store = Store(directory)
    with store.tx() as db:
        base = documents.as_json(documents.read_draft(db, meta["pid"]))
    index = [(s["id"], b) for s in base["sections"] for b in s["blocks"]]
    hot = kernel(roles, repeats, index)
    server = Server(store, 0, Path(directory) / "bundle.html")
    thread = Thread(target=server.serve_forever, args=(0.025,), daemon=True)
    thread.start()
    try:
        settings = {
            **meta,
            "tokens": meta["tokens"][:roles],
            "port": server.server_port,
            "repeats": repeats,
        }
        child = subprocess.run(
            ["node", str(DRIVER)],
            input=encode(settings),
            stdout=subprocess.PIPE,
            text=True,
            timeout=max(90, repeats * 15),
            check=True,
        )
        data = json.loads(child.stdout)
        check(len(data["samples"]) == repeats, "browser samples")
        with store.tx() as db:
            end = documents.read_draft(db, meta["pid"])
            check(end.draft_version == meta["initial"] + repeats, "durable save count")
            check(
                sum(len(s.blocks) for s in end.sections) == 1000,
                "unexpected block loss",
            )
            check(
                read_ledger(db, meta["pid"])["facts"]["classes"]["value"] == 36,
                "preview wrote ledger",
            )
        for record, extra in zip(data["samples"], hot):
            record.update(extra)
        sink.send(data)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
        sink.close()


def cold_worker(directory, meta, roles, repeats):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=measure, args=(directory, meta, roles, repeats, child))
    process.start()
    child.close()
    try:
        reply = parent.recv()
    except EOFError:
        raise RuntimeError("benchmark worker failed") from None
    finally:
        process.join(10)
        parent.close()
    check(process.exitcode == 0, "benchmark worker exit code")
    return reply


def extras(directory, pid):
    """Separately time offline review compile and a single synthetic OCR page."""
    store = Store(directory)
    with store.tx() as db:
        ledger = read_ledger(db, pid)
        draft = documents.read_draft(db, pid)
        project = access(db, "owner", pid)
        issues = validation.validate(db, pid, ledger["pack"], ledger, draft)
    start = perf_counter_ns()
    data, meta = ooxml.compile_docx(
        draft, ledger["pack"], ledger, project=project, issues=issues, export_id=uid()
    )
    result = {
        "compile_ms": elapsed(start),
        "bytes": len(data),
        "bookmarks": len(meta["bookmarks"]),
        "model": None,
    }
    from .intake import parse_source
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1200, 600), "white")
    ImageDraw.Draw(img).text(
        (80, 100),
        "SYNTHETIC SCHOOL 12345",
        font=ImageFont.load_default(size=52),
        fill="black",
    )
    buf = BytesIO()
    img.save(buf, "PNG")
    start = perf_counter_ns()
    page = parse_source("synthetic.png", buf.getvalue())["anchors"][0]
    result.update(
        ocr_ms=elapsed(start), engine=page.get("ocr"), ocr_found="12345" in page["text"]
    )
    return result


def service_fingerprint():
    # A parallel edit to the runtime must be visible in the measurement record.
    root = Path(__file__).parent
    files = [
        root / name
        for name in (
            "documents.py",
            "httpd.py",
            "ledgers.py",
            "packs.py",
            "release.py",
            "storage.py",
            "validation.py",
            "validation_text.py",
            "industry/edu-school.json",
        )
    ] + [root.parent / "v2_publish/gate.py", DRIVER]
    return digest({p.name: digest(p.read_bytes()) for p in files})


def machine():
    def sysctl(name):
        return (
            subprocess.check_output(["sysctl", "-n", name], text=True).strip()
            if sys.platform == "darwin"
            else None
        )

    return dict(
        platform=platform.platform(),
        model=sysctl("hw.model"),
        cpu=sysctl("machdep.cpu.brand_string") or platform.processor(),
        memory=sysctl("hw.memsize"),
        physical=sysctl("hw.physicalcpu"),
        logical=sysctl("hw.logicalcpu"),
        node=subprocess.check_output(["node", "--version"], text=True).strip(),
        python=platform.python_version(),
        sqlite=sqlite3.sqlite_version,
        service_sha256=service_fingerprint(),
        bundle_sha256=digest(DIST.read_bytes()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cold", type=int, default=20)
    parser.add_argument("--warm", type=int, default=20)
    parser.add_argument("--skip-extras", action="store_true")
    parser.add_argument(
        "--trace", action="store_true", help="write numeric samples to stderr"
    )
    args = parser.parse_args()
    check(1 <= args.cold <= 100 and 1 <= args.warm <= 300, "sample sizes")
    output = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "machine": machine(),
        "modes": {},
    }
    with TemporaryDirectory(prefix="feasi-perf-") as tmp:
        fixture = Path(tmp) / "baseline"
        meta = seed(fixture)
        shutil.copyfile(DIST, fixture / "bundle.html")
        check(
            digest((fixture / "bundle.html").read_bytes())
            == output["machine"]["bundle_sha256"],
            "bundle changed",
        )
        for roles in (1, 4):
            cold = []
            warm = []
            for index in range(args.cold):
                # Each cold sample gets the same saved draft, permissions and history.
                with TemporaryDirectory(dir=tmp) as run:
                    shutil.copytree(fixture, run, dirs_exist_ok=True)
                    count = 1 if index else args.warm + 1
                    data = cold_worker(run, meta, roles, count)
                    output["machine"].update(chrome=data["chrome"])
                    cold.append(data["samples"][0])
                    warm.extend(data["samples"][1:])
                    if args.trace:
                        print(
                            encode(
                                dict(
                                    roles=roles, run=index + 1, samples=data["samples"]
                                )
                            ),
                            file=sys.stderr,
                            flush=True,
                        )
                    print(
                        f"roles={roles} cold={index+1} warm={count-1}",
                        file=sys.stderr,
                        flush=True,
                    )
            output["modes"][str(roles)] = {}
            for mode, rows in (("cold", cold), ("warm", warm)):
                output["modes"][str(roles)][mode] = {
                    k: summary([r[k] for r in rows]) for k in rows[0]
                }
        if not args.skip_extras:
            output["separate"] = extras(fixture, meta["pid"])
    output["service_unchanged"] = (
        output["machine"]["service_sha256"] == service_fingerprint()
    )
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
