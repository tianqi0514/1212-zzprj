"""Isolated conversion of server-issued artifacts only. Never passes uploads to Office."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from xml.etree import ElementTree as ET
import os
import re
import shutil
import subprocess
import sys

from . import artifacts
from .storage import Problem, digest, require

_slots = BoundedSemaphore(2)


def _font_config(directory):
    # The headless macOS build uses fontconfig rather than CoreText. Expose
    # the system faces to this private profile only, without installing them.
    if sys.platform != "darwin":
        return
    faces = directory / "fonts"
    faces.mkdir()
    config = ET.Element("fontconfig")
    ET.SubElement(config, "dir").text = str(faces)
    ET.SubElement(config, "cachedir").text = str(directory / "cache")
    for requested, actual, name in [
        ("宋体", "Songti SC", "Supplemental/Songti.ttc"),
        ("黑体", "Heiti SC", "STHeiti Medium.ttc"),
    ]:
        source = Path("/System/Library/Fonts") / name
        if source.is_file():
            (faces / source.name).symlink_to(source)
            rule = ET.SubElement(config, "alias", binding="strong")
            ET.SubElement(rule, "family").text = requested
            ET.SubElement(ET.SubElement(rule, "prefer"), "family").text = actual
    ET.ElementTree(config).write(
        directory / "fonts.conf", encoding="utf-8", xml_declaration=True
    )


def _invoke(directory, command, timeout=20):
    # A fresh user profile cannot inherit extensions, recent documents or app credentials.
    env = {
        "HOME": str(directory),
        "TMPDIR": str(directory),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "C",
        "PATH": os.defpath,
    }
    if (directory / "fonts.conf").exists():
        env.update(
            FONTCONFIG_FILE=str(directory / "fonts.conf"),
            FONTCONFIG_PATH=str(directory),
        )
    try:
        p = subprocess.run(
            command,
            cwd=directory,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
        )
    except (subprocess.SubprocessError, OSError):
        raise Problem(503, "版式检查工具不可用，请检查本机 LibreOffice 和 Poppler") from None
    return p.stdout.decode("utf-8", "replace")


def _office(directory):
    # Ignore broken launchers, e.g. a stale symlink to a removed desktop installation.
    seen = set()
    for folder in os.get_exec_path():
        if not Path(folder).is_absolute():
            continue
        path = shutil.which("soffice", path=folder)
        if path and path not in seen:
            seen.add(path)
            try:
                version = _invoke(
                    directory,
                    [
                        path,
                        "-env:UserInstallation=" + (directory / "profile").as_uri(),
                        "--version",
                    ],
                )
                if version.startswith("LibreOffice"):
                    return path, version.splitlines()[0][:80]
            except Problem:
                continue
    raise Problem(503, "未找到可用的 LibreOffice，请安装本地转换工具后重试")


def _check(directory, output, version):
    info, fonts, text = (
        shutil.which(name) for name in ("pdfinfo", "pdffonts", "pdftotext")
    )
    require(info and fonts and text, "请安装 Poppler 后检查 PDF", 503)
    meta = _invoke(directory, [info, str(output)])
    hit = re.search(r"^Pages:\s*(\d+)", meta, re.MULTILINE)
    require(hit and 0 < int(hit[1]) <= 2400, "无法核验 PDF 页数", 409)
    rows = _invoke(directory, [fonts, str(output)]).splitlines()[2:]
    names = sorted(
        {re.sub("^[A-Z]{6}\\+", "", r.split()[0]) for r in rows if r.strip()}
    )
    embedded = bool(rows) and all(
        r.split()[-5] == "yes" for r in rows if len(r.split()) >= 6
    )
    rendered = _invoke(directory, [text, "-layout", str(output), "-"])
    require(rendered.strip(), "PDF 无法读取文字，请复核字体", 409)
    require(re.search(r"[\u4e00-\u9fff]{2,}", rendered), "缺少中文字体，已停止提供不完整的预览", 409)
    warnings = []
    if not embedded:
        warnings.append("有字体未嵌入")
    if "\ufffd" in rendered or "□□" in rendered:
        warnings.append("有疑似缺字")
    if any(not p.strip() for p in rendered.rstrip("\f").split("\f")):
        warnings.append("有疑似空白页")
    return {
        "pages": int(hit[1]),
        "renderer": version,
        "fonts": names,
        "embedded": embedded,
        "warnings": warnings,
    }


def convert(issued_bytes, root=None):
    if not _slots.acquire(timeout=2):
        raise Problem(429, "正在生成其他预览，请稍后重试")
    try:
        with TemporaryDirectory(dir=root) as work:
            directory = Path(work).resolve()
            _font_config(directory)
            binary, version = _office(directory)
            source = directory / "report.docx"
            source.write_bytes(issued_bytes)
            _invoke(
                directory,
                [
                    binary,
                    "-env:UserInstallation=" + (directory / "profile").as_uri(),
                    "--headless",
                    "--nologo",
                    "--norestore",
                    "--nodefault",
                    "--convert-to",
                    "pdf:writer_pdf_Export",
                    "--outdir",
                    work,
                    str(source),
                ],
                timeout=90,
            )
            output = source.with_suffix(".pdf")
            require(
                output.is_file() and 0 < output.stat().st_size < 150 * 1024 * 1024,
                "未生成可用的 PDF",
                503,
            )
            data = output.read_bytes()
            require(
                data.startswith(b"%PDF-") and b"%%EOF" in data[-512:], "PDF 文件不完整", 409
            )
            return (
                data,
                {
                    **_check(directory, output, version),
                    "docx_sha256": digest(issued_bytes),
                    "pdf_sha256": digest(data),
                },
            )
    finally:
        _slots.release()


def preview(store, user, pid, eid):
    _, blob = artifacts.download(store, user, pid, eid)
    pdf, metadata = convert(blob, store.root)
    require(artifacts.download(store, user, pid, eid)[1] == blob, "稿件已变化，请重新出件", 409)
    return pdf, metadata
