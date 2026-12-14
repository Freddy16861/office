/**
 * Page editor: crop, redact, sign, and edit PDF share one workspace.
 * Shows a preview of the current page; the user draws boxes, places text / images / signatures, can drag to move,
 * drag the bottom-right corner to resize, and press × or Delete to remove.
 * Coordinates are fractions of the visible page (0–1); the server converts them to PDF coordinates.
 * The tool page and the reader's dialog share the shells in watermark.js.
 */

import { officeUrl } from '../utils/hosting.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, toast } from '../ui.js';
import { t } from '../i18n/index.js';
import { renderWatermarkTool, openWatermarkDialog } from './watermark.js';

const API = '/api/pdf/edit';
const MIN = 0.008; // boxes smaller than 0.8% of the page count as a click
const MODE_OF = { crop: 'crop', redact: 'redact', sign: 'sign', 'edit-pdf': 'edit', stamp: 'stamp' };
const ANNOT_TOOLS = [['hl', '▆'], ['ul', 'U'], ['so', 'S'], ['box', '▭'], ['note', '✎']];
const ANNOT_KINDS = ANNOT_TOOLS.map(([id]) => id);
const TEXT_MARKUP = ['hl', 'ul', 'so'];
const STAMP_MM = 40; // 常见公章直径
const AUTHOR_KEY = 'froffice.annotAuthor';
const EDIT_TOOLS = [
  ['text', 'T'], ['image', '▧'], ['extract', '✂'], ['rect', '▭'], ['whiteout', '◻'], ['line', '╲'],
];
const PATTERNS = ['id_card', 'phone', 'email', 'bank_card'];
const SIZES = [8, 10, 12, 14, 16, 18, 24, 32, 48];

let seq = 0;
const newId = () => `i${++seq}`;

/** Read an image file → PNG data URL capped at maxSide; optionally turn the white background transparent (for signatures, stamps) */
function loadImage(file, { removeWhite = false, keepRed = false, maxSide = 1600 } = {}) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      const k = Math.min(1, maxSide / Math.max(img.width, img.height));
      const c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(img.width * k));
      c.height = Math.max(1, Math.round(img.height * k));
      const ctx = c.getContext('2d');
      ctx.drawImage(img, 0, 0, c.width, c.height);
      if (keepRed) {
        // 扫描的印章：只留下偏红的像素，其余（白底、黑字、灰色噪点）都变透明
        const d = ctx.getImageData(0, 0, c.width, c.height);
        const p = d.data;
        for (let i = 0; i < p.length; i += 4) {
          const red = p[i] - Math.max(p[i + 1], p[i + 2]);
          if (red < 40) p[i + 3] = 0;
          else if (red < 90) p[i + 3] = Math.round(p[i + 3] * (red - 40) / 50);
        }
        ctx.putImageData(d, 0, 0);
      } else if (removeWhite) {
        const d = ctx.getImageData(0, 0, c.width, c.height);
        const p = d.data;
        for (let i = 0; i < p.length; i += 4) {
          const light = Math.min(p[i], p[i + 1], p[i + 2]);
          if (light > 230) p[i + 3] = 0;
          else if (light > 180) p[i + 3] = Math.round(p[i + 3] * (230 - light) / 50);
        }
        ctx.putImageData(d, 0, 0);
      }
      resolve({ data: c.toDataURL(removeWhite || keepRed || file.type === 'image/png' ? 'image/png' : 'image/jpeg', 0.92), w: c.width, h: c.height });
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error(t('pe.imageError'))); };
    img.src = url;
  });
}

/** Handwritten signature pad; resolves to { data, w, h }, or null if cancelled */
function signaturePad() {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog');
    dlg.className = 'preview-dialog pe-pad-dialog';
    dlg.innerHTML = html`
      <div class="preview-head">
        <div><strong>${t('pe.sign.padTitle')}</strong> <small class="muted">${t('pe.sign.padHint')}</small></div>
        <div class="preview-actions"><button class="icon-button" data-close aria-label="${t('doc.closePanel')}">×</button></div>
      </div>
      <div class="pe-pad-body">
        <canvas class="pe-pad" width="900" height="300"></canvas>
        <div class="pe-pad-actions">
          <span class="pe-colors">${['#111111', '#1f3fbf', '#c62828'].map((c, i) => html`<button type="button" class="pe-swatch ${i === 0 ? 'on' : ''}" data-pen="${c}" style="background:${c}" aria-label="${c}"></button>`).join('')}</span>
          <button type="button" class="quiet-button small" data-clear>${t('pe.sign.clear')}</button>
          <span class="spacer"></span>
          <button type="button" class="dock-primary small" data-ok>${t('pe.sign.use')}</button>
        </div>
      </div>`;
    document.body.appendChild(dlg);
    const canvas = $('canvas', dlg);
    const ctx = canvas.getContext('2d');
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.lineWidth = 5;
    ctx.strokeStyle = '#111111';
    let drawing = false;
    let last = null;
    let inked = false;
    const pos = (e) => {
      const r = canvas.getBoundingClientRect();
      return { x: (e.clientX - r.left) * canvas.width / r.width, y: (e.clientY - r.top) * canvas.height / r.height };
    };
    canvas.addEventListener('pointerdown', (e) => {
      canvas.setPointerCapture(e.pointerId);
      drawing = true;
      last = pos(e);
      ctx.beginPath();
      ctx.arc(last.x, last.y, ctx.lineWidth / 2, 0, Math.PI * 2);
      ctx.fillStyle = ctx.strokeStyle;
      ctx.fill();
      inked = true;
    });
    canvas.addEventListener('pointermove', (e) => {
      if (!drawing) return;
      const p = pos(e);
      const mid = { x: (last.x + p.x) / 2, y: (last.y + p.y) / 2 };
      ctx.beginPath();
      ctx.moveTo(last.x, last.y);
      ctx.quadraticCurveTo(last.x, last.y, mid.x, mid.y);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
      last = p;
    });
    const stop = () => { drawing = false; };
    canvas.addEventListener('pointerup', stop);
    canvas.addEventListener('pointercancel', stop);
    const finish = (value) => { dlg.close(); dlg.remove(); resolve(value); };
    dlg.addEventListener('click', (e) => {
      const pen = e.target.closest('[data-pen]');
      if (pen) {
        ctx.strokeStyle = pen.dataset.pen;
        dlg.querySelectorAll('[data-pen]').forEach((b) => b.classList.toggle('on', b === pen));
      } else if (e.target.closest('[data-clear]')) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        inked = false;
      } else if (e.target.closest('[data-close]')) {
        finish(null);
      } else if (e.target.closest('[data-ok]')) {
        if (!inked) { toast(t('pe.sign.empty'), 'warn'); return; }
        finish(trimCanvas(canvas));
      }
    });
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); finish(null); });
    dlg.showModal();
  });
}

/** Trim transparent margins and export PNG */
function trimCanvas(canvas) {
  const { width, height } = canvas;
  const px = canvas.getContext('2d').getImageData(0, 0, width, height).data;
  let x0 = width; let y0 = height; let x1 = -1; let y1 = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (px[(y * width + x) * 4 + 3] > 8) {
        if (x < x0) x0 = x; if (x > x1) x1 = x;
        if (y < y0) y0 = y; if (y > y1) y1 = y;
      }
    }
  }
  const pad = 8;
  x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad);
  x1 = Math.min(width - 1, x1 + pad); y1 = Math.min(height - 1, y1 + pad);
  const out = document.createElement('canvas');
  out.width = x1 - x0 + 1;
  out.height = y1 - y0 + 1;
  out.getContext('2d').drawImage(canvas, x0, y0, out.width, out.height, 0, 0, out.width, out.height);
  return { data: out.toDataURL('image/png'), w: out.width, h: out.height };
}

function today() {
  const d = new Date();
  return t('pe.sign.dateFormat', { y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate(), mm: String(d.getMonth() + 1).padStart(2, '0'), dd: String(d.getDate()).padStart(2, '0') });
}

