import { useEffect, useState } from 'react';
import { accountCall } from '../accountApi';
import { adminDate } from '../schoolAdmin';
import { duration } from '../theory';
import { Loading, Notice } from './Shared';
import { problemCategories } from './ProblemReport';

const statuses={new:'Нове',in_progress:'У роботі',resolved:'Виправлено',rejected:'Відхилено'} as const;
type Status=keyof typeof statuses;
type Person={first_name:string;last_name:string;middle_name?:string;email?:string|null};
type Report=Person&{
  id:string;number:number;account_id:string;kind:keyof typeof problemCategories;category:string;status:Status;
  revision:number;created_at:string;
  context:{label:string;href?:string;start?:number;mode?:string;run_type?:string};
};
type Detail=Report&{description:string;events:(Person&{status:Exclude<Status,'new'>|null;text:string;created_at:string})[]};
const categories:Record<string,string>=Object.assign({},...Object.values(problemCategories));
const groups={question:'Тести',theory:'Теорія',video:'Відеолекції',application:'Застосунок'};
const person=(row:Person)=>[row.first_name,row.last_name,row.middle_name].filter(Boolean).join(' ')||row.email||'—';
const material=(row:Report)=>row.context.label+(row.context.start!==undefined?' · '+duration(row.context.start):'');
const reportRoute='#admin/problems';

function navigate(hash:string){
  if(location.hash!==hash){history.pushState({},'',hash);window.dispatchEvent(new PopStateEvent('popstate'));}
}

export function AdminProblems({id,onUser}:{id?:string;onUser:(id:string)=>void}){
  const [search,setSearch]=useState('');
  const [category,setCategory]=useState('');
  const [status,setStatus]=useState('');
  const [offset,setOffset]=useState(0);
  const [rows,setRows]=useState<{items:Report[];has_more:boolean}>();
  const [error,setError]=useState('');
  const [revision,reload]=useState(0);
  useEffect(()=>{
    if(id)return;
    let active=true;
    setError('');
    const timer=window.setTimeout(()=>{
      setRows(undefined);
      const query=new URLSearchParams({q:search,category,offset:String(offset)});
      if(status)query.set('status',status);
      void accountCall<{items:Report[];has_more:boolean}>('/admin/problem-reports?'+query)
        .then(result=>{if(active)setRows(result);}).catch(e=>{if(active)setError(e.message);});
    },search?250:0);
    return()=>{active=false;window.clearTimeout(timer);};
  },[id,search,category,status,offset,revision]);
  if(id)return <AdminProblemCard key={id} id={id} onUser={onUser} onBack={()=>navigate(reportRoute)}/>;
  const columns=['№','Дата й час','Користувач','Тип проблеми','Матеріал','Статус'];
  return <section className="admin-card" aria-labelledby="admin-problems-heading">
    <h2 id="admin-problems-heading">Проблеми</h2>
    <div className="admin-fields admin-problem-filters">
      <label>Пошук<input type="search" value={search} maxLength={160} placeholder="№ звернення, ім’я або опис"
        onChange={e=>{setSearch(e.target.value);setOffset(0);}}/></label>
      <label>Тип проблеми<select aria-label="Тип проблеми" value={category} onChange={e=>{setCategory(e.target.value);setOffset(0);}}>
        <option value="">Усі типи</option>
        {Object.entries(problemCategories).map(([key,items])=><optgroup key={key} label={groups[key as keyof typeof groups]}>
          {Object.entries(items).map(([value,label])=><option key={value} value={value}>{label}</option>)}
        </optgroup>)}
      </select></label>
      <label>Статус<select aria-label="Статус" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0);}}>
        <option value="">Усі статуси</option>
        {Object.entries(statuses).map(([value,label])=><option key={value} value={value}>{label}</option>)}
      </select></label>
    </div>
    {error?<Notice retry={()=>reload(n=>n+1)}>{error}</Notice>:!rows?<Loading/>:rows.items.length?
      <div className="admin-table-wrap"><table className="admin-table" role="table">
        <thead role="rowgroup"><tr role="row">{columns.map(column=><th key={column} scope="col" role="columnheader">{column}</th>)}</tr></thead>
        <tbody role="rowgroup">{rows.items.map(row=>{
          const cells=[
            <a href={reportRoute+'/'+row.id}>№ {row.number}</a>,adminDate(row.created_at),
            <button type="button" className="text-button" onClick={()=>onUser(row.account_id)}>{person(row)}</button>,
            categories[row.category],material(row),statuses[row.status],
          ];
          return <tr key={row.id} role="row">{cells.map((cell,index)=><td key={index} data-label={columns[index]} role="cell">
            <span className="admin-mobile-label" aria-hidden="true">{columns[index]}</span>{cell}</td>)}</tr>;
        })}</tbody>
      </table></div>:<p className="admin-empty">Звернень не знайдено.</p>}
    {(offset>0||rows?.has_more)&&<div className="admin-actions admin-pagination">
      <button className="button secondary" type="button" disabled={!offset} onClick={()=>setOffset(offset-30)}>Назад</button>
      <button className="button secondary" type="button" disabled={!rows?.has_more} onClick={()=>setOffset(offset+30)}>Далі</button>
    </div>}
  </section>;
}

