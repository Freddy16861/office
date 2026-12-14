# Froffice 3.2

[English](README.md)

**全能办公助手 · 本地离线·文件不出本机**

在本机运行的离线办公助手。所有工具都在这台电脑上处理文件，不联网；AI 助手可以接本机模型（Ollama / LM Studio），也可以按需接在线接口。界面有英文和简体中文两种语言。

---

## 怎么用

首次克隆或在另一台电脑使用时，先完成下面的「安装与更新」。Git 不包含 Python 环境、npm 依赖、构建产物和 OCR 模型，每台电脑都要各自准备一次。

1. 双击 `start-server.bat`，浏览器会自动打开 `http://127.0.0.1:4932/`。
   Ubuntu 或终端启动使用 `npm start`，然后打开同一地址；在终端按 Ctrl+C 停止。
2. 在「工作台」拖入一个文件，它会直接在**阅读器**里打开：
   - 上方功能区按文件类型给出能做的事（PDF：页面 / 编辑与签名 / 转换 / 识别与 AI / 保护与水印；图片、Word、Excel、PPT 各有自己的一组）；
   - 左侧缩略图可以点选页（Ctrl / Shift 多选）、拖动调整顺序，按 Delete 删除；鼠标移到页面上也有旋转、删除按钮；
   - 旋转、删页、排序、插入文件、复制页立即生效，**Ctrl+Z 撤销、Ctrl+Y 重做**，右上角下载修改后的文件；
   - 转 Word、压缩、加水印等在右侧面板设置后执行，结果可以「打开」继续处理，压缩 / 水印这类结果还能「替换当前文档」（同样可撤销）。
3. 一次拖入多个文件时，可以合并成一个 PDF、图片合成 PDF、两份文件比对、做发票台账或发票拼版打印，或逐个打开。
4. 「最近打开」保留 24 小时；「全部工具」里仍可以直接用单个工具批量处理多个文件。
5. 「处理记录」里能找回 2 小时内的成果文件（记录只保存在本机浏览器）。

### 扫描件和拍照件

- 打开扫描件时阅读器会提示「这是扫描件」，点**识别文字**会给 PDF 加上隐藏文字层：外观不变，下载后可以选择、复制、搜索文字。
- **转 Word** 默认「自动判断」：扫描件会先识别再生成可编辑的 Word（保留标题居中、落款右对齐、段落缩进），不会再只得到一张图片。
- 识别使用 PP-OCRv5，并做了两件事：用红色通道识别，**盖在文字上的红章不影响识字**；自动判断页面方向，**横躺、倒置的扫描页会先摆正**再识别。
- 「提取文字」、文档比对、AI 助手遇到扫描页都会自动识别。

## 全部工具（40 个）

| 分组 | 工具 |
| --- | --- |
| PDF 转出 | PDF 转 Word（可指定页码范围）、PDF 表格转 Excel、PDF 转 PPT、PDF 转图片（ZIP）、PDF 转长图、PDF 提取文字 |
| 转为 PDF | **Office 转 PDF**（Word / Excel / PPT / WPS 文档）、图片合成 PDF、**OFD 转 PDF**（电子发票、公文；保留文字、线条、图片和电子印章外观） |
| 页面整理 | 合并（可拖动排序）、拆分、提取页面、删除页面、旋转页面（90° / 180° / 270°，可只转部分页）、**调整页面大小**（A4 / A3 / A5 / B5 / Letter / Legal / 自定义，等比缩放居中、拉伸铺满或不缩放）、**裁剪页面**（框选保留范围，或自动去白边）、压缩（三档力度）。提取、删除、旋转、调整大小都可以在**页面缩略图**上点选页码 |
| 编辑与签名 | **编辑 PDF**（加文字、图片、方框、高亮、直线，涂白遮盖）、**签名**（鼠标手写或上传签名图片并自动去白底，可加日期、每页都签）、**盖章**（上传印章扫描图，自动只留红色印迹；可加**骑缝章**）、**批注**（高亮、下划线、删除线、方框、便签，可写批注意见和批注人，也能删除已有批注）、**页眉页脚**（左中右文字，支持 `{page}` `{total}` `{date}` `{date_cn}` `{file}`，可加分隔线）、**添加页码**（6 个位置、7 种格式，可跳过封面、指定起始页码）、**填写 PDF 表单**（列出文本框、复选框、单选、下拉框直接填，可锁定不能再改） |
| 水印与印章 | 添加水印（文字、透明度、字号、角度）、去除水印（PDF、Word 自动找出水印对象，确认后删除；扫描件框选修补）、去除红色印章 |
| 密码与权限 | 解除编辑限制（不用原密码）、**设置打开密码**（PDF 用 AES-256，Word / Excel / PPT 用 Office 标准加密）、移除打开密码、找回打开密码、**涂黑脱敏**（按关键词、身份证号、手机号、邮箱、银行卡号查找，或手动框选） |
| 识别、比对与 AI | 文字识别 OCR（可复制、导出 Word、交给 AI）、**扫描件转可搜索 PDF**、**文档比对**（PDF / Word / Excel / PPT / 文本可以混着比，报告里统计新增、删除和修改的行数）、**扫描件表格转 Excel**（按框线还原行列和合并单元格，无框线表格按对齐切列）、AI 读文档 |
| 票据与证件照 | **发票台账**（批量读取 PDF / OFD / 扫描件发票的号码、日期、金额、税额、购销方，导出 Excel，标出重复发票）、**发票拼版打印**（A4 每页 1~4 张，带裁切线）、**证件照**（白 / 蓝 / 红 / 浅灰底，一寸、小一寸、二寸、小二寸，可排 6 寸相纸） |

