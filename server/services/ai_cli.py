"""
AI CLI Bridge
通过本机已登录的命令行工具调用大模型，从而使用各家的订阅额度（pi / Codex / Gemini CLI / Kimi CLI / Qwen Code）。
登录与令牌续期都交给 CLI 自己处理，本程序不接触任何令牌；只把提示词交给 CLI，读取它的回答。
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

# 每个 CLI：显示名、可执行文件名、登录方式说明。参数拼装见 _build_args
CLIS: Dict[str, Dict[str, str]] = {
    "pi": {"label": "pi", "exe": "pi", "login": "在终端运行 pi，输入 /login 选择订阅（ChatGPT、Copilot、Gemini 等）登录"},
    "codex": {"label": "Codex CLI", "exe": "codex", "login": "在终端运行 codex login，用 ChatGPT 账号登录"},
    "gemini": {"label": "Gemini CLI", "exe": "gemini", "login": "在终端运行 gemini，选择用 Google 账号登录"},
    "kimi": {"label": "Kimi CLI", "exe": "kimi", "login": "在终端运行 kimi login，用 Kimi 账号登录"},
    "qwen": {"label": "Qwen Code", "exe": "qwen", "login": "在终端运行 qwen，配置阿里云百炼 Coding Plan 或 API Key"},
}

# npm 全局命令在 Windows 上是 .cmd 包装脚本；直接用 node 运行其中的 js 入口，避免 cmd.exe 改写参数
_NPM_SHIM_JS = re.compile(r'"%dp0%\\([^"]+\.(?:js|mjs|cjs))"', re.IGNORECASE)


class CLIError(RuntimeError):
    pass


def _resolve(cli: str) -> Optional[List[str]]:
    """返回可直接交给 subprocess 的命令前缀；未安装返回 None"""
    exe = CLIS[cli]["exe"]
    path = shutil.which(exe)
    if not path:
        return None
    if os.name == "nt" and path.lower().endswith((".cmd", ".bat")):
        shim = Path(path)
        m = _NPM_SHIM_JS.search(shim.read_text(encoding="utf-8", errors="ignore"))
        if m:
            js = shim.parent / m.group(1)
            local_node = shim.parent / "node.exe"
            node = str(local_node) if local_node.exists() else shutil.which("node")
            if node and js.exists():
                return [node, str(js)]
    return [path]


def detect() -> Dict[str, Dict[str, Any]]:
    out = {}
    for key, spec in CLIS.items():
        cmd = _resolve(key)
        out[key] = {"label": spec["label"], "installed": bool(cmd), "login": spec["login"]}
    return out


def _build_args(cli: str, model: str, system: str, prompt_file: Path, prompt: str):
    """返回 (参数列表, 标准输入文本, 最终回答所在文件或 None)"""
    if cli == "pi":
        # 关闭工具、会话、技能与项目上下文，只做一问一答；文档以附件文件传入（pi 的管道输入不稳定）
        args = ["-p", "--no-tools", "--no-session", "--no-skills", "--no-context-files",
                "--no-prompt-templates", "--no-mcp", "--thinking", "off"]
        if model:
            args += ["--model", model]
        if system:
            args += ["--system-prompt", system]
        return args + [f"@{prompt_file}"], None, None
    full = f"{system}\n\n{prompt}" if system else prompt
    if cli == "codex":
        answer = prompt_file.with_name("answer.txt")
        args = ["exec", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never",
                "--output-last-message", str(answer)]
        if model:
            args += ["-m", model]
        return args + ["-"], full, answer
    if cli == "gemini":
        args = ["-o", "text"] + (["-m", model] if model else [])
        return args + ["-p", "请处理下面标准输入中的内容，只输出结果。"], full, None
    if cli == "kimi":
        return ["--quiet"] + (["-m", model] if model else []), full, None
    if cli == "qwen":
        args = ["-o", "text"] + (["-m", model] if model else [])
        return args + ["-p", "请处理下面标准输入中的内容，只输出结果。"], full, None
    raise CLIError(f"不支持的命令行工具：{cli}")


def _run(cmd: List[str], cwd: str, timeout: float, stdin: Optional[str] = None) -> subprocess.CompletedProcess:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.run(cmd, cwd=cwd, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                          capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=flags)


def chat(cli: str, model: str, system: str, prompt: str, timeout: float) -> str:
    if cli not in CLIS:
        raise CLIError(f"不支持的命令行工具：{cli}")
    base = _resolve(cli)
    spec = CLIS[cli]
    if not base:
        raise CLIError(f"没有找到 {spec['label']}（命令 {spec['exe']}）。请先安装，并{spec['login']}。")
    # 在空的临时目录里运行，CLI 读不到任何项目文件
    with tempfile.TemporaryDirectory(prefix="froffice-ai-") as work:
        prompt_file = Path(work) / "prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")
        args, stdin, answer_file = _build_args(cli, model, system, prompt_file, prompt)
        try:
            r = _run(base + args, work, timeout, stdin)
        except subprocess.TimeoutExpired:
            raise CLIError(f"{spec['label']} 响应超时。文档较长时可在设置里调大超时时间。")
        except OSError as e:
            raise CLIError(f"无法启动 {spec['label']}：{e}")
        if r.returncode != 0:
            detail = (r.stderr or r.stdout or "").strip()[-400:]
            raise CLIError(f"{spec['label']} 运行失败（退出码 {r.returncode}）。如果还没登录，请{spec['login']}。{detail}")
        text = answer_file.read_text(encoding="utf-8", errors="replace") if answer_file and answer_file.exists() else r.stdout
    text = text.strip()
    if not text:
        raise CLIError(f"{spec['label']} 没有返回内容。{(r.stderr or '').strip()[-300:]}")
    return text


def list_models(cli: str, timeout: float = 30) -> List[str]:
    """目前只有 pi 能列出已登录订阅下可用的模型"""
    if cli != "pi":
        raise CLIError(f"{CLIS.get(cli, {}).get('label', cli)} 不支持列出模型，请手动填写，或留空使用它的默认模型。")
    base = _resolve(cli)
    if not base:
        raise CLIError("没有找到 pi，请先安装（npm i -g @earendil-works/pi-coding-agent）。")
    try:
        r = _run(base + ["--list-models"], tempfile.gettempdir(), timeout)
    except subprocess.TimeoutExpired:
        raise CLIError("pi 列出模型超时")
    models = []
    for line in r.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            models.append(f"{parts[0]}/{parts[1]}")
    if not models:
        raise CLIError(f"pi 没有可用的模型，请先在终端运行 pi 并用 /login 登录订阅。{(r.stderr or '').strip()[-200:]}")
    return models
