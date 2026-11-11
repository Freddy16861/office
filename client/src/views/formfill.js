/**
 * PDF 表单填写
 * 选一个 PDF → 列出表单域（文本框、复选框、单选、下拉）→ 填写 → 生成新 PDF，可选「锁定」不能再改。
 */

import { GROUPS, extOf } from '../tools.js';
import { state, handOff, takePending, history } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, toast, bindDropzone, renderFileList } from '../ui.js';
import { resultActions, bindResultActions } from './tool.js';
import { t } from '../i18n/index.js';

function fieldControl(f, i) {
  const id = `ff-${i}`;
  const label = escapeHtml(f.label || f.name);
  const sub = html`<small>${escapeHtml(f.label && f.label !== f.name ? f.name : '')}${f.label && f.label !== f.name ? ' · ' : ''}${t('form.pageN', { n: f.page })}</small>`;
  const dis = f.readonly ? 'disabled' : '';
  let control;
  if (f.kind === 'checkbox') {
    control = html`<label class="wm-item"><input type="checkbox" id="${id}" data-field="${i}" ${f.value ? 'checked' : ''} ${dis}><span>${t('form.checked')}</span></label>`;
  } else if (f.kind === 'radio' || f.kind === 'select') {
    const opts = f.kind === 'radio' ? ['', ...f.options] : (f.options.includes('') ? f.options : ['', ...f.options]);
    control = html`<select id="${id}" data-field="${i}" ${dis}>${opts.map((o) => `<option value="${escapeHtml(o)}" ${o === f.value ? 'selected' : ''}>${o === '' ? t('form.none') : escapeHtml(o)}</option>`).join('')}</select>`;
  } else if (f.multiline) {
    control = html`<textarea id="${id}" data-field="${i}" rows="3" ${f.max_len ? `maxlength="${f.max_len}"` : ''} ${dis}>${escapeHtml(f.value)}</textarea>`;
  } else {
    control = html`<input id="${id}" data-field="${i}" type="text" value="${escapeHtml(f.value)}" ${f.max_len ? `maxlength="${f.max_len}"` : ''} autocomplete="off" ${dis}>`;
  }
  return html`<div class="setting-row"><label class="field-label" for="${id}">${label}${sub}</label><div class="field-control">${control}</div></div>`;
}

