"""Offline adapter probe. Never dispatch a model call or inspect a service token."""
from __future__ import annotations
import argparse
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest.mock import patch

from v2_harness.context import Snippet
from . import jobs_model
from .jobs_model import Budget, Bundle, Gateway
from .jobs import JobService
from .ledgers import LedgerService
from .packs import load_pack, calculate
from .storage import Store, encode, uid

# Synthetic study only. These values never come from an actual project.
VALUES = {"classes": 36, "size": 50, "land": 32000, "area": 28000, "price": 5500}
BUNDLE = Bundle(
    clauses=(Snippet("demo", "隔离演练条款，仅用于网关协议检查。"),), required=("demo",), subject="合成对象", expected="不符合"
)


class Template:
    """Synthetic frame counter used only by the offline protocol replay."""

    chat_template = "in-memory-only"

    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        if not tokenize or not add_generation_prompt:
            raise ValueError
        return range(sum(len(m["content"]) + 8 for m in messages) + 5)


class Transport:
    """In-memory HTTPS response. It accepts only the disposable gateway's exact payload."""

    status = 200

    def __init__(self, store, pid):
        self.store, self.pid = store, pid
        self.calls = 0
        self.case = ""
        self.body = b""

    def connect(self, hostname, port, *, timeout, context):
        if hostname != "offline.invalid" or port is not None or timeout <= 0:
            raise ValueError
        return self

    def request(self, method, path, body, headers):
        with self.store.tx() as db:
            reservations = db.execute(
                """SELECT route,model,reserved FROM v2_job_usage
                WHERE status='reserved' AND project_id=?""",
                (self.pid,),
            ).fetchall()
        if len(reservations) != 1 or method != "POST" or path != "/chat/completions":
            raise ValueError
        row = reservations[0]
        data = json.loads(body)
        count = len(
            Template().apply_chat_template(data["messages"], tokenize=True, add_generation_prompt=True)
        )
        if (
            data["stream"] is not False
            or data["response_format"] != {"type": "json_object"}
            or data["model"] != row["model"]
            or data["max_tokens"] != 6300
            or row["reserved"] != count + data["max_tokens"]
            or row["reserved"] > 28000
        ):
            raise ValueError
        self.calls += 1
        output = (
            {"outcome": "不符合", "evidence": ["demo"], "reason": "隔离演练应答"}
            if row["route"] == "strong"
            else {
                "type": "doc",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "根据合成资料复核项目规模。"}]}
                ],
            }
        )
        self.body = encode(
            dict(
                model=data["model"],
                choices=[dict(message=dict(content=encode(output)))],
                usage=dict(
                    prompt_tokens=count,
                    completion_tokens=16,
                    prompt_cache_hit_tokens=count + 1 if self.case == "malformed" else 0,
                ),
            )
        ).encode()

    def getresponse(self):
        return self

    def read(self, size):
        return self.body[:size]

    def close(self):
        pass


def replay():
    """Exercise both gateway routes via real JobService reservation and settlement transactions."""
    with TemporaryDirectory() as d:
        store = Store(d)
        actor = "offline-writer"
        store.create_user(actor, uid(), first=True)
        pid = store.create_project(
            actor, dict(name="本地协议自检", command_id=uid()), load_pack("edu-school")
        )["id"]

        def command(**kwargs):
            return dict(
                command_id=uid(), expected_revision=store.projects(actor)[0]["revision"], **kwargs
            )

        ledgers = LedgerService(store)
        changes = command(changes=[dict(field=k, value=v) for k, v in VALUES.items()])
        state = ledgers.commit(
            actor, pid, {**changes, **ledgers.simulate(actor, pid, changes), "note": "合成自检"}
        )
        ledgers.confirm(actor, pid, command(ledger_sha256=state["sha256"]))
        routes = {key: ("synthetic-" + key, "unused") for key in ("fast", "strong")}
        transport = Transport(store, pid)
        fake_http = SimpleNamespace(client=SimpleNamespace(HTTPSConnection=transport.connect))
        result = {}
        # Local replacements are confined to the probe process. No live Gateway.configured() call.
        with patch.object(jobs_model, "http", fake_http), patch.object(
            jobs_model, "ssl", SimpleNamespace(create_default_context=lambda: None)
        ):
            for case, expected in {
                "write": ("candidate", "settled", 1),
                "blind": ("reviewed", "settled", 1),
                "malformed": ("manual", "uncertain", 1),
                "budget": ("manual", None, 0),
                "denied": ("manual", None, 0),
            }.items():
                limits = Budget(200000, 100000, 0 if case == "budget" else 30000, 30000, 0)
                gw = Gateway(
                    "https://offline.invalid/chat/completions",
                    "in-memory-only",
                    routes,
                    {pid} if case != "denied" else {"other"},
                    limits,
                )
                gw._tokenizers = {key: Template() for key in routes}
                worker = JobService(store, gateway=gw, isolated=True, context_loader=lambda *_: BUNDLE)
                transport.case = case
                transport.calls = 0
                kind = "blind" if case == "blind" else "write"
                job = worker.submit(actor, pid, command(kind=kind, section_id="sec.03"))
                worker.run_once()
                task = worker.get(actor, pid, job["job_id"])["tasks"][0]
                with store.tx() as db:
                    rows = db.execute(
                        "SELECT status,route FROM v2_job_usage WHERE project_id=? AND job_id=?",
                        (pid, job["job_id"]),
                    ).fetchall()
                usage = rows[0]["status"] if rows else None
                if (
                    len(rows) != transport.calls
                    or (task["status"], usage, transport.calls) != expected
                    or rows
                    and rows[0]["route"] != ("strong" if case == "blind" else "fast")
                ):
                    raise ValueError("离线任务记录与预期不符")
                result[case] = dict(status=task["status"], usage=usage, calls=transport.calls)
        return result


