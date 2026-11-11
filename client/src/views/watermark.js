import { officeUrl } from '../utils/hosting.js';
/**
 * 去除水印
 * 两步：上传后列出找到的水印（默认勾选可信项），页面上可框选扫描件的水印，确认后生成结果。
 * 工具页和文档阅读器（弹窗）共用同一个工作区。
 */

import { GROUPS, extOf } from '../tools.js';
import { state, handOff, takePending, history } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, toast, bindDropzone, renderFileList } from '../ui.js';
import { resultActions, bindResultActions } from './tool.js';
import { t } from '../i18n/index.js';

const API = officeUrl('/api/pdf/watermark');
const MIN_BOX = 0.01; // 小于页面 1% 的框视为误触

function clip(text) {
  const s = text.length > 40 ? `${text.slice(0, 40)}…` : text;
  return escapeHtml(s);
}

function candidateLabel(c, isPdf) {
  if (!isPdf) {
    if (c.kind === 'text') return t('wm.cand.wordText', { text: clip(c.text) });
    if (c.kind === 'image') return t('wm.cand.wordImage');
    if (c.kind === 'background') return t('wm.cand.background');
    return t('wm.cand.shape');
  }
  if (c.key === 'annot:watermark') return t('wm.cand.annotWatermark');
  if (c.key === 'annot:stamp') return t('wm.cand.annotStamp');
  if (c.layer) return t('wm.cand.layer', { name: clip(c.layer) });
  if (c.kind === 'text') return c.text ? t('wm.cand.text', { text: clip(c.text) }) : t('wm.cand.invisible');
  if (c.kind === 'image') return t('wm.cand.image');
  if (c.kind === 'form') return t('wm.cand.form');
  return t('wm.cand.marked');
}

function candidateTags(c, isPdf) {
  const tags = [];
  if (isPdf) {
    if (c.every_page) tags.push(t('wm.tag.everyPage'));
    else if (c.page_total === 1) tags.push(t('wm.tag.page', { n: c.first_page }));
    else tags.push(t('wm.tag.pages', { n: c.page_total }));
    if (c.count > c.page_total) tags.push(t('wm.tag.count', { n: c.count }));
    if (c.slanted) tags.push(t('wm.tag.slanted'));
    if (c.translucent) tags.push(t('wm.tag.translucent'));
    if (c.tagged) tags.push(t('wm.tag.tagged'));
  } else {
    c.places.forEach((p) => tags.push(t(`wm.tag.${p}`)));
    if (c.count > 1) tags.push(t('wm.tag.count', { n: c.count }));
    if (c.behind) tags.push(t('wm.tag.behind'));
    if (c.tagged) tags.push(t('wm.tag.wordTagged'));
  }
  return tags.join(' · ');
}

