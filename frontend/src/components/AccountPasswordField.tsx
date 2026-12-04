import { useId, useState } from 'react';
import { Check, Circle, CircleX, Eye, EyeOff, LockKeyhole } from 'lucide-react';

const visibilityOptions = {
  password: { icon: EyeOff, action: 'Показати ', nextType: 'text' },
  text: { icon: Eye, action: 'Приховати ', nextType: 'password' },
} as const;

export function passwordRequirements(value: string, emailLink = false) {
  const length = [...(emailLink?value.normalize('NFC'):value)].length;
  return [
    { text: 'Від 8 до 128 символів',
      met: length >= 8 && length <= 128 && [...value].length <= 128 },
    { text: 'Принаймні одна цифра', met: /[0-9]/.test(value) },
  ];
}

export function PasswordField({label,value,onChange,autoComplete='new-password',secretName='пароль',leadingIcon=false,
  markRequired=false,showRequirements=autoComplete==='new-password',emailLinkRequirements=false,
  invalid=false,descriptionId,error}: {
  label:string;
  value:string;
  onChange:(value:string)=>void;
  autoComplete?:'new-password'|'current-password'|'off';
  secretName?:string;
  leadingIcon?:boolean;
  markRequired?:boolean;
  showRequirements?:boolean;
  emailLinkRequirements?:boolean;
  invalid?:boolean;
  descriptionId?:string;
  error?:string;
}) {
  const id = useId();
  const [inputType,setInputType] = useState<keyof typeof visibilityOptions>('password');
  const {icon: VisibilityIcon, action} = visibilityOptions[inputType];
  const toggleLabel = action+secretName;
  const requirementsId = id+'-requirements';
  const errorId = id+'-error';
  const describedBy = [showRequirements&&requirementsId,error&&errorId,descriptionId].filter(Boolean).join(' ');
  return <div className="account-password">
    <label htmlFor={id}><span>{label}{markRequired&&<span aria-hidden="true"> *</span>}</span></label>
    <div className="account-password-control">
      {leadingIcon && <LockKeyhole className="auth-lock" size={18} aria-hidden="true"/>}
      <input id={id} type={inputType} autoComplete={autoComplete} value={value}
        onChange={event=>onChange(event.target.value)} aria-invalid={!!error||invalid||undefined}
        aria-describedby={describedBy||undefined} required />
      <button type="button" className="account-password-toggle"
        onPointerDown={event=>event.preventDefault()}
        onClick={()=>setInputType(type=>visibilityOptions[type].nextType)}
        aria-label={toggleLabel} title={toggleLabel} aria-controls={id}>
        <VisibilityIcon size={20} aria-hidden="true"/>
      </button>
    </div>
    {showRequirements && <ul id={requirementsId} className="account-password-requirements" aria-live="polite">
      {passwordRequirements(value,emailLinkRequirements).map(({text,met})=>{
        const state=!value?'empty':met?'valid':'invalid';
        return <li key={text} data-state={state}>
          {!value?<Circle size={12} aria-hidden="true"/>:met?<Check size={16} aria-hidden="true"/>:<CircleX size={16} aria-hidden="true"/>}
          <span aria-label={text+(!value?'':met?' — виконано':' — не виконано')}>{text}</span>
        </li>;
      })}
    </ul>}
    {error&&<small id={errorId} className="auth-field-error" role="status">{error}</small>}
  </div>;
}
