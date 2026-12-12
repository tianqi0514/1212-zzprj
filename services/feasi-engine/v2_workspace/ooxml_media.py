"""Word-native tables, list numbering and embedded local raster images."""
from io import BytesIO
from xml.etree import ElementTree as ET

from .documents import table_layout
from .intake import MAX_BYTES
from .intake_pages import MAX_PIXELS
from .ooxml_parts import W, R, WIDTH, INK, add, paragraph, table
from .storage import Problem, digest, require

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
PIC = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
for prefix, ns in (("a", A), ("wp", WP), ("pic", PIC)):
    ET.register_namespace(prefix, ns[1:-1])


def numbering(lists):
    root = ET.Element(W + "numbering")
    for index, (style, label) in enumerate((("bullet", "•"), ("decimal", "%1."))):
        abstract = add(root, "abstractNum", abstractNumId=index)
        add(abstract, "multiLevelType", val="singleLevel")
        level = add(abstract, "lvl", ilvl=0)
        add(level, "start", val=1)
        add(level, "numFmt", val=style)
        add(level, "lvlText", val=label)
        add(level, "lvlJc", val="left")
        props = add(level, "pPr")
        add(add(props, "tabs"), "tab", val="num", pos=720)
        add(props, "ind", left=720, hanging=360)
    for index, (kind, start) in enumerate(lists, 1):
        instance = add(root, "num", numId=index)
        add(instance, "abstractNumId", val=int(kind == "orderedList"))
        add(add(instance, "lvlOverride", ilvl=0), "startOverride", val=start)
    return root


def list_paragraph(body, number, continued):
    p = paragraph(body)
    props = p.find(W + "pPr")
    if continued:
        add(props, "ind", left=720, firstLine=0)
    else:
        num = add(props, "numPr")
        add(num, "ilvl", val=0)
        add(num, "numId", val=number)
        add(props, "ind", left=720, hanging=360)
    return p


def table_cells(body, node):
    cols, layout = table_layout(node)
    weights = [0] * cols
    for line in layout:
        for pos, cell, _ in line:
            for off, width in enumerate(cell["attrs"].get("colwidth", ())):
                if width:
                    weights[pos + off] = width
    weights = [w or 120 for w in weights]
    free = WIDTH - cols * 240
    widths = [240 + free * w // sum(weights) for w in weights]
    widths[-1] += WIDTH - sum(widths)
    tbl = table(body, widths)
    for index, (row, spans) in enumerate(zip(node["content"], layout)):
        tr = add(tbl, "tr")
        if not index and all(c["type"] == "tableHeader" for _, c, _ in spans):
            add(add(tr, "trPr"), "tblHeader")
        for col, cell, continued in spans:
            attrs = cell["attrs"]
            colspan = attrs["colspan"]
            header = cell["type"] == "tableHeader"
            tc = add(tr, "tc")
            props = add(tc, "tcPr")
            add(props, "tcW", w=sum(widths[col : col + colspan]), type="dxa")
            if colspan != 1:
                add(props, "gridSpan", val=colspan)
            if attrs["rowspan"] > 1:
                add(props, "vMerge", val="continue" if continued else "restart")
            add(
                props,
                "shd",
                val="clear",
                fill=INK if header else ("EDF4F7" if index % 2 else "FFFFFF"),
            )
            add(props, "vAlign", val="center")
            if continued:
                paragraph(tc, "Cell")
                continue
            for offset, para in enumerate(cell["content"]):
                location = dict(
                    cell=attrs["cellId"], row=row["attrs"]["rowId"], paragraph=offset
                )
                yield paragraph(tc, "CellHeader" if header else "Cell"), para, location


def _safe_png(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "缺少已授权的归档原图", 409)
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise Problem(422, "未安装 Pillow，暂不能导出插图") from None
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "TIFF"]) as src:
            require(
                src.width * src.height <= MAX_PIXELS
                and getattr(src, "n_frames", 1) == 1,
                "图片超限或含多页",
            )
            image = ImageOps.exif_transpose(src)
            image.thumbnail((2400, 2400))
            image = image.convert(
                "RGBA"
                if "A" in image.getbands() or "transparency" in image.info
                else "RGB"
            )
            image.info.clear()
            buf = BytesIO()
            image.save(buf, "PNG")
            # Preserve aspect, never upsample a small figure beyond 96 dpi.
            scale = min(9525, WIDTH * 635 / image.width, 6500000 / image.height)
            return (
                buf.getvalue(),
                dict(
                    cx=str(round(image.width * scale)),
                    cy=str(round(image.height * scale)),
                ),
            )
    except (
        OSError,
        ValueError,
        EOFError,
        Image.DecompressionBombError,
        OverflowError,
        SyntaxError,
    ):
        raise Problem(422, "归档图片无法解码") from None


class Figures:
    def __init__(self):
        self.files = {}
        self.sources = {}
        self.count = 0

    def insert(self, body, attrs, images):
        src = attrs["sourceId"]
        if src not in self.sources:
            data, extent = _safe_png(images.get(src))
            require(
                len(data) + sum(map(len, self.files.values())) < MAX_BYTES,
                "插图合计超限，请压缩原图或拆分报告",
            )
            name = f"image{len(self.files)+1}"
            self.files[name] = data
            self.sources[src] = name, extent
        name, extent = self.sources[src]
        self.count += 1
        p = paragraph(body)
        props = p.find(W + "pPr")
        add(props, "keepNext")
        add(props, "ind", firstLine=0)
        add(props, "jc", val="center")
        sub = ET.SubElement
        inline = sub(
            add(add(p, "r"), "drawing"),
            WP + "inline",
            distT="0",
            distB="0",
            distL="0",
            distR="0",
        )
        sub(inline, WP + "extent", extent)
        alt = attrs.get("alt") or attrs["caption"]
        sub(inline, WP + "docPr", id=str(self.count), name=f"图 {self.count}", descr=alt)
        sub(
            sub(inline, WP + "cNvGraphicFramePr"),
            A + "graphicFrameLocks",
            noChangeAspect="1",
        )
        graphic = sub(sub(inline, A + "graphic"), A + "graphicData", uri=PIC[1:-1])
        pic = sub(graphic, PIC + "pic")
        nv = sub(pic, PIC + "nvPicPr")
        sub(nv, PIC + "cNvPr", id="0", name=name + ".png", descr=alt)
        sub(nv, PIC + "cNvPicPr")
        fill = sub(pic, PIC + "blipFill")
        sub(fill, A + "blip", {R + "embed": "r" + name})
        sub(sub(fill, A + "stretch"), A + "fillRect")
        shape = sub(pic, PIC + "spPr")
        transform = sub(shape, A + "xfrm")
        sub(transform, A + "off", x="0", y="0")
        sub(transform, A + "ext", extent)
        sub(sub(shape, A + "prstGeom", prst="rect"), A + "avLst")
        return digest(self.files[name])
