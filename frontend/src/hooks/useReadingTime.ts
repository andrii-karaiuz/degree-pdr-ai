import { useEffect } from 'react';
import type { RefObject } from 'react';
import { foreground, studyClock, visibleRegion } from '../studyActivity';

const READING_IDLE_MS = 4 * 60_000;

export function useReadingTime(reader: RefObject<HTMLElement | null>, sectionId: number | undefined) {
  useEffect(() => {
    const region = reader.current;
    if (!region || sectionId === undefined) return;
    const clock = studyClock(sectionId);
    let lastIntent: number | undefined;
    let previous: number | undefined;
    const visibleText = () => foreground() && visibleRegion(region.querySelector('.theory-blocks'));

    function interact(event: Event) {
      if (!event.isTrusted || !foreground()) return;
      lastIntent = performance.now();
      if (visibleText() && previous === undefined) {
        previous = lastIntent;
        clock.begin();
      }
    }
    function tick() {
      const now = performance.now();
      if (lastIntent === undefined || now - lastIntent > READING_IDLE_MS || !visibleText()) {
        previous = undefined;
        return;
      }
      if (previous === undefined) clock.begin();
      else if (now - previous <= 2_000) clock.add(now - previous);
      previous = now;
    }
    function suspend() {
      if (previous !== undefined) clock.flush();
      previous = undefined;
      lastIntent = undefined;
    }

    for (const event of ['pointerdown', 'keydown', 'wheel']) region.addEventListener(event, interact, {passive: true});
    document.addEventListener('visibilitychange', suspend);
    window.addEventListener('blur', suspend);
    window.addEventListener('pagehide', suspend);
    const timer = window.setInterval(tick, 1_000);
    return () => {
      suspend();
      window.clearInterval(timer);
      for (const event of ['pointerdown', 'keydown', 'wheel']) region.removeEventListener(event, interact);
      document.removeEventListener('visibilitychange', suspend);
      window.removeEventListener('blur', suspend);
      window.removeEventListener('pagehide', suspend);
    };
  }, [reader, sectionId]);
}
