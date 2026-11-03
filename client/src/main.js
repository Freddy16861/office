/**
 * App Entry
 * 外壳：哈希路由、主题、服务状态与本机能力检测
 */

import './styles/tokens.css';
import './styles/app.css';

import { ApiClient } from './utils/api-client.js';
import { state, history } from './state.js';
import { $, $$ } from './ui.js';
import { renderHome, renderAllTools } from './views/home.js';
import { renderTool } from './views/tool.js';
import { renderAi } from './views/ai.js';
import { renderHistory } from './views/history.js';
import { renderSettings } from './views/settings.js';

const view = $('#view');
let cleanup = null;

function route() {
  const hash = location.hash.replace(/^#\/?/, '');
  const [name, arg] = hash.split('/');
  if (typeof cleanup === 'function') cleanup();
  cleanup = null;
  view.innerHTML = '';
  view.scrollTop = 0;

  const active = name === 'tool' ? 'tools' : (name || 'home');
  $$('.side .nav').forEach((a) => a.classList.toggle('active', a.dataset.route === active));

  if (name === 'tool') cleanup = renderTool(view, decodeURIComponent(arg || ''));
  else if (name === 'tools') cleanup = renderAllTools(view);
  else if (name === 'ai') cleanup = renderAi(view);
  else if (name === 'history') cleanup = renderHistory(view);
  else if (name === 'settings') cleanup = renderSettings(view, { onCapabilities: loadCapabilities });
  else cleanup = renderHome(view);

  updateHistoryCount();
  view.focus({ preventScroll: true });
}

export function updateHistoryCount() {
  const el = $('#history-count');
  const n = history.list().filter((e) => !history.isExpired(e)).length;
  el.hidden = n === 0;
  el.textContent = n;
}
window.addEventListener('history-changed', updateHistoryCount);

function initTheme() {
  $('#theme-toggle').addEventListener('click', () => {
    const root = document.documentElement;
    const systemDark = matchMedia('(prefers-color-scheme: dark)').matches;
    const cur = root.getAttribute('data-theme') || (systemDark ? 'dark' : 'light');
    const next = cur === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    try { localStorage.setItem('theme', next); } catch (_) {}
  });
}

async function checkHealth() {
  const el = $('#service-status');
  let online = false;
  try {
    await ApiClient.request('/api/health');
    online = true;
  } catch (_) {}
  el.textContent = online ? '本地服务在线' : '服务未连接，正在重试…';
  el.classList.toggle('online', online);
  // 断线时更快重试，在线时低频检查
  setTimeout(checkHealth, online ? 30000 : 5000);
}

export async function loadCapabilities() {
  try {
    state.capabilities = await ApiClient.request('/api/system/capabilities');
    window.dispatchEvent(new CustomEvent('capabilities', { detail: state.capabilities }));
  } catch (_) {}
}

initTheme();
checkHealth();
loadCapabilities();
window.addEventListener('hashchange', route);
route();
