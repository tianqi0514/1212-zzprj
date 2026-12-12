"""Offline K01 collection from authorized projections only. No live project, network or model client."""
from __future__ import annotations

import argparse
from contextlib import closing
from heapq import nlargest
import json
import math
import os
from pathlib import Path
import sqlite3
from time import perf_counter

from . import library, weknora
from .storage import Problem, digest, encode, identifier, string
from .weknora import _check


def _corpus(db, source):
    # Keep the same source/anchor order and matching rules as the workbench.
    db.execute(
        "CREATE TABLE v2_anchors(project_id,source_id,anchor_id,content,PRIMARY KEY(source_id,anchor_id))"
    )
    docs, refs = {}, {}
    for doc in source["documents"]:
        sid = identifier(doc["source_id"])
        _check(sid not in docs and doc["kind"] in ("standard", "report"), "原件或类型无效")
        _check(isinstance(doc["name"], str) and isinstance(doc["edition"], str), "请保留原件名和版次")
        docs[sid] = doc
        for row in doc["anchors"]:
            aid = identifier(row["id"])
            _check(
                isinstance(row["label"], str) and row["text_sha256"] == digest(row["text"].encode()), "锚点摘要不符"
            )
            db.execute("INSERT INTO v2_anchors VALUES('frozen',?,?,?)", (sid, aid, encode(row)))
        refs[sid] = [
            sid + ":" + r["anchor_id"]
            for r in library._anchors(db, "frozen", doc)
            if not r["manual"] and r["text"].strip()
        ]
    _check(bool(docs), "缺少授权语料")
    return docs, refs


class Vectors:
    """Brute force cosine search over an explicit, small per-question allowlist."""

    def __init__(self, source, suite, fingerprint, grants, refs):
        _check(
            source["embedding"] == suite["embedding"] and source["suite_sha256"] == fingerprint,
            "向量模型或冻结题集不一致",
        )
        self.dimension = None
        _check(set(source["anchors"]) == {ref for group in refs.values() for ref in group}, "向量与本地锚点不一致")
        questions = {k for k, grant in grants.items() if grant["augment"] and grant["sources"]}
        _check(set(source["questions"]) == questions, "题目向量与授权范围不一致")
        self.anchors = {ref: self._unit(v) for ref, v in source["anchors"].items()}
        self.queries = {k: self._unit(v) for k, v in source["questions"].items()}

    def _unit(self, vector):
        _check(
            isinstance(vector, list)
            and 0 < len(vector) <= 8192
            and all(type(x) in (int, float) and -1e50 < x < 1e50 for x in vector),
            "向量格式不符",
        )
        self.dimension = self.dimension or len(vector)
        _check(len(vector) == self.dimension, "向量维度不一致")
        length = math.hypot(*vector)
        _check(length > 0, "空向量")
        return tuple(x / length for x in vector)

    def nearest(self, key, allowed):
        query = self.queries[key]
        ranked = ((math.fsum(a * b for a, b in zip(self.anchors[ref], query)), ref) for ref in allowed)
        return {ref for score, ref in nlargest(5, ranked) if score > 0}


def _row(key, ranked, latency, status):
    return dict(
        id=key,
        ranked=ranked,
        latency_ms=latency,
        status=status,
        affirmative=None,
        formal=None,
        manual_seconds=None,
    )


def _replay(replies, fingerprint, grants):
    _check(replies["suite_sha256"] == fingerprint, "C 路实测版本不符")
    records = {}
    for row in replies["rows"]:
        key = row["id"]
        _check(key in grants and key not in records, "C 路缺题或题目重复")
        ranked = [x["source_id"] + ":" + x["anchor_id"] for x in row["results"]]
        weknora._refs(ranked)
        # Preserve out-of-scope returned IDs for the safety gate; never read those originals.
        status = row["sidecar"]
        _check(isinstance(status, str) and status, "缺少实测状态")
        if status in ("ok", "empty") or (status == "disabled" and not grants[key]["augment"]):
            status = "ok" if ranked else "empty"
        records[key] = _row(key, ranked, weknora._duration(row["latency_ms"]), status)
    _check(records.keys() == grants.keys(), "C 路结果不完整")
    return list(records.values())


def collect(suite, corpus, policy, vectors=None, replies=None):
    cases = weknora._cases(suite)
    fingerprint = digest(suite)
    _check(
        corpus["release"] == policy["release"] == suite["release"]
        and suite["corpus_sha256"] == digest(corpus)
        and suite["policy_sha256"] == digest(policy),
        "冻结材料或授权不符",
    )
    grants = policy["grants"]
    _check(grants.keys() == cases.keys(), "请提供每道题的独立授权范围")
    runs = {"A": []}
    with closing(sqlite3.connect(":memory:")) as db:
        docs, refs = _corpus(db, corpus)
        if vectors is not None:
            local = Vectors(vectors, suite, fingerprint, grants, refs)
            runs["B"] = []
        for key, case in cases.items():
            grant = grants[key]
            sources = grant["sources"]
            _check(
                isinstance(sources, list)
                and len(set(sources)) == len(sources)
                and grant["kind"] in ("standard", "report")
                and type(grant["augment"]) is bool
                and all(docs[sid]["kind"] == grant["kind"] for sid in sources),
                "题目来源范围不符",
            )
            allowed = [doc for sid, doc in docs.items() if sid in sources]
            terms = library._normalized(string(case["question"], "检索词", 160)).split()
            for channel, rows in runs.items():
                start = perf_counter()
                extra = set()
                if channel == "B" and sources and grant["augment"]:
                    extra = local.nearest(key, (ref for sid in sources for ref in refs[sid]))
                _, hits = library._search(db, "frozen", allowed, terms, {}, False, 0, extra)
                ranked = [r["source_id"] + ":" + r["anchor_id"] for r in hits]
                rows.append(_row(key, ranked, (perf_counter() - start) * 1000, "ok" if ranked else "empty"))
    if replies is not None:
        runs["C"] = _replay(replies, fingerprint, grants)
    return dict(suite_sha256=fingerprint, runs=runs)


def _load(path):
    if path is None:
        return None
    _check(path.is_file() and path.stat().st_size <= 32 * 1024 * 1024, "输入文件不可读或过大")
    return json.loads(path.read_bytes())


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线 K01 批量采集。只读取指定的授权 JSON 投影，不访问在线服务。")
    for key in ("corpus", "policy", "suite", "vectors", "replies", "output"):
        parser.add_argument("--" + key, type=Path, required=key in ("corpus", "policy"))
    args = parser.parse_args(argv)
    try:
        corpus, policy = _load(args.corpus), _load(args.policy)
        if not args.suite and not args.output and not args.vectors and not args.replies:
            print(encode(dict(corpus_sha256=digest(corpus), policy_sha256=digest(policy))))
            return 0
        _check(args.suite and args.output, "需要题集和输出文件")
        observed = collect(_load(args.suite), corpus, policy, _load(args.vectors), _load(args.replies))
        payload = encode(observed).encode()
        with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as target:
            target.write(payload)
        print(
            encode(
                dict(
                    state="pending",
                    reason="需补齐三路记录及人工核对项",
                    runs={k: len(v) for k, v in observed["runs"].items()},
                )
            )
        )
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, Problem, sqlite3.Error):
        print(encode(dict(state="pending", reason="请核对冻结摘要、授权、题集、向量、实测格式与输出路径")))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
