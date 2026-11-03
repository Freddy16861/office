# 办公助手 (Local Office Assistant) 3.0

在本机运行的离线办公助手。所有工具都在这台电脑上处理文件，不联网；AI 助手可以接本机模型（Ollama / LM Studio），也可以按需接在线接口。

---

## 怎么用

1. 双击 `start-server.bat`，浏览器会自动打开 `http://127.0.0.1:4932/`。
2. 在「工作台」拖入文件，它会按文件类型推荐工具；也可以从「全部工具」里直接选。
3. 处理完成后可以**下载**、**预览**，或者点「继续处理」把结果直接交给下一个工具（比如合并 → 压缩 → 加水印），不用先下载再上传。
4. 单文件工具一次放入多个文件时，会逐个**批量处理**。
5. 「处理记录」里能找回 2 小时内的成果文件（记录只保存在本机浏览器）。

## 全部工具（24 个）

| 分组 | 工具 |
| --- | --- |
| PDF 转出 | PDF 转 Word（可指定页码范围）、PDF 表格转 Excel、PDF 转 PPT、PDF 转图片（ZIP）、PDF 转长图、PDF 提取文字 |
| 转为 PDF | **Office 转 PDF**（Word / Excel / PPT / WPS 文档）、图片合成 PDF |
| 页面整理 | 合并（可拖动排序）、拆分、提取页面、删除页面、旋转页面（90° / 180° / 270°，可只转部分页）、压缩（三档力度）。提取、删除、旋转都可以在**页面缩略图**上点选页码 |
| 水印与印章 | 添加水印（文字、透明度、字号、角度）、去除文字水印、去除红色印章 |
| 密码与权限 | 解除编辑限制（不用原密码）、**设置打开密码**（PDF 用 AES-256，Word / Excel / PPT 用 Office 标准加密）、移除打开密码、找回打开密码 |
| 识别、比对与 AI | 文字识别 OCR（可复制、导出 Word、交给 AI）、**文档比对**（PDF / Word / Excel / PPT / 文本可以混着比，报告里统计新增、删除和修改的行数）、AI 读文档 |

### 能力边界

- **Office 转 PDF** 需要本机有转换引擎，默认按 LibreOffice → Microsoft Office → WPS 的顺序尝试，在「设置 → Office 转 PDF 引擎」里可以查看检测结果、指定优先引擎和 LibreOffice 路径。
- **找回打开密码**只尝试常见弱口令和数字组合；复杂的随机密码在数学上无法找回。WPS 云文档（WpsSecurityInfo）的密钥在金山云端，脱机解不开。
- **设置打开密码**只支持 .docx / .xlsx / .xlsm / .pptx；旧版 .doc / .xls / .ppt 请先另存为新格式。

## AI 助手

功能：全文摘要、提取关键信息（合同的当事方、金额、期限、风险）、翻译、润色改写、针对文档提问、自定义指令。回答可以复制、导出 Word，也可以接着追问。支持 PDF、Word、Excel、PPT、文本；图片和扫描件会先自动做 OCR。

### 配置 AI 接口

在「设置 → AI 接口」里配置，保存在 `server/data/settings.json`（只在本机）：

| 服务来源 | 接口协议 | 地址 | 说明 |
| --- | --- | --- | --- |
| Ollama（推荐） | OpenAI 兼容 | `http://127.0.0.1:11434/v1` | 安装 Ollama 后执行 `ollama pull qwen2.5:7b`，无需密钥，文档不出本机 |
| LM Studio | OpenAI 兼容 | `http://127.0.0.1:1234/v1` | 开启 Local Server |
| DeepSeek / 通义千问 / Kimi / OpenAI | OpenAI 兼容 | 选预设自动填写 | 需要 API Key |
| Claude | Anthropic Messages | `https://api.anthropic.com/v1` | 需要 API Key |
| 其他 | OpenAI 兼容 | 自填，一般以 `/v1` 结尾 | vLLM、Xinference、One API 等 |

步骤：选服务来源 → 点「获取模型列表」或手动填模型名 → 点「测试连接」→ 打开「启用 AI 助手」并保存。

- API Key 不会回传给浏览器，页面上只显示末 4 位。
- 地址不是本机时，设置页和 AI 页会提示“文档文字会发送到该服务”。
- 「更多设置」里可以调 temperature、单次最多读取的字数（超出部分会截掉，并在结果里提示）和超时时间。

### AI 接口（给其他程序调用）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / PUT | `/api/ai/config` | 读取 / 保存配置（`api_key` 不传表示保持不变，传空字符串表示清除） |
| POST | `/api/ai/test` | 用请求体里的配置测试连通性（不保存） |
| POST | `/api/ai/models` | 读取接口的模型列表 |
| POST | `/api/ai/run` | 表单字段：`file` 或 `text`，`task`（summarize / extract / translate / polish / ask / custom），`question`，`target_lang` |
| POST | `/api/system/export-docx` | 把 Markdown 文字（AI 回答、OCR 结果）导出为 Word |

要新增一种内置任务，在 `server/services/ai_service.py` 的 `TASKS` 里加一项，再在 `client/src/views/ai.js` 的 `TASKS` 里加一个按钮。

---

## 一键启动与停止 (Windows)

- `start-server.bat`：在后台隐藏启动服务（端口 `4932`），确认就绪后打开网页；已经在运行时直接复用，不会重复启动。
- `stop-server.bat`：只停止本项目记录的服务进程及其子进程，不影响其他程序。

| 项目 | 位置 |
| --- | --- |
| 工作台主页 | `http://127.0.0.1:4932/` |
| 健康检测 | `http://127.0.0.1:4932/api/health` |
| 本机能力（转换引擎、AI 状态） | `http://127.0.0.1:4932/api/system/capabilities` |
| 运行日志 | `.local-server/office-service.stdout.log`、`.local-server/office-service.stderr.log` |
| 临时文件 | `server/storage/temp/`（2 小时后自动清理） |
| 本地设置 | `server/data/settings.json` |

## 开发

```bash
npm install
npm run build
npm test
```

- `npm run build`：构建前端到 `client/dist`（服务直接托管这个目录）。**修改前端后要重新构建**，刷新页面即可生效。
- `npm run dev`：Vite 开发服务器 `http://127.0.0.1:3000`，`/api` 会转发到 4932 端口，需要先启动后端。
- `npm test`：运行 `test_suite.py` 里的 17 项接口测试；AI 部分使用本机模拟接口，不需要真实模型。
- 后端依赖见 `server/requirements.txt`；Office 转 PDF 的 COM 方式需要 `pywin32`（仅 Windows）。

### 目录

```
client/src/
  main.js          外壳：路由、主题、服务状态
  tools.js         全部工具的声明（分组、接受的格式、接口、参数）——新增工具主要改这里
  views/           工作台、工具页（通用）、AI 助手、处理记录、设置
  ui.js state.js   拖放、预览、文件列表；跨页面状态与处理记录
server/
  api/             路由：pdf / convert / ocr / diff / ai / system
  services/        处理逻辑；text_extract.py 统一提取各类文档的文字
  settings_store.py  本地设置读写
```