/** 工作区：分析文件、勾选对象、框选区域。onChange 在可执行状态变化时调用。 */
export function mountWatermark(host, { file, onChange = () => {} }) {
  let data = null;
  let page = 0;
  let allPages = false;
  let disposed = false;
  const checked = new Set();
  const regions = [];

  host.innerHTML = html`<div class="progress-track"><div class="progress-fill indeterminate"></div></div>
    <p class="muted">${t('wm.analyzing')}</p>`;

  const fd = new FormData();
  fd.append('file', file);
  ApiClient.upload(`${API}/analyze`, fd).then((res) => {
    if (disposed) return;
    data = res;
    res.candidates.filter((c) => c.preselect).forEach((c) => checked.add(c.key));
    render();
    onChange();
  }).catch((err) => {
    if (disposed) return;
    host.innerHTML = `<p class="error-card">${escapeHtml(err.message)}</p>`;
    onChange();
  });

  function render() {
    const isPdf = data.kind === 'pdf';
    const notice = data.scanned ? `<p class="info-card">${t('wm.scannedHint')}</p>`
      : data.candidates.length ? ''
      : `<p class="info-card warn">${t(isPdf ? 'wm.none.pdf' : 'wm.none.word')}</p>`;
    const list = data.candidates.length ? html`<ul class="wm-list">${data.candidates.map((c, i) => html`
      <li><label class="wm-item">
        <input type="checkbox" data-cand="${i}" ${checked.has(c.key) ? 'checked' : ''}>
        <span><strong>${candidateLabel(c, isPdf)}</strong><small>${escapeHtml(candidateTags(c, isPdf))}</small></span>
      </label></li>`).join('')}</ul>` : '';
    host.innerHTML = html`<div class="wm-workspace">
      ${isPdf ? html`<div class="wm-stage-col">
        <div class="wm-pager">
          <button type="button" class="icon-button" data-page-step="-1" aria-label="${t('wm.prev')}">‹</button>
          <span id="wm-page-label"></span>
          <button type="button" class="icon-button" data-page-step="1" aria-label="${t('wm.next')}">›</button>
        </div>
        <div class="wm-stage-wrap"><div class="wm-stage" id="wm-stage">
          <img id="wm-page" alt="" draggable="false"><div id="wm-boxes"></div>
        </div></div>
        <p class="muted">${t('wm.drawHint')}</p>
        ${data.page_count > 1 ? html`<label class="wm-all"><input type="checkbox" id="wm-all" ${allPages ? 'checked' : ''}><span>${t('wm.allPages')}</span></label>` : ''}
        <p class="info-card warn" id="wm-raster" hidden>${t('wm.rasterWarn')}</p>
      </div>` : ''}
      <div class="wm-list-col">
        <h4 class="wm-heading">${t('wm.found', { n: data.candidates.length })}</h4>
        ${list}${notice}
      </div>
    </div>`;
    host.onchange = onInputChange;
    host.onclick = onClick;
    if (isPdf) {
      bindStage();
      showPage();
    }
  }

  function selectedKeys() {
    return [...checked];
  }

  function showPage() {
    $('#wm-page-label', host).textContent = t('wm.pageOf', { i: page + 1, n: data.page_count });
    host.querySelector('[data-page-step="-1"]').disabled = page === 0;
    host.querySelector('[data-page-step="1"]').disabled = page >= data.page_count - 1;
    const q = new URLSearchParams();
    selectedKeys().forEach((k) => q.append('keys', k));
    const img = $('#wm-page', host);
    img.alt = t('common.pageN', { n: page + 1 });
    img.onerror = () => {
      if (!disposed) toast(t('wm.pageError'), 'error');
    };
    img.src = `${API}/session/${data.token}/page/${page}?${q}`;
    renderBoxes();
  }

  function renderBoxes() {
    const shown = regions.map((r, i) => [r, i]).filter(([r]) => allPages || r.page === page);
    $('#wm-boxes', host).innerHTML = shown.map(([r, i]) => html`<div class="wm-box" style="left:${r.x * 100}%;top:${r.y * 100}%;width:${r.w * 100}%;height:${r.h * 100}%">
      <button type="button" data-remove-box="${i}" aria-label="${t('wm.removeBox')}">×</button></div>`).join('');
    $('#wm-raster', host).hidden = data.scanned || !regions.length;
  }

  function bindStage() {
    const stage = $('#wm-stage', host);
    const point = (e) => {
      const r = stage.getBoundingClientRect();
      return { x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) };
    };
    let start = null;
    let draft = null;
    stage.addEventListener('pointerdown', (e) => {
      if (e.target.closest('button') || e.button !== 0) return;
      e.preventDefault();
      stage.setPointerCapture(e.pointerId);
      start = point(e);
      draft = document.createElement('div');
      draft.className = 'wm-box draft';
      stage.appendChild(draft);
    });
    const rect = (e) => {
      const p = point(e);
      return { x: Math.min(start.x, p.x), y: Math.min(start.y, p.y), w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y) };
    };
    stage.addEventListener('pointermove', (e) => {
      if (!start) return;
      const r = rect(e);
      Object.assign(draft.style, { left: `${r.x * 100}%`, top: `${r.y * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%` });
    });
    const finish = (e) => {
      if (!start) return;
      const r = rect(e);
      draft.remove();
      start = null;
      if (r.w >= MIN_BOX && r.h >= MIN_BOX) {
        regions.push({ page, ...r });
        renderBoxes();
        onChange();
      }
    };
    stage.addEventListener('pointerup', finish);
    stage.addEventListener('pointercancel', () => { if (draft) draft.remove(); start = null; });
  }

  function onInputChange(e) {
    if (e.target.dataset.cand !== undefined) {
      const key = data.candidates[Number(e.target.dataset.cand)].key;
      if (e.target.checked) checked.add(key); else checked.delete(key);
      onChange();
      if (data.kind === 'pdf') showPage();
    } else if (e.target.id === 'wm-all') {
      allPages = e.target.checked;
      renderBoxes();
    }
  }

  function onClick(e) {
    const step = e.target.closest('[data-page-step]');
    if (step) {
      page = Math.min(data.page_count - 1, Math.max(0, page + Number(step.dataset.pageStep)));
      showPage();
      return;
    }
    const remove = e.target.closest('[data-remove-box]');
    if (remove) {
      regions.splice(Number(remove.dataset.removeBox), 1);
      renderBoxes();
      onChange();
    }
  }

  return {
    get canRun() { return !!data && (checked.size > 0 || regions.length > 0); },
    run: () => ApiClient.postJson(`${API}/clean`, { token: data.token, keys: selectedKeys(), regions, all_pages: allPages }),
    dispose() {
      disposed = true;
      host.onchange = null;
      host.onclick = null;
      host.innerHTML = '';
    },
  };
}

/** Shell text; the page editor (pageedit.js) reuses this shell and passes its own text */
function shellLabels(opts) {
  return {
    confirm: t('wm.confirm'), run: t('wm.run'), ready: t('wm.dockReady'), empty: t('wm.dockEmpty'), oneFile: t('wm.oneFile'),
    ...(opts.labels ? opts.labels() : {}),
  };
}

