import { useEffect, useState } from 'react';
import { accountCall } from '../accountApi';
import { ApiError } from '../api';
import { entryUrl, type EntryMode } from '../authLocation';
import { PasswordField, passwordRequirements } from './AccountPasswordField';

export function emailLinkFromHash(hash:string) {
  const match=/^#email-(confirm|reset)\/([^/?#]*)$/.exec(hash);
  return match ? {kind:match[1] as 'confirm'|'reset', token:match[2]} : undefined;
}

const invalid='Посилання недійсне';
const expired='Термін дії посилання закінчився';
export const recoveryNotice='Якщо обліковий запис із цією електронною адресою існує та доступний для відновлення, ми надішлемо відповідний лист';

function actionUrl(mode: EntryMode) {
  const url=entryUrl(mode);
  url.hash='';
  return url.href;
}

export function EmailAuthLink({kind,token}:{kind:'confirm'|'reset';token:string}) {
  const reset=kind==='reset';
  const [state,setState]=useState(/^[A-Za-z0-9_-]{43}$/.test(token)?'start':'invalid');
  const [password,setPassword]=useState(''),[repeat,setRepeat]=useState('');
  const [failure,setFailure]=useState(''),[busy,setBusy]=useState(false),[skipCode,setSkipCode]=useState(false);
  const [address,setAddress]=useState(''),[resent,setResent]=useState(false);
  useEffect(()=>{
    history.replaceState(history.state,'',location.pathname+location.search);
  },[]);
  const finished=['verified','changed'].includes(state);
  const rejected=['invalid','expired'].includes(state);
  const title=state==='verified'?'Електронну пошту підтверджено':state==='changed'?'Пароль змінено':
    state==='invalid'?invalid:state==='expired'?expired:reset?'Встановіть новий пароль':'Підтвердження електронної пошти';
  const match=password.normalize('NFC')===repeat.normalize('NFC');
  const repeatError=[...repeat].length>128?'Пароль має містити не більше 128 символів':repeat&&!match?'Паролі не збігаються':'';
  const ready=reset?match&&!repeatError&&passwordRequirements(password,true).every(item=>item.met):state!=='password_required'||!!password;

  async function submit(withoutSchoolCode=false) {
    if(busy||!ready)return;
    setBusy(true);setFailure('');
    try {
      const reply=await accountCall<{status:string}>('/email/'+kind,'POST',{token,password,
        confirmation:repeat,without_school_code:withoutSchoolCode});
      setState(reply.status);
      if(reply.status!=='password_required'){setPassword('');setRepeat('');}
    } catch(error) {
      if(error instanceof ApiError&&error.code==='school_code_unavailable')setSkipCode(true);
      setFailure((error as Error).message);
    } finally {setBusy(false);}
  }

  return <main className="auth-entry"><div className="auth-card"><header className="auth-brand">
    <img src="/brand/steering-wheel.svg" alt="" width="44" height="44"/> <strong>Тести ПДР України</strong>
  </header>
    <h1>{title}</h1>
    {finished&&<p role="status">{reset?'Увійдіть із новим паролем. Попередні серверні сеанси завершено.':'Тепер можна увійти зі своєю адресою та паролем.'}</p>}
    {rejected&&<p>Запитайте новий лист, якщо посилання закінчилося або вже використано.</p>}
    {!finished&&!rejected&&<form className="account-fields" onSubmit={event=>{event.preventDefault();void submit();}}>
      {state==='password_required'&&<p>Введіть пароль, який ви вказали під час реєстрації.</p>}
      {(reset||state==='password_required')&&<PasswordField key={reset?'reset':'confirm'} label={reset?'Новий пароль':'Пароль'}
        value={password} onChange={setPassword} autoComplete={reset?'new-password':'current-password'}
        emailLinkRequirements={reset}/>}
      {reset&&<PasswordField label="Повторіть пароль" value={repeat} onChange={setRepeat} showRequirements={false}
        secretName="повторний пароль" error={repeatError}/>}
      <button className="button primary" disabled={busy||!ready}>{reset?'Зберегти новий пароль':'Підтвердити електронну пошту'}</button>
      {skipCode&&<button type="button" className="button secondary" disabled={busy} onClick={()=>void submit(true)}>Завершити без коду автошколи</button>}
    </form>}
    {rejected&&!reset&&!resent&&<form className="account-fields" onSubmit={event=>{
      event.preventDefault();setBusy(true);setFailure('');
      void accountCall('/email/resend','POST',{email:address}).then(()=>setResent(true))
        .catch(error=>setFailure(error.message)).finally(()=>setBusy(false));
    }}>
      <label>Електронна пошта<input type="email" autoComplete="email" required value={address} onChange={event=>setAddress(event.target.value)}/></label>
      <button className="button primary" disabled={busy}>Надіслати лист повторно</button>
    </form>}
    {resent&&<p role="status">Запит прийнято. Перевірте пошту, якщо реєстрація ще очікує підтвердження.</p>}
    {rejected&&reset&&<p><a className="text-button" href={actionUrl('recover')}>Запросити відновлення пароля</a></p>}
    {rejected&&!reset&&<p><a className="text-button" href={actionUrl('register')}>Почати реєстрацію знову</a></p>}
    {failure&&<p className="auth-field-error" role="alert">{failure}</p>}
    <p><a className="text-button" href={actionUrl('password')}>До входу</a></p>
  </div></main>;
}
