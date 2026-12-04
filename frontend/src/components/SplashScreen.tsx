import { useEffect, useState } from 'react';

export const SPLASH_SEEN_KEY = 'pdr:splash:seen';
function alreadySeen() { try { return sessionStorage.getItem(SPLASH_SEEN_KEY) === '1'; } catch { return false; } }

/** Mount the application immediately; the overlay never awaits API calls. */
export function useSplashScreen() {
  const [visible, setVisible] = useState(() => !alreadySeen());
  useEffect(() => {
    if (!visible) return;
    try { sessionStorage.setItem(SPLASH_SEEN_KEY, '1'); } catch { /* Storage may be unavailable. */ }
    const media = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const dismiss = () => setVisible(false);
    const timeout = window.setTimeout(dismiss, media?.matches ? 350 : 2700);
    const change = () => { if (media?.matches) dismiss(); };
    media?.addEventListener('change', change);
    return () => { window.clearTimeout(timeout); media?.removeEventListener('change', change); };
  }, [visible]);
  return visible;
}

export function SplashScreen() {
  return <div className="splash-screen" role="status" aria-label="Тести від Корпорації Автошкіл. by karaiuz"><div className="splash-brand"><img className="splash-logo" src="/brand/steering-wheel.svg" alt="Логотип Корпорації Автошкіл" width="108" height="108" /><div className="splash-copy"><div className="splash-title"><span>Тести від</span><strong>Корпорації</strong><strong>Автошкіл</strong></div><span className="splash-credit">by karaiuz</span></div></div></div>;
}