### 能力边界

- **去除水印**不需要显卡和模型。单独存放的水印对象（文字、图片、图层、批注）直接从文件里删除，正文不受影响；重复出现的普通图片只列出、不默认勾选，因为它可能是页眉 Logo。扫描件需要手动框选，水印下的深色文字和 OCR 文字层会保留，框内比文字浅的内容会变成纸色。框选位置不在图片上时，那一页会转成图片。转成曲线的水印识别不到，只能框选。Word 里印在图片上的水印暂不支持；`.doc` / `.wps` / `.rtf` 需要本机装有 Microsoft Word，结果保存为 `.docx`。
- **Office 转 PDF** 需要本机有转换引擎，默认按 LibreOffice → Microsoft Office → WPS 的顺序尝试，在「设置 → Office 转 PDF 引擎」里可以查看检测结果、指定优先引擎和 LibreOffice 路径。
- **找回打开密码**只尝试常见弱口令和数字组合；复杂的随机密码在数学上无法找回。WPS 云文档（WpsSecurityInfo）的密钥在金山云端，脱机解不开。
- **设置打开密码**只支持 .docx / .xlsx / .xlsm / .pptx；旧版 .doc / .xls / .ppt 请先另存为新格式。
- **编辑 PDF / 签名**是在页面上新加内容，不能改动原有文字；要改一句话，先用「涂白」盖住，再在上面写新文字。涂白只是遮盖，原文字仍在文件里，要彻底删除请用「涂黑脱敏」。加的文字使用内嵌中文字体，只保留用到的字，文件不会明显变大。
- **涂黑脱敏**会把框内的文字、图片像素和线条从文件里真正删除，同时清空作者等文档属性，无法恢复。查找只能找到有文字层的内容；扫描件请先「识别文字」，或直接手动框选。
- **调整页面大小**会把每页内容作为一个整体缩放，页面上原有的批注、表单和链接不会保留。**裁剪**只改变页面显示范围，框外内容仍在文件里；需要彻底去除时请用「涂黑脱敏」。
- 页码范围可以写 `2-`，表示从第 2 页到最后一页。
- **OFD** 在工作台拖入后直接按 PDF 打开（之后的编辑、下载都是 PDF）。电子印章只画出印章外观，**不做验签**；文字优先用 OFD 内嵌字体，缺字时用内置中文字体，字形可能与原件略有不同。渐变、裁剪区等少见特性会被忽略。
- **发票台账**靠关键词和格式识别字段，常见的全电发票、增值税电子发票都能读；OFD 发票带原始 XML 时优先用 XML 里的数据。扫描件和照片走 OCR，表格「备注」里会提示核对；识别不到的字段也会标出。重复按「发票代码 + 号码」判断，合计只算不重复、读取成功的发票。
- **填写 PDF 表单**只适用于带表单域的 PDF；普通 PDF 请用「编辑 PDF」加文字。「锁定」会把填写内容画进页面并去掉表单域；「保留可填写」时中文内容由阅读器打开时重新生成外观，个别阅读器显示可能不同。
- **扫描件表格转 Excel**对有清晰框线的表格最准；无框线表格按文字对齐切列，列很挤时可能需要手动调整。PDF 有文字层时直接用文字层，不经过 OCR。一次最多 50 页。
- **证件照**用本机人脸检测和抠图（不联网、不需要模型），纯色背景效果最好；复杂背景或碎发边缘可能残留少量原背景。找不到人脸时会提示换一张正面照片。输出 300 dpi JPG，打印尺寸准确。
- **盖章**使用的是印章图片，只是外观，不等于有法律效力的数字签名；请只使用本单位授权的印章。印章图片最好是盖在白纸上的扫描件或正面照片，勾选「只保留红色印迹」后白底和黑字会被去掉。**骑缝章**按页数把印章竖着切开，每页边缘贴一条（默认右边缘、直径 40 毫米），页数很多时每条会很窄。
- **批注**是 PDF 标准注释，在 Adobe、WPS、浏览器等阅读器里都能看到、回复和删除；高亮、下划线、删除线只标框住的字，框里没有文字（如扫描件）时标整个框。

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
| 订阅（本机命令行工具） | 本机命令行（订阅） | 不用填 | 调用本机已登录的 pi / Codex CLI / Gemini CLI / Kimi CLI / Qwen Code，用订阅额度，不需要 API Key |

