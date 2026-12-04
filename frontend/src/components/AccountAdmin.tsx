import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { accountCall } from '../accountApi';
import type { AccountAccess } from '../api';
import { adminDate, codeStatuses, localPurchaseDate, purchaseDate, studentNumber, studentStatuses } from '../schoolAdmin';
import type { AdminList, JournalEntry, StudentDetail, ThreeDeviceAccount } from '../schoolAdmin';
import { AdminConfirmation } from './AdminConfirmation';
import { AdminDeviceActions } from './AdminDeviceActions';
import { AdminUserDevices } from './AdminUserDevices';
import { Copy } from 'lucide-react';
import { AdminAccessActions } from './AdminAccessActions';
import { InlineBuyer } from './InlineBuyer';
import { AccessPagination } from './AccessPagination';
import '../admin.css';
import { AdminUsers } from './AdminUsers';
import { AdminForum } from './AdminForum';
import { ReviewMappingEditor } from './ReviewMappingEditor';
import { CodeForm } from './AdminCodeForm';
import { AdminTableRow } from './AdminTableRow';
import { AdminProblems } from './AdminProblems';
import { AdminProInterest } from './AdminProInterest';
import { AdminStudyPilot } from './AdminStudyPilot';

const tabs = [['users','Користувачі'],['accesses','Доступи'],['devices','Пристрої'],['moderation','Модерація'],
  ['problems','Проблеми'],['pro-interest','Інтерес до PRO'],['pilot','Дослідження'],['audit','Журнал']] as const;
type Tab = typeof tabs[number][0];
type Target = {number:number};
const pageSize = 50;
type AccessRecord={number:number;account_id:string|null;full_name:string;email:string|null;purchased_on:string|null;status:keyof typeof codeStatuses;code:string|null;code_unavailable:string|null;device_count:number;created_at:string|null;last_login_at:string|null;
  linked_account_id:string|null;user_full_name:string|null;user_email:string|null;code_activated_at:string|null};

function Table({ headings, rows, empty }: {
  headings:ReactNode[]; rows:{ key:string|number; cells:ReactNode[];onOpen?:()=>void }[]; empty:string;
}) {
  if (!rows.length) return <p className="admin-empty">{empty}</p>;
  return <div className="admin-table-wrap"><table className="admin-table" role="table">
    <thead role="rowgroup"><tr role="row">{headings.map((label,index)=><th key={index} scope="col" role="columnheader">{label}</th>)}</tr></thead>
    <tbody role="rowgroup">{rows.map(row=><AdminTableRow key={row.key} role="row" onOpen={row.onOpen}>
      {row.cells.map((cell,index)=><td key={index} role="cell" data-label={typeof headings[index]==='string'?headings[index]:'Вибір'}>
        <span className="admin-mobile-label" aria-hidden="true">{headings[index]}</span>{cell}
      </td>)}
    </AdminTableRow>)}</tbody>
  </table></div>;
}

function PageSelection({numbers,selected,onChange}:{numbers:number[];selected:number[];onChange:(numbers:number[])=>void}){
  const ref=useRef<HTMLInputElement>(null);const count=numbers.filter(n=>selected.includes(n)).length;
  useEffect(()=>{if(ref.current)ref.current.indeterminate=count>0&&count<numbers.length;},[count,numbers.length]);
  return <input ref={ref} type="checkbox" aria-label="Вибрати всі записи сторінки" disabled={!numbers.length} checked={!!numbers.length&&count===numbers.length} onChange={e=>onChange(e.target.checked?numbers:selected.filter(n=>!numbers.includes(n)))}/>;
}

function Status({ text, kind }: { text:string; kind:string }) {
  return <span className={'admin-status '+kind}>{text}</span>;
}