/** Tool page; opts.mount swaps in a different workspace (default: remove watermark) */
export function renderWatermarkTool(view, tool, opts = {}) {
  const L = shellLabels(opts);
  const mount = opts.mount || mountWatermark;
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
            <span class="panel-caption">${t('tool.supports', { exts: tool.accept.join(' ') })}</span>
          </div>
          <div class="dropzone" id="tool-dropzone"><span class="dropzone-icon">⇣</span><strong>${t('tool.drop')}</strong><small>${L.oneFile}</small></div>
          <ul class="file-list" id="tool-files"></ul>
        </section>
        <section class="studio-panel" id="wm-panel" hidden>
          <div class="panel-heading"><div class="section-title"><span class="section-number">02</span><h3>${L.confirm}</h3></div></div>
          <div id="wm-host"></div>
        </section>
      </div>
      <aside class="tool-side">
        <section class="studio-panel">
          <div class="panel-heading"><div class="section-title"><span class="section-number">03</span><h3>${t('tool.results')}</h3></div></div>
          <ul class="result-list" id="results"></ul>
          <div class="empty-state small" id="results-empty"><span class="empty-icon">◌</span>
            <div><strong>${t('tool.readyTitle')}</strong><p>${t('tool.readyText')}</p></div></div>
        </section>
      </aside>
    </div>
    <div class="dock">
      <div class="dock-summary"><strong id="dock-title"></strong><small id="dock-sub"></small></div>
      <button class="dock-primary" id="run-btn" disabled>${L.run}</button>
    </div>`;

  const files = [];
  const runBtn = $('#run-btn', view);
  const resultsEl = $('#results', view);
  let work = null;
  let busy = false;

  function updateDock() {
    runBtn.disabled = busy || !work || !work.canRun;
    $('#dock-title', view).textContent = !files.length ? t('tool.noFiles') : work && work.canRun ? L.ready : L.empty;
    $('#dock-sub', view).textContent = files.length ? files[0].name : t('tool.dockSub');
  }

  function setFile(file) {
    if (work) work.dispose();
    work = null;
    files.length = 0;
    if (file) files.push(file);
    renderFileList($('#tool-files', view), files, { onChange: () => setFile(files[0] || null) });
    $('#wm-panel', view).hidden = !file;
    if (file) work = mount($('#wm-host', view), { file, tool, onChange: updateDock });
    updateDock();
  }

  bindDropzone($('#tool-dropzone', view), { accept: tool.accept, multiple: false, onFiles: ([f]) => setFile(f) });
  bindResultActions(resultsEl);

  runBtn.addEventListener('click', async () => {
    const input = files[0].name;
    busy = true;
    runBtn.textContent = t('common.working');
    updateDock();
    try {
      const res = await work.run();
      const info = tool.info(res);
      const li = document.createElement('li');
      li.className = 'result-row ok';
      li.innerHTML = html`<div class="result-main"><strong title="${escapeHtml(res.filename)}">${escapeHtml(res.filename)}</strong>
        <small class="result-status">${escapeHtml(info)}</small></div>
        <div class="result-actions">${resultActions(res.filename, tool.id)}</div>`;
      resultsEl.prepend(li);
      $('#results-empty', view).hidden = true;
      history.add({ tool: tool.id, toolName: tool.name, input, filename: res.filename, info });
      toast(t('common.done'));
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      busy = false;
      runBtn.textContent = L.run;
      updateDock();
    }
  });

  setFile(takePending().filter((f) => tool.accept.includes(extOf(f.name)))[0] || null);
  return () => {
    // 切换语言重绘时保留已选文件
    if (state.keepInputs) handOff(files);
    if (work) work.dispose();
  };
}

/** 文档阅读器里的弹窗：页面框选需要比右侧面板更大的空间 */
export function openWatermarkDialog({ file, tool, onResult, ...opts }) {
  const L = shellLabels(opts);
  const mount = opts.mount || mountWatermark;
  const dlg = document.createElement('dialog');
  dlg.className = 'preview-dialog wm-dialog';
  dlg.innerHTML = html`
    <div class="preview-head">
      <div><strong>${tool.name}</strong> <small class="muted">${escapeHtml(file.name)}</small></div>
      <div class="preview-actions">
        <button class="dock-primary small" id="wm-dialog-run" disabled>${L.run}</button>
        <button class="icon-button" data-close aria-label="${t('doc.closePanel')}">×</button>
      </div>
    </div>
    <div class="wm-dialog-body" id="wm-dialog-host"></div>`;
  document.body.appendChild(dlg);
  const runBtn = $('#wm-dialog-run', dlg);
  let busy = false;
  const work = mount($('#wm-dialog-host', dlg), { file, tool, onChange: () => { runBtn.disabled = busy || !work.canRun; } });
  const close = () => {
    if (busy) return;
    work.dispose();
    dlg.close();
    dlg.remove();
  };
  dlg.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) close(); });
  dlg.addEventListener('cancel', (e) => { e.preventDefault(); close(); });
  runBtn.addEventListener('click', async () => {
    busy = true;
    runBtn.disabled = true;
    runBtn.textContent = t('common.working');
    try {
      const res = await work.run();
      busy = false;
      close();
      onResult(res);
    } catch (err) {
      busy = false;
      runBtn.disabled = false;
      runBtn.textContent = L.run;
      toast(err.message, 'error');
    }
  });
  dlg.showModal();
}
