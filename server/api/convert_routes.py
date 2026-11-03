"""
Convert API Routes (/api/convert/*)
高保真格式互转：Word / Excel / PPT / 长图 / 纯文本
"""

from pathlib import Path
from typing import Optional
from fastapi import APIRouter, File, UploadFile, HTTPException, Form

from server.services.convert_service import ConvertService
from server.services.office_convert_service import OfficeConvertService, OFFICE_EXTS
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/convert", tags=["Format Conversion"])


@router.post("/pdf-to-docx")
def convert_pdf_to_docx(file: UploadFile = File(...), start_page: Optional[int] = Form(None), end_page: Optional[int] = Form(None),
                        mode: str = Form("auto")):
    """PDF 转 Word (.docx)，可只转换指定页码范围（从 1 开始）"""
    input_path = StorageManager.save_upload_file(file, "docx_input")
    out_name = StorageManager.output_name(file.filename, "", ".docx")
    out_path = StorageManager.allocate_output_path(out_name)
    
    try:
        res = ConvertService.pdf_to_docx(
            input_path, out_path,
            start_page=start_page or None,
            end_page=end_page or None,
            mode=mode if mode in ("auto", "layout", "ocr") else "auto",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"转换为 Word 失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "method": res["method"]
    }


@router.post("/pdf-to-xlsx")
def convert_pdf_to_xlsx(file: UploadFile = File(...)):
    """PDF 提取表格转 Excel (.xlsx)"""
    input_path = StorageManager.save_upload_file(file, "xlsx_input")
    out_name = StorageManager.output_name(file.filename, "表格", ".xlsx")
    out_path = StorageManager.allocate_output_path(out_name)
    
    try:
        res = ConvertService.pdf_to_xlsx(input_path, out_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"提取表格失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "table_count": res["table_count"]
    }


@router.post("/pdf-to-pptx")
def convert_pdf_to_pptx(file: UploadFile = File(...)):
    """PDF 转 PPT (.pptx)"""
    input_path = StorageManager.save_upload_file(file, "pptx_input")
    out_name = StorageManager.output_name(file.filename, "", ".pptx")
    out_path = StorageManager.allocate_output_path(out_name)
    
    try:
        res = ConvertService.pdf_to_pptx(input_path, out_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"转换为 PPT 失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "slides_count": res["slides_count"]
    }


@router.post("/pdf-to-long-image")
def convert_pdf_to_long_image(file: UploadFile = File(...), dpi: int = Form(150)):
    """PDF 拼合长图 (.png)"""
    input_path = StorageManager.save_upload_file(file, "long_img_input")
    out_name = StorageManager.output_name(file.filename, "长图", ".png")
    out_path = StorageManager.allocate_output_path(out_name)
    
    try:
        res = ConvertService.pdf_to_long_image(input_path, out_path, dpi=dpi)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"拼接长图失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "page_count": res["page_count"]
    }


@router.post("/pdf-to-txt")
def convert_pdf_to_txt(file: UploadFile = File(...)):
    """PDF 提取纯文本 (.txt)"""
    input_path = StorageManager.save_upload_file(file, "txt_input")
    out_name = StorageManager.output_name(file.filename, "文字", ".txt")
    out_path = StorageManager.allocate_output_path(out_name)
    
    try:
        res = ConvertService.pdf_to_txt(input_path, out_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"提取文本失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "char_count": res["char_count"],
        "ocr_pages": res["ocr_pages"]
    }


@router.post("/office-to-pdf")
def convert_office_to_pdf(file: UploadFile = File(...)):
    """Word / Excel / PPT / WPS 文档转 PDF（LibreOffice 或本机 Office / WPS）"""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in OFFICE_EXTS:
        raise HTTPException(status_code=400, detail=f"不支持 {ext or '该'} 格式，请选择 Word / Excel / PPT / WPS 文档")
    input_path = StorageManager.save_upload_file(file, "office2pdf_input")
    out_name = StorageManager.output_name(file.filename, "", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        res = OfficeConvertService.to_pdf(input_path, out_path)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "engine": res["engine"]
    }
