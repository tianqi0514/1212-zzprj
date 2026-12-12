"""Stateless, local upload intake for v2. Run outside a database transaction.

IDs and Python character offsets are local to one source revision. A table anchor
keeps the original row, cell coordinates and any formula as inert data. Only the
project service may bind an upload, assign a revision and approve a value.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import PurePath

from .intake_fields import candidates
from .intake_office import office
from .intake_pages import IMAGE_EXTENSIONS, images, pdf

MAX_BYTES = 25 * 1024 * 1024
MAX_CHARACTERS = 2_000_000
MAX_ANCHORS = 10_000
MAX_CELLS = 50_000
ALLOWED_EXTENSIONS = IMAGE_EXTENSIONS | {".txt", ".md", ".pdf", ".docx", ".xlsx"}


def _text(data: bytes, warnings: list[str]):
    if data.startswith((b"%PDF-", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff")):
        raise ValueError("文件内容与文本扩展名不符")
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeError:
                text = data.decode("gb18030")
                warnings.append("原件按 GB18030 解码，请核对文字")
    except UnicodeError:
        raise ValueError("无法识别文字编码，请另存为 UTF-8") from None
    if len(text) > MAX_CHARACTERS or re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text):
        raise ValueError("文本含二进制内容或字数过多")
    if not text.strip():
        raise ValueError("文本没有有效内容")
    for line_no, line in enumerate(text.splitlines(), 1):
        if line.strip():
            yield dict(kind="line", label=f"第 {line_no} 行", text=line, line=line_no)


def validate_source(filename: str, data: bytes) -> str:
    if (
        not isinstance(filename, str)
        or len(filename) > 255
        or not filename.strip()
        or re.search(r"[/\\:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", filename)
    ):
        raise ValueError("文件名无效，请仅使用文件名和扩展名")
    if not isinstance(data, bytes) or not data or len(data) > MAX_BYTES:
        raise ValueError("请上传非空文件，单件不超过 25 MiB")
    ext = PurePath(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("请上传 TXT、MD、PDF、DOCX、XLSX 或静态图片")
    return ext


def parse_source(filename: str, data: bytes, *, pack_id: str = "edu-school",
                 extract: bool = True) -> dict:
    """Validate bytes by format. An unreadable page is manual, a bad file raises ValueError."""
    ext = validate_source(filename, data)
    warnings: list[str] = []
    if ext in (".txt", ".md"):
        reader = _text(data, warnings)
    elif ext in (".docx", ".xlsx"):
        reader = office(ext, data, warnings)
    elif ext == ".pdf":
        reader = pdf(data, warnings)
    else:
        reader = images(ext, data, warnings)
    anchors = []
    characters = cells = 0
    try:
        for index, anchor in enumerate(reader, 1):
            text = anchor["text"]
            characters += len(text)
            cells += len(anchor.get("cells", ()))
            if (
                index > MAX_ANCHORS
                or characters > MAX_CHARACTERS
                or cells > MAX_CELLS
                or len(text) > 180_000
            ):
                raise ValueError("文档字数、行数或单元格过多，请分段或拆分上传")
            anchors.append(
                {
                    **anchor,
                    "id": f"a{index}",
                    "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                }
            )
    except ValueError as error:
        # Keep format-specific instructions, never library errors containing user bytes.
        if re.match("[\u4e00-\u9fff]|(?:PDF|Office|Word) ", str(error)):
            raise
        raise ValueError("内部格式无效，请检查文件") from None
    if not anchors:
        warnings.append("未提取到可见文本，请打开原件手工录入")
        anchors.append(
            dict(
                id="a1",
                label="原件",
                kind="manual",
                manual=True,
                text="",
                text_sha256=hashlib.sha256(b"").hexdigest(),
            )
        )
    # Keep table structure identical for client files, standards and quota replay.
    # Only a client intake may propose project facts.
    found = candidates(anchors, warnings, pack_id, extract=extract)
    return {
        "anchors": anchors,
        "candidates": found,
        "warnings": list(dict.fromkeys(warnings)),
    }
