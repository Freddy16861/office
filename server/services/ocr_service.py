"""
OCR Service
底座：RapidOCR (ONNXRuntime, PP-OCRv5) 离线识别。
- 高清渲染 + 去红章预处理：用红色通道识别，盖在文字上的红章不再挡字
- 按版面还原行、段落与对齐，导出 Word 时保留标题居中、落款右对齐
- 生成「可搜索 PDF」：原图不变，叠加一层看不见但可选择、可搜索的文字
"""

import os
import threading
from typing import Dict, Any, List, Union, Optional

import numpy as np
import cv2
import pymupdf

OCR_DPI = 300
MAX_SIDE = 4200  # 渲染图最长边，过大只会变慢


def _load_engine():
    """优先 PP-OCRv5（中文识别明显更准），旧环境退回 rapidocr_onnxruntime"""
    try:
        from rapidocr import RapidOCR, OCRVersion, ModelType
        params = {
            "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
            "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
            # 不用逐行方向分类：倒置的文字会认成低置信度，方便整页判断方向后统一转正
            "Global.use_cls": False,
            "Global.log_level": "warning",
        }
        try:
            engine = RapidOCR(params=params)
        except Exception:
            params.pop("Global.log_level")
            engine = RapidOCR(params=params)

        def run(img):
            res = engine(img)
            if res is None or res.boxes is None:
                return []
            return [(b.tolist(), t, float(s)) for b, t, s in zip(res.boxes, res.txts, res.scores)]
        return run, "PP-OCRv5"
    except ImportError:
        from rapidocr_onnxruntime import RapidOCR
        engine = RapidOCR()

        def run(img):
            result, _ = engine(img)
            return [(r[0], r[1], float(r[2])) for r in (result or [])]
        return run, "PP-OCRv4"


def _red_mask(img: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (0, 50, 70), (12, 255, 255)) | cv2.inRange(hsv, (160, 50, 70), (180, 255, 255))


def _box_rect(box) -> List[float]:
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    return [min(xs), min(ys), max(xs), max(ys)]


def _overlap(a, b) -> float:
    """a 与 b 相交面积占 a 的比例"""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = max((a[2] - a[0]) * (a[3] - a[1]), 1)
    return w * h / area


