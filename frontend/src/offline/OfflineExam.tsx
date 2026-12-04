import {useEffect,useRef,useState} from 'react';
import {ArrowLeft,ArrowRight,Play} from 'lucide-react';
import {ExamIntro,ExamResults,ExamSession} from '../components/ExamPage';
import {Notice} from '../components/Shared';
import type {TestProgress} from '../components/Layout';
import type {ExamAttempt} from '../types';
import {SettingsSelect} from '../components/SettingsSelect';
import {useMedia} from './media';
import {clock,observedTime} from './storage';
import type {ExamStop,LocalExam,Pack,Vault} from './storage';

const duration=20*60_000;
const labels:Record<ExamStop,string>={completed:'Завершено',third_error:'Третя помилка',timeout:'Час вичерпано',voluntary:'Завершено достроково'};

export function OfflineExam({data,pack,commit,close,onProgress}:{data:Vault;pack:Pack;commit:(data:Vault)=>Promise<void>;close:()=>void;onProgress?:(value?:TestProgress)=>void}){
  const [picked,setPicked]=useState('');
  const [position,setPosition]=useState(0);
  const [result,setResult]=useState<LocalExam>();
  const [seconds,setSeconds]=useState<number>();
  const [uncertain,setUncertain]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const acting=useRef(false);
  const exams=data.exams??[];
  const current=exams.find(e=>!e.reason);
  const available=(data.examTickets??[]).filter(ticket=>!exams.some(e=>e.id===ticket.id));
  const ticket=available.find(t=>t.id===picked)||available.find(t=>t.category==='B')||available[0];
  const end=current?Date.parse(current.started_at)+duration:undefined;
  const question=current&&pack.content.questions.find(q=>q.id===current.ticket.questions[position]);
  const images=useMedia(pack,result?result.ticket.questions.flatMap(id=>
    pack.content.questions.find(q=>q.id===id)?.images.map(image=>image.url)??[]):question?.images.map(i=>i.url)??[]);
  const answered=current?.answers.length??0;
  useEffect(()=>{onProgress?.(current?{answered,total:20}:undefined);return()=>onProgress?.();},
    [current?.id,answered,onProgress]);
  const selected=current?.answers.find(a=>a.question_id===question?.id);

  async function trustedTime(){
    const present=await clock();
    if(present.boot!==data.anchor.boot){
      setUncertain(true);
      throw new Error('Після перезавантаження підключіть телефон і оновіть матеріали для перевірки часу іспиту.');
    }
    return observedTime(data,present);
  }

  function run(work:()=>Promise<void>){
    if(acting.current)return Promise.resolve(false);
    acting.current=true;setBusy(true);setError('');
    return work().then(()=>true).catch(e=>{setError((e as Error).message);return false;})
      .finally(()=>{acting.current=false;setBusy(false);});
  }

  function countErrors(exam:LocalExam){
    return exam.answers.filter(a=>pack.content.questions.find(q=>q.id===a.question_id)?.correct_ordinal!==a.ordinal).length;
  }

  async function save(exam:LocalExam,time:number,reason?:ExamStop){
    const next=reason?{...exam,reason,observed_at:new Date(time).toISOString()}:exam;
    const records=exams.some(e=>e.id===exam.id)?exams.map(e=>e.id===exam.id?next:e):[...exams,next];
    await commit({...data,exams:records,maximum:Math.max(time,data.maximum)});
    if(reason)setResult(next);
  }

  useEffect(()=>{
    if(!current||end===undefined)return;
    let active=true;
    async function update(){
      try{
        const now=await trustedTime();
        if(!active)return;
        setSeconds(Math.max(0,Math.ceil((end!-now)/1000)));
        setUncertain(false);
        if(now>=end!)run(()=>save(current!,end!,'timeout'));
      }catch{/* The boot check requires a new server clock anchor. */}
    }
    void update();
    const timer=window.setInterval(update,1000);
    document.addEventListener('visibilitychange',update);
    return()=>{active=false;clearInterval(timer);document.removeEventListener('visibilitychange',update);};
  },[current,data.anchor,data.maximum,end]);

  function start(){
    if(!ticket)return;
    run(async()=>{
      const now=await trustedTime();
      if(now+duration>Date.parse(data.permit.expires))throw new Error('Оновіть автономний дозвіл перед початком іспиту.');
      await save({id:ticket.id,ticket,lease:data.lease,version:data.permit.version,started_at:new Date(now).toISOString(),answers:[]},now);
      setPosition(0);setResult(undefined);setSeconds(1200);
    });
  }

  async function answer(ordinal:number){
    if(!current||!question||selected||end===undefined)return;
    await run(async()=>{
      const now=await trustedTime();
      if(now>=end){await save(current,end,'timeout');return;}
      const next={...current,answers:[...current.answers,{id:crypto.randomUUID(),question_id:question.id,ordinal,recorded_at:new Date(now).toISOString()}]};
      await save(next,now,countErrors(next)>=3?'third_error':next.answers.length===20?'completed':undefined);
    });
  }

  function attempt(exam:LocalExam):ExamAttempt{
    const questions=exam.ticket.questions.flatMap(id=>pack.content.questions.filter(q=>q.id===id)
      .map(q=>({...q,bookmarked:data.bookmarks[id]?.saved})));
    const errors=countErrors(exam);
    return {id:exam.id,mode:'exam',run_type:'standard',category_codes:[exam.ticket.category],selection_filter:'all',
      started_at:exam.started_at,finished_at:exam.observed_at??null,questions,
      answers:exam.answers.map(a=>{
        const key=questions.find(q=>q.id===a.question_id)?.correct_ordinal;
        return {question_id:a.question_id,selected_ordinal:a.ordinal,is_correct:a.ordinal===key,history_saved:true,
          correct_ordinal:exam.reason?key:undefined};
      }),
      exam:{run_id:exam.id,category_code:exam.ticket.category,deadline_at:new Date(Date.parse(exam.started_at)+duration).toISOString(),
        server_now:exam.started_at,remaining_seconds:seconds??0,status:exam.reason==='completed'?'passed':exam.reason?'failed':'active',
        finish_reason:exam.reason??null,ended_at:exam.observed_at??null,correct_count:exam.answers.length-errors,incorrect_count:errors,
        unanswered_count:20-exam.answers.length,elapsed_seconds:exam.observed_at?Math.floor((Date.parse(exam.observed_at)-Date.parse(exam.started_at))/1000):0,
        mapping_version:exam.version,official_classifier_verified:false}};
  }

  if(current&&question){
    const model={index:position,busy,remaining:seconds??0,go:setPosition,answer,
      error:error||(uncertain?'Підключіть телефон і оновіть матеріали для перевірки часу іспиту.':''),retryLoad:()=>setError(''),
      bookmark:async()=>{
        await run(async()=>{
          const previous=data.bookmarks[question.id];
          await commit({...data,bookmarks:{...data.bookmarks,[question.id]:{stamp:previous?.stamp??null,saved:!previous?.saved,dirty:true}}});
        });
      },
      finish:()=>uncertain||end===undefined?Promise.resolve(false):run(async()=>{
        const now=await trustedTime();
        await save(current,Math.min(now,end),now>=end?'timeout':'voluntary');
      })};
    return <ExamSession model={model} attempt={attempt(current)} reportIssues={false} exitRequested={false}
      onContinue={()=>{}} onExit={close} local={{imageSource:url=>images[url],uncertain}}/>;
  }
  if(result)return <>
    <p role="status" className="exam-clarification">{labels[result.reason!]}</p>
    {result.conflict&&<Notice>{result.conflict}</Notice>}
    <ExamResults attempt={attempt(result)} onNew={()=>setResult(undefined)} busy={busy} localImages={url=>images[url]}/>
  </>;
  return <ExamIntro>
    <button className="back-link" type="button" disabled={busy} onClick={close}><ArrowLeft size={16}/> До тестів</button>
    {ticket?<><SettingsSelect label="Одна категорія для іспиту" value={ticket.id} onChange={e=>setPicked(e.target.value)}>
      {available.map(t=><option key={t.id} value={t.id}>{t.category}</option>)}</SettingsSelect>
      <button className="button primary full start-test" disabled={busy||uncertain} onClick={start}><Play size={19}/> Почати іспит</button></>:
      <Notice>Підключіться до сервера та оновіть матеріали для завантаження нових квитків.</Notice>}
    {error&&<Notice>{error}</Notice>}
    {exams.some(e=>e.reason)&&<div className="exam-history"><h2>Історія іспитів</h2>
      {exams.filter(e=>e.reason).map(e=><button type="button" key={e.id} className="topic-row" onClick={()=>setResult(e)}>
        <span><strong>Категорія {e.ticket.category} · {labels[e.reason!]}</strong>
          <small>{new Date(e.started_at).toLocaleString('uk-UA')} · Помилки: {countErrors(e)}</small></span><ArrowRight size={18}/></button>)}
    </div>}
  </ExamIntro>;
}
