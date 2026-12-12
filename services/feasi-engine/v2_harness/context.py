"""Plan a two-message section request against a caller-supplied chat tokenizer."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Callable, Tuple


LIMITS = MappingProxyType({
    "charter": 1_200,
    "facts": 3_500,
    "contract": 1_500,
    "clauses": 6_500,
    "examples": 6_000,
    "evidence": 3_000,
    "output_and_repair": 6_300,
})
TOTAL = 28_000
_RESERVE = LIMITS["output_and_repair"]


class ContextError(ValueError):
    """No sendable plan exists. No partial request is returned."""

    def __init__(self, slot: str, reason: str, detail: str = ""):
        self.slot = slot
        self.reason = reason
        super().__init__(f"{slot}/{reason} {detail}".rstrip())


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class Snippet:
    id: str
    text: str
    priority: int = 0  # Smaller first. Ties are ordered by opaque ID.


@dataclass(frozen=True)
class SectionInput:
    project_id: str
    ledger_version: int
    ledger_sha256: str
    section_id: str
    task: str
    charter: str
    frozen_facts: str
    cross_section_contract: str
    required_clause_ids: tuple[str, ...]
    clauses: tuple[Snippet, ...]
    examples: tuple[Snippet, ...] = ()
    evidence: tuple[Snippet, ...] = ()
    no_clause_reason: str = ""


@dataclass(frozen=True)
class Omission:
    slot: str
    id: str
    attempted_slot_tokens: int
    limit: int
    reason: str = "slot_budget_exceeded"


@dataclass(frozen=True)
class ContextPlan:
    messages: tuple[Message, Message]
    input_tokens: int
    reserved_tokens: int
    # Six measured input charges followed by the reserved allowance.
    allocation: tuple[tuple[str, int], ...]
    prefix_sha256: str
    request_sha256: str
    included: tuple[tuple[str, str], ...]
    omitted: tuple[Omission, ...]


Counter = Callable[[Tuple[Message, Message]], int]


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(messages: tuple[Message, Message]) -> str:
    data = _json([[m.role, m.content] for m in messages])
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _require(value: str, slot: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContextError(slot, "missing")


def _ordered(items: tuple[Snippet, ...], slot: str) -> list[Snippet]:
    seen = set()
    for item in items:
        _require(item.id, slot)
        _require(item.text, slot)
        if type(item.priority) is not int:
            raise ContextError(slot, "invalid_priority", item.id)
        if item.id in seen:
            raise ContextError(slot, "duplicate_id", item.id)
        seen.add(item.id)
    return sorted(items, key=lambda item: (item.priority, item.id))


def plan_section(source: SectionInput, *, count_tokens: Counter) -> ContextPlan:
    """The counter must count the *whole* request including generation framing.

    System and empty-user overhead is charged to charter. Other slots pay the
    exact marginal cost of extending that same pair of messages. No truncation,
    cross-slot borrowing, provider calls or approximate token-count fallback.
    """
    _require(source.charter, "charter")
    _require(source.project_id, "facts")
    _require(source.frozen_facts, "facts")
    if (type(source.ledger_version) is not int or source.ledger_version < 1
            or not isinstance(source.ledger_sha256, str)
            or not re.fullmatch(r"[a-f0-9]{64}", source.ledger_sha256)):
        raise ContextError("facts", "invalid_ledger")
    _require(source.section_id, "contract")
    _require(source.task, "contract")
    _require(source.cross_section_contract, "contract")
    required = source.required_clause_ids
    for key in required:
        _require(key, "clauses")
    if len(set(required)) != len(required):
        raise ContextError("clauses", "duplicate_requirement")
    clauses = _ordered(source.clauses, "clauses")
    supplied = {item.id for item in clauses}
    if set(required) - supplied:
        raise ContextError("clauses", "missing_ids", ", ".join(sorted(set(required) - supplied)))
    if supplied - set(required):
        raise ContextError("clauses", "unexpected_ids")
    if not required:
        _require(source.no_clause_reason, "clauses")
    elif source.no_clause_reason:
        raise ContextError("clauses", "contradictory_scope")

    def measure(body: str) -> tuple[tuple[Message, Message], int]:
        pair = (Message("system", source.charter), Message("user", body))
        value = count_tokens(pair)
        if type(value) is not int or value < 1:
            raise ContextError("tokenizer", "invalid_count")
        return pair, value

    used = {name: 0 for name in LIMITS}
    used["output_and_repair"] = _RESERVE
    messages, total = measure("")
    if total > LIMITS["charter"]:
        raise ContextError("charter", "over_limit", f"{total}/{LIMITS['charter']}")
    used["charter"] = total
    included, omitted = [], []

    def add(slot: str, record: dict, *, optional: bool = False) -> None:
        nonlocal messages, total
        current = messages[1].content
        line = _json({"slot": slot, **record})
        candidate, new_total = measure(current + ("\n" if current else "") + line)
        if new_total < total:
            raise ContextError("tokenizer", "negative_increment", slot)
        charge = used[slot] + new_total - total
        if charge > LIMITS[slot]:
            if optional:
                omitted.append(Omission(slot, record["id"], charge, LIMITS[slot]))
                return
            raise ContextError(slot, "over_limit", f"{charge}/{LIMITS[slot]}")
        used[slot] = charge
        messages, total = candidate, new_total
        if "id" in record:
            included.append((slot, record["id"]))

    add("facts", {
        "project_id": source.project_id, "ledger_version": source.ledger_version,
        "ledger_sha256": source.ledger_sha256, "text": source.frozen_facts,
    })
    prefix = _digest(messages)
    add("contract", {
        "section_id": source.section_id, "task": source.task,
        "text": source.cross_section_contract,
    })
    if not clauses:
        add("clauses", {"not_applicable": source.no_clause_reason})
    for item in clauses:
        add("clauses", {"id": item.id, "text": item.text})
    for slot, items in (("examples", source.examples), ("evidence", source.evidence)):
        for item in _ordered(items, slot):
            add(slot, {"id": item.id, "text": item.text}, optional=True)
    if measure(messages[1].content)[1] != total:
        raise ContextError("tokenizer", "unstable_count")
    if total + _RESERVE > TOTAL:
        raise ContextError("request", "over_limit")
    return ContextPlan(messages, total, _RESERVE, tuple(used.items()), prefix,
                       _digest(messages), tuple(included), tuple(omitted))