/** Workspace. The interface matches mountWatermark: { canRun, run, dispose } */
export function mountPageEditor(host, { file, tool, initialPage = 0, inlinePage, onChange: notifyChange = () => {} }) {
  const mode = MODE_OF[tool.id];
  let data = null; // { token, page_count, pages: [{ w, h }] }
  let page = initialPage;
  let stage;
  const nativeEdits = new Map();
  let nativeSelection;
  let imageSelection = null;
  const removedImages = new Map();
  const movedImages = new Map();
  const regionEdits = new Map();
  const showWholeParents = new Set();
  let currentNativeEntries = new Map(); // key -> { kind, id, parent_id, x, y, w, h }
  let dragging = false;
  let suppressClick = false;
  let imageRequest = 0;
  let disposed = false;
  let items = [];
  let selected = null;
  let active = mode === 'crop' ? 'crop' : mode === 'redact' ? 'redact' : null;
  let pendingImage = null; // edit: the image chosen and waiting to be placed
  const signatures = []; // sign: [{ data, w, h }]
  let sigIndex = -1;
  const style = { size: 14, color: '#111111', shape: '#d32f2f' };
  const crop = { auto: false, allPages: true, padding: 5 };
  let removeWhite = true;
  let lastFind = null;
  const stamps = []; // stamp: [{ data, w, h }]
  let stampIndex = -1;
  let keepRed = true;
  const seam = { on: false, y: 0.5, size: STAMP_MM, side: 'right' };
  let existing = []; // annotate: 文件里已有的批注
  const deleted = new Set(); // 要删除的已有批注 xref
  let author = '';
  try { author = localStorage.getItem(AUTHOR_KEY) || ''; } catch (_) { /* 无痕模式 */ }

  host.innerHTML = html`<div class="progress-track"><div class="progress-fill indeterminate"></div></div><p class="muted">${t('pe.opening')}</p>`;
  function uploadSource(source) {
    const fd = new FormData();
    fd.append('file', source);
    return ApiClient.upload(`${API}/open`, fd);
  }

  uploadSource(file).then((res) => {
    if (disposed) return;
    data = res;
    render();
    onChange();
    if (mode === 'edit') loadExisting();
  }).catch((err) => {
    if (disposed) return;
    host.innerHTML = `<p class="error-card">${escapeHtml(err.message)}</p>`;
    onChange();
  });

  /* ---------- layout ---------- */
  function render() {
    host.innerHTML = html`<div class="pe-root">
      ${toolbarHtml()}
      <div class="wm-workspace">
        <div class="wm-stage-col">
          <div class="wm-pager" ${inlinePage && data.page_count === 1 ? 'hidden' : ''}>
            <button type="button" class="icon-button" data-page-step="-1" aria-label="${t('wm.prev')}">‹</button>
            <span id="pe-page-label"></span>
            <button type="button" class="icon-button" data-page-step="1" aria-label="${t('wm.next')}">›</button>
          </div>
          <div class="wm-stage-wrap"><div class="wm-stage pe-stage pe-mode-${mode}" id="pe-stage" tabindex="0">
            <img id="pe-page" alt="" draggable="false"><div class="pe-items" id="pe-items"></div>
          </div></div>
          <p class="muted" id="pe-hint"></p>
        </div>
        <div class="wm-list-col" id="pe-side"${inlinePage ? ' popover' : ''}></div>
      </div>
      ${inlinePage ? html`<button type="button" class="quiet-button small" id="pe-options" popovertarget="pe-side">${tool.name} · ${t('doc.editOptions')}</button>` : ''}
    </div>`;
    host.onmousedown = (event) => {
      const tool = event.target.closest('[data-tool]');
      if (tool && TEXT_MARKUP.includes(tool.dataset.tool) && nativeSelection) event.preventDefault();
    };
    host.onclick = onClick;
    host.onchange = onInput;
    host.oninput = onInput;
    stage = $('#pe-stage', host);
    if (inlinePage) stage.addEventListener('click', onClick);
    bindStage();
    renderSide();
    showPage();
    if (inlinePage) {
      const options = $('#pe-options', host);
      const side = $('#pe-side', host);
      const positionOptions = () => {
        const { bottom } = options.getBoundingClientRect();
        side.style.top = `${bottom + 8}px`;
      };
      options.addEventListener('click', positionOptions);
      if (['sign', 'stamp', 'crop', 'redact'].includes(mode)) {
        positionOptions();
        side.showPopover();
      }
    }
  }

  function toolbarHtml() {
    if (mode !== 'edit') return '';
    return html`<div class="pe-toolbar" role="toolbar" aria-label="${tool.name}">
      ${EDIT_TOOLS.map(([id, icon]) => html`<button type="button" class="pe-tool" data-tool="${id}" aria-pressed="false" title="${t(`pe.tool.${id}.hint`)}">
        <span aria-hidden="true">${icon}</span>${t(`pe.tool.${id}`)}</button>`).join('')}
      <span class="pe-tool-sep"></span>
      <label class="pe-mini">${t('pe.fontSize')}<select data-style="size">${SIZES.map((n) => `<option value="${n}" ${n === style.size ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <label class="pe-mini">${t('pe.textColor')}<input type="color" data-style="color" value="${style.color}"></label>
      <label class="pe-mini">${t('pe.shapeColor')}<input type="color" data-style="shape" value="${style.shape}"></label>
      <span class="pe-tool-sep" aria-hidden="true"></span>
      ${ANNOT_TOOLS.map(([id, icon]) => html`<button type="button" class="pe-tool" data-tool="${id}" aria-pressed="false" title="${t(`pe.annot.${id}.hint`)}">
        <span aria-hidden="true" class="pe-ico-${id}">${icon}</span>${t(`pe.annot.${id}`)}</button>`).join('')}
      <input type="file" accept="image/png,image/jpeg,image/webp,image/bmp" id="pe-image-file" hidden>
    </div>`;
  }

  function renderSide() {
    const side = $('#pe-side', host);
    if (mode === 'crop') {
      side.innerHTML = html`<h4 class="wm-heading">${t('pe.crop.heading')}</h4>
        <fieldset class="mode-switch pe-switch"><label><input type="radio" name="pe-crop-mode" value="manual" ${crop.auto ? '' : 'checked'}><span>${t('pe.crop.manual')}</span></label>
          <label><input type="radio" name="pe-crop-mode" value="auto" ${crop.auto ? 'checked' : ''}><span>${t('pe.crop.auto')}</span></label></fieldset>
        ${crop.auto ? html`<p class="info-card">${t('pe.crop.autoHint')}</p>
          <label class="pe-row">${t('pe.crop.padding')}<input type="number" min="0" max="50" step="1" id="pe-crop-pad" value="${crop.padding}"></label>`
        : html`<p class="muted">${t('pe.crop.manualHint')}</p>
          ${data.page_count > 1 ? html`<label class="wm-all"><input type="checkbox" id="pe-crop-all" ${crop.allPages ? 'checked' : ''}><span>${t('pe.crop.allPages')}</span></label>` : ''}`}`;
    } else if (mode === 'redact') {
      side.innerHTML = html`<h4 class="wm-heading">${t('pe.redact.findHeading')}</h4>
        <textarea id="pe-terms" class="pe-terms" rows="3" placeholder="${t('pe.redact.termsPlaceholder')}"></textarea>
        <div class="pe-checks">${PATTERNS.map((p) => html`<label class="wm-all"><input type="checkbox" data-pattern="${p}"><span>${t(`pe.redact.${p}`)}</span></label>`).join('')}</div>
        <button type="button" class="quiet-button small" data-find>${t('pe.redact.find')}</button>
        <p class="muted" id="pe-find-result">${lastFind == null ? '' : t('pe.redact.found', { n: lastFind })}</p>
        <h4 class="wm-heading">${t('pe.redact.marked', { n: items.length })}</h4>
        <p class="muted">${t('pe.redact.drawHint')}</p>
        ${items.length ? html`<button type="button" class="text-button" data-clear-all>${t('pe.clearAll')}</button>` : ''}
        <p class="info-card warn">${t('pe.redact.warn')}</p>`;
    } else if (mode === 'stamp') {
      side.innerHTML = html`<h4 class="wm-heading">${t('pe.stamp.heading')}</h4>
        <div class="pe-sig-actions">
          <button type="button" class="quiet-button small" data-upload-stamp>⇡ ${t('pe.stamp.upload')}</button>
          <input type="file" accept="image/png,image/jpeg,image/webp,image/bmp" id="pe-stamp-file" hidden>
        </div>
        <label class="wm-all"><input type="checkbox" id="pe-keep-red" ${keepRed ? 'checked' : ''}><span>${t('pe.stamp.keepRed')}</span></label>
        ${stamps.length ? html`<div class="pe-sigs">${stamps.map((s, i) => html`<button type="button" class="pe-sig ${i === stampIndex ? 'on' : ''}" data-stamp="${i}" aria-pressed="${i === stampIndex}">
          <img src="${s.data}" alt="${t('pe.stamp.item', { n: i + 1 })}"></button>`).join('')}</div>
          <p class="muted">${t('pe.stamp.placeHint')}</p>` : html`<p class="muted">${t('pe.stamp.none')}</p>`}
        <h4 class="wm-heading pe-gap">${t('pe.stamp.seam')}</h4>
        <label class="wm-all"><input type="checkbox" id="pe-seam" ${seam.on ? 'checked' : ''} ${stampIndex < 0 || data.page_count < 2 ? 'disabled' : ''}><span>${t('pe.stamp.seamOn', { n: data.page_count })}</span></label>
        ${seam.on ? html`<label class="pe-row">${t('pe.stamp.seamY')}<input type="range" min="0.1" max="0.9" step="0.01" id="pe-seam-y" value="${seam.y}"></label>
          <label class="pe-row">${t('pe.stamp.size')}<input type="number" min="20" max="80" step="1" id="pe-seam-size" value="${seam.size}"></label>
          <fieldset class="mode-switch pe-switch"><label><input type="radio" name="pe-seam-side" value="right" ${seam.side === 'right' ? 'checked' : ''}><span>${t('pe.stamp.right')}</span></label>
            <label><input type="radio" name="pe-seam-side" value="left" ${seam.side === 'left' ? 'checked' : ''}><span>${t('pe.stamp.left')}</span></label></fieldset>
          <p class="muted">${t('pe.stamp.seamHint')}</p>` : ''}
        ${data.page_count < 2 ? html`<p class="muted">${t('pe.stamp.seamOnePage')}</p>` : ''}
        ${selectedHtml()}
        <p class="info-card warn">${t('pe.stamp.warn')}</p>`;
    } else if (mode === 'edit') {
      side.innerHTML = html`<h4 class="wm-heading">${t('pe.edit.heading', { n: items.length })}</h4>
        ${items.length ? html`<button type="button" class="text-button" data-clear-all>${t('pe.clearAll')}</button>` : ''}
        <label class="pe-row pe-author">${t('pe.annot.author')}<input type="text" id="pe-author" maxlength="60" value="${escapeHtml(author)}" placeholder="${t('pe.annot.authorPlaceholder')}"></label>
        ${selectedHtml()}
        <h4 class="wm-heading pe-gap">${t('pe.annot.added', { n: items.filter((item) => ANNOT_KINDS.includes(item.type)).length })}</h4>
        <h4 class="wm-heading">${t('pe.annot.existing', { n: existing.length })}</h4>
        ${existing.length ? html`<ul class="wm-list pe-existing-list">${existing.map((a) => html`<li><label class="wm-item">
          <input type="checkbox" data-del-annot="${a.xref}" ${deleted.has(a.xref) ? 'checked' : ''}>
          <span><strong>${t(`pe.annot.kind.${a.kind}`, {}) || a.kind} · ${t('common.pageN', { n: a.page + 1 })}</strong>
          <small>${escapeHtml([a.author, a.content].filter(Boolean).join('：').slice(0, 80)) || t('pe.annot.noText')}</small></span></label></li>`).join('')}</ul>
          <p class="muted">${t('pe.annot.deleteHint')}</p>` : html`<p class="muted">${t('pe.annot.none')}</p>`}`;
    } else if (mode === 'sign') {
      side.innerHTML = html`<h4 class="wm-heading">${t('pe.sign.heading')}</h4>
        <div class="pe-sig-actions">
          <button type="button" class="quiet-button small" data-draw-sig>✍ ${t('pe.sign.draw')}</button>
          <button type="button" class="quiet-button small" data-upload-sig>⇡ ${t('pe.sign.upload')}</button>
          <input type="file" accept="image/png,image/jpeg,image/webp,image/bmp" id="pe-sig-file" hidden>
        </div>
        <label class="wm-all"><input type="checkbox" id="pe-remove-white" ${removeWhite ? 'checked' : ''}><span>${t('pe.sign.removeWhite')}</span></label>
        ${signatures.length ? html`<div class="pe-sigs">${signatures.map((s, i) => html`<button type="button" class="pe-sig ${i === sigIndex ? 'on' : ''}" data-sig="${i}" aria-pressed="${i === sigIndex}">
          <img src="${s.data}" alt="${t('pe.sign.item', { n: i + 1 })}"></button>`).join('')}</div>
          <p class="muted">${t('pe.sign.placeHint')}</p>` : html`<p class="muted">${t('pe.sign.none')}</p>`}
        <button type="button" class="quiet-button small" data-add-date>📅 ${t('pe.sign.addDate')}</button>
        ${selectedHtml()}`;
    }
  }

  function selectedHtml() {
    const it = items.find((x) => x.id === selected);
    if (!it) {
      const orig = imageSelection ? currentNativeEntries.get(imageSelection) : null;
      if (!orig) return '';
      const parentKey = orig.parent_id ? `${page}:${orig.parent_id}` : '';
      return html`<div class="pe-selected pe-selected-col">
        <strong>${t(orig.kind === 'region' ? 'pe.splitRegion' : 'pe.originalImage')}</strong>
        ${parentKey ? html`<button type="button" class="quiet-button small" data-select-parent="${escapeHtml(parentKey)}">${t('pe.selectParentImage')}</button>` : ''}
        <button type="button" class="text-button" data-remove-original="${escapeHtml(imageSelection)}">${t('pe.delete')}</button>
      </div>`;
    }
    if (ANNOT_KINDS.includes(it.type)) {
      return html`<div class="pe-selected pe-selected-col">
        <strong>${t(`pe.annot.${it.type}`)}</strong>
        <textarea id="pe-comment" class="pe-terms" rows="3" placeholder="${t(it.type === 'note' ? 'pe.annot.notePlaceholder' : 'pe.annot.commentPlaceholder')}">${escapeHtml(it.comment || '')}</textarea>
        <button type="button" class="text-button" data-delete-selected>${t('pe.delete')}</button>
      </div>`;
    }
    return html`<div class="pe-selected">
      <strong>${t(`pe.kind.${it.type}`)}</strong>
      ${data.page_count > 1 ? html`<label class="wm-all"><input type="checkbox" id="pe-every" ${it.page === -1 ? 'checked' : ''}><span>${t('pe.everyPage')}</span></label>` : ''}
      <button type="button" class="text-button" data-delete-selected>${t('pe.delete')}</button>
    </div>`;
  }

  function hint() {
    if (mode === 'crop') return crop.auto ? '' : t('pe.hint.crop');
    if (mode === 'redact') return t('pe.hint.redact');
    if (mode === 'sign') return sigIndex >= 0 ? t('pe.hint.sign') : t('pe.hint.signNone');
    if (mode === 'stamp') return stampIndex >= 0 ? t('pe.hint.stamp') : t('pe.hint.stampNone');
    if (ANNOT_KINDS.includes(active)) return t(`pe.annot.${active}.hint`);
    if (active === 'image' && !pendingImage) return t('pe.hint.imagePick');
    return active ? t(`pe.hint.${active}`) : t('pe.hint.pickTool');
  }

  /* ---------- page and item rendering ---------- */
  function showPage() {
    $('#pe-page-label', host).textContent = t('wm.pageOf', { i: page + 1, n: data.page_count });
    host.querySelector('[data-page-step="-1"]').disabled = page === 0;
    host.querySelector('[data-page-step="1"]').disabled = page >= data.page_count - 1;
    if (mode === 'edit') loadNativeImages();
    if (inlinePage) {
      inlinePage(page, stage);
      if (mode === 'edit') loadNativeText();
      renderItems();
      syncToolbar();
      return;
    }
    const img = $('#pe-page', host);
    img.alt = t('common.pageN', { n: page + 1 });
    img.onload = () => renderItems();
    img.onerror = () => { if (!disposed) toast(t('wm.pageError'), 'error'); };
    img.src = officeUrl(`${API}/${data.token}/page/${page}?width=1200`);
    renderItems();
    syncToolbar();
  }

  const isRegionKind = (kind) => kind === 'region' || kind === 'vector' || kind === 'annot';

  function entrySrcUrl(index, entry) {
    const token = data.token;
    if (entry.kind === 'vector') {
      return officeUrl(`${API}/${token}/image/${index}?kind=vector&x=${entry.x}&y=${entry.y}&w=${entry.w}&h=${entry.h}`);
    }
    if (entry.kind === 'annot') {
      return officeUrl(`${API}/${token}/image/${index}?kind=annot&annot_xref=${entry.annot_xref}`);
    }
    if (entry.kind === 'region') {
      return officeUrl(`${API}/${token}/image/${index}?id=${encodeURIComponent(entry.parent_id)}&x=${entry.x}&y=${entry.y}&w=${entry.w}&h=${entry.h}&transparent=1`);
    }
    return officeUrl(`${API}/${token}/image/${index}?id=${encodeURIComponent(entry.id)}`);
  }

  /* Preview background = the page as saving would leave it after removing every object the user
     moved or deleted, rendered by the server with the same removal code as save. Moved copies are
     drawn on top. The white covers below are only a stand-in until that render arrives. */
  let baseKey = '';
  let baseTimer = 0;
  let baseLoading = false;
  function removalSpec(index) {
    const del = { move: 'delete', vector_move: 'vector_delete', annot_move: 'annot_delete', extract_move: 'extract_delete' };
    const regions = [...regionEdits.values()].filter((r) => r.page === index)
      .map(({ page: p, parent_id, annot_xref, action, src, remove_white }) => ({
        page: p, parent_id, ...(annot_xref ? { annot_xref } : {}), action: del[action] || action, src, remove_white,
      }))
      .concat(items.filter((it) => it.type === 'extract' && it.page === index)
        .map((it) => ({ page: index, parent_id: null, action: 'extract_delete', src: it.src, remove_white: true })));
    const images = [...removedImages.values(), ...movedImages.values()].filter((m) => m.page === index)
      .map(({ page: p, id }) => ({ page: p, id }));
    const texts = [...nativeEdits.values()].filter((r) => r.page === index && r.x != null)
      .map(({ page: p, span }) => ({ page: p, span, text: '' }));
    const annots = existing.filter((a) => a.page === index && deleted.has(a.xref)).map(({ page: p, xref }) => ({ page: p, xref }));
    if (!regions.length && !images.length && !texts.length && !annots.length) return null;
    return { region_edits: regions, delete_images: images, replacements: texts, delete_annotations: annots };
  }

  function scheduleBase() {
    clearTimeout(baseTimer);
    baseTimer = setTimeout(updateBase, 120);
  }

  function updateBase() {
    if (disposed || !stage || !data?.token) return;
    const index = page;
    const spec = mode === 'edit' ? removalSpec(index) : null;
    const key = spec ? `${data.token}|${index}|${imageRequest}|${JSON.stringify(spec)}` : '';
    if (key === baseKey && (!spec || baseLoading || stage.querySelector(':scope > .pe-base'))) return;
    baseKey = key;
    let base = stage.querySelector(':scope > .pe-base');
    if (!spec) {
      base?.remove();
      stage.classList.remove('pe-has-base');
      return;
    }
    const width = Math.min(2000, Math.max(1200, Math.ceil(stage.clientWidth * (window.devicePixelRatio || 1) * 1.5 / 200) * 200));
    const url = officeUrl(`${API}/${data.token}/page/${index}/without?width=${width}&r=${imageRequest}&spec=${encodeURIComponent(JSON.stringify(spec))}`);
    const img = new Image();
    img.alt = '';
    img.draggable = false;
    img.className = 'pe-base';
    baseLoading = true;
    img.onload = () => {
      if (baseKey === key) baseLoading = false;
      if (disposed || baseKey !== key || page !== index) return;
      stage.querySelector(':scope > .pe-base')?.remove();
      stage.prepend(img);
      stage.classList.add('pe-has-base');
    };
    img.onerror = () => { if (baseKey === key) { baseKey = ''; baseLoading = false; } };
    img.src = url;
    // Until the new render arrives the old background would show stale removals; fall back to the covers.
    if (base) { base.remove(); stage.classList.remove('pe-has-base'); }
  }

  function onChange() {
    scheduleBase();
    notifyChange();
  }

  let cachedNativePage = null;

  function renderOriginalImages(index = page) {
    $('.pe-original-images', stage)?.remove();
    if (!cachedNativePage || cachedNativePage.index !== index || cachedNativePage.token !== data.token) return;
    const { images = [], regions = [] } = cachedNativePage;
    const byParent = new Map();
    for (const r of regions) {
      if (r.parent_id == null) continue;
      if (!byParent.has(r.parent_id)) byParent.set(r.parent_id, []);
      byParent.get(r.parent_id).push(r);
    }
    const entries = [];
    for (const image of images) {
      const subs = byParent.get(image.id) || [];
      if (subs.length > 0 && !showWholeParents.has(`${index}:${image.id}`)) {
        for (const r of subs) entries.push({ kind: 'region', id: r.id, parent_id: r.parent_id, annot_xref: null, x: r.x, y: r.y, w: r.w, h: r.h });
      } else {
        entries.push({ kind: 'native', id: image.id, parent_id: null, annot_xref: null, x: image.x, y: image.y, w: image.w, h: image.h });
      }
    }
    for (const r of regions) {
      if (r.parent_id == null) {
        entries.push({ kind: r.kind || 'vector', id: r.id, parent_id: null, annot_xref: r.annot_xref ?? null, x: r.x, y: r.y, w: r.w, h: r.h });
      }
    }
    entries.sort((a, b) => b.w * b.h - a.w * a.h);
    currentNativeEntries = new Map();

    const layer = document.createElement('div');
    layer.className = 'pe-original-images';
    layer.inert = active !== null;
    const masks = [];
    const boxes = [];

    for (const entry of entries) {
      const key = `${index}:${entry.id}`;
      currentNativeEntries.set(key, entry);
      const edit = isRegionKind(entry.kind) ? regionEdits.get(key) : movedImages.get(key);
      const deleted = isRegionKind(entry.kind) ? ['delete', 'vector_delete', 'annot_delete'].includes(edit?.action) : removedImages.has(key);
      const movedBox = isRegionKind(entry.kind) ? (['move', 'vector_move', 'annot_move'].includes(edit?.action) ? edit.dst : null) : edit;
      const cur = movedBox || entry;

      if (deleted || movedBox) {
        const mask = document.createElement('div');
        mask.className = 'pe-original-mask';
        mask.dataset.originalMask = key;
        Object.assign(mask.style, { left: `${entry.x * 100}%`, top: `${entry.y * 100}%`, width: `${entry.w * 100}%`, height: `${entry.h * 100}%` });
        masks.push(mask);
      }

      const box = document.createElement('div');
      box.className = `pe-original-image${movedBox ? ' moved' : ''}${imageSelection === key ? ' selected' : ''}`;
      box.dataset.originalImage = key;
      box.tabIndex = 0;
      box.setAttribute('role', 'button');
      box.setAttribute('aria-label', t(isRegionKind(entry.kind) ? 'pe.splitRegion' : 'pe.originalImage'));
      box.setAttribute('aria-pressed', String(imageSelection === key));
      Object.assign(box.style, { left: `${cur.x * 100}%`, top: `${cur.y * 100}%`, width: `${cur.w * 100}%`, height: `${cur.h * 100}%` });
      box.hidden = deleted;

      const preview = document.createElement('img');
      preview.alt = '';
      preview.draggable = false;
      if (movedBox) preview.src = edit.srcUrl || entrySrcUrl(index, entry);

      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'pe-del';
      remove.dataset.removeOriginal = key;
      remove.setAttribute('aria-label', t('pe.delete'));
      remove.textContent = '×';

      const grip = document.createElement('span');
      grip.className = 'pe-grip';
      grip.setAttribute('aria-hidden', 'true');
      grip.title = t('pe.move');
      grip.textContent = '✥';

      const handle = document.createElement('span');
      handle.className = 'pe-handle';
      handle.dataset.resizeOriginal = key;
      handle.setAttribute('aria-hidden', 'true');

      box.append(preview, remove, grip, handle);
      boxes.push(box);
    }
    layer.append(...masks, ...boxes);
    stage.prepend(layer);
  }

  async function loadNativeImages() {
    const request = ++imageRequest;
    const index = page;
    const token = data.token;
    const target = stage;
    imageSelection = null;
    cachedNativePage = null;
    currentNativeEntries = new Map();
    $('.pe-original-images', stage)?.remove();
    try {
      const res = await ApiClient.request(`${API}/${token}/images/${index}`);
      if (disposed || request !== imageRequest || target !== stage || token !== data.token || index !== page) return;
      cachedNativePage = { index, token, images: res.images || [], regions: res.regions || [] };
      renderOriginalImages(index);
    } catch (err) {
      if (!disposed && request === imageRequest) toast(err.message, 'error');
    }
  }

  function ensureOriginalPreview(key, box) {
    const entry = currentNativeEntries.get(key);
    const imgEl = box?.querySelector('img');
    if (entry && imgEl && !imgEl.getAttribute('src')) {
      imgEl.src = entrySrcUrl(page, entry);
    }
  }

  function selectOriginalImage(key) {
    imageSelection = key;
    if (key) selected = null;
    renderItems();
    stage.querySelectorAll('[data-original-image]').forEach((box) => {
      const on = box.dataset.originalImage === key;
      box.classList.toggle('selected', on);
      box.setAttribute('aria-pressed', String(on));
      if (on) ensureOriginalPreview(key, box);
    });
    renderSide();
  }

  function removeOriginalImage(key) {
    const entry = currentNativeEntries.get(key);
    const split = key.indexOf(':');
    const pg = Number(key.slice(0, split));
    const id = key.slice(split + 1);
    if (isRegionKind(entry?.kind)) {
      const action = entry.kind === 'vector' ? 'vector_delete' : entry.kind === 'annot' ? 'annot_delete' : 'delete';
      regionEdits.set(key, {
        page: pg,
        parent_id: entry.parent_id,
        annot_xref: entry.annot_xref ?? null,
        action,
        src: { x: entry.x, y: entry.y, w: entry.w, h: entry.h },
        dst: null,
        remove_white: true,
      });
    } else {
      movedImages.delete(key);
      removedImages.set(key, { page: pg, id });
    }
    imageSelection = null;
    renderOriginalImages(page);
    renderSide();
    stage.focus({ preventScroll: true });
    onChange();
  }

  async function loadNativeText() {
    $('.pe-native-layer', stage)?.remove();
    nativeSelection = null;
    const index = page;
    const token = data.token;
    const targetStage = stage;
    let spans;
    try {
      ({ spans } = await ApiClient.request(`${API}/${token}/text/${index}`));
    } catch (err) {
      if (!disposed && page === index) toast(err.message, 'error');
      return;
    }
    if (disposed || page !== index || data.token !== token || stage !== targetStage || !spans.length) return;
    if (TEXT_MARKUP.includes(active)) active = null;

    const { w, h } = data.pages[index];
    const layer = document.createElement('div');
    layer.className = 'pe-native-layer';
    layer.inert = active !== null;
    for (const span of spans) {
      const [x0, y0, x1, y1] = span.bbox;
      const orig = { x: x0 / w, y: y0 / h, w: (x1 - x0) / w, h: (y1 - y0) / h };
      const key = `${index}:${span.id}`;
      const saved = nativeEdits.get(key);
      const moved = saved && saved.x != null;
      const cur = moved ? saved : orig;

      const mask = document.createElement('div');
      mask.className = 'pe-native-mask';
      mask.hidden = !moved;
      Object.assign(mask.style, {
        left: `${orig.x * 100}%`, top: `${orig.y * 100}%`,
        width: `${orig.w * 100}%`, height: `${orig.h * 100}%`,
      });

      const boxEl = document.createElement('div');
      boxEl.className = `pe-native-box${moved ? ' moved' : ''}`;
      Object.assign(boxEl.style, {
        left: `${cur.x * 100}%`, top: `${cur.y * 100}%`,
        width: `${cur.w * 100}%`, height: `${cur.h * 100}%`,
      });

      const input = document.createElement('input');
      input.type = 'text';
      input.maxLength = 2000;
      input.spellcheck = false;
      input.setAttribute('aria-label', span.text);
      input.value = saved?.text ?? span.text;
      input.classList.toggle('changed', nativeEdits.has(key));
      input.style.fontSize = `${span.size / w * 100}cqw`;

      const grip = document.createElement('span');
      grip.className = 'pe-native-grip';
      grip.dataset.moveText = key;
      grip.setAttribute('aria-hidden', 'true');
      grip.title = t('pe.move');
      grip.textContent = '✥';

      input.addEventListener('focus', () => { nativeSelection = { input, span, boxEl, mask, orig, key }; });
      input.addEventListener('input', () => {
        const prev = nativeEdits.get(key);
        const isMoved = prev && prev.x != null;
        if (input.value === span.text && !isMoved) nativeEdits.delete(key);
        else nativeEdits.set(key, { page: index, span: span.id, text: input.value, ...(isMoved ? { x: prev.x, y: prev.y, w: prev.w, h: prev.h } : {}) });
        input.classList.toggle('changed', nativeEdits.has(key));
        onChange();
      });

      boxEl.append(input, grip);
      boxEl._nativeMeta = { key, span, input, mask, orig, cur: { ...cur } };
      layer.append(mask, boxEl);
    }
    $('.pe-native-layer', stage)?.remove();
    stage.prepend(layer);
    syncToolbar();
  }

  function markSelectedText(kind) {
    const { input, span } = nativeSelection || {};
    if (!input || input.selectionStart === input.selectionEnd) {
      toast(t('pe.annot.selectText'), 'info');
      return;
    }
    if (input.value !== span.text) {
      toast(t('pe.annot.saveTextFirst'), 'info');
      return;
    }
    const start = Array.from(input.value.slice(0, input.selectionStart)).length;
    const end = Array.from(input.value.slice(0, input.selectionEnd)).length;
    const boxes = span.glyphs.slice(start, end).filter(([x0, y0, x1, y1]) => x1 > x0 && y1 > y0);
    if (!boxes.length) return;
    const x = Math.min(...boxes.map((b) => b[0]));
    const y = Math.min(...boxes.map((b) => b[1]));
    const right = Math.max(...boxes.map((b) => b[2]));
    const bottom = Math.max(...boxes.map((b) => b[3]));
    const { w, h } = data.pages[page];
    create(kind, { x: x / w, y: y / h, w: (right - x) / w, h: (bottom - y) / h, exact_selection: true });
    input.setSelectionRange(input.selectionEnd, input.selectionEnd);
  }

  function syncToolbar() {
    scheduleBase();
    host.querySelectorAll('[data-tool]').forEach((b) => {
      const on = b.dataset.tool === active;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
    const h = $('#pe-hint', host);
    if (h) h.textContent = hint();
    if (stage) {
      stage.classList.toggle('placing', !!placingKind());
      stage.classList.toggle('pe-editing-overlay', active !== null);
      const layer = $('.pe-native-layer', stage);
      if (layer) layer.inert = active !== null;
      const imageLayer = $('.pe-original-images', stage);
      if (imageLayer) imageLayer.inert = active !== null;
    }
  }

  function onPage(it) {
    if (mode === 'crop' && crop.allPages) return true;
    return it.page === -1 || it.page === page;
  }

  /** Font size in pt → pixel size on the preview */
  function ptScale() {
    const img = $('#pe-page', host);
    const w = inlinePage ? stage.clientWidth : img?.clientWidth;
    return w ? w / data.pages[page].w : 1;
  }

  function itemInner(it) {
    if (it.type === 'text') {
      return html`<div class="pe-text" contenteditable="${it.id === selected ? 'true' : 'false'}" spellcheck="false"
        style="font-size:${(it.size * ptScale()).toFixed(2)}px;color:${it.color};text-align:${it.align || 'left'}">${escapeHtml(it.text || '')}</div>`;
    }
    if (it.type === 'image' || it.type === 'signature' || it.type === 'stamp' || it.type === 'extract') return `<img src="${it.data}" alt="" draggable="false">`;
    if (it.type === 'note') return '<span class="pe-note-ico" aria-hidden="true">✎</span>';
    if (it.type === 'line') return html`<svg viewBox="0 0 100 100" preserveAspectRatio="none"><line x1="0" y1="0" x2="100" y2="100" stroke="${it.color}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
    return '';
  }

  function renderItems() {
    const box = $('#pe-items', stage);
    if (!box) return;
    if (mode === 'crop' && crop.auto) { box.innerHTML = ''; return; }
    const extras = [];
    if (mode === 'edit') {
      existing.filter((a) => a.page === page).forEach((a) => extras.push(html`<div class="pe-existing ${deleted.has(a.xref) ? 'gone' : ''}" data-existing="${a.xref}"
        style="left:${a.x * 100}%;top:${a.y * 100}%;width:${Math.max(a.w, 0.01) * 100}%;height:${Math.max(a.h, 0.01) * 100}%" title="${escapeHtml(a.content || '')}"></div>`));
      items.filter((it) => it.type === 'extract' && it.page === page).forEach((it) => extras.push(
        html`<div class="pe-original-mask" style="left:${it.src.x * 100}%;top:${it.src.y * 100}%;width:${it.src.w * 100}%;height:${it.src.h * 100}%"></div>`
      ));
    }
    if (mode === 'stamp' && seam.on && stampIndex >= 0) {
      const st = stamps[stampIndex];
      const pg = data.pages[page];
      const n = data.page_count;
      const wPt = seam.size * 72 / 25.4;
      const hPt = wPt * st.h / st.w;
      const strip = wPt / n;
      const part = seam.side === 'left' ? n - 1 - page : page;
      const top = Math.min(Math.max(seam.y * pg.h - hPt / 2, 0), Math.max(pg.h - hPt, 0));
      const left = seam.side === 'left' ? 0 : pg.w - strip;
      extras.push(html`<div class="pe-seam" style="left:${left / pg.w * 100}%;top:${top / pg.h * 100}%;width:${strip / pg.w * 100}%;height:${hPt / pg.h * 100}%;
        background-image:url('${st.data}');background-size:${n * 100}% 100%;background-position:${n > 1 ? part / (n - 1) * 100 : 0}% 0"></div>`);
    }
    box.innerHTML = extras.join('') + items.filter(onPage).map((it) => {
      const extra = it.type === 'rect' ? `border-color:${it.color}` : '';
      return html`<div class="pe-item pe-k-${it.type} ${it.id === selected ? 'selected' : ''} ${it.auto ? 'auto' : ''}" data-id="${it.id}"
        style="left:${it.x * 100}%;top:${it.y * 100}%;width:${Math.max(it.w, 0.002) * 100}%;height:${Math.max(it.h, 0.002) * 100}%;${extra}"
        title="${escapeHtml(it.match || '')}">
        ${itemInner(it)}
        <button type="button" class="pe-del" data-remove="${it.id}" aria-label="${t('pe.delete')}">×</button>
        <span class="pe-grip" aria-hidden="true" title="${t('pe.move')}">✥</span>
        <span class="pe-handle" data-resize="${it.id}" aria-hidden="true"></span>
      </div>`;
    }).join('');
    const editing = box.querySelector('.selected .pe-text');
    if (editing && document.activeElement !== editing && editing.dataset.focus !== 'no') {
      // newly created text boxes get focus right away
      if (items.find((x) => x.id === selected)?.fresh) {
        editing.focus();
        const sel = window.getSelection();
        sel.selectAllChildren(editing);
        sel.collapseToEnd();
        items.find((x) => x.id === selected).fresh = false;
      }
    }
  }

  function changed() {
    renderItems();
    renderSide();
    syncToolbar();
    onChange();
  }

  function select(id) {
    selected = id;
    const it = items.find((x) => x.id === id);
    if (it && it.type === 'text') {
      style.size = it.size;
      style.color = it.color;
      const s = host.querySelector('[data-style="size"]');
      if (s) s.value = String(it.size);
      const c = host.querySelector('[data-style="color"]');
      if (c) c.value = it.color;
    }
    renderItems();
    renderSide();
  }

  function remove(id) {
    items = items.filter((x) => x.id !== id);
    if (selected === id) selected = null;
    changed();
  }

  /* ---------- creating items ---------- */
  function placingKind() {
    if (mode === 'crop') return crop.auto ? null : 'crop';
    if (mode === 'redact') return 'redact';
    if (mode === 'sign') return sigIndex >= 0 ? 'signature' : null;
    if (mode === 'stamp') return stampIndex >= 0 ? 'stamp' : null;
    if (active === 'image') return pendingImage ? 'image' : null;
    return active;
  }

  /** Default size for a click with no drag (fractions of the page) */
  function defaultBox(kind, at) {
    const pg = data.pages[page];
    let w; let h;
    if (kind === 'signature' || kind === 'image' || kind === 'stamp') {
      const src = kind === 'signature' ? signatures[sigIndex] : kind === 'stamp' ? stamps[stampIndex] : pendingImage;
      w = kind === 'signature' ? Math.min(0.28, 160 / pg.w) : kind === 'stamp' ? Math.min(0.6, (STAMP_MM * 72 / 25.4) / pg.w) : Math.min(0.4, 220 / pg.w);
      h = w * (src.h / src.w) * (pg.w / pg.h);
    } else if (kind === 'note') {
      w = 18 / pg.w; h = 18 / pg.h;
    } else if (kind === 'text') {
      w = Math.min(0.5, 240 / pg.w);
      h = (style.size * 1.65) / pg.h;
    } else if (kind === 'line') {
      w = 0.25; h = 0;
    } else {
      w = 0.25; h = 0.06;
    }
    const x = Math.min(Math.max(0, at.x - (kind === 'text' ? 0 : w / 2)), 1 - w);
    const y = Math.min(Math.max(0, at.y - (kind === 'text' ? h / 2 : h / 2)), 1 - h);
    return { x, y, w, h };
  }

  function create(kind, box) {
    const it = { id: newId(), type: kind, page, ...box };
    if (kind === 'text') Object.assign(it, { text: '', size: style.size, color: style.color, fresh: true });
    if (kind === 'rect' || kind === 'line') it.color = style.shape;
    if (kind === 'signature') Object.assign(it, { data: signatures[sigIndex].data });
    if (kind === 'stamp') Object.assign(it, { data: stamps[stampIndex].data });
    if (ANNOT_KINDS.includes(kind)) Object.assign(it, { comment: '', fresh: kind === 'note' });
    if (kind === 'image') {
      Object.assign(it, { data: pendingImage.data });
      pendingImage = null;
      active = null;
    }
    if (kind === 'extract') {
      Object.assign(it, {
        src: { ...box },
        data: officeUrl(`${API}/${data.token}/image/${page}?x=${box.x}&y=${box.y}&w=${box.w}&h=${box.h}&transparent=1`),
      });
      active = null;
    }
    if (kind === 'crop') {
      // one crop box per page; when all pages share a box, keep only one
      items = items.filter((x) => !(crop.allPages || x.page === page));
    }
    items.push(it);
    selected = ['crop', 'redact'].includes(kind) ? null : it.id;
    if (kind === 'note') setTimeout(() => {
      const side = $('#pe-side', host);
      if (inlinePage && side && !side.matches(':popover-open')) $('#pe-options', host).click();
      $('#pe-comment', host)?.focus();
    }, 0);
    if (kind === 'text') active = null;
    changed();
  }

  /* ---------- pointer: draw / move / resize ---------- */
  function bindStage() {
    const point = (e) => {
      const r = stage.getBoundingClientRect();
      return { x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) };
    };
    let drag = null; // { kind, start, ... }
    let lastPointer = null;

    const armSuppressClick = () => {
      suppressClick = true;
      setTimeout(() => { suppressClick = false; }, 0);
    };

    const ensureMask = (key, entry) => {
      const layer = $('.pe-original-images', stage);
      if (!layer) return;
      let mask = layer.querySelector(`[data-original-mask="${CSS.escape(key)}"]`);
      if (!mask) {
        mask = document.createElement('div');
        mask.className = 'pe-original-mask';
        mask.dataset.originalMask = key;
        Object.assign(mask.style, { left: `${entry.x * 100}%`, top: `${entry.y * 100}%`, width: `${entry.w * 100}%`, height: `${entry.h * 100}%` });
        layer.prepend(mask);
      }
    };

    stage.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('.pe-del')) return;
      const moveTextGrip = e.target.closest('[data-move-text]');
      if (!moveTextGrip && e.target.closest('.pe-native-layer')) return;
      nativeSelection = null;
      const start = point(e);

      if (moveTextGrip) {
        const boxEl = moveTextGrip.closest('.pe-native-box');
        const meta = boxEl?._nativeMeta;
        if (!meta) return;
        drag = { kind: 'move-native-text', start, boxEl, meta, orig: { ...meta.cur }, moved: false };
      } else {
        const origResize = e.target.closest('[data-resize-original]');
        const origBox = e.target.closest('[data-original-image]');
        if (origResize || origBox) {
          const el = origResize ? origResize.closest('[data-original-image]') : origBox;
          const key = el?.dataset.originalImage;
          const entry = key ? currentNativeEntries.get(key) : null;
          if (!entry) return;
          if (imageSelection !== key) selectOriginalImage(key);
          else ensureOriginalPreview(key, el);
          const saved = isRegionKind(entry.kind) ? regionEdits.get(key)?.dst : movedImages.get(key);
          const cur = saved ? { x: saved.x, y: saved.y, w: saved.w, h: saved.h } : { x: entry.x, y: entry.y, w: entry.w, h: entry.h };
          drag = {
            kind: origResize ? 'resize-original' : 'move-original',
            start, key, el, entry, orig: { ...cur }, cur: { ...cur }, moved: false,
          };
        } else {
          const handle = e.target.closest('[data-resize]');
          const el = e.target.closest('.pe-item');
          if (handle) {
            const it = items.find((x) => x.id === handle.dataset.resize);
            drag = { kind: 'resize', start, item: it, orig: { ...it } };
          } else if (el) {
            const it = items.find((x) => x.id === el.dataset.id);
            if (it.type === 'text' && it.id === selected && e.target.closest('.pe-text') && !e.target.closest('.pe-grip')) return; // typing
            if (imageSelection) selectOriginalImage(null);
            if (it.id !== selected) select(it.id);
            drag = { kind: 'move', start, item: it, orig: { ...it }, moved: false };
          } else {
            if (imageSelection) selectOriginalImage(null);
            const kind = placingKind();
            if (!kind) {
              if (selected) { selected = null; renderItems(); renderSide(); }
              return;
            }
            const draft = document.createElement('div');
            draft.className = 'wm-box draft';
            stage.appendChild(draft);
            drag = { kind: 'draw', start, draft, type: kind };
          }
        }
      }
      dragging = true;
      lastPointer = e;
      e.preventDefault();
      try { stage.setPointerCapture(e.pointerId); } catch (_) {}
      stage.focus({ preventScroll: true });
    });

    stage.addEventListener('pointermove', (e) => {
      if (!drag) return;
      lastPointer = e;
      const p = point(e);
      const dx = p.x - drag.start.x;
      const dy = p.y - drag.start.y;
      if (drag.kind === 'draw') {
        const r = { x: Math.min(drag.start.x, p.x), y: Math.min(drag.start.y, p.y), w: Math.abs(dx), h: Math.abs(dy) };
        Object.assign(drag.draft.style, { left: `${r.x * 100}%`, top: `${r.y * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%` });
        return;
      }
      if (drag.kind === 'move-native-text') {
        if (Math.abs(dx) + Math.abs(dy) > 0.002) drag.moved = true;
        const { meta, orig, boxEl } = drag;
        meta.cur.x = Math.min(Math.max(0, orig.x + dx), 1 - orig.w);
        meta.cur.y = Math.min(Math.max(0, orig.y + dy), 1 - orig.h);
        Object.assign(boxEl.style, { left: `${meta.cur.x * 100}%`, top: `${meta.cur.y * 100}%` });
        if (drag.moved) {
          meta.mask.hidden = false;
          boxEl.classList.add('moved');
          meta.input.classList.add('changed');
        }
        return;
      }
      if (drag.kind === 'move-original' || drag.kind === 'resize-original') {
        if (Math.abs(dx) + Math.abs(dy) > 0.002) drag.moved = true;
        const { cur, orig, el, key, entry } = drag;
        if (drag.kind === 'move-original') {
          cur.x = Math.min(Math.max(0, orig.x + dx), 1 - orig.w);
          cur.y = Math.min(Math.max(0, orig.y + dy), 1 - orig.h);
        } else {
          cur.w = Math.min(Math.max(MIN, orig.w + dx), 1 - cur.x);
          cur.h = Math.min(Math.max(MIN, orig.h + dy), 1 - cur.y);
        }
        Object.assign(el.style, { left: `${cur.x * 100}%`, top: `${cur.y * 100}%`, width: `${cur.w * 100}%`, height: `${cur.h * 100}%` });
        if (drag.moved) {
          el.classList.add('moved');
          ensureMask(key, entry);
        }
        return;
      }
      const it = drag.item;
      const o = drag.orig;
      if (drag.kind === 'move') {
        if (Math.abs(dx) + Math.abs(dy) > 0.002) drag.moved = true;
        it.x = Math.min(Math.max(0, o.x + dx), 1 - o.w);
        it.y = Math.min(Math.max(0, o.y + dy), 1 - o.h);
      } else {
        it.w = Math.min(Math.max(it.type === 'line' ? 0.002 : MIN, o.w + dx), 1 - o.x);
        it.h = Math.min(Math.max(it.type === 'line' ? 0 : MIN, o.h + dy), 1 - o.y);
      }
      const el = stage.querySelector(`.pe-item[data-id="${it.id}"]`);
      if (el) Object.assign(el.style, { left: `${it.x * 100}%`, top: `${it.y * 100}%`, width: `${Math.max(it.w, 0.002) * 100}%`, height: `${Math.max(it.h, 0.002) * 100}%` });
    });

    const finish = (e) => {
      if (!drag) return;
      const d = drag;
      const ev = e || lastPointer;
      drag = null;
      dragging = false;
      lastPointer = null;
      try {
        if (ev?.pointerId != null && stage.hasPointerCapture?.(ev.pointerId)) {
          stage.releasePointerCapture(ev.pointerId);
        }
      } catch (_) {}
      if (d.kind === 'draw') {
        d.draft.remove();
        const p = point(ev);
        let box = { x: Math.min(d.start.x, p.x), y: Math.min(d.start.y, p.y), w: Math.abs(p.x - d.start.x), h: Math.abs(p.y - d.start.y) };
        const clicked = box.w < MIN && box.h < MIN;
        if (d.type === 'line' && !clicked) {
          // lines run from top-left to bottom-right of the box; a near-flat drag is drawn horizontal
          if (box.h < MIN) box.h = 0;
        } else if (clicked) {
          if (['crop', 'redact', 'rect', 'whiteout', 'hl', 'ul', 'so', 'box', 'extract'].includes(d.type)) return; // these must be drawn
          box = defaultBox(d.type, d.start);
        } else if (box.w < MIN || box.h < MIN) {
          return;
        }
        armSuppressClick();
        create(d.type, box);
        return;
      }
      if (d.kind === 'move-native-text') {
        if (!d.moved) return;
        armSuppressClick();
        const { meta } = d;
        nativeEdits.set(meta.key, {
          page,
          span: meta.span.id,
          text: meta.input.value,
          x: meta.cur.x,
          y: meta.cur.y,
          w: meta.cur.w,
          h: meta.cur.h,
        });
        onChange();
        return;
      }
      if (d.kind === 'move-original' || d.kind === 'resize-original') {
        if (!d.moved) return;
        armSuppressClick();
        const { key, entry, cur, el } = d;
        const srcUrl = el.querySelector('img')?.getAttribute('src') || entrySrcUrl(page, entry);
        if (isRegionKind(entry.kind)) {
          const action = entry.kind === 'vector' ? 'vector_move' : entry.kind === 'annot' ? 'annot_move' : 'move';
          regionEdits.set(key, {
            page,
            parent_id: entry.parent_id,
            annot_xref: entry.annot_xref ?? null,
            action,
            src: { x: entry.x, y: entry.y, w: entry.w, h: entry.h },
            dst: { x: cur.x, y: cur.y, w: cur.w, h: cur.h },
            remove_white: true,
            srcUrl,
          });
        } else {
          movedImages.set(key, { page, id: entry.id, x: cur.x, y: cur.y, w: cur.w, h: cur.h, srcUrl });
        }
        onChange();
        return;
      }
      if (d.kind === 'move' && !d.moved) return;
      armSuppressClick();
      onChange();
    };
    const cancelDrag = () => {
      if (drag && drag.draft) drag.draft.remove();
      drag = null;
      dragging = false;
      lastPointer = null;
    };
    stage.addEventListener('pointerup', finish);
    stage.addEventListener('pointercancel', cancelDrag);
    stage.addEventListener('lostpointercapture', (e) => {
      if (!drag) return;
      if (drag.kind === 'draw') cancelDrag();
      else finish(lastPointer || e);
    });

    stage.addEventListener('keydown', (e) => {
      if (e.target.closest('.pe-native-layer, input, textarea, [contenteditable="true"]')) return;
      if (imageSelection && (e.key === 'Delete' || e.key === 'Backspace')) {
        e.preventDefault(); e.stopPropagation(); removeOriginalImage(imageSelection); return;
      }
      const image = e.target.closest('[data-original-image]');
      if (image && (e.key === 'Enter' || e.key === ' ')) {
        e.preventDefault(); selectOriginalImage(image.dataset.originalImage); return;
      }
      if (e.key === 'Escape' && imageSelection) { selectOriginalImage(null); return; }
      if (!selected || e.target.closest('.pe-text')) {
        if (e.key === 'Escape' && e.target.closest('.pe-text')) { e.target.blur(); selected = null; renderItems(); renderSide(); }
        return;
      }
      if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); remove(selected); }
      else if (e.key === 'Escape') { selected = null; renderItems(); renderSide(); }
    });

    // typing text: write it back to the item and grow the box downward to fit
    stage.addEventListener('input', (e) => {
      const ed = e.target.closest('.pe-text');
      if (!ed) return;
      const it = items.find((x) => x.id === ed.closest('.pe-item').dataset.id);
      it.text = ed.innerText.replace(/\n$/, '');
      const need = ed.scrollHeight / stage.clientHeight;
      if (need > it.h) {
        it.h = Math.min(need + 0.002, 1 - it.y);
        ed.closest('.pe-item').style.height = `${it.h * 100}%`;
      }
      onChange();
    });
  }

  /* ---------- buttons and inputs ---------- */
  async function onClick(e) {
    if (suppressClick && !e.target.closest('.pe-del, [data-tool], [data-page-step], #pe-side')) {
      suppressClick = false;
      return;
    }
    suppressClick = false;
    const removeImage = e.target.closest('[data-remove-original]');
    if (removeImage) { removeOriginalImage(removeImage.dataset.removeOriginal); return; }
    const selectParent = e.target.closest('[data-select-parent]');
    if (selectParent) {
      const pk = selectParent.dataset.selectParent;
      const split = pk.indexOf(':');
      const pg = Number(pk.slice(0, split));
      const pid = pk.slice(split + 1);
      for (const [rKey, rVal] of [...regionEdits.entries()]) {
        if (rVal.page === pg && rVal.parent_id === pid) regionEdits.delete(rKey);
      }
      showWholeParents.add(pk);
      imageSelection = pk;
      renderOriginalImages(page);
      selectOriginalImage(pk);
      onChange();
      return;
    }
    const image = e.target.closest('[data-original-image]');
    if (image) {
      if (imageSelection !== image.dataset.originalImage) selectOriginalImage(image.dataset.originalImage);
      return;
    }
    if (imageSelection && !e.target.closest('#pe-side')) selectOriginalImage(null);
    const step = e.target.closest('[data-page-step]');
    if (step) {
      page = Math.min(data.page_count - 1, Math.max(0, page + Number(step.dataset.pageStep)));
      showPage();
      return;
    }
    const rm = e.target.closest('[data-remove]');
    if (rm) { remove(rm.dataset.remove); return; }
    if (e.target.closest('[data-delete-selected]')) { if (selected) remove(selected); return; }
    if (e.target.closest('[data-clear-all]')) { items = []; selected = null; lastFind = null; changed(); return; }

    const tl = e.target.closest('[data-tool]');
    if (tl) {
      const id = tl.dataset.tool;
      if (TEXT_MARKUP.includes(id) && $('.pe-native-layer', stage)) {
        markSelectedText(id);
        return;
      }
      nativeSelection = null;
      active = active === id ? null : id;
      if (active === 'image') {
        pendingImage = null;
        $('#pe-image-file', host).click();
      }
      syncToolbar();
      return;
    }
    if (e.target.closest('[data-find]')) { await find(); return; }
    if (e.target.closest('[data-draw-sig]')) {
      const sig = await signaturePad();
      if (sig) addSignature(sig);
      return;
    }
    if (e.target.closest('[data-upload-sig]')) { $('#pe-sig-file', host).click(); return; }
    if (e.target.closest('[data-upload-stamp]')) { $('#pe-stamp-file', host).click(); return; }
    const st = e.target.closest('[data-stamp]');
    if (st) { stampIndex = Number(st.dataset.stamp); changed(); return; }
    const sig = e.target.closest('[data-sig]');
    if (sig) { sigIndex = Number(sig.dataset.sig); renderSide(); syncToolbar(); return; }
    if (e.target.closest('[data-add-date]')) {
      const pg = data.pages[page];
      const text = today();
      const size = 12;
      const w = Math.min(0.6, (text.length * size * 0.62 + 12) / pg.w);
      const h = (size * 1.65) / pg.h;
      items.push({ id: newId(), type: 'text', page, x: 0.5 - w / 2, y: 0.5 - h / 2, w, h, text, size, color: '#111111' });
      selected = items[items.length - 1].id;
      changed();
    }
  }

  function addSignature(sig) {
    signatures.push(sig);
    sigIndex = signatures.length - 1;
    renderSide();
    syncToolbar();
  }

  async function onInput(e) {
    const el = e.target;
    if (el.closest('.pe-text')) return;
    if (el.dataset.style) {
      if (e.type !== 'change' && el.tagName === 'SELECT') return;
      style[el.dataset.style] = el.dataset.style === 'size' ? Number(el.value) : el.value;
      const it = items.find((x) => x.id === selected);
      if (it) {
        if (el.dataset.style === 'size' && it.type === 'text') it.size = style.size;
        if (el.dataset.style === 'color' && it.type === 'text') it.color = style.color;
        if (el.dataset.style === 'shape' && ['rect', 'line'].includes(it.type)) it.color = style.shape;
        renderItems();
      }
      return;
    }
    if (el.id === 'pe-comment') {
      const it = items.find((x) => x.id === selected);
      if (it) {
        it.comment = el.value;
        onChange();
      }
      return;
    }
    if (el.id === 'pe-author') {
      author = el.value;
      try { localStorage.setItem(AUTHOR_KEY, author.trim()); } catch (_) { /* 无痕模式 */ }
      return;
    }
    if (el.id === 'pe-seam-y') { seam.y = Number(el.value); renderItems(); return; }
    if (e.type !== 'change') {
      if (el.id === 'pe-crop-pad') crop.padding = Number(el.value) || 0;
      if (el.id === 'pe-seam-size') { seam.size = Math.min(80, Math.max(20, Number(el.value) || STAMP_MM)); renderItems(); }
      return;
    }
    if (el.id === 'pe-seam') { seam.on = el.checked; changed(); return; }
    if (el.name === 'pe-seam-side') { seam.side = el.value; renderItems(); return; }
    if (el.id === 'pe-keep-red') { keepRed = el.checked; return; }
    if (el.dataset.delAnnot !== undefined) {
      const x = Number(el.dataset.delAnnot);
      if (el.checked) deleted.add(x); else deleted.delete(x);
      renderItems();
      onChange();
      return;
    }
    if (el.name === 'pe-crop-mode') {
      crop.auto = el.value === 'auto';
      changed();
    } else if (el.id === 'pe-crop-all') {
      crop.allPages = el.checked;
      if (crop.allPages) {
        const keep = items.find((x) => x.page === page) || items[0];
        items = keep ? [keep] : [];
      }
      changed();
    } else if (el.id === 'pe-crop-pad') {
      crop.padding = Number(el.value) || 0;
    } else if (el.id === 'pe-every') {
      const it = items.find((x) => x.id === selected);
      if (it) { it.page = el.checked ? -1 : page; changed(); }
    } else if (el.id === 'pe-remove-white') {
      removeWhite = el.checked;
    } else if (el.id === 'pe-stamp-file') {
      const f = el.files && el.files[0];
      el.value = '';
      if (!f) return;
      try {
        stamps.push(await loadImage(f, { keepRed, removeWhite: !keepRed }));
        stampIndex = stamps.length - 1;
        changed();
      } catch (err) {
        toast(err.message, 'error');
      }
    } else if (el.id === 'pe-sig-file' || el.id === 'pe-image-file') {
      const f = el.files && el.files[0];
      el.value = '';
      if (!f) { if (el.id === 'pe-image-file') { active = null; syncToolbar(); } return; }
      try {
        const img = await loadImage(f, { removeWhite: el.id === 'pe-sig-file' && removeWhite });
        if (el.id === 'pe-sig-file') addSignature(img);
        else { pendingImage = img; active = 'image'; syncToolbar(); }
      } catch (err) {
        toast(err.message, 'error');
      }
    }
  }

  async function loadExisting() {
    const token = data.token;
    try {
      const res = await ApiClient.postJson(`${API}/annots`, { token });
      if (disposed || data.token !== token) return;
      existing = res.annots;
      renderItems();
      renderSide();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function find() {
    const terms = ($('#pe-terms', host).value || '').split(/[\n,，;；]+/).map((s) => s.trim()).filter(Boolean);
    const patterns = [...host.querySelectorAll('[data-pattern]:checked')].map((x) => x.dataset.pattern);
    if (!terms.length && !patterns.length) { toast(t('pe.redact.needTerms'), 'warn'); return; }
    const btn = host.querySelector('[data-find]');
    btn.disabled = true;
    try {
      const res = await ApiClient.postJson(`${API}/find`, { token: data.token, terms, patterns });
      // re-running a search replaces the previous automatic marks; hand-drawn boxes stay
      items = items.filter((x) => !x.auto).concat(res.matches.map((m) => ({ id: newId(), type: 'redact', auto: true, match: m.text, page: m.page, x: m.x, y: m.y, w: m.w, h: m.h })));
      lastFind = res.matches.length;
      const first = res.matches[0];
      if (first && !res.matches.some((m) => m.page === page)) { page = first.page; showPage(); }
      changed();
      toast(t('pe.redact.found', { n: res.matches.length }), res.matches.length ? 'info' : 'warn');
      const keepTerms = terms.join('\n');
      $('#pe-terms', host).value = keepTerms;
      patterns.forEach((p) => { const c = host.querySelector(`[data-pattern="${p}"]`); if (c) c.checked = true; });
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      const b = host.querySelector('[data-find]');
      if (b) b.disabled = false;
    }
  }

  function payloadItems() {
    return items.map(({ id, fresh, auto, match, ...rest }) => rest)
      .filter((it) => it.type !== 'text' || (it.text || '').trim());
  }

  return {
    async reload(file) {
      const updated = await uploadSource(file);
      if (disposed) return;
      stage?.remove();
      data = updated;
      page = Math.min(page, data.page_count - 1);
      items = [];
      selected = null;
      nativeSelection = null;
      nativeEdits.clear();
      removedImages.clear();
      movedImages.clear();
      regionEdits.clear();
      showWholeParents.clear();
      cachedNativePage = null;
      currentNativeEntries = new Map();
      imageSelection = null;
      deleted.clear();
      existing = [];
      lastFind = null;
      crop.auto = false;
      seam.on = false;
      render();
      if (mode === 'edit') loadExisting();
    },
    get isTyping() {
      if (dragging) return true;
      const focused = document.activeElement;
      return Boolean(focused && stage?.contains(focused) &&
        focused.closest('input, textarea, [contenteditable="true"]'));
    },
    get canRun() {
      if (!data) return false;
      if (mode === 'crop') return crop.auto || items.length > 0;
      if (mode === 'stamp') return items.length > 0 || (seam.on && stampIndex >= 0);
      return nativeEdits.size > 0 || removedImages.size > 0 || movedImages.size > 0 || regionEdits.size > 0 || deleted.size > 0 || payloadItems().length > 0;
    },
    run() {
      if (mode === 'crop') {
        if (crop.auto) return ApiClient.postJson(`${API}/crop`, { token: data.token, auto: true, padding_mm: crop.padding });
        const boxes = items.map(({ page: p, x, y, w, h }) => ({ page: p, x, y, w, h }));
        return ApiClient.postJson(`${API}/crop`, { token: data.token, boxes, all_pages: crop.allPages && data.page_count > 1 });
      }
      if (mode === 'redact') {
        return ApiClient.postJson(`${API}/redact`, { token: data.token, boxes: payloadItems().map(({ page: p, x, y, w, h }) => ({ page: p, x, y, w, h })) });
      }
      const list = payloadItems().filter((it) => !ANNOT_KINDS.includes(it.type) && it.type !== 'extract')
        .map((it) => (['signature', 'stamp'].includes(it.type) ? { ...it, type: 'image' } : it));
      if (mode === 'stamp' && seam.on && stampIndex >= 0) {
        list.push({ type: 'seam', page: -1, x: 0, y: seam.y, w: 0, h: 0, data: stamps[stampIndex].data, size_mm: seam.size, side: seam.side });
      }
      const extractedRegions = items.filter((it) => it.type === 'extract').map((it) => ({
        page: it.page,
        parent_id: null,
        action: 'extract_move',
        src: it.src,
        dst: { x: it.x, y: it.y, w: it.w, h: it.h },
        remove_white: true,
      }));
      return ApiClient.postJson(`${API}/apply`, {
        token: data.token, items: list, label: mode, replacements: [...nativeEdits.values()],
        delete_images: [...removedImages.values()],
        move_images: [...movedImages.values()].map(({ page: p, id, x, y, w, h }) => ({ page: p, id, x, y, w, h })),
        region_edits: [
          ...[...regionEdits.values()].map(({ page: p, parent_id, annot_xref, action, src, dst, remove_white }) => ({
            page: p, parent_id, ...(annot_xref ? { annot_xref } : {}), action, src, dst, remove_white,
          })),
          ...extractedRegions,
        ],
        annotations: payloadItems().filter((it) => ANNOT_KINDS.includes(it.type)),
        delete_annotations: existing.filter((a) => deleted.has(a.xref)).map(({ page, xref }) => ({ page, xref })),
        author: author.trim(),
      });
    },
    dispose() {
      disposed = true;
      stage?.remove();
      host.onmousedown = null;
      host.onclick = null;
      host.onchange = null;
      host.oninput = null;
      host.innerHTML = '';
    },
  };
}

function shellOptions(tool) {
  return {
    mount: mountPageEditor,
    labels: () => ({
      confirm: t(`pe.${MODE_OF[tool.id]}.step`),
      run: t(`pe.${MODE_OF[tool.id]}.run`),
      ready: t('pe.dockReady'),
      empty: t(MODE_OF[tool.id] === 'sign' ? 'pe.sign.dockEmpty' : `pe.${MODE_OF[tool.id]}.empty`),
      oneFile: t('wm.oneFile'),
    }),
  };
}

export function renderPageEditTool(view, tool) {
  return renderWatermarkTool(view, tool, shellOptions(tool));
}

export function openPageEditDialog({ file, tool, onResult }) {
  return openWatermarkDialog({ file, tool, onResult, ...shellOptions(tool) });
}
