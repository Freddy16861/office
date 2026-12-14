"""
PDF 页面编辑：调整页面大小、加页码、裁剪、涂黑脱敏、签名、编辑（加文字 / 图片 / 方框 / 高亮 / 涂白）。

前端在页面预览上框选，坐标都是「看到的页面」上的比例（0~1，左上角为原点，page 从 0 开始），
这里统一换算成 PDF 未旋转的页面坐标再写入，所以旋转过的页面也能放对位置、文字保持正向。
"""

from __future__ import annotations

import base64
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from difflib import SequenceMatcher

import numpy as np
import pymupdf

from server.config import get_temp_dir

SESSIONS_DIR = "edit_sessions"
TOKEN = re.compile(r"^[0-9a-f]{32}$")
CJK_FONT = "FrCjk"  # 写入时嵌入 PyMuPDF 自带的 Droid Sans Fallback（中英文都是正常字宽），保存前只保留用到的字
_FONT_BUFFER: Optional[bytes] = None
MM = 72 / 25.4

# 纸张尺寸（毫米，纵向）
PAPER_SIZES = {
    "A3": (297, 420),
    "A4": (210, 297),
    "A5": (148, 210),
    "B5": (176, 250),
    "Letter": (215.9, 279.4),
    "Legal": (215.9, 355.6),
}

# 常见敏感信息（只匹配一行内的文字）
REDACT_PATTERNS = {
    "id_card": r"(?<![0-9])[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx](?![0-9])",
    "phone": r"(?<![0-9])1[3-9]\d{9}(?![0-9])",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "bank_card": r"(?<![0-9])(?:\d{4}[ -]?){3,4}\d{1,4}(?![0-9])",
}

MIN_BOX = 0.002


class EditError(Exception):
    """用户能看懂、能处理的失败。"""


# ---------------------------------------------------------------- 通用

def _open(path: str | Path) -> pymupdf.Document:
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:
        raise EditError("无法打开该 PDF，文件可能已损坏。") from exc
    if doc.needs_pass:
        doc.close()
        raise EditError("该 PDF 设置了打开密码，请先在「密码与权限」里移除密码。")
    if not doc.is_pdf:
        doc.close()
        raise EditError("只支持 PDF 文件。")
    return doc


def _save(doc: pymupdf.Document, output: str | Path, subset: bool = False) -> None:
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    if subset:
        try:
            doc.subset_fonts()  # 嵌入的中文字体有 3 MB，只留用到的字
        except Exception:
            pass
    doc.save(str(output), garbage=4, deflate=True)


def _use_font(page: pymupdf.Page) -> None:
    global _FONT_BUFFER
    if _FONT_BUFFER is None:
        _FONT_BUFFER = pymupdf.Font("cjk").buffer
    page.insert_font(fontname=CJK_FONT, fontbuffer=_FONT_BUFFER)


def _targets(total: int, pages: Optional[Sequence[int]]) -> List[int]:
    """从 1 开始的页码 → 从 0 开始的下标；不指定就是全部页"""
    if not pages:
        return list(range(total))
    picked = sorted({p - 1 for p in pages if 1 <= p <= total})
    if not picked:
        raise EditError("指定的页码不在文件范围内。")
    return picked


def _visible_rect(page: pymupdf.Page, box: Dict[str, float]) -> pymupdf.Rect:
    """比例坐标 → 看到的页面上的点坐标"""
    w, h = page.rect.width, page.rect.height
    x0 = min(max(float(box["x"]), 0.0), 1.0)
    y0 = min(max(float(box["y"]), 0.0), 1.0)
    x1 = min(x0 + max(float(box["w"]), 0.0), 1.0)
    y1 = min(y0 + max(float(box["h"]), 0.0), 1.0)
    return pymupdf.Rect(x0 * w, y0 * h, x1 * w, y1 * h)


def _page_rect(page: pymupdf.Page, box: Dict[str, float]) -> pymupdf.Rect:
    """比例坐标 → 未旋转的页面坐标（写入内容用）"""
    return (_visible_rect(page, box) * page.derotation_matrix).normalize()


