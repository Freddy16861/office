"""文档去水印的两步流程：分析（列出候选、可预览页面）→ 按用户的勾选与框选生成结果。"""

from __future__ import annotations

import re
import shutil
import threading
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import cv2
import numpy as np
from fastapi import UploadFile

from server.config import get_temp_dir, TEMP_DIR
from server.storage.manager import StorageManager

from . import docx_doc, pdf_doc
from .paper_clean import clean_page

SESSIONS_DIR = "wm_sessions"
TOKEN = re.compile(r"^[0-9a-f]{32}$")
PDF_SUFFIXES = {".pdf"}
DOCX_SUFFIXES = {".docx"}
WORD_LEGACY_SUFFIXES = {".doc", ".wps", ".rtf"}  # 需要本机装有 Microsoft Word 才能转成 .docx
SUPPORTED = PDF_SUFFIXES | DOCX_SUFFIXES | WORD_LEGACY_SUFFIXES
MIN_REGION = 0.002  # 小于页面边长 0.2% 的框视为误触
BEHIND_TEXT = "（衬于文字下方）"


class WatermarkError(Exception):
    """用户能看懂、能处理的失败（文件加密、会话过期等）。"""


class _PdfCache:
    """打开着的 PDF（解析大文件较慢，翻页和切换勾选时复用）。"""

    def __init__(self, size: int = 2) -> None:
        self.size = size
        self.lock = threading.Lock()
        self.docs: "OrderedDict[str, pdf_doc.PdfDocument]" = OrderedDict()

    def get(self, path: Path) -> pdf_doc.PdfDocument:
        key = str(path)
        evicted: List[pdf_doc.PdfDocument] = []
        with self.lock:
            doc = self.docs.get(key)
            if doc is None:
                doc = pdf_doc.PdfDocument(path)
                self.docs[key] = doc
            self.docs.move_to_end(key)
            while len(self.docs) > self.size:
                evicted.append(self.docs.popitem(last=False)[1])
        for old in evicted:
            with old.lock:  # 等正在进行的渲染结束再关闭
                old.close()
        return doc


_PDFS = _PdfCache()


def _session_file(token: str) -> Path:
    folder = get_temp_dir() / SESSIONS_DIR / token if TOKEN.match(token or "") else None
    files = [p for p in folder.iterdir() if p.is_file()] if folder and folder.is_dir() else []
    if not files:
        raise WatermarkError("这份文件的分析结果已过期，请重新上传。")
    return files[0]


def _display_name(path: Path) -> str:
    return path.name.split("_", 1)[1] if "_" in path.name else path.name


def _pdf_candidate(cand: pdf_doc.Candidate, page_count: int) -> Dict[str, Any]:
    return {
        "key": cand.key,
        "kind": cand.kind,
        "text": cand.text,
        "layer": cand.key[len("mark:layer:"):].lstrip("/") if cand.key.startswith("mark:layer:") else "",
        "page_total": len(cand.pages),
        "first_page": cand.pages[0] + 1,
        "every_page": page_count > 1 and len(cand.pages) == page_count,
        "count": cand.count,
        "slanted": cand.slanted,
        "translucent": cand.translucent,
        "tagged": cand.key.startswith("mark:") or cand.key == "annot:watermark",
        "preselect": cand.preselect,
    }


def _docx_candidate(cand: docx_doc.DocxCandidate) -> Dict[str, Any]:
    kind = cand.key.split(":", 1)[0]
    behind = BEHIND_TEXT in cand.label
    return {
        "key": cand.id,
        "kind": kind,
        "text": cand.key.split(":", 1)[1] if kind == "text" else "",
        "places": sorted({docx_doc.PART.match(p).group(1) for p in cand.parts}),
        "count": cand.count,
        "tagged": cand.preselect and not behind,
        "behind": behind,
        "preselect": cand.preselect,
    }


