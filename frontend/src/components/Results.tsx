import { ArrowLeft, ArrowRight, Check, Flag, Minus, RotateCcw, X } from 'lucide-react';
import type { ReactNode } from 'react';
import type { Session } from '../types';
import { Notice } from './Shared';
import { formatReviewDay, reviewOutcomes } from './PersonalReview';

export function Results({ session, starting, error, onRestart, onTopics, onBack,onReview,returnLabel:historyLabel,heading,examElapsed,summary,reviewActions }: { session: Session; starting: boolean; error: string; onRestart?: () => void; onTopics: () => void; onBack: () => void;onReview?:()=>void;returnLabel?:string;heading?:string;examElapsed?:number;summary?:{correct:number;answered:number;total:number};reviewActions?:ReactNode }) {
  const demo=!!session.launch?.reviewDemo;
  const returnLabel = historyLabel??(session.launch?({adaptive:demo?'До демонстрації':'До списку повторень',difficult:'Повернутися до основних 100',author:'Повернутися до додаткових 100',saved:'Повернутися до закладок',mistakes:'Повернутися до моїх помилок',search:'Повернутися до пошуку',random:'Повернутися до випадкових запитань',topic:'Обрати іншу тему'} as const)[session.launch.source]:'Повернутися до тестів');
  const answers=Object.values(session.answers);
  const correct=summary?.correct??answers.filter(a=>a.is_correct).length;
  const answered=summary?.answered??answers.length;
  const total=summary?.total??session.questions.length;
  const incorrect=answered-correct;
  const unanswered=total-answered;
  const denominator=examElapsed===undefined?answered:total;
  const percent = denominator ? Math.round(correct / denominator * 100) : null;
  const examTime=examElapsed===undefined?null:`${Math.floor(examElapsed/60)}:${String(examElapsed%60).padStart(2,'0')}`;
  return <section className="results-page" data-screen="results"><button className="back-link" onClick={onBack} disabled={starting}><ArrowLeft size={16} /> Назад</button><span className="result-flag"><Flag size={26} /></span><h1>{heading??(demo?'Демонстрацію завершено':session.review?'Повторення завершено':'Тест завершено')}</h1><p className="lead">{session.topic.code ? `Тема ${session.topic.code} · ` : ''}{session.topic.title}</p><div className="result-card"><div className="result-ring" style={{ background: `conic-gradient(var(--green) ${percent ?? 0}%, #edf2ef 0)` }}><div><strong>{percent === null ? '—' : <>{percent}<span>%</span></>}</strong><small>{percent === null ? 'немає відповідей' : 'серед виконаних'}</small></div></div><h2>{session.review?reviewOutcomes[session.review.outcome]:percent === null ? 'Ще немає виконаних запитань' : percent === 100 ? 'Усі виконані відповіді правильні!' : 'Результат тренування'}</h2><div className="result-stats"><div><span className="stat-icon success"><Check size={19} /></span><strong>{correct}</strong><span>Правильні</span></div><div><span className="stat-icon failure"><X size={19} /></span><strong>{incorrect}</strong><span>Помилки</span></div><div><span className="stat-icon neutral"><Minus size={19} /></span><strong>{unanswered}</strong><span>Без відповіді</span></div></div>
    {examTime&&<p>Витрачений час: <strong>{examTime}</strong></p>}
    {demo&&<p>Демонстраційний результат не зараховано до навчальної історії.</p>}
    {session.review&&<>{session.review.outcome!=='passed'&&<p>Повторіть правило «{session.topic.title}».</p>}
      {session.review.due_on&&<p>Наступне повторення — {formatReviewDay(session.review.due_on)}</p>}</>}
    <div className="result-actions">
      {onReview&&<button className="button secondary" onClick={onReview} disabled={starting}>Розбір запитань</button>}
      {!session.review&&!demo&&onRestart&&<button className={onReview?'button secondary':'button primary'} onClick={onRestart} disabled={starting}>
        <RotateCcw size={17} /> {starting ? 'Готуємо тест…' : 'Пройти ще раз'}
      </button>}
      <button className={onReview||session.review||demo||summary?'button primary':'button secondary'} onClick={onTopics} disabled={starting}>{returnLabel} <ArrowRight size={17} /></button>
    </div>{reviewActions}{error && <Notice>{error}</Notice>}</div></section>;
}
