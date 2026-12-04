import { ArrowRight, Bookmark, Play, RotateCcw } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { AnswerResult, CategoryCode, ExamAttempt, Question } from '../types';
import { useExam, formatExamTime } from '../hooks/useExam';
import { useQuizBackGuard } from '../hooks/useQuizBackGuard';
import { QuestionCarousel } from './QuestionCarousel';
import { QuestionCard } from './QuestionCard';
import { ExitTestDialog } from './ExitTestDialog';
import { Loading, Notice } from './Shared';
import {ExplanationPanel} from './ExplanationPanel';
import type {OpenRule} from './ExplanationPanel';
import { ProblemReportButton } from './ProblemReport';
import { InteractionStatus, useSessionInteractions } from '../hooks/useSessionInteractions';
import { useQuestionNavigation } from '../hooks/useQuestionNavigation';
import type { TestProgress } from './Layout';
import { ProLock, useProAccess } from './ProInterest';
import {QuizNext,QuizTopbar} from './QuizNavigation';
import type {ReactNode} from 'react';

type Model = Pick<ReturnType<typeof useExam>,'index'|'busy'|'remaining'|'go'|'finish'|'bookmark'|'answer'|'error'|'retryLoad'>;

export function ExamSession({ model, attempt, exitRequested, onContinue, onExit,reportIssues,local }: { model: Model; attempt: ExamAttempt; exitRequested: boolean; onContinue: () => void; onExit: () => void;reportIssues:boolean;
  local?:{imageSource:(url:string)=>string|undefined;uncertain:boolean} }) {
  const [open, setOpen] = useState(false), [finishing, setFinishing] = useState(false); const action = useRef(false);
  const [reportOpen,setReportOpen]=useState(false);
  const release = useQuizBackGuard(`exam:${attempt.id}`, () => setOpen(true));
  const q = attempt.questions[model.index], answers = Object.fromEntries(attempt.answers.map(a => [a.question_id, a]));
  const interactions=useSessionInteractions({run:attempt.id,question:q.id,answered:!!answers[q.id],enabled:!local,
    blocked:open||reportOpen||model.busy||finishing||model.remaining===0});
  const nav=useQuestionNavigation(`${attempt.id}:${q.id}`,model.busy||finishing||open||reportOpen||interactions.zoomOpen);
  function go(next:number,detail?:number){
    const target=attempt.questions[next];
    if(!target||target.id===q.id)return;
    const move=()=>{interactions.move(target.id);model.go(next);};
    if(detail===undefined)nav.transition(()=>{nav.allowAdvance();move();});
    else nav.advance(detail,move);
  }
  useEffect(() => { if (exitRequested) setOpen(true); }, [exitRequested]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: 'auto' }); if (!document.activeElement?.closest('.question-carousel')) document.getElementById('question-title')?.focus({ preventScroll: true }); }, [model.index]);
  async function complete(exit: boolean) {
    if (action.current || model.busy) return; action.current = true; setFinishing(true);
    if (!exit) onContinue();
    try { if (!await model.finish()) return; interactions.completed();await release(); if (exit) onExit(); }
    finally { action.current = false; setFinishing(false); }
  }
  return <section className="quiz-screen exam-session" data-screen="exam-active">
    <QuizTopbar position={model.index+1} total={attempt.questions.length} onBack={()=>setOpen(true)}>
      <button className={`bookmark-button${q.bookmarked ? ' saved' : ''}`} aria-label={q.bookmarked ? 'Прибрати зі збережених' : 'Зберегти запитання'} aria-pressed={!!q.bookmarked} disabled={model.busy || finishing} onClick={() => void model.bookmark()}><Bookmark size={21} fill={q.bookmarked ? 'currentColor' : 'none'} /></button>
    </QuizTopbar>
    <div className="exam-status"><span>Категорія <strong>{attempt.exam.category_code}</strong></span><span>{local?'Відповіді':'Помилки'}: <strong>{local?`${attempt.answers.length} / ${attempt.questions.length}`:`${attempt.exam.incorrect_count} / 2`}</strong></span><span>Залишилося <strong role="timer" aria-label="Залишилося часу" className={model.remaining <= 60 ? 'exam-time-low' : ''}>{formatExamTime(model.remaining)}</strong></span></div>
    <QuestionCarousel questions={attempt.questions} answers={answers} index={model.index} neutral={!!local} disabled={model.busy || finishing} onGo={go} />
    <div className="eyebrow">ТРЕНУВАЛЬНИЙ ІСПИТ</div><h1>Іспит · категорія {attempt.exam.category_code}</h1>
    <QuestionCard key={q.id} question={q} result={local?undefined:answers[q.id]} assessmentSelected={local?answers[q.id]?.selected_ordinal:undefined}
      imageSource={local?.imageSource} answerLocked={!!local&&(!!answers[q.id]||local.uncertain||model.remaining===0)}
      pending={model.busy || finishing || !local&&model.remaining===0 ? -1 : null}
      onAnswer={(ordinal,clickCount)=>{if(!nav.acceptAnswer(clickCount))return;interactions.answerStarted();void model.answer(ordinal).then(interactions.flush);}}
      onReady={interactions.onReady} onOptionPoint={interactions.point} onZoom={interactions.onZoom}/>
    {model.error && <Notice retry={model.retryLoad}>{model.error}</Notice>}
    <div className="question-actions"><button key={`prev-${q.id}`} className="button secondary" disabled={!model.index || model.busy || finishing} onClick={event=>go(model.index-1,event.detail)}>Попереднє</button><QuizNext key={q.id} disabled={model.busy||finishing} onClick={event=>go((model.index+1)%attempt.questions.length,event.detail)}/></div>
    <button className="text-button exam-finish" onClick={() => setOpen(true)}>Завершити іспит достроково</button>
    {reportIssues&&<div><ProblemReportButton key={q.id} onOpenChange={setReportOpen} context={{kind:'question',question_id:q.id,run_id:attempt.id}}/></div>}
    <InteractionStatus value={interactions.status}/>
    <ExitTestDialog open={open} unanswered={attempt.exam.unanswered_count} blocked={model.busy || finishing||!!local?.uncertain} finishing={finishing} error={model.error} onContinue={() => { if (!action.current) { setOpen(false); onContinue(); } }} onExit={() => void complete(true)} onResults={() => void complete(false)} />
  </section>;
}