def _color(value: Any, default=(0, 0, 0)) -> Tuple[float, float, float]:
    """'#rrggbb' → (r, g, b)，0~1"""
    if isinstance(value, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", value.strip()):
        v = value.strip().lstrip("#")
        return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    return default


def _decode_image(data: str) -> bytes:
    """data URL 或纯 base64 → 图片字节"""
    if not isinstance(data, str) or not data:
        raise EditError("缺少图片内容。")
    raw = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        blob = base64.b64decode(raw, validate=False)
    except Exception as exc:
        raise EditError("图片内容无法识别。") from exc
    if len(blob) > 15 * 1024 * 1024:
        raise EditError("单张图片不能超过 15 MB。")
    try:
        pymupdf.Pixmap(blob)
    except Exception as exc:
        raise EditError("图片格式不支持，请用 PNG 或 JPG。") from exc
    return blob


def _fit_text(page: pymupdf.Page, vis: pymupdf.Rect, text: str, size: float, color, align: int) -> None:
    """在看到的页面上的框 vis 里写字。
    行高约是字号的 1.6 倍，框略矮时先向下放宽半行；仍放不下再逐步缩小字号；最后放大框高兜底，保证文字不丢"""
    _use_font(page)
    rotate = page.rotation
    derot = page.derotation_matrix

    def attempt(r: pymupdf.Rect, fs: float) -> bool:
        shape = page.new_shape()
        left = shape.insert_textbox((r * derot).normalize(), text, fontname=CJK_FONT, fontsize=fs,
                                    color=color, align=align, rotate=rotate)
        if left >= 0:
            shape.commit()
            return True
        return False

    fs = max(4.0, float(size))
    if attempt(vis, fs) or attempt(pymupdf.Rect(vis.x0, vis.y0, vis.x1, vis.y1 + fs * 0.6), fs):
        return
    fs -= 1
    while fs >= 4:
        if attempt(vis, fs):
            return
        fs -= 1
    attempt(pymupdf.Rect(vis.x0, vis.y0, vis.x1, vis.y1 + 2000), 4)


# ---------------------------------------------------------------- 调整页面大小

def resize_pages(
    input_path: str,
    output_path: str,
    size: str = "A4",
    orientation: str = "auto",
    fit: str = "fit",
    width_mm: float = 0,
    height_mm: float = 0,
    pages: Optional[Sequence[int]] = None,
    margin_mm: float = 0,
) -> Dict[str, Any]:
    """把页面统一成指定纸张。fit：fit 等比缩放居中 / fill 拉伸铺满 / none 不缩放只居中（超出部分裁掉）"""
    if size == "custom":
        if not (10 <= width_mm <= 5000 and 10 <= height_mm <= 5000):
            raise EditError("自定义尺寸的宽和高要在 10 ~ 5000 毫米之间。")
        base_w, base_h = width_mm, height_mm
    elif size in PAPER_SIZES:
        base_w, base_h = PAPER_SIZES[size]
    else:
        raise EditError("不支持的纸张大小。")
    if fit not in ("fit", "fill", "none"):
        raise EditError("不支持的缩放方式。")
    margin = max(0.0, min(float(margin_mm), 100.0)) * MM

    src = _open(input_path)
    out = pymupdf.open()
    try:
        chosen = set(_targets(len(src), pages))
        for i in range(len(src)):
            if i not in chosen:
                out.insert_pdf(src, from_page=i, to_page=i)
                continue
            sp = src[i]
            vis = sp.rect  # 看到的大小（已考虑旋转）
            if orientation == "portrait":
                landscape = False
            elif orientation == "landscape":
                landscape = True
            else:  # 跟随原页面方向
                landscape = vis.width > vis.height
            short, long_ = sorted((base_w * MM, base_h * MM))
            tw, th = (long_, short) if landscape else (short, long_)
            np_ = out.new_page(width=tw, height=th)
            area = pymupdf.Rect(margin, margin, tw - margin, th - margin)
            if area.is_empty:
                raise EditError("页边距太大，页面放不下内容。")
            if fit == "fill":
                np_.show_pdf_page(area, src, i, keep_proportion=False)
            elif fit == "fit":
                np_.show_pdf_page(area, src, i, keep_proportion=True)
            else:
                cx, cy = area.x0 + area.width / 2, area.y0 + area.height / 2
                target = pymupdf.Rect(cx - vis.width / 2, cy - vis.height / 2, cx + vis.width / 2, cy + vis.height / 2)
                np_.show_pdf_page(target, src, i, keep_proportion=True, clip=None)
        _save(out, output_path)
        return {"output_path": output_path, "resized_count": len(chosen), "page_count": len(out),
                "size": size if size != "custom" else f"{base_w:g}×{base_h:g} mm"}
    finally:
        out.close()
        src.close()


# ---------------------------------------------------------------- 加页码

PAGE_NUMBER_FORMATS = {
    "n": "{n}",
    "n_total": "{n} / {total}",
    "dash": "- {n} -",
    "cn": "第 {n} 页",
    "cn_total": "第 {n} 页 共 {total} 页",
    "en": "Page {n}",
    "en_total": "Page {n} of {total}",
}

POSITIONS = ("bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left")


def add_page_numbers(
    input_path: str,
    output_path: str,
    position: str = "bottom-center",
    fmt: str = "n",
    start: int = 1,
    font_size: float = 10,
    margin_mm: float = 10,
    pages: Optional[Sequence[int]] = None,
    color: str = "#000000",
) -> Dict[str, Any]:
    """在选中的页上加页码。编号按选中的页连续计数（跳过封面时第 2 页可以从 1 开始）"""
    if position not in POSITIONS:
        raise EditError("不支持的页码位置。")
    template = PAGE_NUMBER_FORMATS.get(fmt)
    if template is None:
        raise EditError("不支持的页码格式。")
    fs = min(max(float(font_size), 5.0), 48.0)
    margin = min(max(float(margin_mm), 2.0), 60.0) * MM
    rgb = _color(color)

    doc = _open(input_path)
    try:
        chosen = _targets(len(doc), pages)
        total = len(chosen) + int(start) - 1
        for k, i in enumerate(chosen):
            page = doc[i]
            label = template.format(n=int(start) + k, total=total)
            w, h = page.rect.width, page.rect.height
            line_h = fs * 1.6
            vertical, horizontal = position.split("-")
            y0 = h - margin - line_h if vertical == "bottom" else margin
            vis = pymupdf.Rect(margin, y0, w - margin, y0 + line_h)
            align = {"left": pymupdf.TEXT_ALIGN_LEFT, "center": pymupdf.TEXT_ALIGN_CENTER, "right": pymupdf.TEXT_ALIGN_RIGHT}[horizontal]
            _fit_text(page, vis, label, fs, rgb, align)
        _save(doc, output_path, subset=True)
        return {"output_path": output_path, "numbered_count": len(chosen)}
    finally:
        doc.close()


# ---------------------------------------------------------------- 裁剪

def _content_box(page: pymupdf.Page, threshold: int = 245) -> Optional[pymupdf.Rect]:
    """看到的页面上非白色内容的范围（低分辨率渲染后找深色像素）"""
    zoom = 72 / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w)
    ys, xs = np.where(img < threshold)
    if not len(xs):
        return None
    sx, sy = page.rect.width / pix.w, page.rect.height / pix.h
    return pymupdf.Rect(xs.min() * sx, ys.min() * sy, (xs.max() + 1) * sx, (ys.max() + 1) * sy)


