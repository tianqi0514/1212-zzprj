"""Read only local, whitelisted OOXML parts, without launching an office application."""
from __future__ import annotations

import io
import posixpath
import re
import stat
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
from zlib import error as ZlibError


class _Tree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = self.elements = 0

    def doctype(self, *args):
        raise ValueError("不接受含 DTD 的文档")

    def start(self, tag, attrs):
        self.depth += 1
        self.elements += 1
        if self.depth > 96 or self.elements > 220_000 or len(attrs) > 128:
            raise ValueError("文档结构超限，请拆分")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _xml(archive: ZipFile, name: str, expected: str) -> ET.Element:
    if archive.getinfo(name).file_size > 16 * 1024 * 1024:
        raise ValueError("文档内的单个 XML 超限，请拆分")
    root = ET.fromstring(archive.read(name), parser=ET.XMLParser(target=_Tree()))
    if root.tag.rsplit("}", 1)[-1] != expected:
        raise ValueError("文档内部类型与扩展名不一致")
    return root


def _validate(archive: ZipFile, word: bool):
    seen = set()
    total = 0
    for entry in archive.infolist():
        name = entry.filename.casefold()
        total += entry.file_size
        if (
            name in seen
            or entry.filename != entry.orig_filename
            or name.startswith("/")
            or ".." in name.split("/")
            or "\\" in name
            or ":" in name
            or stat.S_ISLNK(entry.external_attr >> 16)
            or entry.flag_bits & 1
            or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
        ):
            raise ValueError("不支持的包结构、重复路径或加密文档")
        if (
            len(seen) >= 2048
            or total > 80 * 1024 * 1024
            or entry.file_size > 1_000_000 + 250 * entry.compress_size
        ):
            raise ValueError("压缩文件展开过大，请拆分")
        if (
            name.endswith(("vbaproject.bin", ".exe", ".dll"))
            or "/activex/" in name
            or "/embeddings/" in name
        ):
            raise ValueError("请移除宏、控件和嵌入对象后上传")
        seen.add(name)
    types = _xml(archive, "[Content_Types].xml", "Types")
    part, expected = (
        ("/word/document.xml", "wordprocessingml.document")
        if word
        else ("/xl/workbook.xml", "spreadsheetml.sheet")
    )
    declared = [t.get("ContentType") for t in types if t.get("PartName") == part]
    if declared != [
        f"application/vnd.openxmlformats-officedocument.{expected}.main+xml"
    ]:
        raise ValueError("文档格式与扩展名不符，或含宏")


def _row(cells: list[dict], label: str, table_id: str, row: int, **meta) -> dict:
    pos = 0
    for cell in cells:
        if pos + len(cell["value"]) > 180_000:
            raise ValueError("单行表格过长，请拆分")
        cell["start"] = pos
        pos += len(cell["value"])
        cell["end"] = pos
        pos += 1
    return dict(
        kind="table",
        label=label,
        text="\t".join(c["value"] for c in cells),
        table_id=table_id,
        row=row,
        cells=cells,
        **meta,
    )


def _word_text(node: ET.Element, ns: str) -> str:
    parts = []

    def visit(n):
        if n.tag in (ns + "del", ns + "moveFrom", ns + "instrText"):
            return
        if n.tag == ns + "t":
            parts.append(n.text or "")
        elif n.tag in (ns + "tab", ns + "br", ns + "cr"):
            parts.append("\t" if n.tag == ns + "tab" else "\n")
        elif n.tag == ns + "footnoteReference":
            parts.append("〔脚注" + n.get(ns + "id", "") + "〕")
        else:
            for child in n:
                visit(child)

    visit(node)
    return "".join(parts)


