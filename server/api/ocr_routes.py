"""
OCR API Routes (/api/ocr/*)
离线 OCR 识别、按版面导出 Word、生成可搜索 PDF
"""

from pathlib import Path
from fastapi import APIRouter, File, UploadFile, HTTPException

from server.services.ocr_service import OCRService
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/ocr", tags=["Offline OCR"])


def _recognize(input_path: str, ext: str):
    if ext == ".pdf":
        res = OCRService.recognize_pdf(input_path)
        return res["pages"]
    res = OCRService.recognize_image(input_path)
    return [{"page": 1, "text": res["full_text"], "lines": res["lines"],
             "paragraphs": res["paragraphs"], "width": res["width"], "height": res["height"]}]


@router.post("/recognize")
def ocr_recognize(file: UploadFile = File(...)):
    """纯离线 OCR 文字识别 (图片或扫描件 PDF)"""
    input_path = StorageManager.save_upload_file(file, "ocr_input")
    ext = Path(file.filename or "").suffix.lower()
    try:
        pages = _recognize(input_path, ext)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    multi = len(pages) > 1
    full_text = "\n\n".join((f"--- 第 {p['page']} 页 ---\n" if multi else "") + p["text"] for p in pages)
    return {
        "status": "success",
        "full_text": full_text,
        "page_count": len(pages),
        "pages": [{"page": p["page"], "text": p["text"]} for p in pages],
        "engine": OCRService.engine_name(),
    }


@router.post("/to-docx")
def ocr_to_docx(file: UploadFile = File(...)):
    """识别文字并按版面（段落、居中、右对齐）生成 Word (.docx)"""
    input_path = StorageManager.save_upload_file(file, "ocr_docx_input")
    ext = Path(file.filename or "").suffix.lower()
    pages = _recognize(input_path, ext)
    out_name = StorageManager.output_name(file.filename, "识别结果", ".docx")
    out_path = StorageManager.allocate_output_path(out_name)
    OCRService.export_ocr_to_docx(pages, out_path)
    return {"status": "success", "filename": out_name, "download_url": f"/api/download/{out_name}"}


@router.post("/searchable-pdf")
def ocr_searchable_pdf(file: UploadFile = File(...)):
    """扫描件 PDF 叠加隐藏文字层：外观不变，可选择、复制、搜索"""
    ext = Path(file.filename or "").suffix.lower()
    if ext != ".pdf":
        raise HTTPException(status_code=400, detail="请选择 PDF 文件")
    input_path = StorageManager.save_upload_file(file, "ocr_pdf_input")
    out_name = StorageManager.output_name(file.filename, "可搜索", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        res = OCRService.make_searchable_pdf(input_path, out_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"识别失败: {e}")
    return {
        "status": "success", "filename": out_name, "download_url": f"/api/download/{out_name}",
        "pages_recognized": res["pages_recognized"], "char_count": res["char_count"],
        "pages_straightened": res["pages_straightened"],
    }
