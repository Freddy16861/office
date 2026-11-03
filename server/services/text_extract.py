"""
Text Extraction Service
统一的文档文字提取：PDF / Word / Excel / PPT / 纯文本 / 图片（OCR）。供文档比对与 AI 助手共用。
"""

import os
from pathlib import Path
from typing import List

import pymupdf

TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log", ".html", ".htm", ".xml"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"} | TEXT_EXTS | IMAGE_EXTS


def _read_text_file(path: str) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _pdf_lines(path: str, ocr_if_empty: bool) -> List[str]:
    lines: List[str] = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc):
            lines.extend(f"[第{i + 1}页] {ln}" for ln in page.get_text().splitlines() if ln.strip())
    if not lines and ocr_if_empty:
        # 扫描件没有文字层，退回 OCR
        from server.services.ocr_service import OCRService
        res = OCRService.recognize_pdf(path)
        for p in res["pages"]:
            lines.extend(f"[第{p['page']}页] {ln}" for ln in p["text"].splitlines() if ln.strip())
    return lines


def _docx_lines(path: str) -> List[str]:
    from docx import Document
    doc = Document(path)
    lines = [p.text for p in doc.paragraphs if p.text.strip()]
    for t_idx, table in enumerate(doc.tables):
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                lines.append(f"[表{t_idx + 1}] " + " | ".join(cells))
    return lines


def _xlsx_lines(path: str) -> List[str]:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    lines: List[str] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(c.strip() for c in cells):
                lines.append(f"[{ws.title}] " + " | ".join(cells).rstrip(" |"))
    wb.close()
    return lines


def _pptx_lines(path: str) -> List[str]:
    from pptx import Presentation
    prs = Presentation(path)
    lines: List[str] = []
    for i, slide in enumerate(prs.slides):
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = "".join(r.text for r in para.runs).strip()
                    if text:
                        lines.append(f"[幻灯片{i + 1}] {text}")
    return lines


def extract_lines(path: str, ocr_if_empty: bool = True) -> List[str]:
    """按行提取文档文字，行首带页码/表名等定位标记"""
    if not os.path.exists(path):
        raise FileNotFoundError("文件不存在")
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return _pdf_lines(path, ocr_if_empty)
    if ext == ".docx":
        return _docx_lines(path)
    if ext in (".xlsx", ".xlsm"):
        return _xlsx_lines(path)
    if ext == ".pptx":
        return _pptx_lines(path)
    if ext in TEXT_EXTS:
        return [ln for ln in _read_text_file(path).splitlines() if ln.strip()]
    if ext in IMAGE_EXTS:
        from server.services.ocr_service import OCRService
        return [ln for ln in OCRService.recognize_image(path)["full_text"].splitlines() if ln.strip()]
    raise ValueError(f"暂不支持读取 {ext or '无扩展名'} 文件的文字，请先转换为 PDF、Word 或文本")


def extract_text(path: str) -> str:
    return "\n".join(extract_lines(path))