def _set_visible_crop(page: pymupdf.Page, vis: pymupdf.Rect) -> None:
    vis = vis & page.rect
    if vis.is_empty or vis.width < 10 or vis.height < 10:
        raise EditError("裁剪范围太小。")
    unrot = (vis * page.derotation_matrix).normalize()
    origin = page.cropbox.tl
    page.set_cropbox(unrot + (origin.x, origin.y, origin.x, origin.y))


def crop_pages(
    input_path: str,
    output_path: str,
    box: Optional[Dict[str, float]] = None,
    pages: Optional[Sequence[int]] = None,
    auto: bool = False,
    padding_mm: float = 5,
    boxes: Optional[Sequence[Dict[str, float]]] = None,
) -> Dict[str, Any]:
    """裁剪页面：
    - boxes：逐页的框（每项带 page，从 0 开始）；
    - box + pages：同一个框用到多页；
    - auto：自动去掉每页四周的白边，留 padding_mm 的边。"""
    doc = _open(input_path)
    try:
        done = 0
        if auto:
            pad = max(0.0, float(padding_mm)) * MM
            for i in _targets(len(doc), pages):
                page = doc[i]
                found = _content_box(page)
                if found is None:
                    continue
                vis = pymupdf.Rect(found.x0 - pad, found.y0 - pad, found.x1 + pad, found.y1 + pad) & page.rect
                if vis.width >= page.rect.width - 1 and vis.height >= page.rect.height - 1:
                    continue
                _set_visible_crop(page, vis)
                done += 1
        elif boxes:
            for b in boxes:
                idx = int(b.get("page", 0))
                if not 0 <= idx < len(doc):
                    raise EditError("裁剪的页码超出范围。")
                page = doc[idx]
                _set_visible_crop(page, _visible_rect(page, b))
                done += 1
        elif box:
            for i in _targets(len(doc), pages):
                page = doc[i]
                _set_visible_crop(page, _visible_rect(page, box))
                done += 1
        else:
            raise EditError("请先在页面上框出要保留的范围。")
        if not done:
            raise EditError("没有可以裁剪的白边。")
        _save(doc, output_path)
        return {"output_path": output_path, "cropped_count": done}
    finally:
        doc.close()


# ---------------------------------------------------------------- 涂黑脱敏

def _line_chars(page: pymupdf.Page) -> Iterable[Tuple[str, List[pymupdf.Rect]]]:
    """逐行给出文字和每个字的位置（未旋转坐标）"""
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            text, rects = [], []
            for span in line.get("spans", []):
                for ch in span.get("chars", []):
                    text.append(ch["c"])
                    rects.append(pymupdf.Rect(ch["bbox"]))
            if text:
                yield "".join(text), rects


def find_sensitive(
    input_path: str,
    terms: Sequence[str] = (),
    patterns: Sequence[str] = (),
    case_sensitive: bool = False,
) -> List[Dict[str, Any]]:
    """找出要涂黑的文字，返回比例坐标（看到的页面），供前端预览和取消"""
    regexes: List[re.Pattern] = []
    flags = 0 if case_sensitive else re.IGNORECASE
    for term in terms:
        term = (term or "").strip()
        if term:
            regexes.append(re.compile(re.escape(term), flags))
    for key in patterns:
        if key not in REDACT_PATTERNS:
            raise EditError("不支持的敏感信息类型。")
        regexes.append(re.compile(REDACT_PATTERNS[key]))
    if not regexes:
        raise EditError("请输入要查找的文字，或勾选一种敏感信息。")

    found: List[Dict[str, Any]] = []
    doc = _open(input_path)
    try:
        for pno, page in enumerate(doc):
            w, h = page.rect.width, page.rect.height
            rot = page.rotation_matrix
            for text, rects in _line_chars(page):
                for rx in regexes:
                    for m in rx.finditer(text):
                        if m.end() <= m.start():
                            continue
                        r = pymupdf.Rect()
                        for cr in rects[m.start():m.end()]:
                            r |= cr
                        vis = (r * rot).normalize()
                        found.append({
                            "page": pno,
                            "x": round(vis.x0 / w, 5), "y": round(vis.y0 / h, 5),
                            "w": round(vis.width / w, 5), "h": round(vis.height / h, 5),
                            "text": m.group(0),
                        })
                        if len(found) >= 2000:
                            return found
        return found
    finally:
        doc.close()


def redact(
    input_path: str,
    output_path: str,
    boxes: Sequence[Dict[str, float]],
    fill: str = "#000000",
    all_pages: bool = False,
) -> Dict[str, Any]:
    """真正删除框内的文字、图片像素和图形，再盖上色块；同时清掉文档属性里的作者等信息"""
    usable = [b for b in boxes if float(b.get("w", 0)) >= MIN_BOX and float(b.get("h", 0)) >= MIN_BOX]
    if not usable:
        raise EditError("请先框选或查找要涂黑的内容。")
    rgb = _color(fill)
    doc = _open(input_path)
    try:
        touched = set()
        for b in usable:
            idxs = range(len(doc)) if all_pages else [int(b.get("page", 0))]
            for idx in idxs:
                if not 0 <= idx < len(doc):
                    raise EditError("涂黑的页码超出范围。")
                page = doc[idx]
                page.add_redact_annot(_page_rect(page, b), fill=rgb, cross_out=False)
                touched.add(idx)
        for idx in sorted(touched):
            doc[idx].apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                text=pymupdf.PDF_REDACT_TEXT_REMOVE,
            )
        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:
            pass
        _save(doc, output_path)
        return {"output_path": output_path, "redacted_count": len(usable), "page_count": len(touched)}
    finally:
        doc.close()