def check_local(project_id, settings):
    """Validate non-secret configuration and tokenizer plans. The real project is never opened."""

    def setting(name):
        value = settings.get("FEASI_JOBS_" + name, "").strip()
        if not value:
            raise ValueError
        return value

    if setting("ENABLED") != "1":
        raise ValueError
    allowed = {entry.strip() for entry in setting("PROJECTS").split(",")}
    if project_id not in allowed or not all(
        re.fullmatch(r"[a-f0-9]{32}|prj-[a-f0-9]{10}", p) for p in allowed
    ):
        raise ValueError
    limit = Budget(*(int(setting(k)) for k in ("TOTAL", "PROJECT", "JOB", "STRONG", "SINCE")))
    routes = {
        name.lower(): (setting(name + "_MODEL"), setting(name + "_TOKENIZER"))
        for name in ("FAST", "STRONG")
    }
    if any(
        not Path(path).is_absolute()
        or not Path(path).is_dir()
        or not re.fullmatch(r"[A-Za-z0-9./:_-]{1,120}", model)
        for model, path in routes.values()
    ):
        raise ValueError
    gateway = Gateway(setting("URL"), "not-for-dispatch", routes, allowed, limit)
    if limit.since > time.time() or gateway.address.port == 0:
        raise ValueError
    pack = load_pack("edu-school")
    section = next(s for s in pack["sections"] if s["id"] == "sec.03")
    calc = calculate(pack, {k: dict(value=v, state="confirmed") for k, v in VALUES.items()})
    ledger = dict(project_id="offline", version=1, sha256="0" * 64, pack=pack, calculation=calc)
    totals = {}
    for route, kind in (("fast", "write"), ("strong", "blind")):
        plan = jobs_model.plan(gateway, route, kind, ledger, section, BUNDLE, "")
        needed = plan.input_tokens + plan.reserved_tokens
        if needed > min(limit.total, limit.project, limit.job) or (
            route == "strong" and needed > limit.strong
        ):
            raise ValueError
        totals[route] = dict(input=plan.input_tokens, reserved=plan.reserved_tokens)
    return totals


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线模型适配器检查，绝不发起真实模型请求")
    parser.add_argument("--check-local", metavar="PROJECT_ID", help="附加核对非秘密配置和本机分词器")
    args = parser.parse_args(argv)
    report = dict(network=False, live="待联调", tokenizers="未检查", counter="合成计数器", transport="内存应答")
    status = 0
    try:
        report["replay"] = replay()
    except Exception:
        report["error"] = "离线协议检查失败"
        status = 1
    if not status and args.check_local:
        try:
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                report["tokenizers"] = check_local(args.check_local, os.environ)
        except Exception:
            report["tokenizers"] = "待联调，请核对项目白名单、模型名、HTTPS 地址、分词器和额度"
            status = 2
    print(json.dumps(report, ensure_ascii=False))
    return status


def no_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"):
        raise RuntimeError("离线自检禁止联网")


if __name__ == "__main__":
    sys.addaudithook(no_network)
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_PROGRESS_BARS="1",
    )
    sys.exit(main())
