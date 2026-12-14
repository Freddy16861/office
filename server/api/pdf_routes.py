"""
PDF API Routes (/api/pdf/*)
包含：合并、拆分、提取、删除页、旋转、加密、解密、加水印、去水印、PDF转图片、图片转PDF
"""

import os
import uuid
import zipfile
from typing import List, Optional, Set
from fastapi import APIRouter, File, UploadFile, Form, HTTPException, Query, Response
from pydantic import BaseModel, Field

from server.services.pdf_service import PDFService
from server.services.watermark_service import WatermarkService
from server.services.doc_watermark import DocWatermarkService, WatermarkError
from server.services.office_security_service import OfficeSecurityService
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/pdf", tags=["PDF Tools"])


def parse_page_indices_str(indices_str: str) -> List[int]:
    """解析诸如 '1, 3, 5-8' 的页码字符串；'2-' 表示第 2 页到最后（超出文件页数的由各工具自己忽略）"""
    pages: Set[int] = set()
    parts = [p.strip() for p in indices_str.replace("，", ",").split(",") if p.strip()]
    for p in parts:
        if p.endswith("-") and p[:-1].strip().isdigit():
            pages.update(range(int(p[:-1]), 10001))
        elif "-" in p:
            sub = p.split("-")
            if len(sub) == 2 and sub[0].isdigit() and sub[1].isdigit():
                start, end = int(sub[0]), int(sub[1])
                for i in range(min(start, end), max(start, end) + 1):
                    pages.add(i)
        elif p.isdigit():
            pages.add(int(p))
    return sorted(list(pages))


@router.post("/merge")
def merge_pdfs(files: List[UploadFile] = File(...)):
    """合并多个 PDF"""
    if len(files) < 2:
        raise HTTPException(status_code=400, detail="至少需要上传两个 PDF 文件进行合并")
    
    saved_paths = [StorageManager.save_upload_file(f, "merge_inputs") for f in files]
    out_name = StorageManager.output_name(files[0].filename, "合并", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    
    res = PDFService.merge_pdfs(saved_paths, out_path)
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "total_pages": res["total_pages"],
        "input_count": res["input_count"]
    }


@router.post("/split")
def split_pdf(file: UploadFile = File(...), mode: str = Form("single")):
    """拆分 PDF，自动压缩为 ZIP"""
    input_path = StorageManager.save_upload_file(file, "split_input")
    split_dir = StorageManager.allocate_output_path(f"split_{uuid.uuid4().hex[:8]}")
    os.makedirs(split_dir, exist_ok=True)
    
    output_files = PDFService.split_pdf(input_path, split_dir)
    
    zip_name = StorageManager.output_name(file.filename, "拆分", ".zip")
    zip_path = StorageManager.allocate_output_path(zip_name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for f in output_files:
            zipf.write(f, os.path.basename(f))
            
    return {
        "status": "success",
        "filename": zip_name,
        "download_url": f"/api/download/{zip_name}",
        "file_count": len(output_files)
    }


@router.post("/extract")
def extract_pages(file: UploadFile = File(...), pages: str = Form(...)):
    """提取指定页码"""
    input_path = StorageManager.save_upload_file(file, "extract_input")
    page_list = parse_page_indices_str(pages)
    if not page_list:
        raise HTTPException(status_code=400, detail="请提供有效的页码格式，如 1,3,5 或 1-5")
        
    out_name = StorageManager.output_name(file.filename, "提取", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    res = PDFService.extract_pages(input_path, out_path, page_list)
    
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "pages_extracted": res["extracted_pages_count"]
    }


@router.post("/delete-pages")
def delete_pages(file: UploadFile = File(...), pages: str = Form(...)):
    """删除指定页码"""
    input_path = StorageManager.save_upload_file(file, "delete_input")
    page_list = parse_page_indices_str(pages)
    if not page_list:
        raise HTTPException(status_code=400, detail="请提供有效的需删除页码")
        
    out_name = StorageManager.output_name(file.filename, "删页", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    res = PDFService.delete_pages(input_path, out_path, page_list)
    
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "remaining_pages": res["remaining_pages"]
    }


@router.post("/compress")
def compress_pdf(file: UploadFile = File(...), quality: int = Form(75)):
    """PDF 压缩瘦身"""
    input_path = StorageManager.save_upload_file(file, "compress_input")
    out_name = StorageManager.output_name(file.filename, "压缩", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    
    try:
        res = PDFService.compress_pdf(input_path, out_path, image_quality=quality)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"压缩失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "original_size": res["original_size"],
        "compressed_size": res["compressed_size"],
        "reduction_percent": res["reduction_percent"]
    }


@router.post("/rotate")
def rotate_pages(file: UploadFile = File(...), angle: int = Form(90), pages: Optional[str] = Form(None)):
    """旋转页面"""
    input_path = StorageManager.save_upload_file(file, "rotate_input")
    page_list = parse_page_indices_str(pages) if pages else None
    
    out_name = StorageManager.output_name(file.filename, "旋转", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    res = PDFService.rotate_pages(input_path, out_path, angle=angle, page_indices=page_list)
    
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "rotated_count": res["rotated_count"]
    }


@router.post("/encrypt")
def encrypt_pdf(file: UploadFile = File(...), password: str = Form(...)):
    """设置打开密码：PDF 用 AES-256，Word / Excel / PPT 用 Office 标准加密"""
    if not password:
        raise HTTPException(status_code=400, detail="密码不能为空")
    input_path = StorageManager.save_upload_file(file, "encrypt_input")
    stem, ext = os.path.splitext(file.filename or "document.pdf")
    ext = ext.lower() or ".pdf"
    out_name = StorageManager.output_name(file.filename, "已加密", ext)
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        if ext in [".docx", ".xlsx", ".xlsm", ".pptx", ".doc", ".xls", ".ppt"]:
            OfficeSecurityService.encrypt_office_password(input_path, out_path, password=password)
        else:
            PDFService.encrypt_pdf(input_path, out_path, user_pw=password)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"加密失败: {str(e)}")
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}"
    }


