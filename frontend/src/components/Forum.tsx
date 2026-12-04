import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { ChevronRight, CirclePlay, ExternalLink, Pin, Search } from 'lucide-react';
import { accountCall } from '../accountApi';
import { ApiError } from '../api';
import { forumStatus } from '../forum';
import type { ForumPage, ForumSummary, ForumTopic } from '../forum';
import { Loading, Notice } from './Shared';
import { SchoolContacts } from './SchoolPurchase';
import '../forum.css';

const forumRoot='#parameters/forum';
const views=[['faq','Часті запитання'],['published','Запитання користувачів'],['mine','Мої запитання']] as const;
type View=typeof views[number][0];

function ForumList({view,label,query,active}: {view:View;label:string;query:string;active:boolean}) {
  const [result,setResult]=useState<{query:string;items:ForumSummary[];has_more:boolean}>();
  const [loading,setLoading]=useState(true),[error,setError]=useState('');
  const [offset,setOffset]=useState(0),[retry,setRetry]=useState(0);
  useEffect(()=>{
    if(!active)return;
    let current=true;
    setLoading(true);setError('');
    const timer=window.setTimeout(()=>{
      void accountCall<ForumPage>('/forum?'+new URLSearchParams({view,q:query,offset:String(offset)})).then(page=>{
        if(current)setResult(previous=>({...page,query,items:offset&&previous?.query===query?[...previous.items.slice(0,offset),...page.items]:page.items}));
      }).catch(e=>{if(current)setError(e.message);}).finally(()=>{if(current)setLoading(false);});
    },query?200:0);
    return ()=>{current=false;window.clearTimeout(timer);};
  },[active,view,query,offset,retry]);
  const data=result?.query===query?result:undefined;
  return <section className="forum-panel" aria-labelledby={'forum-'+view}>
    <h2 id={'forum-'+view}>{label}</h2>
    {data?.items.length ? <ul className="forum-list">{data.items.map(item=><li key={item.id}>
      <a href={forumRoot+'/'+item.id} className="forum-row">
        {item.pinned&&<Pin size={16} aria-label="Закріплено" role="img"/>}
        <span><strong>{item.title}</strong>{view==='mine'&&<small>{forumStatus[item.status]}</small>}</span><ChevronRight size={18} aria-hidden="true"/>
      </a>
    </li>)}</ul>:!loading&&!error&&<p className="cabinet-muted">{query?'За цим запитом нічого не знайдено.':view==='mine'?'Ви ще не надсилали запитань.':'Запитань поки немає.'}</p>}
    {loading&&<Loading text="Завантажуємо запитання…"/>}
    {error&&<Notice retry={()=>setRetry(value=>value+1)}>{error}</Notice>}
    {data?.has_more&&!loading&&!error&&<button className="text-button" onClick={()=>setOffset(data.items.length)}>Показати ще</button>}
  </section>;
}

