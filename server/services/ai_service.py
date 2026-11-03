"""
AI Service
可配置的大模型接口：OpenAI 兼容协议（Ollama / LM Studio / vLLM / DeepSeek / 通义千问等）、Anthropic Messages 协议，
以及通过本机已登录的命令行工具使用订阅（见 ai_cli）。
配置保存在本机 settings.json；默认指向本机 Ollama，文档内容不出本机。
"""

from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from server.services import ai_cli
from server.settings_store import load_settings

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

# 内置任务：(系统提示, 用户提示模板)。{text} 为文档内容
TASKS: Dict[str, Dict[str, str]] = {
    "summarize": {
        "label": "全文摘要",
        "system": "你是严谨的中文办公助理。只依据给定文档作答，不编造文档中没有的信息。",
        "prompt": "请为下面的文档写一份结构清晰的摘要：先用一两句话概括主旨，再分条列出关键要点（不超过 8 条），最后列出文档中出现的重要数字、日期与人名/机构。\n\n文档内容：\n{text}",
    },
    "translate": {
        "label": "翻译",
        "system": "你是专业译者，译文准确、通顺，保留原文的段落与列表结构，不添加解释。",
        "prompt": "请把下面的文档翻译成{target_lang}，只输出译文。\n\n文档内容：\n{text}",
    },
    "polish": {
        "label": "润色改写",
        "system": "你是资深中文编辑，擅长公文与商务写作。",
        "prompt": "请润色下面的文字，使其更通顺、专业、简洁，保持原意和结构不变。先输出润色后的全文，再用“修改说明：”分条列出主要改动。\n\n原文：\n{text}",
    },
    "extract": {
        "label": "提取关键信息",
        "system": "你是合同与公文审阅助理。只依据给定文档作答，找不到的项写“未提及”。",
        "prompt": "请从下面的文档中提取关键信息，用表格（Markdown）列出：当事方、金额与支付方式、期限与关键日期、主要义务、违约责任、其他需要注意的风险条款。表格后用 3 条以内的话提示最值得关注的风险。\n\n文档内容：\n{text}",
    },
    "ask": {
        "label": "针对文档提问",
        "system": "你是办公助理。只依据给定文档回答问题；文档中没有答案时直接说明“文档中没有提到”。回答时尽量引用原文位置（如第几页）。",
        "prompt": "文档内容：\n{text}\n\n问题：{question}",
    },
    "custom": {
        "label": "自定义指令",
        "system": "你是办公助理，按用户指令处理给定文档。",
        "prompt": "指令：{question}\n\n文档内容：\n{text}",
    },
}


class AIError(RuntimeError):
    pass


class AIInputError(AIError):
    """配置缺失或输入不合法：用户能自己修正的问题"""


def is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in LOCAL_HOSTS or host.endswith(".local") or host.startswith("192.168.") or host.startswith("10.")


def public_config(conf: Dict[str, Any]) -> Dict[str, Any]:
    """返回给前端的配置：密钥只回传是否已设置"""
    out = dict(conf)
    key = out.pop("api_key", "") or ""
    out["has_api_key"] = bool(key)
    out["api_key_hint"] = f"••••{key[-4:]}" if len(key) >= 8 else ("已设置" if key else "")
    is_cli = conf.get("provider") == "cli"
    out["is_local"] = False if is_cli else is_local_url(conf.get("base_url", ""))
    cli_label = ai_cli.CLIS.get(conf.get("cli"), {}).get("label", "") if is_cli else ""
    out["model_label"] = " · ".join(x for x in (cli_label, conf.get("model")) if x)
    out["ready"] = bool(conf.get("enabled") and (is_cli or (conf.get("base_url") and conf.get("model"))))
    return out


