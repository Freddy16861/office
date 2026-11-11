"""
OFD → PDF
OFD 是国家标准的版式文件（GB/T 33190），电子发票、税务和政务文件常用。本模块自己解析 OFD 包（zip + XML），
用 PyMuPDF 重新绘制：文字（优先用 OFD 内嵌字体，缺字时退回内置中文字体）、线条路径、图片、模板页、注释，
以及电子签章的印章图片（印章本身是 PNG / JPG 或嵌套的 OFD）。

不做：签章的密码学验签；CompositeObject、渐变、裁剪区等少见特性按忽略处理。
"""

from __future__ import annotations

import io
import math
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pymupdf
from lxml import etree

MM = 72 / 25.4
Matrix6 = Tuple[float, float, float, float, float, float]
IDENTITY: Matrix6 = (1, 0, 0, 1, 0, 0)


class OFDError(Exception):
    """用户能看懂的失败"""


# ---------------------------------------------------------------- 工具函数

def _local(tag) -> str:
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def _children(el, name: str):
    return [c for c in el if _local(c.tag) == name]


def _child(el, name: str):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _find(el, path: str):
    """按 a/b/c 的局部名逐级找第一个"""
    cur = el
    for part in path.split("/"):
        if cur is None:
            return None
        cur = _child(cur, part)
    return cur


def _text(el) -> str:
    return (el.text or "") if el is not None else ""


def _nums(s: Optional[str]) -> List[float]:
    if not s:
        return []
    out = []
    for tok in s.replace(",", " ").split():
        try:
            out.append(float(tok))
        except ValueError:
            pass
    return out


def _deltas(s: Optional[str]) -> List[float]:
    """DeltaX / DeltaY：支持「g 次数 值」的重复写法"""
    if not s:
        return []
    toks = s.split()
    out: List[float] = []
    i = 0
    while i < len(toks):
        if toks[i] == "g" and i + 2 < len(toks):
            try:
                out.extend([float(toks[i + 2])] * int(float(toks[i + 1])))
            except ValueError:
                pass
            i += 3
        else:
            try:
                out.append(float(toks[i]))
            except ValueError:
                pass
            i += 1
    return out


def _mul(a: Matrix6, b: Matrix6) -> Matrix6:
    """先 a 后 b（行向量约定，与 PDF 一致）"""
    return (
        a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5],
    )


def _apply(m: Matrix6, x: float, y: float) -> Tuple[float, float]:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _color(el, default=(0, 0, 0)) -> Optional[Tuple[float, float, float]]:
    """<FillColor Value="r g b"/> → 0~1；支持 #RRGGBB 与灰度"""
    if el is None:
        return default
    v = (el.get("Value") or "").strip()
    if not v:
        return default
    if v.startswith("#"):
        parts = v.replace("#", " ").split()
        try:
            vals = [int(p, 16) for p in parts]
        except ValueError:
            return default
        if len(vals) == 1 and len(parts[0]) == 6:
            n = vals[0]
            vals = [(n >> 16) & 255, (n >> 8) & 255, n & 255]
    else:
        vals = _nums(v)
    if len(vals) == 1:
        vals = vals * 3
    if len(vals) == 4:  # CMYK
        c, m, y, k = [x / 255 for x in vals]
        return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    if len(vals) < 3:
        return default
    return tuple(max(0.0, min(1.0, x / 255)) for x in vals[:3])


# ---------------------------------------------------------------- 包读取

