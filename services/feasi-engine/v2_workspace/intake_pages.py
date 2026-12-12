"""Offline paginated readers. No network fallback, filename or uploaded command."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time

# Only supplied by this module. Vision receives bytes on stdin, never Swift source.
_VISION = """
import Foundation
import Vision
let input = FileHandle.standardInput.readDataToEndOfFile()
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans","en-US"]
request.usesLanguageCorrection = false
try VNImageRequestHandler(data: input, options: [:]).perform([request])
let output = (request.results ?? []).compactMap { box -> [Any]? in
    guard let match = box.topCandidates(1).first else { return nil }
    return [match.string, Double(match.confidence)]
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: output))
"""
_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".tiff": "TIFF",
    ".tif": "TIFF",
}
IMAGE_EXTENSIONS = frozenset(_FORMATS)
MAX_PAGES = 500
MAX_PIXELS = 24_000_000
MAX_OCR_PAGES = 12


def _run(args: list[str], data: bytes, deadline: float, limit: int) -> bytes:
    """Bound stdout while the child runs. Do not reflect parser errors or filenames."""
    if time.monotonic() >= deadline:
        raise TimeoutError
    with tempfile.TemporaryFile() as src, selectors.DefaultSelector() as selector:
        src.write(data)
        src.seek(0)
        with subprocess.Popen(
            args,
            stdin=src,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        ) as child:
            selector.register(child.stdout, selectors.EVENT_READ)
            out = bytearray()
            try:
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0 or not selector.select(left):
                        raise TimeoutError
                    part = os.read(child.stdout.fileno(), 65536)
                    if not part:
                        break
                    if len(out) + len(part) > limit:
                        raise ValueError("单次解析结果超限，请拆分文件")
                    out.extend(part)
                if child.wait(timeout=max(0, deadline - time.monotonic())):
                    raise ValueError("文件无法读取，请核对格式或移除加密")
                return bytes(out)
            finally:
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass


def _tesseract(image: bytes, deadline: float) -> list:
    data = _run(
        ["tesseract", "stdin", "stdout", "-l", "chi_sim+eng", "--psm", "6", "tsv"],
        image,
        deadline,
        1_000_000,
    )
    lines = {}
    for item in csv.DictReader(
        io.StringIO(data.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if item["level"] == "5" and item["text"]:
            line = tuple(item[k] for k in ("block_num", "par_num", "line_num"))
            lines.setdefault(line, []).append((item["text"], float(item["conf"]) / 100))
    return [
        ("".join(t for t, _ in words), min(c for _, c in words))
        for words in lines.values()
    ]


def _recognize(image: bytes, deadline: float) -> tuple[str, float | None, str]:
    """Local engines only. Confidence is the weakest included line, not an approval."""
    if sys.platform == "darwin" and shutil.which("swift"):
        engine = "macOS Vision"
        rows = json.loads(_run(["swift", "-e", _VISION], image, deadline, 1_000_000))
    elif shutil.which("tesseract"):
        engine = "Tesseract"
        rows = _tesseract(image, deadline)
    else:
        return "", None, ""
    return (
        "\n".join(t for t, _ in rows),
        min((confidence for _, confidence in rows), default=None),
        engine,
    )


def _scan(
    page: int,
    label: str,
    kind: str,
    image: bytes,
    deadline: float,
    warnings: list[str],
    original: str = "",
) -> dict:
    text, confidence, engine = "", None, ""
    if image:
        try:
            text, confidence, engine = _recognize(
                image, min(deadline, time.monotonic() + 15)
            )
        except (
            ValueError,
            OSError,
            KeyError,
            TypeError,
            csv.Error,
            subprocess.SubprocessError,
        ):
            pass
    manual = not text.strip() or confidence is None or confidence < 0.80
    if manual:
        warnings.append(label + ("识别置信度不足" if text else "无可用识别结果") + "，请对照原件手动录入")
    else:
        warnings.append(label + "为 OCR 摘录，请与原件核对")
    result = dict(
        label=label,
        page=page,
        kind=kind,
        text=text or original,
        manual=manual,
        ocr=engine or None,
        confidence=confidence,
    )
    if original and text:
        result["text_layer"] = original
    return result


def images(ext: str, data: bytes, warnings: list[str]):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ValueError("缺少 Pillow，无法验证图片") from None
    deadline = time.monotonic() + 40
    try:
        with Image.open(io.BytesIO(data), formats=[_FORMATS[ext]]) as img:
            img.verify()
        with Image.open(io.BytesIO(data), formats=[_FORMATS[ext]]) as img:
            count = getattr(img, "n_frames", 1)
            if count > MAX_OCR_PAGES or (count != 1 and img.format != "TIFF"):
                raise ValueError("不支持动画或超长图片，请拆分为静态图像")
            pixels = 0
            for page in range(1, count + 1):
                img.seek(page - 1)
                pixels += img.width * img.height
                if pixels > MAX_PIXELS:
                    raise ValueError("图片像素超限，请缩小或拆分")
                frame = ImageOps.exif_transpose(img).convert("RGB")
                size = frame.size
                frame.thumbnail((2600, 2600))
                frame.info.clear()
                clean = io.BytesIO()
                frame.save(clean, format="PNG")
                anchor = _scan(
                    page, f"图片第 {page} 页", "image", clean.getvalue(), deadline, warnings
                )
                yield {**anchor, "width": size[0], "height": size[1]}
    except (
        OSError,
        EOFError,
        Image.DecompressionBombError,
        SyntaxError,
        OverflowError,
        IndexError,
    ):
        raise ValueError("图片损坏或扩展名与内容不一致") from None


def pdf(data: bytes, warnings: list[str]):
    if not re.match(rb"%PDF-[12]\.\d", data) or b"%%EOF" not in data[-2048:]:
        raise ValueError("PDF 文件头或尾部无效")
    if not shutil.which("pdfinfo"):
        raise ValueError("缺少 Poppler 的 pdfinfo，无法验证 PDF")
    deadline = time.monotonic() + 55
    try:
        info = _run(
            ["pdfinfo", "-"], data, min(deadline, time.monotonic() + 10), 256_000
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("PDF 验证失败，请确认是否加密或损坏") from None
    counts = re.findall(rb"^Pages:[ \t]+(\d+)[ \t]*$", info, re.M)
    if len(counts) != 1 or not (1 <= int(counts[0]) <= MAX_PAGES):
        raise ValueError("PDF 页数无效或超过 500 页，请拆分后上传")
    if re.search(rb"^Encrypted:\s+yes", info, re.M):
        raise ValueError("请先移除 PDF 加密")
    count = int(counts[0])
    try:
        raw = _run(
            ["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
            data,
            min(deadline, time.monotonic() + 20),
            8_000_000,
        )
        pages = raw.decode("utf-8").removesuffix("\f").split("\f")
        if len(pages) != count:
            raise ValueError("PDF 文字层与页码不一致")
    except (OSError, ValueError, subprocess.SubprocessError):
        pages = [""] * count
        warnings.append("PDF 文字层读取失败，请按页核对原件")
    scans = 0
    for page, text in enumerate(pages, 1):
        label = f"第 {page} 页"
        stripped = text.strip()
        if (
            stripped
            and not re.fullmatch(r"[-—第\s]*[0-9]{1,4}[\s页—-]*", stripped)
            and "�" not in stripped
        ):
            yield dict(label=label, kind="pdf", page=page, text=text.rstrip("\n"))
            continue
        scans += 1
        png = b""
        if scans <= MAX_OCR_PAGES and time.monotonic() < deadline:
            try:
                png = _run(
                    [
                        "pdftoppm",
                        "-f",
                        str(page),
                        "-l",
                        str(page),
                        "-singlefile",
                        "-scale-to",
                        "2300",
                        "-png",
                        "-",
                    ],
                    data,
                    min(deadline, time.monotonic() + 8),
                    18_000_000,
                )
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        elif scans == MAX_OCR_PAGES + 1:
            warnings.append("本次最多识别 12 张扫描页，未识别页请人工录入或拆分后重试")
        yield _scan(page, label, "pdf", png, deadline, warnings, text)