const journalActions:Record<string,string> = {
  review_thematic_changed:'Змінено тематичний матеріал',
  review_semantic_group_changed:'Змінено змістову групу правил',
  problem_report_status:'Змінено статус звернення',problem_report_note:'Додано примітку до звернення',
  announcement_published:'Опубліковано оголошення',
  one_time_test_access_cleanup:'Одноразово очищено тестові доступи',
  bulk_access_revoke:'Масово відкликано доступ',bulk_access_archive:'Масово архівовано',bulk_access_delete:'Масово видалено помилкові записи',
  codes_issued:'Створено партію кодів', code_issued:'Створено код', code_redeemed:'Активовано код', code_viewed:'Переглянуто секретний код',
  activation_rejected:'Відхилено активацію', code_revoked:'Відкликано код', student_updated:'Змінено дані учня',
  access_revoke:'Відкликано доступ', access_extend:'Продовжено старий доступ',
  admin_end_sessions:'Завершено сеанси', admin_unbind_devices:'Відв’язано пристрої',
  admin_device_revoked:'Відв’язано пристрій', admin_all_sessions_revoked:'Завершено всі сеанси',
  admin_role_granted:'Призначено адміністратора', admin_role_revoked:'Відкликано роль адміністратора',
  sign_in:'Вхід', sign_out:'Вихід', identity_confirmed:'Підтверджено особу', confirmation_failed:'Невдале підтвердження особи',
  password_changed:'Змінено пароль', recovery_keys_created:'Створено резервні ключі',
  student_created:'Створено учня',student_archive:'Архівовано учня',student_restore:'Повернуто з архіву',student_delete:'Видалено помилковий запис',
  account_block:'Тимчасово заблоковано акаунт',account_unblock:'Розблоковано акаунт',
  account_unlock_password:'Розблоковано вхід за паролем',
  name_approve:'Схвалено публічне ім’я',name_reject:'Відхилено публічне ім’я',name_require_change:'Потрібна зміна псевдоніма',
  name_false_positive:'Збережено виняток для імені',name_submitted:'Змінено значення поля імені',
  name_backfill:'Перевірено раніше збережене ім’я',
  name_hide:'Приховано з рейтингу модератором',name_unhide:'Знято приховування модератора',fourth_device_denied:'Відмовлено четвертому пристрою',
  forum_faq_draft:'Збережено чернетку матеріалу форуму',forum_faq_published:'Опубліковано матеріал форуму',
  forum_faq_edited:'Відредаговано матеріал форуму',forum_question_waiting:'Запитання передано на розгляд',
  forum_question_answered:'Надано відповідь на форумі',forum_question_published:'Опубліковано запитання форуму',
  forum_question_hidden:'Приховано запитання форуму',forum_question_rejected:'Відхилено запитання форуму',
};