class DocWatermarkService:
    @staticmethod
    def analyze(upload: UploadFile) -> Dict[str, Any]:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in SUPPORTED:
            raise WatermarkError("只支持 PDF 和 Word 文件。")
        token = uuid.uuid4().hex
        path = Path(StorageManager.save_upload_file(upload, f"{SESSIONS_DIR}/{token}"))
        folder = path.parent
        try:
            if suffix in WORD_LEGACY_SUFFIXES:
                path = DocWatermarkService._to_docx(path)
            data = DocWatermarkService._analyze_pdf(path) if suffix in PDF_SUFFIXES else DocWatermarkService._analyze_docx(path)
        except WatermarkError:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        except RuntimeError as exc:  # 模块用 RuntimeError 报告加密、损坏等情况
            shutil.rmtree(folder, ignore_errors=True)
            raise WatermarkError(str(exc)) from exc
        return {"token": token, "name": _display_name(path), **data}

    @staticmethod
    def _to_docx(source: Path) -> Path:
        reason = docx_doc.word_unavailable_reason()
        if reason:
            raise WatermarkError(f"{source.suffix} 文件需要本机的 Microsoft Word 才能处理（{reason}），请先另存为 .docx。")
        target = source.with_suffix(".docx")
        try:
            docx_doc.word_convert_to_docx(source, target)
        except Exception as exc:
            raise WatermarkError(f"Word 无法转换这个文件：{exc}") from exc
        source.unlink(missing_ok=True)
        return target

    @staticmethod
    def _analyze_pdf(path: Path) -> Dict[str, Any]:
        doc = _PDFS.get(path)
        with doc.lock:
            candidates = doc.analyze()
            return {
                "kind": "pdf",
                "page_count": doc.page_count,
                "scanned": doc.looks_scanned(),
                "candidates": [_pdf_candidate(c, doc.page_count) for c in candidates],
            }

    @staticmethod
    def _analyze_docx(path: Path) -> Dict[str, Any]:
        doc = docx_doc.DocxDocument(path)
        try:
            return {
                "kind": "docx",
                "page_count": 0,
                "scanned": False,
                "candidates": [_docx_candidate(c) for c in doc.analyze()],
            }
        finally:
            doc.close()

    @staticmethod
    def render_page(token: str, index: int, keys: Iterable[str]) -> bytes:
        """第 `index` 页（从 0 开始）去掉 `keys` 后的样子，JPEG。"""
        path = _session_file(token)
        if path.suffix.lower() not in PDF_SUFFIXES:
            raise WatermarkError("Word 文件没有页面预览。")
        doc = _PDFS.get(path)
        with doc.lock:
            if not 0 <= index < doc.page_count:
                raise WatermarkError("页码超出范围。")
            image = doc.render(index, set(keys))
        ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            raise WatermarkError("页面预览生成失败。")
        return buf.tobytes()

    @staticmethod
    def clean(token: str, keys: Sequence[str], regions: Sequence[Dict[str, float]], all_pages: bool = False) -> Dict[str, Any]:
        """删除对象 `keys`，并修补框选 `regions`（比例坐标，page 从 0 开始）。"""
        path = _session_file(token)
        selected = set(keys)
        is_pdf = path.suffix.lower() in PDF_SUFFIXES
        if not selected and not (is_pdf and regions):
            raise WatermarkError("请先勾选水印或框选水印位置。")
        out_name = StorageManager.output_name(_display_name(path), "去水印", path.suffix)
        out_path = Path(StorageManager.allocate_output_path(out_name))
        try:
            if is_pdf:
                cleaned = DocWatermarkService._clean_pdf(path, out_path, selected, regions, all_pages)
            else:
                doc = docx_doc.DocxDocument(path)
                try:
                    doc.write_clean(out_path, selected)
                finally:
                    doc.close()
                cleaned = 0
        except RuntimeError as exc:
            raise WatermarkError(str(exc)) from exc
        return {
            "status": "success",
            "filename": out_name,
            "download_url": f"/api/download/{out_name}",
            "removed_objects": len(selected),
            "cleaned_pages": cleaned,
        }

    @staticmethod
    def _clean_pdf(path: Path, output: Path, keys: set, regions: Sequence[Dict[str, float]], all_pages: bool) -> int:
        doc = _PDFS.get(path)
        boxes = [r for r in regions if min(r["w"], r["h"]) >= MIN_REGION]
        with doc.lock:
            total = doc.page_count
            on_page = list(range(total)) if all_pages and boxes else sorted({int(r["page"]) for r in boxes})
            if any(not 0 <= p < total for p in on_page):
                raise WatermarkError("框选的页码超出范围。")

            def mask_for(index: int, shape) -> Optional[np.ndarray]:
                h, w = shape
                mask = np.zeros((h, w), np.uint8)
                for r in boxes:
                    if all_pages or int(r["page"]) == index:
                        x0, y0 = max(0, int(r["x"] * w)), max(0, int(r["y"] * h))
                        x1, y1 = min(w, int((r["x"] + r["w"]) * w) + 1), min(h, int((r["y"] + r["h"]) * h) + 1)
                        mask[y0:y1, x0:x1] = 255
                return mask

            def clean(image: np.ndarray, mask: np.ndarray) -> np.ndarray:
                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                return cv2.cvtColor(clean_page(rgb, mask > 0), cv2.COLOR_RGB2BGR)

            pdf_doc.write_clean_pdf(doc, output, keys, on_page, mask_for, clean)
        return len(on_page)
