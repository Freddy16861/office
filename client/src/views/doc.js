/**
 * Document View
 * 打开文档后的阅读器：上方功能区按文档类型给出操作，左侧页面缩略图（点选、拖动排序），
 * 中间连续阅读，右侧面板显示工具设置、处理结果、文字和 AI。页面编辑立即生效，可撤销 / 重做。
 */

import { TOOL_MAP, extOf, kindLabel, VIEWABLE } from '../tools.js';
import { state, handOff, history, recentDocs } from '../state.js';
import { ApiClient } from '../utils/api-client.js';
import { escapeHtml, formatBytes } from '../utils/file-helper.js';
import { $, $$, html, toast, openPreview, outputUrl, canPreview, renderMarkdown, copyText } from '../ui.js';
import { docFile, openOutput } from '../docs.js';
import { fieldHtml, collectFields } from './tool.js';
import { toolHref } from './home.js';

const AI_TASKS = [
  ['summarize', '摘要'], ['extract', '提取要点'], ['translate', '翻译'], ['polish', '润色'], ['ask', '提问'],
];

/* ---------- 功能区：按文档类型列出操作 ---------- */
function ribbonFor(info) {
  const tool = (id) => ({ tool: id });
  const tabs = [];
  if (info.kind === 'pdf') {
    tabs.push({ id: 'page', name: '页面', items: [
      { act: 'rotate-left', icon: '↺', label: '向左转' },
      { act: 'rotate-right', icon: '↻', label: '向右转' },
      { act: 'delete', icon: '⌫', label: '删除页' },
      { act: 'extract', icon: '⇱', label: '提取页' },
      { act: 'duplicate', icon: '⧉', label: '复制页' },
      { act: 'insert-blank', icon: '▭', label: '插入空白页' },
      { act: 'insert-file', icon: '⊕', label: '插入文件' },
      { sep: true },
      { ...tool('split'), icon: '✂', label: '拆分' },
      { ...tool('compress'), icon: '⇲', label: '压缩' },
    ] });
    tabs.push({ id: 'convert', name: '转换', items: [
      { ...tool('pdf-to-word'), icon: 'W', label: '转 Word' },
      { ...tool('pdf-to-excel'), icon: 'X', label: '转 Excel' },
      { ...tool('pdf-to-ppt'), icon: 'P', label: '转 PPT' },
      { ...tool('pdf-to-images'), icon: '▣', label: '转图片' },
      { ...tool('pdf-to-long-image'), icon: '▯', label: '转长图' },
      { ...tool('pdf-to-text'), icon: 'T', label: '导出文字' },
    ] });
    tabs.push({ id: 'recognize', name: '识别与 AI', items: [
      { act: 'ocr', icon: '◉', label: '识别文字' },
      { act: 'text', icon: '≡', label: '查看文字' },
      { act: 'ai', icon: '✦', label: 'AI 助手' },
      { act: 'compare', icon: '⇄', label: '与另一版比对' },
    ] });
    tabs.push({ id: 'protect', name: '保护与水印', items: [
      { ...tool('add-watermark'), icon: '≋', label: '加水印' },
      { ...tool('remove-watermark'), icon: '⌀', label: '去文字水印' },
      { ...tool('set-password'), icon: '⚿', label: '设置密码' },
      { ...tool('unlock'), icon: '⊘', label: '解除限制' },
    ] });
  } else if (info.kind === 'image') {
    tabs.push({ id: 'image', name: '图片', items: [
      { act: 'rotate-left', icon: '↺', label: '向左转' },
      { act: 'rotate-right', icon: '↻', label: '向右转' },
      { ...tool('remove-stamp'), icon: '◎', label: '去红章' },
      { ...tool('images-to-pdf'), icon: '⊞', label: '转 PDF' },
    ] });
    tabs.push({ id: 'recognize', name: '识别与 AI', items: [
      { act: 'text', icon: '◉', label: '识别文字' },
      { act: 'ai', icon: '✦', label: 'AI 助手' },
    ] });
  } else if (info.kind === 'office') {
    const ext = info.ext;
    tabs.push({ id: 'office', name: '文档', items: [
      { ...tool('office-to-pdf'), icon: '⇢', label: '转 PDF' },
      ...(['.docx', '.xlsx', '.xlsm', '.pptx'].includes(ext) ? [
        { ...tool('set-password'), icon: '⚿', label: '设置密码' },
        { ...tool('unlock'), icon: '⊘', label: '解除限制' },
      ] : []),
      ...(['.doc', '.xls', '.ppt'].includes(ext) ? [{ ...tool('remove-password'), icon: '⚷', label: '移除密码' }] : []),
    ] });
    tabs.push({ id: 'recognize', name: '文字与 AI', items: [
      { act: 'text', icon: '≡', label: '查看文字' },
      { act: 'ai', icon: '✦', label: 'AI 助手' },
      { act: 'compare', icon: '⇄', label: '与另一版比对' },
    ] });
  } else {
    tabs.push({ id: 'text', name: '文字与 AI', items: [
      { act: 'ai', icon: '✦', label: 'AI 助手' },
      { act: 'compare', icon: '⇄', label: '与另一版比对' },
    ] });
  }
  return tabs;
}