class _Package:
    def __init__(self, data: bytes):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise OFDError("不是有效的 OFD 文件（无法解压）") from exc
        self.names = {n.lstrip("/"): n for n in self.zip.namelist()}
        self.lower = {n.lower(): n for n in self.names}

    def resolve(self, base_dir: str, loc: str) -> Optional[str]:
        if not loc:
            return None
        loc = loc.replace("\\", "/").strip()
        cands = []
        if loc.startswith("/"):
            cands.append(posixpath.normpath(loc.lstrip("/")))
        else:
            cands.append(posixpath.normpath(posixpath.join(base_dir, loc)))
            cands.append(posixpath.normpath(loc))
        for c in cands:
            if c in self.names:
                return c
            if c.lower() in self.lower:
                return self.lower[c.lower()]
        # 有的生成器路径写得不规范：按文件名兜底
        base = posixpath.basename(loc).lower()
        for n in self.names:
            if posixpath.basename(n).lower() == base:
                return n
        return None

    def read(self, name: Optional[str]) -> Optional[bytes]:
        if not name or name not in self.names:
            return None
        return self.zip.read(self.names[name])

    def xml(self, name: Optional[str]):
        data = self.read(name)
        if data is None:
            return None
        try:
            return etree.fromstring(data, parser=etree.XMLParser(recover=True, huge_tree=True))
        except Exception:
            return None


class _Resources:
    """字体与图片资源（PublicRes + DocumentRes + 页面自己的 PageRes）"""

    def __init__(self, pkg: _Package):
        self.pkg = pkg
        self.fonts: Dict[str, Dict] = {}
        self.media: Dict[str, str] = {}
        self.colors: Dict[str, Dict] = {}
        self._font_cache: Dict[str, Optional[pymupdf.Font]] = {}

    def load(self, path: Optional[str]):
        root = self.pkg.xml(path)
        if root is None:
            return
        res_dir = posixpath.dirname(path)
        base = root.get("BaseLoc") or ""
        base_dir = posixpath.normpath(posixpath.join(res_dir, base)) if base and not base.startswith("/") else (base.lstrip("/") or res_dir)
        for fonts in _children(root, "Fonts"):
            for f in _children(fonts, "Font"):
                ff = _child(f, "FontFile")
                file = None
                if ff is not None and ff.text:
                    file = self.pkg.resolve(base_dir, ff.text.strip()) or self.pkg.resolve(res_dir, ff.text.strip())
                self.fonts[f.get("ID", "")] = {
                    "name": f.get("FontName", ""), "family": f.get("FamilyName", ""),
                    "bold": f.get("Bold") == "true", "file": file,
                }
        for mm in _children(root, "MultiMedias"):
            for m in _children(mm, "MultiMedia"):
                mf = _child(m, "MediaFile")
                if mf is not None and mf.text:
                    p = self.pkg.resolve(base_dir, mf.text.strip()) or self.pkg.resolve(res_dir, mf.text.strip())
                    if p:
                        self.media[m.get("ID", "")] = p

    def font(self, font_id: str) -> Optional[pymupdf.Font]:
        if font_id in self._font_cache:
            return self._font_cache[font_id]
        info = self.fonts.get(font_id)
        font = None
        if info and info["file"]:
            data = self.pkg.read(info["file"])
            if data:
                try:
                    font = pymupdf.Font(fontbuffer=data)
                except Exception:
                    font = None
        self._font_cache[font_id] = font
        return font

    def font_name(self, font_id: str) -> str:
        info = self.fonts.get(font_id) or {}
        return f"{info.get('name', '')} {info.get('family', '')}"


# ---------------------------------------------------------------- 绘制

_FALLBACK: Dict[str, pymupdf.Font] = {}


def _fallback_font(name: str) -> pymupdf.Font:
    key = "cour" if "courier" in name.lower() else "cjk"
    if key not in _FALLBACK:
        _FALLBACK[key] = pymupdf.Font(key)
    return _FALLBACK[key]


_PATH_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


