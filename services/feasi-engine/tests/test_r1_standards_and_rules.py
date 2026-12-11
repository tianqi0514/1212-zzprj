import os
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

import db  # noqa: E402
import rules_engine  # noqa: E402
import standards_engine as se  # noqa: E402


def _make_docx(path: Path, paragraphs, tables=None) -> Path:
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    parts = []
    for text in paragraphs:
        parts.append(f"<w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p>")
    for tbl in (tables or []):
        rows_xml = []
        for row in tbl:
            cells_xml = "".join(
                f"<w:tc><w:p><w:r><w:t>{escape(str(c))}</w:t></w:r></w:p></w:tc>"
                for c in row
            )
            rows_xml.append(f"<w:tr>{cells_xml}</w:tr>")
        parts.append(f"<w:tbl>{''.join(rows_xml)}</w:tbl>")
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}"><w:body>{"".join(parts)}</w:body></w:document>'
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", rels_xml)
        z.writestr("word/document.xml", doc_xml)
    return path


def _make_xlsx(xlsx_path: Path, rows) -> Path:
    sheet_rows = []
    for r_idx, row in enumerate(rows, 1):
        cells = []
        for c_idx, val in enumerate(row):
            col_letter = chr(ord("A") + c_idx)
            ref = f"{col_letter}{r_idx}"
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>')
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
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(xlsx_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", wb_xml)
        z.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return xlsx_path


def _jiangtaixiang_parsed_fixture():
    return {
        "sections": [
            {
                "heading": "封面与目录",
                "level": 0,
                "path": ["封面与目录"],
                "paragraphs": [{"text": "第3章 项目需求分析与产出方案 24"}],
                "tables": [],
            },
            {
                "heading": "3.1 建设目标与服务范围",
                "level": 2,
                "path": ["第3章 项目需求分析与产出方案", "3.1 建设目标与服务范围"],
                "paragraphs": [
                    {
                        "text": "2.服务范围：根据《北京市中小学校办学条件标准（建设部分－试行）》（京教建〔2018〕11号），无寄宿条件的中小学校服务半径，小学不宜超过500m，中学不宜超过1000m。"
                    }
                ],
                "tables": [],
            },
            {
                "heading": "3.2.1 周边居住人口情况",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.1 周边居住人口情况"],
                "paragraphs": [
                    {
                        "text": "距本项目1000m范围内的居住区情况如下。其中户均人口2.16人为北京市第七次全国人口普查公报朝阳区平均每户人口数据，2.45为《北京市居住公共服务设施配置指标》标准。"
                    },
                    {"text": "综上，本项目服务人口为88871人。"},
                    {
                        "text": "根据《北京市居住公共服务设施配置指标》的要求，完全中学占居住人口4.2%（初中学龄13-18岁），入学率98%，折合41座/千人。"
                    },
                ],
                "tables": [
                    [
                        ["小区名称", "户数", "户均人口", "居民数量", "户均人口", "居民数量"],
                        ["电子城小区", "3126", "2.16", "6752", "2.45", "7659"],
                        ["合计", "", "", "78352", "", "88871"],
                    ]
                ],
            },
            {
                "heading": "3.2.3 本项目办学规模需求",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.3 本项目办学规模需求"],
                "paragraphs": [
                    {
                        "text": "应配置完全中学学位88871×4.2%=3733个，按每班45人计，应配置83个教学班。目前该区域仅有初中学位9个班、无高中学位，存在较大学位缺口，本次承担教学班24个、学位需求1080个。"
                    }
                ],
                "tables": [],
            },
            {
                "heading": "3.2.4 教职工编制定额",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.4 教职工编制定额"],
                "paragraphs": [
                    {
                        "text": "根据《国务院办公厅转发中央编办 教育部 财政部关于制定中小学教职工编制标准意见的通知》（国办发〔2001〕74号），本项目按照每班平均配置教师2.9人、职工0.6计算，共计配置教职工（2.9+0.6）×24=84人，按通知标准增加10%考虑附加。"
                    }
                ],
                "tables": [],
            },
            {
                "heading": "3.2.6 建设标准",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.6 建设标准"],
                "paragraphs": [{"text": "表3-2 完中用房建筑面积统计表与完中用地统计表"}],
                "tables": [
                    [
                        ["序号", "建筑面积", "24班"],
                        ["1", "主要教学用房（k=0.55）", "18373"],
                        ["2", "办公及管理用房（k=0.70）", "843"],
                        ["3", "生活服务用房（k=0.75）", "2231"],
                        ["", "建筑面积合计", "21447"],
                    ],
                    [
                        ["序号", "用地", "24班"],
                        ["1", "建筑用地（基底）（m2）", "6949"],
                        ["2", "体育用地（m2）", "11256"],
                        ["3", "绿化用地（m2）", "9930"],
                        ["4", "道路及广场、停车场（m2）", "4965"],
                        ["", "建设用地合计（公顷）", "3.31"],
                    ],
                ],
            },
            {
                "heading": "3.2.7 停车位需求",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.7 停车位需求"],
                "paragraphs": [
                    {
                        "text": "根据《公共建筑机动车停车配建指标（DB11/T 1813-2020）》，每百教职工应设置10-15车位，因此本项目可设置停车位15×0.84=13辆，汽车库建筑面积指标为40m2/辆。"
                    }
                ],
                "tables": [],
            },
            {
                "heading": "3.2.8 人防用房需求",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.8 人防用房需求"],
                "paragraphs": [
                    {
                        "text": "根据《北京市人民防空办公室关于印发〈结合建设项目配建人防工程面积指标计算规则（试行）〉的通知》（京人防发〔2020〕106号），容积率r≤1.5时，人防工程面积指标不小于地上建筑面积9%。按照规划条件，本项目用地面积2.4公顷，容积率0.8，地上建筑面积上限为19200m2，故人防面积为19200×9%=1728m2。"
                    }
                ],
                "tables": [],
            },
            {
                "heading": "3.2.9 设备用房需求",
                "level": 3,
                "path": ["第3章 项目需求分析与产出方案", "3.2 办学规模需求分析", "3.2.9 设备用房需求"],
                "paragraphs": [
                    {
                        "text": "按照《关于厉行勤俭节约进一步明确中小学校功能建设标准的意见（京教建〔2022〕2号）》，设备用房原则上不超过总建筑面积的7%。"
                    }
                ],
                "tables": [],
            },
            {
                "heading": "5.2.5 给排水设计",
                "level": 3,
                "path": ["第5章 项目建设方案", "5.2 项目建设方案", "5.2.5 给排水设计"],
                "paragraphs": [
                    {
                        "text": "管网供水压暂按0.18MPa考虑。室内给水管网系统采用分区供水，低区（地下一层）生活给水由城市自来水水压直接供水，高区（一层及以上）由变频调速泵组加压供水。"
                    },
                    {
                        "text": "（1）本建筑最高日排水量为最高日生活用水量的95％，最大日排水量为130.81m3。"
                    },
                ],
                "tables": [
                    [
                        ["序号", "项目", "数量", "日用水定额", "用水时间", "变化系数", "日用水量", "最大时用水量"],
                        ["1", "教学、实验楼", "1020", "35", "9", "1.2", "35.70", "5.44"],
                        ["2", "不可预见", "", "", "", "", "8.45", "1.93"],
                        ["", "合计", "", "", "", "", "92.93", "21.2"],
                    ]
                ],
            },
            {
                "heading": "5.2.6 暖通设计",
                "level": 3,
                "path": ["第5章 项目建设方案", "5.2 项目建设方案", "5.2.6 暖通设计"],
                "paragraphs": [
                    {"text": "夏季冷负荷估算为2500kW（91.1 W/㎡），冬季热负荷估算为1650kW（60.2 W/㎡）。"}
                ],
                "tables": [],
            },
        ]
    }


class TestR1StandardsAndRules(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="feasi_m1_test_")
        self.tmp_path = Path(self.tmpdir.name)
        self.db_path = str(self.tmp_path / "test_archive.db")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_01_schema_defaults_and_legacy_migration(self):
        # 1. Legacy DB migration without new columns/tables
        legacy_db = str(self.tmp_path / "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.executescript(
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
                severity TEXT NOT NULL DEFAULT 'blocker', location TEXT NOT NULL, snippet TEXT NOT NULL,
                fix_advice TEXT NOT NULL, quarantined INTEGER NOT NULL DEFAULT 1
            );
            INSERT INTO standards (id, name, code, updated_at) VALUES ('std-legacy', '测试规范', 'GB 50001-2020', '2026-01-01');
            """
        )
        conn.close()

        db.init_db(legacy_db)
        db.init_db(legacy_db)

        c = db.get_conn(legacy_db)
        std_cols = {r["name"] for r in c.execute("PRAGMA table_info(standards)").fetchall()}
        rep_cols = {r["name"] for r in c.execute("PRAGMA table_info(history_reports)").fetchall()}
        lint_cols = {r["name"] for r in c.execute("PRAGMA table_info(report_lint_issues)").fetchall()}
        rb_info = {r["name"]: r for r in c.execute("PRAGMA table_info(reusable_blocks)").fetchall()}
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        for col in ("standard_role", "school_stage", "discipline", "region_level", "version_group"):
            self.assertIn(col, std_cols)
        for col in ("benchmarks_candidates_json", "benchmark_conflicts_json"):
            self.assertIn(col, rep_cols)
        for col in (
            "check_category", "left_label", "left_value", "right_label", "right_value",
            "disposition_status", "disposition_note", "master_value", "flagged_refs_json",
        ):
            self.assertIn(col, lint_cols)
        for tbl in ("report_citations", "report_tables", "report_facts", "derivation_rules"):
            self.assertIn(tbl, tables)

        self.assertEqual(str(rb_info["confirmed"]["dflt_value"]), "0")
        # Verify legacy row preserved
        self.assertEqual(c.execute("SELECT name FROM standards WHERE id='std-legacy'").fetchone()[0], "测试规范")

        # Verify inserting into reusable_blocks defaults confirmed=0
        c.execute(
            "INSERT INTO history_reports (id, name, file_path, file_sha256, updated_at) VALUES ('rep-1', 'R1', '/tmp/r1.docx', 'sha1', '2026-01-01')"
        )
        c.execute(
            "INSERT INTO reusable_blocks (id, report_id, canonical_section, title, template_text, updated_at) VALUES ('blk-1', 'rep-1', 'sec.01', 'T', 'txt', '2026-01-01')"
        )
        self.assertEqual(c.execute("SELECT confirmed FROM reusable_blocks WHERE id='blk-1'").fetchone()[0], 0)
        c.close()

    def test_02_same_code_non_collision_and_excel_coingest(self):
        # 1. Deterministic IDs & version_group
        self.assertEqual(
            se.deterministic_standalone_id("GB50189-2015", "sha_same"),
            se.deterministic_standalone_id("GB50189-2015", "sha_same"),
        )
        id_304_gov = se.deterministic_standalone_id("发改投资规[2023]304号", "sha1", "政府投资项目可行性研究报告编写通用大纲")
        id_304_ent = se.deterministic_standalone_id("发改投资规[2023]304号", "sha2", "企业投资项目可行性研究报告编写参考大纲")
        id_304_note = se.deterministic_standalone_id("发改投资规[2023]304号", "sha3", "关于投资项目可行性研究报告编写大纲的说明")
        self.assertEqual(len({id_304_gov, id_304_ent, id_304_note}), 3)

        self.assertEqual(se.compute_version_group("发改投资规[2023]304号(附件3)"), "发改投资规[2023]304号")
        self.assertEqual(se.compute_version_group("JGJ450-2018(2026局部修订)"), "JGJ450-2018")

        # 2. Excel co-ingest for 304 3件套 + JGJ 450 2 versions
        std_dir = self.tmp_path / "stds"
        f_304_1 = _make_docx(std_dir / "1.政府投资项目可行性研究报告编写通用大纲.docx", ["国家发展和改革委员会", "发改投资规〔2023〕304号", "政府投资项目可行性研究报告编写通用大纲"])
        f_304_2 = _make_docx(std_dir / "2.企业投资项目可行性研究报告编写参考大纲.docx", ["国家发展和改革委员会", "发改投资规〔2023〕304号", "企业投资项目可行性研究报告编写参考大纲"])
        f_304_3 = _make_docx(std_dir / "3.关于投资项目可行性研究报告编写大纲的说明.docx", ["国家发展和改革委员会", "发改投资规〔2023〕304号", "关于投资项目可行性研究报告编写大纲的说明"])
        f_450_1 = _make_docx(std_dir / "2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2018年原标准.docx", ["中华人民共和国行业标准", "JGJ 450-2018", "老年人照料设施建筑设计标准"])
        f_450_2 = _make_docx(std_dir / "2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2026年局部修订（JGJ／T 450—2018）.docx", ["中华人民共和国行业标准", "JGJ 450-2018", "2026年局部修订条款"])

        xlsx = _make_xlsx(
            std_dir / "台账.xlsx",
            [
                ["序号", "标准大类", "标准子类", "标准名称", "标准号/文号", "发布单位", "发布时间", "现行状态", "备注"],
                ["1", "1 编制通用基础", "可研编制大纲与指南", "政府投资项目可行性研究报告编写通用大纲（2023年版）", "发改投资规〔2023〕304号", "国家发展改革委", "2023-05", "现行有效", "政府投资"],
                ["2", "1 编制通用基础", "可研编制大纲与指南", "企业投资项目可行性研究报告编写参考大纲（2023年版）", "发改投资规〔2023〕304号", "国家发展改革委", "2023-05", "现行有效", "企业投资"],
                ["3", "1 编制通用基础", "可研编制大纲与指南", "关于投资项目可行性研究报告编写大纲的说明（2023年版）", "发改投资规〔2023〕304号（附件3）", "国家发展改革委", "2023-03", "现行有效", "大纲说明"],
                ["4", "3 建筑工程类", "养老服务", "老年人照料设施建筑设计标准", "JGJ 450-2018", "住建部", "2018", "现行有效", "2018原标准"],
            ],
        )

        # Co-ingest via ingest_standard_files with xlsx_path
        res = se.ingest_standard_files(
            db_path=self.db_path,
            file_paths=[str(f_304_1), str(f_304_2), str(f_304_3), str(f_450_1), str(f_450_2)],
            xlsx_path=str(xlsx),
            run_ai=False,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(len([r for r in res["results"] if r["ok"]]), 5)

        c = db.get_conn(self.db_path)
        rows = [dict(r) for r in c.execute("SELECT * FROM standards ORDER BY seq ASC, name ASC").fetchall()]
        c.close()

        # 4 Excel rows + 1 extra JGJ450 2026 standalone = 5 distinct records!
        self.assertEqual(len(rows), 5)
        linked_files = {Path(r["file_path"]).name for r in rows if r["file_path"]}
        self.assertEqual(
            linked_files,
            {f_304_1.name, f_304_2.name, f_304_3.name, f_450_1.name, f_450_2.name},
        )
        # Verify 304 rows matched their exact counterpart titles
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(Path(by_name["政府投资项目可行性研究报告编写通用大纲（2023年版）"]["file_path"]).name, f_304_1.name)
        self.assertEqual(Path(by_name["企业投资项目可行性研究报告编写参考大纲（2023年版）"]["file_path"]).name, f_304_2.name)
        self.assertEqual(Path(by_name["关于投资项目可行性研究报告编写大纲的说明（2023年版）"]["file_path"]).name, f_304_3.name)
        # Verify JGJ 450 has 2 distinct records sharing exact version_group == 'JGJ450-2018'
        jgj_rows = [r for r in rows if r["version_group"] == "JGJ450-2018"]
        self.assertEqual(len(jgj_rows), 2)
        for jr in jgj_rows:
            self.assertEqual(jr["code_norm"], "JGJ450-2018")

        # 3. Regression: CODE_RE must NOT greedily eat trailing '- 2018' / '- 2026' on real JGJ 450 filenames
        fn_18 = "2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2018年原标准.pdf"
        fn_26 = "2. 老年人照料设施 - 建筑设计标准 - JGJ 450—2018 - 2026年局部修订（JGJ／T 450—2018）.pdf"
        c_18 = se.normalize_code(se.CODE_RE.search(fn_18).group(0))
        c_26 = se.normalize_code(se.CODE_RE.search(fn_26).group(0))
        self.assertEqual(c_18, "JGJ450-2018")
        self.assertEqual(c_26, "JGJ450-2018")
        self.assertEqual(se.compute_version_group(c_18), "JGJ450-2018")
        self.assertEqual(se.compute_version_group(c_26), "JGJ450-2018")
        self.assertEqual(se.compute_version_group("JGJ450-2018-2026"), "JGJ450-2018")

        # 4. Regression: 2018 vs 2026 revision match_file_to_standard without swapping
        f_18 = {
            "file_path": "/tmp/10.民用建筑可靠性鉴定标准2018版.pdf",
            "file_name": "10.民用建筑可靠性鉴定标准2018版.pdf",
            "clean_name": se.clean_for_match("10.民用建筑可靠性鉴定标准2018版.pdf"),
            "detected_code": "JGJ450-2018",
        }
        f_26 = {
            "file_path": "/tmp/11.民用建筑可靠性鉴定标准（2026局部修订版）.pdf",
            "file_name": "11.民用建筑可靠性鉴定标准（2026局部修订版）.pdf",
            "clean_name": se.clean_for_match("11.民用建筑可靠性鉴定标准（2026局部修订版）.pdf"),
            "detected_code": "JGJ450-2018",
        }
        # Put 2026 revision FIRST in list to prove it doesn't steal the 2018 Excel row
        files_list = [f_26, f_18]
        used = set()
        m_18 = se.match_file_to_standard("民用建筑可靠性鉴定标准", "JGJ450-2018", files_list, used)
        self.assertIsNotNone(m_18)
        self.assertEqual(m_18["file_name"], f_18["file_name"])
        used.add(m_18["file_path"])
        m_26 = se.match_file_to_standard("民用建筑可靠性鉴定标准（2026局部修订）", "JGJ450-2018", files_list, used)
        self.assertIsNotNone(m_26)
        self.assertEqual(m_26["file_name"], f_26["file_name"])

    def test_03_report_as_standard_interception(self):
        rep_by_name = _make_docx(
            self.tmp_path / "某中学建设项目可行性研究报告20251114.docx",
            ["某中学建设项目", "可行性研究报告", "申报单位：某中心"],
        )
        rep_by_content = _make_docx(
            self.tmp_path / "neutral_upload.docx",
            [
                "可行性研究报告",
                "第2章 项目背景和建设必要性",
                "第3章 项目需求分析与产出方案",
                "第5章 项目建设方案",
                "申报单位：北京市朝阳区某单位",
            ],
        )
        std_outline = _make_docx(
            self.tmp_path / "1.政府投资项目可行性研究报告编写通用大纲.docx",
            [
                "政府投资项目可行性研究报告编写通用大纲（2023年版）",
                "一、概述",
                "二、项目背景和建设必要性",
                "三、项目需求分析与产出方案",
                "四、项目选址与要素保障",
                "五、项目建设方案",
            ],
        )

        self.assertTrue(se.detect_feasibility_report_file(str(rep_by_name))[0])
        self.assertTrue(se.detect_feasibility_report_file(str(rep_by_content))[0])
        self.assertFalse(se.detect_feasibility_report_file(str(std_outline))[0])

        real_outline_pdf = Path("/data/tianqi-1209-写作/client-assets-backup/可研标准规范依据/01编制通用基础/1.政府投资项目可行性研究报告编写通用大纲.pdf")
        if real_outline_pdf.exists():
            self.assertEqual(se.detect_feasibility_report_file(str(real_outline_pdf)), (False, ""))
            res_real_pdf = se.ingest_standard_files(str(self.tmp_path / "outline_only.db"), [str(real_outline_pdf)], run_ai=False)
            self.assertTrue(res_real_pdf["ok"])
            self.assertTrue(res_real_pdf["results"][0]["ok"])

        real_jt_docx = Path("/data/tianqi-1209-写作/workspace/uploads/1796828217889-朝阳区将台乡 1016-031 地块完全中学建设项目可行性研究报告20251114-会上标注版.docx")
        if real_jt_docx.exists():
            self.assertTrue(se.detect_feasibility_report_file(str(real_jt_docx))[0])

        # Sync mode raises ValueError and inserts 0 rows
        with self.assertRaises(ValueError):
            se.ingest_standard_files(self.db_path, [str(rep_by_name)], run_ai=False)

        c = db.get_conn(self.db_path)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM standards").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM standard_params").fetchone()[0], 0)
        c.close()

        # Async/batch mode records error for report while still ingesting valid standard
        events = []
        res_batch = se.ingest_standard_files(
            self.db_path,
            [str(rep_by_content), str(std_outline)],
            progress_cb=lambda fp, st, lbl, pr, ex: events.append((Path(fp).name, st, ex)),
            run_ai=False,
        )
        self.assertEqual(res_batch["total"], 2)
        self.assertFalse(res_batch["results"][0]["ok"])
        self.assertTrue(res_batch["results"][0].get("rejected_report"))
        self.assertTrue(res_batch["results"][1]["ok"])

        # reconcile_standards_directory skips report and populates rejected_reports
        rec_dir = self.tmp_path / "rec_dir"
        rec_dir.mkdir()
        _make_docx(rec_dir / "误传可研报告.docx", ["可行性研究报告", "项目建设方案", "项目运营方案", "编制单位：某院"])
        _make_docx(rec_dir / "GB50189-2015公共建筑节能设计标准.docx", ["中华人民共和国国家标准", "GB 50189-2015", "公共建筑节能设计标准"])
        rec_db = str(self.tmp_path / "rec.db")
        rec = se.reconcile_standards_directory(str(rec_dir), db_path=rec_db, run_ai=False)
        self.assertEqual(len(rec["rejected_reports"]), 1)
        c2 = db.get_conn(rec_db)
        names = [r[0] for r in c2.execute("SELECT name FROM standards").fetchall()]
        c2.close()
        self.assertEqual(len(names), 1)
        self.assertNotIn("误传可研报告", names[0])

    def test_04_role_stage_discipline_ai_skip_and_search_gating(self):
        # Classifiers
        self.assertEqual(se.infer_standard_role("", "", "中小学建设标准", "建标109-2008"), "scale_quota")
        self.assertEqual(se.infer_standard_role("", "", "企业投资项目核准和备案管理条例", "国务院令第673号"), "procedural")
        self.assertEqual(se.infer_standard_role("", "", "工程勘察设计收费管理规定", "计价格〔2002〕10号"), "cost_basis")
        self.assertEqual(se.infer_standard_role("", "", "公共建筑节能设计标准", "GB 50189-2015"), "tech_spec")
        self.assertEqual(se.infer_standard_role("", "", "现代咨询方法与实务-2024修订版", "", "", "05咨询师考试/m.pdf"), "reference_doc")

        self.assertEqual(se.infer_school_stage("完全中学建设标准"), "完全中学")
        self.assertEqual(se.infer_school_stage("中小学校设计规范"), "中小学")
        self.assertEqual(se.infer_school_stage("幼儿园建设标准"), "幼儿园")
        self.assertEqual(se.infer_discipline("", "", "建筑给水排水设计标准"), "给排水")
        self.assertEqual(se.infer_discipline("", "", "建筑防火通用规范"), "消防")
        self.assertEqual(se.infer_region_level("北京市", "北京市中小学校办学条件标准", "北京市教委", "京教建〔2018〕11号"), "provincial")
        self.assertEqual(se.infer_region_level("全国", "公共建筑节能设计标准", "住建部", "GB 50189-2015"), "national")

        # Mock AI and verify procedural/reference_doc skip extract_standard_rules_with_ai while tech_spec runs it
        f_proc = _make_docx(self.tmp_path / "9.企业投资项目核准和备案管理条例.docx", ["国务院令第673号", "企业投资项目核准和备案管理条例", "2016年11月30日发布"])
        f_ref = _make_docx(self.tmp_path / "05咨询师考试" / "现代咨询方法与实务-2024修订版.docx", ["中国工程咨询协会", "现代咨询方法与实务官方教材"])
        f_tech = _make_docx(self.tmp_path / "30.公共建筑节能设计标准.docx", ["中华人民共和国国家标准", "GB 50189-2015", "公共建筑节能设计标准", "中华人民共和国住房和城乡建设部"])

        fake_ai_rules = {
            "params": [
                {
                    "param_key": "外窗传热系数",
                    "param_type": "numeric_limit",
                    "param_val": "<=2.4",
                    "numeric_limit": "2.4",
                    "unit": "W/(m2·K)",
                    "clause_ref": "3.3.1",
                    "applicable_chapters": ["sec.08"],
                    "applicable_stage": "可研编制",
                    "effective_status": "active",
                    "excerpt": "外窗传热系数限值",
                    "source_page": 1,
                }
            ],
            "warnings": [],
            "summary": "节能设计标准",
            "applicable_chapters": ["sec.08"],
        }

        with mock.patch("standards_engine.infer_standard_metadata_with_ai", return_value={}), \
             mock.patch("standards_engine.extract_standard_rules_with_ai", return_value=fake_ai_rules) as m_rules:
            res = se.ingest_standard_files(
                self.db_path,
                [str(f_proc), str(f_ref), str(f_tech)],
                run_ai=True,
            )
            self.assertTrue(res["ok"])
            # Only f_tech (1 call) should trigger AI rule extraction!
            self.assertEqual(m_rules.call_count, 1)

        # Verify search_standard_params only_confirmed gating + role/discipline filters
        r_default = se.search_standard_params(self.db_path, only_confirmed=True)
        self.assertEqual(r_default["total"], 3)
        tech_item = [x for x in r_default["items"] if x["standard_role"] == "tech_spec"][0]
        # Unconfirmed tier3_ai param MUST be hidden when only_confirmed=True
        self.assertEqual(tech_item["params"], [])
        self.assertEqual(tech_item["discipline"], "节能绿建")

        r_admin = se.search_standard_params(self.db_path, only_confirmed=False, standard_role="tech_spec", discipline="节能绿建")
        self.assertEqual(r_admin["total"], 1)
        self.assertEqual(len(r_admin["items"][0]["params"]), 1)

    def test_05_rules_engine_gating_review_and_reextract_preservation(self):
        # Seed a matching standard so basis_standard_id links cleanly
        db.init_db(self.db_path)
        conn = db.get_conn(self.db_path)
        with conn:
            conn.execute(
                """
                INSERT INTO standards (id, seq, name, code, code_norm, status, updated_at)
                VALUES ('std-gb50015', 1, '建筑给水排水设计标准', 'GB 50015-2019', 'GB50015-2019', 'active', '2026-01-01')
                """
            )
        conn.close()

        # 1. Negative test: unrelated report fixture emits 0 rules
        unrelated_parsed = {
            "sections": [
                {
                    "heading": "第1章 项目概况",
                    "level": 1,
                    "path": ["第1章 项目概况"],
                    "paragraphs": [{"text": "上海财经大学大数据研究中心新建科研楼项目。"}],
                    "tables": [],
                },
                {
                    "heading": "6.7 暖通设计",
                    "level": 2,
                    "path": ["第六章", "6.7 暖通设计"],
                    "paragraphs": [{"text": "采用多联机空调系统，计算夏季冷负荷和冬季热负荷。"}],
                    "tables": [[["建筑类别", "冷负荷指标(W/m2)", "热负荷指标(W/m2)"], ["科研用房", "110", "75"]]],
                },
            ]
        }
        neg_rules = rules_engine.extract_derivation_rules_from_report("rep-shufe", unrelated_parsed, db_path=self.db_path)
        self.assertEqual(neg_rules, [])

        # 2. Positive test: Jiangtaixiang-like Ch3 + Ch5 fixture emits all 16 rules
        jt_parsed = _jiangtaixiang_parsed_fixture()
        pos_rules = rules_engine.extract_derivation_rules_from_report("rep-jt", jt_parsed, db_path=self.db_path)
        codes = {r["rule_code"] for r in pos_rules}
        expected = {f"R{i:02d}" for i in range(1, 16)} | {"R14B"}
        self.assertEqual(codes, expected)
        for r in pos_rules:
            self.assertEqual(r["expert_status"], "pending")
            self.assertEqual(r["source_report_id"], "rep-jt")
            self.assertTrue(r["source_location"])
            self.assertTrue(r["source_excerpt"])
        r14 = [r for r in pos_rules if r["rule_code"] == "R14"][0]
        self.assertEqual(r14["basis_standard_id"], "std-gb50015")

        # 3. Expert review workflow: approve, reject, withdraw, update + re-extract preservation
        approved = rules_engine.review_rule("R03", "approve", reviewer="张工", review_comment="符合北京市配置指标", db_path=self.db_path)
        self.assertEqual(approved["expert_status"], "approved")
        self.assertEqual(approved["reviewer"], "张工")
        self.assertTrue(approved["reviewed_at"])

        rules_engine.update_rule("R03", condition_expr="完全中学占居住人口4.2%（专家核定）", db_path=self.db_path)
        rejected = rules_engine.review_rule("R06", "reject", reviewer="李工", review_comment="附加比例待核", db_path=self.db_path)
        self.assertEqual(rejected["expert_status"], "rejected")

        self.assertEqual(len(rules_engine.list_rules(db_path=self.db_path, only_approved=True)), 1)

        # Re-extract same report_id MUST preserve approved/rejected status, reviewer, comment, and manual formula/condition edits
        rules_engine.extract_derivation_rules_from_report("rep-jt", jt_parsed, db_path=self.db_path)
        r03_after = rules_engine.get_rule_detail("R03", report_id="rep-jt", db_path=self.db_path)
        self.assertEqual(r03_after["expert_status"], "approved")
        self.assertEqual(r03_after["reviewer"], "张工")
        self.assertEqual(r03_after["condition_expr"], "完全中学占居住人口4.2%（专家核定）")
        self.assertEqual(r03_after["source_report_id"], "rep-jt")

        r06_after = rules_engine.get_rule_detail("R06", report_id="rep-jt", db_path=self.db_path)
        self.assertEqual(r06_after["expert_status"], "rejected")

        # Extracting a different report_id keeps its own isolated pending rows without touching rep-jt
        rules_engine.extract_derivation_rules_from_report("rep-jt-v2", jt_parsed, db_path=self.db_path)
        r03_v2 = rules_engine.get_rule_detail("R03", report_id="rep-jt-v2", db_path=self.db_path)
        self.assertEqual(r03_v2["source_report_id"], "rep-jt-v2")
        self.assertEqual(r03_v2["expert_status"], "pending")
        self.assertNotEqual(r03_v2["condition_expr"], "完全中学占居住人口4.2%（专家核定）")

        withdrawn = rules_engine.review_rule("R03", "withdraw", report_id="rep-jt", db_path=self.db_path)
        self.assertEqual(withdrawn["expert_status"], "pending")
        self.assertEqual(withdrawn["reviewed_at"], "")


if __name__ == "__main__":
    unittest.main()
