"""Offline publication and patch preconditions for immutable report snapshots.

The server constructs these records from validated data. In particular Head,
Checks and PatchBasis must never come from untrusted form fields. Run the same
checks inside the transaction that advances the head or publishes an artifact.
This module does not run V1–V7, authenticate users, or perform persistence.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Tuple


RULES = tuple("V%d" % i for i in range(1, 8))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(value: str) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def _positive(value: int) -> bool:
    return type(value) is int and value > 0


@dataclass(frozen=True)
class Block:
    block_id: str
    version: int
    kind: str
    source: str  # Canonical AST serialization, including bindings and author locks.
    rendered: str  # Deterministic text or semantic projection of a table / figure.
    stale: bool

    @cached_property
    def _sha256(self) -> str:
        return _hash_record("block/1", self)

    def digest(self) -> str:
        return self._sha256


@dataclass(frozen=True)
class Section:
    section_id: str
    title: str
    ledger_version: int
    ledger_sha256: str
    maturity: str
    status: str
    blocks: Tuple[Block, ...]


@dataclass(frozen=True)
class Draft:
    project_id: str
    document_id: str
    draft_version: int
    ledger_version: int
    ledger_sha256: str
    # Include the ordered section manifest, industry pack, evidence, assets,
    # template, compiler and ruleset hashes in this server-side input manifest.
    manifest_sha256: str
    sections: Tuple[Section, ...]

    @cached_property
    def _sha256(self) -> str:
        return _hash_record("draft/1", self)

    def digest(self) -> str:
        return self._sha256


def _hash_record(schema: str, record) -> str:
    payload = json.dumps(
        # Same canonical JSON as dataclasses.asdict, without cloning immutable
        # text/tuples recursively or including the per-instance digest cache.
        [schema, record], ensure_ascii=False, sort_keys=True,
        default=lambda item: {key: getattr(item, key) for key in item.__dataclass_fields__},
        allow_nan=False, separators=(",", ":"),
    )
    return sha256(payload.encode("utf-8"))


@dataclass(frozen=True)
class Head:
    """Current server pointer, including changes not yet frozen into the ledger."""

    project_id: str
    document_id: str
    draft_version: int
    draft_sha256: str
    ledger_version: int
    ledger_sha256: str
    manifest_sha256: str
    # Compare a canonical projection of live inputs with that of the ledger.
    # None means unavailable, never implicitly clean.
    live_matches_ledger: Optional[bool]
    required_sections: Tuple[str, ...]


@dataclass(frozen=True)
class Checks:
    """Trusted results against this exact draft, assembled at read time."""

    draft_sha256: str
    passed_rules: Tuple[str, ...]  # Only project-wide passes, never per-section OR.
    blind_review_complete: bool  # Includes explicitly verified non-applicability.
    approved: bool
    open_blanks: int
    unresolved_blockers: int  # Includes disputed verdicts and unverified citations.
    pending_patches: int


@dataclass(frozen=True)
class Decision:
    mode: str
    draft_sha256: str
    blockers: Tuple[str, ...]
    warnings: Tuple[str, ...]

    @property
    def allowed(self) -> bool:
        return not self.blockers


def preflight(draft: Draft, head: Head, checks: Optional[Checks], *, mode: str) -> Decision:
    """Review permits incomplete work with warnings. Integrity faults always block."""
    if mode not in ("review", "final"):
        raise ValueError("mode must be review or final")
    digest = draft.digest()
    fatal, gaps = [], []
    if not draft.project_id.strip() or not draft.document_id.strip() or (
        draft.project_id, draft.document_id
    ) != (head.project_id, head.document_id):
        fatal.append("DOCUMENT_MISMATCH")
    if (not _positive(draft.draft_version) or not _positive(head.draft_version)
            or draft.draft_version != head.draft_version or digest != head.draft_sha256):
        fatal.append("STALE_DRAFT")
    if (not _positive(draft.ledger_version) or not _positive(head.ledger_version)
            or draft.ledger_version != head.ledger_version
            or not _digest(draft.ledger_sha256) or draft.ledger_sha256 != head.ledger_sha256):
        fatal.append("STALE_LEDGER")
    if not _digest(draft.manifest_sha256) or draft.manifest_sha256 != head.manifest_sha256:
        fatal.append("STALE_MANIFEST")
    if head.live_matches_ledger is not True:
        gaps.append("UNPUBLISHED_FACTS")
    required = head.required_sections
    ids = tuple(s.section_id for s in draft.sections)
    if not required or len(set(required)) != len(required) or any(not k.strip() for k in required):
        fatal.append("INVALID_OUTLINE")
    if not ids or len(set(ids)) != len(ids) or any(k not in required for k in ids):
        fatal.append("INVALID_SECTIONS")
    present = set(ids)
    if tuple(k for k in required if k in present) != ids:
        fatal.append("SECTION_ORDER")
    gaps.extend("MISSING_SECTION:" + k for k in required if k not in present)

    block_ids = set()
    for sec in draft.sections:
        sid = sec.section_id
        if (not _positive(sec.ledger_version) or sec.ledger_version != draft.ledger_version
                or sec.ledger_sha256 != draft.ledger_sha256):
            fatal.append("MIXED_LEDGER:" + sid)
        if sec.maturity != "FULL" or sec.status not in ("ready", "audited"):
            gaps.append("INCOMPLETE:" + sid)
        if not sec.title.strip() or not any(
            b.kind in ("paragraph", "table", "figure", "list", "equation")
            and b.source.strip() and b.rendered.strip() for b in sec.blocks
        ):
            gaps.append("EMPTY_SECTION:" + sid)
        for block in sec.blocks:
            key = block.block_id
            if not key.strip() or key in block_ids or not _positive(block.version):
                fatal.append("INVALID_BLOCK:" + key)
            block_ids.add(key)
            if block.kind == "blank":
                gaps.append("BLANK:" + key)
            elif block.kind not in ("paragraph", "table", "figure", "list", "equation", "heading"):
                fatal.append("UNKNOWN_KIND:" + key)
            elif not block.source.strip() or not block.rendered.strip():
                gaps.append("EMPTY_BLOCK:" + key)
            if block.stale is not False:
                gaps.append("STALE_BLOCK:" + key)
    if checks is None or checks.draft_sha256 != digest:
        gaps.append("MISSING_OR_STALE_CHECKS")
    else:
        gaps.extend("NOT_PASSED:" + code for code in RULES if code not in checks.passed_rules)
        if checks.blind_review_complete is not True:
            gaps.append("BLIND_REVIEW_REQUIRED")
        if checks.approved is not True:
            gaps.append("SIGNOFF_REQUIRED")
        for field in ("open_blanks", "unresolved_blockers", "pending_patches"):
            count = getattr(checks, field)
            if type(count) is not int or count != 0:
                gaps.append(field.upper())
    if mode == "final":
        fatal.extend(gaps)
    return Decision(mode, digest, tuple(fatal), tuple(gaps) if mode == "review" else ())


@dataclass(frozen=True)
class PatchBasis:
    """Read from the pending patch row. Draft digest binds project and ledger too."""

    status: str
    draft_sha256: str
    block_id: str
    block_version: int
    block_sha256: str


def patch_conflicts(draft: Draft, head: Head, patch: PatchBasis) -> Tuple[str, ...]:
    """Check the base of a human-approved edit, not the proposed content itself."""
    current = preflight(draft, head, None, mode="review")
    reasons = list(current.blockers)
    if head.live_matches_ledger is not True:
        reasons.append("UNPUBLISHED_FACTS")
    if patch.status != "pending":
        reasons.append("PATCH_NOT_PENDING")
    if patch.draft_sha256 != current.draft_sha256:
        reasons.append("PATCH_BASE_CHANGED")
    matches = [b for s in draft.sections for b in s.blocks if b.block_id == patch.block_id]
    if (len(matches) != 1 or not _positive(patch.block_version)
            or patch.block_version != matches[0].version or patch.block_sha256 != matches[0].digest()):
        reasons.append("PATCH_BLOCK_CHANGED")
    return tuple(reasons)
