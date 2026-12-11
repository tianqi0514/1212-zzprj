"""
P2 Compile-Time Inverted Cross-Reference Index (`xref_engine.py`):
- Deterministically scans all `section_blocks`, `section_verdicts`, and `project_nodes`
- Tracks BOTH numeric slots (`facts.*`, `computed.*`) AND controlled non-numeric selections (`tech.*`)!
- Enables O(1) impact radius calculation for `Diff-Audit LOOP` without asking LLM to maintain a semantic graph
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, List, Set

_VAR_RE = re.compile(r"\{\{\s*(facts|computed|tech)\.([a-zA-Z0-9_.\-]+)\s*\}\}")
_INCLUDE_RE = re.compile(r"<!--\s*include:\s*([a-zA-Z0-9_.\-]+)\s*-->")
_VERDICT_RE = re.compile(r"<!--\s*verdict:\s*([^>]+?)\s*-->")


def extract_block_slot_refs(markdown_tpl: str, slot_key: str = "") -> List[str]:
    refs: List[str] = []
    seen: Set[str] = set()

    def _add(k: str) -> None:
        if k and k not in seen:
            seen.add(k)
            refs.append(k)

    if slot_key:
        if slot_key.startswith(("facts.", "computed.", "tech.")):
            _add(slot_key)
        elif slot_key.startswith("tech."):
            _add(slot_key)
        else:
            _add(f"facts.{slot_key}")

    for ns, key in _VAR_RE.findall(markdown_tpl or ""):
        if ns == "tech":
            _add(f"facts.tech.{key}" if not key.startswith("tech.") else f"facts.{key}")
            _add(f"tech.{key}")
        else:
            _add(f"{ns}.{key}")

    for vm in _VERDICT_RE.findall(markdown_tpl or ""):
        m_dep = re.search(r"deps\s*=\s*([^;]+)", vm)
        if m_dep:
            for dep in re.split(r"[,，\s]+", m_dep.group(1).strip()):
                dep = dep.strip()
                if dep:
                    _add(dep)
                    if not dep.startswith(("facts.", "computed.", "tech.")):
                        _add(f"facts.{dep}")
    return refs


def build_xref_index(conn: sqlite3.Connection, project_id: str) -> Dict[str, Any]:
    """
    Build inverted index:
      slot_key -> {
        "affected_nodes": [...],
        "block_refs": [{"block_id", "section_id", "canonical_section", "block_type", "owner", "locked"}],
        "verdict_refs": [{"verdict_id", "section_id", "block_id", "standard_code", "clause_no", "result"}],
        "table_refs": [{"block_id", "section_id", "table_key"}]
      }
    """
    index: Dict[str, Dict[str, Any]] = {}

    def _bucket(k: str) -> Dict[str, Any]:
        if k not in index:
            index[k] = {"affected_nodes": [], "block_refs": [], "verdict_refs": [], "table_refs": []}
        return index[k]

    # 1. Dependency propagation across project_nodes (transitive closure)
    nodes = [dict(r) for r in conn.execute("SELECT node_key, deps_json, referenced_chapters_json FROM project_nodes WHERE project_id=?", (project_id,)).fetchall()]
    direct_deps: Dict[str, List[str]] = {}
    for n in nodes:
        direct_deps[n["node_key"]] = json.loads(n["deps_json"] or "[]")

    def _downstream_nodes(root_key: str) -> List[str]:
        found: List[str] = []
        queue = [root_key]
        seen = {root_key}
        while queue:
            cur = queue.pop(0)
            for nk, deps in direct_deps.items():
                if cur in deps and nk not in seen:
                    seen.add(nk)
                    found.append(nk)
                    queue.append(nk)
        return found

    facts = [dict(r) for r in conn.execute("SELECT fact_key, chapter_scope_json FROM project_facts WHERE project_id=?", (project_id,)).fetchall()]
    fact_chapters: Dict[str, List[str]] = {}
    for f in facts:
        fk = f["fact_key"]
        fact_chapters[fk] = json.loads(f["chapter_scope_json"] or "[]")
        ds = _downstream_nodes(fk)
        _bucket(f"facts.{fk}")["affected_nodes"] = ds
        if fk.startswith("tech."):
            _bucket(fk)["affected_nodes"] = ds

    # 2. Scan all section_blocks
    sec_map = {
        r["id"]: r["canonical_section"]
        for r in conn.execute("SELECT id, canonical_section FROM project_sections WHERE project_id=?", (project_id,)).fetchall()
    }
    blocks = [dict(r) for r in conn.execute("SELECT * FROM section_blocks WHERE project_id=?", (project_id,)).fetchall()]
    for b in blocks:
        csec = sec_map.get(b["section_id"], "")
        refs = extract_block_slot_refs(b["markdown_tpl"], b.get("slot_key") or "")
        bref = {
            "block_id": b["id"],
            "section_id": b["section_id"],
            "canonical_section": csec,
            "block_type": b["block_type"],
            "owner": b["owner"],
            "locked": bool(b["locked"]),
        }
        for rk in refs:
            lst = _bucket(rk)["block_refs"]
            if not any(x["block_id"] == b["id"] for x in lst):
                lst.append(bref)

        # Also map non-numeric tech.* facts by chapter_scope so changing hvac_scheme flags sec.05.2.6/05.2.7/07/08/09 even if not written as {{ tech.* }}!
        for fk, chaps in fact_chapters.items():
            if fk.startswith("tech.") and csec in chaps:
                for k_alias in (f"facts.{fk}", fk):
                    lst = _bucket(k_alias)["block_refs"]
                    if not any(x["block_id"] == b["id"] for x in lst):
                        lst.append(bref)

        # Track auto-included tables
        for tbl_k in _INCLUDE_RE.findall(b["markdown_tpl"] or ""):
            tref = {"block_id": b["id"], "section_id": b["section_id"], "table_key": tbl_k}
            for f in facts:
                if not f["fact_key"].startswith("tech."):
                    tlst = _bucket(f"facts.{f['fact_key']}")["table_refs"]
                    if not any(x["block_id"] == b["id"] and x["table_key"] == tbl_k for x in tlst):
                        tlst.append(tref)

    # 3. Propagate computed.* block_refs back to upstream facts.*
    for f in facts:
        fk = f["fact_key"]
        fb = _bucket(f"facts.{fk}")
        for dn in fb["affected_nodes"]:
            cb = index.get(f"computed.{dn}")
            if cb:
                for br in cb["block_refs"]:
                    if not any(x["block_id"] == br["block_id"] for x in fb["block_refs"]):
                        fb["block_refs"].append(br)

    # 4. Scan section_verdicts
    verdicts = [dict(r) for r in conn.execute("SELECT * FROM section_verdicts WHERE project_id=?", (project_id,)).fetchall()]
    for v in verdicts:
        deps = json.loads(v["deps_json"] or "[]")
        vref = {
            "verdict_id": v["id"],
            "section_id": v["section_id"],
            "block_id": v["block_id"],
            "standard_code": v["standard_code"],
            "clause_no": v["clause_no"],
            "result": v["result"],
        }
        for dep in deps:
            dep_norm = dep if dep.startswith(("facts.", "computed.", "tech.")) else f"facts.{dep}"
            vlst = _bucket(dep_norm)["verdict_refs"]
            if not any(x["verdict_id"] == v["id"] for x in vlst):
                vlst.append(vref)
            # Also ensure the block owning the verdict is in block_refs
            for b in blocks:
                if b["id"] == v["block_id"]:
                    blst = _bucket(dep_norm)["block_refs"]
                    if not any(x["block_id"] == b["id"] for x in blst):
                        blst.append({
                            "block_id": b["id"],
                            "section_id": b["section_id"],
                            "canonical_section": sec_map.get(b["section_id"], ""),
                            "block_type": b["block_type"],
                            "owner": b["owner"],
                            "locked": bool(b["locked"]),
                        })

    return index


def get_impacted_targets(conn: sqlite3.Connection, project_id: str, changed_keys: List[str]) -> Dict[str, Any]:
    """Return impacted nodes, blocks, verdicts and tables for a list of mutated fact/tech keys."""
    idx = build_xref_index(conn, project_id)
    nodes: List[str] = []
    blocks: Dict[str, Dict[str, Any]] = {}
    verdicts: Dict[str, Dict[str, Any]] = {}
    tables: List[Dict[str, Any]] = []

    for ck in changed_keys:
        cands = [ck]
        if ck.startswith("facts."):
            raw = ck[len("facts.") :]
            if raw.startswith("tech."):
                cands.append(raw)
        elif ck.startswith("tech."):
            cands.append(f"facts.{ck}")
        else:
            cands.append(f"facts.{ck}")
        for k in cands:
            b = idx.get(k)
            if not b:
                continue
            for n in b["affected_nodes"]:
                if n not in nodes:
                    nodes.append(n)
            for br in b["block_refs"]:
                blocks[br["block_id"]] = br
            for vr in b["verdict_refs"]:
                verdicts[vr["verdict_id"]] = vr
            for tr in b["table_refs"]:
                if tr not in tables:
                    tables.append(tr)

    return {
        "changed_keys": changed_keys,
        "affected_nodes": nodes,
        "affected_blocks": list(blocks.values()),
        "affected_verdicts": list(verdicts.values()),
        "affected_tables": tables,
    }
