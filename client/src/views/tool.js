/**
 * Tool View
 * 所有工具共用的页面：01 选文件 → 02 设置 → 结果（可下载、预览、接着用别的工具处理）。
 * 单文件工具放入多个文件时自动逐个批量处理。
 */

import { GROUPS, TOOLS, TOOL_MAP, extOf, VIEWABLE } from '../tools.js';
import { openOutput } from '../docs.js';
import { state, handOff, takePending, history } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import {
  $, $$, html, toast, bindDropzone, renderFileList, openPreview, outputUrl, fetchAsFile,
  canPreview, parsePages, formatPages, copyText,
} from '../ui.js';
import { toolHref } from './home.js';
import { renderWatermarkTool } from './watermark.js';
import { renderPageEditTool } from './pageedit.js';
import { renderFormFillTool } from './formfill.js';
import { t } from '../i18n/index.js';

export function fieldHtml(f) {
  const id = `f-${f.name}`;
  const label = html`<label class="field-label" for="${id}">${f.label}${f.required ? '' : `<em>${t('common.optional')}</em>`}${f.hint ? `<small>${f.hint}</small>` : ''}</label>`;
  let control;
  if (f.type === 'segmented') {
    control = html`<fieldset class="mode-switch" id="${id}" aria-label="${f.label}">${f.options.map(([v, label]) => html`
      <label><input type="radio" name="${f.name}" value="${v}" ${String(f.default) === v ? 'checked' : ''}><span>${label}</span></label>`).join('')}</fieldset>`;
  } else if (f.type === 'select') {
    control = html`<select id="${id}" name="${f.name}">${f.options.map(([v, label]) => `<option value="${v}" ${String(f.default) === v ? 'selected' : ''}>${label}</option>`).join('')}</select>`;
  } else {
    const type = f.type === 'number' ? 'number' : f.type === 'password' ? 'password' : 'text';
    control = html`<input id="${id}" name="${f.name}" type="${type}" ${type === 'number' ? 'min="1"' : ''} value="${escapeHtml(f.default ?? '')}"
      placeholder="${escapeHtml(f.placeholder || '')}" autocomplete="${type === 'password' ? 'new-password' : 'off'}">`;
  }
  return html`<div class="setting-row">${label}<div class="field-control">${control}</div></div>`;
}

function continueMenu(filename, currentId) {
  const ext = extOf(filename);
  const next = TOOLS.filter((x) => x.id !== currentId && x.accept.includes(ext) && x.id !== 'compare');
  if (!next.length) return '';
  return html`<details class="menu"><summary class="quiet-button small">${t('result.continue')}</summary>
    <div class="menu-list">${next.map((x) => `<button type="button" data-continue="${x.id}" data-file="${escapeHtml(filename)}"><span>${x.icon}</span>${x.name}</button>`).join('')}</div></details>`;
}

/** 读取工具表单的值，必填项为空时抛出提示 */
export function collectFields(tool, form) {
  const values = {};
  if (!form || !tool.fields) return values;
  for (const f of tool.fields) {
    const el = form.elements[f.name];
    const v = (el && el.value !== undefined ? el.value : '').toString().trim();
    if (f.required && !v) throw new Error(t('err.fieldRequired', { field: f.label }));
    if (v !== '') values[f.name] = v;
  }
  return values;
}

export function resultActions(filename, toolId) {
  const viewable = VIEWABLE.includes(extOf(filename));
  return html`
    ${viewable ? `<button type="button" class="dock-primary small" data-open-output="${escapeHtml(filename)}">${t('common.open')}</button>` : ''}
    <a class="${viewable ? 'quiet-button' : 'dock-primary'} small" href="${outputUrl(filename)}" download="${escapeHtml(filename)}">${t('common.download')}</a>
    ${canPreview(filename) && !viewable ? `<button type="button" class="quiet-button small" data-preview="${escapeHtml(filename)}">${t('common.preview')}</button>` : ''}
    ${continueMenu(filename, toolId)}`;
}

