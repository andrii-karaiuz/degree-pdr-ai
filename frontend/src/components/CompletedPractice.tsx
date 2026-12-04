import { ArrowLeft, ArrowRight, BookOpen } from 'lucide-react';
import { useEffect, useState } from 'react';
import { personal } from '../api';
import { practiceLabels } from '../learningAnalyticsLabels';
import type { AnswerResult, Question, Session } from '../types';
import { ExplanationPanel } from './ExplanationPanel';
import type { OpenRule } from './ExplanationPanel';
import { ProblemReportButton } from './ProblemReport';
import { QuestionCard } from './QuestionCard';
import { QuestionCarousel } from './QuestionCarousel';
import { QuizNext, QuizTopbar } from './QuizNavigation';
import { Results } from './Results';
import { Loading, Notice } from './Shared';
import { useQuestionNavigation } from '../hooks/useQuestionNavigation';
import { useSessionInteractions } from '../hooks/useSessionInteractions';
import { ProLock, useProAccess } from './ProInterest';

export type CompletedLocation={id?:string;review?:boolean};
const PAGE_SIZE=20;
type FinishedRun={id:string;mode:'practice'|'exam';study_source:keyof typeof practiceLabels|null;run_type:'standard'|'random'|'search';
  title:string|null;finished_at:string};
type RunRow=FinishedRun&{total:number;answered:number};
type ReviewedQuestion=Question&{correct_ordinal:number|null};
type Detail=FinishedRun&{started_at:string;topic_code:string|null;exam_status:'passed'|'failed'|null;
  elapsed_seconds:number|null;question_ids:number[];questions:ReviewedQuestion[];answers:AnswerResult[]};
const date=new Intl.DateTimeFormat('uk-UA',{dateStyle:'medium',timeStyle:'short',timeZone:'Europe/Kyiv'});

function runTitle(run:FinishedRun){
  return run.title||practiceLabels[run.study_source??(run.mode==='exam'?'exam':run.run_type==='standard'?'practice':run.run_type)];
}

export function CompletedPractice({route,onRoute,onHome,onOpenRule,onBackToOriginal,originalIsResult=true,runPath}:{
  route:CompletedLocation;onRoute:(route:CompletedLocation)=>void;onHome:()=>void;
  onOpenRule?:OpenRule;onBackToOriginal?:()=>void;originalIsResult?:boolean;runPath?:string;
}){
  if(!route.id)return <CompletedHistory onOpen={id=>onRoute({id})} onHome={onHome}/>;
  const showResults=()=>onRoute({id:route.id});
  return <CompletedSession key={route.id} id={route.id} review={!!route.review} runPath={runPath}
    onInspect={()=>onRoute({id:route.id,review:true})}
    onBack={onBackToOriginal??showResults} onResults={originalIsResult?(onBackToOriginal??showResults):showResults}
    onHistory={()=>onRoute({})} onOpenRule={onOpenRule}/>;
}

function CompletedHistory({onOpen,onHome}:{onOpen:(id:string)=>void;onHome:()=>void}){
  const [page,setPage]=useState(1),[version,retry]=useState(0);
  const [data,setData]=useState<{items:RunRow[];has_more:boolean}>();
  const [error,setError]=useState('');
  useEffect(()=>{
    const request=new AbortController();
    setData(undefined);setError('');
    void personal<{items:RunRow[];has_more:boolean}>('/api/me/completed-runs?page='+page,{signal:request.signal})
      .then(value=>{if(!request.signal.aborted)setData(value);})
      .catch(reason=>{if(!request.signal.aborted)setError(reason.message);});
    return()=>request.abort();
  },[page,version]);
  return <section className="completed-practice" data-screen="practice-history">
    <button className="back-link" onClick={onHome}><ArrowLeft size={16}/> До тестів</button>
    <h1>Історія тестів</h1>
    {error?<Notice retry={()=>retry(n=>n+1)}>{error}</Notice>:!data?<Loading text="Завантажуємо історію…"/>:
      data.items.length?<ul className="completed-list">{data.items.map(item=><li key={item.id}>
        <button className="topic-row" onClick={()=>onOpen(item.id)}>
          <span><strong>{runTitle(item)}</strong><small>{date.format(new Date(item.finished_at))} · Відповідей {item.answered} із {item.total}</small></span><ArrowRight size={18}/>
        </button>
      </li>)}</ul>:<p>Завершених тестів поки немає.</p>}
    {(page>1||data?.has_more)&&<div className="account-actions">
      <button className="button secondary" disabled={page===1||!data} onClick={()=>setPage(page-1)}>Попередня сторінка</button>
      <button className="button secondary" disabled={!data?.has_more} onClick={()=>setPage(page+1)}>Наступна сторінка</button>
    </div>}
  </section>;
}

