import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import type { AccountAccess } from '../api';
import { accountCall } from '../accountApi';
import { studentNumber } from '../schoolAdmin';
import { AdminConfirmation } from './AdminConfirmation';
import { AdminPhraseField } from './AdminPhraseField';

type Action='revoke'|'archive'|'delete';
type Preview={items:{number:number;full_name:string;email:string|null;eligible?:boolean;reason?:string|null}[];count:number;blocked_count?:number;action:Action;phrase:string;token:string};
const labels={revoke:'Відкликати доступ',archive:'Архівувати',delete:'Видалити'};

export function AdminAccessActions({numbers,onNumbers,account,onAccount,onDone,selector:parentSelector,onSelector,archived=false,status='all',open:parentOpen,onOpen,pageSelection}:{numbers:number[];onNumbers:(numbers:number[])=>void;pageSelection?:ReactNode;
  account:AccountAccess;onAccount:(account:AccountAccess)=>void;onDone:()=>void;selector?:string;onSelector?:(value:string)=>void;archived?:boolean;status?:string;open?:boolean;onOpen?:(value:boolean)=>void}){
  const [localSelector,setLocalSelector]=useState(''),[preview,setPreview]=useState<Preview>(),[phrase,setPhrase]=useState('');
  const selector=parentSelector??localSelector;
  const setSelector=(value:string)=>{setLocalSelector(value);onSelector?.(value);};
  const [confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [snapshot,setSnapshot]=useState<{numbers:string;archived:boolean;status:string;selected_numbers?:number[]}>({numbers:'',archived,status});
  const [localOpen,setLocalOpen]=useState(false);const open=parentOpen??localOpen;
  const selectedKey=numbers.join(',');
  useEffect(()=>{setPreview(undefined);setConfirmed(false);setPhrase('');},[selectedKey,selector,archived,status]);
  async function prepare(action:Action){
    setBusy(true);setError('');setNotice('');setPreview(undefined);setConfirmed(false);setPhrase('');
    const value=[numbers.map(studentNumber).join(','),selector.trim()].filter(Boolean).join(',');
    const scope={numbers:/^[0-9]{1,3}$/.test(selector.trim())?selector.trim():value,archived,status,
      ...(/^[0-9]{1,3}$/.test(selector.trim())&&numbers.length?{selected_numbers:numbers}:{})};
    try {const result=await accountCall<Preview>('/admin/access-actions/preview','POST',{action,...scope});setSnapshot(scope);setPreview(result);}
    catch(failure){setError((failure as Error).message);}finally{setBusy(false);}
  }
  async function execute(){
    if(!preview)return;setBusy(true);setError('');
    try {const result=await accountCall<{affected_records:number}>('/admin/access-actions/execute','POST',{
      action:preview.action,...snapshot,token:preview.token,phrase,
    });setNotice('Готово. Оброблено записів: '+result.affected_records);setPreview(undefined);setSelector('');onNumbers([]);onDone();}
    catch(failure){setError((failure as Error).message);}finally{setBusy(false);}
  }
  return <section className="admin-access-actions" aria-label="Дії з доступами">
    <div className="admin-bulk-toolbar">{pageSelection}<button className="button secondary" type="button" disabled={busy} aria-expanded={open} aria-controls="admin-bulk-content" onClick={()=>{
      setLocalOpen(!open);onOpen?.(!open);setPreview(undefined);setConfirmed(false);
    }}>Масові дії{numbers.length?' · '+numbers.length:''}</button></div>
    {notice&&<p role="status">{notice}</p>}
    {open&&<div id="admin-bulk-content" className="admin-bulk-content">
    <div className="admin-fields admin-toolbar"><label>Номери записів або діапазони<input value={selector} disabled={busy} onChange={e=>{setSelector(e.target.value);setPreview(undefined);}} placeholder="0021, 0023, 0027-0030" maxLength={2000}/></label></div>
    <>
      <div className="admin-actions"><span>{preview?'Вибрано: '+preview.count:selector.trim()?'Вибір за номерами':'Вибрано: '+numbers.length}</span>
        {(Object.keys(labels) as Action[]).map(action=><button key={action} className="button secondary" disabled={busy||(!numbers.length&&!selector.trim())} onClick={()=>void prepare(action)}>{labels[action]}</button>)}
      </div>
    </>
    {error&&<p role="alert">{error}</p>}
    {preview&&<section className="admin-preview" aria-label="Попередній перегляд доступів">
      <h3>{labels[preview.action]} · {preview.count} записів</h3>
      <ul className="admin-preview-list">{preview.items.map(item=><li key={item.number}>{studentNumber(item.number)} · {item.full_name||'Без покупця'}{item.email?' · '+item.email:''}{item.reason&&<span className="admin-blocked-reason">{item.reason}</span>}</li>)}</ul>
      {!!preview.blocked_count&&<p role="alert">Непридатних записів: {preview.blocked_count}. Змініть вибір — операцію не буде виконано частково.</p>}
      {preview.count>0&&!preview.blocked_count&&<>
        {(!confirmed||!account.recent_confirmation)&&<AdminConfirmation account={account} onConfirmed={value=>{onAccount(value);setConfirmed(true);}}/>}
        <AdminPhraseField label="Перевірочна фраза доступів" expected={preview.phrase} value={phrase} onChange={setPhrase} disabled={busy} />
      </>}
      <div className="admin-actions"><button className="button secondary" disabled={busy} onClick={()=>setPreview(undefined)}>Скасувати</button>
        <button className="button danger" disabled={busy||!preview.count||!!preview.blocked_count||!confirmed||!account.recent_confirmation||phrase!==preview.phrase} onClick={()=>void execute()}>Виконати: {labels[preview.action]}</button></div>
    </section>}
    </div>}
  </section>;
}
