/**
 * Settings View
 * AI 接口（本机 Ollama / LM Studio 或在线 OpenAI 兼容接口、Claude）、Office 转换引擎、外观
 */

import { ApiClient } from '../utils/api-client.js';
import { escapeHtml } from '../utils/file-helper.js';
import { $, html, toast } from '../ui.js';

const PRESETS = [
  { id: 'ollama', name: 'Ollama（本机）', provider: 'openai', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b', local: true,
    tip: '安装 Ollama 后执行 ollama pull qwen2.5:7b，无需密钥，文档不出本机。' },
  { id: 'lmstudio', name: 'LM Studio（本机）', provider: 'openai', base_url: 'http://127.0.0.1:1234/v1', model: '', local: true,
    tip: '在 LM Studio 里加载模型并开启 Local Server，无需密钥。' },
  { id: 'deepseek', name: 'DeepSeek', provider: 'openai', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat',
    tip: '在 DeepSeek 开放平台创建 API Key。' },
  { id: 'qwen', name: '通义千问（阿里云百炼）', provider: 'openai', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus',
    tip: '在阿里云百炼控制台创建 API Key。' },
  { id: 'kimi', name: 'Kimi（月之暗面）', provider: 'openai', base_url: 'https://api.moonshot.cn/v1', model: 'moonshot-v1-32k',
    tip: '在 Moonshot 开放平台创建 API Key。' },
  { id: 'openai', name: 'OpenAI', provider: 'openai', base_url: 'https://api.openai.com/v1', model: '',
    tip: '填写 OpenAI API Key 与模型名称。' },
  { id: 'anthropic', name: 'Claude（Anthropic）', provider: 'anthropic', base_url: 'https://api.anthropic.com/v1', model: 'claude-sonnet-5-5',
    tip: '在 Anthropic Console 创建 API Key。' },
  { id: 'custom', name: '其他 OpenAI 兼容接口', provider: 'openai', base_url: '', model: '',
    tip: 'vLLM、Xinference、One API 等，地址一般以 /v1 结尾。' },
];

const ENGINE_NAMES = { libreoffice: 'LibreOffice', msoffice: 'Microsoft Office', wps: 'WPS Office' };

function guessPreset(conf) {
  const hit = PRESETS.find((p) => p.base_url && conf.base_url && conf.base_url.replace(/\/$/, '') === p.base_url);
  return hit ? hit.id : 'custom';
}

