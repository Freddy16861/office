/**
 * History View
 * 处理记录：保存在本机浏览器；成果文件 2 小时内可下载、预览或继续处理
 */

import { history, OUTPUT_TTL_MS } from '../state.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, kindTag } from '../ui.js';
import { resultActions, bindResultActions } from './tool.js';
import { TOOL_MAP } from '../tools.js';
import { t, getLanguage } from '../i18n/index.js';

function timeText(t) {
  const d = new Date(t);
  const pad = (n) => String(n).padStart(2, '0');
  const today = new Date().toDateString() === d.toDateString();
  const day = today ? t('time.today') : d.toLocaleDateString(getLanguage(), { month: 'short', day: 'numeric' });
  return `${day} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function leftText(entry) {
  const left = OUTPUT_TTL_MS - (Date.now() - entry.time);
  const mins = Math.max(1, Math.round(left / 60000));
  return mins >= 60 ? t('history.leftHours', { h: Math.floor(mins / 60), m: mins % 60 }) : t('history.leftMinutes', { m: mins });
}

export function renderHistory(view) {
  view.innerHTML = html`
    <div class="page-head">
      <div><h2>${t('nav.history')}</h2><p>${t('history.lead')}</p></div>
      <button class="quiet-button" id="clear-history">${t('history.clear')}</button>
    </div>
    <section class="studio-panel"><ul class="result-list" id="history-list"></ul></section>`;

  const list = $('#history-list', view);
  bindResultActions(list);

  function render() {
    const items = history.list();
    $('#clear-history', view).hidden = !items.length;
    list.innerHTML = items.length ? items.map((e) => {
      const expired = history.isExpired(e);
      return html`
        <li class="result-row ${expired ? 'expired' : 'ok'}" data-id="${e.id}">
          <div class="result-main">
            <span class="result-meta"><span>${escapeHtml(TOOL_MAP[e.tool] ? TOOL_MAP[e.tool].name : (e.toolName || e.tool))}</span><span>${timeText(e.time)}</span>${kindTag(e.filename)}</span>
            <strong title="${escapeHtml(e.filename)}">${escapeHtml(e.filename)}</strong>
            <small class="result-status">${escapeHtml(e.info || '')}${e.input ? ` · ${escapeHtml(t('history.from', { name: e.input }))}` : ''}</small>
            <small class="result-expiry">${expired ? t('history.expired') : leftText(e)}</small>
          </div>
          <div class="result-actions">
            ${expired ? '' : resultActions(e.filename, e.tool)}
            <button type="button" class="text-button danger" data-remove="${e.id}">${t('history.remove')}</button>
          </div>
        </li>`;
    }).join('') : html`
      <div class="empty-state"><span class="empty-icon">☰</span><div><strong>${t('history.empty')}</strong>
        <p>${t('history.emptyHint')} <a class="text-button" href="#/">${t('nav.home')} →</a></p></div></div>`;
  }

  list.addEventListener('click', (e) => {
    const rm = e.target.closest('[data-remove]');
    if (rm) {
      history.remove(rm.dataset.remove);
      render();
    }
  });
  $('#clear-history', view).addEventListener('click', () => {
    if (confirm(t('history.confirmClear'))) {
      history.clear();
      render();
    }
  });
  render();
  const timer = setInterval(render, 60000);
  return () => clearInterval(timer);
}