@router.post("/decrypt")
def decrypt_document(file: UploadFile = File(...), password: str = Form(...)):
    """永久移除已知密码（支持 PDF, Word, Excel, PPT）"""
    input_path = StorageManager.save_upload_file(file, "decrypt_input")
    base_name = os.path.splitext(file.filename)[0] if file.filename else "document"
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ".pdf"
    out_name = StorageManager.output_name(file.filename, "免密", ext)
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        if ext in [".docx", ".xlsx", ".pptx", ".xlsm", ".doc", ".xls", ".ppt"]:
            OfficeSecurityService.decrypt_office_password(input_path, out_path, password=password)
        else:
            PDFService.decrypt_pdf(input_path, out_path, password=password)
    except PermissionError:
        raise HTTPException(status_code=403, detail="密码错误，解密失败")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解密失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}"
    }


@router.post("/remove-restrictions")
def remove_restrictions(file: UploadFile = File(...)):
    """免密一键解除打印、复制与编辑限制（支持 PDF, Word, Excel, PPT）"""
    input_path = StorageManager.save_upload_file(file, "perm_clean_input")
    base_name = os.path.splitext(file.filename)[0] if file.filename else "document"
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ".pdf"
    out_name = StorageManager.output_name(file.filename, "无限制", ext)
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        if ext in [".docx", ".xlsx", ".pptx", ".xlsm"]:
            res = OfficeSecurityService.remove_office_restrictions(input_path, out_path)
        else:
            res = PDFService.remove_restrictions(input_path, out_path)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解除限制失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "message": res.get("message", "已成功解除限制"),
        "page_count": res.get("page_count", 0)
    }


@router.post("/crack-password")
def crack_password(
    file: UploadFile = File(...),
    mode: str = Form("smart"),
    hints: Optional[str] = Form(None)
):
    """离线尝试找回/破解打开密码（支持 PDF, Word, Excel, PPT）"""
    input_path = StorageManager.save_upload_file(file, "crack_input")
    base_name = os.path.splitext(file.filename)[0] if file.filename else "document"
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ".pdf"
    out_name = StorageManager.output_name(file.filename, "免密", ext)
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        if ext in [".docx", ".xlsx", ".pptx", ".xlsm", ".doc", ".xls", ".ppt"]:
            res = OfficeSecurityService.crack_office_password(input_path, out_path, mode=mode, hints=hints)
        else:
            res = PDFService.crack_password(input_path, out_path, mode=mode, hints=hints)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"破解失败: {str(e)}")
        
    return {
        "status": "success" if res["found"] else "not_found",
        "found": res["found"],
        "password": res.get("password"),
        "attempts": res.get("attempts", 0),
        "elapsed_seconds": res.get("elapsed_seconds", 0),
        "filename": out_name if res["found"] else None,
        "download_url": f"/api/download/{out_name}" if res["found"] else None,
        "message": res["message"]
    }