function StudentCard({ student, account, onAccount, onBack, onSaved, onDeleted, onUser, onDevices }: {
  student:StudentDetail; account:AccountAccess; onAccount:(value:AccountAccess)=>void;
  onBack:()=>void; onSaved:(record?:StudentDetail)=>void; onDeleted:()=>void;onUser:(id:string)=>void;onDevices:(id:string)=>void;
}) {
  const [name,setName] = useState(student.full_name);
  const [date,setDate] = useState(student.purchased_on ?? '');
  const [busy,setBusy] = useState(false);
  const [revoking,setRevoking] = useState(false);
  const [notice,setNotice] = useState('');
  const [error,setError] = useState('');
  const [lifecycle,setLifecycle]=useState<'archive'|'restore'|'delete'>();
  const [replacing,setReplacing]=useState(false);
  

  async function replaceCode() {
    setBusy(true);setError('');
    try {
      await accountCall('/admin/students/'+student.number+'/replace-code','POST');
      setReplacing(false);setNotice('Код замінено. Він доступний у таблиці доступів.');onSaved();
    } catch(failure){setError((failure as Error).message);}
    finally{setBusy(false);}
  }

  async function applyLifecycle() {
    if(!lifecycle)return;
    setBusy(true);setError('');setNotice('');
    try {
      const result=await accountCall<StudentDetail|{deleted:true}>('/admin/students/'+student.number+'/lifecycle','POST',{action:lifecycle});
      setLifecycle(undefined);
      if('deleted' in result){onDeleted();return;}
      onSaved(result);
      setNotice(lifecycle==='archive'?'Учня архівовано. Навчальний доступ відкликано.':'Учня повернуто до списку. Доступ залишається відкликаним.');
    } catch(failure){setError((failure as Error).message);}
    finally{setBusy(false);}
  }

  async function mutate(action:'save'|'revoke') {
    setBusy(true);setError('');setNotice('');
    try {
      const saved=action==='save'
        ? await accountCall<StudentDetail>('/admin/students/'+student.number,'PATCH',{full_name:name,purchased_on:date||null})
        : await accountCall<StudentDetail>('/admin/students/'+student.number+'/revoke','POST');
      onSaved(saved);
      if (action==='save') {
        setName(saved.full_name);setDate(saved.purchased_on ?? '');setNotice('Дані учня збережено.');
      } else {
        setRevoking(false);setNotice('Навчальний доступ відкликано.');
      }
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <button className="text-button admin-back" onClick={onBack}>← До списку</button>
    <section className="admin-card" aria-label="Картка доступу">
      <h2>{student.number===null ? 'Картка акаунта' : 'Доступ '+studentNumber(student.number)}</h2>
      {student.archived_at && <p className="admin-hint">В архіві з {adminDate(student.archived_at)}</p>}
      {student.number!==null && <p className="admin-hint">Створив: {student.created_by_email || '—'}</p>}
      <dl className="admin-facts">
        {student.account_id&&<div><dt>Користувач</dt><dd><button className="text-button" onClick={()=>onUser(student.account_id!)}>{student.user_full_name||student.email||'Відкрити користувача'}</button></dd></div>}
        <div><dt>Email</dt><dd>{student.email || '—'}</dd></div>
        <div><dt>Створено</dt><dd>{adminDate(student.created_at)}</dd></div>
        <div><dt>Активовано</dt><dd>{adminDate(student.activated_at)}</dd></div>
        <div><dt>Доступ</dt><dd><Status text={studentStatuses[student.status]} kind={student.status}/></dd></div>
      </dl>
      {student.number!==null && <form className="admin-fields admin-toolbar" onSubmit={event=>{event.preventDefault();void mutate('save');}}>
        <label>Покупець<input value={name} onChange={event=>{setName(event.target.value);if(event.target.value.trim()&&!student.full_name&&!date)setDate(localPurchaseDate());}} maxLength={160}/></label>
        <label>Дата купівлі<input type="date" value={date} onChange={event=>setDate(event.target.value)}/></label>
        <button className="button primary" disabled={busy}>Зберегти</button>
      </form>}
      {!student.account_id && student.number!==null && !student.archived_at && <div className="admin-replace-code">
        {replacing?<section className="admin-confirmation" aria-label="Заміна втраченого коду">
          <p>Анулювати невикористаний код і видати новий для учня {studentNumber(student.number)}? Номер та дані учня збережуться.</p>
          {!account.recent_confirmation && <AdminConfirmation account={account} onConfirmed={onAccount}/>}
          <div className="admin-actions">
            <button className="button secondary" disabled={busy} onClick={()=>setReplacing(false)}>Скасувати</button>
            <button className="button danger" disabled={busy||!account.recent_confirmation} onClick={()=>void replaceCode()}>Анулювати та видати новий код</button>
          </div>
        </section>:<button className="button secondary" disabled={busy} onClick={()=>setReplacing(true)}>Замінити втрачений код</button>}
      </div>}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
      {!lifecycle && student.status==='active' && student.account_id!==account.id && (
        revoking ? <section className="admin-confirmation" aria-label="Відкликання навчального доступу">
          <p>Відкликати доступ для {student.full_name || student.email || 'цього учня'}?</p>
          {!account.recent_confirmation && <AdminConfirmation account={account} onConfirmed={onAccount}/>}
          <div className="admin-actions">
            <button className="button secondary" onClick={()=>setRevoking(false)}>Скасувати</button>
            <button className="button danger" disabled={busy || !account.recent_confirmation} onClick={()=>void mutate('revoke')}>Підтвердити відкликання</button>
          </div>
        </section> : <button className="button secondary" onClick={()=>setRevoking(true)}>Відкликати доступ</button>
      )}
      {student.number!==null && student.account_id!==account.id && !revoking && (
        lifecycle ? <section className="admin-confirmation" aria-label="Підтвердження дії з учнем">
          <p>{lifecycle==='archive'?'Архівувати учня та відкликати навчальний доступ? Акаунт і результати навчання буде збережено.':
            lifecycle==='restore'?'Повернути учня до основного списку? Навчальний доступ залишиться відкликаним.':
              'Видалити помилковий неактивований запис? Його невикористані коди буде анульовано.'}</p>
          {!account.recent_confirmation && <AdminConfirmation account={account} onConfirmed={onAccount}/>}
          <div className="admin-actions">
            <button className="button secondary" disabled={busy} onClick={()=>setLifecycle(undefined)}>Скасувати</button>
            <button className={lifecycle==='restore'?'button primary':'button danger'} disabled={busy||!account.recent_confirmation} onClick={()=>void applyLifecycle()}>Підтвердити</button>
          </div>
        </section> : <div className="admin-actions">
          {student.archived_at ? <button className="button secondary" onClick={()=>setLifecycle('restore')}>Повернути до списку</button> :
            student.account_id ? <button className="button secondary" onClick={()=>setLifecycle('archive')}>Архівувати учня</button> :
              <button className="button secondary" onClick={()=>setLifecycle('delete')}>Видалити помилковий запис</button>}
        </div>
      )}
    </section>
    {student.account_id && <div className="admin-actions">
      <button className="button secondary" onClick={()=>onDevices(student.account_id!)}>Пристрої та сеанси</button>
    </div>}
  </>;

}

export function AccountAdmin({ onBack, route='#admin' }: { onBack:()=>void;route?:string }) {
  const [account,setAccount] = useState<AccountAccess | null>();
  const [tab,setTab] = useState<Tab>('accesses');
  const [search,setSearch] = useState('');
  const [query,setQuery] = useState('');
  const [status,setStatus] = useState('all');
  const [archived,setArchived]=useState(false);
  const [sort,setSort] = useState('created');
  const [direction,setDirection] = useState('desc');
  const [selected,setSelected]=useState<number[]>([]);
  const [accessSelector,setAccessSelector]=useState('');
  const [massOpen,setMassOpen]=useState(false);
  const [numberQuery,setNumberQuery]=useState('');
  const [accessPageSize,setAccessPageSize]=useState(10);
  const [total,setTotal]=useState(0);
  const [pages,setPages]=useState(1);
  const [copyNotice,setCopyNotice]=useState('');
  const [offset,setOffset] = useState(0);
  const [revision,setRevision] = useState(0);
  const [codes,setCodes] = useState<AccessRecord[]>([]);
  const [devices,setDevices] = useState<ThreeDeviceAccount[]>([]);
  const [audit,setAudit] = useState<JournalEntry[]>([]);
  const [hasMore,setHasMore] = useState(false);
  const [loading,setLoading] = useState(false);
  const [error,setError] = useState('');
  const [target,setTarget] = useState<Target>();
  const [deviceAccountId,setDeviceAccountId]=useState<string>();
  const [detail,setDetail] = useState<StudentDetail>();
  const [usersOpened,setUsersOpened]=useState(false);
  const [namesOpened,setNamesOpened]=useState(false),[forumOpened,setForumOpened]=useState(false);
  const [mappingOpened,setMappingOpened]=useState(false);
  const [moderationTab,setModerationTab]=useState<'names'|'forum'|'mapping'>('names');
  const [returnToModeration,setReturnToModeration]=useState(false);
  const [returnToProblems,setReturnToProblems]=useState(false);
  const [problemsOpened,setProblemsOpened]=useState(false);
  const [reportId,setReportId]=useState<string>();
  const [userFocus,setUserFocus]=useState<{id:string;version:number}>();
  const [nameFocus,setNameFocus]=useState<{id:string;version:number}>();
  const [forumFocus,setForumFocus]=useState<{id:string;version:number}>();
  const [returnTab,setReturnTab]=useState<Tab>();
  const activeTab=useRef<HTMLButtonElement>(null);
  const beforeProInterest=useRef<Tab>('accesses');

  useEffect(()=>{
    const button=activeTab.current;
    const navigation=button?.parentElement;
    if(!button||!navigation||navigation.scrollWidth<=navigation.clientWidth)return;
    const tabBounds=button.getBoundingClientRect();
    const navigationBounds=navigation.getBoundingClientRect();
    if(tabBounds.left<navigationBounds.left||tabBounds.right>navigationBounds.right){
      navigation.scrollLeft+=(tabBounds.left+tabBounds.right-navigationBounds.left-navigationBounds.right)/2;
    }
  },[account?.admin,tab]);

  useEffect(()=>{
    if(route==='#admin'){
      setTab(current=>current==='pro-interest'||current==='pilot'?beforeProInterest.current:current);
      return;
    }
    if(route==='#admin/pro-interest'||route==='#admin/pilot'){
      setTab(route==='#admin/pilot'?'pilot':'pro-interest');setTarget(undefined);setDeviceAccountId(undefined);setError('');
      return;
    }
    const problem=/^#admin\/problems(?:\/([0-9a-f-]{36}))?$/i.exec(route);
    if(problem){
      setTab('problems');setProblemsOpened(true);setReportId(problem[1]);
      setTarget(undefined);setDeviceAccountId(undefined);setError('');
      return;
    }
    if(route==='#admin/journal'){
      setTab('audit');setTarget(undefined);setDeviceAccountId(undefined);setOffset(0);setError('');
      return;
    }
    if(route==='#admin/moderation/mapping'){
      setTab('moderation');setModerationTab('mapping');setMappingOpened(true);
      setTarget(undefined);setDeviceAccountId(undefined);setError('');
      return;
    }
    const match=/^#admin\/(users|devices|names|forum)\/([0-9a-f-]{36})$/i.exec(route);
    if(!match)return;
    const [,section,id]=match;
    setTarget(undefined);setDetail(undefined);setDeviceAccountId(undefined);setError('');
    if(section==='forum'){
      setTab('moderation');setModerationTab('forum');setForumOpened(true);
      setForumFocus(current=>({id,version:(current?.version||0)+1}));
    }else if(section==='names'){
      setTab('moderation');setModerationTab('names');setNamesOpened(true);
      setNameFocus(current=>({id,version:(current?.version||0)+1}));
    }else if(section==='devices'){
      setTab('devices');setDeviceAccountId(id);
    }else{
      setTab('users');setUsersOpened(true);setReturnToModeration(false);
      setUserFocus(current=>({id,version:(current?.version||0)+1}));
    }
  },[route]);

  useEffect(()=>{
    const next=search.trim();
    if(tab!=='accesses'||next===query)return;
    const timer=window.setTimeout(()=>{setQuery(next);setOffset(0);},250);
    return ()=>window.clearTimeout(timer);
  },[search,tab,query]);
  useEffect(()=>{
    const next=accessSelector.trim();
    if(next===numberQuery)return;
    const timer=window.setTimeout(()=>{setNumberQuery(next);setOffset(0);},250);
    return ()=>window.clearTimeout(timer);
  },[accessSelector,numberQuery]);
  function reload() { setRevision(value=>value+1); }
  useEffect(()=>{
    let active=true;
    void accountCall<AccountAccess>('').then(current=>{if(active)setAccount(current);}).catch(failure=>{
      if(active){setError((failure as Error).message);setAccount(null);}
    });
    return ()=>{active=false;};
  },[]);
  useEffect(()=>{
    if(!account?.confirmation_until) return;
    const timeout=window.setTimeout(()=>setAccount(current=>current?{...current,recent_confirmation:false,confirmation_until:null}:current),
      Math.max(0,Date.parse(account.confirmation_until)-Date.now()));
    return ()=>clearTimeout(timeout);
  },[account?.confirmation_until]);
  useEffect(()=>{
    if(!account?.admin || target || deviceAccountId || tab==='users' || tab==='moderation'||tab==='problems'||tab==='pro-interest'||tab==='pilot') return;
    let active=true;
    setLoading(true);setError('');
    const params=new URLSearchParams({offset:String(offset)});
    if(tab==='accesses' || tab==='devices') params.set('q',query);
    if(tab==='accesses') params.set('status',status);
    if(tab==='accesses'){params.set('page_size',String(accessPageSize));params.set('numbers',numberQuery);params.set('sort',sort);params.set('direction',direction);params.set('archived',String(archived));}
    const endpoint='/admin/'+(tab==='devices'?'three-devices':tab)+'?'+params;
    function fetchRows<T>(save:(rows:T[])=>void){
      return accountCall<AdminList<T>&{total?:number;pages?:number;offset?:number}>(endpoint).then(page=>{if(active){save(page.items);setHasMore(page.has_more);if(tab==='accesses'){setTotal(page.total??0);setPages(page.pages??1);if(page.offset!==undefined&&page.offset!==offset)setOffset(page.offset);}}});
    }
    const request=tab==='accesses'?fetchRows(setCodes):
      tab==='devices'?fetchRows(setDevices):fetchRows(setAudit);
    void request.catch(failure=>{if(active)setError((failure as Error).message);}).finally(()=>{if(active)setLoading(false);});
    return ()=>{active=false;};
  },[account?.admin,tab,target,deviceAccountId,query,status,sort,direction,offset,revision,archived,accessPageSize,numberQuery]);

  useEffect(()=>{
    if(!account?.admin || !target) return;
    let active=true;
    const path='/admin/students/'+target.number;
    void accountCall<StudentDetail>(path).then(value=>{if(active)setDetail(value);}).catch(failure=>{
      if(active){setDetail(undefined);setError((failure as Error).message);}
    });
    return ()=>{active=false;};
  },[account?.admin,target,revision]);

  function open(item:{number:number}) {
    setReturnTab(undefined);
    setDetail(undefined);setError('');
    setTarget({number:item.number});
  }

  function changeTab(next:Tab) {
    setDeviceAccountId(undefined);
    setReturnToProblems(false);
    if(next==='problems'){
      setProblemsOpened(true);setReportId(undefined);
      if(location.hash!=='#admin/problems'){
        history.pushState({},'','#admin/problems');window.dispatchEvent(new PopStateEvent('popstate'));
      }
    }else if(next==='pro-interest'||next==='pilot'){
      if(location.hash!=='#admin/'+next){
        if(tab!==next)beforeProInterest.current=tab;
        history.pushState({},'','#admin/'+next);window.dispatchEvent(new PopStateEvent('popstate'));
      }
    }else if(location.hash.startsWith('#admin/problems')||location.hash==='#admin/pro-interest'||location.hash==='#admin/pilot'){
      history.replaceState({},'','#admin');
    }
    if(next==='users'){
      setUsersOpened(true);setReturnToModeration(false);
      setUserFocus(current=>({id:'',version:(current?.version||0)+1}));
    }
    if(next==='moderation'&&moderationTab==='names')setNamesOpened(true);
    setTarget(undefined);setError('');setSearch('');setQuery('');
    setStatus('all');setOffset(0);setTab(next);
  }
  function openUser(id:string,fromModeration=false){
    setDeviceAccountId(undefined);
    setTarget(undefined);setDetail(undefined);setError('');setTab('users');setUsersOpened(true);
    setReturnToModeration(fromModeration);
    setUserFocus(current=>({id,version:(current?.version||0)+1}));
  }
  function openAccess(number:number){
    open({number});setReturnTab(tab);setTab('accesses');
  }
  function closeTarget(){
    setTarget(undefined);setError('');
    if(returnTab)setTab(returnTab);
    setReturnTab(undefined);
  }
  function backFromDevices(){
    if(tab==='users')setDeviceAccountId(undefined);
    else if(deviceAccountId)openUser(deviceAccountId);
  }

  return <section className="admin-page" data-screen="admin" aria-label="Адмінпанель">
    <div className="admin-header"><h1>Адмінпанель</h1><button className="text-button" onClick={onBack}>До кабінету</button></div>
    {account===undefined && <p role="status">Завантажуємо…</p>}
    {error && <p role="alert">{error}</p>}
    {account!==undefined && !account?.admin && <p>Для цієї сторінки потрібен акаунт адміністратора.</p>}
    {account?.admin && <>
      <nav className="admin-tabs" aria-label="Розділи адмінпанелі">{tabs.map(([value,label])=>
        <button key={value} ref={tab===value?activeTab:undefined} type="button" aria-current={tab===value?'page':undefined} onClick={()=>changeTab(value)}>{label}</button>)}</nav>
      {usersOpened&&<div hidden={!!target||!!deviceAccountId||tab!=='users'}>
        <AdminUsers account={account} onAccount={setAccount} moderation={false}
          active={!target&&!deviceAccountId&&tab==='users'} focus={userFocus} onRecordsChanged={reload}
          onBack={returnToProblems?()=>{setReturnToProblems(false);setTab('problems');}:
            returnToModeration?()=>{setReturnToModeration(false);setTab('moderation');}:undefined}
          onAccess={openAccess} onDevices={setDeviceAccountId}/>
      </div>}
      {(namesOpened||forumOpened||mappingOpened)&&<section className="admin-card admin-moderation" aria-label="Модерація" hidden={!!target||tab!=='moderation'}>
        <nav className="admin-record-tabs admin-moderation-tabs" aria-label="Розділи модерації">
          <button type="button" aria-current={moderationTab==='names'?'page':undefined}
            onClick={()=>{setNamesOpened(true);setModerationTab('names');}}>Імена та псевдоніми</button>
          <button type="button" aria-current={moderationTab==='forum'?'page':undefined}
            onClick={()=>{setForumOpened(true);setModerationTab('forum');}}>Запитання форуму</button>
          <button type="button" aria-current={moderationTab==='mapping'?'page':undefined}
            onClick={()=>{setMappingOpened(true);setModerationTab('mapping');
              if(location.hash!=='#admin/moderation/mapping')history.pushState({},'','#admin/moderation/mapping');}}>
            Відповідності теорії та запитань
          </button>
        </nav>
        {namesOpened&&<div hidden={moderationTab!=='names'}>
          <AdminUsers account={account} onAccount={setAccount} moderation focus={nameFocus} onOpenUser={id=>openUser(id,true)}/>
        </div>}
        {forumOpened&&<div hidden={moderationTab!=='forum'}><AdminForum focus={forumFocus} onUser={id=>openUser(id,true)}/></div>}
        {mappingOpened&&<div hidden={moderationTab!=='mapping'}><ReviewMappingEditor account={account} onAccount={setAccount}/></div>}
      </section>}
      {problemsOpened&&<div hidden={!!target||!!deviceAccountId||tab!=='problems'}>
        <AdminProblems id={reportId} onUser={id=>{openUser(id);setReturnToProblems(true);}}/>
      </div>}
      {tab==='pro-interest'&&<AdminProInterest/>}
      {tab==='pilot'&&<AdminStudyPilot/>}
      {deviceAccountId ? <AdminUserDevices key={deviceAccountId} identity={deviceAccountId} account={account}
        onAccount={setAccount} onBack={backFromDevices}/> : target ? (detail ? <StudentCard key={detail.number ?? detail.account_id} student={detail} account={account} onAccount={setAccount}
        onBack={closeTarget} onUser={openUser} onDevices={setDeviceAccountId}
        onDeleted={()=>{setTarget(undefined);setDetail(undefined);reload();}}
        onSaved={record=>{if(record)setDetail(record);else reload();}} /> :
        <><button className="text-button admin-back" onClick={closeTarget}>← До списку</button>
          {!error && <p role="status">Завантажуємо картку учня…</p>}</>) : (tab==='users'||tab==='moderation'||tab==='problems'||tab==='pro-interest'||tab==='pilot')?null:<>
        {tab==='accesses' && <CodeForm onIssued={()=>{setOffset(0);reload();}}/>}
        {copyNotice&&<p role="status">{copyNotice}</p>}
        <section className="admin-card">
          {tab==='accesses'&&<nav className="admin-record-tabs" aria-label="Стан записів">
            <button aria-current={!archived?'page':undefined} onClick={()=>{setArchived(false);setOffset(0);}}>Поточні записи</button>
            <button aria-current={archived?'page':undefined} onClick={()=>{setArchived(true);setOffset(0);}}>Архів</button>
          </nav>}
          {(tab==='accesses' || tab==='devices') && <div className="admin-toolbar">
            {(tab==='accesses'||tab==='devices') && <form className="admin-fields admin-search"
              onSubmit={event=>{event.preventDefault();setQuery(search.trim());setOffset(0);}}>
              <label>Пошук<input type="search" value={search} onChange={event=>setSearch(event.target.value)}
                placeholder="Номер, ім’я або email" maxLength={2000} /></label>
              <button className="button secondary">Знайти</button>
            </form>}
            {(tab==='accesses') && <label>Статус<select aria-label="Статус" value={status} onChange={event=>{setStatus(event.target.value);setOffset(0);}}>
              <option value="all">Усі</option>
              <option value="free">Вільні</option><option value="pending">Очікують</option>
              <option value="active">Активні</option><option value="revoked">Відкликані</option>
            </select></label>}
            {(tab==='accesses') && <>
              <label>Сортування<select aria-label="Сортування" value={direction==='desc'?'newest':'oldest'} onChange={event=>{
                setSort('created');setDirection(event.target.value==='newest'?'desc':'asc');setOffset(0);
              }}><option value="newest">Спочатку нові</option>
                <option value="oldest">Спочатку старі</option></select></label>

            </>}
          </div>}
          {tab==='accesses'&&<AdminAccessActions numbers={selected} onNumbers={setSelected} selector={accessSelector} onSelector={setAccessSelector} account={account} onAccount={setAccount} onDone={reload} archived={archived} status={status} open={massOpen} onOpen={setMassOpen}
            pageSelection={<PageSelection numbers={loading?[]:codes.map(code=>code.number)} selected={selected} onChange={setSelected}/>}/>}
          {loading ? <p role="status">Завантажуємо…</p> : <>
            {tab==='accesses' && <Table headings={['Вибір','№ запису','Код','Покупець','Користувач','Статус','Створено','Активовано']} empty="Доступів не знайдено."
              rows={codes.map(code=>({key:code.number,onOpen:()=>open(code),cells:[
                <input type="checkbox" aria-label={'Вибрати запис '+studentNumber(code.number)} checked={selected.includes(code.number)} onClick={e=>e.stopPropagation()} onChange={e=>setSelected(current=>e.target.checked?[...new Set([...current,code.number])]:current.filter(n=>n!==code.number))}/>,
                <span className="admin-record-number">{studentNumber(code.number)}</span>,
                code.code?<span className="admin-access-code"><code>{code.code}</code><button className="admin-icon-button" aria-label={'Копіювати код '+studentNumber(code.number)} onClick={e=>{
                  e.stopPropagation();void navigator.clipboard.writeText(code.code!).then(()=>{setCopyNotice('Код скопійовано');window.setTimeout(()=>setCopyNotice(''),2500);}).catch(()=>setCopyNotice('Не вдалося скопіювати код'));
                }}><Copy size={17} aria-hidden="true"/></button></span>:<span className="admin-hint">{code.code_unavailable}</span>,
                <InlineBuyer number={code.number} buyer={code.full_name} purchasedOn={code.purchased_on} onSaved={reload}/>,
                code.linked_account_id?<div><button className="text-button admin-row-link" onClick={e=>{e.stopPropagation();openUser(code.linked_account_id!);}}>
                  {code.user_full_name||code.user_email||'Відкрити користувача'}</button>{code.user_full_name&&code.user_email&&
                    <small className="admin-user-flags">{code.user_email}</small>}</div>:'—',
                <Status text={codeStatuses[code.status]} kind={code.status}/>,adminDate(code.created_at),adminDate(code.code_activated_at),
              ]}))}/>}
            {tab==='devices' && <Table headings={['№ учня','Ім’я та прізвище','Email','Третій пристрій','Пристрої','Остання активність']}
              empty="Акаунтів із трьома довіреними пристроями немає." rows={devices.map(device=>({key:device.account_id,cells:[
                <button className="text-button admin-row-link" onClick={()=>setDeviceAccountId(device.account_id)} aria-label={device.number===null?'Відкрити акаунт '+(device.email??''):'Відкрити учня '+studentNumber(device.number)}>
                  {device.number===null?'Відкрити':studentNumber(device.number)}</button>,
                device.full_name||'—',device.email||'—',adminDate(device.connected_at),device.device_count+'/3',adminDate(device.last_seen_at),
              ]}))}/>}
            {tab==='audit' && <Table headings={['Дата','Дія','Адміністратор / акаунт','№ учня','Записів','Пристроїв','Причина']}
              empty="Журнал порожній." rows={audit.map(item=>({key:item.id,cells:[adminDate(item.created_at),
                item.action==='liqpay_paid' && item.details ? <details><summary>Купівля PRO через LiqPay · {item.details.amount} {item.details.currency}{item.details.mode==='sandbox'?' (тест)':''}</summary>
                  <p>Замовлення {item.details.order_id}</p><p>Акаунт {item.details.account_id}</p>
                </details> : item.details?.device_ids && (item.action==='admin_end_sessions'||item.action==='admin_unbind_devices') ? <details>
                  <summary>{journalActions[item.action]}</summary>
                  <p>Акаунт <code>{item.target_id}</code></p>
                  <p>Пристрої: {item.details.device_ids.map(id=>id.slice(0,8)).join(', ')||'—'}</p>
                  {item.details.session_ids&&<p>Сеанси ({item.details.session_ids.length}): {item.details.session_ids.map(id=>id.slice(0,8)).join(', ')||'—'}</p>}
                </details> : item.details?.before && item.details.after ? <details><summary>{journalActions[item.action]||'Подія акаунта'}</summary>
                  <p>Ім’я: {item.details.before.full_name||'—'} → {item.details.after.full_name||'—'}</p>
                  <p>Купівля: {purchaseDate(item.details.before.purchased_on??null)} → {purchaseDate(item.details.after.purchased_on??null)}</p>
                </details> : journalActions[item.action]||'Подія акаунта',item.actor||'—',studentNumber(item.number),
                item.affected_accounts??'—',item.affected_devices??'—',item.reason||'—']}))}/>}
          </>}
          {tab==='accesses'&&<AccessPagination offset={offset} count={codes.length} total={total} pageSize={accessPageSize} pages={pages}
            hasMore={hasMore} loading={loading} onPage={setOffset} onSize={size=>{setAccessPageSize(size);setOffset(0);}}/>}
          {tab!=='accesses'&&(offset>0 || hasMore) && <div className="admin-actions admin-pagination">
            <button className="button secondary" disabled={offset===0 || loading} onClick={()=>setOffset(offset-pageSize)}>Попередня</button>
            <span>{offset/pageSize+1}</span>
            <button className="button secondary" disabled={!hasMore || loading} onClick={()=>setOffset(offset+pageSize)}>Наступна</button>
          </div>}
        </section>
        {tab==='devices' && <AdminDeviceActions key={tab} account={account} onDone={reload}/>}
      </>}
    </>}
  </section>;
}
