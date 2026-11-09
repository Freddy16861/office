/**
 * Settings View
 * AI 接口（本机 Ollama / LM Studio、在线 OpenAI 兼容接口、Claude，或本机已登录的命令行工具走订阅）、Office 转换引擎、语言与外观
 */

import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, toast } from '../ui.js';
import { t, LANGUAGES, getDefaultLanguage, setDefaultLanguage, setLanguage } from '../i18n/index.js';
import { readTheme, setTheme } from '../theme.js';

const PRESETS = [
  { id: 'ollama', provider: 'openai', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b', local: true },
  { id: 'lmstudio', provider: 'openai', base_url: 'http://127.0.0.1:1234/v1', model: '', local: true },
  { id: 'deepseek', provider: 'openai', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  { id: 'qwen', provider: 'openai', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  { id: 'kimi', provider: 'openai', base_url: 'https://api.moonshot.cn/v1', model: 'moonshot-v1-32k' },
  { id: 'openai', provider: 'openai', base_url: 'https://api.openai.com/v1', model: '' },
  { id: 'anthropic', provider: 'anthropic', base_url: 'https://api.anthropic.com/v1', model: 'claude-sonnet-5-5' },
  { id: 'cli', provider: 'cli', base_url: '', model: '' },
  { id: 'custom', provider: 'openai', base_url: '', model: '' },
];

const ENGINE_NAMES = { libreoffice: 'LibreOffice', msoffice: 'Microsoft Office', wps: 'WPS Office' };

function guessPreset(conf) {
  if (conf.provider === 'cli') return 'cli';
  const hit = PRESETS.find((p) => p.base_url && conf.base_url && conf.base_url.replace(/\/$/, '') === p.base_url);
  return hit ? hit.id : 'custom';
}

export function renderSettings(view, { onCapabilities }) {
  view.innerHTML = html`
    <div class="page-head"><div><h2>${t('nav.settings')}</h2><p>${t('settings.lead')}</p></div></div>

    <div class="settings-stack">
      <section class="studio-panel">
        <div class="panel-heading">
          <div class="section-title"><span class="section-number">01</span><h3>${t('settings.lang.title')}</h3></div>
        </div>
        <div class="setting-row">
          <span class="field-label">${t('settings.lang.default')}<small>${t('settings.lang.defaultHint')}</small></span>
          <fieldset class="mode-switch compact" aria-label="${t('settings.lang.default')}">
            ${LANGUAGES.map((l) => html`<label><input type="radio" name="default-lang" value="${l.code}" ${l.code === getDefaultLanguage() ? 'checked' : ''}><span>${l.name}</span></label>`).join('')}
          </fieldset>
        </div>
      </section>

      <section class="studio-panel">
        <div class="panel-heading">
          <div class="section-title"><span class="section-number">02</span><h3>${t('settings.ai.title')}</h3></div>
          <span class="panel-caption">${t('settings.ai.caption')}</span>
        </div>
        <form id="ai-form" onsubmit="return false">
          <div class="setting-row">
            <label class="field-label" for="ai-enabled">${t('settings.ai.enable')}<small>${t('settings.ai.enableHint')}</small></label>
            <input type="checkbox" id="ai-enabled" class="switch">
          </div>
          <div class="setting-row">
            <label class="field-label" for="ai-preset">${t('settings.ai.preset')}<small id="preset-tip"></small></label>
            <select id="ai-preset">${PRESETS.map((p) => `<option value="${p.id}">${t(`preset.${p.id}`)}</option>`).join('')}</select>
          </div>
          <div class="setting-row">
            <label class="field-label" for="ai-provider">${t('settings.ai.protocol')}</label>
            <select id="ai-provider"><option value="openai">${t('settings.ai.openaiCompat')}</option><option value="anthropic">Anthropic Messages</option><option value="cli">${t('settings.ai.cliProtocol')}</option></select>
          </div>
          <div class="setting-row" id="cli-row" hidden>
            <label class="field-label" for="ai-cli">${t('settings.ai.cli')}<small id="cli-tip"></small></label>
            <select id="ai-cli"></select>
          </div>
          <div class="setting-row stacked" id="base-row">
            <label class="field-label" for="ai-base">${t('settings.ai.baseUrl')}<small id="remote-warn"></small></label>
            <input id="ai-base" type="text" placeholder="http://127.0.0.1:11434/v1" spellcheck="false">
          </div>
          <div class="setting-row stacked" id="key-row">
            <label class="field-label" for="ai-key">API Key<small id="key-hint">${t('settings.ai.keyLocal')}</small></label>
            <div class="inline-controls">
              <input id="ai-key" type="password" placeholder="${t('settings.ai.keyKeep')}" autocomplete="off">
              <button type="button" class="text-button danger" id="clear-key" hidden>${t('settings.ai.keyClear')}</button>
            </div>
          </div>
          <div class="setting-row stacked">
            <label class="field-label" for="ai-model">${t('settings.ai.model')}<small>${t('settings.ai.modelHint')}</small></label>
            <div class="inline-controls">
              <input id="ai-model" type="text" list="model-list" placeholder="${t('settings.ai.modelPlaceholder')}" spellcheck="false">
              <datalist id="model-list"></datalist>
              <button type="button" class="quiet-button small" id="fetch-models">${t('settings.ai.fetchModels')}</button>
            </div>
          </div>
          <details class="advanced">
            <summary>${t('common.moreSettings')}</summary>
            <div class="setting-row">
              <label class="field-label" for="ai-temp">${t('settings.ai.temp')}<small>${t('settings.ai.tempHint')}</small></label>
              <input id="ai-temp" type="number" min="0" max="2" step="0.1">
            </div>
            <div class="setting-row">
              <label class="field-label" for="ai-max">${t('settings.ai.maxChars')}<small>${t('settings.ai.maxCharsHint')}</small></label>
              <input id="ai-max" type="number" min="1000" step="1000">
            </div>
            <div class="setting-row">
              <label class="field-label" for="ai-timeout">${t('settings.ai.timeout')}<small>${t('settings.ai.timeoutHint')}</small></label>
              <input id="ai-timeout" type="number" min="10" step="10">
            </div>
          </details>
          <div class="form-actions">
            <span class="form-status" id="ai-test-status"></span>
            <button type="button" class="quiet-button" id="ai-test">${t('settings.ai.test')}</button>
            <button type="button" class="dock-primary" id="ai-save">${t('common.save')}</button>
          </div>
        </form>
      </section>

      <section class="studio-panel">
        <div class="panel-heading">
          <div class="section-title"><span class="section-number">03</span><h3>${t('settings.engine.title')}</h3></div>
          <button type="button" class="text-button" id="redetect">${t('settings.engine.redetect')}</button>
        </div>
        <ul class="engine-list" id="engine-list"><li class="muted">${t('settings.engine.detecting')}</li></ul>
        <div class="setting-row">
          <label class="field-label" for="engine-pref">${t('settings.engine.prefer')}<small>${t('settings.engine.preferHint')}</small></label>
          <select id="engine-pref">
            <option value="auto">${t('settings.engine.auto')}</option><option value="libreoffice">LibreOffice</option>
            <option value="msoffice">Microsoft Office</option><option value="wps">WPS Office</option>
          </select>
        </div>
        <div class="setting-row stacked">
          <label class="field-label" for="lo-path">${t('settings.engine.loPath')}<small>${t('settings.engine.loPathHint')}</small></label>
          <input id="lo-path" type="text" placeholder="C:\\Program Files\\LibreOffice\\program\\soffice.exe" spellcheck="false">
        </div>
        <div class="form-actions"><button type="button" class="dock-primary" id="engine-save">${t('common.save')}</button></div>
      </section>

      <section class="studio-panel">
        <div class="panel-heading"><div class="section-title"><span class="section-number">04</span><h3>${t('settings.look.title')}</h3></div></div>
        <div class="setting-row">
          <span class="field-label">${t('settings.look.theme')}</span>
          <fieldset class="mode-switch compact" aria-label="${t('settings.look.theme')}">
            <label><input type="radio" name="theme" value="pa"><span>${t('settings.look.pa')}</span></label>
            <label><input type="radio" name="theme" value="system"><span>${t('settings.look.system')}</span></label>
            <label><input type="radio" name="theme" value="light"><span>${t('settings.look.light')}</span></label>
            <label><input type="radio" name="theme" value="dark"><span>${t('settings.look.dark')}</span></label>
          </fieldset>
        </div>
        <div class="setting-row">
          <span class="field-label">${t('settings.look.storage')}<small>${t('settings.look.storageHint')}</small></span>
        </div>
      </section>
    </div>`;

  const f = (id) => $(`#${id}`, view);
  let hasKey = false;
  let clis = {};

  /* ---------- 语言 ---------- */
  view.querySelectorAll('input[name="default-lang"]').forEach((r) => r.addEventListener('change', () => {
    setDefaultLanguage(r.value);
    // 设为默认后当前页面也切过去，避免「设了没反应」的错觉
    setLanguage(r.value);
    toast(t('settings.lang.saved'));
  }));

  /* ---------- AI ---------- */
  function formPayload(includeKey = true) {
    const p = {
      enabled: f('ai-enabled').checked,
      provider: f('ai-provider').value,
      cli: f('ai-cli').value || 'pi',
      base_url: f('ai-base').value.trim(),
      model: f('ai-model').value.trim(),
      temperature: Number(f('ai-temp').value || 0.3),
      max_input_chars: Number(f('ai-max').value || 24000),
      timeout_seconds: Number(f('ai-timeout').value || 180),
    };
    const key = f('ai-key').value.trim();
    if (includeKey && key) p.api_key = key;
    return p;
  }

  function updateRemoteWarn() {
    const url = f('ai-base').value.trim();
    let host = '';
    try { host = new URL(url).hostname; } catch (_) {}
    const local = !host || ['127.0.0.1', 'localhost', '::1', '0.0.0.0'].includes(host) || host.startsWith('192.168.') || host.startsWith('10.');
    const warn = f('remote-warn');
    warn.textContent = local ? t('settings.ai.localUrl') : t('settings.ai.remoteUrl', { host });
    warn.className = local ? 'ok-text' : 'warn-text';
  }

  function updateProvider() {
    const isCli = f('ai-provider').value === 'cli';
    f('cli-row').hidden = !isCli;
    f('base-row').hidden = isCli;
    f('key-row').hidden = isCli;
    if (isCli) {
      const c = clis[f('ai-cli').value];
      const tip = f('cli-tip');
      tip.textContent = c ? (c.installed ? t('settings.ai.cliReady', { login: t(`cli.${f('ai-cli').value}.login`) }) : t('settings.ai.cliMissing', { name: c.label })) : '';
      tip.className = c && c.installed ? '' : 'warn-text';
      f('ai-model').placeholder = t('settings.ai.cliModel');
    }
  }

  function applyPreset(id, fill) {
    const p = PRESETS.find((x) => x.id === id);
    f('preset-tip').textContent = t(`preset.${p.id}.tip`);
    if (!fill) return;
    f('ai-provider').value = p.provider;
    if (p.base_url) f('ai-base').value = p.base_url;
    f('ai-model').value = p.model;
    f('ai-model').placeholder = p.model || t('settings.ai.modelFill');
    updateRemoteWarn();
    updateProvider();
  }

  async function loadAi() {
    const res = await ApiClient.request('/api/ai/config');
    const { config } = res;
    clis = res.clis || {};
    f('ai-cli').innerHTML = Object.entries(clis).map(([k, c]) =>
      `<option value="${k}">${escapeHtml(c.label)}${c.installed ? '' : ` (${t('settings.ai.notInstalled')})`}</option>`).join('');
    f('ai-cli').value = config.cli || 'pi';
    f('ai-enabled').checked = config.enabled;
    f('ai-provider').value = config.provider;
    f('ai-base').value = config.base_url;
    f('ai-model').value = config.model;
    f('ai-temp').value = config.temperature;
    f('ai-max').value = config.max_input_chars;
    f('ai-timeout').value = config.timeout_seconds;
    hasKey = config.has_api_key;
    f('key-hint').textContent = hasKey ? t('settings.ai.keySaved', { hint: config.api_key_hint }) : t('settings.ai.keyLocal');
    f('clear-key').hidden = !hasKey;
    const preset = guessPreset(config);
    f('ai-preset').value = preset;
    applyPreset(preset, false);
    updateRemoteWarn();
    updateProvider();
  }

  f('ai-preset').addEventListener('change', (e) => applyPreset(e.target.value, true));
  f('ai-base').addEventListener('input', updateRemoteWarn);
  f('ai-provider').addEventListener('change', updateProvider);
  f('ai-cli').addEventListener('change', () => { f('model-list').innerHTML = ''; updateProvider(); });

  f('clear-key').addEventListener('click', async () => {
    await ApiClient.request('/api/ai/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ api_key: '' }) });
    toast(t('settings.ai.keyCleared'));
    loadAi();
  });

  f('fetch-models').addEventListener('click', async (e) => {
    e.target.disabled = true;
    try {
      const { models } = await ApiClient.postJson('/api/ai/models', formPayload());
      f('model-list').innerHTML = models.map((m) => `<option value="${escapeHtml(m)}">`).join('');
      toast(models.length ? t('settings.ai.modelsFound', { n: models.length }) : t('settings.ai.noModels'), models.length ? 'info' : 'warn');
      if (models.length && !f('ai-model').value) f('ai-model').value = models[0];
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      e.target.disabled = false;
    }
  });

  f('ai-test').addEventListener('click', async (e) => {
    const status = f('ai-test-status');
    e.target.disabled = true;
    status.className = 'form-status';
    status.textContent = t('settings.ai.connecting');
    try {
      const { reply } = await ApiClient.postJson('/api/ai/test', formPayload());
      status.className = 'form-status ok-text';
      status.textContent = t('settings.ai.connected', { reply: reply.slice(0, 40) });
    } catch (err) {
      status.className = 'form-status warn-text';
      status.textContent = err.message;
    } finally {
      e.target.disabled = false;
    }
  });

  f('ai-save').addEventListener('click', async (e) => {
    const p = formPayload();
    if (p.enabled && p.provider !== 'cli' && (!p.base_url || !p.model)) {
      toast(t('settings.ai.needUrlModel'), 'warn');
      return;
    }
    e.target.disabled = true;
    try {
      await ApiClient.request('/api/ai/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) });
      f('ai-key').value = '';
      toast(p.enabled ? t('settings.ai.savedOn') : t('settings.ai.savedOff'));
      await loadAi();
      onCapabilities();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      e.target.disabled = false;
    }
  });

  /* ---------- 转换引擎 ---------- */
  async function loadEngines() {
    const caps = await ApiClient.request('/api/system/capabilities');
    const conv = caps.converter;
    f('engine-list').innerHTML = ['libreoffice', 'msoffice', 'wps'].map((k) => html`
      <li><span class="service-status ${conv[k].available ? 'online' : ''}">${ENGINE_NAMES[k]}</span>
        <small>${conv[k].available ? (conv[k].path ? escapeHtml(conv[k].path) : t('settings.engine.found')) : t('settings.engine.missing')}</small></li>`).join('');
    f('engine-pref').value = conv.preferred;
  }
  f('redetect').addEventListener('click', () => { loadEngines(); onCapabilities(); });
  f('engine-save').addEventListener('click', async () => {
    try {
      const body = { engine: f('engine-pref').value };
      if (f('lo-path').value.trim()) body.libreoffice_path = f('lo-path').value.trim();
      await ApiClient.request('/api/system/converter', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      toast(t('settings.engine.saved'));
      loadEngines();
      onCapabilities();
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  /* ---------- 主题 ---------- */
  const saved = readTheme();
  view.querySelector(`input[name="theme"][value="${saved}"]`).checked = true;
  view.querySelectorAll('input[name="theme"]').forEach((r) => r.addEventListener('change', () => {
    setTheme(r.value);
  }));

  if (globalThis.__PA_OFFICE__) {
    document.querySelector('#ai-form')?.closest('section')?.setAttribute('hidden', '');
    document.querySelector('#ai-form')?.parentElement?.setAttribute('hidden', '');
  } else {
    loadAi().catch((err) => toast(t('settings.ai.loadFailed', { msg: err.message }), 'error'));
  }
  loadEngines().catch(() => { f('engine-list').innerHTML = `<li class="muted">${t('settings.engine.failed')}</li>`; });
  return null;
}
