/**
 * Unified API Client
 * 统一后端请求与异常交互客户端
 */

import { t } from '../i18n/index.js';
import { officeUrl, officeOptions, officeResponse } from './hosting.js';

export class ApiClient {
  static async request(url, options = {}) {
    try {
      const response = await fetch(officeUrl(url), officeOptions(options));
      if (!response.ok) {
        let errMessage = t('err.request', { status: response.status });
        try {
          const errData = await response.json();
          if (errData && errData.detail) {
            errMessage = typeof errData.detail === 'string' ? errData.detail : JSON.stringify(errData.detail);
          }
        } catch (_) {}
        throw new Error(errMessage);
      }
      return officeResponse(await response.json());
    } catch (err) {
      console.error(`[API Error] ${url}:`, err);
      throw err;
    }
  }

  static async upload(url, formData) {
    return this.request(url, {
      method: 'POST',
      body: formData
    });
  }

  static async postJson(url, data) {
    return this.request(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
  }

  static triggerDownload(url, filename) {
    const a = document.createElement('a');
    a.href = officeUrl(url);
    if (filename) a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }
}