class _Painter:
    def __init__(self, pkg: _Package, res: _Resources, page: pymupdf.Page, origin: Tuple[float, float]):
        self.pkg = pkg
        self.res = res
        self.page = page
        self.ox, self.oy = origin  # 页面 PhysicalBox 左上角（毫米）
        self.writers: Dict[Tuple, pymupdf.TextWriter] = {}
        self.stats = {"text": 0, "path": 0, "image": 0, "missing_glyph": 0}

    # 毫米坐标 → 页面点
    def pt(self, x: float, y: float) -> pymupdf.Point:
        return pymupdf.Point((x - self.ox) * MM, (y - self.oy) * MM)

    def draw_objects(self, container, base: Matrix6 = IDENTITY):
        for el in container:
            name = _local(el.tag)
            try:
                if name == "TextObject":
                    self._text(el, base)
                elif name == "PathObject":
                    self._path(el, base)
                elif name == "ImageObject":
                    self._image(el, base)
                elif name in ("PageBlock", "Layer"):
                    self.draw_objects(el, base)
            except Exception:
                # 个别对象画不出来不影响整页
                continue

    @staticmethod
    def _obj_matrix(el, base: Matrix6) -> Matrix6:
        bx, by = (_nums(el.get("Boundary")) + [0, 0])[:2]
        ctm = _nums(el.get("CTM"))
        m = tuple(ctm) if len(ctm) == 6 else IDENTITY
        return _mul(_mul(m, (1, 0, 0, 1, bx, by)), base)

    def _text(self, el, base: Matrix6):
        m = self._obj_matrix(el, base)
        size = float(el.get("Size") or 3.5)
        font_id = el.get("Font", "")
        font = self.res.font(font_id)
        fb = _fallback_font(self.res.font_name(font_id))
        fill = _color(_child(el, "FillColor"))
        if el.get("Fill") == "false":
            return
        scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0
        fs = size * scale * MM
        writer = self.writers.setdefault(fill, pymupdf.TextWriter(self.page.rect))
        x = y = 0.0
        for tc in _children(el, "TextCode"):
            text = tc.text or ""
            if tc.get("X") is not None:
                x = float(tc.get("X"))
            if tc.get("Y") is not None:
                y = float(tc.get("Y"))
            dx = _deltas(tc.get("DeltaX"))
            dy = _deltas(tc.get("DeltaY"))
            cx, cy = x, y
            prev_adv = size
            for i, ch in enumerate(text):
                if i > 0:
                    cx += dx[i - 1] if i - 1 < len(dx) else prev_adv
                    cy += dy[i - 1] if i - 1 < len(dy) else 0
                use = font if font is not None and font.has_glyph(ord(ch)) else fb
                if use is fb and font is not None and not ch.isspace():
                    self.stats["missing_glyph"] += 1
                try:
                    prev_adv = use.text_length(ch, fontsize=size) or size
                except Exception:
                    prev_adv = size
                if ch.isspace():
                    continue
                px, py = _apply(m, cx, cy)
                try:
                    writer.append(self.pt(px, py), ch, font=use, fontsize=fs)
                except Exception:
                    writer.append(self.pt(px, py), ch, font=_fallback_font(""), fontsize=fs)
                self.stats["text"] += 1
            x, y = cx, cy

    def _path(self, el, base: Matrix6):
        data = _child(el, "AbbreviatedData")
        if data is None or not (data.text or "").strip():
            return
        m = self._obj_matrix(el, base)
        stroke = el.get("Stroke", "true") != "false"
        fill = el.get("Fill", "false") == "true"
        if not stroke and not fill:
            return
        lw = float(el.get("LineWidth") or 0.353)
        scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0
        toks = _PATH_TOKEN.findall(data.text)
        shape = self.page.new_shape()
        cur = start = None
        i = 0

        def num(k):
            return [float(t) for t in toks[i + 1:i + 1 + k]]

        def P(x, y):
            return self.pt(*_apply(m, x, y))

        drew = False
        while i < len(toks):
            op = toks[i]
            try:
                if op in ("M", "S"):
                    x, y = num(2); cur = start = (x, y); i += 3
                elif op == "L":
                    x, y = num(2)
                    if cur is not None:
                        shape.draw_line(P(*cur), P(x, y)); drew = True
                    cur = (x, y); i += 3
                elif op == "Q":
                    x1, y1, x2, y2 = num(4)
                    if cur is not None:
                        # 二次曲线换成三次
                        c1 = (cur[0] + 2 / 3 * (x1 - cur[0]), cur[1] + 2 / 3 * (y1 - cur[1]))
                        c2 = (x2 + 2 / 3 * (x1 - x2), y2 + 2 / 3 * (y1 - y2))
                        shape.draw_bezier(P(*cur), P(*c1), P(*c2), P(x2, y2)); drew = True
                    cur = (x2, y2); i += 5
                elif op == "B":
                    x1, y1, x2, y2, x3, y3 = num(6)
                    if cur is not None:
                        shape.draw_bezier(P(*cur), P(x1, y1), P(x2, y2), P(x3, y3)); drew = True
                    cur = (x3, y3); i += 7
                elif op == "A":
                    vals = num(7)
                    x, y = vals[5], vals[6]
                    if cur is not None:
                        for a, b in _arc_points(cur, vals):
                            shape.draw_line(P(*a), P(*b)); drew = True
                    cur = (x, y); i += 8
                elif op in ("C", "Z"):
                    if cur is not None and start is not None and cur != start:
                        shape.draw_line(P(*cur), P(*start)); drew = True
                    cur = start; i += 1
                else:
                    i += 1
            except (ValueError, IndexError):
                break
        if not drew:
            return
        sc = _color(_child(el, "StrokeColor")) if stroke else None
        fc = _color(_child(el, "FillColor")) if fill else None
        shape.finish(color=sc, fill=fc, width=max(lw * scale * MM, 0.1), closePath=False,
                     even_odd=el.get("Rule") == "Even-Odd")
        shape.commit()
        self.stats["path"] += 1

    def _image(self, el, base: Matrix6):
        rid = el.get("ResourceID", "")
        path = self.res.media.get(rid)
        data = self.pkg.read(path) if path else None
        if not data:
            return
        m = self._obj_matrix(el, base)
        corners = [_apply(m, x, y) for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        rect = pymupdf.Rect(self.pt(min(xs), min(ys)), self.pt(max(xs), max(ys)))
        if rect.is_empty:
            return
        insert_image_bytes(self.page, rect, data)
        self.stats["image"] += 1

    def flush(self):
        for color, w in self.writers.items():
            w.write_text(self.page, color=color)
        self.writers.clear()


def _arc_points(cur, vals, steps: int = 16):
    """OFD 椭圆弧（同 SVG 的 A 命令）近似成折线"""
    rx, ry, phi, large, sweep, x2, y2 = vals
    x1, y1 = cur
    if rx == 0 or ry == 0:
        return [(cur, (x2, y2))]
    phi = math.radians(phi)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    rx, ry = abs(rx), abs(ry)
    lam = x1p ** 2 / rx ** 2 + y1p ** 2 / ry ** 2
    if lam > 1:
        rx *= math.sqrt(lam); ry *= math.sqrt(lam)
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    co = math.sqrt(max(0, num / den)) if den else 0
    if int(large) == int(sweep):
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not int(sweep) and dt > 0:
        dt -= 2 * math.pi
    elif int(sweep) and dt < 0:
        dt += 2 * math.pi
    pts = []
    for k in range(steps + 1):
        t = t1 + dt * k / steps
        pts.append((cx + rx * math.cos(t) * cp - ry * math.sin(t) * sp, cy + rx * math.cos(t) * sp + ry * math.sin(t) * cp))
    return list(zip(pts[:-1], pts[1:]))


def insert_image_bytes(page: pymupdf.Page, rect: pymupdf.Rect, data: bytes, keep_proportion: bool = False):
    """插入图片；PyMuPDF 不认的格式（如 TIFF 多页、BMP 变体）先用 Pillow 转 PNG"""
    try:
        page.insert_image(rect, stream=data, keep_proportion=keep_proportion)
        return
    except Exception:
        pass
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        buf = io.BytesIO()
        im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(buf, "PNG")
    page.insert_image(rect, stream=buf.getvalue(), keep_proportion=keep_proportion)


# ---------------------------------------------------------------- 签章印章图片

def _seal_picture(data: bytes) -> Tuple[Optional[str], Optional[bytes]]:
    """从 SignedValue.dat（SES 签章结构）里找出印章图片：嵌套 OFD、PNG、JPEG、GIF、BMP"""
    pk = data.find(b"PK\x03\x04")
    if pk >= 0:
        return "ofd", data[pk:]
    png = data.find(b"\x89PNG\r\n\x1a\n")
    if png >= 0:
        end = data.find(b"IEND", png)
        return "png", data[png:end + 8] if end > 0 else data[png:]
    jpg = data.find(b"\xff\xd8\xff")
    if jpg >= 0:
        end = data.rfind(b"\xff\xd9")
        return "jpg", data[jpg:end + 2] if end > jpg else data[jpg:]
    gif = data.find(b"GIF8")
    if gif >= 0:
        return "gif", data[gif:]
    return None, None


# ---------------------------------------------------------------- 主流程

class OFDService:
    @staticmethod
    def to_pdf(input_path: str, output_path: str) -> Dict:
        data = Path(input_path).read_bytes()
        doc, stats = OFDService.render(data)
        if len(doc) == 0:
            raise OFDError("OFD 文件里没有页面")
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        try:
            doc.subset_fonts()
        except Exception:
            pass
        doc.save(output_path, garbage=4, deflate=True)
        stats["page_count"] = len(doc)
        doc.close()
        return stats

    @staticmethod
    def attachments(input_path: str) -> Dict[str, bytes]:
        """OFD 附件（电子发票的 original_invoice.xml 等），只返回 XML"""
        out = {}
        try:
            with zipfile.ZipFile(input_path) as z:
                for n in z.namelist():
                    low = n.lower()
                    if low.endswith(".xml") and ("attach" in low or "invoice" in low) and not low.endswith("attachments.xml"):
                        out[n] = z.read(n)
        except Exception:
            pass
        return out

    @staticmethod
    def render(data: bytes, depth: int = 0) -> Tuple[pymupdf.Document, Dict]:
        pkg = _Package(data)
        ofd = pkg.xml(pkg.resolve("", "OFD.xml"))
        if ofd is None:
            raise OFDError("不是有效的 OFD 文件（缺少 OFD.xml）")
        body = _child(ofd, "DocBody")
        root_el = _find(body, "DocRoot") if body is not None else None
        if root_el is None or not (root_el.text or "").strip():
            raise OFDError("OFD 文件缺少文档入口（DocRoot）")
        doc_path = pkg.resolve("", root_el.text.strip())
        document = pkg.xml(doc_path)
        if document is None:
            raise OFDError("OFD 文件的 Document.xml 读不出来")
        doc_dir = posixpath.dirname(doc_path)

        res = _Resources(pkg)
        common = _child(document, "CommonData")
        default_box = [0, 0, 210, 297]
        templates: Dict[str, str] = {}
        if common is not None:
            box = _nums(_text(_find(common, "PageArea/PhysicalBox")))
            if len(box) == 4:
                default_box = box
            for tag in ("PublicRes", "DocumentRes"):
                for r in _children(common, tag):
                    res.load(pkg.resolve(doc_dir, (r.text or "").strip()))
            for tp in _children(common, "TemplatePage"):
                p = pkg.resolve(doc_dir, tp.get("BaseLoc", ""))
                if p:
                    templates[tp.get("ID", "")] = p

        pages_el = _child(document, "Pages")
        page_entries = _children(pages_el, "Page") if pages_el is not None else []
        out = pymupdf.open()
        page_ids: Dict[str, int] = {}
        stats = {"text": 0, "path": 0, "image": 0, "missing_glyph": 0, "seals": 0}

        for idx, pe in enumerate(page_entries):
            page_path = pkg.resolve(doc_dir, pe.get("BaseLoc", ""))
            page_xml = pkg.xml(page_path)
            if page_xml is None:
                continue
            page_dir = posixpath.dirname(page_path)
            for r in _children(page_xml, "PageRes"):
                res.load(pkg.resolve(page_dir, (r.text or "").strip()))
            box = _nums(_text(_find(page_xml, "Area/PhysicalBox")))
            if len(box) != 4:
                box = default_box
            page = out.new_page(width=box[2] * MM, height=box[3] * MM)
            page_ids[pe.get("ID", str(idx))] = len(out) - 1
            painter = _Painter(pkg, res, page, (box[0], box[1]))

            # 背景模板 → 正文 → 前景模板
            tpl_refs = _children(page_xml, "Template")
            def draw_templates(order_ok):
                for t in tpl_refs:
                    if not order_ok(t.get("ZOrder", "Background")):
                        continue
                    tp = templates.get(t.get("TemplateID", ""))
                    tx = pkg.xml(tp)
                    content = _child(tx, "Content") if tx is not None else None
                    if content is not None:
                        painter.draw_objects(content)
            draw_templates(lambda z: z != "Foreground")
            content = _child(page_xml, "Content")
            if content is not None:
                painter.draw_objects(content)
            draw_templates(lambda z: z == "Foreground")
            painter.flush()
            for k in ("text", "path", "image", "missing_glyph"):
                stats[k] += painter.stats[k]

        # 注释（Annotations.xml → 每页的注释文件）
        annots_ref = _child(document, "Annotations")
        if annots_ref is not None and (annots_ref.text or "").strip():
            ann_path = pkg.resolve(doc_dir, annots_ref.text.strip())
            ann_root = pkg.xml(ann_path)
            if ann_root is not None:
                for pg in _children(ann_root, "Page"):
                    pidx = page_ids.get(pg.get("PageID", ""))
                    fl = _child(pg, "FileLoc")
                    if pidx is None or fl is None:
                        continue
                    pa = pkg.xml(pkg.resolve(posixpath.dirname(ann_path), (fl.text or "").strip()))
                    if pa is None:
                        continue
                    page = out[pidx]
                    painter = _Painter(pkg, res, page, (0, 0))
                    for an in _children(pa, "Annot"):
                        if an.get("Visible") == "false":
                            continue
                        ap = _child(an, "Appearance")
                        if ap is None:
                            continue
                        bx, by = (_nums(ap.get("Boundary")) + [0, 0])[:2]
                        painter.draw_objects(ap, (1, 0, 0, 1, bx, by))
                    painter.flush()

        # 电子签章：把印章图片画到签章位置
        if depth == 0 and body is not None:
            stats["seals"] = OFDService._draw_seals(pkg, body, out, page_ids)
        return out, stats

    @staticmethod
    def _draw_seals(pkg: _Package, body, out: pymupdf.Document, page_ids: Dict[str, int]) -> int:
        sigs_el = _child(body, "Signatures")
        if sigs_el is None or not (sigs_el.text or "").strip():
            return 0
        sigs_path = pkg.resolve("", sigs_el.text.strip())
        sigs = pkg.xml(sigs_path)
        if sigs is None:
            return 0
        drawn = 0
        for sig in _children(sigs, "Signature"):
            sp = pkg.resolve(posixpath.dirname(sigs_path), sig.get("BaseLoc", ""))
            sx = pkg.xml(sp)
            if sx is None:
                continue
            sv = _child(sx, "SignedValue")
            raw = pkg.read(pkg.resolve(posixpath.dirname(sp), (sv.text or "").strip())) if sv is not None else None
            if not raw:
                continue
            kind, pic = _seal_picture(raw)
            if not pic:
                continue
            info = _child(sx, "SignedInfo")
            stamps = _children(info, "StampAnnot") if info is not None else []
            for st in stamps:
                pidx = page_ids.get(st.get("PageRef", ""))
                b = _nums(st.get("Boundary"))
                if pidx is None or len(b) != 4:
                    continue
                page = out[pidx]
                rect = pymupdf.Rect(b[0] * MM, b[1] * MM, (b[0] + b[2]) * MM, (b[1] + b[3]) * MM)
                try:
                    if kind == "ofd":
                        sub, _ = OFDService.render(pic, depth=1)
                        if len(sub):
                            page.show_pdf_page(rect, sub, 0, keep_proportion=False)
                        sub.close()
                    else:
                        insert_image_bytes(page, rect, pic)
                    drawn += 1
                except Exception:
                    continue
        return drawn
