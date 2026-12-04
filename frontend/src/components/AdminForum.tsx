import { useEffect, useRef, useState } from 'react';
import { accountCall } from '../accountApi';
import { forumStatus } from '../forum';
import type { AdminTopic, ForumPage, ForumSource, ForumStatus, ForumSummary } from '../forum';
import { adminDate } from '../schoolAdmin';
import { Loading, Notice } from './Shared';
import '../forum.css';

const questionStates=['new','waiting','answered','published','hidden','rejected'] as const;
const faqStates=['draft','published'] as const;
type QueueItem=ForumSummary&{created_at:string};
const emptyFaq={title:'',answer:'',sources:[] as ForumSource[],video_url:'',status:'draft',pinned:false,sort_order:100};

function FaqEditor({item,onSave}:{item?:AdminTopic;onSave:(item:AdminTopic)=>void}){
  const [draft,setDraft]=useState(item?{title:item.title,answer:item.answer,sources:item.sources,
    video_url:item.video_url||'',status:item.status,pinned:item.pinned,sort_order:item.sort_order}:emptyFaq);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  function patch(fields:Partial<typeof draft>){setDraft(value=>({...value,...fields}));}
  function changeSource(index:number,fields:Partial<ForumSource>){
    patch({sources:draft.sources.map((source,i)=>i===index?{...source,...fields}:source)});
  }
  async function save(){
    setBusy(true);setError('');
    try {
      const path='/admin/forum/faq'+(item?'/'+item.id:'');
      const result=await accountCall<AdminTopic>(path,item?'PATCH':'POST',
        {...draft,video_url:draft.video_url||null,...(item?{revision:item.revision}:{})});
      onSave(result);
    } catch (e){setError((e as Error).message);} finally {setBusy(false);}
  }
  return <form className="forum-fields" onSubmit={e=>{e.preventDefault();void save();}}>
    <label>Назва запитання<input value={draft.title} onChange={e=>patch({title:e.target.value})} minLength={5} maxLength={140} required/></label>
    <label>Текст відповіді<textarea rows={8} value={draft.answer} onChange={e=>patch({answer:e.target.value})} minLength={3} maxLength={12000} required/></label>
    <h3>Офіційні джерела</h3>
    {draft.sources.map((source,index)=><div className="forum-source" key={index}>
      <label>Назва джерела<input value={source.label} onChange={e=>changeSource(index,{label:e.target.value})} required minLength={2} maxLength={120}/></label>
      <label>Посилання<input type="url" value={source.url} onChange={e=>changeSource(index,{url:e.target.value})} required maxLength={600}/></label>
      <button type="button" className="button danger" onClick={()=>patch({sources:draft.sources.filter((_,i)=>i!==index)})}>Прибрати</button>
    </div>)}
    {draft.sources.length<8&&<button type="button" className="button secondary" onClick={()=>patch({sources:[...draft.sources,{label:'',url:''}]})}>Додати джерело</button>}
    <label>Відеопосилання<input type="url" value={draft.video_url} onChange={e=>patch({video_url:e.target.value})} maxLength={600}/></label>
    <label>Порядок показу<input type="number" min={0} max={100000} required value={draft.sort_order} onChange={e=>patch({sort_order:e.target.valueAsNumber})}/></label>
    <label>Стан публікації<select value={draft.status} onChange={e=>patch({status:e.target.value})}>{faqStates.map(status=><option key={status} value={status}>{forumStatus[status]}</option>)}</select></label>
    <label className="forum-checkbox"><input type="checkbox" checked={draft.pinned} onChange={e=>patch({pinned:e.target.checked})}/>Закріпити</label>
    {error&&<p role="alert">{error}</p>}
    <button className="button primary" disabled={busy}>{busy?'Зберігаємо…':'Зберегти матеріал'}</button>
  </form>;
}

