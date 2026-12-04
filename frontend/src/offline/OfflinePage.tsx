import { ArrowLeft, HardDriveDownload, RefreshCw } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { accountCall } from '../accountApi';
import { ApiError, ensureSession, resetAnonymousSession } from '../api';
import type { AccountAccess } from '../api';
import { AdminConfirmation } from '../components/AdminConfirmation';
import { LearningSettingsFields } from '../components/LearningSettingsFields';
import { clock, forgetSession, hasProfiles } from './storage';
import type { Vault } from './storage';
import { containsPending, mergeSyncUpdate, organizerStatus, prepare, recordTime, saveVault, synchronize, synchronizeDevice, unlock, withDownloadNetwork } from './service';
import type { Unlocked } from './service';
import {useMedia} from './media';
import {Layout} from '../components/Layout';
import type {Tab,TestProgress} from '../components/Layout';
import {CabinetMenu,cabinetPages} from '../components/CabinetMenu';
import {CategorySettings} from '../components/CategorySettings';
import {TheoryPage} from '../components/TheoryPage';
import type {ReadingState} from '../theory';
import {DEFAULT_PREFERENCES} from '../preferences';
import type {Preferences} from '../preferences';
import {usePreferenceAppearance} from '../hooks/usePreferences';
import {OfflinePractice} from './OfflinePractice';
import {Notice} from '../components/Shared';
import {StudyEntry} from '../components/StudyEntry';
import {ProgressAvatar} from '../components/ProgressAvatar';
import {offlinePracticeProgress} from './progress';
import {OfflineResearch} from './OfflineResearch';
import {OfflineExam} from './OfflineExam';
import {ResearchDevice} from './ResearchDevice';
import {studyRequiresBrowser} from './connection';
import './offline.css';

const mib=(size:number)=>`${(size/1048576).toLocaleString('uk-UA',{maximumFractionDigits:1})} МіБ`;

