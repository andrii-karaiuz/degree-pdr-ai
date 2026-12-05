import { useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { ApiError, ensureSession, resetAnonymousSession } from '../api';
import type { AccountAccess } from '../api';
import { accountCall, signOut } from '../accountApi';
import { NameFieldInput } from './NameFieldInput';
import { PasswordField, passwordRequirements } from './AccountPasswordField';
import { SchoolPurchase } from './SchoolPurchase';
import { ArrowLeft, GraduationCap, Info, Mail, Phone } from 'lucide-react';
import { entryMode, entryUrl, navigateEntry, rememberGoogleDestination, restoreGoogleDestination } from '../authLocation';
import { ProgressAvatar } from './ProgressAvatar';
import { AccountProfile } from './AccountProfile';
import { AccountDeletion } from './AccountDeletion';
import { LeaderboardVisibility, refreshLeaderboard } from './UserLeaderboard';
import { normalizePhone, phoneInput } from '../phone';
import { persistAndroidSession } from '../offline/storage';
import { nicknameError } from '../nicknamePolicy';
import { LegacyAnalyticsControls } from './AnalyticsConsent';
import { RegistrationTerms } from './RegistrationTerms';
import type { ServiceTerms } from './RegistrationTerms';
import { ProblemReportButton } from './ProblemReport';
import { recoveryNotice } from './EmailAuthLink';

type Channel = 'email' | 'phone';
type Purpose = 'register' | 'login' | 'recover' | 'link' | 'confirm';
interface Pending { id: string; purpose: Purpose; channel: Channel }
const labels = {email: 'Email', phone: 'Телефон', google: 'Google'};
const emailPattern = /^[a-z0-9.!#$%&\x27*+/=?^_\x60{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+$/;
const requiredMark = <span aria-hidden="true"> *</span>;

function newPasswordField(pending: Pending) {
  return pending.purpose === 'recover' ||
    (pending.channel === 'email' && (pending.purpose === 'register' || pending.purpose === 'link'));
}

function useResendCountdown(until:number){
  const [seconds,setSeconds]=useState(0);
  useEffect(()=>{
    if(!until)return;
    let timer:number;
    function tick(){
      const remaining=Math.max(0,Math.ceil((until-Date.now())/1000));
      setSeconds(remaining);
      if(remaining)timer=window.setTimeout(tick,1000);
    }
    tick();
    return ()=>window.clearTimeout(timer);
  },[until]);
  return seconds;
}

export function AccountSettings({activeTraining = false,initialLogin = false,onAdmin,progress,onAccountChange,children,settings,notificationSettingsLink,dataManagement,page='all',offlineLogin}: {
  activeTraining?: boolean;initialLogin?: boolean;onAdmin?:()=>void;progress?:number;onAccountChange?:(account:AccountAccess)=>void;children?:ReactNode;settings?:ReactNode;notificationSettingsLink?:ReactNode;dataManagement?:ReactNode;page?:string;
  offlineLogin?:(login:string,password:string)=>Promise<void>;
}) {
  const [account, setAccount] = useState<AccountAccess>();
  const [service, setService] = useState<'loading'|'ready'|'unavailable'>('loading');
  const [methods, setMethods] = useState<{email:boolean;phone:boolean;google:boolean;email_auth?:'off'|'public';
    email_registration_open?:boolean;registration_terms?:ServiceTerms}>({email:false, phone:false, google:false});
  const [acceptedTerms,setAcceptedTerms]=useState<string>();
  const [identities, setIdentities] = useState<{provider:keyof typeof labels; address:string|null}[]>([]);
  const entry = page==='auth';
  const [mode, setMode] = useState<Purpose|'password'|'key'|'closed'>(()=>{
    if(offlineLogin)return 'password';
    if(!entry)return initialLogin?'password':'closed';
    const initial=entryMode();
    return initial==='welcome'?'password':initial;
  });
  const [channel, setChannel] = useState<Channel>(()=>entry && entryMode()==='login'?'phone':'email');
  const [pending, setPending] = useState<Pending>();
  const [address, setAddress] = useState('');
  const [password, setPassword] = useState('');
  const [repeatPassword, setRepeatPassword] = useState('');
  const [registrationPhone,setRegistrationPhone]=useState('');
  const [emailRequested,setEmailRequested]=useState('');
  const [resendUntil,setResendUntil]=useState(0);
  const resendSeconds=useResendCountdown(resendUntil);
  const [passwordMailUntil,setPasswordMailUntil]=useState(0);
  const passwordMailSeconds=useResendCountdown(passwordMailUntil);
  const [passwordMailBusy,setPasswordMailBusy]=useState(false);
  const [passwordMailError,setPasswordMailError]=useState('');
  const [legacyEmail,setLegacyEmail]=useState<{eligible:boolean;verified:boolean}>();
  const [firstName,setFirstName]=useState(''),[lastName,setLastName]=useState('');
  const [middleName,setMiddleName]=useState('');
  const [nickname,setNickname]=useState('');
  const [nameErrors,setNameErrors]=useState<Record<string,string>>({});
  const [schoolCode,setSchoolCode]=useState('');
  const [schoolCodeUnavailable,setSchoolCodeUnavailable]=useState(false);
  const [code, setCode] = useState('');
  const [activation, setActivation] = useState('');
  const [benefitsOpen, setBenefitsOpen] = useState(false);
  const [recoveryKey, setRecoveryKey] = useState('');
  const [securityOpen, setSecurityOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const heading = useRef<HTMLHeadingElement>(null);
  const security = useRef<HTMLElement>(null);
  const codeBased = mode === 'register' || mode === 'recover';
  const emailAuth=methods.email_auth==='public';
  const profileVisible=page==='all'||page==='profile';
  const directPasswordChange=service==='ready'&&(!emailAuth||!!account?.pilot_alias);
  const canManageLoginMethods=methods.google||(account?.providers?.length??0)>1;
  const linkBased=emailAuth&&codeBased;
  const registrationUnavailable=mode==='register'&&linkBased&&methods.email_registration_open===false;
  const canVerifyContact = linkBased || methods.email || methods.phone;
  const inputChannel = linkBased?'email':codeBased && !methods[channel] ? (methods.phone ? 'phone' : 'email') : channel;
  const passwordReady = passwordRequirements(password).every(requirement=>requirement.met);
  const passwordsMatch=linkBased?password.normalize('NFC')===repeatPassword.normalize('NFC'):password===repeatPassword;
  const repeatError=[...repeatPassword].length>128?'Пароль має містити не більше 128 символів':
    repeatPassword&&!passwordsMatch?'Паролі не збігаються':'';
  const registrationPasswordReady = passwordRequirements(password,linkBased).every(item=>item.met)&&passwordsMatch&&!repeatError;
  const destination = address.trim().toLowerCase();
  const smsEntry = entry && mode==='password' && !destination.includes('@') && /^[+0-9(]/.test(destination);
  const parsedPhone=phoneInput(address);
  const destinationReady = destination.length<=254 &&
    (inputChannel==='email' ? emailPattern.test(destination) : !!parsedPhone.number&&!parsedPhone.error);
  const namesReady=!!firstName.trim()&&!!lastName.trim();
  const registrationNames={first_name:firstName,last_name:lastName,middle_name:middleName,nickname};
  const terms=methods.registration_terms;
  const termsAccepted=!!terms&&acceptedTerms===terms.version;
  const termsRow=terms&&<RegistrationTerms terms={terms}
    acceptance={{checked:termsAccepted,onChange:checked=>setAcceptedTerms(checked?terms.version:undefined)}}/>;
  const schoolCodeReady=!schoolCode || /^[0-9]{8}$/.test(schoolCode);
  const schoolCodeError=nameErrors.school_code||(!schoolCodeReady?'Код автошколи має містити рівно 8 цифр.':'');
  const optionalPhone=phoneInput(registrationPhone);
  const nicknameIssue=mode==='register'?nicknameError(nickname):'';
  const registrationReady=!registrationUnavailable&&termsAccepted&&namesReady&&destinationReady&&!nicknameIssue&&
    (inputChannel!=='email'||(registrationPasswordReady&&schoolCodeReady))&&(!linkBased||!optionalPhone.error);
  // Signup keeps the guest profile ID, including any unfinished practice run.
  const guestTrainingBlocked = mode !== 'register' && activeTraining;

  useEffect(() => { if (initialLogin) heading.current?.focus(); }, [initialLogin]);
  useEffect(()=>{
    if(!entry)return;
    function navigate(){
      const next=entryMode();
      if(next==='welcome')return;
      setMode(next);setChannel(next==='login'?'phone':'email');setPending(undefined);setAcceptedTerms(undefined);setEmailRequested('');
      setPassword('');setRepeatPassword('');setCode('');setSchoolCodeUnavailable(false);setRecoveryKey('');setNotice('');setError('');
    }
    window.addEventListener('popstate',navigate);
    return ()=>window.removeEventListener('popstate',navigate);
  },[entry]);
  useEffect(()=>{
    if(entry)heading.current?.focus({preventScroll:true});
  },[entry,mode]);
  useEffect(()=>{setEmailRequested('');},[mode]);
  useEffect(()=>{
    if(mode!=='register'||!emailRequested)return;
    let live=true,inFlight=false;
    async function check(){
      if(inFlight||!live)return;
      inFlight=true;
      try {
        const current=await accountCall<AccountAccess>('');
        if(live&&current.authenticated&&current.email_verified&&current.email?.toLowerCase()===emailRequested){
          window.dispatchEvent(new Event('pdr-email-verified'));
          window.dispatchEvent(new Event('pdr-session-check'));
        }
      } catch {/* Try again during the next check or on returning to the tab. */}
      finally {inFlight=false;}
    }
    const timer=window.setInterval(check,4000);
    document.addEventListener('visibilitychange',check);
    return ()=>{live=false;window.clearInterval(timer);document.removeEventListener('visibilitychange',check);};
  },[mode,emailRequested]);
  useEffect(()=>{
    if(!emailAuth||!profileVisible||!account?.authenticated||!account.email||account.pilot_alias)return;
    let live=true;
    setLegacyEmail(undefined);
    function checkVerification(){
      if(document.visibilityState==='hidden')return;
      void accountCall<{eligible:boolean;verified:boolean}>('/email/legacy').then(value=>{
        if(live)setLegacyEmail(value);
      }).catch(()=>{});
    }
    checkVerification();
    document.addEventListener('visibilitychange',checkVerification);
    return ()=>{live=false;document.removeEventListener('visibilitychange',checkVerification);};
  },[emailAuth,profileVisible,account?.authenticated,account?.email,account?.id,account?.pilot_alias]);

  async function load() {
    const current = await accountCall<AccountAccess>('');
    setAccount(current);
    onAccountChange?.(current);
    if (current.authenticated && securityOpen) setIdentities(await accountCall<typeof identities>('/identities'));
  }

  useEffect(() => {
    if(offlineLogin)return;
    let active = true;
    void ensureSession().then(async session => {
      if (!active) return;
      if (!session.account) { setService('unavailable'); return; }
      const current = await accountCall<AccountAccess>('');
      if (!active) return;
      setAccount(current);
      onAccountChange?.(current);
      const configured = await accountCall<typeof methods>('/methods');
      if (!active) return;
      setMethods(configured);
      setService('ready');
    }).catch(e => {if (active) {setService('unavailable');setError(e.message);}});
    const result = new URLSearchParams(location.hash.split('?')[1]).get('google');
    if (result) {
      if(result==='register'){
        setMode('register');
        setNotice('Для нового акаунта вкажіть ім’я та прізвище й натисніть «Зареєструватися через Google».');
      }else setError(result === 'devices' ? 'До акаунта вже підключено 3 пристрої. Щоб увійти з нового, зверніться до адміністратора.' : 'Не вдалося підтвердити вхід через Google.');
      history.replaceState(null, '', '#parameters');
      if(entry){
        restoreGoogleDestination();
        history.replaceState(null,'',entryUrl(result==='register'?'register':'password'));
      }
    }
    return () => {active = false;};
  }, []);

  useEffect(() => {
    if(!account?.confirmation_until)return;
    const timeout=window.setTimeout(()=>{
      setAccount(current=>current&&{...current,recent_confirmation:false,confirmation_until:null});
      setMode(mode=>mode==='link'?'password':mode);
      setPending(value=>value?.purpose==='link'?undefined:value);
      setPassword('');
      setRepeatPassword('');
    },Math.max(0,Date.parse(account.confirmation_until)-Date.now()));
    return ()=>window.clearTimeout(timeout);
  },[account?.confirmation_until]);

  function perform(task: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    void task().catch(e => {
      if(e instanceof ApiError && e.code==='school_code_unavailable')setSchoolCodeUnavailable(true);
      if(e instanceof ApiError && Object.keys(e.fields).length && mode==='register')setNameErrors(e.fields);
      else setError(e.message);
    }).finally(() => setBusy(false));
  }

  async function reloadIdentity() {
    await persistAndroidSession();
    resetAnonymousSession();
    if(entry)history.replaceState(null,'',entryUrl('welcome'));
    else location.hash = 'parameters';
    location.reload();
  }

  function switchMode(next: typeof mode, nextChannel = channel) {
    if(entry && next!=='closed' && next!=='confirm' && next!=='link' && entryMode()!==next){
      navigateEntry(next);
    }
    setMode(next);
    setChannel(nextChannel);
    setPending(undefined);
    if(next!==mode)setAcceptedTerms(undefined);
    setSchoolCodeUnavailable(false);
    setPassword('');
    setRepeatPassword('');
    setCode('');
    setError('');
    setNotice('');
    setNameErrors({});
  }

  async function requestCode(purpose: Purpose, kind: Channel) {
    const response = await accountCall<{id:string}>('/challenge', 'POST', {channel:kind, purpose, destination:kind==='phone'&&purpose!=='confirm'?normalizePhone(address):address,
      ...(purpose==='register'?{names:registrationNames,terms_version:acceptedTerms}:{}),
      ...(purpose==='register' && kind==='email' && schoolCode ? {school_code:schoolCode} : {})});
    setPending({id:response.id, channel:kind, purpose});
    setNotice(purpose === 'register' && kind === 'email'
      ? `Код надіслано на ${address.trim()}. Введіть його з листа.`
      : 'Якщо код надіслано, введіть його з повідомлення.');
  }

  function submit(event: FormEvent, registerWithoutSchoolCode=false) {
    event.preventDefault();
    if(offlineLogin){perform(()=>offlineLogin(address,password));return;}
    if (mode === 'closed' && !pending) return;
    if ((mode==='register'||pending?.purpose==='register')&&!termsAccepted)return;
    if (mode==='register' && !pending && !registrationReady) return;
    if (mode==='recover' && linkBased && !destinationReady) return;
    if (pending && (!/^[0-9]{8}$/.test(code) ||
      (newPasswordField(pending) && !(pending.purpose==='register'?registrationPasswordReady:passwordReady)))) return;
    if (mode==='register' && !checkNickname()) return;
    perform(async () => {
      if (pending) {
        await accountCall('/challenge/verify', 'POST', {id:pending.id, code, password:newPasswordField(pending)?password:null,
          ...(pending.purpose==='register'?{...registrationNames,
            register_without_school_code:registerWithoutSchoolCode,terms_version:acceptedTerms}:{})});
        if (pending.purpose === 'confirm' || pending.purpose === 'link') {
          switchMode('password');
          await load();
          setNotice(pending.purpose === 'confirm' ? 'Особу підтверджено.' : 'Спосіб входу підключено.');
        } else await reloadIdentity();
      } else if (linkBased) {
        if(mode==='register')await accountCall('/email/register','POST',{...registrationNames,email:destination,
          phone:optionalPhone.number,password,confirmation:repeatPassword,school_code:schoolCode,terms_version:acceptedTerms});
        else await accountCall('/email/recover','POST',{email:destination});
        setEmailRequested(destination);setResendUntil(Date.now()+60_000);setPassword('');setRepeatPassword('');
      } else if (mode === 'password') {
        await accountCall('/login', 'POST', {login:smsEntry?normalizePhone(address):address, password});
        await reloadIdentity();
      } else if (mode === 'key') {
        await accountCall('/recover/key', 'POST', {key:recoveryKey});
        await reloadIdentity();
      } else if (mode !== 'closed') {
        await requestCode(mode, inputChannel);
      }
    });
  }

  function checkNickname() {
    const issue=nicknameError(nickname);
    if(issue)setNameErrors(previous=>({...previous,nickname:issue}));
    return !issue;
  }

  function google(purpose: 'login'|'link'|'confirm') {
    if (mode==='register' && (!termsAccepted||!checkNickname())) return;
    perform(async () => {
      const {url} = await accountCall<{url:string}>('/google/start', 'POST', {purpose,
        ...(mode==='register'?{...registrationNames,terms_version:acceptedTerms}:{})});
      if(entry)rememberGoogleDestination();
      location.assign(url);
    });
  }

  function codeForm() {
    const needsPassword = pending?.purpose === 'recover' ||
      (pending?.channel === 'email' && pending.purpose === 'link');
    const markProfileField = account?.authenticated && (page==='all' || page==='profile');
    return <form onSubmit={event=>submit(event,schoolCodeUnavailable)} className="account-fields">
      {pending?.purpose==='register'&&Object.values(nameErrors).some(Boolean)&&nameInputs()}
      <label><span>Код підтвердження{markProfileField&&requiredMark}</span><input value={code} onChange={e => setCode(e.target.value)}
        autoComplete="one-time-code" inputMode="numeric" pattern="[0-9]{8}" maxLength={8} required /></label>
      {needsPassword && <PasswordField label="Новий пароль" value={password} onChange={setPassword} markRequired={markProfileField}/>}
      <button className="button primary" disabled={busy || (activeTraining && pending?.purpose!=='register') ||
        !/^[0-9]{8}$/.test(code) || (needsPassword && !passwordReady) || (pending?.purpose==='register'&&!termsAccepted)}>
        {schoolCodeUnavailable?'Завершити з базовим доступом':'Підтвердити код'}
      </button>
      {(!entry || pending?.purpose==='register' || mode==='password') && <button className="text-button" type="button"
        onClick={() => switchMode(pending?.purpose==='confirm'?'closed':account?.authenticated?'link':mode)}>
        {entry&&pending?.purpose==='register'?'Змінити дані реєстрації':'Скасувати'}
      </button>}
      {mode === 'recover' && recoveryLinks()}
    </form>;
  }

  function recoveryLinks() {
    return <div className="account-recovery-links">
      {!pending && <button type="button" className="text-button" onClick={() => switchMode('key')}>Маю резервний ключ</button>}
      <button type="button" className="text-button auth-back" onClick={() => switchMode('password','email')}>
        <ArrowLeft size={16} aria-hidden="true"/> Повернутися до входу
      </button>
    </div>;
  }

  function nameInputs(){
    const setters={first_name:setFirstName,last_name:setLastName,middle_name:setMiddleName,nickname:setNickname};
    return (Object.keys(registrationNames) as Array<keyof typeof registrationNames>).map(field=>
      <NameFieldInput key={field} field={field} required={field==='first_name'||field==='last_name'} value={registrationNames[field]}
        error={nameErrors[field]||(field==='nickname'?nicknameIssue:'')} onChange={value=>{setters[field](value);setNameErrors(previous=>({...previous,[field]:''}));}}/>);
  }

  function guestForm() {
    const title = mode === 'register' ? 'Реєстрація' : mode === 'recover' ? 'Відновлення доступу'
      : mode === 'key' ? 'Відновлення за резервним ключем' : 'Вхід до акаунта';
    const phoneLogin = mode === 'password' && methods.phone && !entry;
    const googleLogin = (mode === 'password' || mode === 'register'&&!linkBased) && methods.google;
    const phone = mode !== 'password' && inputChannel === 'phone';
    const emailRegistration = mode === 'register' && inputChannel === 'email';
    const registrationFields = mode==='register' && nameInputs();
    const destinationError=(mode==='register'||linkBased)&&destination&&!destinationReady?
      (phone?parsedPhone.error:'Введіть коректну адресу електронної пошти.'):'';
    const missingFields = mode==='register' ? [
      !firstName.trim()&&'ім’я',!lastName.trim()&&'прізвище',!destination&&(phone?'номер телефону':'електронна пошта'),
      emailRegistration&&!password&&'пароль',emailRegistration&&!repeatPassword&&'повторіть пароль',
    ].filter(Boolean) : [];
    if(linkBased&&emailRequested)return <>
      <h2 tabIndex={-1}>{mode==='register'?'Перевірте свою електронну пошту':'Відновлення доступу'}</h2>
      <p role="status">{mode==='register'?'Для завершення реєстрації відкрийте лист і підтвердьте свою електронну адресу. Якщо лист не надійшов, перевірте папку «Спам».':recoveryNotice}</p>
      {mode==='register'&&<p>{emailRequested[0]}•••@{emailRequested.split('@')[1]}</p>}
      {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
      <button type="button" className="button secondary" disabled={busy||resendSeconds>0} onClick={()=>perform(async()=>{
        await accountCall(mode==='register'?'/email/resend':'/email/recover','POST',{email:emailRequested});
        setResendUntil(Date.now()+60_000);setNotice('Запит прийнято. Перевірте свою пошту.');
      })}>{resendSeconds>0?`Надіслати повторно через ${resendSeconds} с`:'Надіслати лист повторно'}</button>
      {mode==='recover'&&recoveryLinks()}
    </>;
    return <>
      {entry?<h2 ref={heading} tabIndex={-1}>{title}</h2>:<h3>{title}</h3>}
      {!offlineLogin&&service === 'loading' && <p role="status">Перевіряємо доступні способи входу…</p>}
      {(offlineLogin||service === 'ready') && (pending ? codeForm() : <>
        {(mode === 'login' || phoneLogin || googleLogin) && <div className="account-actions">
          {mode === 'login' && <button className="text-button" onClick={() => switchMode('password','email')}>Email і пароль</button>}
          {phoneLogin && <button className="text-button" onClick={() => switchMode('login','phone')}>Вхід через SMS</button>}
          {googleLogin && <button className="button secondary" disabled={busy || activeTraining || (mode==='register'&&(!namesReady||!termsAccepted))} onClick={() => google('login')}>{mode === 'register' ? 'Зареєструватися через Google' : 'Увійти через Google'}</button>}
        </div>}
        {mode === 'register' && !canVerifyContact && !methods.google && <p>Реєстрація недоступна до налаштування підтвердження email, Google або SMS.</p>}
        {mode === 'recover' && !canVerifyContact && <>
          <p>Відновлення через email або SMS потребує налаштування сервісу.</p>
          {recoveryLinks()}
        </>}
        {mode==='register' && !canVerifyContact && googleLogin && <div className="account-fields">{registrationFields}
          {termsRow}
        </div>}
        {(!codeBased || canVerifyContact) && <form className="account-fields" onSubmit={submit} noValidate={mode==='register'}>
          {codeBased && !linkBased && methods.email && methods.phone && <label>Спосіб підтвердження
            <select value={inputChannel} onChange={e => {setChannel(e.target.value as Channel);setAddress('');setPassword('');setRepeatPassword('');}}>
              <option value="email">Email</option><option value="phone">Телефон</option>
            </select>
          </label>}
          {registrationFields}
          {mode === 'key' ?
            <PasswordField label="Ключ відновлення" value={recoveryKey} onChange={setRecoveryKey}
              autoComplete="off" secretName="ключ відновлення" leadingIcon={entry}/> : <>
            <label><span>{offlineLogin?'Логін':entry && mode==='password' ? 'Email, номер телефону або логін' : phone ? 'Телефон' : 'Email'}{mode==='register'&&requiredMark}</span>
              <span className={entry?'auth-input':'account-address-input'}>
              {entry && (phone || smsEntry?<Phone size={18} aria-hidden="true"/>:<Mail size={18} aria-hidden="true"/>)}
              <input type={phone ? 'tel' : mode === 'password' ? 'text' : 'email'} value={address}
                onChange={e => setAddress(e.target.value)} maxLength={254}
                autoComplete={phone ? 'tel' : emailRegistration ? 'email' : 'username'}
                placeholder={phone ? '+380…' : undefined} required
                aria-invalid={!!destinationError||undefined}
                aria-describedby={destinationError?'account-destination-hint':undefined} />
              </span>
            </label>
            {destinationError&&<small id="account-destination-hint" className="auth-field-error">{destinationError}</small>}
            {emailRegistration && <>
              {linkBased&&<label>Номер телефону (необов’язково)<input type="tel" autoComplete="tel"
                value={registrationPhone} onChange={e=>setRegistrationPhone(e.target.value)} placeholder="+380…"
                aria-invalid={!!optionalPhone.error||undefined}
                aria-describedby={optionalPhone.error?'registration-phone-error':undefined}/></label>}
              {linkBased&&optionalPhone.error&&<small id="registration-phone-error" className="auth-field-error">{optionalPhone.error}</small>}
              <PasswordField key="registration-password" label="Пароль" value={password} onChange={setPassword}
                leadingIcon={entry} markRequired emailLinkRequirements={linkBased}/>
              <PasswordField label="Повторіть пароль" value={repeatPassword} onChange={setRepeatPassword} leadingIcon={entry}
                markRequired showRequirements={false} secretName="повторний пароль" error={repeatError}/>
            </>}
            {emailRegistration && <section className="registration-school-code" aria-labelledby="registration-school-code-heading">
              <h3 id="registration-school-code-heading"><GraduationCap size={18} aria-hidden="true"/>Для учнів автошколи</h3>
              <p id="registration-school-code-description">Вже навчаєтеся в нашій автошколі? Введіть отриманий 8-значний код, щоб відкрити повний доступ до навчання.</p>
              <label>Код автошколи<input value={schoolCode} autoComplete="off"
                inputMode="numeric" maxLength={8} pattern="[0-9]{8}" aria-describedby="registration-school-code-description registration-school-code-hint"
                aria-invalid={!!schoolCodeError||undefined}
                onChange={e=>{setSchoolCode(e.target.value);setNameErrors(previous=>({...previous,school_code:''}));}}/></label>
              <small id="registration-school-code-hint" className={schoolCodeError?'auth-field-error':undefined} role={schoolCodeError?'status':undefined}>
                {schoolCodeError||'Немає коду? Його можна активувати пізніше в кабінеті.'}
              </small>
            </section>}
            {mode==='register'&&termsRow}
            {smsEntry && parsedPhone.error && <small>{parsedPhone.error}</small>}
            {mode === 'password' && <PasswordField key="login-password" label="Пароль" value={password} onChange={setPassword}
              autoComplete={offlineLogin?'off':'current-password'} leadingIcon={entry}/>}
          </>}
          {guestTrainingBlocked && <small>Завершіть активний тест або іспит, щоб продовжити.</small>}
          {!offlineLogin&&entry && mode==='password' && <button type="button" className="text-button auth-forgot" onClick={()=>switchMode('recover','email')}>Забули пароль?</button>}
          {registrationUnavailable?<p id="registration-requirements" role="status">Реєстрація тимчасово недоступна.</p>:
            mode==='register'&&!registrationReady&&<div id="registration-requirements" className="cabinet-muted">
            {!!missingFields.length&&<small>Обов’язкові поля, які ще потрібно заповнити: {missingFields.join(', ')}.</small>}
            {!termsAccepted&&<small>Погодьтеся з умовами користування та обробки даних.</small>}
            {!missingFields.length&&termsAccepted&&<small>Перевірте підказки під виділеними полями.</small>}
          </div>}
          <button className="button primary" disabled={busy || guestTrainingBlocked || (smsEntry && (!!parsedPhone.error||!parsedPhone.number)) ||
            (mode==='register'&&!registrationReady) || (mode==='recover'&&linkBased&&!destinationReady)}
            aria-describedby={mode==='register'&&!registrationReady?'registration-requirements':undefined}>
            {mode === 'password' ? 'Увійти' : mode === 'key' ? 'Відновити доступ' :
              linkBased?(busy?'Обробляємо запит…':'Надіслати посилання'):(busy?'Надсилаємо код…':'Надіслати код')}
          </button>
          {entry && mode==='password' && error && <p className="auth-field-error" role="alert">{error}</p>}
          {entry&&mode==='password'&&smsEntry&&methods.phone&&<button type="button" className="text-button" onClick={()=>switchMode('login','phone')}>Увійти через SMS</button>}
          {mode === 'register' && <p>Закладки й прогрес із цього браузера залишаться у вашому акаунті.</p>}
          {mode === 'recover' && recoveryLinks()}
        </form>}
      </>)}
      {!offlineLogin&&<div className={entry?'auth-transitions':'account-actions'}>
        {mode === 'register' && <button type="button" className="auth-switch" onClick={() => switchMode('password','email')}>
          <span>Уже маєте акаунт?</span>{' '}<strong>Увійти</strong>
        </button>}
        {(mode === 'password' || mode === 'login') && <>
          <button type="button" className="auth-switch" onClick={() => switchMode('register','email')}>
            <span>Немає акаунта?</span>{' '}<strong>Зареєструватися</strong>
          </button>
          {(!entry || mode==='login') && <button className="text-button" onClick={() => switchMode('recover')}>Відновити доступ</button>}
          {entry && pending && mode==='login' && <button className="text-button" onClick={()=>switchMode('password','email')}>Повернутися до входу</button>}
        </>}
        {mode === 'key' && <button type="button" className="text-button auth-back" onClick={() => switchMode('password','email')}><ArrowLeft size={16} aria-hidden="true"/> Повернутися до входу</button>}
        {mode === 'key' && canVerifyContact && <button className="text-button" onClick={() => switchMode('recover')}>Відновити доступ за кодом</button>}
        {entry && mode !== 'recover' && <button type="button" className="text-button auth-back" onClick={()=>navigateEntry('welcome')}>
          <ArrowLeft size={16} aria-hidden="true"/> На початковий екран
        </button>}
      </div>}
    </>;
  }

  function toggleSecurity() {
    switchMode('closed');
    setSecurityOpen(!securityOpen);
    if (!securityOpen) perform(async()=>setIdentities(await accountCall<typeof identities>('/identities')));
  }

  async function sendPasswordLink(){
    if(passwordMailBusy||passwordMailSeconds)return;
    setPasswordMailBusy(true);setPasswordMailError('');
    try{
      const result=await accountCall<{resend_after:number}>('/email/change-password','POST');
      setPasswordMailUntil(Date.now()+result.resend_after*1000);
    }catch(error){setPasswordMailError((error as Error).message);}
    finally{setPasswordMailBusy(false);}
  }

  function identityConfirmation(current: AccountAccess) {
    return <>
        <p>Підтвердьте особу, щоб продовжити.</p>
        {current.has_password && <form className="account-fields" onSubmit={e => {
          e.preventDefault();perform(async () => {
            await accountCall('/confirm/password','POST',{password});setPassword('');await load();
          });
        }}>
          <PasswordField label="Поточний пароль" value={password} onChange={setPassword} autoComplete="current-password" markRequired/>
          <button className="button secondary" disabled={busy}>Підтвердити особу</button>
        </form>}
        <div className="account-actions">{(current.providers || []).map(provider =>
          provider === 'google'
            ? methods.google && <button key={provider} className="button secondary" disabled={busy} onClick={() => google('confirm')}>Підтвердити через Google</button>
            : methods[provider as Channel] && <button key={provider} className="button secondary" disabled={busy}
              onClick={() => perform(() => requestCode('confirm', provider as Channel))}>Код на {labels[provider as Channel]}</button>)}</div>
      {pending?.purpose==='confirm' && codeForm()}
    </>;
  }

  function acceptAccount(current:AccountAccess){setAccount(current);onAccountChange?.(current);resetAnonymousSession();}
  function acceptProfile(current:AccountAccess){acceptAccount(current);refreshLeaderboard();}
  function focusSecurity(){requestAnimationFrame(()=>{security.current?.focus();security.current?.scrollIntoView({block:'start'});});}

  if(entry)return <section className="auth-form" aria-label="Авторизація">
    {offlineLogin&&<p role="status" className="auth-notice">Автономний режим</p>}
    {error && !offlineLogin&&(mode!=='password' || service!=='ready') && <p className="auth-error" role="alert">{error}</p>}
    {notice && <p className="auth-notice" role="status">{notice}</p>}
    {service==='unavailable' && <button type="button" className="button secondary" onClick={()=>location.reload()}>Повторити завантаження</button>}
    <fieldset disabled={busy} className="auth-fields">{guestForm()}</fieldset>
  </section>;

  const home = page === 'home' || page === 'all';
  const email = account?.email || (account?.login?.includes('@') ? account.login : null);
  return <div className="account-settings">
    {account?.authenticated&&(page==='home'||page==='all')&&<header className="cabinet-profile" aria-label="Профіль користувача">
      <ProgressAvatar large login={account.email||account.login} firstName={account.first_name} lastName={account.last_name} authenticated progress={progress}/>
      <div><strong className="cabinet-name">{[account.first_name,account.last_name].filter(Boolean).join(' ')||'Мій акаунт'}</strong>
        {email && <p className="cabinet-email">{email}</p>}
        <span className={`account-badge${account.admin?' admin':account.school_access?' pro':''}`}>{account.admin?'Адміністратор':account.school_access?'PRO активний':account.research_access?'Дослідницький доступ':'Базовий'}</span>
      </div>
    </header>}
    {home && account?.admin && onAdmin && <button className="button secondary" onClick={onAdmin}>Адмінпанель</button>}
    {home&&account?.nickname_change_required&&<p role="status" className="cabinet-muted">Змініть псевдонім, щоб він міг відображатися в рейтингу.
      {' '}<a href="#parameters/profile">Відкрити особисті дані</a></p>}
    {home && account?.school_access && notice && !securityOpen && <p role="status">{notice}</p>}
    <section hidden={account?.authenticated ? !home || account.admin || account.school_access || account.research_access : page!=='all' && page!=='login'} className={`settings-section account-access${account?.authenticated?' pro-offer':''}`} aria-labelledby="account-heading">
    <div className="pro-offer-heading">
    <h2 id="account-heading" ref={heading} tabIndex={-1}>{account?.authenticated?'Доступ PRO':'Мій акаунт'}</h2>
    {account?.authenticated && <button type="button" className="pro-info" aria-label="Переваги PRO" aria-expanded={benefitsOpen} aria-controls="pro-benefits" onClick={()=>setBenefitsOpen(!benefitsOpen)}><Info size={18}/></button>}
    </div>
    {account?.authenticated && <ul id="pro-benefits" hidden={!benefitsOpen}>
      <li>Пояснення до запитань</li>
      <li>Навчальні відеолекції</li>
      <li>Персональне повторення</li>
    </ul>}
    {error && !securityOpen && <p role="alert">{error}</p>}
    {notice && !securityOpen && <p role="status">{notice}</p>}
    {service === 'unavailable' && <p role="status">Сервіс акаунтів недоступний. Спробуйте оновити сторінку.</p>}
    {!account?.authenticated ? (mode === 'closed' ? <div className="account-actions">
      <button className="button primary" onClick={() => switchMode('password','email')}>Увійти</button>
      <button className="button secondary" onClick={() => switchMode('register')}>Зареєструватися</button>
    </div> : guestForm()) : <>
      {!account.admin && !account.school_access && !account.research_access && <>
        <p className="cabinet-access-status">Введіть код, щоб активувати переваги PRO.</p>
        <form className="account-fields cabinet-code" onSubmit={e => {
          e.preventDefault();
          perform(async () => {
            await accountCall('/activate','POST',{code:activation});
            resetAnonymousSession();await load();setActivation('');setNotice('Доступ автошколи активовано.');
          });
        }}>
          <label>8-значний код<input inputMode="numeric" pattern="[0-9]{8}" maxLength={8} required value={activation} onChange={e => setActivation(e.target.value)} /></label>
          <button className="button primary" disabled={busy || !/^\d{8}$/.test(activation)}>Активувати</button>
        </form>
        {import.meta.env.MODE !== 'google-play' && <SchoolPurchase onActivated={load}/>}
      </>}

    </>}
    </section>
    {children}
    {account?.authenticated&&<div hidden={page!=='all'&&page!=='profile'}>
      <AccountProfile account={account} phoneVerification={methods.phone} phoneOnly={emailAuth} onSaved={acceptProfile}>
        <div className="account-fields account-password-actions">
          {(legacyEmail?.verified||(!emailAuth&&account.email_verified))&&<p>Електронну пошту підтверджено.</p>}
          {legacyEmail?.verified&&<>
            <button type="button" className="button secondary" disabled={passwordMailBusy||passwordMailSeconds>0}
              onClick={()=>void sendPasswordLink()}>{passwordMailBusy?'Надсилаємо лист…':passwordMailSeconds>0?
                `Надіслати повторно через ${passwordMailSeconds} с`:passwordMailUntil?'Надіслати лист повторно':'Змінити пароль'}</button>
            {!!passwordMailUntil&&<p role="status">Лист із посиланням для зміни пароля надіслано на {account.email}. Посилання діє 30 хвилин.</p>}
            {passwordMailError&&<p role="alert">{passwordMailError}</p>}
          </>}
          {legacyEmail?.eligible&&!legacyEmail.verified&&<>
            <p>Підтвердьте електронну пошту, щоб змінювати пароль за посиланням.</p>
            <button type="button" className="button secondary" aria-expanded={securityOpen}
              onClick={()=>{toggleSecurity();if(!securityOpen)focusSecurity();}}>Підтвердити електронну пошту</button>
          </>}
          {directPasswordChange&&<button type="button" className="button secondary" aria-expanded={securityOpen}
            onClick={()=>{toggleSecurity();if(!securityOpen)focusSecurity();}}>Змінити пароль</button>}
          {canManageLoginMethods&&!directPasswordChange&&!(legacyEmail?.eligible&&!legacyEmail.verified)&&
            <button type="button" className="text-button" aria-expanded={securityOpen}
              onClick={()=>{toggleSecurity();if(!securityOpen)focusSecurity();}}>Способи входу</button>}
        </div>
      </AccountProfile>
      {securityOpen && <section ref={security} tabIndex={-1} className="settings-section account-security" aria-label="Безпека акаунта">
        <h3>Безпека акаунта</h3>
        {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
        {!account.recent_confirmation&&identityConfirmation(account)}
        <h3>Способи входу</h3>
        <ul className="account-devices">{identities.map(i => <li key={i.provider}>
          <span>{labels[i.provider]}{i.address ? ' · '+i.address : ''}</span>
          {i.provider!=='email'&&account.recent_confirmation&&identities.length>1&&<button className="text-button" disabled={busy} onClick={()=>perform(async()=>{
            if(!window.confirm('Від’єднати цей спосіб входу та завершити інші сеанси?'))return;
            await accountCall('/identities/'+i.provider,'DELETE');await load();
            setNotice('Спосіб входу від’єднано.');
          })}>Від’єднати {labels[i.provider]}</button>}
        </li>)}</ul>
        {legacyEmail?.eligible&&!legacyEmail.verified&&<div className="account-actions">
          <button className="button secondary" disabled={busy||!account.recent_confirmation} onClick={()=>perform(async()=>{
            await accountCall('/email/legacy','POST');setNotice('Поштовий сервіс прийняв лист. Перевірте свою скриньку.');
          })}>Надіслати лист підтвердження</button>
        </div>}
        {account.recent_confirmation && <>
          <div className="account-actions">
            {methods.google && <button className="text-button" onClick={() => google('link')}>Прив’язати Google</button>}
          </div>
          {!pending && (!emailAuth||account.pilot_alias) && <form className="account-fields" onSubmit={e => {
            e.preventDefault();
            if (!passwordReady || password!==repeatPassword) return;
            perform(async () => {
              await accountCall('/password','POST',{password});await reloadIdentity();
            });
          }}>
            <PasswordField label="Новий пароль" value={password} onChange={setPassword} markRequired/>
            <PasswordField label="Повторіть пароль" value={repeatPassword} onChange={setRepeatPassword} autoComplete="new-password" markRequired/>
            {repeatPassword && password!==repeatPassword && <small>Паролі не збігаються.</small>}
            <button className="button secondary" disabled={busy || activeTraining || !passwordReady || password!==repeatPassword}>Зберегти новий пароль</button>
          </form>}
        </>}
      </section>}
    </div>}
    <section hidden={page!=='all'&&page!=='settings'} className="settings-section cabinet-settings" aria-labelledby="cabinet-settings-heading"><h2 hidden={page!=='all'} id="cabinet-settings-heading">Налаштування</h2>
      {settings}
      {account?.authenticated&&<section className="cabinet-setting-group" aria-label="Участь у рейтингу"><LeaderboardVisibility account={account} onChanged={acceptAccount}/></section>}
      {account?.authenticated&&notificationSettingsLink}
      {dataManagement}
      {account?.authenticated&&page==='settings'&&<div className="cabinet-terms-footer">
        {terms&&<RegistrationTerms terms={terms}/>}
        {account.id&&<LegacyAnalyticsControls/>}
      </div>}
    </section>
    {account?.authenticated&&(page==='all'||page==='home')&&<div className="account-actions cabinet-exit">
      <button className="button secondary" disabled={busy} onClick={()=>perform(signOut)}>Вийти</button>
      <AccountDeletion account={account} onDeleted={reloadIdentity}/>
    </div>}
    {account?.authenticated&&page==='home'&&<ProblemReportButton context={{kind:'application',page:'cabinet'}}/>}
  </div>;
}
