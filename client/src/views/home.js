/**
 * Home & All Tools
 * 工作台：打开文件进入阅读器（多个文件可合并 / 比对）、最近打开；全部工具：分组网格 + 搜索
 */

import { GROUPS, TOOLS, TOOL_MAP, IMAGES, kindLabel, extOf } from '../tools.js';
import { state, handOff, history, recentDocs } from '../state.js';
import { $, $$, html, toast, bindDropzone, renderFileList } from '../ui.js';
import { ApiClient } from '../utils/api-client.js';
import { openDocument, openOutput } from '../docs.js';
import { escapeHtml } from '../utils/file-helper.js';

export function toolHref(tool) {
  return tool.route ? `#/${tool.route}` : `#/tool/${tool.id}`;
}

function toolUnavailable(tool) {
  const caps = state.capabilities;
  return tool.requires && caps && !caps[tool.requires];
}

function toolCard(tool) {
  const off = toolUnavailable(tool);
  return html`
    <a class="tool-card${off ? ' is-off' : ''}" href="${toolHref(tool)}" data-tool="${tool.id}">
      <span class="tool-icon" aria-hidden="true">${tool.icon}</span>
      <span class="tool-text">
        <strong>${tool.name}</strong>
        <small>${off ? '需要安装 LibreOffice、Office 或 WPS' : tool.desc}</small>
      </span>
    </a>`;
}

function renderGrid(container, query = '') {
  const q = query.trim().toLowerCase();
  const match = (t) => !q || (t.name + t.desc + t.accept.join(' ')).toLowerCase().includes(q);
  const groups = GROUPS.map((g) => ({ g, tools: TOOLS.filter((t) => t.group === g.id && match(t)) })).filter((x) => x.tools.length);
  container.innerHTML = groups.length ? groups.map(({ g, tools }) => html`
    <section class="tool-group">
      <div class="tool-group-head"><h3>${g.name}</h3><span>${g.desc}</span></div>
      <div class="tool-grid">${tools.map(toolCard).join('')}</div>
    </section>`).join('') : html`
    <div class="empty-state"><span class="empty-icon">⌕</span><div><strong>没有找到「${escapeHtml(query)}」相关的工具</strong>
    <p>试试“转换”“合并”“密码”“水印”“识别”等关键词。</p></div></div>`;
}

export function renderAllTools(view) {
  view.innerHTML = html`
    <div class="page-head">
      <div><h2>全部工具</h2><p>${TOOLS.length} 个工具，全部在本机处理，文件不会上传到网络。</p></div>
      <input class="search-input" id="tool-search" type="search" placeholder="搜索工具，例如：合并、密码、Word" aria-label="搜索工具">
    </div>
    <div id="tool-groups"></div>`;
  const grid = $('#tool-groups', view);
  renderGrid(grid);
  const search = $('#tool-search', view);
  search.addEventListener('input', () => renderGrid(grid, search.value));
  const onCaps = () => renderGrid(grid, search.value);
  window.addEventListener('capabilities', onCaps);
  return () => window.removeEventListener('capabilities', onCaps);
}

