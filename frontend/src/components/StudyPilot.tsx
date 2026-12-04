import {useEffect,useId,useRef,useState} from 'react';
import {ChevronRight} from 'lucide-react';
import type {FormEvent} from 'react';
import {accountCall} from '../accountApi';
import {hasLearningAccess} from '../api';
import type {AccountAccess} from '../api';
import {announceConsentChange} from '../learningInteractionBuffer';
import {LearningCapture,useSessionInteractions} from '../hooks/useSessionInteractions';
import type {AnswerResult,Question} from '../types';
import {AssessmentQuiz} from './AssessmentQuiz';
import {Layout} from './Layout';
import type {Tab,TestProgress} from './Layout';
import {usePreferences} from '../hooks/usePreferences';
import {useNotifications} from './Notifications';
import {TheoryBlocks} from './TheoryBlocks';
import type {RuleBlock} from '../theory';
import {PilotSurveyFields,pilotSurveyVersion,surveyComplete} from './PilotSurveyFields';
import {PilotSurveyConsent} from './PilotSurveyConsent';
import type {PilotPolicy as Policy} from '../offline/storage';
import {ExplanationPanel} from './ExplanationPanel';
import {BackLink} from './BackLink';
import {PilotFullTraining,type PilotFullTopic,type PilotTrainingScreen,type PilotHistoricalRun} from './PilotFullTraining';
import {ProInterest} from './ProInterest';
import {questionProgress,useProgressStatistics} from '../hooks/useProgressStatistics';
import {pilotHistoryKey} from './StudyEntry';
import '../study-pilot.css';

type Status='baseline'|'baseline_wait'|'wait'|'review'|'followup'|'complete'|'order_wait';
type Task={code:string;title:string;state:Status;review_due:string|null;followup_due:string|null;review_needed:boolean};
type Overview={alias:string;policy:Policy|null;accepted:boolean;withdrawn:boolean;questionnaire_saved:boolean;
  behavior_granted:boolean;topics:Task[];protocol?:string;full_topics?:PilotFullTopic[];history?:PilotHistoricalRun[]};
type Run={id:string;questions:Question[];answers:({question_id:number;selected_ordinal:number}|AnswerResult)[]};
type Lesson={title:string;rules:RuleBlock[];progress:{stage:number;stages:number};plan:string};
type Phase={phase:'baseline'|'review'|'followup'|'overview';run?:Run;lesson?:Lesson};
const statuses:Record<Status,string>={baseline:'Пройти тест',baseline_wait:'Не розпочато',wait:'Очікується повторення',
  review:'Повторити',followup:'Пройти контрольну перевірку',complete:'Завершено',order_wait:'Очікує попередньої теми'};
const phaseTitles={baseline:'Початковий тест',review:'Повторення',followup:'Контрольна перевірка',overview:''};
const kyivDate=new Intl.DateTimeFormat('uk-UA',{dateStyle:'medium',timeZone:'Europe/Kyiv'});

