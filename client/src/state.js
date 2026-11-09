/**
 * App State
 * 跨页面共享的状态：待处理文件（首页放入 → 工具页接着用）、本机能力、处理记录（存在浏览器本地）。
 */

const workspace = globalThis.__PA_OFFICE__ ? '.' + globalThis.__PA_OFFICE__.user : '';
const HISTORY_KEY = 'office.history.v1' + workspace;
const HISTORY_LIMIT = 80;
// 服务端成果文件保留 2 小时，记录里据此提示是否还能下载
export const OUTPUT_TTL_MS = 2 * 60 * 60 * 1000;

export const state = {
  /** 首页或「继续处理」交给下一个工具的文件 */
  pendingFiles: [],
  capabilities: null,
  /** OCR 等工具交给 AI 助手的文字 */
  pendingText: '',
};

export function handOff(files) {
  state.pendingFiles = Array.from(files || []);
}

export function takePending() {
  const files = state.pendingFiles;
  state.pendingFiles = [];
  return files;
}

function readHistory() {
  try {
    return JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
  } catch (_) {
    return [];
  }
}

function writeHistory(list) {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, HISTORY_LIMIT)));
  } catch (_) {}
  window.dispatchEvent(new Event('history-changed'));
}

export const history = {
  list: readHistory,
  add(entry) {
    const list = readHistory();
    list.unshift({ id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), time: Date.now(), ...entry });
    writeHistory(list);
  },
  remove(id) {
    writeHistory(readHistory().filter((e) => e.id !== id));
  },
  clear() {
    writeHistory([]);
  },
  isExpired(entry) {
    return Date.now() - entry.time > OUTPUT_TTL_MS;
  },
};

/* ---------- 最近打开的文档（服务端会话保留 24 小时） ---------- */
const DOCS_KEY = 'office.docs.v1' + workspace;

function readDocs() {
  try {
    return JSON.parse(localStorage.getItem(DOCS_KEY) || '[]');
  } catch (_) {
    return [];
  }
}

function writeDocs(list) {
  try {
    localStorage.setItem(DOCS_KEY, JSON.stringify(list.slice(0, 20)));
  } catch (_) {}
  window.dispatchEvent(new Event('docs-changed'));
}

export const recentDocs = {
  list: readDocs,
  touch(info) {
    const list = readDocs().filter((d) => d.id !== info.id);
    list.unshift({ id: info.id, name: info.name, kind: info.kind, pages: info.page_count, time: Date.now() });
    writeDocs(list);
  },
  remove(id) {
    writeDocs(readDocs().filter((d) => d.id !== id));
  },
};
