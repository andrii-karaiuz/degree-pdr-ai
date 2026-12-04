import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { ArrowLeft, Bell, BookOpen, Check, ExternalLink, Flame, Megaphone, MessageSquare, Shield, Trash2, Trophy } from 'lucide-react';
import { accountCall } from '../accountApi';
import { fetchNotices, noticeLocation } from '../notifications';
import type { AccountNotice, NoticeCategory, NoticePage } from '../notifications';
import { AnnouncementForm } from './AnnouncementForm';
import { Loading, Notice } from './Shared';

const channelName='pdr:notifications';
const icons={
  learning:Flame, achievement:Trophy, forum:MessageSquare, security:Shield, account:Shield,
  admin:Shield, news:Megaphone, materials:BookOpen, update:Bell, promotion:Megaphone,
} satisfies Record<NoticeCategory,typeof Bell>;
const dates = new Intl.DateTimeFormat('uk-UA',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});

export function useNotifications(enabled:boolean, accountId?:string) {
  const [page,setPage]=useState<NoticePage>();
  const [error,setError]=useState('');
  const [revision,setRevision]=useState(0);
  const [busy,setBusy]=useState(false);
  const latest=useRef(0);
  const marker=useRef<string|undefined>(undefined);
  const channel=useRef<BroadcastChannel|null>(null);
  const refresh=useCallback(async ()=>{
    if (!enabled) return;
    const version=++latest.current;
    try {
      const data=await fetchNotices({limit:5});
      if (version===latest.current) {
        const next=`${data.updated_at??''}:${data.unread_count}`;
        if(marker.current!==undefined&&marker.current!==next)setRevision(value=>value+1);
        marker.current=next;
        setPage(data);setError('');
      }
    } catch (failure) {
      if (version===latest.current) setError((failure as Error).message);
    }
  },[enabled,accountId]);
  useEffect(()=>{
    marker.current=undefined;setPage(undefined);setError('');
    if (!enabled) return;
    const wake=()=>{if(document.visibilityState==='visible')void refresh();};
    if (typeof BroadcastChannel!=='undefined') {
      channel.current=new BroadcastChannel(channelName);
      channel.current.onmessage=()=>void refresh();
    }
    void refresh();
    const timer=window.setInterval(wake,30_000);
    window.addEventListener('focus',wake);
    document.addEventListener('visibilitychange',wake);
    return ()=>{
      latest.current++;window.clearInterval(timer);
      window.removeEventListener('focus',wake);
      document.removeEventListener('visibilitychange',wake);
      channel.current?.close();channel.current=null;
    };
  },[enabled,refresh]);
  async function change(path:string, method='POST') {
    if (busy) return;
    setBusy(true);setError('');
    try {
      await accountCall(path,method);
      channel.current?.postMessage('refresh');
      await refresh();
    } catch (failure) {setError((failure as Error).message);}
    finally {setBusy(false);}
  }
  return {page,error,revision,busy,refresh,
    readAll:()=>change('/notifications/read'),
    read:(item:AccountNotice)=>{if (!item.read_at) void change('/notifications/'+item.id+'/read');},
    dismiss:(item:AccountNotice)=>change('/notifications/'+item.id,'DELETE'),
  };
}

export type Notifications = ReturnType<typeof useNotifications>;

function NotificationRows({items,notices,history=false,onNavigate}:{items:AccountNotice[];notices:Notifications;history?:boolean;onNavigate?:()=>void}) {
  return <ul className="notification-list">{items.map(item=>{
    const Icon=icons[item.category]??Bell;
    const link=noticeLocation(item.href);
    const unread=!item.read_at;
    const summary=<><Icon className="notification-symbol" size={19} strokeWidth={1.8} aria-hidden="true"/>
      <span className="notification-copy">
        <strong>{item.title}</strong><span>{item.body}</span>
        <time dateTime={item.created_at}>{dates.format(new Date(item.created_at))}</time>
      </span>
      {unread&&<span className="notification-dot"><span className="sr-only">Непрочитане</span></span>}
      {link?.external&&<ExternalLink size={15} aria-hidden="true"/>}</>;
    return <li key={item.id} className="notification-row">
      {link?<a className="notification-entry" href={link.href} target={link.external?'_blank':undefined}
        rel={link.external?'noopener noreferrer':undefined} onClick={()=>{notices.read(item);onNavigate?.();}}>{summary}</a>:
        <div className="notification-entry">{summary}</div>}
      {((unread&&(history||!link))||(history&&item.dismissible))&&<div className="notification-row-actions">
        {unread&&(history||!link)&&<button type="button" className="notification-icon-button" aria-label={'Позначити як прочитане: '+item.title}
          title="Позначити як прочитане" disabled={notices.busy} onClick={()=>notices.read(item)}><Check size={17}/></button>}
        {history&&item.dismissible&&<button type="button" className="notification-icon-button" aria-label={'Видалити: '+item.title}
          title="Видалити" disabled={notices.busy} onClick={()=>void notices.dismiss(item)}><Trash2 size={16}/></button>}
      </div>}
    </li>;
  })}</ul>;
}

