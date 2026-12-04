import {CabinetMenu,cabinetPages} from './CabinetMenu';
import { useEffect,useRef,useState } from 'react';
import type { ReactNode } from 'react';
import { ArrowLeft,Bell,ChevronRight,RotateCcw,Trash2 } from 'lucide-react';
import { finishRun,personal } from '../api';
import type { CategoryCode } from '../types';
import type { ClearPreparation,ClearResult,ResetKey,ResetScope,ResetStatus } from '../preferences';
import type { usePreferences } from '../hooks/usePreferences';
import { androidOfflineAvailable } from '../offline/storage';
import { studyRequiresBrowser } from '../offline/connection';
import { CategorySettings } from './CategorySettings';
import { AccountSettings } from './AccountSettings';
import { UserLeaderboard } from './UserLeaderboard';
import type { AccountAccess } from '../api';
import { questionProgress } from '../hooks/useProgressStatistics';
import type { useProgressStatistics } from '../hooks/useProgressStatistics';
import { Loading,Notice } from './Shared';
import { Forum } from './Forum';
import { MenuChevron } from './MenuIcons';
import { LearningSettingsFields } from './LearningSettingsFields';
import { NotificationSettings } from './NotificationSettings';
import { LearningStreak } from './LearningStreak';
import { ProOfferSpot } from './ProInterest';

