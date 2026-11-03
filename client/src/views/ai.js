/**
 * AI Assistant View
 * 放入文档或粘贴文字 → 选择任务（摘要、翻译、润色、提取要点、提问、自定义）→ 结果可复制、导出 Word、继续追问
 */

import { IMAGES, TEXT_DOCS } from '../tools.js';
import { state, takePending, history } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, $$, html, toast, bindDropzone, renderFileList, renderMarkdown, copyText, outputUrl } from '../ui.js';

const ACCEPT = [...TEXT_DOCS, ...IMAGES];

const TASKS = [
  ['summarize', '全文摘要', '主旨 + 关键要点 + 重要数字日期'],
  ['extract', '提取关键信息', '合同/公文的当事方、金额、期限、风险'],
  ['translate', '翻译', '保留段落结构，翻译成指定语言'],
  ['polish', '润色改写', '更通顺专业，并说明改了什么'],
  ['ask', '针对文档提问', '只依据文档回答，并指出出处'],
  ['custom', '自定义指令', '写下你想让它怎么处理'],
];

export function renderAi(view) {
  view.innerHTML = html`
    <div class="page-head">
      <div><h2>AI 助手</h2><p>让大模型读文档：摘要、翻译、润色、提取合同要点、针对内容提问。</p></div>
      <span class="ai-status" id="ai-status">正在读取 AI 配置…</span>
    </div>
    <div id="ai-banner"></div>

    <div class="tool-layout">
      <div class="tool-main">
        <section class="studio-panel">
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">01</span><h3>内容来源</h3></div>
            <fieldset class="mode-switch compact" aria-label="内容来源">
              <label><input type="radio" name="src" value="file" checked><span>文件</span></label>
              <label><input type="radio" name="src" value="text"><span>粘贴文字</span></label>
            </fieldset>
          </div>
          <div id="src-file">
            <div class="dropzone" id="ai-dropzone"><span class="dropzone-icon">⇣</span><strong>拖入或点击选择一个文件</strong>
              <small>PDF、Word、Excel、PPT、文本；图片和扫描件会先自动识别文字</small></div>
            <ul class="file-list" id="ai-files"></ul>
          </div>
          <div id="src-text" hidden>
            <textarea id="ai-text" rows="8" placeholder="把要处理的文字粘贴到这里…"></textarea>
          </div>
        </section>

        <section class="studio-panel">
          <div class="panel-heading"><div class="section-title"><span class="section-number">02</span><h3>要做什么</h3></div></div>
          <div class="task-grid" role="radiogroup" aria-label="AI 任务">
            ${TASKS.map(([id, name, desc], i) => html`
              <label class="task-card"><input type="radio" name="task" value="${id}" ${i === 0 ? 'checked' : ''}>
                <span><strong>${name}</strong><small>${desc}</small></span></label>`).join('')}
          </div>
          <div class="setting-row" id="lang-row" hidden>
            <label class="field-label" for="ai-lang">翻译成</label>
            <select id="ai-lang">
              ${['英文', '中文（简体）', '中文（繁体）', '日文', '韩文', '法文', '德文', '西班牙文', '俄文', '阿拉伯文'].map((l) => `<option>${l}</option>`).join('')}
            </select>
          </div>
          <div id="question-row" hidden>
            <label class="field-label" for="ai-question" id="question-label">你的问题</label>
            <textarea id="ai-question" rows="3" placeholder="例如：这份合同的付款节点有哪些？"></textarea>
          </div>
        </section>
      </div>

      <aside class="tool-side">
        <section class="studio-panel ai-result-panel">
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">03</span><h3>回答</h3></div>
            <span class="panel-caption" id="ai-meta"></span>
          </div>
          <div id="ai-result">
            <div class="empty-state small"><span class="empty-icon">✦</span><div><strong>回答会出现在这里。</strong>
              <p>可以复制、导出 Word，或者接着追问。</p></div></div>
          </div>
        </section>
      </aside>
    </div>

    <div class="dock">
      <div class="dock-summary"><strong id="dock-title">放入文件或粘贴文字</strong><small id="dock-sub">文档较长时会按设置里的字数上限截取</small></div>
      <button class="dock-primary" id="ai-run" disabled>开始 →</button>
    </div>`;

  const files = [];
  const textEl = $('#ai-text', view);
  const runBtn = $('#ai-run', view);
  const resultEl = $('#ai-result', view);
  let ready = false;
  let lastAnswer = '';
  let busy = false;

  const src = () => view.querySelector('input[name="src"]:checked').value;
  const task = () => view.querySelector('input[name="task"]:checked').value;

  function setSource(mode) {
    view.querySelector(`input[name="src"][value="${mode}"]`).checked = true;
    $('#src-file', view).hidden = mode !== 'file';
    $('#src-text', view).hidden = mode !== 'text';
    update();
  }

  function update() {
    const t = task();
    $('#lang-row', view).hidden = t !== 'translate';
    $('#question-row', view).hidden = !['ask', 'custom'].includes(t);
    $('#question-label', view).textContent = t === 'custom' ? '你的指令' : '你的问题';
    $('#ai-question', view).placeholder = t === 'custom' ? '例如：把这份通知改写成适合发在工作群里的简短消息' : '例如：这份合同的付款节点有哪些？';
    const hasInput = src() === 'file' ? files.length > 0 : textEl.value.trim().length > 0;
    runBtn.disabled = busy || !ready || !hasInput;
    $('#dock-title', view).textContent = !ready ? 'AI 尚未配置' : hasInput ? (src() === 'file' ? files[0].name : `已粘贴 ${textEl.value.trim().length} 字`) : '放入文件或粘贴文字';
  }

  $$('input[name="src"]', view).forEach((r) => r.addEventListener('change', () => setSource(r.value)));
  $$('input[name="task"]', view).forEach((r) => r.addEventListener('change', update));
  textEl.addEventListener('input', update);

  const refreshFiles = () => { renderFileList($('#ai-files', view), files, { onChange: refreshFiles }); update(); };
  bindDropzone($('#ai-dropzone', view), {
    accept: ACCEPT, multiple: false,
    onFiles: ([f]) => { files.splice(0, files.length, f); refreshFiles(); },
  });

  // 从工作台 / 其他工具交过来的内容
  const incoming = takePending().filter((f) => ACCEPT.some((ext) => f.name.toLowerCase().endsWith(ext)));
  if (incoming.length) files.push(incoming[0]);
  if (state.pendingText) {
    textEl.value = state.pendingText;
    state.pendingText = '';
    setSource('text');
  }
  refreshFiles();

  async function loadConfig() {
    try {
      const { config } = await ApiClient.request('/api/ai/config');
      ready = Boolean(config.enabled && config.model && config.base_url);
      const statusEl = $('#ai-status', view);
      statusEl.className = `service-status ${ready ? 'online' : ''}`;
      statusEl.textContent = ready ? `${config.model}${config.is_local ? ' · 本机' : ' · 远程'}` : '未配置';
      $('#ai-banner', view).innerHTML = !ready ? html`
        <div class="info-card warn"><strong>还没有接入 AI 模型。</strong>
          推荐在本机安装 Ollama 并下载一个模型（如 qwen2.5），文档不出本机；也可以接入 DeepSeek、通义千问、OpenAI、Claude 等在线接口。
          <a class="text-button" href="#/settings">去设置 AI 接口 →</a></div>`
        : !config.is_local ? html`<div class="info-card warn">当前使用的是远程 AI 接口（${escapeHtml(config.base_url)}），处理时文档文字会发送到该服务。涉密文件请改用本机模型。</div>` : '';
    } catch (err) {
      $('#ai-status', view).textContent = '读取配置失败';
    }
    update();
  }
  loadConfig();

  function showAnswer(res, sourceName) {
    lastAnswer = res.answer;
    $('#ai-meta', view).textContent = `${res.label} · ${res.model}`;
    resultEl.innerHTML = html`
      ${res.truncated ? `<p class="info-card warn">文档共 ${res.input_chars} 字，超过上限，只处理了前 ${res.used_chars} 字。可在「设置 → AI 接口」调大上限。</p>` : ''}
      <article class="md-body">${renderMarkdown(res.answer)}</article>
      <div class="result-actions">
        <button type="button" class="dock-primary small" data-act="docx">导出 Word</button>
        <button type="button" class="quiet-button small" data-act="copy">复制</button>
        <button type="button" class="quiet-button small" data-act="follow">接着追问</button>
      </div>`;
    resultEl.dataset.source = sourceName;
  }

  resultEl.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    if (btn.dataset.act === 'copy') return copyText(lastAnswer);
    if (btn.dataset.act === 'follow') {
      view.querySelector('input[name="task"][value="ask"]').checked = true;
      update();
      $('#ai-question', view).value = '';
      $('#ai-question', view).focus();
      return;
    }
    btn.disabled = true;
    try {
      const title = `${(resultEl.dataset.source || 'AI').replace(/\.[^.]+$/, '')} ${$('#ai-meta', view).textContent.split(' · ')[0]}`;
      const res = await ApiClient.postJson('/api/system/export-docx', { title, content: lastAnswer });
      history.add({ tool: 'ai', toolName: 'AI 助手', input: resultEl.dataset.source, filename: res.filename, info: '导出 Word' });
      const a = document.createElement('a');
      a.href = outputUrl(res.filename);
      a.download = res.filename;
      a.click();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      btn.disabled = false;
    }
  });

  runBtn.addEventListener('click', async () => {
    const t = task();
    const question = $('#ai-question', view).value.trim();
    if (['ask', 'custom'].includes(t) && !question) {
      toast(t === 'ask' ? '请先写下你的问题' : '请先写下你的指令', 'warn');
      return;
    }
    const fd = new FormData();
    let sourceName = '粘贴的文字';
    if (src() === 'file') {
      fd.append('file', files[0]);
      sourceName = files[0].name;
    } else {
      fd.append('text', textEl.value);
    }
    fd.append('task', t);
    fd.append('question', question);
    fd.append('target_lang', $('#ai-lang', view).value);

    busy = true;
    update();
    runBtn.textContent = '思考中…';
    resultEl.innerHTML = '<div class="thinking"><div class="progress-track"><div class="progress-fill indeterminate"></div></div><p>正在读取文档并等待模型回答，长文档可能需要一两分钟…</p></div>';
    try {
      const res = await ApiClient.upload('/api/ai/run', fd);
      showAnswer(res, sourceName);
    } catch (err) {
      resultEl.innerHTML = html`<div class="error-card">${escapeHtml(err.message)}</div>`;
    } finally {
      busy = false;
      runBtn.textContent = '开始 →';
      update();
    }
  });

  return null;
}
