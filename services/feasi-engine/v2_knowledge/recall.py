"""Read-only sidecar boundary for Tencent/WeKnora v0.9.1.

The host owns authentication, authorization, trusted query templates and storage.
No network or model client is imported here. Both dependencies are injected.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Callable, Protocol


@dataclass(frozen=True)
class Scope:
    tenant_id: str
    project_id: str
    principal_id: str
    release_id: str


@dataclass(frozen=True)
class Binding:
    """One remote chunk mapped to a local asset revision, from a trusted manifest."""

    knowledge_id: str
    chunk_id: str
    content_sha256: str
    asset_ref: str
    source_sha256: str


@dataclass(frozen=True)
class Grant:
    """Fresh, server-side authorization for a single query and a single KB."""

    scope: Scope
    query_id: str
    public_query: str
    kb_id: str
    policy_revision: str
    bindings: tuple[Binding, ...]


@dataclass(frozen=True)
class Candidate:
    """Local references only. A separate local review must issue any citation."""

    asset_ref: str
    source_sha256: str

    @property
    def citable(self) -> bool:
        return False


@dataclass(frozen=True)
class Result:
    status: str
    candidates: tuple[Candidate, ...] = ()


class Transport(Protocol):
    def post(self, path: str, payload: dict, *, timeout_s: float) -> tuple[int, bytes]:
        """Enforce deadline and response size; inject scoped credentials in the host."""
        ...


Resolve = Callable[[Scope, str], Grant | None]
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_DIGEST = re.compile("[a-f0-9]{64}")
MAX_RESPONSE_BYTES = 256 * 1024
TIMEOUT_S = 0.8


def _allowed(grant: Grant | None, scope: Scope, query_id: str) -> bool:
    if not grant or grant.scope != scope or grant.query_id != query_id:
        return False
    if not _ID.fullmatch(grant.kb_id) or not grant.policy_revision.strip():
        return False
    if not grant.public_query.strip() or len(grant.public_query) > 160:
        return False
    if not isinstance(grant.bindings, tuple) or not grant.bindings:
        return False
    pairs = set()
    for b in grant.bindings:
        pair = (b.knowledge_id, b.chunk_id)
        if pair in pairs or not all(_ID.fullmatch(i) for i in pair):
            return False
        if not b.asset_ref.strip() or not all(
            _DIGEST.fullmatch(digest) for digest in (b.content_sha256, b.source_sha256)
        ):
            return False
        pairs.add(pair)
    return len({doc for doc, _ in pairs}) <= 20


def _parse(raw: bytes, grant: Grant, count: int) -> Result:
    if not isinstance(raw, bytes) or len(raw) > MAX_RESPONSE_BYTES:
        return Result("invalid_response")
    envelope = json.loads(raw.decode("utf-8"))
    if not isinstance(envelope, dict) or envelope.get("success") is not True:
        return Result("invalid_response")
    rows = envelope.get("data")
    if not isinstance(rows, list) or len(rows) > count:
        return Result("invalid_response")
    manifest = {(b.knowledge_id, b.chunk_id): b for b in grant.bindings}
    found: dict[Candidate, None] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("content"), str):
            return Result("invalid_response")
        # knowledge_base_id is omitempty in v0.9.1. This request names only one
        # KB and every hit must also match the authorized document/chunk pair.
        if row.get("knowledge_base_id", grant.kb_id) != grant.kb_id:
            return Result("scope_mismatch")
        binding = manifest.get((row.get("knowledge_id"), row.get("id")))
        if not binding:
            return Result("scope_mismatch")
        if not row["content"].strip() or sha256(row["content"].encode()).hexdigest() != binding.content_sha256:
            return Result("stale_index")
        found[Candidate(binding.asset_ref, binding.source_sha256)] = None
    return Result("ok" if found else "empty", tuple(found))


def recall(scope: Scope, query_id: str, *, resolve: Resolve,
           transport: Transport | None = None, match_count: int = 5) -> Result:
    """Retrieve optional suggestions. Local search remains independent on all paths."""
    if transport is None:
        return Result("disabled")
    if type(match_count) is not int or not 1 <= match_count <= 10:
        return Result("invalid_request")
    if not isinstance(query_id, str) or not _ID.fullmatch(query_id):
        return Result("invalid_request")
    try:
        if not all(s.strip() for s in (scope.tenant_id, scope.project_id,
                                       scope.principal_id, scope.release_id)):
            return Result("denied")
        grant = resolve(scope, query_id)
        if grant is None or not _allowed(grant, scope, query_id):
            return Result("denied")
    except Exception:
        return Result("denied")
    path = f"/api/v1/knowledge-bases/{grant.kb_id}/hybrid-search?resource_urls=handle"
    payload = {
        "query_text": grant.public_query,
        "knowledge_ids": sorted({b.knowledge_id for b in grant.bindings}),
        "match_count": match_count,
        "skip_context_enrichment": True,
    }
    try:
        status, raw = transport.post(path, payload, timeout_s=TIMEOUT_S)
    except TimeoutError:
        return Result("timeout")
    except Exception:
        return Result("unavailable")
    if status != 200:
        return Result("denied" if status in (401, 403) else "unavailable")
    try:
        result = _parse(raw, grant, match_count)
    except (ValueError, TypeError, RecursionError):
        return Result("invalid_response")
    if result.candidates:
        # An operator may have revoked access or replaced the source in flight.
        try:
            if resolve(scope, query_id) != grant:
                return Result("authorization_changed")
        except Exception:
            return Result("denied")
    return result
