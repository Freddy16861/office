/**
 * 界面语言（英文 / 简体中文）
 * - 启动时用「默认语言」（设置页里选，存在 localStorage），从没设置过时为英文；
 * - 侧栏下拉框临时切换，只在当前标签页有效（sessionStorage），刷新后保持，下次打开回到默认语言；
 * - 静态文字用 data-i18n / data-i18n-title / data-i18n-aria（可带 data-i18n-vars JSON），切换时原地替换；
 * - 动态文字用 onLanguageChange() 重新渲染，不刷新页面、不丢正在处理的文档。
 * 控制台日志不翻译。
 */

import en from './locales/en.js';
import zhCN from './locales/zh-CN.js';

export const LANGUAGES = [
  { code: 'en', name: 'English', messages: en },
  { code: 'zh-CN', name: '简体中文', messages: zhCN },
];

const FALLBACK = 'en';
const DEFAULT_KEY = 'froffice.lang.default';
const SESSION_KEY = 'froffice.lang';
const byCode = new Map(LANGUAGES.map((l) => [l.code, l]));
const listeners = new Set();

function read(storage, key) {
  try {
    const v = storage.getItem(key);
    return byCode.has(v) ? v : null;
  } catch (_) {
    return null;
  }
}

export function getDefaultLanguage() {
  return read(localStorage, DEFAULT_KEY) || FALLBACK;
}

export function setDefaultLanguage(code) {
  if (!byCode.has(code)) return;
  try { localStorage.setItem(DEFAULT_KEY, code); } catch (_) {}
}

let current = read(sessionStorage, SESSION_KEY) || getDefaultLanguage();
applyDocumentLanguage();

function applyDocumentLanguage() {
  document.documentElement.lang = current;
}

export function getLanguage() {
  return current;
}

export function setLanguage(code) {
  if (code === current || !byCode.has(code)) return;
  current = code;
  try { sessionStorage.setItem(SESSION_KEY, code); } catch (_) {}
  applyDocumentLanguage();
  applyTranslations(document);
  for (const fn of listeners) fn(code);
}

export function onLanguageChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function t(key, vars = {}) {
  if (globalThis.__PA_OFFICE__ && key === 'home.lead') {
    return current === 'zh-CN'
      ? '转换文档，整理 PDF 页面，在阅读器中直接编辑并下载成果。'
      : 'Convert documents, organize PDF pages, edit in the reader and download your files.';
  }
  const msg = byCode.get(current).messages[key] ?? en[key];
  if (msg === undefined) {
    console.warn(`[i18n] missing key: ${key}`);
    return key;
  }
  if (typeof msg === 'function') return msg(vars);
  return msg.replace(/\{(\w+)\}/g, (m, name) => (name in vars ? String(vars[name]) : m));
}

/** 有翻译就用翻译，否则用原文（例如服务器返回的、没有对应键的说明） */
export function tOr(key, fallback, vars) {
  return key in en ? t(key, vars) : fallback;
}

/** 动态文字可以是字符串或 thunk，thunk 在切换语言时重新求值 */
export function text(value) {
  return typeof value === 'function' ? value() : (value ?? '');
}

export function applyTranslations(root) {
  for (const node of root.querySelectorAll('[data-i18n], [data-i18n-title], [data-i18n-aria]')) {
    const vars = node.dataset.i18nVars ? JSON.parse(node.dataset.i18nVars) : undefined;
    if (node.dataset.i18n) node.textContent = t(node.dataset.i18n, vars);
    if (node.dataset.i18nTitle) node.title = t(node.dataset.i18nTitle, vars);
    if (node.dataset.i18nAria) node.setAttribute('aria-label', t(node.dataset.i18nAria, vars));
  }
}

export function createLanguageSelect() {
  const select = document.createElement('select');
  select.className = 'lang-select';
  select.dataset.i18nAria = 'lang.label';
  select.dataset.i18nTitle = 'lang.switchHint';
  for (const l of LANGUAGES) select.append(new Option(l.name, l.code));
  select.value = current;
  select.addEventListener('change', () => setLanguage(select.value));
  onLanguageChange((code) => { select.value = code; });
  return select;
}
