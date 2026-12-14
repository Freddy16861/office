"""Address image paint operations by page-local content path, split foreground objects, and edit images."""
from __future__ import annotations

import io
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import cv2
import numpy as np
import pymupdf
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ContentStream,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)


def _resolve(value):
    return value.get_object() if hasattr(value, "get_object") else value


def _walk_entries(stream, resources, pdf, prefix="", ancestors=()):
    resources = _resolve(resources)
    if len(ancestors) > 32:
        raise ValueError("图片嵌套过深，无法安全编辑。")
    content = ContentStream(stream, pdf)
    objects = _resolve(resources.get("/XObject", {}))
    for index, (args, operator) in enumerate(content.operations):
        path = prefix + str(index)
        if operator == b"INLINE IMAGE":
            yield path, None
        elif operator == b"Do":
            ref = objects[args[0]]
            obj = ref.get_object()
            if obj.get("/Subtype") == "/Image":
                xref = ref.indirect_reference.idnum if getattr(ref, "indirect_reference", None) else None
                yield path, xref
            elif obj.get("/Subtype") == "/Form":
                if id(obj) in ancestors:
                    raise ValueError("图片资源存在循环引用。")
                yield from _walk_entries(obj, obj.get("/Resources", resources), pdf, path + "/", ancestors + (id(obj),))


def _walk(stream, resources, pdf, prefix="", ancestors=()):
    for path, _ in _walk_entries(stream, resources, pdf, prefix, ancestors):
        yield path


def _match_entries(entries: List[Tuple[str, Optional[int]]], images: List[Dict[str, Any]]) -> List[Tuple[str, Dict[str, Any]]]:
    if len(images) == len(entries):
        return list(zip([p for p, _ in entries], images))
    # Fallback: match in stream order by xref when nested clips/patterns alter counts.
    matched: List[Tuple[str, Dict[str, Any]]] = []
    img_idx = 0
    for path, xref in entries:
        while img_idx < len(images):
            cand = images[img_idx]
            img_idx += 1
            cand_xref = cand.get("xref") or None
            if xref is None or cand_xref is None or xref == cand_xref:
                matched.append((path, cand))
                break
    if len(matched) != len(images) or not matched:
        raise ValueError("图片布局无法安全识别，暂不支持编辑此页图片。")
    return matched


def _visible_image_rect(page: pymupdf.Page, image: Dict[str, Any]) -> pymupdf.Rect:
    rect = pymupdf.Rect(image["bbox"]) * page.rotation_matrix
    rect &= page.rect
    return rect


def _norm_box(rect: pymupdf.Rect, page: pymupdf.Page) -> Dict[str, float]:
    return {
        "x": rect.x0 / page.rect.width,
        "y": rect.y0 / page.rect.height,
        "w": rect.width / page.rect.width,
        "h": rect.height / page.rect.height,
    }


def image_objects(path: str, index: int) -> List[Dict[str, Any]]:
    reader = PdfReader(path)
    if not 0 <= index < len(reader.pages):
        raise ValueError("页码超出范围。")
    page = reader.pages[index]
    entries = list(_walk_entries(page.get_contents(), page.get("/Resources", {}), reader))
    with pymupdf.open(path) as doc:
        mupage = doc[index]
        images = mupage.get_image_info(xrefs=True)
        pairs = _match_entries(entries, images)
        result = []
        for key, image in pairs:
            rect = _visible_image_rect(mupage, image)
            if not rect.is_empty and not rect.is_infinite:
                result.append({"id": key, **_norm_box(rect, mupage)})
        return result


# ---------------------------------------------------------------- 图像提取 & 透明化

def _raw_rgba_from_xref(doc: pymupdf.Document, xref: int) -> Tuple[np.ndarray, bool]:
    base = pymupdf.Pixmap(doc, xref)
    smask_xref = 0
    smask = doc.xref_get_key(xref, "SMask")
    if smask[0] == "xref":
        try:
            smask_xref = int(smask[1].split()[0])
        except (ValueError, IndexError):
            smask_xref = 0
    has_alpha = bool(base.alpha or smask_xref > 0)
    if smask_xref > 0:
        if base.colorspace is None or base.colorspace.n != 3 or base.alpha:
            base = pymupdf.Pixmap(pymupdf.csRGB, base)
        mask = pymupdf.Pixmap(doc, smask_xref)
        if mask.n != 1:
            mask = pymupdf.Pixmap(pymupdf.csGRAY, mask)
        pix = pymupdf.Pixmap(base, mask)
    else:
        if base.colorspace is None or base.colorspace.n != 3:
            base = pymupdf.Pixmap(pymupdf.csRGB, base)
        pix = pymupdf.Pixmap(base, 1) if not base.alpha else base
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n).copy()
    if pix.n == 3:
        rgba = np.dstack([arr, np.full((pix.h, pix.w), 255, dtype=np.uint8)])
    else:
        rgba = arr
    return rgba, has_alpha


def _isolated_render_rgba(pdf_bytes: bytes, index: int, keep_path: str, vis_rect: pymupdf.Rect, target_side: int = 1600) -> np.ndarray:
    writer = PdfWriter(clone_from=io.BytesIO(pdf_bytes))
    page = writer.pages[index]
    resources = page.get("/Resources", {})
    content, resources = _rewrite(page.get_contents(), resources, writer, keep_only={keep_path})
    page[NameObject("/Resources")] = resources
    page.replace_contents(content)
    buf = io.BytesIO()
    writer.write(buf)
    with pymupdf.open(stream=buf.getvalue(), filetype="pdf") as iso:
        mp = iso[index]
        scale = min(4.0, max(1.5, target_side / max(vis_rect.width, vis_rect.height, 1.0)))
        pix = mp.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=vis_rect, alpha=True)
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 4).copy()


def _occurrence_rgba(doc: pymupdf.Document, page: pymupdf.Page, image: Dict[str, Any], path: str, max_side: int = 2400) -> np.ndarray:
    vis_rect = _visible_image_rect(page, image)
    xref = int(image.get("xref") or 0)
    if xref > 0:
        try:
            raw_rgba, _ = _raw_rgba_from_xref(doc, xref)
            rh, rw = raw_rgba.shape[:2]
            t = image["transform"]
            unrot_rect = pymupdf.Rect(image["bbox"])
            aligned = (
                page.rotation == 0
                and abs(t[1]) < 1e-3
                and abs(t[2]) < 1e-3
                and t[0] > 0
                and t[3] > 0
                and abs(unrot_rect.x0 - vis_rect.x0) < 0.5
                and abs(unrot_rect.y0 - vis_rect.y0) < 0.5
                and abs(unrot_rect.x1 - vis_rect.x1) < 0.5
                and abs(unrot_rect.y1 - vis_rect.y1) < 0.5
            )
            if aligned:
                if max(rh, rw) > max_side:
                    k = max_side / max(rh, rw)
                    return cv2.resize(raw_rgba, (max(1, int(round(rw * k))), max(1, int(round(rh * k)))), interpolation=cv2.INTER_AREA)
                return raw_rgba
            # General transform / rotation / crop: warp raw pixels into upright vis_rect
            M = pymupdf.Matrix(t) * page.rotation_matrix
            p00 = pymupdf.Point(0, 0) * M
            p10 = pymupdf.Point(1, 0) * M
            p01 = pymupdf.Point(0, 1) * M
            span_u = max(1.0, np.hypot(p10.x - p00.x, p10.y - p00.y))
            span_v = max(1.0, np.hypot(p01.x - p00.x, p01.y - p00.y))
            px_per_pt = max(rw / span_u, rh / span_v, 1.5)
            out_w = max(1, int(round(vis_rect.width * px_per_pt)))
            out_h = max(1, int(round(vis_rect.height * px_per_pt)))
            if max(out_w, out_h) > max_side:
                k = max_side / max(out_w, out_h)
                out_w = max(1, int(round(out_w * k)))
                out_h = max(1, int(round(out_h * k)))
            # Map raw pixel coords (rx, ry) -> output pixel coords (ox, oy)
            # (rx/rw, ry/rh) -> M -> vis -> offset by vis_rect.tl -> scale to (out_w, out_h)
            sx = out_w / max(vis_rect.width, 1e-6)
            sy = out_h / max(vis_rect.height, 1e-6)
            norm_to_raw = pymupdf.Matrix(1.0 / rw, 0, 0, 1.0 / rh, 0, 0)
            vis_to_out = pymupdf.Matrix(1, 0, 0, 1, -vis_rect.x0, -vis_rect.y0) * pymupdf.Matrix(sx, 0, 0, sy, 0, 0)
            A = norm_to_raw * M * vis_to_out
            mat = np.array([[A.a, A.c, A.e], [A.b, A.d, A.f]], dtype=np.float64)
            return cv2.warpAffine(raw_rgba, mat, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255, 0))
        except Exception:
            pass
    return _isolated_render_rgba(doc.tobytes(), page.number, path, vis_rect)


