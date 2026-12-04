import { useEffect, useId, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { ArrowLeft, Monitor } from 'lucide-react';
import { accountCall } from '../accountApi';
import type { AccountAccess } from '../api';
import { adminDate, studentNumber } from '../schoolAdmin';
import { AdminConfirmation } from './AdminConfirmation';
import { AdminPhraseField } from './AdminPhraseField';

type Session = {id:string;signed_in_at:string;current:boolean};
type TrustedDevice = {
  id:string;slot:number;label:string;browser:string|null;platform:string|null;
  trusted_since:string|null;last_seen_at:string;sessions:Session[];
};
type DeviceOverview = {
  user_number:number;full_name:string;email:string|null;device_count:number;device_limit:number;
  can_unbind:boolean;devices:TrustedDevice[];
};
type EndRequest = {session_ids:string[];all_sessions:boolean};
const countText = new Intl.PluralRules('uk');
function sessionCount(count:number) {
  const form=countText.select(count);
  return count+' '+(form==='one'?'сеанс':form==='few'?'сеанси':'сеансів');
}

function Confirmation({title,busy,onClose,children}:{title:string;busy:boolean;onClose:()=>void;children:ReactNode}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const heading=useId();
  useEffect(()=>{
    const element=dialog.current;
    const focus=document.activeElement;
    element?.showModal();
    return ()=>{
      element?.close();
      if(focus instanceof HTMLElement&&focus.isConnected)focus.focus();
    };
  },[]);
  return <dialog ref={dialog} className="confirm-dialog admin-device-dialog" aria-labelledby={heading}
    onCancel={event=>{event.preventDefault();if(!busy)onClose();}}>
    <h2 id={heading}>{title}</h2>
    {children}
  </dialog>;
}

function UnbindDevice({identity,device,account,onAccount,onClose,onDone}:{
  identity:string;device:TrustedDevice;account:AccountAccess;onAccount:(value:AccountAccess)=>void;
  onClose:()=>void;onDone:()=>void;
}) {
  const [preview,setPreview]=useState<{token:string;phrase:string}>();
  const [confirmed,setConfirmed]=useState(false),[phrase,setPhrase]=useState(''),[reason,setReason]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[retry,setRetry]=useState(0);
  const operation={action:'unbind_devices',selection:{kind:'students',value:identity},device_id:device.id};
  useEffect(()=>{
    let current=true;
    setError('');setPreview(undefined);setConfirmed(false);setPhrase('');
    void accountCall<{token:string;phrase:string}>('/admin/device-actions/preview','POST',{
      action:'unbind_devices',selection:{kind:'students',value:identity},device_id:device.id,
    }).then(value=>{if(current)setPreview(value);}).catch(failure=>{if(current)setError(failure.message);});
    return()=>{current=false;};
  },[identity,device.id,retry]);
  async function unbind(){
    if(!preview||busy)return;
    setBusy(true);setError('');
    try {
      await accountCall('/admin/device-actions/execute','POST',{...operation,token:preview.token,phrase,reason:reason.trim()});
      onDone();
    }catch(failure){
      setError((failure as Error).message);setPreview(undefined);setConfirmed(false);
    }finally{setBusy(false);}
  }
  return <Confirmation title="Відв’язати пристрій?" busy={busy} onClose={onClose}>
    <p>Пристрій № {device.slot} втратить довіру. Його активні сеанси завершаться, а слот звільниться.</p>
    {error&&<p role="alert">{error}</p>}
    {preview?(!confirmed?<AdminConfirmation account={account} onConfirmed={value=>{onAccount(value);setConfirmed(true);}}/>:
      <form className="admin-fields admin-final-confirm" onSubmit={event=>{event.preventDefault();void unbind();}}>
        <label>Причина<input value={reason} onChange={event=>setReason(event.target.value)} maxLength={500} required disabled={busy}/></label>
        <AdminPhraseField expected={preview.phrase} value={phrase} onChange={setPhrase} disabled={busy} />
        <button className="button danger" disabled={busy||phrase!==preview.phrase||!reason.trim()}>Підтвердити відв’язування</button>
      </form>):error?<button className="button secondary" onClick={()=>setRetry(value=>value+1)}>Спробувати ще раз</button>:
      <p role="status">Завантажуємо дані пристрою…</p>}
    <div className="dialog-actions"><button className="button secondary" disabled={busy} onClick={onClose}>Скасувати</button></div>
  </Confirmation>;
}

export function AdminUserDevices({identity,account,onAccount,onBack}:{
  identity:string;account:AccountAccess;onAccount:(value:AccountAccess)=>void;onBack:()=>void;
}) {
  const endpoint='/admin/users/'+identity+'/devices';
  const [overview,setOverview]=useState<DeviceOverview>();
  const [selected,setSelected]=useState<string[]>([]);
  const [end,setEnd]=useState<EndRequest>(),[unbind,setUnbind]=useState<TrustedDevice>();
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    let current=true;
    void accountCall<DeviceOverview>(endpoint).then(value=>{
      if(current){setOverview(value);setSelected([]);}
    }).catch(failure=>{if(current)setError(failure.message);});
    return()=>{current=false;};
  },[endpoint,revision]);
  const eligible=overview?.devices.flatMap(device=>device.sessions.filter(session=>!session.current).map(session=>session.id))??[];
  function reload(){setRevision(value=>value+1);}
  function confirmEnd(sessions:string[],all_sessions=false){
    setError('');setNotice('');setEnd({session_ids:sessions,all_sessions});
  }
  async function endSessions(){
    if(!end||busy)return;
    setBusy(true);
    try {
      const updated=await accountCall<DeviceOverview&{ended_count:number}>(endpoint+'/end-sessions','POST',end);
      setOverview(updated);
      setSelected(current=>current.filter(id=>!end.session_ids.includes(id)));
      setNotice('Завершено '+sessionCount(updated.ended_count)+'.');
    }catch(failure){
      setError((failure as Error).message);reload();
    }finally{setEnd(undefined);setBusy(false);}
  }
  return <section className="admin-card admin-user-devices" aria-label="Пристрої користувача">
    <button className="text-button admin-back" onClick={onBack}><ArrowLeft size={16} aria-hidden="true"/> До користувача</button>
    <h2>{overview?'Пристрої користувача № '+studentNumber(overview.user_number):'Пристрої користувача'}</h2>
    {error&&<p role="alert">{error}</p>}
    {notice&&<p role="status">{notice}</p>}
    {!overview?(error?<button className="button secondary" onClick={()=>{setError('');reload();}}>Спробувати ще раз</button>:
      <p role="status">Завантажуємо пристрої…</p>):<>
      <div className="admin-device-account">
        {(overview.full_name||overview.email)&&<strong>{overview.full_name||overview.email}</strong>}
        <p className="admin-hint">Довірені пристрої: {overview.device_count} із {overview.device_limit}</p>
      </div>
      {overview.devices.length===0?<p className="admin-empty">Довірених пристроїв немає.</p>:<ul className="admin-device-list">
        {overview.devices.map(device=>{
          const description=[device.browser,device.platform].filter(Boolean).join(' · ');
          return <li key={device.id} className="admin-device-row">
            <div className="admin-device-info">
              <Monitor size={19} aria-hidden="true"/>
              <div>
                <h3>{description||device.label}</h3>
                <span className="admin-hint">Пристрій № {device.slot} · {device.id.slice(0,8)}</span>
                {description&&device.label!==description&&<div className="admin-hint">{device.label}</div>}
              </div>
            </div>
            <dl className="admin-device-dates">
              <div><dt>Підключено</dt><dd>{adminDate(device.trusted_since)}</dd></div>
              <div><dt>Остання активність</dt><dd>{adminDate(device.last_seen_at)}</dd></div>
            </dl>
            {overview.can_unbind&&<button className="text-button admin-device-unbind" aria-label={'Відв’язати пристрій № '+device.slot}
              onClick={()=>{setError('');setNotice('');setUnbind(device);}}>Відв’язати пристрій</button>}
            <div className="admin-device-sessions">
              {device.sessions.length>0?<><strong>Активні сеанси · {device.sessions.length}</strong>
                <ul>{device.sessions.map(session=><li key={session.id}>
                  <label className="admin-device-session-choice">
                    <input type="checkbox" checked={selected.includes(session.id)} disabled={session.current}
                      onChange={event=>{const checked=event.target.checked;setSelected(ids=>checked?[...ids,session.id]:ids.filter(id=>id!==session.id));}}/>
                    <span>Сеанс {session.id.slice(0,8)} <small>{session.current?' · Поточний сеанс адміністратора':' · '+adminDate(session.signed_in_at)}</small></span>
                  </label>
                  {!session.current&&<button className="text-button" aria-label={'Завершити сеанс '+session.id.slice(0,8)}
                    onClick={()=>confirmEnd([session.id])}>Завершити</button>}
                </li>)}</ul></>:<span className="admin-hint">Активних сеансів немає</span>}
            </div>
          </li>;
        })}
      </ul>}
      <div className="admin-actions admin-device-footer">
        <button className="button secondary" disabled={!selected.length} onClick={()=>confirmEnd(selected)}>Завершити вибрані</button>
        <button className="button secondary" disabled={!eligible.length} onClick={()=>confirmEnd(eligible,true)}>Завершити всі сеанси</button>
      </div>
    </>}
    {end&&<Confirmation title="Завершення сеансів" busy={busy} onClose={()=>setEnd(undefined)}>
      <p>Буде завершено {sessionCount(end.session_ids.length)}. Довіра до пристроїв і зайняті слоти збережуться.</p>
      <div className="dialog-actions">
        <button className="button secondary" autoFocus disabled={busy} onClick={()=>setEnd(undefined)}>Скасувати</button>
        <button className="button danger" disabled={busy} onClick={()=>void endSessions()}>Підтвердити</button>
      </div>
    </Confirmation>}
    {unbind&&<UnbindDevice identity={identity} device={unbind} account={account} onAccount={onAccount}
      onClose={()=>setUnbind(undefined)} onDone={()=>{setUnbind(undefined);setNotice('Пристрій відв’язано.');reload();}}/>}
  </section>;
}
