import { useEffect, useState } from 'react';

const SAVED = 'openbook-theme';
const NIGHT = '(prefers-color-scheme: dark)';

function isDark(): boolean {
  const chosen = document.documentElement.dataset.theme;
  return chosen ? chosen === 'dark' : Boolean(window.matchMedia?.(NIGHT).matches);
}

export function useTheme(): [boolean, () => void] {
  const [dark, setDark] = useState(isDark);

  useEffect(() => {
    const device = window.matchMedia?.(NIGHT);
    const follow = () => setDark(isDark());
    device?.addEventListener('change', follow);
    return () => device?.removeEventListener('change', follow);
  }, []);

  function toggle() {
    const next = dark ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem(SAVED, next);
    } catch {
    }
    setDark(!dark);
  }

  return [dark, toggle];
}
