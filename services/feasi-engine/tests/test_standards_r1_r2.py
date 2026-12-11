import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import ai_refiner  # noqa: E402
import standards_engine  # noqa: E402
from ai_refiner import (  # noqa: E402
    ENTITY_KEYS,
    distill_reference_chunk_with_ai,
    extract_report_entities_with_ai,
)
from db import get_conn, init_db, utc_now  # noqa: E402
from pdf_extractor import extract_targeted_sections, validate_pdf_file  # noqa: E402
from standards_engine import (  # noqa: E402
    CODE_RE,
    apply_repeal_backfill,
    clean_extracted_code,
    deterministic_standalone_id,
    extract_file_preview,
    infer_superseded,
    ingest_standard_files,
    normalize_code,
)

STD_DIR = Path("/data/tianqi-1209-写作/workspace/standards")
STD_SEARCH_ROOTS = [
    STD_DIR,
    Path("/data/tianqi-1209-写作/workspace/eval_corpus"),
    Path("/data/tianqi-1209-写作/client-assets-backup/可研标准规范依据"),
    ENGINE_DIR.parent.parent / "可研标准规范依据",
]


def _resolve_std_file(filename: str) -> Path:
    for root in STD_SEARCH_ROOTS:
        direct = root / filename
        if direct.exists():
            return direct
        if root.exists():
            for hit in root.rglob(filename):
                return hit
    return STD_DIR / filename


def _write_minimal_xlsx(xlsx_path: Path, rows):
    """Create a valid minimal .xlsx with inlineStr cells for testing."""
    sheet_rows = []
    for r_idx, row in enumerate(rows, 1):
        cells = []
        for c_idx, val in enumerate(row):
            col_letter = chr(ord("A") + c_idx)
            ref = f"{col_letter}{r_idx}"
            cells.append(
                f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>'
            )
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        '</worksheet>'
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    with zipfile.ZipFile(xlsx_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", wb_xml)
        z.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)


