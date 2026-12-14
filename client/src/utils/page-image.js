// Each load owns its retries; an older request cannot overwrite a newer page/zoom.
const loads = new WeakMap();
export function loadPageImage(img, source, { onLoad = () => {}, onError = () => {}, retryDelay = 600 } = {}) {
  const previous = loads.get(img);
  if (previous) clearTimeout(previous.timer);
  const state = { attempts: 0, timer: null };
  loads.set(img, state);
  const current = () => loads.get(img) === state && img.isConnected;
  const request = () => {
    if (!current()) return;
    img.src = state.attempts ? `${source}${source.includes('?') ? '&' : '?'}retry=${state.attempts}` : source;
  };
  img.onload = () => {
    if (!current()) return;
    clearTimeout(state.timer);
    img.style.visibility = '';
    onLoad();
  };
  img.onerror = () => {
    if (!current()) return;
    img.style.visibility = 'hidden';
    if (state.attempts < 2) {
      state.attempts += 1;
      state.timer = setTimeout(request, retryDelay * state.attempts);
    } else onError();
  };
  request();
}
