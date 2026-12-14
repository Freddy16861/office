import { officeUrl } from '../utils/hosting.js';
import { loadPageImage } from '../utils/page-image.js';
/**
 * Document View
 * 打开文档后的阅读器：上方功能区按文档类型给出操作，左侧页面缩略图（点选、拖动排序），
 * 中间连续阅读，右侧面板显示工具设置、处理结果、文字和 AI。页面编辑立即生效，可撤销 / 重做。
 */

import { TOOL_MAP, WORD_DOCS, extOf, kindLabel, VIEWABLE } from '../tools.js';
import { state, handOff, history, recentDocs } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml, formatBytes } from '../utils/file-helper.js';
import { $, $$, html, toast, openPreview, outputUrl, canPreview, renderMarkdown, copyText } from '../ui.js';
import { docFile, openOutput } from '../docs.js';
import { fieldHtml, collectFields } from './tool.js';
import { toolHref } from './home.js';
import { openWatermarkDialog } from './watermark.js';
import { mountPageEditor } from './pageedit.js';
import { t, tOr, text, onLanguageChange, applyTranslations } from '../i18n/index.js';
import { TARGET_LANGS, replyLang } from './ai.js';

const AI_TASKS = ['summarize', 'extract', 'translate', 'polish', 'ask'];

/** 服务器返回的操作说明 {key, vars} → 当前语言文字 */
function verLabel(label) {
  if (!label) return '';
  if (!label.key) return label.text || '';
  const vars = { ...(label.vars || {}) };
  if (vars.tool !== undefined) vars.tool = tOr(`tool.${vars.tool}.name`, vars.tool || t('ver.result'));
  if (label.key === 'ocrDone') return t(vars.straightened ? 'doc.ocrDoneStraight' : 'doc.ocrDone', vars);
  return t(`ver.${label.key}`, vars);
}

/* ---------- 功能区：按文档类型列出操作 ---------- */
function ribbonFor(info) {
  const tool = (id) => ({ tool: id });
  const tabs = [];
  if (info.kind === 'pdf') {
    tabs.push({ id: 'page', name: t('doc.tab.page'), items: [
      { act: 'rotate-left', icon: '↺', label: t('doc.btn.rotateLeft') },
      { act: 'rotate-right', icon: '↻', label: t('doc.btn.rotateRight') },
      { act: 'delete', icon: '⌫', label: t('doc.btn.deletePage') },
      { act: 'extract', icon: '⇱', label: t('doc.btn.extractPage') },
      { act: 'duplicate', icon: '⧉', label: t('doc.btn.duplicatePage') },
      { act: 'insert-blank', icon: '▭', label: t('doc.btn.insertBlank') },
      { act: 'insert-file', icon: '⊕', label: t('doc.btn.insertFile') },
      { sep: true },
      { ...tool('split'), icon: '✂', label: t('doc.btn.split') },
      { ...tool('compress'), icon: '⇲', label: t('doc.btn.compress') },
    ] });
    tabs.push({ id: 'edit', name: t('doc.tab.edit'), items: [
      { ...tool('edit-pdf'), icon: '✎', label: t('doc.btn.editPdf') },
      { ...tool('sign'), icon: '✍', label: t('doc.btn.sign') },
      { ...tool('stamp'), icon: '㊞', label: t('doc.btn.stamp') },
      { ...tool('header-footer'), icon: '☰', label: t('doc.btn.headerFooter') },
      { ...tool('page-numbers'), icon: '#', label: t('doc.btn.pageNumbers') },
      { ...tool('form-fill'), icon: '☑', label: t('doc.btn.formFill') },
      { sep: true },
      { ...tool('crop'), icon: '⌗', label: t('doc.btn.crop') },
      { ...tool('resize'), icon: '⤢', label: t('doc.btn.resize') },
      { ...tool('redact'), icon: '▬', label: t('doc.btn.redact') },
    ] });
    tabs.push({ id: 'convert', name: t('doc.tab.convert'), items: [
      { ...tool('pdf-to-word'), icon: 'W', label: t('doc.btn.toWord') },
      { ...tool('pdf-to-excel'), icon: 'X', label: t('doc.btn.toExcel') },
      { ...tool('table-to-excel'), icon: '▦', label: t('doc.btn.tableToExcel') },
      { ...tool('pdf-to-ppt'), icon: 'P', label: t('doc.btn.toPpt') },
      { ...tool('pdf-to-images'), icon: '▣', label: t('doc.btn.toImages') },
      { ...tool('pdf-to-long-image'), icon: '▯', label: t('doc.btn.toLongImage') },
      { ...tool('pdf-to-text'), icon: 'T', label: t('doc.btn.exportText') },
      { sep: true },
      { ...tool('invoice-ledger'), icon: '¥', label: t('doc.btn.invoiceLedger') },
      { ...tool('invoice-print'), icon: '⎙', label: t('doc.btn.invoicePrint') },
    ] });
    tabs.push({ id: 'recognize', name: t('doc.tab.recognize'), items: [
      { act: 'ocr', icon: '◉', label: t('doc.btn.ocr') },
      { act: 'text', icon: '≡', label: t('doc.btn.viewText') },
      { act: 'ai', icon: '✦', label: t('doc.btn.ai') },
      { act: 'compare', icon: '⇄', label: t('doc.btn.compare') },
    ] });
    tabs.push({ id: 'protect', name: t('doc.tab.protect'), items: [
      { ...tool('add-watermark'), icon: '≋', label: t('doc.btn.watermark') },
      { ...tool('remove-watermark'), icon: '⌀', label: t('doc.btn.removeWatermark') },
      { ...tool('set-password'), icon: '⚿', label: t('doc.btn.setPassword') },
      { ...tool('unlock'), icon: '⊘', label: t('doc.btn.unlock') },
    ] });
  } else if (info.kind === 'image') {
    tabs.push({ id: 'image', name: t('doc.tab.image'), items: [
      { act: 'rotate-left', icon: '↺', label: t('doc.btn.rotateLeft') },
      { act: 'rotate-right', icon: '↻', label: t('doc.btn.rotateRight') },
      { ...tool('remove-stamp'), icon: '◎', label: t('doc.btn.removeStamp') },
      { ...tool('images-to-pdf'), icon: '⊞', label: t('doc.btn.toPdf') },
      { ...tool('id-photo'), icon: '☺', label: t('doc.btn.idPhoto') },
      { ...tool('table-to-excel'), icon: '▦', label: t('doc.btn.tableToExcel') },
    ] });
    tabs.push({ id: 'recognize', name: t('doc.tab.recognize'), items: [
      { act: 'text', icon: '◉', label: t('doc.btn.ocr') },
      { act: 'ai', icon: '✦', label: t('doc.btn.ai') },
    ] });
  } else if (info.kind === 'office') {
    const ext = info.ext;
    tabs.push({ id: 'office', name: t('doc.tab.office'), items: [
      { ...tool('office-to-pdf'), icon: '⇢', label: t('doc.btn.toPdf') },
      ...(['.docx', '.xlsx', '.xlsm', '.pptx'].includes(ext) ? [
        { ...tool('set-password'), icon: '⚿', label: t('doc.btn.setPassword') },
        { ...tool('unlock'), icon: '⊘', label: t('doc.btn.unlock') },
      ] : []),
      ...(['.doc', '.xls', '.ppt'].includes(ext) ? [{ ...tool('remove-password'), icon: '⚷', label: t('doc.btn.removePassword') }] : []),
      ...(WORD_DOCS.includes(ext) ? [{ ...tool('remove-watermark'), icon: '⌀', label: t('doc.btn.removeWatermark') }] : []),
    ] });
    tabs.push({ id: 'recognize', name: t('doc.tab.textAi'), items: [
      { act: 'text', icon: '≡', label: t('doc.btn.viewText') },
      { act: 'ai', icon: '✦', label: t('doc.btn.ai') },
      { act: 'compare', icon: '⇄', label: t('doc.btn.compare') },
    ] });
  } else {
    tabs.push({ id: 'text', name: t('doc.tab.textAi'), items: [
      { act: 'ai', icon: '✦', label: t('doc.btn.ai') },
      { act: 'compare', icon: '⇄', label: t('doc.btn.compare') },
    ] });
  }
  return tabs;
}

