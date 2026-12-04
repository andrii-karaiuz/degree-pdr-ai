import { Check, X } from 'lucide-react';
import { useId, useLayoutEffect, useRef } from 'react';
import type { AnswerResult, Question } from '../types';

export function QuestionCarousel({ questions, answers, index, disabled, onGo, neutral=false, sequential=false }: { questions: Question[]; answers: Record<number, Pick<AnswerResult,'is_correct'>|{selected_ordinal:number}>; index: number; disabled: boolean; onGo: (index: number) => void; neutral?:boolean; sequential?:boolean }) {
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
    if (next !== null) { event.preventDefault(); if (!sequential&&!disabled&&!event.repeat) onGo(next); }
  }}>{questions.map((question, position) => {
    const answer=answers[question.id];
    const state=answer?(neutral||!('is_correct' in answer)?'recorded':answer.is_correct?'correct':'wrong'):'unanswered';
    const description=state==='recorded'?'Відповідь збережено':state==='correct'?'Правильно':state==='wrong'?'Помилка':'Без відповіді';
    const content=<>{position+1}{(state==='correct'||state==='wrong')&&<span className="carousel-status" aria-hidden="true">{state==='correct'?<Check size={11}/>:<X size={11}/>}</span>}</>;
    const current=position===index?'step':undefined;
    const className=`carousel-number ${state}${current?' current':''}`;
    if(sequential)return <span key={question.id} className={className} aria-current={current}
      aria-label={`Запитання ${position+1} — ${description}`}>{content}</span>;
    return <button key={question.id} type="button" className={className} disabled={disabled} tabIndex={position===index?0:-1}
      aria-label={`Перейти до запитання ${position+1}`} aria-describedby={`${id}-${position}`} aria-current={current}
      title={`Запитання ${position+1} — ${description}`} onClick={()=>onGo(position)}>{content}<span className="sr-only" id={`${id}-${position}`}>{description}</span></button>;
  })}</div>;
}
