"""
发票工具
- 台账：批量读取电子发票（PDF / OFD / 图片或扫描件）的号码、日期、金额、税额、购销双方，导出 Excel，标出重复发票。
- 拼版打印：把多张发票排到 A4 上（每页 1~4 张，带裁切线），省纸也方便报销粘贴。

文字来源：PDF 文字层；OFD 先转 PDF，若带有发票原始 XML（original_invoice.xml 等）则优先用 XML 里的字段；
扫描件和图片走本机 OCR。字段靠关键词和格式匹配，版式特别的票据可能有个别字段识别不到，表格里会标出来。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pymupdf
from lxml import etree

from server.services.ofd_service import OFDService, insert_image_bytes

MM = 72 / 25.4
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
INVOICE_EXTS = {".pdf", ".ofd", *IMAGE_EXTS}

COLUMNS = [
    ("index", "序号", 6), ("file", "文件名", 28), ("type", "发票类型", 22), ("code", "发票代码", 14),
    ("number", "发票号码", 24), ("date", "开票日期", 12), ("buyer", "购买方名称", 28), ("buyer_tax", "购买方税号", 22),
    ("seller", "销售方名称", 28), ("seller_tax", "销售方税号", 22), ("items", "项目", 30),
    ("amount", "金额", 12), ("tax", "税额", 12), ("total", "价税合计", 13), ("note", "备注", 24),
]


class InvoiceError(Exception):
    """用户能看懂的失败"""


# ---------------------------------------------------------------- 文字获取

def _pdf_text(doc: pymupdf.Document) -> Tuple[str, bool]:
    """PDF 文字；没有文字层时 OCR 前两页。返回 (文字, 是否用了 OCR)"""
    text = "\n".join(p.get_text("text", sort=True) for p in doc)
    if len(re.sub(r"\s", "", text)) >= 20:
        return text, False
    from server.services.ocr_service import OCRService
    parts = []
    for i in range(min(len(doc), 2)):
        img = OCRService.render_page(doc[i], 300)
        parts.append(OCRService.recognize_image(img)["full_text"])
    return "\n".join(parts), True


def load_invoice(path: str, name: str) -> Tuple[pymupdf.Document, str, Dict[str, str], bool]:
    """打开一张发票：返回 (PDF 文档, 文字, XML 字段, 是否 OCR)。调用方负责关闭文档。"""
    ext = Path(name).suffix.lower()
    xml_fields: Dict[str, str] = {}
    if ext == ".ofd":
        data = Path(path).read_bytes()
        doc, _ = OFDService.render(data)
        for raw in OFDService.attachments(path).values():
            xml_fields.update(_xml_fields(raw))
    elif ext in IMAGE_EXTS:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
        doc = pymupdf.open()
        # 按 200 dpi 估算纸面大小，方便拼版
        page = doc.new_page(width=w * 72 / 200, height=h * 72 / 200)
        insert_image_bytes(page, page.rect, Path(path).read_bytes())
        from server.services.ocr_service import OCRService
        text = OCRService.recognize_image(path)["full_text"]
        return doc, text, xml_fields, True
    elif ext == ".pdf":
        doc = pymupdf.open(path)
        if doc.needs_pass:
            doc.close()
            raise InvoiceError("文件有打开密码")
    else:
        raise InvoiceError("不支持的文件类型")
    if len(doc) == 0:
        doc.close()
        raise InvoiceError("文件里没有页面")
    text, ocr = _pdf_text(doc)
    return doc, text, xml_fields, ocr


_XML_KEYS = {
    "invoicenumber": "number", "invoiceno": "number", "fphm": "number",
    "invoicecode": "code", "fpdm": "code",
    "issuedate": "date", "kprq": "date",
    "taxexclusivetotalamount": "amount", "hjje": "amount",
    "taxtotalamount": "tax", "hjse": "tax",
    "taxinclusivetotalamount": "total", "jshj": "total",
    "buyername": "buyer", "gmfmc": "buyer",
    "buyertaxid": "buyer_tax", "gmfnsrsbh": "buyer_tax",
    "sellername": "seller", "xsfmc": "seller",
    "sellertaxid": "seller_tax", "xsfnsrsbh": "seller_tax",
}


def _xml_fields(raw: bytes) -> Dict[str, str]:
    try:
        root = etree.fromstring(raw, parser=etree.XMLParser(recover=True))
    except Exception:
        return {}
    if root is None:
        return {}
    out: Dict[str, str] = {}
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        key = _XML_KEYS.get(etree.QName(el).localname.lower())
        val = (el.text or "").strip()
        if key and val and key not in out:
            out[key] = val
    return out


# ---------------------------------------------------------------- 字段解析

def _normalize(text: str) -> str:
    text = text.replace("　", " ").replace("￥", "¥")
    text = re.sub(r"([¥])\s+", r"\1", text)
    # 汉字之间被拆开的空格（「发 票 号 码」）
    text = re.sub(r"(?<=[一-鿿])[ \t]+(?=[一-鿿：:])", "", text)
    return text


def _money(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    s = s.replace(",", "").replace("¥", "").strip()
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def parse_fields(text: str) -> Dict[str, object]:
    t = _normalize(text)
    f: Dict[str, object] = {}

    m = re.search(r"发票号码[:：]?\s*([0-9]{8,20})", t)
    if m:
        f["number"] = m.group(1)
    m = re.search(r"发票代码[:：]?\s*([0-9]{10,12})", t)
    if m:
        f["code"] = m.group(1)
    m = re.search(r"开票日期[:：]?\s*(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})", t)
    if m:
        f["date"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    m = re.search(r"[（(]\s*小写\s*[)）]\s*¥?\s*(-?[\d,]+\.\d{1,2})", t)
    if m:
        f["total"] = _money(m.group(1))
    m = re.search(r"合\s*计\s*¥\s*(-?[\d,]+\.\d{2})\s*(?:¥\s*(-?[\d,]+\.\d{2})|(\*+|免税|不征税))?", t)
    if m:
        f["amount"] = _money(m.group(1))
        if m.group(2):
            f["tax"] = _money(m.group(2))
        elif m.group(3):
            f["tax"] = 0.0
    if "total" not in f and f.get("amount") is not None:
        f["total"] = round(float(f["amount"]) + float(f.get("tax") or 0), 2)
    if "total" not in f:
        # 兜底：带 ¥ 的最大金额
        vals = [_money(x) for x in re.findall(r"¥\s*(-?[\d,]+\.\d{2})", t)]
        vals = [v for v in vals if v is not None]
        if vals:
            f["total"] = max(vals, key=abs)
    if f.get("total") is not None and f.get("amount") is None:
        f["amount"] = f["total"] if f.get("tax") in (None, 0.0) else round(float(f["total"]) - float(f["tax"]), 2)

    names = re.findall(r"名\s*称[:：]\s*([^\s:：]{2,60})", t)
    # 名称后面紧跟下一个栏目时截断（「…有限公司统一社会信用代码/纳税人识别号」）
    names = [re.split(r"统一社会信用代码|纳税人识别号|地址|开户行|电话|购买方|销售方", n)[0] for n in names]
    names = [n for n in names if len(n) >= 2]
    if names:
        f["buyer"] = names[0]
    if len(names) > 1:
        f["seller"] = names[1]
    taxes = re.findall(r"(?:纳税人识别号|统一社会信用代码)[^:：\n]{0,12}[:：]?\s*([0-9A-Z]{15,20})", t)
    if taxes:
        f["buyer_tax"] = taxes[0]
    if len(taxes) > 1:
        f["seller_tax"] = taxes[1]

    m = re.search(r"(电子发票[（(][^）)]{2,10}[）)]|增值税[一-鿿]{0,10}发票|[一-鿿]{2,12}发票)", t)
    if m:
        f["type"] = m.group(1)
    items = re.findall(r"\*[^*\s]{1,20}\*[^\s¥*]{0,30}", t)
    if items:
        seen = []
        for it in items:
            if it not in seen:
                seen.append(it)
        f["items"] = "；".join(seen[:3]) + ("等" if len(seen) > 3 else "")
    return f


def _merge_xml(f: Dict[str, object], x: Dict[str, str]) -> Dict[str, object]:
    for k, v in x.items():
        if k in ("amount", "tax", "total"):
            mv = _money(v)
            if mv is not None:
                f[k] = mv
        elif k == "date":
            m = re.search(r"(\d{4})\D*(\d{1,2})\D*(\d{1,2})", v)
            if m:
                f[k] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        else:
            f[k] = v
    return f


# ---------------------------------------------------------------- 台账

class InvoiceService:
    @staticmethod
    def read_one(path: str, name: str) -> Dict[str, object]:
        rec: Dict[str, object] = {"file": name}
        try:
            doc, text, xml, ocr = load_invoice(path, name)
            doc.close()
        except InvoiceError as e:
            rec["error"] = str(e)
            return rec
        except Exception as e:
            rec["error"] = f"读取失败：{str(e)[:80]}"
            return rec
        rec.update(_merge_xml(parse_fields(text), xml))
        rec["ocr"] = ocr
        return rec

    @staticmethod
    def ledger(inputs: List[Tuple[str, str]], output_path: str) -> Dict[str, object]:
        """inputs: [(本地路径, 原文件名)]"""
        records = [InvoiceService.read_one(p, n) for p, n in inputs]
        seen: Dict[str, int] = {}
        dup = 0
        for i, r in enumerate(records, 1):
            r["index"] = i
            notes = []
            if r.get("error"):
                notes.append(str(r["error"]))
            else:
                key = f"{r.get('code', '')}-{r.get('number', '')}" if r.get("number") else ""
                if key and key in seen:
                    notes.append(f"与第 {seen[key]} 张重复")
                    r["duplicate"] = True
                    dup += 1
                elif key:
                    seen[key] = i
                missing = [label for k, label in (("number", "号码"), ("date", "日期"), ("total", "金额")) if r.get(k) in (None, "")]
                if missing:
                    notes.append("未识别：" + "、".join(missing))
                if r.get("ocr"):
                    notes.append("扫描件，请核对")
            r["note"] = "；".join(notes)

        _write_ledger(records, output_path)
        valid = [r for r in records if not r.get("error") and not r.get("duplicate")]
        return {
            "count": len(records),
            "recognized": sum(1 for r in records if r.get("number") and r.get("total") is not None),
            "duplicates": dup,
            "failed": sum(1 for r in records if r.get("error")),
            "total": round(sum(float(r.get("total") or 0) for r in valid), 2),
            "tax": round(sum(float(r.get("tax") or 0) for r in valid), 2),
            "records": [{k: r.get(k) for k in ("file", "number", "date", "seller", "total", "note")} for r in records],
        }

    # ------------------------------------------------------------ 拼版打印
    @staticmethod
    def print_layout(inputs: List[Tuple[str, str]], output_path: str, per_page: int = 2,
                     cut_lines: bool = True, all_pages: bool = False) -> Dict[str, object]:
        per_page = max(1, min(int(per_page), 4))
        pw, ph = 210 * MM, 297 * MM
        margin = 8 * MM
        gap = 6 * MM
        cell_h = (ph - 2 * margin - gap * (per_page - 1)) / per_page
        cell_w = pw - 2 * margin
        out = pymupdf.open()
        placed = 0
        failed: List[str] = []
        sources: List[pymupdf.Document] = []
        slots: List[Tuple[pymupdf.Document, int]] = []
        for path, name in inputs:
            try:
                ext = Path(name).suffix.lower()
                if ext == ".ofd":
                    doc, _ = OFDService.render(Path(path).read_bytes())
                elif ext in IMAGE_EXTS:
                    from PIL import Image
                    with Image.open(path) as im:
                        w, h = im.size
                    doc = pymupdf.open()
                    page = doc.new_page(width=w * 72 / 200, height=h * 72 / 200)
                    insert_image_bytes(page, page.rect, Path(path).read_bytes())
                else:
                    doc = pymupdf.open(path)
                    if doc.needs_pass:
                        raise InvoiceError("有打开密码")
                if len(doc) == 0:
                    raise InvoiceError("没有页面")
            except Exception:
                failed.append(name)
                continue
            sources.append(doc)
            for i in range(len(doc) if all_pages else 1):
                slots.append((doc, i))

        for k, (doc, i) in enumerate(slots):
            pos = k % per_page
            if pos == 0:
                page = out.new_page(width=pw, height=ph)
                if cut_lines:
                    for c in range(1, per_page):
                        y = margin + c * cell_h + (c - 0.5) * gap
                        page.draw_line((margin / 2, y), (pw - margin / 2, y), color=(0.6, 0.6, 0.6), width=0.5, dashes="[4 3] 0")
            top = margin + pos * (cell_h + gap)
            rect = pymupdf.Rect(margin, top, margin + cell_w, top + cell_h)
            src_rect = doc[i].rect
            # 竖版发票放进横向格子时转 90° 更省地方
            rotate = 0
            if src_rect.height > src_rect.width * 1.15 and cell_w > cell_h:
                rotate = 90
            page.show_pdf_page(rect, doc, i, keep_proportion=True, rotate=rotate)
            placed += 1

        for d in sources:
            d.close()
        if placed == 0:
            out.close()
            raise InvoiceError("没有能排版的发票：" + "、".join(failed[:5]))
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        out.save(output_path, garbage=4, deflate=True)
        sheets = len(out)
        out.close()
        return {"invoice_count": placed, "page_count": sheets, "failed": failed}


def _write_ledger(records: List[Dict[str, object]], output_path: str):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "发票台账"
    head_fill = PatternFill("solid", fgColor="2F5D50")
    thin = Side(style="thin", color="D0D0D0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c, (_, label, width) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=c, value=label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
        ws.column_dimensions[cell.column_letter].width = width
    warn = PatternFill("solid", fgColor="FCE8E6")
    money_cols = {"amount", "tax", "total"}
    for r, rec in enumerate(records, 2):
        for c, (key, _, _) in enumerate(COLUMNS, 1):
            val = rec.get(key)
            cell = ws.cell(row=r, column=c, value=val if val not in ("",) else None)
            cell.border = border
            if key in money_cols and isinstance(val, (int, float)):
                cell.number_format = "#,##0.00"
            if key in ("number", "code", "buyer_tax", "seller_tax"):
                cell.number_format = "@"
            if rec.get("error") or rec.get("duplicate"):
                cell.fill = warn
    last = len(records) + 1
    total_row = last + 1
    ws.cell(row=total_row, column=1, value="合计（不含重复和失败）").font = Font(bold=True)
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=3)
    keys = [k for k, _, _ in COLUMNS]
    ok_rows = [i + 2 for i, rec in enumerate(records) if not rec.get("error") and not rec.get("duplicate")]
    for key in money_cols:
        col = keys.index(key) + 1
        letter = ws.cell(row=1, column=col).column_letter
        refs = ",".join(f"{letter}{r}" for r in ok_rows) or "0"
        cell = ws.cell(row=total_row, column=col, value=f"=SUM({refs})" if len(ok_rows) < 200 else
                       sum(float(records[r - 2].get(key) or 0) for r in ok_rows))
        cell.number_format = "#,##0.00"
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(COLUMNS)).column_letter}{last}"
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