# ---------------------------------------------------------------- 签名 / 编辑

ITEM_TYPES = ("text", "image", "rect", "highlight", "whiteout", "line", "seam")


def _seam_stamp(doc: pymupdf.Document, blob: bytes, it: Dict[str, Any]) -> List[int]:
    """骑缝章：把印章竖着切成 N 条，第 k 条贴在第 k 页（看到的页面）的右边缘（或左边缘），
    所有页叠在一起时右边缘能拼出完整的印章。y 是印章中心在页面高度上的比例。"""
    import cv2  # 已是项目依赖（去水印也用到）

    chosen = _targets(len(doc), it.get("pages") or None)
    if len(chosen) < 2:
        raise EditError("骑缝章至少需要 2 页。")
    img = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise EditError("印章图片无法识别。")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    h_px, w_px = img.shape[:2]
    n = len(chosen)
    size = min(max(float(it.get("size_mm") or 40), 10.0), 120.0) * MM  # 印章宽度
    height = size * h_px / w_px
    strip = size / n
    yc = min(max(float(it.get("y", 0.5)), 0.0), 1.0)
    left_side = it.get("side") == "left"  # 左侧骑缝时切条顺序反过来，叠起来同样能拼出完整印章
    for k, i in enumerate(chosen):
        part = n - 1 - k if left_side else k
        x0 = int(round(part * w_px / n))
        x1 = max(x0 + 1, int(round((part + 1) * w_px / n)))
        ok, buf = cv2.imencode(".png", img[:, x0:x1])
        if not ok:
            raise EditError("印章图片处理失败。")
        page = doc[i]
        w, h = page.rect.width, page.rect.height
        top = min(max(yc * h - height / 2, 0), max(h - height, 0))
        part_x = 0 if left_side else w - strip
        vis = pymupdf.Rect(part_x, top, part_x + strip, top + height)
        rect = (vis * page.derotation_matrix).normalize()
        page.insert_image(rect, stream=buf.tobytes(), keep_proportion=False, rotate=page.rotation, overlay=True)
    return chosen


def _text_spans(page):
    spans = []
    for block in page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                spans.append((line["dir"], span))
    return spans


def _editable_spans(page, spans):
    if page.rotation:
        return {}
    visible_origins = {
        (round(origin[0], 2), round(origin[1], 2), code)
        for run in page.get_texttrace()
        if run["type"] == 0 and run["opacity"] > 0
        for code, _, origin, _ in run["chars"]
    }
    result = {}
    for index, (direction, span) in enumerate(spans):
        chars = [c for c in span["chars"] if not c["c"].isspace()]
        if direction != (1.0, 0.0) or not chars or not all(
            (round(c["origin"][0], 2), round(c["origin"][1], 2), ord(c["c"])) in visible_origins
            for c in chars
        ):
            continue
        result[index] = span
    return result


def editable_images(token, index):
    from server.services.pdf_image_objects import split_page_objects
    try:
        return split_page_objects(str(session_file(token)), index)
    except ValueError as exc:
        raise EditError(str(exc)) from exc


def extract_editable_image(token, index, *, image_id=None, box=None, transparent=False, kind="image", annot_xref=None):
    from server.services.pdf_image_objects import extract_image_png
    try:
        return extract_image_png(
            str(session_file(token)), index, image_id=image_id, box=box,
            transparent=transparent, kind=kind, annot_xref=annot_xref,
        )
    except ValueError as exc:
        raise EditError(str(exc)) from exc


def editable_text(token, index):
    with _open(session_file(token)) as doc:
        if not 0 <= index < len(doc):
            raise EditError("页码超出范围。")
        page = doc[index]
        return [
            {"id": index, "text": "".join(c["c"] for c in span["chars"]),
             "bbox": span["bbox"], "size": span["size"],
             "glyphs": [c["bbox"] for c in span["chars"]]}
            for index, span in _editable_spans(page, _text_spans(page)).items()
        ]


