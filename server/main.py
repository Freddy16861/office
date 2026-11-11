"""
Main FastAPI Application Entry
模块化后端服务入口：生命周期管理、路由挂载、静态托管与全局异常处理
"""

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from server.config import DIST_DIR, FRONTEND_DIR
from server.storage.manager import StorageManager
from server.api import pdf_router, convert_router, ocr_router, diff_router, ai_router, system_router, doc_router, daily_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时开启后台定时垃圾回收
    StorageManager.start_background_cleaner()
    # 首次清理历史遗留过期文件
    StorageManager.clean_expired_files()
    yield


app = FastAPI(
    title="Froffice API",
    version="3.2.0",
    description="Froffice 全能办公助手 · 本地离线",
    lifespan=lifespan
)

from server.pa_hosting import PAHostingMiddleware
app.add_middleware(PAHostingMiddleware)

# 跨域支持
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 挂载业务路由（新增工具的路由放最前，避免被通配路径抢先匹配）
app.include_router(daily_router)
app.include_router(pdf_router)
app.include_router(convert_router)
app.include_router(ocr_router)
app.include_router(diff_router)
app.include_router(ai_router)
app.include_router(system_router)
app.include_router(doc_router)


@app.get("/api/health")
def health():
    return {
        "status": "healthy",
        "app": "Froffice",
        "version": "3.2.0",
        "mode": "offline",
        "features": {
            "pdf_merge": True,
            "pdf_split": True,
            "pdf_compress": True,
            "pdf_rotate": True,
            "pdf_watermark": True,
            "pdf_to_docx": True,
            "pdf_to_xlsx": True,
            "pdf_to_pptx": True,
            "pdf_to_long_image": True,
            "pdf_to_images": True,
            "images_to_pdf": True,
            "office_to_pdf": True,
            "office_encrypt": True,
            "ai_assistant": not bool(os.getenv("OFFICE_PA_KEY")),
            "doc_diff": True,
            "offline_ocr": True,
            "document_viewer": True,
            "searchable_pdf": True,
            "storage_cleaner": True,
            "ofd_to_pdf": True,
            "invoice_tools": True,
            "pdf_form_fill": True,
            "table_ocr": True,
            "id_photo": True
        }
    }


@app.get("/api/download/{filename}")
async def download_file(filename: str, inline: bool = False):
    """安全下载生成的成果文件；inline=1 时在浏览器内预览（PDF / 图片 / 比对报告）"""
    file_path = StorageManager.find_file(filename)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail="请求的文件不存在或已被系统清理回收（成果文件保留 2 小时）")
    disposition = "inline" if inline or file_path.suffix.lower() == ".html" else "attachment"
    return FileResponse(file_path, filename=file_path.name, content_disposition_type=disposition)


# 智能静态资源挂载：优先挂载 client/dist，兼容降级挂载 frontend/
if DIST_DIR.exists() and (DIST_DIR / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="frontend_dist")
elif FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend_legacy")
