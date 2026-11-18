import { ArrowLeft, ArrowRight, Bookmark, BookOpen } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { AnswerResult, Session } from '../types';
import { Loading, Notice } from './Shared';
import { prepareAnswerSound, playAnswerSound } from '../answerSound';
import { QuestionCard } from './QuestionCard';
import { QuestionCarousel } from './QuestionCarousel';
import { ExitTestDialog } from './ExitTestDialog';
import { useQuizBackGuard } from '../hooks/useQuizBackGuard';
import {ExplanationPanel} from './ExplanationPanel';
import type {OpenRule} from './ExplanationPanel';

export function Quiz({ session, pending, error, onAnswer, onGo, onFinish, onResults, onLeave, onBookmark, bookmarkPending, homeExitRequested = false, onContinue, autoAdvance=false,soundEnabled=false,questionLoading=false,onRetryQuestion,onOpenRule }: { session: Session; pending: number | null; error: string; onAnswer: (ordinal: number) => void|Promise<AnswerResult|undefined>; onGo: (index: number) => void; onFinish: () => Promise<boolean>; onResults: () => void; onLeave: () => void; onBookmark: () => void; bookmarkPending: boolean; homeExitRequested?: boolean; onContinue?: () => void;autoAdvance?:boolean;soundEnabled?:boolean;questionLoading?:boolean;onRetryQuestion?:()=>void;onOpenRule?:OpenRule }) {
  const [exitOpen, setExitOpen] = useState(false);
  const [action, setAction] = useState<'exit' | 'results' | null>(null);
  const [explanationOpen, setExplanationOpen] = useState(false);
  const actionLock = useRef(false);
  const advanceTimer=useRef<ReturnType<typeof setTimeout>|null>(null);const currentQuestion=useRef(session.questions[session.index].id);
  const mounted=useRef(true);const navigationGuard=useRef(false);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;if(advanceTimer.current)clearTimeout(advanceTimer.current);};},[]);
  const releaseHistory = useQuizBackGuard(session.runId, () => { setExplanationOpen(false); setExitOpen(true); });
  const { questions, index, answers } = session; const question = questions[index]; const answered = Object.values(answers);
  const correct = answered.filter(a => a.is_correct).length; const total = questions.length; const unanswered = total - answered.length;
  const blocked = pending !== null || bookmarkPending || action !== null;
  currentQuestion.current=question.id;
  navigationGuard.current=exitOpen||explanationOpen||homeExitRequested||action!==null;
  useEffect(()=>()=>{if(advanceTimer.current)clearTimeout(advanceTimer.current);},[question.id,exitOpen,autoAdvance,homeExitRequested,explanationOpen]);
  async function answer(ordinal:number){
    if(soundEnabled)prepareAnswerSound();const result=await onAnswer(ordinal);
    if(!result||!mounted.current||currentQuestion.current!==question.id)return;
    if(soundEnabled)playAnswerSound(result.is_correct);
    if(autoAdvance&&index<total-1&&!navigationGuard.current)advanceTimer.current=setTimeout(()=>{if(mounted.current&&!navigationGuard.current&&currentQuestion.current===question.id)onGo(index+1);},900);
  }
  useEffect(() => { if (homeExitRequested) setExitOpen(true); }, [homeExitRequested]);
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
    <div className="quiz-topbar"><button className="back-link" onClick={() => setExitOpen(true)}><ArrowLeft size={18} /> Назад</button><strong className="quiz-counter" aria-label="Поточне запитання">{index + 1} / {total}</strong><button className={`bookmark-button${question.bookmarked ? ' saved' : ''}`} aria-label={question.bookmarked ? 'Прибрати зі збережених' : 'Зберегти запитання'} aria-pressed={!!question.bookmarked} disabled={bookmarkPending || action !== null||question.loaded===false} onClick={onBookmark}><Bookmark size={21} fill={question.bookmarked ? 'currentColor' : 'none'} /></button></div>
    <QuestionCarousel questions={questions} answers={answers} index={index} disabled={blocked} onGo={onGo} />
    <div className="quiz-heading"><div><div className="eyebrow">{session.runType === 'random' ? 'ВИПАДКОВА ПРАКТИКА' : session.topic.code ? `ПРАКТИКА ЗА ТЕМОЮ ${session.topic.code}` : 'ВАШІ ЗАПИТАННЯ'}</div><h1>{session.topic.title}</h1></div></div>
    <div className="progress-card"><div><strong>Виконано {answered.length} <span>із {total}</span></strong><span>Правильно: {correct} · Помилки: {answered.length - correct}</span></div><div className="progress-track" role="progressbar" aria-label="Прогрес тесту" aria-valuemin={0} aria-valuemax={total} aria-valuenow={answered.length}><span style={{ width: `${answered.length / total * 100}%` }} /></div></div>
    {question.loaded===false?(questionLoading?<Loading text="Завантажуємо запитання…"/>:<Notice retry={onRetryQuestion}>{error||'Запитання ще не завантажено'}</Notice>):<QuestionCard key={question.id} question={question} result={answers[question.id]} pending={pending ?? (action ? -1 : null)} onAnswer={ordinal=>void answer(ordinal)} />}
    {error && question.loaded!==false && <Notice>{error}</Notice>}
    <div className="question-actions"><button className="button secondary" disabled={blocked||!answers[question.id]} title={!answers[question.id]?'Спочатку дайте відповідь':undefined} aria-expanded={explanationOpen} onClick={() => setExplanationOpen(value => !value)}><BookOpen size={18} /> Пояснення</button><button className="button primary" disabled={blocked} onClick={() => index < total - 1 ? onGo(index + 1) : void complete('results')}>Далі <ArrowRight size={18} /></button></div>
    {explanationOpen&&answers[question.id]&&<ExplanationPanel runId={session.runId} questionId={question.id} onOpenRule={onOpenRule?async(section,locator)=>{await releaseHistory();await onOpenRule(section,locator);}:undefined}/>}
    <div className="quiz-bottom-note"><button className="text-button" onClick={() => setExitOpen(true)}>Завершити тест</button></div>
    <ExitTestDialog open={exitOpen} unanswered={unanswered} blocked={blocked} finishing={action !== null} error={error} onContinue={() => { if (!actionLock.current) { setExitOpen(false); onContinue?.(); } }} onExit={() => void complete('exit')} onResults={() => void complete('results')} />
  </section>;
}