def _replace_text(doc, replacements):
    by_page = {}
    for replacement in replacements:
        index, span_id, text = replacement["page"], replacement["span"], replacement["text"]
        if not 0 <= index < len(doc) or "\n" in text or "\r" in text:
            raise EditError("文字替换仅支持同一行。")
        edits = by_page.setdefault(index, {})
        if span_id in edits:
            raise EditError("同一文字段不能重复替换。")
        edits[span_id] = replacement

    for index, edits in by_page.items():
        page = doc[index]
        spans = _text_spans(page)
        editable = _editable_spans(page, spans)
        if not edits.keys() <= editable.keys():
            raise EditError("该文字段无法编辑，请重新打开文档。")
        other_glyphs = [
            pymupdf.Rect(char["bbox"])
            for span_id, (_, span) in enumerate(spans) if span_id not in edits
            for char in span["chars"] if not char["c"].isspace()
        ]
        inserts = []
        for span_id, replacement in edits.items():
            text = replacement["text"]
            moved = all(replacement.get(k) is not None for k in ("x", "y", "w", "h"))
            span = editable[span_id]
            rect = pymupdf.Rect(span["bbox"])
            original = "".join(char["c"] for char in span["chars"])
            operations = SequenceMatcher(None, original, text, autojunk=False).get_opcodes()
            deletion_only = (not moved) and all(tag in ("equal", "delete") for tag, *_ in operations)
            # A deletion must not destroy and re-create the retained glyphs (or their font).
            removed = {i for tag, start, end, _, _ in operations if tag == "delete"
                       for i in range(start, end)} if deletion_only else set(range(len(original)))
            retained = [pymupdf.Rect(char["bbox"]) for i, char in enumerate(span["chars"])
                        if i not in removed and not char["c"].isspace()]
            for i, char in enumerate(span["chars"]):
                if i not in removed:
                    continue
                glyph = pymupdf.Rect(char["bbox"])
                if glyph.is_empty:
                    continue
                # Intersect the selected glyph without touching neighboring runs.
                center = (glyph.tl + glyph.br) / 2
                mark = pymupdf.Rect(center.x - .05, center.y - .05, center.x + .05, center.y + .05)
                if any(mark.intersects(other) for other in other_glyphs + retained):
                    raise EditError("所选文字与相邻文字重叠，无法安全替换。")
                page.add_redact_annot(mark, fill=False, cross_out=False)
            if deletion_only or not text.strip():
                continue
            flags = span["flags"]
            names = ("helv", "hebo", "heit", "hebi")
            font_name = names[bool(flags & 16) + 2 * bool(flags & 2)]
            font = pymupdf.Font(font_name)
            if any(not font.has_glyph(ord(c)) for c in text):
                font = pymupdf.Font("cjk")
                font_name = CJK_FONT
                if any(not font.has_glyph(ord(c)) for c in text):
                    raise EditError("替换文字包含当前字体不支持的字符。")
            target_rect = _visible_rect(page, replacement) if moved else rect
            width = font.text_length(text, fontsize=span["size"])
            avail_w = max(target_rect.width, rect.width) if moved else rect.width
            size = span["size"] * min(1, avail_w / max(width, 0.1))
            if size < min(4, span["size"]):
                raise EditError("替换文字太长，无法放进原文字区域。")
            color = pymupdf.sRGB_to_pdf(span["color"])
            if moved:
                dx = span["origin"][0] - rect.x0
                dy = span["origin"][1] - rect.y0
                origin = (target_rect.x0 + dx, target_rect.y0 + dy)
            else:
                origin = span["origin"]
            inserts.append((origin, text, font_name, size, color))
        page.apply_redactions(images=0, graphics=0, text=0)
        for origin, text, font, size, color in inserts:
            if font == CJK_FONT:
                _use_font(page)
            page.insert_text(origin, text, fontsize=size, fontname=font, color=color)
    return set(by_page)


def _covering_native_image(native_images: Sequence[Dict[str, Any]], box: Dict[str, float]) -> Optional[str]:
    bx0, by0, bx1, by1 = box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]
    area = max((bx1 - bx0) * (by1 - by0), 1e-9)
    # Pick smallest native image covering >= 90% of the region
    candidates = []
    for img in native_images:
        ix0, iy0, ix1, iy1 = img["x"], img["y"], img["x"] + img["w"], img["y"] + img["h"]
        ow = max(0.0, min(bx1, ix1) - max(bx0, ix0))
        oh = max(0.0, min(by1, iy1) - max(by0, iy0))
        if (ow * oh) / area >= 0.90:
            candidates.append((img["w"] * img["h"], img["id"]))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][1]


