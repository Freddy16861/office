/** Optional PA hosting profile; standalone Office keeps its original URLs. */
export const hosting = globalThis.__PA_OFFICE__ || null;
export function officeUrl(url) {
  return hosting && typeof url === 'string' && url.startsWith('/api/') && !url.startsWith(hosting.base + '/')
    ? hosting.base + url : url;
}
export function officeOptions(options = {}) {
  if (!hosting) return options;
  const headers = new Headers(options.headers || {});
  if (hosting.csrf && !['GET', 'HEAD'].includes((options.method || 'GET').toUpperCase())) {
    headers.set('X-CSRF-Token', hosting.csrf);
  }
  return { ...options, headers, credentials: 'same-origin' };
}
export function officeResponse(value) {
  if (Array.isArray(value)) return value.map(officeResponse);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([key, item]) =>
      [key, key.endsWith('_url') ? officeUrl(item) : officeResponse(item)]));
  }
  return value;
}
