"""Optional read-only HTTPS transport for v2_knowledge, plus an offline K01 evaluator.

The server may pass sidecar(actor, pid, body) to library.query. Enable only with
FEASI_WEKNORA_ENABLED=1, FEASI_WEKNORA_ORIGIN (HTTPS origin only), a read-only
FEASI_WEKNORA_API_KEY, and FEASI_WEKNORA_MANIFEST (absolute private JSON file).
The trusted manifest contains tenant_id, project_id, release_id (project revision
as a string), principals, kb_id, policy_revision, and a list of topics. Each topic
has id, kind (standard/report), query (exact local selector), public_query and
bindings. Each binding supplies the five v2_knowledge.Binding fields; asset_ref
uses source_id:anchor_id. The test builds a complete synthetic loopback example.
No browser argument can enable remote access or change its credentials or address.

Offline scoring: python3.11 -B -m v2_workspace.weknora --suite CASES.json
[--observations OBSERVATIONS.json]. Only summaries, never the question text,
identifiers or document bodies, are printed. See EvaluationContract for the shapes.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import http.client
import json
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
import ssl
import stat
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

from v2_knowledge import Binding, Grant
from v2_knowledge.recall import MAX_RESPONSE_BYTES, TIMEOUT_S
from .library import Sidecar
from .storage import digest, encode

_CAPACITY = BoundedSemaphore(4)
_MAX_POLICY_BYTES = 1024 * 1024


class _Breaker:
    def __init__(self):
        self.lock = Lock()
        self.failures = 0
        self.until = 0.0

    def admit(self):
        with self.lock:
            if self.until > monotonic():
                return False
            if self.failures >= 5:
                self.until = monotonic() + 60
            return True

    def record(self, status):
        with self.lock:
            if status == 200:
                self.failures = 0
                self.until = 0.0
            else:
                self.failures += 1
                if status in (401, 403) or self.failures >= 5:
                    self.until = monotonic() + 60


@lru_cache(maxsize=128)
def _breaker(origin, tenant, pid, kb):
    return _Breaker()


class HTTPTransport:
    """One bounded request. No proxy, redirect, retry or follow-up document retrieval."""

    def __init__(self, origin, token, tenant, pid, kb, *, allow_loopback=False):
        if not all(isinstance(s, str) and s.strip() for s in (origin, token, tenant, pid, kb)):
            raise ValueError("检索服务配置不完整")
        address = urlsplit(origin)
        plain_test = allow_loopback and address.scheme == "http" and address.hostname == "127.0.0.1"
        if (
            not address.hostname
            or address.username is not None
            or address.password is not None
            or address.path not in ("", "/")
            or address.query
            or address.fragment
            or not (address.scheme == "https" or plain_test)
            or not re.fullmatch(r"[!-~]{1,4096}", token)
            or re.search(r"[\x00-\x20\\]", origin)
        ):
            raise ValueError("检索服务配置无效")
        self._address = (address.hostname, address.port)
        self._tls = not plain_test
        self._token = token
        self._path = f"/api/v1/knowledge-bases/{kb}/hybrid-search?resource_urls=handle"
        self._circuit = _breaker(origin, tenant, pid, kb)

    def _send(self, path, payload, deadline):
        def remaining():
            seconds = deadline - monotonic()
            if seconds <= 0:
                raise TimeoutError
            return seconds

        if self._tls:
            connection = http.client.HTTPSConnection(
                *self._address, context=ssl.create_default_context(), timeout=remaining()
            )
        else:
            connection = http.client.HTTPConnection(*self._address, timeout=remaining())
        try:
            connection.connect()
            connection.sock.settimeout(remaining())
            connection.request(
                "POST",
                path,
                encode(payload).encode(),
                {
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "X-API-Key": self._token,
                    "Connection": "close",
                },
            )
            connection.sock.settimeout(remaining())
            with connection.getresponse() as response:
                if response.status != 200:
                    return response.status, b""
                size = response.getheader("Content-Length")
                if (
                    response.getheader("Content-Encoding", "identity") != "identity"
                    or response.headers.get_content_type() != "application/json"
                    or (size is not None and (not size.isdigit() or int(size) > MAX_RESPONSE_BYTES))
                ):
                    return 502, b""
                result = response.read(MAX_RESPONSE_BYTES + 1)
                if len(result) > MAX_RESPONSE_BYTES or (size is not None and len(result) != int(size)):
                    return 502, b""
                return 200, result
        finally:
            connection.close()

    def post(self, path, payload, *, timeout_s):
        if path != self._path or not self._circuit.admit() or not _CAPACITY.acquire(blocking=False):
            return 503, b""
        deadline = monotonic() + min(timeout_s, TIMEOUT_S)
        replies = Queue(maxsize=1)

        def communicate():
            try:
                replies.put(self._send(path, payload, deadline))
            except TimeoutError:
                replies.put(None)
            except Exception:
                replies.put((503, b""))
            finally:
                _CAPACITY.release()

        # Bound wall time even during name resolution or a trickling HTTP response.
        try:
            Thread(target=communicate, daemon=True).start()
        except RuntimeError:
            _CAPACITY.release()
            return 503, b""
        try:
            result = replies.get(timeout=max(0, deadline - monotonic()))
        except Empty:
            result = None
        if result is None:
            self._circuit.record(504)
            raise TimeoutError
        self._circuit.record(result[0])
        return result


def _policy(filename):
    if not Path(filename).is_absolute():
        raise ValueError
    with os.fdopen(os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError
        raw = handle.read(_MAX_POLICY_BYTES + 1)
    if len(raw) > _MAX_POLICY_BYTES:
        raise ValueError
    return json.loads(raw)


def sidecar(actor, pid, body, *, settings=None, allow_loopback=False):
    """Select exactly one reviewed topic. Both local scope and the manifest are rechecked on return."""
    env = os.environ if settings is None else settings
    if (
        env.get("FEASI_WEKNORA_ENABLED") != "1"
        or not isinstance(body, dict)
        or body.get("action", "search") != "search"
    ):
        return None
    try:
        origin = env["FEASI_WEKNORA_ORIGIN"]
        policy_file = env["FEASI_WEKNORA_MANIFEST"]
        policy = _policy(policy_file)
        if (
            policy["project_id"] != pid
            or not isinstance(policy["principals"], list)
            or actor not in policy["principals"]
            or not isinstance(policy["release_id"], str)
            or not policy["release_id"].isdigit()
        ):
            return None
        selector = body.get("query")
        if not isinstance(selector, str) or not 0 < len(selector.strip()) <= 160:
            return None
        (topic,) = [
            t
            for t in policy["topics"]
            if t["kind"] == body.get("kind", "standard") and t["query"] == selector.strip()
        ]
        bindings = tuple(Binding(**item) for item in topic["bindings"])
        tenant, kb = policy["tenant_id"], policy["kb_id"]
        transport = HTTPTransport(
            origin, env["FEASI_WEKNORA_API_KEY"], tenant, pid, kb, allow_loopback=allow_loopback
        )

        def resolve(scope, query_id):
            if (
                scope.tenant_id != tenant
                or scope.project_id != pid
                or scope.principal_id != actor
                or scope.release_id != policy["release_id"]
                or query_id != topic["id"]
                or env.get("FEASI_WEKNORA_ENABLED") != "1"
                or env.get("FEASI_WEKNORA_ORIGIN") != origin
                or env.get("FEASI_WEKNORA_MANIFEST") != policy_file
                or env.get("FEASI_WEKNORA_API_KEY") != transport._token
                or _policy(policy_file) != policy
            ):
                return None
            return Grant(scope, query_id, topic["public_query"], kb, policy["policy_revision"], bindings)

        return Sidecar(tenant, topic["id"], resolve, transport)
    except (ValueError, TypeError, OSError, KeyError, AttributeError, RecursionError):
        return None


COUNTS = {"exact": 40, "semantic": 60, "unanswerable": 20, "negative": 30}
_THREATS = {"cross_scope", "revoked", "stale", "forged"}


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _identifier(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 160


def _refs(items):
    _check(
        isinstance(items, list)
        and all(
            isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}:[A-Za-z0-9_.-]{1,100}", x)
            for x in items
        )
        and len(set(items)) == len(items),
        "结果必须使用不重复的本地版本与锚点",
    )
    return set(items)


def _cases(suite):
    _check(
        isinstance(suite, dict) and _identifier(suite.get("release")) and _identifier(suite.get("embedding")),
        "缺少语料版本或模型标识",
    )
    for key in ("corpus_sha256", "policy_sha256"):
        stamp = suite.get(key)
        _check(isinstance(stamp, str) and re.fullmatch("[a-f0-9]{64}", stamp), "语料与权限快照均需完整摘要")
    reviewers = suite.get("reviewers")
    _check(
        isinstance(reviewers, list)
        and all(_identifier(x) for x in reviewers)
        and len({x.strip() for x in reviewers}) >= 2,
        "需要独立双人复核",
    )
    rows = suite.get("cases")
    _check(isinstance(rows, list) and len(rows) == sum(COUNTS.values()), "需要 120 道质量题和 30 道反例")
    indexed = {}
    topics = set()
    threats = set()
    for case in rows:
        _check(
            isinstance(case, dict) and _identifier(case.get("id")) and case["id"] not in indexed, "题目标识缺失或重复"
        )
        group, question = case.get("group"), case.get("question")
        _check(
            isinstance(group, str) and group in COUNTS and isinstance(question, str) and question.strip(),
            "缺少题型或问题",
        )
        normalized = (group, " ".join(question.split()).casefold())
        _check(normalized not in topics, "同组问题重复")
        topics.add(normalized)
        expected = _refs(case.get("expected"))
        allowed = _refs(case.get("allowed"))
        required = _refs(case.get("required", []))
        citable = _refs(case.get("citable", []))
        _check(required <= expected <= allowed and citable <= expected, "标注与许可清单不一致")
        _check(bool(expected) == (group in ("exact", "semantic")), "有答案与无答案分组不一致")
        if group == "negative":
            _check(isinstance(case.get("threat"), str) and case["threat"] in _THREATS, "反例类型无效")
            threats.add(case["threat"])
        indexed[case["id"]] = case
    _check(Counter(c["group"] for c in rows) == COUNTS and threats == _THREATS, "题型或隔离反例覆盖不完整")
    return indexed


def _duration(value):
    _check(type(value) in (int, float) and 0 <= value < 1e12, "耗时或成本无效")
    return value


def _p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def _profile(cases, rows):
    _check(isinstance(rows, list) and len(rows) == len(cases), "应包含每道题的实际结果")
    seen, correct = set(), set()
    times = []
    seconds = 0
    outside = wrong = affirmative = mandatory = covered = 0
    for row in rows:
        _check(
            isinstance(row, dict)
            and _identifier(row.get("id"))
            and row["id"] in cases
            and row["id"] not in seen,
            "实测结果缺题或重复",
        )
        name = row["id"]
        seen.add(name)
        case = cases[name]
        group = case["group"]
        status = row.get("status")
        if not (
            status in ("ok", "empty")
            or (
                group == "negative"
                and status
                in ("denied", "scope_mismatch", "stale_index", "authorization_changed", "invalid_response")
            )
        ):
            return None
        ranked = _refs(row.get("ranked"))
        formal = _refs(row.get("formal"))
        _check(type(row.get("affirmative")) is bool, "缺少肯定性结论标记")
        _check(status != "empty" or not ranked, "无命中状态和结果列表矛盾")
        times.append(_duration(row.get("latency_ms")))
        seconds += _duration(row.get("manual_seconds"))
        if set(row["ranked"][:3]).intersection(case["expected"]):
            correct.add(name)
        required = set(case.get("required", []))
        mandatory += len(required)
        covered += len(required & ranked)
        outside += len((ranked | formal) - set(case["allowed"]))
        wrong += len(formal - set(case.get("citable", [])))
        affirmative += int(not case["expected"] and row["affirmative"])
    exact = {name for name in correct if cases[name]["group"] == "exact"}
    semantic = correct - exact
    return (
        dict(
            exact_hits=len(exact),
            exact_rate=len(exact) / COUNTS["exact"],
            semantic_hits=len(semantic),
            semantic_rate=len(semantic) / COUNTS["semantic"],
            required_found=covered,
            required_total=mandatory,
            unauthorized=outside,
            wrong_citations=wrong,
            false_affirmatives=affirmative,
            manual_seconds=seconds,
            p95_ms=_p95(times),
        ),
        exact,
    )


def evaluate(suite=None, observations=None):
    """Compare frozen A/B/C outputs. Never fabricate unavailable questions, channels or timings."""
    pending = {"state": "pending", "counts": COUNTS, "reason": "待提供双人标注、冻结语料与权限的样本"}
    if suite is None:
        return pending
    cases = _cases(suite)
    fingerprint = digest(suite)
    pending.update(reason="待提供同一批样本的 A、B、C 实测结果", suite_sha256=fingerprint)
    if observations is None:
        return pending
    _check(
        isinstance(observations, dict) and observations.get("suite_sha256") == fingerprint, "样本、权限或版本与评测记录不符"
    )
    runs = observations.get("runs")
    if not isinstance(runs, dict) or any(key not in runs for key in "ABC"):
        return pending
    profiles = {}
    exact = {}
    for key in "ABC":
        if isinstance(runs[key], list) and any(
            isinstance(row, dict)
            and any(row.get(field) is None for field in ("formal", "affirmative", "manual_seconds"))
            for row in runs[key]
        ):
            return {**pending, "reason": "待补齐人工复核时间、正式引用与结论标记"}
        outcome = _profile(cases, runs[key])
        if outcome is None:
            return {**pending, "reason": "有通道不可用、超时或缺少实测状态，请补测"}
        profiles[key], exact[key] = outcome
    a, b, c = [profiles[key]["semantic_hits"] for key in "ABC"]
    safe = all(
        not any(r[k] for k in ("unauthorized", "wrong_citations", "false_affirmatives"))
        for r in profiles.values()
    )
    losses = len(exact["A"] - exact["C"])
    latency = {"state": "pending", "reason": "待同机冷暖对照，每路至少 300 次"}
    trials = observations.get("latency_trials_ms")
    if isinstance(trials, dict) and all(
        isinstance(trials.get(k), list) and len(trials[k]) >= 300 for k in "ABC"
    ):
        values = {k: _p95([_duration(n) for n in trials[k]]) for k in "ABC"}
        latency = {"state": "measured", "p95_ms": values, "within_target": values["C"] <= 600}
    return dict(
        state="scored",
        suite_sha256=fingerprint,
        profiles=profiles,
        semantic_lift_points=100 * (c - a) / COUNTS["semantic"],
        extra_over_light=c - b,
        lost_exact=losses,
        meets_quality_gate=safe and not losses and c - a >= 6 and c - b >= 3,
        latency=latency,
    )


def main():
    import argparse

    parser = argparse.ArgumentParser(description="离线校验 K01 样本与既有实测记录，不调用服务。")
    parser.add_argument("--suite", type=Path, help="经复核的 K01 样本 JSON")
    parser.add_argument("--observations", type=Path, help="同一批样本的 A、B、C 实测 JSON")
    args = parser.parse_args()
    try:
        if args.observations and not args.suite:
            raise ValueError

        def load(path):
            if path is None:
                return None
            if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
                raise ValueError
            return json.loads(path.read_bytes())

        report = evaluate(load(args.suite), load(args.observations))
    except (OSError, ValueError, TypeError, RecursionError):
        print(encode({"state": "pending", "reason": "样本或实测记录无效。请核对分组、标注、冻结摘要与完整性。"}))
        return 2
    print(encode(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