export function renderFormFillTool(view, tool) {
  const group = GROUPS.find((g) => g.id === tool.group);
  view.innerHTML = html`
    <div class="page-head">
      <div>
        <a class="back-link" href="#/tools">← ${t('nav.tools')}</a>
        <h2><span class="tool-icon inline" aria-hidden="true">${tool.icon}</span>${tool.name}</h2>
        <p>${tool.desc}</p>
      </div>
      <span class="tag">${group ? group.name : ''}</span>
    </div>
    <div class="tool-layout">
      <div class="tool-main">
        <section class="studio-panel">
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">01</span><h3>${t('tool.chooseFiles')}</h3></div>
            <span class="panel-caption">${t('tool.supports', { exts: '.pdf' })}</span>
          </div>
          <div class="dropzone" id="ff-drop"><span class="dropzone-icon">⇣</span><strong>${t('tool.drop')}</strong><small>${t('form.dropHint')}</small></div>
          <ul class="file-list" id="ff-files"></ul>
        </section>
        <section class="studio-panel" id="ff-panel" hidden>
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">02</span><h3>${t('form.fields')}</h3></div>
            <span class="panel-caption" id="ff-caption"></span>
          </div>
          <form id="ff-form" onsubmit="return false"></form>
          <div class="setting-row">
            <label class="field-label">${t('form.flatten')}<small>${t('form.flattenHint')}</small></label>
            <div class="field-control"><fieldset class="mode-switch" aria-label="${t('form.flatten')}">
              <label><input type="radio" name="ff-flatten" value="yes" checked><span>${t('form.flatten.yes')}</span></label>
              <label><input type="radio" name="ff-flatten" value="no"><span>${t('form.flatten.no')}</span></label>
            </fieldset></div>
          </div>
        </section>
      </div>
      <aside class="tool-side">
        <section class="studio-panel">
          <div class="panel-heading"><div class="section-title"><span class="section-number">03</span><h3>${t('tool.results')}</h3></div></div>
          <ul class="result-list" id="ff-results"></ul>
          <div class="empty-state small" id="ff-empty"><span class="empty-icon">◌</span>
            <div><strong>${t('tool.readyTitle')}</strong><p>${t('form.readyText')}</p></div></div>
        </section>
      </aside>
    </div>
    <div class="dock">
      <div class="dock-summary"><strong id="ff-title">${t('tool.noFiles')}</strong><small id="ff-sub">${t('form.dockSub')}</small></div>
      <button class="dock-primary" id="ff-run" disabled>${t('form.run')}</button>
    </div>`;

  const files = [];
  let fields = [];
  let loadedFor = null;
  let busy = false;
  const runBtn = $('#ff-run', view);
  const resultsEl = $('#ff-results', view);
  bindResultActions(resultsEl);

  function updateDock() {
    runBtn.disabled = busy || !files.length || !fields.length;
    $('#ff-title', view).textContent = !files.length ? t('tool.noFiles')
      : fields.length ? t('form.count', { n: fields.length }) : t('tool.oneSelected');
  }

  async function loadFields() {
    const panel = $('#ff-panel', view);
    const file = files[0];
    if (!file) {
      panel.hidden = true;
      fields = [];
      loadedFor = null;
      updateDock();
      return;
    }
    if (loadedFor === file) return;
    loadedFor = file;
    fields = [];
    panel.hidden = false;
    const form = $('#ff-form', view);
    form.innerHTML = `<div class="progress-track"><div class="progress-fill indeterminate"></div></div>`;
    updateDock();
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await ApiClient.upload('/api/pdf/form/fields', fd);
      if (loadedFor !== file) return;
      fields = res.fields;
      $('#ff-caption', view).textContent = t('form.caption', { n: fields.length, pages: res.page_count });
      form.innerHTML = fields.length ? fields.map(fieldControl).join('') : `<p class="info-card warn">${t('form.noFields')}</p>`;
    } catch (err) {
      form.innerHTML = `<p class="error-card">${escapeHtml(err.message)}</p>`;
    }
    updateDock();
  }

  function refresh() {
    if (files.length > 1) files.splice(0, files.length - 1);
    renderFileList($('#ff-files', view), files, { onChange: refresh });
    loadFields();
  }

  bindDropzone($('#ff-drop', view), {
    accept: tool.accept, multiple: false,
    onFiles: (added) => { files.splice(0, files.length, added[0]); refresh(); },
  });

  function collect() {
    const values = {};
    view.querySelectorAll('[data-field]').forEach((el) => {
      const f = fields[Number(el.dataset.field)];
      if (!f || f.readonly) return;
      values[f.name] = f.kind === 'checkbox' ? (el.checked ? 'true' : 'false') : el.value;
    });
    return values;
  }

  runBtn.addEventListener('click', async () => {
    const file = files[0];
    if (!file) return;
    busy = true;
    updateDock();
    runBtn.textContent = t('common.working');
    const fd = new FormData();
    fd.append('file', file);
    fd.append('values', JSON.stringify(collect()));
    fd.append('flatten', view.querySelector('input[name="ff-flatten"]:checked').value);
    try {
      const res = await ApiClient.upload(tool.endpoint, fd);
      const info = tool.info(res);
      const li = document.createElement('li');
      li.className = 'result-row ok';
      li.innerHTML = html`<div class="result-main"><strong title="${escapeHtml(res.filename)}">${escapeHtml(res.filename)}</strong>
        <small class="result-status">${escapeHtml(info)}</small></div>
        <div class="result-actions">${resultActions(res.filename, tool.id)}</div>`;
      resultsEl.prepend(li);
      $('#ff-empty', view).hidden = true;
      history.add({ tool: tool.id, toolName: tool.name, input: file.name, filename: res.filename, info });
      toast(t('common.done'));
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      busy = false;
      runBtn.textContent = t('form.run');
      updateDock();
    }
  });

  files.push(...takePending().filter((f) => tool.accept.includes(extOf(f.name))).slice(0, 1));
  refresh();
  return () => {
    if (state.keepInputs) handOff(files);
  };
}