function ReadAll({notices}:{notices:Notifications}) {
  return <button type="button" className="text-button notification-read-all"
    disabled={notices.busy||!notices.page?.unread_count}
    onClick={()=>void notices.readAll()}>Позначити все як прочитане</button>;
}

export function NotificationBell({notices}:{notices:Notifications}) {
  const [open,setOpen]=useState(false);
  const root=useRef<HTMLDivElement>(null);
  const bell=useRef<HTMLButtonElement>(null);
  const close=()=>setOpen(false);
  useEffect(()=>{
    if (!open) return;
    function outside(event:PointerEvent){if(event.target instanceof Node&&!root.current?.contains(event.target))close();}
    function escape(event:KeyboardEvent){if(event.key==='Escape'){close();bell.current?.focus();}}
    function navigate(){close();}
    document.addEventListener('pointerdown',outside);
    document.addEventListener('keydown',escape);
    window.addEventListener('hashchange',navigate);window.addEventListener('popstate',navigate);
    return ()=>{
      document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);
      window.removeEventListener('hashchange',navigate);window.removeEventListener('popstate',navigate);
    };
  },[open]);
  const hasUnread=(notices.page?.unread_count??0)>0;
  return <div ref={root} className="notification-anchor">
    <button type="button" ref={bell} className="notification-bell" aria-expanded={open}
      aria-controls="notification-popover" aria-label="Сповіщення"
      aria-description={hasUnread?'Є непрочитані сповіщення':undefined}
      onClick={()=>{if(!open)void notices.refresh();setOpen(!open);}}>
      <Bell size={22} strokeWidth={1.75} aria-hidden="true"/>
      {hasUnread&&<span className="notification-unread-dot" aria-hidden="true"/>}
    </button>
    {open&&<section id="notification-popover" className="notification-popover" aria-label="Останні сповіщення">
      <div className="notification-panel-heading"><h2>Сповіщення</h2><ReadAll notices={notices}/></div>
      {notices.error&&<Notice retry={()=>void notices.refresh()}>{notices.error}</Notice>}
      {!notices.page&&!notices.error&&<Loading text="Завантажуємо сповіщення…"/>}
      {notices.page?.items.length?<NotificationRows items={notices.page.items} notices={notices} onNavigate={close}/>:
        notices.page&&<p className="notification-empty">Сповіщень поки немає.</p>}
      <a className="notification-history-link" href="#notifications" onClick={close}>Усі сповіщення</a>
    </section>}
  </div>;
}

export function NotificationHistory({notices,admin}:{notices:Notifications;admin:boolean}) {
  const [onlyUnread,setOnlyUnread]=useState(false);
  const [result,setResult]=useState<NoticePage>();
  const [busy,setBusy]=useState(true);
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  const generation=useRef(0);
  useEffect(()=>{
    const request=++generation.current;
    setBusy(true);setError('');setResult(undefined);
    void fetchNotices({unread:onlyUnread}).then(data=>{if(request===generation.current)setResult(data);})
      .catch(failure=>{if(request===generation.current)setError(failure.message);})
      .finally(()=>{if(request===generation.current)setBusy(false);});
    return ()=>{generation.current++;};
  },[onlyUnread,notices.revision,retry]);
  async function more() {
    if (!result?.next||busy) return;
    const request=++generation.current;
    setBusy(true);setError('');
    try {
      const next=await fetchNotices({unread:onlyUnread,before:result.next});
      if (request===generation.current) setResult({...next,items:[...result.items,...next.items]});
    } catch (failure) {
      if (request===generation.current) setError((failure as Error).message);
    } finally {if(request===generation.current)setBusy(false);}
  }
  let content:ReactNode;
  if (result?.items.length) content=<NotificationRows items={result.items} notices={notices} history/>;
  else if (!busy&&result) content=<p className="notification-empty">{onlyUnread?'Непрочитаних сповіщень немає.':'Сповіщень поки немає.'}</p>;
  return <section className="notification-center" data-screen="notifications">
    <a className="back-link" href="#parameters"><ArrowLeft size={16} aria-hidden="true"/> До кабінету</a>
    <h1>Сповіщення</h1>
    {admin&&<AnnouncementForm onPublished={()=>{void notices.refresh();setRetry(value=>value+1);}}/>}
    <div className="notification-toolbar">
      <div className="notification-filters" aria-label="Фільтр сповіщень">
        <button type="button" aria-pressed={!onlyUnread} onClick={()=>setOnlyUnread(false)}>Усі</button>
        <button type="button" aria-pressed={onlyUnread} onClick={()=>setOnlyUnread(true)}>Непрочитані</button>
      </div>
      <ReadAll notices={notices}/>
    </div>
    {error&&<Notice retry={()=>setRetry(value=>value+1)}>{error}</Notice>}
    {notices.error&&<Notice retry={()=>void notices.refresh()}>{notices.error}</Notice>}
    {content}
    {busy&&<Loading text="Завантажуємо сповіщення…"/>}
    {result?.next&&!busy&&<button type="button" className="button secondary notification-more" onClick={()=>void more()}>Показати ще</button>}
  </section>;
}
