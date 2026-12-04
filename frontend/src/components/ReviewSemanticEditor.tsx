import {useEffect,useState} from 'react';
import type {AccountAccess} from '../api';
import {accountCall} from '../accountApi';
import {ruleLink} from '../theory';
import {AdminConfirmation} from './AdminConfirmation';
import {Notice} from './Shared';

const route='/review/mapping/semantic-groups';
const statuses={draft:'На перевірці',reviewed:'Зміст перевірено',withdrawn:'Відкликано'};
const relations={part_and_whole:'Частина й ціле',contrast:'Відмінність понять',participant_and_space:'Учасник і місце руху',
  general_and_specific:'Загальне й окреме правило',related_situations:'Споріднені ситуації'};
type Group={slug:string;revision:number;status:keyof typeof statuses;current:boolean;
  content:{title:string;relation:keyof typeof relations;rationale:string};
  members:{id:number|null;title:string;section:number;locator:string;current:boolean}[];
  history:{revision:number;status:keyof typeof statuses;reason:string;created_at:string}[]};

export function ReviewSemanticEditor({account,onAccount}:{
  account:AccountAccess;onAccount:(account:AccountAccess)=>void;
}){
  const [groups,setGroups]=useState<Group[]>();
  const [version,refresh]=useState(0);
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  const [notice,setNotice]=useState('');
  useEffect(()=>{
    let active=true;
    void accountCall<{groups:Group[]}>(route).then(result=>{if(active)setGroups(result.groups);})
      .catch(failure=>{if(active)setError((failure as Error).message);});
    return()=>{active=false;};
  },[version]);
  async function submit(task:()=>Promise<unknown>){
    setPending(true);setError('');setNotice('');
    try{await task();setNotice('Рішення збережено');refresh(value=>value+1);}
    catch(failure){setError((failure as Error).message);}
    finally{setPending(false);}
  }
  return <div className="review-thematic-editor">
    {groups?.map(group=><RuleGroup key={group.slug+'-'+group.revision} group={group}
      enabled={!pending&&!!account.recent_confirmation} onSave={(reason,content_checked)=>submit(()=>
        accountCall(route+'/'+group.slug,'PUT',{revision:group.revision,
          status:group.status==='reviewed'?'withdrawn':'reviewed',reason,content_checked}))}/>)}
    {!groups&&!error&&<p>Завантажуємо групи…</p>}
    <details className="review-mapping-subsection"><summary>Запропонувати групу</summary>
      <form className="admin-fields review-thematic-form" onSubmit={event=>{
        event.preventDefault();
        const data=new FormData(event.currentTarget);
        void submit(()=>accountCall(route,'POST',{
          slug:data.get('slug'),title:data.get('title'),relation:data.get('relation'),rationale:data.get('rationale'),
          rule_ids:String(data.get('rules')).trim().split(/\s*[,\s]\s*/).map(Number),
        }));
      }}>
        <label>Короткий ідентифікатор<input name="slug" required pattern={'[a-z0-9][a-z0-9\\-]{2,79}'}/></label>
        <label>Назва<input name="title" required minLength={3} maxLength={150}/></label>
        <label>Зв’язок між правилами<select name="relation">
          {Object.entries(relations).map(([key,title])=><option key={key} value={key}>{title}</option>)}
        </select></label>
        <label>ID правил у порядку вивчення<input name="rules" required placeholder="ID через кому"/></label>
        <label>Змістове обґрунтування<textarea name="rationale" required minLength={12} maxLength={1500} rows={3}/></label>
        <button className="button primary" disabled={pending||!account.recent_confirmation}>Зберегти пропозицію</button>
      </form>
    </details>
    {!account.recent_confirmation&&<AdminConfirmation account={account} onConfirmed={onAccount}/>}
    {error&&<Notice>{error}</Notice>}{notice&&<p role="status">{notice}</p>}
  </div>;
}

function RuleGroup({group,enabled,onSave}:{group:Group;enabled:boolean;onSave:(reason:string,checked:boolean)=>Promise<void>}){
  const [reason,setReason]=useState('');
  const [checked,setChecked]=useState(false);
  const reviewing=group.status!=='reviewed';
  return <details className="review-mapping-subsection">
    <summary>{group.content.title} · {statuses[group.status]}</summary>
    <p>{relations[group.content.relation]} · Версія {group.revision}</p>
    <p>{group.content.rationale}</p>
    <ol>{group.members.map(rule=><li key={rule.locator}>
      {rule.id?<a href={ruleLink(rule.section,rule.locator)} target="_blank" rel="noreferrer">{rule.title}</a>:rule.title}
      {rule.id&&` · ID ${rule.id}`}{!rule.current&&' · Потрібно повторно звірити чинну редакцію'}
    </li>)}</ol>
    <details><summary>Редакційна історія</summary><ul>{group.history.map(item=><li key={item.revision}>
      {statuses[item.status]} · {new Date(item.created_at).toLocaleDateString('uk-UA')} · {item.reason}
    </li>)}</ul></details>
    <form className="admin-fields review-thematic-form" onSubmit={event=>{event.preventDefault();void onSave(reason,checked);}}>
      <label>Обґрунтування рішення<textarea value={reason} onChange={event=>setReason(event.target.value)}
        required minLength={12} maxLength={1500} rows={2}/></label>
      {reviewing&&<label className="review-mapping-attest"><input type="checkbox" checked={checked}
        onChange={event=>setChecked(event.target.checked)}/><span>Звірено правила, навчальну мету і відмінності понять.</span></label>}
      <button className="button secondary" disabled={!enabled||reason.trim().length<12||reviewing&&(!checked||!group.current)}>
        {reviewing?'Підтвердити групу':'Відкликати групу'}
      </button>
    </form>
  </details>;
}
