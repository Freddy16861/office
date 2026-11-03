"""
System API Routes (/api/system/*)
本机能力检测（转换引擎、AI 状态）与转换引擎偏好设置
"""

import re
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from server.services.ai_service import AIService, public_config
from server.services.office_convert_service import OfficeConvertService
from server.settings_store import save_section
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/system", tags=["System"])


class ExportIn(BaseModel):
    title: str = "处理结果"
    content: str


class ConverterIn(BaseModel):
    engine: Optional[str] = None
    libreoffice_path: Optional[str] = None


@router.get("/capabilities")
async def capabilities():
    engines = await run_in_threadpool(OfficeConvertService.detect_engines)
    ai = public_config(AIService.config())
    return {
        "converter": engines,
        "office_to_pdf": any(engines[k]["available"] for k in ("libreoffice", "msoffice", "wps")),
        "ai": {"enabled": ai["enabled"], "ready": bool(ai["enabled"] and ai["model"] and ai["base_url"]),
               "model": ai["model"], "is_local": ai["is_local"]},
    }


@router.put("/converter")
def put_converter(payload: ConverterIn):
    values = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "engine" in values and values["engine"] not in ("auto", "libreoffice", "msoffice", "wps"):
        raise HTTPException(status_code=400, detail="engine 只能是 auto / libreoffice / msoffice / wps")
    save_section("converter", values)
    return {"status": "success", "converter": OfficeConvertService.detect_engines()}


@router.post("/export-docx")
def export_docx(payload: ExportIn):
    """把文字结果（AI 回答、OCR 文字）导出为 Word，保留 Markdown 标题、列表与表格的基本结构"""
    from docx import Document

    doc = Document()
    doc.add_heading(payload.title, level=1)
    table_rows = []

    def flush_table():
        rows = [r for r in table_rows if not re.fullmatch(r"\|?[\s:\-|]+\|?", r)]
        table_rows.clear()
        if not rows:
            return
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
        width = max(len(r) for r in cells)
        t = doc.add_table(rows=len(cells), cols=width)
        t.style = "Table Grid"
        for i, row in enumerate(cells):
            for j, val in enumerate(row):
                t.cell(i, j).text = val.replace("**", "")

    for line in payload.content.splitlines():
        s = line.strip()
        if s.startswith("|"):
            table_rows.append(s)
            continue
        flush_table()
        if not s:
            continue
        clean = s.replace("**", "")
        if m := re.match(r"^(#{1,4})\s+(.*)", clean):
            doc.add_heading(m.group(2), level=min(len(m.group(1)) + 1, 4))
        elif re.match(r"^[-*•]\s+", clean):
            doc.add_paragraph(re.sub(r"^[-*•]\s+", "", clean), style="List Bullet")
        elif re.match(r"^\d+[.、)]\s*", clean):
            doc.add_paragraph(re.sub(r"^\d+[.、)]\s*", "", clean), style="List Number")
        else:
            doc.add_paragraph(clean)
    flush_table()

    safe = re.sub(r'[\\/:*?"<>|]+', "_", payload.title)[:40] or "处理结果"
    out_name = f"{safe}_{uuid.uuid4().hex[:6]}.docx"
    doc.save(StorageManager.allocate_output_path(out_name))
    return {"status": "success", "filename": out_name, "download_url": f"/api/download/{out_name}"}