function QuestionEditor({item,onSave,onUser}:{item:AdminTopic;onSave:(item:AdminTopic)=>void;onUser:(id:string)=>void}){
  const [answer,setAnswer]=useState(item.answer),[reason,setReason]=useState(item.rejection_reason||'');
  const [status,setStatus]=useState<ForumStatus>(item.status==='new'?'waiting':item.status);
  const [pinned,setPinned]=useState(item.pinned),[reviewed,setReviewed]=useState(false);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function save(){
    setBusy(true);setError('');
    try {onSave(await accountCall<AdminTopic>('/admin/forum/questions/'+item.id,'PATCH',{
      revision:item.revision,status,answer,pinned,rejection_reason:reason,privacy_reviewed:reviewed,
    }));} catch(e){setError((e as Error).message);} finally{setBusy(false);}
  }
  return <>
    <p className="admin-hint">{forumStatus[item.status]} · Створено {adminDate(item.created_at)}</p>
    <div className="admin-actions">
      {item.author_id&&<button className="text-button" onClick={()=>onUser(item.author_id!)}>Відкрити акаунт автора</button>}
      {item.updated_by&&<button className="text-button" onClick={()=>onUser(item.updated_by!)}>Відкрити акаунт модератора</button>}
    </div>
    <p className="admin-forum-question">{item.question}</p>
    <form className="forum-fields" onSubmit={e=>{e.preventDefault();void save();}}>
      <label>Відповідь автошколи<textarea value={answer} maxLength={12000} rows={6}
        required={status==='answered'||status==='published'} onChange={e=>{setAnswer(e.target.value);setReviewed(false);}}/></label>
      <label>Рішення<select value={status} onChange={e=>setStatus(e.target.value as ForumStatus)}>
        {questionStates.filter(value=>value!=='new').map(value=><option key={value} value={value}>{forumStatus[value]}</option>)}
      </select></label>
      {status==='rejected'&&<label>Причина відхилення<textarea value={reason} onChange={e=>setReason(e.target.value)} rows={3} minLength={3} maxLength={500} required/></label>}
      {status==='published'&&<label className="forum-checkbox"><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)} required/>
        Перевірено, що запитання й відповідь не містять особистих даних.</label>}
      <label className="forum-checkbox"><input type="checkbox" checked={pinned} onChange={e=>setPinned(e.target.checked)}/>Закріпити</label>
      {error&&<p role="alert">{error}</p>}
      <button className={status==='hidden'||status==='rejected'?'button danger':'button primary'} disabled={busy||status==='published'&&!reviewed}>
        {busy?'Зберігаємо…':'Зберегти рішення'}</button>
    </form>
  </>;
}

