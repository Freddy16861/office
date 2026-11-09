/**
 * UI Helpers
 * 通用界面零件：提示条、预览弹窗、拖放区、文件列表、成果文件处理与简易 Markdown 渲染
 */

import { escapeHtml, formatBytes } from './utils/file-helper.js';
import { extOf, kindLabel } from './tools.js';
import { t } from './i18n/index.js';
import { officeUrl } from './utils/hosting.js';

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export function html(strings, ...values) {
  return strings.reduce((out, s, i) => out + s + (i < values.length ? values[i] : ''), '');
}

/* ---------- 提示条 ---------- */
let toastTimer = null;
export function toast(message, kind = 'info') {
  let el = $('#toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'toast';
    el.setAttribute('role', 'status');
    document.body.appendChild(el);
  }
  el.className = `toast ${kind}`;
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, kind === 'error' ? 6000 : 3000);
}

/* ---------- 成果文件 ---------- */
export function outputUrl(filename, inline = false) {
  return officeUrl(`/api/download/${encodeURIComponent(filename)}${inline ? '?inline=1' : ''}`);
}

export async function fetchAsFile(filename) {
  const res = await fetch(outputUrl(filename));
  if (!res.ok) throw new Error(t('err.outputGone'));
  const blob = await res.blob();
  return new File([blob], filename, { type: blob.type });
}

export function canPreview(name) {
  const ext = extOf(name);
  return ['.pdf', '.png', '.jpg', '.jpeg', '.webp', '.bmp', '.txt', '.html', '.md', '.csv'].includes(ext);
}

/* ---------- 预览弹窗：本地 File 或服务器成果文件 ---------- */
export function openPreview({ file, filename }) {
  const name = file ? file.name : filename;
  const src = file ? URL.createObjectURL(file) : outputUrl(filename, true);
  const ext = extOf(name);
  const isImg = ['.png', '.jpg', '.jpeg', '.webp', '.bmp'].includes(ext);
  const dlg = document.createElement('dialog');
  dlg.className = 'preview-dialog';
  dlg.innerHTML = html`
    <div class="preview-head">
      <div><span class="tag">${kindLabel(name)}</span> <strong>${escapeHtml(name)}</strong></div>
      <div class="preview-actions">
        <a class="quiet-button" href="${src}" target="_blank" rel="noopener">${t('common.openNewWindow')}</a>
        <button class="icon-button" data-close aria-label="${t('common.closePreview')}">×</button>
      </div>
    </div>
    <div class="preview-body">${isImg
      ? `<img src="${src}" alt="${escapeHtml(name)}">`
      : `<iframe src="${src}" title="${escapeHtml(name)}"></iframe>`}</div>`;
  document.body.appendChild(dlg);
  const close = () => {
    dlg.close();
    dlg.remove();
    if (file) URL.revokeObjectURL(src);
  };
  dlg.addEventListener('click', (e) => { if (e.target === dlg || e.target.closest('[data-close]')) close(); });
  dlg.addEventListener('cancel', (e) => { e.preventDefault(); close(); });
  dlg.showModal();
}