function ExamReviewQuestion({run,question,answer,onOpenRule,localImages}:{run:string;question:Question;answer:AnswerResult;onOpenRule?:OpenRule;localImages?:(url:string)=>string|undefined}){
  const pro=useProAccess();
  const [explanation,setExplanation]=useState(false);
  return <details className="exam-review">
    <summary>{question.source_key} · {question.body}</summary>
    <QuestionCard titleId={`exam-review-${question.id}`} question={question} result={answer} pending={null} readOnly imageSource={localImages}/>
    {!localImages&&<button className="button secondary" aria-haspopup={pro.locked?'dialog':undefined} aria-expanded={pro.locked?undefined:explanation} onClick={()=>pro.locked?pro.open('explanations','exam_review'):setExplanation(!explanation)}>Пояснення{pro.locked&&<ProLock/>}</button>}
    {explanation&&<ExplanationPanel runId={run} questionId={question.id} onOpenRule={onOpenRule}/>}
  </details>;
}
export function ExamResults({ attempt, onNew, busy,onOpenRule,onReview,localImages }: { attempt: ExamAttempt; onNew: () => void; busy: boolean;onOpenRule?:OpenRule;onReview?:(id:string)=>void;localImages?:(url:string)=>string|undefined }) {
  const errors = attempt.answers.filter(a => !a.is_correct);
  const percent = Math.round(attempt.exam.correct_count / attempt.questions.length * 100);
  return <section className="exam-result-screen" data-screen="exam-results"><h1>{attempt.exam.status === 'passed' ? 'Іспит складено' : 'Іспит не складено'}</h1>
    <div className="result-card"><p className="exam-result-percent" aria-label="Результат у відсотках"><strong>{percent}%</strong> правильних відповідей</p><div className="result-stats"><div><strong>{attempt.exam.correct_count}</strong><span>Правильні</span></div><div><strong>{attempt.exam.incorrect_count}</strong><span>Помилки</span></div><div><strong>{attempt.exam.unanswered_count}</strong><span>Без відповіді</span></div></div><p>Витрачений час: <strong>{formatExamTime(attempt.exam.elapsed_seconds)}</strong></p><button className="button primary" disabled={busy} onClick={onNew}><RotateCcw size={18} /> Новий іспит</button></div>
    {onReview&&<button className="button secondary exam-finish" onClick={()=>onReview(attempt.id)}>Розбір запитань</button>}
    {!!errors.length&&<><h2>Помилки</h2>{errors.map(answer => {
      const question=attempt.questions.find(q=>q.id===answer.question_id)!;
      return <ExamReviewQuestion key={question.id} run={attempt.id} question={question} answer={answer} onOpenRule={onOpenRule} localImages={localImages}/>;
    })}</>}
  </section>;
}