class TestStandardsR1R2(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_test_m1_")
        self.tmp_path = Path(self.tmpdir.name)
        self.test_db = str(self.tmp_path / "test_archive.db")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_01_db_migration_idempotent_on_legacy_fixture(self):
        # Create a legacy pre-M1/M2 SQLite DB fixture inside TemporaryDirectory (never touching live archive.db)
        legacy_conn = sqlite3.connect(self.test_db)
        with legacy_conn:
            legacy_conn.executescript(
                """
                CREATE TABLE standards (
                    id TEXT PRIMARY KEY, seq INTEGER, name TEXT NOT NULL, code TEXT NOT NULL,
                    code_aliases_json TEXT NOT NULL DEFAULT '[]', category TEXT DEFAULT '',
                    sub_category TEXT DEFAULT '', industry TEXT DEFAULT '通用', region TEXT DEFAULT '全国',
                    investment_type TEXT DEFAULT '通用', issuer TEXT DEFAULT '', publish_date TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active', superseded_by TEXT DEFAULT '',
                    recommended_wording TEXT DEFAULT '', raw_note TEXT DEFAULT '', file_path TEXT DEFAULT '',
                    file_linked INTEGER NOT NULL DEFAULT 0, refined INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
                );
                CREATE TABLE standard_params (
                    id TEXT PRIMARY KEY, standard_id TEXT NOT NULL, param_key TEXT NOT NULL,
                    param_val TEXT NOT NULL, clause_ref TEXT DEFAULT '', excerpt TEXT DEFAULT '',
                    confirmed INTEGER NOT NULL DEFAULT 0, source_tier TEXT NOT NULL DEFAULT 'tier1',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE history_reports (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, file_path TEXT NOT NULL, file_sha256 TEXT NOT NULL,
                    report_date TEXT DEFAULT '', industry TEXT DEFAULT '教育设施', region TEXT DEFAULT '北京市',
                    project_nature TEXT DEFAULT '新建', outline_type TEXT DEFAULT '304十章',
                    total_chars INTEGER NOT NULL DEFAULT 0, table_count INTEGER NOT NULL DEFAULT 0,
                    comment_count INTEGER NOT NULL DEFAULT 0, issue_count INTEGER NOT NULL DEFAULT 0,
                    archived INTEGER NOT NULL DEFAULT 0, benchmarks_json TEXT NOT NULL DEFAULT '{}',
                    outline_map_json TEXT NOT NULL DEFAULT '[]', forbidden_terms_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE report_lint_issues (
                    id TEXT PRIMARY KEY, report_id TEXT NOT NULL, issue_type TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'blocker', location TEXT NOT NULL,
                    snippet TEXT NOT NULL, fix_advice TEXT NOT NULL, quarantined INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE reference_chunks (
                    id TEXT PRIMARY KEY, report_id TEXT NOT NULL, canonical_section TEXT NOT NULL,
                    sub_key TEXT NOT NULL, title TEXT NOT NULL, raw_excerpt TEXT NOT NULL,
                    sanitized_text TEXT NOT NULL, structure_json TEXT NOT NULL DEFAULT '[]',
                    dimensions_json TEXT NOT NULL DEFAULT '[]', tables_json TEXT NOT NULL DEFAULT '[]',
                    forbidden_terms_json TEXT NOT NULL DEFAULT '[]', refined INTEGER NOT NULL DEFAULT 0,
                    confirmed INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
                );
                """
            )
        legacy_conn.close()

        init_db(self.test_db)
        init_db(self.test_db)

        conn = get_conn(self.test_db)
        std_cols = {r[1] for r in conn.execute("PRAGMA table_info(standards)").fetchall()}
        param_cols = {r[1] for r in conn.execute("PRAGMA table_info(standard_params)").fetchall()}
        rep_cols = {r[1] for r in conn.execute("PRAGMA table_info(history_reports)").fetchall()}
        chunk_cols = {r[1] for r in conn.execute("PRAGMA table_info(reference_chunks)").fetchall()}
        lint_cols = {r[1] for r in conn.execute("PRAGMA table_info(report_lint_issues)").fetchall()}
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        conn.close()

        for col in (
            "code_norm",
            "effective_date",
            "supersedes",
            "applicable_chapters_json",
            "summary",
            "source_mode",
            "file_sha256",
            "page_count",
            "ocr_used",
            "manual_locked",
            "standard_role",
            "school_stage",
            "discipline",
            "region_level",
            "version_group",
        ):
            self.assertIn(col, std_cols)

        for col in (
            "param_type",
            "numeric_limit",
            "unit",
            "applicable_chapters_json",
            "applicable_stage",
            "effective_status",
            "source_page",
        ):
            self.assertIn(col, param_cols)

        for col in ("entity_map_json", "quarantined_count", "manual_locked", "benchmarks_candidates_json", "benchmark_conflicts_json"):
            self.assertIn(col, rep_cols)

        for col in ("quarantined_notes_json", "wording_patterns_json"):
            self.assertIn(col, chunk_cols)

        for col in ("check_category", "left_label", "left_value", "right_label", "right_value", "disposition_status", "flagged_refs_json"):
            self.assertIn(col, lint_cols)

        for tbl in ("ingest_jobs", "report_citations", "report_tables", "report_facts", "derivation_rules"):
            self.assertIn(tbl, tables)

    def test_02_code_cleaning_regex_and_deterministic_id(self):
        self.assertEqual(clean_extracted_code("国务院令\n第673号"), "国务院令第673号")
        self.assertEqual(clean_extracted_code("GB 50189 - 2015"), "GB 50189-2015")
        self.assertEqual(clean_extracted_code("GB\n50189 一 2015"), "GB 50189-2015")
        self.assertEqual(normalize_code("GB 50189 - 2015"), "GB50189-2015")

        # Must NOT greedily swallow trailing Chinese '一' from "一般规定"
        m = CODE_RE.search("依据GB 50189-2015一般规定执行")
        self.assertIsNotNone(m)
        self.assertEqual(m.group(0), "GB 50189-2015")

        # Must NOT treat own code in filename as superseded_by
        sup, _ = infer_superseded("已废止-GB 50016-2006.pdf", "repealed", own_code_norm="GB50016-2006")
        self.assertEqual(sup, "")

        id1 = deterministic_standalone_id("GB50189-2015", "sha_a")
        id2 = deterministic_standalone_id("GB50189-2015", "sha_a")
        self.assertEqual(id1, id2)
        self.assertTrue(id1.startswith("std-"))

        id_no_code_1 = deterministic_standalone_id("-", "abc123")
        id_no_code_2 = deterministic_standalone_id("-", "abc123")
        self.assertEqual(id_no_code_1, id_no_code_2)

    def test_03_bidirectional_repeal_backfill(self):
        init_db(self.test_db)
        conn = get_conn(self.test_db)
        now = utc_now()
        with conn:
            conn.execute(
                """
                INSERT INTO standards (id, seq, name, code, code_norm, code_aliases_json, status, updated_at)
                VALUES ('std-old-2005', 1, '公共建筑节能设计标准（2005版）', 'GB 50189-2005', 'GB50189-2005', '["GB 50189-2005","GB50189-2005"]', 'active', ?)
                """,
                (now,),
            )
            conn.execute(
                """
                INSERT INTO standards (id, seq, name, code, code_norm, code_aliases_json, status, supersedes, updated_at)
                VALUES ('std-new-2015', 2, '公共建筑节能设计标准', 'GB 50189-2015', 'GB50189-2015', '["GB 50189-2015"]', 'active', 'GB 50189-2005', ?)
                """,
                (now,),
            )
            changed = apply_repeal_backfill(
                conn, "std-new-2015", "GB 50189-2015", "GB50189-2015", "GB 50189-2005", now
            )
            self.assertGreaterEqual(changed, 1)

            old_row = conn.execute("SELECT status, superseded_by FROM standards WHERE id='std-old-2005'").fetchone()
            self.assertEqual(old_row["status"], "repealed")
            self.assertEqual(old_row["superseded_by"], "GB 50189-2015")

            conn.execute(
                """
                INSERT INTO standards (id, seq, name, code, code_norm, status, supersedes, updated_at)
                VALUES ('std-55037', 3, '建筑防火通用规范', 'GB 55037-2022', 'GB55037-2022', 'active', 'GB 50016-2006', ?)
                """,
                (now,),
            )
            conn.execute(
                """
                INSERT INTO standards (id, seq, name, code, code_norm, status, updated_at)
                VALUES ('std-50016-old', 4, '建筑设计防火规范', 'GB 50016-2006', 'GB50016-2006', 'active', ?)
                """,
                (now,),
            )
            rev_changed = apply_repeal_backfill(
                conn, "std-50016-old", "GB 50016-2006", "GB50016-2006", "", now
            )
            self.assertGreaterEqual(rev_changed, 1)
            old_fire = conn.execute("SELECT status, superseded_by FROM standards WHERE id='std-50016-old'").fetchone()
            self.assertEqual(old_fire["status"], "repealed")
            self.assertEqual(old_fire["superseded_by"], "GB 55037-2022")
        conn.close()

    def test_04_real_four_standards_batch_ingest_r1_r2(self):
        init_db(self.test_db)

        src_names = [
            "4.关于《项目申请报告通用文本》的说明.pdf",
            "7.建筑与市政工程抗震通用规范.pdf",
            "9.企业投资项目核准和备案管理条例.pdf",
            "30.公共建筑节能设计标准.pdf",
        ]
        work_std = self.tmp_path / "stds"
        work_std.mkdir(parents=True, exist_ok=True)
        files = []
        for nm in src_names:
            src = _resolve_std_file(nm)
            self.assertTrue(src.exists(), f"Missing real standard file: {src}")
            dst = work_std / nm
            shutil.copy2(src, dst)
            files.append(str(dst))

        events = []
        def cb(fp, st, label, prog, extra):
            events.append((Path(fp).name, st, prog))

        # Mock AI helpers to guarantee 0 DeepSeek API calls while testing full R1/R2 extraction + persistence
        def fake_infer_meta(file_name, text, image_paths=None):
            if "抗震通用规范" in file_name:
                return {
                    "code": "GB 55002-2021",
                    "issuer": "住房和城乡建设部",
                    "publish_date": "2021-04-09",
                    "effective_date": "2022-01-01",
                    "summary": "工程抗震强制性通用规范。",
                }
            if "公共建筑节能设计标准" in file_name:
                return {
                    "supersedes": "GB 50189-2005",
                    "summary": "公共建筑节能设计标准。",
                }
            return {}

        def fake_extract_rules(meta, targeted_pages, use_vision_for_tables=False):
            code = meta.get("code") or ""
            if "55002" in code:
                return {
                    "summary": "抗震设防强制性规范。",
                    "applicable_chapters": ["sec.05.2.4"],
                    "params": [
                        {
                            "param_key": f"抗震条款{i}",
                            "param_type": "mandatory_clause" if i % 2 == 0 else "numeric_limit",
                            "param_val": f"抗震设防要求第{i}条",
                            "numeric_limit": "≥ 8度" if i % 2 else "",
                            "unit": "度" if i % 2 else "",
                            "clause_ref": f"第3.{i}.1条",
                            "applicable_chapters": ["sec.05.2.4"],
                            "applicable_stage": "施工图设计",
                            "effective_status": "active",
                            "excerpt": f"第3.{i}.1条 抗震设防强制性条文要求。",
                            "source_page": 5 + i,
                        }
                        for i in range(1, 9)
                    ],
                }
            if "50189" in code:
                return {
                    "summary": "公共建筑节能设计标准。",
                    "applicable_chapters": ["sec.08"],
                    "params": [
                        {
                            "param_key": f"围护结构热工限值{i}",
                            "param_type": "numeric_limit",
                            "param_val": f"传热系数限值 K ≤ 0.{3 + i}",
                            "numeric_limit": f"≤ 0.{3 + i}",
                            "unit": "W/(㎡·K)",
                            "clause_ref": f"3.3.{i}",
                            "applicable_chapters": ["sec.08"],
                            "applicable_stage": "方案设计",
                            "effective_status": "active",
                            "excerpt": f"3.3.{i} 围护结构传热系数限值。",
                            "source_page": 6 + i,
                        }
                        for i in range(1, 9)
                    ],
                }
            return {"params": []}

        with mock.patch.object(standards_engine, "infer_standard_metadata_with_ai", side_effect=fake_infer_meta), \
             mock.patch.object(standards_engine, "extract_standard_rules_with_ai", side_effect=fake_extract_rules):
            res = ingest_standard_files(self.test_db, files, progress_cb=cb, run_ai=True)

        self.assertTrue(res["ok"])
        self.assertEqual(res["total"], 4)
        self.assertTrue(any(st == "done" for _, st, _ in events))

        conn = get_conn(self.test_db)
        bad_params = conn.execute(
            "SELECT COUNT(*) FROM standard_params WHERE param_key='原件来源' OR param_val LIKE '%可按需点击%'"
        ).fetchone()[0]
        self.assertEqual(bad_params, 0)

        bad_notes = conn.execute(
            "SELECT COUNT(*) FROM standards WHERE raw_note LIKE '直接上传入库%' OR issuer='标准原件'"
        ).fetchone()[0]
        self.assertEqual(bad_notes, 0)

        rows = {Path(r["file_path"]).name: dict(r) for r in conn.execute("SELECT * FROM standards").fetchall() if r["file_path"]}

        r7 = rows["7.建筑与市政工程抗震通用规范.pdf"]
        self.assertEqual(r7["code"], "GB 55002-2021")
        self.assertEqual(r7["ocr_used"], 1)
        self.assertEqual(r7["page_count"], 46)
        self.assertIn("住房", r7["issuer"])
        self.assertTrue(r7["publish_date"])
        self.assertTrue(r7["effective_date"])
        p7 = conn.execute("SELECT * FROM standard_params WHERE standard_id=?", (r7["id"],)).fetchall()
        self.assertGreaterEqual(len(p7), 8)
        self.assertTrue(all(p["confirmed"] == 0 for p in p7), "AI extracted params must default confirmed=0")
        self.assertTrue(any(p["param_type"] in ("mandatory_clause", "numeric_limit") for p in p7))

        prev7 = extract_file_preview(str(work_std / "7.建筑与市政工程抗震通用规范.pdf"), max_chars=800)
        self.assertTrue(prev7["ok"])
        self.assertTrue(prev7.get("ocr_used"))
        self.assertNotIn("无内嵌文本层", prev7["text"])

        r9 = rows["9.企业投资项目核准和备案管理条例.pdf"]
        self.assertNotIn("\n", r9["code"])
        self.assertEqual(r9["code"], "国务院令第673号")
        self.assertEqual(r9["issuer"], "国务院")
        self.assertEqual(r9["publish_date"], "2016-11-30")
        self.assertEqual(r9["effective_date"], "2017-02-01")
        self.assertEqual(r9["standard_role"], "procedural")
        # Procedural decrees skip AI rule extraction so they don't pollute standard_params
        p9 = conn.execute("SELECT * FROM standard_params WHERE standard_id=?", (r9["id"],)).fetchall()
        self.assertEqual(len(p9), 0)

        r30 = rows["30.公共建筑节能设计标准.pdf"]
        self.assertEqual(r30["code"], "GB 50189-2015")
        self.assertEqual(r30["status"], "active")
        self.assertEqual(r30["region"], "全国")
        self.assertIn("GB 50189-2005", r30["supersedes"])
        self.assertEqual(r30["superseded_by"], "")
        self.assertEqual(r30["publish_date"], "2015-02-02")
        self.assertEqual(r30["effective_date"], "2015-10-01")
        self.assertIn("住房和城乡建设部", r30["issuer"])
        # tier1 governance params locate source_page >= 1 when PDF file is linked (see test_07_source_page_preserved_ge_1)
        t1_30 = conn.execute(
            "SELECT source_page FROM standard_params WHERE standard_id=? AND source_tier='tier1'",
            (r30["id"],),
        ).fetchall()
        self.assertTrue(all(row["source_page"] >= 1 for row in t1_30))
        p30 = conn.execute("SELECT * FROM standard_params WHERE standard_id=?", (r30["id"],)).fetchall()
        self.assertGreaterEqual(len(p30), 8)
        self.assertTrue(any(p["source_page"] > 4 for p in p30), "R2 must extract clauses beyond page 4")

        r4 = rows["4.关于《项目申请报告通用文本》的说明.pdf"]
        self.assertEqual(r4["code"], "—")
        self.assertIn("国家发展改革委", r4["issuer"])
        self.assertEqual(r4["standard_role"], "procedural")

        # Duplicate upload deduplication & manual_locked check
        sub = self.tmp_path / "folder_upload"
        sub.mkdir(parents=True, exist_ok=True)
        dup9 = sub / "9.企业投资项目核准和备案管理条例.pdf"
        shutil.copy2(work_std / "9.企业投资项目核准和备案管理条例.pdf", dup9)
        ingest_standard_files(self.test_db, [str(dup9)], run_ai=False)
        cnt9 = conn.execute(
            "SELECT COUNT(*) FROM standards WHERE code_norm='国务院令第673号'"
        ).fetchone()[0]
        self.assertEqual(cnt9, 1)

        with conn:
            conn.execute("UPDATE standards SET manual_locked=1, issuer='人工核定机构' WHERE id=?", (r9["id"],))
        ingest_standard_files(self.test_db, [str(dup9)], run_ai=False)
        locked_issuer = conn.execute("SELECT issuer FROM standards WHERE id=?", (r9["id"],)).fetchone()["issuer"]
        self.assertEqual(locked_issuer, "人工核定机构")
        conn.close()

    def test_05_xlsx_coingest_xlsx_only_subfolder_relpath_and_corrupt_files(self):
        init_db(self.test_db)

        # 1. Excel + PDF co-ingest preserves excel_linked metadata (no deletion/duplication)
        co_dir = self.tmp_path / "co_ingest"
        co_dir.mkdir(parents=True, exist_ok=True)
        pdf9 = co_dir / "9.企业投资项目核准和备案管理条例.pdf"
        shutil.copy2(_resolve_std_file("9.企业投资项目核准和备案管理条例.pdf"), pdf9)
        xlsx_file = co_dir / "台账.xlsx"
        _write_minimal_xlsx(
            xlsx_file,
            [
                ["序号", "标准大类", "标准子类", "标准名称", "标准号", "发布单位", "现行状态", "备注"],
                ["1", "国家行政法规", "核准备案", "企业投资项目核准和备案管理条例", "国务院令第673号", "国务院", "现行", "台账保留备注"],
                ["2", "占位无文件标准", "消防", "建筑设计防火规范（旧）", "GB 50016-2006", "住建部", "废止", "由 GB 55037-2022 替代"],
            ],
        )

        res_co = ingest_standard_files(self.test_db, [str(pdf9)], xlsx_path=str(xlsx_file), run_ai=False)
        self.assertTrue(res_co["ok"])
        self.assertEqual(res_co["total"], 1)
        self.assertTrue(res_co["results"][0]["ok"])

        conn = get_conn(self.test_db)
        rows9 = conn.execute(
            "SELECT * FROM standards WHERE code_norm='国务院令第673号'"
        ).fetchall()
        self.assertEqual(len(rows9), 1)
        r9 = dict(rows9[0])
        self.assertEqual(r9["source_mode"], "excel_linked")
        self.assertEqual(r9["seq"], 1)
        self.assertEqual(r9["category"], "国家行政法规")
        self.assertEqual(r9["sub_category"], "核准备案")
        self.assertEqual(r9["raw_note"], "台账保留备注")
        self.assertEqual(r9["page_count"], 7)
        self.assertEqual(r9["publish_date"], "2016-11-30")
        self.assertEqual(r9["effective_date"], "2017-02-01")
        conn.close()

        # 2. xlsx-only reconcile (file_paths == [])
        db_xlsx_only = str(self.tmp_path / "xlsx_only.db")
        res_xonly = ingest_standard_files(db_xlsx_only, [], xlsx_path=str(xlsx_file), run_ai=False)
        self.assertTrue(res_xonly["ok"])
        self.assertIn("reconcile", res_xonly)
        self.assertEqual(res_xonly["reconcile"]["xlsx_records"], 2)

        # 3. Subfolder rel_path preserves industry/category hints
        db_sub = str(self.tmp_path / "sub_relpath.db")
        sub_edu = self.tmp_path / "06行业工艺专项建筑标准" / "04教育"
        sub_edu.mkdir(parents=True, exist_ok=True)
        edu_pdf = sub_edu / "9.企业投资项目核准和备案管理条例.pdf"
        shutil.copy2(_resolve_std_file("9.企业投资项目核准和备案管理条例.pdf"), edu_pdf)
        res_sub = ingest_standard_files(db_sub, [str(edu_pdf)], run_ai=False)
        self.assertTrue(res_sub["results"][0]["ok"])
        conn_sub = get_conn(db_sub)
        r_edu = conn_sub.execute("SELECT category, industry FROM standards").fetchone()
        self.assertEqual(r_edu["category"], "行业工艺专项建筑标准")
        self.assertEqual(r_edu["industry"], "教育设施")
        conn_sub.close()

        # 4. 0-byte PDF, corrupt PDF, unsupported .txt, and missing file emit error and write NO bogus row
        bad_dir = self.tmp_path / "bad_files"
        bad_dir.mkdir(parents=True, exist_ok=True)
        zero_pdf = bad_dir / "zero.pdf"
        zero_pdf.write_bytes(b"")
        corrupt_pdf = bad_dir / "corrupt.pdf"
        corrupt_pdf.write_bytes(b"NOT A REAL PDF FILE")
        txt_file = bad_dir / "notes.txt"
        txt_file.write_text("plain text", encoding="utf-8")
        missing_pdf = bad_dir / "missing.pdf"

        with self.assertRaises(ValueError):
            validate_pdf_file(str(zero_pdf))
        with self.assertRaises(ValueError):
            extract_targeted_sections(str(corrupt_pdf))

        bad_events = []
        db_bad = str(self.tmp_path / "bad.db")
        res_bad = ingest_standard_files(
            db_bad,
            [str(zero_pdf), str(corrupt_pdf), str(txt_file), str(missing_pdf)],
            progress_cb=lambda fp, st, lbl, pr, ex: bad_events.append((Path(fp).name, st, ex.get("error", ""))),
            run_ai=False,
        )
        self.assertEqual(res_bad["total"], 4)
        self.assertTrue(all(not item["ok"] for item in res_bad["results"]))
        self.assertEqual(len([e for e in bad_events if e[1] == "error"]), 4)
        conn_bad = get_conn(db_bad)
        self.assertEqual(conn_bad.execute("SELECT COUNT(*) FROM standards").fetchone()[0], 0)
        conn_bad.close()

    def test_06_m2_frozen_ai_contracts(self):
        self.assertEqual(extract_report_entities_with_ai("测试报告", []), {})

        excerpts = [
            "本项目位于上海市虹口区中山北一路校区，由上海财经大学统计与管理学院建设大数据研究中心，拆除原有第五教学楼2758平方米，周边紧邻北京市日坛中学东润分校及中山北一路。"
        ]
        fake_ner = {
            "org_names": ["上海财经大学", "统计与管理学院"],
            "campus_and_centers": ["中山北一路校区", "大数据研究中心"],
            "buildings": ["原有第五教学楼"],
            "districts_and_plots": ["上海市", "虹口区"],
            "nearby_schools": ["北京市日坛中学东润分校"],
            "roads": ["中山北一路"],
        }
        fake_distill = {
            "sanitized_text": "本项目位于<所在区县>，总建筑面积<总建筑面积>。建筑设计遵循绿色建筑二星标准，满足《公共建筑节能设计标准》GB 50189-2015要求，无障碍坡道坡度不大于1:12。",
            "structure": ["1. 区域与规模约束锚定", "2. 绿建与无障碍规范响应"],
            "dimensions": ["绿色建筑星级", "外墙保温做法", "无障碍坡度要求"],
            "tables": ["建筑工程主要技术经济指标表"],
            "wording_patterns": ["建筑设计遵循<绿色建筑星级>标准，满足现行节能规范要求。"],
        }

        with mock.patch.object(ai_refiner, "call_deepseek_json", return_value=fake_ner):
            ent = extract_report_entities_with_ai("上海财经大学中山北一路校区大数据研究中心", excerpts)
        self.assertIsInstance(ent, dict)
        for k in ENTITY_KEYS:
            self.assertIn(k, ent)
            self.assertIsInstance(ent[k], list)
        all_vals = " ".join(sum(ent.values(), []))
        self.assertIn("上海财经大学", all_vals)
        self.assertIn("中山北一路", all_vals)

        with mock.patch.object(ai_refiner, "call_deepseek_json", return_value=fake_distill):
            dist = distill_reference_chunk_with_ai(
                title="5.2.3 建筑设计",
                canonical_section="sec.05.2.3",
                sanitized_text="本项目位于朝阳区将台乡，总建筑面积19200平方米。建筑设计遵循绿色建筑二星标准，外墙采用岩棉保温板，满足《公共建筑节能设计标准》GB 50189-2015要求，无障碍坡道坡度不大于1:12。",
                tables=["建筑工程主要技术经济指标表"],
            )
        self.assertIsInstance(dist, dict)
        self.assertTrue(dist.get("sanitized_text"))
        self.assertIsInstance(dist.get("structure"), list)
        self.assertIsInstance(dist.get("dimensions"), list)
        self.assertIsInstance(dist.get("tables"), list)
        self.assertIsInstance(dist.get("wording_patterns"), list)
        self.assertGreaterEqual(len(dist["structure"]), 2)
        self.assertGreaterEqual(len(dist["dimensions"]), 2)
        self.assertNotEqual(set(dist["structure"]), set(dist["dimensions"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
