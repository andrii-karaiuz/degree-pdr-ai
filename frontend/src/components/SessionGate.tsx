import { useEffect, useRef, useState } from 'react';
import { ensureSession, resetAnonymousSession } from '../api';
import type { AccountAccess } from '../api';
import { entryMode, entryUrl, navigateEntry, restoreGoogleDestination } from '../authLocation';
import trainingCar from '../assets/auth-training-car.webp';
import trafficCones from '../assets/auth-traffic-cones.webp';
import App from '../App';
import { AccountSettings } from './AccountSettings';
import { SplashScreen, useSplashScreen } from './SplashScreen';
import { StudyPilot } from './StudyPilot';
import { OfflinePage } from '../offline/OfflinePage';
import { androidOfflineAvailable, forgetSession, managedIds, openStudyInBrowser } from '../offline/storage';
import { offlineDestination,studyRequiresBrowser,useAndroidConnection } from '../offline/connection';
import { ArrowLeft } from 'lucide-react';
import { recordTime, unlockManaged } from '../offline/service';
import type { Unlocked } from '../offline/service';
import { EmailAuthLink, emailLinkFromHash } from './EmailAuthLink';
import { AuthWordmark } from './AuthWordmark';

function StudyWebGate(){
  const [error,setError]=useState(false);
  return <main className="auth-entry"><section className="auth-card">
    <button type="button" className="back-link" onClick={()=>{location.hash='#tests';}}><ArrowLeft size={16}/> Назад</button>
    <h1>Дослідження навчання</h1>
    <p>Продовжуйте поточне дослідження у вебверсії Google Chrome. Тут доступне звичайне навчання.</p>
    <button type="button" className="button primary" onClick={()=>void openStudyInBrowser().catch(()=>setError(true))}>Відкрити у браузері</button>
    {error&&<p role="alert">Відкрийте {location.host} у Chrome та увійдіть в акаунт.</p>}
  </section></main>;
}

export function SessionGate(){
  const [emailLink,setEmailLink]=useState(()=>emailLinkFromHash(location.hash));
  const [notice,setNotice]=useState('');
  useEffect(()=>{
    const navigate=()=>{
      const link=emailLinkFromHash(location.hash);
      if(link)setEmailLink(link);
    };
    window.addEventListener('hashchange',navigate);
    return ()=>window.removeEventListener('hashchange',navigate);
  },[]);
  useEffect(()=>{
    const verified=()=>setNotice('Електронну пошту підтверджено');
    window.addEventListener('pdr-email-verified',verified);
    return ()=>window.removeEventListener('pdr-email-verified',verified);
  },[]);
  useEffect(()=>{
    if(!notice)return;
    const timer=window.setTimeout(()=>setNotice(''),5000);
    return ()=>window.clearTimeout(timer);
  },[notice]);
  if(emailLink)return <EmailAuthLink key={emailLink.kind+'/'+emailLink.token} {...emailLink} onComplete={status=>{
    resetAnonymousSession();
    const url=entryUrl(status==='changed'?'password':'welcome');
    url.searchParams.delete('email-link');
    url.hash='';
    history.replaceState(null,'',url);
    setEmailLink(undefined);
    setNotice(status==='changed'?'Пароль змінено. Увійдіть із новим паролем.':'Електронну пошту підтверджено');
  }}/>;
  return <><SessionApp/>{notice&&<div className="auth-success-toast" role="status">{notice}</div>}</>;
}