def apply_items(
    input_path: str,
    output_path: str,
    items: Sequence[Dict[str, Any]],
    replacements=(),
    *,
    annotations=(),
    delete_annotations=(),
    delete_images=(),
    move_images=(),
    region_edits=(),
    author="",
    removal_only=False,
) -> Dict[str, Any]:
    """把前端放好的内容写进 PDF。每项：type、page（从 0 开始，-1 表示每一页）、x/y/w/h 比例坐标，
    text：text / size / color / align；image：data（data URL）；rect：color / width；
    highlight：color；whiteout：无；line：color / width（从框的左上画到右下）"""
    if not items and not replacements and not annotations and not delete_annotations and not delete_images and not move_images and not region_edits:
        raise EditError("还没有在页面上添加任何内容。")
    doc = _open(input_path)
    try:
        images: Dict[str, bytes] = {}
        removed_pages = set()
        reinsertions: List[Tuple[int, Dict[str, float], bytes]] = []
        vector_redacts: List[Tuple[int, Dict[str, float]]] = []
        vector_draws_remove: List[Tuple[int, Dict[str, float]]] = []
        annot_removes: List[Tuple[int, int]] = []

        if move_images or region_edits or delete_images:
            from server.services.pdf_image_objects import (
                _find_occurrence,
                _inpaint_parent_occurrence,
                delete_vector_regions,
                extract_image_png,
                image_objects,
                rewrite_images,
            )
            try:
                # 1. Extract all images that need to be re-placed at new destinations before modifying doc
                for mv in move_images:
                    if removal_only:
                        continue
                    png = extract_image_png(input_path, mv["page"], image_id=mv["id"], transparent=False)
                    reinsertions.append((mv["page"], mv, png))

                inpaint_groups: Dict[Tuple[int, str], Tuple[List[Dict[str, float]], bool]] = {}
                deleted_set = {(d["page"], d["id"]) for d in delete_images} | {(m["page"], m["id"]) for m in move_images}
                native_cache: Dict[int, List[Dict[str, Any]]] = {}

                for reg in region_edits:
                    pno = int(reg["page"])
                    if not 0 <= pno < len(doc):
                        raise EditError("页码超出范围。")
                    src = reg["src"]
                    parent_id = reg.get("parent_id")
                    action = reg.get("action", "move")
                    transparent = bool(reg.get("remove_white", True))
                    if action in ("vector_move", "vector_delete"):
                        if action == "vector_move" and not removal_only:
                            dst = reg.get("dst")
                            if not dst:
                                raise EditError("缺少移动后的目标位置。")
                            png = extract_image_png(input_path, pno, box=src, kind="vector")
                            reinsertions.append((pno, dst, png))
                        vector_draws_remove.append((pno, src))
                        continue
                    if action in ("annot_move", "annot_delete"):
                        axref = int(reg.get("annot_xref") or 0)
                        if axref <= 0:
                            raise EditError("缺少批注编号。")
                        if action == "annot_move" and not removal_only:
                            dst = reg.get("dst")
                            if not dst:
                                raise EditError("缺少移动后的目标位置。")
                            png = extract_image_png(input_path, pno, kind="annot", annot_xref=axref)
                            reinsertions.append((pno, dst, png))
                        annot_removes.append((pno, axref))
                        continue
                    if action in ("move", "extract_move") and not removal_only:
                        dst = reg.get("dst")
                        if not dst:
                            raise EditError("缺少移动后的目标位置。")
                        png = extract_image_png(input_path, pno, image_id=parent_id, box=src, transparent=transparent)
                        reinsertions.append((pno, dst, png))
                    if parent_id is None:
                        if pno not in native_cache:
                            native_cache[pno] = image_objects(input_path, pno)
                        parent_id = _covering_native_image(native_cache[pno], src)
                    if parent_id and (pno, parent_id) not in deleted_set:
                        preserve = action in ("move", "delete")
                        boxes, prev_preserve = inpaint_groups.setdefault((pno, parent_id), ([], preserve))
                        boxes.append(src)
                        inpaint_groups[(pno, parent_id)] = (boxes, prev_preserve and preserve)
                    elif not parent_id:
                        vector_redacts.append((pno, src))

                inpaint_ops = {}
                for (pno, pid), (boxes, preserve) in inpaint_groups.items():
                    info = _find_occurrence(doc, input_path, pno, pid)
                    inpaint_ops[(pno, pid)] = _inpaint_parent_occurrence(doc, doc[pno], info, pid, boxes, preserve_lines=preserve)

                all_deletions = list(delete_images) + [{"page": m["page"], "id": m["id"]} for m in move_images]
                if all_deletions or inpaint_ops:
                    content, removed_pages = rewrite_images(doc, deletions=all_deletions, inpaint_ops=inpaint_ops)
                    doc.close()
                    doc = pymupdf.open(stream=content, filetype="pdf")
            except ValueError as exc:
                raise EditError(str(exc)) from exc

        if vector_draws_remove:
            by_page_vec: Dict[int, List[Dict[str, float]]] = {}
            for pno, box in vector_draws_remove:
                by_page_vec.setdefault(pno, []).append(box)
            for pno, boxes in by_page_vec.items():
                if delete_vector_regions(doc[pno], boxes):
                    removed_pages.add(pno)

        for pno, axref in annot_removes:
            page = doc[pno]
            annot = page.load_annot(axref)
            if annot is not None:
                page.delete_annot(annot)
                removed_pages.add(pno)

        for pno, box in vector_redacts:
            page = doc[pno]
            page.add_redact_annot(_page_rect(page, box), fill=(1, 1, 1), cross_out=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            removed_pages.add(pno)

        placed = len(replacements) + len(delete_images) + len(move_images) + len(region_edits)
        pages_touched = _replace_text(doc, replacements) | removed_pages

        for pno, dst, png in reinsertions:
            page = doc[pno]
            rect = _page_rect(page, dst)
            if not rect.is_empty:
                page.insert_image(rect, stream=png, keep_proportion=False, rotate=page.rotation, overlay=True)
                pages_touched.add(pno)
        for it in items:
            kind = it.get("type")
            if kind not in ITEM_TYPES:
                raise EditError("不支持的编辑类型。")
            if kind == "seam":
                key = it.get("data") or ""
                if key not in images:
                    images[key] = _decode_image(key)
                stamped = _seam_stamp(doc, images[key], it)
                placed += 1
                pages_touched.update(stamped)
                continue
            idx = int(it.get("page", 0))
            idxs = range(len(doc)) if idx == -1 else [idx]
            for i in idxs:
                if not 0 <= i < len(doc):
                    raise EditError("页码超出范围。")
                page = doc[i]
                rect = _page_rect(page, it)
                if rect.is_empty and kind != "line":
                    continue
                if kind == "text":
                    text = str(it.get("text") or "").strip("\n")
                    if not text.strip():
                        continue
                    align = {"left": 0, "center": 1, "right": 2}.get(it.get("align"), 0)
                    _fit_text(page, _visible_rect(page, it), text, float(it.get("size") or 14), _color(it.get("color")), align)
                elif kind == "image":
                    key = it.get("data") or ""
                    if key not in images:
                        images[key] = _decode_image(key)
                    page.insert_image(rect, stream=images[key], keep_proportion=True, rotate=page.rotation, overlay=True)
                elif kind == "rect":
                    page.draw_rect(rect, color=_color(it.get("color"), (0.85, 0.1, 0.1)), width=float(it.get("width") or 1.5), overlay=True)
                elif kind == "highlight":
                    page.draw_rect(rect, color=None, fill=_color(it.get("color"), (1, 0.92, 0.23)), fill_opacity=0.35, width=0, overlay=True)
                elif kind == "whiteout":
                    page.draw_rect(rect, color=None, fill=(1, 1, 1), width=0, overlay=True)
                elif kind == "line":
                    vis = _visible_rect(page, it)
                    a = vis.tl * page.derotation_matrix
                    b = vis.br * page.derotation_matrix
                    page.draw_line(a, b, color=_color(it.get("color"), (0.85, 0.1, 0.1)), width=float(it.get("width") or 1.5), overlay=True)
                placed += 1
                pages_touched.add(i)
        added, removed, annotated_pages = _apply_annotations(doc, annotations, delete_annotations, author)
        placed += added + removed
        pages_touched.update(annotated_pages)
        if not placed:
            raise EditError("添加的内容都是空的。")
        _save(doc, output_path, subset=bool(replacements) or any(it.get("type") == "text" for it in items))
        return {"output_path": output_path, "item_count": placed, "page_count": len(pages_touched)}
    finally:
        doc.close()


# ---------------------------------------------------------------- 编辑会话（页面预览）

# ---------------------------------------------------------------- 页眉页脚

HF_SLOTS = ("header_left", "header_center", "header_right", "footer_left", "footer_center", "footer_right")


def add_header_footer(
    input_path: str,
    output_path: str,
    texts: Dict[str, str],
    font_size: float = 9,
    margin_mm: float = 10,
    pages: Optional[Sequence[int]] = None,
    start: int = 1,
    color: str = "#333333",
    filename: str = "",
    divider: str = "none",
) -> Dict[str, Any]:
    """页眉页脚：左中右各一段文字，可用 {page} {total} {date} {file} 占位。
    divider：none / header（页眉下画线）/ footer（页脚上画线）/ both"""
    import datetime

    slots = {k: (texts.get(k) or "").strip() for k in HF_SLOTS}
    if not any(slots.values()):
        raise EditError("请至少填写一处页眉或页脚文字。")
    fs = min(max(float(font_size), 5.0), 36.0)
    margin = min(max(float(margin_mm), 2.0), 60.0) * MM
    rgb = _color(color, (0.2, 0.2, 0.2))
    today = datetime.date.today()
    stem = Path(filename or "").stem

    doc = _open(input_path)
    try:
        chosen = _targets(len(doc), pages)
        total = len(chosen) + int(start) - 1
        for k, i in enumerate(chosen):
            page = doc[i]
            w, h = page.rect.width, page.rect.height
            line_h = fs * 1.6
            values = {"page": int(start) + k, "total": total, "date": today.isoformat(),
                      "date_cn": f"{today.year}年{today.month}月{today.day}日", "file": stem}
            for key, raw in slots.items():
                if not raw:
                    continue
                try:
                    label = raw.format(**values)
                except (KeyError, IndexError, ValueError):
                    label = raw  # 写错占位符时原样输出
                where, side = key.split("_")
                y0 = margin if where == "header" else h - margin - line_h
                vis = pymupdf.Rect(margin, y0, w - margin, y0 + line_h)
                align = {"left": 0, "center": 1, "right": 2}[side]
                _fit_text(page, vis, label, fs, rgb, align)
            for where in ("header", "footer"):
                if divider in (where, "both"):
                    y = margin + line_h + 1 if where == "header" else h - margin - line_h - 1
                    a = pymupdf.Point(margin, y) * page.derotation_matrix
                    b = pymupdf.Point(w - margin, y) * page.derotation_matrix
                    page.draw_line(a, b, color=rgb, width=0.6, overlay=True)
        _save(doc, output_path, subset=True)
        return {"output_path": output_path, "page_count": len(chosen)}
    finally:
        doc.close()


# ---------------------------------------------------------------- 批注（PDF 标准注释，可在任何阅读器里查看、修改、删除）

ANNOT_KINDS = ("hl", "ul", "so", "box", "note")
ANNOT_COLORS = {"hl": (1, 0.85, 0.1), "ul": (0.12, 0.35, 0.85), "so": (0.85, 0.1, 0.1), "box": (0.85, 0.1, 0.1), "note": (1, 0.8, 0.1)}
ANNOT_NAMES = {
    pymupdf.PDF_ANNOT_HIGHLIGHT: "hl", pymupdf.PDF_ANNOT_UNDERLINE: "ul", pymupdf.PDF_ANNOT_STRIKE_OUT: "so",
    pymupdf.PDF_ANNOT_SQUIGGLY: "ul", pymupdf.PDF_ANNOT_SQUARE: "box", pymupdf.PDF_ANNOT_CIRCLE: "box",
    pymupdf.PDF_ANNOT_TEXT: "note", pymupdf.PDF_ANNOT_FREE_TEXT: "text", pymupdf.PDF_ANNOT_INK: "ink",
    pymupdf.PDF_ANNOT_STAMP: "stamp", pymupdf.PDF_ANNOT_LINE: "line", pymupdf.PDF_ANNOT_POLYGON: "shape",
    pymupdf.PDF_ANNOT_POLY_LINE: "shape", pymupdf.PDF_ANNOT_CARET: "note", pymupdf.PDF_ANNOT_FILE_ATTACHMENT: "file",
}
SKIP_ANNOTS = {pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_POPUP}


def list_annotations(input_path: str) -> List[Dict[str, Any]]:
    """已有的批注（不含链接、表单控件），坐标是看到的页面上的比例"""
    found: List[Dict[str, Any]] = []
    doc = _open(input_path)
    try:
        for pno, page in enumerate(doc):
            w, h = page.rect.width, page.rect.height
            for a in page.annots():
                if a.type[0] in SKIP_ANNOTS:
                    continue
                vis = (a.rect * page.rotation_matrix).normalize()
                info = a.info
                found.append({
                    "page": pno, "xref": a.xref, "kind": ANNOT_NAMES.get(a.type[0], "other"),
                    "content": (info.get("content") or "")[:500], "author": (info.get("title") or "")[:80],
                    "x": round(vis.x0 / w, 5), "y": round(vis.y0 / h, 5),
                    "w": round(vis.width / w, 5), "h": round(vis.height / h, 5),
                })
        return found
    finally:
        doc.close()


def _words_in(page: pymupdf.Page, area: pymupdf.Rect) -> List[pymupdf.Rect]:
    """框里的文字（按字切分，中文没有空格时也能只标到框住的字）；字的一半以上在框里才算"""
    picked: List[pymupdf.Rect] = []
    for _, rects in _line_chars(page):
        line: Optional[pymupdf.Rect] = None
        for r in rects:
            inter = r & area
            if r.is_empty or inter.is_empty or inter.get_area() < 0.5 * r.get_area():
                if line is not None:
                    picked.append(line)
                    line = None
                continue
            line = r if line is None else line | r
        if line is not None:
            picked.append(line)
    return picked


def annotate(
    input_path: str,
    output_path: str,
    items: Sequence[Dict[str, Any]] = (),
    delete: Sequence[Dict[str, int]] = (),
    author: str = "",
) -> Dict[str, Any]:
    """添加批注：hl 高亮 / ul 下划线 / so 删除线（框住的文字；框里没有文字时标整个框）、box 方框、note 便签；
    每项可带 comment（批注内容）和 color；delete 是要删除的已有批注 [{page, xref}]"""
    if not items and not delete:
        raise EditError("还没有添加或删除任何批注。")
    with _open(input_path) as doc:
        added, removed, _ = _apply_annotations(doc, items, delete, author)
        if not added and not removed:
            raise EditError("添加的批注都是空的。")
        _save(doc, output_path)
        return {"output_path": output_path, "added": added, "removed": removed}


def _apply_annotations(doc, items, delete, author):
    author = (author or "").strip()[:60]
    touched = set()
    removed = 0
    for d in delete:
        idx = int(d.get("page", -1))
        if not 0 <= idx < len(doc):
            raise EditError("批注的页码超出范围。")
        page = doc[idx]
        annot = page.load_annot(int(d.get("xref", 0)))
        if annot is not None:
            page.delete_annot(annot)
            removed += 1
            touched.add(idx)
    added = 0
    for it in items:
        kind = it.get("type")
        if kind not in ANNOT_KINDS:
            raise EditError("不支持的批注类型。")
        idx = int(it.get("page", 0))
        if not 0 <= idx < len(doc):
            raise EditError("批注的页码超出范围。")
        page = doc[idx]
        comment = str(it.get("comment") or "").strip()[:4000]
        color = _color(it.get("color"), ANNOT_COLORS[kind])
        if kind == "note":
            vis = _visible_rect(page, it)
            annot = page.add_text_annot(vis.tl * page.derotation_matrix, comment or " ", icon="Comment")
        else:
            rect = _page_rect(page, it)
            if rect.is_empty:
                continue
            if kind == "box":
                annot = page.add_rect_annot(rect)
                annot.set_border(width=1.5)
            else:
                quads = [rect] if it.get("exact_selection") is True else (_words_in(page, rect) or [rect])
                add = {"hl": page.add_highlight_annot, "ul": page.add_underline_annot, "so": page.add_strikeout_annot}[kind]
                annot = add(quads)
        annot.set_colors(stroke=color)
        if kind == "hl":
            annot.set_opacity(0.6)
        annot.set_info(content=comment, title=author)
        annot.update()
        added += 1
        touched.add(idx)
    return added, removed, touched


def _session_dir(token: str) -> Path:
    if not TOKEN.match(token or ""):
        raise EditError("编辑会话无效，请重新上传文件。")
    return get_temp_dir() / SESSIONS_DIR / token


def session_file(token: str) -> Path:
    folder = _session_dir(token)
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"] if folder.is_dir() else []
    if not files:
        raise EditError("这份文件的编辑会话已过期，请重新上传。")
    return files[0]


def open_session(saved_path: str, filename: str) -> Dict[str, Any]:
    """保存上传的 PDF，返回 token 和每页（看到的）尺寸"""
    doc = _open(saved_path)
    try:
        sizes = [{"w": round(p.rect.width, 2), "h": round(p.rect.height, 2)} for p in doc]
    finally:
        doc.close()
    token = uuid.uuid4().hex
    folder = _session_dir(token)
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|]+', "_", Path(filename or "document.pdf").name) or "document.pdf"
    if not safe.lower().endswith(".pdf"):
        safe += ".pdf"
    shutil.copyfile(saved_path, folder / safe)
    return {"token": token, "filename": safe, "page_count": len(sizes), "pages": sizes}


