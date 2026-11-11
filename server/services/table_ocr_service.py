"""
扫描件 / 图片表格转 Excel
1. 有框线的表格：用形态学找出横线、竖线，得到网格；按两条线之间有没有线段判断合并单元格。
2. 没框线的表格：按文字行的位置聚成行，再按各行文字在横向上的空隙切出列。
文字来源：PDF 有文字层就直接用（准确），扫描页和图片用本机 OCR（自动摆正方向）。
每页一个工作表，同一页的多个表格上下排开、中间空一行。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import pymupdf

RENDER_DPI = 200
Rect = Tuple[float, float, float, float]


class TableError(Exception):
    """用户能看懂的失败"""


# ---------------------------------------------------------------- 文字块

def _words_from_pdf(page: pymupdf.Page, zoom: float) -> List[Dict]:
    """PDF 文字层 → 与渲染图同坐标系的文字块（按 PyMuPDF 的「词」，中文通常是一整段）"""
    out = []
    mat = page.rotation_matrix * pymupdf.Matrix(zoom, zoom)
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        if not text.strip():
            continue
        r = (pymupdf.Rect(x0, y0, x1, y1) * mat).normalize()
        out.append({"text": text, "rect": (r.x0, r.y0, r.x1, r.y1)})
    return out


def _words_from_ocr(img: np.ndarray) -> Tuple[np.ndarray, List[Dict]]:
    from server.services.ocr_service import OCRService
    _, img, lines = OCRService._ocr_oriented(img)
    return img, [{"text": l["text"], "rect": tuple(l["rect"])} for l in lines]


# ---------------------------------------------------------------- 框线

def _line_masks(img: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    bw = cv2.adaptiveThreshold(~gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -8)
    h, w = bw.shape
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 40), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 50)))
    horiz = cv2.dilate(cv2.erode(bw, hk), hk)
    vert = cv2.dilate(cv2.erode(bw, vk), vk)
    # 补上细小断口
    horiz = cv2.dilate(horiz, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3)))
    vert = cv2.dilate(vert, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 5)))
    return horiz, vert


def _cluster(vals: Sequence[float], tol: float) -> List[float]:
    vals = sorted(vals)
    groups: List[List[float]] = []
    for v in vals:
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [sum(g) / len(g) for g in groups]


def _positions(mask: np.ndarray, axis: int, min_len: int) -> List[float]:
    """mask 里的线条位置：axis=0 找横线的 y，axis=1 找竖线的 x"""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    pos = []
    for i in range(1, n):
        x, y, w, h, _ = stats[i]
        if axis == 0 and w >= min_len:
            pos.append(y + h / 2)
        elif axis == 1 and h >= min_len:
            pos.append(x + w / 2)
    return pos


def _table_regions(horiz: np.ndarray, vert: np.ndarray) -> List[Tuple[int, int, int, int]]:
    grid = cv2.bitwise_or(horiz, vert)
    n, _, stats, _ = cv2.connectedComponentsWithStats(grid, 8)
    h, w = grid.shape
    regions = []
    for i in range(1, n):
        x, y, rw, rh, _ = stats[i]
        if rw > w * 0.15 and rh > h * 0.03:
            regions.append((x, y, x + rw, y + rh))
    return sorted(regions, key=lambda r: (r[1], r[0]))


def _covered(mask: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
    seg = mask[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
    if seg.size == 0:
        return 0.0
    # 沿线条方向看，有多少比例有黑线
    if seg.shape[1] >= seg.shape[0]:
        return float((seg.max(axis=0) > 0).mean())
    return float((seg.max(axis=1) > 0).mean())


def _grid_table(region, horiz, vert, words) -> Optional[Dict]:
    x0, y0, x1, y1 = region
    rw, rh = x1 - x0, y1 - y0
    sub_h = horiz[y0:y1 + 1, x0:x1 + 1]
    sub_v = vert[y0:y1 + 1, x0:x1 + 1]
    ys = [y0 + p for p in _cluster(_positions(sub_h, 0, int(rw * 0.08)), 6)]
    xs = [x0 + p for p in _cluster(_positions(sub_v, 1, int(rh * 0.06)), 6)]
    # 外框缺线时用区域边界补上
    if not ys or ys[0] - y0 > 8:
        ys.insert(0, y0)
    if y1 - ys[-1] > 8:
        ys.append(y1)
    if not xs or xs[0] - x0 > 8:
        xs.insert(0, x0)
    if x1 - xs[-1] > 8:
        xs.append(x1)
    nr, nc = len(ys) - 1, len(xs) - 1
    if nr < 1 or nc < 1 or nr * nc < 2:
        return None

    # 合并单元格：相邻格子之间没有分隔线就连起来（并查集）
    parent = list(range(nr * nc))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        parent[find(a)] = find(b)

    pad = 3
    for r in range(nr):
        for c in range(nc):
            ya, yb = int(ys[r]) + pad, int(ys[r + 1]) - pad
            xa, xb = int(xs[c]) + pad, int(xs[c + 1]) - pad
            if c + 1 < nc:
                xl = int(xs[c + 1])
                if _covered(vert, xl - 3, ya, xl + 4, yb) < 0.5:
                    union(r * nc + c, r * nc + c + 1)
            if r + 1 < nr:
                yl = int(ys[r + 1])
                if _covered(horiz, xa, yl - 3, xb, yl + 4) < 0.5:
                    union(r * nc + c, (r + 1) * nc + c)

    cells: Dict[int, Dict] = {}
    for r in range(nr):
        for c in range(nc):
            root = find(r * nc + c)
            cell = cells.setdefault(root, {"r0": r, "c0": c, "r1": r, "c1": c, "n": 0, "words": []})
            cell["r0"], cell["c0"] = min(cell["r0"], r), min(cell["c0"], c)
            cell["r1"], cell["c1"] = max(cell["r1"], r), max(cell["c1"], c)
            cell["n"] += 1

    def locate(v, edges):
        for i in range(len(edges) - 1):
            if edges[i] <= v < edges[i + 1]:
                return i
        return None

    used = []
    for wd in words:
        wx0, wy0, wx1, wy1 = wd["rect"]
        cx, cy = (wx0 + wx1) / 2, (wy0 + wy1) / 2
        r, c = locate(cy, ys), locate(cx, xs)
        if r is None or c is None:
            continue
        cells[find(r * nc + c)]["words"].append(wd)
        used.append(wd)

    rows = [["" for _ in range(nc)] for _ in range(nr)]
    merges = []
    for cell in cells.values():
        rows[cell["r0"]][cell["c0"]] = _join_words(cell["words"])
        span = (cell["r1"] - cell["r0"] + 1) * (cell["c1"] - cell["c0"] + 1)
        if span > 1 and span == cell["n"]:
            merges.append((cell["r0"], cell["c0"], cell["r1"], cell["c1"]))
    widths = [xs[i + 1] - xs[i] for i in range(nc)]
    return {"rows": rows, "merges": merges, "widths": widths, "used": used, "top": y0, "grid": True}


def _join_words(words: List[Dict]) -> str:
    """同一格里的文字：按行排好再拼接，同一行内按 x 排"""
    if not words:
        return ""
    words = sorted(words, key=lambda w: ((w["rect"][1] + w["rect"][3]) / 2, w["rect"][0]))
    lines: List[List[Dict]] = []
    for w in words:
        cy = (w["rect"][1] + w["rect"][3]) / 2
        h = w["rect"][3] - w["rect"][1]
        if lines:
            last = lines[-1][-1]
            lcy = (last["rect"][1] + last["rect"][3]) / 2
            if abs(cy - lcy) < max(h, 4) * 0.6:
                lines[-1].append(w)
                continue
        lines.append([w])
    out = []
    for ln in lines:
        ln.sort(key=lambda w: w["rect"][0])
        s = ""
        for i, w in enumerate(ln):
            if i and _needs_space(s, w["text"]):
                s += " "
            s += w["text"]
        out.append(s)
    return "\n".join(out)


def _needs_space(a: str, b: str) -> bool:
    return bool(a) and bool(b) and a[-1].isascii() and a[-1].isalnum() and b[0].isascii() and b[0].isalnum()


# ---------------------------------------------------------------- 无框线表格

def _loose_table(words: List[Dict]) -> Optional[Dict]:
    if len(words) < 4:
        return None
    hs = sorted(w["rect"][3] - w["rect"][1] for w in words)
    med_h = hs[len(hs) // 2] or 10
    # 聚行
    rows: List[List[Dict]] = []
    for w in sorted(words, key=lambda w: (w["rect"][1] + w["rect"][3]) / 2):
        cy = (w["rect"][1] + w["rect"][3]) / 2
        if rows:
            rcy = sum((x["rect"][1] + x["rect"][3]) / 2 for x in rows[-1]) / len(rows[-1])
            if abs(cy - rcy) < med_h * 0.6:
                rows[-1].append(w)
                continue
        rows.append([w])
    # 切列：所有文字块横向投影的空隙
    xs0 = min(w["rect"][0] for w in words)
    xs1 = max(w["rect"][2] for w in words)
    width = int(xs1 - xs0) + 2
    occ = np.zeros(width, np.int32)
    for w in words:
        occ[int(w["rect"][0] - xs0):int(w["rect"][2] - xs0) + 1] += 1
    min_gap = max(int(med_h * 0.8), 6)
    cuts = []
    run = 0
    for i, v in enumerate(occ):
        if v == 0:
            run += 1
        else:
            if run >= min_gap:
                cuts.append(xs0 + i - run / 2)
            run = 0
    edges = [xs0 - 1] + cuts + [xs1 + 1]
    nc = len(edges) - 1
    table = []
    for row in rows:
        cells = [[] for _ in range(nc)]
        for w in row:
            cx = (w["rect"][0] + w["rect"][2]) / 2
            for c in range(nc):
                if edges[c] <= cx < edges[c + 1]:
                    cells[c].append(w)
                    break
        table.append([_join_words(c) for c in cells])
    widths = [edges[i + 1] - edges[i] for i in range(nc)]
    return {"rows": table, "merges": [], "widths": widths, "used": words, "top": 0, "grid": False}


# ---------------------------------------------------------------- 主流程

def tables_from_image(img: np.ndarray, words: Optional[List[Dict]] = None) -> List[Dict]:
    if words is None:
        img, words = _words_from_ocr(img)
    horiz, vert = _line_masks(img)
    tables = []
    for region in _table_regions(horiz, vert):
        inside = [w for w in words if region[0] - 4 <= (w["rect"][0] + w["rect"][2]) / 2 <= region[2] + 4
                  and region[1] - 4 <= (w["rect"][1] + w["rect"][3]) / 2 <= region[3] + 4]
        t = _grid_table(region, horiz, vert, inside)
        if t:
            tables.append(t)
    if not tables:
        t = _loose_table(words)
        if t:
            tables.append(t)
    return tables


class TableOCRService:
    @staticmethod
    def to_xlsx(input_path: str, name: str, output_path: str, pages: Optional[List[int]] = None) -> Dict:
        ext = Path(name).suffix.lower()
        sheets: List[Tuple[str, List[Dict]]] = []
        ocr_pages = 0
        if ext == ".pdf":
            doc = pymupdf.open(input_path)
            if doc.needs_pass:
                doc.close()
                raise TableError("PDF 有打开密码，请先移除密码")
            from server.services.ocr_service import OCRService
            try:
                idxs = [p - 1 for p in (pages or range(1, len(doc) + 1)) if 1 <= p <= len(doc)]
                if not idxs:
                    raise TableError("页码超出范围")
                if len(idxs) > 50:
                    raise TableError("一次最多处理 50 页，请填写页码范围")
                for i in idxs:
                    page = doc[i]
                    img = OCRService.render_page(page, RENDER_DPI)
                    zoom = img.shape[1] / page.rect.width
                    if OCRService.page_needs_ocr(page):
                        img, words = _words_from_ocr(img)
                        ocr_pages += 1
                    else:
                        words = _words_from_pdf(page, zoom)
                    sheets.append((f"第{i + 1}页", tables_from_image(img, words)))
            finally:
                doc.close()
        else:
            data = np.fromfile(input_path, dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if img is None:
                raise TableError("图片读不出来，文件可能已损坏")
            sheets.append(("表格", tables_from_image(img)))
            ocr_pages = 1

        table_count = sum(len(ts) for _, ts in sheets)
        if table_count == 0:
            raise TableError("没有找到表格或文字")
        _write_xlsx(sheets, output_path)
        return {"table_count": table_count, "sheet_count": len(sheets), "ocr_pages": ocr_pages}


def _write_xlsx(sheets: List[Tuple[str, List[Dict]]], output_path: str):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="808080")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for title, tables in sheets:
        ws = wb.create_sheet(title[:31])
        row0 = 1
        col_px: Dict[int, float] = {}
        for t in tables:
            for r, row in enumerate(t["rows"]):
                for c, val in enumerate(row):
                    cell = ws.cell(row=row0 + r, column=c + 1, value=_cell_value(val))
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
                    if t.get("grid"):
                        cell.border = border
            for r0, c0, r1, c1 in t["merges"]:
                ws.merge_cells(start_row=row0 + r0, start_column=c0 + 1, end_row=row0 + r1, end_column=c1 + 1)
            for c, wpx in enumerate(t["widths"]):
                col_px[c] = max(col_px.get(c, 0), wpx)
            row0 += len(t["rows"]) + 1
        total = sum(col_px.values()) or 1
        for c, wpx in col_px.items():
            # 按原表各列的比例分配，整表约 120 个字符宽
            ws.column_dimensions[get_column_letter(c + 1)].width = max(6, min(60, 120 * wpx / total))
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)


def _cell_value(text: str):
    """纯数字写成数字（保留前导 0 和长编号为文字）"""
    s = (text or "").strip()
    if not s:
        return None
    plain = s.replace(",", "")
    if len(plain) <= 15 and not (plain.startswith("0") and len(plain) > 1 and not plain.startswith("0.")):
        try:
            if plain.lstrip("-").replace(".", "", 1).isdigit():
                return float(plain) if "." in plain else int(plain)
        except ValueError:
            pass
    return s