def build_layout(lines: List[Dict[str, Any]], width: int, height: int) -> List[Dict[str, Any]]:
    """把识别出的文字块按版面归并成行和段落，并推断对齐方式和字号（像素）"""
    if not lines:
        return []
    items = sorted(lines, key=lambda l: (l["rect"][1] + l["rect"][3]) / 2)
    # 1) 同一水平线上的块合成一行
    rows: List[List[Dict[str, Any]]] = []
    for it in items:
        cy = (it["rect"][1] + it["rect"][3]) / 2
        h = it["rect"][3] - it["rect"][1]
        if rows:
            last = rows[-1]
            ly0 = min(x["rect"][1] for x in last)
            ly1 = max(x["rect"][3] for x in last)
            lh = ly1 - ly0
            if abs(cy - (ly0 + ly1) / 2) < min(h, lh) * 0.5:
                last.append(it)
                continue
        rows.append([it])

    row_objs = []
    for r in rows:
        r.sort(key=lambda x: x["rect"][0])
        text = r[0]["text"]
        for prev, cur in zip(r, r[1:]):
            gap = cur["rect"][0] - prev["rect"][2]
            ch = cur["rect"][3] - cur["rect"][1]
            # 间距较大时保留空格（表格列、签名栏）
            text += ("    " if gap > ch * 2 else (" " if gap > ch * 0.6 else "")) + cur["text"]
        x0 = min(x["rect"][0] for x in r)
        x1 = max(x["rect"][2] for x in r)
        y0 = min(x["rect"][1] for x in r)
        y1 = max(x["rect"][3] for x in r)
        row_objs.append({"text": text, "x0": x0, "x1": x1, "y0": y0, "y1": y1, "h": y1 - y0})

    # 2) 正文左右边界：用多数行的位置估计
    lefts = sorted(r["x0"] for r in row_objs)
    rights = sorted(r["x1"] for r in row_objs)
    left = lefts[len(lefts) // 5] if len(lefts) >= 5 else lefts[0]
    right = rights[-(len(rights) // 5) - 1] if len(rights) >= 5 else rights[-1]
    body_w = max(right - left, 1)
    heights = sorted(r["h"] for r in row_objs)
    body_h = heights[len(heights) // 2]

    for r in row_objs:
        center = (r["x0"] + r["x1"]) / 2
        width_ratio = (r["x1"] - r["x0"]) / body_w
        if (width_ratio < 0.75 and abs(center - (left + right) / 2) < body_w * 0.08
                and r["x0"] - left > body_h * 3):
            r["align"] = "center"
        elif width_ratio < 0.7 and r["x0"] > left + body_w * 0.35 and r["x1"] > right - body_w * 0.12:
            r["align"] = "right"
        else:
            r["align"] = "left"
        r["indent"] = r["align"] == "left" and r["x0"] - left > body_h * 1.2

    # 3) 连续的正文行合成段落：上一行写满到右边界、本行不缩进、行距正常
    paras: List[Dict[str, Any]] = []
    for r in row_objs:
        if paras:
            p = paras[-1]
            prev = p["_last"]
            gap = r["y0"] - prev["y1"]
            if (p["align"] == "left" and r["align"] == "left" and not r["indent"]
                    and prev["x1"] > right - body_h * 1.5 and gap < body_h * 1.2
                    and abs(r["h"] - prev["h"]) < body_h * 0.4):
                p["text"] += r["text"]
                p["_last"] = r
                p["y1"] = r["y1"]
                continue
        paras.append({
            "text": r["text"], "align": r["align"], "indent": r["indent"],
            "size_px": r["h"], "y0": r["y0"], "y1": r["y1"],
            "space_before_px": (r["y0"] - paras[-1]["y1"]) if paras else r["y0"],
            "_last": r,
        })
    for p in paras:
        p.pop("_last", None)
    return paras


class OCRService:
    _engine = None
    _engine_name = ""
    _lock = threading.Lock()

    @classmethod
    def engine(cls):
        with cls._lock:
            if cls._engine is None:
                cls._engine, cls._engine_name = _load_engine()
        return cls._engine

    @classmethod
    def engine_name(cls) -> str:
        cls.engine()
        return cls._engine_name

    @staticmethod
    def _decode(image_input: Union[str, np.ndarray, bytes]) -> np.ndarray:
        if isinstance(image_input, bytes):
            img = cv2.imdecode(np.frombuffer(image_input, np.uint8), cv2.IMREAD_COLOR)
        elif isinstance(image_input, str):
            # cv2.imread 在 Windows 上无法读取中文路径，改为字节解码
            img = cv2.imdecode(np.fromfile(image_input, dtype=np.uint8), cv2.IMREAD_COLOR)
        else:
            img = image_input
        if img is None:
            raise ValueError("无法解码该图像")
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        elif img.shape[2] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        return img

    @classmethod
    def _ocr_raw(cls, img: np.ndarray) -> List[Dict[str, Any]]:
        run = cls.engine()
        h, w = img.shape[:2]
        scale = 1.0
        # 小图放大一些，识别更稳
        if max(h, w) < 1200:
            scale = 1600 / max(h, w)
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

        red_ratio = float((_red_mask(img) > 0).mean())
        if red_ratio > 0.002:
            # 有红章/红字：红色在 R 通道里接近白色，黑字仍是深色，章下的文字也能认出来
            r = img[:, :, 2]
            primary = run(cv2.cvtColor(r, cv2.COLOR_GRAY2BGR))
            # 再认一遍原图，补回红头标题等真正的红色文字（印章的弧形字置信度低，会被过滤）
            extra = run(img)
            kept = [_box_rect(b) for b, _, _ in primary]
            hs = sorted(k[3] - k[1] for k in kept) or [0]
            max_h = hs[len(hs) // 2] * 2.2 if kept else float("inf")
            for b, t, s in extra:
                rect = _box_rect(b)
                # 印章上的大字、弧形字：字高异常或太短，丢掉
                if (s >= 0.9 and len(t.strip()) >= 3 and rect[3] - rect[1] <= max_h
                        and all(_overlap(rect, k) < 0.3 for k in kept)):
                    primary.append((b, t, s))
                    kept.append(rect)
            raw = primary
        else:
            raw = run(img)

        out = []
        for box, text, score in raw:
            if not text or not text.strip():
                continue
            pts = [[p[0] / scale, p[1] / scale] for p in box]
            out.append({
                "text": text.strip(),
                "confidence": round(float(score), 4),
                "box": [[int(x), int(y)] for x, y in pts],
                "rect": _box_rect(pts),
            })
        return out

    @classmethod
    def _ocr_oriented(cls, img: np.ndarray):
        """识别并自动判断方向：横躺或倒置的扫描件转正后再认。返回 (顺时针转正角度, 转正后的图, 文字块)"""
        lines = cls._ocr_raw(img)

        def quality(ls):
            return sum(l["confidence"] * len(l["text"]) for l in ls)

        # 倒置的整页有时一个字都检测不到：几乎没认出东西时三个方向都试一遍（空白页也很快）
        candidates = [180, 90, 270] if len(lines) < 3 else []
        if len(lines) >= 3:
            tall = sum(1 for l in lines if (l["rect"][3] - l["rect"][1]) > 1.5 * (l["rect"][2] - l["rect"][0]))
            mean_conf = sum(l["confidence"] for l in lines) / len(lines)
            if tall > len(lines) * 0.5:
                candidates = [90, 270]
            elif mean_conf < 0.8:
                candidates = [180]
        # 横躺：文字行都是竖条，必须转 90° 或 270°，二者取认得更好的；
        # 其他情况：换个方向明显认得更好才采用（空白页不会被乱转）
        orig_q = quality(lines)
        bar = -1.0 if candidates == [90, 270] else max(orig_q * 1.2, orig_q + 5)
        best = (0, img, lines, bar)
        codes = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
        for angle in candidates:
            rimg = cv2.rotate(img, codes[angle])
            ls = cls._ocr_raw(rimg)
            q = quality(ls)
            if q > best[3]:
                best = (angle, rimg, ls, q)
        return best[0], best[1], best[2]

    @classmethod
    def recognize_image(cls, image_input: Union[str, np.ndarray, bytes]) -> Dict[str, Any]:
        """识别图片中的文字（自动转正方向），返回按版面整理后的全文"""
        img = cls._decode(image_input)
        angle, img, lines = cls._ocr_oriented(img)
        h, w = img.shape[:2]
        paras = build_layout(lines, w, h)
        return {
            "rotated": angle,
            "full_text": "\n".join(p["text"] for p in paras),
            "line_count": len(lines),
            "lines": [{k: v for k, v in l.items() if k != "rect"} for l in lines],
            "paragraphs": paras,
            "width": w,
            "height": h,
            "engine": cls._engine_name,
        }

    @staticmethod
    def render_page(page: "pymupdf.Page", dpi: int = OCR_DPI) -> np.ndarray:
        """按页面显示方向（已含旋转）渲染成 BGR 图"""
        zoom = dpi / 72
        longest = max(page.rect.width, page.rect.height) * zoom
        if longest > MAX_SIDE:
            zoom *= MAX_SIDE / longest
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width, pix.n))
        return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)

    @classmethod
    def recognize_page(cls, page: "pymupdf.Page") -> Dict[str, Any]:
        img = cls.render_page(page)
        res = cls.recognize_image(img)
        res["zoom"] = img.shape[1] / page.rect.width
        return res

    @classmethod
    def straighten_page(cls, page: "pymupdf.Page") -> int:
        """检测扫描页方向，横躺或倒置时修改页面旋转把它摆正；返回转动的角度"""
        img = cls.render_page(page, dpi=150)
        angle, _, _ = cls._ocr_oriented(img)
        if angle:
            page.set_rotation((page.rotation + angle) % 360)
        return angle

    @classmethod
    def recognize_pdf(cls, pdf_path: str, max_pages: int = 200, pages: Optional[List[int]] = None) -> Dict[str, Any]:
        """扫描件 PDF 逐页 OCR；pages 为从 0 开始的页码"""
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"文件不存在: {pdf_path}")
        pages_result = []
        with pymupdf.open(pdf_path) as doc:
            indices = pages if pages is not None else list(range(min(len(doc), max_pages)))
            for i in indices:
                res = cls.recognize_page(doc[i])
                pages_result.append({
                    "page": i + 1, "text": res["full_text"], "lines": res["lines"],
                    "paragraphs": res["paragraphs"], "width": res["width"], "height": res["height"],
                })
        return {"total_processed_pages": len(pages_result), "pages": pages_result, "engine": cls._engine_name}

    @staticmethod
    def page_needs_ocr(page: "pymupdf.Page") -> bool:
        """页面几乎没有文字层、但有图片 → 扫描件"""
        text = page.get_text().strip()
        if len(text) >= 20:
            return False
        return bool(page.get_images()) or not text

    @staticmethod
    def page_is_image_based(page: "pymupdf.Page") -> bool:
        """页面主体是一张图片、看得见的文字很少（扫描件，含已叠加隐藏文字层的可搜索 PDF）"""
        visible = 0
        try:
            for span in page.get_texttrace():
                if span.get("type") != 3:  # 3 = 不可见文字（OCR 文字层）
                    visible += len(span.get("chars", ()))
        except Exception:
            visible = len(page.get_text().strip())
        if visible >= 20:
            return False
        area = abs(page.rect)
        covered = 0.0
        for info in page.get_image_info():
            covered += abs(pymupdf.Rect(info["bbox"]) & page.rect)
        return area > 0 and covered / area > 0.5

    @classmethod
    def pdf_is_scanned(cls, pdf_path: str, start: int = 0, end: Optional[int] = None) -> bool:
        """转 Word 用：扫描页（不管有没有隐藏文字层）占一半以上就走识别"""
        with pymupdf.open(pdf_path) as doc:
            pages = range(start, min(end if end is not None else len(doc), len(doc)))
            flags = [cls.page_needs_ocr(doc[i]) or cls.page_is_image_based(doc[i]) for i in pages]
        return bool(flags) and sum(flags) >= len(flags) / 2

    # ---------- 导出 ----------
    @classmethod
    def export_ocr_to_docx(cls, ocr_pages: List[Dict[str, Any]], output_path: str) -> str:
        """按识别出的版面导出 Word：段落、居中标题、右对齐落款、首行缩进、字号"""
        from docx import Document
        from docx.shared import Pt, Cm
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn

        doc = Document()
        normal = doc.styles["Normal"]
        normal.font.name = "宋体"
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
        for s in doc.sections:
            s.left_margin = s.right_margin = Cm(2.6)
            s.top_margin = s.bottom_margin = Cm(2.5)
        aligns = {"center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT, "left": WD_ALIGN_PARAGRAPH.JUSTIFY}

        for idx, p in enumerate(ocr_pages):
            paras = p.get("paragraphs")
            if paras is None:
                paras = [{"text": t, "align": "left"} for t in (p.get("text") or "").splitlines() if t.strip()]
            width = p.get("width") or 0
            # 版面宽度大致对应 A4 正文宽 ≈ 16cm，用来把像素字高换算成磅
            px_per_pt = (width / (21.0 / 2.54 * 72)) if width else 0
            sizes = sorted(q.get("size_px", 0) for q in paras if q.get("size_px"))
            body_px = sizes[len(sizes) // 2] if sizes else 0
            for q in paras:
                para = doc.add_paragraph()
                para.alignment = aligns.get(q.get("align"), WD_ALIGN_PARAGRAPH.JUSTIFY)
                fmt = para.paragraph_format
                fmt.space_after = Pt(4)
                if q.get("indent"):
                    fmt.first_line_indent = Pt(24)
                run = para.add_run(q["text"])
                if px_per_pt and q.get("size_px"):
                    pt = q["size_px"] / px_per_pt * 0.82
                    if body_px and q["size_px"] < body_px * 1.15:
                        pt = 12  # 正文统一小四，避免一行一个字号
                    run.font.size = Pt(max(8, min(round(pt * 2) / 2, 26)))
                    if body_px and q["size_px"] > body_px * 1.3:
                        run.bold = True
            if idx < len(ocr_pages) - 1:
                doc.add_page_break()

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path)
        return output_path

    @classmethod
    def make_searchable_pdf(cls, input_path: str, output_path: str, progress=None) -> Dict[str, Any]:
        """给扫描件叠加隐藏文字层：外观不变，文字可以选择、复制和搜索"""
        recognized = 0
        straightened = 0
        chars = 0
        with pymupdf.open(input_path) as doc:
            for page in doc:
                if not cls.page_needs_ocr(page):
                    continue
                res = cls.recognize_page(page)
                if res["rotated"]:
                    # 横躺 / 倒置的页先摆正，文字层按摆正后的方向叠加
                    page.set_rotation((page.rotation + res["rotated"]) % 360)
                    straightened += 1
                    res = cls.recognize_page(page)
                zoom = res["zoom"]
                derot = page.derotation_matrix
                for line in res["lines"]:
                    xs = [p[0] for p in line["box"]]
                    ys = [p[1] for p in line["box"]]
                    rect = pymupdf.Rect(min(xs), min(ys), max(xs), max(ys)) / zoom
                    text = line["text"]
                    h = rect.height
                    if h <= 0 or rect.width <= 0:
                        continue
                    fs = h * 0.85
                    tl = pymupdf.get_text_length(text, fontname="china-s", fontsize=fs) or 1
                    # 显示坐标 → 未旋转的页面坐标
                    origin = pymupdf.Point(rect.x0, rect.y1 - h * 0.18) * derot
                    page.insert_text(
                        origin, text, fontsize=fs, fontname="china-s", render_mode=3,
                        rotate=page.rotation,
                        morph=(origin, pymupdf.Matrix(rect.width / tl, 1)),
                    )
                    chars += len(text)
                recognized += 1
                if progress:
                    progress(page.number + 1, len(doc))
            doc.save(output_path, garbage=3, deflate=True)
        return {"output_path": output_path, "pages_recognized": recognized, "char_count": chars,
                "pages_straightened": straightened}
