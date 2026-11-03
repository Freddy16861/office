"""
Settings Store
本地偏好设置持久化：AI 接口配置、Office 转换引擎偏好。保存在 server/data/settings.json，只存在本机。
"""

import copy
import json
import threading
from typing import Any, Dict

from server.config import DATA_DIR

SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "ai": {
        "enabled": False,
        # openai: 任何 OpenAI 兼容接口（Ollama / LM Studio / vLLM / DeepSeek / 通义等）；anthropic: Claude Messages API；
        # cli: 调用本机已登录的命令行工具（pi / codex / gemini / kimi / qwen），使用订阅额度
        "provider": "openai",
        "cli": "pi",
        "base_url": "http://127.0.0.1:11434/v1",
        "api_key": "",
        "model": "",
        "temperature": 0.3,
        "max_input_chars": 24000,
        "timeout_seconds": 180,
    },
    "converter": {
        # auto: LibreOffice → Microsoft Office → WPS 依次尝试
        "engine": "auto",
        "libreoffice_path": "",
    },
}

_lock = threading.Lock()


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def load_settings() -> Dict[str, Any]:
    with _lock:
        if not SETTINGS_FILE.exists():
            return copy.deepcopy(DEFAULT_SETTINGS)
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        return _merge(DEFAULT_SETTINGS, data)


def save_section(section: str, values: Dict[str, Any]) -> Dict[str, Any]:
    """合并更新某一节设置并落盘，未知字段忽略"""
    current = load_settings()
    if section not in current:
        raise KeyError(section)
    current[section] = _merge(current[section], values)
    with _lock:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current
