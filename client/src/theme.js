export const DEFAULT_THEME = 'pa';
export const THEMES = ['pa', 'light', 'dark', 'system'];

export function readTheme() {
  try {
    const saved = localStorage.getItem('theme');
    return THEMES.includes(saved) ? saved : DEFAULT_THEME;
  } catch (_) {
    return DEFAULT_THEME;
  }
}

export function setTheme(theme) {
  const selected = THEMES.includes(theme) ? theme : DEFAULT_THEME;
  if (selected === 'system') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', selected);
  try { localStorage.setItem('theme', selected); } catch (_) {}
  return selected;
}
