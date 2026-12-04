import {useEffect,useRef,useState} from 'react';
import {managedDeviceState,newManagedCredentials,prepareDevice} from './service';
import type {ManagedCredential,UpdateProgress} from './service';

export function ResearchDevice({online,busy,confirmed,run,progress}:{online:boolean;busy:boolean;confirmed:boolean;
  run:(operation:(signal:AbortSignal)=>Promise<void>)=>void;progress:UpdateProgress;
}){
  const [state,setState]=useState<Awaited<ReturnType<typeof managedDeviceState>>>();
  const [credentials,setCredentials]=useState<ManagedCredential[]>();
  const [recorded,setRecorded]=useState(false);
  const [completed,setCompleted]=useState(false);
  const [download,setDownload]=useState<{done:number;total:number}>();
  const dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{if(confirmed)void managedDeviceState().then(setState).catch(()=>setState(undefined));},[confirmed]);
  useEffect(()=>{if(credentials)dialog.current?.showModal();else dialog.current?.close();},[credentials]);
  useEffect(()=>{if(!confirmed){setCredentials(undefined);setRecorded(false);}},[confirmed]);

  const ready=state?.profiles===18&&state.questions===2332&&!!state.expires&&Date.parse(state.expires)>Date.now();
  async function install(values:ManagedCredential[],signal:AbortSignal){
    setState(await prepareDevice(values,value=>{progress(value);setDownload(value);},signal));
    setCredentials(undefined);setRecorded(false);setCompleted(true);
  }
  return <section className="cabinet-setting-group" aria-labelledby="research-device-heading">
    <h2 id="research-device-heading">Підготовка дослідницького пристрою</h2>
    {state&&<div className="pilot-profile-facts"><div>Підготовлено профілів · {state.profiles} із 18</div>
      <div>Завантажено запитань · {state.questions}</div><div>Допущено до навчання · {state.active}</div>
      <div>{ready?'Пристрій готовий до автономного дослідження.':'Пристрій ще готується або потребує оновлення.'}</div></div>}
    {!confirmed&&<p>Підтвердьте особу адміністратора, щоб підготувати пристрій.</p>}
    <button type="button" className="button primary" disabled={!online||busy||!confirmed} onClick={()=>run(async signal=>{
      setCompleted(false);
      const fresh=await newManagedCredentials();
      if(fresh.length){setCredentials(fresh);return;}
      await install([],signal);
    })}>{state?.profiles===18?'Оновити дані всіх профілів':'Підготувати пристрій до автономного дослідження'}</button>
    {completed&&<p role="status">Підготовку завершено. Профілі та матеріали збережено.</p>}
    <dialog ref={dialog} className="confirm-dialog settings-dialog pilot-survey-dialog" aria-label="Автономні паролі учасників"
      onCancel={event=>{event.preventDefault();if(!busy){setCredentials(undefined);setRecorded(false);}}}>
      <h3>Автономні паролі учасників</h3>
      <p>Запишіть кожен пароль у приватному місці й передайте лише відповідному учаснику. Список доступний під час цієї підготовки.</p>
      <dl className="pilot-profile-facts">{credentials?.map(({alias,password})=><div key={alias}><dt>{alias}</dt><dd><code>{password}</code></dd></div>)}</dl>
      <label className="pilot-consent"><input type="checkbox" checked={recorded} disabled={busy} onChange={event=>setRecorded(event.target.checked)}/>
        Автономні паролі збережено в приватному місці</label>
      {busy&&download&&<label className="offline-status">Ілюстрації · {download.done} з {download.total}
        <progress max={download.total||1} value={download.done}/></label>}
      <div className="pilot-buttons">
        <button type="button" className="button secondary" disabled={busy} onClick={()=>{setCredentials(undefined);setRecorded(false);}}>Скасувати</button>
        <button type="button" className="button primary" disabled={!recorded||busy||!online} onClick={()=>run(signal=>install(credentials??[],signal))}>
          {busy?'Завантажуємо…':'Завантажити матеріали й профілі'}</button>
      </div>
    </dialog>
  </section>;
}