function CompletedSession({id,review,onInspect,onBack,onResults,onHistory,onOpenRule,runPath='/api/runs'}:{
  id:string;review:boolean;onInspect:()=>void;onBack:()=>void;onResults:()=>void;onHistory:()=>void;onOpenRule?:OpenRule;runPath?:string;
}){
  const pro=useProAccess();
  const [detail,setDetail]=useState<Detail>();
  const [pages,setPages]=useState<Record<number,ReviewedQuestion[]>>({});
  const [index,setIndex]=useState(0);
  const [version,retry]=useState(0),[error,setError]=useState('');
  const [explanation,setExplanation]=useState(false);
  const page=review?Math.floor(index/PAGE_SIZE)+1:1;
  const loaded=pages[page];
  useEffect(()=>{
    if(loaded)return;
    const request=new AbortController();
    setError('');
    void personal<Detail>(`${runPath}/${id}/review?page=${page}`,{signal:request.signal}).then(value=>{
      if(!request.signal.aborted){setDetail(value);setPages(old=>({...old,[page]:value.questions}));}
    }).catch(reason=>{if(!request.signal.aborted)setError(reason.message);});
    return()=>request.abort();
  },[id,page,loaded,version,runPath]);
  useEffect(()=>{
    setExplanation(false);
    window.scrollTo({top:0,behavior:'auto'});
  },[index,review]);
  const nav=useQuestionNavigation(`${id}:${index}:${review}`,false);
  const questionId=detail?.question_ids[index]??0;
  const interactions=useSessionInteractions({run:id,question:questionId,answered:true,blocked:false,explanation,
    enabled:review&&((runPath==='/api/runs'&&detail?.mode==='practice')
      ||(import.meta.env.MODE!=='android'&&import.meta.env.MODE!=='google-play'&&runPath==='/api/account/pilot/runs'))
      &&!!detail?.answers.some(answer=>answer.question_id===questionId),completedReview:true});
  if(!detail)return error?<Notice retry={()=>retry(n=>n+1)}>{error}</Notice>:<Loading text="Завантажуємо результат…"/>;
  const options=new Map(Object.values(pages).flat().map(row=>[row.id,row]));
  const questions=detail.question_ids.map(id=>options.get(id)??{id,topic_id:0,source_key:'',body:'',options:[],images:[],loaded:false});
  const answers=Object.fromEntries(detail.answers.map(row=>[row.question_id,row]));
  const question=options.get(detail.question_ids[index]);
  function go(next:number,clickCount?:number){
    if(next===index||next<0||next>=questions.length)return;
    if(clickCount===undefined)nav.transition(()=>{nav.allowAdvance();setIndex(next);});
    else nav.advance(clickCount,()=>setIndex(next));
  }
  if(!questions.length)return <section className="completed-practice" data-screen="practice-review">
    <button className="back-link" onClick={onHistory}><ArrowLeft size={16}/> До історії тестів</button>
    <h1>{runTitle(detail)}</h1><p>Для цього проходження не зберігся склад запитань.</p>
  </section>;
  if(!review){
    const history:Session={topic:{id:0,code:detail.topic_code??'',title:runTitle(detail),question_count:questions.length},
      questions,answers,runId:id,runType:detail.run_type,size:'all',index:0,categories:[],filter:'all',
      startedAt:Date.parse(detail.started_at),finished:true};
    return <Results session={history} starting={false} error="" onTopics={onHistory} onBack={onHistory} onReview={onInspect}
      returnLabel="До історії тестів" heading={detail.exam_status==='passed'?'Іспит складено':detail.exam_status==='failed'?'Іспит не складено':undefined}
      examElapsed={detail.elapsed_seconds??undefined}/>;
  }
  return <section className="quiz-screen completed-practice" data-screen="practice-review">
    <QuizTopbar position={index+1} total={questions.length} onBack={onBack}/>
    <QuestionCarousel questions={questions} answers={answers} index={index} disabled={false} onGo={go}/>
    <h1>Розбір запитань</h1>
    {question?<QuestionCard key={`question-${question.id}`} question={question} result={answers[question.id]}
      correctOrdinal={question.correct_ordinal} pending={null} readOnly onReady={interactions.onReady} onZoom={interactions.onZoom}/>:
      error?<Notice retry={()=>retry(n=>n+1)}>{error}</Notice>:loaded?<p>Текст цього запитання для розбору недоступний.</p>:
      <Loading text="Завантажуємо запитання…"/>}
    <div className="question-actions">
      <button key={`prev-${index}`} className="button secondary" disabled={!index} onClick={e=>go(index-1,e.detail)}>Попереднє</button>
      {question&&<button className="button secondary" aria-haspopup={pro.locked?'dialog':undefined} aria-expanded={pro.locked?undefined:explanation} onClick={()=>{
        if(pro.locked){pro.open('explanations','practice_review');return;}
        if(!explanation)interactions.action('explanation');
        setExplanation(!explanation);
      }}><BookOpen size={16}/> Пояснення{pro.locked&&<ProLock/>}</button>}
      {index+1===questions.length?<QuizNext key="results" label="До результатів" onClick={onResults}/>:
        <QuizNext key={`next-${index}`} label="Наступне" onClick={e=>go(index+1,e.detail)}/>}
    </div>
    {question&&explanation&&<ExplanationPanel key={`explanation-${question.id}`} runId={id} questionId={question.id} onOpenRule={onOpenRule}/>}
    {question&&<ProblemReportButton key={`report-${question.id}`} context={{kind:'question',run_id:id,question_id:question.id}}/>}
  </section>;
}