def _word(archive, warnings):
    doc = _xml(archive, "word/document.xml", "document")
    ns = doc.tag.removesuffix("document")
    body = doc.find(ns + "body")
    if body is None:
        raise ValueError("Word 正文结构缺失")
    paragraph = table = 0
    for node in body:
        if node.tag == ns + "p":
            paragraph += 1
            text = _word_text(node, ns)
            if text.strip():
                yield dict(
                    kind="paragraph",
                    label=f"正文第 {paragraph} 段",
                    paragraph=paragraph,
                    text=text,
                )
            if (
                node.find(".//" + ns + "drawing") is not None
                or node.find(".//" + ns + "pict") is not None
            ):
                warnings.append("Word 内嵌图片未作文字识别，可将图片单独上传")
                yield dict(
                    kind="drawing",
                    label=f"第 {paragraph} 段插图",
                    paragraph=paragraph,
                    text="",
                    manual=True,
                )
        elif node.tag == ns + "tbl":
            table += 1
            for row_num, row in enumerate(node.findall(ns + "tr"), 1):
                cells, col = [], 1
                for tc in row.findall(ns + "tc"):
                    props = tc.find(ns + "tcPr")
                    span, merge = 1, None
                    if props is not None:
                        width = props.find(ns + "gridSpan")
                        vertical = props.find(ns + "vMerge")
                        if width is not None:
                            span = int(width.get(ns + "val", "1"))
                        if vertical is not None:
                            merge = vertical.get(ns + "val", "continue")
                    if span < 1 or col + span > 16385:
                        raise ValueError("Word 表格列数超限")
                    paragraphs = [_word_text(p, ns) for p in tc.findall(ns + "p")]
                    cell = dict(
                        column=col,
                        ref=f"R{row_num}C{col}",
                        value="\n".join(paragraphs),
                        span=span,
                    )
                    if merge:
                        cell["vertical_merge"] = merge
                    if tc.find(ns + "tbl") is not None:
                        warnings.append("Word 含嵌套表格，请打开原件核对内表")
                        cell["manual"] = True
                    cells.append(cell)
                    col += span
                if cells:
                    header = row.find(ns + "trPr/" + ns + "tblHeader") is not None
                    yield _row(
                        cells,
                        f"表 {table} 第 {row_num} 行",
                        f"word-{table}",
                        row_num,
                        header=header,
                    )
        elif node.tag != ns + "sectPr":
            warnings.append("Word 含特殊内容控件或修订，请在原件中核对")
    if "word/footnotes.xml" in archive.namelist():
        for note in _xml(archive, "word/footnotes.xml", "footnotes"):
            ident = note.get(ns + "id", "")
            if not note.get(ns + "type") and ident.isdecimal():
                yield dict(
                    kind="footnote",
                    label="脚注 " + ident,
                    text=_word_text(note, ns),
                    manual=True,
                )


def _column(ref: str):
    match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", ref)
    if not match:
        raise ValueError("单元格坐标格式不正确")
    number = 0
    for letter in match[1]:
        number = number * 26 + ord(letter) - 64
    if number > 16384 or int(match[2]) > 1048576:
        raise ValueError("单元格坐标超限")
    return number, int(match[2])


def _strings(el):
    return "".join(t.text or "" for t in el.findall("{*}t") + el.findall("{*}r/{*}t"))