function AdminProblemCard({id,onUser,onBack}:{id:string;onUser:(id:string)=>void;onBack:()=>void}){
  const [row,setRow]=useState<Detail>();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [reason,setReason]=useState('');
  const [note,setNote]=useState('');
  const [revision,reload]=useState(0);
  const endpoint='/admin/problem-reports/'+id;
  useEffect(()=>{
    let active=true;setError('');
    void accountCall<Detail>(endpoint).then(result=>{if(active)setRow(result);}).catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[endpoint,revision]);
  async function update(status?:Exclude<Status,'new'>,text=''){
    if(!row||busy)return;
    setError('');setBusy(true);
    try{
      setRow(await accountCall<Detail>(endpoint,'PATCH',{revision:row.revision,status,text:text.trim()}));
      if(status==='rejected')setReason('');
      if(!status)setNote('');
    }catch(e){setError((e as Error).message);}
    finally{setBusy(false);}
  }
  return <section className="admin-card admin-problem-detail">
    <button type="button" className="back-link" onClick={onBack}>← До звернень</button>
    {error&&<Notice retry={()=>reload(n=>n+1)}>{error}</Notice>}
    {!row&&!error&&<Loading/>}
    {row&&<>
      <h2>Звернення № {row.number}</h2>
      <dl className="admin-problem-meta">
        <div><dt>Дата</dt><dd>{adminDate(row.created_at)}</dd></div>
        <div><dt>Користувач</dt><dd><button type="button" className="text-button"
          onClick={()=>onUser(row.account_id)}>{person(row)}</button>{row.email&&<small>{row.email}</small>}</dd></div>
        <div><dt>Тип проблеми</dt><dd>{categories[row.category]}</dd></div>
        <div><dt>Матеріал</dt><dd>{row.context.href?<a href={row.context.href} target="_blank" rel="noopener">{material(row)}</a>:material(row)}
          {row.context.mode&&<small>{row.context.mode==='exam'?'Тренувальний іспит':'Тестування'}</small>}</dd></div>
        <div><dt>Статус</dt><dd>{statuses[row.status]}</dd></div>
      </dl>
      <h3>Опис проблеми</h3><p className="admin-problem-description">{row.description}</p>
      {(row.status==='new'||row.status==='in_progress')&&<form className="admin-fields" onSubmit={e=>{e.preventDefault();void update('rejected',reason);}}>
        <div className="admin-actions">
          {row.status==='new'&&<button className="button secondary" type="button" disabled={busy} onClick={()=>void update('in_progress')}>Взяти в роботу</button>}
          <button className="button primary" type="button" disabled={busy} onClick={()=>void update('resolved')}>Позначити як виправлене</button>
        </div>
        <label>Причина відхилення<textarea value={reason} maxLength={2000} rows={2} onChange={e=>setReason(e.target.value)} required/></label>
        <button type="submit" className="button secondary" disabled={busy||!reason.trim()}>Відхилити</button>
      </form>}
      <form className="admin-fields admin-problem-note" onSubmit={e=>{e.preventDefault();void update(undefined,note);}}>
        <label>Внутрішня примітка<textarea value={note} maxLength={2000} rows={2} onChange={e=>setNote(e.target.value)} required/></label>
        <button type="submit" className="button secondary" disabled={busy||!note.trim()}>Додати примітку</button>
      </form>
      <h3>Історія</h3>
      <ol className="admin-problem-history">
        <li>{adminDate(row.created_at)} · {statuses.new}</li>
        {row.events.map((event,index)=><li key={index}>
          <strong>{event.status?statuses[event.status]:'Внутрішня примітка'}</strong> · {adminDate(event.created_at)} · {person(event)}
          {event.text&&<p className="admin-problem-description">{event.text}</p>}
        </li>)}
      </ol>
    </>}
  </section>;
}