export function AdminForum({onUser,focus}:{onUser:(id:string)=>void;focus?:{id:string;version:number}}){
  const [kind,setKind]=useState<'faq'|'question'>('question'),[status,setStatus]=useState('all');
  const [search,setSearch]=useState(''),[query,setQuery]=useState('');
  const [selection,setSelection]=useState<string>(),[item,setItem]=useState<AdminTopic>();
  const [offset,setOffset]=useState(0),[listRevision,setListRevision]=useState(0),[list,setList]=useState<ForumPage<QueueItem>>();
  const [notice,setNotice]=useState(''),[listError,setListError]=useState('');
  const [detailError,setDetailError]=useState(''),[detailRetry,setDetailRetry]=useState(0);
  const loadedItem=useRef<string|undefined>(undefined);
  useEffect(()=>{if(focus)select(focus.id);},[focus]);
  useEffect(()=>{
    const next=search.trim();
    if(next===query)return;
    const timer=window.setTimeout(()=>{setQuery(next);setOffset(0);},250);
    return ()=>window.clearTimeout(timer);
  },[search,query]);
  useEffect(()=>{
    let current=true;setListError('');setList(undefined);
    const params=new URLSearchParams({kind,status,offset:String(offset),q:query});
    void accountCall<ForumPage<QueueItem>>('/admin/forum?'+params).then(value=>{if(current)setList(value);})
      .catch(e=>{if(current)setListError(e.message);});
    return ()=>{current=false;};
  },[kind,status,offset,query,listRevision]);
  useEffect(()=>{
    if(!selection||selection==='create'||loadedItem.current===selection)return;
    let current=true;setDetailError('');
    void accountCall<AdminTopic>('/admin/forum/'+selection).then(value=>{
      if(current){loadedItem.current=value.id;setItem(value);}
    }).catch(e=>{if(current)setDetailError(e.message);});
    return ()=>{current=false;};
  },[selection,detailRetry]);
  function saved(value:AdminTopic){
    loadedItem.current=value.id;setSelection(value.id);setItem(value);
    setNotice('Зміни збережено.');setListRevision(value=>value+1);
  }
  function select(value?:string){
    loadedItem.current=undefined;setItem(undefined);setDetailError('');setNotice('');setSelection(value);
  }
  const activeItem=item?.id===selection?item:undefined;
  return <section aria-label="Керування форумом">
    {notice&&<p role="status">{notice}</p>}
    {selection?<><button className="text-button admin-back" onClick={()=>select()}>← До списку матеріалів форуму</button>
      {detailError?<Notice retry={()=>setDetailRetry(value=>value+1)}>{detailError}</Notice>:
        selection!=='create'&&!activeItem&&<Loading text="Завантажуємо матеріал…"/>}
      {selection==='create'?<FaqEditor onSave={saved}/>:activeItem&&<>
        <h3>{activeItem.title}</h3><p className="admin-hint">Оновлено {adminDate(activeItem.updated_at)}</p>
        {activeItem.kind==='faq'?<FaqEditor key={activeItem.revision} item={activeItem} onSave={saved}/>:
          <QuestionEditor key={activeItem.revision} item={activeItem} onSave={saved} onUser={onUser}/>}
      </>}
    </>:<>
      <div className="admin-fields admin-toolbar admin-forum-controls">
        <label>Пошук матеріалів<input type="search" value={search} maxLength={140} onChange={e=>setSearch(e.target.value)}/></label>
        <label>Матеріали<select aria-label="Матеріали" value={kind} onChange={e=>{setKind(e.target.value as typeof kind);setStatus('all');setOffset(0);}}>
          <option value="question">Запитання користувачів</option><option value="faq">Часті запитання</option>
        </select></label>
        <label>Статус<select aria-label="Статус" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0);}}><option value="all">Усі</option>
          {(kind==='faq'?faqStates:questionStates).map(value=><option key={value} value={value}>{forumStatus[value]}</option>)}
        </select></label>
        {kind==='faq'&&<button className="button primary" onClick={()=>select('create')}>Додати матеріал</button>}
        <button className="button secondary" disabled={!list&&!listError} onClick={()=>setListRevision(value=>value+1)}>Оновити</button>
      </div>
      {listError?<Notice retry={()=>setListRevision(value=>value+1)}>{listError}</Notice>:!list&&<Loading text="Завантажуємо матеріали…"/>}
      {list?.items.length?<ul className="admin-forum-list">{list.items.map(row=><li key={row.id}>
        <button className="text-button" onClick={()=>select(row.id)}>{row.title}</button>
        <small>{forumStatus[row.status]} · {adminDate(row.created_at)}{row.pinned?' · Закріплено':''}</small>
      </li>)}</ul>:list&&<p className="admin-empty">За цими умовами записів немає.</p>}
      {(offset>0||list?.has_more)&&<div className="admin-actions admin-pagination">
        <button className="button secondary" disabled={!offset||!list} onClick={()=>setOffset(value=>value-25)}>Попередня</button>
        <span>{offset/25+1}</span>
        <button className="button secondary" disabled={!list?.has_more} onClick={()=>setOffset(value=>value+25)}>Наступна</button>
      </div>}
    </>}
  </section>;
}