def _remove_light_background(rgba: np.ndarray) -> np.ndarray:
    """Turn white/paper background transparent while keeping dark, blue, and red ink anti-aliased."""
    out = rgba.copy()
    rgb = out[..., :3].astype(np.float32)
    light = np.min(rgb, axis=2)
    sat = np.max(rgb, axis=2) - np.min(rgb, axis=2)
    # Estimate local/global paper brightness from bright pixels
    bright = light[light > 170]
    paper = float(np.percentile(bright, 75)) if bright.size > 32 else 245.0
    hi = max(210.0, min(245.0, paper - 10.0))
    lo = max(155.0, hi - 55.0)
    # Neutral light pixels become transparent; saturated colored ink stays opaque
    neutral_alpha = np.clip((hi - light) / max(hi - lo, 1.0), 0.0, 1.0)
    color_alpha = np.clip((sat - 20.0) / 45.0, 0.0, 1.0)
    keep = np.maximum(neutral_alpha, color_alpha)
    out[..., 3] = np.round(out[..., 3].astype(np.float32) * keep).astype(np.uint8)
    return out


def _encode_png(rgba: np.ndarray) -> bytes:
    bgra = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA)
    ok, buf = cv2.imencode(".png", bgra)
    if not ok:
        raise ValueError("图片编码失败。")
    return buf.tobytes()


# ---------------------------------------------------------------- 签字 / 局部前景拆分

def _line_like(mask: np.ndarray, axis: int) -> bool:
    """A ruled table line is long and uniformly thin; a thick handwritten pen stroke is not.
    axis=0: horizontal candidate (thickness = per-column ink); axis=1: vertical (per-row ink)."""
    thick = mask.sum(axis=axis)
    thick = thick[thick > 0]
    if thick.size == 0:
        return False
    length = thick.size
    return length >= 18.0 * max(1.0, float(np.median(thick)))


def _detect_table_lines(fg_mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray, List[Tuple[int, int, int, int]], List[Tuple[int, int, int, int]]]:
    h, w = fg_mask.shape
    min_hl = max(44, int(round(w * 0.08)))
    min_vl = max(40, int(round(h * 0.08)))
    long_hl = max(90, int(round(w * 0.20)))
    long_vl = max(80, int(round(h * 0.18)))
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(32, int(round(w * 0.07))), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(32, int(round(h * 0.07)))))
    raw_h = cv2.dilate(cv2.erode(fg_mask, hk), hk)
    raw_v = cv2.dilate(cv2.erode(fg_mask, vk), vk)

    cand_h: List[Tuple[int, Tuple[int, int, int, int]]] = []
    n_h, labels_h, stats_h, _ = cv2.connectedComponentsWithStats(raw_h, 8)
    for i in range(1, n_h):
        lx, ly, lw, lh, _ = stats_h[i]
        if lw >= min_hl and lh <= max(14, int(h * 0.03)) and _line_like(labels_h[ly:ly + lh, lx:lx + lw] == i, axis=0):
            cand_h.append((i, (int(lx), int(ly), int(lx + lw), int(ly + lh))))

    cand_v: List[Tuple[int, Tuple[int, int, int, int]]] = []
    n_v, labels_v, stats_v, _ = cv2.connectedComponentsWithStats(raw_v, 8)
    for i in range(1, n_v):
        lx, ly, lw, lh, _ = stats_v[i]
        if lh >= min_vl and lw <= max(14, int(w * 0.03)) and _line_like(labels_v[ly:ly + lh, lx:lx + lw] == i, axis=1):
            cand_v.append((i, (int(lx), int(ly), int(lx + lw), int(ly + lh))))

    # Only keep lines belonging to a real table/divider span, never a small square character ("口", "日")
    grid_mask = np.zeros_like(fg_mask)
    for i, _ in cand_h:
        grid_mask[labels_h == i] = 255
    for i, _ in cand_v:
        grid_mask[labels_v == i] = 255
    n_g, labels_g, stats_g, _ = cv2.connectedComponentsWithStats(cv2.dilate(grid_mask, np.ones((5, 5), np.uint8)), 8)
    valid_grid = set()
    for g in range(1, n_g):
        _, _, gw, gh, _ = stats_g[g]
        if gw >= long_hl or gh >= long_vl:
            valid_grid.add(g)

    horiz = np.zeros_like(fg_mask)
    h_bars: List[Tuple[int, int, int, int]] = []
    for i, box in cand_h:
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        if int(labels_g[cy, cx]) in valid_grid:
            h_bars.append(box)
            horiz[labels_h == i] = 255

    vert = np.zeros_like(fg_mask)
    v_bars: List[Tuple[int, int, int, int]] = []
    for i, box in cand_v:
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        if int(labels_g[cy, cx]) in valid_grid:
            v_bars.append(box)
            vert[labels_v == i] = 255
    return horiz, vert, h_bars, v_bars


