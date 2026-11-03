"""
OCR API Routes (/api/ocr/*)
离线 OCR 识别与排版结构化导出
"""

import os
import uuid
from pathlib import Path
from fastapi import APIRouter, File, UploadFile

from server.services.ocr_service import OCRService
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/ocr", tags=["Offline OCR"])


@router.post("/recognize")
def ocr_recognize(file: UploadFile = File(...)):
    """纯离线 OCR 文字识别 (图片或扫描件 PDF)"""
    input_path = StorageManager.save_upload_file(file, "ocr_input")
    ext = Path(file.filename).suffix.lower()
    
    if ext == ".pdf":
        res = OCRService.recognize_pdf(input_path)
        full_text = "\n\n".join([f"--- 第 {p['page']} 页 ---\n" + p["text"] for p in res["pages"]])
        return {
            "status": "success",
            "full_text": full_text,
            "page_count": res["total_processed_pages"]
        }
    else:
        res = OCRService.recognize_image(input_path)
        return {
            "status": "success",
            "full_text": res["full_text"],
            "line_count": res["line_count"],
            "lines": res["lines"]
        }


@router.post("/to-docx")
def ocr_to_docx(file: UploadFile = File(...)):
    """识别文字并生成带版式结构的 Word (.docx)"""
    input_path = StorageManager.save_upload_file(file, "ocr_docx_input")
    ext = Path(file.filename).suffix.lower()
    
    if ext == ".pdf":
        ocr_res = OCRService.recognize_pdf(input_path)
        pages_data = ocr_res["pages"]
    else:
        ocr_res = OCRService.recognize_image(input_path)
        pages_data = [{"page": 1, "text": ocr_res["full_text"]}]
        
    out_name = StorageManager.output_name(file.filename, "识别结果", ".docx")
    out_path = StorageManager.allocate_output_path(out_name)
    OCRService.export_ocr_to_docx(pages_data, out_path)
    
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}"
    }