export function renderSettings(view, { onCapabilities }) {
  view.innerHTML = html`
    <div class="page-head"><div><h2>设置</h2><p>所有设置只保存在这台电脑上（server/data/settings.json）。</p></div></div>

    <div class="settings-stack">
      <section class="studio-panel">
        <div class="panel-heading">
          <div class="section-title"><span class="section-number">01</span><h3>AI 接口</h3></div>
          <span class="panel-caption">支持 OpenAI 兼容协议与 Claude</span>
        </div>
        <form id="ai-form" onsubmit="return false">
          <div class="setting-row">
            <label class="field-label" for="ai-enabled">启用 AI 助手<small>关闭后 AI 功能不可用，其他工具不受影响</small></label>
            <input type="checkbox" id="ai-enabled" class="switch">
          </div>
          <div class="setting-row">
            <label class="field-label" for="ai-preset">服务来源<small id="preset-tip"></small></label>
            <select id="ai-preset">${PRESETS.map((p) => `<option value="${p.id}">${p.name}</option>`).join('')}</select>
          </div>
          <div class="setting-row">
            <label class="field-label" for="ai-provider">接口协议</label>
            <select id="ai-provider"><option value="openai">OpenAI 兼容</option><option value="anthropic">Anthropic Messages</option></select>
          </div>
          <div class="setting-row stacked">
            <label class="field-label" for="ai-base">接口地址<small id="remote-warn"></small></label>
            <input id="ai-base" type="text" placeholder="http://127.0.0.1:11434/v1" spellcheck="false">
          </div>
          <div class="setting-row stacked">
            <label class="field-label" for="ai-key">API Key<small id="key-hint">本机模型一般不需要</small></label>
            <div class="inline-controls">
              <input id="ai-key" type="password" placeholder="留空表示保持不变" autocomplete="off">
              <button type="button" class="text-button danger" id="clear-key" hidden>清除</button>
            </div>
          </div>
          <div class="setting-row stacked">
            <label class="field-label" for="ai-model">模型名称<small>可点「获取模型列表」从接口读取</small></label>
            <div class="inline-controls">
              <input id="ai-model" type="text" list="model-list" placeholder="例如 qwen2.5:7b" spellcheck="false">
              <datalist id="model-list"></datalist>
              <button type="button" class="quiet-button small" id="fetch-models">获取模型列表</button>
            </div>
          </div>
          <details class="advanced">
            <summary>更多设置</summary>
            <div class="setting-row">
              <label class="field-label" for="ai-temp">创造性（temperature）<small>0 更严谨，1 更发散；办公场景建议 0.2–0.4</small></label>
              <input id="ai-temp" type="number" min="0" max="2" step="0.1">
            </div>
            <div class="setting-row">
              <label class="field-label" for="ai-max">单次最多读取字数<small>超出部分会被截掉；小模型建议 8000–24000</small></label>
              <input id="ai-max" type="number" min="1000" step="1000">
            </div>
            <div class="setting-row">
              <label class="field-label" for="ai-timeout">超时时间（秒）<small>本机大模型较慢时可以调大</small></label>
              <input id="ai-timeout" type="number" min="10" step="10">
            </div>
          </details>
          <div class="form-actions">
            <span class="form-status" id="ai-test-status"></span>
            <button type="button" class="quiet-button" id="ai-test">测试连接</button>
            <button type="button" class="dock-primary" id="ai-save">保存</button>
          </div>
        </form>
      </section>

      <section class="studio-panel">
        <div class="panel-heading">
          <div class="section-title"><span class="section-number">02</span><h3>Office 转 PDF 引擎</h3></div>
          <button type="button" class="text-button" id="redetect">重新检测</button>
        </div>
        <ul class="engine-list" id="engine-list"><li class="muted">正在检测…</li></ul>
        <div class="setting-row">
          <label class="field-label" for="engine-pref">优先使用<small>自动：按 LibreOffice → Microsoft Office → WPS 顺序尝试</small></label>
          <select id="engine-pref">
            <option value="auto">自动</option><option value="libreoffice">LibreOffice</option>
            <option value="msoffice">Microsoft Office</option><option value="wps">WPS Office</option>
          </select>
        </div>
        <div class="setting-row stacked">
          <label class="field-label" for="lo-path">LibreOffice 路径<small>装在非默认位置时填写 soffice.exe 的完整路径</small></label>
          <input id="lo-path" type="text" placeholder="C:\\Program Files\\LibreOffice\\program\\soffice.exe" spellcheck="false">
        </div>
        <div class="form-actions"><button type="button" class="dock-primary" id="engine-save">保存</button></div>
      </section>

      <section class="studio-panel">
        <div class="panel-heading"><div class="section-title"><span class="section-number">03</span><h3>外观与数据</h3></div></div>
        <div class="setting-row">
          <label class="field-label">主题</label>
          <fieldset class="mode-switch compact" aria-label="主题">
            <label><input type="radio" name="theme" value="system"><span>跟随系统</span></label>
            <label><input type="radio" name="theme" value="light"><span>浅色</span></label>
            <label><input type="radio" name="theme" value="dark"><span>深色</span></label>
          </fieldset>
        </div>
        <div class="setting-row">
          <span class="field-label">文件存放<small>上传与成果文件放在 server/storage/temp，2 小时后自动删除；处理全程不联网（使用远程 AI 接口时除外）</small></span>
        </div>
      </section>
    </div>`;

  const f = (id) => $(`#${id}`, view);
  let hasKey = false;

  /* ---------- AI ---------- */
  function formPayload(includeKey = true) {
    const p = {
      enabled: f('ai-enabled').checked,
      provider: f('ai-provider').value,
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
    warn.textContent = local ? '本机地址：文档不会离开这台电脑' : `远程地址：使用 AI 时文档文字会发送到 ${host}`;
    warn.className = local ? 'ok-text' : 'warn-text';
  }

  function applyPreset(id, fill) {
    const p = PRESETS.find((x) => x.id === id);
    f('preset-tip').textContent = p.tip;
    if (!fill) return;
    f('ai-provider').value = p.provider;
    if (p.base_url) f('ai-base').value = p.base_url;
    f('ai-model').value = p.model;
    f('ai-model').placeholder = p.model || '填写模型名称';
    updateRemoteWarn();
  }

  async function loadAi() {
    const { config } = await ApiClient.request('/api/ai/config');
    f('ai-enabled').checked = config.enabled;
    f('ai-provider').value = config.provider;
    f('ai-base').value = config.base_url;
    f('ai-model').value = config.model;
    f('ai-temp').value = config.temperature;
    f('ai-max').value = config.max_input_chars;
    f('ai-timeout').value = config.timeout_seconds;
    hasKey = config.has_api_key;
    f('key-hint').textContent = hasKey ? `已保存密钥 ${config.api_key_hint}，留空表示保持不变` : '本机模型一般不需要';
    f('clear-key').hidden = !hasKey;
    const preset = guessPreset(config);
    f('ai-preset').value = preset;
    applyPreset(preset, false);
    updateRemoteWarn();
  }

  f('ai-preset').addEventListener('change', (e) => applyPreset(e.target.value, true));
  f('ai-base').addEventListener('input', updateRemoteWarn);

  f('clear-key').addEventListener('click', async () => {
    await ApiClient.request('/api/ai/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ api_key: '' }) });
    toast('已清除 API Key');
    loadAi();
  });

  f('fetch-models').addEventListener('click', async (e) => {
    e.target.disabled = true;
    try {
      const { models } = await ApiClient.postJson('/api/ai/models', formPayload());
      f('model-list').innerHTML = models.map((m) => `<option value="${escapeHtml(m)}">`).join('');
      toast(models.length ? `读取到 ${models.length} 个模型，点模型输入框即可选择` : '接口没有返回模型', models.length ? 'info' : 'warn');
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
    status.textContent = '正在连接…';
    try {
      const { reply } = await ApiClient.postJson('/api/ai/test', formPayload());
      status.className = 'form-status ok-text';
      status.textContent = `连接成功，模型回复：${reply.slice(0, 40)}`;
    } catch (err) {
      status.className = 'form-status warn-text';
      status.textContent = err.message;
    } finally {
      e.target.disabled = false;
    }
  });

  f('ai-save').addEventListener('click', async (e) => {
    const p = formPayload();
    if (p.enabled && (!p.base_url || !p.model)) {
      toast('启用前请填写接口地址和模型名称', 'warn');
      return;
    }
    e.target.disabled = true;
    try {
      await ApiClient.request('/api/ai/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) });
      f('ai-key').value = '';
      toast(p.enabled ? 'AI 接口已保存并启用' : 'AI 接口已保存（未启用）');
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
        <small>${conv[k].available ? (conv[k].path ? escapeHtml(conv[k].path) : '已检测到，可用') : '未检测到'}</small></li>`).join('');
    f('engine-pref').value = conv.preferred;
  }
  f('redetect').addEventListener('click', () => { loadEngines(); onCapabilities(); });
  f('engine-save').addEventListener('click', async () => {
    try {
      const body = { engine: f('engine-pref').value };
      if (f('lo-path').value.trim()) body.libreoffice_path = f('lo-path').value.trim();
      await ApiClient.request('/api/system/converter', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      toast('转换引擎设置已保存');
      loadEngines();
      onCapabilities();
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  /* ---------- 主题 ---------- */
  let saved = 'system';
  try { saved = localStorage.getItem('theme') || 'system'; } catch (_) {}
  view.querySelector(`input[name="theme"][value="${saved}"]`).checked = true;
  view.querySelectorAll('input[name="theme"]').forEach((r) => r.addEventListener('change', () => {
    const root = document.documentElement;
    try {
      if (r.value === 'system') { root.removeAttribute('data-theme'); localStorage.removeItem('theme'); }
      else { root.setAttribute('data-theme', r.value); localStorage.setItem('theme', r.value); }
    } catch (_) {}
  }));

  loadAi().catch((err) => toast(`读取 AI 设置失败：${err.message}`, 'error'));
  loadEngines().catch(() => { f('engine-list').innerHTML = '<li class="muted">检测失败，请确认本地服务在线</li>'; });
  return null;
}
