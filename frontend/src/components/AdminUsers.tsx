import { useEffect, useRef, useState } from 'react';
import { Check, CircleHelp, FileText } from 'lucide-react';
import { accountCall } from '../accountApi';
import type { AccountAccess, NameField } from '../api';
import { adminDate, studentNumber } from '../schoolAdmin';
import { AccessPagination } from './AccessPagination';
import { AdminConfirmation } from './AdminConfirmation';
import { AdminGrantPro } from './AdminGrantPro';
import { AdminReviewPreview } from './AdminReviewPreview';
import { AdminLearningAnalytics } from './AdminLearningAnalytics';
import { AdminTableRow } from './AdminTableRow';

type PublicName={source:'name'|NameField;value:string;status:'approved'|'pending'|'rejected';reason:string;requires_change:boolean;updated_at:string;changed_at?:string};
type Activation={code:string|null;code_id:string|null;student_number:number|null;activated_at:string|null;method:'self'|'admin'|'liqpay'|null;revoked_at?:string|null};
export type User={id:string;user_number:number;full_name:string;nickname:string;email:string|null;phone:string;email_verified:boolean;phone_verified:boolean;
  position:number|null;points:number;unique_questions:number;perfect_topics:number;passed_exams:number;
  access:'basic'|'pro'|'admin';created_at:string;last_login_at:string|null;school_until:string|null;
  leaderboard_mode:'hidden'|'name'|'nickname';status:'active'|'blocked'|'deleted';blocked_until:string|null;
  ranking_hidden_until:string|null;is_test:boolean;device_count:number;student_number:number|null;login_locked?:boolean;
  moderation_status?:PublicName['status']|null;
  public_names?:PublicName[];pro_codes?:{id:string;student_number:number;code?:string|null;redeemed_at:string;revoked_at:string|null}[];
  pro_activation?:Activation|null;activation_history?:Activation[];
  device_denials?:{created_at:string;reason:string}[];
  rating_events?:{kind:'question'|'perfect_topic'|'passed_exam';subject:string;points:number;source_run:string;earned_at:string}[]};
const accessLabels={basic:'Базовий',pro:'PRO',admin:'Адміністратор'};
const statusLabels={active:'Активний',blocked:'Заблокований',deleted:'Видалений'};
const privacyLabels={name:'Ім’я та прізвище',nickname:'Псевдонім',hidden:'Не бере участі'};
const reviewLabels={approved:'Схвалено',pending:'Очікує перевірки',rejected:'Відхилено'};
const nameLabels={name:'Публічне ім’я',first_name:'Ім’я',last_name:'Прізвище',middle_name:'По батькові',nickname:'Псевдонім'};
const eventLabels={question:'Запитання',perfect_topic:'Ідеальна тема',passed_exam:'Успішний іспит'};
const userNumber=(number:number|null|undefined)=>Number.isSafeInteger(number)&&Number(number)>0?String(number).padStart(5,'0'):null;

function Contact({value,verified}:{value:string|null;verified:boolean}){
  return <span className="admin-user-contact">{value||'—'}{value&&(verified?
    <span className="admin-contact-ok" title="Підтверджено" role="img" aria-label="Підтверджено"><Check size={14}/></span>:
    <span className="admin-contact-pending" title="Не підтверджено" role="img" aria-label="Не підтверджено"><CircleHelp size={14}/></span>)}</span>;
}

type Props={account:AccountAccess;onAccount:(value:AccountAccess)=>void;moderation:boolean;
  onAccess?:(number:number)=>void;onDevices?:(id:string)=>void;focus?:{id:string;version:number};
  onRecordsChanged?:()=>void;onOpenUser?:(id:string)=>void;onBack?:()=>void;active?:boolean};