export function renderDoc(view, id) {
  view.classList.add('is-doc');
  view.innerHTML = html`<div class="doc-loading"><div class="progress-track"><div class="progress-fill indeterminate"></div></div><p>正在打开文档…</p></div>`;

  let info = null;
  let tabs = [];
  let activeTab = null;
  const selected = new Set(); // 从 1 开始的页码
  let anchor = null;
  let current = 1;
  let zoom = 'fit';
  let panel = null; // { type: 'tool' | 'text' | 'ai' | 'results', tool }
  const results = []; // 本次打开期间的处理结果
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
      <strong>${escapeHtml(err.message)}</strong><p>打开的文档在本机保留 24 小时。<a class="text-button" href="#/">重新打开文件</a></p></div></div></div>`;
  });

  /* ---------- 骨架 ---------- */
  function build() {
    view.innerHTML = html`
      <div class="doc-shell">
        <header class="doc-top">
          <a class="icon-button" href="#/" title="返回工作台" aria-label="返回工作台">←</a>
          <div class="doc-title">
            <strong id="doc-name"></strong>
            <small id="doc-meta"></small>
          </div>
          <div class="doc-top-actions">
            <button class="quiet-button small" id="undo-btn" title="撤销 (Ctrl+Z)">↶<span> 撤销</span></button>
            <button class="quiet-button small" id="redo-btn" title="重做 (Ctrl+Y)">↷<span> 重做</span></button>
            <a class="dock-primary small" id="save-btn" href="#" download>下载</a>
          </div>
        </header>
        <nav class="doc-ribbon" aria-label="文档操作">
          <div class="ribbon-tabs" role="tablist" id="ribbon-tabs"></div>
          <div class="ribbon-items" id="ribbon-items"></div>
          <div class="ribbon-target" id="ribbon-target"></div>
        </nav>
        <div id="doc-banner"></div>
        <div class="doc-body">
          <aside class="doc-thumbs" id="doc-thumbs" aria-label="页面缩略图"></aside>
          <section class="doc-canvas" id="doc-canvas" tabindex="0" aria-label="文档页面"></section>
          <aside class="doc-panel" id="doc-panel" hidden></aside>
        </div>
        <footer class="doc-status">
          <span id="status-page"></span>
          <span class="doc-zoom">
            <button class="text-button" data-zoom="out" aria-label="缩小">−</button>
            <span id="zoom-label">适合宽度</span>
            <button class="text-button" data-zoom="in" aria-label="放大">＋</button>
            <button class="text-button" data-zoom="fit">适合宽度</button>
          </span>
        </footer>
        <input type="file" id="insert-input" accept=".pdf,.png,.jpg,.jpeg,.bmp,.webp,.tif,.tiff" hidden>
      </div>`;
    root = view.querySelector('.doc-shell');

    $('#undo-btn', root).addEventListener('click', () => history_('undo'));
    $('#redo-btn', root).addEventListener('click', () => history_('redo'));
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
      runItem(item);
    });
    $('.doc-zoom', root).addEventListener('click', (e) => {
      const b = e.target.closest('[data-zoom]');
      if (!b) return;
      const cur = zoom === 'fit' ? fitScale() : zoom;
      if (b.dataset.zoom === 'fit') zoom = 'fit';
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
  }

  function renderHeader() {
    $('#doc-name', root).textContent = info.name;
    const parts = [kindLabel(info.name)];
    if (info.page_count) parts.push(`${info.page_count} 页`);
    parts.push(formatBytes(info.size));
    if (info.modified) parts.push(`已修改 · ${info.version_label}`);
    $('#doc-meta', root).textContent = parts.join(' · ');
    const undo = $('#undo-btn', root);
    const redo = $('#redo-btn', root);
    undo.disabled = !info.can_undo || busy;
    redo.disabled = !info.can_redo || busy;
    undo.title = info.can_undo ? `撤销「${info.undo_label}」 (Ctrl+Z)` : '没有可以撤销的操作';
    redo.title = info.can_redo ? `重做「${info.redo_label}」 (Ctrl+Y)` : '没有可以重做的操作';
    const save = $('#save-btn', root);
    save.href = `/api/doc/${info.id}/file?v=${info.rev}`;
    save.setAttribute('download', info.name);
    save.textContent = info.modified ? '下载修改版' : '下载';
    document.title = `${info.name} · 办公助手`;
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
      const off = busy || info.encrypted || (t && t.requires && caps && !caps[t.requires]);
      const title = t ? t.desc : it.label;
      return html`<button type="button" class="ribbon-btn" data-item="${n++}" ${off ? 'disabled' : ''} title="${escapeHtml(title)}">
        <span class="ribbon-icon" aria-hidden="true">${it.icon}</span><span>${it.label}</span></button>`;
    }).join('');
    const pageTab = tab.items.some((it) => ['rotate-left', 'delete'].includes(it.act));
    $('#ribbon-target', root).innerHTML = pageTab && info.kind === 'pdf'
      ? (selected.size
        ? html`作用于已选 <strong>${selected.size}</strong> 页 <button class="text-button" id="clear-sel">取消选择</button>`
        : html`作用于当前第 <strong>${current}</strong> 页 · 在左侧点选多页`)
      : '';
    const clr = $('#clear-sel', root);
    if (clr) clr.addEventListener('click', () => { selected.clear(); syncSelection(); });
  }

  function renderBanner() {
    const el = $('#doc-banner', root);
    if (info.encrypted) {
      el.innerHTML = html`<div class="doc-banner warn"><span>这个 PDF 有打开密码，输入密码后才能查看和处理。</span>
        <form class="inline-controls" id="unlock-form"><input type="password" id="unlock-pw" placeholder="打开密码" autocomplete="off">
        <button class="dock-primary small">打开</button></form>
        <button class="text-button" id="go-recover">忘记密码？</button></div>`;
      $('#unlock-form', root).addEventListener('submit', async (e) => {
        e.preventDefault();
        const pw = $('#unlock-pw', root).value;
        if (!pw) return;
        await mutate(() => ApiClient.postJson(`/api/doc/${info.id}/unlock`, { password: pw }), '已移除打开密码，下载的文件不再需要密码');
      });
      $('#go-recover', root).addEventListener('click', () => handOffTo('recover-password'));
    } else if (info.scanned) {
      const all = info.scanned_pages >= info.page_count;
      el.innerHTML = html`<div class="doc-banner"><span>${all
        ? '<strong>这是扫描件</strong>，页面是图片，文字不能选择、复制和搜索。点「识别文字」后就可以了，转 Word 也会自动识别。'
        : `<strong>有 ${info.scanned_pages} 页是扫描图片</strong>，这些页的文字不能选择和搜索，可以先识别。`}</span>
        <button class="dock-primary small" id="banner-ocr">识别文字</button></div>`;
      $('#banner-ocr', root).addEventListener('click', () => runItem({ act: 'ocr' }));
    } else if (info.kind === 'office' && info.preview_error) {
      el.innerHTML = html`<div class="doc-banner"><span>本机没有可用的 Office 转换引擎，无法显示原版式，下面显示的是文档文字。安装 LibreOffice、Office 或 WPS 后可预览。</span>
        <a class="text-button" href="#/settings">查看引擎</a></div>`;
    } else {
      el.innerHTML = '';
    }
  }

  /* ---------- 缩略图 ---------- */
  function pageSrc(i, w) {
    return `/api/doc/${info.id}/page/${i}?w=${w}&v=${info.rev}`;
  }

  function renderThumbs() {
    const el = $('#doc-thumbs', root);
    const hasPages = info.page_count > 0;
    el.hidden = !hasPages || info.page_count < 2 && info.kind !== 'pdf';
    if (el.hidden) return;
    el.innerHTML = info.pages.map((p, i) => html`
      <button type="button" class="doc-thumb" data-page="${i + 1}" ${info.editable_pages ? 'draggable="true"' : ''} aria-label="第 ${i + 1} 页">
        <span class="doc-thumb-img" style="aspect-ratio:${p.w}/${p.h}"><img src="${pageSrc(i, 200)}" alt="" loading="lazy" draggable="false"></span>
        <span class="doc-thumb-no">${i + 1}</span>
      </button>`).join('') + (info.editable_pages
      ? '<p class="doc-thumb-hint">Ctrl/Shift 多选<br>拖动调整顺序<br>Delete 删除</p>' : '');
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
    if (info.page_count) $('#status-page', root).textContent = `第 ${current} / ${info.page_count} 页${selected.size ? ` · 已选 ${selected.size} 页` : ''}`;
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

  function renderPages() {
    const canvas = $('#doc-canvas', root);
    if (!info.page_count) {
      if (info.encrypted) {
        canvas.innerHTML = '<div class="doc-placeholder">⚿<p>输入密码后显示页面</p></div>';
        return;
      }
      canvas.innerHTML = '<div class="doc-text-view"><p class="muted">正在读取文字…</p></div>';
      ApiClient.request(`/api/doc/${info.id}/text`).then((res) => {
        const text = res.pages.map((p) => p.text).join('\n\n');
        canvas.innerHTML = `<pre class="doc-text-view">${escapeHtml(text) || '<span class="muted">没有读到文字</span>'}</pre>`;
      }).catch((err) => { canvas.innerHTML = `<div class="doc-placeholder">${escapeHtml(err.message)}</div>`; });
      return;
    }
    const tools = info.editable_pages || info.kind === 'image';
    canvas.innerHTML = info.pages.map((p, i) => html`
      <div class="doc-page" data-page="${i + 1}" style="aspect-ratio:${p.w}/${p.h};background-image:url('${pageSrc(i, 200)}')">
        <img alt="第 ${i + 1} 页" loading="lazy" draggable="false">
        ${tools ? html`<div class="page-tools">
          <button type="button" data-page-act="rotate-left" title="向左转">↺</button>
          <button type="button" data-page-act="rotate-right" title="向右转">↻</button>
          ${info.editable_pages ? '<button type="button" data-page-act="delete" title="删除这一页">⌫</button>' : ''}
        </div>` : ''}
        ${info.page_count > 1 ? `<span class="page-no">${i + 1}</span>` : ''}
      </div>`).join('');
    layoutPages();
    syncSelection();
    requestAnimationFrame(() => scrollToPage(current, false));
  }

  function layoutPages() {
    if (disposed || !info || !info.page_count) return;
    const scale = zoom === 'fit' ? fitScale() : zoom;
    $('#zoom-label', root).textContent = zoom === 'fit' ? `适合宽度 · ${Math.round(scale * 100)}%` : `${Math.round(scale * 100)}%`;
    const dpr = window.devicePixelRatio || 1;
    $$('.doc-page', root).forEach((el, i) => {
      const w = info.pages[i].w * unit() * scale;
      el.style.width = `${Math.round(w)}px`;
      const want = Math.min(2400, Math.ceil((w * dpr) / 300) * 300);
      const img = el.querySelector('img');
      if (Number(img.dataset.w) !== want) {
        img.dataset.w = want;
        img.src = pageSrc(i, want);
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
          syncSelection();
          const th = $(`.doc-thumb[data-page="${current}"]`, root);
          if (th) th.scrollIntoView({ block: 'nearest' });
        }
      });
    });
    canvas.addEventListener('click', (e) => {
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
      const cur = zoom === 'fit' ? fitScale() : zoom;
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

  async function mutate(request, okText, busyText = '正在处理…') {
    if (busy) return null;
    setBusy(true, busyText);
    try {
      const res = await request();
      const sizeChanged = res.page_count !== info.page_count;
      info = res;
      recentDocs.touch(info);
      tabs = ribbonFor(info);
      if (!tabs.some((t) => t.id === activeTab)) activeTab = tabs[0].id;
      if (current > info.page_count) current = Math.max(1, info.page_count);
      for (const n of [...selected]) if (n > info.page_count) selected.delete(n);
      if (sizeChanged && res.message && /删除/.test(res.message)) selected.clear();
      busy = false;
      renderAll();
      if (okText || res.message) toast(okText || `${res.message} · 可按 Ctrl+Z 撤销`);
      return res;
    } catch (err) {
      toast(err.message, 'error');
      return null;
    } finally {
      busy = false;
      root.classList.remove('is-busy');
      if (info) { renderHeader(); renderRibbon(); }
    }
  }

  function pageOp(body) {
    return mutate(() => ApiClient.postJson(`/api/doc/${info.id}/pages`, { pages: [], ...body }), null,
      body.op === 'move' ? '正在调整顺序…' : '正在处理页面…');
  }

  function history_(dir) {
    return mutate(() => ApiClient.request(`/api/doc/${info.id}/${dir}`, { method: 'POST' }),
      dir === 'undo' ? `已撤销「${info.undo_label}」` : `已重做「${info.redo_label}」`);
  }

  async function onInsertFile(e) {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('at', String(current));
    await mutate(() => ApiClient.upload(`/api/doc/${info.id}/insert`, fd), null, `正在插入「${file.name}」…`);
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
    setBusy(true, '正在提取页面…');
    try {
      const res = await ApiClient.postJson(`/api/doc/${info.id}/extract`, { op: 'extract', pages });
      addResult({ title: res.filename, info: `提取了第 ${pages.join('、')} 页，当前文档不变`, filename: res.filename, toolName: '提取页面' });
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  async function ocrDoc() {
    if (info.kind !== 'pdf') return showPanel({ type: 'text' });
    if (!info.scanned) {
      toast('这个 PDF 已经有文字层，可以直接选择文字；在右侧查看全部文字');
      return showPanel({ type: 'text' });
    }
    const res = await mutate(() => ApiClient.request(`/api/doc/${info.id}/ocr`, { method: 'POST' }), null,
      `正在识别文字（${info.scanned_pages} 页，每页约 2–4 秒）…`);
    if (res) {
      toast(`${res.message}。现在文字可以选择和搜索了，下载的 PDF 也带文字层`);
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
      <button class="icon-button" data-close-panel aria-label="关闭面板">×</button></div>`;
    if (panel.type === 'tool') renderToolPanel(el, head);
    else if (panel.type === 'text') renderTextPanel(el, head);
    else if (panel.type === 'ai') renderAiPanel(el, head);
    else if (panel.type === 'results') {
      el.innerHTML = head('处理结果', '结果文件保留 2 小时') + '<ul class="result-list" id="panel-results"></ul>';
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
      ${tool.id === 'pdf-to-word' && info.scanned ? '<p class="info-card warn">这是扫描件，「自动判断」会识别文字后再生成 Word。</p>' : ''}
      ${fields.length ? html`<form id="panel-form" class="panel-form" onsubmit="return false">
        ${fields.filter((f) => !f.advanced).map(fieldHtml).join('')}
        ${fields.some((f) => f.advanced) ? html`<details class="advanced"><summary>更多设置</summary>${fields.filter((f) => f.advanced).map(fieldHtml).join('')}</details>` : ''}
      </form>` : ''}
      <button class="dock-primary panel-run" id="panel-run">${escapeHtml(runLabel(tool))}</button>
      <div class="panel-sub">本次结果</div>
      <ul class="result-list" id="panel-results"></ul>`;
    $('#panel-run', el).addEventListener('click', () => runTool(tool));
    renderResults();
  }

  function runLabel(tool) {
    if (tool.group === 'from-pdf' || tool.id === 'office-to-pdf' || tool.id === 'images-to-pdf') return '开始转换';
    return `开始${tool.name.replace(/^(PDF|设置|添加)/, '').slice(0, 6) || '处理'}`;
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
    btn.textContent = '处理中…';
    setBusy(true, `正在${tool.name}…`);
    try {
      const file = await docFile(info);
      const fd = new FormData();
      fd.append(tool.mode === 'many' ? (tool.fileField || 'files') : 'file', file);
      Object.entries(values).forEach(([k, v]) => fd.append(k, v));
      const res = await ApiClient.upload(tool.endpoint, fd);
      const text = tool.info ? tool.info(res) : '处理完成';
      addResult({ title: res.filename, info: text, filename: res.filename, tool, toolName: tool.name });
      history.add({ tool: tool.id, toolName: tool.name, input: info.name, filename: res.filename, info: text });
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
    showPanel({ type: 'tool', tool });
  }

  function addResult(r) {
    results.unshift(r);
    if (!panel || panel.type === 'text' || panel.type === 'ai') showPanel({ type: 'results' });
    else renderResults();
    toast(`完成：${r.info}`);
  }

  function renderResults() {
    const list = $('#panel-results', root);
    if (!list) return;
    if (!results.length) {
      list.innerHTML = '<li class="muted">还没有结果。</li>';
      return;
    }
    list.innerHTML = results.map((r, i) => {
      const ext = extOf(r.filename);
      const canReplace = r.tool && r.tool.replaceable && ext === info.ext;
      return html`<li class="result-row ok">
        <div class="result-main"><strong title="${escapeHtml(r.title)}">${escapeHtml(r.title)}</strong>
          <small class="result-status">${escapeHtml(r.info)}</small></div>
        <div class="result-actions">
          ${canReplace ? `<button type="button" class="dock-primary small" data-apply="${i}">替换当前文档</button>` : ''}
          ${VIEWABLE.includes(ext) ? `<button type="button" class="${canReplace ? 'quiet-button' : 'dock-primary'} small" data-open-output="${escapeHtml(r.filename)}">打开</button>` : ''}
          <a class="quiet-button small" href="${outputUrl(r.filename)}" download="${escapeHtml(r.filename)}">下载</a>
          ${canPreview(r.filename) && !VIEWABLE.includes(ext) ? `<button type="button" class="quiet-button small" data-preview="${escapeHtml(r.filename)}">预览</button>` : ''}
        </div></li>`;
    }).join('');
  }

  async function onViewClick(e) {
    const apply = e.target.closest('[data-apply]');
    if (apply) {
      const r = results[Number(apply.dataset.apply)];
      await mutate(() => ApiClient.postJson(`/api/doc/${info.id}/apply`, { filename: r.filename, label: r.toolName || '应用处理结果' }),
        `已替换为「${r.toolName}」的结果 · 可按 Ctrl+Z 撤销`);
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
    el.innerHTML = html`${head(info.kind === 'image' ? '识别文字' : '文档文字')}
      <div id="text-body"><div class="progress-track"><div class="progress-fill indeterminate"></div></div>
      <p class="muted">${info.kind === 'image' ? '正在识别，通常几秒钟…' : '正在读取…'}</p></div>`;
    try {
      const res = await ApiClient.request(`/api/doc/${info.id}/text${info.kind === 'image' ? '?ocr=1' : ''}`);
      if (!panel || panel.type !== 'text') return;
      const body = $('#text-body', root);
      const missing = res.pages.filter((p) => p.scanned).length;
      const text = res.pages.map((p) => (res.pages.length > 1 ? `【第 ${p.page} 页】\n` : '') + (p.text || (p.scanned ? '（扫描页，尚未识别）' : ''))).join('\n\n');
      body.innerHTML = html`
        ${missing ? html`<div class="info-card warn">${missing} 页是扫描图片，还没有文字。
          <button class="dock-primary small" id="text-ocr">识别文字</button></div>` : ''}
        <textarea class="ocr-text panel-text" id="panel-text" spellcheck="false">${escapeHtml(text)}</textarea>
        <div class="result-actions">
          <button class="dock-primary small" id="text-docx">导出 Word</button>
          <button class="quiet-button small" id="text-copy">复制全文</button>
          <button class="quiet-button small" id="text-ai">交给 AI</button>
        </div>
        ${res.engine ? `<p class="muted">识别引擎：${escapeHtml(res.engine)}，可以直接在框里修改后再导出</p>` : ''}`;
      $('#text-ocr', body)?.addEventListener('click', () => ocrDoc());
      $('#text-copy', body).addEventListener('click', () => copyText($('#panel-text', body).value));
      $('#text-ai', body).addEventListener('click', () => showPanel({ type: 'ai' }));
      $('#text-docx', body).addEventListener('click', async (ev) => {
        ev.target.disabled = true;
        try {
          const title = info.name.replace(/\.[^.]+$/, '');
          const r = await ApiClient.postJson('/api/system/export-docx', { title, content: $('#panel-text', body).value });
          addResult({ title: r.filename, info: '文字已导出为 Word', filename: r.filename, toolName: '导出 Word' });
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
  function renderAiPanel(el, head) {
    const ai = state.capabilities && state.capabilities.ai;
    const ready = ai && ai.ready;
    el.innerHTML = html`${head('AI 助手', ready ? `模型：${escapeHtml(ai.model)}${ai.is_local ? ' · 本机' : ' · 在线'}` : '')}
      ${ready ? '' : '<div class="info-card warn">还没有配置 AI。到「设置 → AI 接口」接入本机 Ollama / LM Studio 或在线模型后即可使用。<a class="text-button" href="#/settings">去设置</a></div>'}
      ${ready && !ai.is_local ? '<p class="info-card warn">当前是在线模型，文档文字会发送到该服务。</p>' : ''}
      <fieldset class="mode-switch ai-tasks" aria-label="AI 任务">${AI_TASKS.map(([v, t], i) => html`
        <label><input type="radio" name="ai-task" value="${v}" ${i === 0 ? 'checked' : ''}><span>${t}</span></label>`).join('')}</fieldset>
      <select id="ai-lang" hidden>${['英文', '中文（简体）', '日文', '韩文', '法文', '德文'].map((l) => `<option>${l}</option>`).join('')}</select>
      <textarea id="ai-q" rows="3" placeholder="想问这份文档什么？例如：需要我办理哪些事项？" hidden></textarea>
      <button class="dock-primary panel-run" id="ai-run" ${ready ? '' : 'disabled'}>开始</button>
      <div id="ai-answer"></div>`;
    const sync = () => {
      const task = $('input[name="ai-task"]:checked', el).value;
      $('#ai-lang', el).hidden = task !== 'translate';
      $('#ai-q', el).hidden = task !== 'ask';
    };
    $('.ai-tasks', el).addEventListener('change', sync);
    $('#ai-run', el).addEventListener('click', async () => {
      const task = $('input[name="ai-task"]:checked', el).value;
      const question = $('#ai-q', el).value.trim();
      if (task === 'ask' && !question) { toast('请先写下你的问题', 'warn'); return; }
      const btn = $('#ai-run', el);
      const out = $('#ai-answer', el);
      btn.disabled = true;
      out.innerHTML = '<div class="progress-track"><div class="progress-fill indeterminate"></div></div><p class="muted">AI 正在读文档…扫描件会先识别文字</p>';
      try {
        const fd = new FormData();
        fd.append('file', await docFile(info));
        fd.append('task', task);
        if (question) fd.append('question', question);
        fd.append('target_lang', $('#ai-lang', el).value);
        const res = await ApiClient.upload('/api/ai/run', fd);
        out.innerHTML = html`<div class="md-body">${renderMarkdown(res.answer)}</div>
          ${res.truncated ? `<p class="muted">文档较长，只读取了前 ${res.used_chars} 字</p>` : ''}
          <div class="result-actions"><button class="quiet-button small" id="ai-copy">复制</button>
          <button class="quiet-button small" id="ai-docx">导出 Word</button></div>`;
        $('#ai-copy', out).addEventListener('click', () => copyText(res.answer));
        $('#ai-docx', out).addEventListener('click', async () => {
          try {
            const r = await ApiClient.postJson('/api/system/export-docx', { title: `${info.name} · ${res.label}`, content: res.answer });
            addResult({ title: r.filename, info: `AI ${res.label}已导出为 Word`, filename: r.filename, toolName: 'AI' });
          } catch (err) { toast(err.message, 'error'); }
        });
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
    if (!info || (t && t.closest && t.closest('input,textarea,select,[contenteditable]'))) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); if (info.can_undo) history_('undo'); }
    else if (mod && (e.key.toLowerCase() === 'y' || (e.key.toLowerCase() === 'z' && e.shiftKey))) { e.preventDefault(); if (info.can_redo) history_('redo'); }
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

  const onResize = () => { if (zoom === 'fit') layoutPages(); };
  window.addEventListener('resize', onResize);
  const onCaps = () => { if (info) { renderRibbon(); if (panel && panel.type === 'ai') renderPanel(); } };
  window.addEventListener('capabilities', onCaps);

  return () => {
    disposed = true;
    view.classList.remove('is-doc');
    document.title = '办公助手 · 本地离线';
    document.removeEventListener('keydown', onKey);
    view.removeEventListener('click', onViewClick);
    window.removeEventListener('resize', onResize);
    window.removeEventListener('capabilities', onCaps);
  };
}
