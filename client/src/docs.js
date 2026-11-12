import { officeUrl } from './utils/hosting.js';
/**
 * Document helpers
 * 打开文档（本地文件或处理结果）→ 进入阅读器
 */

import { ApiClient } from './utils/api-client.js';
import { recentDocs } from './state.js';
import { toast } from './ui.js';
import { t } from './i18n/index.js';

export async function openDocument(file) {
  const fd = new FormData();
  fd.append('file', file);
  const info = await ApiClient.upload('/api/doc/open', fd);
  recentDocs.touch(info);
  location.hash = `#/doc/${info.id}`;
  return info;
}

export async function openOutput(filename) {
  const info = await ApiClient.postJson('/api/doc/open-output', { filename });
  recentDocs.touch(info);
  location.hash = `#/doc/${info.id}`;
  return info;
}

/** 绑定页面里所有 [data-open-output] 按钮 */
export function bindOpenOutput(container) {
  container.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-open-output]');
    if (!btn) return;
    btn.disabled = true;
    try {
      await openOutput(btn.dataset.openOutput);
    } catch (err) {
      toast(err.message, 'error');
      btn.disabled = false;
    }
  });
}

/** 当前文档的文件（交给各个工具接口处理） */
export async function docFile(info) {
  const query = new URLSearchParams({ v: info.rev });
  const res = await fetch(officeUrl(`/api/doc/${info.id}/file?${query}`), { cache: 'no-store' });
  if (!res.ok) throw new Error(t('err.docGone'));
  const blob = await res.blob();
  return new File([blob], info.name, { type: blob.type });
}
