import { Check, X } from 'lucide-react';
import { useId, useLayoutEffect, useRef } from 'react';
import type { AnswerResult, Question } from '../types';

export function QuestionCarousel({ questions, answers, index, disabled, onGo }: { questions: Question[]; answers: Record<number, AnswerResult>; index: number; disabled: boolean; onGo: (index: number) => void }) {
  const ref = useRef<HTMLDivElement>(null); const id = useId();
  useLayoutEffect(() => {
    const rail = ref.current;
    if (!rail) return;
    const button = rail.querySelector<HTMLElement>('[aria-current="step"]'); if (!button) return;
    // Offsets are relative to the positioned rail, so an in-flight animation
    // or a manual scroll cannot change the destination. Clamping keeps the
    // opening numbers at the start and never adds space at either end.
    const target = Math.max(0, Math.min(rail.scrollWidth - rail.clientWidth, button.offsetLeft + button.offsetWidth / 2 - rail.clientWidth / 2));
    if (Math.abs(rail.scrollLeft - target) > 1) {
      if (rail.scrollTo) rail.scrollTo({ left: target, behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      else rail.scrollLeft = target;
    }
    if (rail.contains(document.activeElement)) button.focus({ preventScroll: true });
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