def _same_cell(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int], h_bars, v_bars) -> bool:
    acx, acy = (a[0] + a[2]) * 0.5, (a[1] + a[3]) * 0.5
    bcx, bcy = (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5
    x_lo, x_hi = min(acx, bcx), max(acx, bcx)
    y_lo, y_hi = min(acy, bcy), max(acy, bcy)
    for lx0, ly0, lx1, ly1 in h_bars:
        lcy = (ly0 + ly1) * 0.5
        if y_lo < lcy < y_hi and lx0 <= x_lo + 4 and lx1 >= x_hi - 4:
            return False
    for lx0, ly0, lx1, ly1 in v_bars:
        lcx = (lx0 + lx1) * 0.5
        if x_lo < lcx < x_hi and ly0 <= y_lo + 4 and ly1 >= y_hi - 4:
            return False
    return True


def _merge_boxes(boxes: List[List[int]], can_merge) -> List[List[int]]:
    n = len(boxes)
    if n <= 1:
        return boxes
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            ri, rj = find(i), find(j)
            if ri != rj and can_merge(boxes[i], boxes[j]):
                parent[rj] = ri
    groups: Dict[int, List[int]] = {}
    for i, b in enumerate(boxes):
        r = find(i)
        if r not in groups:
            groups[r] = list(b)
        else:
            g = groups[r]
            g[0] = min(g[0], b[0])
            g[1] = min(g[1], b[1])
            g[2] = max(g[2], b[2])
            g[3] = max(g[3], b[3])
    return list(groups.values())


def _split_by_projection(fg: np.ndarray, box: List[int], med_h: float) -> List[List[int]]:
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    sub = fg[y0:y1, x0:x1]
    if sub.size == 0:
        return [box]
    # First split vertically stacked clusters if there is a clean horizontal blank band
    if bh > max(2.0 * med_h, 28):
        row_ink = (sub > 0).sum(axis=1)
        min_gap_y = max(4, int(round(0.25 * med_h)))
        cuts_y = _blank_cuts(row_ink, min_gap_y, thresh=1)
        if cuts_y:
            out = []
            prev = 0
            for c in cuts_y + [bh]:
                part = sub[prev:c, :]
                ys, xs = np.where(part > 0)
                if xs.size:
                    out.extend(_split_by_projection(fg, [x0 + int(xs.min()), y0 + prev + int(ys.min()), x0 + int(xs.max()) + 1, y0 + prev + int(ys.max()) + 1], med_h))
                prev = c
            if out:
                return out
    # Split wide clusters with clear whitespace valleys (e.g. side-by-side signatures)
    if bw > max(2.3 * bh, 2.6 * med_h):
        col_ink = (sub > 0).sum(axis=0)
        min_gap_x = max(6, int(round(0.45 * min(bh, med_h * 1.4))))
        cuts_x = _blank_cuts(col_ink, min_gap_x, thresh=1)
        if cuts_x:
            out = []
            prev = 0
            for c in cuts_x + [bw]:
                part = sub[:, prev:c]
                ys, xs = np.where(part > 0)
                if xs.size:
                    out.append([x0 + prev + int(xs.min()), y0 + int(ys.min()), x0 + prev + int(xs.max()) + 1, y0 + int(ys.max()) + 1])
                prev = c
            if out:
                return out
    return [box]


def _blank_cuts(profile: np.ndarray, min_width: int, thresh: int = 0) -> List[int]:
    blank = profile <= thresh
    cuts: List[int] = []
    n = len(blank)
    i = 0
    while i < n:
        if blank[i]:
            j = i
            while j < n and blank[j]:
                j += 1
            if i > 0 and j < n and (j - i) >= min_width:
                cuts.append((i + j) // 2)
            i = j
        else:
            i += 1
    return cuts


def _detect_foreground_regions(rgba: np.ndarray, *, is_full_page: bool) -> List[Tuple[float, float, float, float]]:
    """Detect independent foreground objects (signatures, stamps, graphics) in upright RGBA.
    Returns normalized [0..1] boxes (x, y, w, h) relative to the RGBA dimensions."""
    oh, ow = rgba.shape[:2]
    if ow < 48 or oh < 48:
        return []
    max_work = 1600
    scale = min(1.0, max_work / max(ow, oh))
    if scale < 1.0:
        ww, wh = max(1, int(round(ow * scale))), max(1, int(round(oh * scale)))
        work = cv2.resize(rgba, (ww, wh), interpolation=cv2.INTER_AREA)
    else:
        ww, wh = ow, oh
        work = rgba

    alpha = work[..., 3]
    has_transparent_bg = float((alpha < 25).mean()) > 0.25
    h_bars: List[Tuple[int, int, int, int]] = []
    v_bars: List[Tuple[int, int, int, int]] = []

    if has_transparent_bg:
        fg = (alpha > 16).astype(np.uint8) * 255
        horiz, vert, h_bars, v_bars = _detect_table_lines(fg)
        if h_bars or v_bars:
            lines = cv2.dilate(horiz, np.ones((3, 1), np.uint8)) | cv2.dilate(vert, np.ones((1, 3), np.uint8))
            fg = fg & ~lines
    else:
        rgb = work[..., :3]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        k = int(min(55, max(25, (min(ww, wh) // 28) | 1)))
        bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        diff = bg.astype(np.int16) - gray.astype(np.int16)
        sat = rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2).astype(np.int16)
        fg_raw = ((diff > 14) | (sat > 22)).astype(np.uint8) * 255
        if float((fg_raw > 0).mean()) > 0.45:
            return []
        horiz, vert, h_bars, v_bars = _detect_table_lines(fg_raw)
        lines = cv2.dilate(horiz, np.ones((3, 1), np.uint8)) | cv2.dilate(vert, np.ones((1, 3), np.uint8))
        fg = fg_raw & ~lines

    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(fg, 8)
    raw_boxes: List[List[int]] = []
    heights: List[int] = []
    for i in range(1, n_cc):
        x, y, bw, bh, area = stats[i]
        if area < 6 and max(bw, bh) < 5:
            continue
        if bw > ww * 0.88 and bh > wh * 0.88:
            continue
        raw_boxes.append([int(x), int(y), int(x + bw), int(y + bh)])
        if bh >= 6 and max(bw, bh) < min(ww, wh) * 0.4:
            heights.append(int(bh))

    if not raw_boxes or len(raw_boxes) > 3500:
        return []

    med_h = float(np.clip(np.median(heights), 12.0, 90.0)) if heights else 24.0

    # Pass 1: merge detached strokes inside one character (never across cell borders or stacked rows)
    def same_char(a: List[int], b: List[int]) -> bool:
        if not _same_cell(tuple(a), tuple(b), h_bars, v_bars):
            return False
        ax0, ay0, ax1, ay1 = a
        bx0, by0, bx1, by1 = b
        aw, ah = ax1 - ax0, ay1 - ay0
        bw_, bh_ = bx1 - bx0, by1 - by0
        dx = max(0, max(ax0, bx0) - min(ax1, bx1))
        dy = max(0, max(ay0, by0) - min(ay1, by1))
        min_h = max(6.0, min(ah, bh_))
        x_ov = min(ax1, bx1) - max(ax0, bx0)
        y_ov = min(ay1, by1) - max(ay0, by0)
        if dx == 0 and dy == 0:
            return True
        # Side-by-side strokes / radicals of same glyph
        if y_ov > 0 and dx <= max(4.0, 0.28 * max(min_h, med_h * 0.65)):
            return True
        # Vertically detached strokes of the same character (e.g., "三", "言")
        if x_ov >= 0.3 * min(aw, bw_) and dy <= max(4.0, 0.35 * med_h):
            merged_h = max(ay1, by1) - min(ay0, by0)
            if merged_h <= 1.65 * med_h:
                return True
        return False

    char_boxes = _merge_boxes(raw_boxes, same_char)

    # Pass 2: merge characters belonging to a single signature / line, keeping separate signatures apart
    def same_cluster(a: List[int], b: List[int]) -> bool:
        if not _same_cell(tuple(a), tuple(b), h_bars, v_bars):
            return False
        ax0, ay0, ax1, ay1 = a
        bx0, by0, bx1, by1 = b
        ah, bh_ = ay1 - ay0, by1 - by0
        dx = max(0, max(ax0, bx0) - min(ax1, bx1))
        dy = max(0, max(ay0, by0) - min(ay1, by1))
        if dx == 0 and dy == 0:
            return True
        y_ov = min(ay1, by1) - max(ay0, by0)
        acy, bcy = (ay0 + ay1) * 0.5, (by0 + by1) * 0.5
        local_h = max(med_h, min(ah, bh_), 0.7 * max(ah, bh_))
        aligned_row = y_ov >= 0.25 * min(ah, bh_) or abs(acy - bcy) <= 0.45 * max(ah, bh_)
        if aligned_row and dx <= 0.52 * local_h:
            return True
        # Overlapping / closely intertwined cursive strokes on same baseline
        if dx <= 0.35 * local_h and dy <= 0.2 * local_h:
            return True
        return False

    clusters = _merge_boxes(char_boxes, same_cluster)

    # Pass 3: split wide or tall multi-signature clusters along clear whitespace valleys
    refined: List[List[int]] = []
    for box in clusters:
        refined.extend(_split_by_projection(fg, box, med_h))

    # Filter tiny specks & page-covering boxes, add tight padding
    pad = max(3, int(round(0.12 * med_h)))
    min_dim = max(10, int(round(0.45 * med_h)))
    final_boxes: List[Tuple[float, float, float, float]] = []
    for x0, y0, x1, y1 in refined:
        bw, bh = x1 - x0, y1 - y0
        if bw < min_dim and bh < min_dim:
            continue
        if bw * bh < 100 and (bw < 14 or bh < 14):
            continue
        if bw > ww * 0.90 and bh > wh * 0.90:
            continue
        px0 = max(0, x0 - pad)
        py0 = max(0, y0 - pad)
        px1 = min(ww, x1 + pad)
        py1 = min(wh, y1 + pad)
        final_boxes.append((px0 / ww, py0 / wh, (px1 - px0) / ww, (py1 - py0) / wh))

    final_boxes.sort(key=lambda b: (round(b[1], 2), b[0]))
    if len(final_boxes) > 80:
        final_boxes = sorted(final_boxes, key=lambda b: b[2] * b[3], reverse=True)[:80]
        final_boxes.sort(key=lambda b: (round(b[1], 2), b[0]))

    if is_full_page:
        return final_boxes if len(final_boxes) >= 1 else []
    return final_boxes if len(final_boxes) >= 2 else []


def _drawing_vis(page: pymupdf.Page, d: Dict[str, Any]) -> pymupdf.Rect:
    """Visible (rotated) bounds of a drawing including its stroke width.
    A straight stroked line has a zero-width/height path rect, which would otherwise be "empty"."""
    r = pymupdf.Rect(d["rect"])
    if d.get("color") is not None:
        hw = max(0.25, float(d.get("width") or 1.0) * 0.5)
        r = r + (-hw, -hw, hw, hw)
    return (r * page.rotation_matrix).normalize() & page.rect


def _detect_vector_drawings(page: pymupdf.Page, native_boxes: Sequence[Dict[str, Any]]):
    """Classify page vector drawings into table borders vs candidate handwritten signature clusters."""
    rot = page.rotation_matrix
    pw, ph = page.rect.width, page.rect.height
    text_rects = []
    for w in page.get_text("words"):
        tr = (pymupdf.Rect(w[:4]) * rot).normalize() & page.rect
        if not tr.is_empty:
            text_rects.append(tr)
    small_native = [
        pymupdf.Rect(b["x"] * pw, b["y"] * ph, (b["x"] + b["w"]) * pw, (b["y"] + b["h"]) * ph)
        for b in native_boxes
        if b["w"] * b["h"] < 0.50
    ]
    annot_rects = [
        ((annot.rect * rot).normalize() & page.rect) + (-2.0, -2.0, 2.0, 2.0)
        for annot in page.annots()
        if annot.type[0] in (pymupdf.PDF_ANNOT_INK, pymupdf.PDF_ANNOT_STAMP)
    ]

    h_bars: List[Tuple[float, float, float, float]] = []
    v_bars: List[Tuple[float, float, float, float]] = []
    sig_drawings: List[Tuple[pymupdf.Rect, Dict[str, Any]]] = []

    for d in page.get_drawings():
        vis = _drawing_vis(page, d)
        if vis.is_empty:
            continue
        items = d.get("items") or ()
        if vis.height <= 4.0 and vis.width >= 30.0:
            h_bars.append((vis.x0, vis.y0, vis.x1, vis.y1))
        elif vis.width <= 4.0 and vis.height >= 30.0:
            v_bars.append((vis.x0, vis.y0, vis.x1, vis.y1))
        elif len(items) == 1 and items[0][0] == "re" and vis.width >= 30.0 and vis.height >= 12.0:
            h_bars.append((vis.x0, vis.y0, vis.x1, vis.y0 + 1.0))
            h_bars.append((vis.x0, vis.y1 - 1.0, vis.x1, vis.y1))
            v_bars.append((vis.x0, vis.y0, vis.x0 + 1.0, vis.y1))
            v_bars.append((vis.x1 - 1.0, vis.y0, vis.x1, vis.y1))
        elif (vis.width > pw * 0.25 or vis.height > ph * 0.16) and len(items) <= 400:
            for it in items:
                op = it[0]
                if op == "l":
                    p0, p1 = it[1] * rot, it[2] * rot
                    lw = float(d.get("width") or 1.0) * 0.5 if d.get("color") is not None else 0.0
                    if abs(p0.y - p1.y) <= 2.5 and abs(p0.x - p1.x) >= 24.0:
                        h_bars.append((min(p0.x, p1.x) - lw, min(p0.y, p1.y) - lw, max(p0.x, p1.x) + lw, max(p0.y, p1.y) + lw))
                    elif abs(p0.x - p1.x) <= 2.5 and abs(p0.y - p1.y) >= 24.0:
                        v_bars.append((min(p0.x, p1.x) - lw, min(p0.y, p1.y) - lw, max(p0.x, p1.x) + lw, max(p0.y, p1.y) + lw))
                elif op == "re":
                    rr = (pymupdf.Rect(it[1]) * rot).normalize() & page.rect
                    if rr.width >= 24.0 and rr.height >= 10.0:
                        h_bars.append((rr.x0, rr.y0, rr.x1, rr.y0 + 1.0))
                        h_bars.append((rr.x0, rr.y1 - 1.0, rr.x1, rr.y1))
                        v_bars.append((rr.x0, rr.y0, rr.x0 + 1.0, rr.y1))
                        v_bars.append((rr.x1 - 1.0, rr.y0, rr.x1, rr.y1))

        if vis.width > pw * 0.25 or vis.height > ph * 0.16:
            continue
        if (vis.height <= 4.0 and vis.width >= 20.0) or (vis.width <= 4.0 and vis.height >= 20.0):
            continue
        if len(items) == 1 and items[0][0] == "re" and (vis.width > 16.0 or vis.height > 16.0):
            continue
        fill = d.get("fill")
        color = d.get("color")
        if color is None and fill is not None and sum(fill) / max(len(fill), 1) > 0.72:
            continue
        if color is not None and fill is None and sum(color) / max(len(color), 1) > 0.90:
            continue
        area = max(vis.width * vis.height, 1e-6)
        if any(((vis & tr).get_area() / area) > 0.55 for tr in text_rects):
            continue
        # Simple frames/borders around an image belong to it; complex handwriting paths drawn over a
        # transparent image (e.g. another signature) remain independent signatures.
        if len(items) <= 8 and any(((vis & nr).get_area() / area) > 0.65 for nr in small_native):
            continue
        if any(((vis & ar).get_area() / area) > 0.65 for ar in annot_rects):
            continue
        sig_drawings.append((vis, d))

    return sig_drawings, h_bars, v_bars


def _vector_clusters(page: pymupdf.Page, native_boxes: Sequence[Dict[str, Any]]) -> List[Dict[str, float]]:
    sig_drawings, h_bars, v_bars = _detect_vector_drawings(page, native_boxes)
    if not sig_drawings or len(sig_drawings) > 2500:
        return []
    pw, ph = page.rect.width, page.rect.height
    raw_boxes = [[vis.x0, vis.y0, vis.x1, vis.y1] for vis, _ in sig_drawings]
    heights = [vis.height for vis, _ in sig_drawings if vis.height >= 3.0 and max(vis.width, vis.height) < min(pw, ph) * 0.25]
    med_h = float(np.clip(np.median(heights), 8.0, 36.0)) if heights else 14.0

    def same_char(a, b):
        if not _same_cell(tuple(a), tuple(b), h_bars, v_bars):
            return False
        ax0, ay0, ax1, ay1 = a
        bx0, by0, bx1, by1 = b
        aw, ah = ax1 - ax0, ay1 - ay0
        bw_, bh_ = bx1 - bx0, by1 - by0
        dx = max(0.0, max(ax0, bx0) - min(ax1, bx1))
        dy = max(0.0, max(ay0, by0) - min(ay1, by1))
        min_h = max(4.0, min(ah, bh_))
        x_ov = min(ax1, bx1) - max(ax0, bx0)
        y_ov = min(ay1, by1) - max(ay0, by0)
        if dx == 0 and dy == 0:
            return True
        if y_ov > 0 and dx <= max(3.0, 0.30 * max(min_h, med_h * 0.65)):
            return True
        if x_ov >= 0.25 * min(aw, bw_) and dy <= max(3.0, 0.38 * med_h):
            if max(ay1, by1) - min(ay0, by0) <= 1.7 * med_h:
                return True
        return False

    char_boxes = _merge_boxes(raw_boxes, same_char)

    def same_cluster(a, b):
        if not _same_cell(tuple(a), tuple(b), h_bars, v_bars):
            return False
        ax0, ay0, ax1, ay1 = a
        bx0, by0, bx1, by1 = b
        ah, bh_ = ay1 - ay0, by1 - by0
        dx = max(0.0, max(ax0, bx0) - min(ax1, bx1))
        dy = max(0.0, max(ay0, by0) - min(ay1, by1))
        if dx == 0 and dy == 0:
            return True
        y_ov = min(ay1, by1) - max(ay0, by0)
        acy, bcy = (ay0 + ay1) * 0.5, (by0 + by1) * 0.5
        local_h = max(med_h, min(ah, bh_), 0.7 * max(ah, bh_))
        aligned = y_ov >= 0.20 * min(ah, bh_) or abs(acy - bcy) <= 0.45 * max(ah, bh_)
        if aligned and dx <= 0.55 * local_h:
            return True
        if dx <= 0.35 * local_h and dy <= 0.20 * local_h:
            return True
        return False

    clusters = _merge_boxes(char_boxes, same_cluster)
    pad = 3.0
    out: List[Dict[str, float]] = []
    for x0, y0, x1, y1 in clusters:
        bw, bh = x1 - x0, y1 - y0
        if (bw < 12.0 and bh < 10.0) or (bw * bh < 90.0 and max(bw, bh) < 16.0):
            continue
        if bw > pw * 0.35 or bh > ph * 0.18:
            continue
        rx0, ry0 = max(0.0, x0 - pad), max(0.0, y0 - pad)
        rx1, ry1 = min(pw, x1 + pad), min(ph, y1 + pad)
        out.append({"x": rx0 / pw, "y": ry0 / ph, "w": (rx1 - rx0) / pw, "h": (ry1 - ry0) / ph})
    out.sort(key=lambda b: (round(b["y"], 2), b["x"]))
    return out[:60]


def _subtract_rect(r: pymupdf.Rect, hole: pymupdf.Rect) -> List[pymupdf.Rect]:
    inter = r & hole
    if inter.is_empty:
        return [r]
    out: List[pymupdf.Rect] = []
    if inter.y0 > r.y0 + 0.4:
        out.append(pymupdf.Rect(r.x0, r.y0, r.x1, inter.y0))
    if inter.y1 < r.y1 - 0.4:
        out.append(pymupdf.Rect(r.x0, inter.y1, r.x1, r.y1))
    if inter.x0 > r.x0 + 0.4:
        out.append(pymupdf.Rect(r.x0, inter.y0, inter.x0, inter.y1))
    if inter.x1 < r.x1 - 0.4:
        out.append(pymupdf.Rect(inter.x1, inter.y0, r.x1, inter.y1))
    return [x for x in out if x.width >= 0.4 and x.height >= 0.4]


def _match_sig_drawings(page: pymupdf.Page, box: Dict[str, float], sig_drawings):
    pw, ph = page.rect.width, page.rect.height
    clip = pymupdf.Rect(box["x"] * pw, box["y"] * ph, (box["x"] + box["w"]) * pw, (box["y"] + box["h"]) * ph)
    expanded = clip + (-1.5, -1.5, 1.5, 1.5)
    matched = []
    for vis, d in sig_drawings:
        center = (vis.tl + vis.br) * 0.5
        if center in expanded:
            matched.append((vis, d))
            continue
        inter = vis & expanded
        if not inter.is_empty and inter.get_area() >= 0.6 * max(vis.get_area(), 1e-6):
            matched.append((vis, d))
    return clip, matched


def _matching_vector_drawings(page: pymupdf.Page, box: Dict[str, float]):
    sig_drawings, h_bars, v_bars = _detect_vector_drawings(page, ())
    clip, matched = _match_sig_drawings(page, box, sig_drawings)
    return clip, matched, h_bars, v_bars


def extract_vector_png(path: str, index: int, box: Dict[str, float]) -> bytes:
    with pymupdf.open(path) as doc:
        if not 0 <= index < len(doc):
            raise ValueError("页码超出范围。")
        page = doc[index]
        clip, matched, _, _ = _matching_vector_drawings(page, box)
        if clip.is_empty:
            raise ValueError("框选区域太小。")
        rot = page.rotation_matrix
        tmp = pymupdf.open()
        tpg = tmp.new_page(width=max(clip.width, 1.0), height=max(clip.height, 1.0))
        off = -clip.tl
        for _, d in matched:
            sh = tpg.new_shape()
            for it in d.get("items") or ():
                op = it[0]
                if op == "l":
                    sh.draw_line(it[1] * rot + off, it[2] * rot + off)
                elif op == "c":
                    sh.draw_bezier(it[1] * rot + off, it[2] * rot + off, it[3] * rot + off, it[4] * rot + off)
                elif op == "re":
                    r = (pymupdf.Rect(it[1]) * rot).normalize() + off
                    sh.draw_rect(r)
                elif op == "qu":
                    q = it[1] * rot
                    sh.draw_quad(pymupdf.Quad(q.ul + off, q.ur + off, q.ll + off, q.lr + off))
            kind = d.get("type") or ""
            color = d.get("color") if ("s" in kind or d.get("color") is not None) else None
            fill = d.get("fill") if ("f" in kind or d.get("fill") is not None) else None
            sh.finish(
                color=color,
                fill=fill,
                width=float(d.get("width") or 1.0),
                closePath=bool(d.get("closePath")),
                even_odd=bool(d.get("even_odd")),
                lineCap=int((d.get("lineCap") or (0,))[0]) if isinstance(d.get("lineCap"), (list, tuple)) else int(d.get("lineCap") or 0),
                lineJoin=int(d.get("lineJoin") or 0),
                stroke_opacity=float(d.get("stroke_opacity") if d.get("stroke_opacity") is not None else 1.0),
                fill_opacity=float(d.get("fill_opacity") if d.get("fill_opacity") is not None else 1.0),
            )
            sh.commit()
        zoom = min(4.0, max(3.0, 1000 / max(clip.width, clip.height, 1.0)))
        pix = tpg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=True)
        return pix.tobytes("png")


def delete_vector_regions(page: pymupdf.Page, boxes: Sequence[Dict[str, float]]) -> bool:
    if not boxes:
        return False
    sig_drawings, h_bars, v_bars = _detect_vector_drawings(page, ())
    if not sig_drawings:
        return False
    rot = page.rotation_matrix
    derot = page.derotation_matrix
    table_rects = [pymupdf.Rect(b) + (-0.6, -0.6, 0.6, 0.6) for b in (h_bars + v_bars)]

    region_matches = []
    matched_ids: Set[int] = set()
    for box in boxes:
        clip, matched = _match_sig_drawings(page, box, sig_drawings)
        if not matched:
            continue
        region_matches.append((clip, matched))
        for _, d in matched:
            matched_ids.add(id(d))
    if not region_matches:
        return False

    other_rects = [vis + (-0.3, -0.3, 0.3, 0.3) for vis, d in sig_drawings if id(d) not in matched_ids]
    # Every other non-signature drawing (cell borders, fills, underlines) is also protected, except
    # backgrounds that fully contain a signature to remove (those cannot be avoided by geometry).
    sig_keys = {tuple(round(c, 3) for c in vis) for vis, _ in sig_drawings}
    matched_vis = [vis for _, matched in region_matches for vis, _ in matched]
    for d in page.get_drawings():
        vis = _drawing_vis(page, d)
        if vis.is_empty or tuple(round(c, 3) for c in vis) in sig_keys:
            continue
        if any(vis.contains(mv) for mv in matched_vis):
            continue
        other_rects.append(vis + (-0.6, -0.6, 0.6, 0.6))
    avoid_rects = table_rects + other_rects

    def dist_to_avoid(pt: pymupdf.Point) -> float:
        best = 9999.0
        for tr in avoid_rects:
            dx = max(tr.x0 - pt.x, 0.0, pt.x - tr.x1)
            dy = max(tr.y0 - pt.y, 0.0, pt.y - tr.y1)
            d_val = float(np.hypot(dx, dy))
            if d_val < best:
                best = d_val
        return best

    redact_rects: List[pymupdf.Rect] = []
    fallback_budget = 64
    for clip, matched in region_matches:
        union_vis = pymupdf.Rect(
            min(v.x0 for v, _ in matched),
            min(v.y0 for v, _ in matched),
            max(v.x1 for v, _ in matched),
            max(v.y1 for v, _ in matched),
        )
        base = union_vis & (clip + (-0.5, -0.5, 0.5, 0.5))
        safe = [base] if not base.is_empty else []
        for hole in avoid_rects:
            if not safe:
                break
            next_safe: List[pymupdf.Rect] = []
            for r in safe:
                if (r & hole).is_empty:
                    next_safe.append(r)
                else:
                    next_safe.extend(_subtract_rect(r, hole))
            safe = next_safe
        redact_rects.extend(safe)

        # Fallback only for matched drawings untouched by safe boxes, sampling segments cleanly (O(1) per drawing).
        uncovered = [(vis, d) for vis, d in matched if not any(not (vis & sr).is_empty for sr in safe)]
        for _, d in uncovered[:fallback_budget]:
            fallback_budget -= 1
            items = d.get("items") or ()
            if not items:
                continue
            step = max(1, len(items) // 24)
            cand_pts: List[pymupdf.Point] = []
            for it in items[::step]:
                op = it[0]
                if op == "l":
                    p0, p1 = it[1] * rot, it[2] * rot
                    cand_pts.extend([(p0 + p1) * 0.5, p0, p1])
                elif op == "c":
                    p0, p1, p2, p3 = it[1] * rot, it[2] * rot, it[3] * rot, it[4] * rot
                    cand_pts.extend([p0 * 0.125 + p1 * 0.375 + p2 * 0.375 + p3 * 0.125, p0, p3])
                elif op == "re":
                    r = (pymupdf.Rect(it[1]) * rot).normalize()
                    cand_pts.append((r.tl + r.br) * 0.5)
                elif op == "qu":
                    q = it[1] * rot
                    cand_pts.append((q.ul + q.ur + q.ll + q.lr) * 0.25)
            if not cand_pts:
                continue
            best_pt = max(cand_pts, key=dist_to_avoid)
            if avoid_rects and dist_to_avoid(best_pt) <= 0.15:
                continue
            redact_rects.append(pymupdf.Rect(best_pt.x - 0.35, best_pt.y - 0.35, best_pt.x + 0.35, best_pt.y + 0.35))

    if not redact_rects:
        return False
    for sr in redact_rects:
        page.add_redact_annot((sr * derot).normalize(), fill=False, cross_out=False)
    page.apply_redactions(images=0, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, text=0)
    return True


def delete_vector_region(page: pymupdf.Page, box: Dict[str, float]) -> None:
    delete_vector_regions(page, [box])


def extract_annot_png(path: str, index: int, annot_xref: int) -> bytes:
    with pymupdf.open(path) as doc:
        if not 0 <= index < len(doc):
            raise ValueError("页码超出范围。")
        raw_bytes = doc.tobytes()
    with pymupdf.open(stream=raw_bytes, filetype="pdf") as tmp:
        tp = tmp[index]
        target = tp.load_annot(annot_xref)
        if target is None:
            raise ValueError("批注签名不存在或已变化，请重新打开编辑。")
        vis = (target.rect * tp.rotation_matrix) & tp.rect
        for a in list(tp.annots()):
            if a.xref != annot_xref:
                tp.delete_annot(a)
        tmp.xref_set_key(tp.xref, "Contents", "null")
        zoom = min(4.0, max(3.0, 1000 / max(vis.width, vis.height, 1.0)))
        pix = tp.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=vis, alpha=True)
        rgba = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 4).copy()
        if float((rgba[..., 3] < 25).mean()) < 0.20:
            rgba = _remove_light_background(rgba)
        return _encode_png(rgba)


def split_page_objects(path: str, index: int) -> Dict[str, Any]:
    """Return native PDF image occurrences, auto-split sub-regions, vector signatures, and ink/stamp annots."""
    reader = PdfReader(path)
    if not 0 <= index < len(reader.pages):
        raise ValueError("页码超出范围。")
    rpage = reader.pages[index]
    entries = list(_walk_entries(rpage.get_contents(), rpage.get("/Resources", {}), reader))
    native: List[Dict[str, Any]] = []
    regions: List[Dict[str, Any]] = []

    with pymupdf.open(path) as doc:
        page = doc[index]
        images = page.get_image_info(xrefs=True)
        pairs = _match_entries(entries, images)
        for key, image in pairs:
            rect = _visible_image_rect(page, image)
            if rect.is_empty or rect.is_infinite:
                continue
            box = _norm_box(rect, page)
            native.append({"id": key, **box})
            area_frac = box["w"] * box["h"]
            if area_frac < 0.018 and box["w"] < 0.25 and box["h"] < 0.11:
                continue
            rgba = _occurrence_rgba(doc, page, image, key, max_side=1800)
            sub_boxes = _detect_foreground_regions(rgba, is_full_page=(area_frac >= 0.50))
            for idx, (sx, sy, sw, sh) in enumerate(sub_boxes):
                regions.append({
                    "id": f"{key}#r{idx}",
                    "kind": "region",
                    "parent_id": key,
                    "x": box["x"] + sx * box["w"],
                    "y": box["y"] + sy * box["h"],
                    "w": sw * box["w"],
                    "h": sh * box["h"],
                })
        for idx, vbox in enumerate(_vector_clusters(page, native)):
            regions.append({
                "id": f"vec:{idx}",
                "kind": "vector",
                "parent_id": None,
                **vbox,
            })
        for annot in page.annots():
            if annot.type[0] in (pymupdf.PDF_ANNOT_INK, pymupdf.PDF_ANNOT_STAMP):
                vis = (annot.rect * page.rotation_matrix) & page.rect
                if not vis.is_empty:
                    regions.append({
                        "id": f"annot:{annot.xref}",
                        "kind": "annot",
                        "annot_xref": annot.xref,
                        "parent_id": None,
                        **_norm_box(vis, page),
                    })
    return {"images": native, "regions": regions}


def _find_occurrence(doc: pymupdf.Document, path_pdf: str, index: int, image_id: str) -> Dict[str, Any]:
    reader = PdfReader(path_pdf)
    if not 0 <= index < len(reader.pages):
        raise ValueError("页码超出范围。")
    rpage = reader.pages[index]
    entries = list(_walk_entries(rpage.get_contents(), rpage.get("/Resources", {}), reader))
    images = doc[index].get_image_info(xrefs=True)
    for key, info in _match_entries(entries, images):
        if key == image_id:
            return info
    raise ValueError("指定的图片不存在或已变化，请重新打开编辑。")


def extract_image_png(
    path: str,
    index: int,
    *,
    image_id: Optional[str] = None,
    box: Optional[Dict[str, float]] = None,
    transparent: bool = False,
    kind: str = "image",
    annot_xref: Optional[int] = None,
) -> bytes:
    if kind == "vector" and box is not None:
        return extract_vector_png(path, index, box)
    if kind == "annot" and annot_xref is not None:
        return extract_annot_png(path, index, annot_xref)
    with pymupdf.open(path) as doc:
        if not 0 <= index < len(doc):
            raise ValueError("页码超出范围。")
        page = doc[index]
        if image_id:
            info = _find_occurrence(doc, path, index, image_id)
            rgba = _occurrence_rgba(doc, page, info, image_id, max_side=2400)
            if box is not None:
                pbox = _norm_box(_visible_image_rect(page, info), page)
                oh, ow = rgba.shape[:2]
                rx0 = int(np.clip(round((box["x"] - pbox["x"]) / max(pbox["w"], 1e-6) * ow), 0, ow - 1))
                ry0 = int(np.clip(round((box["y"] - pbox["y"]) / max(pbox["h"], 1e-6) * oh), 0, oh - 1))
                rx1 = int(np.clip(round((box["x"] + box["w"] - pbox["x"]) / max(pbox["w"], 1e-6) * ow), rx0 + 1, ow))
                ry1 = int(np.clip(round((box["y"] + box["h"] - pbox["y"]) / max(pbox["h"], 1e-6) * oh), ry0 + 1, oh))
                rgba = rgba[ry0:ry1, rx0:rx1].copy()
        elif box is not None:
            pw, ph = page.rect.width, page.rect.height
            clip = pymupdf.Rect(
                max(0.0, box["x"] * pw),
                max(0.0, box["y"] * ph),
                min(pw, (box["x"] + box["w"]) * pw),
                min(ph, (box["y"] + box["h"]) * ph),
            )
            if clip.is_empty:
                raise ValueError("框选区域太小。")
            zoom = min(4.0, max(2.5, 1400 / max(clip.width, clip.height, 1.0)))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=True)
            rgba = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 4).copy()
        else:
            raise ValueError("缺少图片标识或区域坐标。")

        if transparent:
            rgba = _remove_light_background(rgba)
        return _encode_png(rgba)


# ---------------------------------------------------------------- 内容流改写 & 原位修补

def _make_xobject_from_rgb(writer: PdfWriter, rgb: np.ndarray, alpha: Optional[np.ndarray] = None):
    import zlib
    from pypdf.generic import NumberObject

    h, w = rgb.shape[:2]
    is_gray = bool((rgb[..., 0] == rgb[..., 1]).all() and (rgb[..., 1] == rgb[..., 2]).all())
    pixels = np.ascontiguousarray(rgb[..., 0] if is_gray else rgb)
    flate_bytes = zlib.compress(pixels.tobytes(), level=6)

    jpeg_ok, jpeg_arr = cv2.imencode(
        ".jpg",
        pixels if is_gray else pixels[..., ::-1],
        [cv2.IMWRITE_JPEG_QUALITY, 92],
    )
    jpeg_bytes = jpeg_arr.tobytes() if jpeg_ok else flate_bytes

    img_obj = DecodedStreamObject()
    img_obj[NameObject("/Type")] = NameObject("/XObject")
    img_obj[NameObject("/Subtype")] = NameObject("/Image")
    img_obj[NameObject("/Width")] = NumberObject(w)
    img_obj[NameObject("/Height")] = NumberObject(h)
    img_obj[NameObject("/ColorSpace")] = NameObject("/DeviceGray" if is_gray else "/DeviceRGB")
    img_obj[NameObject("/BitsPerComponent")] = NumberObject(8)
    if len(jpeg_bytes) < len(flate_bytes):
        img_obj[NameObject("/Filter")] = NameObject("/DCTDecode")
        img_obj._data = jpeg_bytes
    else:
        img_obj[NameObject("/Filter")] = NameObject("/FlateDecode")
        img_obj._data = flate_bytes
    if alpha is not None:
        smask = DecodedStreamObject()
        smask[NameObject("/Type")] = NameObject("/XObject")
        smask[NameObject("/Subtype")] = NameObject("/Image")
        smask[NameObject("/Width")] = NumberObject(w)
        smask[NameObject("/Height")] = NumberObject(h)
        smask[NameObject("/ColorSpace")] = NameObject("/DeviceGray")
        smask[NameObject("/BitsPerComponent")] = NumberObject(8)
        smask[NameObject("/Filter")] = NameObject("/FlateDecode")
        smask._data = zlib.compress(np.ascontiguousarray(alpha).tobytes(), level=6)
        img_obj[NameObject("/SMask")] = writer._add_object(smask)
    return writer._add_object(img_obj)


def _inpaint_parent_occurrence(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    info: Dict[str, Any],
    path: str,
    boxes: Sequence[Dict[str, float]],
    preserve_lines: bool = True,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Inpaint visible normalized `boxes` inside the native image occurrence `info`."""
    xref = int(info.get("xref") or 0)
    if xref > 0:
        raw_rgba, has_alpha = _raw_rgba_from_xref(doc, xref)
        rh, rw = raw_rgba.shape[:2]
        M = pymupdf.Matrix(info["transform"]) * page.rotation_matrix
        M_inv = ~M
        pw, ph = page.rect.width, page.rect.height
        mask = np.zeros((rh, rw), dtype=np.uint8)
        for box in boxes:
            vx0 = max(0.0, box["x"] * pw)
            vy0 = max(0.0, box["y"] * ph)
            vx1 = min(pw, (box["x"] + box["w"]) * pw)
            vy1 = min(ph, (box["y"] + box["h"]) * ph)
            pts = []
            for vx, vy in ((vx0, vy0), (vx1, vy0), (vx1, vy1), (vx0, vy1)):
                uv = pymupdf.Point(vx, vy) * M_inv
                pts.append([int(round(uv.x * rw)), int(round(uv.y * rh))])
            cv2.fillPoly(mask, [np.array(pts, dtype=np.int32)], 255)
    else:
        raw_rgba = _isolated_render_rgba(doc.tobytes(), page.number, path, _visible_image_rect(page, info))
        has_alpha = True
        rh, rw = raw_rgba.shape[:2]
        pbox = _norm_box(_visible_image_rect(page, info), page)
        mask = np.zeros((rh, rw), dtype=np.uint8)
        for box in boxes:
            rx0 = int(np.clip(round((box["x"] - pbox["x"]) / max(pbox["w"], 1e-6) * rw), 0, rw))
            ry0 = int(np.clip(round((box["y"] - pbox["y"]) / max(pbox["h"], 1e-6) * rh), 0, rh))
            rx1 = int(np.clip(round((box["x"] + box["w"] - pbox["x"]) / max(pbox["w"], 1e-6) * rw), rx0, rw))
            ry1 = int(np.clip(round((box["y"] + box["h"] - pbox["y"]) / max(pbox["h"], 1e-6) * rh), ry0, rh))
            mask[ry0:ry1, rx0:rx1] = 255

    rgb = raw_rgba[..., :3].copy()
    alpha = raw_rgba[..., 3].copy() if has_alpha else None
    transparent_parent = alpha is not None and float((alpha < 25).mean()) > 0.25
    if preserve_lines and (mask > 0).any():
        if transparent_parent:
            fg_raw = (alpha > 16).astype(np.uint8) * 255
        else:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            k = int(min(55, max(25, (min(rw, rh) // 28) | 1)))
            bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
            diff = bg.astype(np.int16) - gray.astype(np.int16)
            sat = rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2).astype(np.int16)
            fg_raw = ((diff > 12) | (sat > 20)).astype(np.uint8) * 255
        horiz, vert, _, _ = _detect_table_lines(fg_raw)
        lines = cv2.dilate(horiz, np.ones((3, 1), np.uint8)) | cv2.dilate(vert, np.ones((1, 3), np.uint8))
        ink = fg_raw & ~lines
        ink_in_box = cv2.dilate(ink & mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))) & mask
        if (ink_in_box > 0).any() and (ink_in_box > 0).sum() < 0.72 * (mask > 0).sum():
            mask = ink_in_box
    if (mask > 0).any():
        if transparent_parent:
            alpha[mask > 0] = 0
        else:
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            inpainted = cv2.inpaint(bgr, mask, 5, cv2.INPAINT_TELEA)
            rgb = cv2.cvtColor(inpainted, cv2.COLOR_BGR2RGB)
            if alpha is not None:
                ring = cv2.dilate(mask, np.ones((7, 7), np.uint8)) & ~mask
                if (ring > 0).any() and float((alpha[ring > 0] < 128).mean()) > 0.45:
                    alpha[mask > 0] = 0
    return rgb, alpha


def _rewrite(stream, resources, writer, targets=(), keep_only=None, replacements=None, prefix=""):
    targets = set(targets)
    replacements = replacements or {}
    content = ContentStream(stream, writer)
    resources = DictionaryObject(dict(_resolve(resources)))
    objects = DictionaryObject(dict(_resolve(resources.get("/XObject", {}))))
    resources[NameObject("/XObject")] = objects
    operations = []
    for index, (args, operator) in enumerate(content.operations):
        path = prefix + str(index)
        if keep_only is not None:
            if operator == b"INLINE IMAGE" and path not in keep_only:
                continue
            if operator in (b"Tj", b"TJ", b"'", b'"', b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"sh"):
                continue
            if operator == b"Do":
                obj = objects[args[0]].get_object()
                if obj.get("/Subtype") == "/Image" and path not in keep_only:
                    continue
                if obj.get("/Subtype") == "/Form":
                    if not any(key == path or key.startswith(path + "/") for key in keep_only):
                        continue
                    form = obj
                    child, child_resources = _rewrite(form, form.get("/Resources", resources), writer, keep_only=keep_only, prefix=path + "/")
                    clone = DecodedStreamObject()
                    clone.update({k: v for k, v in form.items() if k not in ("/Length", "/Filter", "/DecodeParms", "/Resources")})
                    clone.set_data(child.get_data())
                    clone[NameObject("/Resources")] = child_resources
                    name = NameObject("/FrIso" + str(index))
                    while name in objects:
                        name = NameObject(str(name) + "X")
                    objects[name] = writer._add_object(clone)
                    args = [name]
            operations.append((args, operator))
            continue

        if path in targets:
            continue
        if path in replacements:
            name = NameObject("/FrInpaint" + str(index))
            while name in objects:
                name = NameObject(str(name) + "X")
            objects[name] = replacements[path]
            operations.append(([name], b"Do"))
            continue
        need_child = (
            operator == b"Do"
            and (
                any(key.startswith(path + "/") for key in targets)
                or any(key.startswith(path + "/") for key in replacements)
            )
        )
        if need_child:
            form = objects[args[0]].get_object()
            child, child_resources = _rewrite(
                form,
                form.get("/Resources", resources),
                writer,
                targets=targets,
                replacements=replacements,
                prefix=path + "/",
            )
            clone = DecodedStreamObject()
            clone.update({k: v for k, v in form.items() if k not in ("/Length", "/Filter", "/DecodeParms", "/Resources")})
            clone.set_data(child.get_data())
            clone[NameObject("/Resources")] = child_resources
            name = NameObject("/FrImageEdit" + str(index))
            while name in objects:
                name = NameObject(str(name) + "X")
            objects[name] = writer._add_object(clone)
            args = [name]
        operations.append((args, operator))
    content.operations = operations
    return content, resources


def delete_images(doc: pymupdf.Document, deletions: Sequence[Dict[str, Any]]) -> Tuple[bytes, Set[int]]:
    return rewrite_images(doc, deletions=deletions)


def rewrite_images(
    doc: pymupdf.Document,
    *,
    deletions: Sequence[Dict[str, Any]] = (),
    inpaint_ops: Dict[Tuple[int, str], Tuple[np.ndarray, Optional[np.ndarray]]] = None,
) -> Tuple[bytes, Set[int]]:
    inpaint_ops = inpaint_ops or {}
    writer = PdfWriter(clone_from=io.BytesIO(doc.tobytes()))
    del_groups: Dict[int, Set[str]] = {}
    for item in deletions:
        page_index, key = item["page"], item["id"]
        if not 0 <= page_index < len(writer.pages):
            raise ValueError("页码超出范围。")
        keys = del_groups.setdefault(page_index, set())
        if key in keys:
            raise ValueError("同一图片不能重复删除。")
        keys.add(key)

    rep_groups: Dict[int, Dict[str, Any]] = {}
    for (page_index, key), (rgb, alpha) in inpaint_ops.items():
        if not 0 <= page_index < len(writer.pages):
            raise ValueError("页码超出范围。")
        if key in del_groups.get(page_index, ()):
            continue
        rep_groups.setdefault(page_index, {})[key] = _make_xobject_from_rgb(writer, rgb, alpha)

    touched = set(del_groups) | set(rep_groups)
    for index in sorted(touched):
        page = writer.pages[index]
        resources = page.get("/Resources", {})
        available = set(_walk(page.get_contents(), resources, writer))
        keys = del_groups.get(index, set())
        reps = rep_groups.get(index, {})
        if not (keys <= available) or not (set(reps) <= available):
            raise ValueError("图片已变化，请重新打开编辑。")
        content, resources = _rewrite(page.get_contents(), resources, writer, targets=keys, replacements=reps)
        page[NameObject("/Resources")] = resources
        page.replace_contents(content)

    output = io.BytesIO()
    writer.write(output)
    cleaned = pymupdf.open(stream=output.getvalue(), filetype="pdf")
    try:
        return cleaned.tobytes(garbage=3, deflate=True), touched
    finally:
        cleaned.close()
