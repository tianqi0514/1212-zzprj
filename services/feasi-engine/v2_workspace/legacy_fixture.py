"""Synthetic v0.5 column projection. No legacy imports, credentials, prompts or default paths."""
from __future__ import annotations
import sqlite3

from .legacy_backup import OLD
from .storage import digest, encode

PILOT = "prj-0000000001"
OTHER = "prj-0000000002"
FORMULA = "round(class_count * students_per_class)"

# Column names follow db.py. Unused fields, unrelated tables, old triggers and seed catalogues are deliberately absent.
SCHEMA = """
CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT,region TEXT,industry TEXT,sub_industry TEXT,build_type TEXT,pack_id TEXT,current_ledger_version INTEGER);
CREATE TABLE project_facts(id TEXT PRIMARY KEY,project_id TEXT,fact_key TEXT,value_json TEXT,unit TEXT,status TEXT,source_type TEXT,source_ref_json TEXT,UNIQUE(project_id,fact_key));
CREATE TABLE project_sources(id TEXT PRIMARY KEY,project_id TEXT,kind TEXT,title TEXT,file_path TEXT,usage_policy TEXT,excerpt TEXT);
CREATE TABLE project_nodes(id TEXT PRIMARY KEY,project_id TEXT,node_key TEXT,value_json TEXT,unit TEXT,status TEXT,formula_expr TEXT,rule_code TEXT);
CREATE TABLE project_ledgers(id TEXT PRIMARY KEY,project_id TEXT,version INTEGER,ledger_sha256 TEXT,facts_snapshot_json TEXT,nodes_snapshot_json TEXT,tech_contract_json TEXT,basis_snapshot_json TEXT);
CREATE TABLE project_sections(id TEXT PRIMARY KEY,project_id TEXT,canonical_section TEXT,title TEXT,ledger_version INTEGER);
CREATE TABLE section_blocks(id TEXT PRIMARY KEY,project_id TEXT,section_id TEXT,sort_order INTEGER,block_type TEXT,rendered_text TEXT,owner TEXT,locked INTEGER,version INTEGER);
CREATE TABLE section_patches(id TEXT PRIMARY KEY,project_id TEXT,section_id TEXT,block_id TEXT,status TEXT);
CREATE TABLE section_verdicts(id TEXT PRIMARY KEY,project_id TEXT,section_id TEXT,block_id TEXT,result TEXT);
CREATE TABLE project_exports(id TEXT PRIMARY KEY,project_id TEXT,ledger_version INTEGER,file_path TEXT,sha256 TEXT);
"""


def fixture(root):
    """Return an open synthetic WAL writer so the caller can exercise backup of committed WAL pages."""
    root.mkdir(mode=0o700)
    db = sqlite3.connect(root / OLD)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.executescript(SCHEMA)
    for name, content in (
        ("assets/task.txt", "合成任务书\n学校办学规模 36 班。"),
        ("templates/layout.txt", "合成模板"),
        ("exports/history.txt", "合成历史制品"),
    ):
        (root / name).parent.mkdir(mode=0o700)
        (root / name).write_bytes(content.encode())
    for pid in (PILOT, OTHER):
        project = dict(
            id=pid,
            name="合成项目",
            region="示例地区",
            industry="教育设施",
            sub_industry="小学",
            build_type="新建",
            pack_id="pack-edu",
        )
        db.execute(
            "INSERT INTO projects VALUES(?,?,?,?,?,?,?,?)", (*project.values(), int(pid == PILOT))
        )
    db.execute(
        "INSERT INTO project_sources VALUES ('src',?,'client_file','合成任务书.txt','assets/task.txt','FACT_ALLOWED','36 班')",
        (PILOT,),
    )
    facts = {}
    for k, value, unit, source, ref in (
        ("class_count", 36, "班", "client_input", {"source_id": "src", "quote": "36 班"}),
        ("students_per_class", 50, "人/班", "pack_default", {}),
        (
            "above_ground_area_m2",
            28000,
            "m²",
            "client_input",
            {"source_id": "src", "quote": "不存在的引句"},
        ),
        ("land_area_m2", None, "m²", "client_input", {}),
    ):
        # Mimic a legacy defect: even an empty input can arrive with a positive status.
        facts[k] = dict(value=value, unit=unit, status="CONFIRMED", source_ref=ref)
        db.execute(
            "INSERT INTO project_facts VALUES(?,?,?,?,?,?,?,?)",
            (k, PILOT, k, encode(value), unit, "CONFIRMED", source, encode(ref)),
        )
    nodes = {"total_students": dict(value=1800, unit="人", status="DERIVED", formula_expr=FORMULA)}
    db.execute(
        "INSERT INTO project_nodes VALUES ('node',?,'total_students','1800','人','DERIVED',?,'R06')",
        (PILOT, FORMULA),
    )
    db.row_factory = sqlite3.Row
    proj = dict(db.execute("SELECT * FROM projects WHERE id=?", (PILOT,)).fetchone())
    proj.pop("current_ledger_version")
    core = dict(project=proj, facts=facts, nodes=nodes, tech_contract={}, basis_ids=[])
    # Old publication used the canonical JSON of this projection.
    db.execute(
        "INSERT INTO project_ledgers VALUES ('ledger',?,1,?,?,?,'{}','[]')",
        (PILOT, digest(core), encode(facts), encode(nodes)),
    )
    db.execute("INSERT INTO project_sections VALUES ('section',?,'sec.03','需求分析',1)", (PILOT,))
    db.executemany(
        "INSERT INTO section_blocks VALUES (?,?, 'section',?,?,?,?,?,?)",
        [
            ("p2", PILOT, 2, "paragraph", "合成受保护段落", "human", 1, 3),
            ("p1", PILOT, 1, "paragraph", "合成旧稿正文", "ai", 0, 1),
            ("table", PILOT, 3, "table", "合成历史表格", "human", 1, 2),
        ],
    )
    db.execute("INSERT INTO section_verdicts VALUES ('check',?,'section','p1','pass')", (PILOT,))
    db.execute("INSERT INTO section_patches VALUES ('patch',?,'section','p2','pending')", (PILOT,))
    db.execute(
        "INSERT INTO project_exports VALUES ('export',?,1,'exports/history.txt',?)",
        (PILOT, digest((root / "exports/history.txt").read_bytes())),
    )
    db.commit()
    return db