export function OfflinePage({account:initial,connection,initialProfile,onProfile,onForgetProfile}:{account?:AccountAccess;
  connection?:boolean;initialProfile?:{profile:Unlocked;alias:string};
  onProfile?:(profile:Unlocked,alias:string)=>void;onForgetProfile?:()=>void;
}){
  const [account,setAccount]=useState(initial);
  useEffect(()=>{if(initial)setAccount(initial);},[initial]);
  const [connected,setConnected]=useState(Boolean(initial?.authenticated));
  const [stored,setStored]=useState<boolean>();
  const [alias,setAlias]=useState('');
  const [pin,setPin]=useState('');
  const [profile,setProfile]=useState(initialProfile?.profile);
  const [route,setRoute]=useState(()=>location.hash);
  const [testProgress,setTestProgress]=useState<TestProgress>();
  const page=route.split('/')[1]??'sync';
  const study=page==='pilot',exam=page==='exam';
  const webStudy=studyRequiresBrowser();
  const identity=useRef(initialProfile?.alias??'');
  const currentProfile=useRef<Unlocked|undefined>(undefined);
  currentProfile.current=profile;
  const writes=useRef(Promise.resolve());
  const preferences=profile?.data.preferences??DEFAULT_PREFERENCES;
  usePreferenceAppearance(preferences);
  function navigate(next:string){
    location.hash=next==='sync'?'#offline':'#offline/'+next;
    setRoute(location.hash);
    window.scrollTo(0,0);
  }
  useEffect(()=>{
    const update=()=>setRoute(location.hash);
    window.addEventListener('hashchange',update);window.addEventListener('popstate',update);
    return()=>{window.removeEventListener('hashchange',update);window.removeEventListener('popstate',update);};
  },[]);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [summary,setSummary]=useState<Awaited<ReturnType<typeof organizerStatus>>>();
  const [failures,setFailures]=useState(0);
  const [progress,setProgress]=useState<{done:number;total:number;label:string}>();
  const [busy,setBusy]=useState(false);
  const [syncState,setSyncState]=useState<'syncing'|'failed'>();
  const [available,setAvailable]=useState<boolean>();
  const [required,setRequired]=useState<number>();
  const [free,setFree]=useState<number>();
  const [wifiOnly,setWifiOnly]=useState(webStudy);
  const [downloading,setDownloading]=useState(false);
  const lastPull=useRef(0);
  const active=useRef<AbortController|null>(null);
  useEffect(()=>()=>active.current?.abort(),[]);
  useEffect(()=>{void hasProfiles().then(setStored).catch(e=>setError(e.message));},[]);
  useEffect(()=>{
    if(page!=='sync')return;
    let live=true;
    void clock().then(value=>{if(live)setFree(value.free);}).catch(()=>{});
    if(connected&&account?.authenticated)void accountCall<{required_bytes?:number}>('/offline/status').then(value=>{
      if(live){setAvailable(true);setRequired(value.required_bytes);}
    })
      .catch(error=>{if(live&&error instanceof ApiError&&[403,404].includes(error.status))setAvailable(webStudy?false:undefined);});
    return()=>{live=false;};
  },[account?.authenticated,connected,page,webStudy]);
  useEffect(()=>{
    if(webStudy||!account?.admin||!account.recent_confirmation||!connected)return;
    let current=true;
    void organizerStatus().then(value=>{if(current)setSummary(value);}).catch(()=>{});
    return()=>{current=false;};
  },[account?.admin,account?.recent_confirmation,connected,webStudy]);

  async function perform(operation:(signal:AbortSignal)=>Promise<void>){
    if(active.current)return;
    const controller=new AbortController();active.current=controller;
    setBusy(true);setError('');setNotice('');setProgress(undefined);
    try{await operation(controller.signal);}catch(e){if(!controller.signal.aborted)setError((e as Error).message);}
    finally{active.current=null;setBusy(false);setProgress(undefined);}
  }

  async function readConnection(){
    if(connection===false){setConnected(false);setAccount(undefined);setSummary(undefined);return;}
    try{
      resetAnonymousSession();
      const {account:current}=await ensureSession();setAccount(current);setConnected(true);
      if(!current?.admin||!current.recent_confirmation)setSummary(undefined);
      return current;
    }catch{setConnected(false);setAccount(undefined);setSummary(undefined);return undefined;}
  }

  async function sync(current:Unlocked,signal:AbortSignal){
    setSyncState('syncing');
    try{
      await synchronize({...current},(done,total)=>setProgress({done,total,label:'Синхронізуємо дані'}),signal,async(before,next)=>{
        const save=writes.current.then(async()=>{
          const latest=currentProfile.current;
          if(!latest||latest.id!==current.id)throw new Error('Автономний профіль закрито.');
          const data=mergeSyncUpdate(latest.data,before,next);
          await saveVault(latest,data);
          retain({...latest,data});
        });
        writes.current=save.catch(()=>undefined);
        await save;
      });
      lastPull.current=Date.now();
      setSyncState(undefined);
    }catch(error){
      setSyncState('failed');
      throw error;
    }
  }

  useEffect(()=>{
    async function reconnect(){
      if(active.current||(!webStudy&&page!=='sync')||testProgress)return;
      const current=await readConnection();
      const latest=currentProfile.current;
      if(latest&&current?.authenticated&&current.id===latest.data.permit.owner&&
          (containsPending(latest.data)||webStudy&&Date.now()-lastPull.current>60_000)){
        void perform(signal=>sync(latest,signal));
      }
    }
    const visible=()=>{if(document.visibilityState==='visible')void reconnect();};
    const timer=window.setInterval(visible,30_000);
    void reconnect();
    window.addEventListener('online',visible);document.addEventListener('visibilitychange',visible);
    return()=>{clearInterval(timer);window.removeEventListener('online',visible);document.removeEventListener('visibilitychange',visible);};
  // Reconnect handlers only change when the unlocked vault or its outbox changes.
  },[profile?.id,page,connection,testProgress,webStudy]);

  function retain(next:Unlocked){
    currentProfile.current=next;
    setProfile(next);
    onProfile?.(next,identity.current);
  }

  async function openProfile(){
    const next=await unlock(alias,pin);
    await recordTime(next.data);
    const current=await readConnection();
    if(!current?.authenticated||current.id!==next.data.permit.owner){
      if(current?.authenticated)await accountCall('/logout','POST');
      await forgetSession();resetAnonymousSession();setAccount(undefined);
      window.dispatchEvent(new Event('pdr-offline-lock'));
    }
    identity.current=alias.trim();retain(next);setPin('');setAlias('');
    navigate(page!=='sync'&&(!study||next.data.research)?route.split('/').slice(1).join('/'):'tests');
  }

  async function lock(){
    const current=await readConnection();
    if(current?.authenticated){
      try{await accountCall('/logout','POST');}catch{/* The native cookie still must be discarded. */}
    }
    await forgetSession();resetAnonymousSession();onForgetProfile?.();
    history.replaceState(null,'',profile?.data.permit.organizer?'/?auth=password':'/#offline');location.reload();
  }

  async function download(signal:AbortSignal){
    setDownloading(true);
    try{
      const next=await withDownloadNetwork(wifiOnly,signal,downloadSignal=>prepare(alias,pin,value=>{
        const transfer=value.transferBytes===undefined?mib(value.bytes):`${mib(value.bytes)} із ${mib(value.transferBytes)}`;
        setRequired(value.requiredBytes);
        setProgress({...value,label:`Передано ${transfer}`});
      },downloadSignal));
      identity.current=alias.trim();setStored(true);retain(next);setPin('');setAlias('');setNotice('Матеріали перевірено й збережено.');
    }finally{setDownloading(false);}
  }

  async function commit(data:Vault){
    if(!profile)return;
    const changes=Object.fromEntries(Object.entries(data).filter(([key,value])=>value!==profile.data[key as keyof Vault]));
    const save=writes.current.then(async()=>{
      const current=currentProfile.current;
      if(!current||current.id!==profile.id)return;
      const proposed={...current.data,...changes};
      const next={...current,data:mergeSyncUpdate(proposed,profile.data,current.data)};
      await saveVault(current,next.data);
      retain(next);
    });
    writes.current=save.catch(()=>undefined);
    await save;
  }
  const updatePreferences=(patch:Partial<Preferences>)=>profile?commit({...profile.data,preferences:{...preferences,...patch},
    pendingPreferences:webStudy||profile.data.pendingPreferences}):Promise.resolve();
  const tab:Tab=page==='theory'?'Теорія':exam?'Іспит':['tests','pilot'].includes(page)?'Тести':'Параметри';
  function tabRoute(target:Tab){
    if(busy)return;
    navigate({'Тести':'tests','Теорія':'theory','Іспит':'exam','Параметри':'cabinet'}[target]);
  }
  const shell=(content:React.ReactNode)=><Layout tab={tab} onTab={tabRoute} onHome={()=>tabRoute('Тести')}
    onAccount={()=>tabRoute('Параметри')} authenticated login={identity.current||account?.login}
    testProgress={testProgress} focusMode={!!testProgress}>{content}</Layout>;
  const researchLink=!webStudy&&profile?.data.research&&<StudyEntry href="#offline/pilot" offline/>;
  if(profile&&study)return shell(!webStudy&&profile.data.research?
    <OfflineResearch data={profile.data} pack={profile.pack} commit={commit} close={()=>navigate('tests')} onProgress={setTestProgress}/>:
    <section className="settings-page"><h1>Дослідження навчання</h1>
      <Notice>{webStudy?'Продовжуйте поточне дослідження у вебверсії Google Chrome.':'Дослідницькі завдання для цього профілю ще не підготовлено. Підключіть телефон і оновіть матеріали.'}</Notice>
      <button className="button secondary" onClick={()=>navigate('sync')}>До автономного профілю</button>
    </section>);
  if(profile&&exam)return shell(<OfflineExam data={profile.data} pack={profile.pack} commit={commit}
    close={()=>navigate('tests')} onProgress={setTestProgress}/>);
  if(profile&&page==='theory')return shell(<OfflineTheory profile={profile} route={route} commit={commit}/>);
  if(profile&&(page==='tests'||page==='history'))return shell(<>
    {page==='tests'&&!testProgress&&researchLink}
    <OfflinePractice key={page+profile.id} profile={profile} preferences={preferences} history={page==='history'}
      commit={commit} onCategories={()=>navigate('categories')} onProgress={setTestProgress}/>
  </>);
  if(profile&&page==='categories')return shell(<CategorySettings initialEditing selected={preferences.categories} storageWarning=""
    onBack={()=>navigate('cabinet')} onSave={codes=>void perform(async()=>{await updatePreferences({categories:codes});navigate('cabinet');})}/>);
  if(profile&&page==='settings')return shell(<section className="settings-page" data-screen="parameters">
    <button className="back-link" onClick={()=>navigate('cabinet')}><ArrowLeft size={16}/> Назад</button><h1>Налаштування</h1>
    <LearningSettingsFields value={preferences} disabled={busy}
      onChange={patch=>void perform(()=>updatePreferences(patch))}/>
    <section className="cabinet-setting-group"><h2>Офлайн-навчання</h2><button className="button secondary" onClick={()=>navigate('sync')}>Матеріали та синхронізація</button></section>
    {error&&<Notice>{error}</Notice>}
  </section>);
  if(profile&&page==='cabinet')return shell(<OfflineCabinet profile={profile} identity={identity.current} navigate={navigate}
    researchLink={researchLink} onLock={()=>void perform(lock)} busy={busy}/>);
  if(profile&&['leaderboard','profile','forum','inbox','pro'].includes(page))return shell(<section className="settings-page">
    <button className="back-link" onClick={()=>navigate('cabinet')}><ArrowLeft size={16}/> Назад</button>
    <h1>{cabinetPages.find(item=>item[0]===page)?.[1]??(page==='pro'?'Доступ PRO':'Сповіщення')}</h1>
    <Notice>Підключіться та увійдіть до свого акаунта, щоб завантажити актуальні дані цього розділу.</Notice>
    <button className="button secondary" onClick={()=>navigate('sync')}>До синхронізації</button>
  </section>);
  const management=<section className="offline-page settings-page" data-screen="android-offline">
    <header className="offline-heading"><a className="back-link" href={profile?'#offline/cabinet':account?.authenticated?'#parameters/settings':'#'}><ArrowLeft size={17}/> До застосунку</a>
      <h1>{webStudy?'Офлайн-навчання':'Автономний режим та синхронізація'}</h1><p role="status">{connected?'Онлайн':'Офлайн-режим'}</p></header>
    {error&&<p role="alert" className="error-notice">{error}</p>}
    {notice&&<p role="status">{notice}</p>}
    {progress&&<label className="offline-status">{progress.label} · {progress.done} з {progress.total}<progress max={progress.total||1} value={progress.done}/></label>}
    {downloading&&<button type="button" className="button secondary" onClick={()=>{
      active.current?.abort();setNotice('Завантаження призупинено. Перевірені файли збережено.');
    }}>Призупинити завантаження</button>}
    {!webStudy&&account?.admin&&!profile&&<section className="cabinet-setting-group"><h2>Синхронізація телефона</h2>
      {account.recent_confirmation?<>
        <button className="button secondary" disabled={busy} onClick={()=>void perform(async()=>setSummary(await organizerStatus()))}>Перевірити чергу</button>
        {summary&&<><p>Підготовлені акаунти · {summary.profiles}</p><p>Відповіді · {summary.answers} · Проходження · {summary.runs} · Закладки · {summary.bookmarks}</p>
          <p>Дослідницькі операції · {summary.research} · Поведінкові події · {summary.events} · Іспити · {summary.exams}</p>
          <p>Помилки останньої передачі · {failures}</p>
          {summary.last&&<p>Останнє збереження · {new Date(summary.last).toLocaleString('uk-UA')}</p>}</>}
        <button className="button primary" disabled={busy} onClick={()=>void perform(async signal=>{
          const failed=await synchronizeDevice((done,total)=>setProgress({done,total,label:'Синхронізуємо телефон'}),signal);
          setFailures(failed);setSummary(await organizerStatus());
          setNotice(failed?`Дані збережено. Операцій, які потребують перевірки · ${failed}.`:'Синхронізацію телефона завершено.');
        })}>Синхронізувати всі дані</button>
      </>:<p>Підтвердьте особу адміністратора внизу.</p>}
    </section>}
    {!webStudy&&account?.admin&&!profile&&<ResearchDevice online={connected} busy={busy} confirmed={!!account.recent_confirmation}
      run={operation=>void perform(operation)} progress={value=>setProgress({...value,label:`Матеріали · ${mib(value.bytes)}`})}/>}
    {!profile&&<section className="cabinet-setting-group"><h2>{stored?'Відкрити автономний профіль':'Підготовка телефона'}</h2>
      {required!==undefined&&<p>Для першого завантаження потрібно орієнтовно {mib(required)} вільного місця.</p>}
      {free!==undefined&&<p>Вільно на пристрої · {mib(free)}</p>}
      {connected&&available===false&&<Notice>Завантаження нових автономних профілів на цьому сервері поки недоступне.</Notice>}
      {stored===false&&<p>Для роботи без інтернету необхідно підготувати автономний профіль.</p>}
      {connection===false&&<p>Підключіть USB або відновіть зв’язок із довіреним сервером, щоб підготувати профіль чи оновити завдання.</p>}
      <p>Для кожного учасника задайте окремий локальний ідентифікатор і код. Використовуйте код, відмінний від пароля акаунта.</p>
      {account?.authenticated&&!account.recent_confirmation&&<AdminConfirmation account={account} onConfirmed={setAccount} requireAdmin={false}/>}
      <form className="account-fields" onSubmit={e=>{e.preventDefault();if(stored)void perform(openProfile);}}>
        <label>Локальний ідентифікатор<input value={alias} maxLength={32} autoComplete="off" onChange={e=>setAlias(e.target.value)} /></label>
        <label>Локальний код доступу<input type="password" value={pin} minLength={8} maxLength={64} autoComplete="off" onChange={e=>setPin(e.target.value)}/></label>
        {!!account?.recent_confirmation&&available!==false&&<label className="offline-network-option">
          <input type="checkbox" disabled={busy} checked={wifiOnly} onChange={e=>setWifiOnly(e.target.checked)}/> Завантажувати лише через Wi-Fi
        </label>}
        {stored&&<button className="button primary" disabled={busy||!alias||!pin}>Увійти автономно</button>}
        {!!account?.recent_confirmation&&connection!==false&&available!==false&&<button type="button" className="button secondary" disabled={busy||!alias||!pin} onClick={()=>void perform(download)}><HardDriveDownload size={17}/>{stored?'Оновити матеріали':'Завантажити навчальні матеріали'}</button>}
        {!account?.authenticated&&connection!==false&&<a className="button secondary" href="/?auth=password#offline">Увійти для підготовки профілю</a>}
      </form></section>}
    {profile&&<>
      <section className="cabinet-setting-group"><h2>Матеріали та черга</h2>
        <p>Матеріали готові · {profile.pack.content.questions.length} запитань · {mib(profile.pack.bytes)}</p>
        {free!==undefined&&<p>Вільно на пристрої · {mib(free)}</p>}
        {profile.pack.updatedAt&&<p>Матеріали оновлено · {new Date(profile.pack.updatedAt).toLocaleString('uk-UA')}</p>}
        <p>Версія {profile.data.permit.version.split(':')[0]} · {profile.pack.id.slice(0,10)}</p>
        <p>Несинхронізовані відповіді · {profile.data.runs.reduce((acc,r)=>acc+r.answers.length-r.confirmed,0)}</p>
        <p>Проходження в черзі · {profile.data.runs.filter(r=>!r.synced).length}</p>
        {profile.data.research&&<p>Операції дослідження в черзі · {profile.data.research.operations.filter(o=>!o.receipt).length}</p>}
        {profile.data.exams?.length? <p>Іспити в черзі · {profile.data.exams.filter(e=>e.reason&&!e.receipt).length}</p>:null}
        {profile.data.lastSynced&&<p>Остання синхронізація · {new Date(profile.data.lastSynced).toLocaleString('uk-UA')}</p>}
        <p role="status">{syncState==='syncing'?'Синхронізація…':syncState==='failed'?'Не вдалося синхронізувати. Повторимо після відновлення з’єднання':
          containsPending(profile.data)?'Очікує синхронізації':'Усі дані синхронізовано'}</p>
        {Object.values(profile.data.bookmarks).some(mark=>mark.conflict)&&<Notice>
          Закладки зі змінами на іншому пристрої оновлено за сервером. Ви можете змінити їх знову в тестах.
        </Notice>}
        <div className="offline-actions"><button className="button primary" disabled={busy} onClick={()=>navigate(!webStudy&&profile.data.research?'pilot':'tests')}>Почати автономне навчання</button>
          {connected&&account?.authenticated&&<a className="button secondary" href="#tests">До онлайн-застосунку</a>}
          {connected&&!account?.authenticated&&<a className="button secondary" href="/?auth=password#offline">Увійти для синхронізації</a>}
          <button className="button secondary" disabled={busy||!connected} onClick={()=>void perform(signal=>sync(profile,signal))}><RefreshCw size={17}/> Синхронізувати дані</button>
          <button className="button secondary" disabled={busy||!connected} onClick={()=>{onForgetProfile?.();setProfile(undefined);}}>Оновити матеріали</button>
          <button className="text-button" disabled={busy} onClick={()=>void perform(lock)}>Вийти з автономного профілю</button></div>
      </section>
      {profile.data.researchTermsPending&&<p role="status">Умови дослідження ще не опубліковано на сервері. Після публікації підключіть телефон і оновіть автономний профіль.</p>}
    </>}
  </section>;
  return profile?shell(management):<main className="auth-entry"><div className="auth-card">{management}</div></main>;
}

