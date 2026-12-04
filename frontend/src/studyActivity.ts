import { personal } from './api';

const INTERVAL = 5_000;

export function reportVideoStart(contentId: number) {
  return personal('/api/account/study-activity/video-start', {
    method: 'POST',
    keepalive: true,
    body: JSON.stringify({content_id: contentId}),
  });
}

export function studyClock(contentId: number) {
  let clockId: string | undefined;
  let sequence = 0;
  let lastSent = 0;
  let credit = 0;
  let pending = false;
  let retryAfter = 0;

  function send(elapsed: number) {
    if (!clockId || pending) return;
    const token = clockId;
    pending = true;
    lastSent = performance.now();
    void personal<{active: boolean}>('/api/account/study-activity', {
      method: 'POST',
      keepalive: true,
      body: JSON.stringify({clock_id: token, kind: 'theory', content_id: contentId, sequence: sequence++, elapsed_ms: elapsed}),
    }).then(result => {
      if (clockId === token && !result.active) reset();
    }).catch(() => {
      if (clockId === token) {
        reset();
        retryAfter = performance.now() + INTERVAL;
      }
    }).finally(() => {
      if (clockId === token) pending = false;
    });
  }

  function reset() {
    clockId = undefined;
    pending = false;
    credit = 0;
  }

  function begin() {
    if (performance.now() < retryAfter) return;
    if (clockId && performance.now() - lastSent < 10_000) return;
    clockId = crypto.randomUUID();
    sequence = 0;
    credit = 0;
    pending = false;
    send(0);
  }

  function flush() {
    if (pending || credit < 1) return;
    const elapsed = Math.min(10_000, Math.floor(credit));
    credit = 0;
    send(elapsed);
  }

  return {
    begin,
    add(elapsed: number) {
      if (!clockId || performance.now() - lastSent >= 10_000) {
        begin();
        return;
      }
      credit += elapsed;
      if (performance.now() - lastSent >= INTERVAL) flush();
    },
    flush,
  };
}

export function foreground() {
  return document.visibilityState === 'visible' && document.hasFocus();
}

export function visibleRegion(element: Element | null | undefined) {
  if (!element) return false;
  if (document.fullscreenElement?.contains(element)) return true;
  const rect = element.getBoundingClientRect();
  const width = Math.min(innerWidth, rect.right) - Math.max(0, rect.left);
  const height = Math.min(innerHeight, rect.bottom) - Math.max(0, rect.top);
  return rect.width > 0 && rect.height > 0 &&
    width >= Math.min(rect.width, innerWidth) / 2 &&
    height >= Math.min(rect.height, innerHeight) / 4;
}

