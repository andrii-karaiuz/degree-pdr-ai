import {useCallback,useEffect,useRef,useState} from 'react';
import {ChevronRight} from 'lucide-react';
import {AssessmentQuiz} from '../components/AssessmentQuiz';
import {BackLink} from '../components/BackLink';
import type {AssessmentAnswer} from '../components/AssessmentQuiz';
import type {AnswerResult} from '../types';
import type {TestProgress} from '../components/Layout';
import {PilotPolicyDialog} from '../components/StudyPilot';
import {PilotSurveyConsent} from '../components/PilotSurveyConsent';
import {PilotSurveyFields,pilotSurveyVersion,surveyComplete,surveySummary} from '../components/PilotSurveyFields';
import {TheoryBlocks} from '../components/TheoryBlocks';
import {QuestionInteractionClock} from '../hooks/useSessionInteractions';
import type {Interaction} from '../learningInteractionBuffer';
import {recordTime} from './service';
import {useMedia} from './media';
import type {LocalPilot,Pack,PilotOperation,PilotPhase,PilotTask,Vault} from './storage';

const titles={baseline:'Початковий тест',review:'Повторення',followup:'Контрольна перевірка'};
const foreground=()=>document.visibilityState==='visible'&&document.hasFocus();
const kyivDate=new Intl.DateTimeFormat('uk-UA',{dateStyle:'medium',timeZone:'Europe/Kyiv'});

