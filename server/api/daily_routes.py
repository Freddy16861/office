"""
新增工具的接口：OFD 转 PDF、发票台账与拼版打印、PDF 表单填写、扫描件表格转 Excel、证件照
"""

import json
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from server.services.form_service import FormService
from server.services.id_photo_service import IdPhotoService, PhotoError
from server.services.invoice_service import INVOICE_EXTS, InvoiceError, InvoiceService
from server.services.ofd_service import OFDError, OFDService
from server.services.pdf_edit_service import EditError
from server.services.table_ocr_service import TableError, TableOCRService
from server.storage.manager import StorageManager

router = APIRouter(tags=["Daily Office Tools"])
MAX_INVOICES = 200


def _ok(out_name: str, **extra):
    return {"status": "success", "filename": out_name, "download_url": f"/api/download/{out_name}", **extra}


def _cleanup(paths):
    for p in paths:
        Path(p).unlink(missing_ok=True)


# ---------------------------------------------------------------- OFD

@router.post("/api/convert/ofd-to-pdf")
def ofd_to_pdf(file: UploadFile = File(...)):
    if Path(file.filename or "").suffix.lower() != ".ofd":
        raise HTTPException(status_code=400, detail="请上传 .ofd 文件")
    src = StorageManager.save_upload_file(file, "ofd_input")
    out_name = StorageManager.output_name(file.filename, "", ".pdf")
    try:
        res = OFDService.to_pdf(src, StorageManager.allocate_output_path(out_name))
    except OFDError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OFD 转换失败：{str(e)[:200]}")
    finally:
        _cleanup([src])
    return _ok(out_name, page_count=res["page_count"], seals=res["seals"])


# ---------------------------------------------------------------- 发票

def _save_invoices(files: List[UploadFile]):
    if not files:
        raise HTTPException(status_code=400, detail="请选择发票文件")
    if len(files) > MAX_INVOICES:
        raise HTTPException(status_code=400, detail=f"一次最多 {MAX_INVOICES} 张发票")
    saved = []
    for f in files:
        if Path(f.filename or "").suffix.lower() not in INVOICE_EXTS:
            _cleanup([p for p, _ in saved])
            raise HTTPException(status_code=400, detail=f"不支持的文件：{f.filename}（支持 PDF、OFD 和图片）")
        saved.append((StorageManager.save_upload_file(f, "invoice_input"), Path(f.filename).name))
    return saved


@router.post("/api/invoice/ledger")
def invoice_ledger(files: List[UploadFile] = File(...)):
    saved = _save_invoices(files)
    out_name = StorageManager.output_name("发票台账", "", ".xlsx")
    try:
        res = InvoiceService.ledger(saved, StorageManager.allocate_output_path(out_name))
    finally:
        _cleanup([p for p, _ in saved])
    return _ok(out_name, **res)


@router.post("/api/invoice/print")
def invoice_print(files: List[UploadFile] = File(...), per_page: int = Form(2), cut_lines: str = Form("yes"),
                  pages: str = Form("first")):
    saved = _save_invoices(files)
    out_name = StorageManager.output_name("发票打印", "", ".pdf")
    try:
        res = InvoiceService.print_layout(saved, StorageManager.allocate_output_path(out_name), per_page=per_page,
                                          cut_lines=cut_lines != "no", all_pages=pages == "all")
    except InvoiceError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        _cleanup([p for p, _ in saved])
    return _ok(out_name, **res)


# ---------------------------------------------------------------- 表单

@router.post("/api/pdf/form/fields")
def form_fields(file: UploadFile = File(...)):
    src = StorageManager.save_upload_file(file, "form_input")
    try:
        return FormService.list_fields(src)
    except EditError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        _cleanup([src])


@router.post("/api/pdf/form/fill")
def form_fill(file: UploadFile = File(...), values: str = Form("{}"), flatten: str = Form("no")):
    try:
        data = json.loads(values or "{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="填写内容格式不对")
    src = StorageManager.save_upload_file(file, "form_input")
    out_name = StorageManager.output_name(file.filename, "已填写", ".pdf")
    try:
        res = FormService.fill(src, StorageManager.allocate_output_path(out_name), data,
                               flatten=flatten in ("yes", "true", "1"))
    except EditError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        _cleanup([src])
    return _ok(out_name, **res)


# ---------------------------------------------------------------- 表格识别

@router.post("/api/ocr/table-to-xlsx")
def table_to_xlsx(file: UploadFile = File(...), pages: Optional[str] = Form(None)):
    from server.api.pdf_routes import parse_page_indices_str
    src = StorageManager.save_upload_file(file, "table_input")
    out_name = StorageManager.output_name(file.filename, "表格", ".xlsx")
    try:
        res = TableOCRService.to_xlsx(src, file.filename or "x.png", StorageManager.allocate_output_path(out_name),
                                      pages=parse_page_indices_str(pages) if pages else None)
    except TableError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        _cleanup([src])
    return _ok(out_name, **res)


# ---------------------------------------------------------------- 证件照

@router.post("/api/image/id-photo")
def id_photo(file: UploadFile = File(...), size: str = Form("one_inch"), background: str = Form("white"),
             layout: str = Form("single")):
    src = StorageManager.save_upload_file(file, "photo_input")
    label = "证件照排版" if layout == "sheet" else "证件照"
    out_name = StorageManager.output_name(file.filename, label, ".jpg")
    try:
        res = IdPhotoService.make(src, StorageManager.allocate_output_path(out_name), size=size,
                                  background=background, layout=layout)
    except PhotoError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        _cleanup([src])
    return _ok(out_name, **res)