/** 结果区通用的点击处理：预览、继续处理 */
export function bindResultActions(container) {
  container.addEventListener('click', async (e) => {
    const open = e.target.closest('[data-open-output]');
    if (open) {
      open.disabled = true;
      try {
        await openOutput(open.dataset.openOutput);
      } catch (err) {
        toast(err.message, 'error');
        open.disabled = false;
      }
      return;
    }
    const pv = e.target.closest('[data-preview]');
    if (pv) return openPreview({ filename: pv.dataset.preview });
    const cont = e.target.closest('[data-continue]');
    if (cont) {
      const tool = TOOL_MAP[cont.dataset.continue];
      cont.disabled = true;
      try {
        handOff([await fetchAsFile(cont.dataset.file)]);
        location.hash = toolHref(tool);
      } catch (err) {
        toast(err.message, 'error');
        cont.disabled = false;
      }
    }
  });
}

export function renderTool(view, id) {
  const tool = TOOL_MAP[id];
  if (!tool) {
    view.innerHTML = html`<div class="empty-state"><span class="empty-icon">?</span><div><strong>${t('tool.notFound')}</strong>
      <p><a class="text-button" href="#/tools">${t('tool.backToAll')}</a></p></div></div>`;
    return null;
  }
  if (tool.route) {
    location.replace(toolHref(tool));
    return null;
  }
  if (tool.custom === 'watermark') return renderWatermarkTool(view, tool);
  if (tool.custom === 'pageedit') return renderPageEditTool(view, tool);
  if (tool.custom === 'form') return renderFormFillTool(view, tool);

  const group = GROUPS.find((g) => g.id === tool.group);
  const isCompare = tool.custom === 'compare';
  const many = tool.mode === 'many';
  const minFiles = isCompare ? 2 : (tool.minFiles || 1);
  const basic = (tool.fields || []).filter((f) => !f.advanced);
  const advanced = (tool.fields || []).filter((f) => f.advanced);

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
            <div class="section-title"><span class="section-number">01</span><h3>${isCompare ? t('tool.compareFiles') : t('tool.chooseFiles')}</h3></div>
            <span class="panel-caption">${t('tool.supports', { exts: tool.accept.slice(0, 8).join(' ') + (tool.accept.length > 8 ? ' …' : '') })}</span>
          </div>
          ${isCompare ? html`
            <div class="compare-slots">
              ${[t('tool.original'), t('tool.revised')].map((label, i) => html`
                <div class="compare-slot">
                  <div class="slot-label">${label}</div>
                  <div class="dropzone" data-slot="${i}"><span class="dropzone-icon">⇣</span><strong>${t('tool.dropSlot', { slot: label })}</strong><small>${t('tool.compareKinds')}</small></div>
                  <ul class="file-list" data-slot-list="${i}"></ul>
                </div>`).join('')}
            </div>` : html`
            <div class="dropzone" id="tool-dropzone">
              <span class="dropzone-icon">⇣</span>
              <strong>${many ? t('tool.dropMany') : t('tool.drop')}</strong>
              <small>${many ? t('tool.dropManyHint') : t('tool.dropBatchHint')}</small>
            </div>
            <ul class="file-list" id="tool-files"></ul>`}
          ${tool.note ? `<p class="info-card">${tool.note}</p>` : ''}
        </section>

        ${tool.fields ? html`
        <section class="studio-panel">
          <div class="panel-heading"><div class="section-title"><span class="section-number">02</span><h3>${t('tool.settings')}</h3></div></div>
          <form id="tool-options" onsubmit="return false">
            ${basic.map(fieldHtml).join('')}
            ${advanced.length ? html`<details class="advanced"><summary>${t('common.moreSettings')}</summary>${advanced.map(fieldHtml).join('')}</details>` : ''}
          </form>
        </section>` : ''}

        <section class="studio-panel" id="thumb-panel" hidden>
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">P</span><h3>${t('tool.pages')}</h3></div>
            <span class="panel-caption" id="thumb-caption">${t('tool.thumbHint')}</span>
          </div>
          <div class="thumb-grid" id="thumb-grid"></div>
        </section>
      </div>

      <aside class="tool-side">
        <section class="studio-panel">
          <div class="panel-heading">
            <div class="section-title"><span class="section-number">${tool.fields ? '03' : '02'}</span><h3>${t('tool.results')}</h3></div>
            <button class="text-button" id="clear-results" hidden>${t('common.clear')}</button>
          </div>
          <ul class="result-list" id="results"></ul>
          <div class="empty-state small" id="results-empty"><span class="empty-icon">◌</span>
            <div><strong>${t('tool.readyTitle')}</strong><p>${t('tool.readyText')}</p></div></div>
        </section>
      </aside>
    </div>

    <div class="dock">
      <div class="dock-summary"><strong id="dock-title">${t('tool.noFiles')}</strong><small id="dock-sub">${t('tool.dockSub')}</small></div>
      <button class="dock-primary" id="run-btn" disabled>${t('tool.run')}</button>
    </div>`;

  const files = [];
  const slots = [null, null];
  const runBtn = $('#run-btn', view);
  const resultsEl = $('#results', view);
  const form = $('#tool-options', view);
  const pagesInput = form ? form.querySelector('input[name="pages"]') : null;
  let busy = false;

  // 首页或上一个工具交过来的文件
  const incoming = takePending().filter((f) => tool.accept.includes(extOf(f.name)));
  if (isCompare) incoming.slice(0, 2).forEach((f, i) => { slots[i] = f; });
  else files.push(...incoming);

  function updateDock() {
    const count = isCompare ? slots.filter(Boolean).length : files.length;
    const caps = state.capabilities;
    const blocked = tool.requires && caps && !caps[tool.requires];
    runBtn.disabled = busy || count < minFiles || blocked;
    $('#dock-title', view).textContent = blocked ? t('tool.noEngine')
      : count === 0 ? t('tool.noFiles')
      : isCompare ? (count === 2 ? t('tool.compareReady') : t('tool.compareOneMore'))
      : many ? (count < minFiles ? t('tool.manyNeedMore', { n: count, min: minFiles }) : t('tool.manySelected', { n: count }))
      : count > 1 ? t('tool.batchSelected', { n: count }) : t('tool.oneSelected');
    if (blocked) $('#dock-sub', view).textContent = t('tool.noEngineHint');
  }

  function refreshFiles() {
    if (isCompare) {
      slots.forEach((f, i) => {
        const list = $(`[data-slot-list="${i}"]`, view);
        const arr = f ? [f] : [];
        renderFileList(list, arr, { onChange: () => { slots[i] = arr[0] || null; refreshFiles(); } });
      });
    } else {
      renderFileList($('#tool-files', view), files, { sortable: many && files.length > 1, onChange: refreshFiles });
    }
    updateDock();
    loadThumbs();
  }

  /* ---------- 页面缩略图（提取 / 删除 / 旋转） ---------- */
  let thumbFile = null;
  async function loadThumbs() {
    const panel = $('#thumb-panel', view);
    if (!tool.thumbs || files.length !== 1) {
      panel.hidden = true;
      thumbFile = null;
      return;
    }
    if (thumbFile === files[0]) return;
    thumbFile = files[0];
    panel.hidden = false;
    const grid = $('#thumb-grid', view);
    grid.innerHTML = `<p class="muted">${t('tool.thumbLoading')}</p>`;
    try {
      const fd = new FormData();
      fd.append('file', thumbFile);
      const res = await ApiClient.upload('/api/pdf/thumbnails', fd);
      if (thumbFile !== files[0]) return;
      $('#thumb-caption', view).textContent = res.truncated
        ? t('tool.thumbCaptionTruncated', { n: res.page_count, shown: res.pages.length })
        : t('tool.thumbCaption', { n: res.page_count });
      grid.innerHTML = res.pages.map((p) => html`
        <button type="button" class="thumb" data-page="${p.page}" aria-pressed="false">
          <img src="${p.image}" alt="${t('common.pageN', { n: p.page })}" loading="lazy"><span>${p.page}</span></button>`).join('');
      syncThumbs();
    } catch (err) {
      grid.innerHTML = `<p class="muted">${escapeHtml(t('tool.thumbFailed', { msg: err.message }))}</p>`;
    }
  }
  function syncThumbs() {
    if (!pagesInput) return;
    const sel = new Set(parsePages(pagesInput.value));
    $$('.thumb', view).forEach((b) => {
      const on = sel.has(Number(b.dataset.page));
      b.classList.toggle('selected', on);
      b.setAttribute('aria-pressed', on);
    });
  }
  $('#thumb-grid', view).addEventListener('click', (e) => {
    const b = e.target.closest('.thumb');
    if (!b || !pagesInput) return;
    const sel = new Set(parsePages(pagesInput.value));
    const n = Number(b.dataset.page);
    sel.has(n) ? sel.delete(n) : sel.add(n);
    pagesInput.value = formatPages([...sel]);
    syncThumbs();
  });
  if (pagesInput) pagesInput.addEventListener('input', syncThumbs);

  /* ---------- 选文件 ---------- */
  if (isCompare) {
    $$('[data-slot]', view).forEach((zone) => {
      const i = Number(zone.dataset.slot);
      bindDropzone(zone, { accept: tool.accept, multiple: false, onFiles: ([f]) => { slots[i] = f; refreshFiles(); } });
    });
  } else {
    bindDropzone($('#tool-dropzone', view), { accept: tool.accept, onFiles: (added) => { files.push(...added); refreshFiles(); } });
  }

  /* ---------- 结果 ---------- */
  function showResultsArea() {
    const has = resultsEl.children.length > 0;
    $('#results-empty', view).hidden = has;
    $('#clear-results', view).hidden = !has;
  }
  $('#clear-results', view).addEventListener('click', () => { resultsEl.innerHTML = ''; showResultsArea(); });
  bindResultActions(resultsEl);

  function addRow(title) {
    const li = document.createElement('li');
    li.className = 'result-row running';
    li.innerHTML = html`<div class="result-main"><strong>${escapeHtml(title)}</strong><small class="result-status">${t('common.working')}</small>
      <div class="progress-track"><div class="progress-fill indeterminate"></div></div></div>`;
    resultsEl.prepend(li);
    showResultsArea();
    return li;
  }

  function fillRow(li, { title, info, filename, extra = '' }) {
    li.className = 'result-row ok';
    li.innerHTML = html`
      <div class="result-main"><strong title="${escapeHtml(title)}">${escapeHtml(title)}</strong>
        <small class="result-status">${escapeHtml(info || t('common.done'))}</small></div>
      ${extra}
      ${filename ? `<div class="result-actions">${resultActions(filename, tool.id)}</div>` : ''}`;
  }

  function failRow(li, title, message) {
    li.className = 'result-row failed';
    li.innerHTML = html`<div class="result-main"><strong>${escapeHtml(title)}</strong>
      <small class="result-status">${escapeHtml(message)}</small></div>`;
  }

  async function runOne(inputs, values, title) {
    const li = addRow(title);
    const fd = new FormData();
    if (isCompare) {
      fd.append('file1', inputs[0]);
      fd.append('file2', inputs[1]);
    } else if (many) {
      inputs.forEach((f) => fd.append(tool.fileField || 'files', f));
    } else {
      fd.append('file', inputs[0]);
    }
    Object.entries(values).forEach(([k, v]) => fd.append(k, v));

    try {
      const res = await ApiClient.upload(tool.endpoint, fd);
      if (tool.custom === 'crack') {
        if (res.found) {
          fillRow(li, {
            title: t('crack.found', { pw: res.password }), filename: res.filename,
            info: t('crack.foundInfo', { n: res.attempts, s: res.elapsed_seconds }),
            extra: `<button type="button" class="text-button" data-copy="${escapeHtml(res.password)}">${t('crack.copy')}</button>`,
          });
          history.add({ tool: tool.id, toolName: tool.name, input: title, filename: res.filename, info: t('crack.recovered') });
        } else {
          failRow(li, t('crack.notFoundTitle', { name: title }), t('crack.notFound', { n: res.attempts, s: res.elapsed_seconds }));
        }
      } else if (tool.custom === 'ocr') {
        const text = res.full_text || '';
        fillRow(li, {
          title, info: text ? t(res.page_count > 1 ? 'ocr.foundPages' : 'ocr.found', { n: text.replace(/\s/g, '').length, pages: res.page_count }) : t('ocr.none'),
          extra: html`<textarea class="ocr-text" readonly>${escapeHtml(text)}</textarea>
            <div class="result-actions">
              <button type="button" class="dock-primary small" data-ocr-docx>${t('common.exportWord')}</button>
              <button type="button" class="quiet-button small" data-copy-text>${t('common.copyAll')}</button>
              <button type="button" class="quiet-button small" data-ocr-ai>${t('common.sendToAi')}</button>
            </div>`,
        });
        li.dataset.name = title;
      } else if (isCompare) {
        const info = res.identical ? t('compare.identical') : t('compare.summary', { add: res.added, del: res.removed, mod: res.changed });
        fillRow(li, {
          title, info,
          extra: html`<div class="result-actions">
            <a class="dock-primary small" href="${outputUrl(res.filename, true)}" target="_blank" rel="noopener">${t('compare.openReport')}</a>
            <button type="button" class="quiet-button small" data-preview="${escapeHtml(res.filename)}">${t('compare.previewHere')}</button></div>`,
        });
        history.add({ tool: tool.id, toolName: tool.name, input: title, filename: res.filename, info });
      } else {
        const info = tool.info ? tool.info(res) : t('common.done');
        fillRow(li, { title: res.filename, info, filename: res.filename });
        history.add({ tool: tool.id, toolName: tool.name, input: title, filename: res.filename, info });
      }
      return true;
    } catch (err) {
      failRow(li, title, err.message);
      return false;
    }
  }

  resultsEl.addEventListener('click', async (e) => {
    const copyBtn = e.target.closest('[data-copy]');
    if (copyBtn) return copyText(copyBtn.dataset.copy);
    const row = e.target.closest('.result-row');
    const text = row ? $('.ocr-text', row)?.value : '';
    if (e.target.closest('[data-copy-text]')) return copyText(text);
    if (e.target.closest('[data-ocr-ai]')) {
      state.pendingText = text;
      location.hash = '#/ai';
      return;
    }
    const docxBtn = e.target.closest('[data-ocr-docx]');
    if (docxBtn) {
      docxBtn.disabled = true;
      try {
        const name = (row.dataset.name || t('ocr.result')).replace(/\.[^.]+$/, '');
        const res = await ApiClient.postJson('/api/system/export-docx', { title: t('ocr.docTitle', { name }), content: text });
        history.add({ tool: tool.id, toolName: tool.name, input: row.dataset.name, filename: res.filename, info: t('ocr.exported') });
        const a = document.createElement('a');
        a.href = outputUrl(res.filename);
        a.download = res.filename;
        a.click();
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        docxBtn.disabled = false;
      }
    }
  });

  runBtn.addEventListener('click', async () => {
    let values;
    try {
      values = collectFields(tool, form);
    } catch (err) {
      toast(err.message, 'warn');
      return;
    }
    busy = true;
    updateDock();
    let ok = 0;
    let total = 1;
    try {
      if (isCompare) {
        ok += await runOne(slots, values, `${slots[0].name} ⇄ ${slots[1].name}`);
      } else if (many) {
        runBtn.textContent = t('common.working');
        ok += await runOne(files.slice(), values, files.length > 1 ? t('home.manyFiles', { name: files[0].name, n: files.length }) : files[0].name);
      } else {
        const queue = files.slice();
        total = queue.length;
        for (let i = 0; i < queue.length; i++) {
          runBtn.textContent = total > 1 ? t('tool.workingN', { i: i + 1, n: total }) : t('common.working');
          ok += await runOne([queue[i]], values, queue[i].name);
        }
      }
    } finally {
      busy = false;
      runBtn.textContent = t('tool.run');
      updateDock();
    }
    if (ok === total) toast(total > 1 ? t('tool.allDone', { n: total }) : t('common.done'));
    else toast(t('tool.someFailed', { n: total - ok }), 'error');
  });

  const onCaps = () => updateDock();
  window.addEventListener('capabilities', onCaps);
  refreshFiles();
  showResultsArea();
  return () => {
    // 切换语言重绘时保留已选文件
    if (state.keepInputs) handOff(isCompare ? slots.filter(Boolean) : files);
    window.removeEventListener('capabilities', onCaps);
  };
}