export function StudyPilot({owner,account}:{owner:string;account:AccountAccess}){
  const preferences=usePreferences({readOnly:true});
  const notifications=useNotifications(true,owner);
  const [data,setData]=useState<Overview>();
  const [phase,setPhase]=useState<Phase>();
  const [selected,setSelected]=useState<Task>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [message,setMessage]=useState('');
  const [withdraw,setWithdraw]=useState(false);
  const [form,setForm]=useState<Record<string,string>>({});
  const [consentVersion,setConsentVersion]=useState('');
  const [policyDialog,setPolicyDialog]=useState(false);
  const [revision,setRevision]=useState(0);
  const [progress,setProgress]=useState<TestProgress>();
  const [fullProgress,setFullProgress]=useState<TestProgress>();
  const [fullScreen,setFullScreen]=useState<PilotTrainingScreen>('overview');
  const [leaveFor,setLeaveFor]=useState<Tab>();
  const shared=!!data&&['pilot-18-v2','pilot-18-v3'].includes(data.protocol??'')&&data.accepted&&!data.withdrawn;
  const sharedScreen=shared&&fullScreen!=='overview';
  const standardProgress=useProgressStatistics(preferences.categories,0,!!shared&&!preferences.loading,owner);
  const headerProgress=standardProgress.data&&!standardProgress.error?questionProgress(standardProgress.data):undefined;
  function navigate(tab:Tab){
    const destination={'Тести':'#tests','Теорія':'#theory','Іспит':'#exam','Параметри':'#parameters'}[tab];
    location.hash=destination;
  }
  function requestNavigation(tab:Tab){
    if(shared&&fullScreen==='quiz')setLeaveFor(tab);
    else navigate(tab);
  }
  const policy=data?.policy?.combined_consent?data.policy:null;
  const consentChecked=Boolean(policy && consentVersion===policy.version);
  useEffect(()=>{
    if(location.hash!=='#pilot'||history.state?.[pilotHistoryKey])return;
    // A direct link also needs an in-app destination for the system Back action.
    const url=location.href;
    history.replaceState(history.state,'','#tests');
    history.pushState({[pilotHistoryKey]:true},'',url);
  },[]);
  useEffect(()=>{
    let mounted=true;
    function refresh(){void accountCall<Overview>('/pilot').then(value=>{if(mounted)setData(value);})
      .catch(e=>{if(mounted)setError(e.message);});}
    refresh();window.addEventListener('focus',refresh);
    return()=>{mounted=false;window.removeEventListener('focus',refresh);};
  },[revision]);

  async function act(work:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setError('');
    try{await work();}catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function load(){setData(await accountCall<Overview>('/pilot'));}
  async function open(task:Task){
    const next=await accountCall<Phase>(`/pilot/topics/${task.code}/open`,'POST');
    setSelected(task);setMessage('');setPhase(next.phase==='overview'?undefined:next);
    if(next.phase==='overview')await load();
  }
  function saveSurvey(event:FormEvent){
    event.preventDefault();
    if(!data||!policy||!consentChecked||(!data.questionnaire_saved&&!surveyComplete(form)))return;
    void act(async()=>{
      await accountCall('/pilot/survey','PUT',{
        questionnaire:data.questionnaire_saved?undefined:{...form,version:pilotSurveyVersion},
        consent:{version:policy.version,granted:true},
      });
      announceConsentChange(false);
      await load();
    });
  }
  const title=sharedScreen?{overview:'Дослідження навчання',quiz:'ТЕСТУВАННЯ',results:'РЕЗУЛЬТАТИ',answers:'РЕЗУЛЬТАТИ',lesson:'ПОВТОРЕННЯ'}[fullScreen]:'Дослідження навчання';
  return <ProInterest enabled={!hasLearningAccess(account)} advertise={false}><LearningCapture owner={data?.behavior_granted?owner:undefined}><Layout title={title} tab="Тести"
    onTab={tab=>{if(tab!=='Тести'||!shared||fullScreen!=='quiz')requestNavigation(tab);}}
    onHome={()=>requestNavigation('Тести')} onAccount={()=>requestNavigation('Параметри')} authenticated
    login={account.login} firstName={account.first_name} lastName={account.last_name} testProgress={phase?.run?progress:fullProgress}
    progress={headerProgress} focusMode={!!phase?.run} notifications={notifications}>
    <section className={sharedScreen?'pilot-shared-screen':'pilot-page'} data-screen={sharedScreen?undefined:phase?.run?'pilot-run':'pilot-overview'}>
    {!phase?.run&&!sharedScreen&&<>
      {!phase&&<BackLink onBack={()=>history.back()}/>}
      <h1>Дослідження навчання</h1>
    </>}
    {error&&<p role="alert">{error} {!data&&<button className="text-button" onClick={()=>{setError('');setRevision(n=>n+1);}}>Спробувати ще раз</button>}</p>}
    {message&&<div className="settings-topic-summary" role="status">{message}</div>}
    {!data&&!error&&<p role="status">Завантажуємо завдання…</p>}
    {data?.withdrawn?<section className="pilot-card">
      <h2>Участь завершено</h2>
      <p>Навчальні завдання дослідження закрито. Щодо збережених даних можна звернутися до організатора.</p>
    </section>:
    data&&(!data.accepted||!data.questionnaire_saved)?<section className="pilot-card pilot-intake">
      <form className="pilot-form" onSubmit={saveSurvey} aria-busy={busy}>
        {!data.questionnaire_saved&&<PilotSurveyFields form={form} onChange={setForm}/>}
        <PilotSurveyConsent
          checked={consentChecked} disabled={busy||!policy}
          onChange={checked=>setConsentVersion(checked?(policy?.version??''):'')}
          note={!policy?'Умови дослідження та обробки даних ще не опубліковані. Звичайне навчання доступне.':undefined}
          onOpenDocument={()=>setPolicyDialog(true)}/>
        <button type="submit" className="button primary pilot-save-survey"
          disabled={busy||!policy||!consentChecked||(!data.questionnaire_saved&&!surveyComplete(form))}>
          {busy?'Зберігаємо…':'Зберегти анкету'}
        </button>
      </form>
    </section>:data&&['pilot-18-v2','pilot-18-v3'].includes(data.protocol??'')?<PilotFullTraining topics={data.full_topics??[]} compactReview={data.protocol==='pilot-18-v3'}
      onReload={load} onProgress={setFullProgress} onScreen={setFullScreen} exitRequested={!!leaveFor}
      onCancelExit={()=>setLeaveFor(undefined)} onExit={()=>{
        if(!leaveFor)return false;
        const tab=leaveFor;setLeaveFor(undefined);navigate(tab);return true;
      }}
      autoAdvance={preferences.value.auto_advance} soundEnabled={preferences.value.sound_enabled}/>:
    data&&phase&&selected?<>
      {!phase.run&&<button className="back-link" onClick={()=>{setPhase(undefined);setError('');void act(load);}}>← До завдань</button>}
      {phase.lesson&&!phase.run&&<section className="pilot-card"><h2>{phase.lesson.title}</h2><p>Етап {phase.lesson.progress.stage} із {phase.lesson.progress.stages}</p>
        <TheoryBlocks blocks={phase.lesson.rules} sectionNumber={0} fontSize={16} reviewExcerpt/>
        <button className="button primary" disabled={busy} onClick={()=>void act(async()=>{
          setPhase(await accountCall<Phase>(`/pilot/topics/${selected.code}/review/${phase.lesson!.plan}`,'POST'));
        })}>До запитань</button></section>}
      {phase.run&&<PilotRun key={phase.run.id} run={phase.run} title={`${phaseTitles[phase.phase]} · ${selected.title}`} review={phase.phase==='review'}
        onProgress={setProgress} onLeave={()=>{setPhase(undefined);setError('');void act(load);}}
        capture={data.behavior_granted&&phase.phase!=='followup'} onDone={async(result)=>{
          if(phase.phase==='review'){await open(selected);return;}
          setPhase(undefined);setMessage(`Результат — ${result.correct} із ${result.total}.`);await load();
        }}/>}
    </>:data&&<>
      <h2>Ваші навчальні завдання</h2>
      <div className="topic-list">{data.topics.map(task=>{
        const next=['baseline','review','followup'].includes(task.state);
        const caption=task.state==='wait'?(task.followup_due?`Контрольна перевірка з ${kyivDate.format(new Date(task.followup_due))}`:
          'Очікується повторення'+(task.review_due?` з ${kyivDate.format(new Date(task.review_due+'T12:00:00Z'))}`:'')):statuses[task.state];
        const copy=<><span className="topic-code">{task.code}</span><span className="topic-title">{task.title}
          <small>{caption}</small>{!task.review_needed&&<small>Повторення за результатом початкового тесту не потрібне.</small>}</span></>;
        return next?<button type="button" key={task.code} className="topic-row pilot-task" disabled={busy} onClick={()=>void act(()=>open(task))}>
          {copy}<ChevronRight className="topic-row-indicator" size={19} aria-hidden="true"/></button>:
          <div className="topic-row pilot-task" key={task.code}>{copy}</div>;
      })}</div>
    </>}
    {data?.accepted&&!phase&&!sharedScreen&&<details className="pilot-card"><summary>Участь і згода</summary>
        <div className="pilot-buttons">
          <button type="button" className="text-button" onClick={()=>setPolicyDialog(true)}>Умови дослідження та обробки даних</button>
        </div>
        {withdraw?<div className="pilot-buttons"><p>Припинення участі закриє дослідницькі завдання й вимкне поведінковий збір. Звичайне навчання залишиться доступним.</p><button className="button secondary" onClick={()=>setWithdraw(false)}>Скасувати</button>
          <button className="button primary" disabled={busy} onClick={()=>void act(async()=>{await accountCall('/pilot/participation','PUT',{version:data.policy!.version,granted:false});announceConsentChange(true);await load();})}>Підтвердити</button></div>:
          <button className="text-button" type="button" onClick={()=>setWithdraw(true)}>Припинити участь</button>}
      </details>}
    {data&&policyDialog&&<PilotPolicyDialog policy={data.policy} close={()=>setPolicyDialog(false)} hideVersion/>}
    </section>
  </Layout></LearningCapture></ProInterest>;
}

export function PilotPolicyDialog({policy,close,hideVersion=false}:{policy:Policy|null;close:()=>void;hideVersion?:boolean}){
  const dialog=useRef<HTMLDialogElement>(null);
  const title=useId();
  useEffect(()=>{const node=dialog.current;node?.showModal();return()=>node?.close();},[]);
  function dismiss(){dialog.current?.close();close();}
  return <dialog className="confirm-dialog settings-dialog pilot-policy-dialog" ref={dialog} aria-labelledby={title} onCancel={e=>{e.preventDefault();dismiss();}}>
    <h2 id={title}>Умови дослідження та обробки даних</h2>
    {policy?.document?<div className="pilot-policy-document">{policy.document}</div>:
      <p>{policy?'Текст документа відсутній у цьому пакеті. Підключіть телефон до сервера й оновіть автономний профіль.':
        'Сервер ще не надав чинного документа. Додаткових підтверджень за цим документом зараз не приймаємо.'}</p>}
    {policy&&<p>Володілець даних — {policy.controller}. Контакт — {policy.contact??policy.email}. Строк зберігання — {policy.retention_days} днів.{!hideVersion&&<> Версія — {policy.version}.</>}</p>}
    <button type="button" className="button secondary" onClick={dismiss}>Закрити</button>
  </dialog>;
}

function PilotRun({run,title,review,capture,onDone,onLeave,onProgress}:{run:Run;title:string;review:boolean;capture:boolean;
  onDone:(score:{correct:number;total:number})=>Promise<void>;onLeave:()=>void;onProgress:(progress:TestProgress)=>void}){
  const [answers,setAnswers]=useState(run.answers);
  const [index,setIndex]=useState(()=>Math.min(run.questions.length-1,run.answers.length));
  const [pending,setPending]=useState<number|null>(null);
  const [error,setError]=useState('');
  const [explanation,setExplanation]=useState(false);
  const question=run.questions[index];
  const answered=answers.find(answer=>answer.question_id===question.id);
  const interactions=useSessionInteractions({run:run.id,question:question.id,enabled:capture,answered:!!answered,blocked:pending!==null,explanation});
  useEffect(()=>onProgress({answered:answers.length,total:run.questions.length}),[answers.length,run.questions.length,onProgress]);
  async function answer(ordinal:number){
    if(pending!==null||answered)return;
    interactions.answerStarted();setPending(ordinal);setError('');
    try{
      const value=await accountCall<Run['answers'][number]>('/pilot/answer','POST',{run_id:run.id,attempt_id:crypto.randomUUID(),question_id:question.id,selected_ordinal:ordinal});
      setAnswers(old=>[...old,value]);interactions.flush();
    }catch(e){setError((e as Error).message);}finally{setPending(null);}
  }
  async function next(){
    if(index+1<run.questions.length){interactions.move(run.questions[index+1].id);setExplanation(false);setIndex(index+1);return;}
    setPending(0);setError('');interactions.completed();
    try{await onDone(await accountCall(`/pilot/runs/${run.id}/finish`,'POST'));}
    catch(e){setError((e as Error).message);}finally{setPending(null);}
  }
  return <AssessmentQuiz runId={run.id} title={title} questions={run.questions} index={index}
    answers={Object.fromEntries(answers.map(value=>[value.question_id,value]))} showFeedback={review} pending={pending}
    error={error} onAnswer={ordinal=>void answer(ordinal)} onNext={()=>void next()}
    onLeave={()=>{interactions.interrupted();onLeave();}} onReady={interactions.onReady} onZoom={interactions.onZoom}
    onOptionPoint={interactions.point} onExplanation={open=>{if(open)interactions.action('explanation');setExplanation(open);}}
    explanation={review?<ExplanationPanel runId={run.id} questionId={question.id}/>:undefined}/>;
}
