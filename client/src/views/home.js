/**
 * Home & All Tools
 * 工作台：先放文件，按文件类型推荐工具；全部工具：分组网格 + 搜索
 */

import { GROUPS, TOOLS, TOOL_MAP, recommendedFor, toolsForFile, kindLabel } from '../tools.js';
import { state, handOff } from '../state.js';
import { $, html, bindDropzone, renderFileList } from '../ui.js';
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
      <h1>把文件拖进来，<br>剩下的交给它。</h1>
      <p>转换、整理、加密、识别、比对，再加上可接入本机大模型的 AI 助手 —— 全部在这台电脑上完成。</p>
    </div>

    <section class="studio-panel home-drop">
      <div class="dropzone large" id="home-dropzone">
        <span class="dropzone-icon">⇣</span>
        <strong>拖入或点击选择文件</strong>
        <small>PDF、Word、Excel、PPT、WPS、图片都可以，一次放多个也行</small>
      </div>
      <ul class="file-list" id="home-files"></ul>
      <div id="home-suggest"></div>
    </section>

    <section class="home-section">
      <div class="section-heading"><h2>常用工具</h2><a class="text-button" href="#/tools">查看全部 ${TOOLS.length} 个 →</a></div>
      <div class="tool-grid" id="home-popular"></div>
    </section>`;

  const popular = ['pdf-to-word', 'office-to-pdf', 'merge', 'compress', 'ocr', 'compare', 'set-password', 'ai'];
  const renderPopular = () => { $('#home-popular', view).innerHTML = popular.map((id) => toolCard(TOOL_MAP[id])).join(''); };
  renderPopular();

  const list = $('#home-files', view);
  const suggest = $('#home-suggest', view);

  const refresh = () => {
    renderFileList(list, files, { onChange: refresh });
    if (!files.length) {
      suggest.innerHTML = '';
      return;
    }
    // 所有文件都能用的工具优先；否则按第一个文件推荐
    const common = TOOLS.filter((t) => files.every((f) => toolsForFile(f.name).includes(t)))
      .filter((t) => t.id !== 'compare' || files.length === 2);
    let firstIds = recommendedFor(files[0].name);
    // 多个文件时，“合成一个”最常用，排到最前面
    if (files.length > 1) firstIds = ['merge', 'images-to-pdf', 'compare', ...firstIds];
    const first = [...new Set(firstIds)].map((id) => TOOL_MAP[id]).filter((t) => common.includes(t)).slice(0, 6);
    const rest = common.filter((t) => !first.includes(t));
    const kinds = [...new Set(files.map((f) => kindLabel(f.name)))].join('、');
    const chip = (t, primary) => html`
      <button class="suggest-chip${primary ? ' primary' : ''}" data-go="${t.id}" ${toolUnavailable(t) ? 'disabled title="本机缺少转换引擎"' : ''}>
        <span aria-hidden="true">${t.icon}</span>${t.name}</button>`;
    suggest.innerHTML = common.length ? html`
      <div class="suggest-head">${files.length} 个${kinds}文件，推荐这样处理：</div>
      <div class="chip-row">${first.map((t) => chip(t, true)).join('')}</div>
      ${rest.length ? html`<details class="more-tools"><summary class="text-button">其他 ${rest.length} 个可用工具</summary>
        <div class="chip-row">${rest.map((t) => chip(t, false)).join('')}</div></details>` : ''}` : html`
      <div class="error-card">这几个文件类型不同，没有能同时处理它们的工具。可以分开放入，或先「转为 PDF」再一起处理。</div>`;
  };

  suggest.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-go]');
    if (!btn) return;
    const tool = TOOL_MAP[btn.dataset.go];
    handOff(files);
    location.hash = toolHref(tool);
  });

  bindDropzone($('#home-dropzone', view), {
    onFiles: (added) => { files.push(...added); refresh(); },
  });

  const onCaps = () => { renderPopular(); refresh(); };
  window.addEventListener('capabilities', onCaps);
  return () => window.removeEventListener('capabilities', onCaps);
}
