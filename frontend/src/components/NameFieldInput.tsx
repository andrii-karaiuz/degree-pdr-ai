import { useId } from 'react';
import type { AccountAccess, NameField } from '../api';
import { nicknameHint } from '../nicknamePolicy';

const fields = {
  first_name: ['Ім’я','given-name'],
  last_name: ['Прізвище','family-name'],
  middle_name: ['По батькові','additional-name'],
  nickname: ['Псевдонім','nickname'],
};

export function NameFieldInput({field,value,onChange,required=false,markRequired=required,
  error,review,changeRequired}:{field:NameField;value:string;onChange:(value:string)=>void;required?:boolean;markRequired?:boolean;
  changeRequired?:boolean;
  error?:string;review?:NonNullable<AccountAccess['name_reviews']>[NameField]}) {
  const hint = useId();
  const [label,autoComplete] = fields[field];
  const nickname = field==='nickname';
  const showFormat = nickname&&error!==nicknameHint;
  const description = [(error||review||changeRequired)&&hint,showFormat&&hint+'-format'].filter(Boolean).join(' ');
  return <label>
    <span id={hint+'-label'}>{label}{markRequired&&<span aria-hidden="true"> *</span>}</span>
    <input autoComplete={autoComplete} value={value} onChange={event=>onChange(event.target.value)} required={required}
      maxLength={nickname?undefined:80} spellCheck={nickname?false:undefined} aria-labelledby={hint+'-label'} aria-invalid={!!error||undefined}
      aria-describedby={description||undefined}/>
    {showFormat&&<small className="cabinet-muted" id={hint+'-format'}>{nicknameHint}</small>}
    {error?<small className="auth-field-error" id={hint} role="alert">{error}</small>:
      changeRequired?<small id={hint} role="status">Змініть псевдонім, щоб він міг відображатися в рейтингу.</small>:
      review&&<small id={hint} role="status">{review.status==='pending'?'Очікує перевірки модератором.':
        'Відхилено модератором. '+(review.message||'Введіть інше значення.')}</small>}
  </label>;
}
