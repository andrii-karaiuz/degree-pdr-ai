import { useEffect, useRef, useState } from 'react';
import { accountCall } from '../accountApi';
import { ApiError } from '../api';
import { entryUrl, type EntryMode } from '../authLocation';
import { PasswordField, passwordRequirements } from './AccountPasswordField';
import { AuthWordmark } from './AuthWordmark';

export function emailLinkFromHash(hash: string) {
  const match=/^#email-(confirm|reset)\/([^/?#]*)$/.exec(hash);
  return match ? {kind:match[1] as 'confirm'|'reset', token:match[2]} : undefined;
}

export const recoveryNotice='Якщо обліковий запис із цією електронною адресою існує та доступний для відновлення, ми надішлемо відповідний лист';
type Completion = 'signed_in'|'verified'|'changed';
type LinkState = 'start'|'invalid'|'expired'|'original_browser_required'|'account_open'|'legacy_confirmation_required';

function actionUrl(mode: EntryMode) {
  const url=entryUrl(mode);
  url.searchParams.delete('email-link');
  url.hash='';
  return url.href;
}

export function EmailAuthLink({kind,token,onComplete}:{kind:'confirm'|'reset';token:string;onComplete:(status:Completion)=>void}) {
  const reset=kind==='reset';
  const valid=/^[A-Za-z0-9_-]{43}$/.test(token);
  const [state,setState]=useState<LinkState>(valid?'start':'invalid');
  const [password,setPassword]=useState(''),[repeat,setRepeat]=useState('');
  const [failure,setFailure]=useState(''),[busy,setBusy]=useState(valid&&!reset);
  const [schoolConflict,setSchoolConflict]=useState(false),[schoolCode,setSchoolCode]=useState('');
  const started=useRef(false);
  const submitting=useRef(false);
  const match=password.normalize('NFC')===repeat.normalize('NFC');
  const repeatError=[...repeat].length>128?'Пароль має містити не більше 128 символів':repeat&&!match?'Паролі не збігаються':'';
  const passwordReady=match&&!repeatError&&passwordRequirements(password,true).every(item=>item.met);
  const codeReady=/^[0-9]{8}$/.test(schoolCode);
  const rejected=state==='invalid'||state==='expired';

  async function submit(fields:object={}) {
    if(submitting.current)return;
    submitting.current=true;
    setBusy(true);setFailure('');
    try {
      const {status}=await accountCall<{status:LinkState|Completion}>('/email/'+kind,'POST',{token,...fields});
      if(status==='signed_in'||status==='verified'||status==='changed')onComplete(status);
      else setState(status);
    } catch(error) {
      if(error instanceof ApiError&&error.code==='school_code_unavailable')setSchoolConflict(true);
      setFailure((error as Error).message);
    } finally {submitting.current=false;setBusy(false);}
  }

  useEffect(()=>{
    const cleanPath=location.pathname==='/email/link'?'/':location.pathname;
    history.replaceState(history.state,'',cleanPath+location.search);
    if(!valid||reset)return;
    const confirm=()=>{
      if(started.current)return;
      started.current=true;
      void submit();
    };
    if((document as Document & {prerendering?:boolean}).prerendering){
      document.addEventListener('prerenderingchange',confirm,{once:true});
      return ()=>document.removeEventListener('prerenderingchange',confirm);
    }
    confirm();
  },[]);

  const title=state==='invalid'?'Посилання недійсне':state==='expired'?'Термін дії посилання закінчився':
    state==='original_browser_required'?'Продовжіть у початковому браузері':state==='account_open'?'У браузері вже відкрито акаунт':
    reset?'Встановіть новий пароль':'Підтвердження електронної пошти';

  return <main className="auth-entry"><section className="auth-card auth-form">
    <header className="auth-brand"><AuthWordmark/></header>
    <div className="auth-fields">
      <h2>{title}</h2>
      {busy&&<p role="status">{reset?'Зберігаємо пароль…':'Підтверджуємо електронну пошту…'}</p>}
      {rejected&&<p>Якщо посилання вже використано або його строк дії закінчився, запитайте нове.</p>}
      {state==='original_browser_required'&&<p>Відкрийте це посилання у браузері, де заповнили форму. Якщо cookies було очищено, почніть реєстрацію знову.</p>}
      {state==='account_open'&&<><p>Поверніться до застосунку й вийдіть з поточного акаунта перед завершенням реєстрації.</p>
        <p><a className="text-button" href={actionUrl('welcome')}>До застосунку</a></p></>}
      {(rejected||state==='original_browser_required')&&<p><a className="text-button" href={actionUrl(reset?'recover':'register')}>
        {reset?'Запросити відновлення пароля':'Почати реєстрацію знову'}
      </a></p>}
      {reset&&!rejected&&<form className="account-fields" onSubmit={event=>{
        event.preventDefault();if(passwordReady)void submit({password,confirmation:repeat});
      }}>
        <PasswordField label="Новий пароль" value={password} onChange={setPassword} autoComplete="new-password" emailLinkRequirements leadingIcon/>
        <PasswordField label="Повторіть пароль" value={repeat} onChange={setRepeat} showRequirements={false}
          secretName="повторний пароль" error={repeatError} leadingIcon/>
        <button className="button primary" disabled={busy||!passwordReady}>Зберегти новий пароль</button>
      </form>}
      {state==='legacy_confirmation_required'&&<button className="button primary" disabled={busy}
        onClick={()=>void submit({confirm_legacy:true})}>Підтвердити електронну пошту</button>}
      {schoolConflict&&<form className="account-fields" onSubmit={event=>{event.preventDefault();if(codeReady)void submit({school_code:schoolCode});}}>
        <label>Інший код автошколи<input value={schoolCode} inputMode="numeric" maxLength={8} aria-describedby="email-school-conflict"
          onChange={event=>setSchoolCode(event.target.value.replace(/[^0-9]/g,''))}/></label>
        <p id="email-school-conflict" className="auth-field-error" role="alert">{failure}</p>
        <button className="button primary" disabled={busy||!codeReady}>Підтвердити з новим кодом</button>
        <button type="button" className="button secondary" disabled={busy} onClick={()=>void submit({without_school_code:true})}>Завершити без PRO</button>
      </form>}
      {!schoolConflict&&failure&&<p className="auth-field-error" role="alert">{failure}</p>}
      {failure&&!reset&&!schoolConflict&&state==='start'&&<button className="button secondary" disabled={busy}
        onClick={()=>void submit()}>Спробувати ще раз</button>}
    </div>
  </section></main>;
}