export function OfflineResearch({data,pack,commit,close,onProgress}:{data:Vault;pack:Pack;
  commit:(data:Vault)=>Promise<void>;close:()=>void;onProgress?:(progress?:TestProgress)=>void}){
  const [form,setForm]=useState<Record<string,string>>({});
  const [consent,setConsent]=useState(false);
  const [showPolicy,setShowPolicy]=useState(false);
  const [open,setOpen]=useState<string>();
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [busy,setBusy]=useState(false);
  const [ready,setReady]=useState<number|null>(null);
  const [zoom,setZoom]=useState(false);
  const [explanation,setExplanation]=useState(false);
  const [reviewPreview,setReviewPreview]=useState<PilotTask>();
  const current=useRef(data);
  const writes=useRef(Promise.resolve());
  const visit=useRef<QuestionInteractionClock|undefined>(undefined);
  const pending=useRef<{value:Interaction;monotonic:number}[]>([]);
  const pilot=data.research!;
  const combined=pilot.package.policy.combined_consent===true;
  const lastSurvey=pilot.operations.find(({survey,conflict})=>
    (combined?survey?.consent?.version:survey?.participation?.version)===pilot.package.policy.version&&!conflict);
  const termsReady=combined&&Boolean(pilot.package.policy.document);
  const capture=Boolean(pilot.package.behavior_grant&&!pilot.behaviorWithdrawn);
  const withdrew=combined&&pilot.operations.some(o=>o.withdrawalVersion===pilot.package.policy.version);
  const accepted=combined?Boolean(pilot.package.accepted&&capture):!!(pilot.package.accepted||lastSurvey);
  const questionnaire=lastSurvey?.survey?.questionnaire??pilot.package.questionnaire;
  const active=pilot.operations.find(o=>o.id===open);
  const assessment=active?.assessment;
  const task=pilot.package.tasks.find(t=>t.code===assessment?.topic);
  const ids=task&&assessment?questionsFor(task,assessment.phase):[];
  const unanswered=ids[assessment?.answers.length??0];
  const previous=assessment?.answers.at(-1);
  const [feedback,setFeedback]=useState(false);
  const question=pack.content.questions.find(q=>q.id===(feedback?previous?.question_id:unanswered));
  const questions=ids.flatMap(id=>pack.content.questions.find(q=>q.id===id)??[]);
  const answers=Object.fromEntries(assessment?.answers.map(a=>{
    const selected:AssessmentAnswer={question_id:a.question_id,selected_ordinal:a.ordinal};
    const key=assessment.phase==='review'?questions.find(q=>q.id===a.question_id)?.correct_ordinal:undefined;
    const result:AnswerResult|AssessmentAnswer=key===undefined?selected:
      {...selected,is_correct:a.ordinal===key,correct_ordinal:key,history_saved:true};
    return [a.question_id,result];
  })??[]);
  const index=questions.findIndex(q=>q.id===question?.id);
  const answered=assessment?.answers.length??0;
  useEffect(()=>{onProgress?.(active?{answered,total:ids.length}:undefined);return()=>onProgress?.();},
    [active?.id,answered,ids.length,onProgress]);
  const tracking=capture&&assessment?.phase!=='followup'&&!!question&&ready===question.id;
  const currentRules=reviewPreview?.review?.rules??[];
  const linkedRules=assessment?.phase==='review'&&feedback&&question?pack.content.links.filter(l=>l.question_id===question.id)
    .flatMap(l=>pack.content.sections.find(s=>s.number===l.section)?.blocks.filter(b=>b.id===l.block_id)??[]):[];
  const images=useMedia(pack,[...(question?.images.map(i=>i.url)??[]),...[...currentRules,...linkedRules]
    .flatMap(b=>b.illustrations?.flatMap(i=>i.url?[i.url]:[])??[])]);
  const resolveImage=(url:string)=>images[url];

  function change(update:(p:LocalPilot,time:string)=>LocalPilot){
    const work=writes.current.then(async()=>{
      const currentData=current.current;
      const time=await recordTime(currentData);
      if(Date.parse(time)>Date.parse(currentData.research!.expires))throw new Error('Оновіть дозвіл дослідження через сервер.');
      const next={...currentData,maximum:Date.parse(time),research:update(currentData.research!,time)};
      await commit(next);current.current=next;
    });
    writes.current=work.catch(()=>undefined);
    return work;
  }

  function act(work:()=>Promise<void>){
    setBusy(true);setError('');
    void work().catch(e=>setError((e as Error).message)).finally(()=>setBusy(false));
  }

  function operation(p:LocalPilot,time:string):PilotOperation{
    return {id:crypto.randomUUID(),lease:p.lease,version:p.version,claim:p.package.claim,observed_at:time};
  }

  function modify(id:string,update:(entry:PilotOperation,time:string)=>PilotOperation){
    return change((p,time)=>({...p,operations:p.operations.map(o=>o.id===id?update(o,time):o)}));
  }

  function takeSample(){
    const sample=visit.current?.drain(performance.now());
    if(sample&&active&&question)event({run_id:active.id,question_id:question.id,kind:'sample',...sample});
  }

  function flush(update?:(entry:PilotOperation,time:string)=>PilotOperation){
    if(!active||(!pending.current.length&&!update))return Promise.resolve();
    const events=pending.current.splice(0);
    return modify(active.id,(entry,time)=>{
      const assessment=entry.assessment!;
      const now=performance.now();
      const saved=pilot.behaviorWithdrawn?[]:events.map(({value,monotonic})=>{
        const observed=Math.max(Date.parse(assessment.started_at),Date.parse(time)-Math.max(0,now-monotonic));
        return {...value,event_id:crypto.randomUUID(),observed_at:new Date(observed).toISOString()};
      });
      const next={...entry,assessment:{...assessment,events:[...assessment.events,...saved].slice(0,3000)}};
      return update?update(next,time):next;
    }).catch(error=>{pending.current.unshift(...events);throw error;});
  }

  function event(fields:Interaction){
    if(tracking)pending.current.push({value:fields,monotonic:performance.now()});
  }

  const onReady=useCallback((id:number,value:boolean)=>setReady(value?id:null),[]);
  const state=useRef({foreground:false,answered:false,blocked:false,explanation:false,zoom:false});
  state.current={foreground:foreground(),answered:feedback,blocked:busy,explanation,zoom};
  const lifecycle=useRef(()=>{});
  lifecycle.current=()=>{
    visit.current?.update(performance.now(),state.current={...state.current,foreground:foreground()});
    takeSample();
    if(active&&question&&!foreground())event({run_id:active.id,question_id:question.id,kind:'leave'});
    void flush().catch(e=>setError(e.message));
  };
  useEffect(()=>{
    if(!tracking||!active||!question)return;
    visit.current=new QuestionInteractionClock(performance.now(),state.current);
    event({run_id:active.id,question_id:question.id,kind:'view',mouse_supported:false});
    const update=()=>lifecycle.current();
    const timer=window.setInterval(update,12000);
    document.addEventListener('visibilitychange',update);
    for(const name of ['focus','blur','pagehide','pageshow'])window.addEventListener(name,update);
    return()=>{
      clearInterval(timer);visit.current=undefined;
      document.removeEventListener('visibilitychange',update);
      for(const name of ['focus','blur','pagehide','pageshow'])window.removeEventListener(name,update);
    };
  },[tracking,active?.id,question?.id]);
  useEffect(()=>{visit.current?.update(performance.now(),state.current);},[feedback,busy,explanation,zoom]);

  function start(item:PilotTask,phase:PilotPhase,previewed=false){
    const saved=pilot.operations.find(o=>o.assessment?.topic===item.code&&o.assessment.phase===phase&&!o.assessment.finished_at);
    setFeedback(false);
    if(saved){setFeedback(saved.assessment?.answers.length===questionsFor(item,phase).length);setOpen(saved.id);return;}
    if(phase==='review'&&!previewed){setReviewPreview(item);return;}
    act(async()=>{
      let id='';
      await change((p,time)=>{
        const entry=operation(p,time);
        id=entry.id;
        if(phase==='review')entry.plan=item.review?.id;
        entry.assessment={topic:item.code,phase,started_at:time,finished_at:null,answers:[],events:[]};
        return {...p,operations:[...p.operations,entry]};
      });
      setReviewPreview(undefined);setOpen(id);
    });
  }

  function answer(ordinal:number){
    if(!question||!active||busy||feedback)return;
    takeSample();
    act(async()=>{
      await flush((entry,time)=>({...entry,observed_at:time,assessment:{...entry.assessment!,
        answers:[...entry.assessment!.answers,{id:crypto.randomUUID(),question_id:question.id,ordinal,recorded_at:time}]}}));
      setFeedback(true);
    });
  }

  function next(){
    if(!assessment||!active)return;
    takeSample();
    if(unanswered&&question)event({run_id:active.id,question_id:question.id,kind:'move',destination_id:unanswered});
    act(async()=>{
      if(unanswered)await flush();
      else{
        await flush((entry,time)=>({...entry,observed_at:time,assessment:{...entry.assessment!,finished_at:time}}));
        setOpen(undefined);
        const correct=assessment.answers.filter(a=>pack.content.questions.find(q=>q.id===a.question_id)?.correct_ordinal===a.ordinal).length;
        setNotice(`Результат — ${correct} із ${ids.length}. Збережено на телефоні.`);
      }
      setExplanation(false);setFeedback(false);setZoom(false);
    });
  }

  function leave(done:()=>void){
    takeSample();
    if(active&&question)event({run_id:active.id,question_id:question.id,kind:'leave'});
    act(async()=>{
      try{await flush();}finally{done();}
    });
  }

  const completed=(task:PilotTask,phase:PilotPhase)=>pilot.operations.find(o=>o.assessment?.topic===task.code
    &&o.assessment.phase===phase&&!!o.assessment.finished_at&&(phase!=='review'||o.plan===task.review?.id));
  const first=pilot.package.tasks.find(t=>!t.baseline_at&&!completed(t,'baseline'));
  const rows=pilot.operations.filter(o=>o.conflict);
  return <section className={active?'pilot-page':'pilot-page pilot-overview'} data-screen={active?'pilot-run':'pilot-overview'}>
    {!active&&<><BackLink disabled={busy} onBack={()=>leave(close)}/>
    <h1>Дослідження навчання</h1></>}
    {error&&!active&&<p role="alert">{error}</p>}
    {notice&&!active&&<p role="status">{notice}</p>}
    {!!rows.length&&<p role="status">Операцій для звірки · {rows.length}. {rows[0].conflict}</p>}
    {withdrew?<section className="pilot-card">
      <h2>Участь завершено</h2>
      <p>Поведінковий збір на телефоні вимкнено. Синхронізуйте пристрій, щоб передати відкликання серверу.</p>
    </section>:combined&&lastSurvey&&!accepted?<section className="pilot-card">
      <h2>Згоду збережено на телефоні</h2>
      <p>Синхронізуйте пристрій і оновіть профіль, щоб відкрити дослідницькі завдання.</p>
      <button type="button" className="text-button" onClick={()=>setShowPolicy(true)}>Умови дослідження та обробки даних</button>
    </section>:!accepted?<form className="pilot-form pilot-card pilot-intake" aria-busy={busy} onSubmit={e=>{
      e.preventDefault();
      if(!termsReady||!consent||(!pilot.package.questionnaire_saved&&!surveyComplete(form)))return;
      act(()=>change((p,time)=>({...p,operations:[...p.operations,{...operation(p,time),survey:{
        questionnaire:p.package.questionnaire_saved?undefined:{...form,version:pilotSurveyVersion},
        consent:{version:p.package.policy.version,granted:true},
      }}]})));
    }}>
      {!pilot.package.questionnaire_saved&&<PilotSurveyFields form={form} onChange={setForm}/>}
      <PilotSurveyConsent
        checked={consent&&termsReady} disabled={busy||!termsReady} onChange={setConsent}
        note={!termsReady?'Оновіть автономний профіль, щоб отримати чинні умови.':
          'Після збереження синхронізуйте пристрій та оновіть профіль для початку дослідження.'}
        onOpenDocument={()=>setShowPolicy(true)}/>
      <button type="submit" className="button primary pilot-save-survey"
        disabled={busy||!termsReady||!consent||(!pilot.package.questionnaire_saved&&!surveyComplete(form))}>
        {busy?'Зберігаємо…':'Зберегти анкету'}
      </button>
    </form>:reviewPreview?<div className="offline-training">
      <button className="back-link" disabled={busy} onClick={()=>setReviewPreview(undefined)}>До завдань</button>
      <h3>{titles.review} · {reviewPreview.title}</h3>
      <TheoryBlocks blocks={currentRules} sectionNumber={0} fontSize={16} reviewExcerpt imageSource={resolveImage}/>
      <button className="button primary" disabled={busy} onClick={()=>start(reviewPreview,'review',true)}>До запитань</button>
    </div>:active&&assessment&&task?<div>
      {question&&index>=0?<AssessmentQuiz runId={active.id} title={`${titles[assessment.phase]} · ${task.title}`}
        questions={questions} index={index} answers={answers} showFeedback={assessment.phase==='review'}
        pending={busy?-1:null} error={error} onAnswer={answer} onNext={next}
        onLeave={()=>leave(()=>{setOpen(undefined);setFeedback(false);})}
        imageSource={resolveImage} onReady={onReady}
        onZoom={(value,id)=>{if(value&&id)event({run_id:active.id,question_id:question.id,kind:'image',image_media_id:id});setZoom(value);}}
        onExplanation={value=>{if(value)event({run_id:active.id,question_id:question.id,kind:'explanation'});setExplanation(value);}}
        explanation={linkedRules.length?<TheoryBlocks blocks={linkedRules} sectionNumber={0} fontSize={16} reviewExcerpt imageSource={resolveImage}/>:undefined}/>:
        <p role="alert">Запитання цього етапу відсутні в пакеті. Оновіть навчальні матеріали.</p>}
    </div>:<>
      <h2>Ваші навчальні завдання</h2>
      <div className="topic-list">{pilot.package.tasks.map(task=>{
        const baseline=completed(task,'baseline');
        const review=completed(task,'review');
        const followup=completed(task,'followup');
        const phase:PilotPhase|undefined=first?.code===task.code?'baseline':first?undefined:
          task.review&&!review?'review':task.followup&&!followup?'followup':undefined;
        const available=phase&&questionsFor(task,phase).length>0;
        const status=available?titles[phase]:phase==='baseline'?'Продовжіть розпочатий серверний тест після підключення.':
          followup||task.followup_at?'Контрольну перевірку завершено.':
          first&&!baseline&&!task.baseline_at?'Початковий тест відкриється після попередньої теми.':
          first?'Початковий тест завершено.':task.followup_due?
            `Контрольна перевірка з ${kyivDate.format(new Date(task.followup_due))}. Синхронізуйте й оновіть профіль після підтвердження 168 годин.`:
            'Синхронізуйте результати й оновіть матеріали для наступного серверно підтвердженого етапу.';
        const copy=<><span className="topic-code">{task.code}</span><span className="topic-title">{task.title}<small>{status}</small>
          {[baseline,review,followup].flatMap(op=>op?.assessment?[op.assessment]:[]).map(run=><small key={run.started_at}>
            {titles[run.phase]} · Збережено {run.answers.length} відповідей</small>)}</span></>;
        return available?<button key={task.code} className="topic-row pilot-task" disabled={busy}
          aria-label={`${titles[phase]} · ${task.code}`} onClick={()=>start(task,phase)}>{copy}
          <ChevronRight className="topic-row-indicator" size={19} aria-hidden="true"/></button>:
          <div className="topic-row pilot-task" key={task.code}>{copy}</div>;
      })}</div>
      <details className="pilot-card"><summary>Анкета та згода</summary>
        <p>Участь підтверджено{pilot.package.accepted?' на сервері.':' на телефоні. Підтвердження очікує синхронізації.'}</p>
        {!combined&&<p>{capture?'Додатковий збір дозволено.':lastSurvey?.survey?.behavior?.granted&&!pilot.behaviorWithdrawn?
          'Дозвіл на додатковий збір очікує підтвердження сервером.':'Додатковий збір вимкнено.'}</p>}
        {questionnaire?<dl className="pilot-profile-facts">{surveySummary(questionnaire).map(({key,label,answer})=><div key={key}>
          <dt>{label}</dt><dd>{answer??'—'}</dd></div>)}</dl>:
          <p>{pilot.package.questionnaire_saved?'Анкету збережено. Оновіть профіль, щоб побачити відповіді на телефоні.':'Анкету збережено на телефоні.'}</p>}
      </details>
      <div className="pilot-buttons pilot-document-links">
        <button type="button" className="text-button" onClick={()=>setShowPolicy(true)}>Умови дослідження та обробки даних</button>
      </div>
      {!!(capture||lastSurvey?.survey?.behavior?.granted&&!pilot.behaviorWithdrawn)&&
        <button className="text-button" disabled={busy} onClick={()=>act(()=>change((p,time)=>({...p,behaviorWithdrawn:true,operations:[
          ...p.operations.map(o=>o.assessment?{...o,assessment:{...o.assessment,events:[]}}:o),
          {...operation(p,time),withdraw_behavior:true,withdrawalVersion:combined?p.package.policy.version:undefined}]})))}>
          {combined?'Припинити участь':'Відкликати згоду на додатковий збір'}</button>}
    </>}
    {showPolicy&&<PilotPolicyDialog policy={termsReady||accepted?pilot.package.policy:null} close={()=>setShowPolicy(false)}/>}
  </section>;
}

function questionsFor(task:PilotTask,phase:PilotPhase){
  return phase==='review'?task.review?.question_ids??[]:task[phase]??[];
}
