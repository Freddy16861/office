/**
 * App Entry
 * 外壳：哈希路由、主题、服务状态与本机能力检测
 */

import './styles/tokens.css';
import './styles/app.css';
import './styles/pa-theme.css';
import { readTheme, setTheme, THEMES } from './theme.js';

import { ApiClient } from './utils/api-client.js';
import { state, history, recentDocs } from './state.js';
import { $, $$ } from './ui.js';
import { renderHome, renderAllTools } from './views/home.js';
import { renderTool } from './views/tool.js';
import { renderDoc } from './views/doc.js';
import { renderAi } from './views/ai.js';
import { renderHistory } from './views/history.js';
import { renderSettings } from './views/settings.js';
import { t, applyTranslations, onLanguageChange, createLanguageSelect } from './i18n/index.js';

const hosted = globalThis.__PA_OFFICE__;
if (hosted) {
  document.documentElement.dataset.paHosted = '';
  // PA owns identity and the surrounding navigation; AI is outside this integration.
  const style = document.createElement('style');
  style.textContent = '[data-route="ai"], [data-tool="ai"], [data-office-action="ai"], [data-act="ai"], [data-action="ai"], [data-cmd="ai"], a[href="#/ai"], .brand-tagline, [data-i18n="brand.offline"] { display:none !important; }';
  document.head.appendChild(style);
}
const view = $('#view');
let cleanup = null;

function route() {
  document.title = 'Froffice';
  const hash = location.hash.replace(/^#\/?/, '');
  const [name, arg] = hash.split('/');
  if (typeof cleanup === 'function') cleanup();
  cleanup = null;
  view.innerHTML = '';
  view.scrollTop = 0;

  const active = name === 'tool' ? 'tools' : (name || 'home');
  updateDocNav(name === 'doc' ? arg : null);
  $$('.side .nav').forEach((a) => a.classList.toggle('active', a.dataset.route === active));

  if (name === 'doc') cleanup = renderDoc(view, arg || '');
  else if (name === 'tool') cleanup = renderTool(view, decodeURIComponent(arg || ''));
  else if (name === 'tools') cleanup = renderAllTools(view);
  else if (name === 'ai' && !hosted) cleanup = renderAi(view);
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

/** 侧栏「文档」入口：指向正在看或最近打开的文档 */
function updateDocNav(openId) {
  const nav = $('#doc-nav');
  const last = openId || (recentDocs.list()[0] || {}).id;
  nav.hidden = !last;
  if (last) nav.href = `#/doc/${last}`;
}
window.addEventListener('docs-changed', () => updateDocNav(location.hash.startsWith('#/doc/') ? location.hash.split('/')[2] : null));

function initTheme() {
  $('#theme-toggle').addEventListener('click', () => {
    const next = THEMES[(THEMES.indexOf(readTheme()) + 1) % THEMES.length];
    setTheme(next);
    $$('input[name="theme"]').forEach((radio) => { radio.checked = radio.value === next; });
  });
}

let online = null;

function renderServiceStatus() {
  const el = $('#service-status');
  el.textContent = online === null ? t('service.connecting') : online ? t('service.online') : t('service.offline');
  el.classList.toggle('online', Boolean(online));
}

async function checkHealth() {
  online = false;
  try {
    await ApiClient.request('/api/health');
    online = true;
  } catch (_) {}
  renderServiceStatus();
  // 断线时更快重试，在线时低频检查
  setTimeout(checkHealth, online ? 30000 : 5000);
}

export async function loadCapabilities() {
  try {
    state.capabilities = await ApiClient.request('/api/system/capabilities');
    window.dispatchEvent(new CustomEvent('capabilities', { detail: state.capabilities }));
  } catch (_) {}
}

/* 语言：侧栏下拉框临时切换；阅读器自己原地重绘，其他页面重新渲染（工具页保留已选文件） */
$('#side-tools').prepend(createLanguageSelect());
applyTranslations(document);
renderServiceStatus();
onLanguageChange(() => {
  renderServiceStatus();
  if (location.hash.startsWith('#/doc/')) return;
  state.keepInputs = true;
  try {
    route();
  } finally {
    state.keepInputs = false;
  }
});

initTheme();
checkHealth();
loadCapabilities();
window.addEventListener('hashchange', route);
route();