/* ---------- 拖放区 ---------- */
export function bindDropzone(zone, { accept = [], multiple = true, onFiles }) {
  const input = document.createElement('input');
  input.type = 'file';
  input.hidden = true;
  input.multiple = multiple;
  if (accept.length) input.accept = accept.join(',');
  zone.appendChild(input);

  const filter = (list) => {
    const files = Array.from(list || []);
    if (!accept.length) return files;
    const ok = files.filter((f) => accept.includes(extOf(f.name)));
    const skipped = files.length - ok.length;
    if (skipped) toast(t('drop.skipped', { n: skipped, exts: accept.slice(0, 6).join(' ') + (accept.length > 6 ? ' …' : '') }), 'warn');
    return ok;
  };

  zone.tabIndex = 0;
  zone.setAttribute('role', 'button');
  zone.addEventListener('click', (e) => { if (e.target !== input && !e.target.closest('button,a')) input.click(); });
  zone.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('dragover'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
  zone.addEventListener('drop', (e) => {
    e.preventDefault();
    zone.classList.remove('dragover');
    const files = filter(e.dataTransfer.files);
    if (files.length) onFiles(multiple ? files : files.slice(0, 1));
  });
  input.addEventListener('change', () => {
    const files = filter(input.files);
    input.value = '';
    if (files.length) onFiles(multiple ? files : files.slice(0, 1));
  });
  return input;
}

/* ---------- 文件列表（可排序、移除、预览） ---------- */
export function renderFileList(container, files, { sortable = false, onChange } = {}) {
  if (!files.length) {
    container.innerHTML = '';
    return;
  }
  container.innerHTML = files.map((f, i) => html`
    <li class="file-row" data-idx="${i}" ${sortable ? 'draggable="true"' : ''}>
      ${sortable ? `<span class="file-order" title="${t('files.dragHint')}">${i + 1}</span>` : `<span class="file-kind">${kindLabel(f.name)}</span>`}
      <span class="file-name" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</span>
      <span class="file-size">${formatBytes(f.size)}</span>
      <span class="file-actions">
        ${sortable ? `<button class="text-button" data-act="up" aria-label="${t('files.up')}" ${i === 0 ? 'disabled' : ''}>↑</button>
        <button class="text-button" data-act="down" aria-label="${t('files.down')}" ${i === files.length - 1 ? 'disabled' : ''}>↓</button>` : ''}
        ${canPreview(f.name) ? `<button class="text-button" data-act="preview">${t('common.preview')}</button>` : ''}
        <button class="text-button danger" data-act="remove">${t('files.remove')}</button>
      </span>
    </li>`).join('');

  container.onclick = (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const i = Number(btn.closest('.file-row').dataset.idx);
    const act = btn.dataset.act;
    if (act === 'preview') return openPreview({ file: files[i] });
    if (act === 'remove') files.splice(i, 1);
    if (act === 'up' && i > 0) [files[i - 1], files[i]] = [files[i], files[i - 1]];
    if (act === 'down' && i < files.length - 1) [files[i + 1], files[i]] = [files[i], files[i + 1]];
    onChange && onChange();
  };

  if (sortable) {
    let from = null;
    container.ondragstart = (e) => { from = Number(e.target.closest('.file-row')?.dataset.idx); };
    container.ondragover = (e) => { if (from !== null) e.preventDefault(); };
    container.ondrop = (e) => {
      const row = e.target.closest('.file-row');
      if (from === null || !row) return;
      e.preventDefault();
      e.stopPropagation();
      const to = Number(row.dataset.idx);
      const [moved] = files.splice(from, 1);
      files.splice(to, 0, moved);
      from = null;
      onChange && onChange();
    };
  }
}

/* ---------- 页码 ---------- */
export function parsePages(str) {
  const set = new Set();
  (str || '').split(/[,，\s]+/).forEach((part) => {
    const m = part.match(/^(\d+)(?:-(\d+))?$/);
    if (!m) return;
    const a = Number(m[1]);
    const b = m[2] ? Number(m[2]) : a;
    for (let i = Math.min(a, b); i <= Math.max(a, b); i++) set.add(i);
  });
  return [...set].sort((x, y) => x - y);
}

export function formatPages(list) {
  const out = [];
  let start = null;
  let prev = null;
  for (const n of [...list].sort((a, b) => a - b)) {
    if (start === null) { start = prev = n; continue; }
    if (n === prev + 1) { prev = n; continue; }
    out.push(start === prev ? `${start}` : `${start}-${prev}`);
    start = prev = n;
  }
  if (start !== null) out.push(start === prev ? `${start}` : `${start}-${prev}`);
  return out.join(', ');
}

/* ---------- 简易 Markdown（AI 回答） ---------- */
export function renderMarkdown(md) {
  const inline = (s) => escapeHtml(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  const lines = (md || '').split(/\r?\n/);
  const out = [];
  let list = null;
  let table = [];
  const flushList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  const flushTable = () => {
    if (!table.length) return;
    const rows = table.filter((r) => !/^\|?[\s:\-|]+\|?$/.test(r));
    const cells = (r) => r.replace(/^\||\|$/g, '').split('|').map((c) => inline(c.trim()));
    out.push('<div class="md-table"><table>' + rows.map((r, i) =>
      `<tr>${cells(r).map((c) => (i === 0 ? `<th>${c}</th>` : `<td>${c}</td>`)).join('')}</tr>`).join('') + '</table></div>');
    table = [];
  };
  for (const raw of lines) {
    const line = raw.trim();
    if (line.startsWith('|')) { flushList(); table.push(line); continue; }
    flushTable();
    let m;
    if (!line) { flushList(); continue; }
    if ((m = line.match(/^(#{1,4})\s+(.*)/))) { flushList(); out.push(`<h${m[1].length + 2}>${inline(m[2])}</h${m[1].length + 2}>`); continue; }
    if ((m = line.match(/^[-*•]\s+(.*)/))) {
      if (list !== 'ul') { flushList(); out.push('<ul>'); list = 'ul'; }
      out.push(`<li>${inline(m[1])}</li>`); continue;
    }
    if ((m = line.match(/^\d+[.、)]\s*(.*)/))) {
      if (list !== 'ol') { flushList(); out.push('<ol>'); list = 'ol'; }
      out.push(`<li>${inline(m[1])}</li>`); continue;
    }
    flushList();
    out.push(`<p>${inline(line)}</p>`);
  }
  flushList();
  flushTable();
  return out.join('');
}

export function kindTag(name) {
  return `<span class="tag">${kindLabel(name)}</span>`;
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t('common.copied'));
  } catch (_) {
    toast(t('common.copyFailed'), 'warn');
  }
}
