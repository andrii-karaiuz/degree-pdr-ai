import { useEffect,useRef,useState } from 'react';
import type { ReactNode } from 'react';
import { ChevronRight,ListFilter,RotateCcw,Trash2 } from 'lucide-react';
import { categoryQuery,finishRun,personal } from '../api';
import type { CategoryCode } from '../types';
import type { ClearPreparation,ClearResult,ProgressStatistics,ResetKey,ResetScope,ResetStatus } from '../preferences';
import type { usePreferences } from '../hooks/usePreferences';
import { CategorySettings } from './CategorySettings';
import { Loading,Notice } from './Shared';

function SettingsDialog({open,title,children,busy,confirm,disabled,onConfirm,onClose}:{open:boolean;title:string;children:ReactNode;busy:boolean;confirm:string;disabled?:boolean;onConfirm:()=>void;onClose:()=>void}){
 const dialog=useRef<HTMLDialogElement>(null);
 useEffect(()=>{if(open)dialog.current?.showModal();else dialog.current?.close();},[open]);
 return <dialog ref={dialog} className="confirm-dialog settings-dialog" aria-label={title} onCancel={e=>{e.preventDefault();if(!busy)onClose();}}><h2>{title}</h2>{children}<div className="dialog-actions"><button className="button secondary" autoFocus disabled={busy} onClick={onClose}>Скасувати</button><button className="button primary" disabled={busy||disabled} onClick={onConfirm}>{busy?'ЗАЧЕКАЙТЕ…':confirm}</button></div></dialog>;
}
type Controller=ReturnType<typeof usePreferences>;
const RESET_ACTIONS:{scope:ResetScope;label:string;description:string;success:string}[]=[
 {scope:'tests',label:'Обнулити статистику тестів',description:'Видалить історію навчальних тестів за темами, випадкових, пошукових і найпоширеніших помилок. Закладки, іспити й параметри залишаться. Статистика перераховується з решти історії, тому відповіді іспитів і надалі враховуватимуться.',success:'Історію навчальних тестів видалено. Закладки й іспити збережені; статистику перераховано.'},
 {scope:'bookmarks',label:'Обнулити збережені питання',description:'Видалить усі закладки тестових запитань у всіх категоріях. Історія відповідей, статистика, іспити та закладки теорії не зміняться.',success:'Закладки тестових запитань видалено. Історія, іспити та закладки теорії збережені.'},
 {scope:'exams',label:'Обнулити іспити',description:'Видалить історію тренувальних іспитів, їхні результати й відповіді. Навчальні тести, закладки та параметри залишаться. Загальну статистику буде перераховано.',success:'Історію іспитів і їхні відповіді видалено. Навчальні тести та закладки збережені.'},
 {scope:'all',label:'Скинути все до початкового стану',description:'Видалить усю історію тестів та іспитів, відповіді, помилки, закладки запитань і теорії та прогрес читання. Відновить стандартні категорії, кількість запитань, оформлення, звуки й параметри теорії. Профіль і cookie залишаться.',success:'Усі персональні дані навчання скинуто, стандартні параметри відновлено. Ваш профіль збережено.'},
];
export function SettingsPage({preferences,onCategories,onReset,onDataReset,onSessionsFinished,initialCategories=false,onBack,statisticsRevision=0,activeTraining=false}:{preferences:Controller;onCategories:(codes:CategoryCode[])=>Promise<boolean>;onReset:()=>Promise<boolean>;onDataReset:(result:ClearResult)=>void;onSessionsFinished:()=>void;initialCategories?:boolean;onBack?:()=>void;statisticsRevision?:number;activeTraining?:boolean}){
 const [editing,setEditing]=useState(initialCategories);
 const [stats,setStats]=useState<ProgressStatistics|null>(null);const [statsError,setStatsError]=useState('');const [retry,setRetry]=useState(0);
 const [dialog,setDialog]=useState<'select'|'reset'|'clear-first'|'clear-final'|'finish'|null>(null);const [prepared,setPrepared]=useState<ClearPreparation|null>(null);const [phrase,setPhrase]=useState('');const [busy,setBusy]=useState(false);const [failure,setFailure]=useState('');const [success,setSuccess]=useState('');
 const [scope,setScope]=useState<ResetKey>('tests');const [selection,setSelection]=useState<ResetScope[]>([]);const [status,setStatus]=useState<ResetStatus|null>(null);const [statusError,setStatusError]=useState('');
 const selectedAction=RESET_ACTIONS.find(a=>a.scope===scope)??{label:'Обнулити вибрані дані',description:`Буде видалено: ${scope.split('+').map(s=>s==='tests'?'історію навчальних тестів':s==='bookmarks'?'закладки тестових запитань':'історію іспитів та їхні відповіді').join(', ')}. Невибрані дані, параметри й теорія збережуться. Статистика перераховується з решти історії.`,success:'Вибрані дані очищено однією операцією. Статистику оновлено.'};
 const resetPayload=(next:ResetKey)=>next.includes('+')?{scopes:next.split('+')}:{scope:next};
 useEffect(()=>{const controller=new AbortController();setStats(null);setStatsError('');void personal<ProgressStatistics>('/api/me/statistics?'+categoryQuery(preferences.categories),{signal:controller.signal}).then(v=>{if(!controller.signal.aborted)setStats(v);}).catch(e=>{if(!controller.signal.aborted)setStatsError((e as Error).message);});return()=>controller.abort();},[preferences.categories,statisticsRevision,retry]);
 useEffect(()=>{window.scrollTo({top:0,behavior:'auto'});},[editing]);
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
 if(editing)return <CategorySettings initialEditing selected={preferences.categories} storageWarning={preferences.storageWarning} onBack={()=>onBack?onBack():setEditing(false)} onSave={codes=>{void onCategories(codes).then(ok=>{if(ok)setEditing(false);});}}/>;
 const p=preferences.value;const disabled=preferences.saving||busy;const active=activeTraining||!!status?.active_sessions.length;
 return <section className="settings-page" data-screen="parameters"><h1>Параметри</h1>
  {preferences.error&&<Notice retry={preferences.reload}>{preferences.error}</Notice>}
  {success&&<p className="settings-success" role="status">{success}</p>}
  <section className="settings-section"><h2>Категорії водійських прав</h2><button className="settings-category-row" onClick={()=>setEditing(true)} disabled={disabled}><span className="format-icon red"><ListFilter size={23}/></span><span><strong>Вибір категорій</strong><small>{preferences.categories.length?preferences.categories.join(', '):'Категорії ще не вибрано'}</small></span><ChevronRight size={20}/></button></section>
  <section className="settings-section"><h2>Налаштування тестування</h2><fieldset disabled={disabled} className="settings-fields"><label>Стандартна кількість запитань<select aria-label="Стандартна кількість запитань" value={p.question_count} onChange={e=>void preferences.update({question_count:e.target.value as typeof p.question_count})}><option value="10">10</option><option value="20">20</option><option value="all">Усі доступні</option></select></label>
   <label className="settings-toggle"><span>Автоматично переходити далі</span><input type="checkbox" checked={p.auto_advance} onChange={e=>void preferences.update({auto_advance:e.target.checked})}/></label>
   <label className="settings-toggle"><span>Звуки відповідей</span><input type="checkbox" checked={p.sound_enabled} onChange={e=>void preferences.update({sound_enabled:e.target.checked})}/></label>
  </fieldset></section>
  <section className="settings-section"><h2>Оформлення</h2><fieldset disabled={disabled} className="settings-fields"><label>Тема<select aria-label="Тема оформлення" value={p.color_scheme} onChange={e=>void preferences.update({color_scheme:e.target.value as typeof p.color_scheme})}><option value="light">Світла</option><option value="dark">Темна</option><option value="system">Системна</option></select></label><label>Розмір тексту<select aria-label="Розмір тексту застосунку" value={p.text_size} onChange={e=>void preferences.update({text_size:e.target.value as typeof p.text_size})}><option value="small">Малий</option><option value="standard">Стандартний</option><option value="large">Великий</option></select></label></fieldset></section>
  <section className="settings-section"><h2>Мій прогрес</h2>{statsError?<Notice retry={()=>setRetry(n=>n+1)}>{statsError}</Notice>:!stats?<Loading text="Завантажуємо статистику…"/>:<>
   <dl className="settings-statistics"><div><dt>Унікальних пройдених</dt><dd>{stats.overall.answered_unique}</dd></div><div><dt>Правильних відповідей</dt><dd>{stats.overall.correct_answers}</dd></div><div><dt>Неправильних відповідей</dt><dd>{stats.overall.incorrect_answers}</dd></div><div><dt>У закладках</dt><dd>{stats.overall.bookmarked}</dd></div><div><dt>Завершених іспитів</dt><dd>{stats.overall.completed_exams}</dd></div></dl>
   {stats.selected?<div className="settings-category-progress"><h3>За вибраними категоріями</h3><p>{stats.selected_categories.join(', ')} · {stats.selected.answered_unique} із {stats.selected.total_questions} унікальних запитань · {stats.selected.progress_percent}%</p><progress aria-label="Прогрес за вибраними категоріями" max={stats.selected.total_questions||1} value={stats.selected.answered_unique}/><p>Правильних відповідей: {stats.selected.correct_answers} · Неправильних: {stats.selected.incorrect_answers} · Закладок: {stats.selected.bookmarked} · Завершених іспитів: {stats.selected.completed_exams}</p></div>:<p>Оберіть категорії, щоб побачити прогрес у відповідному навчальному наборі.</p>}
   </>}
  </section>
  <section className="settings-section" aria-label="Керування даними"><h2>Керування даними</h2><button className="button secondary full" disabled={disabled||active||!status} onClick={()=>{setFailure('');setSuccess('');setDialog('reset');}}><RotateCcw size={17}/> Відновити стандартні параметри</button>
   {statusError&&<Notice retry={()=>setRetry(n=>n+1)}>{statusError}</Notice>}
   {!status&&!statusError&&<p role="status">Перевіряємо активні сесії…</p>}
   {active&&<div className="settings-active-warning"><p>Спочатку завершіть або скасуйте активні тести та іспити. Скидання недоступне, доки вони тривають.</p><button className="button secondary" disabled={disabled||!status} onClick={()=>{setFailure('');setDialog('finish');}}>Завершити активні сесії</button></div>}
   <button className="settings-category-row reset-panel-entry" disabled={disabled||active||!status} onClick={()=>{setSelection([]);setFailure('');setSuccess('');setDialog('select');}}><span className="format-icon red"><Trash2 size={21}/></span><span><strong>Обнулити дані</strong><small>Вибіркове або повне очищення прогресу</small></span><ChevronRight size={20}/></button>
  </section>
  <p className="developer-credit">Розроблено karaiuz</p>
  <SettingsDialog open={dialog!==null} title={dialog==='select'?'Обнулити дані':dialog==='reset'?'Відновити стандартні параметри?':dialog==='finish'?'Завершити активні сесії?':dialog==='clear-final'?'Остаточне підтвердження':selectedAction.label+'?'} busy={busy} confirm={dialog==='select'?'Обнулити вибране':dialog==='reset'?'Відновити':dialog==='finish'?'Завершити сесії':scope==='all'&&dialog==='clear-first'?'Перейти до підтвердження':'Підтвердити скидання'} disabled={dialog==='select'?!selection.length:(dialog==='clear-first'||dialog==='clear-final')&&(!prepared||dialog==='clear-final'&&phrase!=='ОЧИСТИТИ')} onClose={close} onConfirm={()=>void action()}>
   {dialog==='select'?<div className="reset-selection"><p>Виберіть дані для видалення. Кілька пунктів буде обнулено разом.</p>{RESET_ACTIONS.filter(a=>a.scope!=='all').map(a=><label key={a.scope}><input type="checkbox" checked={selection.includes(a.scope)} onChange={e=>setSelection(s=>e.target.checked?[...s,a.scope]:s.filter(v=>v!==a.scope))}/><span>{a.label.replace('збережені питання','збережені запитання').replace('Обнулити іспити','Обнулити історію іспитів')}</span></label>)}<p className="settings-footnote">Тести, закладки та іспити очищаються незалежно. Невибрані дані, параметри й теорія збережуться.</p><button className="settings-reset-button" onClick={()=>{setSelection([]);void openClear('all');}}>Скинути все до початкового стану</button></div>:dialog==='reset'?<p>Категорії буде скасовано; кількість — 20, тема — системна, текст — стандартний, автоперехід і звуки — вимкнено. Історія та закладки збережуться.</p>:dialog==='finish'?<p>Буде завершено активні сесії ({status?.active_sessions.length??0}). Іспити отримають результат дострокового завершення. Уже збережені відповіді залишаться в історії. Очищення даних ця дія не виконує.</p>:<>
    <p>{selectedAction.description} Дія незворотна.</p>
    {prepared&&<p className="reset-preview">{scope==='all'?`Відповідей: ${prepared.preview.answers}. Навчальних сесій: ${prepared.preview.training_sessions}. Іспитів: ${prepared.preview.exam_sessions}. Закладок запитань: ${prepared.preview.bookmarks}. Закладок теорії: ${prepared.preview.theory_bookmarks}.`:scope.split('+').map(s=>s==='tests'?`Навчальних сесій: ${prepared.preview.training_sessions}, відповідей у них: ${prepared.preview.test_answers}.`:s==='bookmarks'?`Закладок тестових запитань: ${prepared.preview.bookmarks}.`:`Іспитів: ${prepared.preview.exam_sessions}, відповідей у них: ${prepared.preview.exam_answers}.`).join(' ')}</p>}
    {dialog==='clear-final'&&<label className="clear-confirmation">Для підтвердження введіть ОЧИСТИТИ<input aria-label="Підтвердження очищення" value={phrase} autoComplete="off" onChange={e=>setPhrase(e.target.value)}/></label>}
    <p className="settings-footnote">Підтвердження діє 5 хвилин. Зміна даних потребуватиме нового підтвердження.</p>
   </>}
   {failure&&<Notice>{failure}</Notice>}
  </SettingsDialog>
 </section>;
}