@router.post("/watermark/remove-stamp")
def remove_stamp(file: UploadFile = File(...)):
    """扫描件红色印章修复"""
    input_path = StorageManager.save_upload_file(file, "stamp_input")
    base_name = os.path.splitext(file.filename)[0] if file.filename else "stamp_clean"
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ".png"
    if ext not in [".jpg", ".jpeg", ".png", ".bmp"]:
        ext = ".png"
    out_name = StorageManager.output_name(file.filename, "去印章", ext)
    out_path = StorageManager.allocate_output_path(out_name)
    try:
        WatermarkService.remove_red_stamp_image(input_path, out_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"印章消除失败: {str(e)}")
        
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}"
    }


@router.post("/watermark/add")
def add_watermark(
    file: UploadFile = File(...),
    text: str = Form("内部文件 严禁外传"),
    size: int = Form(32),
    opacity: float = Form(0.25),
    angle: float = Form(45.0)
):
    """添加文字水印"""
    input_path = StorageManager.save_upload_file(file, "wm_input")
    out_name = StorageManager.output_name(file.filename, "水印", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    res = PDFService.add_watermark(input_path, out_path, text=text, font_size=size, opacity=opacity, angle=angle)
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "pages_watermarked": res["pages_watermarked"]
    }


class WatermarkRegion(BaseModel):
    """框选区域：page 从 0 开始，其余是相对页面宽高的比例"""
    page: int = Field(ge=0)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class WatermarkCleanBody(BaseModel):
    token: str
    keys: List[str] = []
    regions: List[WatermarkRegion] = []
    all_pages: bool = False


def _watermark_call(action):
    try:
        return action()
    except WatermarkError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/watermark/analyze")
def analyze_watermark(file: UploadFile = File(...)):
    """第一步：分析 PDF / Word 里像水印的对象，返回候选列表和后续操作用的 token"""
    return _watermark_call(lambda: DocWatermarkService.analyze(file))


@router.get("/watermark/session/{token}/page/{index}")
def watermark_page(token: str, index: int, keys: List[str] = Query(default=[])):
    """页面预览（去掉 keys 后的样子），也是框选用的底图"""
    data = _watermark_call(lambda: DocWatermarkService.render_page(token, index, keys))
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/watermark/clean")
def clean_watermark(body: WatermarkCleanBody):
    """第二步：删除勾选的水印对象，修补框选区域"""
    regions = [r.model_dump() for r in body.regions]
    return _watermark_call(lambda: DocWatermarkService.clean(body.token, body.keys, regions, body.all_pages))