class AIService:
    @staticmethod
    def config() -> Dict[str, Any]:
        return load_settings()["ai"]

    @classmethod
    def _require_ready(cls, conf: Dict[str, Any]):
        if not conf.get("enabled"):
            raise AIInputError("AI 助手尚未启用。请到「设置 → AI 接口」填写接口地址与模型并启用。")
        if conf.get("provider") == "cli":
            return  # 模型可留空，用 CLI 自己的默认模型
        if not conf.get("base_url") or not conf.get("model"):
            raise AIInputError("AI 接口地址或模型名称为空，请到「设置 → AI 接口」补全。")

    @staticmethod
    def _headers(conf: Dict[str, Any]) -> Dict[str, str]:
        key = conf.get("api_key") or ""
        if conf.get("provider") == "anthropic":
            return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        h = {"Content-Type": "application/json"}
        if key:
            h["Authorization"] = f"Bearer {key}"
        return h

    @classmethod
    def chat(cls, messages: List[Dict[str, str]], system: str = "", conf: Optional[Dict[str, Any]] = None,
             require_enabled: bool = True) -> str:
        conf = conf or cls.config()
        if require_enabled:
            cls._require_ready(conf)
        if conf.get("provider") == "cli":
            prompt = "\n\n".join(m["content"] for m in messages)
            try:
                return ai_cli.chat(conf.get("cli") or "pi", conf.get("model") or "", system, prompt,
                                   float(conf.get("timeout_seconds") or 180))
            except ai_cli.CLIError as e:
                raise AIError(str(e))
        base = conf["base_url"].rstrip("/")
        timeout = httpx.Timeout(float(conf.get("timeout_seconds") or 180), connect=10)
        try:
            if conf.get("provider") == "anthropic":
                body = {"model": conf["model"], "max_tokens": 4096, "temperature": conf.get("temperature", 0.3),
                        "messages": messages}
                if system:
                    body["system"] = system
                r = httpx.post(f"{base}/messages", json=body, headers=cls._headers(conf), timeout=timeout)
            else:
                msgs = ([{"role": "system", "content": system}] if system else []) + messages
                body = {"model": conf["model"], "messages": msgs, "temperature": conf.get("temperature", 0.3),
                        "stream": False}
                r = httpx.post(f"{base}/chat/completions", json=body, headers=cls._headers(conf), timeout=timeout)
        except httpx.ConnectError:
            raise AIError(f"连接不上 AI 接口 {base}。如果使用本机 Ollama，请确认它已启动（ollama serve）。")
        except httpx.TimeoutException:
            raise AIError("AI 接口响应超时。文档较长或模型较大时，可在设置里调大超时时间或换更小的模型。")

        if r.status_code >= 400:
            detail = r.text[:300]
            if r.status_code in (401, 403):
                raise AIError(f"AI 接口拒绝访问（{r.status_code}），请检查 API Key。{detail}")
            if r.status_code == 404:
                raise AIError(f"接口地址或模型不存在（404）。请检查地址是否以 /v1 结尾、模型名是否正确。{detail}")
            raise AIError(f"AI 接口返回错误（{r.status_code}）：{detail}")

        data = r.json()
        try:
            if conf.get("provider") == "anthropic":
                return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text").strip()
            return (data["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError):
            raise AIError(f"无法解析 AI 接口返回的内容：{str(data)[:300]}")

    @classmethod
    def list_models(cls, conf: Optional[Dict[str, Any]] = None) -> List[str]:
        conf = conf or cls.config()
        if conf.get("provider") == "cli":
            try:
                return ai_cli.list_models(conf.get("cli") or "pi")
            except ai_cli.CLIError as e:
                raise AIError(str(e))
        base = conf["base_url"].rstrip("/")
        try:
            r = httpx.get(f"{base}/models", headers=cls._headers(conf), timeout=10)
            r.raise_for_status()
            return sorted(m.get("id", "") for m in r.json().get("data", []) if m.get("id"))
        except Exception as e:
            raise AIError(f"获取模型列表失败：{e}")

    @classmethod
    def test(cls, conf: Dict[str, Any]) -> str:
        if not conf.get("model") and conf.get("provider") != "cli":
            raise AIInputError("请先填写模型名称")
        return cls.chat([{"role": "user", "content": "请只回复“连接成功”四个字。"}], conf=conf, require_enabled=False)

    @classmethod
    def run_task(cls, task: str, text: str, question: str = "", target_lang: str = "英文",
                 reply_lang: str = "zh") -> Dict[str, Any]:
        """reply_lang：界面语言为英文时传 en，回答也用英文（翻译任务按目标语言输出，不受影响）"""
        if task not in TASKS:
            raise AIInputError(f"未知任务：{task}")
        if task in ("ask", "custom") and not question.strip():
            raise AIInputError("请输入问题或指令")
        if not text.strip():
            raise AIInputError("没有从文件中读到文字。扫描件请先做 OCR，或确认文件不是空白。")
        conf = cls.config()
        cls._require_ready(conf)
        limit = int(conf.get("max_input_chars") or 24000)
        truncated = len(text) > limit
        body = text[:limit]
        spec = TASKS[task]
        prompt = spec["prompt"].format(text=body, question=question.strip(), target_lang=target_lang or "英文")
        system = spec["system"]
        if reply_lang == "en" and task != "translate":
            system += "\nWrite your entire answer in English, even if the document is in another language."
        answer = cls.chat([{"role": "user", "content": prompt}], system=system, conf=conf)
        return {
            "task": task,
            "label": spec["label"],
            "answer": answer,
            "input_chars": len(text),
            "used_chars": len(body),
            "truncated": truncated,
            "model": conf["model"] or ai_cli.CLIS.get(conf.get("cli"), {}).get("label", ""),
        }