function answerLinks(text:string){
  const parts:ReactNode[]=[];
  let end=0;
  for(const match of text.matchAll(/\[([^\]\n]+)\]\(#parameters\/forum\/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\)/gi)){
    const [full,label,id]=match;
    parts.push(text.slice(end,match.index),<a key={match.index} className="forum-inline-link" href={forumRoot+'/'+id}>{label}</a>);
    end=match.index+full.length;
  }
  parts.push(text.slice(end));
  return parts;
}

function AnswerText({text}:{text:string}){
  return <div className="forum-answer">{text.split(/\n\s*\n/).map((paragraph,index)=>{
    const lines=paragraph.split('\n');
    return lines.every(line=>/^\d+\. /.test(line))
      ? <ol key={index}>{lines.map((line,i)=><li key={i}>{answerLinks(line.replace(/^\d+\. /,''))}</li>)}</ol>
      : <p key={index}>{answerLinks(paragraph)}</p>;
  })}</div>;
}

function TopicAnswer({id}:{id:string}){
  const [topic,setTopic]=useState<ForumTopic>(),[error,setError]=useState(''),[retry,setRetry]=useState(0);
  const [notFound,setNotFound]=useState(false);
  useEffect(()=>{
    let current=true;setTopic(undefined);setError('');setNotFound(false);
    void accountCall<ForumTopic>('/forum/'+encodeURIComponent(id)).then(row=>{if(current)setTopic(row);})
      .catch(e=>{if(current){if(e instanceof ApiError&&e.status===404)setNotFound(true);else setError(e.message);}});
    return ()=>{current=false;};
  },[id,retry]);
  if(notFound)return <p className="forum-panel" role="status">Запитання не знайдено.</p>;
  if(error)return <Notice retry={()=>setRetry(value=>value+1)}>{error}</Notice>;
  if(!topic)return <Loading text="Завантажуємо відповідь…"/>;
  return <article className="forum-panel forum-article">
    <h2>{topic.title}</h2>
    {topic.own&&<p className="cabinet-muted">{forumStatus[topic.status]}</p>}
    {topic.question&&<p className="forum-question">{topic.question}</p>}
    {topic.answer&&<>{topic.kind==='question'&&<h3>Відповідь автошколи</h3>}<AnswerText text={topic.answer}/></>}
    {topic.rejection_reason&&<p>Причина відхилення: {topic.rejection_reason}</p>}
    <div className="forum-links">{topic.sources.map(source=><a key={source.url+source.label}
      className={source.url==='https://eqn.hsc.gov.ua/'?'button primary':'text-button'} href={source.url} target="_blank" rel="noopener noreferrer">
      {source.label}<ExternalLink size={16} aria-hidden="true"/></a>)}
    {topic.video_url&&<a className="text-button" href={topic.video_url} target="_blank" rel="noopener noreferrer"><CirclePlay size={18} aria-hidden="true"/> Відеоінструкція</a>}</div>
  </article>;
}

function AskQuestion({onSent}:{onSent:(id:string)=>void}){
  const [title,setTitle]=useState(''),[question,setQuestion]=useState(''),[consent,setConsent]=useState(false);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function submit(){
    if(busy)return;
    setBusy(true);setError('');
    try {const row=await accountCall<ForumSummary>('/forum','POST',{title,question,consent});onSent(row.id);}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="forum-panel" aria-labelledby="forum-ask-heading">
    <h2 id="forum-ask-heading">Поставити запитання</h2>
    <form className="forum-fields" onSubmit={e=>{e.preventDefault();void submit();}}>
      <label>Тема<input value={title} onChange={e=>setTitle(e.target.value)} minLength={5} maxLength={140} required disabled={busy}/></label>
      <label>Текст запитання<textarea value={question} onChange={e=>setQuestion(e.target.value)} minLength={12} maxLength={3000} required rows={5} disabled={busy}/></label>
      <p className="cabinet-muted">Залиште поза текстом імена, контактні дані й номери документів.</p>
      <label className="forum-checkbox"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)} required disabled={busy}/>
        Після схвалення інші користувачі можуть побачити текст мого запитання.</label>
      {error&&<p role="alert">{error}</p>}
      <button className="button primary" disabled={busy||!consent}>{busy?'Надсилаємо…':'Надіслати запитання'}</button>
    </form>
  </section>;
}

export function Forum({route,onTopic}:{route:string;onTopic:(id:string)=>void}){
  const [query,setQuery]=useState('');
  const list=!route;
  return <>
    <div hidden={!list}>
      <p className="cabinet-muted">Відповіді на часті запитання та допомога автошколи</p>
      <div className="forum-toolbar">
        <label className="forum-search"><Search size={20} aria-hidden="true"/><input aria-label="Пошук запитань" type="search"
          placeholder="Пошук запитань" value={query} onChange={e=>setQuery(e.target.value)} maxLength={140}/></label>
        <a className="button primary" href={forumRoot+'/ask'}>Поставити запитання</a>
      </div>
      <div className="forum-grid">{views.map(([view,label])=><ForumList key={view+':'+query.trim()} view={view} label={label} query={query.trim()} active={list}/>)}
        <div className="forum-panel"><h2 id="forum-contacts">Зв’язатися з автошколою</h2><SchoolContacts labelledBy="forum-contacts"/></div>
      </div>
    </div>
    {route==='ask'?<AskQuestion onSent={onTopic}/>:route&&<TopicAnswer key={route} id={route}/>}
  </>;
}
