"""
Document API Routes (/api/doc/*)
打开文档后在阅读器里直接操作：页面渲染、旋转 / 删除 / 排序 / 插入、撤销重做、识别文字、用处理结果替换当前文档。
"""

from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from server.services.doc_session import DocError, DocSession
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/doc", tags=["Documents"])


def _open(doc_id: str) -> DocSession:
    try:
        return DocSession(doc_id)
    except DocError as e:
        raise HTTPException(status_code=404, detail=str(e))


def _run(doc_id: str, fn):
    """同一文档的修改串行执行，错误转成可读提示"""
    with DocSession.lock(doc_id):
        s = _open(doc_id)
        try:
            result = fn(s)
        except DocError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return s, result


@router.post("/open")
def open_document(file: UploadFile = File(...)):
    """打开一个文档（PDF / Office / 图片 / 文本），返回文档信息"""
    path = StorageManager.save_upload_file(file, "doc_upload")
    name = file.filename or "文档"
    converted = None
    try:
        if Path(name).suffix.lower() == ".ofd":
            # OFD 先转成 PDF，之后按 PDF 编辑、下载
            from server.services.ofd_service import OFDService, OFDError
            converted = Path(path).with_suffix(".pdf")
            try:
                OFDService.to_pdf(path, str(converted))
            except OFDError as e:
                raise HTTPException(status_code=400, detail=str(e))
            s = DocSession.create(converted, Path(name).stem + ".pdf")
        else:
            s = DocSession.create(Path(path), name)
    finally:
        Path(path).unlink(missing_ok=True)
        if converted:
            converted.unlink(missing_ok=True)
    return s.info()


class OpenOutputBody(BaseModel):
    filename: str


@router.post("/open-output")
def open_output(body: OpenOutputBody):
    """把某个处理结果作为新文档打开"""
    src = StorageManager.find_file(body.filename)
    if not src:
        raise HTTPException(status_code=404, detail="结果文件已被清理（保留 2 小时），请重新处理")
    return DocSession.create(src, src.name).info()


@router.get("/{doc_id}")
def doc_info(doc_id: str):
    return _open(doc_id).info()


@router.get("/{doc_id}/page/{index}")
def doc_page(doc_id: str, index: int, w: int = 900, v: str = ""):
    """渲染第 index 页（从 0 开始）为 JPEG；v 是版本号，只用于让浏览器缓存失效"""
    s = _open(doc_id)
    try:
        data = s.render_page(index, w)
    except DocError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{doc_id}/file")
def doc_file(doc_id: str, inline: bool = False):
    """当前版本的文件（下载保存用原文件名）"""
    s = _open(doc_id)
    name = s.meta["name"]
    return FileResponse(s.current_path, filename=name, content_disposition_type="inline" if inline else "attachment")


class PagesBody(BaseModel):
    op: str
    pages: List[int] = []
    angle: int = 90
    order: Optional[List[int]] = None
    at: Optional[int] = None


@router.post("/{doc_id}/pages")
def doc_pages(doc_id: str, body: PagesBody):
    """页面编辑：rotate / delete / move / duplicate / insert-blank（页码从 1 开始）"""
    if body.angle not in (90, 180, 270):
        raise HTTPException(status_code=400, detail="旋转角度只能是 90 / 180 / 270")
    s, label = _run(doc_id, lambda s: s.edit_pages(body.op, body.pages, body.angle, body.order, at=body.at))
    return {**s.info(), "message": label}


@router.post("/{doc_id}/insert")
def doc_insert(doc_id: str, file: UploadFile = File(...), at: Optional[int] = Form(None)):
    """在第 at 页之后插入另一个 PDF 或图片（at=0 插到最前，留空插到最后）"""
    path = Path(StorageManager.save_upload_file(file, "doc_insert"))
    try:
        s, label = _run(doc_id, lambda s: s.edit_pages("insert", [], insert_path=path, at=at))
    finally:
        path.unlink(missing_ok=True)
    return {**s.info(), "message": label}


@router.post("/{doc_id}/extract")
def doc_extract(doc_id: str, body: PagesBody):
    """把选中的页另存为新 PDF（当前文档不变）"""
    s = _open(doc_id)
    out_name = StorageManager.output_name(s.meta["name"], f"第{_pages_label(body.pages)}页", ".pdf")
    out_path = Path(StorageManager.allocate_output_path(out_name))
    try:
        count = s.extract_pages(body.pages, out_path)
    except DocError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "success", "filename": out_name, "download_url": f"/api/download/{out_name}", "page_count": count}


def _pages_label(pages: List[int]) -> str:
    ps = sorted(set(pages))
    if not ps:
        return ""
    if len(ps) == 1:
        return str(ps[0])
    if ps == list(range(ps[0], ps[-1] + 1)):
        return f"{ps[0]}-{ps[-1]}"
    return f"{ps[0]}等{len(ps)}"


@router.post("/{doc_id}/undo")
def doc_undo(doc_id: str):
    s, _ = _run(doc_id, lambda s: s.undo())
    return s.info()


@router.post("/{doc_id}/redo")
def doc_redo(doc_id: str):
    s, _ = _run(doc_id, lambda s: s.redo())
    return s.info()


class ApplyBody(BaseModel):
    filename: str
    tool: str = ""  # 产生结果的工具 id，用于撤销 / 重做时显示


@router.post("/{doc_id}/apply")
def doc_apply(doc_id: str, body: ApplyBody):
    """用某个工具的处理结果（同类型文件）替换当前文档，可撤销"""
    src = StorageManager.find_file(body.filename)
    if not src:
        raise HTTPException(status_code=404, detail="结果文件已被清理，请重新处理")
    s, _ = _run(doc_id, lambda s: s.replace_with(src, {"key": "apply", "vars": {"tool": body.tool[:40]}}))
    return s.info()


class PasswordBody(BaseModel):
    password: str


@router.post("/{doc_id}/unlock")
def doc_unlock(doc_id: str, body: PasswordBody):
    s, _ = _run(doc_id, lambda s: s.unlock(body.password))
    return s.info()


@router.get("/{doc_id}/text")
def doc_text(doc_id: str, ocr: bool = False):
    """逐页文字；ocr=1 时对没有文字层的扫描页做识别"""
    s = _open(doc_id)
    try:
        return s.page_texts(ocr=ocr)
    except (DocError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{doc_id}/ocr")
def doc_ocr(doc_id: str):
    """给扫描件加可搜索文字层（作为新版本，可撤销）"""
    s, res = _run(doc_id, lambda s: s.make_searchable())
    msg = {"key": "ocrDone", "vars": {"pages": res["pages_recognized"], "chars": res["char_count"],
                                      "straightened": res.get("pages_straightened", 0)}}
    return {**s.info(), "message": msg}