用订阅时，先在终端里登录对应工具：`pi` 里输入 `/login`、`codex login`、`gemini`、`kimi login`、`qwen`。模型可留空用工具的默认模型；pi 可以点「获取模型列表」列出已登录订阅下的模型。程序在一个空的临时目录里调用工具，并关闭它的读写文件等工具能力，只做一问一答；令牌由工具自己保管，本程序不接触。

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

### 文档阅读器接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/doc/open` | 上传并打开文档，返回 `id`、页数、每页尺寸、是否扫描件 / 加密 |
| POST | `/api/doc/open-output` | 把某个处理结果作为新文档打开 |
| GET | `/api/doc/{id}/page/{n}?w=900` | 第 n 页（从 0 开始）渲染成 JPEG |
| POST | `/api/doc/{id}/pages` | `op`：rotate / delete / move / duplicate / insert-blank，页码从 1 开始 |
| POST | `/api/doc/{id}/insert` | 在第 `at` 页后插入 PDF 或图片 |
| POST | `/api/doc/{id}/undo`、`/redo` | 撤销 / 重做 |
| POST | `/api/doc/{id}/apply` | 用处理结果替换当前文档（新版本，可撤销） |
| POST | `/api/doc/{id}/ocr` | 扫描件加文字层（自动摆正方向） |
| GET | `/api/doc/{id}/text` | 逐页文字；`?ocr=1` 时识别扫描页 |
| GET | `/api/doc/{id}/file` | 下载当前版本 |

要新增一种内置任务，在 `server/services/ai_service.py` 的 `TASKS` 里加一项，再在 `client/src/views/ai.js` 的 `TASKS` 里加一个按钮。

---

## 安装与更新（Windows / Ubuntu）

前置条件：Python 3.10 或更新版本（建议 3.11）、Node.js 22.12 或更新的 LTS 版本（也支持 20.19+）。Windows 安装 Python 时勾选加入 PATH。Office 转 PDF 另需安装 LibreOffice，或在 Windows 上使用已安装的 Microsoft Office / WPS；其他 PDF 工具和 OCR 不要求安装 Office。

Ubuntu 使用系统 Python 且没有 uv 时，先安装虚拟环境支持：

```bash
sudo apt install python3-venv python3-pip
# 需要 Office 转 PDF 时安装：
sudo apt install libreoffice
```

在项目根目录执行，两种系统使用相同命令：

```bash
npm run setup
npm run ocr:prepare
npm start
```

- `setup`：创建本项目的 `.venv`、安装 Python 依赖、按 `package-lock.json` 安装前端依赖并构建。优先使用本机已有的 uv，否则使用 Python 自带的 venv / pip。所有安装失败都会返回非零退出码，不会继续显示安装成功。
- `ocr:prepare`：用测试图片实际识别，下载缺少的检测和识别模型并验证推理；首次需要联网，成功后可离线识别。使用同一个 `.venv`，删除或重建环境后可能需要重新下载。
- `start`：在前台运行服务，默认只监听 `127.0.0.1:4932`，手动打开浏览器，Ctrl+C 停止。运行前会检查环境与前端构建产物。
- AI 助手单独在设置页配置。普通 PDF、Office、OCR 功能不需要下载 Ollama 大模型或配置 AI Key。

日后推送代码后，其他电脑拉取更新的步骤：先停止该电脑上正在运行的服务，再执行：

```bash
git pull
npm run setup
npm run ocr:prepare
npm test
```

成功后重新启动。`setup` 可以重复执行，不会清除 `server/data/settings.json`；已有 OCR 模型通常直接复用。不要复制另一台电脑的 `.venv` 或 `node_modules`，尤其不要在 Windows 与 Linux 之间复制；Git 已忽略这些目录、本地设置与临时文件。

