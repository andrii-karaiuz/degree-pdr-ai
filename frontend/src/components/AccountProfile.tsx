import { useEffect, useId, useState } from 'react';
import type { ReactNode } from 'react';
import { Check } from 'lucide-react';
import { ApiError } from '../api';
import type { AccountAccess,NameField } from '../api';
import { accountCall } from '../accountApi';
import { normalizePhone, phoneInput, phoneNationalDigits, phoneDisplayDigits } from '../phone';
import { AdminConfirmation } from './AdminConfirmation';
import { NameFieldInput } from './NameFieldInput';
import { Notice } from './Shared';
import { nicknameError } from '../nicknamePolicy';

const requiredMark = <span aria-hidden="true"> *</span>;

export function AccountProfile({account,phoneVerification,phoneOnly=false,onSaved,children}:{
  account:AccountAccess;phoneVerification:boolean;phoneOnly?:boolean;onSaved:(account:AccountAccess)=>void;
  children?:ReactNode;
}) {
  const [firstName,setFirstName]=useState(account.first_name||''),[lastName,setLastName]=useState(account.last_name||'');
  const [middleName,setMiddleName]=useState(account.middle_name||'');
  const [nickname,setNickname]=useState(account.nickname||'');
  const [phone,setPhone]=useState(account.phone||''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [fieldErrors,setFieldErrors]=useState<Record<string,string>>({});
  const [saveToast,setSaveToast]=useState<{message:string}|null>(null);
  useEffect(()=>{
    if(!saveToast)return;
    const timer=window.setTimeout(()=>setSaveToast(null),4000);
    return()=>window.clearTimeout(timer);
  },[saveToast]);
  useEffect(()=>{setFirstName(account.first_name||'');setLastName(account.last_name||'');
    setMiddleName(account.middle_name||'');},
    [account.first_name,account.last_name,account.middle_name]);
  useEffect(()=>{setPhone(account.phone||'');},[account.phone]);
  useEffect(()=>{setNickname(account.nickname||'');},[account.nickname]);
  const phoneLabel=useId();
  const phoneHint=useId();
  const [phoneError,setPhoneError]=useState(''),[phoneBusy,setPhoneBusy]=useState(false),[phoneCode,setPhoneCode]=useState('');
  const [rejectedPhone,setRejectedPhone]=useState(false);
  const [phoneTarget,setPhoneTarget]=useState(''),[confirmIdentity,setConfirmIdentity]=useState(false);
  const [phoneChallenge,setPhoneChallenge]=useState<{id:string;number:string}>();
  const parsedPhone=phoneInput(phone);
  const savedPhone=phoneInput(account.phone||'');
  const legacyPhone=!!savedPhone.error;
  const unchangedLegacy=legacyPhone&&phone===account.phone;
  const phoneChanged=!unchangedLegacy&&!parsedPhone.error&&(legacyPhone||parsedPhone.number!==savedPhone.number);
  const shownVerified=!!account.phone_verified&&!parsedPhone.error&&!!parsedPhone.number&&parsedPhone.number===savedPhone.number;
  const changingVerifiedPhone=account.phone_verified&&!shownVerified&&!unchangedLegacy;
  const saveDisabled=busy||phoneBusy||rejectedPhone||(phoneOnly&&(!phoneChanged||account.phone_verified));
  function editPhone(value:string){
    try{
      const digits=phoneNationalDigits(value);
      setPhone(digits?'+380'+digits:'');setPhoneError('');setRejectedPhone(false);setNotice('');
    }catch(e){setPhoneError((e as Error).message);setRejectedPhone(true);}
  }
  async function sendPhoneCode(number:string){
    setPhoneBusy(true);setPhoneError('');setNotice('');
    try{
      const result=await accountCall<{id:string}>('/challenge','POST',{channel:'phone',purpose:'link',destination:number});
      setPhoneChallenge({id:result.id,number});setPhoneCode('');
    }catch(e){setPhoneError((e as Error).message);}finally{setPhoneBusy(false);}
  }
  function confirmPhone(){
    if(rejectedPhone)return;
    let number:string;
    try{number=normalizePhone(phone);}catch(e){setPhoneError((e as Error).message);return;}
    setPhone(number);setPhoneError('');setNotice('');setPhoneTarget(number);
    if(!account.recent_confirmation){setConfirmIdentity(true);return;}
    void sendPhoneCode(number);
  }
  function cancelPhone(){setConfirmIdentity(false);setPhoneChallenge(undefined);setPhoneCode('');setPhoneError('');}
  const email=account.email||(account.login?.includes('@')?account.login:'');
  function nameInput(field:NameField,value:string,update:(next:string)=>void,markRequired=false){
    const unchanged=value===(account[field]||'');
    return <NameFieldInput field={field} value={value} markRequired={markRequired} error={fieldErrors[field]}
      changeRequired={unchanged&&field==='nickname'&&account.nickname_change_required}
      review={unchanged?account.name_reviews?.[field]:undefined} onChange={next=>{
        update(next);setFieldErrors(previous=>({...previous,[field]:''}));setNotice('');
      }}/>;
  }
  return <section className="settings-section account-profile-editor" aria-label="Особисті дані">
    <div className="profile-save-status" role="status" aria-atomic="true">
      {saveToast&&<div className="settings-success profile-save-toast">
        <Check size={18} aria-hidden="true"/>{saveToast.message}
      </div>}
    </div>
    <form className="account-fields profile-fields" onSubmit={e=>{
      e.preventDefault();if(saveDisabled)return;
      setSaveToast(null);
      const nicknameChanged=!phoneOnly&&nickname!==(account.nickname||'');
      const invalidNickname=nicknameChanged&&nicknameError(nickname);
      if(invalidNickname){setFieldErrors(previous=>({...previous,nickname:invalidNickname}));setNotice('');return;}
      let number:string;
      try{number=unchangedLegacy?phone:normalizePhone(phone,true);}catch(e){setPhoneError((e as Error).message);return;}
      setPhone(number);setPhoneError('');setBusy(true);setError('');setNotice('');setFieldErrors({});
      void accountCall<AccountAccess>('/profile','PATCH',{...(!phoneOnly?{first_name:firstName,last_name:lastName,middle_name:middleName}:{}),
        ...(nicknameChanged?{nickname}:{}),
        ...(!account.phone_verified&&!unchangedLegacy?{phone:number}:{})}).then(saved=>{onSaved(saved);
          setSaveToast({message:phoneOnly?'Номер телефону збережено':'Особисті дані збережено'});
          const review=Object.values(saved.name_reviews||{}).some(item=>item.status==='pending');
          setNotice(review?'Виділені поля очікують перевірки модератором.':
            account.phone_verified&&number!==account.phone?(phoneVerification?'Щоб змінити телефон, підтвердьте новий номер через SMS.':
              'Підтверджений номер можна змінити лише після перевірки нового номера.'):'');})
        .catch(e=>{if(e instanceof ApiError&&Object.keys(e.fields).length){
          setFieldErrors(e.fields);
          if(e.fields.phone)setPhoneError(e.fields.phone);
        }else setError(e.message);}).finally(()=>setBusy(false));
    }}>
      {phoneOnly?<>{[['Ім’я',firstName],['Прізвище',lastName],['По батькові',middleName],['Псевдонім',nickname]].map(
        ([label,value])=><label key={label}>{label}<input readOnly value={value}/></label>)}</>:<>
        {nameInput('first_name',firstName,setFirstName,true)}
        {nameInput('last_name',lastName,setLastName,true)}
        {nameInput('middle_name',middleName,setMiddleName)}
        {nameInput('nickname',nickname,setNickname)}
      </>}
      <label><span>Email{email&&requiredMark}</span><input type="email" autoComplete="email" readOnly value={email}/></label>
      <label><span id={phoneLabel}>Номер телефону</span><span className="account-phone-control"><span className="account-phone-prefix" aria-hidden="true">+380</span>
        <input className="account-phone-input" type="tel" inputMode="numeric" autoComplete="tel-national"
        readOnly={phoneBusy||confirmIdentity||!!phoneChallenge} value={phoneDisplayDigits(phone)} maxLength={64}
        aria-labelledby={phoneLabel} aria-invalid={!!phoneError||undefined} aria-describedby={changingVerifiedPhone?phoneHint:undefined}
        onBlur={()=>{if(rejectedPhone||unchangedLegacy)return;const parsed=phoneInput(phone);setPhoneError(parsed.error);if(!parsed.error)setPhone(parsed.number);}}
        onPaste={e=>{e.preventDefault();editPhone(e.clipboardData.getData('text'));}}
        onChange={e=>editPhone(e.target.value)}/></span></label>
      {shownVerified&&<p className="account-phone-verified"><Check size={16} aria-hidden="true"/>Підтверджено</p>}
      {legacyPhone&&<small>Наявний номер: {account.phone}. Іноземні номери поки не підтримуємо; для входу використовуйте email.</small>}
      {changingVerifiedPhone&&<small id={phoneHint}>Новий номер не підтверджено. Чинний номер: {account.phone}</small>}
      {phoneVerification&&!shownVerified&&phone&&!unchangedLegacy&&<button type="button" className="text-button" disabled={busy||phoneBusy||confirmIdentity||!!phoneChallenge||rejectedPhone||!!parsedPhone.error}
        onClick={confirmPhone}>{phoneBusy?'Надсилаємо SMS…':'Підтвердити номер'}</button>}
      {phoneError&&<p role="alert" className="account-phone-error">{phoneError}</p>}
      {error&&<Notice>{error}</Notice>}{notice&&<p role="status">{notice}</p>}
      <button className="button primary" disabled={saveDisabled}>{busy?'Зберігаємо…':
        phoneOnly?'Зберегти номер телефону':'Зберегти особисті дані'}</button>
    </form>
    {confirmIdentity&&<div className="account-phone-confirmation">
      <AdminConfirmation account={account} requireAdmin={false} onConfirmed={current=>{
        onSaved(current);setConfirmIdentity(false);void sendPhoneCode(phoneTarget);
      }}/>
      <button type="button" className="text-button" onClick={cancelPhone}>Скасувати підтвердження</button>
    </div>}
    {phoneChallenge&&<form className="account-fields account-phone-confirmation" aria-label="SMS-підтвердження номера" onSubmit={e=>{
      e.preventDefault();if(phoneBusy||!/^[0-9]{8}$/.test(phoneCode))return;setPhoneBusy(true);setPhoneError('');
      void accountCall('/challenge/verify','POST',{id:phoneChallenge.id,code:phoneCode,password:null})
        .then(()=>accountCall<AccountAccess>('')).then(current=>{
          onSaved(current);setPhone(current.phone||'');setPhoneChallenge(undefined);setPhoneCode('');setNotice('Номер підтверджено.');
        }).catch(e=>setPhoneError(e.message)).finally(()=>setPhoneBusy(false));
    }}>
      <p>SMS-код надіслано на {phoneChallenge.number}.</p>
      <label>SMS-код<input autoComplete="one-time-code" inputMode="numeric" value={phoneCode} maxLength={8}
        pattern="[0-9]{8}" required onChange={e=>setPhoneCode(e.target.value)}/></label>
      <button className="button secondary" disabled={phoneBusy||!/^[0-9]{8}$/.test(phoneCode)}>Підтвердити SMS-код</button>
      <button type="button" className="text-button" disabled={phoneBusy} onClick={cancelPhone}>Інший номер</button>
    </form>}
    {children}
  </section>;
}