export function ExamIntro({children}:{children:ReactNode}){
  return <section className="exam-intro" data-screen="exam-intro"><h1>Тренувальний іспит</h1>
    <div className="settings-topic-summary"><ul className="exam-rules"><li>20 унікальних випадкових запитань однієї категорії.</li><li>20 хвилин. Перезавантаження сторінки не поновлює час.</li><li>Допускається до 2 помилок. Третя завершує іспит.</li><li>Для успіху потрібно відповісти на всі запитання вчасно.</li></ul></div>
    <p className="exam-clarification">Запитання добираються за тематичними блоками. Їхній склад може відрізнятися від білетів офіційного іспиту ГСЦ МВС.</p>
    {children}
  </section>;
}

export function ExamPage({ initialCategories, exitRequested, onGuardChange, onContinue, onExited, onStatisticsChange,onOpenRule,reportIssues=false,onProgress,onReview }: { initialCategories: CategoryCode[]; exitRequested: boolean; onGuardChange: (active: boolean) => void; onContinue: () => void; onExited: () => void; onStatisticsChange?: () => void;onOpenRule?:OpenRule;reportIssues?:boolean;onProgress?:(progress?:TestProgress)=>void;onReview?:(id:string)=>void }) {
  const model = useExam(); const [category, setCategory] = useState<CategoryCode | ''>(initialCategories.length === 1 ? initialCategories[0] : '');
  const wasActive = useRef(false); const active = model.attempt?.exam.status === 'active';
  const completed=model.attempt?.answers.length??0, total=model.attempt?.questions.length??0;
  useEffect(()=>{onProgress?.(active?{answered:completed,total}:undefined);},[active,completed,total,onProgress]);
  useEffect(()=>()=>onProgress?.(),[onProgress]);
  useEffect(() => { onGuardChange(model.loading || active); return () => onGuardChange(false); }, [model.loading, active, onGuardChange]);
  useEffect(() => { if (model.attempt) setCategory(model.attempt.exam.category_code); }, [model.attempt?.id]);
  useEffect(() => { if (model.attempt && model.attempt.exam.status !== 'active') onStatisticsChange?.(); }, [model.attempt?.id, model.attempt?.exam.status, onStatisticsChange]);
  useEffect(() => {
    if (active) wasActive.current = true;
    else if (!model.loading && exitRequested) { if (wasActive.current) onContinue(); else onExited(); }
  }, [active, model.loading, exitRequested]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: 'auto' }); }, [model.loading, model.attempt?.id, model.attempt?.exam.status]);
  function exit() { model.reset(); onExited(); }
  if (model.loading) return <Loading text="Відновлюємо іспит із сервера…" />;
  if (model.attempt) return active ? <ExamSession model={model} attempt={model.attempt} exitRequested={exitRequested} onContinue={onContinue} onExit={exit} reportIssues={reportIssues}/> : <ExamResults attempt={model.attempt} onNew={model.reset} busy={model.busy} onOpenRule={onOpenRule} onReview={onReview}/>;
  const selected = model.options?.categories.find(c => c.code === category);
  return <ExamIntro>
    <label className="field-label" htmlFor="exam-category">Одна категорія для іспиту</label><select id="exam-category" value={category} disabled={model.busy} onChange={e => setCategory(e.target.value as CategoryCode | '')}><option value="">Оберіть категорію</option>{model.options?.categories.map(c => <option key={c.code} value={c.code} disabled={!c.available}>{c.code}{!c.available ? ' — недостатньо підтверджених блоків' : ''}</option>)}</select>

    {model.error && <Notice retry={model.retryLoad}>{model.error}</Notice>}
    <button className="button primary full start-test" disabled={!selected?.available || model.busy} onClick={() => category && void model.begin(category)}><Play size={19} /> {model.busy ? 'ГОТУЄМО ІСПИТ…' : 'ПОЧАТИ ІСПИТ'}</button>
    {model.history.length > 0 && <div className="exam-history"><h2>Історія іспитів</h2>{model.history.map(row => <button key={row.run_id} className="topic-row" disabled={model.busy} onClick={() => void model.openPast(row.run_id)}><span><strong>Категорія {row.category_code} · {row.status === 'passed' ? 'Складено' : row.status === 'failed' ? 'Не складено' : 'Триває'}</strong><small>{new Date(row.started_at).toLocaleString('uk-UA')} · Помилки: {row.incorrect_count}</small></span><ArrowRight size={18} /></button>)}</div>}
  </ExamIntro>;
}
