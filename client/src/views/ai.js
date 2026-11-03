/**
 * AI Assistant View
 * 放入文档或粘贴文字 → 选择任务（摘要、翻译、润色、提取要点、提问、自定义）→ 结果可复制、导出 Word、继续追问
 */

import { IMAGES, TEXT_DOCS } from '../tools.js';
import { state, handOff, takePending, history } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, $$, html, toast, bindDropzone, renderFileList, renderMarkdown, copyText, outputUrl } from '../ui.js';
import { t, getLanguage } from '../i18n/index.js';

const ACCEPT = [...TEXT_DOCS, ...IMAGES];

const TASKS = ['summarize', 'extract', 'translate', 'polish', 'ask', 'custom'];
export const TARGET_LANGS = ['en', 'zh-CN', 'zh-TW', 'ja', 'ko', 'fr', 'de', 'es', 'ru', 'ar'];

/** 回答语言跟随界面：英文界面让模型用英文回答 */
export function replyLang() {
  return getLanguage() === 'en' ? 'en' : 'zh';
}

export function renderAi(view) {
  view.innerHTML = html`
    <div class="page-head">
      <div><h2>${t('nav.ai')}</h2><p>${t('ai.lead')}</p></div>
      <span class="ai-status" id="ai-status">${t('ai.loadingConfig')}</span>
    </div>
    <div id="ai-banner"></div>

    <div class="tool-layout">
      <div class="tool-main">
        <section class="studio-panel">
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">01</span><h3>${t('ai.source')}</h3></div>
            <fieldset class="mode-switch compact" aria-label="${t('ai.source')}">
              <label><input type="radio" name="src" value="file" checked><span>${t('ai.srcFile')}</span></label>
              <label><input type="radio" name="src" value="text"><span>${t('ai.srcText')}</span></label>
            </fieldset>
          </div>
          <div id="src-file">
            <div class="dropzone" id="ai-dropzone"><span class="dropzone-icon">⇣</span><strong>${t('ai.drop')}</strong>
              <small>${t('ai.dropHint')}</small></div>
            <ul class="file-list" id="ai-files"></ul>
          </div>
          <div id="src-text" hidden>
            <textarea id="ai-text" rows="8" placeholder="${t('ai.pastePlaceholder')}"></textarea>
          </div>
        </section>

        <section class="studio-panel">
          <div class="panel-heading"><div class="section-title"><span class="section-number">02</span><h3>${t('ai.whatToDo')}</h3></div></div>
          <div class="task-grid" role="radiogroup" aria-label="${t('ai.whatToDo')}">
            ${TASKS.map((id, i) => html`
              <label class="task-card"><input type="radio" name="task" value="${id}" ${i === 0 ? 'checked' : ''}>
                <span><strong>${t(`ai.task.${id}`)}</strong><small>${t(`ai.task.${id}.desc`)}</small></span></label>`).join('')}
          </div>
          <div class="setting-row" id="lang-row" hidden>
            <label class="field-label" for="ai-lang">${t('ai.translateTo')}</label>
            <select id="ai-lang">
              ${TARGET_LANGS.map((l) => `<option>${t(`ai.lang.${l}`)}</option>`).join('')}
            </select>
          </div>
          <div id="question-row" hidden>
            <label class="field-label" for="ai-question" id="question-label">${t('ai.question')}</label>
            <textarea id="ai-question" rows="3" placeholder="${t('ai.questionPlaceholder')}"></textarea>
          </div>
        </section>
      </div>

      <aside class="tool-side">
        <section class="studio-panel ai-result-panel">
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">03</span><h3>${t('ai.answer')}</h3></div>
            <span class="panel-caption" id="ai-meta"></span>
          </div>
          <div id="ai-result">
            <div class="empty-state small"><span class="empty-icon">✦</span><div><strong>${t('ai.answerEmpty')}</strong>
              <p>${t('ai.answerEmptyHint')}</p></div></div>
          </div>
        </section>
      </aside>
    </div>

    <div class="dock">
      <div class="dock-summary"><strong id="dock-title">${t('ai.dockEmpty')}</strong><small id="dock-sub">${t('ai.dockSub')}</small></div>
      <button class="dock-primary" id="ai-run" disabled>${t('ai.run')}</button>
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
    const tk = task();
    $('#lang-row', view).hidden = tk !== 'translate';
    $('#question-row', view).hidden = !['ask', 'custom'].includes(tk);
    $('#question-label', view).textContent = tk === 'custom' ? t('ai.instruction') : t('ai.question');
    $('#ai-question', view).placeholder = tk === 'custom' ? t('ai.instructionPlaceholder') : t('ai.questionPlaceholder');
    const hasInput = src() === 'file' ? files.length > 0 : textEl.value.trim().length > 0;
    runBtn.disabled = busy || !ready || !hasInput;
    $('#dock-title', view).textContent = !ready ? t('ai.notConfigured') : hasInput
      ? (src() === 'file' ? files[0].name : t('ai.pastedChars', { n: textEl.value.trim().length })) : t('ai.dockEmpty');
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
      ready = config.ready;
      const statusEl = $('#ai-status', view);
      statusEl.className = `service-status ${ready ? 'online' : ''}`;
      statusEl.textContent = ready ? `${config.model_label} · ${config.is_local ? t('ai.local') : t('ai.remote')}` : t('ai.notConfiguredShort');
      $('#ai-banner', view).innerHTML = !ready ? html`
        <div class="info-card warn"><strong>${t('ai.noModelTitle')}</strong>
          ${t('ai.noModelText')}
          <a class="text-button" href="#/settings">${t('ai.goSettings')}</a></div>`
        : !config.is_local ? html`<div class="info-card warn">${escapeHtml(config.provider === 'cli' ? t('ai.cliWarn', { name: config.model_label }) : t('ai.remoteWarn', { url: config.base_url }))}</div>` : '';
    } catch (err) {
      $('#ai-status', view).textContent = t('ai.configFailed');
    }
    update();
  }
  loadConfig();

  function showAnswer(res, sourceName) {
    lastAnswer = res.answer;
    $('#ai-meta', view).textContent = `${t(`ai.task.${res.task}`)} · ${res.model}`;
    resultEl.innerHTML = html`
      ${res.truncated ? `<p class="info-card warn">${t('ai.truncated', { total: res.input_chars, used: res.used_chars })}</p>` : ''}
      <article class="md-body">${renderMarkdown(res.answer)}</article>
      <div class="result-actions">
        <button type="button" class="dock-primary small" data-act="docx">${t('common.exportWord')}</button>
        <button type="button" class="quiet-button small" data-act="copy">${t('common.copy')}</button>
        <button type="button" class="quiet-button small" data-act="follow">${t('ai.followUp')}</button>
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
      history.add({ tool: 'ai', toolName: t('nav.ai'), input: resultEl.dataset.source, filename: res.filename, info: t('common.exportWord') });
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
    const tk = task();
    const question = $('#ai-question', view).value.trim();
    if (['ask', 'custom'].includes(tk) && !question) {
      toast(tk === 'ask' ? t('ai.needQuestion') : t('ai.needInstruction'), 'warn');
      return;
    }
    const fd = new FormData();
    let sourceName = t('ai.pastedText');
    if (src() === 'file') {
      fd.append('file', files[0]);
      sourceName = files[0].name;
    } else {
      fd.append('text', textEl.value);
    }
    fd.append('task', tk);
    fd.append('question', question);
    fd.append('target_lang', $('#ai-lang', view).value);
    fd.append('reply_lang', replyLang());

    busy = true;
    update();
    runBtn.textContent = t('ai.thinking');
    resultEl.innerHTML = `<div class="thinking"><div class="progress-track"><div class="progress-fill indeterminate"></div></div><p>${t('ai.thinkingHint')}</p></div>`;
    try {
      const res = await ApiClient.upload('/api/ai/run', fd);
      showAnswer(res, sourceName);
    } catch (err) {
      resultEl.innerHTML = html`<div class="error-card">${escapeHtml(err.message)}</div>`;
    } finally {
      busy = false;
      runBtn.textContent = t('ai.run');
      update();
    }
  });

  return () => {
    // 切换语言重绘时保留已放入的文件和粘贴的文字
    if (state.keepInputs) {
      handOff(files);
      if (src() === 'text') state.pendingText = textEl.value;
    }
  };
}
