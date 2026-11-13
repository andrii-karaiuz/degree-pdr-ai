import { useEffect, useRef } from 'react';

const KEY = '__degreeQuizGuard';

/** One temporary same-document entry; Back asks without abandoning the run. */
export function useQuizBackGuard(runId: string, onBack: () => void) {
  const request = useRef(onBack); request.current = onBack;
  const release = useRef<() => Promise<void>>(() => Promise.resolve());
  useEffect(() => {
    let active = true; let installed = false; let releasing: Promise<void> | null = null;
    const marker = `${runId}:${crypto.randomUUID()}`;
    const base = { ...(history.state || {}) }; delete base[KEY];
    function pop(event: PopStateEvent) {
      if (!active || event.state?.[KEY] === marker) return;
      // Replace the discarded forward entry instead of growing the stack.
      history.pushState({ ...base, [KEY]: marker }, '', location.href);
      request.current();
    }
    // Deferral avoids a second entry during React StrictMode's effect rehearsal.
    const timer = window.setTimeout(() => {
      if (!active) return;
      history.pushState({ ...base, [KEY]: marker }, '', location.href);
      window.addEventListener('popstate', pop); installed = true;
    }, 0);
    function remove() {
      if (releasing) return releasing;
      active = false; window.clearTimeout(timer); window.removeEventListener('popstate', pop);
      if (!installed || history.state?.[KEY] !== marker) return Promise.resolve();
      releasing = new Promise<void>(resolve => {
        const done = () => { window.clearTimeout(fallback); window.removeEventListener('popstate', done); resolve(); };
        const fallback = window.setTimeout(done, 500);
        window.addEventListener('popstate', done, { once: true });
        history.back();
      });
      return releasing;
    }
    release.current = remove;
    return () => { void remove(); };
  }, [runId]);
  return () => release.current();
}
