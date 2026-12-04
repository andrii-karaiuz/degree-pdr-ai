import {useEffect,useState} from 'react';
import {accountCall} from '../accountApi';
import {adminDate} from '../schoolAdmin';
import {surveySummary} from './PilotSurveyFields';
import {PasswordField} from './AccountPasswordField';
import type {PilotFullTopic} from './PilotFullTraining';

type RecordRow={alias:string;admission:'active'|'reserve'|'pending';minor:boolean;first_login_at:string|null;accepted_at:string|null;
  withdrawn_at:string|null;questionnaire:Record<string,string>|null;behavior_granted:boolean;topic:string;position:number;
  assigned:string;actual:string|null;phase:'baseline'|'review'|'followup'|null;answered:number|null;correct:number|null;
  accuracy:number|null;seconds:number|null;started_at:string|null;finished_at:string|null;elapsed_days:number|null;
  repeated_errors:number|null;review_reason:string|null;pro_revoked_at:string|null;pro_granted_at:string;
  behavior_policy_version:string|null;next_state:string|null;last_synced_at:string|null;followup_due:string|null;
  last_behavior_choice:boolean|null;last_behavior_choice_at:string|null;
  participation_version:string|null;participation_current:boolean;behavior_granted_at:string|null;behavior_withdrawn_at:string|null;
  cleared_at:string|null;full?:PilotFullTopic};
type BehaviorSummary={alias:string;topic_code:string;protocol_version?:string;phase:'baseline'|'review';events:number;active_ms:number|null;
  skips:number;backwards:number;explanations:number;images:number;hovers:number|null};
type Panel={items:RecordRow[];policy_ready:boolean;unissued:number;participation_missing:string[];behavior_missing:string[];behavior_enabled:boolean;
  behavior?:BehaviorSummary[];protocol?:string;historical_items?:RecordRow[]};
type Credential={alias:string;password:string};
const phases={baseline:'Початковий',review:'Повторення',followup:'Контроль'};
const admission={active:'Активний',pending:'Очікує допуску',reserve:'Резерв'};
const nextSteps:Record<string,string>={baseline:'Готовий до початкового тесту',baseline_wait:'Очікує попереднього початкового тесту',
  wait:'Очікує наступного етапу',review:'Готовий до повторення',followup:'Готовий до контрольного тесту',
  complete:'Завершено',order_wait:'Очікує попередньої теми'};
const reason:Record<string,string>={not_needed:'Не було запитань на повторення',disabled:'Додатковий збір вимкнено',not_authorized:'Немає чинної згоди',insufficient_samples:'Недостатньо поведінкових даних',available:'Сигнали не застосовано',signals_evaluated_no_layout_change:'Сигнали оцінено, порядок не змінився'};