@router.post("/to-images")
def pdf_to_images(file: UploadFile = File(...), dpi: int = Form(200)):
    """PDF 导出图片 (ZIP)"""
    input_path = StorageManager.save_upload_file(file, "pdf2img_input")
    out_dir = StorageManager.allocate_output_path(f"images_{uuid.uuid4().hex[:8]}")
    images = PDFService.pdf_to_images(input_path, out_dir, dpi=dpi)
    
    zip_name = StorageManager.output_name(file.filename, "图片", ".zip")
    zip_path = StorageManager.allocate_output_path(zip_name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for img in images:
            zipf.write(img, os.path.basename(img))
            
    return {
        "status": "success",
        "filename": zip_name,
        "download_url": f"/api/download/{zip_name}",
        "image_count": len(images)
    }


@router.post("/from-images")
def images_to_pdf(files: List[UploadFile] = File(...)):
    """多图合并为 PDF"""
    saved_images = [StorageManager.save_upload_file(f, "img2pdf_inputs") for f in files]
    out_name = StorageManager.output_name(files[0].filename, "图片合成", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    res = PDFService.images_to_pdf(saved_images, out_path)
    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "page_count": res["page_count"]
    }


@router.post("/thumbnails")
def pdf_thumbnails(file: UploadFile = File(...), max_pages: int = Form(80), width: int = Form(150)):
    """生成页面缩略图（data URL），用于在页面工具里直观选页"""
    import base64
    import pymupdf

    input_path = StorageManager.save_upload_file(file, "thumb_input")
    try:
        doc = pymupdf.open(input_path)
    except Exception:
        raise HTTPException(status_code=400, detail="无法打开该 PDF，文件可能已损坏")
    if doc.needs_pass:
        doc.close()
        raise HTTPException(status_code=403, detail="该 PDF 设置了打开密码，请先在「密码与权限」里移除密码")
    pages = []
    for i, page in enumerate(doc):
        if i >= max_pages:
            break
        zoom = width / max(page.rect.width, 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        pages.append({
            "page": i + 1,
            "rotation": page.rotation,
            "image": "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()
        })
    total = len(doc)
    doc.close()
    return {"page_count": total, "pages": pages, "truncated": total > max_pages}


# ---------------------------------------------------------------- 页面大小、页码、裁剪、涂黑、签名、编辑

from typing import Any, Dict  # noqa: E402

from server.services import pdf_edit_service as pdf_edit  # noqa: E402


def _edit_call(action):
    try:
        return action()
    except pdf_edit.EditError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _done(out_name: str, **extra):
    return {"status": "success", "filename": out_name, "download_url": f"/api/download/{out_name}", **extra}


@router.post("/resize")
def resize_pages(
    file: UploadFile = File(...),
    size: str = Form("A4"),
    orientation: str = Form("auto"),
    fit: str = Form("fit"),
    width_mm: float = Form(0),
    height_mm: float = Form(0),
    margin_mm: float = Form(0),
    pages: Optional[str] = Form(None),
):
    """把页面统一成指定纸张大小"""
    input_path = StorageManager.save_upload_file(file, "resize_input")
    out_name = StorageManager.output_name(file.filename, "调整大小", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    page_list = parse_page_indices_str(pages) if pages else None
    res = _edit_call(lambda: pdf_edit.resize_pages(
        input_path, out_path, size=size, orientation=orientation, fit=fit,
        width_mm=width_mm, height_mm=height_mm, pages=page_list, margin_mm=margin_mm))
    return _done(out_name, resized_count=res["resized_count"], size=res["size"])


@router.post("/page-numbers")
def page_numbers(
    file: UploadFile = File(...),
    position: str = Form("bottom-center"),
    format: str = Form("n"),
    start: int = Form(1),
    size: float = Form(10),
    margin_mm: float = Form(10),
    pages: Optional[str] = Form(None),
):
    """加页码"""
    input_path = StorageManager.save_upload_file(file, "pageno_input")
    out_name = StorageManager.output_name(file.filename, "页码", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    page_list = parse_page_indices_str(pages) if pages else None
    res = _edit_call(lambda: pdf_edit.add_page_numbers(
        input_path, out_path, position=position, fmt=format, start=start,
        font_size=size, margin_mm=margin_mm, pages=page_list))
    return _done(out_name, numbered_count=res["numbered_count"])


@router.post("/edit/open")
def edit_open(file: UploadFile = File(...)):
    """页面编辑器第一步：保存文件，返回 token 和每页尺寸"""
    saved = StorageManager.save_upload_file(file, "edit_input")
    return _edit_call(lambda: pdf_edit.open_session(saved, file.filename))


@router.get("/edit/{token}/page/{index}")
def edit_page(token: str, index: int, width: int = 1000):
    data = _edit_call(lambda: pdf_edit.render_page(token, index, width))
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@router.get("/edit/{token}/text/{index}")
def edit_text(token: str, index: int):
    return {"spans": _edit_call(lambda: pdf_edit.editable_text(token, index))}


@router.get("/edit/{token}/images/{index}")
def edit_images(token: str, index: int):
    return _edit_call(lambda: pdf_edit.editable_images(token, index))


@router.get("/edit/{token}/image/{index}")
def edit_image_extract(
    token: str,
    index: int,
    id: Optional[str] = Query(default=None, max_length=256, pattern=r"^\d+(?:/\d+)*$"),
    x: Optional[float] = Query(default=None, ge=0, le=1),
    y: Optional[float] = Query(default=None, ge=0, le=1),
    w: Optional[float] = Query(default=None, gt=0, le=1),
    h: Optional[float] = Query(default=None, gt=0, le=1),
    transparent: bool = False,
    kind: str = Query(default="image", pattern=r"^(image|vector|annot)$"),
    annot_xref: Optional[int] = Query(default=None, ge=1),
):
    box = {"x": x, "y": y, "w": w, "h": h} if None not in (x, y, w, h) else None
    data = _edit_call(lambda: pdf_edit.extract_editable_image(
        token, index, image_id=id, box=box, transparent=transparent, kind=kind, annot_xref=annot_xref,
    ))
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})


class ImageDeletion(BaseModel):
    page: int = Field(ge=0)
    id: str = Field(max_length=256, pattern=r"^\d+(?:/\d+)*$")


class ImageMove(BaseModel):
    page: int = Field(ge=0)
    id: str = Field(max_length=256, pattern=r"^\d+(?:/\d+)*$")
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class RegionBox(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class RegionEdit(BaseModel):
    page: int = Field(ge=0)
    parent_id: Optional[str] = Field(default=None, max_length=256, pattern=r"^\d+(?:/\d+)*$")
    annot_xref: Optional[int] = Field(default=None, ge=1)
    action: str = Field(pattern=r"^(move|delete|extract_move|extract_delete|vector_move|vector_delete|annot_move|annot_delete)$")
    src: RegionBox
    dst: Optional[RegionBox] = None
    remove_white: bool = True


class TextReplacement(BaseModel):
    page: int = Field(ge=0)
    span: int = Field(ge=0)
    text: str = Field(max_length=2000)
    x: Optional[float] = Field(default=None, ge=0, le=1)
    y: Optional[float] = Field(default=None, ge=0, le=1)
    w: Optional[float] = Field(default=None, gt=0, le=1)
    h: Optional[float] = Field(default=None, gt=0, le=1)


class EditBox(BaseModel):
    page: int = -1
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(ge=0, le=1)
    h: float = Field(ge=0, le=1)


class CropBody(BaseModel):
    token: str
    auto: bool = False
    padding_mm: float = 5
    boxes: List[EditBox] = []
    all_pages: bool = False
    pages: Optional[str] = None


class FindBody(BaseModel):
    token: str
    terms: List[str] = []
    patterns: List[str] = []
    case_sensitive: bool = False


class RedactBody(BaseModel):
    token: str
    boxes: List[EditBox] = []
    fill: str = "#000000"


class ApplyBody(BaseModel):
    token: str
    items: List[Dict[str, Any]] = []
    label: str = "edit"
    replacements: List[TextReplacement] = []
    delete_images: List[ImageDeletion] = []
    move_images: List[ImageMove] = []
    region_edits: List[RegionEdit] = []
    annotations: List[Dict[str, Any]] = []
    delete_annotations: List[Dict[str, int]] = []
    author: str = ""


def _session_out(token: str, label: str):
    src = pdf_edit.session_file(token)
    out_name = StorageManager.output_name(src.name, label, ".pdf")
    return src, out_name, StorageManager.allocate_output_path(out_name)


@router.post("/edit/crop")
def edit_crop(body: CropBody):
    """裁剪：框选范围（只用到当前页或所有页），或自动去白边"""
    def run():
        src, out_name, out_path = _session_out(body.token, "裁剪")
        page_list = parse_page_indices_str(body.pages) if body.pages else None
        boxes = [b.model_dump() for b in body.boxes]
        if body.auto:
            res = pdf_edit.crop_pages(str(src), out_path, auto=True, padding_mm=body.padding_mm, pages=page_list)
        elif body.all_pages and boxes:
            res = pdf_edit.crop_pages(str(src), out_path, box=boxes[0], pages=page_list)
        else:
            res = pdf_edit.crop_pages(str(src), out_path, boxes=boxes)
        return _done(out_name, cropped_count=res["cropped_count"])
    return _edit_call(run)


@router.post("/edit/find")
def edit_find(body: FindBody):
    """涂黑前查找关键词 / 身份证号 / 手机号等，返回位置供预览"""
    def run():
        src = pdf_edit.session_file(body.token)
        return {"matches": pdf_edit.find_sensitive(str(src), body.terms, body.patterns, body.case_sensitive)}
    return _edit_call(run)


@router.post("/edit/redact")
def edit_redact(body: RedactBody):
    """涂黑脱敏：删除框内的文字、图片和图形"""
    def run():
        src, out_name, out_path = _session_out(body.token, "涂黑")
        boxes = [b.model_dump() for b in body.boxes]
        if any(b["page"] < 0 for b in boxes):
            raise pdf_edit.EditError("涂黑区域缺少页码。")
        res = pdf_edit.redact(str(src), out_path, boxes, fill=body.fill)
        return _done(out_name, redacted_count=res["redacted_count"], page_count=res["page_count"])
    return _edit_call(run)


class RemovalPreviewSpec(BaseModel):
    replacements: List[TextReplacement] = []
    delete_images: List[ImageDeletion] = []
    move_images: List[ImageMove] = []
    region_edits: List[RegionEdit] = []
    delete_annotations: List[Dict[str, int]] = []


@router.get("/edit/{token}/page/{index}/without")
def edit_page_without(token: str, index: int, width: int = 1000, spec: str = "{}"):
    """编辑预览底图：按保存时同一套删除逻辑去掉已移动/删除的对象后渲染（只读，不改会话文件）"""
    try:
        parsed = RemovalPreviewSpec.model_validate_json(spec)
    except ValueError:
        raise HTTPException(status_code=400, detail="预览参数无效。")
    data = _edit_call(lambda: pdf_edit.render_removal_preview(token, index, width, parsed.model_dump()))
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@router.post("/edit/apply")
def edit_apply(body: ApplyBody):
    """签名 / 编辑：写入文字、图片、方框、高亮、涂白、直线"""
    label = {"sign": "签名", "edit": "编辑", "stamp": "盖章"}.get(body.label, "编辑")

    def run():
        src, out_name, out_path = _session_out(body.token, label)
        items = [dict(it) for it in body.items]
        for it in items:  # 骑缝章的页码范围可以写成「1-5」
            if it.get("type") == "seam" and isinstance(it.get("pages"), str):
                it["pages"] = parse_page_indices_str(it["pages"]) if it["pages"].strip() else None
        res = pdf_edit.apply_items(
            str(src), out_path, items, [r.model_dump() for r in body.replacements],
            annotations=body.annotations, delete_annotations=body.delete_annotations,
            delete_images=[image.model_dump() for image in body.delete_images],
            move_images=[image.model_dump() for image in body.move_images],
            region_edits=[region.model_dump() for region in body.region_edits],
            author=body.author,
        )
        return _done(out_name, item_count=res["item_count"], page_count=res["page_count"])
    return _edit_call(run)


@router.post("/header-footer")
def header_footer(
    file: UploadFile = File(...),
    header_left: str = Form(""),
    header_center: str = Form(""),
    header_right: str = Form(""),
    footer_left: str = Form(""),
    footer_center: str = Form(""),
    footer_right: str = Form(""),
    size: float = Form(9),
    margin_mm: float = Form(10),
    start: int = Form(1),
    divider: str = Form("none"),
    pages: Optional[str] = Form(None),
):
    """页眉页脚：左中右文字，支持 {page} {total} {date} {date_cn} {file}"""
    input_path = StorageManager.save_upload_file(file, "hf_input")
    out_name = StorageManager.output_name(file.filename, "页眉页脚", ".pdf")
    out_path = StorageManager.allocate_output_path(out_name)
    page_list = parse_page_indices_str(pages) if pages else None
    texts = dict(header_left=header_left, header_center=header_center, header_right=header_right,
                 footer_left=footer_left, footer_center=footer_center, footer_right=footer_right)
    res = _edit_call(lambda: pdf_edit.add_header_footer(
        input_path, out_path, texts, font_size=size, margin_mm=margin_mm, pages=page_list,
        start=start, filename=file.filename or "", divider=divider))
    return _done(out_name, page_count=res["page_count"])


class TokenBody(BaseModel):
    token: str


class AnnotateBody(BaseModel):
    token: str
    items: List[Dict[str, Any]] = []
    delete: List[Dict[str, int]] = []
    author: str = ""


@router.post("/edit/annots")
def edit_annots(body: TokenBody):
    """列出文件里已有的批注"""
    return _edit_call(lambda: {"annots": pdf_edit.list_annotations(str(pdf_edit.session_file(body.token)))})


@router.post("/edit/annotate")
def edit_annotate(body: AnnotateBody):
    """添加 / 删除批注（PDF 标准注释）"""
    def run():
        src, out_name, out_path = _session_out(body.token, "批注")
        res = pdf_edit.annotate(str(src), out_path, body.items, body.delete, body.author)
        return _done(out_name, added=res["added"], removed=res["removed"])
    return _edit_call(run)
