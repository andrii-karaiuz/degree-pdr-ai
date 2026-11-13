import { Check, X } from 'lucide-react';
import { useId, useLayoutEffect, useRef } from 'react';
import type { AnswerResult, Question } from '../types';

export function QuestionCarousel({ questions, answers, index, disabled, onGo }: { questions: Question[]; answers: Record<number, AnswerResult>; index: number; disabled: boolean; onGo: (index: number) => void }) {
  const ref = useRef<HTMLDivElement>(null); const id = useId();
  useLayoutEffect(() => {
    const rail = ref.current;
    function reveal() {
      if (!rail) return;
      const button = rail.querySelector<HTMLElement>('[aria-current="step"]'); if (!button) return;
      const left = button.offsetLeft; const right = left + button.offsetWidth;
      if (left < rail.scrollLeft + 8 || right > rail.scrollLeft + rail.clientWidth - 8) {
        const target = Math.max(0, Math.min(rail.scrollWidth - rail.clientWidth, left - rail.clientWidth / 2 + button.offsetWidth / 2));
        if (rail.scrollTo) rail.scrollTo({ left: target, behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
        else rail.scrollLeft = target;
      }
      if (rail.contains(document.activeElement)) button.focus({ preventScroll: true });
    }
    reveal();
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(reveal) : null;
    if (rail) observer?.observe(rail);
    return () => observer?.disconnect();
  }, [index, questions.length]);
  return <div ref={ref} className="question-carousel" role="navigation" aria-label="Номери запитань" onKeyDown={event => {
    const next = event.key === 'ArrowRight' ? Math.min(index + 1, questions.length - 1) : event.key === 'ArrowLeft' ? Math.max(index - 1, 0) : event.key === 'Home' ? 0 : event.key === 'End' ? questions.length - 1 : null;
    if (next !== null) { event.preventDefault(); if (!disabled) onGo(next); }
  }}>{questions.map((question, position) => {
    const answer = answers[question.id]; const state = answer ? answer.is_correct ? 'correct' : 'wrong' : 'unanswered';
    const description = state === 'correct' ? 'Правильно' : state === 'wrong' ? 'Помилка' : 'Без відповіді';
    return <button key={question.id} type="button" className={`carousel-number ${state}${position === index ? ' current' : ''}`} disabled={disabled} tabIndex={position === index ? 0 : -1} aria-label={`Перейти до запитання ${position + 1}`} aria-describedby={`${id}-${position}`} aria-current={position === index ? 'step' : undefined} title={`Запитання ${position + 1} — ${description}`} onClick={() => onGo(position)}>{position + 1}{answer && <span className="carousel-status" aria-hidden="true">{answer.is_correct ? <Check size={11} /> : <X size={11} />}</span>}<span className="sr-only" id={`${id}-${position}`}>{description}</span></button>;
  })}</div>;
}
