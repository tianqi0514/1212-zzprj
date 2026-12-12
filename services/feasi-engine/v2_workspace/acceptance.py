"""Run 32 synthetic acceptance cases and six scheme-C probes in isolated environments.

From services/feasi-engine: python3.11 -B -m v2_workspace.acceptance
Use --output <new private directory outside checkout> to retain reports and artifacts.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import traceback

from . import acceptance_flow, test_packs, test_validation, test_legacy, test_release
from .acceptance_at import PROBES

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins/dsh-plugin-feasi-workbench"
FIXTURE = ROOT / "docs/v2/acceptance-cases.json"
BROWSER = {"switch_session", "edit_and_restore", "chat_change"}
WORD = {"review_partial", "comment_roundtrip", "publish_changed_during_compile", "publish_approved"}
FLOW = {
    "read_other_project",
    "preview_cancel",
    "confirm_regenerate",
    "accept_after_human_edit",
    "generate_empty",
    "generate_failed",
    "repeat_approval",
    "sign_without_role",
}
FUNCTIONS = {
    **dict.fromkeys(("calculate", "decide_input", "review_floor", "switch_rule"), test_packs.run_case),
    **dict.fromkeys(("compare_quote", "check_prose"), test_validation.run_case),
    "rollback_writer": test_legacy.run_case,
}
STATUSES = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")
PHASES = {"pilot": "试点", "full": "全书", "scheme": "方案 C"}
COMMAND = "cd services/feasi-engine && python3.11 -B -m v2_workspace.acceptance"


def validate_suite(suite):
    rows = suite["cases"]
    if suite["schema"] != "feasi.acceptance.v1" or suite["synthetic"] is not True:
        raise ValueError("仅接受已标记合成的 v1 验收集")
    if Counter(c["phase"] for c in rows) != Counter(pilot=29, full=3):
        raise ValueError("试点与全书场景数不符")
    if len({c["id"] for c in rows}) != len(rows):
        raise ValueError("验收场景 ID 重复")
    for c in rows:
        if not (
            re.fullmatch("[A-Z][0-9]{2}", c["id"])
            and type(c["input"]) is dict
            and type(c["expect"]) is dict
            and c["expect"]
            and type(c["action"]) is str
        ):
            raise ValueError("场景缺少输入或断言")


def same(actual, expected):
    if type(actual) is not type(expected):
        return False
    if type(expected) is list:
        return len(actual) == len(expected) and all(same(a, b) for a, b in zip(actual, expected))
    if type(expected) is dict:
        return actual.keys() == expected.keys() and all(same(actual[k], v) for k, v in expected.items())
    return actual == expected


def compare(actual, expected):
    """Check presence independently. A missing key is never evidence of an explicit null."""
    return {
        k: ("missing" if k not in actual else "ok" if same(actual[k], v) else "mismatch")
        for k, v in expected.items()
    }


def browser_cases(rows):
    tests = [c for c in rows if c["action"] in BROWSER]

    def unavailable(status, reason):
        return {c["action"]: ({}, dict(status=status, reason=reason)) for c in tests}

    runner = PLUGIN / "node_modules/.bin/playwright"
    if not runner.is_file() or not (PLUGIN / "dist/index.html").is_file():
        return unavailable("BLOCKED", "需要前端构建和 Playwright")
    with TemporaryDirectory() as d:
        tmp = Path(d)
        config = tmp / "playwright.config.mjs"
        channel = os.environ.get("PW_CHANNEL") or "chrome"
        config.write_text(
            "export default "
            + json.dumps(
                dict(
                    testDir=str(PLUGIN / "tests"),
                    testMatch="**/acceptance.spec.ts",
                    workers=1,
                    use=dict(channel=channel, locale="zh-CN", viewport=dict(width=1440, height=900)),
                    outputDir=str(tmp / "results"),
                )
            ),
            "utf-8",
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PLAYWRIGHT_JSON_", "FEASI_"))}
        env.update(FEASI_ACCEPT_RESULTS=d, PYTHON=sys.executable)
        try:
            completed = subprocess.run(
                [str(runner), "test", "--config", str(config), "--reporter=json"],
                cwd=PLUGIN,
                env=env,
                capture_output=True,
                text=True,
                timeout=190,
            )
            report = json.loads(completed.stdout)
        except OSError:
            return unavailable("BLOCKED", "无法启动 Playwright 或 Node")
        except (subprocess.TimeoutExpired, ValueError):
            return unavailable("FAIL", "浏览器执行超时或没有返回有效报告")
        specs = {s["title"].split()[0]: s for f in report["suites"] for s in f["specs"]}
        results = {}
        for case in tests:
            action = case["action"]
            path = tmp / (case["id"] + ".json")
            spec = specs.get(action, {})
            records = [r for t in spec.get("tests", []) for r in t["results"]]
            meta = dict(channel=channel, source="tests/acceptance.spec.ts", line=spec.get("line"))
            if records:
                meta["browser_elapsed_ms"] = sum(t["duration"] for t in records)
            if not records or not all(r["status"] == "passed" for r in records) or not path.exists():
                messages = " ".join(r.get("error", {}).get("message", "") for r in records)
                absent = any(
                    s in messages.lower()
                    for s in (
                        "executable doesn't exist",
                        "is not found at",
                        "distribution 'chrome' is not found",
                    )
                )
                meta.update(
                    status="BLOCKED" if absent else "FAIL",
                    reason="浏览器不可用" if absent else "浏览器断言失败或无观测值，单独运行 acceptance.spec.ts",
                )
            results[action] = (json.loads(path.read_text("utf-8")) if path.is_file() else {}, meta)
        if completed.returncode and all("status" not in m for _, m in results.values()):
            return unavailable("FAIL", "浏览器异常退出，请检查环境")
        return results


def dispatch(case, browser, output):
    action = case["action"]
    if action in BROWSER:
        return browser[action]
    if action in WORD:
        return (
            test_release.run_case(case, output / "word" if output else None),
            {"source": "test_release.run_case"},
        )
    if action in FLOW:
        actual, meta = acceptance_flow.run_case(case)
        return actual, dict(meta, source="acceptance_flow.run_case")
    method = FUNCTIONS[action]
    return method(case), {"source": method.__module__ + "." + method.__name__}


def artifact_set(output):
    return {p for p in output.rglob("*") if p.is_file() and not p.is_symlink()} if output else set()


def measure(case, execute, output=None):
    before = artifact_set(output)
    then = time.monotonic()
    actual = {}
    try:
        actual, meta = execute()
        meta = dict(meta)
        fields = compare(actual, case["expect"])
        status = meta.pop("status", None) or (
            "PASS" if all(v == "ok" for v in fields.values()) else "FAIL"
        )
    except Exception as exc:
        last = traceback.extract_tb(exc.__traceback__)[-1]
        fields = compare({}, case["expect"])
        status = "FAIL"
        meta = {"reason": f"{type(exc).__name__} · {Path(last.filename).name}:{last.lineno}"}
    files = []
    for p in sorted(artifact_set(output) - before):
        p.chmod(0o600)
        files.append(dict(path=str(p.relative_to(output)), sha256=sha256(p.read_bytes()).hexdigest()))
    return {
        **case,
        "status": status,
        "observed": {k: actual[k] for k in case["expect"] if k in actual},
        "fields": fields,
        "evidence": meta,
        "artifacts": files,
        "elapsed_ms": meta.get("browser_elapsed_ms", round(1000 * (time.monotonic() - then), 2)),
    }


def summarize(rows):
    return {
        phase: {
            status: sum(c["phase"] == phase and c["status"] == status for c in rows)
            for status in STATUSES
        }
        for phase in PHASES
    }


def run(output=None, commit=None):
    suite = test_packs.SUITE
    validate_suite(suite)
    then = datetime.now(timezone.utc).isoformat()
    browser = browser_cases(suite["cases"])
    rows = []
    for case in suite["cases"]:
        rows.append(measure(case, lambda: dispatch(case, browser, output), output))
    for index, (fn, title, expected) in enumerate(PROBES, 1):
        case = dict(
            id=f"AT-C{index}", phase="scheme", action=fn.__name__, title=title, input={}, expect=expected
        )
        rows.append(measure(case, lambda: fn(output), output))
    return dict(
        schema="feasi.report.v1",
        synthetic=True,
        commit=commit,
        started_at=then,
        fixture_sha256=sha256(FIXTURE.read_bytes()).hexdigest(),
        initial=suite["scenario"],
        frontend_sha256=sha256((PLUGIN / "dist/index.html").read_bytes()).hexdigest()
        if (PLUGIN / "dist/index.html").is_file()
        else None,
        command=COMMAND + ' --output "$(mktemp -d)"' + (" --commit " + commit if commit else ""),
        summary=summarize(rows),
        cases=rows,
        scope="合成项目和隔离角色。模型响应与计数器使用测试替身。文档验证覆盖服务端 OOXML 结构与批注定位。",
        external={
            "real_model": "NOT_RUN",
            "desktop_office": "NOT_RUN",
            "professional_signoff": "NOT_RUN",
        },
    )


def markdown(report):
    def cell(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("|", "&#124;")

    lines = [
        "# 合成项目验收记录",
        "",
        report["scope"],
        "真实模型、桌面 Office 和专业签字均未执行。",
        "",
        f"运行时间 {report['started_at']}",
        "提交号 " + (report["commit"] or "未提供"),
        "输入版本 " + report["fixture_sha256"],
        "复跑命令 " + report["command"],
        "逐字段证据见同目录 [acceptance.json](acceptance.json) 的 cases 数组，按 id 定位。",
        "浏览器场景使用真实页面与独立的临时数据库。AT-C4 只验证盲审送审范围、规则回放和转人工流程。",
        "",
    ]
    for phase, caption in PHASES.items():
        totals = report["summary"][phase]
        lines.extend(
            [
                f"## {caption}",
                "",
                "　".join(f"{s} {n}" for s, n in totals.items()),
                "",
                "| 场景 | 操作 | 状态 | 预期 | 观测 | 证据或原因 |",
                "|---|---|---|---|---|---|",
            ]
        )
        for c in report["cases"]:
            if c["phase"] != phase:
                continue
            notes = c["evidence"]
            reference = notes.get("reason") or notes.get("source") or "acceptance_at." + c["action"]
            if c["artifacts"]:
                reference += " " + " ".join(f"[{f['path']}]({f['path']})" for f in c["artifacts"])
            lines.append(
                f"| {c['id']} | {c.get('title',c['action'])} | {c['status']} | {cell(c['expect'])} | {cell(c['observed'])} | {reference} |"
            )
        lines.append("")
    return "\n".join(lines)


def prepare(path):
    p = Path(path).expanduser().resolve()
    if p.is_relative_to(ROOT):
        raise ValueError("请指定仓库外的空目录")
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(p.iterdir()) or p.stat().st_uid != os.getuid() or p.stat().st_mode & 0o077:
        raise ValueError("输出目录应为空，仅当前用户可读写（0700）")
    return p


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--commit", help="由执行者传入当前提交号")
    args = parser.parse_args(argv)
    if args.commit and not re.fullmatch("[a-f0-9]{7,64}", args.commit):
        parser.error("提交号应为 7 至 64 位十六进制字符")
    try:
        output = prepare(args.output) if args.output else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    report = run(output, args.commit)
    if output:
        for filename, data in (
            ("acceptance.json", json.dumps(report, ensure_ascii=False, indent=2)),
            ("acceptance.md", markdown(report)),
        ):
            with (output / filename).open("x", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(data + "\n")
        print(output / "acceptance.md")
    print(json.dumps(report["summary"], ensure_ascii=False))
    failures = [c for c in report["cases"] if c["status"] != "PASS"]
    for c in failures:
        print(c["id"], c["status"], c["evidence"].get("reason", ""), c["fields"])
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