function SessionApp(){
  const splash=useSplashScreen();
  const [account,setAccount]=useState<AccountAccess>();
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  const [screen,setScreen]=useState(entryMode);
  const [studyRoute,setStudyRoute]=useState(()=>location.hash);
  const android=androidOfflineAvailable();
  const connected=useAndroidConnection(android);
  const local=useRef<{profile:Unlocked;alias:string}|undefined>(undefined);
  const [resume,setResume]=useState<typeof local.current>();
  const [managed,setManaged]=useState<boolean>();
  const welcomeHeading=useRef<HTMLHeadingElement>(null);
  const welcome=account?.authenticated===false && screen==='welcome';

  useEffect(()=>{
    const navigate=()=>{
      if(!location.hash.startsWith('#offline'))setResume(undefined);
      setScreen(entryMode());setStudyRoute(location.hash);
    };
    window.addEventListener('popstate',navigate);
    window.addEventListener('hashchange',navigate);
    return ()=>{window.removeEventListener('popstate',navigate);window.removeEventListener('hashchange',navigate);};
  },[]);

  useEffect(()=>{
    if(!account || account.authenticated || splash)return;
    if(window.scrollY)window.scrollTo(0,0);
    if(welcome)welcomeHeading.current?.focus({preventScroll:true});
  },[account?.authenticated,splash,screen,welcome]);

  useEffect(()=>{
    let version=0;
    async function check(fresh=false){
      const request=++version;
      if(fresh)resetAnonymousSession();
      try {
        const {account:current}=await ensureSession();
        if(request!==version)return;
        if(!current){
          setAccount(undefined);
          throw new Error('Сервіс входу тимчасово недоступний.');
        }
        if(local.current&&(!current.authenticated||local.current.profile.data.permit.owner!==current.id))local.current=undefined;
        if(current.authenticated){
          restoreGoogleDestination();
          if(new URL(location.href).searchParams.has('auth'))history.replaceState(null,'',entryUrl('welcome'));
        }
        setError('');
        setAccount(current);
      } catch(e){
        if(request===version)setError((e as Error).message);
      }
    }
    const refresh=()=>void check(true);
    const localLock=()=>{local.current=undefined;setResume(undefined);setAccount(undefined);setError('');void check(true);};
    const visible=()=>{if(document.visibilityState==='visible')refresh();};
    const resumed=(event:PageTransitionEvent)=>{if(event.persisted)refresh();};
    void check();
    document.addEventListener('visibilitychange',visible);
    window.addEventListener('pageshow',resumed);
    window.addEventListener('pdr-session-check',refresh);
    window.addEventListener('pdr-offline-lock',localLock);
    return ()=>{version++;document.removeEventListener('visibilitychange',visible);window.removeEventListener('pageshow',resumed);window.removeEventListener('pdr-session-check',refresh);window.removeEventListener('pdr-offline-lock',localLock);};
  },[retry]);

  useEffect(()=>{
    if(connected!==true)return;
    window.dispatchEvent(new Event('pdr-session-check'));
  },[connected]);

  useEffect(()=>{
    if(!android||connected!==false)return;
    let active=true;
    void managedIds().then(ids=>{if(active)setManaged(ids.length>0);}).catch(()=>{if(active)setManaged(false);});
    return()=>{active=false;};
  },[android,connected]);

  useEffect(()=>{
    if(connected!==false||studyRoute.startsWith('#offline'))return;
    let active=true;
    const candidate=account?.authenticated&&local.current?.profile.data.permit.owner===account.id?local.current:undefined;
    void (async()=>{
      let valid:typeof local.current;
      try{if(candidate){await recordTime(candidate.profile.data);valid=candidate;}}catch{/* Expired profiles require online renewal. */}
      if(!active||location.hash!==studyRoute)return;
      setResume(valid);
      const route=offlineDestination(studyRoute);
      history.replaceState(null,'',route);
      setStudyRoute(route);
    })();
    return()=>{active=false;};
  },[connected,studyRoute,account]);

  if(splash)return <SplashScreen/>;
  if(android&&connected===false&&managed===undefined&&studyRoute!=='#offline')return <main className="auth-entry">
    <p role="status">Перевіряємо автономні профілі…</p></main>;
  if(connected===false&&managed&&!resume&&!local.current&&studyRoute!=='#offline')return <main className="auth-entry">
    <div className="auth-card"><header className="auth-brand"><AuthWordmark/></header>
      <AccountSettings key="managed-offline" page="auth" initialLogin offlineLogin={async(login,password)=>{
        const profile=await unlockManaged(login,password);
        await forgetSession();resetAnonymousSession();setAccount(undefined);
        const value={profile,alias:login.trim().toLowerCase()};
        local.current=value;setResume(value);
        const route=studyRoute==='#offline/pilot'&&profile.data.research?'#offline/pilot':'#offline/tests';
        history.replaceState(null,'',entryUrl('welcome').pathname+route);setStudyRoute(route);
      }}/>
      <a className="text-button" href="#offline">Автономний режим та синхронізація</a>
    </div>
  </main>;
  const loggingInForOffline=connected!==false&&account?.authenticated===false&&screen!=='welcome';
  if(/^#offline(?:\/|$)/.test(studyRoute)&&android&&!loggingInForOffline)return <OfflinePage account={connected===false?undefined:account}
    connection={connected} initialProfile={resume}
    onProfile={(profile,alias)=>{local.current={profile,alias};}}
    onForgetProfile={()=>{local.current=undefined;setResume(undefined);}}/>;
  if(account?.authenticated)return account.pilot_alias&&account.id&&studyRoute==='#pilot'?
    (studyRequiresBrowser()?<StudyWebGate/>:<StudyPilot key={account.id} owner={account.id} account={account}/>):
    <App key={account.id||account.login} initialAccount={account}/>;
  if(!account && !error)return <main className="auth-entry"><p role="status">Перевіряємо сеанс…</p></main>;
  if(welcome)return <main className="auth-entry auth-welcome">
    <header className="auth-welcome-brand"><AuthWordmark/></header>
    <h1 ref={welcomeHeading} tabIndex={-1}>КРАЩА АВТОШКОЛА <span>ПОРУЧ З ВАМИ</span></h1>
    <p className="auth-welcome-caption">Для користування застосунком потрібна авторизація</p>
    <div className="auth-welcome-art">
      <svg className="auth-welcome-road" aria-hidden="true" viewBox="0 0 900 500" preserveAspectRatio="none">
        <defs>
          <path id="auth-road-centerline" d="M -560 585 C -80 500 390 470 610 350 S 650 155 1050 95 L 1800 -17.5"/>
          <clipPath id="auth-road-near"><rect x="-700" y="-150" width="1350" height="900"/></clipPath>
          <clipPath id="auth-road-far"><rect x="650" y="-150" width="1250" height="900"/></clipPath>
          <linearGradient id="auth-road-surface" x1="0%" y1="100%" x2="100%" y2="0%">
            <stop stopColor="#faeae4"/>
            <stop offset=".55" stopColor="#f5d5cd"/>
            <stop offset="1" stopColor="#fbe6df"/>
          </linearGradient>
        </defs>
        {/* Both dash patterns follow the same curve and meet in a gap beneath the car. */}
        <use className="auth-welcome-road-surface" href="#auth-road-centerline" fill="none"
          stroke="url(#auth-road-surface)" strokeWidth="170"/>
        <use className="auth-welcome-road-marking" href="#auth-road-centerline" fill="none"
          stroke="#fffbf8" strokeWidth="12" strokeDasharray="102 30" strokeDashoffset="-70" clipPath="url(#auth-road-near)"/>
        <use className="auth-welcome-road-marking" href="#auth-road-centerline" fill="none"
          stroke="#fffbf8" strokeWidth="7" strokeDasharray="42 32" clipPath="url(#auth-road-far)"/>
      </svg>
      <img className="auth-welcome-car" src={trainingCar} alt="Білий навчальний автомобіль" width="826" height="492"/>
      <img className="auth-welcome-cones" src={trafficCones} alt="" width="238" height="143"/>
    </div>
    <div className="auth-welcome-actions">
      <button type="button" className="button primary" onClick={()=>navigateEntry('password')}>Увійти</button>
      <button type="button" className="button secondary" onClick={()=>navigateEntry('register')}>Зареєструватися</button>
      {androidOfflineAvailable()&&<a className="text-button" href="#offline">Автономний режим</a>}
    </div>
  </main>;
  return <main className="auth-entry">
    <div className="auth-card">
      <header className="auth-brand"><AuthWordmark/></header>
      {account?<AccountSettings page="auth" initialLogin/>
        :<div role="alert"><p>{error}</p><button className="button secondary" onClick={()=>{resetAnonymousSession();setError('');setRetry(n=>n+1);}}>Спробувати ще раз</button>{androidOfflineAvailable()&&<p><a className="text-button" href="#offline">Автономний режим</a></p>}</div>}
    </div>
  </main>;
}