export function renderHome(view) {
  const files = [];
  view.innerHTML = html`
    <div class="home-intro">
      <div class="eyebrow">LOCAL OFFICE ASSISTANT</div>
      <h1>打开文件，<br>在文档上直接处理。</h1>
      <p>旋转、删页、排序、识别文字、转 Word、加密、AI 解读……打开后上方就是对应的操作，不用再到处找入口。</p>
    </div>

    <section class="studio-panel home-drop">
      <div class="dropzone large" id="home-dropzone">
        <span class="dropzone-icon">⇣</span>
        <strong>拖入或点击打开文件</strong>
        <small>PDF、Word、Excel、PPT、WPS、图片、文本 · 放入多个文件可以合并或比对</small>
      </div>
      <div id="home-multi"></div>
    </section>

    <section class="home-section" id="recent-section" hidden>
      <div class="section-heading"><h2>最近打开</h2><span class="muted">保留 24 小时，修改记录可以撤销</span></div>
      <ul class="recent-list" id="recent-list"></ul>
    </section>

    <section class="home-section">
      <div class="section-heading"><h2>常用工具</h2><a class="text-button" href="#/tools">全部 ${TOOLS.length} 个工具 →</a></div>
      <div class="tool-grid" id="home-popular"></div>
    </section>`;

  const popular = ['merge', 'images-to-pdf', 'compare', 'office-to-pdf', 'ocr', 'ai'];
  const renderPopular = () => { $('#home-popular', view).innerHTML = popular.map((id) => toolCard(TOOL_MAP[id])).join(''); };
  renderPopular();

  /* 最近打开 */
  const renderRecent = () => {
    const list = recentDocs.list();
    $('#recent-section', view).hidden = !list.length;
    $('#recent-list', view).innerHTML = list.slice(0, 8).map((d) => html`
      <li><a class="recent-row" href="#/doc/${d.id}">
        <span class="file-kind">${kindLabel(d.name)}</span>
        <span class="file-name">${escapeHtml(d.name)}</span>
        <span class="file-size">${d.pages ? `${d.pages} 页 · ` : ''}${timeAgo(d.time)}</span>
      </a><button class="text-button" data-forget="${d.id}" aria-label="从列表移除">×</button></li>`).join('');
  };
  renderRecent();
  $('#recent-list', view).addEventListener('click', (e) => {
    const b = e.target.closest('[data-forget]');
    if (b) { recentDocs.remove(b.dataset.forget); renderRecent(); }
  });

  /* 放入文件：一个直接打开；多个给出合并 / 比对 / 逐个打开 */
  const multi = $('#home-multi', view);
  const zone = $('#home-dropzone', view);

  async function openOne(file) {
    zone.classList.add('is-loading');
    zone.querySelector('strong').textContent = `正在打开「${file.name}」…`;
    try {
      await openDocument(file);
    } catch (err) {
      toast(err.message, 'error');
      zone.classList.remove('is-loading');
      zone.querySelector('strong').textContent = '拖入或点击打开文件';
    }
  }

  const refresh = () => {
    if (!files.length) { multi.innerHTML = ''; return; }
    const exts = files.map((f) => extOf(f.name));
    const allPdf = exts.every((e) => e === '.pdf');
    const allImg = exts.every((e) => IMAGES.includes(e));
    const options = [];
    if (allPdf) options.push(['merge', '⧉', '合并成一个 PDF', '按下面的顺序拼接，然后打开']);
    if (allImg) options.push(['images-to-pdf', '⊞', '合成一个 PDF', '每张图片一页，然后打开']);
    if (files.length === 2) options.push(['compare', '⇄', '比对两份文件', '逐行找出新增、删除和修改']);
    options.push(['open-all', '↗', '逐个打开', '先打开第一个，其余在「最近打开」里']);
    multi.innerHTML = html`
      <ul class="file-list" id="home-files"></ul>
      <div class="suggest-head">放入了 ${files.length} 个文件，要怎么处理？</div>
      <div class="chip-row">${options.map(([id, icon, name, desc], i) => html`
        <button class="suggest-chip${i === 0 ? ' primary' : ''}" data-multi="${id}" title="${desc}"><span aria-hidden="true">${icon}</span>${name}</button>`).join('')}
      </div>`;
    renderFileList($('#home-files', multi), files, { sortable: true, onChange: refresh });
  };

  multi.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-multi]');
    if (!b) return;
    const act = b.dataset.multi;
    if (act === 'compare') {
      handOff(files);
      location.hash = toolHref(TOOL_MAP.compare);
      return;
    }
    $$('[data-multi]', multi).forEach((x) => { x.disabled = true; });
    b.textContent = '处理中…';
    try {
      if (act === 'open-all') {
        // 后面的先打开，最后打开第一个并进入阅读器
        for (const f of files.slice(1).reverse()) {
          const fd = new FormData();
          fd.append('file', f);
          recentDocs.touch(await ApiClient.upload('/api/doc/open', fd));
        }
        await openDocument(files[0]);
        return;
      }
      const tool = TOOL_MAP[act];
      const fd = new FormData();
      files.forEach((f) => fd.append(tool.fileField || 'files', f));
      const res = await ApiClient.upload(tool.endpoint, fd);
      history.add({ tool: tool.id, toolName: tool.name, input: `${files[0].name} 等 ${files.length} 个文件`, filename: res.filename, info: tool.info(res) });
      await openOutput(res.filename);
    } catch (err) {
      toast(err.message, 'error');
      refresh();
    }
  });

  bindDropzone(zone, {
    onFiles: (added) => {
      if (!files.length && added.length === 1) {
        openOne(added[0]);
        return;
      }
      files.push(...added);
      refresh();
    },
  });

  const onCaps = () => renderPopular();
  window.addEventListener('capabilities', onCaps);
  window.addEventListener('docs-changed', renderRecent);
  return () => {
    window.removeEventListener('capabilities', onCaps);
    window.removeEventListener('docs-changed', renderRecent);
  };
}

function timeAgo(t) {
  const m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return '刚刚';
  if (m < 60) return `${m} 分钟前`;
  const h = Math.round(m / 60);
  return h < 24 ? `${h} 小时前` : `${Math.round(h / 24)} 天前`;
}
