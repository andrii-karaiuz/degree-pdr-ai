import { Bookmark, BookOpen } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type {ReactNode} from 'react';
import type { AnswerResult, Session } from '../types';
import { Loading, Notice } from './Shared';
import { prepareAnswerSound, playAnswerSound } from '../answerSound';
import { QuestionCard } from './QuestionCard';
import { QuestionCarousel } from './QuestionCarousel';
import { ExitTestDialog } from './ExitTestDialog';
import { useQuizBackGuard } from '../hooks/useQuizBackGuard';
import {ExplanationPanel} from './ExplanationPanel';
import type {OpenRule} from './ExplanationPanel';
import { ProblemReportButton } from './ProblemReport';
import { useReviewAnswerTime } from '../hooks/useReviewAnswerTime';
import { InteractionStatus, useSessionInteractions } from '../hooks/useSessionInteractions';
import { useQuestionNavigation } from '../hooks/useQuestionNavigation';

import { ProLock, useProAccess } from './ProInterest';
import {QuizNext,QuizTopbar} from './QuizNavigation';

export function Quiz({ session, pending, error, onAnswer, onGo, onFinish, onSaveReview, onResults, onLeave, onBookmark, bookmarkPending, homeExitRequested = false, onContinue, autoAdvance=false,soundEnabled=false,questionLoading=false,onRetryQuestion,onOpenRule,offline,requireAll=false }: { session: Session; pending: number | null; error: string; onAnswer: (ordinal: number) => void|Promise<AnswerResult|undefined>; onGo: (index: number) => void; onFinish: () => Promise<boolean>; onSaveReview?:()=>Promise<boolean>; onResults: () => void; onLeave: () => void; onBookmark: () => void; bookmarkPending: boolean; homeExitRequested?: boolean; onContinue?: () => void;autoAdvance?:boolean;soundEnabled?:boolean;questionLoading?:boolean;onRetryQuestion?:()=>void;onOpenRule?:OpenRule; offline?:{imageSource:(url:string)=>string|undefined;explanation:ReactNode;onPause:()=>Promise<boolean>};requireAll?:boolean }) {
  const pro=useProAccess();
  const [exitOpen, setExitOpen] = useState(false);
  const [action, setAction] = useState<'exit' | 'results' | null>(null);
  const [explanationOpen, setExplanationOpen] = useState(false);
  const [reportOpen,setReportOpen]=useState(false);
  const actionLock = useRef(false);
  const finishCurrent=useRef<()=>void>(()=>{});
  const submitting=useRef(false);
  const automaticPreference=useRef(autoAdvance);automaticPreference.current=autoAdvance;
  const { questions, index, answers } = session; const question = questions[index]; const answered = Object.values(answers);
  const reviewPoint=session.launch?.reviewRules?session.launch.reviewRules[question.id]:session.launch?.reviewPoint;
  const demo=!!session.launch?.reviewDemo;
  const review=session.launch?.source==='adaptive'?(demo?'demo':'personal'):undefined;
  const inLesson=!!session.launch?.reviewLessonId;
  const [readyQuestion,setReadyQuestion]=useState<number|null>(null);
  const onQuestionReady=useCallback((id:number,ready:boolean)=>setReadyQuestion(ready?id:null),[]);
  const timingAllowed=!!session.launch?.reviewTimingAllowed;
  const timing=useReviewAnswerTime(timingAllowed,question.id,question.loaded!==false&&readyQuestion===question.id,
    exitOpen||explanationOpen||homeExitRequested||reportOpen||pending!==null||!!answers[question.id]||action!==null);
  const interactions=useSessionInteractions({run:session.runId,question:question.id,enabled:!demo&&!offline,
    answered:!!answers[question.id],blocked:exitOpen||homeExitRequested||reportOpen||pending!==null||action!==null,
    explanation:explanationOpen});
  const total = questions.length; const unanswered = total - answered.length;
  const blocked = pending !== null || bookmarkPending || action !== null;
  const navigation=useQuestionNavigation(`${session.runId}:${question.id}`,blocked);
  const overlay=exitOpen||explanationOpen||homeExitRequested||reportOpen||interactions.zoomOpen;
  const overlayRef=useRef(overlay);overlayRef.current=overlay;
  function openExit(){navigation.cancel();setExitOpen(true);}
  const releaseHistory=useQuizBackGuard(session.runId,()=>{setExplanationOpen(false);openExit();});
  useEffect(()=>{navigation.cancel();},[autoAdvance,overlay,navigation.cancel]);
  function move(next:number,manual:boolean){
    if(manual)interactions.move(questions[next].id);
    onGo(next);
  }
  function go(next:number){
    if(submitting.current)return;
    navigation.cancel();
    if(questions[next]&&next!==index)navigation.transition(()=>{
      navigation.allowAdvance();move(next,true);
    },true);
  }
  async function answer(ordinal:number,clickCount:number){
    if(submitting.current||blocked||answers[question.id]||!navigation.atPosition()||!navigation.acceptAnswer(clickCount))return;
    submitting.current=true;
    timing.capture();
    interactions.answerStarted();
    if(soundEnabled)prepareAnswerSound();
    let result:AnswerResult|undefined|void;
    try{result=await onAnswer(ordinal);}
    finally{submitting.current=false;}
    if(result?.history_saved)timing.save(result.attempt_id);
    if(result?.history_saved)interactions.flush();
    if(!result||!navigation.atPosition())return;
    if(soundEnabled)playAnswerSound(result.is_correct);
    if(overlayRef.current)return;
    const lastAnswer=unanswered===1;
    if(inLesson&&lastAnswer||automaticPreference.current)
      navigation.schedule(()=>{
        if(lastAnswer||!requireAll&&!inLesson&&index===total-1)finishCurrent.current();
        else if(index+1<total)move(index+1,false);
        else{
          const first=questions.findIndex(item=>item.id!==question.id&&!answers[item.id]);
          if(first>=0)move(first,false);else navigation.release();
        }
      });
  }
  useEffect(() => { if (homeExitRequested) openExit(); }, [homeExitRequested]);
  useEffect(() => {
    setExplanationOpen(false);
    if (!document.activeElement?.closest('.question-carousel')) document.getElementById('question-title')?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, [index]);
  async function complete(next: 'exit' | 'results') {
    if (actionLock.current || pending !== null || bookmarkPending) return;
    navigation.cancel();
    if((review||requireAll)&&unanswered&&next==='results'){navigation.release();openExit();return;}
    actionLock.current = true; setAction(next);
    try {
      const paused=next==='exit'&&requireAll&&unanswered>0;
      if (!paused&&!await (offline&&next==='exit'?offline.onPause():review&&unanswered?onSaveReview?.():onFinish())) return;
      if((review||requireAll)&&unanswered)interactions.interrupted();else interactions.completed();
      await releaseHistory();
      if (next === 'exit') onLeave(); else onResults();
    } finally { actionLock.current = false; navigation.release();setAction(null); }
  }
  finishCurrent.current=()=>void complete('results');
  function advance(detail:number){
    if(navigation.pending()||submitting.current||overlayRef.current)return;
    navigation.advance(detail,()=>{
      if((offline||requireAll)&&index===total-1&&unanswered){
        move(questions.findIndex(item=>!answers[item.id]),true);
        navigation.release();
      }else if(!unanswered||index===total-1)void complete('results');
      else move(index+1,true);
    });
  }
  return <section className="quiz-screen" data-screen="quiz">
    <QuizTopbar position={index+1} total={total} onBack={openExit}>{!demo&&<button className={`bookmark-button${question.bookmarked ? ' saved' : ''}`} aria-label={question.bookmarked ? 'Прибрати зі збережених' : 'Зберегти запитання'} aria-pressed={!!question.bookmarked} disabled={bookmarkPending || action !== null||question.loaded===false} onClick={onBookmark}><Bookmark size={21} fill={question.bookmarked ? 'currentColor' : 'none'} /></button>}</QuizTopbar>
    <QuestionCarousel questions={questions} answers={answers} index={index} disabled={blocked} onGo={go} />
    {(demo||!review&&session.runType==='random')&&<div className="quiz-heading">
      <div className="eyebrow">{demo?'ТЕСТОВИЙ РЕЖИМ':'ВИПАДКОВА ПРАКТИКА'}</div>
      {!review&&<h1>{session.topic.title}</h1>}
    </div>}
    {question.loaded===false?(questionLoading?<Loading text="Завантажуємо запитання…"/>:<Notice retry={onRetryQuestion}>{error||'Запитання ще не завантажено'}</Notice>):<QuestionCard key={question.id} question={question} imageSource={offline?.imageSource} result={answers[question.id]} pending={pending ?? (action ? -1 : null)} onAnswer={(ordinal,clickCount)=>void answer(ordinal,clickCount)} onReady={interactions.onReady??(timingAllowed?onQuestionReady:undefined)} onOptionPoint={interactions.point} onZoom={(open,id)=>{if(open)navigation.cancel();interactions.onZoom(open,id);}} />}
    {error && question.loaded!==false && <Notice>{error}</Notice>}
    <div className="question-actions">{!demo&&<button className="button secondary" disabled={blocked||(!pro.locked&&!answers[question.id])} title={!pro.locked&&!answers[question.id]?'Спочатку дайте відповідь':undefined} aria-haspopup={pro.locked?'dialog':undefined} aria-expanded={pro.locked?undefined:explanationOpen} onClick={() => {navigation.cancel();if(pro.locked){pro.open('explanations','quiz');return;}if(!explanationOpen)interactions.action('explanation');setExplanationOpen(!explanationOpen);}}><BookOpen size={18} /> Пояснення{pro.locked&&<ProLock/>}</button>}<QuizNext key={question.id} disabled={blocked||navigation.automatic||overlay} onClick={event=>advance(event.detail)}/></div>
    {explanationOpen&&answers[question.id]&&(offline?offline.explanation:<>
      {reviewPoint&&onOpenRule&&<button className="text-button" onClick={async()=>{
        interactions.action('theory');await releaseHistory();await onOpenRule(reviewPoint.section,reviewPoint.locator);
      }}>{reviewPoint.title?`Читати правило «${reviewPoint.title}»`:'Відкрити підпункт повторення'}</button>}
      <ExplanationPanel runId={session.runId} questionId={question.id} onOpenRule={onOpenRule?async(section,locator)=>{interactions.action('theory');await releaseHistory();await onOpenRule(section,locator);}:undefined}/>
    </>)}
    <div className="quiz-bottom-note"><button className="text-button" onClick={openExit}>Завершити тест</button>
      {!offline&&!demo&&question.loaded!==false&&<ProblemReportButton key={question.id} onOpenChange={open=>{if(open)navigation.cancel();setReportOpen(open);}}
        context={{kind:'question',question_id:question.id,run_id:session.runId}}/>}
    </div>
    <InteractionStatus value={interactions.status}/>
    <ExitTestDialog open={exitOpen} unanswered={unanswered} blocked={blocked} finishing={action !== null} error={error} review={review} pause={unanswered>0&&(requireAll?'server':!!offline)} onContinue={() => { if (!actionLock.current) { setExitOpen(false); onContinue?.(); } }} onExit={() => void complete('exit')} onResults={() => void complete('results')} />
  </section>;
}
