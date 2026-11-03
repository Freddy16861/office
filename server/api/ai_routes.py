"""
AI API Routes (/api/ai/*)
AI 接口配置、连通性测试、模型列表、文档智能处理与结果导出 Word
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from server.services import ai_cli
from server.services.ai_service import AIError, AIInputError, AIService, TASKS, public_config
from server.services.text_extract import extract_text
from server.settings_store import load_settings, save_section
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/ai", tags=["AI Assistant"])


class AIConfigIn(BaseModel):
    enabled: Optional[bool] = None
    provider: Optional[str] = None
    cli: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None  # 为 None 时保留原密钥；空字符串表示清除
    model: Optional[str] = None
    temperature: Optional[float] = None
    max_input_chars: Optional[int] = None
    timeout_seconds: Optional[int] = None


def _merged(payload: AIConfigIn) -> Dict[str, Any]:
    values = {k: v for k, v in payload.model_dump().items() if v is not None}
    if values.get("provider") and values["provider"] not in ("openai", "anthropic", "cli"):
        raise HTTPException(status_code=400, detail="provider 只能是 openai（OpenAI 兼容）、anthropic 或 cli（本机命令行订阅）")
    if values.get("cli") and values["cli"] not in ai_cli.CLIS:
        raise HTTPException(status_code=400, detail=f"cli 只能是 {' / '.join(ai_cli.CLIS)}")
    conf = dict(load_settings()["ai"])
    conf.update(values)
    return conf


@router.get("/config")
def get_config():
    return {"config": public_config(AIService.config()), "tasks": {k: v["label"] for k, v in TASKS.items()},
            "clis": ai_cli.detect()}


@router.put("/config")
def put_config(payload: AIConfigIn):
    conf = _merged(payload)
    saved = save_section("ai", {k: conf[k] for k in conf})
    return {"status": "success", "config": public_config(saved["ai"])}


@router.post("/test")
async def test_config(payload: AIConfigIn):
    """用表单里尚未保存的配置测试连通性"""
    try:
        reply = await run_in_threadpool(AIService.test, _merged(payload))
    except AIInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"status": "success", "reply": reply}


@router.post("/models")
async def list_models(payload: AIConfigIn):
    try:
        models = await run_in_threadpool(AIService.list_models, _merged(payload))
    except AIInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"models": models}


@router.post("/run")
async def run_task(
    file: Optional[UploadFile] = File(None),
    text: str = Form(""),
    task: str = Form("summarize"),
    question: str = Form(""),
    target_lang: str = Form("英文"),
    reply_lang: str = Form("zh"),
):
    """对上传的文档（或直接粘贴的文字）执行 AI 任务"""
    source = text
    if file is not None and file.filename:
        path = StorageManager.save_upload_file(file, "ai_input")
        try:
            source = await run_in_threadpool(extract_text, path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    try:
        return await run_in_threadpool(AIService.run_task, task, source, question, target_lang, reply_lang)
    except AIInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AIError as e:
        raise HTTPException(status_code=502, detail=str(e))