function SettingsDialog({open,title,children,busy,confirm,disabled,onConfirm,onClose}:{open:boolean;title:string;children:ReactNode;busy:boolean;confirm:string;disabled?:boolean;onConfirm:()=>void;onClose:()=>void}){
 const dialog=useRef<HTMLDialogElement>(null);
 useEffect(()=>{if(open)dialog.current?.showModal();else dialog.current?.close();},[open]);
 return <dialog ref={dialog} className="confirm-dialog settings-dialog" aria-label={title} onCancel={e=>{e.preventDefault();if(!busy)onClose();}}><h2>{title}</h2>{children}<div className="dialog-actions"><button className="button secondary" autoFocus disabled={busy} onClick={onClose}>Скасувати</button><button className="button primary" disabled={busy||disabled} onClick={onConfirm}>{busy?'ЗАЧЕКАЙТЕ…':confirm}</button></div></dialog>;
}
function cabinetRoute(){
 const [,route,topic]=location.hash.split('?')[0].split('/');
 if(route==='forum'&&topic)return 'forum/'+topic;
 if(route==='notifications')return route;
 return route==='login'?'login':cabinetPages.find(p=>p[0]===route)?.[0]||'home';
}
type Controller=ReturnType<typeof usePreferences>;
const RESET_ACTIONS:{scope:ResetScope;label:string;description:string;success:string}[]=[
 {scope:'tests',label:'Обнулити статистику тестів',description:'Видалить історію навчальних тестів за темами, випадкових, пошукових і найпоширеніших помилок. Закладки, іспити й параметри залишаться. Статистика перераховується з решти історії, тому відповіді іспитів і надалі враховуватимуться.',success:'Історію навчальних тестів видалено. Закладки й іспити збережені; статистику перераховано.'},
 {scope:'bookmarks',label:'Обнулити збережені питання',description:'Видалить усі закладки тестових запитань у всіх категоріях. Історія відповідей, статистика, іспити та закладки теорії не зміняться.',success:'Закладки тестових запитань видалено. Історія, іспити та закладки теорії збережені.'},
 {scope:'exams',label:'Обнулити іспити',description:'Видалить історію тренувальних іспитів, їхні результати й відповіді. Навчальні тести, закладки та параметри залишаться. Загальну статистику буде перераховано.',success:'Історію іспитів і їхні відповіді видалено. Навчальні тести та закладки збережені.'},
 {scope:'all',label:'Скинути все до початкового стану',description:'Видалить усю історію тестів та іспитів, відповіді, помилки, закладки запитань і теорії та прогрес читання. Відновить стандартні категорії, кількість запитань, оформлення, звуки й параметри теорії. Профіль і cookie залишаться.',success:'Усі персональні дані навчання скинуто, стандартні параметри відновлено. Ваш профіль збережено.'},
];
export function SettingsPage({preferences,onCategories,onReset,onDataReset,onSessionsFinished,initialAccountLogin=false,initialProgress=false,account,progressStats,onAccountChange,onAdmin,statisticsRevision=0,activeTraining=false}:{preferences:Controller;onCategories:(codes:CategoryCode[])=>Promise<boolean>;onReset:()=>Promise<boolean>;onDataReset:(result:ClearResult)=>void;onSessionsFinished:()=>void;initialAccountLogin?:boolean;initialProgress?:boolean;account?:AccountAccess;onAccountChange?:(account:AccountAccess)=>void;progressStats:ReturnType<typeof useProgressStatistics>;onAdmin?:()=>void;statisticsRevision?:number;activeTraining?:boolean}){
 const [page,setPage]=useState(cabinetRoute);
 const pageRef=useRef(page);
 const positions=useRef<Record<string,number>>({});
 function navigate(next:string){
  const hash=next==='inbox'?'#notifications':next==='home'?'#parameters':'#parameters/'+next;
  history.pushState({},'',hash);
  window.dispatchEvent(new PopStateEvent('popstate'));
 }
 useEffect(()=>{
  function change(){const next=cabinetRoute();if(next===pageRef.current)return;
   positions.current[pageRef.current]=window.scrollY;pageRef.current=next;setPage(next);
   requestAnimationFrame(()=>{document.getElementById('cabinet-heading')?.focus({preventScroll:true});window.scrollTo(0,positions.current[next]||0);});}
  window.addEventListener('hashchange',change);window.addEventListener('popstate',change);
  return()=>{window.removeEventListener('hashchange',change);window.removeEventListener('popstate',change);};
 },[]);
 const {data:stats,error:statsError,reload:reloadStats}=progressStats;
 useEffect(()=>{reloadStats();},[reloadStats]);
 useEffect(()=>{
  if(page==='login' && account?.authenticated){
   history.replaceState({},'','#parameters');
   window.dispatchEvent(new PopStateEvent('popstate'));
  }
 },[page,account?.authenticated]);
 const [retry,setRetry]=useState(0);
 const progress=stats && !statsError ? questionProgress(stats) : undefined;
 const progressHeading=useRef<HTMLHeadingElement>(null);
 const [dialog,setDialog]=useState<'select'|'reset'|'clear-first'|'clear-final'|'finish'|null>(null);const [prepared,setPrepared]=useState<ClearPreparation|null>(null);const [phrase,setPhrase]=useState('');const [busy,setBusy]=useState(false);const [failure,setFailure]=useState('');const [success,setSuccess]=useState('');
 const [scope,setScope]=useState<ResetKey>('tests');const [selection,setSelection]=useState<ResetScope[]>([]);const [status,setStatus]=useState<ResetStatus|null>(null);const [statusError,setStatusError]=useState('');
 const selectedAction=RESET_ACTIONS.find(a=>a.scope===scope)??{label:'Обнулити вибрані дані',description:`Буде видалено: ${scope.split('+').map(s=>s==='tests'?'історію навчальних тестів':s==='bookmarks'?'закладки тестових запитань':'історію іспитів та їхні відповіді').join(', ')}. Невибрані дані, параметри й теорія збережуться. Статистика перераховується з решти історії.`,success:'Вибрані дані очищено однією операцією. Статистику оновлено.'};
 const resetPayload=(next:ResetKey)=>next.includes('+')?{scopes:next.split('+')}:{scope:next};
 useEffect(()=>{
  if(!initialProgress||preferences.loading)return;
  const frame=requestAnimationFrame(()=>{
   document.getElementById('cabinet-heading')?.focus({preventScroll:true});
   window.scrollTo({top:0,behavior:'auto'});
  });
  return()=>cancelAnimationFrame(frame);
 },[initialProgress,preferences.loading]);
 useEffect(()=>{const controller=new AbortController();setStatus(null);setStatusError('');void personal<ResetStatus>('/api/me/progress/reset-status',{signal:controller.signal}).then(v=>{if(!controller.signal.aborted)setStatus(v);}).catch(e=>{if(!controller.signal.aborted)setStatusError((e as Error).message);});return()=>controller.abort();},[statisticsRevision,retry]);
 async function openClear(next:ResetKey){
  setScope(next);setDialog('clear-first');setPrepared(null);setPhrase('');setFailure('');setSuccess('');setBusy(true);
  try{setPrepared(await personal<ClearPreparation>('/api/me/progress/prepare',{method:'POST',body:JSON.stringify({confirmation:'prepare',...resetPayload(next)})}));}
  catch(e){setFailure((e as Error).message);setRetry(n=>n+1);}finally{setBusy(false);}
 }
 async function action(){
  if(dialog==='select'){const key=RESET_ACTIONS.filter(a=>selection.includes(a.scope)&&a.scope!=='all').map(a=>a.scope).join('+') as ResetKey;await openClear(key);return;}
  setBusy(true);setFailure('');
  try{
   if(dialog==='reset'){if(await onReset()){setDialog(null);setSuccess('Стандартні параметри відновлено. Історія та закладки збережені.');}else setFailure('Не вдалося відновити параметри. Спробуйте ще раз.');}
   else if(dialog==='finish'){
    for(const session of status?.active_sessions??[])await finishRun(session.id);
    onSessionsFinished();setDialog(null);setSuccess('Активні сесії завершено. Збережені відповіді залишилися в історії.');setRetry(n=>n+1);
   }else if(dialog==='clear-first'&&scope==='all'){setPhrase('');setDialog('clear-final');}
   else if(prepared&&(dialog==='clear-first'||dialog==='clear-final')){
    const result=await personal<ClearResult>('/api/me/progress/clear',{method:'POST',body:JSON.stringify({...resetPayload(scope),confirmation_token:prepared.confirmation_token,confirmation_text:scope==='all'?phrase:'ОЧИСТИТИ'})});
    onDataReset(result);setDialog(null);setPrepared(null);setPhrase('');setSuccess(selectedAction.success);setRetry(n=>n+1);
   }
  }catch(e){setFailure((e as Error).message);}finally{setBusy(false);}
 }
 function close(){if(!busy){setDialog(null);setPrepared(null);setPhrase('');setFailure('');}}
 if(preferences.loading)return <Loading text="Завантажуємо параметри…"/>;
 const disabled=preferences.saving||busy;const active=activeTraining||!!status?.active_sessions.length;
 const settings=<LearningSettingsFields value={preferences.value} disabled={disabled}
   onChange={patch=>void preferences.update(patch)}/>;
 const notificationSettingsLink=<section className="cabinet-setting-group" aria-label="Сповіщення">
   <button type="button" className="cabinet-menu-card notification-settings-link" onClick={()=>navigate('notifications')}>
     <Bell size={22} aria-hidden="true"/><strong>Сповіщення</strong><MenuChevron/>
   </button>
 </section>;
 const dataManagement=<section className="cabinet-setting-group" aria-label="Керування даними"><h2>Керування даними</h2>
   {androidOfflineAvailable()&&<a className="button secondary full" href="#offline">
     {account?.admin&&!studyRequiresBrowser()?'Підготовка дослідницького пристрою':'Офлайн-навчання'}</a>}
   <button className="button secondary full" disabled={disabled||active||!status} onClick={()=>{setFailure('');setSuccess('');setDialog('reset');}}><RotateCcw size={17}/> Відновити стандартні параметри</button>
   {statusError&&<Notice retry={()=>setRetry(n=>n+1)}>{statusError}</Notice>}
   {!status&&!statusError&&<p role="status">Перевіряємо активні сесії…</p>}
   {active&&<div className="settings-active-warning"><p>Спочатку завершіть або скасуйте активні тести та іспити. Скидання недоступне, доки вони тривають.</p><button className="button secondary" disabled={disabled||!status} onClick={()=>{setFailure('');setDialog('finish');}}>Завершити активні сесії</button></div>}
   <button className="settings-category-row reset-panel-entry" disabled={disabled||active||!status} onClick={()=>{setSelection([]);setFailure('');setSuccess('');setDialog('select');}}><span className="format-icon red"><Trash2 size={21}/></span><span><strong>Обнулити дані</strong><small>Вибіркове або повне очищення прогресу</small></span><ChevronRight size={20}/></button>
  </section>;
 const forumPage=page==='forum'||page.startsWith('forum/');
 const forumDetail=forumPage?page.slice('forum/'.length):'';
 return <section className="settings-page" data-screen="parameters">{page!=='home'&&page!=='categories'&&<button className={forumPage?'back-link forum-back':'back-link'} onClick={()=>navigate(forumDetail?'forum':page==='notifications'?'settings':'home')}><ArrowLeft size={16}/> {forumDetail?'До форуму':'Назад'}</button>}<h1 id="cabinet-heading" tabIndex={-1} hidden={page==='categories'}>{forumPage?'Форум':page==='login'?'Вхід до кабінету':page==='notifications'?'Сповіщення':cabinetPages.find(p=>p[0]===page)?.[1]||'Кабінет'}</h1>
  <AccountSettings page={page} activeTraining={active} initialLogin={initialAccountLogin} onAdmin={onAdmin} progress={progress} onAccountChange={onAccountChange} settings={settings} notificationSettingsLink={notificationSettingsLink} dataManagement={dataManagement}>

  <div hidden={page!=='categories'}><CategorySettings initialEditing selected={preferences.categories} storageWarning={preferences.storageWarning} onBack={()=>navigate('home')} onSave={codes=>{void onCategories(codes).then(ok=>{if(ok)navigate('home');});}}/></div>
  {page==='notifications'&&account?.authenticated&&<NotificationSettings/>}
  {page==='home'&&<ProOfferSpot placement="cabinet"/>}
  <section hidden={page!=='home'} className="settings-section" id="settings-progress" aria-labelledby="progress-heading"><h2 id="progress-heading" ref={progressHeading} tabIndex={-1}>Мій прогрес</h2>{statsError?<Notice retry={reloadStats}>{statsError}</Notice>:!stats?<Loading text="Завантажуємо статистику…"/>:<>
   {!account?.authenticated && <p className="cabinet-muted">Прогрес гостьового профілю цього браузера.</p>}
   {account?.authenticated && stats.overall.answered_unique===0 && stats.overall.completed_exams===0 && <p className="cabinet-muted">У цьому акаунті ще немає відповідей або завершених іспитів.</p>}
   <dl className="settings-statistics"><div><dt>Унікальних правильно розв’язаних</dt><dd>{(stats.selected??stats.overall).correct_unique}</dd></div><div><dt>Правильних спроб</dt><dd>{stats.overall.correct_answers}</dd></div><div><dt>Помилкових спроб</dt><dd>{stats.overall.incorrect_answers}</dd></div><div><dt>Завершених іспитів</dt><dd>{stats.overall.completed_exams}</dd></div></dl>

   </>}
   {page==='home'&&account?.authenticated&&<LearningStreak revision={statisticsRevision}/>}
  </section>
  {!account?.authenticated&&page==='home'&&<button className="button secondary" onClick={()=>navigate('login')}>Увійти / Реєстрація</button>}
  <CabinetMenu hidden={page!=='home'} authenticated={account?.authenticated} onSelect={navigate}/>
  {forumPage&&account?.authenticated&&<Forum route={forumDetail} onTopic={id=>navigate('forum/'+id)}/>}
  <div hidden={page!=='leaderboard'}><UserLeaderboard revision={statisticsRevision}/></div>
  {preferences.error&&<Notice retry={preferences.reload}>{preferences.error}</Notice>}
  {success&&<p className="settings-success" role="status">{success}</p>}

  </AccountSettings>
  <p className="developer-credit">Розроблено karaiuz</p>
  <SettingsDialog open={dialog!==null} title={dialog==='select'?'Обнулити дані':dialog==='reset'?'Відновити стандартні параметри?':dialog==='finish'?'Завершити активні сесії?':dialog==='clear-final'?'Остаточне підтвердження':selectedAction.label+'?'} busy={busy} confirm={dialog==='select'?'Обнулити вибране':dialog==='reset'?'Відновити':dialog==='finish'?'Завершити сесії':scope==='all'&&dialog==='clear-first'?'Перейти до підтвердження':'Підтвердити скидання'} disabled={dialog==='select'?!selection.length:(dialog==='clear-first'||dialog==='clear-final')&&(!prepared||dialog==='clear-final'&&phrase!=='ОЧИСТИТИ')} onClose={close} onConfirm={()=>void action()}>
   {dialog==='select'?<div className="reset-selection"><p>Виберіть дані для видалення. Кілька пунктів буде обнулено разом.</p>{RESET_ACTIONS.filter(a=>a.scope!=='all').map(a=><label key={a.scope}><input type="checkbox" checked={selection.includes(a.scope)} onChange={e=>setSelection(s=>e.target.checked?[...s,a.scope]:s.filter(v=>v!==a.scope))}/><span>{a.label.replace('збережені питання','збережені запитання').replace('Обнулити іспити','Обнулити історію іспитів')}</span></label>)}<p className="settings-footnote">Тести, закладки та іспити очищаються незалежно. Невибрані дані, параметри й теорія збережуться.</p><button className="settings-reset-button" onClick={()=>{setSelection([]);void openClear('all');}}>Скинути все до початкового стану</button></div>:dialog==='reset'?<p>Категорії буде скасовано; кількість — 20, тема — системна, текст — стандартний, автоперехід і звуки — вимкнено. Історія та закладки збережуться.</p>:dialog==='finish'?<p>Буде завершено активні сесії ({status?.active_sessions.length??0}). Іспити отримають результат дострокового завершення. Уже збережені відповіді залишаться в історії. Очищення даних ця дія не виконує.</p>:<>
    <p>{selectedAction.description} Дія незворотна.</p>
    {account?.authenticated&&scope!=='bookmarks'&&<p className="settings-footnote">Зароблені рейтингові бали збережуться. Повторне проходження вже зарахованих запитань і тем не дасть додаткових балів.</p>}
    {prepared&&<p className="reset-preview">{scope==='all'?`Відповідей: ${prepared.preview.answers}. Навчальних сесій: ${prepared.preview.training_sessions}. Іспитів: ${prepared.preview.exam_sessions}. Закладок запитань: ${prepared.preview.bookmarks}. Закладок теорії: ${prepared.preview.theory_bookmarks}.`:scope.split('+').map(s=>s==='tests'?`Навчальних сесій: ${prepared.preview.training_sessions}, відповідей у них: ${prepared.preview.test_answers}.`:s==='bookmarks'?`Закладок тестових запитань: ${prepared.preview.bookmarks}.`:`Іспитів: ${prepared.preview.exam_sessions}, відповідей у них: ${prepared.preview.exam_answers}.`).join(' ')}</p>}
    {dialog==='clear-final'&&<label className="clear-confirmation">Для підтвердження введіть ОЧИСТИТИ<input aria-label="Підтвердження очищення" value={phrase} autoComplete="off" onChange={e=>setPhrase(e.target.value)}/></label>}
    <p className="settings-footnote">Підтвердження діє 5 хвилин. Зміна даних потребуватиме нового підтвердження.</p>
   </>}
   {failure&&<Notice>{failure}</Notice>}
  </SettingsDialog>
 </section>;
}