def _render_doc_page(doc: pymupdf.Document, index: int, width: int) -> bytes:
    if not 0 <= index < len(doc):
        raise EditError("页码超出范围。")
    page = doc[index]
    width = min(max(int(width), 200), 2000)
    zoom = width / max(page.rect.width, 1)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return pix.tobytes("jpeg", jpg_quality=88)


def render_removal_preview(token: str, index: int, width: int, spec: Dict[str, Any]) -> bytes:
    """Editor preview background: the page exactly as saving would leave it after removing the objects
    the user moved or deleted, using the same removal code as apply_items (moved copies are drawn by
    the browser on top). One implementation for preview and save, so they cannot disagree."""
    src = session_file(token)
    on_page = lambda key: [dict(x) for x in (spec.get(key) or ()) if int(x.get("page", -2)) == index]
    removals = {
        "delete_images": on_page("delete_images"),
        "move_images": on_page("move_images"),
        "region_edits": on_page("region_edits"),
        "delete_annotations": on_page("delete_annotations"),
    }
    replacements = [{"page": index, "span": int(r["span"]), "text": ""} for r in on_page("replacements")]
    if not any(removals.values()) and not replacements:
        return render_page(token, index, width)
    out = src.parent / f".preview-{uuid.uuid4().hex}.pdf"
    try:
        apply_items(str(src), str(out), [], replacements, removal_only=True, **removals)
        with _open(out) as doc:
            return _render_doc_page(doc, index, width)
    finally:
        out.unlink(missing_ok=True)


def render_page(token: str, index: int, width: int = 1000) -> bytes:
    path = session_file(token)
    doc = _open(path)
    try:
        if not 0 <= index < len(doc):
            raise EditError("页码超出范围。")
        page = doc[index]
        width = min(max(int(width), 200), 2000)
        zoom = width / max(page.rect.width, 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("jpeg", jpg_quality=88)
    finally:
        doc.close()
