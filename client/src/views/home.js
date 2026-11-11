/**
 * Home & All Tools
 * 工作台：打开文件进入阅读器（多个文件可合并 / 比对）、最近打开；全部工具：分组网格 + 搜索
 */

import { GROUPS, TOOLS, TOOL_MAP, IMAGES, INVOICES, kindLabel, extOf } from '../tools.js';
import { state, handOff, takePending, history, recentDocs } from '../state.js';
import { $, $$, html, toast, bindDropzone, renderFileList } from '../ui.js';
import { ApiClient } from '../utils/api-client.js';
import { openDocument, openOutput } from '../docs.js';
import { escapeHtml } from '../utils/file-helper.js';
import { t } from '../i18n/index.js';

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
        <small>${off ? t('tools.needEngine') : tool.desc}</small>
      </span>
    </a>`;
}

function renderGrid(container, query = '') {
  const q = query.trim().toLowerCase();
  const match = (tool) => !q || (tool.name + tool.desc + tool.accept.join(' ')).toLowerCase().includes(q);
  const groups = GROUPS.map((g) => ({ g, tools: TOOLS.filter((tool) => tool.group === g.id && match(tool)) })).filter((x) => x.tools.length);
  container.innerHTML = groups.length ? groups.map(({ g, tools }) => html`
    <section class="tool-group">
      <div class="tool-group-head"><h3>${g.name}</h3><span>${g.desc}</span></div>
      <div class="tool-grid">${tools.map(toolCard).join('')}</div>
    </section>`).join('') : html`
    <div class="empty-state"><span class="empty-icon">⌕</span><div><strong>${escapeHtml(t('tools.noMatch', { q: query }))}</strong>
    <p>${t('tools.noMatchHint')}</p></div></div>`;
}

export function renderAllTools(view) {
  view.innerHTML = html`
    <div class="page-head">
      <div><h2>${t('tools.title')}</h2><p>${t('tools.subtitle', { n: TOOLS.length })}</p></div>
      <input class="search-input" id="tool-search" type="search" placeholder="${t('tools.search')}" aria-label="${t('tools.searchLabel')}">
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
  // 切换语言重绘时，已放入的多个文件会交回来
  const files = takePending();
  view.innerHTML = html`
    <div class="home-intro">
      <div class="eyebrow">FROFFICE</div>
      <h1>${t('home.title1')}<br>${t('home.title2')}</h1>
      <p>${t('home.lead')}</p>
    </div>

    <section class="studio-panel home-drop">
      <div class="dropzone large" id="home-dropzone">
        <span class="dropzone-icon">⇣</span>
        <strong>${t('home.drop')}</strong>
        <small>${t('home.dropHint')}</small>
      </div>
      <div id="home-multi"></div>
    </section>

    <section class="home-section" id="recent-section" hidden>
      <div class="section-heading"><h2>${t('home.recent')}</h2><span class="muted">${t('home.recentHint')}</span></div>
      <ul class="recent-list" id="recent-list"></ul>
    </section>

    <section class="home-section">
      <div class="section-heading"><h2>${t('home.popular')}</h2><a class="text-button" href="#/tools">${t('home.allTools', { n: TOOLS.length })}</a></div>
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
        <span class="file-size">${d.pages ? `${t('common.pages', { n: d.pages })} · ` : ''}${timeAgo(d.time)}</span>
      </a><button class="text-button" data-forget="${d.id}" aria-label="${t('home.forget')}">×</button></li>`).join('');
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
    zone.querySelector('strong').textContent = t('home.opening', { name: file.name });
    try {
      await openDocument(file);
    } catch (err) {
      toast(err.message, 'error');
      zone.classList.remove('is-loading');
      zone.querySelector('strong').textContent = t('home.drop');
    }
  }

  const refresh = () => {
    if (!files.length) { multi.innerHTML = ''; return; }
    const exts = files.map((f) => extOf(f.name));
    const allPdf = exts.every((e) => e === '.pdf');
    const allImg = exts.every((e) => IMAGES.includes(e));
    const options = [];
    if (allPdf) options.push(['merge', '⧉']);
    if (allImg) options.push(['images-to-pdf', '⊞']);
    if (exts.every((e) => INVOICES.includes(e))) {
      options.push(['invoice-ledger', '¥'], ['invoice-print', '⎙']);
    }
    if (files.length === 2) options.push(['compare', '⇄']);
    options.push(['open-all', '↗']);
    multi.innerHTML = html`
      <ul class="file-list" id="home-files"></ul>
      <div class="suggest-head">${t('home.multiHead', { n: files.length })}</div>
      <div class="chip-row">${options.map(([id, icon], i) => html`
        <button class="suggest-chip${i === 0 ? ' primary' : ''}" data-multi="${id}" title="${t(`home.multi.${id}.desc`)}"><span aria-hidden="true">${icon}</span>${t(`home.multi.${id}`)}</button>`).join('')}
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
    b.textContent = t('common.working');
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
      history.add({ tool: tool.id, toolName: tool.name, input: t('home.manyFiles', { name: files[0].name, n: files.length }), filename: res.filename, info: tool.info(res) });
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
  refresh();

  const onCaps = () => renderPopular();
  window.addEventListener('capabilities', onCaps);
  window.addEventListener('docs-changed', renderRecent);
  return () => {
    if (state.keepInputs && files.length) handOff(files);
    window.removeEventListener('capabilities', onCaps);
    window.removeEventListener('docs-changed', renderRecent);
  };
}

function timeAgo(time) {
  const m = Math.round((Date.now() - time) / 60000);
  if (m < 1) return t('time.justNow');
  if (m < 60) return t('time.minutes', { n: m });
  const h = Math.round(m / 60);
  return h < 24 ? t('time.hours', { n: h }) : t('time.days', { n: Math.round(h / 24) });
}