def _excel(archive, warnings):
    doc = _xml(archive, "xl/workbook.xml", "workbook")
    rels = _xml(archive, "xl/_rels/workbook.xml.rels", "Relationships")
    sheets = {}
    for link in rels:
        if link.get("TargetMode") == "External" or not link.get("Type", "").endswith(
            "/worksheet"
        ):
            continue
        name = posixpath.normpath(posixpath.join("xl", link.attrib["Target"])).lstrip(
            "/"
        )
        rid = link.attrib["Id"]
        if not name.startswith("xl/worksheets/") or rid in sheets:
            raise ValueError("工作表链接无效")
        sheets[rid] = name
    strings = []
    if "xl/sharedStrings.xml" in archive.namelist():
        strings = [
            _strings(si)
            for si in _xml(archive, "xl/sharedStrings.xml", "sst").findall("{*}si")
        ]
    seen = set()
    for ordinal, sheet in enumerate(doc.findall("{*}sheets/{*}sheet"), 1):
        title = sheet.attrib["name"]
        if len(title) > 128 or title in seen or ordinal > 128:
            raise ValueError("工作表名称重复或数量超限")
        seen.add(title)
        if sheet.get("state", "visible") != "visible":
            warnings.append(f"工作表「{title}」已隐藏，未抽取")
            continue
        rid = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
        if rid not in sheets:
            raise ValueError("无法定位工作表")
        root = _xml(archive, sheets[rid], "worksheet")
        merges = {}
        for merged in root.findall("{*}mergeCells/{*}mergeCell"):
            ref = merged.attrib["ref"]
            left, right = ref.split(":")
            _column(left)
            _column(right)
            merges[left] = ref
        hidden_cols = [
            (int(c.attrib["min"]), int(c.attrib["max"]))
            for c in root.findall("{*}cols/{*}col")
            if c.get("hidden") in ("1", "true")
        ]
        if len(hidden_cols) > 256:
            raise ValueError("隐藏列分组过多")
        previous = 0
        for row in root.findall("{*}sheetData/{*}row"):
            row_num = int(row.get("r", previous + 1))
            if not previous < row_num <= 1048576:
                raise ValueError("工作表行坐标重复或越界")
            previous = row_num
            if row.get("hidden") in ("1", "true"):
                warnings.append("工作表含隐藏行，未用于提取候选")
                continue
            cells = []
            for node in row.findall("{*}c"):
                ref = node.attrib["r"]
                col, r = _column(ref)
                if r != row_num or (cells and col <= cells[-1]["column"]):
                    raise ValueError("工作表单元格坐标重复或错位")
                value = node.findtext("{*}v", default="")
                cell = dict(column=col, ref=ref)
                if ref in merges:
                    cell["merge"] = merges[ref]
                formula = node.find("{*}f")
                if any(a <= col <= b for a, b in hidden_cols):
                    warnings.append("工作表含隐藏列，未用于提取候选")
                    continue
                if formula is not None:
                    cell.update(formula=formula.text or "", cached=value, manual=True)
                    value = "=" + (formula.text or "〔共享公式〕")
                    warnings.append("表内公式仅作原文保留，不执行，也不采用缓存结果")
                elif node.get("t") == "s":
                    if not value.isdecimal() or int(value) >= len(strings):
                        raise ValueError("共享字符串索引无效")
                    value = strings[int(value)]
                elif node.get("t") == "inlineStr":
                    value = (
                        _strings(node.find("{*}is"))
                        if node.find("{*}is") is not None
                        else ""
                    )
                elif node.get("t", "n") not in ("n", "str"):
                    cell["manual"] = True
                cell["value"] = value
                cells.append(cell)
                if len(cells) > 512:
                    raise ValueError("工作表列数过多，请拆分")
            if any(c["value"] or "merge" in c for c in cells):
                yield _row(
                    cells,
                    f"{title} 第 {row_num} 行",
                    f"xlsx-{ordinal}",
                    row_num,
                    sheet=title,
                )
    if not seen:
        raise ValueError("工作簿缺少工作表")


def office(ext: str, data: bytes, warnings: list[str]):
    if not data.startswith(b"PK\x03\x04"):
        raise ValueError("内容不是 DOCX 或 XLSX，请核对扩展名")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            word = ext == ".docx"
            _validate(archive, word)
            yield from (_word if word else _excel)(archive, warnings)
    except (
        BadZipFile,
        ET.ParseError,
        KeyError,
        TypeError,
        LookupError,
        OverflowError,
        ZlibError,
        EOFError,
        UnicodeError,
        OSError,
        NotImplementedError,
        RuntimeError,
    ):
        raise ValueError("Office 文件损坏或内部结构不完整") from None
