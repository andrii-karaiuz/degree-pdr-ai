import { ArrowLeft, ArrowRight, Bookmark, BookOpen } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Session } from '../types';
import { Notice } from './Shared';
import { QuestionCard } from './QuestionCard';
import { QuestionCarousel } from './QuestionCarousel';
import { ExitTestDialog } from './ExitTestDialog';
import { useQuizBackGuard } from '../hooks/useQuizBackGuard';

export function Quiz({ session, pending, error, onAnswer, onGo, onFinish, onResults, onLeave, onBookmark, bookmarkPending }: { session: Session; pending: number | null; error: string; onAnswer: (ordinal: number) => void; onGo: (index: number) => void; onFinish: () => Promise<boolean>; onResults: () => void; onLeave: () => void; onBookmark: () => void; bookmarkPending: boolean }) {
  const [exitOpen, setExitOpen] = useState(false);
  const [action, setAction] = useState<'exit' | 'results' | null>(null);
  const [explanationOpen, setExplanationOpen] = useState(false);
  const actionLock = useRef(false);
  const releaseHistory = useQuizBackGuard(session.runId, () => { setExplanationOpen(false); setExitOpen(true); });
  const { questions, index, answers } = session; const question = questions[index]; const answered = Object.values(answers);
  const correct = answered.filter(a => a.is_correct).length; const total = questions.length; const unanswered = total - answered.length;
  const blocked = pending !== null || bookmarkPending || action !== null;
  useEffect(() => {
    setExplanationOpen(false);
    if (!document.activeElement?.closest('.question-carousel')) document.getElementById('question-title')?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, [index]);
  async function complete(next: 'exit' | 'results') {
    if (actionLock.current || pending !== null || bookmarkPending) return;
    actionLock.current = true; setAction(next);
    try {
      if (!await onFinish()) return;
      await releaseHistory();
      if (next === 'exit') onLeave(); else onResults();
    } finally { actionLock.current = false; setAction(null); }
  }
  return <section className="quiz-screen" data-screen="quiz">
    <div className="quiz-topbar"><button className="back-link" onClick={() => setExitOpen(true)}><ArrowLeft size={18} /> Назад</button><strong className="quiz-counter" aria-label="Поточне запитання">{index + 1} / {total}</strong><button className={`bookmark-button${question.bookmarked ? ' saved' : ''}`} aria-label={question.bookmarked ? 'Прибрати зі збережених' : 'Зберегти запитання'} aria-pressed={!!question.bookmarked} disabled={bookmarkPending || action !== null} onClick={onBookmark}><Bookmark size={21} fill={question.bookmarked ? 'currentColor' : 'none'} /></button></div>
    <QuestionCarousel questions={questions} answers={answers} index={index} disabled={blocked} onGo={onGo} />
    <div className="quiz-heading"><div><div className="eyebrow">{session.topic.code ? `ПРАКТИКА ЗА ТЕМОЮ ${session.topic.code}` : 'ВАШІ ЗАПИТАННЯ'}</div><h1>{session.topic.title}</h1></div></div>
    <div className="progress-card"><div><strong>Виконано {answered.length} <span>із {total}</span></strong><span>Правильно: {correct} · Помилки: {answered.length - correct}</span></div><div className="progress-track" role="progressbar" aria-label="Прогрес тесту" aria-valuemin={0} aria-valuemax={total} aria-valuenow={answered.length}><span style={{ width: `${answered.length / total * 100}%` }} /></div></div>
    <QuestionCard key={question.id} question={question} result={answers[question.id]} pending={pending ?? (action ? -1 : null)} onAnswer={onAnswer} />
    {error && <Notice>{error}</Notice>}
    <div className="question-actions"><button className="button secondary" disabled={blocked} aria-expanded={explanationOpen} onClick={() => setExplanationOpen(value => !value)}><BookOpen size={18} /> Пояснення</button><button className="button primary" disabled={blocked} onClick={() => index < total - 1 ? onGo(index + 1) : void complete('results')}>Далі <ArrowRight size={18} /></button></div>
    {explanationOpen && <p className="explanation-unavailable" role="status">Пояснення до цього запитання ще не підготовлено.</p>}
    <div className="quiz-bottom-note"><span>Відповіді зберігаються в історії.</span><button className="text-button" onClick={() => setExitOpen(true)}>Завершити тест</button></div>
    <ExitTestDialog open={exitOpen} unanswered={unanswered} blocked={blocked} finishing={action !== null} error={error} onContinue={() => { if (!actionLock.current) setExitOpen(false); }} onExit={() => void complete('exit')} onResults={() => void complete('results')} />
  </section>;
}