export function AdminStudyPilot(){
  const [data,setData]=useState<Panel>();
  const [password,setPassword]=useState('');
  const [credentials,setCredentials]=useState<Credential[]>([]);
  const [selected,setSelected]=useState('');
  const [restore,setRestore]=useState(false);
  const [editPro,setEditPro]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const load=async()=>setData(await accountCall<Panel>('/admin/pilot'));
  useEffect(()=>{void load().catch(e=>setError(e.message));},[]);
  const people=Array.from(new Map(data?.items.map(row=>[row.alias,row])).values());
  const rows=data?.items.filter(row=>row.alias===selected)??[];
  const person=rows[0];

  async function act(work:()=>Promise<void>,confirm=false){
    if(busy)return;
    setBusy(true);setError('');setNotice('');
    try{
      if(confirm){await accountCall('/confirm/password','POST',{password});setPassword('');}
      await work();
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }

  async function exportData(){
    const result=await accountCall('/admin/pilot/export');
    const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download='pdr-pilot.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  return <section className="admin-card" aria-labelledby="pilot-admin-heading">
    <h2 id="pilot-admin-heading">Дослідження навчання</h2>
    {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {data&&!data.policy_ready&&<p>Умови участі ще не затверджені. Збереження анкети й дослідницькі завдання поки недоступні.</p>}
    {!!data?.participation_missing.length&&<p>Заповніть реквізити участі — {data.participation_missing.join(', ')}.</p>}
    {!!data?.behavior_missing.length&&<p>Заповніть реквізити поведінкової аналітики — {data.behavior_missing.join(', ')}.</p>}
    {data&&!data.behavior_enabled&&<p>Додатковий збір вимкнено в налаштуваннях сервера.</p>}
    <div className="admin-toolbar admin-fields">
      <PasswordField label="Пароль адміністратора" autoComplete="current-password" value={password} onChange={setPassword}/>
      <button className="button secondary" disabled={busy||!password||!!credentials.length} onClick={()=>void act(async()=>{
        const {credentials:issued}=await accountCall<{credentials:Credential[]}>('/admin/pilot/provision','POST');
        setCredentials(issued);if(!issued.length)setNotice('Усі акаунти вже підготовлені.');await load();
      },true)}>{data?.unissued?'Видати тимчасові паролі':'Підготувати 18 акаунтів'}</button>
      <button className="button secondary" disabled={busy||!people.length} onClick={()=>void act(exportData)}>Експортувати JSON</button>
    </div>
    {credentials.length>0&&<section className="pilot-card pilot-credentials" aria-label="Одноразовий показ паролів">
      <p>Паролі показано один раз. Передавайте кожному учаснику лише його власні дані приватним каналом.</p>
      {credentials.map(row=><label key={row.alias}>{row.alias} <input readOnly value={row.password} autoComplete="off" onFocus={e=>e.target.select()}/></label>)}
      <button className="button secondary" onClick={()=>setCredentials([])}>Приховати паролі</button>
    </section>}
    {people.length>0&&<div className="admin-toolbar"><label>Учасник<select value={selected} onChange={event=>{
      setSelected(event.target.value);setRestore(false);setEditPro(false);
    }}><option value="">Виберіть учасника</option>{people.map(p=><option key={p.alias} value={p.alias}>{p.alias} · {admission[p.admission]} · {p.pro_revoked_at?'PRO відкликано':'PRO'}</option>)}</select></label>
      <p>{people.length} акаунтів · Активні — {people.filter(p=>p.admission==='active').length} · Резервні — {people.filter(p=>p.admission==='reserve').length} · Очікують — {people.filter(p=>p.admission==='pending').length}</p></div>}
    {person&&<>
      <p>PRO — {person.pro_revoked_at?'відкликано':'надано безоплатно'} · Допуск — {admission[person.admission].toLowerCase()} · Анкета — {person.questionnaire?'збережена':'очікується'}.</p>
      <p>Участь — {person.withdrawn_at?'припинена':person.participation_current?'підтверджена':person.accepted_at?'потрібне оновлення згоди':'очікується'}{person.participation_version&&` (${person.participation_version}, ${adminDate(person.accepted_at)})`}.</p>
      <p>Дозвіл на поведінковий збір — {person.behavior_granted?'чинний':person.behavior_withdrawn_at?'відкликаний':person.behavior_granted_at?'нечинний':person.last_behavior_choice===false?'не наданий':'очікується рішення'}{person.behavior_policy_version&&` (${person.behavior_policy_version}, ${adminDate(person.last_behavior_choice_at)})`}.</p>
      <p>Остання синхронізація дослідження — {person.last_synced_at?adminDate(person.last_synced_at):'немає підтверджених передач'}.</p>
      {person.questionnaire&&<dl className="pilot-profile-facts">{surveySummary(person.questionnaire).map(({key,label,answer})=><div key={key}>
        <dt>{label}</dt><dd>{answer}</dd></div>)}</dl>}
      <p>Завершені етапи — {rows.reduce((sum,row)=>sum+(row.full?
        Number(!!row.full.baseline_at)+Number(!!row.full.reviewed_at):Number(!!row.finished_at)),0)}.</p>
      <div className="pilot-buttons">
        <button className="button secondary" onClick={()=>setRestore(!restore)}>{person.admission==='active'?'Призупинити допуск':'Надати допуск'}</button>
        <button className="button secondary" onClick={()=>setEditPro(!editPro)}>{person.pro_revoked_at?'Надати PRO':'Відкликати PRO'}</button>
        {editPro&&<button className="button primary" disabled={!password||busy} onClick={()=>void act(async()=>{
          await accountCall(`/admin/pilot/${person.alias}/pro`,'PUT',{active:!!person.pro_revoked_at});setEditPro(false);await load();
        },true)}>Підтвердити зміну PRO</button>}
        {restore&&<button className="button primary" disabled={!password||busy} onClick={()=>void act(async()=>{
          await accountCall(`/admin/pilot/${person.alias}/admission`,'PUT',{active:person.admission!=='active'});setRestore(false);await load();
        },true)}>Підтвердити зміну</button>}
      </div>
      <div className="pilot-tasks">{Array.from(new Set(rows.map(row=>row.topic))).map(topic=>{
        const values=rows.filter(row=>row.topic===topic);
        const first=values[0];
        return <article className="pilot-card" key={topic}><h3>{first.position}. Тема {topic}</h3>
          {!first.full&&<p>{first.next_state?nextSteps[first.next_state]:person.withdrawn_at?'Участь припинено':person.admission!=='active'?'Допуск неактивний':'Очікує підтвердження участі'}{first.followup_due&&` · Контроль із ${adminDate(first.followup_due)}`}</p>}
          <p>Призначено {first.assigned} · Застосовано {first.actual||'—'}{first.review_reason&&` · ${reason[first.review_reason]??first.review_reason}`}</p>
          {first.full?<FullMeasurements topic={first.full}/>:<ul>{values.map(row=><li key={row.phase??'empty'}>{row.phase?`${phases[row.phase]} — ${row.correct??0}/${row.answered??0} · ${row.accuracy??'—'}% · ${row.seconds??0} с · ${row.finished_at?'завершено':'незавершено'}`:'Етапи ще не розпочато'}
            {row.phase==='review'&&` · Повторні помилки — ${row.repeated_errors??0}`}
            {row.elapsed_days!==null&&` · Інтервал — ${Number(row.elapsed_days).toFixed(2)} дн.`}</li>)}</ul>}
          {data?.behavior?.filter(stat=>stat.alias===person.alias&&stat.topic_code===topic&&
            (!stat.protocol_version||stat.protocol_version===data.protocol)).map(stat=><p key={stat.phase}>
            {phases[stat.phase]} · Події {stat.events} · Активний час {stat.active_ms===null?'—':`${Math.round(stat.active_ms/1000)} с`}
            {' · '}Пропуски {stat.skips} · Повернення назад {stat.backwards} · Пояснення {stat.explanations} · Ілюстрації {stat.images}
            {stat.hovers!==null&&` · Наведення ${stat.hovers}`}
          </p>)}
        </article>;
      })}</div>
      {data?.historical_items?.some(row=>row.alias===person.alias)&&<details className="pilot-card">
        <summary>Історія протоколу pilot-18-v1</summary>
        <ul>{data.historical_items.filter(row=>row.alias===person.alias).map(row=><li key={row.topic+row.phase}>
          Тема {row.topic} · {row.phase&&phases[row.phase]} · {row.correct??0}/{row.answered??0} · {row.finished_at?'завершено':'незавершено'}
        </li>)}</ul>
      </details>}
    </>}
  </section>;
}

function FullMeasurements({topic}: {topic:PilotFullTopic}){
  const time=(seconds:number|null|undefined)=>seconds==null?'—':`${Math.round(seconds)} с`;
  const score=(value:number|null)=>value===null?'—':`${value}%`;
  return <ul>
    <li>Тема · {topic.answered}/{topic.total} відповідей · {topic.correct} правильних · {score(topic.baseline_accuracy)} · {time(topic.baseline_seconds)}</li>
    {topic.review_total!==undefined&&<li>Повторення · {topic.review_answered}/{topic.review_total} відповідей · {score(topic.review_accuracy)}
      {' · '}{topic.repeated_errors} повторних помилок · {time(topic.review_seconds)}</li>}
    {!!topic.paired_questions&&<li>Зіставні запитання ({topic.paired_questions}) · {score(topic.matched_before_accuracy)} → {score(topic.matched_after_accuracy)}
      {' · '}{topic.matched_delta_pp} в. п.</li>}
  </ul>;
}