Python 依赖声明在 `server/requirements.txt`，安装使用 `server/requirements.lock` 中按 Python 版本和操作系统区分的固定版本；前端使用 `package.json` / `package-lock.json`。新增依赖时一起提交对应声明和锁文件，不能只在自己的环境里安装。Python 锁文件可用 `uv pip compile server/requirements.txt --universal --python-version 3.10 --output-file server/requirements.lock` 更新；前端修改声明后用 `npm install --package-lock-only` 更新。仓库提供 Windows / Ubuntu 的 GitHub Actions 检查，执行安装、构建、OCR 初始化与完整功能测试。

### 一键启动与停止 (Windows)

- `start-server.bat`：在后台隐藏启动服务（端口 `4932`），确认就绪后打开网页；已经在运行时直接复用，不会重复启动。
- `stop-server.bat`：只停止本项目记录的服务进程及其子进程，不影响其他程序。

| 项目 | 位置 |
| --- | --- |
| 工作台主页 | `http://127.0.0.1:4932/` |
| 健康检测 | `http://127.0.0.1:4932/api/health` |
| 本机能力（转换引擎、AI 状态） | `http://127.0.0.1:4932/api/system/capabilities` |
| 运行日志 | `.local-server/office-service.stdout.log`、`.local-server/office-service.stderr.log` |
| 临时文件 | `server/storage/temp/`（成果文件 2 小时后清理；打开的文档在 `docs/` 下，24 小时未访问后清理） |
| 本地设置 | `server/data/settings.json` |

## 主题皮肤

- 默认使用「PA 深蓝」：与 PA 一致的深海军蓝底色、蓝色渐变导航和青蓝强调色。
- 在「设置 → 外观与数据 → 主题」选择 PA 深蓝、浅色、深色或跟随系统；侧栏主题按钮也可以循环切换。选择保存在当前浏览器，刷新后保留；已有手动选择不会被默认值覆盖。

## 界面语言

- 侧栏底部的语言下拉框（English / 简体中文）可以随时切换，**只影响当前标签页**，切换时不刷新页面，打开中的文档、已选文件、识别结果和 AI 回答都会保留。
- 「设置 → 界面语言 → 默认语言」决定每次打开 Froffice 时用哪种语言；从没设置过时默认英文。
- 英文界面下，AI 助手的回答也会用英文（翻译任务按所选目标语言输出）。
- 文案在 `client/src/i18n/locales/`：`en.js` 是基准（所有键都在这里），`zh-CN.js` 是中文。新增文字时两个文件都要加同名的键。
- 新增一种语言：复制 `en.js` 改名（如 `ja.js`）并翻译，在 `client/src/i18n/index.js` 的 `LANGUAGES` 里登记。
- 已知限制：服务器返回的部分错误说明（如“密码不正确”）目前仍是中文。

## 开发

```bash
npm run setup
npm run ocr:prepare
npm test
npm start
```

- `npm run build`：构建前端到 `client/dist`（服务直接托管这个目录）。**修改前端后要重新构建**，刷新页面即可生效。
- `npm run dev`：Vite 开发服务器 `http://127.0.0.1:3000`，`/api` 会转发到 4932 端口，需要先启动后端。
- `npm test`：运行 `test_suite.py` 里的 20 项接口测试（含扫描件识别、方向纠正、阅读器编辑）；AI 部分使用本机模拟接口，不需要真实模型。
- GitHub Actions 在 Windows / Ubuntu 上运行同一套检查。Windows 另检查现有后台启动器的启动、健康检测与停止；提交前请保持检查通过。
- 后端依赖见 `server/requirements.txt`；Office 转 PDF 的 COM 方式需要 `pywin32`（仅 Windows）。OCR 模型（PP-OCRv5）由 `rapidocr` 首次运行时下载，之后完全离线。

### 目录

```
client/src/
  main.js          外壳：路由、主题、服务状态
  tools.js         全部工具的声明（分组、接受的格式、接口、参数）——新增工具主要改这里
  views/           工作台、阅读器（doc.js）、工具页（通用）、AI 助手、处理记录、设置
  docs.js          打开文档 / 打开处理结果
  ui.js state.js   拖放、预览、文件列表；跨页面状态与处理记录
server/
  api/             路由：pdf / convert / ocr / diff / ai / system
  services/        处理逻辑；text_extract.py 统一提取各类文档的文字；
                   ocr_service.py 识别、版面还原、可搜索 PDF；doc_session.py 打开的文档与版本
  settings_store.py  本地设置读写
```

## 许可

本项目自己的代码使用 [MIT](LICENSE)。依赖（PP-OCRv5 / RapidOCR、LibreOffice 等）各有许可。