function OfflineTheory({profile,route,commit}:{profile:Unlocked;route:string;commit:(data:Vault)=>Promise<void>}){
  const sections=useMemo(()=>profile.pack.content.sections.map(section=>({...section,
    groups:section.groups??[],videos:section.videos??[]})),[profile.pack]);
  const active=sections.find(section=>section.number===Number(route.split('/')[3]));
  const images=useMedia(profile.pack,active?.blocks.flatMap(block=>block.illustrations?.flatMap(image=>image.url?[image.url]:[])??[])??[]);
  const reading=profile.data.reading??emptyReading;
  return <TheoryPage local={{sections,reading,imageSource:url=>images[url],
    onReading:state=>commit({...profile.data,reading:state})}}/>;
}

const emptyReading:ReadingState={font_size:16,bookmarks:[],progress:null};
function OfflineCabinet({profile,identity,navigate,researchLink,onLock,busy}:{
  profile:Unlocked;identity:string;navigate:(path:string)=>void;researchLink:React.ReactNode;onLock:()=>void;busy:boolean;
}){
  const {data,pack}=profile;
  const progress=[...offlinePracticeProgress(data,pack).values()];
  const correct=progress.filter(row=>row.correct_count>0).length;
  const correctAttempts=progress.reduce((total,row)=>total+row.correct_count,0);
  const wrongAttempts=progress.reduce((total,row)=>total+row.mistake_count,0);
  return <section className="settings-page" data-screen="parameters">
    <h1>Кабінет</h1>
    <header className="cabinet-profile" aria-label="Автономний профіль">
      <ProgressAvatar large authenticated login={identity}/>
      <div><strong>{identity||'Локальний профіль'}</strong><p className="cabinet-muted">Автономний профіль</p>
        <button className="text-button" onClick={()=>navigate('pro')}>Доступ PRO</button></div>
    </header>
    <section className="settings-section"><h2>Мій прогрес</h2><p className="cabinet-muted">Знімок прогресу та нові відповіді на цьому телефоні.</p>
      <dl className="settings-statistics"><div><dt>Унікальних правильно розв’язаних</dt><dd>{correct}</dd></div>
        <div><dt>Правильних спроб</dt><dd>{correctAttempts}</dd></div><div><dt>Помилкових спроб</dt><dd>{wrongAttempts}</dd></div>
        <div><dt>Завершених іспитів на телефоні</dt><dd>{data.exams?.filter(exam=>exam.reason).length??0}</dd></div></dl>
      <button className="text-button" onClick={()=>navigate('history')}>Історія тестування</button>
    </section>
    <CabinetMenu authenticated onSelect={navigate}/>
    {researchLink}
    <div className="offline-actions">
      <button className="button secondary" onClick={()=>navigate('sync')}>Автономний режим та синхронізація</button>
      <button className="text-button" disabled={busy} onClick={onLock}>Вийти з автономного профілю</button>
    </div>
  </section>;
}
