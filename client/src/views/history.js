/**
 * History View
 * 处理记录：保存在本机浏览器；成果文件 2 小时内可下载、预览或继续处理
 */

import { history, OUTPUT_TTL_MS } from '../state.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, kindTag } from '../ui.js';
import { resultActions, bindResultActions } from './tool.js';

function timeText(t) {
  const d = new Date(t);
  const pad = (n) => String(n).padStart(2, '0');
  const today = new Date().toDateString() === d.toDateString();
  return `${today ? '今天' : `${d.getMonth() + 1}月${d.getDate()}日`} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function leftText(entry) {
  const left = OUTPUT_TTL_MS - (Date.now() - entry.time);
  const mins = Math.max(1, Math.round(left / 60000));
  return mins >= 60 ? `还可下载约 ${Math.floor(mins / 60)} 小时 ${mins % 60} 分` : `还可下载约 ${mins} 分钟`;
}

export function renderHistory(view) {
  view.innerHTML = html`
    <div class="page-head">
      <div><h2>处理记录</h2><p>记录只保存在这台电脑的浏览器里。成果文件在本机保留 2 小时，过期后需要重新处理。</p></div>
      <button class="quiet-button" id="clear-history">清空记录</button>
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
            <span class="result-meta"><span>${escapeHtml(e.toolName || e.tool)}</span><span>${timeText(e.time)}</span>${kindTag(e.filename)}</span>
            <strong title="${escapeHtml(e.filename)}">${escapeHtml(e.filename)}</strong>
            <small class="result-status">${escapeHtml(e.info || '')}${e.input ? ` · 来自 ${escapeHtml(e.input)}` : ''}</small>
            <small class="result-expiry">${expired ? '成果文件已清理，需要重新处理' : leftText(e)}</small>
          </div>
          <div class="result-actions">
            ${expired ? '' : resultActions(e.filename, e.tool)}
            <button type="button" class="text-button danger" data-remove="${e.id}">删除记录</button>
          </div>
        </li>`;
    }).join('') : html`
      <div class="empty-state"><span class="empty-icon">☰</span><div><strong>还没有处理过文件。</strong>
        <p>去 <a class="text-button" href="#/">工作台</a> 放入文件，处理结果会自动记在这里。</p></div></div>`;
  }

  list.addEventListener('click', (e) => {
    const rm = e.target.closest('[data-remove]');
    if (rm) {
      history.remove(rm.dataset.remove);
      render();
    }
  });
  $('#clear-history', view).addEventListener('click', () => {
    if (confirm('清空所有处理记录？已生成的文件不受影响，2 小时后会自动清理。')) {
      history.clear();
      render();
    }
  });
  render();
  const timer = setInterval(render, 60000);
  return () => clearInterval(timer);
}