export function AdminUsers({account,onAccount,moderation,onAccess,onDevices,focus,onRecordsChanged,onOpenUser,onBack,active=true}:Props){
  const [search,setSearch]=useState(''),[query,setQuery]=useState('');
  const [access,setAccess]=useState('all'),[participation,setParticipation]=useState('all'),[status,setStatus]=useState('all');
  const [from,setFrom]=useState(''),[sort,setSort]=useState('created'),[direction,setDirection]=useState('desc');
  const [pendingOnly,setPendingOnly]=useState(true);
  const [offset,setOffset]=useState(0),[size,setSize]=useState(10),[revision,setRevision]=useState(0);
  const [page,setPage]=useState<{items:User[];total:number;pages:number;offset:number;has_more:boolean}>();
  const [selected,setSelected]=useState<string|undefined>(focus?.id||undefined),[user,setUser]=useState<User>();
  const [loading,setLoading]=useState(false),[error,setError]=useState('');
  const [detailError,setDetailError]=useState('');
  const loadedList=useRef('');
  useEffect(()=>{
    const next=search.trim();
    if(next===query)return;
    const timer=setTimeout(()=>{setQuery(next);setOffset(0);},250);
    return()=>clearTimeout(timer);
  },[search,query]);
  useEffect(()=>{if(focus)setSelected(focus.id||undefined);},[focus]);
  useEffect(()=>{
    if(!active){loadedList.current='';return;}
    if(selected)return;
    const params=new URLSearchParams({q:query,access,participation,status,sort,direction,offset:String(offset),page_size:String(size),moderation:String(moderation)});
    if(from)params.set('registered_from',from);
    if(moderation)params.set('pending_only',String(pendingOnly));
    if(loadedList.current===revision+':'+params)return;
    loadedList.current='';
    let current=true;setLoading(true);setError('');
    void accountCall<typeof page>('/admin/users?'+params).then(result=>{
      if(current&&result){
        params.set('offset',String(result.offset));
        loadedList.current=revision+':'+params;
        setPage(result);if(result.offset!==offset)setOffset(result.offset);
      }
    }).catch(e=>{if(current)setError(e.message);}).finally(()=>{if(current)setLoading(false);});
    return()=>{current=false;};
  },[query,access,participation,status,from,sort,direction,offset,size,revision,selected,moderation,pendingOnly,active]);
  useEffect(()=>{
    setUser(undefined);setDetailError('');
    if(!active||!selected)return;
    let current=true;
    void accountCall<User>('/admin/users/'+selected).then(result=>{if(current)setUser(result);})
      .catch(e=>{if(current)setDetailError(e.message);});
    return()=>{current=false;};
  },[selected,focus,active]);
  function filter(setter:(value:string)=>void,value:string){setter(value);setOffset(0);}
  function saved(value:User){setUser(value);setRevision(r=>r+1);onRecordsChanged?.();}
  if(selected)return <>
    <button className="text-button admin-back" onClick={()=>{setSelected(undefined);onBack?.();}}>
      {onBack?'← До модерації':moderation?'← До списку імен та псевдонімів':'← До списку користувачів'}</button>
    {detailError&&<p role="alert">{detailError}</p>}
    {user?.id===selected?(moderation?<ModerationCard key={user.id} user={user} account={account} onAccount={onAccount}
      onSaved={saved} onOpenUser={onOpenUser}/>:onAccess&&onDevices&&<UserCard key={user.id} user={user}
      account={account} onAccount={onAccount} onSaved={saved} onAccess={onAccess} onDevices={onDevices}/>)
      :!detailError&&<p role="status">Завантажуємо користувача…</p>}
  </>;
  return <section className={moderation?'admin-users':'admin-card admin-users'} aria-label={moderation?'Імена та псевдоніми':'Користувачі'}>
    {!moderation&&<p className="admin-hint">Усі зареєстровані акаунти, включно з базовими, PRO, адміністраторами та прихованими учасниками.</p>}
    <div className="admin-user-filters admin-fields">
      <label className="admin-user-search">Пошук користувачів<input type="search" value={search} maxLength={254}
        placeholder="№ користувача, ПІБ, псевдонім, email, телефон або UUID" onChange={e=>setSearch(e.target.value)}/></label>
      <label>Доступ<select aria-label="Доступ" value={access} onChange={e=>filter(setAccess,e.target.value)}><option value="all">Усі доступи</option>
        {Object.entries(accessLabels).map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      <label>Участь у рейтингу<select aria-label="Участь у рейтингу" value={participation} onChange={e=>filter(setParticipation,e.target.value)}>
        <option value="all">Усі користувачі</option><option value="public">У публічному топі</option>
        <option value="hidden">Приховали себе</option><option value="excluded">Поза публічним топом</option></select></label>
      <label>Статус акаунта<select aria-label="Статус акаунта" value={status} onChange={e=>filter(setStatus,e.target.value)}><option value="all">Усі статуси</option>
        {Object.entries(statusLabels).map(([value,label])=><option key={value} value={value}>{label}</option>)}<option value="test">Технічний тестовий</option></select></label>
      <label>Зареєстровані від<input type="date" value={from} onChange={e=>filter(setFrom,e.target.value)}/></label>
      <label>Сортування<select aria-label="Сортування" value={sort} onChange={e=>filter(setSort,e.target.value)}>
        {[['created','Дата реєстрації'],['name','Повне ім’я'],['nickname','Псевдонім'],['email','Email'],['phone','Телефон'],
          ['rank','Місце в рейтингу'],['points','Бали'],['access','Доступ']].map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      <label>Порядок<select aria-label="Порядок" value={direction} onChange={e=>filter(setDirection,e.target.value)}>
        <option value="desc">За спаданням</option><option value="asc">За зростанням</option></select></label>
    </div>
    {moderation&&<div className="admin-actions admin-moderation-tools">
      <label className="admin-moderation-filter"><input type="checkbox" checked={pendingOnly}
        onChange={e=>{setPendingOnly(e.target.checked);setOffset(0);}}/> Лише очікують перевірки</label>
      <button className="button secondary" disabled={loading} onClick={()=>setRevision(r=>r+1)}>Оновити</button>
    </div>}
    {error&&<p role="alert">{error}</p>}
    {loading&&<p role="status">Завантажуємо користувачів…</p>}
    {!error&&page&&!page.items.length&&<p className="admin-empty">За цими умовами користувачів немає.</p>}
    {!error&&!!page?.items.length&&(moderation?<ul className="admin-moderation-list">{page.items.map(item=><li key={item.id}>
      <button className="text-button" onClick={()=>setSelected(item.id)}>{item.full_name||'Без імені'}</button>
      <small>Користувач № {userNumber(item.user_number)||'—'}</small>
      {item.public_names?.map(name=><span key={name.source}>
        {nameLabels[name.source]}: {name.value} · {reviewLabels[name.status]}
      </span>)}
    </li>)}</ul>:<div className="admin-users-table-wrap" role="region" aria-label="Таблиця користувачів із горизонтальною прокруткою" tabIndex={0}><table className="admin-users-table">
      <caption className="sr-only">Зареєстровані користувачі. Натисніть рядок або виберіть його клавішею Tab і натисніть Enter чи пробіл, щоб відкрити картку.</caption>
      <thead><tr><th scope="col" aria-label="Номер користувача" title="Номер користувача">№</th>
        {['Повне ім’я','Псевдонім','Email','Телефон','Код','Рейтинг','Бали','Доступ','Дата реєстрації'].map(h=><th key={h} scope="col">{h}</th>)}</tr></thead>
      <tbody>{page.items.map(item=><AdminTableRow key={item.id}
        aria-label={'Користувач № '+(userNumber(item.user_number)||'—')+(item.full_name?' · '+item.full_name:'')}
        onOpen={()=>{setUser(undefined);setSelected(item.id);}}>
        <td data-label="№ користувача" className="admin-user-number">{userNumber(item.user_number)||'—'}</td>
        <td data-label="Повне ім’я"><div>{item.full_name||'—'}
          {(item.status!=='active'||item.is_test)&&<small className="admin-user-flags">
            {item.status!=='active'&&<span className={'admin-status '+item.status}>{statusLabels[item.status]}</span>}
            {item.is_test&&<span>Тестовий</span>}</small>}</div></td>
        <td data-label="Псевдонім">{item.nickname||'—'}</td>
        <td data-label="Email"><Contact value={item.email} verified={item.email_verified}/></td>
        <td data-label="Телефон"><Contact value={item.phone} verified={item.phone_verified}/></td>
        <td data-label="Код">{onAccess&&<AccessCodeLink activation={item.pro_activation} onAccess={onAccess}/>}</td>
        <td data-label="Рейтинг">{item.position??'—'}</td><td data-label="Бали">{item.points.toLocaleString('uk-UA')}</td>
        <td data-label="Доступ">{accessLabels[item.access]}</td><td data-label="Дата реєстрації">{adminDate(item.created_at)}</td>
      </AdminTableRow>)}</tbody>
    </table></div>)}
    {page&&<AccessPagination offset={page.offset} count={page.items.length} total={page.total} pageSize={size}
      pages={page.pages} hasMore={page.has_more} loading={loading} onPage={setOffset} onSize={next=>{setSize(next);setOffset(0);}}/>}
  </section>;
}

function AccessCodeLink({activation,onAccess}:{activation?:Activation|null;onAccess:(number:number)=>void}){
  if(!activation?.code)return <>—</>;
  const {code,student_number:number}=activation;
  return <span className="admin-user-code"><code>{code}</code>{number!==null&&<button type="button" className="admin-icon-button"
    title="Відкрити запис доступу" aria-label={'Відкрити запис для коду '+code} onClick={()=>onAccess(number)}>
    <FileText size={17} aria-hidden="true"/></button>}</span>;
}

type Decision={kind:'status'|'moderation';action:string;name?:PublicName};
type DecisionProps={user:User;account:AccountAccess;onAccount:(value:AccountAccess)=>void;onSaved:(value:User)=>void};
const actionLabels:Record<string,string>={block:'Тимчасове блокування акаунта',unblock:'Розблокування акаунта',
  unlock_password:'Розблокування входу за паролем',
  approve:'Схвалення публічного імені',reject:'Відхилення публічного імені',require_change:'Вимога змінити псевдонім',
  false_positive:'Позначення помилкового спрацювання',
  hide:'Тимчасове приховування з рейтингу',unhide:'Повернення до рейтингу'};

function DecisionForm({user,account,onAccount,onSaved,operation,onCancel}:DecisionProps&{operation:Decision;onCancel:()=>void}){
  const [reason,setReason]=useState(''),[hours,setHours]=useState('168'),[busy,setBusy]=useState(false),[error,setError]=useState('');
  async function apply(){
    setBusy(true);setError('');
    try{
      const saved=await accountCall<User>('/admin/users/'+user.id+'/'+operation.kind,'POST',{
        action:operation.action,reason:reason.trim(),hours:Number(hours),
        ...(operation.name?{source:operation.name.source,value:operation.name.value,updated_at:operation.name.updated_at}:{})});
      onSaved(saved);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="admin-confirmation" aria-label={actionLabels[operation.action]}>
    <h3>{actionLabels[operation.action]}</h3>{operation.name&&<p>{nameLabels[operation.name.source]}: {operation.name.value}</p>}
    {operation.action==='false_positive'&&<p>Виняток стосуватиметься лише цього значення в цьому полі користувача.</p>}
    {!account.recent_confirmation&&<AdminConfirmation account={account} onConfirmed={onAccount}/>}
    <form className="admin-fields" onSubmit={e=>{e.preventDefault();void apply();}}>
      <label>Причина рішення<input required minLength={3} maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}/></label>
      {(operation.action==='block'||operation.action==='hide')&&<label>Тривалість<select value={hours} onChange={e=>setHours(e.target.value)}>
        <option value="24">1 день</option><option value="168">7 днів</option><option value="720">30 днів</option></select></label>}
      {error&&<p role="alert">{error}</p>}
      <div className="admin-actions"><button className="button secondary" type="button" disabled={busy} onClick={onCancel}>Скасувати</button>
        <button className={['block','reject','hide','require_change'].includes(operation.action)?'button danger':'button primary'}
          disabled={busy||!account.recent_confirmation||reason.trim().length<3}>Підтвердити рішення</button></div>
    </form>
  </section>;
}

function ModerationCard({user,account,onAccount,onSaved,onOpenUser}:DecisionProps&{onOpenUser?:(id:string)=>void}){
  const [operation,setOperation]=useState<Decision>(),[notice,setNotice]=useState('');
  const hidden=!!user.ranking_hidden_until&&Date.parse(user.ranking_hidden_until)>Date.now();
  function choose(action:string,name:PublicName){setOperation({kind:'moderation',action,name});setNotice('');}
  return <section aria-label="Модерація публічних імен">
    <div className="admin-actions">
      <h3>{user.full_name||user.email||'Без імені'}</h3>
      <span>Користувач № {userNumber(user.user_number)||'—'}</span>
      {onOpenUser&&<button className="text-button" onClick={()=>onOpenUser(user.id)}>Відкрити картку користувача</button>}
    </div>
    {hidden&&<p>Приховано модератором до {adminDate(user.ranking_hidden_until)}.</p>}
    {user.public_names?.filter(name=>name.source!=='name'&&name.value.trim()).map(name=>{
      const {source}=name;
      const label=nameLabels[source];
      return <div className="admin-public-name" key={source}>
        <h4>{label}: {name.value}</h4>
        <p>{reviewLabels[name.status]}{name.requires_change?' · Потрібна зміна псевдоніма':''}</p>
        <p className="admin-hint">Дата запису {adminDate(name.changed_at||name.updated_at)}</p>
        {name.reason&&<p className="admin-hint">{name.reason}</p>}
        {user.status!=='deleted'&&<div className="admin-actions">
          {name.status!=='approved'&&<button className="text-button" onClick={()=>choose('approve',name)}>Схвалити</button>}
          <button className="text-button" onClick={()=>choose('reject',name)}>Відхилити</button>
          {name.status==='pending'&&<button className="text-button" onClick={()=>choose('false_positive',name)}>Позначити помилкове спрацювання</button>}
          {source==='nickname'&&<button className="text-button" onClick={()=>choose('require_change',name)}>Вимагати зміну псевдоніма</button>}
          <button className="text-button" onClick={()=>choose('hide',name)}>Тимчасово приховати з рейтингу</button>
          {hidden&&<button className="text-button" onClick={()=>choose('unhide',name)}>Зняти приховування модератора</button>}
        </div>}
      </div>;
    })}
    {operation&&<DecisionForm key={operation.action+operation.name?.source} user={user} account={account} onAccount={onAccount}
      operation={operation} onCancel={()=>setOperation(undefined)}
      onSaved={saved=>{onSaved(saved);setOperation(undefined);setNotice('Рішення збережено в журналі.');}}/>}
    {notice&&<p role="status">{notice}</p>}
  </section>;
}

function UserCard({user,account,onAccount,onSaved,onAccess,onDevices}:{user:User;account:AccountAccess;
  onAccount:(value:AccountAccess)=>void;onSaved:(value:User)=>void;onAccess:(number:number)=>void;onDevices:(id:string)=>void}){
  const [operation,setOperation]=useState<Decision>();
  const [notice,setNotice]=useState('');
  const [grantOpen,setGrantOpen]=useState(false);
  const [previewOpen,setPreviewOpen]=useState(false);
  const activation=user.pro_activation;
  const accessNumber=activation?.student_number??user.student_number;
  const activationLabels={self:'Самостійно',admin:'Адміністратором',liqpay:'LiqPay'};
  const moderationHidden=!!user.ranking_hidden_until&&Date.parse(user.ranking_hidden_until)>Date.now();
  const publicName=user.public_names?.find(name=>name.source===user.leaderboard_mode&&name.value.trim());
  const number=userNumber(user.user_number);
  return <section className="admin-card admin-user-card" aria-label="Картка користувача">
    <h2>{number?'Користувач № '+number:'Картка користувача'}</h2>
    {!number&&<p role="status" className="admin-hint">Номер акаунта недоступний. Оновіть сторінку, щоб повторити запит.</p>}
    <section className="admin-user-section" aria-labelledby="admin-user-personal"><h3 id="admin-user-personal">Особисті дані</h3>
    <dl className="admin-facts">
      <div><dt>Повне ім’я</dt><dd>{user.full_name||'Не вказано'}</dd></div><div><dt>Псевдонім</dt><dd>{user.nickname||'Не вказано'}</dd></div>
      <div><dt>Email</dt><dd><Contact value={user.email} verified={user.email_verified}/></dd></div>
      <div><dt>Телефон</dt><dd><Contact value={user.phone} verified={user.phone_verified}/></dd></div>
      <div><dt>UUID акаунта</dt><dd><code>{user.id}</code></dd></div>
      <div><dt>Дата реєстрації</dt><dd>{adminDate(user.created_at)}</dd></div><div><dt>Останній успішний вхід</dt><dd>{adminDate(user.last_login_at)}</dd></div>
    </dl>
    </section>
    <section className="admin-user-section" aria-labelledby="admin-user-access"><h3 id="admin-user-access">Доступ PRO</h3>
    <dl className="admin-facts">
      <div><dt>Статус доступу</dt><dd>{accessLabels[user.access]}</dd></div>
      <div><dt>Код доступу</dt><dd><AccessCodeLink activation={activation} onAccess={onAccess}/></dd></div>
      <div><dt>Дата активації</dt><dd>{adminDate(activation?.activated_at||null)}</dd></div>
      <div><dt>Спосіб активації</dt><dd>{activation?.method?activationLabels[activation.method]:'—'}</dd></div>
    </dl>
    {!!user.activation_history?.length&&<details className="admin-activation-history"><summary>Історія активацій</summary>
      <ul>{user.activation_history.map((event,index)=><li key={event.code_id||index}>
        {event.code||'—'} · {adminDate(event.activated_at)} · {event.method?activationLabels[event.method]:'—'}
        {event.revoked_at?' · Відкликано '+adminDate(event.revoked_at):''}
        {event.student_number!==null&&<button className="text-button" onClick={()=>onAccess(event.student_number!)}>Запис {studentNumber(event.student_number)}</button>}
      </li>)}</ul>
    </details>}
    <div className="admin-actions">
      {accessNumber!==null&&<button className="button secondary" onClick={()=>onAccess(accessNumber)}>Запис доступу PRO</button>}
      {user.access==='basic'&&user.status==='active'&&!grantOpen&&
        <button type="button" className="button secondary" onClick={()=>{setGrantOpen(true);setNotice('');}}>Надати PRO</button>}
    </div>
    {grantOpen&&user.access==='basic'&&<AdminGrantPro user={user} account={account} onAccount={onAccount}
      onCancel={()=>setGrantOpen(false)} onGranted={saved=>{onSaved(saved);setGrantOpen(false);setNotice('PRO надано. Код прив’язано до акаунта.');}}/>}
    </section>
    <section className="admin-user-section" aria-labelledby="admin-user-rating"><h3 id="admin-user-rating">Рейтинг і навчання</h3>
      <dl className="admin-facts">
        <div><dt>Унікальні пройдені запитання</dt><dd>{user.unique_questions} × 1 = {user.unique_questions}</dd></div>
        <div><dt>Ідеально пройдені теми</dt><dd>{user.perfect_topics} × 5 = {user.perfect_topics*5}</dd></div>
        <div><dt>Успішні іспити</dt><dd>{user.passed_exams} × 3 = {user.passed_exams*3}</dd></div>
        <div><dt>Усього</dt><dd><strong>{user.points} балів</strong></dd></div>
        <div><dt>Місце в рейтингу</dt><dd>{user.position??'—'}</dd></div>
      </dl>
      {!!user.rating_events?.length&&<details><summary>Походження балів · останні {user.rating_events.length} подій</summary>
        <ul className="admin-rating-events">{user.rating_events.map(event=><li key={event.kind+event.subject}>
          {eventLabels[event.kind]} {event.subject} · +{event.points} · {adminDate(event.earned_at)}</li>)}</ul></details>}
      {user.status!=='deleted'&&(previewOpen?<AdminReviewPreview identity={user.id} onClose={()=>setPreviewOpen(false)}/>:
        <button type="button" className="button secondary" onClick={()=>setPreviewOpen(true)}>Повторення на завтра</button>)}
    </section>
    {user.status!=='deleted'&&<AdminLearningAnalytics key={user.id} identity={user.id}/>}
    <section className="admin-user-section" aria-labelledby="admin-user-security"><h3 id="admin-user-security">Безпека та модерація</h3>
    <dl className="admin-facts">
      <div><dt>Довірені пристрої</dt><dd>{user.device_count}/3</dd></div>
      <div><dt>Статус акаунта</dt><dd>{statusLabels[user.status]}{user.status==='blocked'&&user.blocked_until?' · до '+adminDate(user.blocked_until):''}</dd></div>
      <div><dt>Участь у рейтингу</dt><dd>{moderationHidden?'Приховано модератором':privacyLabels[user.leaderboard_mode]}</dd></div>
      {publicName&&<div><dt>Статус модерації</dt><dd>{reviewLabels[publicName.status]}{publicName.requires_change?' · Потрібна зміна псевдоніма':''}</dd></div>}
    </dl>
    <div className="admin-actions">
      <button className="button secondary" onClick={()=>onDevices(user.id)}>Пристрої та сеанси</button>
      {user.status!=='deleted'&&user.id!==account.id&&<button className="text-button" onClick={()=>{setNotice('');setOperation({kind:'status',action:user.status==='blocked'?'unblock':'block'});}}>
        {user.status==='blocked'?'Розблокувати акаунт':'Тимчасово заблокувати акаунт'}</button>}
      {user.status!=='deleted'&&user.id!==account.id&&user.login_locked&&<button className="text-button"
        onClick={()=>{setNotice('');setOperation({kind:'status',action:'unlock_password'});}}>Розблокувати вхід за паролем</button>}
    </div>
    {!!user.device_denials?.length&&<section><h3>Відмови четвертому пристрою</h3><ul>
      {user.device_denials.map((denial,index)=><li key={index}>{adminDate(denial.created_at)} · {denial.reason}</li>)}</ul></section>}
    {operation&&<DecisionForm user={user} account={account} onAccount={onAccount} operation={operation}
      onCancel={()=>setOperation(undefined)} onSaved={saved=>{onSaved(saved);setOperation(undefined);setNotice('Рішення збережено в журналі.');}}/>}
    </section>
    {notice&&<p role="status">{notice}</p>}
  </section>;
}