export function renderDoc(view, id) {
  view.classList.add('is-doc');
  const workbench = view.closest('.workbench');
  workbench?.classList.add('doc-open');
  view.innerHTML = html`<div class="doc-loading"><div class="progress-track"><div class="progress-fill indeterminate"></div></div><p>${t('doc.opening')}</p></div>`;

  let info = null;
  let tabs = [];
  let activeTab = null;
  const selected = new Set(); // 从 1 开始的页码
  let anchor = null;
  let current = 1;
  let zoom = 'page';
  let canvasObserver;
  let thumbsOpen;
  let inlineEditor;
  let inlineClose;
  let flushEdit;
  let editTimer;
  let savingEdit;
  let switchingTool = false;
  let panel = null; // { type: 'tool' | 'text' | 'ai' | 'results', tool }
  const results = []; // 本次打开期间的处理结果
  // 切换语言会重绘面板：文字和 AI 回答缓存下来，不必重新识别 / 重新问
  let textCache = null; // { rev, res, edited }
  let aiLast = null;
  let busy = false;
  let disposed = false;
  // 所有 DOM 查询都限定在本次打开的外壳里：切换到别的文档后，旧的异步回调不会改到新页面
  let root = document.createElement('div');

  ApiClient.request(`/api/doc/${id}`).then((res) => {
    if (disposed) return;
    info = res;
    recentDocs.touch(info);
    tabs = ribbonFor(info);
    activeTab = tabs[0].id;
    build();
  }).catch((err) => {
    if (disposed) return;
    recentDocs.remove(id);
    view.innerHTML = html`<div class="doc-empty"><div class="empty-state"><span class="empty-icon">?</span><div>
      <strong>${escapeHtml(err.message)}</strong><p>${t('doc.keptHint')} <a class="text-button" href="#/">${t('doc.reopen')}</a></p></div></div></div>`;
  });

  /* ---------- 骨架 ---------- */
  function build() {
    view.innerHTML = html`
      <div class="doc-shell">
        <header class="doc-top">
          <a class="icon-button" href="#/" data-i18n-title="doc.back" data-i18n-aria="doc.back">←</a>
          <div class="doc-title">
            <strong id="doc-name"></strong>
            <small id="doc-meta"></small>
          </div>
          <div class="doc-top-actions">
            <button type="button" class="quiet-button small" id="focus-doc" data-i18n="doc.focus" aria-pressed="false">⛶</button>
            <button class="quiet-button small" id="undo-btn">↶<span data-i18n="doc.undo"></span></button>
            <button class="quiet-button small" id="redo-btn">↷<span data-i18n="doc.redo"></span></button>
            <a class="dock-primary small" id="save-btn" href="#" download>${t('common.download')}</a>
          </div>
        </header>
        <nav class="doc-ribbon" data-i18n-aria="doc.actions">
          <div class="ribbon-tabs" role="tablist" id="ribbon-tabs"></div>
          <div class="ribbon-items" id="ribbon-items"></div>
          <div class="ribbon-target" id="ribbon-target"></div>
          <section class="doc-inline-edit" id="doc-inline-edit" hidden></section>
        </nav>
        <div id="doc-banner"></div>
        <div class="doc-body">
          <aside class="doc-thumbs" id="doc-thumbs" data-i18n-aria="doc.thumbs"></aside>
          <section class="doc-canvas" id="doc-canvas" tabindex="0" data-i18n-aria="doc.pagesLabel"></section>
          <aside class="doc-panel" id="doc-panel" hidden></aside>
        </div>
        <footer class="doc-status">
          <span class="doc-page-status"><button type="button" class="text-button" id="toggle-thumbs" aria-controls="doc-thumbs" data-i18n="doc.thumbs"></button><span id="status-page"></span></span>
          <span class="doc-zoom">
            <button class="text-button" data-zoom="out" data-i18n-aria="doc.zoomOut">−</button>
            <span id="zoom-label">${t('doc.fitWidth')}</span>
            <button class="text-button" data-zoom="in" data-i18n-aria="doc.zoomIn">＋</button>
            <button class="text-button" data-zoom="fit" data-i18n="doc.fitWidth"></button>
            <button class="text-button" data-zoom="page" data-i18n="doc.fitPage"></button>
          </span>
        </footer>
        <input type="file" id="insert-input" accept=".pdf,.png,.jpg,.jpeg,.bmp,.webp,.tif,.tiff" hidden>
      </div>`;
    root = view.querySelector('.doc-shell');
    applyTranslations(root);

    const focusButton = $('#focus-doc', root);
    focusButton.hidden = !document.fullscreenEnabled;
    focusButton.addEventListener('click', async () => {
      try {
        if (document.fullscreenElement === root) await document.exitFullscreen();
        else await root.requestFullscreen();
      } catch (err) {
        toast(err.message, 'error');
      }
    });
    root.addEventListener('fullscreenchange', () => {
      const focused = document.fullscreenElement === root;
      focusButton.setAttribute('aria-pressed', focused);
      focusButton.dataset.i18n = focused ? 'doc.exitFocus' : 'doc.focus';
      focusButton.textContent = t(focusButton.dataset.i18n);
      layoutPages();
    });
    $('#toggle-thumbs', root).addEventListener('click', () => {
      thumbsOpen = $('#doc-thumbs', root).hidden;
      renderThumbs();
      layoutPages();
    });
    $('#undo-btn', root).addEventListener('click', () => switchAfterEdit(() => history_('undo')));
    $('#redo-btn', root).addEventListener('click', () => switchAfterEdit(() => history_('redo')));
    $('#save-btn', root).addEventListener('click', async (event) => {
      if (!inlineEditor?.canRun && !savingEdit) return;
      event.preventDefault();
      if (await flushEdit() && !disposed) $('#save-btn', root).click();
    });
    $('#ribbon-tabs', root).addEventListener('click', (e) => {
      const b = e.target.closest('[data-tab]');
      if (!b) return;
      activeTab = b.dataset.tab;
      renderRibbon();
    });
    $('#ribbon-items', root).addEventListener('click', (e) => {
      const b = e.target.closest('[data-item]');
      if (!b || b.disabled) return;
      const tab = tabs.find((t) => t.id === activeTab);
      const item = tab.items.filter((x) => !x.sep)[Number(b.dataset.item)];
      switchAfterEdit(() => runItem(item));
    });
    $('.doc-zoom', root).addEventListener('click', (e) => {
      const b = e.target.closest('[data-zoom]');
      if (!b) return;
      const cur = zoomScale();
      if (b.dataset.zoom === 'fit' || b.dataset.zoom === 'page') zoom = b.dataset.zoom;
      else zoom = Math.min(4, Math.max(0.25, Math.round((cur * (b.dataset.zoom === 'in' ? 1.25 : 0.8)) * 100) / 100));
      layoutPages();
    });
    $('#insert-input', root).addEventListener('change', onInsertFile);
    bindThumbs();
    bindCanvas();
    renderAll();
  }

  function renderAll() {
    renderHeader();
    renderRibbon();
    renderBanner();
    renderThumbs();
    renderPages();
    renderPanel();
    if (!canvasObserver) {
      canvasObserver = new ResizeObserver(() => { if (typeof zoom !== 'number') layoutPages(); });
      canvasObserver.observe($('#doc-canvas', root));
    }
  }

  function renderHeader() {
    $('#doc-name', root).textContent = info.name;
    const parts = [kindLabel(info.name)];
    if (info.page_count) parts.push(t('common.pages', { n: info.page_count }));
    parts.push(formatBytes(info.size));
    if (info.modified) parts.push(t('doc.modified', { what: verLabel(info.version_label) }));
    $('#doc-meta', root).textContent = parts.join(' · ');
    const undo = $('#undo-btn', root);
    const redo = $('#redo-btn', root);
    undo.disabled = (!info.can_undo && !inlineEditor?.canRun) || busy;
    redo.disabled = !info.can_redo || busy;
    undo.title = info.can_undo ? t('doc.undoTitle', { what: verLabel(info.undo_label) }) : t('doc.nothingToUndo');
    redo.title = info.can_redo ? t('doc.redoTitle', { what: verLabel(info.redo_label) }) : t('doc.nothingToRedo');
    const save = $('#save-btn', root);
    save.href = officeUrl(`/api/doc/${info.id}/file?v=${info.rev}`);
    save.setAttribute('download', info.name);
    save.textContent = info.modified ? t('doc.downloadModified') : t('common.download');
    document.title = `${info.name} · Froffice`;
  }

  function targetPages() {
    return selected.size ? [...selected].sort((a, b) => a - b) : [current];
  }

  function renderRibbon() {
    $('#ribbon-tabs', root).innerHTML = tabs.map((t) => html`
      <button type="button" role="tab" data-tab="${t.id}" aria-selected="${t.id === activeTab}" class="${t.id === activeTab ? 'active' : ''}">${t.name}</button>`).join('');
    const tab = tabs.find((t) => t.id === activeTab);
    let n = 0;
    const caps = state.capabilities;
    $('#ribbon-items', root).innerHTML = tab.items.map((it) => {
      if (it.sep) return '<span class="ribbon-sep" aria-hidden="true"></span>';
      const t = it.tool ? TOOL_MAP[it.tool] : null;
      const off = (busy && !savingEdit) || info.encrypted || (t && t.requires && caps && !caps[t.requires]);
      const title = t ? t.desc : it.label;
      return html`<button type="button" class="ribbon-btn" data-office-action="${it.act || it.tool || ''}" data-item="${n++}" ${off ? 'disabled' : ''} title="${escapeHtml(title)}">
        <span class="ribbon-icon" aria-hidden="true">${it.icon}</span><span>${it.label}</span></button>`;
    }).join('');
    const pageTab = tab.items.some((it) => ['rotate-left', 'delete'].includes(it.act));
    $('#ribbon-target', root).innerHTML = pageTab && info.kind === 'pdf'
      ? (selected.size
        ? html`${t('doc.targetSelected', { n: `<strong>${selected.size}</strong>` })} <button class="text-button" id="clear-sel">${t('doc.clearSelection')}</button>`
        : html`${t('doc.targetCurrent', { n: `<strong>${current}</strong>` })}`)
      : '';
    const clr = $('#clear-sel', root);
    if (clr) clr.addEventListener('click', () => { selected.clear(); syncSelection(); });
  }

  function renderBanner() {
    const el = $('#doc-banner', root);
    if (info.encrypted) {
      el.innerHTML = html`<div class="doc-banner warn"><span>${t('doc.encrypted')}</span>
        <form class="inline-controls" id="unlock-form"><input type="password" id="unlock-pw" placeholder="${t('doc.passwordPlaceholder')}" autocomplete="off">
        <button class="dock-primary small">${t('common.open')}</button></form>
        <button class="text-button" id="go-recover">${t('doc.forgotPassword')}</button></div>`;
      $('#unlock-form', root).addEventListener('submit', async (e) => {
        e.preventDefault();
        const pw = $('#unlock-pw', root).value;
        if (!pw) return;
        await mutate(() => ApiClient.postJson(`/api/doc/${info.id}/unlock`, { password: pw }), t('doc.unlocked'));
      });
      $('#go-recover', root).addEventListener('click', () => handOffTo('recover-password'));
    } else if (info.scanned) {
      const all = info.scanned_pages >= info.page_count;
      el.innerHTML = html`<div class="doc-banner"><span>${all
        ? t('doc.scannedAll')
        : t('doc.scannedSome', { n: info.scanned_pages })}</span>
        <button class="dock-primary small" id="banner-ocr">${t('doc.btn.ocr')}</button></div>`;
      $('#banner-ocr', root).addEventListener('click', () => runItem({ act: 'ocr' }));
    } else if (info.kind === 'office' && info.preview_error) {
      el.innerHTML = html`<div class="doc-banner"><span>${t('doc.noEngine')}</span>
        <a class="text-button" href="#/settings">${t('doc.viewEngines')}</a></div>`;
    } else {
      el.innerHTML = '';
    }
  }

  /* ---------- 缩略图 ---------- */
  function pageSrc(i, w) {
    return officeUrl(`/api/doc/${info.id}/page/${i}?w=${w}&v=${info.rev}`);
  }

  function renderThumbs() {
    const el = $('#doc-thumbs', root);
    const hasPages = info.page_count > 0;
    el.hidden = !hasPages || !(thumbsOpen ?? (info.page_count > 1 && !matchMedia('(max-width: 760px)').matches));
    const toggle = $('#toggle-thumbs', root);
    toggle.hidden = !hasPages;
    toggle.setAttribute('aria-expanded', !el.hidden);
    if (el.hidden) return;
    el.innerHTML = info.pages.map((p, i) => html`
      <button type="button" class="doc-thumb" data-page="${i + 1}" ${info.editable_pages ? 'draggable="true"' : ''} aria-label="${t('common.pageN', { n: i + 1 })}">
        <span class="doc-thumb-img" style="aspect-ratio:${p.w}/${p.h}"><img src="${pageSrc(i, 200)}" alt="" loading="lazy" draggable="false"></span>
        <span class="doc-thumb-no">${i + 1}</span>
      </button>`).join('') + (info.editable_pages
      ? `<p class="doc-thumb-hint">${t('doc.thumbHint')}</p>` : '');
    syncSelection();
  }

  function syncSelection() {
    $$('.doc-thumb', root).forEach((b) => {
      const n = Number(b.dataset.page);
      b.classList.toggle('selected', selected.has(n));
      b.classList.toggle('current', n === current);
      b.setAttribute('aria-pressed', selected.has(n));
    });
    $$('.doc-page', root).forEach((p) => p.classList.toggle('selected', selected.has(Number(p.dataset.page))));
    if (info.page_count) $('#status-page', root).textContent = t('doc.statusPage', { cur: current, n: info.page_count }) + (selected.size ? ` · ${t('doc.statusSelected', { n: selected.size })}` : '');
    renderRibbonTarget();
  }

  function renderRibbonTarget() {
    // 只刷新「作用于」提示，避免重绘按钮
    const tab = tabs.find((t) => t.id === activeTab);
    if (tab && tab.items.some((it) => it.act === 'delete')) renderRibbon();
  }

  function bindThumbs() {
    const el = $('#doc-thumbs', root);
    el.addEventListener('click', (e) => {
      const b = e.target.closest('.doc-thumb');
      if (!b) return;
      const n = Number(b.dataset.page);
      if (e.shiftKey && anchor) {
        const [a, z] = [Math.min(anchor, n), Math.max(anchor, n)];
        for (let i = a; i <= z; i++) selected.add(i);
      } else if (e.ctrlKey || e.metaKey) {
        selected.has(n) ? selected.delete(n) : selected.add(n);
        anchor = n;
      } else {
        const only = selected.size === 1 && selected.has(n);
        selected.clear();
        if (!only) selected.add(n);
        anchor = n;
      }
      current = n;
      if (zoom === 'page') layoutPages();
      scrollToPage(n);
      syncSelection();
    });

    let dragFrom = null;
    el.addEventListener('dragstart', (e) => {
      const b = e.target.closest('.doc-thumb');
      if (!b) return;
      dragFrom = Number(b.dataset.page);
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', String(dragFrom));
    });
    el.addEventListener('dragover', (e) => {
      if (dragFrom === null) return;
      e.preventDefault();
      $$('.doc-thumb.drop-before, .doc-thumb.drop-after', el).forEach((x) => x.classList.remove('drop-before', 'drop-after'));
      const b = e.target.closest('.doc-thumb');
      if (!b) return;
      const r = b.getBoundingClientRect();
      b.classList.add(e.clientY < r.top + r.height / 2 ? 'drop-before' : 'drop-after');
    });
    el.addEventListener('dragend', () => {
      dragFrom = null;
      $$('.doc-thumb.drop-before, .doc-thumb.drop-after', el).forEach((x) => x.classList.remove('drop-before', 'drop-after'));
    });
    el.addEventListener('drop', (e) => {
      const b = e.target.closest('.doc-thumb');
      if (dragFrom === null || !b) return;
      e.preventDefault();
      const r = b.getBoundingClientRect();
      let target = Number(b.dataset.page) + (e.clientY < r.top + r.height / 2 ? 0 : 1);
      const moving = selected.has(dragFrom) ? [...selected].sort((a, z) => a - z) : [dragFrom];
      dragFrom = null;
      const all = Array.from({ length: info.page_count }, (_, i) => i + 1);
      const rest = all.filter((p) => !moving.includes(p));
      const before = rest.filter((p) => p < target).length;
      const order = [...rest.slice(0, before), ...moving, ...rest.slice(before)];
      if (order.every((p, i) => p === i + 1)) return;
      selected.clear();
      moving.forEach((_, i) => selected.add(before + i + 1));
      current = before + 1;
      pageOp({ op: 'move', order });
    });
  }

  /* ---------- 阅读区 ---------- */
  function unit() {
    // 100% 时一页的显示宽度：PDF 用 96/72 换算点数，图片按像素
    return info.kind === 'image' ? 1 : 96 / 72;
  }

  function fitScale() {
    const canvas = $('#doc-canvas', root);
    // 减去内边距和可能出现的竖向滚动条，避免出现横向滚动
    const avail = Math.max(240, canvas.clientWidth - 48 - 18);
    const maxW = Math.max(...info.pages.map((p) => p.w)) * unit();
    return Math.min(avail / maxW, info.kind === 'image' ? 1 : 1.6);
  }

  function zoomScale() {
    if (zoom === 'fit') return fitScale();
    if (zoom !== 'page') return zoom;
    const canvas = $('#doc-canvas', root);
    const style = getComputedStyle(canvas);
    const height = canvas.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
    const width = canvas.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const page = info.pages[current - 1] || info.pages[0];
    return Math.min(Math.max(1, width - 2) / (page.w * unit()), Math.max(1, height - 2) / (page.h * unit()));
  }

  function renderPages() {
    const canvas = $('#doc-canvas', root);
    if (!info.page_count) {
      if (info.encrypted) {
        canvas.innerHTML = `<div class="doc-placeholder">⚿<p>${t('doc.enterPassword')}</p></div>`;
        return;
      }
      canvas.innerHTML = `<div class="doc-text-view"><p class="muted">${t('doc.readingText')}</p></div>`;
      ApiClient.request(`/api/doc/${info.id}/text`).then((res) => {
        const text = res.pages.map((p) => p.text).join('\n\n');
        canvas.innerHTML = `<pre class="doc-text-view">${escapeHtml(text) || `<span class="muted">${t('doc.noText')}</span>`}</pre>`;
      }).catch((err) => { canvas.innerHTML = `<div class="doc-placeholder">${escapeHtml(err.message)}</div>`; });
      return;
    }
    const tools = info.editable_pages || info.kind === 'image';
    canvas.innerHTML = info.pages.map((p, i) => html`
      <div class="doc-page" data-page="${i + 1}" style="aspect-ratio:${p.w}/${p.h};background-image:url('${pageSrc(i, 200)}')">
        <img alt="${t('common.pageN', { n: i + 1 })}" loading="lazy" draggable="false">
        <button type="button" class="quiet-button doc-page-retry" hidden>${t('doc.retryPage')}</button>
        ${tools ? html`<div class="page-tools">
          <button type="button" data-page-act="rotate-left" title="${t('doc.btn.rotateLeft')}">↺</button>
          <button type="button" data-page-act="rotate-right" title="${t('doc.btn.rotateRight')}">↻</button>
          ${info.editable_pages ? `<button type="button" data-page-act="delete" title="${t('doc.deleteThisPage')}">⌫</button>` : ''}
        </div>` : ''}
        ${info.page_count > 1 ? `<span class="page-no">${i + 1}</span>` : ''}
      </div>`).join('');
    layoutPages();
    syncSelection();
    if (!root.classList.contains('is-editing-inline')) requestAnimationFrame(() => scrollToPage(current, false));
  }

  function layoutPages() {
    if (disposed || !info || !info.page_count) return;
    const scale = zoomScale();
    const fitLabel = zoom === 'page' ? t('doc.fitPage') : t('doc.fitWidth');
    const percent = Math.round(scale * 100);
    $('#zoom-label', root).textContent = typeof zoom === 'number' ? percent + '%' : fitLabel + ' · ' + percent + '%';
    for (const button of $$('[data-zoom="fit"], [data-zoom="page"]', root)) {
      button.setAttribute('aria-pressed', button.dataset.zoom === zoom);
    }
    const dpr = window.devicePixelRatio || 1;
    $$('.doc-page', root).forEach((el, i) => {
      const w = info.pages[i].w * unit() * scale;
      el.style.width = `${Math.round(w)}px`;
      const want = Math.min(2400, Math.ceil((w * dpr) / 300) * 300);
      const img = el.querySelector('img');
      if (Number(img.dataset.w) !== want) {
        img.dataset.w = want;
        const source = pageSrc(i, want);
        const retry = el.querySelector('.doc-page-retry');
        const load = () => {
          retry.hidden = true;
          loadPageImage(img, source, {
            onLoad: () => { retry.hidden = true; },
            onError: () => { retry.hidden = false; },
          });
        };
        retry.onclick = load;
        load();
      }
    });
  }

  function scrollToPage(n, smooth = true) {
    const el = $(`.doc-page[data-page="${n}"]`, root);
    if (el) el.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' });
    const th = $(`.doc-thumb[data-page="${n}"]`, root);
    if (th) th.scrollIntoView({ block: 'nearest' });
  }

  function bindCanvas() {
    const canvas = $('#doc-canvas', root);
    let ticking = false;
    canvas.addEventListener('scroll', () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => {
        ticking = false;
        const top = canvas.getBoundingClientRect().top + canvas.clientHeight / 3;
        let best = current;
        for (const el of $$('.doc-page', root)) {
          const r = el.getBoundingClientRect();
          if (r.top <= top && r.bottom >= top) { best = Number(el.dataset.page); break; }
        }
        if (best !== current) {
          current = best;
          if (zoom === 'page') layoutPages();
          syncSelection();
          const th = $(`.doc-thumb[data-page="${current}"]`, root);
          if (th) th.scrollIntoView({ block: 'nearest' });
        }
      });
    });
    canvas.addEventListener('click', (e) => {
      if (root.classList.contains('is-editing-inline')) return;
      const act = e.target.closest('[data-page-act]');
      const page = e.target.closest('.doc-page');
      if (!page) return;
      const n = Number(page.dataset.page);
      if (act) {
        const a = act.dataset.pageAct;
        const pages = [n];
        if (a === 'delete') pageOp({ op: 'delete', pages });
        else pageOp({ op: 'rotate', pages, angle: a === 'rotate-left' ? 270 : 90 });
        return;
      }
      current = n;
      syncSelection();
    });
    // Ctrl + 滚轮缩放
    canvas.addEventListener('wheel', (e) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      const cur = zoomScale();
      zoom = Math.min(4, Math.max(0.25, Math.round(cur * (e.deltaY < 0 ? 1.1 : 0.9) * 100) / 100));
      layoutPages();
    }, { passive: false });
  }

  /* ---------- 修改文档 ---------- */
  function setBusy(on, text) {
    busy = on;
    root.classList.toggle('is-busy', on);
    renderHeader();
    renderRibbon();
    if (on && text) $('#ribbon-target', root).innerHTML = `<span class="busy-text">${escapeHtml(text)}</span>`;
  }

  async function mutate(request, okText, busyText = t('common.working')) {
    if (busy) return null;
    setBusy(true, busyText);
    try {
      const res = await request();
      if (disposed) return null;
      const sizeChanged = res.page_count !== info.page_count;
      info = res;
      recentDocs.touch(info);
      tabs = ribbonFor(info);
      if (!tabs.some((t) => t.id === activeTab)) activeTab = tabs[0].id;
      if (current > info.page_count) current = Math.max(1, info.page_count);
      for (const n of [...selected]) if (n > info.page_count) selected.delete(n);
      if (sizeChanged && res.message && res.message.key === 'delete') selected.clear();
      busy = false;
      renderAll();
      if (okText !== false && (okText || res.message)) toast(okText || t('doc.undoable', { msg: verLabel(res.message) }));
      return res;
    } catch (err) {
      toast(err.message, 'error');
      return null;
    } finally {
      busy = false;
      root.classList.remove('is-busy');
      if (info && !disposed) { renderHeader(); renderRibbon(); }
    }
  }

  function pageOp(body) {
    return mutate(() => ApiClient.postJson(`/api/doc/${info.id}/pages`, { pages: [], ...body }), null,
      body.op === 'move' ? t('doc.busyMove') : t('doc.busyPages'));
  }

  function history_(dir) {
    return mutate(() => ApiClient.request(`/api/doc/${info.id}/${dir}`, { method: 'POST' }),
      dir === 'undo' ? t('doc.undone', { what: verLabel(info.undo_label) }) : t('doc.redone', { what: verLabel(info.redo_label) }));
  }

  async function onInsertFile(e) {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('at', String(current));
    await mutate(() => ApiClient.upload(`/api/doc/${info.id}/insert`, fd), null, t('doc.busyInsert', { name: file.name }));
  }

  /* ---------- 功能区按钮 ---------- */
  async function runItem(item) {
    if (item.tool) return openTool(TOOL_MAP[item.tool]);
    const pages = targetPages();
    switch (item.act) {
      case 'rotate-left': return pageOp({ op: 'rotate', pages: info.kind === 'pdf' ? pages : [], angle: 270 });
      case 'rotate-right': return pageOp({ op: 'rotate', pages: info.kind === 'pdf' ? pages : [], angle: 90 });
      case 'delete': return pageOp({ op: 'delete', pages });
      case 'duplicate': return pageOp({ op: 'duplicate', pages });
      case 'insert-blank': return pageOp({ op: 'insert-blank', at: current });
      case 'insert-file': return $('#insert-input', root).click();
      case 'extract': return extractPages(pages);
      case 'ocr': return ocrDoc();
      case 'text': return showPanel({ type: 'text' });
      case 'ai': return showPanel({ type: 'ai' });
      case 'compare': return handOffTo('compare');
      default: return null;
    }
  }

  async function extractPages(pages) {
    setBusy(true, t('doc.busyExtract'));
    try {
      const res = await ApiClient.postJson(`/api/doc/${info.id}/extract`, { op: 'extract', pages });
      addResult({ title: res.filename, info: () => t('doc.extracted', { pages: pages.join(', ') }), filename: res.filename });
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  async function ocrDoc() {
    if (info.kind !== 'pdf') return showPanel({ type: 'text' });
    if (!info.scanned) {
      toast(t('doc.hasTextLayer'));
      return showPanel({ type: 'text' });
    }
    const res = await mutate(() => ApiClient.request(`/api/doc/${info.id}/ocr`, { method: 'POST' }), null,
      t('doc.busyOcr', { n: info.scanned_pages }));
    if (res) {
      toast(t('doc.ocrFinished', { msg: verLabel(res.message) }));
      showPanel({ type: 'text' });
    }
  }

  async function handOffTo(toolId) {
    try {
      handOff([await docFile(info)]);
      location.hash = toolHref(TOOL_MAP[toolId]);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  /* ---------- 右侧面板 ---------- */
  function showPanel(p) {
    panel = p;
    renderPanel();
  }

  function renderPanel() {
    const el = $('#doc-panel', root);
    if (!panel) {
      el.hidden = true;
      requestAnimationFrame(layoutPages);
      return;
    }
    const wasHidden = el.hidden;
    el.hidden = false;
    if (wasHidden) requestAnimationFrame(layoutPages);
    const head = (title, sub = '') => html`<div class="panel-top"><div><h3>${title}</h3>${sub ? `<small>${sub}</small>` : ''}</div>
      <button class="icon-button" data-close-panel aria-label="${t('doc.closePanel')}">×</button></div>`;
    if (panel.type === 'tool') renderToolPanel(el, head);
    else if (panel.type === 'text') renderTextPanel(el, head);
    else if (panel.type === 'ai') renderAiPanel(el, head);
    else if (panel.type === 'results') {
      el.innerHTML = head(t('doc.results'), t('doc.resultsKept')) + '<ul class="result-list" id="panel-results"></ul>';
      renderResults();
    }
    $('[data-close-panel]', el)?.addEventListener('click', () => { panel = null; renderPanel(); });
  }

  /* 工具面板：设置 → 执行 → 结果 */
  function renderToolPanel(el, head) {
    const tool = panel.tool;
    const fields = tool.fields || [];
    el.innerHTML = html`${head(tool.name, tool.desc)}
      ${tool.note ? `<p class="info-card">${tool.note}</p>` : ''}
      ${tool.id === 'pdf-to-word' && info.scanned ? `<p class="info-card warn">${t('doc.scannedWordHint')}</p>` : ''}
      ${fields.length ? html`<form id="panel-form" class="panel-form" onsubmit="return false">
        ${fields.filter((f) => !f.advanced).map(fieldHtml).join('')}
        ${fields.some((f) => f.advanced) ? html`<details class="advanced"><summary>${t('common.moreSettings')}</summary>${fields.filter((f) => f.advanced).map(fieldHtml).join('')}</details>` : ''}
      </form>` : ''}
      <button class="dock-primary panel-run" id="panel-run">${escapeHtml(runLabel(tool))}</button>
      <div class="panel-sub">${t('doc.thisSession')}</div>
      <ul class="result-list" id="panel-results"></ul>`;
    $('#panel-run', el).addEventListener('click', () => runTool(tool));
    renderResults();
  }

  function runLabel(tool) {
    if (tool.group === 'from-pdf' || tool.id === 'office-to-pdf' || tool.id === 'images-to-pdf') return t('doc.runConvert');
    return t('doc.runTool');
  }

  async function runTool(tool) {
    const form = $('#panel-form', root);
    let values;
    try {
      values = collectFields(tool, form);
    } catch (err) {
      toast(err.message, 'warn');
      return;
    }
    const btn = $('#panel-run', root);
    btn.disabled = true;
    btn.textContent = t('common.working');
    setBusy(true, t('doc.busyTool', { tool: tool.name }));
    try {
      const file = await docFile(info);
      const fd = new FormData();
      fd.append(tool.mode === 'many' ? (tool.fileField || 'files') : 'file', file);
      Object.entries(values).forEach(([k, v]) => fd.append(k, v));
      const res = await ApiClient.upload(tool.endpoint, fd);
      addResult({ title: res.filename, info: () => (tool.info ? tool.info(res) : t('common.done')), filename: res.filename, tool });
      history.add({ tool: tool.id, toolName: tool.name, input: info.name, filename: res.filename, info: tool.info ? tool.info(res) : t('common.done') });
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
      const b = $('#panel-run', root);
      if (b) { b.disabled = false; b.textContent = runLabel(tool); }
    }
  }

  function openTool(tool) {
    if (tool.id === 'ai') return showPanel({ type: 'ai' });
    if (tool.custom === 'watermark') return openWatermark(tool);
    if (tool.custom === 'pageedit') return openInlineEditor(tool);
    if (tool.custom === 'form') return handOffTo(tool.id);
    showPanel({ type: 'tool', tool });
  }

  async function switchAfterEdit(action) {
    if (switchingTool || (busy && !savingEdit)) return;
    switchingTool = true;
    try {
      if (flushEdit && !await flushEdit()) return;
      if (disposed) return;
      inlineClose?.();
      await action();
    } finally {
      switchingTool = false;
    }
  }

  async function openInlineEditor(tool) {
    const editor = $('#doc-inline-edit', root);
    const ribbon = editor.parentElement;
    if (busy || !editor.hidden) return;
    editor.innerHTML = html`
      <header class="doc-inline-actions">
        <span role="status" class="muted" data-edit-status></span>
        <button type="button" class="dock-primary small" data-save-edit data-i18n="doc.saveEdit" hidden></button>
        <button type="button" class="quiet-button small" data-retry-edit data-i18n="doc.retryEdit" hidden></button>
      </header>
      <div class="doc-inline-work" aria-busy="true"><p class="muted">${t('pe.opening')}</p></div>`;
    const host = $('.doc-inline-work', editor);
    const status = $('[data-edit-status]', editor);
    const saveBtn = $('[data-save-edit]', editor);
    const retry = $('[data-retry-edit]', editor);
    const canvas = $('#doc-canvas', root);
    const inlineLifetime = new AbortController();
    let output;
    let needsReload = false;

    function syncPending() {
      clearTimeout(editTimer);
      if (savingEdit) return;
      if (!inlineEditor?.canRun) {
        status.textContent = '';
        saveBtn.hidden = true;
        return;
      }
      status.textContent = t('doc.editPending');
      saveBtn.hidden = false;
      saveBtn.disabled = false;
    }

    inlineClose = () => {
      inlineLifetime.abort();
      clearTimeout(editTimer);
      inlineEditor?.dispose();
      inlineEditor = null;
      inlineClose = null;
      flushEdit = null;
      editor.hidden = true;
      editor.replaceChildren();
      root.classList.remove('is-editing-inline');
      ribbon.style.minHeight = '';
      renderRibbon();
      $('#doc-thumbs', root).inert = false;
      layoutPages();
      renderHeader();
    };

    flushEdit = () => {
      clearTimeout(editTimer);
      if (savingEdit) return savingEdit;
      if (!inlineEditor?.canRun && !needsReload) return Promise.resolve(true);
      savingEdit = Promise.resolve().then(async () => {
        status.textContent = t('doc.editSaving');
        saveBtn.hidden = true;
        retry.hidden = true;
        editor.inert = true;
        const stage = $('.doc-page > .pe-stage', root);
        if (stage) stage.inert = true;
        const { scrollTop, scrollLeft } = canvas;
        let success = false;
        try {
          if (!needsReload) {
            const updated = await mutate(async () => {
              output ??= await inlineEditor.run();
              return ApiClient.postJson(`/api/doc/${info.id}/apply`, { filename: output.filename, tool: tool.id });
            }, false);
            if (!updated || disposed) return false;
            output = null;
            needsReload = true;
            canvas.scrollTo({ top: scrollTop, left: scrollLeft });
          }
          if (!switchingTool) await inlineEditor.reload(await docFile(info));
          needsReload = false;
          status.textContent = t('doc.editSaved');
          success = true;
          return true;
        } catch (err) {
          if (!disposed) toast(err.message, 'error');
          return false;
        } finally {
          if (!success && !disposed) {
            status.textContent = t(needsReload ? 'doc.editReloadFailed' : 'doc.editSaveFailed');
            retry.hidden = false;
            saveBtn.hidden = true;
          }
          if (stage) stage.inert = false;
          const activeStage = $('.doc-page > .pe-stage', root);
          if (activeStage) activeStage.inert = false;
          editor.inert = false;
          savingEdit = null;
          if (success && !disposed && inlineEditor?.canRun) syncPending();
        }
      });
      return savingEdit;
    };

    applyTranslations(editor);
    ribbon.style.minHeight = `${ribbon.offsetHeight}px`;
    editor.hidden = false;
    root.classList.add('is-editing-inline');
    renderRibbon();
    $('#doc-thumbs', root).inert = true;
    saveBtn.addEventListener('click', () => flushEdit());
    retry.addEventListener('click', () => flushEdit());
    try {
      const file = await docFile(info);
      if (disposed || !editor.contains(host)) return;
      inlineEditor = mountPageEditor(host, {
        file, tool, initialPage: current - 1,
        inlinePage: (page, stage) => {
          const target = $(`.doc-page[data-page="${page + 1}"]`, root);
          if (!target) return;
          const previous = stage.closest('.doc-page');
          target.append(stage);
          if (previous && previous !== target) scrollToPage(page + 1, false);
        },
        onChange: () => {
          host.removeAttribute('aria-busy');
          renderHeader();
          if (!needsReload && !savingEdit) {
            output = null;
            retry.hidden = true;
            syncPending();
          }
        },
      });
    } catch (err) {
      if (disposed || !editor.contains(host)) return;
      inlineClose();
      toast(err.message, 'error');
    }
  }

  async function openWatermark(tool) {
    try {
      const file = await docFile(info);
      openWatermarkDialog({
        file, tool,
        onResult: (res) => {
          addResult({ title: res.filename, info: () => tool.info(res), filename: res.filename, tool });
          history.add({ tool: tool.id, toolName: tool.name, input: info.name, filename: res.filename, info: tool.info(res) });
        },
      });
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function addResult(r) {
    results.unshift(r);
    if (!panel || panel.type === 'text' || panel.type === 'ai') showPanel({ type: 'results' });
    else renderResults();
    toast(t('doc.finished', { info: text(r.info) }));
  }

  function renderResults() {
    const list = $('#panel-results', root);
    if (!list) return;
    if (!results.length) {
      list.innerHTML = `<li class="muted">${t('doc.noResults')}</li>`;
      return;
    }
    list.innerHTML = results.map((r, i) => {
      const ext = extOf(r.filename);
      const canReplace = r.tool && r.tool.replaceable && ext === info.ext;
      return html`<li class="result-row ok">
        <div class="result-main"><strong title="${escapeHtml(r.title)}">${escapeHtml(r.title)}</strong>
          <small class="result-status">${escapeHtml(text(r.info))}</small></div>
        <div class="result-actions">
          ${canReplace ? `<button type="button" class="dock-primary small" data-apply="${i}">${t('doc.replace')}</button>` : ''}
          ${VIEWABLE.includes(ext) ? `<button type="button" class="${canReplace ? 'quiet-button' : 'dock-primary'} small" data-open-output="${escapeHtml(r.filename)}">${t('common.open')}</button>` : ''}
          <a class="quiet-button small" href="${outputUrl(r.filename)}" download="${escapeHtml(r.filename)}">${t('common.download')}</a>
          ${canPreview(r.filename) && !VIEWABLE.includes(ext) ? `<button type="button" class="quiet-button small" data-preview="${escapeHtml(r.filename)}">${t('common.preview')}</button>` : ''}
        </div></li>`;
    }).join('');
  }

  async function onViewClick(e) {
    const apply = e.target.closest('[data-apply]');
    if (apply) {
      const r = results[Number(apply.dataset.apply)];
      await mutate(() => ApiClient.postJson(`/api/doc/${info.id}/apply`, { filename: r.filename, tool: r.tool ? r.tool.id : '' }),
        t('doc.replaced', { tool: r.tool ? r.tool.name : t('ver.result') }));
      return;
    }
    const open = e.target.closest('[data-open-output]');
    if (open) {
      open.disabled = true;
      try { await openOutput(open.dataset.openOutput); } catch (err) { toast(err.message, 'error'); open.disabled = false; }
      return;
    }
    const pv = e.target.closest('[data-preview]');
    if (pv) openPreview({ filename: pv.dataset.preview });
  }
  view.addEventListener('click', onViewClick);

  /* 文字面板 */
  async function renderTextPanel(el, head) {
    el.innerHTML = html`${head(info.kind === 'image' ? t('doc.btn.ocr') : t('doc.docText'))}
      <div id="text-body"><div class="progress-track"><div class="progress-fill indeterminate"></div></div>
      <p class="muted">${info.kind === 'image' ? t('doc.recognizing') : t('doc.readingText')}</p></div>`;
    try {
      const cached = textCache && textCache.rev === info.rev ? textCache : null;
      const res = cached ? cached.res : await ApiClient.request(`/api/doc/${info.id}/text${info.kind === 'image' ? '?ocr=1' : ''}`);
      if (!cached) textCache = { rev: info.rev, res, edited: null };
      if (!panel || panel.type !== 'text') return;
      const body = $('#text-body', root);
      const missing = res.pages.filter((p) => p.scanned).length;
      const text = res.pages.map((p) => (res.pages.length > 1 ? `${t('doc.pageHeader', { n: p.page })}\n` : '') + (p.text || (p.scanned ? t('doc.scannedPagePending') : ''))).join('\n\n');
      body.innerHTML = html`
        ${missing ? html`<div class="info-card warn">${t('doc.missingText', { n: missing })}
          <button class="dock-primary small" id="text-ocr">${t('doc.btn.ocr')}</button></div>` : ''}
        <textarea class="ocr-text panel-text" id="panel-text" spellcheck="false">${escapeHtml(textCache.edited ?? text)}</textarea>
        <div class="result-actions">
          <button class="dock-primary small" id="text-docx">${t('common.exportWord')}</button>
          <button class="quiet-button small" id="text-copy">${t('common.copyAll')}</button>
          <button class="quiet-button small" id="text-ai">${t('common.sendToAi')}</button>
        </div>
        ${res.engine ? `<p class="muted">${escapeHtml(t('doc.engineNote', { engine: res.engine }))}</p>` : ''}`;
      $('#panel-text', body).addEventListener('input', (ev) => { textCache.edited = ev.target.value; });
      $('#text-ocr', body)?.addEventListener('click', () => ocrDoc());
      $('#text-copy', body).addEventListener('click', () => copyText($('#panel-text', body).value));
      $('#text-ai', body).addEventListener('click', () => showPanel({ type: 'ai' }));
      $('#text-docx', body).addEventListener('click', async (ev) => {
        ev.target.disabled = true;
        try {
          const title = info.name.replace(/\.[^.]+$/, '');
          const r = await ApiClient.postJson('/api/system/export-docx', { title, content: $('#panel-text', body).value });
          addResult({ title: r.filename, info: () => t('doc.textExported'), filename: r.filename });
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          ev.target.disabled = false;
        }
      });
    } catch (err) {
      const body = $('#text-body', root);
      if (body) body.innerHTML = `<p class="error-card">${escapeHtml(err.message)}</p>`;
    }
  }

  /* AI 面板 */
  function showAiAnswer(out, res) {
    out.innerHTML = html`<div class="md-body">${renderMarkdown(res.answer)}</div>
      ${res.truncated ? `<p class="muted">${t('doc.aiTruncated', { n: res.used_chars })}</p>` : ''}
      <div class="result-actions"><button class="quiet-button small" id="ai-copy">${t('common.copy')}</button>
      <button class="quiet-button small" id="ai-docx">${t('common.exportWord')}</button></div>`;
    $('#ai-copy', out).addEventListener('click', () => copyText(res.answer));
    $('#ai-docx', out).addEventListener('click', async () => {
      try {
        const r = await ApiClient.postJson('/api/system/export-docx', { title: `${info.name} · ${t(`ai.task.${res.task}`)}`, content: res.answer });
        addResult({ title: r.filename, info: () => t('doc.aiExported'), filename: r.filename });
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  function renderAiPanel(el, head) {
    const ai = state.capabilities && state.capabilities.ai;
    const ready = ai && ai.ready;
    el.innerHTML = html`${head(t('doc.btn.ai'), ready ? escapeHtml(t('doc.aiModel', { model: ai.model, where: ai.is_local ? t('ai.local') : t('ai.remote') })) : '')}
      ${ready ? '' : `<div class="info-card warn">${t('doc.aiNotConfigured')}<a class="text-button" href="#/settings">${t('doc.goSettings')}</a></div>`}
      ${ready && !ai.is_local ? `<p class="info-card warn">${t('doc.aiRemote')}</p>` : ''}
      <fieldset class="mode-switch ai-tasks" aria-label="${t('ai.whatToDo')}">${AI_TASKS.map((v, i) => html`
        <label><input type="radio" name="ai-task" value="${v}" ${i === 0 ? 'checked' : ''}><span>${t(`doc.aiTask.${v}`)}</span></label>`).join('')}</fieldset>
      <select id="ai-lang" hidden>${TARGET_LANGS.map((l) => `<option>${t(`ai.lang.${l}`)}</option>`).join('')}</select>
      <textarea id="ai-q" rows="3" placeholder="${t('doc.aiQuestionPlaceholder')}" hidden></textarea>
      <button class="dock-primary panel-run" id="ai-run" ${ready ? '' : 'disabled'}>${t('ai.runShort')}</button>
      <div id="ai-answer"></div>`;
    const sync = () => {
      const task = $('input[name="ai-task"]:checked', el).value;
      $('#ai-lang', el).hidden = task !== 'translate';
      $('#ai-q', el).hidden = task !== 'ask';
    };
    $('.ai-tasks', el).addEventListener('change', sync);
    if (aiLast) showAiAnswer($('#ai-answer', el), aiLast);
    $('#ai-run', el).addEventListener('click', async () => {
      const task = $('input[name="ai-task"]:checked', el).value;
      const question = $('#ai-q', el).value.trim();
      if (task === 'ask' && !question) { toast(t('ai.needQuestion'), 'warn'); return; }
      const btn = $('#ai-run', el);
      const out = $('#ai-answer', el);
      btn.disabled = true;
      out.innerHTML = `<div class="progress-track"><div class="progress-fill indeterminate"></div></div><p class="muted">${t('doc.aiThinking')}</p>`;
      try {
        const fd = new FormData();
        fd.append('file', await docFile(info));
        fd.append('task', task);
        if (question) fd.append('question', question);
        fd.append('target_lang', $('#ai-lang', el).value);
        fd.append('reply_lang', replyLang());
        aiLast = await ApiClient.upload('/api/ai/run', fd);
        showAiAnswer(out, aiLast);
      } catch (err) {
        out.innerHTML = `<p class="error-card">${escapeHtml(err.message)}</p>`;
      } finally {
        btn.disabled = false;
      }
    });
  }

  /* ---------- 键盘 ---------- */
  function onKey(e) {
    const t = e.target;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 's' && inlineClose) { e.preventDefault(); flushEdit?.(); return; }
    if (!info || (t && t.closest && t.closest('input,textarea,select,[contenteditable]'))) return;
    if (mod && e.key.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); if (info.can_undo || inlineEditor?.canRun) switchAfterEdit(() => history_('undo')); }
    else if (mod && (e.key.toLowerCase() === 'y' || (e.key.toLowerCase() === 'z' && e.shiftKey))) { e.preventDefault(); if (info.can_redo) switchAfterEdit(() => history_('redo')); }
    else if (inlineClose) return;
    else if (mod && e.key.toLowerCase() === 'a' && info.page_count > 1) {
      e.preventDefault();
      for (let i = 1; i <= info.page_count; i++) selected.add(i);
      syncSelection();
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && info.editable_pages && selected.size) {
      e.preventDefault();
      pageOp({ op: 'delete', pages: targetPages() });
    } else if (e.key === 'Escape' && selected.size) {
      selected.clear();
      syncSelection();
    }
  }
  document.addEventListener('keydown', onKey);
  const onNavigate = (event) => {
    if (!inlineClose || event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest('a[href^="#/"]');
    if (!link || link.hash === location.hash) return;
    event.preventDefault();
    switchAfterEdit(() => { location.hash = link.hash; });
  };
  document.addEventListener('click', onNavigate);
  const onUnload = (event) => {
    if (!inlineEditor?.canRun && !savingEdit) return;
    event.preventDefault();
    event.returnValue = true;
  };
  window.addEventListener('beforeunload', onUnload);

  const onResize = () => { if (typeof zoom !== 'number') layoutPages(); };
  window.addEventListener('resize', onResize);
  const onCaps = () => { if (info) { renderRibbon(); if (panel && panel.type === 'ai') renderPanel(); } };
  window.addEventListener('capabilities', onCaps);
  // 切换语言：原地重绘，不丢选中页、缩放、面板和结果
  const offLang = onLanguageChange(() => {
    if (!info) return;
    tabs = ribbonFor(info);
    if (root.classList.contains('is-editing-inline')) {
      renderHeader();
      renderRibbon();
      applyTranslations(root);
    } else renderAll();
  });

  return () => {
    disposed = true;
    canvasObserver?.disconnect();
    inlineClose?.();
    window.removeEventListener('beforeunload', onUnload);
    view.classList.remove('is-doc');
    workbench?.classList.remove('doc-open');
    document.title = 'Froffice';
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('click', onNavigate);
    view.removeEventListener('click', onViewClick);
    offLang();
    window.removeEventListener('resize', onResize);
    window.removeEventListener('capabilities', onCaps);
  };
}
